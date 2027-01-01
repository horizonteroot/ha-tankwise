"""Recovery of the transfer copy left by TankWise 0.33.5.

Until 0.33.5 the domain was ``tankwise``. Home Assistant cannot update an
integration to another domain, so the user deleted that TankWise and added
this one. Deleting its entry left, in ``.storage/tankwise.transfer``, a copy
of the config entry, the learned state and what the user had changed in the
entity and device registries. The format is described in
``docs/architecture.md`` (*Transfer copy*).

The config flow offers the copies (``async_load_records``) and creates the
entry with a mark that names the copy (``CONF_TRANSFER_SOURCE`` in its data).
On the first load of that entry, before the coordinator and the platforms
exist, ``async_restore_transfer`` writes the learned state to the store of
the entry and registers the entities with the entity IDs they had, so the
platforms find them in the registry: the history and the statistics, which
the recorder keeps by entity ID, go on where they were. Once the entry has
loaded, ``async_finish_transfer`` removes the mark and the record.

Until then nothing is deleted. A load that fails leaves the mark and the
record, and the next one starts again from the copy: the store is written
again and the entities, found by their unique ID, are not created twice.
"""

from __future__ import annotations

from collections.abc import Callable
import contextlib
from datetime import datetime
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant, split_entity_id
from homeassistant.helpers import (
    area_registry as ar,
    device_registry as dr,
    entity_registry as er,
    label_registry as lr,
)
from homeassistant.helpers.device_registry import DeviceEntryType
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    ACTUATOR_REGULATOR,
    CONF_ACTUATOR_TYPE,
    CONF_CUTOFF_TEMPERATURE,
    CONF_FORMER_ENTRY_ID,
    CONF_RATED_POWER,
    CONF_SOLAR_FORECAST_SENSOR,
    CONF_TEMPERATURE_SENSOR,
    CONF_TRANSFER_SOURCE,
    CONF_WATER_REGION,
    CONFIG_ENTRY_MINOR_VERSION,
    CONFIG_ENTRY_VERSION,
    CONFIGURATION_URL,
    DEFAULT_CUTOFF_TEMPERATURE,
    DEFAULT_RATED_POWER,
    DOMAIN,
    FORMER_DOMAIN,
    MANUFACTURER,
    MODEL,
    STORAGE_VERSION,
    TRANSFER_FORMAT,
    TRANSFER_STORAGE_KEY,
    TRANSFER_STORAGE_VERSION,
)
from .model.water import REGION_BALEARIC_ISLANDS
from .storage import TankWiseStore

_LOGGER = logging.getLogger(__name__)

type TransferRecord = dict[str, Any]

# Defaults of the versions before 2.2 and 2.4 (see ``async_migrate_entry``).
_V1_DEFAULT_CUTOFF_TEMPERATURE = 47.0
_V1_DEFAULT_RATED_POWER = 1450
_FORMER_DEFAULT_WATER_REGION = REGION_BALEARIC_ISLANDS


def _transfer_store(hass: HomeAssistant) -> Store[dict[str, Any]]:
    return Store(hass, TRANSFER_STORAGE_VERSION, TRANSFER_STORAGE_KEY)


# ---------------------------------------------------------------------------
# Reading the copies
# ---------------------------------------------------------------------------
def _is_valid(record: Any) -> bool:
    """Return True for a record of the known format with all that is needed."""
    if not isinstance(record, dict) or record.get("format") != TRANSFER_FORMAT:
        return False
    entry = record.get("entry")
    if not isinstance(entry, dict) or not isinstance(
        record.get("source_entry_id"), str
    ):
        return False
    if not isinstance(entry.get("data"), dict) or not isinstance(
        entry.get("options"), dict
    ):
        return False
    if not isinstance(entry.get("title"), str) or not entry["data"].get(
        CONF_TEMPERATURE_SENSOR
    ):
        return False
    version, minor = entry.get("version"), entry.get("minor_version")
    if not isinstance(version, int) or not isinstance(minor, int):
        return False
    # Version 1 (0.2.x) kept settings in other places; a later major version
    # is one this TankWise does not know.
    if version != CONFIG_ENTRY_VERSION:
        return False
    store = record.get("store")
    if store is not None and not (
        isinstance(store, dict) and isinstance(store.get("data"), dict)
    ):
        return False
    return isinstance(record.get("entities", []), list)


