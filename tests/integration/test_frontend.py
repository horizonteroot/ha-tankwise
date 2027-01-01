"""The card: bundle served, Lovelace resource and websocket commands."""

from __future__ import annotations

from http import HTTPStatus
import json
from pathlib import Path

from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.typing import (
    ClientSessionGenerator,
    WebSocketGenerator,
)

from custom_components.tankwise_heater import frontend
from custom_components.tankwise_heater.const import (
    ACTUATOR_SWITCH,
    CONF_ACTUATOR_SWITCH,
    CONF_ACTUATOR_TYPE,
    CONF_VOLUME,
    DOMAIN,
)

from .conftest import REQUIRED_INPUT, set_input_states

ROOT = Path(__file__).parents[2]
MANIFEST = json.loads(
    (ROOT / "custom_components" / DOMAIN / "manifest.json").read_text()
)
# Every entity the card reads or acts on, by its key (unique ID suffix).
CARD_KEYS = {
    "mode",
    "tank_temperature",
    "available_liters",
    "charge",
    "outlet_temperature",
    "mains_water_temperature",
    "target_temperature",
    "actuator",
    "plan",
    "next_heating",
    "cost_today",
    "water_shortages_7d",
    "plan_at_risk",
    "boost_active",
    "boost_target",
    "boost_duration",
    "max_temperature",
    "boost",
    "cancel_boost",
    "boost_switch",
}


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    set_input_states(hass)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def _resources(hass: HomeAssistant) -> list[str]:
    return [item["url"] for item in hass.data["lovelace"].resources.async_items()]


def test_bundle_is_committed_and_defines_the_card() -> None:
    bundle = frontend.BUNDLE.read_text()
    for element in ("tankwise-card", "tankwise-card-editor"):
        assert f'"{element}"' in bundle
    # Nothing is loaded from elsewhere: no CDN, no fonts, no lazy chunks.
    assert "import(" not in bundle
    for outside in ("cdn", "unpkg", "googleapis", "http://", "@import"):
        assert outside not in bundle.lower(), outside


def test_bundle_parses_on_old_browsers() -> None:
    """No ES2021 operators: Chromium older than 85 rejects the whole file."""
    bundle = frontend.BUNDLE.read_text()
    for operator in ("??=", "||=", "&&="):
        assert operator not in bundle


def test_card_uses_the_names_of_the_integration() -> None:
    """The websocket commands and the attributes the card reads exist here."""
    bundle = frontend.BUNDLE.read_text()
    for name in (
        "tankwise_heater/entries",
        "tankwise_heater/config",
        "comfort_boundary_height",
        "liters_above_comfort",
        "tank_volume_l",
        "anti_legionella",
        "boost_target",
        "cancel_boost",
    ):
        assert name in bundle, name


def test_frontend_version_follows_the_manifest() -> None:
    package = json.loads((ROOT / "frontend" / "package.json").read_text())
    assert package["version"] == MANIFEST["version"]


def test_manifest_declares_what_serving_the_card_needs() -> None:
    assert {"http", "websocket_api"} <= set(MANIFEST["dependencies"])
    assert {"frontend", "lovelace"} <= set(MANIFEST["after_dependencies"])


async def test_bundle_is_served(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    hass_client: ClientSessionGenerator,
) -> None:
    await _setup(hass, mock_entry)
    client = await hass_client()
    response = await client.get(frontend.CARD_URL)
    assert response.status == HTTPStatus.OK
    assert "javascript" in response.headers["Content-Type"]
    assert "tankwise-card" in await response.text()


