"""Demand profile, appointments and services in Home Assistant."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Any
from unittest.mock import AsyncMock, patch

from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.number import NumberService, NumberServiceArgument
from homeassistant.components.time import TimeServiceArgument
from homeassistant.const import ATTR_ENTITY_ID, SERVICE_TURN_OFF
from homeassistant.core import HomeAssistant, ServiceResponse, SupportsResponse
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.tankwise_heater.const import (
    CONF_APPOINTMENTS,
    CONF_ENERGY_SENSOR,
    CONF_HOT_WATER_FLOW_SENSOR,
    CONF_HOT_WATER_VOLUME_SENSOR,
    CONF_MAINS_SENSOR_PLACEMENT,
    CONF_MAINS_TEMPERATURE_SENSOR,
    CONF_MAINTENANCE_ENTITY,
    CONF_OCCUPANCY_ENTITY,
    CONF_OUTLET_TEMPERATURE_SENSOR,
    CONF_WORKDAY_ENTITY,
    DEFAULT_PARAMETERS,
    DOMAIN,
    UPDATE_INTERVAL,
)
from custom_components.tankwise_heater.model.demand import SLOTS_PER_DAY, DayObservation
from custom_components.tankwise_heater.model.outlet_calibration import (
    MIN_SAMPLES as MIN_CALIBRATION_SAMPLES,
    CalibrationSample,
)
from custom_components.tankwise_heater.model.tank import ConsumptionEvent

from .conftest import ENERGY, OCCUPANCY, set_input_states

NOW = "2026-11-18 10:00:00+01:00"  # a Wednesday
WORKDAY = "binary_sensor.workday_sensor"
MORNING = {
    "id": "a1b2c3d4",
    "name": "Morning shower",
    "time": "06:30",
    "days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
    "liters": 60.0,
    "enabled": True,
}
EVENING = {
    "id": "e5f6a7b8",
    "name": "Afternoon",
    "time": "17:00",
    "days": ["workday"],
    "liters": 120.0,
    "enabled": True,
}
DEMAND_TODAY = "sensor.tankwise_demand_today"
DEMAND_FORECAST = "sensor.tankwise_demand_forecast"


@pytest.fixture
def entry_options() -> dict[str, Any]:
    return {
        **DEFAULT_PARAMETERS,
        CONF_ENERGY_SENSOR: ENERGY,
        CONF_OCCUPANCY_ENTITY: OCCUPANCY,
        CONF_APPOINTMENTS: [MORNING, EVENING],
    }


def _observed_days(first: date, days: int) -> list[DayObservation]:
    """Days with a 1.4 kWh shower at 06:30 and 2.6 kWh around 18:00."""
    result = []
    for offset in range(days):
        slots = [0.0] * SLOTS_PER_DAY
        slots[26] = 1.4  # 06:30-06:45
        slots[72] = 1.3  # 18:00-18:15
        slots[73] = 1.3
        result.append(
            DayObservation(first + timedelta(days=offset), tuple(slots), True)
        )
    return result


async def _setup(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    *,
    history: int = 0,
    options: dict[str, Any] | None = None,
) -> None:
    await hass.config.async_set_time_zone("Europe/Berlin")
    set_input_states(hass, temperature="60.0")
    hass.states.async_set(OCCUPANCY, "on")
    entry.add_to_hass(hass)
    if options:
        hass.config_entries.async_update_entry(
            entry, options={**entry.options, **options}
        )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    if history:
        demand = entry.runtime_data.demand
        today = dt_util.now().date()
        for observation in _observed_days(today - timedelta(days=history), history):
            demand._observations[observation.day] = observation
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()


async def test_demand_sensors(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(NOW)
    await _setup(hass, mock_entry, history=14)

    today = hass.states.get(DEMAND_TODAY)
    # 10:00: nothing drawn yet today, the evening is still to come.
    assert float(today.state) == pytest.approx(2.6)
    assert today.attributes["p50"] == pytest.approx(2.6)
    assert today.attributes["observed"] == 0
    assert today.attributes["observed_liters"] is None  # no hot water meter
    assert today.attributes["remaining_p90"] == pytest.approx(2.6)
    # A usual day of this type: the morning shower and the evening.
    assert today.attributes["profile_p90"] == pytest.approx(4.0)
    assert today.attributes["profile_liters_p90"] is None
    assert today.attributes["day_type"] == "workday"
    assert today.attributes["observed_days"] == 14
    assert today.attributes["profile_status"] == "ready"

    forecast = hass.states.get(DEMAND_FORECAST)
    # 36 h from 10:00: tonight, tomorrow morning and tomorrow evening.
    assert float(forecast.state) == pytest.approx(2.6 + 4.0)
    starts = [slot["start"] for slot in forecast.attributes["slots"]]
    assert starts[0].startswith("2026-11-18T18:00")
    assert len(forecast.attributes["slots"]) == 5


async def test_unoccupied_home_has_no_demand(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(NOW)
    await _setup(hass, mock_entry, history=14)
    hass.states.async_set(OCCUPANCY, "off")
    freezer.tick(UPDATE_INTERVAL)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert float(hass.states.get(DEMAND_TODAY).state) == 0
    assert float(hass.states.get(DEMAND_FORECAST).state) == 0


async def test_appointment_entities(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    entity_registry: er.EntityRegistry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Each appointment has time, litres, active and suggested litres entities."""
    freezer.move_to(NOW)
    await _setup(hass, mock_entry, history=14)

    time_state = hass.states.get("time.tankwise_morning_shower_time")
    assert time_state.state == "06:30:00"
    assert time_state.name == "Water heater Morning shower time"
    assert float(hass.states.get("number.tankwise_morning_shower_liters").state) == 60
    assert hass.states.get("switch.tankwise_morning_shower_enabled").state == "on"
    suggested = hass.states.get("sensor.tankwise_morning_shower_suggested_liters")
    # 1.4 kWh in 06:30-07:30 with showers at 40 °C.
    mains = mock_entry.runtime_data.tank_params.mains_temperature
    assert float(suggested.state) == pytest.approx(
        1.4 / (0.001163 * (40 - mains)), rel=1e-3
    )
    assert suggested.attributes["days"] == 14
    assert hass.states.get("time.tankwise_afternoon_time").state == "17:00:00"
    entry = entity_registry.async_get("time.tankwise_morning_shower_time")
    assert entry.unique_id == f"{mock_entry.entry_id}_appointment_a1b2c3d4_time"


