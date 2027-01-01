"""The guardian in Home Assistant: order, entities, restart and notices."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.persistent_notification import (
    _async_get_or_create_notifications,
)
from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant.common import (
    MockConfigEntry,
    async_capture_events,
    async_mock_service,
)

from custom_components.tankwise_heater import coordination_data as data
from custom_components.tankwise_heater.const import (
    CONF_APPOINTMENTS,
    CONF_ENERGY_SENSOR,
    CONF_EXPORT_POWER_SENSOR,
    CONF_GUARDIAN_MINUTES,
    CONF_INJECTION_PRICE_SENSOR,
    CONF_NOTIFY_EVENTS,
    CONF_NOTIFY_TARGETS,
    DEFAULT_PARAMETERS,
    DOMAIN,
    EVENT_GUARDIAN,
)
from custom_components.tankwise_heater.model.optimizer import Plan

from .conftest import ENERGY, EXPORT_POWER, INJECTION, MANUAL, set_input_states
from .test_control import EVENING, _minute, _orders, _setup

ACTIVE = "binary_sensor.tankwise_guardian_active"
SWITCH = "switch.tankwise_guardian"


@pytest.fixture
def extra_options() -> dict[str, Any]:
    return {}


@pytest.fixture
def entry_options(extra_options: dict[str, Any]) -> dict[str, Any]:
    """The 17:00 appointment of 60 L, and the notices of the guardian."""
    return {
        **DEFAULT_PARAMETERS,
        CONF_ENERGY_SENSOR: ENERGY,
        CONF_INJECTION_PRICE_SENSOR: INJECTION,
        CONF_EXPORT_POWER_SENSOR: EXPORT_POWER,
        CONF_APPOINTMENTS: [EVENING],
        CONF_NOTIFY_EVENTS: ["guardian"],
        **extra_options,
    }


@pytest.fixture
def switch_calls() -> list:
    return []


async def test_guardian_heats_when_the_litres_do_not_cover_the_appointment(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    switch_calls: list,
    caplog: pytest.LogCaptureFixture,
    hass_storage: dict[str, Any],
) -> None:
    """40 °C at 16:20 and 60 L due at 17:00: the guardian asks for heating."""
    freezer.move_to("2026-11-18 16:10:00+01:00")
    events = async_capture_events(hass, EVENT_GUARDIAN)
    await _setup(hass, mock_entry, switch_calls)
    controller = mock_entry.runtime_data.controller
    assert hass.states.get(SWITCH).state == "on"
    assert hass.states.get(ACTIVE).state == "off"  # 50 minutes ahead: too early
    assert hass.states.get(ACTIVE).attributes["enabled"] is True
    assert not events

    await _minute(hass, mock_entry, freezer, 10)
    active = hass.states.get(ACTIVE)
    assert active.state == "on"
    assert active.attributes["appointment"] == "Afternoon"
    assert active.attributes["end_reason"] is None
    needed = active.attributes["needed_liters"]
    assert needed >= 60 + 10  # the appointment and the reserve
    assert active.attributes["available_liters"] < needed
    assert (MANUAL, "turn_on") in _orders(switch_calls)
    assert "Guardian: heating for Afternoon (17:00)" in caplog.text
    [started] = events
    assert started.data["event"] == "started"
    assert started.data["entry_id"] == mock_entry.entry_id
    # A persistent notification: no target is configured.
    [notice] = _async_get_or_create_notifications(hass).values()
    assert notice["title"] == "TankWise: Water heater"
    assert notice["message"].startswith("Guardian: heating now for Afternoon (17:00)")

    # Saved at once, and it goes on after a restart: no second intervention.
    stored = hass_storage[f"{DOMAIN}.{mock_entry.entry_id}"]["data"]["controller"]
    assert stored["guardian_enabled"] is True
    assert stored["guardian"]["active"]["name"] == "Afternoon"
    assert await hass.config_entries.async_reload(mock_entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(ACTIVE).state == "on"
    assert mock_entry.runtime_data.controller.guardian.active.started == (
        controller.guardian.active.started
    )
    assert len(events) == 1

    # Switched off: the intervention ends and the reason is kept.
    await mock_entry.runtime_data.controller.async_set_guardian(False)
    await hass.async_block_till_done()
    ended = hass.states.get(ACTIVE)
    assert ended.state == "off"
    assert ended.attributes["enabled"] is False
    assert ended.attributes["end_reason"] == "disabled"
    assert [event.data["event"] for event in events] == ["started", "ended"]
    assert "Guardian: heating for Afternoon finished (guardian switched off)" in (
        caplog.text
    )
    assert hass.states.get(SWITCH).state == "off"
    # ... and it stays off after a restart.
    assert await hass.config_entries.async_reload(mock_entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(SWITCH).state == "off"
    assert hass.states.get(ACTIVE).state == "off"
    assert hass.states.get(ACTIVE).attributes["end_reason"] == "disabled"


async def test_guardian_is_idle_with_a_covered_appointment(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    switch_calls: list,
) -> None:
    freezer.move_to("2026-11-18 16:20:00+01:00")
    await _setup(hass, mock_entry, switch_calls, temperature="66.0")
    await _minute(hass, mock_entry, freezer)
    tank = mock_entry.runtime_data.data.tank
    if tank.liters_available >= 60 + 10 + tank.margin_liters:
        assert hass.states.get(ACTIVE).state == "off"
        assert mock_entry.runtime_data.controller.guardian.last is None


async def test_guardian_switch(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    """On by default; the switch turns the guardian off and on."""
    set_input_states(hass)
    mock_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(mock_entry.entry_id)
    await hass.async_block_till_done()
    controller = mock_entry.runtime_data.controller
    assert hass.states.get(SWITCH).state == "on"
    for service, enabled in (("turn_off", False), ("turn_on", True)):
        await hass.services.async_call(
            "switch", service, {"entity_id": SWITCH}, blocking=True
        )
        await hass.async_block_till_done()
        assert controller.guardian_enabled is enabled
        assert hass.states.get(SWITCH).state == ("on" if enabled else "off")
        assert hass.states.get(ACTIVE).attributes["enabled"] is enabled


@pytest.mark.parametrize(
    ("change", "extra_options"),
    [("option", {CONF_GUARDIAN_MINUTES: 0}), ("shadow", {})],
)
async def test_guardian_does_not_act_when_off_or_in_shadow(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    switch_calls: list,
    change: str,
) -> None:
    from custom_components.tankwise_heater.model.planning import Mode

    freezer.move_to("2026-11-18 16:20:00+01:00")
    await _setup(
        hass,
        mock_entry,
        switch_calls,
        mode=Mode.SHADOW if change == "shadow" else Mode.AUTO,
    )
    await _minute(hass, mock_entry, freezer)
    assert hass.states.get(ACTIVE).state == "off"
    assert mock_entry.runtime_data.controller.guardian.last is None


@pytest.mark.parametrize(
    "extra_options",
    [{CONF_NOTIFY_TARGETS: ["notify.mobile_app_phone", "notify.kitchen_display"]}],
)
async def test_guardian_notice_goes_to_the_configured_targets(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    switch_calls: list,
) -> None:
    """A notify action and a notify entity; no persistent notification."""
    freezer.move_to("2026-11-18 16:10:00+01:00")
    action = async_mock_service(hass, "notify", "mobile_app_phone")
    entity = async_mock_service(hass, "notify", "send_message")
    hass.states.async_set("notify.kitchen_display", "unknown")
    await _setup(hass, mock_entry, switch_calls)
    await _minute(hass, mock_entry, freezer, 10)
    assert hass.states.get(ACTIVE).state == "on"
    [call] = action
    assert call.data["title"] == "TankWise: Water heater"
    assert call.data["message"].startswith(
        "Guardian: heating now for Afternoon (17:00)"
    )
    [sent] = entity
    assert sent.data["entity_id"] == "notify.kitchen_display"
    assert sent.data["message"] == call.data["message"]


def test_guardian_in_the_coordination_payloads() -> None:
    """Critical until the appointment, and a grid heating like the plan's."""
    due = datetime(2026, 11, 18, 16, 0, tzinfo=UTC)
    urgency = data.urgency(None, [], "low", guardian_until=due)
    assert (urgency["level"], urgency["reason"]) == ("critical", "appointments")
    assert datetime.fromisoformat(urgency["until"]) == due
    # A reason of the plan keeps its own end.
    assert data.urgency(None, ["demand"], "low", guardian_until=due)["reason"] == (
        "demand"
    )
    start = due - timedelta(minutes=40)
    [slot] = data.grid_heating_plan(Plan(slots=[]), (start, due, 1500.0))["slots"]
    assert slot["power_w"] == 1500
    assert datetime.fromisoformat(slot["start"]) == start
    assert datetime.fromisoformat(slot["end"]) == due
    assert data.grid_heating_plan(None, None) == {"slots": []}
