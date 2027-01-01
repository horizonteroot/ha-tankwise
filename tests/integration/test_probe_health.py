"""The tank probe without data or restarting: notices, sensor and draws."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.persistent_notification import (
    _async_get_or_create_notifications,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.tankwise_heater.const import (
    CONF_ENERGY_SENSOR,
    CONF_EXPORT_POWER_SENSOR,
    CONF_HOT_WATER_VOLUME_SENSOR,
    CONF_INJECTION_PRICE_SENSOR,
    CONF_MAINTENANCE_ENTITY,
    CONF_NOTIFY_EVENTS,
    CONF_NOTIFY_PROBE_MINUTES,
    CONF_NOTIFY_PROBE_RESTARTS,
    CONF_OUTLET_TEMPERATURE_SENSOR,
    DEFAULT_PARAMETERS,
    NOTICE_PROBE_PROBLEM,
)
from custom_components.tankwise_heater.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.tankwise_heater.model.outlet_calibration import (
    MIN_SAMPLES as MIN_CALIBRATION_SAMPLES,
    CalibrationSample,
)

from .conftest import ENERGY, EXPORT_POWER, INJECTION, TEMPERATURE
from .test_control import _minute, _setup

SCRIPT = "script.update_esphome_devices"
UPTIME = "sensor.tank_probe_uptime"
METER = "sensor.hot_water_meter_total"
METER_UPTIME = "sensor.hot_water_meter_uptime"
OUTLET = "sensor.hot_water_outlet"
PROBLEM = "binary_sensor.tankwise_probe_problem"
MAINTENANCE = "binary_sensor.tankwise_maintenance"
DEGRADED = "binary_sensor.tankwise_degraded_mode"
SECONDS = {"unit_of_measurement": "s"}
LITERS = {"unit_of_measurement": "L"}
CELSIUS = {"unit_of_measurement": "°C", "device_class": "temperature"}


@pytest.fixture
def extra_options() -> dict[str, Any]:
    return {}


@pytest.fixture
def entry_options(extra_options: dict[str, Any]) -> dict[str, Any]:
    return {
        **DEFAULT_PARAMETERS,
        CONF_ENERGY_SENSOR: ENERGY,
        CONF_INJECTION_PRICE_SENSOR: INJECTION,
        CONF_EXPORT_POWER_SENSOR: EXPORT_POWER,
        CONF_MAINTENANCE_ENTITY: SCRIPT,
        CONF_HOT_WATER_VOLUME_SENSOR: METER,
        CONF_OUTLET_TEMPERATURE_SENSOR: OUTLET,
        CONF_NOTIFY_EVENTS: [NOTICE_PROBE_PROBLEM],
        **extra_options,
    }


def _device(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    name: str,
    entities: list[str],
    **uptime: Any,
) -> None:
    """An ESPHome device with these entities (``uptime``: as it registers it)."""
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={("esphome", name)},
        name=name,
    )
    registry = er.async_get(hass)
    for entity_id in entities:
        registry.async_get_or_create(
            "sensor",
            "esphome",
            entity_id,
            suggested_object_id=entity_id.split(".")[1],
            device_id=device.id,
            config_entry=entry,
            **(uptime if "uptime" in entity_id else {}),
        )


async def _start(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    *,
    moment: str = "2026-12-19 11:40:00+01:00",
    outlet_on_the_probe_board: bool = False,
    running: bool = True,
) -> None:
    """The sheath probe on its own device; the meter and the outlet on others."""
    freezer.move_to(moment)
    entry.add_to_hass(hass)
    probe = [TEMPERATURE, UPTIME, *([OUTLET] if outlet_on_the_probe_board else [])]
    _device(hass, entry, "tank_probe", probe)
    _device(hass, entry, "hot_water_meter", [METER, METER_UPTIME])
    if not outlet_on_the_probe_board:
        _device(hass, entry, "hot_water_outlet", [OUTLET])
    hass.states.async_set(SCRIPT, "off")
    hass.states.async_set(UPTIME, "31000", SECONDS)
    hass.states.async_set(METER_UPTIME, "52000", SECONDS)
    hass.states.async_set(METER, "1000", LITERS)
    hass.states.async_set(OUTLET, "22.0", CELSIUS)
    await _setup(hass, entry, [])
    # An outlet probe already calibrated (gain 1): its readings are the water's.
    entry.runtime_data.model.outlet_calibration.samples = [
        CalibrationSample(dt_util.utcnow(), 60.0, 60.0, 20.0, 1.0)
    ] * MIN_CALIBRATION_SAMPLES
    if running:
        # Past the first minutes after a start, when nothing is an outage.
        for _ in range(6):
            await _minute(hass, entry, freezer)


def _messages(hass: HomeAssistant) -> list[str]:
    return [
        item["message"] for item in _async_get_or_create_notifications(hass).values()
    ]


def _restart(hass: HomeAssistant, uptime: str = UPTIME) -> None:
    """The device comes back from a restart: its uptime starts again."""
    hass.states.async_set(uptime, "8", SECONDS)


async def _settle(hass: HomeAssistant, uptime: str = UPTIME) -> None:
    hass.states.async_set(uptime, "9000", SECONDS)
    await hass.async_block_till_done()


def test_defaults() -> None:
    assert DEFAULT_PARAMETERS[CONF_NOTIFY_PROBE_MINUTES] == 5
    assert DEFAULT_PARAMETERS[CONF_NOTIFY_PROBE_RESTARTS] == 3


# ---------------------------------------------------------------------------
# Notices and the sensor
# ---------------------------------------------------------------------------


async def test_outage_like_19_december(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """No data 11:56-12:19: told at 12:01, in the window; its end at 12:19."""
    await _start(hass, mock_entry, freezer, moment="2026-12-19 11:40:00+01:00")
    for _ in range(9):  # 11:55
        await _minute(hass, mock_entry, freezer)
    assert hass.states.get(PROBLEM).state == "off"
    await _minute(hass, mock_entry, freezer, temperature="unavailable")  # 11:56
    for _ in range(4):  # 12:00
        await _minute(hass, mock_entry, freezer)
    assert _messages(hass) == []
    assert hass.states.get(PROBLEM).state == "off"
    await _minute(hass, mock_entry, freezer)  # 12:01
    assert _messages(hass) == [
        "The tank probe has given no data since 11:55. The tank model is "
        "frozen and TankWise does not heat from the grid until it is back."
    ]
    # ... although its own device keeps a maintenance window open.
    assert hass.states.get(MAINTENANCE).state == "on"
    state = hass.states.get(PROBLEM)
    assert state.state == "on"  # available with the probe down
    assert state.attributes["reason"] == "no_data"
    assert state.attributes["last_outage_minutes"] == 5
    for _ in range(12):  # 12:13: a real outage, the degraded mode
        await _minute(hass, mock_entry, freezer)
    assert hass.states.get(MAINTENANCE).state == "off"
    assert hass.states.get(DEGRADED).attributes["reason"] == "probe"
    assert len(_messages(hass)) == 1  # never told twice
    for _ in range(5):  # 12:18
        await _minute(hass, mock_entry, freezer)
    await _minute(hass, mock_entry, freezer, temperature="40.0")  # 12:19
    assert _messages(hass)[1:] == ["The tank probe is back after 23 min without data."]
    for _ in range(15):
        await _minute(hass, mock_entry, freezer)
    assert len(_messages(hass)) == 2
    state = hass.states.get(PROBLEM)
    assert state.state == "off" and state.attributes["reason"] is None
    assert state.attributes["last_outage_minutes"] == 23
    assert state.attributes["minutes_without_data_24h"] == 23
    # Without data, then the margin after the probe came back.
    assert state.attributes["minutes_not_learned_24h"] >= 23
    assert state.attributes["restarts_24h"] == 0


@pytest.mark.parametrize("extra_options", [{CONF_NOTIFY_EVENTS: []}])
async def test_nothing_is_sent_unless_chosen_but_the_sensor_works(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _start(hass, mock_entry, freezer)
    await _minute(hass, mock_entry, freezer, temperature="unknown")
    for _ in range(8):
        await _minute(hass, mock_entry, freezer)
    assert hass.states.get(PROBLEM).state == "on"
    await _minute(hass, mock_entry, freezer, temperature="40.0")
    assert _messages(hass) == []
    assert hass.states.get(PROBLEM).state == "off"


async def test_quick_restart_is_counted_and_not_told(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """Unavailable for an instant, the uptime goes back: one restart."""
    await _start(hass, mock_entry, freezer, moment="2026-12-16 17:30:00+01:00")
    attributes = hass.states.get(TEMPERATURE).attributes
    hass.states.async_set(TEMPERATURE, "unavailable", attributes)
    hass.states.async_set(UPTIME, "unavailable", SECONDS)
    hass.states.async_set(TEMPERATURE, "40.0", attributes)
    _restart(hass)
    await _minute(hass, mock_entry, freezer)
    assert hass.states.get(MAINTENANCE).state == "on"
    state = hass.states.get(PROBLEM)
    assert state.state == "off"
    assert state.attributes["restarts_24h"] == 1
    assert state.attributes["restarts_7d"] == 1
    assert state.attributes["last_restart"] is not None
    for _ in range(12):
        await _minute(hass, mock_entry, freezer)
    assert _messages(hass) == []
    assert hass.states.get(PROBLEM).attributes["minutes_not_learned_24h"] >= 9


async def test_repeated_restarts_are_told_once(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _start(hass, mock_entry, freezer)
    for count in (1, 2):
        _restart(hass)
        await _minute(hass, mock_entry, freezer, 15)
        await _settle(hass)
        assert _messages(hass) == []
        assert hass.states.get(PROBLEM).attributes["restarts_24h"] == count
    _restart(hass)
    await _minute(hass, mock_entry, freezer)
    assert _messages(hass) == [
        "The device of the tank probe has restarted 3 times in the last 24 "
        "hours. Check its power supply and its cable."
    ]
    state = hass.states.get(PROBLEM)
    assert state.state == "on" and state.attributes["reason"] == "restarts"
    _async_get_or_create_notifications(hass).clear()
    await _settle(hass)
    _restart(hass)  # a fourth one: at most a notice every 24 hours
    for _ in range(30):
        await _minute(hass, mock_entry, freezer)
    assert _messages(hass) == []
    assert hass.states.get(PROBLEM).attributes["restarts_24h"] == 4


@pytest.mark.parametrize("extra_options", [{CONF_NOTIFY_PROBE_RESTARTS: 0}])
async def test_restart_limit_zero_never_tells(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _start(hass, mock_entry, freezer)
    for _ in range(4):
        _restart(hass)
        await _minute(hass, mock_entry, freezer, 15)
        await _settle(hass)
    assert _messages(hass) == []
    state = hass.states.get(PROBLEM)
    assert state.state == "off" and state.attributes["restarts_24h"] == 4


async def test_restart_of_another_device_is_not_the_probes(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _start(hass, mock_entry, freezer)
    for _ in range(3):
        _restart(hass, METER_UPTIME)
        await _minute(hass, mock_entry, freezer, 15)
        await _settle(hass, METER_UPTIME)
    assert _messages(hass) == []
    assert hass.states.get(PROBLEM).attributes["restarts_24h"] == 0
    assert hass.states.get(PROBLEM).attributes["minutes_not_learned_24h"] == 0


async def test_firmware_update_tells_nothing(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """The maintenance entity on, and its margin: restarts and no data."""
    await _start(hass, mock_entry, freezer)
    hass.states.async_set(SCRIPT, "on")
    await _minute(hass, mock_entry, freezer, temperature="unavailable")
    for _ in range(3):
        _restart(hass)
        await _minute(hass, mock_entry, freezer)
        await _settle(hass)
    hass.states.async_set(SCRIPT, "off")
    for _ in range(3):  # the devices restart after the update, in the margin
        _restart(hass)
        await _minute(hass, mock_entry, freezer)
        await _settle(hass)
    await _minute(hass, mock_entry, freezer, temperature="40.0")  # 8 min down
    for _ in range(20):
        await _minute(hass, mock_entry, freezer)
    assert _messages(hass) == []
    state = hass.states.get(PROBLEM)
    assert state.state == "off"
    assert state.attributes["restarts_7d"] == 0
    assert state.attributes["minutes_without_data_24h"] == 0
    assert state.attributes["minutes_not_learned_24h"] == 0


async def test_restart_of_home_assistant_keeps_the_counters_and_tells_nothing(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _start(hass, mock_entry, freezer)
    _restart(hass)
    await _minute(hass, mock_entry, freezer)
    await _settle(hass)
    assert hass.states.get(PROBLEM).attributes["restarts_7d"] == 1
    await hass.config_entries.async_unload(mock_entry.entry_id)
    await hass.async_block_till_done()
    # Home Assistant starts: every ESPHome entity is unavailable for a while,
    # and the uptime of the device is lower than the last one seen.
    attributes = dict(hass.states.get(TEMPERATURE).attributes)
    hass.states.async_set(TEMPERATURE, "unavailable", attributes)
    hass.states.async_set(UPTIME, "unavailable", SECONDS)
    freezer.tick(timedelta(minutes=2))
    assert await hass.config_entries.async_setup(mock_entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(PROBLEM).attributes["restarts_7d"] == 1  # kept
    for _ in range(3):
        await _minute(hass, mock_entry, freezer)
    hass.states.async_set(UPTIME, "400", SECONDS)
    await _minute(hass, mock_entry, freezer, temperature="40.0")
    for _ in range(20):
        await _minute(hass, mock_entry, freezer)
    assert _messages(hass) == []
    state = hass.states.get(PROBLEM)
    assert state.state == "off"
    assert state.attributes["restarts_7d"] == 1
    assert state.attributes["minutes_without_data_24h"] == 0


async def test_diagnostics_carry_the_probe_health(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _start(hass, mock_entry, freezer)
    _restart(hass)
    await _minute(hass, mock_entry, freezer)
    health = (await async_get_config_entry_diagnostics(hass, mock_entry))[
        "probe_health"
    ]
    assert health["restarts_24h"] == 1 and len(health["restarts"]) == 1
    assert health["uptime_sensor"] == UPTIME
    assert health["reason"] is None
    assert {"last_reading", "outages", "not_learned"} <= set(health)


# ---------------------------------------------------------------------------
# Draws while a device restarts
# ---------------------------------------------------------------------------


async def _shower(
    hass: HomeAssistant, entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """30 L in 5 minutes, the outlet at 61 °C, then 10 minutes of rest."""
    coordinator = entry.runtime_data
    liters = float(hass.states.get(METER).state)
    probe = hass.states.get(TEMPERATURE)
    for minute in range(15):
        for second in range(5, 61, 5):
            freezer.tick(timedelta(seconds=5))
            if minute < 5:
                if second % 10 == 0:
                    liters += 1.0
                    hass.states.async_set(METER, f"{liters}", LITERS)
                value = "25.0" if minute == 0 and second < 25 else "61.0"
            else:
                value = "22.0"
            hass.states.async_set(OUTLET, value, CELSIUS)
        hass.states.async_set(
            TEMPERATURE, probe.state, probe.attributes, force_update=True
        )
        await coordinator.async_refresh()
        await hass.async_block_till_done()


async def test_shower_during_a_restart_of_the_sheath_probe_counts(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _start(hass, mock_entry, freezer, moment="2026-12-22 20:25:00+01:00")
    coordinator = mock_entry.runtime_data
    _restart(hass)  # 20:35
    await _minute(hass, mock_entry, freezer)
    assert hass.states.get(MAINTENANCE).state == "on"
    assert coordinator._last_sample.maintenance
    assert coordinator._last_sample.maintenance_probe_only
    await _shower(hass, mock_entry, freezer)
    [draw] = coordinator.model.consumptions
    assert draw.liters == 30 and not draw.maintenance
    state = hass.states.get(PROBLEM)
    assert state.attributes["draws_not_learned_7d"] == 0
    assert state.attributes["shortages_ignored_7d"] == 0


async def test_shower_during_a_restart_of_the_meter_does_not_count(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _start(hass, mock_entry, freezer)
    coordinator = mock_entry.runtime_data
    _restart(hass, METER_UPTIME)
    await _minute(hass, mock_entry, freezer)
    assert coordinator._last_sample.maintenance
    assert not coordinator._last_sample.maintenance_probe_only
    # The sheath probe restarts too: still not its window alone.
    _restart(hass)
    await _minute(hass, mock_entry, freezer)
    assert not coordinator._last_sample.maintenance_probe_only
    await _shower(hass, mock_entry, freezer)
    [draw] = coordinator.model.consumptions
    assert draw.maintenance
    # The probe's window covers it: the sensor says what the restart cost.
    assert hass.states.get(PROBLEM).attributes["draws_not_learned_7d"] == 1


async def test_shower_during_a_firmware_update_does_not_count(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _start(hass, mock_entry, freezer)
    coordinator = mock_entry.runtime_data
    hass.states.async_set(SCRIPT, "on")
    await _minute(hass, mock_entry, freezer)
    hass.states.async_set(SCRIPT, "off")
    _restart(hass)  # only the probe restarts, but in the margin of the update
    await _minute(hass, mock_entry, freezer)
    assert coordinator._last_sample.maintenance
    assert not coordinator._last_sample.maintenance_probe_only
    await _shower(hass, mock_entry, freezer)
    [draw] = coordinator.model.consumptions
    assert draw.maintenance
    assert hass.states.get(PROBLEM).attributes["draws_not_learned_7d"] == 0


async def test_board_shared_with_another_input_keeps_the_whole_window(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """The outlet probe on the same board: it restarted too."""
    await _start(hass, mock_entry, freezer, outlet_on_the_probe_board=True)
    coordinator = mock_entry.runtime_data
    _restart(hass)
    await _minute(hass, mock_entry, freezer)
    assert coordinator._last_sample.maintenance
    assert not coordinator._last_sample.maintenance_probe_only
    await _shower(hass, mock_entry, freezer)
    [draw] = coordinator.model.consumptions
    assert draw.maintenance


async def test_meter_or_outlet_without_a_value_keep_the_whole_window(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _start(hass, mock_entry, freezer)
    coordinator = mock_entry.runtime_data
    _restart(hass)
    await _minute(hass, mock_entry, freezer)
    assert coordinator._last_sample.maintenance_probe_only
    hass.states.async_set(OUTLET, "unknown", CELSIUS)
    await _minute(hass, mock_entry, freezer)
    assert not coordinator._last_sample.maintenance_probe_only


# ---------------------------------------------------------------------------
# The real uptime sensors (0.31.1)
# ---------------------------------------------------------------------------

REAL_UPTIME = "sensor.termo_sensor_uptime_2"
DAYS = {
    "unit_of_measurement": "days",
    "device_class": "duration",
    "state_class": "total_increasing",
}
AS_REGISTERED = {
    "original_name": "Termo Sensor Uptime",
    "original_device_class": "duration",
}


async def _start_real(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    *,
    probe_uptime: str | None = REAL_UPTIME,
    unit: dict[str, Any] = DAYS,
) -> None:
    """The devices as they are: uptimes in days, the regulator's in seconds."""
    freezer.move_to("2026-12-22 20:20:00+01:00")
    entry.add_to_hass(hass)
    probe = [TEMPERATURE, *([probe_uptime] if probe_uptime else [])]
    _device(hass, entry, "Termo Sensor", probe, **AS_REGISTERED)
    _device(hass, entry, "hot_water_meter", [METER, METER_UPTIME])
    _device(hass, entry, "hot_water_outlet", [OUTLET])
    hass.states.async_set(SCRIPT, "off")
    if probe_uptime:
        hass.states.async_set(probe_uptime, "1.7688", unit)
    hass.states.async_set(METER_UPTIME, "12.4031", DAYS)
    hass.states.async_set(METER, "1000", LITERS)
    hass.states.async_set(OUTLET, "22.0", CELSIUS)
    await _setup(hass, entry, [])
    for _ in range(6):
        await _minute(hass, entry, freezer)


