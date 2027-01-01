"""How far the model's hot layer is from the water the outlet delivers.

Every draw an immersion outlet probe measures past the purge of the pipe is
a sample: the temperature the model gave the water leaving the tank when the
draw started (the hot layer, before the model is anchored to the outlet by
that same draw) against the steady temperature the outlet then reached.
Draws while the element heats count too: the comparison is of temperatures
at the start of the draw, so the energy that comes in during it does not
enter.

The water standing in the pipe is already left out (the steady temperature
is the one measured after the purge); no other loss of the pipe is modelled,
so the two temperatures are compared as they are.

Not a sample: a draw that did not purge the pipe (no steady outlet
temperature), a hot water shortage (the outlet did not stay at the hot
layer), a draw counted across a gap of the meter, one in a maintenance
window, and one that started within :data:`RESTART_GRACE` of a start of the
integration (the model was not following the tank just before it).

The same rules build the samples from the recorded history of the
*Last draw* sensor, the first time a version with this module starts.

This module is pure Python and must not import Home Assistant.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

# Samples kept (the summary may leave the small draws out and still needs
# its window), samples behind the published error, and draws listed.
MAX_SAMPLES = 60
WINDOW = 20
LISTED = 10
# A draw that starts this soon after a start of the integration is not used.
RESTART_GRACE = timedelta(minutes=10)
# Two samples this close are the same draw (the recorded state of the sensor
# keeps the seconds only).
SAME_DRAW = timedelta(seconds=90)

DISCARD_NOT_PURGED = "not_purged"
DISCARD_SHORTAGE = "shortage"
DISCARD_ESTIMATED = "estimated"
DISCARD_MAINTENANCE = "maintenance"
DISCARD_RESTART = "restart"

_UNKNOWN_STATES = frozenset({"unknown", "unavailable", ""})


@dataclass(frozen=True, slots=True)
class TemperatureErrorSample:
    """One draw: the model's hot layer when it started against the outlet."""

    start: datetime
    liters: float | None
    model: float
    outlet: float
    while_heating: bool = False

    @property
    def error(self) -> float:
        """Model minus outlet (°C): positive, the model was hotter."""
        return self.model - self.outlet

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation."""
        return {
            "start": self.start.isoformat(),
            "liters": None if self.liters is None else round(self.liters, 1),
            "model": round(self.model, 2),
            "outlet": round(self.outlet, 2),
            "while_heating": self.while_heating,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> TemperatureErrorSample:
        """Rebuild a sample from :meth:`as_dict` output."""
        liters = data.get("liters")
        return cls(
            start=datetime.fromisoformat(data["start"]),
            liters=None if liters is None else float(liters),
            model=float(data["model"]),
            outlet=float(data["outlet"]),
            while_heating=bool(data.get("while_heating", False)),
        )


@dataclass(frozen=True, slots=True)
class TemperatureErrorSummary:
    """The error over the last draws (°C)."""

    error: float  # mean absolute
    bias: float  # mean signed, model minus outlet
    max_abs_error: float
    samples: int
    last: TemperatureErrorSample
    listed: tuple[TemperatureErrorSample, ...]  # oldest first


def sample_from_draw(
    *,
    start: datetime,
    start_temperature: float | None,
    outlet_stable_temperature: float | None,
    liters: float | None,
    while_heating: bool = False,
    shortage: bool = False,
    estimated: bool = False,
    maintenance: bool = False,
    restarts: Iterable[datetime] = (),
) -> tuple[TemperatureErrorSample | None, str | None]:
    """Return the sample of a finished draw, or why it is not one.

    ``restarts``: when the integration started (each of them); a draw that
    began within :data:`RESTART_GRACE` after one is not used.
    """
    if outlet_stable_temperature is None or start_temperature is None:
        return None, DISCARD_NOT_PURGED
    if shortage:
        return None, DISCARD_SHORTAGE
    if estimated:
        return None, DISCARD_ESTIMATED
    if maintenance:
        return None, DISCARD_MAINTENANCE
    if any(restart <= start < restart + RESTART_GRACE for restart in restarts):
        return None, DISCARD_RESTART
    return (
        TemperatureErrorSample(
            start=start,
            liters=liters,
            model=float(start_temperature),
            outlet=float(outlet_stable_temperature),
            while_heating=while_heating,
        ),
        None,
    )


@dataclass(frozen=True, slots=True)
class HistoryRow:
    """One recorded state of the *Last draw* sensor."""

    state: str
    attributes: Mapping[str, Any]
    last_changed: datetime


def restarts_from_history(rows: Sequence[HistoryRow]) -> list[datetime]:
    """When the integration started, as the recorded sensor shows it.

    A start writes the sensor again: the same draw as the row before it with
    a new time of change (an attribute update keeps the time of change), or
    a row that comes back from unknown or unavailable.
    """
    restarts: list[datetime] = []
    previous: HistoryRow | None = None
    for row in sorted(rows, key=lambda item: item.last_changed):
        if previous is not None and row.last_changed > previous.last_changed:
            if row.state in _UNKNOWN_STATES:
                pass
            elif previous.state in _UNKNOWN_STATES or row.state == previous.state:
                restarts.append(row.last_changed)
        previous = row
    return restarts


def _number(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except TypeError, ValueError:
        return None


def samples_from_history(
    rows: Sequence[HistoryRow],
    *,
    since: datetime,
    restarts: Iterable[datetime] | None = None,
) -> list[TemperatureErrorSample]:
    """Build the samples from the recorded states of the *Last draw* sensor.

    The state is the start of the draw; the attributes carry what the model
    said then (``start_temperature``) and what the outlet measured. Only
    draws that started at or after ``since``, with the rules of
    :func:`sample_from_draw`. The last row of a draw wins (its attributes
    may be updated after it).
    """
    known = restarts_from_history(rows) if restarts is None else list(restarts)
    draws: dict[datetime, HistoryRow] = {}
    for row in sorted(rows, key=lambda item: item.last_changed):
        if row.state in _UNKNOWN_STATES:
            continue
        try:
            start = datetime.fromisoformat(row.state)
        except ValueError:
            continue
        if start.tzinfo is None or start < since:
            continue
        draws[start] = row
    samples: list[TemperatureErrorSample] = []
    for start in sorted(draws):
        attributes = draws[start].attributes
        sample, _reason = sample_from_draw(
            start=start,
            start_temperature=_number(attributes.get("start_temperature")),
            outlet_stable_temperature=_number(
                attributes.get("outlet_stable_temperature")
            ),
            liters=_number(attributes.get("liters")),
            while_heating=bool(attributes.get("while_heating", False)),
            shortage=bool(attributes.get("shortage", False)),
            estimated=bool(attributes.get("estimated", False)),
            restarts=known,
        )
        if sample is not None:
            samples.append(sample)
    return samples


class TemperatureErrorTracker:
    """The samples of the last draws, kept across restarts."""

    def __init__(self) -> None:
        """Initialise an empty tracker."""
        self._samples: list[TemperatureErrorSample] = []
        # Start of the last draw looked at (a sample or not).
        self.last_seen: datetime | None = None
        # The history of the sensor was already read (done once).
        self.history_imported = False

    @property
    def samples(self) -> list[TemperatureErrorSample]:
        """The samples kept, oldest first."""
        return list(self._samples)

    def add(self, sample: TemperatureErrorSample) -> bool:
        """Keep a sample; False if that draw was already there."""
        if any(abs(sample.start - item.start) <= SAME_DRAW for item in self._samples):
            return False
        self._samples.append(sample)
        self._samples.sort(key=lambda item: item.start)
        del self._samples[:-MAX_SAMPLES]
        return True

    def reset(self) -> None:
        """Forget the samples (a new water heater); the history is not read again."""
        self._samples.clear()
        self.history_imported = True

    def summary(self, min_liters: float = 0.0) -> TemperatureErrorSummary | None:
        """The error over the last :data:`WINDOW` draws of ``min_liters`` or more."""
        samples = [
            item
            for item in self._samples
            if min_liters <= 0
            or (item.liters is not None and item.liters >= min_liters)
        ][-WINDOW:]
        if not samples:
            return None
        errors = [item.error for item in samples]
        return TemperatureErrorSummary(
            error=sum(abs(value) for value in errors) / len(errors),
            bias=sum(errors) / len(errors),
            max_abs_error=max(abs(value) for value in errors),
            samples=len(samples),
            last=samples[-1],
            listed=tuple(samples[-LISTED:]),
        )

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation."""
        return {
            "samples": [item.as_dict() for item in self._samples],
            "last_seen": None if self.last_seen is None else self.last_seen.isoformat(),
            "history_imported": self.history_imported,
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> TemperatureErrorTracker:
        """Rebuild a tracker from :meth:`as_dict` output."""
        tracker = cls()
        try:
            for item in data.get("samples") or []:
                tracker.add(TemperatureErrorSample.from_dict(item))
            last_seen = data.get("last_seen")
            tracker.last_seen = datetime.fromisoformat(last_seen) if last_seen else None
            tracker.history_imported = bool(data.get("history_imported", False))
        except (KeyError, TypeError, ValueError) as err:
            raise ValueError(f"invalid temperature error data: {err}") from err
        return tracker