async def test_appointment_entities_update_the_options(
    hass: HomeAssistant, mock_entry: MockConfigEntry
) -> None:
    await _setup(hass, mock_entry)
    await hass.services.async_call(
        "time",
        "set_value",
        {
            ATTR_ENTITY_ID: "time.tankwise_morning_shower_time",
            TimeServiceArgument.TIME: time(7, 15),
        },
        blocking=True,
    )
    await hass.services.async_call(
        "number",
        NumberService.SET_VALUE,
        {
            ATTR_ENTITY_ID: "number.tankwise_morning_shower_liters",
            NumberServiceArgument.VALUE: 80,
        },
        blocking=True,
    )
    await hass.services.async_call(
        "switch",
        SERVICE_TURN_OFF,
        {ATTR_ENTITY_ID: "switch.tankwise_morning_shower_enabled"},
        blocking=True,
    )
    await hass.async_block_till_done()
    morning = mock_entry.options[CONF_APPOINTMENTS][0]
    assert morning == {**MORNING, "time": "07:15", "liters": 80, "enabled": False}
    assert mock_entry.options[CONF_APPOINTMENTS][1] == EVENING
    assert hass.states.get("time.tankwise_morning_shower_time").state == "07:15:00"
    assert hass.states.get("switch.tankwise_morning_shower_enabled").state == "off"
    # Changing an appointment from its entities does not reload the entry.
    assert mock_entry.runtime_data is not None


async def test_entities_of_removed_appointments_are_deleted(
    hass: HomeAssistant, mock_entry: MockConfigEntry, entity_registry: er.EntityRegistry
) -> None:
    await _setup(hass, mock_entry)
    assert entity_registry.async_get("switch.tankwise_afternoon_enabled")
    hass.config_entries.async_update_entry(
        mock_entry, options={**mock_entry.options, CONF_APPOINTMENTS: [MORNING]}
    )
    assert await hass.config_entries.async_reload(mock_entry.entry_id)
    await hass.async_block_till_done()
    assert entity_registry.async_get("switch.tankwise_afternoon_enabled") is None
    assert entity_registry.async_get("switch.tankwise_morning_shower_enabled")


