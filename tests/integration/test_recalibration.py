"""Recalibration: a heating to the cut-off planned by TankWise within a cost limit."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import MockConfigEntry

from custom_components.tankwise_heater.const import CONF_RECALIBRATION_MAX_COST
from custom_components.tankwise_heater.controller import CALIBRATION_MAX
from custom_components.tankwise_heater.model.optimizer import PlanInput, optimise
from custom_components.tankwise_heater.model.planning import Mode
from custom_components.tankwise_heater.model.recalibration import (
    MAX_FAILURES,
    SOURCE_FULL_CHARGE,
    SOURCE_GRID,
    SOURCE_SUN,
    UNCERTAIN_DELAY,
    Result,
    Status,
)
from custom_components.tankwise_heater.model.tank import (
    REASON_DATA_GAP,
    ModelStatus,
    TankState,
)

from .conftest import set_input_states

NOW = datetime(2026, 11, 30, 8, 0, tzinfo=dt_util.UTC)
SLOTS = 96
SLOT = timedelta(minutes=15)
MODEL_STATUS = "sensor.tankwise_model_status"


async def _setup(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    max_cost: float = 0.5,
) -> Any:
    freezer.move_to(NOW)
    set_input_states(hass, temperature="64.0")
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, CONF_RECALIBRATION_MAX_COST: max_cost}
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    await entry.runtime_data.async_set_mode(Mode.AUTO)
    await hass.async_block_till_done()
    controller = entry.runtime_data.controller
    controller.state.degraded = None
    controller.state.full_latch = None
    # The probe has read without a break for an hour.
    fallback = entry.runtime_data.backup.fallback
    fallback.reliable_since = NOW - timedelta(hours=1)
    fallback.last_reading = (NOW, 64.0)
    return controller


def _gap(
    entry: MockConfigEntry,
    since: datetime = NOW - UNCERTAIN_DELAY,
    *,
    last_cutoff: datetime | None = NOW - timedelta(days=2),
    equivalent: float = 64.4,
) -> TankState:
    """The model uncertain after a gap in the data, with a recent cut-off."""
    return replace(
        entry.runtime_data.data.tank,
        status=ModelStatus.UNCERTAIN,
        status_reason=REASON_DATA_GAP,
        uncertain_since=since,
        equivalent_temperature=equivalent,
        cutoff_temperature=64.6,
        full_temperature=64.6,
        last_cutoff=last_cutoff,
    )


def _update(
    entry: MockConfigEntry, now: datetime, tank: TankState, **readings: Any
) -> None:
    coordinator = entry.runtime_data
    coordinator.backup.fallback.last_reading = (now, 64.0)
    coordinator.controller._update_recalibration(
        now, replace(coordinator.data.readings, **readings), tank, 64.0, False
    )


def _start(entry: MockConfigEntry, now: datetime = NOW) -> TankState:
    """Plan a recalibration for now and start it; return the model state."""
    controller = entry.runtime_data.controller
    tank = _gap(entry, now - UNCERTAIN_DELAY)
    _update(entry, now, tank)
    controller.recalibration.plan(now, now, 0.1, SOURCE_GRID)
    assert controller._calibration(now, tank, False, 64.0, False)
    assert controller.recalibration.status is Status.RUNNING
    return tank


def _plan_input(tank: TankState, **changes: Any) -> PlanInput:
    data = PlanInput(
        start=NOW,
        initial_temperature=50.0,
        volume_l=100,
        mains_temperature=14.0,
        ambient_temperature=20.0,
        comfort_temperature=38.0,
        shower_temperature=40.0,
        max_temperature=62.0,
        heater_power_w=tank.heater_power_w,
        capacity_factor=1.0,
        usable_factor=1.0,
        ua_w_per_k=1.0,
        buy=[0.20] * 40 + [0.08] * 4 + [0.20] * (SLOTS - 44),
        surplus_value=[0.06] * SLOTS,
        demand_kwh=[0.0] * SLOTS,
    )
    return replace(data, **changes)


async def _choose(
    hass: HomeAssistant, entry: MockConfigEntry, data: PlanInput
) -> tuple[Any, Any, Any]:
    """Let the planner choose a time over the plan without recalibration."""
    base = optimise(data)
    planner = entry.runtime_data.planner
    plan, used = await planner._async_plan_recalibration(
        NOW, entry.runtime_data.data.tank, data, base
    )
    await hass.async_block_till_done()
    return base, plan, used


async def test_planned_after_half_a_day_and_run_to_the_cut_off(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    controller = await _setup(hass, mock_entry, freezer)
    state = controller.recalibration

    # A gap four hours ago: nothing yet.
    _update(mock_entry, NOW, _gap(mock_entry, NOW - timedelta(hours=4)))
    assert state.status is Status.NOT_NEEDED
    # Half a day uncertain: a time is chosen, at the cheapest grid hour.
    tank = _gap(mock_entry)
    _update(mock_entry, NOW, tank)
    assert state.status is Status.WAITING
    assert state.should_evaluate(NOW)
    base, plan, used = await _choose(hass, mock_entry, _plan_input(tank))
    assert state.status is Status.PLANNED
    assert state.source == SOURCE_GRID
    assert state.planned == NOW + SLOT * 44
    assert used.full_target == 44
    assert 0 <= state.fill_cost == plan.cost - base.cost <= 0.5
    assert state.fill_cost < state.estimated_cost <= 0.5

    # Before the time nothing starts; at the time the heating goes on.
    assert controller._calibration(NOW, tank, False, 64.0, False) is False
    when = state.planned
    _update(mock_entry, when, tank)
    assert controller._calibration(when, tank, False, 64.0, False)
    assert state.status is Status.RUNNING
    assert controller.calibrating_since == when
    state.account(0.3, 0.08)

    # The thermostat cuts: done, and the plan rules again.
    cut = when + timedelta(minutes=20)
    done = replace(
        tank,
        status=ModelStatus.CALIBRATED,
        status_reason="calibrated",
        uncertain_since=None,
        last_cutoff=cut,
    )
    assert not controller._calibration(cut, done, False, 65.2, False)
    assert controller.calibrating_since is None
    assert state.last.result is Result.CUTOFF
    assert state.last.energy_kwh == 0.3
    _update(mock_entry, cut, done)
    assert state.status is Status.NOT_NEEDED

    mock_entry.runtime_data.async_update_listeners()
    await hass.async_block_till_done()
    attributes = hass.states.get(MODEL_STATUS).attributes
    assert attributes["recalibration"] == "not_needed"
    assert attributes["recalibration_max_cost"] == 0.5
    assert attributes["last_recalibration"]["result"] == "cutoff"


def _sunny(tank: TankState) -> list[float]:
    """Surplus for the whole element from slot 16 to slot 28."""
    solar = [0.0] * SLOTS
    for index in range(16, 28):
        solar[index] = tank.heater_power_w / 1000 / 4
    return solar


async def test_the_sun_is_chosen_when_there_is_some(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    controller = await _setup(hass, mock_entry, freezer)
    tank = _gap(mock_entry)
    _update(mock_entry, NOW, tank)
    # One sunny hour, not enough to fill the tank: the plan alone does not.
    solar = [value if index < 20 else 0.0 for index, value in enumerate(_sunny(tank))]
    data = _plan_input(
        tank, solar_kwh=solar, initial_temperature=40.0, buy=[0.20] * SLOTS
    )
    base, plan, used = await _choose(hass, mock_entry, data)
    state = controller.recalibration
    assert state.status is Status.PLANNED
    assert state.source == SOURCE_SUN
    # Full at the end of the sunny hour, not of the cheapest grid hour.
    assert state.planned == NOW + SLOT * 20
    assert used.full_target == 20
    assert plan.slots[20].temperature > base.slots[20].temperature
    assert state.estimated_cost <= 0.5


async def test_goes_with_a_full_charge_already_planned(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    controller = await _setup(hass, mock_entry, freezer)
    tank = _gap(mock_entry)
    _update(mock_entry, NOW, tank)
    # Cheap surplus: the plan fills the tank by itself.
    data = _plan_input(tank, solar_kwh=_sunny(tank))
    base, plan, used = await _choose(hass, mock_entry, data)
    state = controller.recalibration
    assert state.status is Status.PLANNED
    assert state.source == SOURCE_FULL_CHARGE
    # Nothing to fill: only the stretch to the cut-off is extra.
    assert state.fill_cost == 0
    assert 0 < state.estimated_cost < 0.2
    assert plan is base
    assert used is data
    assert not state.own_target


async def test_too_expensive_changes_nothing(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    controller = await _setup(hass, mock_entry, freezer, max_cost=0.05)
    tank = _gap(mock_entry)
    _update(mock_entry, NOW, tank)
    data = _plan_input(tank, buy=[0.60] * SLOTS, initial_temperature=40.0)
    base, plan, used = await _choose(hass, mock_entry, data)
    state = controller.recalibration
    assert state.status is Status.TOO_EXPENSIVE
    assert state.estimated_cost > 0.05
    assert plan is base
    assert used is data
    # Nothing is heated for it.
    later = NOW + timedelta(hours=12)
    _update(mock_entry, later, tank)
    assert controller._calibration(later, tank, False, 64.0, False) is False
    assert controller.calibrating_since is None


async def test_without_a_limit_nothing_changes(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    controller = await _setup(hass, mock_entry, freezer, max_cost=0.0)
    tank = _gap(mock_entry, last_cutoff=None)  # also due by the days
    _update(mock_entry, NOW, tank)
    state = controller.recalibration
    assert state.status is Status.OFF
    assert not state.should_evaluate(NOW)
    assert controller._calibration(NOW, tank, False, 64.0, False) is False
    # The calibration of a planned full charge is the one of always, and no
    # attempt is counted for it.
    controller.state.desired = True
    assert controller._calibration(NOW, tank, False, 64.0, False)
    assert state.running is None
    assert state.last_attempt_day is None
    assert hass.states.get(MODEL_STATUS).attributes["recalibration"] == "off"


async def test_a_planned_full_charge_is_the_attempt_of_the_day(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    controller = await _setup(hass, mock_entry, freezer)
    tank = _gap(mock_entry, NOW, last_cutoff=None)  # no cut-off ever seen
    _update(mock_entry, NOW, tank)
    state = controller.recalibration
    assert state.reason == "no_cutoff"
    controller.state.desired = True
    assert controller._calibration(NOW, tank, False, 64.0, False)
    assert state.status is Status.RUNNING


async def test_stops_at_the_cost_limit(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    controller = await _setup(hass, mock_entry, freezer, max_cost=0.2)
    tank = _start(mock_entry)
    state = controller.recalibration
    later = NOW + timedelta(minutes=30)
    state.account(0.7, 0.25)
    assert controller._calibration(later, tank, False, 64.5, False)
    state.account(0.2, 0.25)
    assert controller._calibration(later, tank, False, 64.5, False) is False
    assert state.last.result is Result.BUDGET
    assert state.failures == 1
    assert controller.calibrating_since is None


async def test_stops_after_two_hours(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    controller = await _setup(hass, mock_entry, freezer)
    tank = _start(mock_entry)
    almost = NOW + CALIBRATION_MAX - timedelta(minutes=1)
    assert controller._calibration(almost, tank, False, 64.5, False)
    assert not controller._calibration(NOW + CALIBRATION_MAX, tank, False, 64.5, False)
    assert controller.recalibration.last.result is Result.TIMEOUT
    assert controller.recalibration.failures == 1


async def test_stops_when_the_home_is_left(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    controller = await _setup(hass, mock_entry, freezer)
    tank = _start(mock_entry)
    later = NOW + timedelta(minutes=10)
    _update(mock_entry, later, tank, occupancy=False)
    assert controller._calibration(later, tank, False, 64.5, False) is False
    state = controller.recalibration
    assert state.last.result is Result.INTERRUPTED
    assert state.failures == 0
    # Away: nothing is planned either.
    _update(mock_entry, later, tank, occupancy=False)
    assert state.status is Status.WAITING
    assert not state.should_evaluate(later)


async def test_stops_when_a_boost_starts(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    controller = await _setup(hass, mock_entry, freezer)
    tank = _start(mock_entry)
    assert await controller.async_start_boost(temperature=68.0)
    later = NOW + timedelta(minutes=10)
    _update(mock_entry, later, tank)
    plan_heat = controller._calibration(later, tank, False, 64.5, False)
    assert plan_heat is False
    assert controller.calibrating_since is None
    assert controller.recalibration.last.result is Result.INTERRUPTED


async def test_a_restart_in_the_middle_does_not_repeat_the_attempt(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    controller = await _setup(hass, mock_entry, freezer)
    tank = _start(mock_entry)
    controller.recalibration.account(0.2, 0.1)
    stored = controller.as_dict()

    controller.restore(stored)
    state = controller.recalibration
    assert controller.calibrating_since == NOW
    assert state.running.started == NOW
    assert state.running.energy_kwh == 0.2
    later = NOW + timedelta(minutes=10)
    _update(mock_entry, later, tank)
    assert state.status is Status.RUNNING
    assert controller._calibration(later, tank, False, 64.5, False)
    # It ends without a cut-off: no other attempt today.
    end = NOW + CALIBRATION_MAX
    assert not controller._calibration(end, tank, False, 64.5, False)
    _update(mock_entry, end, tank)
    assert state.status is Status.WAITING
    assert not state.should_evaluate(end)
    state.plan(end, end, 0.1, SOURCE_GRID)
    assert controller._calibration(end, tank, False, 64.5, False) is False


async def test_three_attempts_without_a_cut_off_and_no_more(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    controller = await _setup(hass, mock_entry, freezer)
    state = controller.recalibration
    since = NOW - UNCERTAIN_DELAY
    tank = _gap(mock_entry, since)
    for day in range(MAX_FAILURES):
        now = NOW + timedelta(days=day)
        _update(mock_entry, now, tank)
        state.plan(now, now, 0.1, SOURCE_GRID)
        assert controller._calibration(now, tank, False, 64.0, False)
        end = now + CALIBRATION_MAX
        assert not controller._calibration(end, tank, False, 64.5, False)
    later = NOW + timedelta(days=MAX_FAILURES)
    _update(mock_entry, later, tank)
    assert state.status is Status.GIVEN_UP
    assert not state.should_evaluate(later)
    state.plan(later, later, 0.1, SOURCE_GRID)
    _update(mock_entry, later, tank)
    assert controller._calibration(later, tank, False, 64.0, False) is False
    # A cut-off seen: it may be tried again when needed.
    cut = later + timedelta(hours=1)
    _update(mock_entry, cut, replace(tank, last_cutoff=cut))
    assert state.status is Status.WAITING
    assert state.failures == 0


async def test_not_started_far_from_full(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    controller = await _setup(hass, mock_entry, freezer)
    tank = _gap(mock_entry, equivalent=50.0)
    _update(mock_entry, NOW, tank)
    controller.recalibration.plan(NOW, NOW, 0.1, SOURCE_GRID)
    assert controller._calibration(NOW, tank, False, 50.0, False) is False
    assert controller.recalibration.running is None


async def test_the_planner_works_it_out_with_the_plan(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    controller = await _setup(hass, mock_entry, freezer)
    coordinator = mock_entry.runtime_data
    state = controller.recalibration
    # No cut-off was ever seen: needed by the days of the options.
    _update(mock_entry, NOW, coordinator.data.tank)
    assert state.reason == "no_cutoff"
    assert state.should_evaluate(NOW)
    await coordinator.async_replan("test")
    await hass.async_block_till_done()
    assert coordinator.planner.plan is not None
    assert state.evaluated is not None
    assert state.status in (Status.PLANNED, Status.TOO_EXPENSIVE, Status.WAITING)
    # Not worked out again within the hour.
    assert not state.should_evaluate(NOW + timedelta(minutes=30))
