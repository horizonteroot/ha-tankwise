"""Atypical days (guests, a party) and the extra demand of the guests mode."""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
import json

import pytest
from tankwise_model.appointments import (
    Appointment,
    AppointmentUsage,
    appointment_requirement,
    appointment_usage,
    energy_from_liters,
    full_tank_liters,
)
from tankwise_model.demand import (
    ATYPICAL_GUESTS,
    ATYPICAL_MANUAL,
    HISTORY_DAYS,
    MIN_READY_DAYS,
    SLOTS_PER_DAY,
    DayTypeMode,
    DemandModel,
    DemandParams,
    DemandStatus,
)
from tankwise_model.guests import (
    MAX_FACTOR,
    Guests,
    Raise,
    appointment_factor,
    default_until,
    extra_energy,
    raised_liters,
)
from tankwise_model.planning import Mode, appointment_blocks

from .household import TZ, feed, household, shower

FIRST = date(2026, 10, 5)  # a Monday
PARAMS = DemandParams(mode=DayTypeMode.ALL)
DAYS = 28
# A weekend with guests: far more showers than any other day.
PARTY = (FIRST + timedelta(days=19), FIRST + timedelta(days=20))


def _at(day: date, hh: int, mm: int = 0) -> datetime:
    return datetime.combine(day, time(hh, mm), TZ)


def _draws(party: bool) -> list:
    draws = list(household(FIRST, DAYS))
    if party:
        for day in PARTY:
            draws += [shower(_at(day, hour, 10), 2.5) for hour in (9, 11, 13, 19, 21)]
    return sorted(draws, key=lambda draw: draw.start)


def _model(party: bool) -> tuple[DemandModel, datetime]:
    model = DemandModel(TZ)
    now = feed(model, FIRST, DAYS, _draws(party))
    return model, now


def _totals(model: DemandModel, now: datetime) -> tuple[float, float]:
    return model.day_totals(now.date(), now, PARAMS, None)


# ---------------------------------------------------------------------------
# Atypical days
# ---------------------------------------------------------------------------


def test_an_atypical_day_is_left_out_of_the_profile() -> None:
    usual, now = _model(party=False)
    model, _ = _model(party=True)
    # The two days with guests pull the P90 of the day up.
    assert _totals(model, now)[1] > _totals(usual, now)[1] * 1.2

    for day in PARTY:
        assert model.mark_atypical(day)
    assert model.atypical_days == list(PARTY)
    assert len(model.observations) == DAYS - 2
    assert len(model.all_observations) == DAYS
    assert all(obs.day not in PARTY for obs in model.observations)

    # Without them the profile is the one of a household that had no guests,
    # but for the two days it no longer counts.
    p50, p90 = _totals(model, now)
    assert p90 < _totals(usual, now)[1] * 1.05
    assert p50 == pytest.approx(_totals(usual, now)[0], rel=0.05)


def test_marking_is_retroactive_and_reversible() -> None:
    model, now = _model(party=True)
    before = _totals(model, now)
    forecast = model.forecast(now, PARAMS).total(0.9)

    assert model.mark_atypical(PARTY[0])
    assert model.mark_atypical(PARTY[1])
    assert not model.mark_atypical(PARTY[1])  # already marked
    assert _totals(model, now)[1] < before[1]
    assert model.forecast(now, PARAMS).total(0.9) < forecast

    # Unmarked, the days count again: nothing was thrown away.
    assert model.unmark_atypical(PARTY[0])
    assert model.unmark_atypical(PARTY[1])
    assert not model.unmark_atypical(PARTY[1])
    assert _totals(model, now) == before
    assert model.forecast(now, PARAMS).total(0.9) == forecast


def test_atypical_days_do_not_count_as_learned_days() -> None:
    model = DemandModel(TZ)
    feed(model, FIRST, MIN_READY_DAYS, household(FIRST, MIN_READY_DAYS))
    assert model.status() is DemandStatus.READY
    model.mark_atypical(FIRST)
    assert model.status() is DemandStatus.LEARNING
    model.unmark_atypical(FIRST)
    assert model.status() is DemandStatus.READY