async def test_diagnostic_sensors_are_disabled_by_default(
    hass: HomeAssistant, mock_entry: MockConfigEntry, entity_registry: er.EntityRegistry
) -> None:
    await _setup(hass, mock_entry)
    for key in (
        "heat_loss_coefficient",
        "heater_power",
        "cutoff_temperature",
        "capacity_factor",
    ):
        entry = entity_registry.async_get(f"sensor.tankwise_{key}")
        assert (
            entry is not None
            and entry.disabled_by is er.RegistryEntryDisabler.INTEGRATION
        )
        assert hass.states.get(f"sensor.tankwise_{key}") is None


async def test_workday_sensor_and_check_date(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """Tomorrow is asked to the workday integration; today comes from the sensor."""
    freezer.move_to(NOW)
    checked: list[date] = []

    async def check_date(call: Any) -> ServiceResponse:
        day = call.data["check_date"]
        checked.append(day)
        return {WORKDAY: {"workday": day != date(2026, 11, 19)}}  # Thu is a holiday

    hass.services.async_register(
        "workday", "check_date", check_date, supports_response=SupportsResponse.ONLY
    )
    hass.states.async_set(WORKDAY, "on")
    options = {**mock_entry.options, CONF_WORKDAY_ENTITY: WORKDAY}
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Water heater",
        version=2,
        data=dict(mock_entry.data),
        options=options,
    )
    await _setup(hass, entry, history=14)

    assert date(2026, 11, 19) in checked and date(2026, 11, 20) in checked
    coordinator = entry.runtime_data
    assert coordinator._workdays[date(2026, 11, 19)] is False
    assert coordinator.data.readings.workday is True
    # Workday appointment: not due on the holiday, so next on Friday.
    evening = coordinator.appointments[1]
    due = evening.next_due(dt_util.now(), coordinator._workdays)
    assert due.date() == date(2026, 11, 18)
    later = datetime(2026, 11, 18, 18, 0, tzinfo=dt_util.get_default_time_zone())
    assert evening.next_due(later, coordinator._workdays).date() == date(2026, 11, 20)


async def test_reset_learning_service(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(NOW)
    await _setup(hass, mock_entry, history=5)
    coordinator = mock_entry.runtime_data
    coordinator.model._ua = 2.0

    await hass.services.async_call(
        DOMAIN, "reset_learning", {"part": "losses"}, blocking=True
    )
    assert coordinator.model.ua == 1.0
    assert len(coordinator.demand.observations) == 5

    await hass.services.async_call(
        DOMAIN,
        "reset_learning",
        {"part": "demand", "config_entry_id": mock_entry.entry_id},
        blocking=True,
    )
    assert coordinator.demand.observations == []

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN, "reset_learning", {"config_entry_id": "nope"}, blocking=True
        )

    with patch.object(coordinator, "async_reset_learning", AsyncMock()) as reset:
        await hass.services.async_call(DOMAIN, "reset_learning", {}, blocking=True)
    reset.assert_awaited_once_with(
        "all", volume=None, rated_power=None, cutoff_temperature=None
    )


async def test_demand_profile_is_persisted(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
) -> None:
    freezer.move_to(NOW)
    await _setup(hass, mock_entry, history=3)
    assert await hass.config_entries.async_unload(mock_entry.entry_id)
    stored = hass_storage[f"{DOMAIN}.{mock_entry.entry_id}"]["data"]["demand"]
    assert len(stored["observations"]) == 3

    assert await hass.config_entries.async_setup(mock_entry.entry_id)
    await hass.async_block_till_done()
    assert len(mock_entry.runtime_data.demand.observations) == 3


