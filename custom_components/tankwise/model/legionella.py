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

This module is pure Python and must not import Home Assistant.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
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
) -> datetime | None:
    """Choose when the tank must be hot: after the cheapest hour to heat.

    Candidates are whole hours in the horizon, at least an hour from now and
    before the deadline. An hour whose expected surplus covers most of the
    heater power in each of its slots is sunny: sunny hours come first, the
    one whose surplus is worth least exported. Only when no sunny hour comes
    before the deadline does the grid heat it, at the cheapest hour; and not
    while the deadline is beyond the horizon (the sun may still come). None:
    no time chosen now.
    """
    per_hour = 60 // slot_minutes
    sunny_best: tuple[float, int] | None = None
    grid_best: tuple[float, int] | None = None
    within = False
    for first in range(len(buy) - per_hour + 1):
        moment = start + timedelta(minutes=slot_minutes * (first + per_hour))
        if moment.minute != 0:
            continue
        if moment > deadline:
            within = True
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
    best = sunny_best or (grid_best if within else None)
    if best is None:
        return None
    return start + timedelta(minutes=slot_minutes * best[1])
