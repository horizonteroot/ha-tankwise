"""The litres of an appointment: one calculation, and the margin apart."""

from __future__ import annotations

from datetime import datetime, time, timedelta

import pytest
from tankwise_model.appointments import (
    SOURCE_GUESTS,
    SOURCE_MINIMUM,
    SOURCE_USAGE,
    Appointment,
    appointment_usage,
    breakdown,
    liters_from_energy,
    suggestion,
)
from tankwise_model.demand import DemandParams, WindowStats
from tankwise_model.guardian import Guarded, Guardian
from tankwise_model.optimizer import Block, Plan, optimise
from tankwise_model.planning import Mode, appointment_blocks, build_plan_input
from tankwise_model.prices import SlotPrices

from .evenings import (
    DAYS7,
    EVENING,
    KWH_PER_LITER,
    MAINS,
    SHOWER,
    TODAY,
    TZ,
    evening_profile,
)

PARAMS = DemandParams()
LITER_KWH = 0.001163 * (SHOWER - MAINS)
# 18:45 of a Tuesday: the evening block of today starts in a quarter, the
# one of tomorrow is slot 97.
START = datetime.combine(TODAY, time(18, 45), TZ)
TOMORROW = datetime.combine(TODAY + timedelta(days=1), time(19), TZ)
SATURDAY = datetime.combine(TODAY + timedelta(days=4), time(19), TZ)


def _price(moment: datetime) -> float:
    """A tariff with a cheap night, a cheap early afternoon and a dear evening."""
    hour = moment.hour
    if hour < 8:
        return 0.11
    if hour in (14, 15, 16):
        return {14: 0.12, 15: 0.14, 16: 0.16}[hour]
    if hour == 17:
        return 0.22
    if 18 <= hour < 22:
        return 0.27
    return 0.17 if hour < 10 or hour >= 22 else 0.15


def _blocks(mode: Mode = Mode.AUTO, **kwargs) -> list[Block]:
    model, _ = evening_profile()
    return appointment_blocks(
        [EVENING],
        start=START,
        slots=144,
        tz=TZ,
        forecast=model.forecast(START, PARAMS, hours=36),
        workdays={},
        mode=mode,
        shower_temperature=SHOWER,
        mains_temperature=MAINS,
        **kwargs,
    )


def _plan(
    *,
    optional: bool,
    guardian: float = 100.0,
    max_temperature: float = 61.0,
    start: datetime = START,
    temperature: float = 58.0,
    drawn_kwh: float = 0.0,
) -> tuple[list[Block], Plan]:
    model, _ = evening_profile()
    buy = tuple(_price(start + timedelta(minutes=15 * index)) for index in range(144))
    data = build_plan_input(
        start=start,
        tz=TZ,
        mode=Mode.AUTO,
        temperature=temperature,
        volume_l=100,
        mains_temperature=MAINS,
        ambient_temperature=18.0,
        comfort_temperature=25.0,
        shower_temperature=SHOWER,
        max_temperature=max_temperature,
        heater_power_w=1500,
        capacity_factor=1.0,
        usable_factor=1.0,
        ua_w_per_k=1.2,
        prices=SlotPrices(start, buy, tuple([0.05] * 144), True),
        forecast=model.forecast(start, PARAMS, hours=36),
        appointments=[EVENING],
        workdays={},
        occupied=True,
        reserve_liters=10,
        rescue=True,
        rescue_margin_liters=5,
        guardian_liters={"t": guardian},
        optional_margin=optional,
        drawn=lambda _start, _end: drawn_kwh,
    )
    assert data is not None
    return list(data.blocks), optimise(data)


def _grid_between(plan: Plan, first: time, last: time, day) -> float:
    return sum(
        slot.grid_kwh
        for slot in plan.slots
        if slot.start.date() == day and first <= slot.start.time() < last
    )


# ----------------------------------------------------------------------
# One calculation
# ----------------------------------------------------------------------


