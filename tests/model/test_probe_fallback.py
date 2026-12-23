"""The tank probe is lost: the estimate and the backup, without Home Assistant."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from tankwise_model.guardian import Guarded
from tankwise_model.probe_fallback import (
    COVER_BACKUP,
    COVER_CHECK,
    COVER_COVERED,
    EVENT_APPOINTMENT,
    EVENT_ENDED,
    EVENT_STARTED,
    EVENT_STOPPED,
    FLAP_STABLE,
    OVERRUN_KWH,
    OVERRUN_TIME,
    SOURCE_CHEAPEST,
    SOURCE_GUARDIAN,
    SOURCE_PLANNED,
    Estimate,
    FallbackInput,
    Hold,
    PlannedHeat,
    ProbeFallback,
    Stop,
    uncertainty_liters,
)
from tankwise_model.tank import TankModel

from .simulator import PARAMS as BASE, TankSimulator, drive

# A thermostat that cuts at 65 °C.
PARAMS = replace(BASE, cutoff_temperature=65.0)

# The night of the real case, in UTC: last reading at 00:55, appointment at 05:30.
LAST = datetime(2026, 12, 23, 0, 55, tzinfo=UTC)
DUE = datetime(2026, 12, 23, 5, 30, tzinfo=UTC)
MORNING = Guarded("morning", "Morning", DUE, 55.0)
MINUTE = timedelta(minutes=1)
QUARTER = timedelta(minutes=15)
POWER_W = 1500.0


def estimate(now: datetime, liters: float = 30.0, **changes) -> Estimate:
    """A tank that gains a useful litre every 0.04 kWh, full at 90 L."""
    values = {
        "timestamp": now,
        "since": LAST,
        "liters": liters,
        "uncertainty_liters": uncertainty_liters(now - LAST, 0.0, metered=True),
        "temperature": 40.0 + liters / 4,
        "full_temperature": 65.6,
        "to_cutoff_kwh": max(0.0, (90.0 - liters) * 0.04),
        "kwh_per_liter": 0.04,
    }
    values.update(changes)
    return Estimate(**values)


def step(fallback: ProbeFallback, now: datetime, liters: float = 30.0, **changes):
    values = {
        "now": now,
        "enabled": True,
        "max_time": timedelta(hours=6),
        "min_outage": timedelta(minutes=10),
        "acts": True,
        "away": False,
        "power": 0.0,
        "manual": False,
        "safety_cut": False,
        "max_temperature": 75.0,
        "power_threshold": 50.0,
        "estimate": estimate(now, liters),
        "cutoff_samples": 20,
        "last_cutoff": LAST - timedelta(days=2),
        "appointments": [MORNING],
        "extra_liters": 10.0,
        "lead": timedelta(minutes=45),
        "planned": [
            PlannedHeat(
                datetime(2026, 12, 23, 2, 0, tzinfo=UTC) + index * QUARTER, 0.37
            )
            for index in range(4)
        ],
        "prices": [
            (
                datetime(2026, 12, 23, 0, 0, tzinfo=UTC) + index * QUARTER,
                0.08 if index // 4 == 2 else 0.20,
            )
            for index in range(48)
        ],
        "heater_power_w": POWER_W,
    }
    values.update(changes)
    return fallback.decide(FallbackInput(**values))


def lost(now: datetime = LAST + 2 * MINUTE, temperature: float = 47.0) -> ProbeFallback:
    fallback = ProbeFallback()
    fallback.reading(LAST, temperature)
    fallback.lost(now, calibrated=True)
    return fallback


def kinds(decision) -> list[str]:
    return [event.kind for event in decision.events]


# ----------------------------------------------------------------------
# The estimate
# ----------------------------------------------------------------------


def test_uncertainty_grows_with_time_and_with_the_litres_drawn() -> None:
    hour = timedelta(hours=1)
    assert uncertainty_liters(hour, 0, metered=True) < uncertainty_liters(
        4 * hour, 0, metered=True
    )
    assert uncertainty_liters(hour, 0, metered=True) < uncertainty_liters(
        hour, 40, metered=True
    )
    # Litres taken from the usage profile count more than measured ones.
    assert uncertainty_liters(hour, 40, metered=True) < uncertainty_liters(
        hour, 40, metered=False
    )


def test_prudent_litres_are_the_estimate_less_the_uncertainty() -> None:
    value = estimate(LAST + timedelta(hours=2), 60.0)
    assert value.prudent_liters == pytest.approx(60.0 - value.uncertainty_liters)
    assert value.as_dict()["estimated"] is True
    assert estimate(LAST, 1.0, uncertainty_liters=5.0).prudent_liters == 0.0


def test_heat_for_follows_the_curve_and_stops_at_the_cut_off() -> None:
    # A tank in two layers: the first energy warms the cold one, no litres.
    value = estimate(
        LAST,
        30.0,
        uncertainty_liters=5.0,
        to_cutoff_kwh=3.0,
        heat_curve=((1.0, 30.0), (2.0, 60.0), (3.0, 90.0)),
    )
    assert value.heat_for(20.0) == 0.0
    assert value.heat_for(40.0) == pytest.approx(1.5)  # 45 L with the uncertainty
    assert value.heat_for(500.0) == 3.0


def test_the_copy_follows_the_tank_without_the_probe() -> None:
    """Losses, element energy and the cut-off, with the model itself frozen."""
    model = TankModel()
    sim = TankSimulator(temperature=45.0, cutoff=65.0, noise=0.0, report_manual=True)
    drive(model, sim, 180, params=PARAMS)
    frozen = model.as_dict()
    shadow = model.blind_copy()
    assert shadow is not None
    start = shadow.blind_step(replace(sim.step(), temperature=None), PARAMS)
    assert start is not None
    energy = 0.0
    for index in range(180):
        sample = replace(sim.step(regulator=100 if index < 40 else 0), temperature=None)
        state, heat = shadow.blind_step(sample, PARAMS)
        energy += heat
    assert energy == pytest.approx(40 * 1450 / 60000, abs=0.03)
    assert state.available is True
    assert state.equivalent_temperature == pytest.approx(sim.temperature, abs=1.0)
    # Nothing of it reaches the model.
    assert model.as_dict() == frozen

    # Energy drawn that no meter counts lowers the estimate.
    before = state.equivalent_temperature
    state, _ = shadow.blind_step(
        replace(sim.step(), temperature=None), PARAMS, draw_kwh=1.0
    )
    assert state.equivalent_temperature < before - 5

    curve = shadow.heat_curve(PARAMS)
    assert [point[0] for point in curve] == sorted(point[0] for point in curve)
    assert [point[1] for point in curve] == sorted(point[1] for point in curve)

    # The thermostat cut: full at the learned cut-off, the new start.
    shadow.assume_full(PARAMS)
    state, _ = shadow.blind_step(replace(sim.step(), temperature=None), PARAMS)
    assert state.equivalent_temperature == pytest.approx(
        state.full_temperature, abs=0.2
    )
    assert sum(kwh for kwh, _ in shadow.heat_curve(PARAMS)[-1:]) < 0.01


def test_the_estimate_survives_a_restart_and_is_adopted() -> None:
    model = TankModel()
    sim = TankSimulator(temperature=45.0, cutoff=65.0, noise=0.0, report_manual=True)
    drive(model, sim, 120, params=PARAMS)
    shadow = model.blind_copy()
    for _ in range(60):
        shadow.blind_step(replace(sim.step(regulator=100), temperature=None), PARAMS)
    overlay = shadow.blind_overlay()
    again = model.blind_copy()
    again.apply_blind_overlay(overlay)
    assert again.blind_overlay() == overlay
    with pytest.raises(ValueError):
        again.apply_blind_overlay({})

    # The probe is back: the model starts from the estimate, not from where
    # it was frozen an hour of heating ago.
    cutoffs = len(model.cutoff_samples)
    model.adopt_estimate(overlay)
    back = model.update(sim.step(), PARAMS)
    assert back.available is True
    assert back.equivalent_temperature == pytest.approx(sim.temperature, abs=1.5)
    assert len(model.cutoff_samples) == cutoffs


# ----------------------------------------------------------------------
# The conditions
# ----------------------------------------------------------------------


def test_the_backup_waits_until_the_probe_is_given_up() -> None:
    fallback = lost()
    decision = step(fallback, LAST + 5 * MINUTE)
    assert (decision.armed, decision.heat, decision.hold) == (
        False,
        False,
        Hold.WAITING,
    )
    decision = step(fallback, LAST + 10 * MINUTE)
    assert decision.armed is True
    assert decision.hold is None


@pytest.mark.parametrize(
    ("changes", "hold"),
    [
        ({"enabled": False}, Hold.OPTION_OFF),
        ({"acts": False}, Hold.MODE),
        ({"away": True}, Hold.AWAY),
        ({"cutoff_samples": 2}, Hold.CUTOFF_NOT_LEARNED),
        ({"last_cutoff": None}, Hold.CUTOFF_OLD),
        ({"last_cutoff": LAST - timedelta(days=15)}, Hold.CUTOFF_OLD),
        ({"max_temperature": 47.0}, Hold.TOO_HOT),
        ({"safety_cut": True}, Hold.SAFETY_CUT),
        ({"safety_cut": None}, Hold.SAFETY_CUT),
        ({"manual": None}, Hold.NO_REGULATOR),
        ({"power": None}, Hold.NO_POWER),
        ({"estimate": None}, Hold.NO_ESTIMATE),
        ({"appointments": []}, Hold.NO_APPOINTMENT),
        ({"max_time": timedelta(hours=1)}, Hold.EXPIRED),
    ],
)
def test_each_condition_alone_prevents_the_backup(changes: dict, hold: Hold) -> None:
    fallback = lost()
    decision = step(fallback, datetime(2026, 12, 23, 2, 5, tzinfo=UTC), **changes)
    assert decision.armed is False
    assert decision.heat is False
    assert decision.hold is hold
    # With them all, it heats.
    assert step(lost(), datetime(2026, 12, 23, 2, 5, tzinfo=UTC)).heat is True


def test_model_not_calibrated_before_the_outage_prevents_the_backup() -> None:
    fallback = ProbeFallback()
    fallback.reading(LAST, 47.0)
    fallback.lost(LAST + MINUTE, calibrated=False)
    decision = step(fallback, datetime(2026, 12, 23, 2, 5, tzinfo=UTC))
    assert decision.hold is Hold.NOT_CALIBRATED


def test_only_the_next_appointment_within_the_time_or_just_after() -> None:
    fallback = lost()
    now = LAST + timedelta(minutes=20)
    late = replace(MORNING, start=LAST + timedelta(hours=7, minutes=30))
    assert step(fallback, now, appointments=[late]).hold is Hold.NO_APPOINTMENT
    just_after = replace(MORNING, start=LAST + timedelta(hours=6, minutes=30))
    assert step(fallback, now, appointments=[just_after]).hold is None
    # The heating itself never goes past the longest time.
    past = LAST + timedelta(hours=6, minutes=5)
    decision = step(fallback, past, 10.0, appointments=[just_after])
    assert decision.hold is Hold.EXPIRED


# ----------------------------------------------------------------------
# When it heats
# ----------------------------------------------------------------------


def test_heats_in_the_planned_slots_only_what_is_missing() -> None:
    fallback = lost()
    now = datetime(2026, 12, 23, 1, 30, tzinfo=UTC)
    assert step(fallback, now).heat is False  # the plan heats at 2:00
    now = datetime(2026, 12, 23, 2, 0, tzinfo=UTC)
    decision = step(fallback, now)
    assert decision.heat is True
    [event] = decision.events
    assert event.kind == EVENT_STARTED
    assert event.data["source"] == SOURCE_PLANNED
    assert event.data["name"] == "Morning"
    # Covered: the planned slot is not heated to its end.
    decision = step(fallback, now + 10 * MINUTE, 80.0, heat_kwh=0.25, power=POWER_W)
    assert decision.heat is False
    assert kinds(decision) == [EVENT_ENDED]
    assert fallback.blind.energy_kwh == pytest.approx(0.25)


def test_covered_by_the_estimate_is_not_heated() -> None:
    fallback = lost()
    for minutes in range(10, 240):
        decision = step(fallback, LAST + minutes * MINUTE, 80.0)
        assert decision.heat is False
    assert fallback.blind.energy_kwh == 0.0


def test_more_than_the_plan_goes_to_the_cheapest_slots_that_arrive() -> None:
    """Without planned heatings: the cheap hour, never after the appointment."""
    fallback = lost()
    heated = []
    for minutes in range(10, 280):
        now = LAST + minutes * MINUTE
        if step(fallback, now, 40.0, planned=[], lead=timedelta(0)).heat:
            heated.append(now)
    # 25 L and the uncertainty at 0.04 kWh/L is a little over 1.1 kWh: the
    # last three slots of the cheap hour. The estimate of this test never
    # rises, so the dearer slots nearest to the appointment follow.
    assert heated[0] == datetime(2026, 12, 23, 2, 15, tzinfo=UTC)
    assert all(moment < DUE for moment in heated)
    assert len([moment for moment in heated if moment.hour == 2]) == 45
    assert all(moment.hour >= 4 for moment in heated if moment.hour != 2)
    assert fallback.blind.slot[2] == SOURCE_CHEAPEST


def test_last_check_heats_until_the_prudent_litres_cover() -> None:
    fallback = lost()
    now = DUE - timedelta(minutes=40)
    decision = step(fallback, now, 60.0, planned=[])
    assert decision.heat is True
    assert decision.events[-1].data["source"] == SOURCE_GUARDIAN
    decision = step(fallback, now + 5 * MINUTE, 80.0, planned=[], heat_kwh=0.1)
    assert decision.heat is False
    # The appointment starts: nothing more for it.
    assert step(fallback, DUE, 30.0, planned=[]).hold is Hold.NO_APPOINTMENT


# ----------------------------------------------------------------------
# Limits
# ----------------------------------------------------------------------


def heating(fallback: ProbeFallback) -> datetime:
    now = datetime(2026, 12, 23, 2, 0, tzinfo=UTC)
    assert step(fallback, now).heat is True
    return now


def test_energy_budget_is_what_the_appointment_lacks_plus_a_margin() -> None:
    fallback = lost()
    now = heating(fallback)
    budget = fallback.blind.budget_kwh
    # 35 L missing and the uncertainty then and at the appointment: about 2 kWh.
    assert 1.4 < budget < 2.6
    decision = None
    for minute in range(1, 200):
        # The estimate never moves: the element draws and nothing is gained.
        decision = step(
            fallback, now + minute * MINUTE, heat_kwh=0.025, power=POWER_W, planned=[]
        )
        if decision.hold is Hold.STOPPED:
            break
    assert fallback.blind.stopped is Stop.BUDGET
    assert fallback.blind.energy_kwh == pytest.approx(budget, abs=0.03)
    assert kinds(decision) == [EVENT_STOPPED, EVENT_ENDED]
    assert decision.events[0].data["reason"] == "budget"
    assert decision.events[0].data["notify"] is True
    # Not tried again in this outage, and not told again.
    later = step(fallback, DUE - 30 * MINUTE, planned=[])
    assert (later.heat, later.hold, later.events) == (False, Hold.STOPPED, ())


def lost_budget() -> float:
    fallback = lost()
    heating(fallback)
    return fallback.blind.budget_kwh


def test_never_more_than_what_takes_the_tank_to_its_cut_off() -> None:
    fallback = lost()
    now = datetime(2026, 12, 23, 2, 0, tzinfo=UTC)
    step(fallback, now, estimate=estimate(now, 30.0, to_cutoff_kwh=0.3))
    assert fallback.blind.budget_kwh <= 0.3 + OVERRUN_KWH
    assert fallback.blind.budget_kwh < lost_budget()


def test_past_the_cut_off_and_still_drawing_stops_for_good() -> None:
    fallback = lost()
    now = heating(fallback)
    full = {"to_cutoff_kwh": 0.0}
    decision = None
    for minute in range(1, 40):
        moment = now + minute * MINUTE
        decision = step(
            fallback,
            moment,
            estimate=estimate(moment, 40.0, **full),
            heat_kwh=0.025,
            power=POWER_W,
        )
        if decision.hold is not None:
            break
    assert fallback.blind.stopped is Stop.OVERRUN
    assert OVERRUN_KWH <= fallback.blind.energy_kwh <= OVERRUN_KWH + 0.06
    assert minute <= OVERRUN_TIME / MINUTE + 2
    assert decision.events[0].data["reason"] == "overrun"
    assert step(fallback, now + timedelta(hours=1)).hold is Hold.STOPPED


@pytest.mark.parametrize("to_cutoff", [0.0, 0.2])
def test_an_estimate_at_the_cut_off_does_not_start_a_heating(to_cutoff: float) -> None:
    fallback = lost()
    for minutes in range(60, 270):
        now = LAST + minutes * MINUTE
        decision = step(
            fallback, now, estimate=estimate(now, 40.0, to_cutoff_kwh=to_cutoff)
        )
        assert decision.armed is True
        assert decision.heat is False


def test_thermostat_cut_off_ends_the_heating_without_a_stop() -> None:
    fallback = lost()
    now = heating(fallback)
    fallback.on_cutoff(now + 20 * MINUTE)
    blind = fallback.blind
    assert (blind.cutoffs, blind.heating, blind.stopped) == (1, False, None)
    moment = now + 21 * MINUTE
    decision = step(fallback, moment, estimate=estimate(moment, 90.0))
    assert (decision.heat, decision.hold, decision.events) == (False, None, ())


def test_outlet_probe_above_the_safety_maximum_stops_for_good() -> None:
    fallback = lost()
    now = heating(fallback)
    decision = step(fallback, now + MINUTE, outlet_temperature=76.0, power=POWER_W)
    assert fallback.blind.stopped is Stop.OUTLET_HOT
    assert decision.heat is False
    assert step(fallback, now + 2 * MINUTE, outlet_temperature=50.0).heat is False


@pytest.mark.parametrize(
    ("changes", "stop", "hold"),
    [
        ({"power": None}, "power_lost", Hold.NO_POWER),
        ({"manual": None}, "regulator_lost", Hold.NO_REGULATOR),
        ({"safety_cut": True}, "safety_cut", Hold.SAFETY_CUT),
    ],
)
def test_losing_a_condition_while_heating_stops_and_may_resume(
    changes: dict, stop: str, hold: Hold
) -> None:
    fallback = lost()
    now = heating(fallback)
    decision = step(fallback, now + MINUTE, **changes)
    assert decision.hold is hold
    assert kinds(decision) == [EVENT_STOPPED, EVENT_ENDED]
    assert decision.events[0].data["reason"] == stop
    assert fallback.blind.stopped is None
    # Told once; and when it is back the backup may go on.
    assert step(fallback, now + 2 * MINUTE, **changes).events == ()
    assert step(fallback, now + 3 * MINUTE).heat is True


def test_longest_time_ends_a_heating_in_progress() -> None:
    fallback = lost()
    now = heating(fallback)
    decision = step(fallback, now + MINUTE, max_time=timedelta(hours=1))
    assert decision.hold is Hold.EXPIRED
    assert decision.events[0].data["reason"] == "deadline"


# ----------------------------------------------------------------------
# Notices
# ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("liters", "changes", "cover"),
    [
        (90.0, {}, COVER_COVERED),
        (40.0, {}, COVER_BACKUP),
        (40.0, {"enabled": False}, COVER_CHECK),
        (40.0, {"cutoff_samples": 0}, COVER_CHECK),
        (90.0, {"enabled": False}, COVER_COVERED),
    ],
)
def test_one_notice_two_hours_before_the_appointment(
    liters: float, changes: dict, cover: str
) -> None:
    fallback = lost()
    early = DUE - timedelta(hours=2, minutes=1)
    assert EVENT_APPOINTMENT not in kinds(step(fallback, early, liters, **changes))
    decision = step(fallback, early + MINUTE, liters, **changes)
    [event] = [item for item in decision.events if item.kind == EVENT_APPOINTMENT]
    assert event.data["cover"] == cover
    assert event.data["name"] == "Morning"
    assert event.data["needed"] == 65.0
    for minute in range(2, 120):
        again = step(fallback, early + minute * MINUTE, liters, **changes)
        assert EVENT_APPOINTMENT not in kinds(again)


def test_an_appointment_too_far_for_the_backup_is_told_too() -> None:
    fallback = lost()
    decision = step(fallback, DUE - timedelta(hours=1), max_time=timedelta(hours=1))
    [event] = [item for item in decision.events if item.kind == EVENT_APPOINTMENT]
    assert event.data["cover"] == COVER_CHECK


# ----------------------------------------------------------------------
# The probe comes back, and goes again
# ----------------------------------------------------------------------


def test_several_stable_readings_before_the_probe_is_trusted() -> None:
    fallback = lost()
    now = LAST + timedelta(hours=3)
    assert fallback.confirm(now, 50.0) is False
    assert fallback.confirm(now + timedelta(seconds=20), 50.0) is False  # too soon
    assert fallback.confirm(now + MINUTE, 58.0) is False
    assert fallback.confirm(now + 2 * MINUTE, 58.2) is False  # 50 is still in
    assert fallback.confirm(now + 3 * MINUTE, 58.1) is True
    # Lost again in between: it starts over.
    fallback.lost(now + 4 * MINUTE, calibrated=True)
    assert fallback.confirm(now + 5 * MINUTE, 58.0) is False


def test_report_of_the_outage_compares_the_estimate_with_the_probe() -> None:
    fallback = lost()
    now = heating(fallback)
    step(fallback, now + 30 * MINUTE, 50.0, heat_kwh=0.75, power=POWER_W)
    back = now + timedelta(hours=2)
    report = fallback.recovered(
        back,
        estimate=estimate(back, 62.0, uncertainty_liters=6.0, temperature=57.0),
        measured_liters=58.0,
        measured_temperature=56.2,
    )
    assert fallback.blind is None
    assert fallback.last_report == report
    assert report["estimated_liters"] == 62.0
    assert report["prudent_liters"] == 56.0
    assert report["measured_liters"] == 58.0
    assert report["error_liters"] == 4.0
    assert report["error_temperature"] == 0.8
    assert report["backup_energy_kwh"] == 0.75
    assert report["backup_stopped"] is None


def test_a_probe_that_comes_and_goes_is_one_outage() -> None:
    """Its counters and its stops stand, it does not wait, and is told once."""
    fallback = lost()
    now = heating(fallback)
    step(fallback, now + 20 * MINUTE, heat_kwh=0.5, power=POWER_W)
    notice = step(fallback, DUE - timedelta(hours=2), heat_kwh=0.0)
    assert EVENT_APPOINTMENT in kinds(notice)
    back = DUE - timedelta(minutes=115)
    fallback.recovered(
        back, estimate=None, measured_liters=None, measured_temperature=None
    )
    fallback.reading(back, 50.0)

    gone = back + 3 * MINUTE
    blind = fallback.lost(gone, calibrated=False)
    assert blind.flaps == 1
    assert blind.since == back
    assert blind.energy_kwh == pytest.approx(0.5)
    assert blind.calibrated is True
    decision = step(fallback, gone, 40.0)
    assert decision.hold is not Hold.WAITING
    assert EVENT_APPOINTMENT not in kinds(decision)
    # Trusted only after it has stayed up for a while.
    for minute in range(1, 5):
        assert fallback.confirm(gone + minute * MINUTE, 50.0) is False
    assert fallback.confirm(gone + MINUTE + FLAP_STABLE, 50.0) is True

    # A new outage long after starts from zero.
    fallback.recovered(
        gone + timedelta(minutes=10),
        estimate=None,
        measured_liters=None,
        measured_temperature=None,
    )
    fallback.reading(gone + timedelta(hours=2), 55.0)
    fresh = fallback.lost(gone + timedelta(hours=2, minutes=1), calibrated=True)
    assert (fresh.flaps, fresh.energy_kwh, fresh.notified) == (0, 0.0, [])


def test_the_outage_survives_a_restart() -> None:
    fallback = lost()
    now = heating(fallback)
    step(fallback, now + 20 * MINUTE, heat_kwh=0.5, power=POWER_W, price=0.2)
    saved = fallback.as_dict()
    again = ProbeFallback.from_dict(saved)
    assert again.as_dict() == saved
    blind = again.blind
    assert blind.since == LAST
    assert blind.energy_kwh == pytest.approx(0.5)
    assert blind.cost == pytest.approx(0.1)
    assert blind.heating is True
    assert blind.appointment == ("morning", "Morning", DUE)
    # It goes on with the same budget and without a second start.
    decision = step(again, now + 21 * MINUTE, heat_kwh=0.025, power=POWER_W)
    assert decision.heat is True
    assert decision.events == ()
    assert again.blind.budget_kwh == pytest.approx(fallback.blind.budget_kwh, abs=0.05)
    with pytest.raises(ValueError):
        ProbeFallback.from_dict({"blind": {"since": None}})
