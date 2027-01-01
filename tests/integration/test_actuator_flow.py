"""Choosing what switches the heating element: wizard, options, migration."""

from __future__ import annotations

from collections.abc import Generator
from typing import Any
from unittest.mock import AsyncMock, patch

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.tankwise_heater.const import (
    ACTUATOR_NONE,
    ACTUATOR_REGULATOR,
    ACTUATOR_SWITCH,
    CONF_ACTUATOR_SWITCH,
    CONF_ACTUATOR_TYPE,
    CONF_HEATER_SWITCH,
    CONF_MANUAL_MODE_SWITCH,
    CONF_POWER_SENSOR,
    CONF_PRICE_SENSOR,
    CONF_TEMPERATURE_SENSOR,
    CONF_WATER_REGION,
    CONFIG_ENTRY_MINOR_VERSION,
    DEFAULT_PARAMETERS,
    DOMAIN,
    required_input_keys,
)

from .conftest import (
    HEATER_SWITCH,
    MANUAL,
    POWER,
    PRICE,
    REQUIRED_INPUT,
    TEMPERATURE,
    set_input_states,
)

PLUG = "switch.water_heater_plug"
BASE = {
    "name": "Water heater",
    CONF_TEMPERATURE_SENSOR: TEMPERATURE,
    CONF_POWER_SENSOR: POWER,
    CONF_PRICE_SENSOR: PRICE,
}


@pytest.fixture
def mock_setup_entry() -> Generator[AsyncMock]:
    """Avoid setting up (and unloading) the integration in flow tests."""
    with (
        patch(
            "custom_components.tankwise_heater.async_setup_entry", return_value=True
        ) as mock_setup,
        patch(
            "custom_components.tankwise_heater.async_unload_entry", return_value=True
        ),
    ):
        yield mock_setup


async def _wizard(
    hass: HomeAssistant, user_input: dict[str, Any], flow_id: str | None = None
) -> dict[str, Any]:
    """Go through the wizard; a form with errors is returned as it is."""
    if flow_id is None:
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": config_entries.SOURCE_USER}
        )
        flow_id = result["flow_id"]
    result = await hass.config_entries.flow.async_configure(flow_id, user_input)
    if result.get("step_id") != "region":
        return result
    result = await hass.config_entries.flow.async_configure(
        flow_id, {CONF_WATER_REGION: "mainland"}
    )
    assert result["step_id"] == "inputs"
    return await hass.config_entries.flow.async_configure(flow_id, {})


def test_required_inputs_of_each_actuator() -> None:
    regulator = required_input_keys(ACTUATOR_REGULATOR)
    assert {CONF_HEATER_SWITCH, CONF_MANUAL_MODE_SWITCH} <= set(regulator)
    assert required_input_keys(None) == regulator  # entries before 0.21
    for kind in (ACTUATOR_SWITCH, ACTUATOR_NONE):
        assert set(required_input_keys(kind)) == {
            CONF_TEMPERATURE_SENSOR,
            CONF_POWER_SENSOR,
            CONF_PRICE_SENSOR,
        }


async def test_wizard_regulator_is_the_default(
    hass: HomeAssistant, mock_setup_entry: AsyncMock
) -> None:
    """Nothing chosen: a regulator, with the entry it always had."""
    set_input_states(hass)
    result = await _wizard(hass, REQUIRED_INPUT)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == REQUIRED_INPUT
    assert result["options"][CONF_ACTUATOR_TYPE] == ACTUATOR_REGULATOR
    assert CONF_ACTUATOR_SWITCH not in result["options"]
    assert result["result"].minor_version == CONFIG_ENTRY_MINOR_VERSION


@pytest.mark.parametrize("missing", [CONF_HEATER_SWITCH, CONF_MANUAL_MODE_SWITCH])
async def test_wizard_regulator_needs_its_switches(
    hass: HomeAssistant, mock_setup_entry: AsyncMock, missing: str
) -> None:
    set_input_states(hass)
    user_input = {key: value for key, value in REQUIRED_INPUT.items() if key != missing}
    result = await _wizard(hass, user_input)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {missing: "required_for_regulator"}


async def test_wizard_on_off_switch(
    hass: HomeAssistant, mock_setup_entry: AsyncMock
) -> None:
    """A plug only: no regulator entities are asked for."""
    set_input_states(hass)
    hass.states.async_set(PLUG, "off")
    user_input = {**BASE, CONF_ACTUATOR_TYPE: ACTUATOR_SWITCH}

    result = await _wizard(hass, user_input)
    assert result["errors"] == {CONF_ACTUATOR_SWITCH: "required_for_switch"}
    flow_id = result["flow_id"]
    result = await _wizard(
        hass, {**user_input, CONF_ACTUATOR_SWITCH: "switch.nope"}, flow_id
    )
    assert result["errors"] == {CONF_ACTUATOR_SWITCH: "entity_not_found"}

    result = await _wizard(
        hass,
        # A manual mode left over in the form is not kept: there is none.
        {**user_input, CONF_ACTUATOR_SWITCH: PLUG, CONF_MANUAL_MODE_SWITCH: MANUAL},
        flow_id,
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"] == {
        **BASE,
        CONF_HEATER_SWITCH: None,
        CONF_MANUAL_MODE_SWITCH: None,
    }
    assert result["options"][CONF_ACTUATOR_TYPE] == ACTUATOR_SWITCH
    assert result["options"][CONF_ACTUATOR_SWITCH] == PLUG


