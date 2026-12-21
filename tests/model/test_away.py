"""Home away: no grid, the anti-legionella policy and the return cycle."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from tankwise_model.away import AwayChange, AwayTracker
from tankwise_model.control import Action, Controller, Order, Reason
from tankwise_model.legionella import (
    CYCLE_PERIOD,
    RETURN_WINDOW,
    AwayPolicy,
    choose_return_time,
    choose_time,
    heating_slots,
    return_cycle_due,
)
from tankwise_model.optimizer import Block, PlanInput, optimise
from tankwise_model.planning import Mode, is_away

from .test_control import _input, _orders

TZ = ZoneInfo("Europe/Berlin")
T0 = datetime(2026, 11, 18, 0, 0, tzinfo=TZ)
SLOTS = 36 * 4
HEATER_SLOT_KWH = 1.5 * 0.25


# ----------------------------------------------------------------------
# The one definition of "away"
# ----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("mode", "occupied", "away"),
    [
        (Mode.AUTO, True, False),
        (Mode.AUTO, None, False),  # no occupancy entity, or its state unknown
        (Mode.AUTO, False, True),
        (Mode.ECO, False, True),
        (Mode.SHADOW, False, True),
        (Mode.HOLIDAY, True, True),
        (Mode.HOLIDAY, None, True),
        (Mode.HOLIDAY, False, True),
    ],
)
def test_away_is_occupancy_off_or_the_holiday_mode(mode, occupied, away) -> None:
    assert is_away(mode, occupied) is away


# ----------------------------------------------------------------------
# Away: the plan never uses the grid
# ----------------------------------------------------------------------


def _plan_input(**changes) -> PlanInput:
    values = {
        "start": T0,
        "initial_temperature": 30.0,
        "volume_l": 100.0,
        "mains_temperature": 14.0,
        "ambient_temperature": 20.0,
        "comfort_temperature": 38.0,
        "shower_temperature": 40.0,
        "max_temperature": 68.0,
        "heater_power_w": 1500.0,
        "capacity_factor": 1.0,
        "usable_factor": 1.0,
        "ua_w_per_k": 1.0,
        "buy": [0.20] * SLOTS,
        "surplus_value": [0.05] * SLOTS,
        "demand_kwh": [0.0] * SLOTS,
    }
    values.update(changes)
    return PlanInput(**values)


def test_an_overdue_cycle_buys_no_grid_energy_while_away() -> None:
    # Occupied: the cycle that is due is heated from the grid.
    occupied = optimise(_plan_input(legionella=(8, 61.5)))
    assert occupied.grid_kwh >= 3.0
    # Away (allow_grid off): the same target moves nothing from the grid,
    # and the plan is not at risk for it.
    away = optimise(_plan_input(legionella=(8, 61.5), allow_grid=False))
    assert away.grid_kwh == 0
    assert not away.at_risk
    # With sun the cycle is still done, for free.
    solar = [0.0] * SLOTS
    solar[10 * 4 : 16 * 4] = [HEATER_SLOT_KWH] * 24
    sunny = optimise(
        _plan_input(legionella=(16 * 4, 61.5), allow_grid=False, solar_kwh=solar)
    )
    assert sunny.grid_kwh == 0
    assert sunny.legionella is not None and sunny.legionella[2] >= 61.0


# ----------------------------------------------------------------------
# Anti-legionella while away: the three policies
# ----------------------------------------------------------------------


def _choose(deadline: datetime, *, sun: bool, allow_grid: bool) -> datetime | None:
    solar = [0.0] * SLOTS
    if sun:
        solar[13 * 4 : 14 * 4] = [0.35] * 4
    return choose_time(
        T0,
        deadline,
        slot_minutes=15,
        buy=[0.20] * SLOTS,
        surplus_value=[0.05] * SLOTS,
        solar_kwh=solar,
        heater_slot_kwh=HEATER_SLOT_KWH,
        allow_grid=allow_grid,
    )


def test_the_policies_are_the_three_of_the_option() -> None:
    assert [policy.value for policy in AwayPolicy] == ["off", "solar_only", "normal"]


def test_solar_only_takes_the_sunny_hour_before_the_deadline() -> None:
    deadline = T0 + timedelta(hours=20)
    assert _choose(deadline, sun=True, allow_grid=False) == T0.replace(hour=14)
    # The same as with the home occupied: the sun always goes first.
    assert _choose(deadline, sun=True, allow_grid=True) == T0.replace(hour=14)


def test_solar_only_never_moves_to_the_grid() -> None:
    deadline = T0 + timedelta(hours=20)
    # No sun before the deadline: occupied, the cheapest grid hour; solar
    # only, nothing.
    assert _choose(deadline, sun=False, allow_grid=True) is not None
    assert _choose(deadline, sun=False, allow_grid=False) is None
    # Not even with the deadline already past.
    assert _choose(T0 - timedelta(days=3), sun=False, allow_grid=False) is None
    # A sunny hour after the deadline does not count either.
    assert _choose(T0 + timedelta(hours=10), sun=True, allow_grid=False) is None


# ----------------------------------------------------------------------
# Leaving, coming back and the return cycle
# ----------------------------------------------------------------------


def test_the_first_known_state_is_only_noted() -> None:
    tracker = AwayTracker()
    assert tracker.update(T0, away=True, known=True) is None
    assert tracker.away is True and tracker.since == T0
    # ... so a restart while away is not a departure, and the return that
    # follows is still seen.
    restored = AwayTracker.from_dict(tracker.as_dict())
    later = T0 + timedelta(days=9)
    assert restored.update(later, away=True, known=True) is None
    assert restored.update(later, away=False, known=True) is AwayChange.RETURNED


def test_leaving_and_returning_are_told_once() -> None:
    tracker = AwayTracker()
    tracker.update(T0, away=False, known=True)
    minute = timedelta(minutes=1)
    assert tracker.update(T0 + minute, away=True, known=True) is AwayChange.LEFT
    assert tracker.update(T0 + 2 * minute, away=True, known=True) is None
    assert tracker.update(T0 + 3 * minute, away=False, known=True) is (
        AwayChange.RETURNED
    )
    assert tracker.update(T0 + 4 * minute, away=False, known=True) is None


def test_an_unknown_occupancy_is_neither_a_return_nor_a_departure() -> None:
    tracker = AwayTracker()
    tracker.update(T0, away=True, known=True)
    # The occupancy entity is unavailable for a while (a restart): the home
    # looks occupied, but nothing is known.
    assert tracker.update(T0 + timedelta(hours=1), away=False, known=False) is None
    assert tracker.away is True
    assert tracker.update(T0 + timedelta(hours=2), away=True, known=True) is None


def test_a_return_cycle_is_due_after_a_week_without_one() -> None:
    now = T0 + timedelta(days=20)
    assert not return_cycle_due(now - timedelta(days=3), now)
    assert not return_cycle_due(now - CYCLE_PERIOD, now)
    assert return_cycle_due(now - timedelta(days=10), now)
    assert return_cycle_due(None, now)


def test_the_return_cycle_ends_once_with_a_cycle_done_since() -> None:
    tracker = AwayTracker()
    tracker.update(T0, away=True, known=True)
    back = T0 + timedelta(days=10)
    tracker.update(back, away=False, known=True)
    tracker.start_return(back)
    assert tracker.return_pending
    # The cycle of before the absence does not count.
    assert not tracker.finish_return(T0 - timedelta(days=1))
    assert not tracker.finish_return(None)
    assert tracker.return_pending
    # Pending across a restart.
    tracker = AwayTracker.from_dict(tracker.as_dict())
    assert tracker.return_since == back
    assert tracker.finish_return(back + timedelta(hours=3))
    assert not tracker.return_pending
    assert not tracker.finish_return(back + timedelta(hours=4))  # only once


def test_leaving_again_drops_the_pending_return_cycle() -> None:
    tracker = AwayTracker()
    tracker.update(T0, away=False, known=True)
    tracker.start_return(T0)
    tracker.update(T0 + timedelta(hours=1), away=True, known=True)
    assert not tracker.return_pending


def test_invalid_stored_state_is_rejected() -> None:
    with pytest.raises(ValueError, match="invalid away data"):
        AwayTracker.from_dict({"away": True, "since": "yesterday"})


def test_heating_time_of_the_return_cycle() -> None:
    # 100 L from 20 to 60 °C: 4.65 kWh, 3.1 h at 1500 W.
    slots = heating_slots(
        volume_l=100, rise=40, heater_power_w=1500, capacity_factor=1.0, slot_minutes=15
    )
    assert slots == 13
    # Already hot: one slot, never zero.
    assert (
        heating_slots(
            volume_l=100,
            rise=-2,
            heater_power_w=1500,
            capacity_factor=1.0,
            slot_minutes=15,
        )
        == 1
    )


def _return(first: int | None, needed: int, **changes) -> int:
    values = {
        "buy": [0.20] * SLOTS,
        "surplus_value": [0.05] * SLOTS,
        "solar_kwh": [0.0] * SLOTS,
    }
    values.update(changes)
    return choose_return_time(
        T0,
        first_appointment=first,
        needed_slots=needed,
        slot_minutes=15,
        heater_slot_kwh=HEATER_SLOT_KWH,
        **values,
    )


def test_return_cycle_ends_an_hour_before_the_first_appointment() -> None:
    # Flat prices: as soon as possible, the heating time from now.
    assert _return(7 * 4, 8) == 8
    # Cheap from 03:00 to 05:00: the heating goes there, and the tank is hot
    # at 05:00, two hours before the appointment of 07:00.
    buy = [0.20] * SLOTS
    buy[3 * 4 : 5 * 4] = [0.05] * 8
    assert _return(7 * 4, 8, buy=buy) == 5 * 4
    # Cheap only after the margin (06:00, the appointment less the hour of
    # the cycle): it is not waited for.
    late = [0.20] * SLOTS
    late[6 * 4 : 9 * 4] = [0.05] * 12
    assert _return(7 * 4, 8, buy=late) <= 6 * 4


def test_return_cycle_prefers_the_sun_within_the_margin() -> None:
    solar = [0.0] * SLOTS
    solar[11 * 4 : 13 * 4] = [HEATER_SLOT_KWH] * 8
    # Appointment at 19:00: the two hours of sun (11:00 to 13:00) do it.
    assert _return(19 * 4, 8, solar_kwh=solar) == 13 * 4
    # Appointment at 12:00: the sun comes too late, the grid heats it now.
    assert _return(12 * 4, 8, solar_kwh=solar) == 8


def test_return_cycle_without_time_is_done_as_soon_as_possible() -> None:
    # Back 30 minutes before the appointment: no margin at all.
    assert _return(2, 8) == 8
    # The margin is shorter than the heating: as soon as possible too.
    assert _return(10, 8) == 8


def test_return_cycle_without_appointments_is_done_within_the_window() -> None:
    window = int(RETURN_WINDOW / timedelta(minutes=15))
    buy = [0.20] * SLOTS
    buy[4 * 4 : 6 * 4] = [0.05] * 8  # cheap from 04:00 to 06:00
    assert _return(None, 8, buy=buy) == window
    buy = [0.20] * SLOTS
    buy[12 * 4 : 14 * 4] = [0.05] * 8  # cheap at noon: too far, not waited for
    assert _return(None, 8, buy=buy) == 8


def test_the_return_cycle_heats_from_the_grid_and_keeps_the_appointment() -> None:
    block = Block("m@07:00", "Morning", 7 * 4, 8 * 4, minimum_kwh=1.5, demand_kwh=1.5)
    data = _plan_input(blocks=[block])
    index = _return(block.first, 13)
    plan = optimise(replace(data, legionella=(index, 61.5)))
    assert plan.legionella is not None and plan.legionella[2] >= 61.0
    assert plan.legionella[0] <= T0 + timedelta(hours=6)
    assert [item.id for item in plan.blocks] == ["m@07:00"]
    assert not plan.at_risk


# ----------------------------------------------------------------------
# Away without solar heating: the regulator output
# ----------------------------------------------------------------------

OFF = [Order(Action.OUTPUT_OFF, Reason.AWAY)]


def test_output_is_off_for_the_absence_and_on_again_after() -> None:
    controller = Controller()
    assert _orders(controller, _input(0, block_surplus=True, output=True)) == OFF
    assert controller.owns_output_off and controller.output_off_away
    # Nothing is repeated while the absence lasts.
    assert _orders(controller, _input(1, block_surplus=True, output=False)) == []
    assert _orders(controller, _input(600, block_surplus=True, output=False)) == []
    # Back: on again, once.
    assert _orders(controller, _input(601, output=False)) == [
        Order(Action.OUTPUT_ON, Reason.AWAY_DONE)
    ]
    assert _orders(controller, _input(602, output=True)) == []
    assert not controller.owns_output_off


def test_an_output_that_was_off_stays_off_after_the_absence() -> None:
    controller = Controller()
    assert _orders(controller, _input(0, block_surplus=True, output=False)) == []
    assert not controller.owns_output_off
    assert _orders(controller, _input(1, output=False)) == []


def test_the_absence_survives_a_restart() -> None:
    controller = Controller()
    _orders(controller, _input(0, block_surplus=True, output=True))
    restored = Controller.from_dict(controller.as_dict())
    assert _orders(restored, _input(1, block_surplus=True, output=False)) == []
    assert _orders(restored, _input(2, output=False)) == [
        Order(Action.OUTPUT_ON, Reason.AWAY_DONE)
    ]


def test_a_boost_heats_through_an_output_kept_off() -> None:
    controller = Controller()
    _orders(controller, _input(0, block_surplus=True, output=True))
    assert _orders(
        controller, _input(1, block_surplus=True, output=False, boost=True)
    ) == [
        Order(Action.OUTPUT_ON, Reason.HEAT),
        Order(Action.MANUAL_ON, Reason.BOOST),
    ]
    # The boost is over: the output goes off again for the rest of the
    # absence.
    orders = _orders(
        controller,
        _input(30, block_surplus=True, output=True, manual=True, power=1500),
    )
    assert Order(Action.OUTPUT_OFF, Reason.AWAY) in orders


def test_nothing_is_switched_without_an_output_switch_or_in_shadow() -> None:
    controller = Controller()
    assert _orders(controller, _input(0, block_surplus=True)) == []  # no switch
    assert (
        _orders(controller, _input(1, block_surplus=True, output=True, active=False))
        == []
    )
    # Switched to shadow during the absence: the output is given back.
    _orders(controller, _input(2, block_surplus=True, output=True))
    assert _orders(
        controller, _input(3, block_surplus=True, output=False, active=False)
    ) == [Order(Action.OUTPUT_ON, Reason.AWAY_DONE)]


def test_selling_the_surplus_is_as_it_was() -> None:
    controller = Controller()
    assert _orders(controller, _input(0, sell_surplus=True, output=True)) == [
        Order(Action.OUTPUT_OFF, Reason.SELL)
    ]
    assert _orders(controller, _input(1, output=False)) == [
        Order(Action.OUTPUT_ON, Reason.SELL_DONE)
    ]
