"""0.14.1: hot water meter data that are not valid (by hand or detected)."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from tankwise_model.demand import DayObservation, DemandModel, ShortageMark
from tankwise_model.meter_check import (
    OUTLET_MIN_FLOW,
    MeterCheck,
)
from tankwise_model.replay import (
    ROLE_ENERGY,
    ROLE_HOT_WATER_VOLUME,
    ROLE_POWER,
    ROLE_TEMPERATURE,
    StateChange,
    replay,
)
from tankwise_model.tank import ConsumptionEvent, TankModel, TankParams, TankSample

TZ = ZoneInfo("Europe/Berlin")
START = datetime(2026, 11, 28, 20, 0, tzinfo=TZ)
PARAMS = TankParams(mains_temperature=13.4, cutoff_temperature=68.0)
SHEATH = TankParams(
    mains_temperature=13.4,
    cutoff_temperature=68.0,
    probe_at_top=False,
    probe_volume_below=0.3,
)


class _Feed:
    """Minute samples with a meter: the probe, the power and the litres."""

    def __init__(self, params: TankParams = PARAMS, probe: float = 60.0) -> None:
        self.model = TankModel()
        self.params = params
        self.time = START
        self.volume = 1000.0
        self.probe = probe
        self.power = 0.0
        self.state = self.step()

    def step(self, liters: float = 0.0, **extra):
        self.volume += liters
        state = self.model.update(
            TankSample(
                timestamp=self.time,
                temperature=self.probe,
                power=self.power,
                energy=10.0,
                hot_water_volume=self.volume,
                meter_configured=True,
                **extra,
            ),
            self.params,
        )
        self.time += timedelta(minutes=1)
        self.state = state
        return state

    def run(self, minutes: int, liters: float = 0.0) -> None:
        for _ in range(minutes):
            self.step(liters)


# ---------------------------------------------------------------------------
# Invalidated by hand
# ---------------------------------------------------------------------------


def _event(start: datetime, liters: float) -> ConsumptionEvent:
    return ConsumptionEvent(
        start=start,
        end=start + timedelta(minutes=8),
        energy_kwh=liters * 0.05,
        start_temperature=60.0,
        min_temperature=40.0,
        while_heating=False,
        shortage=True,
        liters=liters,
    )


def test_invalidate_takes_back_what_the_interval_taught() -> None:
    model = TankModel()
    bad_start, bad_end = START, START + timedelta(hours=16)
    before, inside, after = (
        START - timedelta(hours=5),
        START + timedelta(hours=3),
        START + timedelta(hours=20),
    )
    model._consumptions.extend(
        [_event(before, 40.0), _event(inside, 6.0), _event(after, 35.0)]
    )
    model._stratification = [(60.0, 0.5), (61.0, 1.5), (59.0, 0.6)]
    model._stratification_times = [before, inside, after]
    model._outlet_usable_samples = [0.9, 0.5]
    model._outlet_usable_times = [before, inside]
    model._usable_samples = [1.0]
    model._usable_times = [after]
    model._loss_windows = 4
    model._loss_times = [before, after, after, after]
    model._ua = 1.4
    model._tank_since = START - timedelta(days=3)
    # A balance between cut-offs across the interval, and one after it.
    model._balance_samples = [
        {
            "start": (bad_start - timedelta(hours=6)).isoformat(),
            "end": (bad_end + timedelta(hours=6)).isoformat(),
            "ua_w_per_k": 2.0,
        },
        {
            "start": (bad_end + timedelta(hours=7)).isoformat(),
            "end": (bad_end + timedelta(hours=30)).isoformat(),
            "ua_w_per_k": 0.9,
        },
    ]

    summary = model.invalidate_meter(bad_start, bad_end)
    assert summary == {
        "draws": 1,
        "stratification": 1,
        "usable": 0,
        "outlet_usable": 1,
        "outlet_stratification": 0,
        "balance": 1,
        "losses_reset": False,
    }
    assert [item["ua_w_per_k"] for item in model.balance_samples] == [0.9]
    draws = model.consumptions
    assert [draw.meter_invalid for draw in draws] == [False, True, False]
    assert not draws[1].shortage
    assert model.stratification_samples == [(60.0, 0.5), (59.0, 0.6)]
    assert model.outlet_usable_samples == [0.9]
    assert model.ua == 1.4  # no rest window was accepted in the interval
    assert model.meter_invalid == [(bad_start, bad_end)]
    assert model.meter_invalid_at(inside) and not model.meter_invalid_at(after)

    # A rest window inside: the heat losses are learned again.
    model._loss_times.append(inside)
    model._loss_windows += 1
    assert model.invalidate_meter(bad_start, bad_end)["losses_reset"]
    assert model.ua == 1.0
    # Saved and restored, intervals and times included.
    copy = TankModel.from_dict(model.as_dict())
    assert copy.meter_invalid == [(bad_start, bad_end)]
    assert (
        copy.as_dict()["stratification_times"]
        == model.as_dict()["stratification_times"]
    )


def test_untimed_samples_go_unless_the_tank_was_replaced_after() -> None:
    """Samples saved before 0.14.1 have no time: they may be in the interval."""
    bad = (START, START + timedelta(hours=16))
    model = TankModel()
    model._stratification = [(60.0, 0.5)]
    model._outlet_usable_samples = [0.7]
    assert model.invalidate_meter(*bad)["stratification"] == 1
    assert model.outlet_usable_samples == []

    replaced = TankModel()
    replaced._stratification = [(60.0, 0.5)]
    replaced._tank_since = bad[1] + timedelta(hours=1)  # learned after it
    assert replaced.invalidate_meter(*bad)["stratification"] == 0


def test_in_the_interval_the_probe_estimates_and_nothing_is_learned() -> None:
    """Live: inside, the litres do not count; after, they are not counted at once."""
    feed = _Feed()
    feed.model.invalidate_meter(
        START + timedelta(minutes=5), START + timedelta(minutes=40)
    )
    feed.run(10)
    feed.run(8, liters=1.0)  # a shower the meter counts badly, inside
    feed.run(30)
    assert all(not draw.metered for draw in feed.model.consumptions)
    feed.run(5, liters=4.0)  # after the interval: a metered draw of 20 L only
    feed.run(5)
    metered = [draw for draw in feed.model.consumptions if draw.metered]
    assert [draw.liters for draw in metered] == [20.0]


def test_history_import_respects_the_interval() -> None:
    """Replay: the litres inside the interval are not a metered draw."""
    t0 = START
    volume = [StateChange(t0, 1000.0)]
    for minute in range(20, 28):
        volume.append(StateChange(t0 + timedelta(minutes=minute), 1000.0 + minute - 19))
    for minute in range(70, 75):
        volume.append(
            StateChange(t0 + timedelta(minutes=minute), 1008.0 + 4 * (minute - 69))
        )
    series = {
        ROLE_TEMPERATURE: [StateChange(t0, 60.0)],
        ROLE_POWER: [StateChange(t0, 0.0)],
        ROLE_ENERGY: [StateChange(t0, 10.0)],
        ROLE_HOT_WATER_VOLUME: volume,
    }
    bad = [(t0 + timedelta(minutes=10), t0 + timedelta(minutes=40))]
    whole = replay(series, PARAMS, end=t0 + timedelta(minutes=90))
    cleaned = replay(series, PARAMS, end=t0 + timedelta(minutes=90), meter_invalid=bad)
    assert [draw.liters for draw in whole.model.consumptions] == [8.0, 20.0]
    assert [draw.liters for draw in cleaned.model.consumptions if draw.metered] == [
        20.0
    ]
    assert cleaned.model.meter_invalid == bad


def test_demand_forgets_the_days_of_the_interval() -> None:
    demand = DemandModel(TZ)
    for offset in range(4):
        day = date(2026, 11, 26) + timedelta(days=offset)
        demand._observations[day] = DayObservation(day, (0.0,) * 96, True)
    demand.add_mark(
        ShortageMark(START + timedelta(hours=3), START + timedelta(hours=3, minutes=8))
    )
    demand.update(
        datetime(2026, 11, 29, 15, tzinfo=TZ), available=True, occupied=True, draws=[]
    )
    gone = demand.discard(
        START + timedelta(hours=2), datetime(2026, 11, 29, 14, 22, tzinfo=TZ)
    )
    assert gone == [date(2026, 11, 28), date(2026, 11, 29)]
    assert [obs.day for obs in demand.observations] == [
        date(2026, 11, 26),
        date(2026, 11, 27),
    ]
    assert demand.marks == []
    # Today, being covered, is not learned when it ends.
    copy = DemandModel.from_dict(demand.as_dict(), TZ)
    assert copy._coverage[date(2026, 11, 29)].excluded
    for hour in range(16, 48):
        copy.update(
            datetime(2026, 11, 29, 15, tzinfo=TZ) + timedelta(hours=hour - 15),
            available=True,
            occupied=True,
            draws=[],
        )
    assert date(2026, 11, 29) not in [obs.day for obs in copy.observations]


# ---------------------------------------------------------------------------
# Detected
# ---------------------------------------------------------------------------


def _sheath_drop(check: MeterCheck, start: datetime, liters: float) -> datetime:
    """A full charge, then a shower: the sheath probe falls 8 °C."""
    calibration = start
    volume = 2000.0 + start.timestamp() / 1000
    moment = start
    for minute in range(40):
        probe = 66.0 if minute < 20 else 66.0 - (minute - 19) * 0.5
        if 10 <= minute < 30:
            volume += liters / 20
        check.observe(
            TankSample(
                timestamp=moment,
                temperature=probe,
                power=0.0,
                hot_water_volume=volume,
                meter_configured=True,
            ),
            SHEATH,
            calibration,
        )
        moment += timedelta(minutes=1)
    return moment


def test_sheath_probe_drop_with_few_litres_makes_the_meter_suspect() -> None:
    check = MeterCheck()
    _sheath_drop(check, START, liters=6.0)
    assert [item.result for item in check.checks] == ["suspect"]
    assert check.checks[0].expected_l == pytest.approx(30.0)
    assert not check.suspect  # one check is not enough
    _sheath_drop(check, START + timedelta(hours=10), liters=5.0)
    assert check.suspect
    # Repaired: a shower counted well clears it.
    _sheath_drop(check, START + timedelta(hours=20), liters=40.0)
    assert check.checks[-1].result == "healthy"
    assert not check.suspect
    assert MeterCheck.from_dict(check.as_dict()).as_dict() == check.as_dict()


def test_outlet_hot_for_minutes_with_few_litres_is_suspect() -> None:
    def shower(check: MeterCheck, start: datetime, liters: float) -> None:
        volume = 3000.0
        moment = start
        for minute in range(10):
            readings = tuple(
                (moment + timedelta(seconds=second), 55.0 if 1 <= minute < 8 else 30.0)
                for second in range(5, 61, 5)
            )
            if 1 <= minute < 8:
                volume += liters / 7
            check.observe(
                TankSample(
                    timestamp=moment + timedelta(minutes=1),
                    temperature=60.0,
                    power=0.0,
                    hot_water_volume=volume,
                    meter_configured=True,
                    outlet_configured=True,
                    outlet_readings=readings,
                ),
                PARAMS,
                None,
            )
            moment += timedelta(minutes=1)

    check = MeterCheck()
    shower(check, START, liters=3.0)
    [first] = check.checks
    assert first.kind == "outlet"
    assert first.expected_l == pytest.approx(OUTLET_MIN_FLOW * 6.9, abs=0.5)
    assert first.result == "suspect"
    shower(check, START + timedelta(hours=1), liters=4.0)
    assert check.suspect
    shower(check, START + timedelta(hours=2), liters=40.0)
    assert check.checks[-1].result == "healthy" and not check.suspect


def test_a_suspect_meter_lets_the_probe_estimate() -> None:
    """While suspect, litres make no draws; afterwards, not counted at once."""
    feed = _Feed()
    feed.model.meter_check.suspect_since = START
    feed.run(5, liters=4.0)
    feed.run(5)
    assert not any(draw.metered for draw in feed.model.consumptions)
    assert feed.model.meter_ignored_at(feed.time)
    feed.model.meter_check.clear()
    feed.run(3, liters=2.0)
    feed.run(5)
    assert [draw.liters for draw in feed.model.consumptions if draw.metered] == [6.0]


def _outlet(check: MeterCheck, start: datetime, temperature, minutes: int) -> None:
    """The outlet readings every 5 s; the meter does not move."""
    moment = start
    for _ in range(minutes):
        readings = tuple(
            (
                moment + timedelta(seconds=second),
                temperature(moment + timedelta(seconds=second) - start),
            )
            for second in range(5, 61, 5)
        )
        check.observe(
            TankSample(
                timestamp=moment + timedelta(minutes=1),
                temperature=60.0,
                power=0.0,
                hot_water_volume=3000.0,
                meter_configured=True,
                outlet_configured=True,
                outlet_readings=readings,
            ),
            PARAMS,
            None,
        )
        moment += timedelta(minutes=1)


@pytest.mark.parametrize("rate", [0.7, 0.3, 0.15])
def test_outlet_pipe_cooling_without_flow_is_no_flow(rate: float) -> None:
    """After a shower the pipe cools slowly (54 → 47 °C in ~10 min): no check."""
    check = MeterCheck()
    _outlet(
        check,
        START,
        lambda elapsed: 54.0 - rate * elapsed.total_seconds() / 60,
        20,
    )
    assert check.checks == []


def test_outlet_rising_at_the_start_then_steady_is_flow() -> None:
    """Water starts flowing: the outlet rises, then holds; the meter counts 0."""
    check = MeterCheck()
    _outlet(
        check,
        START,
        lambda elapsed: (
            min(55.0, 35.0 + 10.0 * elapsed.total_seconds() / 60)
            if elapsed < timedelta(minutes=8)
            else 30.0  # the tap is closed
        ),
        10,
    )
    [found] = check.checks
    assert found.kind == "outlet" and found.result == "suspect"


def test_outlet_warmed_by_the_heating_is_no_flow() -> None:
    """30/11 04:56: the brass of the outlet warms with the tank during a
    night heating and stays hot after it, with no water flowing."""
    check = MeterCheck()
    moment = START
    for minute in range(45):
        heating = minute < 25
        # Warms with the tank, holds after the heating, then cools (closes).
        outlet = min(52.0, 30.0 + minute) if heating else 52.0
        if minute >= 40:
            outlet = 45.0
        readings = tuple(
            (moment + timedelta(seconds=second), outlet) for second in range(5, 61, 5)
        )
        check.observe(
            TankSample(
                timestamp=moment + timedelta(minutes=1),
                temperature=60.0,
                power=1500.0 if heating else 0.0,
                hot_water_volume=3000.0,
                meter_configured=True,
                outlet_configured=True,
                outlet_readings=readings,
            ),
            PARAMS,
            None,
        )
        moment += timedelta(minutes=1)
    assert check.checks == []


def test_litres_since_the_charge_survive_a_restart() -> None:
    """14/12 21:40: restarted after the showers, "0 L" at the next drop."""
    check = MeterCheck()
    # A full charge and 40 L counted: the probe has not fallen yet.
    volume = 3000.0
    moment = START
    for _ in range(30):
        volume += 40 / 30
        check.observe(
            TankSample(
                timestamp=moment,
                temperature=66.0,
                power=0.0,
                hot_water_volume=volume,
                meter_configured=True,
            ),
            SHEATH,
            START,
        )
        moment += timedelta(minutes=1)
    restored = MeterCheck.from_dict(check.as_dict())
    # After the restart the probe falls, with no more litres.
    for minute in range(20):
        restored.observe(
            TankSample(
                timestamp=moment,
                temperature=66.0 - minute * 0.5,
                power=0.0,
                hot_water_volume=volume,
                meter_configured=True,
            ),
            SHEATH,
            START,
        )
        moment += timedelta(minutes=1)
    [result] = restored.checks
    assert result.result == "healthy"
    assert result.counted_l == pytest.approx(40.0, abs=1.5)


def test_a_store_without_the_charge_is_not_checked() -> None:
    """Updating from 0.22: the litres since the charge are not known."""
    old = MeterCheck.from_dict({"suspect_since": None, "checks": []})
    _sheath_drop(old, START, liters=0.0)
    assert old.checks == []
    # The next full charge is checked as usual.
    _sheath_drop(old, START + timedelta(hours=10), liters=6.0)
    assert [item.result for item in old.checks] == ["suspect"]


def test_a_heating_short_of_the_cutoff_ends_the_check() -> None:
    """A rescue heats part of the tank: the probe falls with a few litres."""
    check = MeterCheck()
    volume = 3000.0
    moment = START

    def sample(probe: float, power: float, liters: float = 0.0) -> None:
        nonlocal volume, moment
        volume += liters
        check.observe(
            TankSample(
                timestamp=moment,
                temperature=probe,
                power=power,
                hot_water_volume=volume,
                meter_configured=True,
            ),
            SHEATH,
            START,
        )
        moment += timedelta(minutes=1)

    for _ in range(30):
        sample(66.0, 0.0)
    for minute in range(40):  # the evening showers: 80 L, counted well
        sample(66.0 if minute < 15 else 30.0, 0.0, 2.0)
    assert [item.result for item in check.checks] == ["healthy"]
    for _ in range(45):  # the rescue, stopped by the plan
        sample(52.0, 1500.0)
    for _ in range(70):
        sample(52.0, 0.0)
    for minute in range(20):  # 6 L more and the probe falls again
        sample(52.0 - minute * 0.5, 0.0, 0.3)
    assert [item.result for item in check.checks] == ["healthy"]
    assert not check.suspect
