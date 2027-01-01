"""Writes the transfer copies of this folder with the code of TankWise 0.33.5.

The copies are what 0.33.5 leaves in ``.storage/tankwise.transfer`` when its
entry is deleted. They are not written by hand: this module is run as a test
in a checkout of the tag ``v0.33.5`` (the last version of the domain
``tankwise``), and its output is committed.

    git worktree add ../tankwise-0.33.5 v0.33.5
    cp tests/fixtures/transfer_0_33_5/generate.py \
        ../tankwise-0.33.5/tests/integration/test_generate_transfer.py
    cd ../tankwise-0.33.5
    TRANSFER_FIXTURES=<this folder> pytest tests/integration/test_generate_transfer.py

- ``transfer.json``: a water heater with learned data, two appointments, the
  mode Eco, cost counters that have moved, entities renamed, disabled and
  hidden, an area and a label, and a device renamed by the user.
- ``expected.json``: the states of its entities right before it was deleted.
- ``transfer_heating.json``: deleted in the middle of a grid heating, with
  the regulator in manual mode by TankWise (``owns_manual``).
"""

from __future__ import annotations

from datetime import timedelta
import json
import os
from pathlib import Path
from typing import Any

from custom_components.tankwise.const import (
    CONF_APPOINTMENTS,
    CONF_ENERGY_SENSOR,
    CONFIG_ENTRY_MINOR_VERSION,
    CONFIG_ENTRY_VERSION,
    DEFAULT_PARAMETERS,
    DOMAIN,
    TRANSFER_STORAGE_KEY,
)
from custom_components.tankwise.model.planning import Mode
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
    label_registry as lr,
)
from pytest_homeassistant.common import (
    MockConfigEntry,
    async_fire_time_changed,
    async_mock_service,
)

from .conftest import (
    ENERGY,
    EXPORT_POWER,
    INJECTION,
    MANUAL,
    PRICE,
    REQUIRED_INPUT,
    TEMPERATURE,
    set_input_states,
)

OUTPUT = Path(os.environ["TRANSFER_FIXTURES"])
ENTRY_ID = "01JTANKWISE0335ENTRY000000"
MORNING = {
    "id": "a1b2c3d4",
    "name": "Morning shower",
    "time": "07:00",
    "days": ["mon", "tue", "wed", "thu", "fri"],
    "liters": 60.0,
    "enabled": True,
    "duration": 180,
}
EVENING = {
    "id": "e5f6a7b8",
    "name": "Afternoon",
    "time": "17:00",
    "days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
    "liters": 60.0,
    "enabled": True,
    "duration": 180,
}


def _prices(base: float, cheap_hours: tuple[int, ...], cheap: float) -> dict[str, Any]:
    attributes = {f"price_{hour:02d}h": base for hour in range(24)}
    attributes |= {f"price_{hour:02d}h": cheap for hour in cheap_hours}
    attributes["unit_of_measurement"] = "€/kWh"
    return attributes


def _entry(appointments: list[dict[str, Any]]) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        entry_id=ENTRY_ID,
        title="Water heater",
        unique_id=TEMPERATURE,
        version=CONFIG_ENTRY_VERSION,
        minor_version=CONFIG_ENTRY_MINOR_VERSION,
        data=dict(REQUIRED_INPUT),
        options={
            **DEFAULT_PARAMETERS,
            CONF_ENERGY_SENSOR: ENERGY,
            "injection_price_sensor": INJECTION,
            "export_power_sensor": EXPORT_POWER,
            CONF_APPOINTMENTS: appointments,
        },
    )