async def test_the_url_carries_the_version(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """A new version (or bundle) is a new URL: the browser fetches it again."""
    await _setup(hass, mock_entry)
    url = hass.data[frontend.DATA_FRONTEND]
    path, _, tag = url.partition("?v=")
    assert path == "/tankwise_heater/tankwise-card.js"
    version, _, digest = tag.rpartition("-")
    assert version == MANIFEST["version"]
    assert digest == frontend._bundle_hash() and len(digest) == 10


async def test_lovelace_resource_is_added_once_and_removed_with_the_entry(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    assert await async_setup_component(hass, "lovelace", {})
    resources = hass.data["lovelace"].resources
    await resources.async_create_item(
        {"res_type": "module", "url": "/local/other-card.js"}
    )
    await _setup(hass, mock_entry)

    urls = _resources(hass)
    assert len(urls) == 2
    ours = next(url for url in urls if url.startswith(frontend.CARD_URL))
    assert ours == hass.data[frontend.DATA_FRONTEND]

    # A reload does not add it again.
    assert await hass.config_entries.async_reload(mock_entry.entry_id)
    await hass.async_block_till_done()
    assert _resources(hass) == urls

    # A second entry shares the resource, and removing one keeps it.
    hass.states.async_set("sensor.second_probe", "50", {"unit_of_measurement": "°C"})
    second = MockConfigEntry(
        domain=DOMAIN,
        title="Second heater",
        unique_id="sensor.second_probe",
        version=mock_entry.version,
        minor_version=mock_entry.minor_version,
        data={**REQUIRED_INPUT, "temperature_sensor": "sensor.second_probe"},
        options=dict(mock_entry.options),
    )
    second.add_to_hass(hass)
    assert await hass.config_entries.async_setup(second.entry_id)
    await hass.async_block_till_done()
    assert _resources(hass) == urls
    assert await hass.config_entries.async_remove(second.entry_id)
    await hass.async_block_till_done()
    assert _resources(hass) == urls

    # The last entry takes the resource with it; the others stay.
    assert await hass.config_entries.async_remove(mock_entry.entry_id)
    await hass.async_block_till_done()
    assert _resources(hass) == ["/local/other-card.js"]


async def test_resource_of_an_older_version_is_updated(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    assert await async_setup_component(hass, "lovelace", {})
    resources = hass.data["lovelace"].resources
    for tag in ("0.20.9-old1", "old2"):
        await resources.async_create_item(
            {"res_type": "module", "url": f"{frontend.CARD_URL}?v={tag}"}
        )
    await _setup(hass, mock_entry)
    assert _resources(hass) == [hass.data[frontend.DATA_FRONTEND]]


async def test_setup_works_without_lovelace(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    await _setup(hass, mock_entry)
    assert "lovelace" not in hass.data
    assert await hass.config_entries.async_remove(mock_entry.entry_id)


async def test_websocket_entries_and_config(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    hass_ws_client: WebSocketGenerator,
    entity_registry_enabled_by_default: None,
) -> None:
    hass.states.async_set("switch.water_heater_plug", "off")
    mock_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        mock_entry,
        options={
            **mock_entry.options,
            CONF_VOLUME: 150,
            CONF_ACTUATOR_TYPE: ACTUATOR_SWITCH,
            CONF_ACTUATOR_SWITCH: "switch.water_heater_plug",
        },
    )
    set_input_states(hass)
    assert await hass.config_entries.async_setup(mock_entry.entry_id)
    await hass.async_block_till_done()

    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "tankwise_heater/entries"})
    assert (await client.receive_json())["result"] == [
        {"entry_id": mock_entry.entry_id, "title": "Water heater"}
    ]

    await client.send_json_auto_id({"type": "tankwise_heater/config"})
    config = (await client.receive_json())["result"]
    assert config["entry_id"] == mock_entry.entry_id
    assert config["title"] == "Water heater"
    assert config["version"] == MANIFEST["version"]
    assert config["volume"] == 150
    assert config["actuator_type"] == "switch"
    entities = config["entities"]
    # Every entity the card reads is there, under its key: choosing the
    # entry is all the card needs.
    assert set(entities) >= CARD_KEYS
    assert entities["tank_temperature"] == "sensor.tankwise_tank_temperature"
    assert entities["target_temperature"] == "sensor.tankwise_target_temperature"
    assert entities["actuator"] == "sensor.tankwise_actuator"
    assert entities["mode"] == "select.tankwise_mode"
    assert entities["boost_target"] == "number.tankwise_boost_target"
    assert entities["boost"] == "button.tankwise_boost"
    assert entities["boost_switch"] == "switch.tankwise_boost"
    assert entities["cancel_boost"] == "button.tankwise_cancel_boost"
    assert entities["boost_active"] == "binary_sensor.tankwise_boost_active"
    for key in CARD_KEYS:
        assert hass.states.get(entities[key]) is not None, key

    await client.send_json_auto_id(
        {"type": "tankwise_heater/config", "entry_id": mock_entry.entry_id}
    )
    assert (await client.receive_json())["result"] == config
    await client.send_json_auto_id(
        {"type": "tankwise_heater/config", "entry_id": "nope"}
    )
    response = await client.receive_json()
    assert not response["success"]
    assert response["error"]["code"] == "not_found"