def test_a_day_can_be_marked_before_it_is_observed() -> None:
    model = DemandModel(TZ)
    day = FIRST + timedelta(days=5)
    model.mark_atypical(day, ATYPICAL_GUESTS)
    feed(model, FIRST, 10, household(FIRST, 10))
    assert day not in [obs.day for obs in model.observations]
    assert day in [obs.day for obs in model.all_observations]
    assert model.atypical == {day: ATYPICAL_GUESTS}


def test_atypical_days_are_left_out_of_the_appointment_litres() -> None:
    evening = Appointment(
        "e", "Evening", time(19), frozenset({"sat", "sun"}), 40, timedelta(hours=1)
    )
    common = {"shower_temperature": 40.0, "mains_temperature": 15.0}
    usual, now = _model(party=False)
    model, _ = _model(party=True)
    with_guests = appointment_usage(evening, model, PARAMS, now, **common)
    plain = appointment_usage(evening, usual, PARAMS, now, **common)
    assert with_guests.p90 > plain.p90 + 20  # the showers of 19:10

    for day in PARTY:
        model.mark_atypical(day)
    marked = appointment_usage(evening, model, PARAMS, now, **common)
    assert marked.days == with_guests.days - 2
    # Back to what the usual weekends give (two of them fewer).
    assert marked.p90 <= plain.p90
    assert marked.p90 < with_guests.p90 - 20


def test_a_shortage_of_an_atypical_day_does_not_raise_the_forecast() -> None:
    model, now = _model(party=False)
    yesterday = now.date()
    model.update(
        now,
        available=True,
        occupied=True,
        draws=[shower(_at(yesterday, 6, 30), 1.4, shortage=True)],
    )
    assert len(model.marks) == 1
    later = now + timedelta(hours=1)
    assert max(model.slot_factors(later)) > 1.0
    model.mark_atypical(yesterday)
    assert model.slot_factors(later) == [1.0] * SLOTS_PER_DAY
    model.unmark_atypical(yesterday)
    assert max(model.slot_factors(later)) > 1.0


def test_atypical_days_round_trip_and_old_stores() -> None:
    model, now = _model(party=True)
    plain = json.loads(json.dumps(model.as_dict()))
    # A model without marks saves what 0.25 saved, and the other way round.
    assert "atypical" not in plain
    assert DemandModel.from_dict(plain, TZ).atypical_days == []

    model.mark_atypical(PARTY[0])
    model.mark_atypical(PARTY[1], ATYPICAL_GUESTS)
    data = json.loads(json.dumps(model.as_dict()))
    assert data["atypical"] == {
        PARTY[0].isoformat(): ATYPICAL_MANUAL,
        PARTY[1].isoformat(): ATYPICAL_GUESTS,
    }
    # The observations of the marked days are still saved.
    assert len(data["observations"]) == DAYS
    again = DemandModel.from_dict(data, TZ)
    assert again.atypical == model.atypical
    assert _totals(again, now) == pytest.approx(_totals(model, now))
    assert again.as_dict() == model.as_dict()


def test_invalid_atypical_days_are_rejected() -> None:
    model, _ = _model(party=False)
    data = model.as_dict()
    data["atypical"] = {"not a day": "manual"}
    with pytest.raises(ValueError, match="invalid demand data"):
        DemandModel.from_dict(data, TZ)


def test_marks_expire_with_the_history_window() -> None:
    model = DemandModel(TZ)
    old = FIRST - timedelta(days=HISTORY_DAYS)
    model.mark_atypical(old)
    model.mark_atypical(FIRST + timedelta(days=2))
    feed(model, FIRST, 5, household(FIRST, 5))
    assert model.atypical_days == [FIRST + timedelta(days=2)]


def test_merge_keeps_the_marks_of_both() -> None:
    model, _ = _model(party=True)
    model.mark_atypical(PARTY[0])
    rebuilt, _ = _model(party=True)
    rebuilt.mark_atypical(PARTY[1], ATYPICAL_GUESTS)
    rebuilt.merge(model)
    assert rebuilt.atypical == {
        PARTY[0]: ATYPICAL_MANUAL,
        PARTY[1]: ATYPICAL_GUESTS,
    }