async def _real_restart(hass: HomeAssistant, uptime: str = "0.0000418") -> None:
    """Unavailable for tenths of a second, then the uptime starts again."""
    attributes = dict(hass.states.get(TEMPERATURE).attributes)
    hass.states.async_set(TEMPERATURE, "unavailable", attributes)
    hass.states.async_set(REAL_UPTIME, "unavailable", DAYS)
    await hass.async_block_till_done()
    hass.states.async_set(TEMPERATURE, "40.0", attributes)
    hass.states.async_set(REAL_UPTIME, uptime, DAYS)
    await hass.async_block_till_done()


@pytest.mark.parametrize("extra_options", [{CONF_NOTIFY_PROBE_RESTARTS: 2}])
async def test_two_real_restarts_in_14_minutes_are_told(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """22/12, 20:35 and 20:49, with the limit at 2: one notice, sensor on."""
    await _start_real(hass, mock_entry, freezer)  # 20:26
    for _ in range(9):
        await _minute(hass, mock_entry, freezer)
    state = hass.states.get(PROBLEM)
    assert state.attributes["uptime_sensor"] == REAL_UPTIME
    assert state.attributes["restarts_24h"] == 0
    await _real_restart(hass)  # 20:35
    await _minute(hass, mock_entry, freezer)
    assert hass.states.get(MAINTENANCE).state == "on"
    state = hass.states.get(PROBLEM)
    assert state.state == "off" and state.attributes["restarts_24h"] == 1
    assert _messages(hass) == []
    for minute in range(1, 14):  # the uptime grows again, in days
        hass.states.async_set(REAL_UPTIME, f"{minute / 1440:.7f}", DAYS)
        await _minute(hass, mock_entry, freezer)
    await _real_restart(hass)  # 20:49
    await _minute(hass, mock_entry, freezer)
    assert _messages(hass) == [
        "The device of the tank probe has restarted 2 times in the last 24 "
        "hours. Check its power supply and its cable."
    ]
    state = hass.states.get(PROBLEM)
    assert state.state == "on" and state.attributes["reason"] == "restarts"
    assert state.attributes["restarts_24h"] == 2
    assert state.attributes["restarts_7d"] == 2
    assert state.attributes["last_restart"] is not None
    for _ in range(20):
        await _minute(hass, mock_entry, freezer)
    assert len(_messages(hass)) == 1


async def test_restart_of_the_meter_in_days_is_seen_too(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _start_real(hass, mock_entry, freezer)
    hass.states.async_set(METER_UPTIME, "0.0000301", DAYS)
    await _minute(hass, mock_entry, freezer)
    state = hass.states.get(MAINTENANCE)
    assert state.state == "on" and state.attributes["source"] == "restart"
    assert state.attributes["devices"] == ["hot_water_meter"]
    assert hass.states.get(PROBLEM).attributes["restarts_24h"] == 0


async def test_without_an_uptime_sensor_the_restarts_are_unknown(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _start_real(hass, mock_entry, freezer, probe_uptime=None)
    attributes = hass.states.get(PROBLEM).attributes
    assert attributes["uptime_sensor"] is None
    assert attributes["restarts_24h"] is None
    assert attributes["restarts_7d"] is None
    assert attributes["last_restart"] is None
    assert attributes["minutes_without_data_24h"] == 0  # the rest is known
    health = (await async_get_config_entry_diagnostics(hass, mock_entry))[
        "probe_health"
    ]
    assert health["uptime_sensor"] is None and health["restarts_24h"] is None


async def test_uptime_with_an_unknown_unit_is_left_aside_and_said_once(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    weeks = {**DAYS, "unit_of_measurement": "weeks"}
    await _start_real(hass, mock_entry, freezer, unit=weeks)
    for value in ("0.2527", "0.0000060", "0.0001"):
        hass.states.async_set(REAL_UPTIME, value, weeks)
        await _minute(hass, mock_entry, freezer)
    assert caplog.text.count("has a unit that is not known (weeks)") == 1
    assert hass.states.get(MAINTENANCE).state == "off"  # nothing was guessed
    attributes = hass.states.get(PROBLEM).attributes
    assert attributes["uptime_sensor"] is None
    assert attributes["restarts_24h"] is None
    # With a unit that is known it is used again.
    hass.states.async_set(REAL_UPTIME, "1.7688", DAYS)
    await _minute(hass, mock_entry, freezer)
    assert hass.states.get(PROBLEM).attributes["uptime_sensor"] == REAL_UPTIME
