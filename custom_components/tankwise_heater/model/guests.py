"""Guests at home: more hot water than the usual day, for a while.

While the guests mode is on, the demand forecast of each day is raised by
the showers of the extra people (so many litres at the shower temperature
each), spread over the day as the usual day of that type; the litres of the
appointments rise in the same proportion as the day does, never beyond what
a full tank gives; and the days are marked as atypical, so the profile does
not learn them. All of it only inside the period of the guests: the slots
and the appointments that start before its end.

The mode ends by itself at the instant set (``until``); switched on without
one, at 23:59 of the next day.

This module is pure Python and must not import Home Assistant.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, time, timedelta, tzinfo
from typing import Any

from .appointments import energy_from_liters

# The appointments never rise by more than this, however small the usual day.
MAX_FACTOR = 3.0
DEFAULT_END = time(23, 59)


def default_until(now: datetime, tz: tzinfo) -> datetime:
    """Return 23:59 of the day after ``now``, local time."""
    tomorrow = now.astimezone(tz).date() + timedelta(days=1)
    return datetime.combine(tomorrow, DEFAULT_END, tz)


@dataclass(slots=True)
class Guests:
    """The guests mode: on or off, and until when."""

    enabled: bool = False
    until: datetime | None = None

    def turn_on(self, now: datetime, tz: tzinfo) -> None:
        """Switch the mode on; without a later end, until tomorrow night."""
        self.enabled = True
        if self.until is None or self.until <= now:
            self.until = default_until(now, tz)

    def turn_off(self) -> None:
        """Switch the mode off and forget its end."""
        self.enabled = False
        self.until = None

    def expire(self, now: datetime) -> bool:
        """Switch the mode off if its end has passed; True if it did."""
        if not self.enabled or self.until is None or now < self.until:
            return False
        self.turn_off()
        return True

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation."""
        return {
            "enabled": self.enabled,
            "until": None if self.until is None else self.until.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Guests:
        """Rebuild the mode from :meth:`as_dict` output."""
        try:
            until = data.get("until")
            return cls(
                enabled=bool(data.get("enabled", False)),
                until=datetime.fromisoformat(until) if until else None,
            )
        except (AttributeError, TypeError, ValueError) as err:
            raise ValueError(f"invalid guests data: {err}") from err


@dataclass(frozen=True, slots=True)
class Raise:
    """How much the appointments rise with guests, and until when.

    ``factor`` as :func:`appointment_factor` gives it, ``capacity_liters``
    what a full tank gives, ``until`` the end of the guests mode: only the
    appointments that start before it are raised (None: no end).
    """

    factor: float = 1.0
    capacity_liters: float = 0.0
    until: datetime | None = None

    def factor_at(self, due: datetime | None) -> float:
        """Return the factor of an appointment that starts at ``due``."""
        if self.factor <= 1.0 or due is None:
            return 1.0
        if self.until is not None and due >= self.until:
            return 1.0
        return self.factor

    def liters(self, liters: float, due: datetime | None) -> float:
        """Return the litres of an appointment that starts at ``due``."""
        return raised_liters(liters, self.factor_at(due), self.capacity_liters)


def extra_energy(
    people: float,
    liters_per_person: float,
    shower_temperature: float,
    mains_temperature: float,
) -> float:
    """Return the energy (kWh) a day of the extra people adds to the demand."""
    if people <= 0 or liters_per_person <= 0:
        return 0.0
    return energy_from_liters(
        people * liters_per_person, shower_temperature, mains_temperature
    )


def appointment_factor(extra_kwh: float, usual_kwh: float) -> float:
    """Return how much the appointments rise: as the day does over its P50.

    1 without a usual day to compare with (no profile yet); never above
    :data:`MAX_FACTOR`.
    """
    if extra_kwh <= 0 or usual_kwh <= 0:
        return 1.0
    return min(MAX_FACTOR, 1.0 + extra_kwh / usual_kwh)


def raised_liters(liters: float, factor: float, capacity_liters: float) -> float:
    """Return the litres of an appointment with guests.

    Raised by ``factor`` but not beyond ``capacity_liters`` (what a full tank
    gives), and never below what it asked for without guests.
    """
    if factor <= 1.0 or liters <= 0:
        return liters
    return max(liters, min(liters * factor, capacity_liters))
