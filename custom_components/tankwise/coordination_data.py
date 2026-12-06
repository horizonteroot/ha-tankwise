"""TankWise's data messages for SolarSplit (phase 3 of docs/coordination-protocol.md).

Pure functions from the plan and the tank to the payloads of the messages. The
coordinator publishes them through :class:`.coordination.Coordination`, which only
sends them in a cooperative session and when SolarSplit announced them.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import Any

from homeassistant.util import dt as dt_util

from .coordination import URGENCY_CRITICAL, URGENCY_NONE, URGENCY_SOON
from .model.optimizer import Plan

# The tank counts as full (the thermostat is about to cut, or has cut) within
# this many °C of its learned cut-off temperature.
FULL_MARGIN = 1.0
# Grid heating that one kWh of sun at an hour can replace: the plan's grid
# heating of the next hours, at most this far ahead.
SOLAR_VALUE_HORIZON = timedelta(hours=24)
# Reasons of the plan that put hot water at risk and ask the sun first. The
# controller's own reasons (the regulator or the probe unavailable) are not
# helped by the sun.
CRITICAL_REASONS = ("appointments", "demand", "solar_priority")
REASON_SOLAR_NEEDED = "solar_needed"
PRIORITY_HIGH = "high"


def _iso(moment: datetime) -> str:
    return dt_util.as_local(moment).isoformat()


def _hour(moment: datetime) -> datetime:
    return dt_util.as_local(moment).replace(minute=0, second=0, microsecond=0)


def tank_full(temperature: float | None, cutoff: float) -> bool:
    """Whether the tank cannot take more now."""
    return temperature is not None and temperature >= cutoff - FULL_MARGIN


def heater_need(
    now: datetime,
    plan: Plan | None,
    *,
    temperature: float | None,
    cutoff: float,
    floor_temperature: float,
    heat_capacity: float,
) -> dict[str, Any]:
    """Energy the tank needs before the next appointment block, and its target.

    Without a block ahead in the plan the target is the useful floor (the reserve
    check) and there is no deadline.
    """
    block = None
    if plan is not None:
        block = next((item for item in plan.blocks if item.start >= now), None)
    target = floor_temperature if block is None else block.required_temperature
    target = min(target, cutoff)
    energy = 0.0
    if temperature is not None:
        energy = max(heat_capacity * (target - temperature), 0.0)
    return {
        "energy_kwh": round(energy, 2),
        "deadline": None if block is None else _iso(block.start),
        "target_temperature": round(target, 1),
        "tank_temperature": None if temperature is None else round(temperature, 1),
        "full": tank_full(temperature, cutoff),
    }


def heater_need_changed(old: dict[str, Any], new: dict[str, Any]) -> bool:
    """A change worth sending: not the tank temperature drifting by tenths."""
    return (
        old.get("deadline") != new.get("deadline")
        or old.get("full") != new.get("full")
        or abs((old.get("energy_kwh") or 0) - (new.get("energy_kwh") or 0)) >= 0.1
        or abs(
            (old.get("target_temperature") or 0) - (new.get("target_temperature") or 0)
        )
        >= 0.5
    )


def capacity_now(
    *, heater_power_w: float, full: bool, off: bool, wanted_w: float
) -> dict[str, Any]:
    """What the heater can take now and what the plan wants from the sun."""
    maximum = 0.0 if full or off else max(heater_power_w, 0.0)
    return {
        "max_w": round(maximum),
        "wanted_w": round(min(max(wanted_w, 0.0), maximum)),
    }


def capacity_changed(old: dict[str, Any], new: dict[str, Any]) -> bool:
    """A change of 50 W or more, or the heater becoming full or free again."""
    return (
        (old.get("max_w") == 0) != (new.get("max_w") == 0)
        or abs((old.get("max_w") or 0) - (new.get("max_w") or 0)) >= 50
        or abs((old.get("wanted_w") or 0) - (new.get("wanted_w") or 0)) >= 50
    )


def urgency(
    plan: Plan | None, risk_reasons: Iterable[str], priority: str
) -> dict[str, Any]:
    """`critical` while the plan puts hot water at risk; `soon` while it needs sun."""
    reasons = list(risk_reasons)
    critical = next((r for r in reasons if r in CRITICAL_REASONS), None)
    if critical is not None:
        risks = plan.risks() if plan is not None else []
        return {
            "level": URGENCY_CRITICAL,
            "reason": critical,
            "until": _iso(risks[-1].end) if risks else None,
        }
    if priority == PRIORITY_HIGH:
        return {"level": URGENCY_SOON, "reason": REASON_SOLAR_NEEDED, "until": None}
    return {"level": URGENCY_NONE, "reason": None, "until": None}


def solar_value(plan: Plan | None, *, cutoff: float) -> dict[str, Any]:
    """€ one kWh of sun into the heater saves, per local hour of the plan.

    An estimate: the mean price of the grid heating the plan buys in the next
    hours (up to SOLAR_VALUE_HORIZON). 0 in an hour where the plan lets the
    surplus go, where the tank is full, or with no grid heating after it.
    """
    if plan is None or not plan.slots:
        return {"hours": {}}
    hours: dict[datetime, list] = {}
    for slot in plan.slots:
        hours.setdefault(_hour(slot.start), []).append(slot)
    values: dict[str, float] = {}
    for hour, slots in hours.items():
        room = any(
            slot.solar_allowed and not tank_full(slot.temperature, cutoff)
            for slot in slots
        )
        value = 0.0
        if room:
            end = hour + timedelta(hours=1)
            later = [
                slot
                for slot in plan.slots
                if end <= slot.start < end + SOLAR_VALUE_HORIZON and slot.grid_kwh > 0
            ]
            kwh = sum(slot.grid_kwh for slot in later)
            if kwh > 0:
                value = sum(slot.cost for slot in later) / kwh
        values[_iso(hour)] = round(value, 4)
    return {"hours": values}


def grid_heating_plan(plan: Plan | None) -> dict[str, Any]:
    """The periods the plan heats from the grid, with their mean power."""
    if plan is None:
        return {"slots": []}
    slots = []
    for run in plan.heatings():
        hours = (run.end - run.start).total_seconds() / 3600
        slots.append(
            {
                "start": _iso(run.start),
                "end": _iso(run.end),
                "power_w": round(run.energy_kwh / hours * 1000) if hours > 0 else 0,
            }
        )
    return {"slots": slots}


def values_changed(threshold: float):
    """Change test for a payload of {key: number} maps: a key or a value moves."""

    def changed(old: dict[str, Any], new: dict[str, Any]) -> bool:
        for field in set(old) | set(new):
            a, b = old.get(field), new.get(field)
            if isinstance(a, dict) and isinstance(b, dict):
                if set(a) != set(b) or any(
                    abs(float(a[k] or 0) - float(b[k] or 0)) >= threshold for k in a
                ):
                    return True
            elif a != b:
                return True
        return False

    return changed
