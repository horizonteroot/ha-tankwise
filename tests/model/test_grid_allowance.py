"""Grid allowance: a planned grid heating with the regulator in automatic."""

from __future__ import annotations

from tankwise_model.control import (
    Action,
    Controller,
    DegradedTarget,
    Order,
    Reason,
)

from .test_control import ON, T0, _input, _orders

ORIGINAL = -50.0  # the diverter aims at 50 W of export
HEAT = {"plan_heat": True, "grid_allowance": 730.0}


def _set(value: float) -> Order:
    return Order(Action.GRID_TARGET, Reason.ALLOWANCE, value)


RESTORE = Order(Action.GRID_TARGET_RESTORE, Reason.ALLOWANCE_DONE, ORIGINAL)


def test_the_heating_runs_in_automatic_with_the_target_raised() -> None:
    controller = Controller()
    assert _orders(controller, _input(0, grid_target=ORIGINAL)) == []
    # 1600 W of heater less 870 W of expected surplus: 730 W may be imported.
    assert _orders(controller, _input(1, **HEAT, grid_target=ORIGINAL)) == [_set(730)]
    assert controller.allowing == 730
    assert controller.grid_target_original == ORIGINAL
    assert not controller.owns_manual and not controller.desired
    # Nothing more while it lasts.
    for minute in range(2, 30):
        assert _orders(controller, _input(minute, **HEAT, grid_target=730.0)) == []
    # The heating is over: the original target, until the regulator shows it.
    assert _orders(controller, _input(30, grid_target=730.0)) == [RESTORE]
    assert _orders(controller, _input(31, grid_target=730.0)) == [RESTORE]
    assert _orders(controller, _input(32, grid_target=ORIGINAL)) == []
    assert controller.grid_target_original is None
    assert _orders(controller, _input(33, grid_target=ORIGINAL)) == []


def test_the_target_follows_the_allowance_in_steps() -> None:
    controller = Controller()
    _orders(controller, _input(0, **HEAT, grid_target=ORIGINAL))
    # A new plan expects a little more sun: not worth an order.
    step = _input(1, plan_heat=True, grid_allowance=700.0, grid_target=730.0)
    assert _orders(controller, step) == []
    # ... and then much less: the allowance goes up, the original is kept.
    step = _input(2, plan_heat=True, grid_allowance=1100.0, grid_target=730.0)
    assert _orders(controller, step) == [_set(1100)]
    assert controller.grid_target_original == ORIGINAL


def test_the_surplus_covers_the_heating_and_the_target_is_left_alone() -> None:
    controller = Controller()
    step = _input(0, plan_heat=True, grid_allowance=0.0, grid_target=ORIGINAL)
    assert _orders(controller, step) == []  # automatic, no manual mode
    assert controller.allowing == 0 and controller.grid_target_original is None


def test_a_restart_in_the_middle_gives_the_target_back() -> None:
    controller = Controller()
    _orders(controller, _input(0, **HEAT, grid_target=ORIGINAL))
    restored = Controller.from_dict(controller.as_dict())
    assert restored.grid_target_original == ORIGINAL
    # After the restart there is no heating any more (or no plan yet).
    assert _orders(restored, _input(1, grid_target=730.0)) == [RESTORE]
    # Still in the heating: it goes on, and the original is not lost.
    again = Controller.from_dict(controller.as_dict())
    assert _orders(again, _input(1, **HEAT, grid_target=730.0)) == [_set(730)]
    assert again.grid_target_original == ORIGINAL
    assert _orders(again, _input(2, grid_target=730.0)) == [RESTORE]


def test_a_store_from_before_the_allowance_has_nothing_to_give_back() -> None:
    saved = Controller().as_dict()
    del saved["grid_target_original"]  # 0.28.0 and earlier
    restored = Controller.from_dict(saved)
    assert restored.grid_target_original is None
    assert _orders(restored, _input(0, grid_target=730.0)) == []


def test_without_the_entity_or_the_allowance_it_is_manual_mode() -> None:
    controller = Controller()
    assert _orders(controller, _input(0, plan_heat=True)) == ON
    controller = Controller()
    # An allowance without a readable target (the entity is unavailable).
    assert _orders(controller, _input(0, **HEAT)) == ON


def test_boost_guardian_and_degraded_rule_heat_at_full_power() -> None:
    controller = Controller()
    step = _input(0, **HEAT, grid_target=ORIGINAL, boost=True)
    assert _orders(controller, step) == [Order(Action.MANUAL_ON, Reason.BOOST)]
    controller = Controller()
    step = _input(0, **HEAT, grid_target=ORIGINAL, guardian=True)
    assert _orders(controller, step) == [Order(Action.MANUAL_ON, Reason.GUARDIAN)]
    controller = Controller()
    target = DegradedTarget(heat=True, target=50.0, due=T0)
    step = _input(
        0, plan_heat=None, degraded=target, grid_allowance=730.0, grid_target=ORIGINAL
    )
    assert _orders(controller, step) == [Order(Action.MANUAL_ON, Reason.DEGRADED)]


