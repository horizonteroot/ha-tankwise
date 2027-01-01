"""Invalidating hot water meter data, and the repair issue of a failing meter."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.tankwise_heater.const import (
    CONF_HOT_WATER_VOLUME_SENSOR,
    DOMAIN,
    ISSUE_FLOW_METER_SUSPECT,
)
from custom_components.tankwise_heater.model.demand import DayObservation
from custom_components.tankwise_heater.model.meter_check import Check

from .conftest import OCCUPANCY, set_input_states

METER = "sensor.hot_water_meter_total"
NOW = datetime(2026, 11, 30, 12, 0, tzinfo=dt_util.UTC)


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await hass.config.async_set_time_zone("Europe/Berlin")
    set_input_states(hass, temperature="60.0")
    hass.states.async_set(OCCUPANCY, "on")
    hass.states.async_set(METER, "1000", {"unit_of_measurement": "L"})
    entry.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        entry, options={**entry.options, CONF_HOT_WATER_VOLUME_SENSOR: METER}
    )
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def test_invalidate_flow_data(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
) -> None:
    """Local times without a zone; the days touched are forgotten and saved."""
    freezer.move_to(NOW)
    await _setup(hass, mock_entry)
    coordinator = mock_entry.runtime_data
    for offset in range(5):
        day = date(2026, 11, 25) + timedelta(days=offset)
        coordinator.demand._observations[day] = DayObservation(day, (0.0,) * 96, True)

    response = await hass.services.async_call(
        DOMAIN,
        "invalidate_flow_data",
        {"start": "2026-11-28 22:00:00", "end": "2026-11-29 14:22:00"},
        blocking=True,
        return_response=True,
    )
    [result] = response["results"]
    assert result["config_entry_id"] == mock_entry.entry_id
    assert result["days_forgotten"] == ["2026-11-28", "2026-11-29"]
    zone = dt_util.get_time_zone("Europe/Berlin")
    start = datetime(2026, 11, 28, 22, 0, tzinfo=zone)
    end = datetime(2026, 11, 29, 14, 22, tzinfo=zone)
    assert coordinator.model.meter_invalid == [(start, end)]
    assert [obs.day for obs in coordinator.demand.observations] == [
        date(2026, 11, 25),
        date(2026, 11, 26),
        date(2026, 11, 27),
    ]
    await hass.async_block_till_done()
    stored = hass_storage[f"{DOMAIN}.{mock_entry.entry_id}"]["data"]
    assert len(stored["tank"]["meter_invalid"]) == 1

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(
            DOMAIN,
            "invalidate_flow_data",
            {"start": "2026-11-29 14:22:00", "end": "2026-11-28 22:00:00"},
            blocking=True,
        )


async def test_suspect_meter_raises_a_repair_issue(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    freezer.move_to(NOW)
    await _setup(hass, mock_entry)
    coordinator = mock_entry.runtime_data
    issue = f"{ISSUE_FLOW_METER_SUSPECT}_{mock_entry.entry_id}"
    registry = ir.async_get(hass)
    assert registry.async_get_issue(DOMAIN, issue) is None

    check = coordinator.model.meter_check
    check.checks = [Check(NOW, "sheath", 30.0, 6.0, "suspect")] * 2
    check.suspect_since = NOW
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    found = registry.async_get_issue(DOMAIN, issue)
    assert found is not None
    assert found.translation_placeholders["counted"] == "6"
    assert found.translation_placeholders["expected"] == "30"

    # Invalidating the data clears the suspicion and the issue.
    await hass.services.async_call(
        DOMAIN,
        "invalidate_flow_data",
        {"start": NOW - timedelta(hours=10), "end": NOW},
        blocking=True,
    )
    assert not coordinator.model.meter_check.suspect
    assert registry.async_get_issue(DOMAIN, issue) is None
