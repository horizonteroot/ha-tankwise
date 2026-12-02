"""Resetting the outlet probe calibration (service and button)."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.tankwise.const import DOMAIN
from custom_components.tankwise.model.outlet_calibration import CalibrationSample

from .conftest import set_input_states

OUTLET = "sensor.tankwise_outlet_temperature"
BUTTON = "button.tankwise_reset_outlet_calibration"
SAMPLE = CalibrationSample(
    datetime(2026, 11, 29, 16, 25, tzinfo=UTC), 54.8, 63.0, 21.3, 0.787
)


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    set_input_states(hass, temperature="60.0")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    entry.runtime_data.model.outlet_calibration.samples = [SAMPLE, SAMPLE]
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()


async def test_service_resets_the_calibration(
    hass: HomeAssistant, mock_entry: MockConfigEntry, hass_storage: dict[str, Any]
) -> None:
    await _setup(hass, mock_entry)
    assert hass.states.get(OUTLET).attributes["outlet_calibrated"] is True

    response = await hass.services.async_call(
        DOMAIN, "reset_outlet_calibration", {}, blocking=True, return_response=True
    )
    [result] = response["results"]
    assert result["samples_removed"] == 2
    assert result["calibrated"] is False
    assert result["gain"] is None
    await hass.async_block_till_done()
    attributes = hass.states.get(OUTLET).attributes
    assert attributes["outlet_calibrated"] is False
    assert attributes["outlet_calibration_samples"] == 0
    stored = hass_storage[f"{DOMAIN}.{mock_entry.entry_id}"]["data"]
    calibration = stored["tank"]["outlet_calibration"]
    assert calibration["samples"] == []
    assert calibration["reset_at"] is not None
    assert calibration["immersion"] is False


async def test_service_with_an_immersion_probe(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    await _setup(hass, mock_entry)
    response = await hass.services.async_call(
        DOMAIN,
        "reset_outlet_calibration",
        {"immersion": True},
        blocking=True,
        return_response=True,
    )
    [result] = response["results"]
    assert result["calibrated"] is True
    assert result["gain"] == 1.0
    await hass.async_block_till_done()
    attributes = hass.states.get(OUTLET).attributes
    assert attributes["outlet_calibrated"] is True
    assert attributes["outlet_gain"] == 1.0
    assert attributes["outlet_immersion"] is True


async def test_diagnostic_button_resets_without_immersion(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    await _setup(hass, mock_entry)
    mock_entry.runtime_data.model.outlet_calibration.immersion = True
    await hass.services.async_call(
        "button", "press", {"entity_id": BUTTON}, blocking=True
    )
    await hass.async_block_till_done()
    calibration = mock_entry.runtime_data.model.outlet_calibration
    assert calibration.samples == []
    assert not calibration.immersion
    assert not calibration.calibrated