# ---------------------------------------------------------------------------
# Extra demand (guests) in the forecast
# ---------------------------------------------------------------------------


def test_extra_demand_is_added_to_each_day_with_the_shape_of_the_day() -> None:
    model, now = _model(party=False)
    day = now.date() + timedelta(days=1)
    start, end = _at(day, 0), _at(day + timedelta(days=1), 0)
    plain = model.forecast(start, PARAMS, hours=24)
    raised = model.forecast(start, PARAMS, hours=24, extra_day_kwh=3.0)
    for quantile in (0.5, 0.9):
        assert raised.window(start, end, quantile) == pytest.approx(
            plain.window(start, end, quantile) + 3.0
        )
    # Spread as the usual day: nothing where nobody uses water, and each slot
    # in proportion.
    extras = [
        after.p50 - before.p50
        for before, after in zip(plain.slots, raised.slots, strict=True)
    ]
    assert sum(extras) == pytest.approx(3.0)
    assert all(extra >= 0 for extra in extras)
    assert all(
        extra == 0
        for before, extra in zip(plain.slots, extras, strict=True)
        if before.p50 == 0 and before.p90 == 0
    )
    # The usual profile itself is not touched.
    assert model.day_totals(day, start, PARAMS, None) == pytest.approx(
        (plain.window(start, end, 0.5), plain.window(start, end, 0.9)), rel=1e-6
    )


def test_extra_demand_ends_with_the_guests() -> None:
    model, now = _model(party=False)
    day = now.date() + timedelta(days=1)
    start = _at(day, 0)
    plain = model.forecast(start, PARAMS, hours=36)
    until = _at(day, 23, 59)
    raised = model.forecast(
        start, PARAMS, hours=36, extra_day_kwh=3.0, extra_until=until
    )
    for before, after in zip(plain.slots, raised.slots, strict=True):
        if after.start >= until.astimezone(UTC):
            assert after.p50 == before.p50
            assert after.p90 == before.p90
    assert raised.total(0.5) == pytest.approx(plain.total(0.5) + 3.0, abs=0.05)


def test_extra_demand_without_a_profile_is_spread_over_the_day() -> None:
    model = DemandModel(TZ)
    start = _at(FIRST, 0)
    forecast = model.forecast(start, PARAMS, hours=24, extra_day_kwh=2.0)
    assert forecast.total(0.5) == pytest.approx(2.0)
    assert forecast.total(0.9) == pytest.approx(2.0)
    hours = {slot.start.astimezone(TZ).hour for slot in forecast.slots if slot.p50 > 0}
    assert hours == set(range(7, 23))


def test_no_extra_demand_in_an_empty_home() -> None:
    model, now = _model(party=False)
    forecast = model.forecast(now, PARAMS, occupied=False, extra_day_kwh=3.0)
    assert forecast.total(0.9) == 0


# ---------------------------------------------------------------------------
# The guests mode
# ---------------------------------------------------------------------------


def test_guests_end_at_2359_of_the_next_day_by_default() -> None:
    now = _at(date(2026, 12, 19), 17, 40)
    assert default_until(now, TZ) == _at(date(2026, 12, 20), 23, 59)
    guests = Guests()
    guests.turn_on(now.astimezone(UTC), TZ)
    assert guests.enabled
    assert guests.until == _at(date(2026, 12, 20), 23, 59)
    assert not guests.expire(_at(date(2026, 12, 20), 23, 58))
    assert guests.enabled
    assert guests.expire(_at(date(2026, 12, 20), 23, 59))
    assert not guests.enabled
    assert guests.until is None
    assert not guests.expire(_at(date(2026, 12, 21), 0))