async def _setup(hass: HomeAssistant, entry: MockConfigEntry, temperature: str) -> None:
    await hass.config.async_set_time_zone("Europe/Berlin")
    set_input_states(hass, temperature=temperature)
    hass.states.async_set(PRICE, "0.20", _prices(0.20, (14, 15), 0.08))
    hass.states.async_set(INJECTION, "0.05", _prices(0.05, (), 0.05))
    hass.states.async_set(EXPORT_POWER, "0", {"unit_of_measurement": "W"})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _tick(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    freezer.tick(timedelta(seconds=60))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


def _write(name: str, content: Any) -> None:
    OUTPUT.joinpath(name).write_text(
        json.dumps(content, indent=2, ensure_ascii=False, sort_keys=True) + "\n",
        encoding="utf-8",
    )


async def test_generate_the_whole_copy(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, hass_storage: dict[str, Any]
) -> None:
    freezer.move_to("2026-11-18 10:02:00+01:00")
    entry = _entry([MORNING, EVENING])
    await _setup(hass, entry, "45.0")
    coordinator = entry.runtime_data
    coordinator.model._ua = 2.5
    coordinator.model._cutoff_samples = [66.0, 67.0, 68.0]

    # Counters that have moved: 0.5 kWh from the grid and 0.5 kWh of surplus.
    set_input_states(
        hass, temperature="47.0", energy="123.9", power="1500", manual="on"
    )
    hass.states.async_set(PRICE, "0.20", _prices(0.20, (14, 15), 0.08))
    await _tick(hass, freezer)
    hass.states.async_set(EXPORT_POWER, "800", {"unit_of_measurement": "W"})
    set_input_states(
        hass, temperature="49.0", energy="124.4", power="1500", manual="on"
    )
    hass.states.async_set(PRICE, "0.20", _prices(0.20, (14, 15), 0.08))
    await _tick(hass, freezer)
    hass.states.async_set(EXPORT_POWER, "0", {"unit_of_measurement": "W"})
    set_input_states(hass, temperature="49.0", energy="124.4", power="0")
    hass.states.async_set(PRICE, "0.20", _prices(0.20, (14, 15), 0.08))
    await _tick(hass, freezer)

    for service in ("turn_on", "turn_off"):
        async_mock_service(hass, "switch", service)
    await coordinator.async_set_mode(Mode.ECO)
    await coordinator.async_set_setting("boost_target", 58.0)
    await hass.async_block_till_done()

    entities = er.async_get(hass)
    devices = dr.async_get(hass)
    area = ar.async_get(hass).async_create("Utility room")
    label = lr.async_get(hass).async_create("Hot water")
    entities.async_update_entity(
        "sensor.tankwise_stored_energy",
        new_entity_id="sensor.boiler_energy",
        name="Boiler energy",
        icon="mdi:water-boiler",
        area_id=area.id,
        labels={label.label_id},
        aliases=["heat in the tank"],
    )
    entities.async_update_entity_options(
        "sensor.boiler_energy", "sensor", {"display_precision": 1}
    )
    entities.async_update_entity(
        "sensor.tankwise_cost_today", new_entity_id="sensor.hot_water_cost_today"
    )
    entities.async_update_entity(
        "sensor.tankwise_useful_energy", disabled_by=er.RegistryEntryDisabler.USER
    )
    entities.async_update_entity(
        "sensor.tankwise_demand_forecast", hidden_by=er.RegistryEntryHider.USER
    )
    [device] = dr.async_entries_for_config_entry(devices, ENTRY_ID)
    devices.async_update_device(
        device.id, name_by_user="Boiler", area_id=area.id, labels={label.label_id}
    )
    await hass.async_block_till_done()
    await _tick(hass, freezer)

    expected = {
        "area_id": area.id,
        "label_id": label.label_id,
        "mode": coordinator.planner.mode.value,
        "states": {
            state.entity_id: state.state
            for state in sorted(hass.states.async_all(), key=lambda s: s.entity_id)
            if (item := entities.async_get(state.entity_id)) is not None
            and item.config_entry_id == ENTRY_ID
        },
    }
    assert await hass.config_entries.async_remove(ENTRY_ID)
    await hass.async_block_till_done()
    _write("transfer.json", hass_storage[TRANSFER_STORAGE_KEY])
    _write("expected.json", expected)


async def test_generate_the_copy_of_a_heating(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, hass_storage: dict[str, Any]
) -> None:
    freezer.move_to("2026-11-18 14:31:00+01:00")
    entry = _entry([{**EVENING, "days": ["wed"]}])
    await _setup(hass, entry, "40.0")
    on = async_mock_service(hass, "switch", "turn_on")
    async_mock_service(hass, "switch", "turn_off")
    await entry.runtime_data.async_set_mode(Mode.AUTO)
    await hass.async_block_till_done()
    assert [call.data["entity_id"] for call in on] == [MANUAL]
    hass.states.async_set(MANUAL, "on")
    await hass.async_block_till_done()
    assert await hass.config_entries.async_remove(ENTRY_ID)
    await hass.async_block_till_done()
    copy = hass_storage[TRANSFER_STORAGE_KEY]
    assert copy["data"]["records"][0]["store"]["data"]["controller"]["owns_manual"]
    _write("transfer_heating.json", copy)
