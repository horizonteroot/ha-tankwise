"""Home away: no grid, anti-legionella policy, return cycle and solar heating."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.persistent_notification import (
    _async_get_or_create_notifications,
)
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.tankwise_heater.const import (
    CONF_ANTI_LEGIONELLA_AWAY,
    CONF_ANTI_LEGIONELLA_RETURN,
    CONF_APPOINTMENTS,
    CONF_ENERGY_SENSOR,
    CONF_EXPORT_POWER_SENSOR,
    CONF_INJECTION_PRICE_SENSOR,
    CONF_NOTIFY_EVENTS,
    CONF_OCCUPANCY_ENTITY,
    CONF_REGULATOR_OUTPUT_SWITCH,
    CONF_SOLAR_FORECAST_ENTRIES,
    CONF_SOLAR_HEATING_AWAY,
    DEFAULT_PARAMETERS,
    NOTICE_RETURN_FLUSH,
    NOTICES,
)
from custom_components.tankwise_heater.coordination import STATE_COOPERATIVE
from custom_components.tankwise_heater.messages import MESSAGES
from custom_components.tankwise_heater.model.planning import Mode

from .conftest import (
    ENERGY,
    EXPORT_POWER,
    INJECTION,
    MANUAL,
    OCCUPANCY,
    OUTPUT,
    PRICE,
    TEMPERATURE,
    set_input_states,
)
from .test_solar import DAY, _hourly, forecast_entries  # noqa: F401

STATUS = "sensor.tankwise_anti_legionella_status"
LAST = "sensor.tankwise_last_anti_legionella"
DINNER = {
    "id": "c9d0e1f2",
    "name": "Dinner",
    "time": "19:00",
    "days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
    "liters": 50.0,
    "enabled": True,
}


@pytest.fixture
def extra_options() -> dict[str, Any]:
    return {}


@pytest.fixture
def sun() -> bool:
    """Whether a solar forecast is configured (a sunny day from 10 to 16 h)."""
    return False


@pytest.fixture
def entry_options(
    extra_options: dict[str, Any],
    sun: bool,
    forecast_entries: list[str],  # noqa: F811
) -> dict[str, Any]:
    options = {
        **DEFAULT_PARAMETERS,
        CONF_ENERGY_SENSOR: ENERGY,
        CONF_INJECTION_PRICE_SENSOR: INJECTION,
        CONF_EXPORT_POWER_SENSOR: EXPORT_POWER,
        CONF_OCCUPANCY_ENTITY: OCCUPANCY,
        CONF_REGULATOR_OUTPUT_SWITCH: OUTPUT,
        **extra_options,
    }
    if sun:
        options[CONF_SOLAR_FORECAST_ENTRIES] = forecast_entries
    return {key: value for key, value in options.items() if value is not None}


async def _setup(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    *,
    time: str = "09:05",
    occupancy: str = "on",
    mode: Mode = Mode.AUTO,
    buy: dict[str, Any] | None = None,
) -> list[tuple[str, str]]:
    """Start TankWise; return the orders sent to the switches."""
    freezer.move_to(f"{DAY} {time}:00+01:00")
    await hass.config.async_set_time_zone("Europe/Berlin")
    set_input_states(hass, temperature="45.0")
    hass.states.async_set(PRICE, "0.20", buy or _hourly(0.20))
    hass.states.async_set(INJECTION, "0.05", _hourly(0.02))
    hass.states.async_set(EXPORT_POWER, "0", {"unit_of_measurement": "W"})
    hass.states.async_set(OUTPUT, "on")
    hass.states.async_set(OCCUPANCY, occupancy)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    calls: list[tuple[str, str]] = []

    async def _record(call: ServiceCall) -> None:
        calls.append((call.data["entity_id"], call.service))

    for name in ("turn_on", "turn_off"):
        hass.services.async_register("switch", name, _record)
    await entry.runtime_data.async_set_mode(mode)
    await hass.async_block_till_done()
    return calls


async def _refresh(
    hass: HomeAssistant, entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """One more minute, and a new plan."""
    freezer.tick(timedelta(minutes=1))
    await entry.runtime_data.async_replan("test")
    await hass.async_block_till_done()


async def _occupancy(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    state: str,
) -> None:
    hass.states.async_set(OCCUPANCY, state)
    await _refresh(hass, entry, freezer)


def _last_cycle(entry: MockConfigEntry, days: float) -> None:
    """The last anti-legionella cycle was done this many days ago."""
    tracker = entry.runtime_data.planner.legionella
    tracker.last_cycle = dt_util.utcnow() - timedelta(days=days)


def _notices(hass: HomeAssistant) -> list[str]:
    return [
        item["message"] for item in _async_get_or_create_notifications(hass).values()
    ]


# ----------------------------------------------------------------------
# 1. Away: no grid
# ----------------------------------------------------------------------


@pytest.mark.parametrize("holiday", [False, True])
async def test_an_overdue_cycle_buys_nothing_with_the_home_empty(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    holiday: bool,
) -> None:
    """No sun expected and the weekly deadline long past: not one grid slot."""
    await _setup(hass, mock_entry, freezer)
    planner = mock_entry.runtime_data.planner
    _last_cycle(mock_entry, 10)
    await _refresh(hass, mock_entry, freezer)
    # With the home occupied the cycle is bought from the grid at once.
    assert planner.plan.legionella is not None
    assert planner.plan.grid_kwh > 1.0
    assert hass.states.get(STATUS).state == "weekly"

    if holiday:
        await mock_entry.runtime_data.async_set_mode(Mode.HOLIDAY)
        await hass.async_block_till_done()
    else:
        await _occupancy(hass, mock_entry, freezer, "off")
    assert planner.is_away
    assert planner.plan.legionella is None
    assert planner.plan.grid_kwh == 0
    assert all(slot.grid_kwh == 0 for slot in planner.plan.slots)
    assert hass.states.get(STATUS).state == "away_off"
    assert hass.states.get(LAST).attributes["planned_at"] is None
    assert hass.states.get(MANUAL).state == "off"


# ----------------------------------------------------------------------
# 2. Anti-legionella while away
# ----------------------------------------------------------------------


@pytest.mark.parametrize("days", [6, 10])  # due tomorrow / overdue
@pytest.mark.parametrize("sun", [False, True])
@pytest.mark.parametrize(
    "extra_options",
    [{CONF_ANTI_LEGIONELLA_AWAY: policy} for policy in ("off", "solar_only", "normal")],
)
async def test_policy_while_away(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    extra_options: dict[str, Any],
    sun: bool,
    days: int,
) -> None:
    policy = extra_options[CONF_ANTI_LEGIONELLA_AWAY]
    await _setup(hass, mock_entry, freezer)
    planner = mock_entry.runtime_data.planner
    _last_cycle(mock_entry, days)
    await _occupancy(hass, mock_entry, freezer, "off")
    assert hass.states.get(STATUS).state == f"away_{policy}"
    plan = planner.plan
    # Whatever the policy, the sun and the deadline: nothing from the grid.
    assert plan.grid_kwh == 0
    planned = plan.legionella
    if policy == "off":
        assert planned is None
    elif policy == "solar_only":
        # Only with a sunny hour, in that hour (the next one when the
        # deadline is already past); never moved to the grid.
        assert (planned is not None) is sun
    else:
        # As with the home occupied: planned at the cheapest hour before the
        # deadline, or as soon as possible once it is past. Only the sun can
        # do it: without sun the plan cannot reach the target.
        assert planned is not None
        assert sun or planned[2] < 50
    if planned is not None and sun:
        assert 10 <= dt_util.as_local(planned[0]).hour <= 17
        assert sum(slot.solar_kwh for slot in plan.slots) > 1.0


@pytest.mark.parametrize("extra_options", [{CONF_ANTI_LEGIONELLA_AWAY: "solar_only"}])
async def test_the_policy_is_logged_once_when_the_home_is_left(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    await _setup(hass, mock_entry, freezer)
    _last_cycle(mock_entry, 10)
    caplog.clear()
    await _occupancy(hass, mock_entry, freezer, "off")
    for _ in range(5):
        await _refresh(hass, mock_entry, freezer)
    text = MESSAGES["en"]["away_legionella_solar_only"]
    assert caplog.text.count(text) == 1
    assert "cannot be planned" not in caplog.text
    # The cycle the sun does while away still counts.
    tracker = mock_entry.runtime_data.planner.legionella
    hass.states.async_set(TEMPERATURE, "62.0", {"unit_of_measurement": "°C"})
    for _ in range(7):
        freezer.tick(timedelta(minutes=10))
        await _refresh(hass, mock_entry, freezer)
    assert tracker.last_cycle is not None
    assert dt_util.utcnow() - tracker.last_cycle < timedelta(minutes=20)


# ----------------------------------------------------------------------
# 3. Return cycle
# ----------------------------------------------------------------------

RETURN_OPTIONS = {
    CONF_APPOINTMENTS: [DINNER],
    CONF_NOTIFY_EVENTS: [NOTICE_RETURN_FLUSH],
}


@pytest.mark.parametrize("extra_options", [RETURN_OPTIONS])
async def test_back_after_three_days_needs_no_cycle(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _setup(hass, mock_entry, freezer)
    planner = mock_entry.runtime_data.planner
    await _occupancy(hass, mock_entry, freezer, "off")
    _last_cycle(mock_entry, 3)
    await _occupancy(hass, mock_entry, freezer, "on")
    assert not planner.away.return_pending
    assert planner.plan.legionella is None
    assert hass.states.get(STATUS).state == "weekly"


@pytest.mark.parametrize("extra_options", [RETURN_OPTIONS])
async def test_back_after_ten_days_the_cycle_goes_before_the_first_appointment(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Back at 09:07, dinner at 19:00, cheap from 13:00 to 15:00."""
    await _setup(hass, mock_entry, freezer, buy=_hourly(0.20, h13=0.05, h14=0.05))
    planner = mock_entry.runtime_data.planner
    await _occupancy(hass, mock_entry, freezer, "off")
    _last_cycle(mock_entry, 10)
    assert planner.plan.grid_kwh == 0

    await _occupancy(hass, mock_entry, freezer, "on")
    assert planner.away.return_pending
    state = hass.states.get(STATUS)
    assert state.state == "return_pending"
    assert state.attributes["return_cycle_pending"] is True
    assert MESSAGES["en"]["return_cycle_planned"].format(days=10) in caplog.text
    planned = planner.plan.legionella
    assert planned is not None
    # The hour and a half of heating fits in the cheap hours: hot by 14:30,
    # the cycle over well before dinner.
    assert dt_util.as_local(planned[0]).strftime("%H:%M") == "14:30"
    before = [slot for slot in planner.plan.slots if slot.start < planned[0]]
    cheap = [slot for slot in before if dt_util.as_local(slot.start).hour >= 13]
    assert sum(slot.grid_kwh for slot in cheap) >= 0.9 * sum(
        slot.grid_kwh for slot in before
    )
    assert planned[2] >= planned[1] - 0.5  # the plan reaches the target
    assert planner.plan.grid_kwh > 1.0
    assert _notices(hass) == []

    # The probe does the hour at 60 °C or more: one notice, and no more.
    hass.states.async_set(TEMPERATURE, "62.0", {"unit_of_measurement": "°C"})
    for _ in range(6):
        freezer.tick(timedelta(minutes=12))
        await _refresh(hass, mock_entry, freezer)
    assert not planner.away.return_pending
    assert hass.states.get(STATUS).state == "weekly"
    notice = MESSAGES["en"]["notify_return_flush"]
    assert _notices(hass) == [notice]
    assert caplog.text.count(MESSAGES["en"]["return_cycle_done"]) == 1
    for _ in range(3):
        await _refresh(hass, mock_entry, freezer)
    assert _notices(hass) == [notice]
    assert caplog.text.count(MESSAGES["en"]["return_cycle_done"]) == 1


