"""Tests for the TankWise config and options flow."""

from __future__ import annotations

import ast
from collections.abc import Generator
import importlib.util
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, InvalidData
import pytest
from pytest_homeassistant.common import MockConfigEntry
import voluptuous as vol

from custom_components.tankwise_heater import config_flow
from custom_components.tankwise_heater.const import (
    CONF_AMBIENT_SENSOR,
    CONF_AMBIENT_TEMPERATURE,
    CONF_APPOINTMENTS,
    CONF_COOPERATIVE_MODE,
    CONF_CUTOFF_POWER_THRESHOLD,
    CONF_CUTOFF_TEMPERATURE,
    CONF_ENERGY_SENSOR,
    CONF_EXPORT_POWER_SENSOR,
    CONF_GRID_EXPORT_SENSOR,
    CONF_GRID_IMPORT_SENSOR,
    CONF_HEATER_SWITCH,
    CONF_HOT_WATER_FLOW_SENSOR,
    CONF_HOT_WATER_VOLUME_SENSOR,
    CONF_INJECTION_PRICE_SENSOR,
    CONF_INLET_MAX_AGE,
    CONF_INLET_MIN_DRAW_VOLUME,
    CONF_MAINS_SENSOR_PLACEMENT,
    CONF_MAINS_TEMPERATURE_SENSOR,
    CONF_MANUAL_MODE_SWITCH,
    CONF_MASTER_ENTITY,
    CONF_OCCUPANCY_ENTITY,
    CONF_POWER_SENSOR,
    CONF_PRICE_SENSOR,
    CONF_PROFILE_DAYS,
    CONF_PROFILE_MODE,
    CONF_RATED_POWER,
    CONF_REGULATOR_ACTIVE_MODES,
    CONF_REGULATOR_MODE_ENTITY,
    CONF_REGULATOR_OUTPUT_SWITCH,
    CONF_REGULATOR_RESTART_REASON_SENSOR,
    CONF_REGULATOR_SENSOR,
    CONF_REGULATOR_UPTIME_SENSOR,
    CONF_TEMPERATURE_SENSOR,
    CONF_VOLUME,
    CONF_WATER_REGION,
    CONF_WORKDAY_ENTITY,
    CONFIG_ENTRY_MINOR_VERSION,
    CONFIG_ENTRY_VERSION,
    DEFAULT_PARAMETERS,
    DOMAIN,
)

from .conftest import (
    AMBIENT,
    ENERGY,
    EXPORT_POWER,
    GRID_EXPORT,
    GRID_IMPORT,
    HEATER_SWITCH,
    INJECTION,
    MANUAL,
    MASTER,
    OCCUPANCY,
    OUTPUT,
    POWER,
    PRICE,
    REGULATOR,
    REQUIRED_INPUT,
    TEMPERATURE,
    set_input_states,
    set_optional_states,
)

