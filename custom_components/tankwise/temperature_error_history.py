"""Fill the model temperature error from the recorded *Last draw* sensor.

The first time a version with the *Model temperature error* sensor starts,
its samples are rebuilt from the recorder history of the *Last draw* sensor:
its state is the start of each draw and its attributes carry the temperature
the model gave the water leaving the tank when the draw started
(``start_temperature``, taken before the draw anchors the model to the
outlet) and the steady temperature the outlet reached.

Only the draws measured by the model of 0.25.1 or later are used, and never
more than the last :data:`HISTORY_DAYS` days. When that model started is
taken from the update entity of the repository (HACS or the Marketplace
records the installed version): the first start of the integration after
0.25.1 or a later version was installed. Without that entity, the first start
of the integration after 0.25.1 was published.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from functools import partial
import logging

from awesomeversion import AwesomeVersion
from awesomeversion.exceptions import AwesomeVersionException
from homeassistant.core import HomeAssistant, State
from homeassistant.util import dt as dt_util

from .const import CONFIGURATION_URL
from .model.temperature_error import (
    HistoryRow,
    TemperatureErrorSample,
    restarts_from_history,
    samples_from_history,
)

_LOGGER = logging.getLogger(__name__)

RECORDER_DOMAIN = "recorder"
HISTORY_DAYS = 7
# The first version whose model the samples are comparable with, and when it
# was published (no installation can be older).
MODEL_VERSION = AwesomeVersion("0.25.1")
MODEL_PUBLISHED = datetime.fromisoformat("2026-12-18T06:00:00+00:00")
_REPOSITORY = CONFIGURATION_URL.removeprefix("https://").rstrip("/") + "/"


def _fetch(
    hass: HomeAssistant, entity_ids: list[str], start: datetime, end: datetime
) -> dict[str, list[State]]:
    """Read the states with their attributes (runs in the recorder thread)."""
    from homeassistant.components.recorder import history

    states = history.get_significant_states(
        hass,
        start,
        end,
        entity_ids,
        None,
        include_start_time_state=True,
        significant_changes_only=False,
        minimal_response=False,
        no_attributes=False,
    )
    return {
        entity_id: [state for state in entity_states if isinstance(state, State)]
        for entity_id, entity_states in states.items()
    }


def update_entity(hass: HomeAssistant) -> str | None:
    """Return the update entity of this repository, if there is one.

    HACS and the Marketplace both give it the GitHub address of the
    repository as ``release_url``. An unavailable entity does not show it and
    is not found.
    """
    for state in hass.states.async_all("update"):
        url = str(state.attributes.get("release_url") or "")
        if _REPOSITORY in url + "/":
            return state.entity_id
    return None


def _is_model_version(value: object) -> bool:
    try:
        return AwesomeVersion(str(value).removeprefix("v")) >= MODEL_VERSION
    except AwesomeVersionException:
        return False


def installed_since(states: list[State], start: datetime) -> datetime | None:
    """When 0.25.1 or later was installed, from the update entity's history.

    ``start`` if it was already installed when the history begins; None if
    the history never shows it.
    """
    for state in states:
        if _is_model_version(state.attributes.get("installed_version")):
            return max(start, state.last_changed)
    return None


async def async_import_temperature_error(
    hass: HomeAssistant, entity_id: str
) -> list[TemperatureErrorSample] | None:
    """Return the samples of the recorded draws; None if they cannot be read."""
    if RECORDER_DOMAIN not in hass.config.components:
        return None
    from homeassistant.components.recorder import get_instance

    end = dt_util.utcnow()
    start = end - timedelta(days=HISTORY_DAYS)
    update = update_entity(hass)
    entity_ids = [entity_id, *([update] if update else [])]
    try:
        history = await get_instance(hass).async_add_executor_job(
            partial(_fetch, hass, entity_ids, start, end)
        )
    except Exception:
        _LOGGER.warning(
            "Model temperature error: could not read the history of %s", entity_id
        )
        return None
    rows = [
        HistoryRow(state.state, state.attributes, state.last_changed)
        for state in history.get(entity_id, [])
    ]
    restarts = restarts_from_history(rows)
    if update:
        installed = installed_since(history.get(update, []), start)
        if installed is None:
            _LOGGER.info(
                "Model temperature error: no sample imported, %s does not show "
                "version %s or later installed in the last %d days",
                update,
                MODEL_VERSION,
                HISTORY_DAYS,
            )
            return []
        # The new model runs from the start that followed the installation.
        since = next((item for item in restarts if item >= installed), installed)
    else:
        published = max(start, MODEL_PUBLISHED)
        first = next((item for item in restarts if item >= published), None)
        if first is None and start < MODEL_PUBLISHED:
            _LOGGER.info(
                "Model temperature error: no sample imported, the history of %s "
                "shows no start since version %s was published",
                entity_id,
                MODEL_VERSION,
            )
            return []
        since = first or start
    samples = samples_from_history(rows, since=since, restarts=restarts)
    _LOGGER.info(
        "Model temperature error: %d sample(s) imported from the history of %s "
        "(draws since %s)",
        len(samples),
        entity_id,
        since.isoformat(timespec="seconds"),
    )
    return samples
