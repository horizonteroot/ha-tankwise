"""Reclose margin of the thermostat inside Home Assistant."""

from __future__ import annotations

from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.tankwise import coordination_data
from custom_components.tankwise.const import (
    CONF_CUTOFF_TEMPERATURE,
    CONF_ENERGY_SENSOR,
    CONF_REGULATOR_SENSOR,
    DEFAULT_PARAMETERS,
)

from .conftest import ENERGY, REGULATOR, TEMPERATURE
from .test_cutoff import Heater, _heating

SENSOR = "sensor.tankwise_cutoff_temperature"


pytestmark = pytest.mark.usefixtures("entity_registry_enabled_by_default")


@pytest.fixture
def entry_options() -> dict[str, Any]:
    """Options with the energy sensor, the PWM output and a 47 °C cut-off."""
    return {
        **DEFAULT_PARAMETERS,
        CONF_ENERGY_SENSOR: ENERGY,
        CONF_REGULATOR_SENSOR: REGULATOR,
        CONF_CUTOFF_TEMPERATURE: 47.0,
    }


async def _cut(heater: Heater) -> None:
    """The thermostat cuts with the regulator still asking for power."""
    await heater.wait(27)
    heater.set_power(1.8)
    for _ in range(6):
        await heater.wait(60)


async def _cool(hass: HomeAssistant, heater: Heater, to: float) -> None:
    """Five hours at rest: slow enough not to be a draw (0.4 °C/h for 2 °C)."""
    steps = 300
    for step in range(1, steps + 1):
        temperature = 46.5 + (to - 46.5) * step / steps
        hass.states.async_set(
            TEMPERATURE, f"{temperature:.2f}", {"unit_of_measurement": "°C"}
        )
        await heater.wait(60)


async def test_reclose_is_learned_shown_and_saved(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, mock_entry: MockConfigEntry
) -> None:
    """A reclose with heat on offer gives a sample; it survives a restart."""
    heater = await _heating(hass, freezer, mock_entry)
    coordinator = mock_entry.runtime_data
    attributes = hass.states.get(SENSOR).attributes
    assert attributes["reclose_margin"] == 3.0
    assert attributes["reclose_samples"] == []
    assert attributes["last_reclose_rejection"] is None

    await _cut(heater)
    assert coordinator.data.tank.last_cutoff is not None
    assert coordinator.reclose.samples == ()
    # The regulator keeps asking for power (100 %) while the tank cools.
    await _cool(hass, heater, 44.5)
    assert coordinator.reclose.samples == ()
    heater.set_power(1441.0)  # the thermostat closes again
    await heater.wait(60)

    tank = coordinator.data.tank
    (drop,) = coordinator.reclose.samples
    assert drop == pytest.approx(tank.cutoff_temperature - 44.5, abs=0.5)
    assert drop > 1.5
    attributes = hass.states.get(SENSOR).attributes
    assert attributes["reclose_samples"] == [round(drop, 1)]
    assert attributes["reclose_margin"] == round(coordinator.reclose.margin, 1)
    margin = coordinator.reclose.margin
    assert margin != 3.0

    # A restart: the samples come back from the store.
    assert await hass.config_entries.async_reload(mock_entry.entry_id)
    await hass.async_block_till_done()
    restored = mock_entry.runtime_data
    assert restored is not coordinator
    assert restored.reclose.samples == (drop,)
    assert restored.reclose.margin == margin
    assert hass.states.get(SENSOR).attributes["reclose_margin"] == round(margin, 1)

    # And the margin is the one `accepts_heat` uses.
    cutoff = tank.cutoff_temperature
    just_above = cutoff - margin + 0.1
    assert just_above < cutoff - coordination_data.FULL_MARGIN
    assert (
        coordination_data.accepts_heat(
            just_above, cutoff, heating=False, cut_open=True, margin=margin
        )
        is False
    )


async def test_reclose_without_heat_on_offer_is_not_learned(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, mock_entry: MockConfigEntry
) -> None:
    """The regulator stopped asking: the element starts when it asks again."""
    heater = await _heating(hass, freezer, mock_entry)
    coordinator = mock_entry.runtime_data
    await _cut(heater)
    heater.set_manual(False)
    await _cool(hass, heater, 44.5)
    heater.set_manual(True)
    heater.set_power(1441.0)
    await heater.wait(60)
    await heater.wait(60)
    assert coordinator.reclose.samples == ()
    assert coordinator.reclose.last_rejection == "not_offered"
    attributes = hass.states.get(SENSOR).attributes
    assert attributes["last_reclose_rejection"] == "not_offered"
    assert attributes["reclose_margin"] == 3.0


async def test_reset_of_the_tank_forgets_the_margin(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, mock_entry: MockConfigEntry
) -> None:
    """A new water heater has its own thermostat."""
    heater = await _heating(hass, freezer, mock_entry)
    coordinator = mock_entry.runtime_data
    await _cut(heater)
    await _cool(hass, heater, 44.5)
    heater.set_power(1441.0)
    await heater.wait(60)
    assert len(coordinator.reclose.samples) == 1
    await coordinator.async_reset_learning("tank")
    await hass.async_block_till_done()
    assert mock_entry.runtime_data.reclose.samples == ()