def test_guests_keep_an_end_set_before_and_replace_a_past_one() -> None:
    now = _at(date(2026, 12, 19), 17, 40)
    later = _at(date(2026, 12, 27), 12)
    guests = Guests(until=later)
    guests.turn_on(now, TZ)
    assert guests.until == later

    guests = Guests(until=_at(date(2026, 12, 1), 12))
    guests.turn_on(now, TZ)
    assert guests.until == _at(date(2026, 12, 20), 23, 59)


def test_guests_round_trip() -> None:
    guests = Guests(enabled=True, until=_at(date(2026, 12, 20), 23, 59))
    again = Guests.from_dict(json.loads(json.dumps(guests.as_dict())))
    assert again == guests
    assert Guests.from_dict({}) == Guests()
    with pytest.raises(ValueError, match="invalid guests data"):
        Guests.from_dict({"until": "tomorrow"})


def test_extra_energy_of_the_extra_people() -> None:
    # Two people, 40 L each at 40 °C from mains at 15 °C.
    assert extra_energy(2, 40, 40, 15) == pytest.approx(energy_from_liters(80, 40, 15))
    assert extra_energy(2, 40, 40, 15) == pytest.approx(2.32, abs=0.01)
    assert extra_energy(0, 40, 40, 15) == 0
    assert extra_energy(2, 0, 40, 15) == 0


def test_appointments_rise_as_the_day_does() -> None:
    assert appointment_factor(2.0, 4.0) == pytest.approx(1.5)
    assert appointment_factor(0.0, 4.0) == 1.0
    assert appointment_factor(2.0, 0.0) == 1.0  # no profile to compare with
    assert appointment_factor(50.0, 1.0) == MAX_FACTOR
    assert raised_liters(40, 1.5, 100) == pytest.approx(60)
    assert raised_liters(40, 3.0, 100) == 100  # a full tank
    assert raised_liters(120, 1.5, 100) == 120  # never below what it asked
    assert raised_liters(40, 1.0, 100) == 40


def test_requirement_with_guests_is_capped_at_a_full_tank() -> None:
    block = Appointment(
        "t", "Afternoon", time(17), frozenset({"mon"}), 40, duration=timedelta(hours=3)
    )
    common = {
        "volume_l": 100,
        "comfort_temperature": 38.0,
        "shower_temperature": 40.0,
        "mains_temperature": 13.7,
        "usable_factor": 1.0,
        "max_temperature": 68.0,
    }
    capacity = full_tank_liters(**common)
    assert capacity == pytest.approx(100 * 30 / 26.3)

    usage = AppointmentUsage(60, 70, 9)
    plain = appointment_requirement(block, usage, **common)
    assert plain.liters == 70
    raised = appointment_requirement(block, usage, **common, guests_factor=1.5)
    assert raised.liters == pytest.approx(105)
    assert raised.temperature > plain.temperature
    assert raised.feasible
    # Beyond a full tank it stops there, and stays feasible.
    capped = appointment_requirement(block, usage, **common, guests_factor=3.0)
    assert capped.liters == pytest.approx(capacity)
    assert capped.feasible
    # Without measurements the minimum litres rise the same way.
    minimum = appointment_requirement(block, None, **common, guests_factor=1.5)
    assert minimum.liters == pytest.approx(60)


# ---------------------------------------------------------------------------
# Only inside the period of the guests
# ---------------------------------------------------------------------------

SATURDAY = date(2026, 12, 19)
SUNDAY_NIGHT = datetime.combine(date(2026, 12, 20), time(23, 59), TZ)
EVERY_DAY = frozenset({"mon", "tue", "wed", "thu", "fri", "sat", "sun"})
MORNING = Appointment("m", "Morning", time(6, 30), EVERY_DAY, 55)
AFTERNOON = Appointment(
    "a", "Afternoon", time(19), EVERY_DAY, 150, duration=timedelta(hours=3)
)


