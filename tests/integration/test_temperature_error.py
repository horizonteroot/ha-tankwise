"""0.25.2: the *Model temperature error* sensor and its import from the history."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant.common import MockConfigEntry
from pytest_homeassistant.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.tankwise_heater.const import CONF_MODEL_ERROR_MIN_LITERS, DOMAIN
from custom_components.tankwise_heater.coordinator import (
    UPDATE_ENTITY_POLL,
    UPDATE_ENTITY_WAIT,
)
from custom_components.tankwise_heater.model.tank import ConsumptionEvent
from custom_components.tankwise_heater.model.temperature_error import (
    TemperatureErrorSample,
)

from ..model.test_temperature_error import RESTARTS, SHOWERS, SMALL
from .conftest import set_input_states

ERROR = "sensor.tankwise_model_temperature_error"
LAST_DRAW = "sensor.tankwise_last_draw"
UPDATE = "update.tankwise"
NOW = "2026-12-19T17:30:00+00:00"
RELEASES = "https://github.com/horizonteroot/ha-tankwise/releases/tag/"
INSTALLED = "2026-12-18T06:32:13+00:00"
# An installation between the second and the third start of that day: the
# update entity and the way without it then give different draws.
INSTALLED_LATER = "2026-12-18T14:58:00+00:00"
SINCE_INSTALLED_LATER = "draws since 2026-12-18T14:59:54+00:00"
SINCE_PUBLISHED = "draws since 2026-12-18T06:33:47+00:00"
UPDATE_ATTRIBUTES = {
    "installed_version": "v0.25.1",
    "latest_version": "v0.25.1",
    "release_url": RELEASES + "v0.25.1",
}


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(
    recorder_mock: Any, enable_custom_integrations: None
) -> None:
    """The recorder must be set up before Home Assistant in these tests."""


def _time(value: str) -> datetime:
    return datetime.fromisoformat(value)


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> Any:
    set_input_states(hass)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    return entry.runtime_data


def _attributes(row: tuple[str, float, float, float | None, bool]) -> dict[str, Any]:
    _start, liters, model, outlet, heating = row
    return {
        "start_temperature": model,
        "outlet_stable_temperature": outlet,
        "liters": liters,
        "purge_liters": None if outlet is None else 2,
        "shortage": False,
        "while_heating": heating,
        "estimated": False,
        "device_class": "timestamp",
    }


async def _record_history(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    *,
    update: bool = True,
    installed: str = INSTALLED,
) -> None:
    """Record the *Last draw* sensor of 18 and 19/12 and the update entity.

    0.25.1 was installed at 06:32 UTC on 18/12 (``installed``) and the
    integration started with it at 06:33; a shower measured by 0.25.0 came
    before.
    """
    before = ("2026-12-18T06:13:45+00:00", 18, 60.6, 56.9, False)
    tap = ("2026-12-18T16:31:02+00:00", 1, 58.0, None, True)
    writes: list[tuple[datetime, str, str, dict[str, Any]]] = [
        (_time(row[0]) + timedelta(minutes=10), LAST_DRAW, row[0], _attributes(row))
        for row in [before, tap, *SHOWERS, *SMALL]
    ]
    # Each start writes the last draw again.
    writes.append((_time(RESTARTS[0]), LAST_DRAW, before[0], _attributes(before)))
    for restart in RESTARTS[1:]:
        writes.append(
            (_time(restart), LAST_DRAW, SHOWERS[1][0], _attributes(SHOWERS[1]))
        )
    if update:
        for moment, version, latest in (
            (_time("2026-12-18T05:43:19+00:00"), "v0.25.0", "v0.25.0"),
            (_time(installed) - timedelta(seconds=5), "v0.25.0", "v0.25.1"),
            (_time(installed), "v0.25.1", "v0.25.1"),
        ):
            writes.append(
                (
                    moment,
                    UPDATE,
                    "off" if version == latest else "on",
                    {
                        "installed_version": version,
                        "latest_version": latest,
                        "release_url": RELEASES + latest,
                    },
                )
            )
    restarts = {_time(item) for item in RESTARTS}
    for moment, entity_id, state, attributes in sorted(
        writes, key=lambda item: item[0]
    ):
        if entity_id == LAST_DRAW and moment in restarts:
            # A start writes the same draw again, as a new state.
            freezer.move_to(moment - timedelta(seconds=40))
            hass.states.async_remove(entity_id)
            await hass.async_block_till_done()
        freezer.move_to(moment)
        hass.states.async_set(entity_id, state, attributes)
        await hass.async_block_till_done()
    await async_wait_recording_done(hass)
    hass.states.async_remove(LAST_DRAW)
    freezer.move_to(_time(NOW))


async def test_sensor_without_draws(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    await _setup(hass, mock_entry)
    state = hass.states.get(ERROR)
    assert state.state == "unknown"
    assert state.attributes["unit_of_measurement"] == "°C"
    assert state.attributes["state_class"] == "measurement"
    assert "device_class" not in state.attributes
    assert state.attributes["samples"] == 0
    # Nothing to import: done, and not tried again.
    assert mock_entry.runtime_data.temperature_error.history_imported


async def test_sensor_with_the_ten_real_showers(
    hass: HomeAssistant, mock_entry: MockConfigEntry, hass_storage: dict[str, Any]
) -> None:
    coordinator = await _setup(hass, mock_entry)
    for start, liters, model, outlet, heating in SHOWERS:
        coordinator.temperature_error.add(
            TemperatureErrorSample(_time(start), liters, model, outlet, heating)
        )
    await coordinator.async_refresh()
    await hass.async_block_till_done()

    state = hass.states.get(ERROR)
    assert float(state.state) == pytest.approx(0.73)
    attributes = state.attributes
    assert attributes["samples"] == 10
    assert attributes["bias"] == pytest.approx(-0.23)
    assert attributes["max_abs_error"] == 2.8
    assert attributes["last_error"] == 0.2
    assert attributes["last_model_temperature"] == 59.9
    assert attributes["last_outlet_temperature"] == 59.7
    assert attributes["last_draw_start"] == "2026-12-19T16:06:52+00:00"
    assert attributes["minimum_liters"] == 3.0
    assert len(attributes["draws"]) == 10
    assert attributes["draws"][0] == {
        "start": "2026-12-18T08:46:54+00:00",
        "liters": 38,
        "model": 53.9,
        "outlet": 55.2,
        "while_heating": True,
    }

    # Kept across a restart.
    assert await hass.config_entries.async_reload(mock_entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    stored = hass_storage[f"{DOMAIN}.{mock_entry.entry_id}"]["data"]
    assert len(stored["temperature_error"]["samples"]) == 10
    state = hass.states.get(ERROR)
    assert float(state.state) == pytest.approx(0.73)
    assert state.attributes["samples"] == 10


def _event(start: datetime, **changes: Any) -> ConsumptionEvent:
    values: dict[str, Any] = {
        "start": start,
        "end": start + timedelta(minutes=7),
        "energy_kwh": 0.944,
        "start_temperature": 59.9,
        "min_temperature": 56.1,
        "while_heating": True,
        "shortage": False,
        "liters": 19.0,
        "energy_measured_kwh": 0.841,
        "outlet_stable_temperature": 59.7,
        "purge_liters": 2.0,
    }
    return ConsumptionEvent(**{**values, **changes})


async def test_a_draw_while_heating_becomes_a_sample(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    coordinator = await _setup(hass, mock_entry)
    freezer.tick(timedelta(hours=2))
    start = dt_util.utcnow() - timedelta(minutes=10)
    coordinator.model._consumptions.append(_event(start))
    await coordinator.async_refresh()
    await coordinator.async_refresh()  # looked at once
    await hass.async_block_till_done()

    state = hass.states.get(ERROR)
    assert float(state.state) == pytest.approx(0.2)
    assert state.attributes["samples"] == 1
    assert state.attributes["bias"] == pytest.approx(0.2)
    assert state.attributes["draws"][0]["while_heating"] is True
    # The litres sensor is as it was: draws while heating are not its samples.
    assert coordinator.model.accuracy_samples == []


@pytest.mark.parametrize(
    "changes",
    [
        {"outlet_stable_temperature": None, "purge_liters": None},
        {"shortage": True},
        {"estimated": True},
        {"maintenance": True},
    ],
)
async def test_draws_that_are_not_samples(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    changes: dict[str, Any],
) -> None:
    coordinator = await _setup(hass, mock_entry)
    freezer.tick(timedelta(hours=2))
    start = dt_util.utcnow() - timedelta(minutes=10)
    coordinator.model._consumptions.append(_event(start, **changes))
    await coordinator.async_refresh()
    assert coordinator.temperature_error.samples == []
    assert coordinator.temperature_error.last_seen == start


async def test_draws_right_after_a_start_and_old_ones_are_not_samples(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    coordinator = await _setup(hass, mock_entry)
    started = dt_util.utcnow()
    # The last draw the restored model knows, hours old: not looked at.
    coordinator.model._consumptions.append(_event(started - timedelta(hours=5)))
    await coordinator.async_refresh()
    assert coordinator.temperature_error.last_seen is None
    # A draw that began four minutes after the start.
    freezer.tick(timedelta(minutes=14))
    coordinator.model._consumptions.append(_event(started + timedelta(minutes=4)))
    await coordinator.async_refresh()
    assert coordinator.temperature_error.samples == []
    # And one past the first minutes.
    freezer.tick(timedelta(minutes=30))
    coordinator.model._consumptions.append(_event(started + timedelta(minutes=34)))
    await coordinator.async_refresh()
    assert len(coordinator.temperature_error.samples) == 1


async def test_small_draws_follow_the_option(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    coordinator = await _setup(hass, mock_entry)
    for start, liters, model, outlet, heating in SHOWERS + SMALL:
        coordinator.temperature_error.add(
            TemperatureErrorSample(_time(start), liters, model, outlet, heating)
        )
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    state = hass.states.get(ERROR)
    assert float(state.state) == pytest.approx(1.3)
    assert state.attributes["samples"] == 14  # the two draws of 2 L are out
    assert state.attributes["max_abs_error"] == 5.1

    hass.config_entries.async_update_entry(
        mock_entry, options={**mock_entry.options, CONF_MODEL_ERROR_MIN_LITERS: 8.0}
    )
    # The options flow reloads the entry; the samples are all still there.
    assert await hass.config_entries.async_reload(mock_entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    state = hass.states.get(ERROR)
    assert float(state.state) == pytest.approx(0.73)
    assert state.attributes["samples"] == 10
    assert state.attributes["minimum_liters"] == 8.0


async def test_history_is_imported_on_the_first_start(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
    caplog: pytest.LogCaptureFixture,
) -> None:
    await _record_history(hass, freezer)
    coordinator = await _setup(hass, mock_entry)

    tracker = coordinator.temperature_error
    assert tracker.history_imported
    # The 16 draws of 0.25.1 that purged the pipe; not the shower of 0.25.0
    # nor the tap of 1 L.
    assert [item.start for item in tracker.samples] == sorted(
        _time(row[0]) for row in SHOWERS + SMALL
    )
    assert (
        "Model temperature error: 16 sample(s) imported from the history of "
        "sensor.tankwise_last_draw (draws since 2026-12-18T06:33:47+00:00)"
    ) in caplog.text
    state = hass.states.get(ERROR)
    assert float(state.state) == pytest.approx(1.3)
    assert state.attributes["samples"] == 14
    await coordinator.async_save_now()
    stored = hass_storage[f"{DOMAIN}.{mock_entry.entry_id}"]["data"]
    assert stored["temperature_error"]["history_imported"] is True

    # Not read again at the next start.
    caplog.clear()
    assert await hass.config_entries.async_reload(mock_entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert "imported from the history" not in caplog.text
    assert len(mock_entry.runtime_data.temperature_error.samples) == 16


async def test_history_without_the_update_entity(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Installed by hand: from the first start after 0.25.1 was published."""
    await _record_history(hass, freezer, update=False)
    coordinator = await _setup(hass, mock_entry)
    assert len(coordinator.temperature_error.samples) == 16
    assert "draws since 2026-12-18T06:33:47+00:00" in caplog.text