async def test_wizard_no_actuator(
    hass: HomeAssistant, mock_setup_entry: AsyncMock
) -> None:
    set_input_states(hass)
    result = await _wizard(
        hass,
        {**BASE, CONF_ACTUATOR_TYPE: ACTUATOR_NONE, CONF_HEATER_SWITCH: HEATER_SWITCH},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_HEATER_SWITCH] is None
    assert result["data"][CONF_MANUAL_MODE_SWITCH] is None
    assert result["options"][CONF_ACTUATOR_TYPE] == ACTUATOR_NONE
    assert CONF_ACTUATOR_SWITCH not in result["options"]


async def _options_actuator(
    hass: HomeAssistant, entry: MockConfigEntry, user_input: dict[str, Any]
) -> dict[str, Any]:
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "actuator"}
    )
    assert result["step_id"] == "actuator"
    return await hass.config_entries.options.async_configure(
        result["flow_id"], user_input
    )


async def test_options_change_the_actuator(
    hass: HomeAssistant, mock_setup_entry: AsyncMock, mock_entry: MockConfigEntry
) -> None:
    mock_entry.add_to_hass(hass)
    set_input_states(hass)
    hass.states.async_set(PLUG, "off")
    before = dict(mock_entry.options)

    result = await _options_actuator(
        hass, mock_entry, {CONF_ACTUATOR_TYPE: ACTUATOR_SWITCH}
    )
    assert result["errors"] == {CONF_ACTUATOR_SWITCH: "required_for_switch"}

    result = await _options_actuator(
        hass,
        mock_entry,
        {CONF_ACTUATOR_TYPE: ACTUATOR_SWITCH, CONF_ACTUATOR_SWITCH: PLUG},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert mock_entry.options == {
        **before,
        CONF_ACTUATOR_TYPE: ACTUATOR_SWITCH,
        CONF_ACTUATOR_SWITCH: PLUG,
    }

    # Back to none, then to the regulator: the plug is forgotten, and every
    # other option is as it was.
    result = await _options_actuator(
        hass,
        mock_entry,
        {CONF_ACTUATOR_TYPE: ACTUATOR_NONE, CONF_ACTUATOR_SWITCH: PLUG},
    )
    assert mock_entry.options == {**before, CONF_ACTUATOR_TYPE: ACTUATOR_NONE}
    result = await _options_actuator(
        hass, mock_entry, {CONF_ACTUATOR_TYPE: ACTUATOR_REGULATOR}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert mock_entry.options == before


async def test_options_regulator_needs_the_reconfigure_entities(
    hass: HomeAssistant, mock_setup_entry: AsyncMock
) -> None:
    """A plug-only entry cannot become a regulator without its entities."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Water heater",
        unique_id=TEMPERATURE,
        version=2,
        minor_version=CONFIG_ENTRY_MINOR_VERSION,
        data=dict(BASE),
        options={
            **DEFAULT_PARAMETERS,
            CONF_ACTUATOR_TYPE: ACTUATOR_SWITCH,
            CONF_ACTUATOR_SWITCH: PLUG,
        },
    )
    entry.add_to_hass(hass)
    set_input_states(hass)
    result = await _options_actuator(
        hass, entry, {CONF_ACTUATOR_TYPE: ACTUATOR_REGULATOR}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "regulator_inputs_missing"}
    assert entry.options[CONF_ACTUATOR_TYPE] == ACTUATOR_SWITCH

    # Reconfigure with a plug: the regulator entities are optional, and a
    # power switch can be added or cleared.
    base = {key: value for key, value in BASE.items() if key != "name"}
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**base, CONF_HEATER_SWITCH: HEATER_SWITCH}
    )
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_HEATER_SWITCH] == HEATER_SWITCH
    assert entry.data[CONF_MANUAL_MODE_SWITCH] is None
    result = await entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(result["flow_id"], base)
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_HEATER_SWITCH] is None
    assert entry.data["name"] == "Water heater"


async def test_reconfigure_of_a_regulator_still_needs_both(
    hass: HomeAssistant, mock_setup_entry: AsyncMock, mock_entry: MockConfigEntry
) -> None:
    mock_entry.add_to_hass(hass)
    set_input_states(hass)
    new_input = {
        key: value
        for key, value in REQUIRED_INPUT.items()
        if key not in ("name", CONF_MANUAL_MODE_SWITCH)
    }
    result = await mock_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], new_input
    )
    assert result["errors"] == {CONF_MANUAL_MODE_SWITCH: "required_for_regulator"}
    assert mock_entry.data[CONF_MANUAL_MODE_SWITCH] == MANUAL


async def test_entry_of_0_20_becomes_a_regulator(hass: HomeAssistant) -> None:
    """0.20 → 0.21: the actuator is stored as what it always was."""
    options = {**DEFAULT_PARAMETERS, CONF_WATER_REGION: "mainland"}
    options.pop(CONF_ACTUATOR_TYPE)
    entry = MockConfigEntry(
        domain=DOMAIN,
        version=2,
        minor_version=4,
        data=dict(REQUIRED_INPUT),
        options=options,
    )
    entry.add_to_hass(hass)
    set_input_states(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.minor_version == CONFIG_ENTRY_MINOR_VERSION == 5
    assert entry.options == {**options, CONF_ACTUATOR_TYPE: ACTUATOR_REGULATOR}
    assert dict(entry.data) == REQUIRED_INPUT
    coordinator = entry.runtime_data
    assert coordinator.control_switch == MANUAL
    assert coordinator.heater_switch == HEATER_SWITCH
    assert coordinator.diverts_surplus
    assert hass.states.get("sensor.tankwise_actuator").attributes["type"] == "regulator"
