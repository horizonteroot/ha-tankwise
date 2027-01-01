"""Recalibration: a heating to the thermostat cut-off when the model needs one.

The stored energy of the model is anchored each time a heating reaches the
thermostat cut-off. After a gap in the data the model stays "uncertain"
until the next one, which may take days when the plan never fills the tank.
With a cost limit set (an option; 0, the default, switches all of this off)
TankWise plans a heating to the cut-off by itself:

* when the model has been uncertain because of a gap in the data for
  :data:`UNCERTAIN_DELAY`, or no cut-off was seen for the days of the
  options;
* at the time the planner chooses (an hour with expected surplus, otherwise
  the cheapest grid hour; or together with an anti-legionella cycle or a
  full charge already planned), and only if its extra cost over the plan
  stays below the limit;
* once a day at most, and no more after :data:`MAX_FAILURES` attempts in a
  row that did not reach the cut-off, until a cut-off is seen or the reason
  changes.

The limit is for the whole extra cost of one attempt, which has two parts:

* the fill: what the plan costs more to have the tank full at the chosen
  time than without that target (both plans from the same input, the
  surplus at its exported value). It is an estimate, the last one made
  before the heating that fills the tank starts; the energy of the fill
  cannot be metered apart from what the plan would have bought anyway.
  With an anti-legionella cycle or a full charge of the plan it is zero.
* the final stretch, from full by the model to the thermostat cut-off:
  metered, all of it extra. Before it runs it is estimated with the energy
  of the last attempts (:attr:`Recalibration.stretch_kwh`) or, with none
  known, the energy to heat the whole tank :data:`START_MARGIN` degrees
  (the furthest from full the heating may start), at the dearest purchase
  price of the hour after the chosen time.

Their sum must fit in the limit for a time to be chosen, and the attempt in
progress stops when the fill plus the metered stretch reach it.

A time of its own, once chosen, holds: it is checked against the limit at
each evaluation but only moved if it is no longer allowed, costs more than
the limit, or new prices bring a better one before the heating that fills
the tank has started. From then until :data:`START_GRACE` after the time it
does not move. A fill that does not end in an attempt (the tank was not
full by the model, or something blocked it) is the attempt of the day: it
is not paid twice.

A full charge of the plan is waited for :data:`FULL_CHARGE_WAIT` at most
from the moment the recalibration was needed and possible; after that only
one that ends within :data:`FULL_CHARGE_SOON` counts.

This module only keeps the state: what is needed, what is planned, the
attempt in progress with its real extra cost, and the result of the last
one. The planner chooses the time and the cost, and the controller heats,
through the same order as a planned grid heating and with every safety in
force; the thermostat ends it.

This module is pure Python and must not import Home Assistant.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import StrEnum
from typing import Any

# A model uncertain by a gap in the data for this long asks for one.
UNCERTAIN_DELAY = timedelta(hours=12)
# The probe must have read without a break for this long.
PROBE_STABLE = timedelta(minutes=30)
# Attempts in a row without a cut-off before giving up.
MAX_FAILURES = 3
# The time and the cost are worked out again this often at most.
EVALUATE_INTERVAL = timedelta(hours=1)
# A planned recalibration that could not start is dropped after this long.
START_GRACE = timedelta(hours=1)

# A full charge the plan promises is waited for this long, from the moment
# the recalibration is needed and may be done; later, only one about to end.
FULL_CHARGE_WAIT = timedelta(hours=24)
FULL_CHARGE_SOON = timedelta(hours=2)

REASON_DATA_GAP = "data_gap"
REASON_NO_CUTOFF = "no_cutoff"

SOURCE_SUN = "sun"
SOURCE_GRID = "grid"
SOURCE_ANTI_LEGIONELLA = "anti_legionella"
SOURCE_FULL_CHARGE = "full_charge"
# Sources that add their own target to the plan.
OWN_TARGET = (SOURCE_SUN, SOURCE_GRID)
# How close to full (°C, by the model) the tank must be for the heating to
# the cut-off to start at the planned time: from further away it would not
# be the short extra the limit was checked against.
START_MARGIN = 5.0
# A slot of the plan this close to the cut-off (°C) ends a full charge.
FULL_CHARGE_MARGIN = 0.5
# A time of its own is only taken if the plan reaches this close to full
# (°C) by then: well inside START_MARGIN, so the heating to the cut-off does
# start when the tank has been filled for it.
FILL_MARGIN = START_MARGIN / 2


class Status(StrEnum):
    """What the recalibration is doing."""

    OFF = "off"  # no cost limit set
    NOT_NEEDED = "not_needed"
    WAITING = "waiting"  # needed, but not now (or no time chosen yet)
    PLANNED = "planned"
    RUNNING = "running"
    TOO_EXPENSIVE = "too_expensive"
    GIVEN_UP = "given_up"


class Result(StrEnum):
    """How an attempt ended."""

    CUTOFF = "cutoff"  # the thermostat cut: done
    TIMEOUT = "timeout"  # the longest time in a row without a cut-off
    BUDGET = "budget"  # the real extra cost reached the limit
    INTERRUPTED = "interrupted"  # away, boost, maintenance, no probe...
    MISSED = "missed"  # the tank was filled for it, and it never started


@dataclass(frozen=True, slots=True)
class Need:
    """Why a recalibration is needed; ``key`` tells one need from the next."""

    reason: str
    key: str


def need(
    now: datetime,
    *,
    uncertain_reason: str | None,
    uncertain_since: datetime | None,
    calibration_due: bool,
    last_cutoff: datetime | None,
) -> Need | None:
    """Return why the model needs a heating to the cut-off, if it does.

    ``uncertain_reason``: why the model is uncertain (None: it is not).
    ``calibration_due``: no cut-off was seen for the days of the options.
    """
    if (
        uncertain_reason == REASON_DATA_GAP
        and uncertain_since is not None
        and now - uncertain_since >= UNCERTAIN_DELAY
    ):
        return Need(REASON_DATA_GAP, f"{REASON_DATA_GAP}@{uncertain_since.isoformat()}")
    if calibration_due:
        since = last_cutoff.isoformat() if last_cutoff is not None else "never"
        return Need(REASON_NO_CUTOFF, f"{REASON_NO_CUTOFF}@{since}")
    return None


_KWH_PER_LITER_K = 4186.0 / 3.6e6


def stretch_energy(volume_l: float, capacity_factor: float) -> float:
    """Return the energy (kWh) taken as the final stretch when none is known.

    The heating to the cut-off starts with the model at most
    :data:`START_MARGIN` below full: the whole tank that many degrees.
    """
    return volume_l * _KWH_PER_LITER_K * START_MARGIN / max(capacity_factor, 0.1)


def first_difference(plan: Any, base: Any) -> int | None:
    """Return the first slot where ``plan`` heats more than ``base``."""
    for index, (slot, other) in enumerate(zip(plan.slots, base.slots, strict=False)):
        if slot.grid_kwh + slot.solar_kwh > other.grid_kwh + other.solar_kwh + 1e-6:
            return index
    return None


def full_charge_slot(plan: Any, full: float) -> int | None:
    """Return the slot at whose start the plan has just filled the tank.

    ``plan``: an optimiser plan; ``full``: the thermostat cut-off the plan
    works with. None when the plan has no full charge.
    """
    slots = plan.slots
    for index in range(1, len(slots)):
        before = slots[index - 1]
        if (
            slots[index].temperature >= full - FULL_CHARGE_MARGIN
            and before.grid_kwh + before.solar_kwh > 0
        ):
            return index
    return None


@dataclass(slots=True)
class Attempt:
    """One heating to the cut-off: when, why, and its extra energy and cost.

    ``energy_kwh`` and ``cost`` are the metered final stretch; ``fill_cost``
    is the estimated extra cost of the fill that came before it.
    """

    reason: str
    started: datetime
    ended: datetime | None = None
    result: Result | None = None
    energy_kwh: float = 0.0
    cost: float = 0.0
    fill_cost: float = 0.0

    @property
    def total_cost(self) -> float:
        """Return the whole extra cost: the fill plus the final stretch."""
        return self.fill_cost + self.cost

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation."""
        return {
            "reason": self.reason,
            "started": self.started.isoformat(),
            "ended": None if self.ended is None else self.ended.isoformat(),
            "result": None if self.result is None else self.result.value,
            "energy_kwh": round(self.energy_kwh, 4),
            "cost": round(self.cost, 4),
            "fill_cost": round(self.fill_cost, 4),
            "total_cost": round(self.total_cost, 4),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Attempt:
        """Rebuild an attempt from :meth:`as_dict` output."""
        ended, result = data.get("ended"), data.get("result")
        return cls(
            reason=str(data["reason"]),
            started=datetime.fromisoformat(data["started"]),
            ended=datetime.fromisoformat(ended) if ended else None,
            result=Result(result) if result else None,
            energy_kwh=float(data.get("energy_kwh", 0.0)),
            cost=float(data.get("cost", 0.0)),
            fill_cost=float(data.get("fill_cost", 0.0)),
        )


class Recalibration:
    """The state of the recalibration (see the module docstring)."""

    def __init__(self) -> None:
        """Start with nothing needed."""
        self.status = Status.OFF
        self.max_cost = 0.0
        self.reason: str | None = None
        self.key: str | None = None
        # What the planner chose: when the tank must be full, how (sun, grid
        # or with something already planned) and the extra cost expected.
        self.planned: datetime | None = None
        self.source: str | None = None
        self.estimated_cost: float | None = None
        # Of that estimate, the fill; and when the heating that fills the
        # tank starts (None: the plan does not heat more for it).
        self.fill_cost = 0.0
        self.fill_begins: datetime | None = None
        self.evaluated: datetime | None = None
        # Since when it is needed and may be done (the wait for a full
        # charge of the plan counts from here), and the energy of the final
        # stretch of the last attempts.
        self.possible_since: datetime | None = None
        self.stretch_kwh: float | None = None
        # A fill that ended in no attempt, until the controller logs it.
        self.missed: Attempt | None = None
        self.running: Attempt | None = None
        self.last: Attempt | None = None
        self.last_attempt_day: date | None = None
        self.failures = 0
        self.failed_key: str | None = None
        self._cutoff: datetime | None = None
        self._given_up_told = False

    # ------------------------------------------------------------------
    # State
    # ------------------------------------------------------------------

    def update(
        self,
        now: datetime,
        today: date,
        *,
        max_cost: float,
        need: Need | None,
        blocked: bool,
        stable: bool,
        last_cutoff: datetime | None,
    ) -> bool:
        """Take one step; return True the first time it gives up.

        ``today``: the local day (one attempt a day). ``blocked``: nothing
        may be started now (away, a mode that does not act, maintenance,
        degraded mode, no probe, the backup without the probe, a boost).
        ``stable``: the probe has read for :data:`PROBE_STABLE`.
        """
        self.max_cost = max(0.0, max_cost)
        if last_cutoff is not None and last_cutoff != self._cutoff:
            # A cut-off, whoever heated: the failures are forgotten.
            self._cutoff = last_cutoff
            self.failures = 0
            self.failed_key = None
            self._given_up_told = False
        if self.running is not None:
            self.status = Status.RUNNING
            return False
        if self.max_cost <= 0:
            self._drop(Status.OFF)
            self.reason = self.key = self.possible_since = None
            return False
        if need is None:
            self._drop(Status.NOT_NEEDED)
            self.reason = self.key = self.possible_since = None
            return False
        if need.key != self.key:
            # Another reason for the same heating: what is planned for it
            # stands (the tank may be being filled already).
            self.reason, self.key = need.reason, need.key
            if self.failed_key != need.key:
                # A new reason: tried again.
                self.failures = 0
                self._given_up_told = False
        if self.status is Status.PLANNED and self.fill_started(now):
            assert self.planned is not None
            if now > self.planned + START_GRACE:
                # Paid for and never started: the attempt of the day.
                self._miss(now, today)
            elif blocked or not stable:
                # It cannot start now; the time holds while it may still.
                self._eligible = False
                return False
        if self.failures >= MAX_FAILURES:
            self._drop(Status.GIVEN_UP)
            told, self._given_up_told = self._given_up_told, True
            return not told
        if blocked or not stable or self.last_attempt_day == today:
            self._drop(Status.WAITING)
            return False
        if self.status not in (Status.PLANNED, Status.TOO_EXPENSIVE):
            self.status = Status.WAITING
        if (
            self.status is Status.PLANNED
            and self.planned is not None
            and now > self.planned + START_GRACE
        ):
            self._drop(Status.WAITING)
        self._eligible = True
        if self.possible_since is None:
            self.possible_since = now
        return False

    _eligible = False

    def _miss(self, now: datetime, today: date) -> None:
        """Close a fill that ended in no attempt as the attempt of the day."""
        self.last = self.missed = Attempt(
            self.reason or REASON_NO_CUTOFF,
            self.planned or now,
            ended=now,
            result=Result.MISSED,
            fill_cost=self.fill_cost,
        )
        self.last_attempt_day = today
        self.failures += 1
        self.failed_key = self.key

    def _drop(self, status: Status) -> None:
        """Forget what was planned."""
        self.status = status
        self.planned = self.source = None
        self.fill_cost, self.fill_begins = 0.0, None
        self.evaluated = None
        self._eligible = False
        if status is not Status.TOO_EXPENSIVE:
            self.estimated_cost = None

    @property
    def eligible(self) -> bool:
        """Return True while the planner may choose a time for it."""
        return self._eligible and self.running is None

    def fill_started(self, now: datetime) -> bool:
        """Return True once the heating that fills the tank for it has begun."""
        return (
            self.status is Status.PLANNED
            and self.source in OWN_TARGET
            and self.fill_begins is not None
            and now >= self.fill_begins
        )

    def held(self, now: datetime) -> bool:
        """Return True while the time chosen must not move.

        From the start of the heating that fills the tank, and for any
        source from the time itself, until it starts or is dropped.
        """
        return (
            self.status is Status.PLANNED
            and self.planned is not None
            and (now >= self.planned or self.fill_started(now))
        )

    def wait_over(self, now: datetime) -> bool:
        """Return True once a full charge of the plan is no longer waited for."""
        return (
            self.possible_since is not None
            and now - self.possible_since >= FULL_CHARGE_WAIT
        )

    def should_evaluate(self, now: datetime, *, force: bool = False) -> bool:
        """Return True when the time and the cost must be worked out again."""
        if not self.eligible or self.held(now):
            return False
        if (
            self.own_target
            and self.fill_begins is not None
            and self.fill_begins - now <= EVALUATE_INTERVAL
        ):
            # The fill is about to start: its cost is the one of the last
            # plan before it, so it is worked out with every plan.
            return True
        return (
            force or self.evaluated is None or now - self.evaluated >= EVALUATE_INTERVAL
        )

    @property
    def own_target(self) -> bool:
        """Return True if the plan needs a target of its own for it."""
        return (
            self.running is None
            and self.status is Status.PLANNED
            and self.source in OWN_TARGET
        )

    def plan(
        self,
        now: datetime,
        when: datetime,
        cost: float,
        source: str,
        *,
        fill_cost: float = 0.0,
        fill_begins: datetime | None = None,
    ) -> bool:
        """Set the time chosen; return True if it is new (worth a log entry).

        ``cost``: the whole extra cost expected (the fill and the final
        stretch); ``fill_cost``: the fill alone; ``fill_begins``: when the
        heating that fills the tank for it starts.
        """
        new = self.status is not Status.PLANNED or self.planned != when
        self.status = Status.PLANNED
        self.planned, self.source = when, source
        self.estimated_cost = cost
        self.fill_cost, self.fill_begins = max(0.0, fill_cost), fill_begins
        self.evaluated = now
        return new

    def too_expensive(self, now: datetime, cost: float) -> None:
        """Note that it would cost more than the limit; looked at again later."""
        self.status = Status.TOO_EXPENSIVE
        self.planned = self.source = None
        self.fill_cost, self.fill_begins = 0.0, None
        self.estimated_cost = cost
        self.evaluated = now

    def no_time(self, now: datetime) -> None:
        """Note that no time could be chosen now."""
        self.status = Status.WAITING
        self.planned = self.source = None
        self.fill_cost, self.fill_begins = 0.0, None
        self.estimated_cost = None
        self.evaluated = now

    def due(self, now: datetime) -> bool:
        """Return True when the planned recalibration must start."""
        return (
            self.eligible
            and self.status is Status.PLANNED
            and self.planned is not None
            and now >= self.planned
        )

    @property
    def may_start(self) -> bool:
        """Return True if an attempt may start now (not blocked, none today)."""
        return self.eligible

    # ------------------------------------------------------------------
    # An attempt
    # ------------------------------------------------------------------

    def start(self, now: datetime, today: date) -> Attempt:
        """Start the attempt of today."""
        # The fill it comes from, if the tank was being filled for it.
        fill = self.fill_cost if self.fill_started(now) else 0.0
        self.running = Attempt(self.reason or REASON_NO_CUTOFF, now, fill_cost=fill)
        self.last_attempt_day = today
        self.status = Status.RUNNING
        self.planned = self.source = None
        self.fill_cost, self.fill_begins = 0.0, None
        self._eligible = False
        return self.running

    def account(self, energy_kwh: float, price: float) -> None:
        """Add the energy the heater took during the attempt, at its price."""
        if self.running is None or energy_kwh <= 0:
            return
        self.running.energy_kwh += energy_kwh
        self.running.cost += energy_kwh * max(0.0, price)

    @property
    def over_budget(self) -> bool:
        """Return True once the whole extra cost reaches the limit.

        The fill plus the metered final stretch; and at once with the limit
        set to zero meanwhile.
        """
        return self.running is not None and (
            self.max_cost <= 0 or self.running.total_cost >= self.max_cost
        )

    def finish(self, now: datetime, result: Result) -> Attempt | None:
        """End the attempt in progress; return it."""
        attempt = self.running
        if attempt is None:
            return None
        attempt.ended, attempt.result = now, result
        self.running = None
        self.last = attempt
        if result is Result.CUTOFF:
            self.failures = 0
            self.failed_key = None
            self.stretch_kwh = attempt.energy_kwh
        elif result in (Result.TIMEOUT, Result.BUDGET):
            self.failures += 1
            self.failed_key = self.key
            # It needs at least what this one took.
            self.stretch_kwh = max(self.stretch_kwh or 0.0, attempt.energy_kwh)
        self.status = Status.WAITING
        self.estimated_cost = None
        return attempt

    # ------------------------------------------------------------------
    # Entities and persistence
    # ------------------------------------------------------------------

    def attributes(self) -> dict[str, Any]:
        """Return what the model status entity shows."""
        return {
            "recalibration": self.status.value,
            "recalibration_reason": self.reason,
            "recalibration_time": None
            if self.planned is None
            else self.planned.isoformat(),
            "recalibration_source": self.source,
            "recalibration_estimated_cost": None
            if self.estimated_cost is None
            else round(self.estimated_cost, 3),
            "recalibration_max_cost": round(self.max_cost, 2),
            "recalibration_failures": self.failures,
            "recalibration_running": None
            if self.running is None
            else self.running.as_dict(),
            "last_recalibration": None if self.last is None else self.last.as_dict(),
        }

    def as_dict(self) -> dict[str, Any]:
        """Return the state that must survive a restart."""
        return {
            "status": self.status.value,
            "reason": self.reason,
            "key": self.key,
            "planned": None if self.planned is None else self.planned.isoformat(),
            "source": self.source,
            "estimated_cost": self.estimated_cost,
            "fill_cost": self.fill_cost,
            "fill_begins": None
            if self.fill_begins is None
            else self.fill_begins.isoformat(),
            "possible_since": None
            if self.possible_since is None
            else self.possible_since.isoformat(),
            "stretch_kwh": self.stretch_kwh,
            "evaluated": None if self.evaluated is None else self.evaluated.isoformat(),
            "running": None if self.running is None else self.running.as_dict(),
            "last": None if self.last is None else self.last.as_dict(),
            "last_attempt_day": None
            if self.last_attempt_day is None
            else self.last_attempt_day.isoformat(),
            "failures": self.failures,
            "failed_key": self.failed_key,
            "cutoff": None if self._cutoff is None else self._cutoff.isoformat(),
            "given_up_told": self._given_up_told,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Recalibration:
        """Restore the state saved with :meth:`as_dict`.

        Raises ValueError if the data is not usable.
        """
        state = cls()
        try:

            def moment(key: str) -> datetime | None:
                value = data.get(key)
                return datetime.fromisoformat(value) if value else None

            state.status = Status(data.get("status", Status.OFF.value))
            state.reason = data.get("reason")
            state.key = data.get("key")
            state.planned = moment("planned")
            state.source = data.get("source")
            cost = data.get("estimated_cost")
            state.estimated_cost = None if cost is None else float(cost)
            state.fill_cost = float(data.get("fill_cost") or 0.0)
            state.fill_begins = moment("fill_begins")
            state.possible_since = moment("possible_since")
            stretch = data.get("stretch_kwh")
            state.stretch_kwh = None if stretch is None else float(stretch)
            state.evaluated = moment("evaluated")
            if running := data.get("running"):
                state.running = Attempt.from_dict(running)
            if last := data.get("last"):
                state.last = Attempt.from_dict(last)
            if day := data.get("last_attempt_day"):
                state.last_attempt_day = date.fromisoformat(day)
            state.failures = int(data.get("failures", 0))
            state.failed_key = data.get("failed_key")
            state._cutoff = moment("cutoff")
            state._given_up_told = bool(data.get("given_up_told", False))
        except (KeyError, TypeError, ValueError, AttributeError) as err:
            raise ValueError(f"invalid recalibration data: {err}") from err
        return state