async def test_required_temperature_and_rescue(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """The evening needs more than a full tank: the rescue recharge covers it."""
    freezer.move_to(NOW)
    big_evening = {
        **EVENING,
        "liters": 150.0,
        "days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
        "duration": 180,
    }
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Water heater",
        version=2,
        minor_version=2,
        data=dict(mock_entry.data),
        options={**mock_entry.options, CONF_APPOINTMENTS: [MORNING, big_evening]},
    )
    await _setup(hass, entry, history=14)
    coordinator = entry.runtime_data
    mains = coordinator.data.tank.mains_temperature

    morning = hass.states.get("sensor.tankwise_morning_shower_required_temperature")
    assert float(morning.state) == pytest.approx(38 + 60 * (40 - mains) / 100, abs=0.05)
    assert morning.attributes["liters_source"] == "minimum"
    assert morning.attributes["feasible"] is True

    evening = hass.states.get("sensor.tankwise_afternoon_required_temperature")
    assert float(evening.state) == pytest.approx(
        38 + 150 * (40 - mains) / 100, abs=0.05
    )
    assert evening.attributes["feasible"] is False  # beyond a full tank...
    # ... but the rescue recharge inside the block covers the deficit.
    assert hass.states.get("binary_sensor.tankwise_plan_at_risk").state == "off"
    plan = coordinator.planner.plan
    assert plan is not None and plan.rescue_kwh > 0


async def test_strict_mode_is_at_risk(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """Without rescue (strict mode) the same appointment puts the plan at risk."""
    freezer.move_to(NOW)
    big_evening = {
        **EVENING,
        "liters": 150.0,
        "days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
    }
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Water heater",
        version=2,
        minor_version=2,
        data=dict(mock_entry.data),
        options={
            **mock_entry.options,
            CONF_APPOINTMENTS: [big_evening],
            "rescue": False,
        },
    )
    await _setup(hass, entry)
    risk = hass.states.get("binary_sensor.tankwise_plan_at_risk")
    assert risk.state == "on"
    assert risk.attributes["appointments"][0]["name"] == "Afternoon"
    assert risk.attributes["cutoff_temperature"] == 68.0

    # Suspending the appointment clears the risk.
    await hass.services.async_call(
        "switch",
        SERVICE_TURN_OFF,
        {ATTR_ENTITY_ID: "switch.tankwise_afternoon_enabled"},
        blocking=True,
    )
    await hass.async_block_till_done()
    assert hass.states.get("binary_sensor.tankwise_plan_at_risk").state == "off"


async def test_plan_not_at_risk_with_nobody_home(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(NOW)
    big = {
        **EVENING,
        "liters": 150.0,
        "days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
    }
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Water heater",
        version=2,
        minor_version=2,
        data=dict(mock_entry.data),
        options={**mock_entry.options, CONF_APPOINTMENTS: [big], "rescue": False},
    )
    await _setup(hass, entry)
    assert hass.states.get("binary_sensor.tankwise_plan_at_risk").state == "on"
    hass.states.async_set(OCCUPANCY, "off")
    freezer.tick(UPDATE_INTERVAL)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass.states.get("binary_sensor.tankwise_plan_at_risk").state == "off"


