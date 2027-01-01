"""0.34.0: the history and the statistics stay under the same entity IDs.

The recorder keeps the states and the long-term statistics by entity ID, not
by integration. The entities recovered from the copy of 0.33.5 get the entity
IDs they had, so what the new domain records carries on in the same series.
Here the recorder is the real one of the tests, with its database.
"""

from __future__ import annotations

from datetime import timedelta
import json
from pathlib import Path
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.recorder import get_instance, history
from homeassistant.components.recorder.models import (
    StatisticData,
    StatisticMeanType,
    StatisticMetaData,
)
from homeassistant.components.recorder.statistics import (
    async_import_statistics,
    list_statistic_ids,
    statistics_during_period,
)
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant.common import async_fire_time_changed, async_mock_service
from pytest_homeassistant.components.recorder.common import (
    async_wait_recording_done,
)

from custom_components.tankwise_heater.const import DOMAIN, TRANSFER_STORAGE_KEY

from .conftest import EXPORT_POWER, INJECTION, PRICE, set_input_states

FIXTURES = Path(__file__).parents[1] / "fixtures" / "transfer_0_33_5"
# Renamed by the user in 0.33.5, and one that kept the name TankWise gave it.
COST = "sensor.hot_water_cost_today"
MONTH = "sensor.tankwise_cost_month"
ATTRIBUTES = {
    "unit_of_measurement": "EUR",
    "device_class": "monetary",
    "state_class": "total",
}


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(
    recorder_mock: Any, enable_custom_integrations: None
) -> None:
    """The recorder must be set up before Home Assistant in these tests."""


def _prices() -> dict[str, Any]:
    attributes = {f"price_{hour:02d}h": 0.20 for hour in range(24)}
    attributes["unit_of_measurement"] = "€/kWh"
    return attributes


async def test_history_and_statistics_stay_under_the_same_entity_id(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
) -> None:
    now = dt_util.parse_datetime("2026-11-18T09:12:00+00:00")
    start = now - timedelta(hours=3)

    # What the TankWise of the former domain recorded: states of its two
    # entities, and long-term statistics of one of them.
    freezer.move_to(start)
    hass.states.async_set(COST, "0.05", ATTRIBUTES)
    hass.states.async_set(MONTH, "0.05", ATTRIBUTES)
    await async_wait_recording_done(hass)
    freezer.move_to(start + timedelta(hours=1))
    hass.states.async_set(COST, "0.125", ATTRIBUTES)
    hass.states.async_set(MONTH, "0.125", ATTRIBUTES)
    await async_wait_recording_done(hass)
    hours = [start.replace(minute=0) + timedelta(hours=index) for index in range(2)]
    async_import_statistics(
        hass,
        StatisticMetaData(
            has_sum=True,
            mean_type=StatisticMeanType.NONE,
            name=None,
            source="recorder",
            statistic_id=MONTH,
            unit_class=None,
            unit_of_measurement="EUR",
        ),
        [
            StatisticData(start=hours[0], state=0.05, sum=0.05),
            StatisticData(start=hours[1], state=0.125, sum=0.125),
        ],
    )
    # It was deleted: its entities are gone from the state machine.
    freezer.move_to(now - timedelta(minutes=6))
    hass.states.async_remove(COST)
    hass.states.async_remove(MONTH)
    await async_wait_recording_done(hass)

    # TankWise 0.34.0 is added and recovers the copy.
    freezer.move_to(now)
    await hass.config.async_set_time_zone("Europe/Berlin")
    set_input_states(hass, temperature="49.0", energy="124.4")
    hass.states.async_set(PRICE, "0.20", _prices())
    hass.states.async_set(INJECTION, "0.05", _prices())
    hass.states.async_set(EXPORT_POWER, "0", {"unit_of_measurement": "W"})
    for service in ("turn_on", "turn_off"):
        async_mock_service(hass, "switch", service)
    hass_storage[TRANSFER_STORAGE_KEY] = json.loads(
        (FIXTURES / "transfer.json").read_text(encoding="utf-8")
    )
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {"next_step_id": "recover_copy"}
    )
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    await hass.async_block_till_done()
    entry = result["result"]
    assert entry.state is ConfigEntryState.LOADED
    # The area and the label of the copy do not exist in this house any more:
    # they are dropped, and the rest of the recovery goes on.
    registry = er.async_get(hass)
    assert registry.async_get("sensor.boiler_energy").area_id is None
    assert registry.async_get("sensor.boiler_energy").labels == set()
    assert registry.async_get("sensor.boiler_energy").name == "Boiler energy"
    for entity_id in (COST, MONTH):
        assert registry.async_get(entity_id).platform == DOMAIN
        assert float(hass.states.get(entity_id).state) == pytest.approx(0.125)

    # It heats 0.5 kWh more from the grid: the counters move on.
    set_input_states(
        hass, temperature="51.0", energy="124.9", power="1500", manual="on"
    )
    hass.states.async_set(PRICE, "0.20", _prices())
    freezer.tick(timedelta(seconds=60))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert float(hass.states.get(COST).state) == pytest.approx(0.225)
    await async_wait_recording_done(hass)

    # One series per entity ID: what the former domain recorded, the gap
    # while there was no TankWise, and what the new domain records.
    recorded = await get_instance(hass).async_add_executor_job(
        lambda: history.get_significant_states(
            hass,
            start - timedelta(minutes=1),
            dt_util.utcnow() + timedelta(minutes=1),
            entity_ids=[COST, MONTH],
            significant_changes_only=False,
        )
    )
    for entity_id in (COST, MONTH):
        values = [state.state for state in recorded[entity_id]]
        gaps = ("", "unknown", "unavailable")  # while there was no TankWise
        numbers = [float(value) for value in values if value not in gaps]
        assert numbers[:2] == [0.05, 0.125], entity_id
        assert numbers[-1] == pytest.approx(0.225), entity_id
        assert len(numbers) >= 4, entity_id

    # The long-term statistics are still there, under the same ID, once.
    statistic_ids = await get_instance(hass).async_add_executor_job(
        lambda: list_statistic_ids(hass, statistic_ids={MONTH})
    )
    assert [item["statistic_id"] for item in statistic_ids] == [MONTH]
    rows = await get_instance(hass).async_add_executor_job(
        lambda: statistics_during_period(
            hass, hours[0], None, {MONTH}, "hour", None, {"state", "sum"}
        )
    )
    assert [(row["state"], row["sum"]) for row in rows[MONTH][:2]] == [
        (0.05, 0.05),
        (0.125, 0.125),
    ]
