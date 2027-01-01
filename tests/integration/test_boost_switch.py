"""The boost switch, a boost that is not needed, and the actuator kept up to date.

What happened in a real home on 17/12: the boost button was pressed with the
tank at 60.9 °C and a target of 60 °C, the regulator switched to manual
some 110 ms after the order, and the actuator sensor went on showing the
state before the order until the next sample, a minute later.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.persistent_notification import (
    _async_get_or_create_notifications,
)
from homeassistant.core import Event, HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant.common import (
    MockConfigEntry,
    async_capture_events,
    async_fire_time_changed,
    async_mock_service,
)

from custom_components.tankwise_heater.const import (
    CONF_ENERGY_SENSOR,
    CONF_NOTIFY_TARGETS,
    CONF_REGULATOR_MODE_ENTITY,
    DEFAULT_PARAMETERS,
    DOMAIN,
    EVENT_BOOST_FINISHED,
    EVENT_BOOST_SKIPPED,
    EVENT_BOOST_STARTED,
    EVENT_POWER_REQUEST,
)
from custom_components.tankwise_heater.model.planning import Mode

from .conftest import ENERGY, MANUAL, POWER, PRICE, TEMPERATURE, set_input_states

ACTIVE = "binary_sensor.tankwise_boost_active"
SWITCH = "switch.tankwise_boost"
BUTTON = "button.tankwise_boost"
CANCEL = "button.tankwise_cancel_boost"
ACTUATOR = "sensor.tankwise_actuator"
REQUEST = "sensor.tankwise_power_request"
TARGET = "sensor.tankwise_target_temperature"
MODE_SELECT = "select.diverter_mode"
# How long the regulator took to obey on 17/12 (07:16:55.551 to 07:16:55.681).
REGULATOR_DELAY = timedelta(milliseconds=130)


@pytest.fixture
def extra_options() -> dict[str, Any]:
    return {}


@pytest.fixture
def entry_options(extra_options: dict[str, Any]) -> dict[str, Any]:
    return {**DEFAULT_PARAMETERS, CONF_ENERGY_SENSOR: ENERGY, **extra_options}


async def _setup(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    *,
    mode: Mode = Mode.SHADOW,
    temperature: str = "40.0",
) -> None:
    """Set TankWise up; the regulator does not obey until the test says so."""
    await hass.config.async_set_time_zone("Europe/Berlin")
    set_input_states(hass, temperature=temperature)
    hass.states.async_set(PRICE, "0.20", {"unit_of_measurement": "€/kWh"})
    hass.states.async_set(MODE_SELECT, "Auto")
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    await entry.runtime_data.async_set_mode(mode)
    await hass.async_block_till_done()


def _orders(hass: HomeAssistant) -> list[str]:
    """Orders TankWise sent to the regulator manual mode, oldest first."""
    return hass.data["orders"]


@pytest.fixture(autouse=True)
def record_orders(hass: HomeAssistant) -> None:
    """Record the orders for the regulator instead of switching a real entity.

    The manual mode of the test is a bare state, with no entity behind: the
    switch services find nothing to switch, so the order is taken from the
    call itself and the state is changed by the test, like a device that
    obeys a moment later.
    """
    orders: list[str] = []
    hass.data["orders"] = orders

    async def _listen(event: Event) -> None:
        data = event.data
        if data.get("domain") == "switch" and (
            data.get("service_data", {}).get("entity_id") == MANUAL
        ):
            orders.append(data["service"])

    hass.bus.async_listen("call_service", _listen)


async def _switch(hass: HomeAssistant, service: str) -> None:
    await hass.services.async_call(
        "switch", service, {"entity_id": SWITCH}, blocking=True
    )
    await hass.async_block_till_done()


async def _press(hass: HomeAssistant, entity_id: str) -> None:
    await hass.services.async_call(
        "button", "press", {"entity_id": entity_id}, blocking=True
    )
    await hass.async_block_till_done()


async def _regulator(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, manual: bool
) -> None:
    """The regulator obeys, a moment after the order."""
    freezer.tick(REGULATOR_DELAY)
    hass.states.async_set(MANUAL, "on" if manual else "off")
    hass.states.async_set(MODE_SELECT, "Manual" if manual else "Auto")
    await hass.async_block_till_done()


async def _minute(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    minutes: float = 1,
    *,
    temperature: str | None = None,
    power: str | None = None,
) -> None:
    freezer.tick(timedelta(minutes=minutes))
    state = hass.states.get(TEMPERATURE)
    hass.states.async_set(
        TEMPERATURE, temperature or state.state, state.attributes, force_update=True
    )
    if power is not None:
        hass.states.async_set(POWER, power, hass.states.get(POWER).attributes)
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()


def _notices(hass: HomeAssistant) -> list[str]:
    return [
        item["message"] for item in _async_get_or_create_notifications(hass).values()
    ]


# ----------------------------------------------------------------------
# 1. The actuator and the power request, always up to date
# ----------------------------------------------------------------------


async def test_actuator_follows_the_regulator_without_waiting_for_the_sample(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to("2026-12-17 07:16:55+01:00")
    await _setup(hass, mock_entry)
    coordinator = mock_entry.runtime_data
    assert hass.states.get(ACTUATOR).state == "automatic"
    assert hass.states.get(ACTUATOR).attributes["pending_mode"] is None
    assert float(hass.states.get(REQUEST).state) == 0

    await _switch(hass, "turn_on")
    assert _orders(hass) == ["turn_on"]
    # The order is out and the regulator has not obeyed yet: the actuator is
    # still in automatic, and says what it is waiting for.
    state = hass.states.get(ACTUATOR)
    assert state.state == "automatic"
    assert state.attributes["pending_mode"] == "manual"
    # What TankWise asks for is known at once: the element at full power.
    request = hass.states.get(REQUEST)
    assert float(request.state) == pytest.approx(
        coordinator.data.tank.heater_power_w, abs=1
    )
    assert float(request.state) > 0
    assert request.attributes["source"] == "boost"
    asked = coordinator.data.readings.timestamp

    await _regulator(hass, freezer, manual=True)
    state = hass.states.get(ACTUATOR)
    assert state.state == "manual"
    assert state.attributes["pending_mode"] is None
    # ... with no new sample of the coordinator.
    assert coordinator.data.readings.timestamp == asked

    # The real power follows too, and with it who heats.
    freezer.tick(timedelta(seconds=7))
    hass.states.async_set(POWER, "1548", hass.states.get(POWER).attributes)
    await hass.async_block_till_done()
    assert hass.states.get(ACTUATOR).attributes["power_w"] == 1548
    assert hass.states.get(ACTUATOR).attributes["heating"] is True
    target = hass.states.get(TARGET)
    assert target.attributes["heating"] is True
    assert target.attributes["origin"] == "boost"
    assert coordinator.data.readings.timestamp == asked

    await _switch(hass, "turn_off")
    assert _orders(hass) == ["turn_on", "turn_off"]
    state = hass.states.get(ACTUATOR)
    assert state.state == "manual"
    assert state.attributes["pending_mode"] == "automatic"
    request = hass.states.get(REQUEST)
    assert float(request.state) == 0
    assert request.attributes["source"] == "none"
    cancelled = coordinator.data.readings.timestamp

    await _regulator(hass, freezer, manual=False)
    state = hass.states.get(ACTUATOR)
    assert state.state == "automatic"
    assert state.attributes["pending_mode"] is None
    assert coordinator.data.readings.timestamp == cancelled
    assert asked < cancelled


async def test_pressing_again_before_the_next_sample_still_shows_the_real_state(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """17/12: seven presses in seven minutes, the actuator always one behind."""
    freezer.move_to("2026-12-17 07:15:56+01:00")
    await _setup(hass, mock_entry)
    manual = False
    for _press_number in range(7):
        manual = not manual
        await _switch(hass, "turn_on" if manual else "turn_off")
        await _regulator(hass, freezer, manual=manual)
        assert hass.states.get(ACTUATOR).state == ("manual" if manual else "automatic")
        assert hass.states.get(SWITCH).state == ("on" if manual else "off")
        assert (float(hass.states.get(REQUEST).state) > 0) is manual
        freezer.tick(timedelta(seconds=20))


async def test_an_order_the_regulator_never_confirms_stops_being_pending(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to("2026-12-17 07:16:55+01:00")
    await _setup(hass, mock_entry)
    await _switch(hass, "turn_on")
    assert hass.states.get(ACTUATOR).attributes["pending_mode"] == "manual"
    freezer.tick(timedelta(seconds=11))
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    state = hass.states.get(ACTUATOR)
    # Never a state that was not seen: still automatic, nothing pending.
    assert state.state == "automatic"
    assert state.attributes["pending_mode"] is None


@pytest.mark.parametrize("extra_options", [{CONF_REGULATOR_MODE_ENTITY: MODE_SELECT}])
async def test_the_mode_of_the_regulator_is_followed_too(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to("2026-12-17 07:16:55+01:00")
    await _setup(hass, mock_entry)
    assert hass.states.get(ACTUATOR).attributes["regulator_mode"] == "Auto"
    hass.states.async_set(MODE_SELECT, "Manual")
    await hass.async_block_till_done()
    assert hass.states.get(ACTUATOR).attributes["regulator_mode"] == "Manual"


async def test_power_request_event_still_carries_the_surplus_only(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """The event and SolarSplit are asked for surplus; a boost asks the grid."""
    freezer.move_to("2026-12-17 07:16:55+01:00")
    await _setup(hass, mock_entry)
    events = async_capture_events(hass, EVENT_POWER_REQUEST)
    await _switch(hass, "turn_on")
    assert not events
    request = hass.states.get(REQUEST)
    assert request.attributes["surplus_w"] == 0
    assert request.attributes["priority"] == "none"
    assert mock_entry.runtime_data.data.power_request == (0.0, "none")


# ----------------------------------------------------------------------
# 2. A boost that is not needed does not start
# ----------------------------------------------------------------------


async def test_boost_with_the_tank_above_its_target_does_not_start(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to("2026-12-17 07:16:55+01:00")
    await _setup(hass, mock_entry, temperature="60.9")
    started = async_capture_events(hass, EVENT_BOOST_STARTED)
    skipped = async_capture_events(hass, EVENT_BOOST_SKIPPED)

    await _press(hass, BUTTON)
    assert _orders(hass) == []
    assert not started
    assert hass.states.get(ACTIVE).state == "off"
    assert hass.states.get(SWITCH).state == "off"
    assert len(skipped) == 1
    assert skipped[0].data["temperature"] == 60.9
    assert skipped[0].data["target"] == 60.0
    assert skipped[0].data["entry_id"] == mock_entry.entry_id
    assert _notices(hass) == [
        "The water heater is already at 60.9 °C, above the boost target "
        "(60 °C). The boost was not started."
    ]
    assert float(hass.states.get(REQUEST).state) == 0
    assert hass.states.get(ACTUATOR).attributes["pending_mode"] is None


async def test_the_notice_is_in_spanish_and_reaches_the_notification_targets(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to("2026-12-17 07:16:55+01:00")
    hass.config.language = "es"
    mock_entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        mock_entry,
        options={**mock_entry.options, CONF_NOTIFY_TARGETS: ["notify.mobile_app"]},
    )
    sent = async_mock_service(hass, "notify", "mobile_app")
    await _setup_added(hass, mock_entry, temperature="60.9")
    await _press(hass, BUTTON)
    text = (
        "El termo ya está a 60,9 °C, por encima del objetivo del boost "
        "(60 °C). No se ha iniciado."
    )
    assert _notices(hass) == [text]
    assert [call.data["message"] for call in sent] == [text]


async def _setup_added(
    hass: HomeAssistant, entry: MockConfigEntry, *, temperature: str
) -> None:
    await hass.config.async_set_time_zone("Europe/Berlin")
    set_input_states(hass, temperature=temperature)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


@pytest.mark.parametrize(
    ("temperature", "starts"),
    [("59.4", True), ("59.5", False), ("59.7", False), ("60.0", False)],
)
async def test_the_boost_starts_only_below_the_margin(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    temperature: str,
    starts: bool,
) -> None:
    freezer.move_to("2026-12-17 07:16:55+01:00")
    await _setup(hass, mock_entry, temperature=temperature)
    await _switch(hass, "turn_on")
    assert (hass.states.get(SWITCH).state == "on") is starts
    assert _orders(hass) == (["turn_on"] if starts else [])
    if not starts and temperature != "60.0":
        assert "as good as at the boost target (60 °C)" in _notices(hass)[0]


async def test_the_mean_of_the_tank_counts_when_the_probe_reads_lower(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """The probe below the target and the mean, the one shown, above it."""
    freezer.move_to("2026-12-17 07:16:55+01:00")
    await _setup(hass, mock_entry, temperature="58.6")
    coordinator = mock_entry.runtime_data
    coordinator.data = replace(
        coordinator.data,
        tank=replace(coordinator.data.tank, equivalent_temperature=60.9),
    )
    skipped = async_capture_events(hass, EVENT_BOOST_SKIPPED)
    await _switch(hass, "turn_on")
    assert _orders(hass) == []
    assert hass.states.get(SWITCH).state == "off"
    assert skipped[0].data["temperature"] == 60.9


# ----------------------------------------------------------------------
# 3. One boost control with a clear state
# ----------------------------------------------------------------------


async def test_switch_on_starts_and_off_cancels(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to("2026-12-17 07:16:55+01:00")
    await _setup(hass, mock_entry)
    finished = async_capture_events(hass, EVENT_BOOST_FINISHED)
    assert hass.states.get(SWITCH).state == "off"
    assert hass.states.get(SWITCH).attributes["end_reason"] is None

    await _switch(hass, "turn_on")
    for entity_id in (SWITCH, ACTIVE):
        state = hass.states.get(entity_id)
        assert state.state == "on"
        attributes = state.attributes
        assert attributes["target_temperature"] == 60.0
        assert attributes["start"].startswith("2026-12-17T06:16:55")
        assert attributes["deadline"].startswith("2026-12-17T07:46:55")
        assert attributes["expected_end"] is not None
        assert 0 < attributes["minutes_left"] <= 90
        assert attributes["energy_kwh"] == 0
        assert attributes["cost"] == 0
        assert attributes["end"] is None
        assert attributes["end_reason"] is None
    # The same instant: one state change each, with the same time.
    assert hass.states.get(SWITCH).last_changed == hass.states.get(ACTIVE).last_changed

    # On again changes nothing: the boost goes on, it is not cancelled.
    await _switch(hass, "turn_on")
    assert hass.states.get(SWITCH).state == "on"
    assert _orders(hass) == ["turn_on"]

    await _regulator(hass, freezer, manual=True)
    await _minute(hass, mock_entry, freezer, power="1500", temperature="42.0")
    await _switch(hass, "turn_off")
    assert finished[0].data["reason"] == "cancelled"
    for entity_id in (SWITCH, ACTIVE):
        state = hass.states.get(entity_id)
        assert state.state == "off"
        attributes = state.attributes
        assert attributes["end_reason"] == "cancelled"
        assert attributes["end"].startswith("2026-12-17T06:17:55")
        assert attributes["end_temperature"] == 42.0
        assert attributes["target_temperature"] == 60.0
        assert attributes["energy_kwh"] == pytest.approx(0.025, abs=0.005)
        assert attributes["expected_end"] is None
        assert attributes["minutes_left"] is None
    assert _orders(hass) == ["turn_on", "turn_off"]

    # Off without a boost does nothing.
    await _switch(hass, "turn_off")
    assert len(finished) == 1


async def test_switch_goes_off_when_the_target_is_reached(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to("2026-12-17 07:16:55+01:00")
    await _setup(hass, mock_entry, temperature="55.0")
    await _switch(hass, "turn_on")
    await _regulator(hass, freezer, manual=True)
    await _minute(hass, mock_entry, freezer, power="1500", temperature="58.0")
    assert hass.states.get(SWITCH).state == "on"
    await _minute(hass, mock_entry, freezer, temperature="60.1")
    for entity_id in (SWITCH, ACTIVE):
        state = hass.states.get(entity_id)
        assert state.state == "off"
        assert state.attributes["end_reason"] == "reached_target"
        assert state.attributes["end_temperature"] == 60.1
    assert _orders(hass) == ["turn_on", "turn_off"]
    assert float(hass.states.get(REQUEST).state) == 0


async def test_switch_goes_off_at_the_deadline(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to("2026-12-17 07:16:55+01:00")
    await _setup(hass, mock_entry)
    await hass.services.async_call(DOMAIN, "boost", {"duration": 2}, blocking=True)
    assert hass.states.get(SWITCH).state == "on"
    await _regulator(hass, freezer, manual=True)
    await _minute(hass, mock_entry, freezer, power="1500", temperature="41.0")
    await _minute(hass, mock_entry, freezer, temperature="42.0")
    state = hass.states.get(SWITCH)
    assert state.state == "off"
    assert state.attributes["end_reason"] == "deadline"


async def test_switch_on_with_the_tank_hot_goes_back_to_off(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to("2026-12-17 07:16:55+01:00")
    await _setup(hass, mock_entry, temperature="60.9")
    await _switch(hass, "turn_on")
    for entity_id in (SWITCH, ACTIVE):
        state = hass.states.get(entity_id)
        assert state.state == "off"
        attributes = state.attributes
        assert attributes["end_reason"] == "skipped_already_hot"
        assert attributes["end_temperature"] == 60.9
        assert attributes["target_temperature"] == 60.0
        assert attributes["end"].startswith("2026-12-17T06:16:55")
    assert _orders(hass) == []


async def test_the_last_boost_is_kept_until_the_next_and_over_a_restart(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to("2026-12-17 07:16:55+01:00")
    await _setup(hass, mock_entry)
    await _switch(hass, "turn_on")
    await _regulator(hass, freezer, manual=True)
    await _switch(hass, "turn_off")
    await _regulator(hass, freezer, manual=False)
    await _minute(hass, mock_entry, freezer, 5)
    assert hass.states.get(SWITCH).attributes["end_reason"] == "cancelled"

    assert await hass.config_entries.async_reload(mock_entry.entry_id)
    await hass.async_block_till_done()
    state = hass.states.get(SWITCH)
    assert state.state == "off"
    assert state.attributes["end_reason"] == "cancelled"

    # The next boost starts clean.
    await _switch(hass, "turn_on")
    attributes = hass.states.get(SWITCH).attributes
    assert attributes["end_reason"] is None
    assert attributes["end"] is None
    assert attributes["end_temperature"] is None


async def test_the_buttons_still_work_and_move_the_switch(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to("2026-12-17 07:16:55+01:00")
    await _setup(hass, mock_entry)
    await _press(hass, BUTTON)
    assert hass.states.get(SWITCH).state == "on"
    await _regulator(hass, freezer, manual=True)
    await _press(hass, CANCEL)
    assert hass.states.get(SWITCH).state == "off"
    assert hass.states.get(SWITCH).attributes["end_reason"] == "cancelled"


async def test_switch_cannot_start_a_boost_while_tankwise_is_off(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to("2026-12-17 07:16:55+01:00")
    await _setup(hass, mock_entry, mode=Mode.OFF)
    with pytest.raises(ServiceValidationError):
        await _switch(hass, "turn_on")
    assert hass.states.get(SWITCH).state == "off"
