"""Away: the home is empty, and the moment somebody is back.

The plan, the controller and the coordinator ask
:func:`~.planning.is_away` whether the home is away now. This tracker
follows that answer over time: it tells when the home is left and when
somebody is back, and it keeps the return cycle pending (the
anti-legionella cycle done before the water is used again) until the tank
probe has really done it.

Only a known state counts for the changes: an occupancy entity that is
unknown or unavailable for a while neither starts an absence nor ends one,
so a restart of Home Assistant never looks like a return.

This module is pure Python and must not import Home Assistant.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any


class AwayChange(StrEnum):
    """What changed at one update."""

    LEFT = "left"
    RETURNED = "returned"


class AwayTracker:
    """Follow the absences and the return cycle that follows a long one."""

    def __init__(self) -> None:
        """Create a tracker that knows nothing yet."""
        # The last known state; None until the first known one.
        self.away: bool | None = None
        self.since: datetime | None = None
        # The return cycle: pending since when; None when there is none.
        self.return_since: datetime | None = None

    @property
    def return_pending(self) -> bool:
        """Return True while the return cycle is still to be done."""
        return self.return_since is not None

    def update(self, now: datetime, *, away: bool, known: bool) -> AwayChange | None:
        """Account the state of this update; return what changed, if anything.

        ``known`` False (the occupancy entity has no state now): nothing
        changes. The first known state is only taken note of.
        """
        if not known or away == self.away:
            return None
        first = self.away is None
        self.away, self.since = away, now
        if away:
            # Left again before the cycle was done: the next return decides.
            self.return_since = None
        if first:
            return None
        return AwayChange.LEFT if away else AwayChange.RETURNED

    def start_return(self, now: datetime) -> None:
        """A return cycle is needed: pending from now."""
        self.return_since = now

    def cancel_return(self) -> None:
        """The return cycle is not wanted, or cannot be done."""
        self.return_since = None

    def finish_return(self, last_cycle: datetime | None) -> bool:
        """Return True, once, when a cycle was done since somebody is back."""
        if self.return_since is None or last_cycle is None:
            return False
        if last_cycle < self.return_since:
            return False
        self.return_since = None
        return True

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation."""
        return {
            "away": self.away,
            "since": self.since.isoformat() if self.since else None,
            "return_since": self.return_since.isoformat()
            if self.return_since
            else None,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AwayTracker:
        """Rebuild from :meth:`as_dict` output (raises ValueError if invalid)."""
        tracker = cls()
        try:
            away = data.get("away")
            tracker.away = away if isinstance(away, bool) else None
            if value := data.get("since"):
                tracker.since = datetime.fromisoformat(value)
            if value := data.get("return_since"):
                tracker.return_since = datetime.fromisoformat(value)
        except (TypeError, ValueError, AttributeError) as err:
            raise ValueError(f"invalid away data: {err}") from err
        return tracker
