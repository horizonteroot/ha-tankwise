"""The Lovelace card: served by the integration and registered by itself.

The bundle lives in ``frontend/tankwise-card.js`` next to this file (built
from the sources in the ``frontend`` folder of the repository). It is served
at ``/tankwise_heater/tankwise-card.js`` and added to the Lovelace resources when
the first entry is set up; the resource is removed with the last entry.
Nothing has to be installed or added by hand.

The URL carries the version of the integration and a short hash of the
bundle (``?v=0.21.0-1a2b3c4d5e``): after an update the browser asks for a new
URL instead of using the copy it kept.
"""

from __future__ import annotations

import contextlib
import hashlib
import logging
from pathlib import Path
from typing import Any

from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant
from homeassistant.loader import async_get_integration

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

BUNDLE = Path(__file__).parent / "frontend" / "tankwise-card.js"
CARD_URL = f"/{DOMAIN}/tankwise-card.js"
DATA_FRONTEND = f"{DOMAIN}_frontend"
LOVELACE = "lovelace"


def _bundle_hash() -> str | None:
    """Short hash of the bundle (None: the bundle is missing)."""
    try:
        return hashlib.sha1(BUNDLE.read_bytes(), usedforsecurity=False).hexdigest()[:10]
    except OSError:
        return None


def _resources(hass: HomeAssistant) -> Any | None:
    """The Lovelace resource collection, when it can be changed (storage mode)."""
    data = hass.data.get(LOVELACE)
    resources = getattr(data, "resources", None)
    if resources is None or not hasattr(resources, "async_create_item"):
        return None
    return resources


def _is_ours(item: dict[str, Any]) -> bool:
    return str(item.get("url", "")).split("?", 1)[0] == CARD_URL


async def async_serve_bundle(hass: HomeAssistant) -> None:
    """Serve the bundle (once, when the integration is set up)."""
    if DATA_FRONTEND in hass.data:
        return
    digest = await hass.async_add_executor_job(_bundle_hash)
    if digest is None:
        _LOGGER.warning("The bundle of the TankWise card is missing: %s", BUNDLE)
        return
    try:
        await hass.http.async_register_static_paths(
            [StaticPathConfig(CARD_URL, str(BUNDLE), False)]
        )
    except RuntimeError:
        _LOGGER.exception("Could not serve the TankWise card")
        return
    integration = await async_get_integration(hass, DOMAIN)
    version = str(integration.version) if integration.version else "0"
    hass.data[DATA_FRONTEND] = f"{CARD_URL}?v={version}-{digest}"


async def async_register_frontend(hass: HomeAssistant) -> None:
    """Serve the bundle and add it to the Lovelace resources."""
    await async_serve_bundle(hass)
    if (url := hass.data.get(DATA_FRONTEND)) is not None:
        await _async_add_resource(hass, url)


async def _async_add_resource(hass: HomeAssistant, url: str) -> None:
    resources = _resources(hass)
    if resources is None:
        # Resources kept in YAML (or no Lovelace at all): load the module
        # with the frontend instead.
        if "frontend" in hass.config.components:
            from homeassistant.components.frontend import (
                add_extra_js_url,
            )

            add_extra_js_url(hass, url)
        return
    try:
        if not resources.loaded:
            await resources.async_load()
            resources.loaded = True
        ours = [item for item in resources.async_items() if _is_ours(item)]
        if not ours:
            await resources.async_create_item({"res_type": "module", "url": url})
            return
        first, *duplicates = ours
        if first.get("url") != url:
            await resources.async_update_item(
                first["id"], {"res_type": "module", "url": url}
            )
        for item in duplicates:
            await resources.async_delete_item(item["id"])
    except Exception:
        _LOGGER.exception("Could not add the TankWise card to the Lovelace resources")


async def async_unregister_frontend(hass: HomeAssistant) -> None:
    """Remove the card from the Lovelace resources (the last entry is gone)."""
    url = hass.data.get(DATA_FRONTEND)
    resources = _resources(hass)
    if resources is None:
        if url and "frontend" in hass.config.components:
            from homeassistant.components.frontend import (
                remove_extra_js_url,
            )

            with contextlib.suppress(KeyError):
                remove_extra_js_url(hass, url)
        return
    try:
        if not resources.loaded:
            await resources.async_load()
            resources.loaded = True
        for item in [item for item in resources.async_items() if _is_ours(item)]:
            await resources.async_delete_item(item["id"])
    except Exception:
        _LOGGER.exception(
            "Could not remove the TankWise card from the Lovelace resources"
        )