async def test_history_of_an_older_version_is_not_imported(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Updated straight from 0.25.0: its draws are not of this model."""
    await _record_history(hass, freezer)
    hass.states.async_set(
        UPDATE,
        "on",
        {
            "installed_version": "v0.25.0",
            "latest_version": "v0.25.2",
            "release_url": RELEASES + "v0.25.2",
        },
    )
    with pytest.MonkeyPatch.context() as patcher:
        patcher.setattr(
            "custom_components.tankwise_heater.temperature_error_history.installed_since",
            lambda states, start: None,
        )
        coordinator = await _setup(hass, mock_entry)
    assert coordinator.temperature_error.samples == []
    assert coordinator.temperature_error.history_imported
    assert "no sample imported" in caplog.text


async def test_unreadable_history_is_tried_again(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    await _record_history(hass, freezer)
    with pytest.MonkeyPatch.context() as patcher:
        patcher.setattr(
            "custom_components.tankwise_heater.temperature_error_history._fetch",
            lambda *args: (_ for _ in ()).throw(RuntimeError("database locked")),
        )
        coordinator = await _setup(hass, mock_entry)
    assert not coordinator.temperature_error.history_imported
    assert await hass.config_entries.async_reload(mock_entry.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert len(mock_entry.runtime_data.temperature_error.samples) == 16


@pytest.fixture
def advance(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> Callable[[timedelta], Awaitable[None]]:
    """Move the clock of the event loop forward, so no wait is a real one."""
    real = hass.loop.time
    offset = 0.0
    monkeypatch.setattr(hass.loop, "time", lambda: real() + offset)

    async def _advance(delta: timedelta) -> None:
        nonlocal offset
        # One millisecond more than asked. With the frozen clock the loop time
        # is around 1.8e9 s, where a float cannot tell a timer due right now
        # from one due within the clock resolution of the loop (1e-9 s): that
        # timer would never run and the loop would spin for ever.
        offset += delta.total_seconds() + 0.001
        # The timers that are now due run, and then what they woke up.
        await asyncio.sleep(0)
        await hass.async_block_till_done()

    return _advance


async def _start_waiting(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    entry: MockConfigEntry,
    component: str,
) -> Any:
    """Start with the store loaded and its update entity not there yet."""
    await _record_history(hass, freezer, installed=INSTALLED_LATER)
    hass.states.async_remove(UPDATE)
    hass.config.components.add(component)
    set_input_states(hass)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry.runtime_data


@pytest.mark.parametrize("component", ["marketplace", "hacs"])
async def test_history_waits_for_the_update_entity(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
    advance: Callable[[timedelta], Awaitable[None]],
    component: str,
) -> None:
    """The Marketplace, like HACS, may add its update entity after the start."""
    coordinator = await _start_waiting(hass, freezer, mock_entry, component)
    tracker = coordinator.temperature_error
    await advance(UPDATE_ENTITY_POLL)
    assert not tracker.history_imported

    # Unavailable, it does not say which repository it is: still waited for.
    hass.states.async_set(UPDATE, "unavailable")
    await advance(UPDATE_ENTITY_POLL)
    assert not tracker.history_imported

    hass.states.async_set(UPDATE, "off", UPDATE_ATTRIBUTES)
    await advance(UPDATE_ENTITY_POLL)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert tracker.history_imported
    # Only the draws since the start that followed the installation.
    assert SINCE_INSTALLED_LATER in caplog.text
    assert [item.start for item in tracker.samples] == sorted(
        _time(row[0])
        for row in SHOWERS + SMALL
        if _time(row[0]) >= _time(INSTALLED_LATER)
    )


async def test_history_stops_waiting_for_the_update_entity(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
    advance: Callable[[timedelta], Awaitable[None]],
) -> None:
    """Marketplace loaded, TankWise installed by hand: read after the limit."""
    coordinator = await _start_waiting(hass, freezer, mock_entry, "marketplace")
    tracker = coordinator.temperature_error
    polls = UPDATE_ENTITY_WAIT // UPDATE_ENTITY_POLL
    for _ in range(polls - 1):
        await advance(UPDATE_ENTITY_POLL)
    assert not tracker.history_imported

    await advance(UPDATE_ENTITY_POLL)
    await advance(UPDATE_ENTITY_POLL)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert tracker.history_imported
    assert SINCE_PUBLISHED in caplog.text
    assert len(tracker.samples) == 16


async def test_history_does_not_wait_without_hacs_or_the_marketplace(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
    advance: Callable[[timedelta], Awaitable[None]],
) -> None:
    """Neither is loaded: no update entity will come and the clock stays."""
    await _record_history(hass, freezer, installed=INSTALLED_LATER)
    hass.states.async_remove(UPDATE)
    assert {"hacs", "marketplace"}.isdisjoint(hass.config.components)
    coordinator = await _setup(hass, mock_entry)
    assert coordinator.temperature_error.history_imported
    assert SINCE_PUBLISHED in caplog.text
    assert len(coordinator.temperature_error.samples) == 16
