"""Websocket commands for the TankWise card.

- ``tankwise_heater/entries``: the loaded entries, for the entry selector of the
  card editor;
- ``tankwise_heater/config``: what the card needs to draw one water heater: its
  entities by key (found by their unique ID, so a renamed entity is still
  found), the volume of the tank and the kind of actuator. The card asks for
  nothing else: choosing the entry is all its configuration.
"""

from __future__ import annotations

from typing import Any

from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
import voluptuous as vol

from .const import CONF_VOLUME, DOMAIN
from .coordinator import TankWiseConfigEntry
from .transfer import answers_to


def _loaded_entries(hass: HomeAssistant) -> list[TankWiseConfigEntry]:
    return [
        entry
        for entry in hass.config_entries.async_entries(DOMAIN)
        if entry.state is ConfigEntryState.LOADED
    ]


@callback
def async_register_commands(hass: HomeAssistant) -> None:
    """Register the commands."""
    websocket_api.async_register_command(hass, ws_entries)
    websocket_api.async_register_command(hass, ws_config)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/entries"})
@callback
def ws_entries(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """List the loaded entries."""
    connection.send_result(
        msg["id"],
        [
            {"entry_id": entry.entry_id, "title": entry.title}
            for entry in _loaded_entries(hass)
        ],
    )


def entry_config(hass: HomeAssistant, entry: TankWiseConfigEntry) -> dict[str, Any]:
    """What the card needs to know about one water heater."""
    coordinator = entry.runtime_data
    prefix = f"{entry.entry_id}_"
    registry = er.async_get(hass)
    entities = {
        item.unique_id.removeprefix(prefix): item.entity_id
        for item in er.async_entries_for_config_entry(registry, entry.entry_id)
        if item.unique_id.startswith(prefix) and item.disabled_by is None
    }
    return {
        "entry_id": entry.entry_id,
        "title": entry.title,
        "version": coordinator.sw_version,
        "volume": float(coordinator.parameters[CONF_VOLUME]),
        "actuator_type": coordinator.actuator_type,
        "entities": entities,
    }


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/config", vol.Optional("entry_id"): str}
)
@callback
def ws_config(
    hass: HomeAssistant,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
) -> None:
    """Entities and settings of one entry (the first one by default)."""
    entries = _loaded_entries(hass)
    entry_id = msg.get("entry_id")
    entry = next(
        (item for item in entries if entry_id is None or answers_to(item, entry_id)),
        None,
    )
    if entry is None:
        connection.send_error(
            msg["id"], websocket_api.ERR_NOT_FOUND, "TankWise entry not found"
        )
        return
    connection.send_result(msg["id"], entry_config(hass, entry))