async def async_load_records(hass: HomeAssistant) -> list[TransferRecord]:
    """Return the copies that can be recovered; none if the file is unusable.

    A file that cannot be read, of another version or with anything else in
    it must never stop the user from setting TankWise up from scratch.
    """
    try:
        stored = await _transfer_store(hass).async_load()
    except Exception:
        _LOGGER.exception(
            "The transfer copy in .storage/%s could not be read", TRANSFER_STORAGE_KEY
        )
        return []
    if not isinstance(stored, dict) or not isinstance(stored.get("records"), list):
        return []
    records = [record for record in stored["records"] if _is_valid(record)]
    if len(records) != len(stored["records"]):
        _LOGGER.warning(
            "%d record(s) of .storage/%s have an unknown format and are ignored",
            len(stored["records"]) - len(records),
            TRANSFER_STORAGE_KEY,
        )
    return records


def record_unique_id(record: TransferRecord) -> str:
    """Return the unique ID the entry of a record gets: its temperature probe."""
    entry = record["entry"]
    return str(entry.get("unique_id") or entry["data"][CONF_TEMPERATURE_SENSOR])


def record_created(record: TransferRecord) -> datetime | None:
    """Return when the copy was written."""
    created = record.get("created")
    return dt_util.parse_datetime(created) if isinstance(created, str) else None


def record_mode(record: TransferRecord) -> str | None:
    """Return the operating mode the copy was left in; None if it has none."""
    store = record.get("store") or {}
    control = store.get("data", {}).get("control")
    mode = control.get("mode") if isinstance(control, dict) else None
    return mode if isinstance(mode, str) else None


def migrated_options(minor_version: int, options: dict[str, Any]) -> dict[str, Any]:
    """Return the options of a version 2 entry as the current minor version.

    The same steps as ``async_migrate_entry``, for an entry that does not
    exist yet: the one of a copy written by an older minor version.
    """
    options = dict(options)
    if minor_version < 2:
        if options.get(CONF_CUTOFF_TEMPERATURE) == _V1_DEFAULT_CUTOFF_TEMPERATURE:
            options[CONF_CUTOFF_TEMPERATURE] = DEFAULT_CUTOFF_TEMPERATURE
        if options.get(CONF_RATED_POWER) == _V1_DEFAULT_RATED_POWER:
            options[CONF_RATED_POWER] = DEFAULT_RATED_POWER
    if minor_version < 3:
        options.pop(CONF_SOLAR_FORECAST_SENSOR, None)
    if minor_version < 4:
        options.setdefault(CONF_WATER_REGION, _FORMER_DEFAULT_WATER_REGION)
    if minor_version < 5:
        options.setdefault(CONF_ACTUATOR_TYPE, ACTUATOR_REGULATOR)
    return options


