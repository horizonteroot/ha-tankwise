"""What the card reads: layer profile, target temperature and actuator (0.21)."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant.common import (
    MockConfigEntry,
    async_capture_events,
)

from custom_components.tankwise_heater.const import (
    ACTUATOR_NONE,
    ACTUATOR_SWITCH,
    CONF_ACTUATOR_SWITCH,
    CONF_ACTUATOR_TYPE,
    CONF_HEATER_SWITCH,
    CONF_MANUAL_MODE_SWITCH,
    CONF_REGULATOR_MODE_ENTITY,
    CONF_REGULATOR_SENSOR,
    CONF_VOLUME,
    DOMAIN,
    EVENT_BOOST_FINISHED,
    EVENT_BOOST_STARTED,
    ISSUE_HEATER_SWITCH_OFF,
    ISSUE_MISSING_INPUTS,
)
from custom_components.tankwise_heater.model.optimizer import Plan, PlanSlot
from custom_components.tankwise_heater.model.planning import Mode
from custom_components.tankwise_heater.model.tank import WATER_HEAT_CAPACITY_KWH_PER_L_K
from custom_components.tankwise_heater.sensor import TankTemperatureSensor

from .conftest import (
    HEATER_SWITCH,
    MANUAL,
    POWER,
    REGULATOR,
    TEMPERATURE,
    set_input_states,
)

TANK = "sensor.tankwise_tank_temperature"
STORED = "sensor.tankwise_stored_energy"
TARGET = "sensor.tankwise_target_temperature"
ACTUATOR = "sensor.tankwise_actuator"
ACTIVE = "binary_sensor.tankwise_boost_active"
BOOST = "button.tankwise_boost"
CANCEL = "button.tankwise_cancel_boost"
BOOST_TARGET = "number.tankwise_boost_target"
MAX_TEMPERATURE = "number.tankwise_max_temperature"
PLUG = "switch.water_heater_plug"
MODE_SELECT = "select.diverter_mode"


async def _setup(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    *,
    temperature: str = "60.4",
    mode: Mode = Mode.SHADOW,
    options: dict[str, Any] | None = None,
    data: dict[str, Any] | None = None,
) -> list[ServiceCall]:
    await hass.config.async_set_time_zone("Europe/Berlin")
    set_input_states(hass, temperature=temperature)
    hass.states.async_set(PLUG, "off")
    entry.add_to_hass(hass)
    if options or data is not None:
        hass.config_entries.async_update_entry(
            entry,
            options={**entry.options, **(options or {})},
            data=entry.data if data is None else data,
        )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    calls: list[ServiceCall] = []

    async def _record(call: ServiceCall) -> None:
        calls.append(call)

    # After the setup: the switch platform registers the real services.
    for name in ("turn_on", "turn_off"):
        hass.services.async_register("switch", name, _record)
    await entry.runtime_data.async_set_mode(mode)
    await hass.async_block_till_done()
    return calls


def _orders(calls: list[ServiceCall], entity_id: str) -> list[str]:
    return [call.service for call in calls if call.data["entity_id"] == entity_id]


def _layers_energy(attributes: dict[str, Any]) -> float:
    inlet = attributes["inlet_temperature"]
    return sum(
        layer["volume_l"]
        * (layer["temperature"] - inlet)
        * WATER_HEAT_CAPACITY_KWH_PER_L_K
        for layer in attributes["layers"]
    )


# ----------------------------------------------------------------------
# 1. Layer profile
# ----------------------------------------------------------------------


async def test_hot_uniform_profile(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    await _setup(hass, mock_entry)
    state = hass.states.get(TANK)
    assert float(state.state) == pytest.approx(60.4)
    attributes = state.attributes
    assert attributes["uniform"] is True
    assert attributes["tank_volume_l"] == 100
    assert attributes["layers"] == [{"volume_l": 10.0, "temperature": 60.4}] * 10
    assert attributes["comfort_temperature"] == 38.0
    assert attributes["liters_above_comfort"] == 100.0
    assert attributes["comfort_boundary_height"] == 0.0
    assert attributes["outlet_temperature"] == 60.4
    assert attributes["inlet_temperature"] == pytest.approx(
        hass.states.get("sensor.tankwise_available_liters").attributes[
            "mains_water_temperature"
        ]
    )
    stored = float(hass.states.get(STORED).state)
    assert _layers_energy(attributes) == pytest.approx(stored, abs=0.01)


@pytest.mark.parametrize("volume", [50, 100, 150])
async def test_tepid_stratified_profile(
    hass: HomeAssistant, mock_entry: MockConfigEntry, volume: int
) -> None:
    """Dawn: layers from cool at the bottom to 46 °C at the top, mean 31 °C."""
    await _setup(hass, mock_entry, temperature="31.0", options={CONF_VOLUME: volume})
    coordinator = mock_entry.runtime_data
    model = coordinator.model
    model._stratification = [(66.0, 0.5)] * 15  # learned: stratified
    model._equivalent = 31.0
    model._stratification_offset = 15.0
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    attributes = hass.states.get(TANK).attributes
    assert attributes["uniform"] is False
    assert attributes["tank_volume_l"] == volume
    layers = attributes["layers"]
    assert len(layers) == volume // 10
    assert sum(layer["volume_l"] for layer in layers) == pytest.approx(volume)
    temperatures = [layer["temperature"] for layer in layers]
    assert temperatures == sorted(temperatures)
    mean = float(hass.states.get(TANK).state)
    assert temperatures[0] < mean < temperatures[-1] <= 46.0
    assert 0 < attributes["comfort_boundary_height"] < 1
    assert attributes["liters_above_comfort"] == pytest.approx(
        volume * (1 - attributes["comfort_boundary_height"]), abs=0.2
    )
    # The layers hold the energy of the tank (rounded to 0.1 °C each).
    stored = float(hass.states.get(STORED).state)
    assert _layers_energy(attributes) == pytest.approx(stored, rel=0.01)
    # ... and it is the model's own profile, not one worked out again.
    profile = coordinator.data.tank.profile
    assert [round(layer.temperature, 1) for layer in profile.layers] == temperatures


async def test_profile_without_the_probe(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """No probe: nothing is made up, the sensor is unavailable."""
    await _setup(hass, mock_entry)
    hass.states.async_set(TEMPERATURE, "unavailable")
    await mock_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert mock_entry.runtime_data.data.tank.profile is None
    assert hass.states.get(TANK).state == "unavailable"


def test_the_profile_is_not_recorded() -> None:
    assert {
        "layers",
        "tank_volume_l",
        "liters_above_comfort",
        "comfort_boundary_height",
        "outlet_temperature",
        "inlet_temperature",
    } <= TankTemperatureSensor._unrecorded_attributes


# ----------------------------------------------------------------------
# 3. Target temperature
# ----------------------------------------------------------------------


def _plan(start, temperatures, *, grid=None, solar=None, legionella=None) -> Plan:
    return Plan(
        slots=[
            PlanSlot(
                start=start + timedelta(minutes=15 * index),
                grid_kwh=(grid or {}).get(index, 0.0),
                solar_kwh=(solar or {}).get(index, 0.0),
                solar_allowed=True,
                demand_kwh=0.0,
                temperature=temperature,
                useful_liters=0.0,
                cost=0.0,
                rescue=False,
                block=None,
                shortfall_kwh=0.0,
            )
            for index, temperature in enumerate(temperatures)
        ],
        legionella=legionella,
    )


def _publish(hass: HomeAssistant, entry: MockConfigEntry, plan: Plan | None) -> None:
    coordinator = entry.runtime_data
    coordinator.async_set_updated_data(replace(coordinator.data, plan=plan))


async def test_target_of_the_plan_idle_and_anti_legionella(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to("2026-12-02 02:00:00+01:00")
    await _setup(hass, mock_entry, temperature="31.0")
    start = dt_util.utcnow()

    # Plan: a grid heating at 04:15 up to 42 °C.
    _publish(
        hass,
        mock_entry,
        _plan(
            start,
            [31.0] * 9 + [31.0, 34.7, 38.4, 42.0, 41.9],
            grid={9: 0.385, 10: 0.385, 11: 0.385},
        ),
    )
    await hass.async_block_till_done()
    state = hass.states.get(TARGET)
    assert float(state.state) == 42.0
    assert state.attributes["source"] == "plan"
    assert dt_util.parse_datetime(state.attributes["start"]) == start + timedelta(
        minutes=135
    )
    assert dt_util.parse_datetime(state.attributes["end"]) == start + timedelta(hours=3)
    assert state.attributes["origin"] == "grid"
    assert state.attributes["energy_kwh"] == 1.16
    assert state.attributes["heating"] is False
    assert (state.attributes["minimum"], state.attributes["maximum"]) == (30.0, 72.0)

    # Anti-legionella: the heating that takes the tank to the cycle target.
    _publish(
        hass,
        mock_entry,
        _plan(
            start,
            [50.0, 50.0, 55.0, 60.0, 64.5, 64.0],
            grid={1: 0.4, 2: 0.4, 3: 0.4},
            legionella=(start + timedelta(hours=1), 64.5, 64.5),
        ),
    )
    await hass.async_block_till_done()
    state = hass.states.get(TARGET)
    assert (float(state.state), state.attributes["source"]) == (64.5, "anti_legionella")

    # Idle: nothing from the grid; the surplus expected at 11:00 comes next.
    _publish(
        hass,
        mock_entry,
        _plan(start, [31.0] * 36 + [31.0, 33.0, 35.5], solar={36: 0.3, 37: 0.3}),
    )
    await hass.async_block_till_done()
    state = hass.states.get(TARGET)
    assert (float(state.state), state.attributes["source"]) == (35.5, "idle")
    assert state.attributes["origin"] == "solar"
    assert dt_util.parse_datetime(state.attributes["start"]) == start + timedelta(
        hours=9
    )

    # Idle with nothing expected: what the thermostat allows.
    _publish(hass, mock_entry, _plan(start, [31.0] * 8))
    await hass.async_block_till_done()
    state = hass.states.get(TARGET)
    assert state.attributes["source"] == "idle"
    assert float(state.state) == mock_entry.runtime_data.data.tank.cutoff_temperature
    assert state.attributes["start"] is None


async def test_target_of_a_boost(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to("2026-11-18 20:00:00+01:00")
    await _setup(hass, mock_entry, temperature="40.0")
    await hass.services.async_call(
        "button", "press", {"entity_id": BOOST}, blocking=True
    )
    await hass.async_block_till_done()
    state = hass.states.get(TARGET)
    assert (float(state.state), state.attributes["source"]) == (60.0, "boost")
    assert state.attributes["start"] is None
    assert state.attributes["end"] is not None
    assert state.attributes["origin"] == "boost"
    hass.states.async_set(POWER, "1540", hass.states.get(POWER).attributes)
    await mock_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(TARGET).attributes["heating"] is True

    await hass.services.async_call(
        "button", "press", {"entity_id": CANCEL}, blocking=True
    )
    await hass.async_block_till_done()
    assert hass.states.get(TARGET).attributes["source"] != "boost"


async def _set_number(hass: HomeAssistant, entity_id: str, value: float) -> None:
    await hass.services.async_call(
        "number", "set_value", {"entity_id": entity_id, "value": value}, blocking=True
    )
    await hass.async_block_till_done()


async def _boost_run(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    *,
    from_card: bool,
) -> dict[str, Any]:
    """Start a boost to 55 °C and let it reach the target; what happened."""
    freezer.move_to("2026-11-18 20:00:00+01:00")
    calls = await _setup(hass, entry, temperature="40.0")
    started = async_capture_events(hass, EVENT_BOOST_STARTED)
    finished = async_capture_events(hass, EVENT_BOOST_FINISHED)
    if from_card:
        # What the card does: write the target, press the button.
        await _set_number(hass, BOOST_TARGET, 55)
        await hass.services.async_call(
            "button", "press", {"entity_id": BOOST}, blocking=True
        )
    else:
        await hass.services.async_call(
            DOMAIN, "boost", {"temperature": 55}, blocking=True
        )
    await hass.async_block_till_done()
    boost = entry.runtime_data.controller.boost
    summary: dict[str, Any] = {
        "target": boost.target,
        "deadline": boost.deadline,
        "active": hass.states.get(ACTIVE).state,
        "orders": _orders(calls, MANUAL),
        "started": {**started[0].data, "entry_id": None},
    }
    hass.states.async_set(MANUAL, "on")
    for temperature in ("50.0", "55.1"):
        freezer.tick(timedelta(minutes=1))
        hass.states.async_set(
            TEMPERATURE,
            temperature,
            hass.states.get(TEMPERATURE).attributes,
            force_update=True,
        )
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()
    summary["finished"] = {**finished[0].data, "entry_id": None}
    summary["orders_after"] = _orders(calls, MANUAL)
    summary["active_after"] = hass.states.get(ACTIVE).state
    return summary


async def test_boost_from_the_number_and_the_button(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    summary = await _boost_run(hass, mock_entry, freezer, from_card=True)
    assert summary["target"] == 55.0
    # The duration of the Boost duration number (90 min).
    assert summary["deadline"] == dt_util.parse_datetime("2026-11-18 21:30:00+01:00")
    assert summary["active"] == "on"
    assert summary["orders"] == ["turn_on"]
    assert summary["finished"]["reason"] == "target"
    assert summary["orders_after"] == ["turn_on", "turn_off"]
    assert summary["active_after"] == "off"


async def test_a_boost_from_the_card_is_the_boost_of_the_service(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    entry_options: dict[str, Any],
    freezer: FrozenDateTimeFactory,
) -> None:
    card = await _boost_run(hass, mock_entry, freezer, from_card=True)
    assert await hass.config_entries.async_remove(mock_entry.entry_id)
    await hass.async_block_till_done()
    other = MockConfigEntry(
        domain=DOMAIN,
        title=mock_entry.title,
        unique_id=mock_entry.unique_id,
        version=mock_entry.version,
        minor_version=mock_entry.minor_version,
        data=dict(mock_entry.data),
        options=entry_options,
    )
    service = await _boost_run(hass, other, freezer, from_card=False)
    assert card == service


async def test_the_boost_target_respects_the_safety_maximum(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to("2026-11-18 20:00:00+01:00")
    await _setup(hass, mock_entry, temperature="40.0")
    await _set_number(hass, MAX_TEMPERATURE, 50)
    await _set_number(hass, BOOST_TARGET, 60)
    await hass.services.async_call(
        "button", "press", {"entity_id": BOOST}, blocking=True
    )
    await hass.async_block_till_done()
    assert mock_entry.runtime_data.controller.boost.target == 50.0
    assert float(hass.states.get(TARGET).state) == 50.0


async def test_moving_the_target_retargets_the_running_boost(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    freezer.move_to("2026-11-18 20:00:00+01:00")
    calls = await _setup(hass, mock_entry, temperature="40.0")
    started = async_capture_events(hass, EVENT_BOOST_STARTED)
    finished = async_capture_events(hass, EVENT_BOOST_FINISHED)
    await hass.services.async_call(
        "button", "press", {"entity_id": BOOST}, blocking=True
    )
    await hass.async_block_till_done()
    hass.states.async_set(MANUAL, "on")
    before = mock_entry.runtime_data.controller.boost

    await _set_number(hass, BOOST_TARGET, 48)
    boost = mock_entry.runtime_data.controller.boost
    assert boost.target == 48.0
    assert (boost.start, boost.deadline) == (before.start, before.deadline)
    assert hass.states.get(ACTIVE).attributes["target_temperature"] == 48.0
    assert float(hass.states.get(TARGET).state) == 48.0
    assert "Boost: the target is now 48.0 °C" in caplog.text
    # The same boost: not started again, no new order.
    assert len(started) == 1 and not finished
    assert _orders(calls, MANUAL) == ["turn_on"]

    # A target the water already has ends it as reached.
    await _set_number(hass, BOOST_TARGET, 40)
    await hass.async_block_till_done()
    assert finished and finished[0].data["reason"] == "target"
    assert hass.states.get(ACTIVE).state == "off"

    # Without a boost the number is only a setting.
    await _set_number(hass, BOOST_TARGET, 58)
    assert mock_entry.runtime_data.controller.boost is None
    assert len(started) == 1


# ----------------------------------------------------------------------
# 2. Actuator
# ----------------------------------------------------------------------


async def test_actuator_regulator(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    hass.states.async_set(REGULATOR, "72", {"unit_of_measurement": "%"})
    hass.states.async_set(MODE_SELECT, "Auto")
    await _setup(
        hass,
        mock_entry,
        options={
            CONF_REGULATOR_SENSOR: REGULATOR,
            CONF_REGULATOR_MODE_ENTITY: MODE_SELECT,
        },
    )
    hass.states.async_set(POWER, "1108", hass.states.get(POWER).attributes)
    await mock_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    state = hass.states.get(ACTUATOR)
    assert state.state == "automatic"
    assert state.attributes["type"] == "regulator"
    assert state.attributes["mode"] == "automatic"
    assert state.attributes["regulator_mode"] == "Auto"
    assert state.attributes["percent"] == 72
    assert state.attributes["on"] is None
    assert state.attributes["heating"] is True
    assert state.attributes["power_w"] == 1108
    assert state.attributes["entity_id"] == MANUAL

    hass.states.async_set(MANUAL, "on")
    hass.states.async_set(REGULATOR, "100", {"unit_of_measurement": "%"})
    hass.states.async_set(MODE_SELECT, "Manual")
    await mock_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    state = hass.states.get(ACTUATOR)
    assert (state.state, state.attributes["mode"]) == ("manual", "manual")
    assert state.attributes["percent"] == 100
    assert state.attributes["regulator_mode"] == "Manual"

    hass.states.async_set(MANUAL, "unavailable")
    await mock_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert hass.states.get(ACTUATOR).state == "unknown"


def _plug_only(entry: MockConfigEntry) -> dict[str, Any]:
    """Entry data of a water heater with a plug only."""
    return {
        key: value
        for key, value in entry.data.items()
        if key not in (CONF_HEATER_SWITCH, CONF_MANUAL_MODE_SWITCH)
    }


async def test_actuator_on_off_switch(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    issue_registry: ir.IssueRegistry,
) -> None:
    """A plug only: no regulator, no separate power switch."""
    freezer.move_to("2026-11-18 20:00:00+01:00")
    calls = await _setup(
        hass,
        mock_entry,
        temperature="40.0",
        mode=Mode.AUTO,
        options={CONF_ACTUATOR_TYPE: ACTUATOR_SWITCH, CONF_ACTUATOR_SWITCH: PLUG},
        data=_plug_only(mock_entry),
    )
    coordinator = mock_entry.runtime_data
    assert coordinator.control_switch == PLUG
    assert coordinator.heater_switch is None
    assert not coordinator.diverts_surplus
    state = hass.states.get(ACTUATOR)
    assert state.state == "off"
    assert state.attributes["type"] == "switch"
    assert state.attributes["on"] is False
    assert state.attributes["mode"] is None and state.attributes["percent"] is None
    assert state.attributes["entity_id"] == PLUG
    # The entry is complete, and a plug that is off is not a problem.
    for kind in (ISSUE_MISSING_INPUTS, ISSUE_HEATER_SWITCH_OFF):
        assert (
            issue_registry.async_get_issue(DOMAIN, f"{kind}_{mock_entry.entry_id}")
            is None
        )

    # A boost switches the plug on, and off at the target; nothing else.
    await hass.services.async_call(
        "button", "press", {"entity_id": BOOST}, blocking=True
    )
    await hass.async_block_till_done()
    assert _orders(calls, PLUG) == ["turn_on"]
    hass.states.async_set(PLUG, "on")
    hass.states.async_set(POWER, "1540", hass.states.get(POWER).attributes)
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    state = hass.states.get(ACTUATOR)
    assert (state.state, state.attributes["on"]) == ("on", True)
    assert state.attributes["heating"] is True
    freezer.tick(timedelta(minutes=1))
    hass.states.async_set(
        TEMPERATURE,
        "60.3",
        hass.states.get(TEMPERATURE).attributes,
        force_update=True,
    )
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert _orders(calls, PLUG) == ["turn_on", "turn_off"]
    assert {call.data["entity_id"] for call in calls} == {PLUG}


async def test_a_separate_power_switch_is_kept_with_a_plug(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    await _setup(
        hass,
        mock_entry,
        options={CONF_ACTUATOR_TYPE: ACTUATOR_SWITCH, CONF_ACTUATOR_SWITCH: PLUG},
    )
    coordinator = mock_entry.runtime_data
    assert coordinator.control_switch == PLUG
    assert coordinator.heater_switch == HEATER_SWITCH
    # Never the plug itself as the switch of last resort.
    hass.config_entries.async_update_entry(
        mock_entry, data={**mock_entry.data, CONF_HEATER_SWITCH: PLUG}
    )
    assert coordinator.heater_switch is None


async def test_no_actuator(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    issue_registry: ir.IssueRegistry,
) -> None:
    """Nothing to switch: TankWise watches and sends no orders."""
    calls = await _setup(
        hass,
        mock_entry,
        temperature="30.0",
        mode=Mode.AUTO,
        options={CONF_ACTUATOR_TYPE: ACTUATOR_NONE},
        data=_plug_only(mock_entry),
    )
    coordinator = mock_entry.runtime_data
    assert coordinator.control_switch is None and coordinator.heater_switch is None
    assert not coordinator.controller.active
    state = hass.states.get(ACTUATOR)
    assert state.state == "none"
    assert state.attributes["type"] == "none"
    assert state.attributes["entity_id"] is None
    assert (
        issue_registry.async_get_issue(
            DOMAIN, f"{ISSUE_MISSING_INPUTS}_{mock_entry.entry_id}"
        )
        is None
    )
    with pytest.raises(ServiceValidationError) as error:
        await hass.services.async_call(
            "button", "press", {"entity_id": BOOST}, blocking=True
        )
    assert error.value.translation_key == "boost_no_actuator"
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert calls == []
    assert "regulator_unavailable" not in coordinator.data.risk_reasons
    # The tank is still modelled.
    assert float(hass.states.get(TANK).state) == pytest.approx(30.0)