def test_a_boost_during_an_allowance_takes_over_and_gives_the_target_back() -> None:
    controller = Controller()
    _orders(controller, _input(0, **HEAT, grid_target=ORIGINAL))
    step = _input(1, **HEAT, grid_target=730.0, boost=True)
    assert _orders(controller, step) == [
        Order(Action.MANUAL_ON, Reason.BOOST),
        RESTORE,
    ]


def test_a_target_the_regulator_does_not_show_falls_back_to_manual() -> None:
    controller = Controller()
    _orders(controller, _input(0, **HEAT, grid_target=ORIGINAL))
    # A minute later the regulator still has its own target: not accepted.
    assert _orders(controller, _input(1, **HEAT, grid_target=ORIGINAL)) == ON
    assert controller.allowing is None
    assert controller.grid_target_original is None  # nothing to give back
    # Manual mode for the rest of this heating...
    step = _input(2, **HEAT, grid_target=ORIGINAL, manual=True, power=1600)
    assert _orders(controller, step) == []
    # ... and the next one tries again.
    _orders(controller, _input(3, grid_target=ORIGINAL, manual=True, power=1600))
    assert _orders(controller, _input(9, **HEAT, grid_target=ORIGINAL)) == [_set(730)]


def test_an_order_that_could_not_be_sent_falls_back_to_manual() -> None:
    controller = Controller()
    _orders(controller, _input(0, **HEAT, grid_target=ORIGINAL))
    controller.allowance_failed()
    assert _orders(controller, _input(1, **HEAT, grid_target=ORIGINAL)) == ON


def test_a_plan_that_gains_surplus_leaves_the_manual_mode() -> None:
    controller = Controller()
    assert _orders(controller, _input(0, plan_heat=True, grid_target=ORIGINAL)) == ON
    step = _input(1, **HEAT, grid_target=ORIGINAL, manual=True, power=1600)
    assert _orders(controller, step) == [
        Order(Action.MANUAL_OFF, Reason.ALLOWANCE),
        _set(730),
    ]


def test_too_hot_or_without_probe_there_is_no_allowance() -> None:
    controller = Controller()
    step = _input(0, **HEAT, grid_target=ORIGINAL, temperature=73.0)
    assert not any(
        order.action is Action.GRID_TARGET for order in _orders(controller, step)
    )
    controller = Controller()
    assert _orders(controller, _input(0, **HEAT, grid_target=ORIGINAL)) == [_set(730)]
    step = _input(1, **HEAT, grid_target=730.0, temperature=None)
    assert _orders(controller, step) == [RESTORE]


def test_shadow_mode_and_a_lost_regulator_give_the_target_back() -> None:
    controller = Controller()
    _orders(controller, _input(0, **HEAT, grid_target=ORIGINAL))
    step = _input(1, **HEAT, grid_target=730.0, active=False)
    assert _orders(controller, step) == [RESTORE]
    controller = Controller()
    _orders(controller, _input(0, **HEAT, grid_target=ORIGINAL))
    # The regulator is unavailable: the order is repeated until it is back.
    step = _input(1, **HEAT, grid_target=None, manual=None)
    assert _orders(controller, step) == [RESTORE]
    assert controller.grid_target_original == ORIGINAL


def _diverter(
    target: float, *, manual: bool, pv: float, house: float
) -> tuple[float, float]:
    """A diverter with a 1600 W heater: return (heater W, import W).

    In automatic it gives the heater whatever keeps the grid at ``target``
    (positive: import); in manual, full power.
    """
    heater = 1600.0 if manual else min(1600.0, max(0.0, pv - house + target))
    return heater, max(0.0, house + heater - pv)


def test_an_extra_load_does_not_import_more_than_allowed() -> None:
    """21/12, 14:10: 2780 W of panels, 1570 W of house without the heater."""
    # Manual mode at full power: 390 W imported, and 1900 W more when the
    # oven (1900 W) comes on.
    assert _diverter(0, manual=True, pv=2780, house=1570) == (1600, 390)
    assert _diverter(0, manual=True, pv=2780, house=3470)[1] == 2290
    # A grid allowance of 730 W: with the sun there is, the heater is at
    # full power and the import below the allowance...
    heater, imported = _diverter(730, manual=False, pv=2780, house=1570)
    assert (heater, imported) == (1600, 390)
    # ... the oven on, the heater gives way and the import stays at it...
    heater, imported = _diverter(730, manual=False, pv=2780, house=3470)
    assert (heater, imported) == (40, 730)
    # ... and so does a cloud (1200 W of panels).
    heater, imported = _diverter(730, manual=False, pv=1200, house=1570)
    assert (heater, imported) == (360, 730)
