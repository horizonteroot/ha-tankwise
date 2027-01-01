"""Target temperature: what the tank is being heated to, or will be next.

One value for a dial: the temperature the heating in progress stops at, or
the one the next heating will reach, and who decided it:

* ``boost``: a boost is in progress; its target.
* ``plan``: the plan heats now, or its next heating is from the grid; the
  temperature the plan reaches when that heating ends. Without a plan, the
  target of the degraded rule.
* ``anti_legionella``: that heating is the one of the anti-legionella cycle;
  the target of the cycle.
* ``idle``: nothing is scheduled from the grid. The next heating expected is
  the solar surplus the plan counts on (with its time), and without any, the
  temperature the thermostat cuts at.

This module is pure Python and must not import Home Assistant.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from .control import DegradedTarget
from .optimizer import Plan, PlanSlot

SLOT = timedelta(minutes=15)
# Surplus below this in a slot is not a heating worth announcing (kWh).
MIN_SOLAR_KWH = 0.02
# The anti-legionella heating ends at most this long before the cycle is due.
LEGIONELLA_LEAD = timedelta(hours=1)
LEGIONELLA_TOLERANCE = 0.5  # °C below the target of the cycle


class TargetSource(StrEnum):
    """Who decides the target."""

    PLAN = "plan"
    BOOST = "boost"
    ANTI_LEGIONELLA = "anti_legionella"
    IDLE = "idle"


class HeatOrigin(StrEnum):
    """Where the energy of a heating comes from."""

    GRID = "grid"
    SOLAR = "solar"
    RESCUE = "rescue"
    BOOST = "boost"


@dataclass(frozen=True, slots=True)
class Target:
    """The target in force."""

    temperature: float | None
    source: TargetSource
    # Expected start (None: already started, or nothing expected) and end.
    start: datetime | None = None
    end: datetime | None = None
    origin: HeatOrigin | None = None
    energy_kwh: float | None = None


@dataclass(frozen=True, slots=True)
class HeatingRun:
    """A run of consecutive slots heating from the same origin."""

    start: datetime
    end: datetime
    origin: HeatOrigin
    energy_kwh: float
    temperature: float  # the highest the plan reaches with it


def _origin(slot: PlanSlot) -> HeatOrigin | None:
    if slot.grid_kwh > 0:
        return HeatOrigin.GRID
    if slot.solar_allowed and slot.solar_kwh >= MIN_SOLAR_KWH:
        return HeatOrigin.SOLAR
    return None


def heating_runs(plan: Plan) -> list[HeatingRun]:
    """Return the heatings of the plan, from the grid and from the surplus."""
    runs: list[HeatingRun] = []
    slots = plan.slots
    index = 0
    while index < len(slots):
        origin = _origin(slots[index])
        if origin is None:
            index += 1
            continue
        last = index
        while last + 1 < len(slots) and _origin(slots[last + 1]) is origin:
            last += 1
        run = slots[index : last + 1]
        # Temperatures are at the start of each slot: what the run reaches
        # is seen from its second slot to the slot after it.
        reached = [slot.temperature for slot in slots[index + 1 : last + 2]]
        grid = origin is HeatOrigin.GRID
        runs.append(
            HeatingRun(
                start=run[0].start,
                end=run[-1].start + SLOT,
                origin=HeatOrigin.RESCUE
                if grid and any(slot.rescue for slot in run)
                else origin,
                energy_kwh=sum(
                    slot.grid_kwh if grid else slot.solar_kwh for slot in run
                ),
                temperature=max(reached or [run[-1].temperature]),
            )
        )
        index = last + 1
    return runs


def current_target(
    now: datetime,
    *,
    plan: Plan | None,
    cutoff_temperature: float,
    max_temperature: float,
    boost_target: float | None = None,
    boost_end: datetime | None = None,
    degraded: DegradedTarget | None = None,
) -> Target:
    """Return the target in force at ``now``.

    ``boost_target``: the target of the boost in progress (None: no boost).
    ``degraded``: what the degraded rule wants, while there is no plan.
    """
    ceiling = min(cutoff_temperature, max_temperature)
    if boost_target is not None:
        return Target(
            temperature=min(boost_target, max_temperature),
            source=TargetSource.BOOST,
            end=boost_end,
            origin=HeatOrigin.BOOST,
        )
    if plan is None:
        if degraded is not None and degraded.target is not None:
            start = degraded.start
            return Target(
                temperature=min(degraded.target, ceiling),
                source=TargetSource.PLAN,
                start=start if start is not None and start > now else None,
                end=degraded.due,
                origin=HeatOrigin.GRID,
            )
        return Target(temperature=ceiling, source=TargetSource.IDLE)
    run = next((item for item in heating_runs(plan) if item.end > now), None)
    if run is None:
        return Target(temperature=ceiling, source=TargetSource.IDLE)
    started = run.start <= now
    temperature = min(run.temperature, max_temperature)
    source = TargetSource.PLAN
    if run.origin is HeatOrigin.SOLAR and not started:
        # Nothing scheduled: the surplus the plan expects comes next.
        source = TargetSource.IDLE
    elif (legionella := plan.legionella) is not None:
        due, target, _reached = legionella
        if (
            run.start <= due <= run.end + LEGIONELLA_LEAD
            and run.temperature >= target - LEGIONELLA_TOLERANCE
        ):
            source = TargetSource.ANTI_LEGIONELLA
            temperature = min(target, max_temperature)
    return Target(
        temperature=temperature,
        source=source,
        start=None if started else run.start,
        end=run.end,
        origin=run.origin,
        energy_kwh=run.energy_kwh,
    )
