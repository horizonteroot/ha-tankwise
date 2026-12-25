"""The tank probe is lost: the estimate and the backup, without Home Assistant."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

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
    FLAP_WINDOW,
    OVERRUN_KWH,
    OVERRUN_TIME,
    RELIABLE_GAP,
    RETURN_STABLE,
    SOURCE_CHEAPEST,
    SOURCE_GUARDIAN,
    SOURCE_PLANNED,
    UNCERTAINTY_UNANCHORED_L,
    Estimate,
    FallbackInput,
    Hold,
    PlannedHeat,
    ProbeFallback,
    Stop,
    gap_only,
    uncertainty_liters,
)
from tankwise_model.tank import (
    REASON_DATA_GAP,
    REASON_FEW_LOSS_WINDOWS,
    REASON_NEVER_CALIBRATED,
    REASON_TANK_RESET,
    ModelStatus,
    TankModel,
)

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


# ----------------------------------------------------------------------
# A model left uncertain by an earlier outage
# ----------------------------------------------------------------------

# The probe came back from a long outage here; the model is uncertain since.
RETURNED = LAST - timedelta(hours=26)
NIGHT = datetime(2026, 12, 23, 2, 5, tzinfo=UTC)


def tank_state(**changes) -> SimpleNamespace:
    """What :func:`gap_only` reads of the tank: uncertain by a gap in the data."""
    values = {
        "available": True,
        "status": ModelStatus.UNCERTAIN,
        "status_reason": REASON_DATA_GAP,
        "calibration_count": 31,
        "last_calibration": RETURNED - timedelta(hours=14),
        "uncertain_since": RETURNED,
    }
    values.update(changes)
    return SimpleNamespace(**values)


def returned(stable: timedelta) -> ProbeFallback:
    """The probe is back from an outage and reliable for ``stable``."""
    fallback = ProbeFallback()
    first = LAST - stable
    fallback.reading(first - 20 * MINUTE, 40.0)
    fallback.lost(first - 5 * MINUTE, calibrated=True)
    fallback.reading(first, 45.0)
    fallback.recovered(
        first, estimate=None, measured_liters=None, measured_temperature=None
    )
    moment = first
    while moment < LAST:
        moment = min(LAST, moment + MINUTE)
        fallback.reading(moment, 47.0)
    return fallback


def test_only_a_gap_in_the_data_after_a_calibration_is_accepted() -> None:
    assert gap_only(tank_state(), losses_learned=True) is True
    # Dates not stored: the calibrations counted are enough.
    assert gap_only(tank_state(last_calibration=None), losses_learned=True) is True


@pytest.mark.parametrize(
    "changes",
    [
        {"status_reason": REASON_NEVER_CALIBRATED},
        {"status_reason": REASON_DATA_GAP, "calibration_count": 0},
        {"status": ModelStatus.LEARNING, "status_reason": REASON_TANK_RESET},
        {"status": ModelStatus.LEARNING, "status_reason": REASON_FEW_LOSS_WINDOWS},
        {"status_reason": "anything_else"},
        {"available": False},
        # A calibration that is later than the gap cannot be: not trusted.
        {"last_calibration": RETURNED + timedelta(hours=1)},
    ],
)
def test_any_other_reason_and_learning_are_not_accepted(changes: dict) -> None:
    assert gap_only(tank_state(**changes), losses_learned=True) is False


def test_without_the_heat_losses_learned_it_is_not_accepted() -> None:
    assert gap_only(tank_state(), losses_learned=False) is False
    assert gap_only(None, losses_learned=True) is False
    # A calibrated model does not come this way.
    calibrated = tank_state(status=ModelStatus.CALIBRATED, status_reason="calibrated")
    assert gap_only(calibrated, losses_learned=True) is False


def test_thirty_stable_minutes_after_an_outage_and_the_backup_acts() -> None:
    fallback = returned(RETURN_STABLE)
    assert fallback.reliable_for() == RETURN_STABLE
    blind = fallback.lost(LAST + 2 * MINUTE, calibrated=False, gap_only=True)
    assert (blind.calibrated, blind.unanchored, blind.unstable) == (True, True, False)
    assert (blind.flaps, blind.energy_kwh) == (0, 0.0)
    decision = step(fallback, NIGHT)
    assert (decision.armed, decision.heat, decision.hold) == (True, True, None)


def test_twenty_nine_stable_minutes_are_not_enough() -> None:
    fallback = returned(RETURN_STABLE - MINUTE)
    blind = fallback.lost(LAST + 2 * MINUTE, calibrated=False, gap_only=True)
    assert (blind.calibrated, blind.unanchored, blind.unstable) == (False, True, True)
    decision = step(fallback, NIGHT)
    assert (decision.armed, decision.heat) == (False, False)
    assert decision.hold is Hold.PROBE_UNSTABLE


def test_other_reasons_stay_not_calibrated_however_stable_the_probe() -> None:
    fallback = returned(timedelta(hours=26))
    blind = fallback.lost(LAST + 2 * MINUTE, calibrated=False, gap_only=False)
    assert (blind.calibrated, blind.unanchored, blind.unstable) == (False, False, False)
    assert step(fallback, NIGHT).hold is Hold.NOT_CALIBRATED


def test_a_calibrated_model_needs_no_stable_time_and_gets_no_margin() -> None:
    fallback = returned(5 * MINUTE)
    blind = fallback.lost(LAST + 40 * MINUTE, calibrated=True, gap_only=False)
    assert (blind.calibrated, blind.unanchored, blind.unstable) == (True, False, False)


def test_an_uncertain_model_adds_a_fixed_margin_to_the_uncertainty() -> None:
    elapsed = timedelta(hours=2)
    plain = uncertainty_liters(elapsed, 30.0, metered=True)
    wider = uncertainty_liters(elapsed, 30.0, metered=True, unanchored=True)
    assert wider - plain == pytest.approx(UNCERTAINTY_UNANCHORED_L)
    assert UNCERTAINTY_UNANCHORED_L == 10.0
    # The same estimate promises that much less water.
    now = LAST + elapsed
    assert estimate(now, 60.0, uncertainty_liters=wider).prudent_liters == (
        pytest.approx(estimate(now, 60.0, uncertainty_liters=plain).prudent_liters - 10)
    )


def test_the_margin_widens_the_budget_but_never_past_the_cut_off() -> None:
    budgets = {}
    for unanchored in (False, True):
        fallback = returned(RETURN_STABLE)
        fallback.lost(LAST + 2 * MINUTE, calibrated=not unanchored, gap_only=unanchored)
        wide = uncertainty_liters(
            NIGHT - LAST, 0.0, metered=True, unanchored=unanchored
        )
        step(fallback, NIGHT, estimate=estimate(NIGHT, 30.0, uncertainty_liters=wide))
        budgets[unanchored] = fallback.blind.budget_kwh
    assert budgets[True] > budgets[False]
    # What takes the estimated tank to its cut-off, plus the overrun.
    assert budgets[True] <= (90.0 - 30.0) * 0.04 + OVERRUN_KWH + 1e-9


def test_the_stable_time_survives_a_restart() -> None:
    fallback = returned(RETURN_STABLE)
    again = ProbeFallback.from_dict(fallback.as_dict())
    assert again.reliable_for() == RETURN_STABLE
    # Back within the time a silent probe is still followed: the same run.
    again.reading(LAST + RELIABLE_GAP, 47.0)
    assert again.reliable_for() == RETURN_STABLE + RELIABLE_GAP
    blind = again.lost(LAST + 12 * MINUTE, calibrated=False, gap_only=True)
    assert blind.calibrated is True


def test_a_long_stop_of_home_assistant_starts_the_count_again() -> None:
    again = ProbeFallback.from_dict(returned(timedelta(hours=5)).as_dict())
    resumed = LAST + RELIABLE_GAP + MINUTE
    again.reading(resumed, 47.0)
    assert again.reliable_for() == timedelta(0)
    blind = again.lost(resumed + 2 * MINUTE, calibrated=False, gap_only=True)
    assert (blind.calibrated, blind.unstable) == (False, True)


def test_a_stable_time_that_was_not_stored_is_not_taken_for_granted() -> None:
    """The store of 0.32.0 has no ``reliable_since``: it counts from now."""
    saved = returned(timedelta(hours=5)).as_dict()
    del saved["reliable_since"]
    again = ProbeFallback.from_dict(saved)
    assert again.reliable_for() is None
    blind = again._outage(LAST + MINUTE, False, True)
    assert (blind.calibrated, blind.unstable) == (False, True)
    again.reading(LAST + MINUTE, 47.0)
    assert again.reliable_for() == timedelta(0)
    for minute in range(2, 32):
        again.reading(LAST + minute * MINUTE, 47.0)
    assert again.reliable_for() == RETURN_STABLE
    # Nothing at all stored: the same.
    assert ProbeFallback().reliable_for() is None


def test_a_probe_that_comes_and_goes_cannot_start_again_this_way() -> None:
    """Within the half hour it is the same outage: its energy and its stop."""
    fallback = returned(RETURN_STABLE)
    fallback.lost(LAST + 2 * MINUTE, calibrated=False, gap_only=True)
    now = heating(fallback)
    step(fallback, now + 20 * MINUTE, heat_kwh=0.5, power=POWER_W)
    fallback.blind.stopped = Stop.BUDGET
    budget = fallback.blind.budget_kwh
    back = now + 30 * MINUTE
    fallback.reading(back, 55.0)
    fallback.recovered(
        back, estimate=None, measured_liters=None, measured_temperature=None
    )
    for minute in range(1, 21):
        fallback.reading(back + minute * MINUTE, 55.0)
    assert RETURN_STABLE >= FLAP_WINDOW

    gone = back + 22 * MINUTE
    blind = fallback.lost(gone, calibrated=False, gap_only=True)
    assert blind.flaps == 1
    assert blind.energy_kwh == pytest.approx(0.5)
    assert blind.budget_kwh == budget
    assert blind.stopped is Stop.BUDGET
    # Still accepted, as the outage it belongs to, and still with its margin.
    assert (blind.calibrated, blind.unanchored, blind.unstable) == (True, True, False)
    decision = step(fallback, gone + MINUTE)
    assert (decision.heat, decision.hold) == (False, Hold.STOPPED)


def test_past_the_half_hour_without_thirty_stable_minutes_nothing_is_heated() -> None:
    """No way between the two: a new outage needs the stable time."""
    fallback = returned(RETURN_STABLE)
    fallback.lost(LAST + 2 * MINUTE, calibrated=False, gap_only=True)
    back = LAST + timedelta(hours=1)
    fallback.reading(back, 55.0)
    fallback.recovered(
        back, estimate=None, measured_liters=None, measured_temperature=None
    )
    for minute in range(1, 26):
        fallback.reading(back + minute * MINUTE, 55.0)
    # Last reading 25 minutes after it came back, given up 10 minutes later.
    blind = fallback.lost(back + 35 * MINUTE, calibrated=False, gap_only=True)
    assert blind.flaps == 0
    assert (blind.calibrated, blind.unstable) == (False, True)


# ----------------------------------------------------------------------
# The probe is back but not trusted yet
# ----------------------------------------------------------------------


def test_one_hot_reading_while_the_probe_is_confirmed_stops_for_good() -> None:
    fallback = lost()
    now = heating(fallback)
    assert fallback.confirm(now + MINUTE, 75.0) is False
    decision = step(fallback, now + MINUTE, power=POWER_W)
    assert decision.heat is False
    assert decision.hold is Hold.STOPPED
    assert fallback.blind.stopped is Stop.PROBE_HOT
    stops = [event for event in decision.events if event.kind == EVENT_STOPPED]
    assert [event.data["reason"] for event in stops] == ["probe_hot"]
    assert EVENT_ENDED in kinds(decision)
    # Lost again, and cooler readings later: not tried again in this outage.
    fallback.lost(now + 2 * MINUTE, calibrated=True)
    assert step(fallback, now + 2 * MINUTE).heat is False
    fallback.confirm(now + 3 * MINUTE, 50.0)
    decision = step(fallback, now + 3 * MINUTE)
    assert (decision.heat, decision.hold) == (False, Hold.STOPPED)


def test_a_hot_reading_that_came_too_soon_counts_too() -> None:
    fallback = lost()
    now = heating(fallback)
    fallback.confirm(now + MINUTE, 60.0)
    fallback.confirm(now + MINUTE + timedelta(seconds=20), 76.0)
    assert step(fallback, now + 2 * MINUTE, power=POWER_W).heat is False
    assert fallback.blind.stopped is Stop.PROBE_HOT


def test_a_hot_reading_before_any_heating_is_latched_without_a_notice() -> None:
    fallback = lost()
    fallback.confirm(LAST + 20 * MINUTE, 75.0)
    decision = step(fallback, LAST + 20 * MINUTE)
    assert (decision.armed, decision.heat, decision.hold) == (
        False,
        False,
        Hold.STOPPED,
    )
    assert EVENT_STOPPED not in kinds(decision)


def test_a_low_reading_while_the_probe_is_confirmed_changes_nothing() -> None:
    """It neither allows a heating nor widens anything."""
    plain, low = lost(), lost()
    now = heating(plain)
    assert heating(low) == now
    for minute in (1, 2):
        moment = now + minute * MINUTE
        low.confirm(moment, 30.0)
        first = step(plain, moment, heat_kwh=0.025, power=POWER_W)
        second = step(low, moment, heat_kwh=0.025, power=POWER_W)
        assert (first.armed, first.heat, first.hold) == (
            second.armed,
            second.heat,
            second.hold,
        )
    assert low.blind.stopped is None
    assert low.blind.budget_kwh == plain.blind.budget_kwh
    assert low.blind.last_temperature == plain.blind.last_temperature == 47.0
    # A backup held by a condition is not released by it either.
    held = lost()
    held.confirm(NIGHT, 30.0)
    assert step(held, NIGHT, max_temperature=47.0).hold is Hold.TOO_HOT


def test_with_the_option_off_a_hot_reading_latches_nothing() -> None:
    fallback = lost()
    fallback.confirm(NIGHT, 80.0)
    decision = step(fallback, NIGHT, enabled=False)
    assert decision.hold is Hold.OPTION_OFF
    assert fallback.blind.stopped is None


# ----------------------------------------------------------------------
# Before the outage: is the backup ready?
# ----------------------------------------------------------------------


def ready(
    fallback: ProbeFallback, *, calibrated: bool = True, gap: bool = False, **changes
):
    values = {
        "now": LAST + MINUTE,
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
        "estimate": None,
        "cutoff_samples": 20,
        "last_cutoff": LAST - timedelta(days=2),
    }
    values.update(changes)
    return fallback.ready(FallbackInput(**values), calibrated=calibrated, gap_only=gap)


def test_ready_with_every_condition_and_nothing_is_changed() -> None:
    fallback = returned(RETURN_STABLE)
    saved = fallback.as_dict()
    # No estimate and no appointment yet: only an outage can tell those.
    assert ready(fallback) is None
    assert ready(fallback, calibrated=False, gap=True) is None
    assert fallback.blind is None
    assert fallback.as_dict() == saved


@pytest.mark.parametrize(
    ("changes", "hold"),
    [
        ({"enabled": False}, Hold.OPTION_OFF),
        ({"acts": False}, Hold.MODE),
        ({"away": True}, Hold.AWAY),
        ({"calibrated": False}, Hold.NOT_CALIBRATED),
        ({"cutoff_samples": 2}, Hold.CUTOFF_NOT_LEARNED),
        ({"last_cutoff": LAST - timedelta(days=15)}, Hold.CUTOFF_OLD),
        ({"max_temperature": 47.0}, Hold.TOO_HOT),
        ({"safety_cut": None}, Hold.SAFETY_CUT),
        ({"manual": None}, Hold.NO_REGULATOR),
        ({"power": None}, Hold.NO_POWER),
    ],
)
def test_not_ready_gives_the_reason_the_backup_would_give(
    changes: dict, hold: Hold
) -> None:
    assert ready(returned(RETURN_STABLE), **changes) is hold


def test_not_ready_while_the_probe_has_not_been_back_for_long_enough() -> None:
    fallback = returned(RETURN_STABLE - MINUTE)
    # Past the half hour in which it would be the earlier outage going on.
    now = LAST + 2 * MINUTE
    assert ready(fallback, calibrated=False, gap=True, now=now) is Hold.PROBE_UNSTABLE
    fallback.reading(LAST + MINUTE, 47.0)
    assert ready(fallback, calibrated=False, gap=True, now=now) is None


def test_not_ready_right_after_an_outage_that_a_limit_stopped() -> None:
    fallback = lost()
    fallback.blind.stopped = Stop.OVERRUN
    back = LAST + timedelta(hours=1)
    fallback.reading(back, 60.0)
    fallback.recovered(
        back, estimate=None, measured_liters=None, measured_temperature=None
    )
    assert ready(fallback, now=back + MINUTE) is Hold.STOPPED
    assert ready(fallback, now=back + FLAP_WINDOW + MINUTE) is None


def test_a_model_gone_uncertain_in_the_earlier_outage_is_not_inherited() -> None:
    """Lost again within the half hour: one outage, but the stable time rules."""
    fallback = lost()
    back = LAST + timedelta(hours=4)
    fallback.reading(back, 50.0)
    fallback.recovered(
        back, estimate=None, measured_liters=None, measured_temperature=None
    )
    for minute in range(1, 21):
        fallback.reading(back + minute * MINUTE, 50.0)
    blind = fallback.lost(back + 21 * MINUTE, calibrated=False, gap_only=True)
    assert blind.flaps == 1
    assert (blind.calibrated, blind.unstable) == (False, True)
    # The model still calibrated, or not fit for any other reason: as before.
    for gap, calibrated in ((False, True), (False, False)):
        other = lost()
        other.reading(back, 50.0)
        other.recovered(
            back, estimate=None, measured_liters=None, measured_temperature=None
        )
        blind = other.lost(back + 3 * MINUTE, calibrated=calibrated, gap_only=gap)
        assert (blind.flaps, blind.calibrated, blind.unstable) == (1, True, False)
