"""Solar forecast correction and grid allowance in Home Assistant."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant, ServiceCall
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.tankwise_heater.const import (
    CONF_APPOINTMENTS,
    CONF_ENERGY_SENSOR,
    CONF_EXPORT_POWER_SENSOR,
    CONF_GRID_ALLOWANCE,
    CONF_GRID_TARGET_ENTITY,
    CONF_INJECTION_PRICE_SENSOR,
    CONF_OCCUPANCY_ENTITY,
    CONF_SOLAR_FORECAST_ENTRIES,
    CONF_SOLAR_PRODUCTION_SENSOR,
    DEFAULT_PARAMETERS,
    DOMAIN,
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
    POWER,
    PRICE,
    TEMPERATURE,
    set_input_states,
)
from .test_solar import DAY, _hourly, forecast_entries  # noqa: F401

TARGET = "input_number.diverter_grid_target"
PRODUCTION = "sensor.solar_production"
PLAN = "sensor.tankwise_plan"
REQUEST = "sensor.tankwise_power_request"
ORIGINAL = -50.0
LIMITS = {"min": -500.0, "max": 3000.0, "unit_of_measurement": "W"}
# 60 L at 17:00 with the tank at 40 °C: an hour has to be bought, and the
# cheap one is 15:00-16:00, with a forecast of 500 W of panels in it (250 W
# over the base load of the home).
AFTERNOON = {
    "id": "e5f6a7b8",
    "name": "Afternoon",
    "time": "17:00",
    "days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
    "liters": 60.0,
    "enabled": True,
    "duration": 180,
}
Call = tuple[str, str, float | None]


@pytest.fixture
def extra_options() -> dict[str, Any]:
    return {}


@pytest.fixture
def entry_options(
    extra_options: dict[str, Any],
    forecast_entries: list[str],  # noqa: F811
) -> dict[str, Any]:
    options = {
        **DEFAULT_PARAMETERS,
        CONF_ENERGY_SENSOR: ENERGY,
        CONF_INJECTION_PRICE_SENSOR: INJECTION,
        CONF_EXPORT_POWER_SENSOR: EXPORT_POWER,
        CONF_OCCUPANCY_ENTITY: OCCUPANCY,
        CONF_SOLAR_FORECAST_ENTRIES: forecast_entries,
        CONF_APPOINTMENTS: [AFTERNOON],
        CONF_GRID_TARGET_ENTITY: TARGET,
        **extra_options,
    }
    return {key: value for key, value in options.items() if value is not None}


async def _setup(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    *,
    time: str = "15:01",
    accepts: bool = True,
    production: float | None = None,
    occupancy: str = "on",
    cheap: int = 15,
) -> list[Call]:
    """Start TankWise; return the orders sent to the regulator.

    ``accepts``: the regulator takes the grid target it is sent.
    """
    freezer.move_to(f"{DAY} {time}:00+01:00")
    await hass.config.async_set_time_zone("Europe/Berlin")
    set_input_states(hass, temperature="40.0")
    hass.states.async_set(PRICE, "0.20", _hourly(0.20, **{f"h{cheap:02d}": 0.08}))
    hass.states.async_set(INJECTION, "0.05", _hourly(0.02))
    hass.states.async_set(EXPORT_POWER, "0", {"unit_of_measurement": "W"})
    hass.states.async_set(OCCUPANCY, occupancy)
    hass.states.async_set(TARGET, str(ORIGINAL), LIMITS)
    if production is not None:
        _production(hass, production)
    calls: list[Call] = []

    async def _record(call: ServiceCall) -> None:
        value = call.data.get("value")
        calls.append((call.data["entity_id"], call.service, value))
        if call.service == "set_value" and accepts:
            hass.states.async_set(TARGET, str(value), LIMITS)
        if call.data["entity_id"] == MANUAL:
            on = call.service == "turn_on"
            hass.states.async_set(MANUAL, "on" if on else "off")
            hass.states.async_set(
                POWER, "1500" if on else "0", hass.states.get(POWER).attributes
            )

    hass.services.async_register("input_number", "set_value", _record)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    for name in ("turn_on", "turn_off"):
        hass.services.async_register("switch", name, _record)
    await entry.runtime_data.async_set_mode(Mode.AUTO)
    await hass.async_block_till_done()
    return calls


def _production(hass: HomeAssistant, watts: float) -> None:
    hass.states.async_set(
        PRODUCTION,
        str(watts),
        {"unit_of_measurement": "W", "device_class": "power"},
        force_update=True,
    )


async def _minute(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    minutes: int = 1,
    *,
    production: float | None = None,
    temperature: str | None = None,
) -> None:
    """Advance the clock minute by minute; the sensors keep reporting."""
    for _ in range(minutes):
        freezer.tick(timedelta(minutes=1))
        state = hass.states.get(TEMPERATURE)
        hass.states.async_set(
            TEMPERATURE,
            temperature or state.state,
            state.attributes,
            force_update=True,
        )
        if production is not None:
            _production(hass, production)
        await entry.runtime_data.async_refresh()
        await hass.async_block_till_done()


def _target(value: float) -> Call:
    return (TARGET, "set_value", value)


MANUAL_ON: Call = (MANUAL, "turn_on", None)
MANUAL_OFF: Call = (MANUAL, "turn_off", None)


def _grid_kwh(entry: MockConfigEntry) -> float:
    return sum(slot.grid_kwh for slot in entry.runtime_data.planner.plan.slots)


# ----------------------------------------------------------------------
# 2. Grid allowance
# ----------------------------------------------------------------------


async def test_a_grid_heating_with_sun_runs_on_an_allowance(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
    hass_storage: dict[str, Any],
) -> None:
    calls = await _setup(hass, mock_entry, freezer)
    coordinator = mock_entry.runtime_data
    planner, controller = coordinator.planner, coordinator.controller
    slot = planner.current_slot(planner.plan.slots[0].start)
    assert slot.grid_kwh > 0 and not slot.rescue
    surplus = planner.expected_surplus_at(slot.start)
    power = coordinator.data.tank.heater_power_w
    assert 0 < surplus < power
    # The regulator stays in automatic: the heater power less the surplus.
    assert calls == [_target(power - surplus)]
    assert calls == [_target(1250.0)]
    assert controller.state.allowing == 1250
    assert float(hass.states.get(REQUEST).state) == 1250
    assert hass.states.get(REQUEST).attributes["source"] == "grid"
    assert "a grid allowance of 1250 W (250 W of surplus expected" in caplog.text
    stored = hass_storage[f"{DOMAIN}.{mock_entry.entry_id}"]["data"]["controller"]
    assert stored["grid_target_original"] == ORIGINAL

    # The plan shows what it counts on.
    attributes = hass.states.get(PLAN).attributes
    assert attributes["solar_forecast_factor"] == 1.0
    assert attributes["expected_surplus"]
    assert all(kwh > 0 for kwh in attributes["expected_surplus"].values())
    assert attributes["heatings"][0]["expected_surplus_kwh"] > 0

    # Nothing more is sent while it lasts...
    await _minute(hass, mock_entry, freezer, 20)
    assert calls == [_target(1250.0)]
    # ... and when it is over (here the heating is cancelled: shadow mode)
    # the regulator has its own target again.
    await coordinator.async_set_mode(Mode.SHADOW)
    await hass.async_block_till_done()
    assert calls == [_target(1250.0), _target(ORIGINAL)]
    assert float(hass.states.get(TARGET).state) == ORIGINAL
    # Forgotten once the regulator shows it, and nothing is sent again.
    await _minute(hass, mock_entry, freezer, 3)
    assert calls == [_target(1250.0), _target(ORIGINAL)]
    assert controller.state.grid_target_original is None
    assert hass.states.get(REQUEST).attributes["source"] != "grid"
    assert MESSAGES["en"]["allowance_done"].split("{")[0] in caplog.text
    stored = hass_storage[f"{DOMAIN}.{mock_entry.entry_id}"]["data"]["controller"]
    assert stored["grid_target_original"] is None


async def test_at_the_end_of_the_sun_the_heating_goes_on_in_manual_mode(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """16:00: the water is still cold and nothing is expected from the panels."""
    calls = await _setup(hass, mock_entry, freezer, time="15:50")
    assert calls == [_target(1250.0)]
    await _minute(hass, mock_entry, freezer, 11)
    assert calls == [_target(1250.0), MANUAL_ON, _target(ORIGINAL)]
    assert float(hass.states.get(TARGET).state) == ORIGINAL


async def test_unloading_in_the_middle_gives_the_target_back(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    calls = await _setup(hass, mock_entry, freezer)
    await _minute(hass, mock_entry, freezer, 5)
    assert await hass.config_entries.async_unload(mock_entry.entry_id)
    await hass.async_block_till_done()
    assert calls == [_target(1250.0), _target(ORIGINAL)]
    assert float(hass.states.get(TARGET).state) == ORIGINAL
    # Loaded again inside the same heating: a new allowance, same original.
    assert await hass.config_entries.async_setup(mock_entry.entry_id)
    await hass.async_block_till_done()
    assert calls[2:] == [_target(1250.0)]
    assert mock_entry.runtime_data.controller.state.grid_target_original == ORIGINAL


async def test_a_restart_in_the_middle_gives_the_target_back_at_start_up(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Home Assistant stops without a word and comes back after the heating."""
    calls = await _setup(hass, mock_entry, freezer)
    controller = mock_entry.runtime_data.controller

    async def _killed() -> None:
        return None

    monkeypatch.setattr(controller, "async_restore_grid_target", _killed)
    assert await hass.config_entries.async_unload(mock_entry.entry_id)
    await hass.async_block_till_done()
    assert calls == [_target(1250.0)]
    assert float(hass.states.get(TARGET).state) == 1250

    freezer.move_to(f"{DAY} 16:20:00+01:00")
    assert await hass.config_entries.async_setup(mock_entry.entry_id)
    await hass.async_block_till_done()
    assert calls == [_target(1250.0), _target(ORIGINAL)]
    assert float(hass.states.get(TARGET).state) == ORIGINAL
    assert mock_entry.runtime_data.controller.state.grid_target_original is None
    assert MESSAGES["en"]["allowance_restored"].split("{")[0] in caplog.text