REGION = "canary_islands"
ALL_OPTIONAL = {
    CONF_ENERGY_SENSOR: ENERGY,
    CONF_REGULATOR_SENSOR: REGULATOR,
    CONF_MASTER_ENTITY: MASTER,
    CONF_OCCUPANCY_ENTITY: OCCUPANCY,
    CONF_INJECTION_PRICE_SENSOR: INJECTION,
    CONF_GRID_IMPORT_SENSOR: GRID_IMPORT,
    CONF_GRID_EXPORT_SENSOR: GRID_EXPORT,
    CONF_EXPORT_POWER_SENSOR: EXPORT_POWER,
    CONF_REGULATOR_OUTPUT_SWITCH: OUTPUT,
    CONF_AMBIENT_SENSOR: AMBIENT,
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


async def _start_flow(hass: HomeAssistant) -> str:
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert result["errors"] == {}
    return result["flow_id"]


async def _submit_required(hass: HomeAssistant, flow_id: str) -> dict[str, Any]:
    """Submit the required inputs and, once they are valid, the water region."""
    result = await hass.config_entries.flow.async_configure(flow_id, REQUIRED_INPUT)
    if result.get("step_id") == "region":
        result = await hass.config_entries.flow.async_configure(
            flow_id, {CONF_WATER_REGION: REGION}
        )
    return result


async def test_region_is_chosen_without_a_default(
    hass: HomeAssistant, mock_setup_entry: AsyncMock
) -> None:
    """The mains water region is asked for, with no value chosen beforehand."""
    set_input_states(hass)
    flow_id = await _start_flow(hass)
    result = await hass.config_entries.flow.async_configure(flow_id, REQUIRED_INPUT)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "region"
    (key,) = result["data_schema"].schema
    assert key == CONF_WATER_REGION
    assert key.default is vol.UNDEFINED
    assert key.description is None  # nothing suggested either
    with pytest.raises(InvalidData):
        await hass.config_entries.flow.async_configure(flow_id, {})

    result = await hass.config_entries.flow.async_configure(
        flow_id, {CONF_WATER_REGION: REGION}
    )
    assert result["step_id"] == "inputs"
    result = await hass.config_entries.flow.async_configure(flow_id, {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["options"][CONF_WATER_REGION] == REGION
    assert result["options"][CONF_COOPERATIVE_MODE] is False


async def test_full_flow(hass: HomeAssistant, mock_setup_entry: AsyncMock) -> None:
    """Valid inputs create a version 2 entry with default parameters."""
    set_input_states(hass)
    set_optional_states(hass)
    flow_id = await _start_flow(hass)

    result = await _submit_required(hass, flow_id)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "inputs"

    result = await hass.config_entries.flow.async_configure(flow_id, ALL_OPTIONAL)
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Water heater"
    assert result["data"] == REQUIRED_INPUT
    assert result["options"] == {
        **DEFAULT_PARAMETERS,
        CONF_WATER_REGION: REGION,
        **ALL_OPTIONAL,
    }
    assert result["result"].unique_id == TEMPERATURE
    assert result["result"].version == 2
    assert len(mock_setup_entry.mock_calls) == 1


async def test_flow_uses_no_deprecated_constant(
    hass: HomeAssistant,
    mock_setup_entry: AsyncMock,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Neither importing the flow nor running it logs a deprecation for TankWise.

    Home Assistant warns about a deprecated constant once, when the module
    that uses it reads it. The flow module is already imported by now, so it
    is loaded again from its file, under another name, to see that warning.
    """
    source = Path(config_flow.__file__)
    spec = importlib.util.spec_from_file_location(
        f"{config_flow.__package__}.config_flow_reloaded", source
    )
    assert spec is not None and spec.loader is not None
    handler = config_entries.HANDLERS[DOMAIN]
    try:
        spec.loader.exec_module(importlib.util.module_from_spec(spec))
    finally:
        # Loading the copy registered its flow class: put the real one back.
        config_entries.HANDLERS[DOMAIN] = handler

    set_input_states(hass)
    set_optional_states(hass)
    flow_id = await _start_flow(hass)
    await _submit_required(hass, flow_id)
    result = await hass.config_entries.flow.async_configure(flow_id, ALL_OPTIONAL)
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY

    deprecations = [
        record.getMessage()
        for record in caplog.records
        if "deprecated" in record.getMessage() and DOMAIN in record.getMessage()
    ]
    assert deprecations == []
    assert "ATTR_STATE_CLASS" not in _sensor_imports(source)


def _sensor_imports(source: Path) -> set[str]:
    """Return the names a module imports from the sensor platform."""
    return {
        alias.name
        for node in ast.walk(ast.parse(source.read_text(encoding="utf-8")))
        if isinstance(node, ast.ImportFrom)
        and node.module == "homeassistant.components.sensor"
        for alias in node.names
    }


async def test_flow_without_optional_inputs(
    hass: HomeAssistant, mock_setup_entry: AsyncMock
) -> None:
    """All optional inputs (even the energy sensor) can be skipped."""
    set_input_states(hass)
    flow_id = await _start_flow(hass)
    await _submit_required(hass, flow_id)
    result = await hass.config_entries.flow.async_configure(flow_id, {})

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["options"] == {**DEFAULT_PARAMETERS, CONF_WATER_REGION: REGION}


@pytest.mark.parametrize(
    ("states", "field", "error"),
    [
        ({"temperature_unit": "W"}, CONF_TEMPERATURE_SENSOR, "invalid_unit"),
        ({"power_unit": "kWh"}, CONF_POWER_SENSOR, "invalid_unit"),
        ({"price": "cheap"}, CONF_PRICE_SENSOR, "not_numeric"),
    ],
)
async def test_invalid_required_input(
    hass: HomeAssistant,
    mock_setup_entry: AsyncMock,
    states: dict[str, str],
    field: str,
    error: str,
) -> None:
    """Inputs with a wrong unit or state are rejected, then recover."""
    set_input_states(hass, **states)
    flow_id = await _start_flow(hass)
    result = await _submit_required(hass, flow_id)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {field: error}

    set_input_states(hass)
    result = await _submit_required(hass, flow_id)
    assert result["step_id"] == "inputs"


async def test_unavailable_price_is_accepted(
    hass: HomeAssistant, mock_setup_entry: AsyncMock
) -> None:
    """The price sensor may be momentarily unavailable during setup."""
    set_input_states(hass, price="unavailable")
    flow_id = await _start_flow(hass)
    result = await _submit_required(hass, flow_id)
    assert result["step_id"] == "inputs"


@pytest.mark.parametrize("missing", [TEMPERATURE, POWER, HEATER_SWITCH, MANUAL, PRICE])
async def test_missing_required_entity(
    hass: HomeAssistant, mock_setup_entry: AsyncMock, missing: str
) -> None:
    set_input_states(hass)
    hass.states.async_remove(missing)
    flow_id = await _start_flow(hass)
    result = await _submit_required(hass, flow_id)
    field = next(key for key, value in REQUIRED_INPUT.items() if value == missing)
    assert result["errors"] == {field: "entity_not_found"}


async def test_alternative_units_accepted(
    hass: HomeAssistant, mock_setup_entry: AsyncMock
) -> None:
    set_input_states(hass, temperature_unit="°F", power_unit="kW")
    flow_id = await _start_flow(hass)
    result = await _submit_required(hass, flow_id)
    assert result["step_id"] == "inputs"


@pytest.mark.parametrize(
    ("field", "entity_id", "state", "attributes", "error"),
    [
        (CONF_ENERGY_SENSOR, ENERGY, "1", {"unit_of_measurement": "W"}, "invalid_unit"),
        (
            CONF_ENERGY_SENSOR,
            ENERGY,
            "1",
            {"unit_of_measurement": "kWh", "state_class": "measurement"},
            "invalid_state_class",
        ),
        (
            CONF_GRID_IMPORT_SENSOR,
            GRID_IMPORT,
            "1",
            {"unit_of_measurement": "kWh"},
            "invalid_state_class",
        ),
        (
            CONF_EXPORT_POWER_SENSOR,
            EXPORT_POWER,
            "1",
            {"unit_of_measurement": "kWh"},
            "invalid_unit",
        ),
        (
            CONF_AMBIENT_SENSOR,
            AMBIENT,
            "18",
            {"unit_of_measurement": "%"},
            "invalid_unit",
        ),
        (
            CONF_REGULATOR_SENSOR,
            REGULATOR,
            "50",
            {"unit_of_measurement": "W"},
            "invalid_unit",
        ),
        (CONF_INJECTION_PRICE_SENSOR, INJECTION, "free", {}, "not_numeric"),
        (CONF_OCCUPANCY_ENTITY, "input_boolean.nowhere", None, {}, "entity_not_found"),
    ],
)
async def test_invalid_optional_input(
    hass: HomeAssistant,
    mock_setup_entry: AsyncMock,
    field: str,
    entity_id: str,
    state: str | None,
    attributes: dict[str, str],
    error: str,
) -> None:
    set_input_states(hass)
    set_optional_states(hass)
    if state is not None:
        hass.states.async_set(entity_id, state, attributes)
    flow_id = await _start_flow(hass)
    await _submit_required(hass, flow_id)
    result = await hass.config_entries.flow.async_configure(flow_id, {field: entity_id})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {field: error}


async def test_unitless_regulator_is_accepted(
    hass: HomeAssistant, mock_setup_entry: AsyncMock
) -> None:
    set_input_states(hass)
    hass.states.async_set(REGULATOR, "50")
    flow_id = await _start_flow(hass)
    await _submit_required(hass, flow_id)
    result = await hass.config_entries.flow.async_configure(
        flow_id, {CONF_REGULATOR_SENSOR: REGULATOR}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_already_configured(
    hass: HomeAssistant, mock_setup_entry: AsyncMock, mock_entry: MockConfigEntry
) -> None:
    mock_entry.add_to_hass(hass)
    set_input_states(hass)
    flow_id = await _start_flow(hass)
    result = await _submit_required(hass, flow_id)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def _options_menu(hass: HomeAssistant, entry: MockConfigEntry, choice: str):
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.MENU
    assert result["menu_options"] == [
        "parameters",
        "inputs",
        "actuator",
        "appointments",
    ]
    return await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": choice}
    )


async def test_options_parameters_with_advanced_section(
    hass: HomeAssistant, mock_setup_entry: AsyncMock, mock_entry: MockConfigEntry
) -> None:
    """Volume and region on top; learned initial values folded away."""
    mock_entry.add_to_hass(hass)
    result = await _options_menu(hass, mock_entry, "parameters")
    assert result["step_id"] == "parameters"
    schema_keys = [str(key) for key in result["data_schema"].schema]
    assert schema_keys == [
        CONF_VOLUME,
        CONF_WATER_REGION,
        "probe_position",
        "rescue",
        "boost_as_shortage",
        "cooperative_mode",
        "safety_automations",
        "anti_legionella_away",
        "anti_legionella_return",
        "solar_heating_away",
        "grid_allowance",
        "appointment_margin_at_good_price",
        "recalibration_max_cost",
        "guardian_minutes",
        "notify_events",
        "notify_targets",
        "notify_risk_debounce",
        "notify_probe_minutes",
        "notify_probe_restarts",
        "probe_backup",
        "probe_backup_hours",
        "advanced",
    ]

    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            CONF_VOLUME: 150.0,
            CONF_WATER_REGION: "mainland",
            "probe_position": "sheath",
            "rescue": False,
            "boost_as_shortage": True,
            "cooperative_mode": True,
            "safety_automations": ["automation.stuck_triac_cut"],
            "anti_legionella_away": "solar_only",
            "anti_legionella_return": False,
            "solar_heating_away": False,
            "grid_allowance": False,
            "appointment_margin_at_good_price": True,
            "recalibration_max_cost": 0.25,
            "guardian_minutes": 30.0,
            "notify_events": ["guardian", "shortage", "return_flush"],
            "notify_targets": ["notify.mobile_app_phone"],
            "notify_risk_debounce": 15.0,
            "notify_probe_minutes": 8.0,
            "notify_probe_restarts": 4.0,
            "probe_backup": True,
            "probe_backup_hours": 8.0,
            "advanced": {
                CONF_RATED_POWER: 2000.0,
                CONF_AMBIENT_TEMPERATURE: 15.0,
                CONF_CUTOFF_TEMPERATURE: 65.0,
                CONF_CUTOFF_POWER_THRESHOLD: 40.0,
                CONF_PROFILE_MODE: "weekday",
                CONF_PROFILE_DAYS: 20.0,
                "regulator_margin": 5.0,
                "safety_cut_entity": "binary_sensor.heater_safety_cut",
                "cutoff_calibration_days": 0.0,
                "usable_factor_default": 0.8,
                "probe_volume_below": 25.0,
                "useful_temperature_margin": 1.5,
                "rescue_margin_liters": 8.0,
                "billing_day": 15.0,
                "energy_term_factor": 0.6,
                "outlet_purge_liters": 1.2,
                "shortage_min_liters": 4.0,
                "shortage_min_wh": 80.0,
                "model_error_min_liters": 8.0,
                "solar_deviation_threshold": 40.0,
                "solar_deviation_minutes": 20.0,
                "guests_liters_per_person": 50.0,
                "reference_thermostat_temperature": 58.0,
                "reference_thermostat_hysteresis": 6.0,
            },
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert mock_entry.options == {
        "anti_legionella_away": "solar_only",
        "anti_legionella_return": False,
        "solar_heating_away": False,
        "grid_allowance": False,
        "solar_deviation_threshold": 40,
        "solar_deviation_minutes": 20,
        "guardian_minutes": 30,
        "notify_events": ["guardian", "shortage", "return_flush"],
        "notify_targets": ["notify.mobile_app_phone"],
        "notify_risk_debounce": 15,
        "notify_probe_minutes": 8,
        "notify_probe_restarts": 4,
        "probe_backup": True,
        "probe_backup_hours": 8,
        "outlet_purge_liters": 1.2,
        "shortage_min_liters": 4.0,
        "shortage_min_wh": 80,
        "model_error_min_liters": 8.0,
        "guests_liters_per_person": 50.0,
        "appointment_margin_at_good_price": True,
        "recalibration_max_cost": 0.25,
        "reference_thermostat_temperature": 58.0,
        "reference_thermostat_hysteresis": 6.0,
        CONF_VOLUME: 150,
        CONF_WATER_REGION: "mainland",
        "probe_position": "sheath",
        CONF_RATED_POWER: 2000,
        CONF_AMBIENT_TEMPERATURE: 15.0,
        CONF_CUTOFF_TEMPERATURE: 65.0,
        CONF_CUTOFF_POWER_THRESHOLD: 40,
        CONF_PROFILE_MODE: "weekday",
        CONF_PROFILE_DAYS: 20,
        "regulator_margin": 5,
        "safety_cut_entity": "binary_sensor.heater_safety_cut",
        "cutoff_calibration_days": 0,
        "usable_factor_default": 0.8,
        "probe_volume_below": 25,
        "useful_temperature_margin": 1.5,
        "rescue_margin_liters": 8,
        "billing_day": 15,
        "energy_term_factor": 0.6,
        "rescue": False,
        "boost_as_shortage": True,
        "cooperative_mode": True,
        "safety_automations": ["automation.stuck_triac_cut"],
        CONF_ENERGY_SENSOR: ENERGY,  # inputs are kept
        "actuator_type": "regulator",  # and so is the actuator
    }
    assert isinstance(mock_entry.options[CONF_PROFILE_DAYS], int)

    # The fields cleared: the list is stored empty and the entity as none,
    # not kept.
    result = await _options_menu(hass, mock_entry, "parameters")
    schema = result["data_schema"].schema
    advanced = [str(key) for key in schema["advanced"].schema.schema]
    top = [str(key) for key in schema if str(key) != "advanced"]
    values = {
        key: mock_entry.options[key] for key in top if key != "safety_automations"
    }
    assert "safety_cut_entity" in advanced
    values["advanced"] = {
        key: mock_entry.options[key] for key in advanced if key != "safety_cut_entity"
    }
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], values
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert mock_entry.options["safety_automations"] == []
    assert mock_entry.options["safety_cut_entity"] is None


async def test_options_inputs(
    hass: HomeAssistant, mock_setup_entry: AsyncMock, mock_entry: MockConfigEntry
) -> None:
    """Inputs replace the previous inputs and keep the parameters."""
    mock_entry.add_to_hass(hass)
    set_input_states(hass)
    set_optional_states(hass)
    hass.states.async_set("binary_sensor.workday_sensor", "on")
    result = await _options_menu(hass, mock_entry, "inputs")
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            CONF_AMBIENT_SENSOR: AMBIENT,
            CONF_WORKDAY_ENTITY: "binary_sensor.workday_sensor",
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert mock_entry.options == {
        **DEFAULT_PARAMETERS,
        CONF_AMBIENT_SENSOR: AMBIENT,
        CONF_WORKDAY_ENTITY: "binary_sensor.workday_sensor",
    }


async def test_options_regulator_health_inputs(
    hass: HomeAssistant, mock_setup_entry: AsyncMock, mock_entry: MockConfigEntry
) -> None:
    """Mode, heating modes, uptime and restart reason of the regulator."""
    mock_entry.add_to_hass(hass)
    set_input_states(hass)
    hass.states.async_set("select.diverter_mode", "Auto")
    hass.states.async_set("sensor.diverter_uptime", "120", {"unit_of_measurement": "s"})
    hass.states.async_set("sensor.diverter_restart_reason", "power-on event")
    result = await _options_menu(hass, mock_entry, "inputs")
    health = {
        CONF_REGULATOR_MODE_ENTITY: "select.diverter_mode",
        CONF_REGULATOR_ACTIVE_MODES: ["Auto", "Manual", "Boost"],
        CONF_REGULATOR_UPTIME_SENSOR: "sensor.diverter_uptime",
        CONF_REGULATOR_RESTART_REASON_SENSOR: "sensor.diverter_restart_reason",
    }
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], health
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert mock_entry.options == {**DEFAULT_PARAMETERS, **health}


METER = "sensor.hot_water_meter_total"
FLOW = "sensor.hot_water_meter_flow"


async def test_options_inlet_pipe_sensor(
    hass: HomeAssistant, mock_setup_entry: AsyncMock, mock_entry: MockConfigEntry
) -> None:
    """A cold water sensor on the inlet pipe needs the flow rate; its settings
    are stored only when they are not the defaults."""
    mock_entry.add_to_hass(hass)
    set_input_states(hass)
    inlet = "sensor.cold_water_inlet_temperature"
    hass.states.async_set(inlet, "19.5", {"unit_of_measurement": "°C"})
    hass.states.async_set(FLOW, "0.0", {"unit_of_measurement": "L/min"})
    pipe = {CONF_MAINS_TEMPERATURE_SENSOR: inlet, CONF_MAINS_SENSOR_PLACEMENT: "pipe"}
    result = await _options_menu(hass, mock_entry, "inputs")
    result = await hass.config_entries.options.async_configure(result["flow_id"], pipe)
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_HOT_WATER_FLOW_SENSOR: "required_for_pipe"}
    # In the cistern it does not.
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {**pipe, CONF_MAINS_SENSOR_PLACEMENT: "cistern"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    # With the flow rate, and the defaults (5 L, 7 days): nothing else stored.
    pipe[CONF_HOT_WATER_FLOW_SENSOR] = FLOW
    result = await _options_menu(hass, mock_entry, "inputs")
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {**pipe, CONF_INLET_MIN_DRAW_VOLUME: 5, CONF_INLET_MAX_AGE: 7},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert mock_entry.options == {**DEFAULT_PARAMETERS, **pipe}
    result = await _options_menu(hass, mock_entry, "inputs")
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {**pipe, CONF_INLET_MIN_DRAW_VOLUME: 8.5, CONF_INLET_MAX_AGE: 14},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert mock_entry.options == {
        **DEFAULT_PARAMETERS,
        **pipe,
        CONF_INLET_MIN_DRAW_VOLUME: 8.5,
        CONF_INLET_MAX_AGE: 14,
    }


@pytest.mark.parametrize(
    ("unit", "state_class"),
    [("L", None), ("m³", "total_increasing"), ("L", "total")],
)
async def test_options_hot_water_meter(
    hass: HomeAssistant,
    mock_setup_entry: AsyncMock,
    mock_entry: MockConfigEntry,
    unit: str,
    state_class: str | None,
) -> None:
    """A cumulative volume, with or without a state class, and its flow."""
    mock_entry.add_to_hass(hass)
    set_input_states(hass)
    attributes = {"unit_of_measurement": unit, "device_class": "water"}
    if state_class is not None:
        attributes["state_class"] = state_class
    hass.states.async_set(METER, "351924", attributes)
    hass.states.async_set(FLOW, "0.0", {"unit_of_measurement": "L/min"})
    result = await _options_menu(hass, mock_entry, "inputs")
    meter = {CONF_HOT_WATER_VOLUME_SENSOR: METER, CONF_HOT_WATER_FLOW_SENSOR: FLOW}
    result = await hass.config_entries.options.async_configure(result["flow_id"], meter)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert mock_entry.options == {**DEFAULT_PARAMETERS, **meter}


@pytest.mark.parametrize(
    ("volume", "flow", "errors"),
    [
        # An instantaneous reading is not a cumulative volume.
        (
            {"unit_of_measurement": "L", "state_class": "measurement"},
            {"unit_of_measurement": "L/min"},
            {CONF_HOT_WATER_VOLUME_SENSOR: "invalid_state_class"},
        ),
        (
            {"unit_of_measurement": "kWh"},
            {"unit_of_measurement": "L/min"},
            {CONF_HOT_WATER_VOLUME_SENSOR: "invalid_unit"},
        ),
        (
            {"unit_of_measurement": "L"},
            {"unit_of_measurement": "L"},
            {CONF_HOT_WATER_FLOW_SENSOR: "invalid_unit"},
        ),
    ],
)
async def test_options_hot_water_meter_invalid(
    hass: HomeAssistant,
    mock_setup_entry: AsyncMock,
    mock_entry: MockConfigEntry,
    volume: dict[str, str],
    flow: dict[str, str],
    errors: dict[str, str],
) -> None:
    mock_entry.add_to_hass(hass)
    set_input_states(hass)
    hass.states.async_set(METER, "351924", volume)
    hass.states.async_set(FLOW, "0.0", flow)
    result = await _options_menu(hass, mock_entry, "inputs")
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {CONF_HOT_WATER_VOLUME_SENSOR: METER, CONF_HOT_WATER_FLOW_SENSOR: FLOW},
    )
    assert result["errors"] == errors


async def test_options_inputs_invalid(
    hass: HomeAssistant, mock_setup_entry: AsyncMock, mock_entry: MockConfigEntry
) -> None:
    mock_entry.add_to_hass(hass)
    set_input_states(hass)
    hass.states.async_set(AMBIENT, "18", {"unit_of_measurement": "W"})
    result = await _options_menu(hass, mock_entry, "inputs")
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_AMBIENT_SENSOR: AMBIENT}
    )
    assert result["errors"] == {CONF_AMBIENT_SENSOR: "invalid_unit"}


APPOINTMENT_INPUT = {
    "name": "Morning shower",
    "time": "06:30:00",
    "days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
    "duration": 60.0,
    "liters": 60.0,
    "enabled": True,
}


async def _appointments_menu(hass: HomeAssistant, entry: MockConfigEntry):
    result = await _options_menu(hass, entry, "appointments")
    assert result["type"] is FlowResultType.MENU
    return result


async def test_add_edit_and_remove_appointments(
    hass: HomeAssistant, mock_setup_entry: AsyncMock, mock_entry: MockConfigEntry
) -> None:
    mock_entry.add_to_hass(hass)

    result = await _appointments_menu(hass, mock_entry)
    assert result["menu_options"] == ["add_appointment"]
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "add_appointment"}
    )
    assert result["step_id"] == "appointment"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], APPOINTMENT_INPUT
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    [item] = mock_entry.options[CONF_APPOINTMENTS]
    assert item["name"] == "Morning shower"
    assert item["time"] == "06:30"
    assert item["liters"] == 60.0
    assert item["duration"] == 60
    appointment_id = item["id"]
    assert mock_entry.options[CONF_ENERGY_SENSOR] == ENERGY

    result = await _appointments_menu(hass, mock_entry)
    assert result["menu_options"] == [
        "add_appointment",
        "edit_appointment",
        "remove_appointment",
    ]
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "edit_appointment"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"appointment": appointment_id}
    )
    assert result["step_id"] == "appointment"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            **APPOINTMENT_INPUT,
            "time": "07:00:00",
            "days": ["sat", "sun"],
            "duration": 180,
        },
    )
    [item] = mock_entry.options[CONF_APPOINTMENTS]
    assert item["id"] == appointment_id
    assert item["time"] == "07:00"
    assert item["days"] == ["sat", "sun"]
    assert item["duration"] == 180

    result = await _appointments_menu(hass, mock_entry)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "remove_appointment"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"appointment": [appointment_id]}
    )
    assert mock_entry.options[CONF_APPOINTMENTS] == []


async def test_appointment_validation_and_limit(
    hass: HomeAssistant, mock_setup_entry: AsyncMock, mock_entry: MockConfigEntry
) -> None:
    mock_entry.add_to_hass(hass)
    result = await _appointments_menu(hass, mock_entry)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "add_appointment"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {**APPOINTMENT_INPUT, "days": []}
    )
    assert result["errors"] == {"days": "no_days"}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {**APPOINTMENT_INPUT, "name": "  "}
    )
    assert result["errors"] == {"name": "no_name"}

    hass.config_entries.async_update_entry(
        mock_entry,
        options={
            **mock_entry.options,
            CONF_APPOINTMENTS: [
                {**APPOINTMENT_INPUT, "id": f"id{i}", "time": "06:30"} for i in range(6)
            ],
        },
    )
    result = await _appointments_menu(hass, mock_entry)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "add_appointment"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "too_many_appointments"


async def test_workday_days_need_the_workday_sensor(
    hass: HomeAssistant, mock_setup_entry: AsyncMock, mock_entry: MockConfigEntry
) -> None:
    mock_entry.add_to_hass(hass)

    async def day_options() -> list[str]:
        result = await _appointments_menu(hass, mock_entry)
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], {"next_step_id": "add_appointment"}
        )
        selector = result["data_schema"].schema["days"]
        return [option for option in selector.config["options"]]

    assert "workday" not in await day_options()
    hass.config_entries.async_update_entry(
        mock_entry,
        options={**mock_entry.options, CONF_WORKDAY_ENTITY: "binary_sensor.workday"},
    )
    assert {"workday", "holiday"} <= set(await day_options())


async def test_reconfigure(
    hass: HomeAssistant, mock_setup_entry: AsyncMock, mock_entry: MockConfigEntry
) -> None:
    """The required inputs can be changed; the unique ID follows the probe."""
    mock_entry.add_to_hass(hass)
    set_input_states(hass)
    hass.states.async_set("switch.other_manual", "off")
    hass.states.async_set("sensor.other_probe", "40", {"unit_of_measurement": "°C"})

    result = await mock_entry.start_reconfigure_flow(hass)
    assert result["step_id"] == "reconfigure"
    new_input = {
        **{key: value for key, value in REQUIRED_INPUT.items() if key != "name"},
        CONF_TEMPERATURE_SENSOR: "sensor.other_probe",
        CONF_MANUAL_MODE_SWITCH: "switch.other_manual",
    }
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], new_input
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert mock_entry.data[CONF_TEMPERATURE_SENSOR] == "sensor.other_probe"
    assert mock_entry.data[CONF_MANUAL_MODE_SWITCH] == "switch.other_manual"
    assert mock_entry.data["name"] == "Water heater"
    assert mock_entry.unique_id == "sensor.other_probe"


async def test_reconfigure_completes_missing_inputs(
    hass: HomeAssistant, mock_setup_entry: AsyncMock
) -> None:
    """An entry migrated from 0.2 gets its new required inputs here."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Water heater",
        unique_id=TEMPERATURE,
        version=CONFIG_ENTRY_VERSION,
        minor_version=CONFIG_ENTRY_MINOR_VERSION,
        data={
            "name": "Water heater",
            CONF_TEMPERATURE_SENSOR: TEMPERATURE,
            CONF_POWER_SENSOR: POWER,
        },
        options=dict(DEFAULT_PARAMETERS),
    )
    entry.add_to_hass(hass)
    set_input_states(hass)
    result = await entry.start_reconfigure_flow(hass)
    new_input = {key: value for key, value in REQUIRED_INPUT.items() if key != "name"}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], new_input
    )
    assert result["reason"] == "reconfigure_successful"
    assert entry.data[CONF_HEATER_SWITCH] == HEATER_SWITCH


async def test_reconfigure_invalid_and_duplicate(
    hass: HomeAssistant, mock_setup_entry: AsyncMock, mock_entry: MockConfigEntry
) -> None:
    mock_entry.add_to_hass(hass)
    other = MockConfigEntry(domain=DOMAIN, unique_id="sensor.other_probe", version=2)
    other.add_to_hass(hass)
    set_input_states(hass)
    new_input = {key: value for key, value in REQUIRED_INPUT.items() if key != "name"}

    result = await mock_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**new_input, CONF_POWER_SENSOR: TEMPERATURE}
    )
    assert result["errors"] == {CONF_POWER_SENSOR: "invalid_unit"}

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**new_input, CONF_TEMPERATURE_SENSOR: "sensor.other_probe"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
