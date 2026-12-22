"""Health of the tank probe: time without data, restarts and what they cost.

The probe of the tank sits on its own device. When that device loses its
supply it restarts (seconds, a minute) or stays down for a while, and
nothing else says so: a short cut only opens a maintenance window. This
tracker follows:

- the **outages**: the probe unavailable, unknown or silent. One that lasts
  ``outage_minutes`` is a problem, told once, and told again when it ends;
- the **restarts** of the probe's device (its uptime goes back).
  ``restart_limit`` or more in 24 hours is a problem, told at most once
  every 24 hours;
- what they cost: the minutes without data and the minutes in which the
  model learned nothing because of the probe.

While it is **excused** nothing is counted against the probe and no outage
starts: the maintenance entity is on or in its margin (a firmware update
restarts the device), or Home Assistant or the integration has just started
(every device is unavailable for a moment). An outage that outlives the
excuse starts when the excuse ends, and a window of the probe's device that
started while excused is not counted even if it ends a little later.

This module is pure Python and must not import Home Assistant.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

DAY = timedelta(hours=24)
WEEK = timedelta(days=7)
# After a start of Home Assistant or of the integration the inputs take a
# moment to come back: no outage starts in this time.
STARTUP_GRACE = timedelta(minutes=5)
# Two samples of a span the model did not learn in are one span when they
# are this close (the coordinator samples every minute).
SPAN_JOIN = timedelta(minutes=3)
# A draw belongs to a span when it is within this of it (the model marks the
# draws that touch its own maintenance spans, sampled apart from these).
DRAW_TOLERANCE = timedelta(minutes=2)
MAX_RESTARTS = 200
MAX_SPANS = 200

REASON_NO_DATA = "no_data"
REASON_RESTARTS = "restarts"

type Span = tuple[datetime, datetime]


@dataclass(frozen=True, slots=True)
class ProbeNotice:
    """Something to tell about the probe."""

    kind: str  # NOTICE_OUTAGE, NOTICE_RECOVERED or NOTICE_RESTARTS
    # Outage: when the data stopped. Recovered: also how long it lasted.
    since: datetime | None = None
    duration: timedelta | None = None
    # Repeated restarts: how many in the last 24 hours.
    restarts: int = 0


NOTICE_OUTAGE = "outage"
NOTICE_RECOVERED = "recovered"
NOTICE_RESTARTS = "restarts"


@dataclass(slots=True)
class ProbeHealth:
    """Follow the outages and the restarts of the tank probe."""

    started: datetime | None = None  # start of this run (not saved)
    last_reading: datetime | None = None
    # Outage in progress: since when, and whether its notice was sent.
    outage_since: datetime | None = None
    outage_notified: bool = False
    # Outages that ended and spans the model did not learn in, oldest first.
    outages: list[Span] = field(default_factory=list)
    not_learned: list[Span] = field(default_factory=list)
    restarts: list[datetime] = field(default_factory=list)
    restarts_notified: datetime | None = None
    # The previous sample, and the last one that was excused (not saved).
    _previous: datetime | None = None
    _excused_at: datetime | None = None
    # The window open now started while excused: it stays so until it ends.
    _window_excused: bool = False

    # ------------------------------------------------------------------
    # Inputs
    # ------------------------------------------------------------------

    def restart(self, now: datetime, *, excused: bool = False) -> None:
        """The probe's device restarted (not counted while excused)."""
        if excused:
            return
        self.restarts.append(now)
        self._prune(now)

    def observe(
        self,
        now: datetime,
        *,
        data: bool,
        reading: datetime | None = None,
        since: datetime | None = None,
        window: bool = False,
        excused: bool = False,
        outage_minutes: float = 5.0,
        restart_limit: int = 3,
    ) -> list[ProbeNotice]:
        """Take one sample and return what there is to tell.

        ``data``: the probe has a fresh reading, taken at ``reading``.
        ``since``: when it stopped having one, if known. ``window``: a
        maintenance window is open because of the probe's device (the model
        learns nothing meanwhile).
        """
        if self.started is None:
            self.started = now
        previous, self._previous = self._previous, now
        excused = excused or now - self.started < STARTUP_GRACE
        if excused:
            self._excused_at = now
        self._window_excused = window and (excused or self._window_excused)
        notices: list[ProbeNotice] = []
        if data:
            self.last_reading = reading or now
            if (start := self.outage_since) is not None:
                self.outages.append((start, now))
                if self.outage_notified:
                    notices.append(ProbeNotice(NOTICE_RECOVERED, start, now - start))
                self.outage_since = None
                self.outage_notified = False
        elif self.outage_since is None and not excused:
            # Not before this run, nor before the excuse ended.
            floor = self._excused_at or self.started
            self.outage_since = max(since or now, floor)
        if (not data or (window and not self._window_excused)) and not excused:
            self._extend_not_learned(previous or now, now)
        self._prune(now)
        if (
            (start := self.outage_since) is not None
            and not excused
            and not self.outage_notified
            and now - start >= timedelta(minutes=outage_minutes)
        ):
            self.outage_notified = True
            notices.append(ProbeNotice(NOTICE_OUTAGE, self.last_reading or start))
        count = self.restarts_in(now, DAY)
        if (
            restart_limit > 0
            and count >= restart_limit
            and not excused
            and (self.restarts_notified is None or now - self.restarts_notified >= DAY)
        ):
            self.restarts_notified = now
            notices.append(ProbeNotice(NOTICE_RESTARTS, restarts=count))
        return notices

    def _extend_not_learned(self, start: datetime, end: datetime) -> None:
        spans = self.not_learned
        if end - start > SPAN_JOIN:
            start = end  # samples too far apart: only this instant is known
        if spans and start - spans[-1][1] <= SPAN_JOIN:
            spans[-1] = (spans[-1][0], end)
        else:
            spans.append((start, end))

    def _prune(self, now: datetime) -> None:
        self.restarts = [item for item in self.restarts if now - item <= WEEK]
        del self.restarts[:-MAX_RESTARTS]
        self.outages = [item for item in self.outages if now - item[1] <= WEEK]
        del self.outages[:-MAX_SPANS]
        self.not_learned = [item for item in self.not_learned if now - item[1] <= WEEK]
        del self.not_learned[:-MAX_SPANS]

    # ------------------------------------------------------------------
    # What it knows
    # ------------------------------------------------------------------

    def restarts_in(self, now: datetime, span: timedelta) -> int:
        """Restarts of the probe's device in the last ``span``."""
        return sum(1 for item in self.restarts if timedelta(0) <= now - item <= span)

    def reason(
        self, now: datetime, *, outage_minutes: float = 5.0, restart_limit: int = 3
    ) -> str | None:
        """Why the probe is a problem now (None: it is not)."""
        start = self.outage_since
        if start is not None and now - start >= timedelta(minutes=outage_minutes):
            return REASON_NO_DATA
        if restart_limit > 0 and self.restarts_in(now, DAY) >= restart_limit:
            return REASON_RESTARTS
        return None

    @property
    def last_restart(self) -> datetime | None:
        """The last restart of the probe's device in the last 7 days."""
        return self.restarts[-1] if self.restarts else None

    def last_outage_minutes(self, now: datetime) -> float | None:
        """Length of the outage in progress, or of the last one in 7 days."""
        if self.outage_since is not None:
            return _minutes(now - self.outage_since)
        if not self.outages:
            return None
        start, end = self.outages[-1]
        return _minutes(end - start)

    def minutes_without_data(self, now: datetime, span: timedelta = DAY) -> float:
        """Minutes without a reading of the probe in the last ``span``."""
        spans = list(self.outages)
        if self.outage_since is not None:
            spans.append((self.outage_since, now))
        return _minutes_within(spans, now - span, now)

    def minutes_not_learned(self, now: datetime, span: timedelta = DAY) -> float:
        """Minutes the model learned nothing in because of the probe."""
        return _minutes_within(self.not_learned, now - span, now)

    def covers(self, start: datetime, end: datetime) -> bool:
        """Whether a draw falls in a span the model did not learn in."""
        return any(
            start <= last + DRAW_TOLERANCE and first - DRAW_TOLERANCE <= end
            for first, last in self.not_learned
        )

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation."""
        return {
            "last_reading": _iso(self.last_reading),
            "outage_since": _iso(self.outage_since),
            "outage_notified": self.outage_notified,
            "outages": [[a.isoformat(), b.isoformat()] for a, b in self.outages],
            "not_learned": [
                [a.isoformat(), b.isoformat()] for a, b in self.not_learned
            ],
            "restarts": [item.isoformat() for item in self.restarts],
            "restarts_notified": _iso(self.restarts_notified),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ProbeHealth:
        """Rebuild the tracker from :meth:`as_dict` output."""
        try:
            return cls(
                last_reading=_moment(data.get("last_reading")),
                outage_since=_moment(data.get("outage_since")),
                outage_notified=bool(data.get("outage_notified", False)),
                outages=[_span(item) for item in data.get("outages") or []],
                not_learned=[_span(item) for item in data.get("not_learned") or []],
                restarts=[
                    datetime.fromisoformat(item) for item in data.get("restarts") or []
                ],
                restarts_notified=_moment(data.get("restarts_notified")),
            )
        except (AttributeError, IndexError, TypeError) as err:
            raise ValueError(f"probe health not readable: {err}") from err


def _iso(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def _moment(value: str | None) -> datetime | None:
    return None if value is None else datetime.fromisoformat(value)


def _span(item: list[str]) -> Span:
    return (datetime.fromisoformat(item[0]), datetime.fromisoformat(item[1]))


def _minutes(value: timedelta) -> float:
    return round(value.total_seconds() / 60, 1)


def _minutes_within(spans: list[Span], start: datetime, end: datetime) -> float:
    total = timedelta(0)
    for first, last in spans:
        overlap = min(last, end) - max(first, start)
        if overlap > timedelta(0):
            total += overlap
    return _minutes(total)
