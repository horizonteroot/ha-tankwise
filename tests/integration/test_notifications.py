"""Optional notices: plan at risk (debounced) and confirmed shortages."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import Any

from homeassistant.components.persistent_notification import (
    _async_get_or_create_notifications,
)
from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant.common import (
    MockConfigEntry,
    async_mock_service,
)

from custom_components.tankwise_heater.const import (
    CONF_NOTIFY_EVENTS,
    CONF_NOTIFY_RISK_DEBOUNCE,
    CONF_NOTIFY_TARGETS,
    DEFAULT_PARAMETERS,
    NOTICES,
)
from custom_components.tankwise_heater.messages import MESSAGES
from custom_components.tankwise_heater.model.tank import ConsumptionEvent
from custom_components.tankwise_heater.notifications import Notifier

from .conftest import set_input_states

NOW = datetime(2026, 12, 10, 21, 0, tzinfo=UTC)


@pytest.fixture
def extra_options() -> dict[str, Any]:
    return {CONF_NOTIFY_EVENTS: list(NOTICES)}


@pytest.fixture
def entry_options(extra_options: dict[str, Any]) -> dict[str, Any]:
    return {**DEFAULT_PARAMETERS, **extra_options}


async def _setup(hass: HomeAssistant, entry: MockConfigEntry):
    set_input_states(hass)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    coordinator = entry.runtime_data
    return coordinator.notifier, coordinator.data.tank


def _messages(hass: HomeAssistant) -> list[str]:
    return [
        item["message"] for item in _async_get_or_create_notifications(hass).values()
    ]


def _shortage(end: datetime, **changes: Any) -> ConsumptionEvent:
    event = ConsumptionEvent(
        start=end - timedelta(minutes=6),
        end=end,
        energy_kwh=1.2,
        start_temperature=46.0,
        min_temperature=35.5,
        while_heating=False,
        shortage=True,
        short_liters=7.0,
    )
    return replace(event, **changes)


def test_defaults_send_nothing() -> None:
    assert DEFAULT_PARAMETERS[CONF_NOTIFY_EVENTS] == []
    assert DEFAULT_PARAMETERS[CONF_NOTIFY_TARGETS] == []
    assert DEFAULT_PARAMETERS[CONF_NOTIFY_RISK_DEBOUNCE] == 10


def test_messages_in_both_languages() -> None:
    assert set(MESSAGES["en"]) == set(MESSAGES["es"])


async def test_plan_at_risk_is_notified_once_after_the_debounce(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    notifier, tank = await _setup(hass, mock_entry)
    await notifier.async_update(NOW, tank, ["appointments"], [])
    await notifier.async_update(NOW + timedelta(minutes=9), tank, ["appointments"], [])
    assert _messages(hass) == []
    await notifier.async_update(NOW + timedelta(minutes=10), tank, ["appointments"], [])
    assert _messages(hass) == [
        "The hot water plan is at risk: an appointment will not be covered in time."
    ]
    # Once per episode.
    _async_get_or_create_notifications(hass).clear()
    await notifier.async_update(NOW + timedelta(minutes=30), tank, ["appointments"], [])
    assert _messages(hass) == []
    # A risk that clears before the debounce is never notified.
    await notifier.async_update(NOW + timedelta(minutes=31), tank, [], [])
    await notifier.async_update(NOW + timedelta(minutes=32), tank, ["demand"], [])
    await notifier.async_update(NOW + timedelta(minutes=40), tank, [], [])
    await notifier.async_update(NOW + timedelta(minutes=50), tank, [], [])
    assert _messages(hass) == []
    # A new episode is notified again.
    await notifier.async_update(NOW + timedelta(minutes=60), tank, ["demand"], [])
    await notifier.async_update(NOW + timedelta(minutes=70), tank, ["demand"], [])
    assert _messages(hass) == [
        "The hot water plan is at risk: the expected demand will not be covered."
    ]


@pytest.mark.parametrize("extra_options", [{}])
async def test_nothing_is_sent_unless_chosen(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    notifier, tank = await _setup(hass, mock_entry)
    await notifier.async_update(NOW, tank, ["appointments"], [])
    await notifier.async_update(NOW + timedelta(minutes=20), tank, ["appointments"], [])
    late = NOW + timedelta(minutes=30)
    await notifier.async_update(
        late, replace(tank, last_consumption=_shortage(late)), [], []
    )
    assert _messages(hass) == []


async def test_confirmed_shortage_is_notified_once(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    _, tank = await _setup(hass, mock_entry)
    # As after a restart: a shortage already there at the start is old news.
    notifier = Notifier(mock_entry.runtime_data)
    old = replace(tank, last_consumption=_shortage(NOW - timedelta(hours=3)))
    await notifier.async_update(NOW, old, [], [])
    assert _messages(hass) == []
    new = replace(tank, last_consumption=_shortage(NOW + timedelta(minutes=5)))
    await notifier.async_update(NOW + timedelta(minutes=5), new, [], [])
    await notifier.async_update(NOW + timedelta(minutes=6), new, [], [])
    [text] = _messages(hass)
    assert text.startswith("Hot water ran short at ")
    assert "about 7 L missing, the water fell to 36 °C" in text
    # A draw without a shortage, or one in a maintenance window: nothing.
    _async_get_or_create_notifications(hass).clear()
    for event in (
        _shortage(NOW + timedelta(minutes=20), shortage=False),
        _shortage(NOW + timedelta(minutes=30), maintenance=True),
    ):
        await notifier.async_update(
            event.end, replace(tank, last_consumption=event), [], []
        )
    assert _messages(hass) == []


@pytest.mark.parametrize(
    "extra_options",
    [{CONF_NOTIFY_EVENTS: list(NOTICES), CONF_NOTIFY_TARGETS: ["notify.gone"]}],
)
async def test_a_missing_target_falls_back_to_a_persistent_notification(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    notifier, _tank = await _setup(hass, mock_entry)
    await notifier.async_send("shortage", "Hot water ran short at 21:05.")
    assert _messages(hass) == ["Hot water ran short at 21:05."]
    # With the target there, it gets the notice and nothing else does.
    _async_get_or_create_notifications(hass).clear()
    calls = async_mock_service(hass, "notify", "gone")
    await notifier.async_send("shortage", "Hot water ran short at 21:05.")
    assert [call.data["message"] for call in calls] == ["Hot water ran short at 21:05."]
    assert _messages(hass) == []
