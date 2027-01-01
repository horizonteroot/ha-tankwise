"""The config entry and the store saved by 0.32.1 load unchanged.

``tests/fixtures/compat_0_32_1`` was written by the released 0.32.1 from
synthetic inputs (half an hour of heating): its config entry, its store and
the names of its entities, devices and services. Nothing in it is migrated:
the new options take their defaults, and what is new in the store (the
recalibration, the reference thermostat) starts from nothing.
"""

from __future__ import annotations

from datetime import datetime, timedelta
import json
from pathlib import Path
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant.common import MockConfigEntry

from custom_components.tankwise_heater.const import (
    CONF_APPOINTMENT_MARGIN_AT_GOOD_PRICE,
    CONF_RECALIBRATION_MAX_COST,
    CONF_REFERENCE_THERMOSTAT_HYSTERESIS,
    CONF_REFERENCE_THERMOSTAT_TEMPERATURE,
    CONFIG_ENTRY_MINOR_VERSION,
    CONFIG_ENTRY_VERSION,
    DOMAIN,
    STORAGE_VERSION,
)
from custom_components.tankwise_heater.model.planning import Mode
from custom_components.tankwise_heater.model.recalibration import Status

from .conftest import (
    names_in_new_domain,
    set_input_states,
    set_optional_states,
    store_in_new_domain,
)

FIXTURE = Path(__file__).parent.parent / "fixtures" / "compat_0_32_1"
# Half an hour after the fixture was written.
NOW = datetime(2026, 12, 14, 10, 0, tzinfo=dt_util.UTC)
NEW_OPTIONS = {
    CONF_APPOINTMENT_MARGIN_AT_GOOD_PRICE: False,
    CONF_RECALIBRATION_MAX_COST: 0.0,
    CONF_REFERENCE_THERMOSTAT_TEMPERATURE: 60.0,
    CONF_REFERENCE_THERMOSTAT_HYSTERESIS: 5.0,
}
NEW_ENTITIES = {
    "reference_cost_today",
    "reference_cost_month",
    "reference_savings_today",
    "reference_savings_month",
    "reference_savings_total",
}


def _read(name: str) -> Any:
    return json.loads((FIXTURE / name).read_text(encoding="utf-8"))


async def test_entry_and_store_of_0_32_1_load_unchanged(
    hass: HomeAssistant,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
    entity_registry_enabled_by_default: None,
) -> None:
    saved_entry, saved, names = (
        _read("config_entry.json"),
        _read("store.json"),
        _read("names.json"),
    )
    # Neither the entry nor the store changed version: nothing to migrate.
    assert saved["version"] == STORAGE_VERSION == 1
    assert (saved_entry["version"], saved_entry["minor_version"]) == (
        CONFIG_ENTRY_VERSION,
        CONFIG_ENTRY_MINOR_VERSION,
    )
    assert not NEW_OPTIONS.keys() & saved_entry["options"].keys()
    assert "reference" not in saved["data"]["control"]
    assert "recalibration" not in saved["data"]["controller"]

    freezer.move_to(NOW)
    await hass.config.async_set_time_zone("Europe/Berlin")
    store_key = store_in_new_domain(
        hass_storage, json.loads(json.dumps(saved)), saved_entry["entry_id"]
    )
    entry = MockConfigEntry(
        domain=DOMAIN,
        title=saved_entry["title"],
        entry_id=saved_entry["entry_id"],
        unique_id=saved_entry["unique_id"],
        version=saved_entry["version"],
        minor_version=saved_entry["minor_version"],
        data=saved_entry["data"],
        options=saved_entry["options"],
    )
    set_input_states(hass, temperature="58.0", energy="100.75")
    set_optional_states(hass)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = entry.runtime_data

    # The entry is as it was, and the new options have their defaults.
    assert dict(entry.options) == saved_entry["options"]
    assert dict(entry.data) == saved_entry["data"]
    for key, value in NEW_OPTIONS.items():
        assert coordinator.parameters[key] == value

    # What was learned and counted is there.
    planner, controller = coordinator.planner, coordinator.controller
    assert planner.mode is Mode.AUTO
    stored_ledger = saved["data"]["control"]["ledger"]
    today, _ = planner.ledger.current(NOW)
    assert today.real_solar_kwh == stored_ledger["today"]["real_solar_kwh"] > 0
    tank = coordinator.model.as_dict()
    for key in ("ua", "ua_covariance", "uncertain_reason", "uncertain_since"):
        assert tank[key] == saved["data"]["tank"][key]
    assert coordinator.settings == saved["data"]["settings"]

    # What is new starts from nothing, and does nothing by itself.
    assert controller.recalibration.status is Status.OFF
    assert controller.calibrating_since is None
    reference = planner.reference
    assert reference.total.since is not None
    assert reference.total.since >= NOW - timedelta(minutes=1)
    assert reference.total.reference_cost == reference.total.real_cost == 0

    # Every entity, device and service of 0.32.1 is still there, same ids.
    registry = er.async_get(hass)
    now_entities = {
        (entity.entity_id, entity.unique_id, entity.platform)
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id)
    }
    names = names_in_new_domain(names)
    before = {tuple(item) for item in names["entities"]}
    assert before <= now_entities
    added = {unique_id for _, unique_id, _ in now_entities - before}
    assert added == {f"{entry.entry_id}_{key}" for key in NEW_ENTITIES}
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), entry.entry_id)
    assert (
        sorted(sorted(map(list, device.identifiers)) for device in devices)
        == names["devices"]
    )
    assert sorted(hass.services.async_services_for_domain(DOMAIN)) == names["services"]

    # Saved again: same version, the old content kept, the new one added.
    await coordinator.async_save_now()
    again = hass_storage[store_key]
    assert again["version"] == STORAGE_VERSION
    assert again["data"].keys() == saved["data"].keys()
    assert again["data"]["control"].keys() - saved["data"]["control"].keys() == {
        "reference"
    }
    assert again["data"]["controller"].keys() - saved["data"]["controller"].keys() == {
        "recalibration"
    }
    assert again["data"]["tank"]["ua"] == saved["data"]["tank"]["ua"]