async def test_a_regulator_that_does_not_take_the_target_gets_manual_mode(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    calls = await _setup(hass, mock_entry, freezer, accepts=False)
    assert calls == [_target(1250.0)]
    await _minute(hass, mock_entry, freezer)
    assert calls == [_target(1250.0), MANUAL_ON]
    assert mock_entry.runtime_data.controller.state.grid_target_original is None
    await _minute(hass, mock_entry, freezer, 10)
    assert calls == [_target(1250.0), MANUAL_ON]


async def test_a_target_out_of_the_limits_of_the_regulator_is_not_sent(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    global LIMITS
    saved, LIMITS = LIMITS, {**LIMITS, "max": 1000.0}
    try:
        calls = await _setup(hass, mock_entry, freezer)
    finally:
        LIMITS = saved
    assert calls == [MANUAL_ON]


NIGHT = {CONF_APPOINTMENTS: [{**AFTERNOON, "time": "21:00"}]}


@pytest.mark.parametrize(
    "extra_options",
    [{CONF_GRID_TARGET_ENTITY: None}, {CONF_GRID_ALLOWANCE: False}],
    ids=["no entity", "switched off"],
)
async def test_without_the_entity_or_the_option_nothing_changes(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    calls = await _setup(hass, mock_entry, freezer)
    assert calls == [MANUAL_ON]
    await _minute(hass, mock_entry, freezer, 5)
    assert calls == [MANUAL_ON]


@pytest.mark.parametrize("extra_options", [NIGHT])
async def test_a_grid_heating_without_sun_is_manual_mode(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """The same need after dusk: nothing to wait from the panels."""
    calls = await _setup(hass, mock_entry, freezer, time="19:01", cheap=19)
    planner = mock_entry.runtime_data.planner
    assert planner.expected_surplus_at(planner.plan.slots[0].start) == 0
    assert calls == [MANUAL_ON]


async def test_a_cooperative_session_is_manual_mode(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A SolarSplit that does not know the ``grid_allowance`` message."""
    calls = await _setup(hass, mock_entry, freezer)
    coordinator = mock_entry.runtime_data
    monkeypatch.setattr(coordinator.coordination, "state", STATE_COOPERATIVE)
    await _minute(hass, mock_entry, freezer)
    assert calls == [_target(1250.0), MANUAL_ON, _target(ORIGINAL)]
    assert coordinator.controller.state.allowing is None


async def test_a_rescue_recharge_is_manual_mode(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = await _setup(hass, mock_entry, freezer)
    planner = mock_entry.runtime_data.planner
    current = planner.current_slot

    monkeypatch.setattr(
        planner,
        "current_slot",
        lambda now: (slot := current(now)) and replace(slot, rescue=True),
    )
    await _minute(hass, mock_entry, freezer)
    assert calls == [_target(1250.0), MANUAL_ON, _target(ORIGINAL)]


async def test_a_boost_is_manual_mode(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    calls = await _setup(hass, mock_entry, freezer)
    await hass.services.async_call(DOMAIN, "boost", {"temperature": 60}, blocking=True)
    await hass.async_block_till_done()
    await _minute(hass, mock_entry, freezer)
    assert calls == [_target(1250.0), MANUAL_ON, _target(ORIGINAL)]
    assert float(hass.states.get(TARGET).state) == ORIGINAL


@pytest.mark.parametrize(
    "extra_options", [{CONF_APPOINTMENTS: [{**AFTERNOON, "time": "16:00"}]}]
)
async def test_the_guardian_is_manual_mode(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """45 minutes to the appointment and no hot water: full power, sun or not."""
    calls = await _setup(hass, mock_entry, freezer)
    assert calls == [_target(1250.0)]
    await _minute(hass, mock_entry, freezer, 15)
    controller = mock_entry.runtime_data.controller
    assert controller.guardian.active is not None
    assert calls == [_target(1250.0), MANUAL_ON, _target(ORIGINAL)]
    assert controller.state.allowing is None


async def test_an_empty_home_gets_no_allowance(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """Away there is no grid (0.28.0), and so nothing to allow."""
    calls = await _setup(hass, mock_entry, freezer, occupancy="off")
    await _minute(hass, mock_entry, freezer, 5)
    assert calls == []


# ----------------------------------------------------------------------
# 1. Solar forecast corrected with the real production
# ----------------------------------------------------------------------

SENSOR = {CONF_SOLAR_PRODUCTION_SENSOR: PRODUCTION}


async def _follow(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    minutes: int,
    production: float,
) -> list[str]:
    """Return the reason of every new plan made in these minutes."""
    planner = entry.runtime_data.planner
    reasons = []
    for _ in range(minutes):
        plan = planner.plan
        await _minute(hass, entry, freezer, production=production)
        if planner.plan is not plan:
            reasons.append(planner.plan_reason)
    return reasons


@pytest.mark.parametrize("extra_options", [SENSOR])
async def test_much_more_sun_than_forecast_shrinks_the_grid_heating(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """Twice the forecast (1250 W) from 14:01: less is bought at 15:00."""
    await _setup(hass, mock_entry, freezer, time="14:01", production=2500.0)
    planner = mock_entry.runtime_data.planner
    before = _grid_kwh(mock_entry)
    surplus = sum(planner.expected_solar)
    assert before > 1.0
    assert planner.solar_factor == 1.0

    reasons = await _follow(hass, mock_entry, freezer, 30, 2500.0)
    # The plan of 14:15, the deviation a quarter of an hour in, and 14:30.
    assert reasons == ["slot", "solar_deviation", "slot"]
    assert planner.correction.factor > 1.5
    assert planner.solar_factor > 1.5
    assert sum(planner.expected_solar) > surplus
    assert _grid_kwh(mock_entry) < before - 0.1
    attributes = hass.states.get(PLAN).attributes
    assert attributes["solar_forecast_factor"] == round(planner.solar_factor, 2)
    # It goes on: no more plans for this reason within half an hour.
    reasons = await _follow(hass, mock_entry, freezer, 25, 2500.0)
    assert "solar_deviation" not in reasons
    assert planner.solar_factor > 1.9


@pytest.mark.parametrize("extra_options", [SENSOR])
async def test_much_less_sun_than_forecast_lowers_the_factor(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """A covered sky (400 W for 1250 W): the surplus of 15:00 is not counted on."""
    calls = await _setup(hass, mock_entry, freezer, time="14:01", production=400.0)
    planner = mock_entry.runtime_data.planner
    surplus = sum(planner.expected_solar)
    reasons = await _follow(hass, mock_entry, freezer, 30, 400.0)
    assert reasons == ["slot", "solar_deviation", "slot"]
    assert planner.solar_factor < 0.75
    assert sum(planner.expected_solar) < surplus
    assert calls == []
    # 15:00, the hour bought: without surplus to wait for, manual mode.
    await _follow(hass, mock_entry, freezer, 32, 150.0)
    assert planner.solar_factor == pytest.approx(0.5, abs=0.05)
    assert calls == [MANUAL_ON]


async def test_without_the_production_sensor_the_forecast_is_not_touched(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    await _setup(hass, mock_entry, freezer, time="14:01", production=4000.0)
    planner = mock_entry.runtime_data.planner
    surplus = planner.expected_surplus_at(planner.plan.slots[0].start)
    reasons = await _follow(hass, mock_entry, freezer, 40, 4000.0)
    assert reasons == ["slot", "slot"]
    assert planner.correction.factor == 1.0
    assert planner.solar_factor == 1.0
    assert planner.expected_surplus_at(planner.plan.slots[0].start) == surplus
    assert hass.states.get(PLAN).attributes["solar_forecast_factor"] == 1.0


@pytest.mark.parametrize("extra_options", [SENSOR])
async def test_a_production_around_the_threshold_does_not_replan(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """Ten minutes 45 % over the forecast and five at it, again and again."""
    await _setup(hass, mock_entry, freezer, time="12:01", production=2500.0)
    planner = mock_entry.runtime_data.planner
    reasons = []
    for step in range(11):
        watts = 2500.0 * 1.45 if step % 3 < 2 else 2500.0
        reasons += await _follow(hass, mock_entry, freezer, 5, watts)
    assert reasons
    assert "solar_deviation" not in reasons
    assert planner.correction.factor > 1.1
