"""0.33.5: the transfer copy, the domain change notice and the admin service.

The next version has another domain: the user deletes TankWise and installs
it again. Deleting the entry writes a copy of all that the new domain needs.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import AsyncMock, patch

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import Context, HomeAssistant, ServiceCall
from homeassistant.exceptions import Unauthorized
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
    issue_registry as ir,
    label_registry as lr,
)
from homeassistant.helpers.storage import Store
from homeassistant.loader import async_get_integration
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant.common import (
    MockConfigEntry,
    MockUser,
    async_mock_service,
)

from custom_components.tankwise.const import (
    CONF_APPOINTMENTS,
    CONF_ENERGY_SENSOR,
    CONFIG_ENTRY_MINOR_VERSION,
    CONFIG_ENTRY_VERSION,
    DEFAULT_PARAMETERS,
    DOMAIN,
    DOMAIN_CHANGE_URL,
    ISSUE_DOMAIN_CHANGE,
    STORAGE_VERSION,
    TRANSFER_STORAGE_KEY,
)
from custom_components.tankwise.model.planning import Mode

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

NOW = "2026-11-18 10:00:00+01:00"
MORNING = {
    "id": "a1b2c3d4",
    "name": "Morning shower",
    "time": "07:00",
    "days": ["mon", "tue", "wed", "thu", "fri"],
    "liters": 60.0,
    "enabled": True,
    "duration": 180,
}
STORED = "sensor.tankwise_stored_energy"
USEFUL = "sensor.tankwise_useful_energy"
OTHER_PROBE = "sensor.other_tank_temperature"


@pytest.fixture
def entry_options() -> dict[str, Any]:
    return {
        **DEFAULT_PARAMETERS,
        CONF_ENERGY_SENSOR: ENERGY,
        CONF_APPOINTMENTS: [MORNING],
    }


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await hass.config.async_set_time_zone("Europe/Berlin")
    set_input_states(hass, temperature="60.0")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def _records(hass_storage: dict[str, Any]) -> list[dict[str, Any]]:
    return hass_storage[TRANSFER_STORAGE_KEY]["data"]["records"]


def _entity(record: dict[str, Any], entity_id: str) -> dict[str, Any]:
    return next(item for item in record["entities"] if item["entity_id"] == entity_id)


async def test_removing_the_entry_leaves_the_whole_copy(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
) -> None:
    """Learned data, appointments and what the user changed in the registries.

    The copy is made inside ``async_remove_entry``, with a real removal: the
    entities and the device are still in their registries at that moment, and
    gone right after it.
    """
    freezer.move_to(NOW)
    await _setup(hass, mock_entry)
    entry_id = mock_entry.entry_id
    coordinator = mock_entry.runtime_data
    coordinator.model._ua = 2.5
    coordinator.model._cutoff_samples = [66.0, 67.0, 68.0]

    entities = er.async_get(hass)
    devices = dr.async_get(hass)
    area = ar.async_get(hass).async_create("Utility room")
    label = lr.async_get(hass).async_create("Hot water")
    # Renamed (entity ID and name), with an icon, a label, an alias and an
    # option of its own; another one disabled; a third one hidden.
    entities.async_update_entity(
        STORED,
        new_entity_id="sensor.boiler_energy",
        name="Boiler energy",
        icon="mdi:water-boiler",
        area_id=area.id,
        labels={label.label_id},
        aliases=["heat in the tank"],
        categories={"helpers": "category_1"},
    )
    entities.async_update_entity_options(
        "sensor.boiler_energy", "sensor", {"display_precision": 1}
    )
    entities.async_update_entity(USEFUL, disabled_by=er.RegistryEntryDisabler.USER)
    entities.async_update_entity(
        "select.tankwise_mode", hidden_by=er.RegistryEntryHider.USER
    )
    [device] = dr.async_entries_for_config_entry(devices, entry_id)
    devices.async_update_device(
        device.id,
        name_by_user="Boiler",
        area_id=area.id,
        labels={label.label_id},
    )
    await hass.async_block_till_done()
    count = len(er.async_entries_for_config_entry(entities, entry_id))
    assert count > 20
    version = str((await async_get_integration(hass, DOMAIN)).version)

    assert await hass.config_entries.async_remove(entry_id)
    await hass.async_block_till_done()

    # Home Assistant has cleared the registries and the store is gone...
    assert er.async_entries_for_config_entry(entities, entry_id) == []
    assert dr.async_entries_for_config_entry(devices, entry_id) == []
    assert f"{DOMAIN}.{entry_id}" not in hass_storage
    # ... and the copy has it all.
    assert hass_storage[TRANSFER_STORAGE_KEY]["version"] == 1
    [record] = _records(hass_storage)
    assert record["format"] == 1
    assert record["created"] == dt_util.utcnow().isoformat()
    assert record["tankwise_version"] == version
    assert record["source_domain"] == "tankwise"
    assert record["source_entry_id"] == entry_id
    assert record["entry"] == {
        "title": "Water heater",
        "unique_id": TEMPERATURE,
        "version": CONFIG_ENTRY_VERSION,
        "minor_version": CONFIG_ENTRY_MINOR_VERSION,
        "data": REQUIRED_INPUT,
        "options": {
            **DEFAULT_PARAMETERS,
            CONF_ENERGY_SENSOR: ENERGY,
            CONF_APPOINTMENTS: [MORNING],
        },
    }
    assert record["store"]["version"] == STORAGE_VERSION
    stored = record["store"]["data"]
    assert stored["tank"]["ua"] == 2.5
    assert stored["tank"]["cutoff_samples"] == [66.0, 67.0, 68.0]
    assert {"tank", "demand", "settings", "controller"} <= set(stored)
    assert record["device"] == {
        "name_by_user": "Boiler",
        "area_id": area.id,
        "labels": [label.label_id],
    }

    assert len(record["entities"]) == count
    assert all(not item["key"].startswith(entry_id) for item in record["entities"])
    assert _entity(record, "sensor.boiler_energy") == {
        "key": "stored_energy",
        "platform": "sensor",
        "entity_id": "sensor.boiler_energy",
        "name": "Boiler energy",
        "icon": "mdi:water-boiler",
        "area_id": area.id,
        "labels": [label.label_id],
        "aliases": ["heat in the tank"],
        "disabled_by": None,
        "hidden_by": None,
        "categories": {"helpers": "category_1"},
        "device_class": None,
        "options": {
            "sensor": {"display_precision": 1, "suggested_display_precision": 2}
        },
    }
    useful = _entity(record, USEFUL)
    assert useful["key"] == "useful_energy"
    assert useful["disabled_by"] == "user"
    assert useful["name"] is None
    assert _entity(record, "select.tankwise_mode")["hidden_by"] == "user"
    appointment = _entity(record, "time.tankwise_morning_shower_time")
    assert appointment["key"] == "appointment_a1b2c3d4_time"
    assert appointment["platform"] == "time"


async def test_two_entries_and_a_second_removal(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
) -> None:
    """One record per water heater; the same one removed again is replaced."""
    freezer.move_to(NOW)
    hass.states.async_set(
        OTHER_PROBE,
        "50.0",
        {"unit_of_measurement": "°C", "device_class": "temperature"},
    )
    other = MockConfigEntry(
        domain=DOMAIN,
        title="Second heater",
        unique_id=OTHER_PROBE,
        version=CONFIG_ENTRY_VERSION,
        minor_version=CONFIG_ENTRY_MINOR_VERSION,
        data={
            **REQUIRED_INPUT,
            "name": "Second heater",
            "temperature_sensor": OTHER_PROBE,
        },
        options=dict(DEFAULT_PARAMETERS),
    )
    await _setup(hass, mock_entry)
    other.add_to_hass(hass)
    assert await hass.config_entries.async_setup(other.entry_id)
    await hass.async_block_till_done()
    mock_entry.runtime_data.model._ua = 2.0
    other.runtime_data.model._ua = 3.0

    assert await hass.config_entries.async_remove(mock_entry.entry_id)
    assert await hass.config_entries.async_remove(other.entry_id)
    await hass.async_block_till_done()
    first, second = _records(hass_storage)
    assert first["entry"]["unique_id"] == TEMPERATURE
    assert first["store"]["data"]["tank"]["ua"] == 2.0
    assert second["entry"]["unique_id"] == OTHER_PROBE
    assert second["entry"]["title"] == "Second heater"
    assert second["store"]["data"]["tank"]["ua"] == 3.0
    assert {item["key"] for item in first["entities"]} >= {
        item["key"] for item in second["entities"]
    }

    # The first water heater is added again, learns something else and is
    # removed again: its record is replaced, the other one is kept as it was.
    again = MockConfigEntry(
        domain=DOMAIN,
        title="Water heater again",
        unique_id=TEMPERATURE,
        version=CONFIG_ENTRY_VERSION,
        minor_version=CONFIG_ENTRY_MINOR_VERSION,
        data=dict(REQUIRED_INPUT),
        options=dict(DEFAULT_PARAMETERS),
    )
    freezer.tick(3600)
    await _setup(hass, again)
    again.runtime_data.model._ua = 4.0
    assert await hass.config_entries.async_remove(again.entry_id)
    await hass.async_block_till_done()
    kept, replaced = _records(hass_storage)
    assert kept == second
    assert replaced["source_entry_id"] == again.entry_id
    assert replaced["entry"]["title"] == "Water heater again"
    assert replaced["store"]["data"]["tank"]["ua"] == 4.0
    assert replaced["created"] > first["created"]


@pytest.mark.parametrize("failure", ["raises", "not_written"])
async def test_a_copy_that_fails_keeps_the_store(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
    caplog: pytest.LogCaptureFixture,
    failure: str,
) -> None:
    """Without the copy on disk the learned state is not deleted.

    The store of Home Assistant logs a failed write without raising, so a
    write that did nothing must be noticed too.
    """
    freezer.move_to(NOW)
    await _setup(hass, mock_entry)
    mock_entry.runtime_data.model._ua = 2.5
    key = f"{DOMAIN}.{mock_entry.entry_id}"
    real_save = Store.async_save

    async def _save(store: Store, data: Any) -> None:
        if store.key != TRANSFER_STORAGE_KEY:
            await real_save(store, data)
        elif failure == "raises":
            raise OSError("disk full")

    with patch.object(Store, "async_save", _save):
        assert await hass.config_entries.async_remove(mock_entry.entry_id)
        await hass.async_block_till_done()

    assert TRANSFER_STORAGE_KEY not in hass_storage
    assert hass_storage[key]["data"]["tank"]["ua"] == 2.5
    assert f".storage/{key}" in caplog.text
    assert [
        record.levelname
        for record in caplog.records
        if "transfer copy" in record.message
    ] == ["ERROR"]


async def test_an_entry_that_is_not_loaded_is_copied_too(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
) -> None:
    """A setup error: the store and the registries of the last good start."""
    freezer.move_to(NOW)
    await _setup(hass, mock_entry)
    mock_entry.runtime_data.model._ua = 2.5
    entities = er.async_get(hass)
    entities.async_update_entity(STORED, name="Boiler energy")
    assert await hass.config_entries.async_unload(mock_entry.entry_id)
    await hass.async_block_till_done()

    with patch(
        "custom_components.tankwise.TankWiseCoordinator.async_config_entry_first_refresh",
        AsyncMock(side_effect=RuntimeError("boom")),
    ):
        assert not await hass.config_entries.async_setup(mock_entry.entry_id)
        await hass.async_block_till_done()
    assert mock_entry.state is ConfigEntryState.SETUP_ERROR

    assert await hass.config_entries.async_remove(mock_entry.entry_id)
    await hass.async_block_till_done()
    [record] = _records(hass_storage)
    assert record["store"]["data"]["tank"]["ua"] == 2.5
    assert record["entry"]["options"][CONF_APPOINTMENTS] == [MORNING]
    assert _entity(record, STORED)["name"] == "Boiler energy"
    assert f"{DOMAIN}.{mock_entry.entry_id}" not in hass_storage


async def test_an_entry_that_never_started_has_no_store(
    hass: HomeAssistant, mock_entry: MockConfigEntry, hass_storage: dict[str, Any]
) -> None:
    mock_entry.add_to_hass(hass)
    assert await hass.config_entries.async_remove(mock_entry.entry_id)
    await hass.async_block_till_done()
    [record] = _records(hass_storage)
    assert record["store"] is None
    assert record["device"] is None
    assert record["entities"] == []
    assert record["entry"]["data"] == REQUIRED_INPUT


async def test_domain_change_notice(
    hass: HomeAssistant, mock_entry: MockConfigEntry, hass_storage: dict[str, Any]
) -> None:
    """A warning that only informs, while there is an entry."""
    issues = ir.async_get(hass)
    assert issues.async_get_issue(DOMAIN, ISSUE_DOMAIN_CHANGE) is None
    await _setup(hass, mock_entry)
    issue = issues.async_get_issue(DOMAIN, ISSUE_DOMAIN_CHANGE)
    assert issue is not None
    assert issue.severity is ir.IssueSeverity.WARNING
    assert issue.is_fixable is False
    assert issue.translation_key == "domain_change"
    assert issue.learn_more_url == DOMAIN_CHANGE_URL
    assert DOMAIN_CHANGE_URL.endswith("/docs/domain-change.md")

    # Ignored by the user: a reload does not bring it back.
    issues.async_ignore(DOMAIN, ISSUE_DOMAIN_CHANGE, True)
    assert await hass.config_entries.async_reload(mock_entry.entry_id)
    await hass.async_block_till_done()
    assert issues.async_get_issue(DOMAIN, ISSUE_DOMAIN_CHANGE).dismissed_version

    assert await hass.config_entries.async_remove(mock_entry.entry_id)
    await hass.async_block_till_done()
    assert issues.async_get_issue(DOMAIN, ISSUE_DOMAIN_CHANGE) is None


async def test_domain_change_notice_stays_for_the_other_entry(
    hass: HomeAssistant, mock_entry: MockConfigEntry, hass_storage: dict[str, Any]
) -> None:
    other = MockConfigEntry(domain=DOMAIN, unique_id=OTHER_PROBE, version=2)
    other.add_to_hass(hass)
    await _setup(hass, mock_entry)
    issues = ir.async_get(hass)
    assert await hass.config_entries.async_remove(mock_entry.entry_id)
    await hass.async_block_till_done()
    assert issues.async_get_issue(DOMAIN, ISSUE_DOMAIN_CHANGE) is not None
    assert await hass.config_entries.async_remove(other.entry_id)
    await hass.async_block_till_done()
    assert issues.async_get_issue(DOMAIN, ISSUE_DOMAIN_CHANGE) is None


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


def _prices(base: float, cheap_hours: tuple[int, ...], cheap: float) -> dict[str, Any]:
    attributes = {f"price_{hour:02d}h": base for hour in range(24)}
    attributes |= {f"price_{hour:02d}h": cheap for hour in cheap_hours}
    attributes["unit_of_measurement"] = "€/kWh"
    return attributes


async def test_removing_while_heating_from_the_grid(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
) -> None:
    """What happens today: the regulator is left as it is, in manual mode.

    Neither the unload nor the removal sends an order. This test documents
    the behaviour, which the guide of the domain change warns about.
    """
    freezer.move_to("2026-11-18 14:31:00+01:00")
    entry = MockConfigEntry(
        domain=DOMAIN,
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
            CONF_APPOINTMENTS: [{**MORNING, "time": "17:00", "days": ["wed"]}],
        },
    )
    await hass.config.async_set_time_zone("Europe/Berlin")
    set_input_states(hass, temperature="40.0")
    hass.states.async_set(PRICE, "0.20", _prices(0.20, (14, 15), 0.08))
    hass.states.async_set(INJECTION, "0.05", _prices(0.05, (), 0.05))
    hass.states.async_set(EXPORT_POWER, "0", {"unit_of_measurement": "W"})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    calls: list[list[ServiceCall]] = [
        async_mock_service(hass, "switch", service)
        for service in ("turn_on", "turn_off")
    ]
    await entry.runtime_data.async_set_mode(Mode.AUTO)
    await hass.async_block_till_done()
    on, off = calls
    assert [call.data["entity_id"] for call in on] == [MANUAL]
    hass.states.async_set(MANUAL, "on")
    await hass.async_block_till_done()

    assert await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert off == []
    assert len(on) == 1
    assert hass.states.get(MANUAL).state == "on"
    [record] = _records(hass_storage)
    # The copy says that the manual mode was TankWise's own doing.
    assert record["store"]["data"]["controller"]["owns_manual"] is True
