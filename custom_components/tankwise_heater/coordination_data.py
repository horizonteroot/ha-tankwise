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
from .model.reclose import HEATING_W, INITIAL_MARGIN

# The tank counts as full (the thermostat is about to cut, or has cut) within
# this many °C of its learned cut-off temperature.
FULL_MARGIN = 1.0
# After a cut-off the thermostat stays open until the water has cooled by its
# differential: this far below the cut-off it is taken as closed again. Learned
# from the recloses observed (model/reclose.py); this is the value until then.
# In between, only the element drawing power proves it.
RECLOSE_MARGIN = INITIAL_MARGIN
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


class ThermostatWatch:
    """The thermostat as last observed: open after a cut-off until it heats again.

    Not saved: after a start it is taken as closed until a cut-off is observed.
    """

    def __init__(self) -> None:
        self.cut_open = False
        self._seen: datetime | None = None
        self._watched = False

    def update(self, power: float | None, last_cutoff: datetime | None) -> bool:
        """Follow one reading; whether the element is heating now."""
        heating = power is not None and power > HEATING_W
        seen = self._seen
        new = last_cutoff is not None and (seen is None or last_cutoff > seen)
        if self._watched and new:
            self.cut_open = True
        elif heating:
            self.cut_open = False
        self._seen, self._watched = last_cutoff, True
        return heating and not self.cut_open


def accepts_heat(
    temperature: float | None,
    cutoff: float,
    *,
    heating: bool,
    cut_open: bool,
    margin: float = RECLOSE_MARGIN,
) -> bool | None:
    """Whether the tank takes heat if it is offered power now; None: not known.

    True while the element draws power, whatever the probe says. False within
    FULL_MARGIN of the cut-off, and after a cut-off was observed (`cut_open`: no
    heating seen since) until the water is ``margin`` below the cut-off:
    the thermostat is open, or may still be. Without a temperature it is not known.
    """
    if heating:
        return True
    if temperature is None:
        return None
    if tank_full(temperature, cutoff):
        return False
    return not (cut_open and temperature >= cutoff - margin)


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
    *,
    heater_power_w: float,
    full: bool,
    off: bool,
    wanted_w: float,
    accepts: bool | None = None,
) -> dict[str, Any]:
    """What the heater can take now and what the plan wants from the sun.

    `accepts_heat` and `heater_w` say the same about the tank alone, whatever
    TankWise's mode: whether it takes heat now (None: not known) and the
    learned power of its element.
    """
    maximum = 0.0 if full or off else max(heater_power_w, 0.0)
    return {
        "max_w": round(maximum),
        "wanted_w": round(min(max(wanted_w, 0.0), maximum)),
        "accepts_heat": accepts,
        "heater_w": round(max(heater_power_w, 0.0)),
    }


def capacity_changed(old: dict[str, Any], new: dict[str, Any]) -> bool:
    """A change of 50 W or more, or the heater becoming full or free again.

    Also when it starts or stops taking heat: SolarSplit acts on it at once.
    """
    return (
        (old.get("max_w") == 0) != (new.get("max_w") == 0)
        or old.get("accepts_heat") != new.get("accepts_heat")
        or abs((old.get("heater_w") or 0) - (new.get("heater_w") or 0)) >= 50
        or abs((old.get("max_w") or 0) - (new.get("max_w") or 0)) >= 50
        or abs((old.get("wanted_w") or 0) - (new.get("wanted_w") or 0)) >= 50
    )


def urgency(
    plan: Plan | None,
    risk_reasons: Iterable[str],
    priority: str,
    guardian_until: datetime | None = None,
) -> dict[str, Any]:
    """`critical` while the plan puts hot water at risk; `soon` while it needs sun.

    ``guardian_until``: the guardian heats for an appointment that starts
    then (the litres measured do not cover it): hot water is at risk for
    that appointment, whatever the plan says.
    """
    reasons = list(risk_reasons)
    critical = next((r for r in reasons if r in CRITICAL_REASONS), None)
    if critical is None and guardian_until is not None:
        return {
            "level": URGENCY_CRITICAL,
            "reason": CRITICAL_REASONS[0],
            "until": _iso(guardian_until),
        }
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


def grid_heating_plan(
    plan: Plan | None,
    guardian: tuple[datetime, datetime, float] | None = None,
) -> dict[str, Any]:
    """The periods the plan heats from the grid, with their mean power.

    ``guardian``: the heating the guardian asked for (start, end, W), which
    is grid heating too, though not in the plan.
    """
    slots = []
    if guardian is not None:
        start, end, power = guardian
        slots.append({"start": _iso(start), "end": _iso(end), "power_w": round(power)})
    if plan is None:
        return {"slots": slots}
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
