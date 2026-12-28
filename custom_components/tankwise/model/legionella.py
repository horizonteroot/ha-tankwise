"""Anti-legionella cycle: at least once a week, 60 °C or more for an hour.

The tracker watches the tank probe (the real reading, never the model): any
period at or above 60 °C for an hour is a cycle, wherever the energy came
from (solar surplus, a grid heating, a boost). The last cycle follows that
period to its end, so a sunny afternoon at 60 °C or more for five hours
counts from its last minute. A restart does not break a period: the state is
saved, and a gap of the readings up to :data:`MAX_GAP` with the tank still
hot afterwards keeps it going.

When the next deadline (last cycle + 7 days) comes close, the plan gets a
target temperature, preferably at the end of an hour with expected surplus
before the deadline; from the grid only when no sun is expected before it.

With the home away the weekly cycle makes no sense: nobody uses the water,
and what protects is a cycle right before it is used again. The policy while
away is an option (:class:`AwayPolicy`): no cycles (the tracker still counts
the ones the sun does), cycles only in sunny hours, or as with the home
occupied; never from the grid, which the plan does not use while away. When
somebody is back and the last cycle is older than a week, a return cycle is
planned as soon as possible and before the first appointment
(:func:`choose_return_time`), with the grid allowed.

This module is pure Python and must not import Home Assistant.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
import math
from typing import Any

CYCLE_TEMPERATURE = 60.0
CYCLE_DURATION = timedelta(hours=1)
CYCLE_PERIOD = timedelta(days=7)
# Planned when the deadline is this close.
PLAN_AHEAD = timedelta(days=2)
# Without any known cycle, the first deadline is this far from the start.
FIRST_DEADLINE = timedelta(days=3)
# Target at the planned time: the tank then stays above 60 °C for an hour
# (standing losses are 0.3-0.4 °C/h at that temperature).
TARGET_TEMPERATURE = 61.5
CUTOFF_MARGIN = 0.5
# Probe noise: a reading this far below 60 °C does not break the hour.
NOISE = 0.5
# While a cycle goes on, the last cycle moves forward in steps of this much
# (and to the last hot reading when it ends).
LAST_CYCLE_STEP = timedelta(minutes=15)
# Readings missing this long (a restart, a probe gap) break a hot period.
MAX_GAP = timedelta(minutes=15)
# An hour is sunny when the expected surplus covers this share of the heater
# in every slot of it.
SUNNY_SHARE = 0.7
# Return cycle without an appointment in the horizon: done within this long.
RETURN_WINDOW = timedelta(hours=6)
# Energy to heat one litre of water by one degree (kWh).
_KWH_PER_LITER_K = 0.001163


class AwayPolicy(StrEnum):
    """Anti-legionella cycles while the home is away (an option)."""

    # No cycle is planned. A cycle the sun does still counts.
    OFF = "off"
    # Planned only in hours with enough expected surplus; never moved to
    # the grid, not even past the deadline.
    SOLAR_ONLY = "solar_only"
    # Planned as with the home occupied; the plan has no grid while away.
    NORMAL = "normal"


@dataclass(frozen=True, slots=True)
class LegionellaTarget:
    """A planned cycle: the tank must be at ``temperature`` at ``time``."""

    time: datetime
    temperature: float


@dataclass(frozen=True, slots=True)
class HotPeriod:
    """A period of the probe at or above 60 °C (a cycle from one hour on)."""

    start: datetime
    end: datetime
    peak: float

    @property
    def duration(self) -> timedelta:
        """Return how long it lasted."""
        return self.end - self.start

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation."""
        return {
            "start": self.start.isoformat(),
            "end": self.end.isoformat(),
            "peak": round(self.peak, 2),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> HotPeriod:
        """Rebuild from :meth:`as_dict` output."""
        return cls(
            datetime.fromisoformat(data["start"]),
            datetime.fromisoformat(data["end"]),
            float(data["peak"]),
        )


class LegionellaTracker:
    """Record the cycles really done and compute the next deadline."""

    def __init__(self) -> None:
        """Create a tracker with no known cycle."""
        self.last_cycle: datetime | None = None
        self.first_seen: datetime | None = None
        # The last period that counted as a cycle.
        self.last_period: HotPeriod | None = None
        # The period in progress: start, last hot reading and peak.
        self._hot_since: datetime | None = None
        self._hot_last: datetime | None = None
        self._peak: float | None = None

    @property
    def current(self) -> HotPeriod | None:
        """Return the hot period in progress, if any."""
        if self._hot_since is None or self._hot_last is None or self._peak is None:
            return None
        return HotPeriod(self._hot_since, self._hot_last, self._peak)

    def update(self, now: datetime, temperature: float | None) -> bool:
        """Account a probe reading; return True when a cycle completes.

        A period at or above 60 °C for an hour is a cycle; while it lasts the
        last cycle follows its end. A gap of the readings longer than
        :data:`MAX_GAP` ends it.
        """
        self.first_seen = self.first_seen or now
        if self._hot_last is not None and now - self._hot_last > MAX_GAP:
            self._end_period()
        if temperature is None:
            return False
        hot = self._hot_since is not None
        if temperature < CYCLE_TEMPERATURE - (NOISE if hot else 0.0):
            self._end_period()
            return False
        if self._hot_since is None:
            self._hot_since = now
        self._hot_last = now
        self._peak = temperature if self._peak is None else max(self._peak, temperature)
        if now - self._hot_since < CYCLE_DURATION:
            return False
        completed = self.last_cycle is None or self.last_cycle < self._hot_since
        if completed or now - self.last_cycle >= LAST_CYCLE_STEP:
            self.last_cycle = now
        self.last_period = self.current
        return completed

    def _end_period(self) -> None:
        """End the period in progress; a cycle counts up to its last hot reading."""
        period = self.current
        if period is not None and period.duration >= CYCLE_DURATION:
            self.last_cycle = max(self.last_cycle or period.end, period.end)
            self.last_period = period
        self._hot_since = self._hot_last = self._peak = None

    def deadline(self, now: datetime) -> datetime:
        """Return when the next cycle must be done."""
        if self.last_cycle is not None:
            return self.last_cycle + CYCLE_PERIOD
        return (self.first_seen or now) + FIRST_DEADLINE

    def due(self, now: datetime) -> bool:
        """Return True when the next cycle should be planned."""
        return self.deadline(now) - now <= PLAN_AHEAD

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation."""
        return {
            "last_cycle": self.last_cycle.isoformat() if self.last_cycle else None,
            "first_seen": self.first_seen.isoformat() if self.first_seen else None,
            "last_period": self.last_period.as_dict() if self.last_period else None,
            "current": self.current.as_dict() if self.current else None,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> LegionellaTracker:
        """Rebuild from :meth:`as_dict` output (raises ValueError if invalid)."""
        tracker = cls()
        try:
            if value := data.get("last_cycle"):
                tracker.last_cycle = datetime.fromisoformat(value)
            if value := data.get("first_seen"):
                tracker.first_seen = datetime.fromisoformat(value)
            if value := data.get("last_period"):
                tracker.last_period = HotPeriod.from_dict(value)
            if value := data.get("current"):
                current = HotPeriod.from_dict(value)
                tracker._hot_since, tracker._hot_last = current.start, current.end
                tracker._peak = current.peak
        except (TypeError, ValueError, KeyError) as err:
            raise ValueError(f"invalid anti-legionella data: {err}") from err
        return tracker


def target_temperature(cutoff: float, safety_max: float) -> float | None:
    """Return the cycle target, or None if the tank cannot reach 60 °C."""
    target = min(TARGET_TEMPERATURE, cutoff - CUTOFF_MARGIN, safety_max - 1.0)
    return target if target >= CYCLE_TEMPERATURE else None


def choose_time(
    start: datetime,
    deadline: datetime,
    *,
    slot_minutes: int,
    buy: Sequence[float],
    surplus_value: Sequence[float],
    solar_kwh: Sequence[float],
    heater_slot_kwh: float,
    allow_grid: bool = True,
) -> datetime | None:
    """Choose when the tank must be hot: after the cheapest hour to heat.

    Candidates are whole hours in the horizon, at least an hour from now and
    before the deadline. An hour whose expected surplus covers most of the
    heater power in each of its slots is sunny: sunny hours come first, the
    one whose surplus is worth least exported. Only when no sunny hour comes
    before the deadline does the grid heat it, at the cheapest hour; and not
    while the deadline is at the end of the horizon or beyond it (the sun
    may still come): two instants are compared, whatever the quarter the
    horizon starts at. None: no time chosen now. ``allow_grid`` False: sunny
    hours only.
    """
    per_hour = 60 // slot_minutes
    sunny_best: tuple[float, int] | None = None
    grid_best: tuple[float, int] | None = None
    within = deadline < start + timedelta(minutes=slot_minutes * len(buy))
    for first in range(len(buy) - per_hour + 1):
        moment = start + timedelta(minutes=slot_minutes * (first + per_hour))
        if moment.minute != 0:
            continue
        if moment > deadline:
            break
        window = range(first, first + per_hour)
        if all(solar_kwh[index] >= SUNNY_SHARE * heater_slot_kwh for index in window):
            score = sum(surplus_value[index] for index in window) / per_hour
            if sunny_best is None or score < sunny_best[0] - 1e-9:
                sunny_best = (score, first + per_hour)
            continue
        score = sum(buy[index] for index in window) / per_hour
        if grid_best is None or score < grid_best[0] - 1e-9:
            grid_best = (score, first + per_hour)
    best = sunny_best or (grid_best if within and allow_grid else None)
    if best is None:
        return None
    return start + timedelta(minutes=slot_minutes * best[1])


def return_cycle_due(last_cycle: datetime | None, now: datetime) -> bool:
    """Return True if somebody coming back needs a cycle before using the water.

    The last cycle is older than the weekly period, or none is known.
    """
    return last_cycle is None or now - last_cycle > CYCLE_PERIOD


def heating_slots(
    *,
    volume_l: float,
    rise: float,
    heater_power_w: float,
    capacity_factor: float,
    slot_minutes: int,
) -> int:
    """Return the slots the element needs to heat the tank by ``rise`` °C."""
    if rise <= 0 or heater_power_w <= 0:
        return 1
    energy = volume_l * _KWH_PER_LITER_K * rise / max(capacity_factor, 0.1)
    hours = energy / (heater_power_w / 1000)
    return max(1, math.ceil(hours * 60 / slot_minutes))


def choose_return_time(
    start: datetime,
    *,
    first_appointment: int | None,
    needed_slots: int,
    slot_minutes: int,
    buy: Sequence[float],
    surplus_value: Sequence[float],
    solar_kwh: Sequence[float],
    heater_slot_kwh: float,
) -> int:
    """Choose the slot at which the tank must be hot for the return cycle.

    The cycle (an hour at 60 °C or more) must be over before the first
    appointment: the tank is hot an hour before it starts
    (``first_appointment`` is its slot; None: no appointment in the horizon,
    then within :data:`RETURN_WINDOW`). Within that margin the heating goes
    where it costs least: each candidate is valued by the ``needed_slots``
    before it, a sunny slot at what its surplus is worth and any other at
    the purchase price; the earliest one wins a tie. When the margin is too
    short for the heating, as soon as possible: ``needed_slots`` from now.
    """
    per_hour = 60 // slot_minutes
    needed = max(1, needed_slots)
    if first_appointment is None:
        latest = int(RETURN_WINDOW / timedelta(minutes=slot_minutes))
    else:
        latest = first_appointment - per_hour
    latest = min(latest, len(buy))
    best: tuple[float, int] | None = None
    for end in range(needed, latest + 1):
        cost = sum(
            surplus_value[index]
            if solar_kwh[index] >= SUNNY_SHARE * heater_slot_kwh
            else buy[index]
            for index in range(end - needed, end)
        )
        if best is None or cost < best[0] - 1e-9:
            best = (cost, end)
    return best[1] if best is not None else needed