def test_raise_applies_to_the_appointments_that_start_before_the_end() -> None:
    guests = Raise(1.62, 160.0, SUNDAY_NIGHT)
    sunday, monday = date(2026, 12, 20), date(2026, 12, 21)
    assert guests.factor_at(_at(sunday, 19)) == 1.62
    assert guests.liters(150, _at(sunday, 19)) == 160  # a full tank
    assert guests.liters(55, _at(sunday, 6, 30)) == pytest.approx(89.1)
    # Monday at 06:30 the guests have left: what the appointment asks for.
    assert guests.factor_at(_at(monday, 6, 30)) == 1.0
    assert guests.liters(55, _at(monday, 6, 30)) == 55
    assert guests.factor_at(SUNDAY_NIGHT) == 1.0  # at the end itself
    assert guests.factor_at(None) == 1.0  # no next start
    # Without an end every appointment is raised; without guests, none.
    assert Raise(1.62, 160.0).liters(55, _at(monday, 6, 30)) == pytest.approx(89.1)
    assert Raise().liters(55, _at(sunday, 6, 30)) == 55


def _blocks(guests: Raise | None) -> dict[str, float]:
    """Minimum litres of each block of the 48 h from Saturday 18:45."""
    start = _at(SATURDAY, 18, 45)
    blocks = appointment_blocks(
        [MORNING, AFTERNOON],
        start=start,
        slots=48 * 4,
        tz=TZ,
        forecast=DemandModel(TZ).forecast(start, PARAMS, hours=48),
        workdays={},
        mode=Mode.AUTO,
        shower_temperature=40,
        mains_temperature=15,
        guests=guests,
    )
    return {
        block.id.split("@")[1][:16]: round(
            block.minimum_kwh / energy_from_liters(1, 40, 15), 1
        )
        for block in blocks
    }


def test_blocks_after_the_guests_leave_are_not_raised() -> None:
    """The plan of 19/12 at 18:47: guests until Sunday 20/12 at 23:59."""
    usual = _blocks(None)
    assert usual == {
        "2026-12-19T19:00": 150,
        "2026-12-20T06:30": 55,
        "2026-12-20T19:00": 150,
        "2026-12-21T06:30": 55,
    }
    raised = _blocks(Raise(1.62, 160.0, SUNDAY_NIGHT))
    assert raised == {
        "2026-12-19T19:00": 160,
        "2026-12-20T06:30": 89.1,
        "2026-12-20T19:00": 160,
        # Monday: after the end of the guests mode.
        "2026-12-21T06:30": 55,
    }
    # Once the mode is off the blocks after its end are what they were.
    assert raised["2026-12-21T06:30"] == usual["2026-12-21T06:30"]


def test_no_extra_demand_in_the_slots_after_the_end() -> None:
    model, _ = _model(party=False)
    start = _at(SATURDAY, 18, 45)
    plain = model.forecast(start, PARAMS, hours=48)
    raised = model.forecast(
        start, PARAMS, hours=48, extra_day_kwh=3.3, extra_until=SUNDAY_NIGHT
    )
    extras = [
        (after.start.astimezone(TZ), after.p50 - before.p50, after.p90 - before.p90)
        for before, after in zip(plain.slots, raised.slots, strict=True)
    ]
    assert all(p50 == pytest.approx(p90, abs=1e-9) for _, p50, p90 in extras)
    after_end = [p50 for start, p50, _ in extras if start >= SUNDAY_NIGHT]
    assert after_end and all(extra == 0 for extra in after_end)
    # Monday morning and Monday afternoon are the usual ones.
    monday = date(2026, 12, 21)
    for hours in ((6, 8), (17, 18)):
        window = (_at(monday, hours[0]), _at(monday, hours[1]))
        assert plain.window(*window, 0.9) > 0
        assert raised.window(*window, 0.9) == plain.window(*window, 0.9)
    # Each day with guests gets its extra demand whole: what is left of
    # Saturday from 18:45, and all of Sunday.
    sunday = [p50 for start, p50, _ in extras if start.date() == date(2026, 12, 20)]
    assert sum(sunday) == pytest.approx(3.3)
    saturday = [p50 for start, p50, _ in extras if start.date() == SATURDAY]
    assert 0 < sum(saturday) < 3.3
    assert all(extra >= 0 for _, extra, _ in extras)
