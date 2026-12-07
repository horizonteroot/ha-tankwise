"""Controller: orders for the regulator, safeties and degraded rule."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from tankwise_model.control import (
    Action,
    ControlInput,
    Controller,
    CutHold,
    DegradedTarget,
    Due,
    Order,
    Reason,
    degraded_target,
    heating_time,
)

TZ = ZoneInfo("Europe/Berlin")
T0 = datetime(2026, 11, 18, 14, 0, tzinfo=TZ)
MARGIN = timedelta(minutes=2)
CAPACITY = 100 * 0.001163


def _input(minute: float = 0, **changes) -> ControlInput:
    values = {
        "now": T0 + timedelta(minutes=minute),
        "active": True,
        "temperature": 45.0,
        "power": 0.0,
        "manual": False,
        "heater_switch": True,
        "plan_heat": False,
        "degraded": None,
        "max_temperature": 72.0,
        "power_threshold": 50.0,
        "regulator_margin": MARGIN,
    }
    values.update(changes)
    return ControlInput(**values)


def _orders(controller: Controller, data: ControlInput) -> list[Order]:
    return controller.step(data).orders


ON = [Order(Action.MANUAL_ON, Reason.PLAN)]


def test_plan_heating_is_ordered_once_and_released_at_the_end() -> None:
    controller = Controller()
    assert _orders(controller, _input(0)) == []
    assert _orders(controller, _input(1, plan_heat=True)) == ON
    assert controller.owns_manual
    # The order took effect: nothing more while heating.
    assert _orders(controller, _input(2, plan_heat=True, manual=True, power=1500)) == []
    assert _orders(controller, _input(3, plan_heat=False, manual=True, power=1500)) == [
        Order(Action.MANUAL_OFF, Reason.PLAN_DONE)
    ]
    assert not controller.owns_manual


def test_order_is_retried_if_it_did_not_take_effect() -> None:
    controller = Controller()
    assert _orders(controller, _input(0, plan_heat=True)) == ON
    assert _orders(controller, _input(1, plan_heat=True)) == []
    assert _orders(controller, _input(2, plan_heat=True)) == ON


def test_external_order_is_respected_until_the_plan_changes() -> None:
    controller = Controller()
    assert _orders(controller, _input(0, plan_heat=True)) == ON
    assert controller.on_manual_change(T0 + timedelta(seconds=2), True)  # ours
    # An automation switches the manual mode off: not fought.
    assert not controller.on_manual_change(T0 + timedelta(minutes=5), False)
    for minute in range(6, 15):
        assert _orders(controller, _input(minute, plan_heat=True)) == []
    # Next planned heating after a pause: ordered again.
    assert _orders(controller, _input(15)) == []
    assert _orders(controller, _input(30, plan_heat=True)) == ON


def test_external_manual_mode_outside_the_plan_is_left_alone() -> None:
    controller = Controller()
    assert _orders(controller, _input(0)) == []
    controller.on_manual_change(T0 + timedelta(seconds=30), True)
    assert _orders(controller, _input(1, manual=True, power=1500)) == []
    assert not controller.owns_manual


def test_thermostat_cutoff_ends_the_manual_mode_and_latches() -> None:
    controller = Controller()
    _orders(controller, _input(0, plan_heat=True))
    heating = {"plan_heat": True, "manual": True, "temperature": 68.0}
    assert _orders(controller, _input(1, power=1500, **heating)) == []
    assert _orders(controller, _input(2, power=1.6, **heating)) == []
    assert _orders(controller, _input(4, power=1.6, **heating)) == []
    assert _orders(controller, _input(5, power=1.6, **heating)) == [
        Order(Action.MANUAL_OFF, Reason.CUTOFF)
    ]
    # The plan still asks for heat, but the tank is full.
    assert _orders(controller, _input(6, plan_heat=True, temperature=67.0)) == []
    assert _orders(controller, _input(30, plan_heat=True, temperature=66.0)) == []
    # Cooled down 3 °C: heating is allowed again.
    assert _orders(controller, _input(60, plan_heat=True, temperature=64.5)) == ON


def test_safety_maximum_temperature_for_one_minute() -> None:
    controller = Controller()
    _orders(controller, _input(0, plan_heat=True))
    hot = {"plan_heat": True, "manual": True, "power": 1500, "temperature": 73.0}
    assert _orders(controller, _input(1, **hot)) == []
    assert _orders(controller, _input(2, **hot)) == [
        Order(Action.MANUAL_OFF, Reason.MAX_TEMPERATURE)
    ]


def test_safeties_apply_to_external_manual_mode_too() -> None:
    controller = Controller()
    hot = {"manual": True, "power": 1500, "temperature": 73.0}
    assert _orders(controller, _input(0, **hot)) == []
    assert _orders(controller, _input(1, **hot)) == [
        Order(Action.MANUAL_OFF, Reason.MAX_TEMPERATURE)
    ]


def test_more_than_two_hours_in_manual_mode() -> None:
    controller = Controller()
    _orders(controller, _input(0, plan_heat=True))
    heating = {"plan_heat": True, "manual": True, "power": 1500}
    for minute in range(1, 120):
        assert _orders(controller, _input(minute, **heating)) == []
    assert _orders(controller, _input(121, **heating)) == [
        Order(Action.MANUAL_OFF, Reason.TOO_LONG)
    ]
    # Fifteen-minute pause, then the plan may heat again.
    assert _orders(controller, _input(130, plan_heat=True)) == []
    assert _orders(controller, _input(137, plan_heat=True)) == ON


def test_probe_lost_ends_the_manual_mode_and_blocks_heating() -> None:
    controller = Controller()
    _orders(controller, _input(0, plan_heat=True))
    assert _orders(
        controller, _input(1, plan_heat=True, manual=True, power=1500, temperature=None)
    ) == [Order(Action.MANUAL_OFF, Reason.PROBE_LOST)]
    assert _orders(controller, _input(5, plan_heat=True, temperature=None)) == []


def test_mode_without_action_gives_the_regulator_back() -> None:
    controller = Controller()
    _orders(controller, _input(0, plan_heat=True))
    assert _orders(
        controller, _input(1, active=False, manual=True, power=1500, plan_heat=True)
    ) == [Order(Action.MANUAL_OFF, Reason.MODE)]
    # An external manual mode is not touched in shadow mode.
    assert _orders(controller, _input(2, active=False, manual=True)) == []


CUT = "context-of-the-cut"
OTHER = "context-of-something-else"
LOST = {"plan_heat": True, "manual": None, "power": 1500}
# The switch as TankWise's cut left it.
OPEN = {"heater_switch": False, "heater_switch_context": CUT}


def _cut(controller: Controller, *, confirm: bool = True) -> None:
    """TankWise heats, the regulator is lost and the heater switch is cut."""
    _orders(controller, _input(0, plan_heat=True))
    assert _orders(controller, _input(1, **LOST)) == []
    assert _orders(controller, _input(2, **LOST)) == []
    assert _orders(controller, _input(3, **LOST)) == [
        Order(Action.HEATER_OFF, Reason.REGULATOR_LOST)
    ]
    controller.cut_ordered(CUT)
    if confirm:
        assert controller.on_heater_switch(False, CUT)


def test_regulator_lost_while_heating_cuts_the_heater_switch() -> None:
    controller = Controller()
    _cut(controller, confirm=False)
    # The cut is TankWise's own once the switch goes off with its context.
    assert not controller.heater_cut
    assert controller.on_heater_switch(False, CUT)
    assert controller.heater_cut and controller.cut_context == CUT
    assert controller.cuts == [T0 + timedelta(minutes=3)]
    decision = controller.step(_input(4, **LOST, **OPEN))
    assert decision.orders == []
    assert not decision.heater_switch_off and decision.heater_open is None
    # Back: automatic first, then the heater switch.
    assert _orders(controller, _input(10, manual=True, plan_heat=True, **OPEN)) == [
        Order(Action.MANUAL_OFF, Reason.REGULATOR_BACK),
        Order(Action.HEATER_ON, Reason.REGULATOR_BACK),
    ]
    assert not controller.heater_cut and controller.cut_context is None


def test_the_cut_is_ordered_again_while_the_switch_stays_on() -> None:
    controller = Controller()
    _cut(controller, confirm=False)
    assert _orders(controller, _input(4, **LOST)) == [
        Order(Action.HEATER_OFF, Reason.REGULATOR_LOST)
    ]
    assert not controller.heater_cut and controller.cuts == []


def test_regulator_lost_at_rest_is_not_cut_unless_it_heats() -> None:
    controller = Controller()
    assert _orders(controller, _input(0)) == []
    for minute in range(1, 10):
        assert _orders(controller, _input(minute, manual=None)) == []
    assert _orders(controller, _input(10, manual=None, power=1500)) == [
        Order(Action.HEATER_OFF, Reason.REGULATOR_LOST)
    ]


def test_no_cut_in_a_mode_that_does_not_act() -> None:
    controller = Controller()
    _orders(controller, _input(0, plan_heat=True, manual=True, power=1500))
    for minute in range(1, 10):
        lost = _input(minute, active=False, manual=None, power=1500)
        assert _orders(controller, lost) == []
    assert not controller.heater_cut


def test_a_switch_already_open_is_not_cut_nor_marked() -> None:
    """Something else opened the switch within the margin."""
    controller = Controller()
    _orders(controller, _input(0, plan_heat=True))
    assert _orders(controller, _input(1, **LOST)) == []
    assert not controller.on_heater_switch(False, OTHER)
    foreign = {"heater_switch": False, "heater_switch_context": OTHER}
    for minute in (2, 3, 4):
        decision = controller.step(_input(minute, **{**LOST, **foreign}))
        assert decision.orders == []
        assert decision.heater_switch_off and decision.heater_open is None
    assert not controller.heater_cut and controller.cuts == []
    # The regulator is back: the switch is left open.
    decision = controller.step(_input(10, **foreign))
    assert decision.orders == [] and decision.heater_switch_off


def test_a_switch_opened_by_something_else_after_the_order_is_not_marked() -> None:
    controller = Controller()
    _cut(controller, confirm=False)
    assert not controller.on_heater_switch(False, OTHER)
    assert not controller.heater_cut
    # TankWise's own state change, if it came later, would not count either.
    assert not controller.on_heater_switch(None, CUT)
    foreign = {"heater_switch": False, "heater_switch_context": OTHER}
    decision = controller.step(_input(10, **foreign))
    assert decision.orders == [] and decision.heater_switch_off


def test_a_change_by_something_else_after_the_cut_ends_the_mark() -> None:
    controller = Controller()
    _cut(controller)
    # Unavailable and off again, e.g. the relay restarted: not TankWise's.
    assert controller.on_heater_switch(None, OTHER)
    assert not controller.heater_cut
    assert controller.cut_released is CutHold.TOUCHED
    assert not controller.on_heater_switch(False, "one-more")
    foreign = {"heater_switch": False, "heater_switch_context": "one-more"}
    decision = controller.step(_input(10, manual=True, **foreign))
    assert Order(Action.HEATER_ON, Reason.REGULATOR_BACK) not in decision.orders
    assert decision.heater_open is CutHold.TOUCHED
    assert not decision.heater_switch_off
    # Reported until somebody closes the switch.
    assert controller.on_heater_switch(True, OTHER)
    decision = controller.step(_input(11))
    assert decision.heater_open is None and controller.cut_released is None


def test_an_order_by_something_else_after_the_cut_ends_the_mark() -> None:
    """Off ordered on a switch already off: no state change, but not ours."""
    controller = Controller()
    _cut(controller)
    assert not controller.on_heater_switch_order(CUT)  # TankWise's own order
    assert controller.heater_cut
    assert controller.on_heater_switch_order(OTHER)
    assert not controller.heater_cut
    decision = controller.step(_input(10, **OPEN))
    assert decision.orders == [] and decision.heater_open is CutHold.TOUCHED


def test_the_cut_is_not_closed_if_its_last_change_is_not_the_cut() -> None:
    controller = Controller()
    _cut(controller)
    restarted = {"heater_switch": False, "heater_switch_context": "after-restart"}
    decision = controller.step(_input(10, manual=True, **restarted))
    assert decision.orders == [Order(Action.MANUAL_OFF, Reason.REGULATOR_BACK)]
    assert decision.heater_open is CutHold.CONTEXT
    assert not controller.heater_cut
    # Given up for good, also when the context is the cut's again.
    assert _orders(controller, _input(11, **OPEN)) == []


def test_the_cut_waits_for_the_probe_and_the_safety_maximum() -> None:
    controller = Controller()
    _cut(controller)
    decision = controller.step(_input(10, temperature=None, **OPEN))
    assert decision.orders == [] and decision.heater_open is CutHold.PROBE
    decision = controller.step(_input(11, temperature=72.0, **OPEN))
    assert decision.orders == [] and decision.heater_open is CutHold.TOO_HOT
    assert controller.heater_cut
    decision = controller.step(_input(12, temperature=71.9, **OPEN))
    assert decision.orders == [Order(Action.HEATER_ON, Reason.REGULATOR_BACK)]
    assert decision.heater_open is None


def test_safety_cut_on_ends_the_mark_and_blocks_the_manual_mode() -> None:
    controller = Controller()
    _cut(controller)
    decision = controller.step(_input(10, safety_cut=True, **OPEN))
    assert decision.orders == [] and decision.heater_open is CutHold.SAFETY_CUT
    assert not controller.heater_cut
    # Off again: the cut is no longer TankWise's and stays open.
    decision = controller.step(_input(11, plan_heat=True, **OPEN))
    assert Order(Action.HEATER_ON, Reason.REGULATOR_BACK) not in decision.orders
    assert decision.heater_open is CutHold.SAFETY_CUT

    controller = Controller()
    assert _orders(controller, _input(0, plan_heat=True, safety_cut=True)) == []
    assert _orders(controller, _input(1, plan_heat=True, safety_cut=None)) == []
    boost = _input(2, plan_heat=True, boost=True, safety_cut=True)
    assert _orders(controller, boost) == []
    assert _orders(controller, _input(3, plan_heat=True)) == ON
    # It goes on while heating: back to automatic.
    heating = {"plan_heat": True, "manual": True, "power": 1500}
    assert _orders(controller, _input(4, safety_cut=True, **heating)) == [
        Order(Action.MANUAL_OFF, Reason.PLAN_DONE)
    ]


def test_safety_cut_event_ends_the_mark() -> None:
    controller = Controller()
    assert not controller.on_safety_cut()
    _cut(controller)
    assert controller.on_safety_cut()
    assert not controller.heater_cut
    assert controller.cut_released is CutHold.SAFETY_CUT


def test_safety_cut_unknown_keeps_the_mark_but_does_not_close() -> None:
    controller = Controller()
    _cut(controller)
    decision = controller.step(_input(10, safety_cut=None, **OPEN))
    assert decision.orders == []
    assert decision.heater_open is CutHold.SAFETY_UNKNOWN
    assert controller.heater_cut
    assert _orders(controller, _input(11, **OPEN)) == [
        Order(Action.HEATER_ON, Reason.REGULATOR_BACK)
    ]


def test_own_cut_is_closed_in_a_mode_that_does_not_act() -> None:
    """Shadow or off when the regulator returns: TankWise gives back its cut."""
    controller = Controller()
    _cut(controller)
    assert _orders(controller, _input(10, active=False, manual=True, **OPEN)) == [
        Order(Action.MANUAL_OFF, Reason.REGULATOR_BACK),
        Order(Action.HEATER_ON, Reason.REGULATOR_BACK),
    ]
    # Not one that something else touched.
    controller = Controller()
    _cut(controller)
    controller.on_heater_switch_order(OTHER)
    decision = controller.step(_input(10, active=False, **OPEN))
    assert decision.orders == [] and decision.heater_open is CutHold.TOUCHED


def test_heater_cut_survives_a_restart() -> None:
    controller = Controller()
    _cut(controller)
    restored = Controller.from_dict(controller.as_dict())
    assert restored.heater_cut and restored.cut_context == CUT
    assert restored.cuts == controller.cuts
    assert _orders(restored, _input(10, **OPEN)) == [
        Order(Action.HEATER_ON, Reason.REGULATOR_BACK)
    ]
    controller.on_heater_switch_order(OTHER)
    restored = Controller.from_dict(controller.as_dict())
    assert not restored.heater_cut and restored.cut_released is CutHold.TOUCHED


def test_a_cut_stored_without_its_context_is_not_closed() -> None:
    """A cut stored by a version that did not keep the context."""
    restored = Controller.from_dict({"heater_cut": True, "cuts": []})
    assert not restored.heater_cut and restored.cut_released is CutHold.CONTEXT
    decision = restored.step(_input(10, heater_switch=False))
    assert decision.orders == [] and decision.heater_open is CutHold.CONTEXT


def test_repeated_cuts() -> None:
    controller = Controller()
    controller.cuts = [T0 - timedelta(days=8), T0 - timedelta(days=2), T0]
    assert not controller.repeated_cuts(T0)
    controller.cuts.append(T0 + timedelta(hours=1))
    assert controller.repeated_cuts(T0 + timedelta(hours=1))


def test_heater_switch_off_is_reported_not_switched() -> None:
    controller = Controller()
    decision = controller.step(_input(0, heater_switch=False))
    assert decision.heater_switch_off and decision.orders == []


def test_degraded_heating_follows_the_rule() -> None:
    controller = Controller()
    target = DegradedTarget(heat=True, target=60.0, name="Afternoon")
    assert _orders(controller, _input(0, plan_heat=None, degraded=target)) == [
        Order(Action.MANUAL_ON, Reason.DEGRADED)
    ]
    assert controller.degraded == target
    done = replace(target, heat=False)
    assert _orders(
        controller, _input(1, plan_heat=None, degraded=done, manual=True, power=1500)
    ) == [Order(Action.MANUAL_OFF, Reason.DEGRADED_DONE)]


# ----------------------------------------------------------------------
# Degraded rule
# ----------------------------------------------------------------------


def _degraded(now: datetime, temperature: float, dues=(), **changes) -> DegradedTarget:
    values = {
        "use_fallback": not dues,
        "max_temperature": 68.0,
        "heat_capacity": CAPACITY,
        "heater_power_w": 1500.0,
        "capacity_factor": 0.9,
        "heating": False,
    }
    values.update(changes)
    return degraded_target(now, temperature, list(dues), **values)


def test_heating_time() -> None:
    needed = heating_time(
        40.0, 60.0, heat_capacity=CAPACITY, heater_power_w=1500, capacity_factor=0.9
    )
    assert abs(needed.total_seconds() / 3600 - CAPACITY * 20 / (0.9 * 1.5)) < 1e-6
    assert heating_time(
        60, 50, heat_capacity=CAPACITY, heater_power_w=1500, capacity_factor=0.9
    ) == timedelta(0)


def test_degraded_starts_as_early_as_the_power_requires() -> None:
    due = datetime(2026, 11, 18, 17, 0, tzinfo=TZ)
    afternoon_due = Due("Afternoon", due, 62.0)
    # 40 -> 62 °C: 2.56 kWh at 1.35 kW effective = 114 min, x1.25 + 15 = 157 min.
    early = _degraded(datetime(2026, 11, 18, 14, 0, tzinfo=TZ), 40.0, [afternoon_due])
    assert not early.heat
    assert early.target == 62.0
    assert early.start is not None
    assert 156 <= (due - early.start).total_seconds() / 60 <= 158
    on_time = _degraded(early.start, 40.0, [afternoon_due])
    assert on_time.heat and on_time.name == "Afternoon"


def test_degraded_target_is_limited_to_the_cutoff() -> None:
    due = datetime(2026, 11, 18, 17, 0, tzinfo=TZ)
    target = _degraded(
        datetime(2026, 11, 18, 16, 0, tzinfo=TZ), 50.0, [Due("Afternoon", due, 75.0)]
    )
    assert target.heat and target.target == 68.0


def test_degraded_hysteresis() -> None:
    due = datetime(2026, 11, 18, 17, 0, tzinfo=TZ)
    afternoon_due = [Due("Afternoon", due, 60.0)]
    now = datetime(2026, 11, 18, 16, 50, tzinfo=TZ)
    assert not _degraded(now, 59.5, afternoon_due).heat  # not 1 °C below yet
    assert _degraded(now, 59.5, afternoon_due, heating=True).heat  # keeps going
    assert not _degraded(now, 60.0, afternoon_due, heating=True).heat


def test_no_fixed_windows_with_appointments() -> None:
    dawn = datetime(2026, 11, 18, 5, 0, tzinfo=TZ)
    later = Due("Afternoon", datetime(2026, 11, 18, 17, 0, tzinfo=TZ), 55.0)
    assert not _degraded(dawn, 40.0, [later]).heat
    # An appointment whose time is past is not a reason to heat either.
    assert not _degraded(dawn, 40.0, [], use_fallback=False).heat


def test_fixed_windows_without_appointments() -> None:
    dawn = _degraded(datetime(2026, 11, 18, 5, 0, tzinfo=TZ), 40.0)
    assert dawn.heat and dawn.target == 50.0 and dawn.name is None
    assert not _degraded(datetime(2026, 11, 18, 5, 0, tzinfo=TZ), 50.0).heat
    afternoon = _degraded(datetime(2026, 11, 18, 15, 30, tzinfo=TZ), 60.0)
    assert afternoon.heat and afternoon.target == 68.0
    assert not _degraded(datetime(2026, 11, 18, 12, 0, tzinfo=TZ), 30.0).heat


# ----------------------------------------------------------------------
# Boost
# ----------------------------------------------------------------------

BOOST_ON = [Order(Action.MANUAL_ON, Reason.BOOST)]


def test_boost_heats_in_shadow_mode_and_gives_the_regulator_back() -> None:
    controller = Controller()
    assert _orders(controller, _input(0, active=False)) == []
    assert _orders(controller, _input(1, active=False, boost=True)) == BOOST_ON
    heating = {"active": False, "manual": True, "power": 1500}
    assert _orders(controller, _input(2, boost=True, **heating)) == []
    assert _orders(controller, _input(3, **heating)) == [
        Order(Action.MANUAL_OFF, Reason.BOOST_DONE)
    ]


def test_boost_overrides_the_plan_and_the_latch_but_not_the_safeties() -> None:
    controller = Controller()
    controller.full_latch = 66.0
    controller.start_boost()
    assert _orders(controller, _input(0, boost=True, temperature=65.0)) == BOOST_ON
    hot = {"boost": True, "manual": True, "power": 1500, "temperature": 73.0}
    assert _orders(controller, _input(1, **hot)) == []
    assert _orders(controller, _input(2, **hot)) == [
        Order(Action.MANUAL_OFF, Reason.MAX_TEMPERATURE)
    ]


def test_boost_ends_while_the_plan_heats_keeps_heating() -> None:
    controller = Controller()
    assert _orders(controller, _input(0, boost=True)) == BOOST_ON
    heating = {"manual": True, "power": 1500, "plan_heat": True}
    assert _orders(controller, _input(1, boost=True, **heating)) == []
    assert _orders(controller, _input(2, **heating)) == []  # the plan goes on


# ----------------------------------------------------------------------
# Selling the surplus
# ----------------------------------------------------------------------


def test_surplus_is_sold_and_the_output_restored() -> None:
    controller = Controller()
    assert _orders(controller, _input(0, sell_surplus=True, output=True)) == [
        Order(Action.OUTPUT_OFF, Reason.SELL)
    ]
    assert _orders(controller, _input(1, sell_surplus=True, output=False)) == []
    assert _orders(controller, _input(2, output=False)) == [
        Order(Action.OUTPUT_ON, Reason.SELL_DONE)
    ]
    assert _orders(controller, _input(3, output=True)) == []


def test_output_is_switched_on_before_heating() -> None:
    controller = Controller()
    _orders(controller, _input(0, sell_surplus=True, output=True))
    assert _orders(
        controller, _input(1, sell_surplus=True, output=False, plan_heat=True)
    ) == [Order(Action.OUTPUT_ON, Reason.HEAT), *ON]


def test_output_given_back_in_shadow_mode_and_untouched_without_switch() -> None:
    controller = Controller()
    _orders(controller, _input(0, sell_surplus=True, output=True))
    assert _orders(controller, _input(1, active=False, output=False)) == [
        Order(Action.OUTPUT_ON, Reason.MODE)
    ]
    assert _orders(controller, _input(2, sell_surplus=True)) == []  # no switch
    # Shadow mode never sells.
    assert (
        _orders(controller, _input(3, active=False, sell_surplus=True, output=True))
        == []
    )