@pytest.mark.parametrize("extra_options", [RETURN_OPTIONS])
async def test_back_half_an_hour_before_an_appointment(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """No time before dinner: as soon as possible, and dinner stays planned."""
    await _setup(hass, mock_entry, freezer, time="18:27", occupancy="off")
    planner = mock_entry.runtime_data.planner
    await _refresh(hass, mock_entry, freezer)
    _last_cycle(mock_entry, 10)
    await _occupancy(hass, mock_entry, freezer, "on")
    assert planner.away.return_pending
    plan = planner.plan
    assert plan.legionella is not None
    # From 45 to 61.5 °C: under an hour and a half of the element.
    assert plan.legionella[0] - dt_util.utcnow() <= timedelta(hours=1, minutes=45)
    dinner = [block for block in plan.blocks if block.id.startswith(DINNER["id"])]
    assert dinner and dt_util.as_local(dinner[0].start).strftime("%H:%M") == "19:00"
    # The heating starts now, before dinner.
    assert plan.slots[0].grid_kwh > 0


@pytest.mark.parametrize(
    "extra_options", [{**RETURN_OPTIONS, CONF_ANTI_LEGIONELLA_RETURN: False}]
)
async def test_the_return_cycle_can_be_switched_off(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _setup(hass, mock_entry, freezer)
    planner = mock_entry.runtime_data.planner
    await _occupancy(hass, mock_entry, freezer, "off")
    _last_cycle(mock_entry, 30)
    await _occupancy(hass, mock_entry, freezer, "on")
    assert not planner.away.return_pending
    # The weekly cycle takes over, as with the home occupied.
    assert hass.states.get(STATUS).state == "weekly"
    assert planner.plan.legionella is not None


@pytest.mark.parametrize("extra_options", [RETURN_OPTIONS])
async def test_an_unavailable_occupancy_is_not_a_return(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _setup(hass, mock_entry, freezer)
    planner = mock_entry.runtime_data.planner
    await _occupancy(hass, mock_entry, freezer, "off")
    _last_cycle(mock_entry, 10)
    await _occupancy(hass, mock_entry, freezer, "unavailable")
    assert not planner.away.return_pending
    await _occupancy(hass, mock_entry, freezer, "off")
    assert not planner.away.return_pending
    await _occupancy(hass, mock_entry, freezer, "on")
    assert planner.away.return_pending


@pytest.mark.parametrize("extra_options", [RETURN_OPTIONS])
async def test_leaving_the_holiday_mode_is_a_return_and_survives_a_restart(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _setup(hass, mock_entry, freezer, mode=Mode.HOLIDAY)
    coordinator = mock_entry.runtime_data
    await _refresh(hass, mock_entry, freezer)
    assert coordinator.planner.is_away
    _last_cycle(mock_entry, 10)
    # Restart while away: the absence is remembered.
    await hass.config_entries.async_reload(mock_entry.entry_id)
    await hass.async_block_till_done()
    coordinator = mock_entry.runtime_data
    assert coordinator.planner.away.away is True
    await coordinator.async_set_mode(Mode.AUTO)
    await hass.async_block_till_done()
    assert coordinator.planner.away.return_pending
    assert hass.states.get(STATUS).state == "return_pending"
    # ... and so is the pending cycle.
    await hass.config_entries.async_reload(mock_entry.entry_id)
    await hass.async_block_till_done()
    assert mock_entry.runtime_data.planner.away.return_pending


def test_the_notice_can_be_chosen_and_has_both_languages() -> None:
    assert NOTICE_RETURN_FLUSH in NOTICES
    assert DEFAULT_PARAMETERS[CONF_ANTI_LEGIONELLA_AWAY] == "off"
    assert DEFAULT_PARAMETERS[CONF_ANTI_LEGIONELLA_RETURN] is True
    assert DEFAULT_PARAMETERS[CONF_SOLAR_HEATING_AWAY] is True
    assert "grifo" in MESSAGES["es"]["notify_return_flush"]
    assert "tap" in MESSAGES["en"]["notify_return_flush"]


# ----------------------------------------------------------------------
# 4. The sun with the home empty
# ----------------------------------------------------------------------


@pytest.mark.parametrize("sun", [True])
async def test_the_sun_heats_an_empty_home_by_default(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    calls = await _setup(hass, mock_entry, freezer)
    coordinator = mock_entry.runtime_data
    await _occupancy(hass, mock_entry, freezer, "off")
    assert not coordinator.solar_blocked
    assert sum(slot.solar_kwh for slot in coordinator.planner.plan.slots) > 1.0
    assert calls == []


@pytest.mark.parametrize("sun", [True])
@pytest.mark.parametrize("extra_options", [{CONF_SOLAR_HEATING_AWAY: False}])
async def test_without_solar_heating_the_output_is_off_for_the_absence(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    calls = await _setup(hass, mock_entry, freezer)
    coordinator = mock_entry.runtime_data
    assert sum(slot.solar_kwh for slot in coordinator.planner.plan.slots) > 1.0
    assert calls == []

    await _occupancy(hass, mock_entry, freezer, "off")
    assert coordinator.solar_blocked
    assert calls == [(OUTPUT, "turn_off")]
    assert MESSAGES["en"]["away"] in caplog.text
    hass.states.async_set(OUTPUT, "off")
    for _ in range(3):
        await _refresh(hass, mock_entry, freezer)
    assert calls == [(OUTPUT, "turn_off")]
    # The plan does not count on a sun that will not reach the element.
    assert sum(slot.solar_kwh for slot in coordinator.planner.plan.slots) == 0
    assert float(hass.states.get("sensor.tankwise_power_request").state) == 0
    assert hass.states.get(STATUS).attributes["solar_heating_blocked"] is True

    await _occupancy(hass, mock_entry, freezer, "on")
    assert not coordinator.solar_blocked
    assert calls == [(OUTPUT, "turn_off"), (OUTPUT, "turn_on")]
    hass.states.async_set(OUTPUT, "on")
    await _refresh(hass, mock_entry, freezer)
    assert calls == [(OUTPUT, "turn_off"), (OUTPUT, "turn_on")]
    assert sum(slot.solar_kwh for slot in coordinator.planner.plan.slots) > 1.0


@pytest.mark.parametrize("sun", [True])
@pytest.mark.parametrize(
    "extra_options",
    [{CONF_SOLAR_HEATING_AWAY: False, CONF_REGULATOR_OUTPUT_SWITCH: None}],
)
async def test_without_an_output_switch_the_option_does_nothing(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    calls = await _setup(hass, mock_entry, freezer)
    coordinator = mock_entry.runtime_data
    await _occupancy(hass, mock_entry, freezer, "off")
    assert not coordinator.solar_blocked
    assert calls == []
    assert sum(slot.solar_kwh for slot in coordinator.planner.plan.slots) > 1.0


@pytest.mark.parametrize("sun", [True])
@pytest.mark.parametrize("extra_options", [{CONF_SOLAR_HEATING_AWAY: False}])
async def test_in_a_cooperative_session_the_output_is_left_alone(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A SolarSplit that does not know the ``solar_opt_out`` message."""
    calls = await _setup(hass, mock_entry, freezer)
    coordinator = mock_entry.runtime_data
    monkeypatch.setattr(coordinator.coordination, "state", STATE_COOPERATIVE)
    await _occupancy(hass, mock_entry, freezer, "off")
    assert coordinator.planner.is_away
    assert not coordinator.solar_blocked
    assert calls == []
    assert sum(slot.solar_kwh for slot in coordinator.planner.plan.slots) > 1.0