def test_the_plan_and_the_suggestion_use_the_same_days() -> None:
    """Strong workdays, weak weekends: every figure comes from the same sample."""
    model, _ = evening_profile()
    block = next(item for item in _blocks() if item.first == 97)
    details = block.details
    suggested = suggestion(
        EVENING,
        model,
        PARAMS,
        START,
        shower_temperature=SHOWER,
        mains_temperature=MAINS,
    )
    assert suggested.next is not None
    workday = suggested.by_type["workday"]
    # The litres the plan asks for are the P90 of the sixteen workdays.
    assert details.source == SOURCE_USAGE
    assert details.days == 16 and details.metered_days == 16
    assert details.liters == pytest.approx(workday.p90)
    assert details.p50_liters == pytest.approx(workday.p50)
    assert block.required_kwh == pytest.approx(details.liters * LITER_KWH)
    # The demand of the block is the window of the forecast, as before.
    forecast = model.forecast(START, PARAMS, hours=36)
    assert block.demand_kwh == forecast.window(
        TOMORROW, TOMORROW + timedelta(hours=3), 0.9
    )
    # One day sets the P90: the second heaviest evening (75 hot litres).
    heavy = (55 + 10 + 10) * KWH_PER_LITER
    assert details.liters == pytest.approx(liters_from_energy(heavy, SHOWER, MAINS))
    assert details.p90_day is not None and details.p90_day.weekday() < 5
    # The weekend has its own, much lower, figures.
    weekend = suggested.by_type["weekend"]
    assert weekend.due == SATURDAY
    assert weekend.p90 == pytest.approx(
        liters_from_energy(5 * KWH_PER_LITER, SHOWER, MAINS)
    )
    assert weekend.p90 < 0.2 * workday.p90


def test_the_guardian_keeps_the_litres_of_the_last_four_weeks() -> None:
    """Workdays and weekends mixed give less than the P90 of the plan."""
    model, _ = evening_profile()
    usage = appointment_usage(
        EVENING,
        model,
        PARAMS,
        START,
        shower_temperature=SHOWER,
        mains_temperature=MAINS,
    )
    block = next(item for item in _blocks() if item.first == 97)
    assert usage.suggested is not None
    assert usage.suggested < block.details.liters - 5


def test_the_suggestion_does_not_follow_the_mode() -> None:
    model, _ = evening_profile()
    auto = next(item for item in _blocks(Mode.AUTO) if item.first == 97).details
    eco = next(item for item in _blocks(Mode.ECO) if item.first == 97).details
    comfort = next(item for item in _blocks(Mode.COMFORT) if item.first == 97).details
    # The breakdown follows the quantile of the mode, like the plan.
    assert eco.liters == pytest.approx(100)  # P50 below the minimum
    assert eco.source == SOURCE_MINIMUM
    assert comfort.liters == pytest.approx(auto.liters * 1.2)
    # P50 and P90 of the block are the same in every mode.
    assert eco.p90_liters == comfort.p90_liters == auto.p90_liters
    suggested = suggestion(
        EVENING,
        model,
        PARAMS,
        START,
        shower_temperature=SHOWER,
        mains_temperature=MAINS,
    )
    assert suggested.next is not None
    assert suggested.next.p90 == pytest.approx(auto.p90_liters)


def test_breakdown_adds_the_margin_after_shortages() -> None:
    details = next(
        item for item in _blocks(margin_liters=8.0) if item.first == 97
    ).details
    plain = next(item for item in _blocks() if item.first == 97).details
    assert details.liters == pytest.approx(plain.liters + 8.0)
    assert details.as_dict()["shortage_margin_liters"] == 8.0
    assert details.as_dict()["liters_source"] == "usage"


# ----------------------------------------------------------------------
# The firm part and the margin
# ----------------------------------------------------------------------

STATS = WindowStats(
    p50=40 * LITER_KWH,
    p90=140 * LITER_KWH,
    days=4,
    totals=tuple(value * LITER_KWH for value in (20, 40, 105, 140)),
    weights=(1.0, 1.0, 1.0, 1.0),
)
COMMON = {
    "quantile": 0.9,
    "factor": 1.0,
    "shower_temperature": SHOWER,
    "mains_temperature": MAINS,
    "reserve_liters": 10.0,
}


def test_firm_part_is_what_the_guardian_asks_for() -> None:
    details = breakdown(
        EVENING, TOMORROW, STATS, guardian_liters=100.0, split=True, **COMMON
    )
    assert details.split
    assert details.liters == pytest.approx(140)
    assert details.firm_liters == pytest.approx(110)  # guardian + reserve
    assert details.optional_liters == pytest.approx(30)
    # One day in four drew more than the firm part.
    assert details.probability == pytest.approx(0.25)
    assert details.firm_kwh == pytest.approx(110 * LITER_KWH)


