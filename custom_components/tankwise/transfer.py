"""Transfer copy of a config entry, written when the entry is deleted.

The next version of TankWise has another domain, and Home Assistant cannot
update an integration to one with another domain: the user deletes TankWise,
uninstalls it and installs the new one. Deleting the entry deletes its store,
and Home Assistant then forgets its entities and its device. Before that
happens, everything the new domain needs to carry on where this one stopped
is written to a store of its own, ``.storage/tankwise.transfer``: the config
entry, the learned state and what the user changed in the entity and device
registries.

The format is documented in ``docs/architecture.md`` (*Transfer copy*): the
version that reads it lives in another domain and only has that description.
"""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.storage import Store
from homeassistant.loader import async_get_integration
from homeassistant.util import dt as dt_util

from .const import (
    DOMAIN,
    STORAGE_VERSION,
    TRANSFER_FORMAT,
    TRANSFER_STORAGE_KEY,
    TRANSFER_STORAGE_VERSION,
)
from .storage import TankWiseStore

_LOGGER = logging.getLogger(__name__)

type TransferRecord = dict[str, Any]


def _transfer_store(hass: HomeAssistant) -> Store[dict[str, Any]]:
    return Store(hass, TRANSFER_STORAGE_VERSION, TRANSFER_STORAGE_KEY)


def _entity_record(entry_id: str, entity: er.RegistryEntry) -> dict[str, Any]:
    """Return what the user can change of one entity, and how to find it."""
    return {
        # Unique ID without the entry ID: the same entity in the new entry.
        "key": entity.unique_id.removeprefix(f"{entry_id}_"),
        "platform": entity.domain,
        "entity_id": entity.entity_id,
        "name": entity.name,
        "icon": entity.icon,
        "area_id": entity.area_id,
        "labels": sorted(entity.labels),
        # None stands for the name of the entity, as the registry stores it.
        "aliases": [
            alias if isinstance(alias, str) else None for alias in entity.aliases
        ],
        "disabled_by": entity.disabled_by.value if entity.disabled_by else None,
        "hidden_by": entity.hidden_by.value if entity.hidden_by else None,
        "categories": dict(entity.categories),
        "device_class": entity.device_class,
        "options": {
            domain: dict(options) for domain, options in entity.options.items()
        },
    }


def _device_record(hass: HomeAssistant, entry_id: str) -> dict[str, Any] | None:
    """Return what the user changed of the device of the entry."""
    identifier = (DOMAIN, entry_id)
    device = next(
        (
            device
            for device in dr.async_entries_for_config_entry(
                dr.async_get(hass), entry_id
            )
            if identifier in device.identifiers
        ),
        None,
    )
    if device is None:
        return None
    return {
        "name_by_user": device.name_by_user,
        "area_id": device.area_id,
        "labels": sorted(device.labels),
    }


async def _async_build_record(
    hass: HomeAssistant, entry: ConfigEntry
) -> TransferRecord:
    integration = await async_get_integration(hass, DOMAIN)
    stored = await TankWiseStore(hass, entry.entry_id).async_load()
    registry = er.async_get(hass)
    return {
        "format": TRANSFER_FORMAT,
        "created": dt_util.utcnow().isoformat(),
        "tankwise_version": str(integration.version) if integration.version else None,
        "source_domain": DOMAIN,
        "source_entry_id": entry.entry_id,
        "entry": {
            "title": entry.title,
            "unique_id": entry.unique_id,
            "version": entry.version,
            "minor_version": entry.minor_version,
            "data": dict(entry.data),
            "options": dict(entry.options),
        },
        # The whole store of the entry, as the unload has just saved it; None
        # when the entry never got to save one.
        "store": (
            None if stored is None else {"version": STORAGE_VERSION, "data": stored}
        ),
        "device": _device_record(hass, entry.entry_id),
        "entities": sorted(
            (
                _entity_record(entry.entry_id, entity)
                for entity in er.async_entries_for_config_entry(
                    registry, entry.entry_id
                )
            ),
            key=lambda item: (item["platform"], item["key"]),
        ),
    }


def _same_source(record: TransferRecord, other: TransferRecord) -> bool:
    """Return True if both records are copies of the same water heater."""
    unique_id = record["entry"]["unique_id"]
    if unique_id is not None:
        return other.get("entry", {}).get("unique_id") == unique_id
    return other.get("source_entry_id") == record["source_entry_id"]


async def async_save_transfer(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Write the transfer copy of an entry; True only if it is on disk.

    A record of the same water heater (same unique ID) is replaced; the
    records of other entries are kept. A failed write is logged by the store
    without raising, so the file is read back before the copy is trusted.
    """
    try:
        record = await _async_build_record(hass, entry)
        previous = await _transfer_store(hass).async_load() or {}
        records = [
            other
            for other in previous.get("records", [])
            if not _same_source(record, other)
        ]
        await _transfer_store(hass).async_save({"records": [*records, record]})
        written = await _transfer_store(hass).async_load() or {}
    except Exception:
        _LOGGER.exception(
            "The transfer copy of %s could not be written; its learned data "
            "stays in .storage/%s.%s",
            entry.title,
            DOMAIN,
            entry.entry_id,
        )
        return False
    if record not in written.get("records", []):
        _LOGGER.error(
            "The transfer copy of %s is not in .storage/%s after writing it; "
            "its learned data stays in .storage/%s.%s",
            entry.title,
            TRANSFER_STORAGE_KEY,
            DOMAIN,
            entry.entry_id,
        )
        return False
    return True
