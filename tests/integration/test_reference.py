"""The saving against the same heater with a plain thermostat."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.tankwise.const import (
    CONF_REFERENCE_THERMOSTAT_HYSTERESIS,
    CONF_REFERENCE_THERMOSTAT_TEMPERATURE,
)
from custom_components.tankwise.model.planning import Mode

from .conftest import set_input_states

NOW = datetime(2026, 11, 30, 8, 0, tzinfo=dt_util.UTC)
MINUTE = timedelta(minutes=1)
COST_MONTH = "sensor.tankwise_reference_cost_month"
SAVINGS = "sensor.tankwise_reference_savings_{}"


async def _setup(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    **options: Any,
) -> Any:
    freezer.move_to(NOW)
    set_input_states(hass, temperature="55.0")
    entry.add_to_hass(hass)
    if options:
        hass.config_entries.async_update_entry(
            entry, options={**entry.options, **options}
        )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    await entry.runtime_data.async_set_mode(Mode.AUTO)
    await hass.async_block_till_done()
    return entry.runtime_data


def _run(
    coordinator: Any,
    start: datetime,
    minutes: int,
    *,
    energy: float = 0.0,
    from_surplus: bool = False,
    **readings: Any,
) -> datetime:
    """Advance the reference minute by minute with the given readings."""
    planner = coordinator.planner
    data = coordinator.data
    now = start
    for _ in range(minutes):
        now += MINUTE
        planner._update_reference(
            now,
            replace(data.readings, **{"price": 0.20, **readings}),
            data.tank,
            energy,
            from_surplus,
        )
    return now


async def _publish(hass: HomeAssistant, coordinator: Any) -> None:
    await coordinator.async_refresh()
    await hass.async_block_till_done()


async def test_entities_and_the_renamed_one(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    entity_registry_enabled_by_default: None,
) -> None:
    await _setup(hass, mock_entry, freezer)
    registry = er.async_get(hass)
    for key in ("cost_today", "cost_month"):
        assert hass.states.get(f"sensor.tankwise_reference_{key}") is not None
    for period in ("today", "month", "total"):
        entity_id = SAVINGS.format(period)
        state = hass.states.get(entity_id)
        assert state is not None
        assert float(state.state) == 0
        assert registry.async_get(entity_id).unique_id == (
            f"{mock_entry.entry_id}_reference_savings_{period}"
        )
    # The old "estimated savings" keeps its identity; only its name changed.
    old = registry.async_get("sensor.tankwise_estimated_savings_month")
    assert old is not None
    assert old.unique_id == f"{mock_entry.entry_id}_estimated_savings_month"
    assert old.translation_key == "estimated_savings_month"


async def test_the_thermostat_heats_at_any_price_and_the_saving_is_the_difference(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    coordinator = await _setup(hass, mock_entry, freezer)
    reference = coordinator.planner.reference
    start = reference.last_update or NOW
    # A long quiet time: the thermostat reheats its losses, the real heater
    # takes nothing.
    now = _run(coordinator, start, 20 * 60)
    total = reference.total
    assert total.reference_kwh > 0.4
    assert total.reference_cost == pytest.approx(total.reference_kwh * 0.20)
    assert total.real_kwh == 0
    assert total.savings == pytest.approx(total.reference_cost)
    # The real heater then takes more, and dearer: the saving goes down.
    before = total.savings
    _run(coordinator, now, 60, energy=0.025, price=0.40)
    assert reference.total.real_kwh == pytest.approx(1.5)
    assert reference.total.real_cost == pytest.approx(0.60)
    assert reference.total.savings < before - 0.5

    freezer.move_to(reference.last_update)
    await _publish(hass, coordinator)
    state = hass.states.get(SAVINGS.format("total"))
    assert float(state.state) == pytest.approx(reference.total.savings, abs=0.01)
    attributes = state.attributes
    assert attributes["reference_temperature"] == 60.0
    assert attributes["reference_hysteresis"] == 5.0
    assert attributes["real_kwh"] == pytest.approx(1.5, abs=0.01)
    assert attributes["reference_kwh"] > 0.4
    assert attributes["since"] is not None
    assert attributes["minutes_without_data"] == 0
    assert attributes["unserved_kwh"] == 0
    assert "percentage" in attributes


async def test_surplus_only_for_what_the_house_had(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    coordinator = await _setup(hass, mock_entry, freezer)
    reference = coordinator.planner.reference
    coordinator.planner.prices = None  # the surplus is worth nothing here
    start = reference.last_update or NOW
    # No export sensor: all bought.
    now = _run(coordinator, start, 20 * 60, export_power=None)
    bought = reference.total.reference_cost
    assert bought > 0
    # Exporting more than the element takes: all of it from the surplus.
    kwh = reference.total.reference_kwh
    _run(coordinator, now, 20 * 60, export_power=5000.0)
    assert reference.total.reference_kwh > kwh + 0.4
    assert reference.total.reference_cost == pytest.approx(bought)


async def test_the_options_set_the_thermostat(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    coordinator = await _setup(
        hass,
        mock_entry,
        freezer,
        **{
            CONF_REFERENCE_THERMOSTAT_TEMPERATURE: 50.0,
            CONF_REFERENCE_THERMOSTAT_HYSTERESIS: 10.0,
        },
    )
    reference = coordinator.planner.reference
    assert (reference.setpoint, reference.hysteresis) == (50.0, 10.0)
    assert reference.heater.mean == pytest.approx(50.0, abs=0.5)


async def test_away_and_restart(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    coordinator = await _setup(hass, mock_entry, freezer)
    planner = coordinator.planner
    start = planner.reference.last_update or NOW
    now = _run(coordinator, start, 20 * 60)
    counted = planner.reference.total.as_dict()
    # Away: both sides stand still, whatever the real heater takes.
    now = _run(coordinator, now, 10 * 60, energy=0.02, occupancy=False)
    assert planner.reference.total.as_dict() == counted

    # A restart: everything is kept, and the time it was off is a gap.
    stored = planner.as_dict()
    planner.restore(stored)
    assert planner.reference.total.as_dict() == counted
    _run(coordinator, now + timedelta(hours=2), 1)
    total = planner.reference.total
    assert total.gap_minutes == pytest.approx(121)
    assert total.reference_kwh == pytest.approx(counted["reference_kwh"])