def test_firm_part_follows_the_guardian_above_the_minimum() -> None:
    """The old P90 above the minimum: the plan never asks for less than it."""
    details = breakdown(
        EVENING, TOMORROW, STATS, guardian_liters=120.0, split=True, **COMMON
    )
    assert details.firm_liters == pytest.approx(130)
    assert details.optional_liters == pytest.approx(10)
    # With the margin after shortages on top, once.
    margin = breakdown(
        EVENING,
        TOMORROW,
        STATS,
        guardian_liters=120.0,
        split=True,
        margin_liters=6.0,
        **COMMON,
    )
    assert margin.firm_liters == pytest.approx(136)
    assert margin.liters == pytest.approx(146)
    assert margin.firm_kwh == pytest.approx(130 * LITER_KWH)  # the plan adds it


def test_firm_part_never_above_what_the_block_asked_for() -> None:
    # The guardian plus the reserve would be more than the P90: no margin.
    details = breakdown(
        EVENING, TOMORROW, STATS, guardian_liters=135.0, split=True, **COMMON
    )
    assert not details.split and details.firm_kwh is None
    assert details.firm_liters == details.liters == pytest.approx(140)
    # The minimum sets the litres: nothing to split, as before.
    large = Appointment("x", "Large", time(19), DAYS7, 150, duration=timedelta(hours=3))
    details = breakdown(
        large, TOMORROW, STATS, guardian_liters=150.0, split=True, **COMMON
    )
    assert not details.split and details.liters == pytest.approx(150)
    assert details.source == SOURCE_MINIMUM


def test_firm_part_never_below_the_p50() -> None:
    small = Appointment("x", "Small", time(19), DAYS7, 10, duration=timedelta(hours=3))
    details = breakdown(
        small, TOMORROW, STATS, guardian_liters=10.0, split=True, **COMMON
    )
    assert details.firm_liters == pytest.approx(40)


def test_eco_has_no_margin_and_off_is_whole() -> None:
    eco = breakdown(
        EVENING,
        TOMORROW,
        STATS,
        guardian_liters=100.0,
        split=True,
        **(COMMON | {"quantile": 0.5}),
    )
    assert not eco.split and eco.liters == pytest.approx(100)
    off = breakdown(EVENING, TOMORROW, STATS, guardian_liters=100.0, **COMMON)
    assert not off.split and off.firm_kwh is None and off.optional_liters == 0


def test_guests_raise_the_minimum() -> None:
    details = breakdown(
        EVENING, TOMORROW, STATS, raised_liters=160.0, guardian_liters=160.0, **COMMON
    )
    assert details.source == SOURCE_GUESTS
    assert details.liters == pytest.approx(160)
    assert details.guests_liters == pytest.approx(60)


def test_block_in_progress_asks_for_the_firm_part_left() -> None:
    remaining = WindowStats(p50=10 * LITER_KWH, p90=60 * LITER_KWH)
    common = COMMON | {"guardian_liters": 100.0, "remaining": remaining}
    whole = breakdown(EVENING, TOMORROW, STATS, **common)
    assert whole.in_progress and whole.minimum_kwh == 0
    assert whole.demand_kwh == pytest.approx(60 * LITER_KWH)  # as before
    # Firm part 110 L, 70 L drawn: 40 L left, not the 60 L of the P90 left.
    split = breakdown(
        EVENING, TOMORROW, STATS, split=True, drawn_kwh=70 * LITER_KWH, **common
    )
    assert split.firm_kwh == pytest.approx(40 * LITER_KWH)
    assert split.demand_kwh == pytest.approx(60 * LITER_KWH)
    # All of it drawn: never below the P50 left.
    spent = breakdown(
        EVENING, TOMORROW, STATS, split=True, drawn_kwh=200 * LITER_KWH, **common
    )
    assert spent.firm_kwh == pytest.approx(10 * LITER_KWH)
    # Hardly anything drawn: never above the demand left.
    fresh = breakdown(EVENING, TOMORROW, STATS, split=True, drawn_kwh=0.0, **common)
    assert fresh.firm_kwh == pytest.approx(60 * LITER_KWH)


# ----------------------------------------------------------------------
# The plan
# ----------------------------------------------------------------------


