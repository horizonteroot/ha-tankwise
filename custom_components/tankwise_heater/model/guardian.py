"""Guardian of the appointments: a last check with measured data.

The plan heats for each appointment hours ahead, from what it expects. Some
minutes before the appointment the guardian looks at what the model holds
then (reconciled with the last draw and anchored on the probe): if the
useful litres do not cover the appointment plus the reserve and the margin
after shortages, it asks for heating until they do, the tank is full or the
appointment starts. From there on the plan and its rescue recharge decide.

It only asks: the controller heats through the same order as the plan's grid
heating, with every safety in force, and only in the modes that act.

This module is pure Python and must not import Home Assistant.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

# Not started for less than this (the litres move by tenths all the time).
START_DEADBAND_L = 2.0
EVENT_STARTED = "started"
EVENT_ENDED = "ended"


class GuardianEnd(StrEnum):
    """Why an intervention ended."""

    COVERED = "covered"  # the useful litres cover the appointment
    FULL = "full"  # the tank cannot take more
    APPOINTMENT = "appointment"  # the appointment started
    CANCELLED = "cancelled"  # the appointment is gone or suspended
    DISABLED = "disabled"  # the guardian was switched off
    MODE = "mode"  # the mode does not act any more
    UNKNOWN = "unknown"  # the model has no litres to tell


@dataclass(frozen=True, slots=True)
class Guarded:
    """The next start of an appointment and the shower litres it needs."""

    id: str
    name: str
    start: datetime
    liters: float


@dataclass(frozen=True, slots=True)
class Intervention:
    """One time the guardian asked for heating."""

    appointment_id: str
    name: str
    due: datetime
    started: datetime
    needed_liters: float  # appointment + reserve + margin
    available_liters: float  # when it started
    ended: datetime | None = None
    end_reason: GuardianEnd | None = None
    end_liters: float | None = None

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation."""
        return {
            "appointment_id": self.appointment_id,
            "name": self.name,
            "due": self.due.isoformat(),
            "started": self.started.isoformat(),
            "needed_liters": round(self.needed_liters, 1),
            "available_liters": round(self.available_liters, 1),
            "ended": None if self.ended is None else self.ended.isoformat(),
            "end_reason": None if self.end_reason is None else self.end_reason.value,
            "end_liters": None
            if self.end_liters is None
            else round(self.end_liters, 1),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Intervention:
        """Rebuild an intervention from :meth:`as_dict` output."""
        ended = data.get("ended")
        reason = data.get("end_reason")
        liters = data.get("end_liters")
        return cls(
            appointment_id=str(data["appointment_id"]),
            name=str(data["name"]),
            due=datetime.fromisoformat(data["due"]),
            started=datetime.fromisoformat(data["started"]),
            needed_liters=float(data["needed_liters"]),
            available_liters=float(data["available_liters"]),
            ended=datetime.fromisoformat(ended) if ended else None,
            end_reason=GuardianEnd(reason) if reason else None,
            end_liters=None if liters is None else float(liters),
        )


class Guardian:
    """Check every appointment shortly before it starts."""

    def __init__(self) -> None:
        """Start idle."""
        self.active: Intervention | None = None
        self.last: Intervention | None = None

    @property
    def heating(self) -> bool:
        """Return True while the guardian asks for heating."""
        return self.active is not None

    def update(
        self,
        now: datetime,
        *,
        enabled: bool,
        lead: timedelta,
        appointments: Iterable[Guarded],
        available_liters: float | None,
        extra_liters: float,
        full: bool,
        can_act: bool,
    ) -> tuple[str, Intervention] | None:
        """Take one step; return what happened (started or ended), if anything.

        ``appointments``: the next start of each enabled appointment (none
        while they are suspended). ``extra_liters``: the reserve plus the
        margin after shortages. ``full``: the tank cannot take more heat.
        ``can_act``: the mode acts on the regulator.
        """
        upcoming = sorted(appointments, key=lambda item: item.start)
        active = self.active
        if active is not None:
            current = next(
                (
                    item
                    for item in upcoming
                    if item.id == active.appointment_id and item.start == active.due
                ),
                None,
            )
            reason: GuardianEnd | None = None
            if not enabled or lead <= timedelta(0):
                reason = GuardianEnd.DISABLED
            elif not can_act:
                reason = GuardianEnd.MODE
            elif now >= active.due:
                reason = GuardianEnd.APPOINTMENT
            elif current is None:
                reason = GuardianEnd.CANCELLED
            elif available_liters is None:
                reason = GuardianEnd.UNKNOWN
            elif available_liters >= current.liters + extra_liters:
                reason = GuardianEnd.COVERED
            elif full:
                reason = GuardianEnd.FULL
            if reason is None:
                return None
            ended = replace(
                active, ended=now, end_reason=reason, end_liters=available_liters
            )
            self.active = None
            self.last = ended
            return EVENT_ENDED, ended
        if (
            not enabled
            or lead <= timedelta(0)
            or not can_act
            or full
            or available_liters is None
        ):
            return None
        for item in upcoming:
            if not item.start - lead <= now < item.start:
                continue
            needed = item.liters + extra_liters
            if available_liters >= needed - START_DEADBAND_L:
                continue
            self.active = self.last = Intervention(
                appointment_id=item.id,
                name=item.name,
                due=item.start,
                started=now,
                needed_liters=needed,
                available_liters=available_liters,
            )
            return EVENT_STARTED, self.active
        return None

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def as_dict(self) -> dict[str, Any]:
        """Return the state that must survive a restart."""
        return {
            "active": None if self.active is None else self.active.as_dict(),
            "last": None if self.last is None else self.last.as_dict(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Guardian:
        """Restore the state saved with :meth:`as_dict`."""
        guardian = cls()
        if active := data.get("active"):
            guardian.active = Intervention.from_dict(active)
        if last := data.get("last"):
            guardian.last = Intervention.from_dict(last)
        return guardian
