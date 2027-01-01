"""0.34.0: the domain is ``tankwise_heater`` and the copy of 0.33.5 is recovered.

TankWise 0.33.5, the last version of the domain ``tankwise``, left a transfer
copy in ``.storage/tankwise.transfer`` when its entry was deleted. The copies
of these tests were written by that version (``tests/fixtures/transfer_0_33_5``,
see its ``generate.py``); here they are recovered by the new domain.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.core import Context, HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import ServiceValidationError, Unauthorized
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
    label_registry as lr,
)
import pytest
from pytest_homeassistant.common import (
    MockConfigEntry,
    MockUser,
    async_mock_service,
)

from custom_components.tankwise_heater.const import (
    CONF_ACTUATOR_TYPE,
    CONF_FORMER_ENTRY_ID,
    CONF_TEMPERATURE_SENSOR,
    CONF_TRANSFER_SOURCE,
    CONF_WATER_REGION,
    CONFIG_ENTRY_MINOR_VERSION,
    CONFIG_ENTRY_VERSION,
    DOMAIN,
    DOMAIN_CHANGE_URL,
    FORMER_DOMAIN,
    TRANSFER_STORAGE_KEY,
)
from custom_components.tankwise_heater.model.planning import Mode

from .conftest import (
    EXPORT_POWER,
    INJECTION,
    MANUAL,
    POWER,
    PRICE,
    TEMPERATURE,
    set_input_states,
)

FIXTURES = Path(__file__).parents[1] / "fixtures" / "transfer_0_33_5"
# A few minutes after the copies were written.
NOW = "2026-11-18 10:12:00+01:00"
SOURCE_ID = "01JTANKWISE0335ENTRY000000"
OTHER_PROBE = "sensor.other_tank_temperature"


def _read(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _prices(base: float, cheap_hours: tuple[int, ...], cheap: float) -> dict[str, Any]:
    attributes = {f"price_{hour:02d}h": base for hour in range(24)}
    attributes |= {f"price_{hour:02d}h": cheap for hour in cheap_hours}
    attributes["unit_of_measurement"] = "€/kWh"
    return attributes


async def _prepare(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    copy_name: str | None = "transfer.json",
    **states: str,
) -> list[list[Any]]:
    """The house as the copy left it: its inputs, its area and its label."""
    await hass.config.async_set_time_zone("Europe/Berlin")
    set_input_states(hass, **{"temperature": "49.0", "energy": "124.4", **states})
    hass.states.async_set(PRICE, "0.20", _prices(0.20, (14, 15), 0.08))
    hass.states.async_set(INJECTION, "0.05", _prices(0.05, (), 0.05))
    hass.states.async_set(EXPORT_POWER, "0", {"unit_of_measurement": "W"})
    ar.async_get(hass).async_create("Utility room")
    lr.async_get(hass).async_create("Hot water")
    if copy_name is not None:
        hass_storage[TRANSFER_STORAGE_KEY] = _read(copy_name)
    return [
        async_mock_service(hass, "switch", service)
        for service in ("turn_on", "turn_off")
    ]


def _records(hass_storage: dict[str, Any]) -> list[dict[str, Any]]:
    return hass_storage[TRANSFER_STORAGE_KEY]["data"]["records"]


async def _start_flow(hass: HomeAssistant) -> dict[str, Any]:
    return await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )


async def _choose(hass: HomeAssistant, result: dict[str, Any], step: str) -> Any:
    return await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": step}
    )


async def _recover(hass: HomeAssistant) -> MockConfigEntry:
    """Go through the flow, accepting the only copy."""
    result = await _start_flow(hass)
    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "recover"
    result = await _choose(hass, result, "recover_copy")
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"].startswith("recover_confirm")
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    return result["result"]


def _entity_ids(hass: HomeAssistant, entry_id: str) -> set[str]:
    return {
        entity.entity_id
        for entity in er.async_entries_for_config_entry(er.async_get(hass), entry_id)
    }


async def test_round_trip_from_0_33_5(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
) -> None:
    """Everything of the copy is back, under the same entity IDs."""
    freezer.move_to(NOW)
    await _prepare(hass, hass_storage)
    [record] = copy.deepcopy(_records(hass_storage))
    expected = _read("expected.json")
    assert record["tankwise_version"] == "0.33.5"
    assert record["source_domain"] == FORMER_DOMAIN

    # The first step names the copy and its date, in local time.
    result = await _start_flow(hass)
    assert result["type"] is FlowResultType.MENU
    assert result["menu_options"] == ["recover_copy", "scratch"]
    assert result["description_placeholders"] == {
        "copies": "- Water heater (2026-11-18 10:06)"
    }
    result = await _choose(hass, result, "recover_copy")
    # The last step says the mode it comes back in: one that acts.
    assert result["step_id"] == "recover_confirm"
    assert result["description_placeholders"] == {
        "name": "Water heater",
        "copy": "Water heater (2026-11-18 10:06)",
        "mode": "Eco",
    }
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    entry = result["result"]
    assert entry.state is ConfigEntryState.LOADED

    # The entry: the same title, unique ID, data and options, another ID.
    assert entry.domain == DOMAIN == "tankwise_heater"
    assert entry.entry_id != SOURCE_ID
    assert entry.title == record["entry"]["title"]
    assert entry.unique_id == record["entry"]["unique_id"] == TEMPERATURE
    assert (entry.version, entry.minor_version) == (
        CONFIG_ENTRY_VERSION,
        CONFIG_ENTRY_MINOR_VERSION,
    )
    assert dict(entry.data) == {
        **record["entry"]["data"],
        CONF_FORMER_ENTRY_ID: SOURCE_ID,
    }
    assert dict(entry.options) == record["entry"]["options"]

    # What was learned, the settings and the mode.
    coordinator = entry.runtime_data
    stored = record["store"]["data"]
    assert coordinator.model.ua == stored["tank"]["ua"] == 2.5
    assert coordinator.model.as_dict()["cutoff_samples"] == [66.0, 67.0, 68.0]
    assert coordinator.settings == stored["settings"]
    assert coordinator.settings["boost_target"] == 58.0
    assert coordinator.planner.mode is Mode.ECO
    assert expected["mode"] == "eco"
    # The usage profile, but for what the minutes since have added to today.
    live = {"last_update", "coverage"}
    demand = coordinator.demand.as_dict()
    assert {key: demand[key] for key in demand.keys() - live} == {
        key: stored["demand"][key] for key in stored["demand"].keys() - live
    }
    assert [item.name for item in coordinator.appointments] == [
        "Morning shower",
        "Afternoon",
    ]
    # The store is the one of the new domain and of the new entry.
    assert f"{DOMAIN}.{entry.entry_id}" in hass_storage
    assert f"{FORMER_DOMAIN}.{SOURCE_ID}" not in hass_storage

    # Every entity has the entity ID it had, also the renamed and the
    # disabled ones, with the unique ID of the new entry.
    registry = er.async_get(hass)
    assert len(record["entities"]) == 85
    for saved in record["entities"]:
        entity = registry.async_get(saved["entity_id"])
        assert entity is not None, saved["entity_id"]
        assert entity.platform == DOMAIN
        assert entity.config_entry_id == entry.entry_id
        assert entity.unique_id == f"{entry.entry_id}_{saved['key']}"
        assert entity.domain == saved["platform"]
        assert (entity.disabled_by.value if entity.disabled_by else None) == (
            saved["disabled_by"]
        )
        assert (entity.hidden_by.value if entity.hidden_by else None) == (
            saved["hidden_by"]
        )
        assert entity.name == saved["name"]
        assert entity.icon == saved["icon"]
        assert entity.area_id == saved["area_id"]
        assert sorted(entity.labels) == saved["labels"]
    assert _entity_ids(hass, entry.entry_id) == {
        saved["entity_id"] for saved in record["entities"]
    }
    assert not any(
        entity_id.endswith("_2") for entity_id in _entity_ids(hass, entry.entry_id)
    )

    # What the user had changed.
    renamed = registry.async_get("sensor.boiler_energy")
    assert renamed.unique_id == f"{entry.entry_id}_stored_energy"
    assert renamed.name == "Boiler energy"
    assert renamed.icon == "mdi:water-boiler"
    assert renamed.area_id == expected["area_id"] == "utility_room"
    assert renamed.labels == {expected["label_id"]}
    assert "heat in the tank" in renamed.aliases
    assert renamed.options["sensor"]["display_precision"] == 1
    assert registry.async_get("sensor.tankwise_stored_energy") is None
    assert registry.async_get("sensor.hot_water_cost_today") is not None
    disabled = registry.async_get("sensor.tankwise_useful_energy")
    assert disabled.disabled_by is er.RegistryEntryDisabler.USER
    assert hass.states.get("sensor.tankwise_useful_energy") is None
    hidden = registry.async_get("sensor.tankwise_demand_forecast")
    assert hidden.hidden_by is er.RegistryEntryHider.USER
    [device] = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert device.identifiers == {(DOMAIN, entry.entry_id)}
    assert device.name_by_user == "Boiler"
    assert device.area_id == "utility_room"
    assert device.labels == {"hot_water"}
    assert renamed.device_id == device.id

    # The entities are alive under those IDs, and the counters go on from
    # the value they had.
    states = expected["states"]
    assert hass.states.get("sensor.boiler_energy").state not in (
        "unknown",
        "unavailable",
    )
    assert hass.states.get("select.tankwise_mode").state == "eco"
    assert hass.states.get("number.tankwise_boost_target").state == "58.0"
    assert hass.states.get("time.tankwise_morning_shower_time").state == "07:00:00"
    for counter in (
        "sensor.hot_water_cost_today",
        "sensor.tankwise_cost_month",
        "sensor.tankwise_estimated_savings_month",
        "sensor.tankwise_reference_savings_today",
        "sensor.tankwise_reference_savings_month",
        "sensor.tankwise_reference_savings_total",
    ):
        assert float(hass.states.get(counter).state) == pytest.approx(
            float(states[counter])
        ), counter
    assert float(states["sensor.hot_water_cost_today"]) == 0.125
    assert float(states["sensor.tankwise_reference_savings_total"]) == -0.125

    # Loaded with the data of the copy: the mark and the record are gone.
    assert CONF_TRANSFER_SOURCE not in entry.data
    assert TRANSFER_STORAGE_KEY not in hass_storage


async def test_recovering_twice_and_a_reload(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
) -> None:
    """Once recovered, the copy is not offered again and nothing is duplicated."""
    freezer.move_to(NOW)
    await _prepare(hass, hass_storage)
    entry = await _recover(hass)
    before = _entity_ids(hass, entry.entry_id)
    entry.runtime_data.model._ua = 2.9

    # Adding TankWise again: the normal form, with nothing to recover.
    result = await _start_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"

    # A reload reads the store of the entry, not the copy.
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data.model.ua == 2.9
    assert _entity_ids(hass, entry.entry_id) == before
    assert (
        len(dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)) == 1
    )

    # Even with the same copy back on disk (a restored backup), the entry
    # that is already configured is not offered it.
    hass_storage[TRANSFER_STORAGE_KEY] = _read("transfer.json")
    result = await _start_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data.model.ua == 2.9


async def test_a_load_that_fails_keeps_the_copy_and_is_repeated(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
) -> None:
    """Nothing is deleted until the entry has loaded; no duplicates after."""
    freezer.move_to(NOW)
    await _prepare(hass, hass_storage)
    original = copy.deepcopy(hass_storage[TRANSFER_STORAGE_KEY])
    with patch(
        "custom_components.tankwise_heater.TankWiseCoordinator.async_config_entry_first_refresh",
        AsyncMock(side_effect=RuntimeError("boom")),
    ):
        result = await _start_flow(hass)
        result = await _choose(hass, result, "recover_copy")
        result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
        await hass.async_block_till_done()
    entry = result["result"]
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert entry.data[CONF_TRANSFER_SOURCE] == SOURCE_ID
    assert hass_storage[TRANSFER_STORAGE_KEY] == original

    # Home Assistant restarts, or the user reloads: it starts from the copy.
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED
    assert entry.runtime_data.model.ua == 2.5
    assert entry.runtime_data.planner.mode is Mode.ECO
    [record] = original["data"]["records"]
    assert _entity_ids(hass, entry.entry_id) == {
        saved["entity_id"] for saved in record["entities"]
    }
    registry = er.async_get(hass)
    assert not [
        entity.entity_id
        for entity in registry.entities.values()
        if entity.entity_id.endswith("_2")
    ]
    assert (
        len(dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)) == 1
    )
    assert registry.async_get("sensor.boiler_energy").name == "Boiler energy"
    assert CONF_TRANSFER_SOURCE not in entry.data
    assert TRANSFER_STORAGE_KEY not in hass_storage


async def test_the_copy_waits_for_the_first_load_across_a_restart(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
) -> None:
    """The entry was created and Home Assistant stopped before it loaded."""
    freezer.move_to(NOW)
    await _prepare(hass, hass_storage)
    [record] = copy.deepcopy(_records(hass_storage))
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Water heater",
        unique_id=TEMPERATURE,
        version=CONFIG_ENTRY_VERSION,
        minor_version=CONFIG_ENTRY_MINOR_VERSION,
        data={**record["entry"]["data"], CONF_TRANSFER_SOURCE: SOURCE_ID},
        options=record["entry"]["options"],
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.runtime_data.model.ua == 2.5
    assert er.async_get(hass).async_get("sensor.boiler_energy") is not None
    assert CONF_TRANSFER_SOURCE not in entry.data
    assert TRANSFER_STORAGE_KEY not in hass_storage


@pytest.mark.parametrize(
    "content",
    [
        {"records": ["not a record", {"format": 99}, {"format": 1}]},
        {"records": "nothing"},
        {"something": "else"},
        ["a", "list"],
    ],
)
async def test_a_damaged_copy_does_not_stop_a_new_setup(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    content: Any,
) -> None:
    await _prepare(hass, hass_storage, None)
    hass_storage[TRANSFER_STORAGE_KEY] = {
        "version": 1,
        "minor_version": 1,
        "key": TRANSFER_STORAGE_KEY,
        "data": content,
    }
    result = await _start_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert hass_storage[TRANSFER_STORAGE_KEY]["data"] == content


async def test_a_copy_of_a_later_version_is_not_offered(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    await _prepare(hass, hass_storage)
    _records(hass_storage)[0]["entry"]["version"] = CONFIG_ENTRY_VERSION + 1
    result = await _start_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert len(_records(hass_storage)) == 1


async def test_two_copies_one_is_chosen(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
) -> None:
    """One per water heater: the other stays for the next time."""
    freezer.move_to(NOW)
    await _prepare(hass, hass_storage)
    hass.states.async_set(
        OTHER_PROBE,
        "50.0",
        {"unit_of_measurement": "°C", "device_class": "temperature"},
    )
    second = copy.deepcopy(_records(hass_storage)[0])
    second["source_entry_id"] = "01JTANKWISE0335SECOND00000"
    second["entry"]["title"] = "Second heater"
    second["entry"]["unique_id"] = OTHER_PROBE
    second["entry"]["data"][CONF_TEMPERATURE_SENSOR] = OTHER_PROBE
    second["store"]["data"]["tank"]["ua"] = 3.0
    # Its entities had other entity IDs: two heaters never shared them.
    for saved in second["entities"]:
        platform, object_id = saved["entity_id"].split(".")
        saved["entity_id"] = f"{platform}.second_{object_id}"
    _records(hass_storage).append(second)

    result = await _start_flow(hass)
    assert result["description_placeholders"] == {
        "copies": "- Water heater (2026-11-18 10:06)\n"
        "- Second heater (2026-11-18 10:06)"
    }
    result = await _choose(hass, result, "recover_copy")
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "recover_copy"
    options = result["data_schema"].schema["copy"].config["options"]
    assert [option["label"] for option in options] == [
        "Water heater (2026-11-18 10:06)",
        "Second heater (2026-11-18 10:06)",
    ]
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"copy": "1"}
    )
    assert result["step_id"] == "recover_confirm"
    assert result["description_placeholders"]["name"] == "Second heater"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    await hass.async_block_till_done()
    entry = result["result"]
    assert entry.title == "Second heater"
    assert entry.unique_id == OTHER_PROBE
    assert entry.runtime_data.model.ua == 3.0
    assert er.async_get(hass).async_get("sensor.second_boiler_energy") is not None

    # The other copy is still there, and is the only one offered now.
    [left] = _records(hass_storage)
    assert left["source_entry_id"] == SOURCE_ID
    result = await _start_flow(hass)
    assert result["description_placeholders"] == {
        "copies": "- Water heater (2026-11-18 10:06)"
    }
    first = await _recover_from(hass, result)
    assert first.unique_id == TEMPERATURE
    assert first.runtime_data.model.ua == 2.5
    assert TRANSFER_STORAGE_KEY not in hass_storage


async def _recover_from(hass: HomeAssistant, result: dict[str, Any]) -> MockConfigEntry:
    result = await _choose(hass, result, "recover_copy")
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    await hass.async_block_till_done()
    return result["result"]


async def test_starting_from_scratch_keeps_the_copy(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
) -> None:
    freezer.move_to(NOW)
    await _prepare(hass, hass_storage)
    original = copy.deepcopy(hass_storage[TRANSFER_STORAGE_KEY])
    hass.states.async_set(
        OTHER_PROBE,
        "50.0",
        {"unit_of_measurement": "°C", "device_class": "temperature"},
    )
    result = await _start_flow(hass)
    result = await _choose(hass, result, "scratch")
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            "name": "New heater",
            "temperature_sensor": OTHER_PROBE,
            "power_sensor": POWER,
            "heater_switch": "switch.water_heater",
            "manual_mode_switch": MANUAL,
            "price_sensor": PRICE,
            "actuator_type": "regulator",
        },
    )
    assert result["step_id"] == "region"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_WATER_REGION: "canary_islands"}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    entry = result["result"]
    assert entry.state is ConfigEntryState.LOADED
    assert CONF_TRANSFER_SOURCE not in entry.data
    assert entry.runtime_data.model.ua != 2.5
    assert entry.runtime_data.planner.mode is Mode.SHADOW
    registry = er.async_get(hass)
    assert registry.async_get("sensor.boiler_energy") is None
    assert registry.async_get("sensor.tankwise_stored_energy") is not None
    assert hass_storage[TRANSFER_STORAGE_KEY] == original

    # The copy is offered again the next time.
    result = await _start_flow(hass)
    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "recover"


async def test_a_required_entity_that_is_gone_is_asked_again(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
) -> None:
    """The normal form of the main entities, filled in with the ones left."""
    freezer.move_to(NOW)
    await _prepare(hass, hass_storage)
    hass.states.async_remove(POWER)
    hass.states.async_set("sensor.new_heater_power", "0", {"unit_of_measurement": "W"})
    result = await _start_flow(hass)
    result = await _choose(hass, result, "recover_copy")
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "recover_inputs"
    assert result["errors"] == {"power_sensor": "entity_not_found"}
    suggested = {
        str(key): key.description["suggested_value"]
        for key in result["data_schema"].schema
        if key.description
    }
    assert suggested == {
        "temperature_sensor": TEMPERATURE,
        "heater_switch": "switch.water_heater",
        "manual_mode_switch": MANUAL,
        "price_sensor": PRICE,
    }
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {**suggested, "power_sensor": "sensor.new_heater_power"}
    )
    assert result["step_id"] == "recover_confirm"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    await hass.async_block_till_done()
    entry = result["result"]
    assert entry.state is ConfigEntryState.LOADED
    assert entry.data["power_sensor"] == "sensor.new_heater_power"
    assert entry.data["name"] == "Water heater"
    assert entry.title == "Water heater"
    # Everything else comes from the copy.
    assert entry.runtime_data.model.ua == 2.5
    assert er.async_get(hass).async_get("sensor.boiler_energy") is not None
    assert TRANSFER_STORAGE_KEY not in hass_storage


async def test_an_entity_id_taken_by_something_else_is_left_alone(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Nobody loses an entity ID; the log says which entity got another one."""
    freezer.move_to(NOW)
    await _prepare(hass, hass_storage)
    registry = er.async_get(hass)
    taken = registry.async_get_or_create(
        "sensor", "other_integration", "abc", suggested_object_id="boiler_energy"
    )
    assert taken.entity_id == "sensor.boiler_energy"
    # An entity with no registry entry (set by YAML, say) counts too.
    hass.states.async_set("sensor.tankwise_charge", "12")

    entry = await _recover(hass)
    assert entry.state is ConfigEntryState.LOADED
    assert registry.async_get("sensor.boiler_energy").platform == "other_integration"
    ours = registry.async_get_entity_id(
        "sensor", DOMAIN, f"{entry.entry_id}_stored_energy"
    )
    assert ours is not None and ours != "sensor.boiler_energy"
    # What the user had set is kept on the entity, whatever its ID.
    assert registry.async_get(ours).name == "Boiler energy"
    charge = registry.async_get_entity_id("sensor", DOMAIN, f"{entry.entry_id}_charge")
    assert charge is not None and charge != "sensor.tankwise_charge"
    warnings = [
        record.getMessage()
        for record in caplog.records
        if record.levelname == "WARNING" and "used by something else" in record.message
    ]
    assert len(warnings) == 2
    assert any("sensor.boiler_energy" in message for message in warnings)
    assert any("sensor.tankwise_charge" in message for message in warnings)
    # The rest keep theirs.
    assert registry.async_get("sensor.hot_water_cost_today").platform == DOMAIN


