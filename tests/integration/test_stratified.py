"""A stratified tank in Home Assistant: useful floor, outlet temperature, plan."""

from __future__ import annotations

from unittest.mock import patch

from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.tankwise_heater.const import CONF_HOT_WATER_VOLUME_SENSOR
from custom_components.tankwise_heater.model import planning

from .conftest import set_input_states

METER = "sensor.hot_water_meter_total"
OUTLET = "sensor.tankwise_outlet_temperature"
AVAILABLE = "sensor.tankwise_available_liters"


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await hass.config.async_set_time_zone("Europe/Berlin")
    set_input_states(hass, temperature="56.9")
    hass.states.async_set(METER, "1000", {"unit_of_measurement": "L"})
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, CONF_HOT_WATER_VOLUME_SENSOR: METER}
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def test_stratified_tank_in_home_assistant(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    await _setup(hass, mock_entry)
    coordinator = mock_entry.runtime_data
    assert hass.states.get(AVAILABLE).attributes["stratified"] is False

    # Learned: 15 metered draws where the probe fell half of a mixed tank.
    model = coordinator.model
    model._stratification = [(66.0, 0.5)] * 15
    model._equivalent = 44.3
    model._stratification_offset = 12.6
    with (
        patch.object(
            planning, "build_plan_input", wraps=planning.build_plan_input
        ) as build,
        patch("custom_components.tankwise_heater.planner.build_plan_input", build),
    ):
        await coordinator.async_refresh()
        await coordinator.async_replan("test")
        await hass.async_block_till_done()

    mains = coordinator.data.tank.mains_temperature
    available = hass.states.get(AVAILABLE)
    assert available.attributes["stratified"] is True
    # 0.16.4: the layers 2 °C above the shower temperature are useful.
    assert available.attributes["useful_floor_temperature"] == 42.0
    assert available.attributes["top_temperature"] > 44.3
    # The plan: the energy floor at the mains water, the useful litres from
    # the layers above comfort, with the hot layer above the mean.
    assert build.called
    assert build.call_args.kwargs["comfort_temperature"] == pytest.approx(mains)
    assert build.call_args.kwargs["stratified"] is True
    assert build.call_args.kwargs["comfort_min_temperature"] == 42.0
    assert build.call_args.kwargs["top_excess"] > 0

    outlet = hass.states.get(OUTLET)
    tank = coordinator.data.tank
    assert tank.equivalent_temperature is not None
    assert float(outlet.state) == pytest.approx(
        tank.equivalent_temperature + model._stratification_offset, abs=0.01
    )
    assert float(outlet.state) > tank.equivalent_temperature + 10
    assert outlet.attributes["stratified"] is True
    # Without an outlet probe, decided from the probe as before.
    assert outlet.attributes["stratification_basis"] == "probe_ratio"
    assert outlet.attributes["outlet_stratification_margin"] is None