def test_option_off_is_the_plan_of_before() -> None:
    """Off, the blocks carry no firm part and the plan does not change."""
    blocks, plan = _plan(optional=False)
    assert all(block.firm_kwh is None for block in blocks)
    assert all(block.hard_kwh == block.required_kwh for block in blocks)
    bare = [
        Block(
            block.id,
            block.name,
            block.first,
            block.last,
            block.minimum_kwh,
            block.demand_kwh,
        )
        for block in blocks
    ]
    assert bare == blocks
    # It heats in the dear hour before the appointment, to arrive with the P90.
    tomorrow = TOMORROW.date()
    assert _grid_between(plan, time(18), time(19), tomorrow) > 0.2
    block = plan.blocks[-1]
    assert block.predicted_liters >= block.required_liters - 1
    assert block.firm_liters == 0 and block.optional_left_liters == 0


def test_margin_is_not_bought_in_the_dear_hour() -> None:
    _, off = _plan(optional=False)
    blocks, plan = _plan(optional=True)
    tomorrow = TOMORROW.date()
    assert blocks[-1].firm_kwh == pytest.approx(110 * LITER_KWH)
    assert _grid_between(plan, time(18), time(19), tomorrow) == 0
    block = plan.blocks[-1]
    # The firm part is there; some of the margin is left out, and it says so.
    assert block.firm_liters == pytest.approx(110)
    assert block.predicted_liters >= block.firm_liters - 0.5
    assert block.optional_left_liters > 1
    assert block.optional_reason in ("price", "capacity")
    assert not block.at_risk
    assert block.required_liters == pytest.approx(off.blocks[-1].required_liters)
    # The temperature shown is still the one of all the litres asked for.
    assert block.required_temperature == pytest.approx(
        off.blocks[-1].required_temperature
    )
    assert block.firm_temperature is not None
    assert block.firm_temperature < block.required_temperature
    assert plan.cost < off.cost


def test_margin_is_bought_where_there_is_room_at_a_cheap_hour() -> None:
    """A larger tank holds the margin from the cheap hours: it is bought."""
    _, tight = _plan(optional=True)
    _, roomy = _plan(optional=True, max_temperature=72.0)
    tomorrow = TOMORROW.date()
    assert _grid_between(roomy, time(18), time(19), tomorrow) == 0
    block = roomy.blocks[-1]
    assert block.optional_left_liters < 0.5 * tight.blocks[-1].optional_left_liters
    assert block.predicted_liters > block.firm_liters + 15


def test_margin_left_out_is_not_a_risk() -> None:
    _, plan = _plan(optional=True)
    assert not plan.blocks[-1].at_risk
    assert all(slot.shortfall_kwh == 0 for slot in plan.slots if slot.start >= TOMORROW)


def test_the_guardian_is_content_with_the_firm_part() -> None:
    """A quarter before the block the firm part covers what the guardian asks."""
    blocks, _ = _plan(optional=True)
    details = blocks[-1].details
    guardian = Guardian()
    event = guardian.update(
        TOMORROW - timedelta(minutes=45),
        enabled=True,
        lead=timedelta(minutes=60),
        appointments=[Guarded("t", "Evening", TOMORROW, details.guardian_liters)],
        available_liters=details.firm_liters,
        extra_liters=details.reserve_liters + details.margin_liters,
        full=False,
        can_act=True,
    )
    assert event is None and not guardian.heating


def test_rescue_acts_when_more_than_the_firm_part_is_drawn() -> None:
    """In the block, with the firm part spent and the tank low: the rescue."""
    start = datetime.combine(TODAY, time(19, 30), TZ)
    blocks, plan = _plan(
        optional=True, start=start, temperature=27.0, drawn_kwh=120 * LITER_KWH
    )
    current = next(block for block in blocks if block.first == -1)
    assert current.firm_kwh is not None
    assert current.firm_kwh < current.required_kwh
    assert current.firm_kwh >= current.details.p50_liters * 0  # never negative
    result = next(block for block in plan.blocks if block.start == start)
    assert result.rescue_kwh > 0
    # Hardly drawn and a warm tank: the firm part left is covered, no rescue.
    _, calm = _plan(optional=True, start=start, temperature=50.0, drawn_kwh=0.0)
    assert next(b for b in calm.blocks if b.start == start).rescue_kwh == 0