async def test_the_former_tankwise_still_configured_stops_the_setup(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    """Two controllers on one water heater cannot live together."""
    await _prepare(hass, hass_storage)
    former = MockConfigEntry(
        domain=FORMER_DOMAIN,
        title="Water heater",
        unique_id=TEMPERATURE,
        version=2,
        minor_version=5,
        data={"name": "Water heater", CONF_TEMPERATURE_SENSOR: TEMPERATURE},
    )
    former.add_to_hass(hass)
    result = await _start_flow(hass)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "former_entry"
    assert result["description_placeholders"] == {"url": DOMAIN_CHANGE_URL}
    assert DOMAIN_CHANGE_URL.endswith("/docs/domain-change.md")
    assert hass.config_entries.async_entries(DOMAIN) == []
    assert len(_records(hass_storage)) == 1

    # Deleted: the copy is offered.
    await hass.config_entries.async_remove(former.entry_id)
    result = await _start_flow(hass)
    assert result["type"] is FlowResultType.MENU


async def test_the_other_integration_called_tankwise_is_not_ours(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
) -> None:
    """Another integration owns the domain ``tankwise`` now: it blocks nothing."""
    freezer.move_to(NOW)
    await _prepare(hass, hass_storage)
    other = MockConfigEntry(
        domain=FORMER_DOMAIN,
        title="TankWise",
        unique_id="tank-level-1234",
        data={"host": "192.0.2.10", "tank_id": "1234"},
    )
    other.add_to_hass(hass)
    entry = await _recover(hass)
    assert entry.state is ConfigEntryState.LOADED
    assert entry.runtime_data.model.ua == 2.5
    assert hass.config_entries.async_entries(FORMER_DOMAIN) == [other]
    assert dict(other.data) == {"host": "192.0.2.10", "tank_id": "1234"}

    # And with no copy at all: the normal form.
    await hass.config_entries.async_remove(entry.entry_id)
    result = await _start_flow(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"


async def test_a_copy_of_an_older_minor_version_is_migrated(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
) -> None:
    """An entry that 0.33.5 could not load was copied as it was saved."""
    freezer.move_to(NOW)
    await _prepare(hass, hass_storage)
    saved = _records(hass_storage)[0]["entry"]
    saved["minor_version"] = 2
    saved["options"].pop(CONF_ACTUATOR_TYPE)
    saved["options"].pop(CONF_WATER_REGION, None)
    saved["options"]["solar_forecast_sensor"] = "sensor.solar_forecast_today"
    entry = await _recover(hass)
    assert entry.state is ConfigEntryState.LOADED
    assert (entry.version, entry.minor_version) == (
        CONFIG_ENTRY_VERSION,
        CONFIG_ENTRY_MINOR_VERSION,
    )
    assert entry.options[CONF_ACTUATOR_TYPE] == "regulator"
    assert entry.options[CONF_WATER_REGION] == "balearic_islands"
    assert "solar_forecast_sensor" not in entry.options


async def test_shadow_is_recovered_as_shadow_and_the_last_step_says_so(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
) -> None:
    """Nobody must think that TankWise controls the heater when it does not."""
    freezer.move_to(NOW)
    on, off = await _prepare(hass, hass_storage)
    _records(hass_storage)[0]["store"]["data"]["control"]["mode"] = "shadow"
    result = await _start_flow(hass)
    result = await _choose(hass, result, "recover_copy")
    assert result["step_id"] == "recover_confirm_passive"
    assert result["description_placeholders"]["mode"] == "Shadow"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    await hass.async_block_till_done()
    entry = result["result"]
    assert entry.runtime_data.planner.mode is Mode.SHADOW
    assert hass.states.get("select.tankwise_mode").state == "shadow"
    assert on == [] and off == []


async def test_a_manual_mode_of_tankwise_is_kept_while_the_plan_heats(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
) -> None:
    """Deleted in the middle of a grid heating, and recovered inside its slot."""
    freezer.move_to("2026-11-18 14:36:00+01:00")
    _, off = await _prepare(
        hass, hass_storage, "transfer_heating.json", temperature="41.0", manual="on"
    )
    assert _records(hass_storage)[0]["store"]["data"]["controller"]["owns_manual"]
    entry = await _recover(hass)
    coordinator = entry.runtime_data
    assert coordinator.planner.mode is Mode.AUTO
    # The plan still asks for heat now: the regulator stays in manual mode,
    # and TankWise knows it is its own doing, so it will switch it off.
    assert coordinator.controller.as_dict()["owns_manual"] is True
    assert off == []
    assert hass.states.get(MANUAL).state == "on"


@pytest.mark.parametrize("mode", ["auto", "shadow", "off"])
async def test_a_manual_mode_of_tankwise_is_given_back_when_nothing_asks_for_it(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
    mode: str,
) -> None:
    """Recovered hours later, or into a mode that does not act: automatic again.

    The regulator is never left in manual mode with nobody in charge of it.
    """
    freezer.move_to("2026-11-18 19:30:00+01:00")
    on, off = await _prepare(
        hass, hass_storage, "transfer_heating.json", temperature="66.0", manual="on"
    )
    _records(hass_storage)[0]["store"]["data"]["control"]["mode"] = mode
    entry = await _recover(hass)
    assert entry.runtime_data.planner.mode is Mode(mode)
    assert [call.data["entity_id"] for call in off] == [MANUAL]
    assert on == []


async def test_a_manual_mode_that_was_not_tankwise_s_is_left_alone(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
) -> None:
    """The user had the regulator in manual mode: Shadow does not touch it."""
    freezer.move_to("2026-11-18 19:30:00+01:00")
    on, off = await _prepare(
        hass, hass_storage, "transfer_heating.json", temperature="66.0", manual="on"
    )
    store = _records(hass_storage)[0]["store"]["data"]
    store["control"]["mode"] = "shadow"
    store["controller"]["owns_manual"] = False
    await _recover(hass)
    assert on == [] and off == []


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await hass.config.async_set_time_zone("Europe/Berlin")
    set_input_states(hass, temperature="60.0")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def test_reset_learning_is_for_administrators(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_admin_user: MockUser,
    hass_read_only_user: MockUser,
) -> None:
    """A user who is not an administrator changes nothing."""
    freezer.move_to(NOW)
    await _setup(hass, mock_entry)
    model = mock_entry.runtime_data.model
    model._ua = 2.0
    model._cutoff_samples = [66.0, 67.0, 68.0]
    options = dict(mock_entry.options)
    new_tank = {
        "part": "tank",
        "volume": 80,
        "rated_power": 1600,
        "cutoff_temperature": 70,
    }

    for data in ({}, {"part": "losses"}, new_tank):
        with pytest.raises(Unauthorized):
            await hass.services.async_call(
                DOMAIN,
                "reset_learning",
                data,
                blocking=True,
                context=Context(user_id=hass_read_only_user.id),
            )
    assert model.ua == 2.0
    assert model.as_dict()["cutoff_samples"] == [66.0, 67.0, 68.0]
    assert dict(mock_entry.options) == options

    # The other services are not restricted.
    await hass.services.async_call(
        DOMAIN,
        "replan",
        {},
        blocking=True,
        context=Context(user_id=hass_read_only_user.id),
    )

    await hass.services.async_call(
        DOMAIN,
        "reset_learning",
        new_tank,
        blocking=True,
        context=Context(user_id=hass_admin_user.id),
    )
    assert model.ua == 1.0
    assert model.as_dict()["cutoff_samples"] == []
    assert mock_entry.options["volume"] == 80
    assert mock_entry.options["rated_power"] == 1600
    assert mock_entry.options["cutoff_temperature"] == 70


async def test_reset_learning_without_a_user(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """A call with no user, as an automation makes it, is let through."""
    freezer.move_to(NOW)
    await _setup(hass, mock_entry)
    model = mock_entry.runtime_data.model
    model._ua = 2.0
    await hass.services.async_call(
        DOMAIN,
        "reset_learning",
        {"part": "losses"},
        blocking=True,
        context=Context(user_id=None),
    )
    assert model.ua == 1.0


async def test_cards_and_actions_that_carry_the_former_entry_id_still_work(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    hass_ws_client: Any,
) -> None:
    """The ID of the deleted entry, in a card or an action, names the new one."""
    await _prepare(hass, hass_storage)
    entry = await _recover(hass)
    assert entry.entry_id != SOURCE_ID

    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": f"{DOMAIN}/config", "entry_id": SOURCE_ID})
    answer = await client.receive_json()
    assert answer["success"]
    assert answer["result"]["entry_id"] == entry.entry_id

    await client.send_json_auto_id({"type": f"{DOMAIN}/config", "entry_id": "other"})
    assert not (await client.receive_json())["success"]

    response = await hass.services.async_call(
        DOMAIN,
        "get_plan",
        {"config_entry_id": SOURCE_ID},
        blocking=True,
        return_response=True,
    )
    assert entry.entry_id in str(response)
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            "get_plan",
            {"config_entry_id": "other"},
            blocking=True,
            return_response=True,
        )
