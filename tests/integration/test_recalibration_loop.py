"""Recalibration in a closed loop: the real planner and controller, a simulated tank.

Two and a half days, minute by minute: the tank probe is lost for forty
minutes (the model is left uncertain by the gap), twelve hours later the
recalibration is needed and from then on the planner chooses a time, the
plan fills the tank for it and the controller heats to the cut-off of a
simulated thermostat. With and without sun, a low and a normal demand, and
starting in each quarter of the hour.

Every case must end with an attempt that reached the cut-off, or with a
clear reason not to try (too expensive), with one attempt a day at most and
never over the cost limit.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant.common import (
    MockConfigEntry,
    MockModule,
    mock_integration,
    mock_platform,
)

from custom_components.tankwise_heater.const import (
    CONF_APPOINTMENTS,
    CONF_CUTOFF_CALIBRATION_DAYS,
    CONF_CUTOFF_TEMPERATURE,
    CONF_ENERGY_SENSOR,
    CONF_EXPORT_POWER_SENSOR,
    CONF_INJECTION_PRICE_SENSOR,
    CONF_RECALIBRATION_MAX_COST,
    CONF_SOLAR_FORECAST_ENTRIES,
    CONFIG_ENTRY_MINOR_VERSION,
    CONFIG_ENTRY_VERSION,
    DEFAULT_PARAMETERS,
    DOMAIN,
)
from custom_components.tankwise_heater.model.planning import Mode
from custom_components.tankwise_heater.model.recalibration import (
    REASON_DATA_GAP,
    Result,
    Status,
)

from .conftest import (
    ENERGY,
    EXPORT_POWER,
    INJECTION,
    MANUAL,
    POWER,
    PRICE,
    REQUIRED_INPUT,
    TEMPERATURE,
    set_input_states,
)

TZ = "Europe/Berlin"
DAY0 = "2026-11-16"  # a Monday
HOURS = 62  # the gap, twelve hours uncertain and two days more
LIMIT = 0.40
# A winter night of an hourly tariff, rounded (€/kWh): cheapest from 5 to 6.
NIGHT = (0.17, 0.16, 0.15, 0.14, 0.14, 0.13, 0.17, 0.21, 0.25, 0.24, 0.23, 0.22)
DAYTIME = (0.21, 0.21, 0.20, 0.21, 0.23, 0.26, 0.31, 0.31, 0.30, 0.28, 0.23, 0.19)
BUY = NIGHT + DAYTIME
SELL = 0.05
# The simulated water heater.
VOLUME = 100.0
ELEMENT_W = 1500.0
UA_W_PER_K = 1.5
ROOM = 18.0
MAINS = 14.0
CUTOFF = 61.0  # the cut-off of the options: what the model takes as full
CUT = 63.0  # the thermostat really opens here, and closes 4 °C below
KWH_PER_K = VOLUME * 4186 / 3.6e6
EVENING = {
    "id": "e5f6a7b8",
    "name": "Evening",
    "time": "20:00",
    "days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
    "liters": 40.0,
    "enabled": True,
    "duration": 120,
}
# Local hour -> kWh drawn in that hour, one minute after it starts.
DEMAND = {
    "low": {20: 0.4},
    "normal": {7: 1.2, 20: 2.4},
}
# Surplus the house has for the element at each local hour of a sunny day (W).
SUN = {10: 600.0, 11: 1600.0, 12: 1800.0, 13: 1800.0, 14: 1600.0, 15: 600.0}


def _price_attributes(tomorrow: bool) -> dict[str, Any]:
    attributes: dict[str, Any] = {"unit_of_measurement": "€/kWh"}
    attributes |= {f"price_{hour:02d}h": price for hour, price in enumerate(BUY)}
    if tomorrow:
        attributes |= {
            f"price_next_day_{hour:02d}h": price for hour, price in enumerate(BUY)
        }
    return attributes


@dataclass
class Tank:
    """A mixed tank with a thermostat, behind a diverter with a manual mode."""

    temperature: float = 48.0
    closed: bool = True
    energy_kwh: float = 100.0
    power_w: float = 0.0
    cuts: list[datetime] = field(default_factory=list)

    def minute(
        self, now: datetime, *, manual: bool, sun_w: float, draw: float
    ) -> float:
        """Advance a minute; return what is left of the surplus (W)."""
        if self.closed and self.temperature >= CUT:
            self.closed = False
            self.cuts.append(now)
        elif not self.closed and self.temperature <= CUT - 4.0:
            self.closed = True
        asked = ELEMENT_W if manual else min(ELEMENT_W, sun_w)
        self.power_w = asked if self.closed else 0.0
        loss_w = UA_W_PER_K * (self.temperature - ROOM)
        self.temperature += (self.power_w - loss_w) / 1000 / 60 / KWH_PER_K
        self.temperature -= draw / KWH_PER_K
        self.temperature = max(self.temperature, MAINS)
        self.energy_kwh += self.power_w / 1000 / 60
        return max(0.0, sun_w - (0.0 if manual else self.power_w))


@pytest.fixture
async def forecast_entry(hass: HomeAssistant) -> str:
    """An integration with a solar forecast: the sun of ``SUN`` every day."""

    async def _get(_hass: HomeAssistant, _entry_id: str) -> dict[str, Any]:
        today = dt_util.now().date()
        hours: dict[str, float] = {}
        for offset in range(3):
            day = today + timedelta(days=offset)
            for hour, watts in SUN.items():
                # Wh of the hour ending at each timestamp, the house's own
                # consumption (about 300 W) on top of the surplus.
                stamp = dt_util.as_local(
                    datetime(day.year, day.month, day.day, hour + 1)
                ).isoformat()
                hours[stamp] = watts + 300.0
        return {"wh_hours": hours}

    mock_integration(hass, MockModule("forecast_solar"))
    mock_platform(
        hass, "forecast_solar.energy", SimpleNamespace(async_get_solar_forecast=_get)
    )
    entry = MockConfigEntry(domain="forecast_solar", entry_id="roof", title="Roof")
    entry.add_to_hass(hass)
    entry.mock_state(hass, ConfigEntryState.LOADED)
    return "roof"


def _entry(sunny: bool, forecast: str) -> MockConfigEntry:
    options = {
        **DEFAULT_PARAMETERS,
        CONF_ENERGY_SENSOR: ENERGY,
        CONF_INJECTION_PRICE_SENSOR: INJECTION,
        CONF_EXPORT_POWER_SENSOR: EXPORT_POWER,
        CONF_RECALIBRATION_MAX_COST: LIMIT,
        CONF_CUTOFF_TEMPERATURE: CUTOFF,
        # Only the gap asks for it: not the days without a cut-off.
        CONF_CUTOFF_CALIBRATION_DAYS: 0,
        CONF_APPOINTMENTS: [EVENING],
    }
    if sunny:
        options[CONF_SOLAR_FORECAST_ENTRIES] = [forecast]
    return MockConfigEntry(
        domain=DOMAIN,
        title="Water heater",
        unique_id=TEMPERATURE,
        version=CONFIG_ENTRY_VERSION,
        minor_version=CONFIG_ENTRY_MINOR_VERSION,
        data=dict(REQUIRED_INPUT),
        options=options,
    )


@dataclass
class Outcome:
    """What one case did, for the assertions and the report."""

    case: str
    reason: str | None = None
    chosen: list[tuple[datetime, str, float]] = field(default_factory=list)
    attempts: list[dict[str, Any]] = field(default_factory=list)
    statuses: list[str] = field(default_factory=list)
    calibrated: datetime | None = None
    cuts: list[datetime] = field(default_factory=list)


async def _loop(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    forecast: str,
    *,
    sunny: bool,
    demand: str,
    quarter: int,
) -> Outcome:
    await hass.config.async_set_time_zone(TZ)
    freezer.move_to(f"{DAY0} 17:{quarter:02d}:00+01:00")
    tank = Tank()
    set_input_states(hass, temperature=f"{tank.temperature:.2f}", energy="100.0")
    hass.states.async_set(PRICE, f"{BUY[17]}", _price_attributes(False))
    hass.states.async_set(INJECTION, f"{SELL}", {"unit_of_measurement": "€/kWh"})
    hass.states.async_set(EXPORT_POWER, "0", {"unit_of_measurement": "W"})
    entry = _entry(sunny, forecast)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    async def _switch(call: ServiceCall) -> None:
        """The diverter obeys: its manual mode switch follows the order."""
        entities = call.data["entity_id"]
        for entity_id in [entities] if isinstance(entities, str) else entities:
            hass.states.async_set(entity_id, call.service.removeprefix("turn_"))

    for name in ("turn_on", "turn_off"):
        hass.services.async_register("switch", name, _switch)
    coordinator = entry.runtime_data
    # Only the loop below moves the clock and refreshes.
    coordinator.update_interval = None
    coordinator._unschedule_refresh()
    await coordinator.async_set_mode(Mode.AUTO)
    await hass.async_block_till_done()
    # The weekly anti-legionella cycle was done yesterday: none is due here.
    coordinator.planner.legionella.last_cycle = dt_util.utcnow() - timedelta(days=1)
    state = coordinator.controller.recalibration
    outcome = Outcome(f"{'sun' if sunny else 'no sun'}, {demand}, :{quarter:02d}")
    start = dt_util.utcnow()
    attributes = {
        "unit_of_measurement": "°C",
        "device_class": "temperature",
    }
    seen: set[str] = set()
    for minute in range(1, HOURS * 60 + 1):
        freezer.tick(timedelta(minutes=1))
        now = dt_util.utcnow()
        local = dt_util.as_local(now)
        draw = DEMAND[demand].get(local.hour, 0.0) if local.minute == 1 else 0.0
        sun_w = SUN.get(local.hour, 0.0) if sunny else 0.0
        manual = hass.states.get(MANUAL).state == "on"
        left = tank.minute(now, manual=manual, sun_w=sun_w, draw=draw)
        # The probe is lost for forty minutes soon after the start.
        lost = 10 <= minute < 50
        hass.states.async_set(
            TEMPERATURE,
            "unavailable" if lost else f"{tank.temperature:.2f}",
            attributes,
            force_update=True,
        )
        power = hass.states.get(POWER).attributes
        hass.states.async_set(POWER, f"{tank.power_w:.0f}", power)
        energy = hass.states.get(ENERGY).attributes
        hass.states.async_set(ENERGY, f"{tank.energy_kwh:.4f}", energy)
        hass.states.async_set(EXPORT_POWER, f"{left:.0f}", {"unit_of_measurement": "W"})
        if local.minute == 0 or minute == 1:
            # The price of the hour; tomorrow's prices arrive at 20:15.
            known = local.hour > 20
            hass.states.async_set(PRICE, f"{BUY[local.hour]}", _price_attributes(known))
        elif (local.hour, local.minute) == (20, 15):
            hass.states.async_set(PRICE, f"{BUY[20]}", _price_attributes(True))
        await coordinator.async_refresh()
        await hass.async_block_till_done()

        outcome.reason = state.reason or outcome.reason
        if not outcome.statuses or outcome.statuses[-1] != state.status.value:
            outcome.statuses.append(state.status.value)
        if state.status is Status.PLANNED and state.planned is not None:
            entry_ = (state.planned, state.source or "", state.estimated_cost or 0.0)
            if not outcome.chosen or outcome.chosen[-1][:2] != entry_[:2]:
                outcome.chosen.append(entry_)
        last = state.last
        if last is not None and last.started.isoformat() not in seen:
            seen.add(last.started.isoformat())
            outcome.attempts.append(
                {**last.as_dict(), "day": dt_util.as_local(last.started).date()}
            )
        tank_state = coordinator.data.tank
        if (
            outcome.calibrated is None
            and outcome.attempts
            and tank_state.status.value == "calibrated"
        ):
            outcome.calibrated = now
        assert now - start == timedelta(minutes=minute)
    outcome.cuts = tank.cuts
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    return outcome


def _row(outcome: Outcome) -> dict[str, Any]:
    def clock(moment: datetime | str | None) -> str | None:
        if moment is None:
            return None
        if isinstance(moment, str):
            moment = datetime.fromisoformat(moment)
        return dt_util.as_local(moment).strftime("%a %H:%M")

    done = [item for item in outcome.attempts if item["result"] == "cutoff"]
    attempt = (done or outcome.attempts or [None])[-1]
    chosen = outcome.chosen
    if attempt is not None:
        before = [
            item
            for item in chosen
            if item[0] <= datetime.fromisoformat(attempt["started"])
        ]
        chosen = before or chosen
    return {
        "case": outcome.case,
        "reason": outcome.reason,
        "chosen": clock(chosen[-1][0]) if chosen else None,
        "source": chosen[-1][1] if chosen else None,
        "estimated": round(chosen[-1][2], 3) if chosen else None,
        "times_chosen": len(outcome.chosen),
        "started": clock(attempt["started"]) if attempt else None,
        "result": attempt["result"] if attempt else outcome.statuses[-1],
        "fill_cost": attempt["fill_cost"] if attempt else None,
        "stretch_cost": attempt["cost"] if attempt else None,
        "total_cost": attempt["total_cost"] if attempt else None,
        "attempts": len(outcome.attempts),
        "statuses": outcome.statuses,
    }


# Every case takes some twenty seconds. By default the four quarters of the
# case that needs a time of its own (no sun, low demand) and one quarter of
# each of the others; all sixteen with TANKWISE_FULL_LOOP=1.
FULL = bool(os.environ.get("TANKWISE_FULL_LOOP"))
ALWAYS = {(False, "low", 0), (False, "low", 15), (False, "low", 30), (False, "low", 45)}
ALWAYS |= {(False, "normal", 30), (True, "low", 45), (True, "normal", 15)}
CASES = [
    pytest.param(
        sunny,
        demand,
        quarter,
        marks=pytest.mark.skipif(
            not FULL and (sunny, demand, quarter) not in ALWAYS,
            reason="set TANKWISE_FULL_LOOP=1 for the sixteen cases",
        ),
    )
    for sunny in (False, True)
    for demand in ("low", "normal")
    for quarter in (0, 15, 30, 45)
]


@pytest.mark.parametrize(("sunny", "demand", "quarter"), CASES)
async def test_closed_loop(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    forecast_entry: str,
    sunny: bool,
    demand: str,
    quarter: int,
) -> None:
    outcome = await _loop(
        hass, freezer, forecast_entry, sunny=sunny, demand=demand, quarter=quarter
    )
    row = _row(outcome)
    if folder := os.environ.get("TANKWISE_LOOP_REPORT"):
        path = Path(folder) / f"{int(sunny)}-{demand}-{quarter:02d}.json"
        path.write_text(json.dumps(row), encoding="utf-8")
    # The gap left the model uncertain, and half a day later it was needed.
    assert outcome.reason == REASON_DATA_GAP, row
    # One attempt a day at most, none over the limit.
    days = [item["day"] for item in outcome.attempts]
    assert len(days) == len(set(days)), row
    for attempt in outcome.attempts:
        assert attempt["total_cost"] <= LIMIT + 0.02, row
    done = [item for item in outcome.attempts if item["result"] == Result.CUTOFF.value]
    if done:
        # The thermostat cut for it (with the sun filling the tank, minutes
        # before the model sees it) and the model is calibrated again.
        started = datetime.fromisoformat(done[-1]["started"]) - timedelta(minutes=30)
        ended = datetime.fromisoformat(done[-1]["ended"])
        assert any(started <= cut <= ended for cut in outcome.cuts), row
        assert outcome.calibrated is not None, row
        assert outcome.statuses[-1] == Status.NOT_NEEDED.value, row
    else:
        # Or a clear reason not to try, and nothing was heated for it.
        assert outcome.statuses[-1] == Status.TOO_EXPENSIVE.value, row
        assert not outcome.attempts, row
