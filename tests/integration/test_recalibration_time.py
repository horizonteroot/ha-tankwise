"""Recalibration: the chosen time holds, the wait ends and the limit is the sum."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from typing import Any
from unittest.mock import PropertyMock, patch

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.tankwise_heater.const import CONF_RECALIBRATION_MAX_COST
from custom_components.tankwise_heater.model.optimizer import PlanInput, optimise
from custom_components.tankwise_heater.model.recalibration import (
    SOURCE_FULL_CHARGE,
    SOURCE_GRID,
    START_GRACE,
    Result,
    Status,
)
from custom_components.tankwise_heater.model.tank import TankState

from .test_recalibration import (
    NOW,
    SLOT,
    SLOTS,
    _gap,
    _plan_input,
    _setup,
    _update,
)

CHEAP = 44  # the tank full at the end of the cheapest hour of ``_day``
FILLS = 40  # the slot where the plan starts to fill the tank for it


def _day(tank: TankState, **changes: Any) -> PlanInput:
    """A day whose plan heats nothing by itself: one hour hardly cheaper."""
    buy = [0.20] * 40 + [0.18] * 4 + [0.20] * (SLOTS - 44)
    return _plan_input(tank, **{"buy": buy, **changes})


def _shift(data: PlanInput, slots: int, **changes: Any) -> PlanInput:
    """The same day seen ``slots`` later."""

    def moved(values: list[float], fill: float) -> list[float]:
        return list(values[slots:]) + [fill] * slots

    return replace(
        data,
        start=data.start + SLOT * slots,
        buy=moved(data.buy, 0.20),
        surplus_value=moved(data.surplus_value, 0.06),
        demand_kwh=moved(data.demand_kwh, 0.0),
        solar_kwh=None if data.solar_kwh is None else moved(data.solar_kwh, 0.0),
        **changes,
    )


async def _evaluate(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    data: PlanInput,
    tank: TankState,
    **kwargs: Any,
) -> tuple[Any, Any]:
    """Work the recalibration out at the start of ``data``, as a replan does."""
    # Only what the test feeds: no update of its own while the clock jumps.
    entry.runtime_data.update_interval = None
    entry.runtime_data._unschedule_refresh()
    freezer.move_to(data.start)
    _update(entry, data.start, tank)
    base = await hass.async_add_executor_job(optimise, data)
    planner = entry.runtime_data.planner
    plan, _used = await planner._async_plan_recalibration(
        data.start, entry.runtime_data.data.tank, data, base, **kwargs
    )
    await hass.async_block_till_done()
    return base, plan


# ---------------------------------------------------------------------------
# 2. The chosen time holds
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("slot", [36, 37, 38, 39, 40, 41, 42, 43])
async def test_working_it_out_again_keeps_the_hour(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    slot: int,
) -> None:
    """In the hour before the chosen one and inside it: the same time."""
    controller = await _setup(hass, mock_entry, freezer)
    state = controller.recalibration
    tank = _gap(mock_entry)
    data = _day(tank)
    await _evaluate(hass, mock_entry, freezer, data, tank)
    chosen = NOW + SLOT * CHEAP
    assert (state.status, state.source, state.planned) == (
        Status.PLANNED,
        SOURCE_GRID,
        chosen,
    )
    # Inside the hour the tank is as hot as the fill has made it.
    heated = 50.0 + 3.2 * max(0, slot - FILLS)
    later = _shift(data, slot, initial_temperature=heated)
    _base, plan = await _evaluate(hass, mock_entry, freezer, later, tank)
    assert (state.status, state.planned) == (Status.PLANNED, chosen)
    # And the plan still fills the tank for it.
    assert plan.slots[CHEAP - slot].temperature >= 59.5


async def test_a_time_the_tank_cannot_be_filled_by_is_not_taken(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """The fill would be paid and the heating to the cut-off would not start."""
    controller = await _setup(hass, mock_entry, freezer, max_cost=1.0)
    state = controller.recalibration
    tank = _gap(mock_entry)
    # The cheapest hour ends in an hour and a quarter and the tank is cold:
    # the element needs more than two. The next one is taken instead.
    data = _shift(_day(tank, initial_temperature=35.0), 39)
    data = replace(data, buy=[*data.buy[:57], *[0.19] * 4, *data.buy[61:]])
    _base, plan = await _evaluate(hass, mock_entry, freezer, data, tank)
    assert state.status is Status.PLANNED
    assert state.planned == data.start + SLOT * 61
    assert plan.slots[61].temperature >= 59.5


async def test_at_the_chosen_time_it_is_not_worked_out_again(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """The planner runs before the controller: it must not move the time
    the controller is about to see."""
    controller = await _setup(hass, mock_entry, freezer)
    state = controller.recalibration
    tank = _gap(mock_entry)
    await _evaluate(hass, mock_entry, freezer, _day(tank), tank)
    chosen = state.planned
    assert chosen == NOW + SLOT * CHEAP
    for late in (timedelta(0), timedelta(minutes=30), START_GRACE):
        _update(mock_entry, chosen + late, tank)
        assert not state.should_evaluate(chosen + late)
        assert not state.should_evaluate(chosen + late, force=True)
        assert state.planned == chosen
    assert controller._calibration(chosen + START_GRACE, tank, False, 64.0, False)
    assert state.status is Status.RUNNING


async def test_new_prices_move_it_only_before_the_tank_is_being_filled(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    controller = await _setup(hass, mock_entry, freezer)
    state = controller.recalibration
    tank = _gap(mock_entry)
    data = _day(tank)
    await _evaluate(hass, mock_entry, freezer, data, tank)
    chosen = NOW + SLOT * CHEAP
    assert state.planned == chosen
    # New prices with a better hour, hours before: moved.
    better = list(data.buy)
    better[60:64] = [0.17] * 4
    early = _shift(replace(data, buy=better), 8)
    await _evaluate(hass, mock_entry, freezer, early, tank, forced=True)
    assert state.planned == NOW + SLOT * 64
    # New prices again, without that hour: the one of before is the better.
    await _evaluate(hass, mock_entry, freezer, _shift(data, 12), tank, forced=True)
    assert state.planned == chosen
    # The plan starts to fill the tank for it: from now on it is not
    # worked out again, not even with new prices.
    await _evaluate(hass, mock_entry, freezer, _shift(data, FILLS), tank)
    assert state.fill_started(NOW + SLOT * FILLS)
    for slot in (FILLS, 42, 43):
        now = NOW + SLOT * slot
        _update(mock_entry, now, tank)
        assert not state.should_evaluate(now)
        assert not state.should_evaluate(now, force=True)
    assert (state.status, state.planned) == (Status.PLANNED, chosen)


async def test_a_fill_paid_for_nothing_is_the_attempt_of_the_day(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    controller = await _setup(hass, mock_entry, freezer)
    state = controller.recalibration
    tank = _gap(mock_entry)
    data = _day(tank)
    await _evaluate(hass, mock_entry, freezer, data, tank)
    chosen = state.planned
    # The tank was heated for it, but at the time the model is not full.
    await _evaluate(hass, mock_entry, freezer, _shift(data, FILLS), tank)
    assert state.fill_started(NOW + SLOT * FILLS)
    far = replace(tank, equivalent_temperature=50.0)
    for minutes in range(0, 61, 15):
        now = chosen + timedelta(minutes=minutes)
        _update(mock_entry, now, far)
        assert controller._calibration(now, far, False, 50.0, False) is False
    assert state.status is Status.PLANNED
    after = chosen + START_GRACE + timedelta(minutes=1)
    _update(mock_entry, after, far)
    assert state.status is Status.WAITING
    # Counted: not paid again today.
    assert state.last_attempt_day == after.date()
    assert state.last.result.value == "missed"
    assert state.last.cost == 0
    assert state.last.fill_cost > 0
    assert not state.should_evaluate(after + timedelta(hours=2))


# ---------------------------------------------------------------------------
# 3. The full charge that never comes
# ---------------------------------------------------------------------------


def _full_charge(tank: TankState, first: int) -> PlanInput:
    """Surplus enough to fill the tank, three hours from slot ``first``."""
    solar = [0.0] * SLOTS
    for index in range(first, first + 12):
        solar[index] = tank.heater_power_w / 1000 / 4
    return _plan_input(tank, solar_kwh=solar)  # a cheap hour and the sun


async def test_a_full_charge_promised_every_day_is_not_waited_for_ever(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    controller = await _setup(hass, mock_entry, freezer)
    state = controller.recalibration
    tank = _gap(mock_entry)
    # Every day the plan promises a full charge for tomorrow, and each hour
    # it is worked out again: waited for, for a day.
    promised = _full_charge(tank, 80)
    for hours in range(0, 24, 3):
        data = replace(promised, start=NOW + timedelta(hours=hours))
        await _evaluate(hass, mock_entry, freezer, data, tank)
        assert (state.status, state.source) == (Status.PLANNED, SOURCE_FULL_CHARGE)
    # The wait survives a restart.
    controller.restore(controller.as_dict())
    state = controller.recalibration
    # A day later it is still promised for tomorrow: a time of its own, the
    # first sunny hour, with a target the plan has to meet.
    data = replace(promised, start=NOW + timedelta(hours=24))
    _base, plan = await _evaluate(hass, mock_entry, freezer, data, tank)
    assert state.status is Status.PLANNED
    assert state.own_target
    chosen = state.planned
    assert chosen == data.start + SLOT * 84
    assert plan.slots[84].temperature >= 61.5
    # And it holds: three hours later the promise has moved on, the time has not.
    data = replace(promised, start=NOW + timedelta(hours=27))
    await _evaluate(hass, mock_entry, freezer, data, tank)
    assert (state.own_target, state.planned) == (True, chosen)


async def test_after_the_wait_a_full_charge_about_to_end_is_still_taken(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    controller = await _setup(hass, mock_entry, freezer)
    state = controller.recalibration
    tank = _gap(mock_entry)
    await _evaluate(hass, mock_entry, freezer, _full_charge(tank, 80), tank)
    # A day later the sun is filling the tank within two hours.
    soon = replace(
        _full_charge(tank, 0),
        start=NOW + timedelta(hours=24),
        initial_temperature=55.0,
    )
    _base, _plan = await _evaluate(hass, mock_entry, freezer, soon, tank)
    assert (state.status, state.source) == (Status.PLANNED, SOURCE_FULL_CHARGE)
    assert state.planned <= soon.start + timedelta(hours=2)


# ---------------------------------------------------------------------------
# 4. The limit is for the whole extra cost
# ---------------------------------------------------------------------------


async def _fill_cost(
    hass: HomeAssistant, entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> tuple[float, float]:
    """The extra cost of filling the tank in ``_plan_input`` and the estimate."""
    tank = _gap(entry)
    data = _day(tank)
    base, plan = await _evaluate(hass, entry, freezer, data, tank)
    state = entry.runtime_data.controller.recalibration
    assert state.status is Status.PLANNED
    return plan.cost - base.cost, state.estimated_cost


async def test_the_estimate_includes_the_stretch_to_the_cut_off(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _setup(hass, mock_entry, freezer)
    fill, estimate = await _fill_cost(hass, mock_entry, freezer)
    assert fill > 0.02
    # 5 °C of the whole tank at the price of the hour that follows (0.20).
    assert estimate == pytest.approx(fill + 100 * 4186 / 3.6e6 * 5 * 0.20, abs=0.002)


@pytest.mark.parametrize(
    ("over", "status"), [(0.2, Status.PLANNED), (0.02, Status.TOO_EXPENSIVE)]
)
async def test_the_limit_is_compared_with_the_sum(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    over: float,
    status: Status,
) -> None:
    """A limit above the fill alone but below the sum: too expensive."""
    await _setup(hass, mock_entry, freezer)
    fill, _estimate = await _fill_cost(hass, mock_entry, freezer)
    controller = mock_entry.runtime_data.controller
    controller.recalibration._drop(Status.WAITING)
    options = {**mock_entry.runtime_data.parameters}
    options[CONF_RECALIBRATION_MAX_COST] = fill + over
    with patch.object(
        type(mock_entry.runtime_data),
        "parameters",
        new_callable=PropertyMock,
        return_value=options,
    ):
        tank = _gap(mock_entry)
        await _evaluate(hass, mock_entry, freezer, _day(tank), tank)
    assert controller.recalibration.status is status


async def _fill_and_start(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> tuple[TankState, float]:
    """Choose the cheap hour, let the plan fill the tank and start at its end."""
    controller = entry.runtime_data.controller
    state = controller.recalibration
    tank = _gap(entry)
    data = _day(tank)
    base, plan = await _evaluate(hass, entry, freezer, data, tank)
    fill = plan.cost - base.cost
    # The last plan before the fill starts sets its cost.
    base, plan = await _evaluate(hass, entry, freezer, _shift(data, FILLS), tank)
    fill = plan.cost - base.cost
    assert state.fill_started(NOW + SLOT * FILLS)
    chosen = state.planned
    assert chosen == NOW + SLOT * CHEAP
    _update(entry, chosen, tank)
    assert controller._calibration(chosen, tank, False, 64.0, False)
    assert state.status is Status.RUNNING
    return tank, fill


async def test_running_it_stops_when_the_sum_reaches_the_limit(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    controller = await _setup(hass, mock_entry, freezer, max_cost=0.45)
    state = controller.recalibration
    tank, fill = await _fill_and_start(hass, mock_entry, freezer)
    assert 0.2 < fill < 0.3
    later = state.running.started + timedelta(minutes=20)
    # Below the limit with the fill: it goes on.
    state.account((0.44 - fill) / 0.20, 0.20)
    assert controller._calibration(later, tank, False, 64.5, False)
    # The fill plus the real stretch reach it, long before the stretch alone.
    state.account(0.02 / 0.20, 0.20)
    assert state.running.cost < 0.25
    assert controller._calibration(later, tank, False, 64.5, False) is False
    assert state.last.result is Result.BUDGET
    assert state.last.fill_cost == pytest.approx(fill, abs=1e-6)
    attributes = state.attributes()["last_recalibration"]
    assert attributes["total_cost"] == pytest.approx(0.46, abs=0.002)


async def test_the_limit_set_to_zero_stops_an_attempt_in_progress(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    controller = await _setup(hass, mock_entry, freezer)
    state = controller.recalibration
    tank, _fill = await _fill_and_start(hass, mock_entry, freezer)
    later = state.running.started + timedelta(minutes=5)
    assert controller._calibration(later, tank, False, 64.5, False)
    options = {**mock_entry.runtime_data.parameters, CONF_RECALIBRATION_MAX_COST: 0.0}
    with patch.object(
        type(mock_entry.runtime_data),
        "parameters",
        new_callable=PropertyMock,
        return_value=options,
    ):
        later += timedelta(minutes=1)
        _update(mock_entry, later, tank)
        assert controller._calibration(later, tank, False, 64.5, False) is False
        assert controller.calibrating_since is None
        assert state.running is None
        # Not a failure: it was switched off.
        assert state.last.result is Result.INTERRUPTED
        assert state.failures == 0
        _update(mock_entry, later + timedelta(minutes=1), tank)
        assert state.status is Status.OFF


async def test_a_restart_in_the_middle_keeps_what_was_spent(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    controller = await _setup(hass, mock_entry, freezer, max_cost=0.45)
    tank, fill = await _fill_and_start(hass, mock_entry, freezer)
    controller.recalibration.account(0.4, 0.20)
    controller.restore(controller.as_dict())
    state = controller.recalibration
    assert state.running.fill_cost == pytest.approx(fill, abs=1e-4)
    assert state.running.cost == pytest.approx(0.08)
    later = state.running.started + timedelta(minutes=20)
    _update(mock_entry, later, tank)
    assert controller._calibration(later, tank, False, 64.5, False)
    # What was spent before the restart counts towards the limit.
    state.account((0.45 - fill - 0.08) / 0.20 + 0.01, 0.20)
    assert controller._calibration(later, tank, False, 64.5, False) is False
    assert state.last.result is Result.BUDGET
