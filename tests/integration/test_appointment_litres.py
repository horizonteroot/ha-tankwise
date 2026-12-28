"""The litres of the appointments: the same in the plan and in every entity."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.tankwise.const import (
    CONF_APPOINTMENT_MARGIN_AT_GOOD_PRICE,
    CONF_APPOINTMENTS,
    CONF_ENERGY_SENSOR,
    CONF_OCCUPANCY_ENTITY,
    DEFAULT_PARAMETERS,
)
from custom_components.tankwise.model.demand import SLOTS_PER_DAY, DayObservation

from .conftest import ENERGY, OCCUPANCY, set_input_states

NOW = "2026-11-18 10:00:00+01:00"  # a Wednesday
EVENING = {
    "id": "e5f6a7b8",
    "name": "Evening",
    "time": "19:00",
    "days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
    "liters": 40.0,
    "enabled": True,
    "duration": 180,
}
REQUIRED = "sensor.tankwise_evening_required_temperature"
SUGGESTED = "sensor.tankwise_evening_suggested_liters"
PLAN = "sensor.tankwise_plan"
CAPACITY = "sensor.tankwise_insufficient_capacity"
# Energy drawn (kWh) in the evening block of the workdays, oldest first, and
# of the weekend days.
WORKDAYS = (0.5, 0.4, 0.3, 0.6, 0.2, 1.6, 0.5, 0.4, 3.0)
WEEKEND = 0.2


@pytest.fixture
def entry_options() -> dict[str, Any]:
    return {
        **DEFAULT_PARAMETERS,
        CONF_ENERGY_SENSOR: ENERGY,
        CONF_OCCUPANCY_ENTITY: OCCUPANCY,
        CONF_APPOINTMENTS: [EVENING],
    }


async def _setup(
    hass: HomeAssistant, entry: MockConfigEntry, options: dict[str, Any] | None = None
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
    demand = entry.runtime_data.demand
    workdays = list(WORKDAYS)
    day = dt_util.now().date() - timedelta(days=1)
    while workdays:
        slots = [0.0] * SLOTS_PER_DAY
        slots[19 * 4 + 1] = workdays.pop() if day.weekday() < 5 else WEEKEND
        demand._observations[day] = DayObservation(day, tuple(slots))
        day -= timedelta(days=1)
    await entry.runtime_data.async_replan("test")
    await entry.runtime_data.async_refresh()
    await hass.async_block_till_done()


async def test_plan_and_entities_give_the_same_litres(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """Strong workdays and weak weekends: one figure everywhere."""
    freezer.move_to(NOW)
    await _setup(hass, mock_entry)
    coordinator = mock_entry.runtime_data
    plan = coordinator.planner.plan
    assert plan is not None
    block = plan.blocks[0]

    required = hass.states.get(REQUIRED)
    attributes = required.attributes
    # The temperature shown and its litres are those of the plan's block.
    assert float(required.state) == pytest.approx(block.required_temperature, abs=0.05)
    assert attributes["source"] == "plan"
    assert attributes["liters"] == pytest.approx(block.required_liters, abs=0.05)
    assert attributes["liters_source"] == "usage"
    assert attributes["minimum_liters"] == 40
    assert attributes["days"] == 9
    assert attributes["p90_liters"] == pytest.approx(block.required_liters, abs=0.05)
    assert attributes["p50_liters"] < attributes["p90_liters"]
    assert attributes["shortage_margin_liters"] == 0
    assert attributes["p90_day"] is not None
    # Among nine workdays the heavy evening of yesterday sets the P90.
    mains = coordinator.data.tank.mains_temperature
    assert attributes["p90_liters"] == pytest.approx(
        3.0 / (0.001163 * (40 - mains)), abs=0.1
    )
    assert attributes["p90_day"] == "2026-11-17"

    suggested = hass.states.get(SUGGESTED)
    assert float(suggested.state) == pytest.approx(attributes["p90_liters"], abs=0.1)
    assert suggested.attributes["day_type"] == "workday"
    assert suggested.attributes["days"] == 9
    assert suggested.attributes["metered_days"] == 0
    assert suggested.attributes["p90_day"] == attributes["p90_day"]
    by_type = suggested.attributes["by_day_type"]
    assert set(by_type) == {"workday", "weekend"}
    assert by_type["weekend"]["p90"] < 0.3 * by_type["workday"]["p90"]

    blocks = hass.states.get(PLAN).attributes["blocks"]
    assert blocks[0]["liters"] == round(block.required_liters)
    assert blocks[0]["liters_source"] == "usage"
    assert blocks[0]["p90_day"] == attributes["p90_day"]
    assert blocks[0]["minimum_liters"] == 40
    capacity = hass.states.get(CAPACITY).attributes["blocks"]
    assert capacity[0]["required_liters"] == pytest.approx(
        block.required_liters, abs=0.05
    )
    assert capacity[0]["liters_source"] == "usage"

    # The guardian keeps the litres it had: workdays and weekends mixed.
    guardian = coordinator.guardian_liters[EVENING["id"]]
    assert attributes["guardian_liters"] == pytest.approx(guardian, abs=0.05)
    assert guardian < block.required_liters
    assert coordinator.controller._guarded[0].liters == guardian
    assert coordinator.data.appointment_requirements[EVENING["id"]].liters == guardian
    # Off: no margin apart.
    assert attributes["optional_liters"] == 0
    assert attributes["firm_liters"] == attributes["liters"]


async def test_margin_at_a_good_price_shows_what_is_left_out(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(NOW)
    await _setup(hass, mock_entry, {CONF_APPOINTMENT_MARGIN_AT_GOOD_PRICE: True})
    coordinator = mock_entry.runtime_data
    plan = coordinator.planner.plan
    assert plan is not None
    block = plan.blocks[0]
    attributes = hass.states.get(REQUIRED).attributes
    guardian = coordinator.guardian_liters[EVENING["id"]]
    reserve = attributes["liters"] - attributes["optional_liters"] - guardian
    # Firm: what the guardian asks for plus the reserve; the rest is margin.
    assert attributes["firm_liters"] == pytest.approx(guardian + reserve, abs=0.1)
    assert reserve == pytest.approx(10, abs=0.1)
    assert attributes["optional_liters"] > 5
    assert 0 < attributes["optional_probability"] < 0.5
    assert block.firm_liters == pytest.approx(attributes["firm_liters"], abs=0.1)
    assert attributes["optional_left_liters"] == pytest.approx(
        block.optional_left_liters, abs=0.05
    )
    assert attributes["firm_temperature"] <= float(hass.states.get(REQUIRED).state)
    blocks = hass.states.get(PLAN).attributes["blocks"]
    assert blocks[0]["firm_liters"] == attributes["firm_liters"]
    assert "optional_left_reason" in blocks[0]
    # Margin left out is not a risk.
    assert hass.states.get("binary_sensor.tankwise_plan_at_risk").state == "off"