def record_entry(record: TransferRecord) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return the data and the options of a record, migrated to this version."""
    entry = record["entry"]
    options = dict(entry["options"])
    if entry["minor_version"] < CONFIG_ENTRY_MINOR_VERSION:
        options = migrated_options(entry["minor_version"], options)
    data = dict(entry["data"])
    data.setdefault(CONF_NAME, entry["title"])
    return data, options


def former_entries(hass: HomeAssistant) -> list[ConfigEntry]:
    """Return the entries of the TankWise of the former domain still configured.

    Another integration uses the domain ``tankwise``: only an entry with
    TankWise's own temperature probe in its data is TankWise's.
    """
    return [
        entry
        for entry in hass.config_entries.async_entries(FORMER_DOMAIN)
        if entry.data.get(CONF_TEMPERATURE_SENSOR)
    ]


def answers_to(entry: ConfigEntry, entry_id: str) -> bool:
    """Whether ``entry_id`` names this entry, by its ID or by the one it had.

    A card or an action configured before the domain changed still carries
    the ID of the entry that was deleted.
    """
    return entry_id in (entry.entry_id, entry.data.get(CONF_FORMER_ENTRY_ID))


# ---------------------------------------------------------------------------
# First load of a recovered entry
# ---------------------------------------------------------------------------
async def _async_find_record(
    hass: HomeAssistant, entry: ConfigEntry
) -> TransferRecord | None:
    source = entry.data.get(CONF_TRANSFER_SOURCE)
    return next(
        (
            record
            for record in await async_load_records(hass)
            if record["source_entry_id"] == source
        ),
        None,
    )


def _enum[E](kind: Callable[[str], E], value: Any) -> E | None:
    """Return a registry enum from its stored value; None if unknown."""
    if not isinstance(value, str):
        return None
    with contextlib.suppress(ValueError):
        return kind(value)
    return None


def _aliases(stored: Any) -> Any:
    """Return the aliases of a record as the entity registry takes them.

    ``None`` stands for the entity's own name, which the registry keeps as a
    marker; the versions of Home Assistant without that marker took a set
    of strings.
    """
    items = stored if isinstance(stored, list) else []
    marker = getattr(er, "COMPUTED_NAME", None)
    if marker is None:
        return {alias for alias in items if isinstance(alias, str)}
    aliases = [marker if alias is None else alias for alias in items]
    return aliases or [marker]


def _area(hass: HomeAssistant, area_id: Any) -> str | None:
    """Return the area of a record if it still exists."""
    if not isinstance(area_id, str):
        return None
    return area_id if ar.async_get(hass).async_get_area(area_id) else None


def _labels(hass: HomeAssistant, labels: Any) -> set[str]:
    """Return the labels of a record that still exist."""
    registry = lr.async_get(hass)
    return {
        label
        for label in (labels if isinstance(labels, list) else [])
        if isinstance(label, str) and registry.async_get_label(label)
    }


def _restore_device(
    hass: HomeAssistant, entry: ConfigEntry, record: TransferRecord
) -> dr.DeviceEntry:
    """Create the device of the entry, with what the user had set on it."""
    devices = dr.async_get(hass)
    device = devices.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id)},
        name=entry.title,
        entry_type=DeviceEntryType.SERVICE,
        manufacturer=MANUFACTURER,
        model=MODEL,
        configuration_url=CONFIGURATION_URL,
    )
    saved = record.get("device")
    if not isinstance(saved, dict):
        return device
    name = saved.get("name_by_user")
    updated = devices.async_update_device(
        device.id,
        name_by_user=name if isinstance(name, str) else None,
        area_id=_area(hass, saved.get("area_id")),
        labels=_labels(hass, saved.get("labels")),
    )
    return updated or device


def _restore_entity(
    hass: HomeAssistant,
    entry: ConfigEntry,
    device_id: str,
    saved: dict[str, Any],
) -> None:
    """Register one entity with the entity ID and the settings it had."""
    key, platform = saved.get("key"), saved.get("platform")
    wanted = saved.get("entity_id")
    if not (
        isinstance(key, str) and isinstance(platform, str) and isinstance(wanted, str)
    ):
        return
    try:
        wanted_platform, object_id = split_entity_id(wanted)
    except ValueError:
        return
    if wanted_platform != platform:
        return
    registry = er.async_get(hass)
    unique_id = f"{entry.entry_id}_{key}"
    disabled_by = _enum(er.RegistryEntryDisabler, saved.get("disabled_by"))
    hidden_by = _enum(er.RegistryEntryHider, saved.get("hidden_by"))

    entity_id = registry.async_get_entity_id(platform, DOMAIN, unique_id)
    if entity_id is None:
        occupied = registry.async_get(wanted) is not None or not (
            hass.states.async_available(wanted)
        )
        if occupied:
            _LOGGER.warning(
                "%s is used by something else, so the TankWise entity that had "
                "that entity ID gets another one; its history stays under %s",
                wanted,
                wanted,
            )
        entity_id = registry.async_get_or_create(
            platform,
            DOMAIN,
            unique_id,
            config_entry=entry,
            device_id=device_id,
            suggested_object_id=object_id,
            disabled_by=disabled_by,
            hidden_by=hidden_by,
            has_entity_name=True,
        ).entity_id
        if entity_id != wanted and not occupied:
            entity_id = registry.async_update_entity(
                entity_id, new_entity_id=wanted
            ).entity_id

    categories = saved.get("categories")
    registry.async_update_entity(
        entity_id,
        name=saved.get("name"),
        icon=saved.get("icon"),
        area_id=_area(hass, saved.get("area_id")),
        device_class=saved.get("device_class"),
        labels=_labels(hass, saved.get("labels")),
        aliases=_aliases(saved.get("aliases")),
        categories=dict(categories) if isinstance(categories, dict) else {},
        disabled_by=disabled_by,
        hidden_by=hidden_by,
    )
    options = saved.get("options")
    for domain, values in (options if isinstance(options, dict) else {}).items():
        if isinstance(values, dict):
            registry.async_update_entity_options(entity_id, domain, values)


async def async_restore_transfer(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Put what a copy holds where this entry will read it; True if it did.

    Called at the start of every load of an entry that still carries the mark
    of a recovery. The copy is the source until the entry has loaded, so a
    load that failed half way is repeated from it.
    """
    if not entry.data.get(CONF_TRANSFER_SOURCE):
        return False
    record = await _async_find_record(hass, entry)
    if record is None:
        _LOGGER.warning(
            "%s was to be recovered from its transfer copy, but the copy is not "
            "in .storage/%s any more; it carries on with what it has",
            entry.title,
            TRANSFER_STORAGE_KEY,
        )
        return True

    store = record.get("store")
    if store is not None:
        if store.get("version", STORAGE_VERSION) > STORAGE_VERSION:
            _LOGGER.warning(
                "The learned data of the transfer copy of %s was saved by a "
                "later version and is not recovered",
                entry.title,
            )
        else:
            await TankWiseStore(hass, entry.entry_id).async_save(store["data"])

    device = _restore_device(hass, entry, record)
    for saved in record.get("entities", []):
        if not isinstance(saved, dict):
            continue
        # One entity that cannot be registered as it was must not stop the
        # rest, nor the entry: its platform creates it as a new one.
        try:
            _restore_entity(hass, entry, device.id, saved)
        except Exception:
            _LOGGER.exception(
                "%s could not be recovered as it was", saved.get("entity_id")
            )
    _LOGGER.info(
        "Recovered %s from the copy that TankWise %s left on %s",
        entry.title,
        record.get("tankwise_version"),
        record.get("created"),
    )
    return True


async def async_finish_transfer(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Forget the copy of an entry that has loaded with its data.

    The mark goes first: from then on the store of the entry is the only
    source, and a copy that could not be removed is never read over it.
    """
    source = entry.data[CONF_TRANSFER_SOURCE]
    hass.config_entries.async_update_entry(
        entry,
        data={
            key: value
            for key, value in entry.data.items()
            if key != CONF_TRANSFER_SOURCE
        },
    )
    try:
        stored = await _transfer_store(hass).async_load()
        if not isinstance(stored, dict) or not isinstance(stored.get("records"), list):
            return
        records = [
            record
            for record in stored["records"]
            if not (
                isinstance(record, dict) and record.get("source_entry_id") == source
            )
        ]
        if records:
            await _transfer_store(hass).async_save({**stored, "records": records})
        else:
            await _transfer_store(hass).async_remove()
    except Exception:
        _LOGGER.exception(
            "%s was recovered, but its copy could not be removed from .storage/%s",
            entry.title,
            TRANSFER_STORAGE_KEY,
        )
