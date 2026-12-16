"""Resetting the cut-off calibration (service and button): the rest is kept."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.tankwise.const import DOMAIN

from .conftest import set_input_states

BUTTON = "button.tankwise_reset_cutoff_calibration"
NOW = datetime(2026, 12, 16, 12, 0, tzinfo=UTC)


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    set_input_states(hass, temperature="60.0")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    model = entry.runtime_data.model
    for value in (65.4, 65.6, 65.8):
        model._cutoffs.append((NOW, value))
    model._heater_power_w = 1532.0
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()


async def test_service_forgets_the_cutoff_and_keeps_the_rest(
    hass: HomeAssistant, mock_entry: MockConfigEntry, hass_storage: dict[str, Any]
) -> None:
    await _setup(hass, mock_entry)
    coordinator = mock_entry.runtime_data
    before = coordinator.model.as_dict()
    assert coordinator.data.tank.cutoff_temperature == pytest.approx(65.6, abs=0.1)
    assert len(before["cutoff_samples"]) == 3

    response = await hass.services.async_call(
        DOMAIN, "reset_cutoff_calibration", {}, blocking=True, return_response=True
    )
    [result] = response["results"]
    assert result["cutoff_samples"] == 3
    assert result["config_entry_id"] == mock_entry.entry_id
    await hass.async_block_till_done()

    after = coordinator.model.as_dict()
    assert after["cutoff_samples"] == []
    # Back to the configured cut-off until one is learned again.
    assert coordinator.data.tank.cutoff_temperature == pytest.approx(
        float(mock_entry.options["cutoff_temperature"])
    )
    for key in (
        "ua",
        "loss_windows",
        "heater_power_w",
        "heater_power_samples",
        "capacity_samples",
        "usable_samples",
        "usable_bounds",
        "stratification",
        "mixing",
        "consumptions",
        "margin",
    ):
        assert after[key] == before[key], key
    stored = hass_storage[f"{DOMAIN}.{mock_entry.entry_id}"]["data"]
    assert stored["tank"]["cutoff_samples"] == []
    assert (
        stored["demand"]["observations"]
        == (coordinator.demand.as_dict()["observations"])
    )


async def test_button_resets_the_cutoff(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    await _setup(hass, mock_entry)
    await hass.services.async_call(
        "button", "press", {"entity_id": BUTTON}, blocking=True
    )
    await hass.async_block_till_done()
    assert mock_entry.runtime_data.model.as_dict()["cutoff_samples"] == []
