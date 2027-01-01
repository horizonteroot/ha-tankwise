"""Cut-off calibration: a planned full charge let run until the thermostat cuts."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.tankwise_heater.const import CONF_CUTOFF_CALIBRATION_DAYS
from custom_components.tankwise_heater.controller import CALIBRATION_MAX
from custom_components.tankwise_heater.model.planning import Mode
from custom_components.tankwise_heater.model.tank import TankState

from .conftest import set_input_states

NOW = datetime(2026, 11, 30, 3, 53, tzinfo=dt_util.UTC)
CUTOFF = "sensor.tankwise_cutoff_temperature"


async def _setup(
    hass: HomeAssistant, entry: MockConfigEntry, days: int | None = None
) -> None:
    set_input_states(hass, temperature="64.0")
    entry.add_to_hass(hass)
    if days is not None:
        hass.config_entries.async_update_entry(
            entry, options={**entry.options, CONF_CUTOFF_CALIBRATION_DAYS: days}
        )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    await entry.runtime_data.async_set_mode(Mode.AUTO)
    await hass.async_block_till_done()


def _full(entry: MockConfigEntry, last_cutoff: datetime | None) -> TankState:
    """The model at the cut-off, as when the plan ends a full charge."""
    return replace(
        entry.runtime_data.data.tank,
        equivalent_temperature=64.4,
        cutoff_temperature=64.6,
        full_temperature=64.6,
        last_cutoff=last_cutoff,
    )


def _heating_from_the_plan(entry: MockConfigEntry) -> None:
    state = entry.runtime_data.controller.state
    state.desired = True
    state.degraded = None
    state.full_latch = None


async def test_full_charge_runs_until_the_thermostat_cuts(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(NOW)
    await _setup(hass, mock_entry)
    controller = mock_entry.runtime_data.controller
    _heating_from_the_plan(mock_entry)
    old = NOW - timedelta(days=8)

    # The plan ends the full charge: the heating goes on.
    assert controller._calibration(NOW, _full(mock_entry, old), False, 64.0, False)
    assert controller.calibrating_since == NOW
    later = NOW + timedelta(minutes=20)
    assert controller._calibration(later, _full(mock_entry, old), False, 65.0, False)
    # Survives a restart.
    controller.restore(controller.as_dict())
    assert controller.calibrating_since == NOW

    # The thermostat cuts: the model learns a cut-off and the plan rules again.
    cut = NOW + timedelta(minutes=25)
    assert not controller._calibration(cut, _full(mock_entry, cut), False, 65.3, False)
    assert controller.calibrating_since is None


async def test_calibration_ends_with_the_controller_cutoff_or_the_limit(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(NOW)
    await _setup(hass, mock_entry)
    controller = mock_entry.runtime_data.controller
    tank = _full(mock_entry, None)  # never seen a cut-off: due
    _heating_from_the_plan(mock_entry)
    assert controller._calibration(NOW, tank, False, 64.0, False)
    # The controller saw the cut (manual mode ended, full latch).
    controller.state.full_latch = 65.2
    assert not controller._calibration(NOW, tank, False, 65.2, False)

    _heating_from_the_plan(mock_entry)
    assert controller._calibration(NOW, tank, False, 64.0, False)
    assert not controller._calibration(NOW + CALIBRATION_MAX, tank, False, 66.0, False)
    assert controller.calibrating_since is None


@pytest.mark.parametrize(
    ("days", "last_cutoff", "plan_heat", "equivalent"),
    [
        (0, None, False, 64.4),  # 0: never
        (7, NOW - timedelta(days=2), False, 64.4),  # a cut-off seen recently
        (7, None, True, 64.4),  # the plan still heats
        (7, None, False, 60.0),  # the plan stopped before a full charge
    ],
)
async def test_no_calibration(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    days: int,
    last_cutoff: datetime | None,
    plan_heat: bool,
    equivalent: float,
) -> None:
    freezer.move_to(NOW)
    await _setup(hass, mock_entry, days)
    controller = mock_entry.runtime_data.controller
    _heating_from_the_plan(mock_entry)
    tank = replace(_full(mock_entry, last_cutoff), equivalent_temperature=equivalent)
    assert controller._calibration(NOW, tank, plan_heat, 64.0, False) is plan_heat
    assert controller.calibrating_since is None
    # Not heating from the plan before: never.
    controller.state.desired = False
    assert (
        controller._calibration(NOW, _full(mock_entry, None), False, 64.0, False)
        is False
    )


async def test_cutoff_sensor_attributes(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    entity_registry_enabled_by_default: None,
    freezer: FrozenDateTimeFactory,
) -> None:
    freezer.move_to(NOW)
    await _setup(hass, mock_entry)
    model = mock_entry.runtime_data.model
    model._cutoffs = [(NOW - timedelta(days=1), 64.62), (NOW, 64.79)]
    model._heating_peak = 65.17
    await mock_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    attributes = hass.states.get(CUTOFF).attributes
    assert float(hass.states.get(CUTOFF).state) == pytest.approx(64.7, abs=0.01)
    assert attributes["samples"] == [64.6, 64.8]
    assert attributes["last_cutoff"] == NOW.isoformat()
    assert attributes["heating_peak"] == 65.2
    assert attributes["temperature_ceiling"] == 66.2
    assert attributes["calibration_due"] is False
    assert attributes["calibrating"] is False