async def test_draws_of_today_count_in_the_demand_of_today(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """What was drawn today is added to the rest of today, never ignored."""
    freezer.move_to(NOW)
    await _setup(hass, mock_entry, history=14)
    coordinator = mock_entry.runtime_data
    # The morning shower of today (no meter: estimated from the probe).
    start = dt_util.as_utc(datetime.fromisoformat("2026-11-18T06:35:00+01:00"))
    coordinator.model._consumptions.append(
        ConsumptionEvent(
            start=start,
            end=start + timedelta(minutes=10),
            energy_kwh=1.5,
            start_temperature=60.0,
            min_temperature=50.0,
            while_heating=False,
            shortage=False,
        )
    )
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    today = hass.states.get(DEMAND_TODAY)
    assert float(today.state) == pytest.approx(1.5 + 2.6)
    assert today.attributes["observed"] == pytest.approx(1.5)
    assert today.attributes["observed_liters"] is None
    assert today.attributes["remaining_p90"] == pytest.approx(2.6)


METER = "sensor.hot_water_meter_total"


async def test_hot_water_meter_measures_the_draws(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Litres read every minute become a draw with its litres and energy."""
    freezer.move_to(NOW)
    hass.states.async_set(METER, "1000", {"unit_of_measurement": "L"})
    await _setup(
        hass, mock_entry, history=14, options={CONF_HOT_WATER_VOLUME_SENSOR: METER}
    )
    coordinator = mock_entry.runtime_data
    liters = 1000.0
    for minute in range(16):
        if minute < 8:
            liters += 4.0  # a shower of 32 L
            hass.states.async_set(METER, f"{liters}", {"unit_of_measurement": "L"})
        freezer.tick(UPDATE_INTERVAL)
        await coordinator.async_refresh()
        await hass.async_block_till_done()

    [draw] = coordinator.model.consumptions
    assert draw.liters == 32
    assert not draw.estimated
    last = hass.states.get("sensor.tankwise_last_draw")
    assert last.attributes["liters"] == 32
    mains = mock_entry.runtime_data.tank_params.mains_temperature
    assert last.attributes["energy_kwh"] == pytest.approx(
        32 * 0.001163 * (60.0 - mains), abs=0.01
    )
    today = hass.states.get(DEMAND_TODAY)
    assert today.attributes["observed_liters"] == 32
    assert today.attributes["observed"] == pytest.approx(
        last.attributes["energy_kwh"], abs=0.01
    )
    suggested = hass.states.get("sensor.tankwise_morning_shower_suggested_liters")
    # The observed days of this test were not measured by the meter.
    assert suggested.attributes["hot_days"] == 0
    assert suggested.attributes["hot_liters_p90"] is None
    assert suggested.attributes["metered_days"] == 0
    assert suggested.attributes["source"] == "probe"


async def test_reset_learning_of_a_new_water_heater(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """Part tank: the tank is forgotten, the usage kept, the new data stored."""
    freezer.move_to(NOW)
    await _setup(hass, mock_entry, history=5)
    coordinator = mock_entry.runtime_data
    model = coordinator.model
    model._ua = 2.0
    model._loss_windows = 5
    model._cutoff_samples = [66.0, 67.0, 68.0]
    model._heater_power_w = 1450.0

    await hass.services.async_call(
        DOMAIN,
        "reset_learning",
        {"part": "tank", "volume": 80, "rated_power": 1600, "cutoff_temperature": 70},
        blocking=True,
    )
    assert model.ua == 1.0
    assert model.as_dict()["cutoff_samples"] == []
    assert model.as_dict()["heater_power_w"] is None
    assert model.tank_since == dt_util.utcnow()
    assert len(coordinator.demand.observations) == 5  # the usage is kept
    assert mock_entry.options["volume"] == 80
    assert mock_entry.options["rated_power"] == 1600
    assert mock_entry.options["cutoff_temperature"] == 70
    assert coordinator.tank_params.volume_l == 80
    assert coordinator.planner.plan_reason == "tank_reset"

    freezer.tick(UPDATE_INTERVAL)
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    status = hass.states.get("sensor.tankwise_model_status")
    assert status.state == "learning"
    assert status.attributes["reason"] == "tank_reset"


async def test_outlet_probe_measures_each_litre(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Live: the outlet readings every 5 s give the energy of each litre."""
    freezer.move_to(NOW)
    outlet = "sensor.hot_water_outlet"
    unit = {"unit_of_measurement": "°C", "device_class": "temperature"}
    hass.states.async_set(METER, "1000", {"unit_of_measurement": "L"})
    hass.states.async_set(outlet, "22.0", unit)
    await _setup(
        hass,
        mock_entry,
        history=14,
        options={
            CONF_HOT_WATER_VOLUME_SENSOR: METER,
            CONF_OUTLET_TEMPERATURE_SENSOR: outlet,
        },
    )
    coordinator = mock_entry.runtime_data
    # A probe already calibrated (gain 1): its readings are the water's.
    coordinator.model.outlet_calibration.samples = [
        CalibrationSample(dt_util.utcnow(), 60.0, 60.0, 20.0, 1.0)
    ] * MIN_CALIBRATION_SAMPLES
    liters = 1000.0
    for minute in range(10):
        for second in range(5, 61, 5):
            freezer.tick(timedelta(seconds=5))
            if minute < 5:
                if second % 10 == 0:
                    liters += 1.0  # 6 L/min
                    hass.states.async_set(
                        METER, f"{liters}", {"unit_of_measurement": "L"}
                    )
                # 15 s of water standing in the pipe, then 61 °C.
                value = "25.0" if minute == 0 and second < 25 else "61.0"
            else:
                value = "22.0"
            hass.states.async_set(outlet, value, unit)
        await coordinator.async_refresh()
        await hass.async_block_till_done()

    [draw] = coordinator.model.consumptions
    assert draw.liters == 30
    mains = coordinator.tank_params.mains_temperature
    # At the outlet's 61 °C, not at the probe's 60 °C nor the pipe's 25 °C.
    assert draw.energy_kwh == pytest.approx(30 * 0.001163 * (61.0 - mains), rel=1e-6)


async def test_cold_water_sensor_replaces_the_table(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    freezer.move_to(NOW)
    cold = "sensor.cistern_temperature"
    hass.states.async_set(
        cold, "16.5", {"unit_of_measurement": "°C", "device_class": "temperature"}
    )
    await _setup(
        hass,
        mock_entry,
        options={
            CONF_MAINS_TEMPERATURE_SENSOR: cold,
            CONF_MAINS_SENSOR_PLACEMENT: "cistern",
        },
    )
    coordinator = mock_entry.runtime_data
    freezer.tick(UPDATE_INTERVAL)
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert coordinator.tank_params.mains_temperature == pytest.approx(16.5)
    state = hass.states.get("sensor.tankwise_mains_water_temperature")
    assert float(state.state) == pytest.approx(16.5)
    assert state.attributes["source"] == "sensor"
    # Unavailable: the last value stays.
    hass.states.async_set(cold, "unavailable")
    freezer.tick(UPDATE_INTERVAL)
    await coordinator.async_refresh()
    assert coordinator.tank_params.mains_temperature == pytest.approx(16.5)
    # Kept across a restart.
    await hass.config_entries.async_reload(mock_entry.entry_id)
    await hass.async_block_till_done()
    assert mock_entry.runtime_data.mains_sensor.temperature_at(
        dt_util.utcnow()
    ) == pytest.approx(16.5)


INLET = "sensor.cold_water_inlet_temperature"
FLOW = "sensor.hot_water_meter_flow"


async def _tap(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    seconds: int,
    mains: float,
    *,
    meter_from: float,
) -> float:
    """Open a hot tap at 9 L/min for ``seconds``; return the meter after it.

    The inlet pipe starts at 21 °C and falls towards the mains water; every
    5 s the meter, its flow rate and the inlet sensor report.
    """
    temperature = {"unit_of_measurement": "°C", "device_class": "temperature"}
    litres = meter_from
    for elapsed in range(0, seconds, 5):
        reading = mains + (21.0 - mains) * 0.5 ** (elapsed / 10)
        hass.states.async_set(METER, f"{litres:.2f}", {"unit_of_measurement": "L"})
        hass.states.async_set(FLOW, "9.0", {"unit_of_measurement": "L/min"})
        hass.states.async_set(INLET, f"{reading:.1f}", temperature)
        freezer.tick(timedelta(seconds=5))
        litres += 0.75
    hass.states.async_set(METER, f"{litres:.2f}", {"unit_of_measurement": "L"})
    hass.states.async_set(FLOW, "0.0", {"unit_of_measurement": "L/min"})
    # The pipe warms up again at rest.
    hass.states.async_set(INLET, "19.5", temperature)
    await hass.async_block_till_done()
    return litres


async def test_inlet_pipe_sensor_is_read_only_during_long_draws(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """At rest and in short draws the table stays; a long draw gives the mains."""
    freezer.move_to(NOW)
    hass.states.async_set(METER, "1000.00", {"unit_of_measurement": "L"})
    hass.states.async_set(FLOW, "0.0", {"unit_of_measurement": "L/min"})
    hass.states.async_set(
        INLET, "21.0", {"unit_of_measurement": "°C", "device_class": "temperature"}
    )
    await _setup(
        hass,
        mock_entry,
        options={
            CONF_HOT_WATER_VOLUME_SENSOR: METER,
            CONF_HOT_WATER_FLOW_SENSOR: FLOW,
            CONF_MAINS_TEMPERATURE_SENSOR: INLET,
            CONF_MAINS_SENSOR_PLACEMENT: "pipe",
        },
    )
    coordinator = mock_entry.runtime_data
    table = coordinator.tank_params.mains_temperature

    async def _mains() -> tuple[float, str]:
        freezer.tick(UPDATE_INTERVAL)
        await coordinator.async_refresh()
        await hass.async_block_till_done()
        state = hass.states.get("sensor.tankwise_mains_water_temperature")
        return float(state.state), state.attributes["source"]

    # At rest: the pipe is at 21 °C, the table says otherwise and stays.
    assert await _mains() == (pytest.approx(table, abs=0.05), "table")
    # 25 s of tap (under 4 L): the pipe is not purged, the draw is discarded.
    litres = await _tap(hass, freezer, 25, 13.0, meter_from=1000.0)
    assert coordinator.mains_sensor.draws == ()
    assert await _mains() == (pytest.approx(table, abs=0.05), "table")
    # A shower: three minutes, the reading settles at the mains' 13 °C.
    litres = await _tap(hass, freezer, 180, 13.0, meter_from=litres)
    [(_end, value)] = coordinator.mains_sensor.draws
    assert value == pytest.approx(13.0, abs=0.1)
    assert await _mains() == (pytest.approx(13.0, abs=0.1), "sensor")
    assert coordinator.tank_params.mains_temperature == pytest.approx(13.0, abs=0.1)
    # A second one at 15 °C moves it half the way only.
    await _tap(hass, freezer, 180, 15.0, meter_from=litres)
    assert await _mains() == (pytest.approx(14.0, abs=0.1), "sensor")
    # Kept across a restart.
    await hass.config_entries.async_reload(mock_entry.entry_id)
    await hass.async_block_till_done()
    coordinator = mock_entry.runtime_data
    assert len(coordinator.mains_sensor.draws) == 2
    assert coordinator.tank_params.mains_temperature == pytest.approx(14.0, abs=0.1)
    # Eight days without a valid draw: back to the table of the region.
    freezer.tick(timedelta(days=8))
    mains, source = coordinator.mains_water_temperature_at(dt_util.utcnow())
    assert source == "table"
    assert mains != pytest.approx(14.0, abs=0.1)


async def test_inlet_pipe_sensor_learns_nothing_during_maintenance(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    freezer.move_to(NOW)
    maintenance = "input_boolean.heater_maintenance"
    hass.states.async_set(maintenance, "on")
    hass.states.async_set(FLOW, "0.0", {"unit_of_measurement": "L/min"})
    await _setup(
        hass,
        mock_entry,
        options={
            CONF_HOT_WATER_FLOW_SENSOR: FLOW,
            CONF_MAINS_TEMPERATURE_SENSOR: INLET,
            CONF_MAINS_SENSOR_PLACEMENT: "pipe",
            CONF_MAINTENANCE_ENTITY: maintenance,
        },
    )
    await _tap(hass, freezer, 180, 13.0, meter_from=0.0)
    assert mock_entry.runtime_data.mains_sensor.draws == ()


async def test_shortage_events_and_insufficient_capacity(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """The shortages of the week with their litres and block; the capacity."""
    freezer.move_to(NOW)
    await _setup(hass, mock_entry, history=14)
    coordinator = mock_entry.runtime_data
    # 18:10 yesterday, after the evening block: 20 L of 35 L came out cold.
    start = dt_util.as_utc(datetime.fromisoformat("2026-11-17T18:10:00+01:00"))
    coordinator.model._consumptions.append(
        ConsumptionEvent(
            start=start,
            end=start + timedelta(minutes=8),
            energy_kwh=0.9,
            start_temperature=45.0,
            min_temperature=27.0,
            while_heating=False,
            shortage=True,
            liters=35.0,
            short_liters=20.0,
            missing_kwh=0.25,
        )
    )
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    shortages = hass.states.get("sensor.tankwise_water_shortages_7d")
    assert shortages.state == "1"
    [event] = shortages.attributes["events"]
    assert event["start"] == "2026-11-17T18:10:00+01:00"
    assert (event["liters"], event["short_liters"]) == (35.0, 20.0)
    assert event["missing_kwh"] == 0.25
    # Ten minutes after the block (17:00-18:00): near it, not in it.
    assert event["block"] is None and event["near_block"] == EVENING["name"]

    capacity = hass.states.get("sensor.tankwise_insufficient_capacity")
    blocks = capacity.attributes["blocks"]
    assert blocks and {block["name"] for block in blocks} <= {
        MORNING["name"],
        EVENING["name"],
    }
    assert float(capacity.state) == max(block["short_liters"] for block in blocks)
    for block in blocks:
        assert block["short_liters"] == pytest.approx(
            max(0.0, block["required_liters"] - block["full_tank_liters"]), abs=0.15
        )
