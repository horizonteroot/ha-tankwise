"""The tank probe is lost: a prudent estimate, and a backup for one appointment.

While the probe gives no data the tank model is frozen. Two things happen
here instead:

* **The estimate.** The state of the tank is carried on from the last
  reliable reading with what is still measured: the learned heat losses, the
  energy the element really took and the water drawn (the hot water meter;
  without one, the prudent demand of the usage profile). It comes with an
  uncertainty that grows with the time and with the litres drawn, and that
  uncertainty is always subtracted from the water available. It is an
  estimate: it is never published as a measurement and nothing is learned
  from it.
* **The backup** (an option, off by default): heating for the next active
  appointment without the probe. Then the only temperature limit is the
  thermostat of the water heater itself, so every condition of
  :class:`Hold` must be met, and the heating is bounded: an energy budget
  for the outage, the cut-off of the thermostat, the energy and the time the
  estimate gives the tank to reach its cut-off, the outlet probe when there
  is one, and a longest time without the probe.

The backup only covers the next appointment that starts within the longest
time without the probe, or just after it. It runs the grid heatings the plan
already had for it, only for what the estimate says is missing, adds the
cheapest slots that arrive in time when that is not enough, and makes the
last check of the guardian with the prudent litres. Nothing else is heated:
no anti-legionella cycle, no cut-off calibration, no rescue for the rest of
the day.

This module is pure Python and must not import Home Assistant.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

from .guardian import START_DEADBAND_L, Guarded
from .tank import REASON_DATA_GAP, ModelStatus, TankState

SLOT = timedelta(minutes=15)
# The learned cut-off is trusted with this many samples, the last one seen
# not longer ago than this.
MIN_CUTOFF_SAMPLES = 3
MAX_CUTOFF_AGE = timedelta(days=14)
# An appointment that starts this long after the longest time without the
# probe is still covered ("just after"); the heating itself never goes past
# that time.
JUST_AFTER = timedelta(hours=1)
# Uncertainty of the estimate (useful litres): a base, a part that grows with
# the time, and a share of the litres drawn (larger when they are not
# measured but taken from the usage profile).
UNCERTAINTY_BASE_L = 2.0
UNCERTAINTY_PER_HOUR_L = 1.5
UNCERTAINTY_METERED_SHARE = 0.10
UNCERTAINTY_PROFILE_SHARE = 0.30
# Added, fixed, when the estimate starts from a model that was "uncertain"
# after an earlier outage (see :func:`gap_only`): the tank was followed with
# the probe since then, but not anchored to a heating to the cut-off.
UNCERTAINTY_UNANCHORED_L = 10.0
# The estimate gives the tank for full and the element still draws power:
# the thermostat gets this much energy, or this long, to cut.
OVERRUN_KWH = 0.5
OVERRUN_TIME = timedelta(minutes=20)
# Less than this (kWh) is not worth a slot.
MIN_EXTRA_KWH = 0.05
# No heating starts with the estimate this close to the cut-off (kWh): the
# thermostat would not even close.
MIN_START_KWH = 0.3
# The notice of an appointment with the probe still down: this long before.
NOTICE_LEAD = timedelta(hours=2)
# The probe is back: this many readings, a minute apart at least, within
# this spread (°C), before it is trusted again.
STABLE_READINGS = 3
STABLE_SPREAD = 3.0
STABLE_INTERVAL = timedelta(seconds=50)
# A probe lost again this soon after it came back is the same outage going
# on (a device that keeps restarting): its counters and its limits stand,
# the backup does not wait again, and the probe must then stay up this long
# before it is trusted.
FLAP_WINDOW = timedelta(minutes=30)
FLAP_STABLE = timedelta(minutes=5)
# A model left "uncertain" by an earlier outage is accepted when the probe
# had given reliable readings for this long, without a break, before the
# new outage. Not shorter than FLAP_WINDOW: an outage that follows sooner is
# the same one going on, with its counters and its limits.
RETURN_STABLE = timedelta(minutes=30)
# Reliable readings further apart than this are not one run (a restart of
# Home Assistant, a reload): the count starts again. It is the time after
# which a silent probe is given up.
RELIABLE_GAP = timedelta(minutes=10)

EVENT_STARTED = "started"
EVENT_ENDED = "ended"
EVENT_STOPPED = "stopped"
EVENT_APPOINTMENT = "appointment"

# Why a heating of the backup runs.
SOURCE_PLANNED = "planned"
SOURCE_CHEAPEST = "cheapest"
SOURCE_GUARDIAN = "guardian"

# How an appointment stands with the probe down (the notice).
COVER_COVERED = "covered"
COVER_BACKUP = "backup"
COVER_CHECK = "check"


class Hold(StrEnum):
    """Why the backup does not act."""

    OPTION_OFF = "option_off"
    WAITING = "waiting"  # the probe is not given up yet
    MODE = "mode"  # shadow, off or holiday: the mode does not heat
    AWAY = "away"
    NOT_CALIBRATED = "not_calibrated"
    # Uncertain after an earlier outage, and the probe has not been back
    # for long enough.
    PROBE_UNSTABLE = "probe_unstable"
    CUTOFF_NOT_LEARNED = "cutoff_not_learned"
    CUTOFF_OLD = "cutoff_old"
    TOO_HOT = "too_hot"  # the last reading was not below the safety maximum
    NO_POWER = "no_power"
    NO_REGULATOR = "no_regulator"
    SAFETY_CUT = "safety_cut"
    NO_ESTIMATE = "no_estimate"
    STOPPED = "stopped"  # a limit stopped it: not tried again in this outage
    EXPIRED = "expired"  # the longest time without the probe has passed
    NO_APPOINTMENT = "no_appointment"


class Stop(StrEnum):
    """A limit that stopped a heating of the backup."""

    OVERRUN = "overrun"  # past the energy or time to the cut-off, still drawing
    BUDGET = "budget"  # the energy budget of the outage is spent
    OUTLET_HOT = "outlet_hot"  # the outlet probe is above the safety maximum
    # The tank probe, back but not trusted yet, reads the safety maximum.
    PROBE_HOT = "probe_hot"
    POWER_LOST = "power_lost"
    REGULATOR_LOST = "regulator_lost"
    SAFETY_CUT = "safety_cut"
    DEADLINE = "deadline"  # the longest time without the probe


# Limits after which the backup does not heat again in the same outage.
LATCHED_STOPS = frozenset({Stop.OVERRUN, Stop.BUDGET, Stop.OUTLET_HOT, Stop.PROBE_HOT})
_HOLD_STOPS = {
    Hold.NO_POWER: Stop.POWER_LOST,
    Hold.NO_REGULATOR: Stop.REGULATOR_LOST,
    Hold.SAFETY_CUT: Stop.SAFETY_CUT,
    Hold.EXPIRED: Stop.DEADLINE,
}


def uncertainty_liters(
    elapsed: timedelta,
    drawn_liters: float,
    *,
    metered: bool,
    unanchored: bool = False,
) -> float:
    """Uncertainty of the estimate (useful litres) after ``elapsed``.

    It grows with the time without the probe and with the litres drawn
    meanwhile, more when those litres come from the usage profile.
    ``unanchored``: the estimate starts from an uncertain model, which adds
    a fixed margin.
    """
    hours = max(0.0, elapsed.total_seconds() / 3600)
    share = UNCERTAINTY_METERED_SHARE if metered else UNCERTAINTY_PROFILE_SHARE
    return (
        UNCERTAINTY_BASE_L
        + UNCERTAINTY_PER_HOUR_L * hours
        + share * max(0.0, drawn_liters)
        + (UNCERTAINTY_UNANCHORED_L if unanchored else 0.0)
    )


def gap_only(tank: TankState | None, *, losses_learned: bool) -> bool:
    """Return True if only an earlier gap in the data keeps the model uncertain.

    The model had been calibrated before that gap (a heating to the cut-off
    and the heat losses learned), so it would be "calibrated" but for the
    gap. Never calibrated, a new water heater, "learning" or any other
    reason: False.
    """
    if tank is None or not tank.available or not losses_learned:
        return False
    if tank.status is not ModelStatus.UNCERTAIN:
        return False
    if tank.status_reason != REASON_DATA_GAP or tank.calibration_count <= 0:
        return False
    calibrated, since = tank.last_calibration, tank.uncertain_since
    return calibrated is None or since is None or calibrated <= since


@dataclass(frozen=True, slots=True)
class Estimate:
    """The tank as estimated without the probe."""

    timestamp: datetime
    since: datetime  # the last reliable reading
    liters: float  # useful litres, best estimate
    uncertainty_liters: float
    temperature: float  # mean of the tank (°C)
    full_temperature: float  # mean of a full tank (°C)
    # Element energy (kWh) to take the tank to its cut-off, and for one more
    # useful litre.
    to_cutoff_kwh: float
    kwh_per_liter: float
    # Litres and energy drawn since the last reading, and whether a meter
    # counted them (False: the prudent demand of the usage profile).
    drawn_liters: float = 0.0
    drawn_kwh: float = 0.0
    metered: bool = False
    # Element energy measured since the last reading (kWh).
    heat_kwh: float = 0.0
    # The outlet and inlet probes took part (they were available).
    outlet_used: bool = False
    # Standing losses of a full tank (kW): what keeping it hot costs.
    loss_kw: float = 0.0
    # Useful litres the model gives after so much more element energy:
    # (kWh, litres) points, rising, up to the cut-off. Heating does not add
    # litres evenly (in a tank in two layers the cold one warms up first).
    heat_curve: tuple[tuple[float, float], ...] = ()

    @property
    def prudent_liters(self) -> float:
        """Useful litres less the uncertainty: what TankWise counts on."""
        return max(0.0, self.liters - self.uncertainty_liters)

    def heat_for(self, prudent_liters: float) -> float:
        """Element energy (kWh) for the prudent litres to reach a value.

        Never more than what takes the tank to its cut-off.
        """
        target = prudent_liters + self.uncertainty_liters
        if target <= self.liters:
            return 0.0
        ceiling = max(0.0, self.to_cutoff_kwh)
        if not self.heat_curve:
            return min(ceiling, (target - self.liters) * self.kwh_per_liter)
        before = (0.0, self.liters)
        for kwh, liters in self.heat_curve:
            if liters >= target:
                span = liters - before[1]
                share = (target - before[1]) / span if span > 0 else 1.0
                return min(ceiling, before[0] + share * (kwh - before[0]))
            before = (kwh, liters)
        return ceiling  # not even a full tank holds them

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation."""
        return {
            "estimated": True,
            "timestamp": self.timestamp.isoformat(),
            "since": self.since.isoformat(),
            "liters": round(self.liters, 1),
            "uncertainty_liters": round(self.uncertainty_liters, 1),
            "prudent_liters": round(self.prudent_liters, 1),
            "temperature": round(self.temperature, 1),
            "drawn_liters": round(self.drawn_liters, 1),
            "drawn_kwh": round(self.drawn_kwh, 3),
            "draws_metered": self.metered,
            "heat_kwh": round(self.heat_kwh, 3),
            "outlet_used": self.outlet_used,
        }


@dataclass(frozen=True, slots=True)
class PlannedHeat:
    """A slot of the plan in force that heats from the grid."""

    start: datetime
    kwh: float


@dataclass(frozen=True, slots=True)
class FallbackInput:
    """What the backup sees at one step."""

    now: datetime
    enabled: bool  # the option
    max_time: timedelta  # longest time without the probe
    min_outage: timedelta  # the probe is given up after this long
    acts: bool  # the mode heats from the grid (auto, eco, comfort)
    away: bool
    power: float | None
    manual: bool | None
    safety_cut: bool | None
    max_temperature: float
    power_threshold: float
    estimate: Estimate | None
    cutoff_samples: int
    last_cutoff: datetime | None
    # The next start of each active appointment (none while suspended).
    appointments: Sequence[Guarded] = ()
    extra_liters: float = 0.0  # the reserve plus the margin after shortages
    lead: timedelta = timedelta(0)  # the last check of the guardian (0: none)
    # Grid heatings of the plan in force, and the purchase price per slot.
    planned: Sequence[PlannedHeat] = ()
    prices: Sequence[tuple[datetime, float]] = ()
    heater_power_w: float = 0.0
    # Element energy measured since the previous step (kWh) and its price.
    heat_kwh: float = 0.0
    price: float | None = None
    # Outlet probe now (None: none, or not available).
    outlet_temperature: float | None = None


@dataclass(frozen=True, slots=True)
class FallbackEvent:
    """Something to log or to tell."""

    kind: str
    data: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class FallbackDecision:
    """What the backup wants at one step."""

    # The conditions hold: the controller may heat without the probe.
    armed: bool = False
    heat: bool = False
    hold: Hold | None = None
    events: tuple[FallbackEvent, ...] = ()


@dataclass(slots=True)
class Blind:
    """One outage of the probe: what must survive a restart."""

    since: datetime  # the last reliable reading
    last_temperature: float | None = None
    # The model was fit for the backup before the outage: calibrated, or
    # uncertain only by an earlier outage with the probe back for long
    # enough since (then ``unanchored``: the estimate carries a margin).
    calibrated: bool = False
    unanchored: bool = False
    # Not fit only because the probe had not been back for long enough.
    unstable: bool = False
    updated: datetime | None = None
    # The backup: energy, cost and time it has heated in this outage.
    energy_kwh: float = 0.0
    cost: float = 0.0
    heating_seconds: float = 0.0
    heating: bool = False
    heating_since: datetime | None = None
    source: str | None = None
    # The appointment covered (id, name, start) and the energy it needed
    # when the backup took it, with the energy drawn by then.
    appointment: tuple[str, str, datetime] | None = None
    need_kwh: float | None = None
    need_drawn_kwh: float = 0.0
    budget_kwh: float | None = None
    stopped: Stop | None = None
    # The estimate reached the cut-off: the energy spent and the time then.
    full_energy_kwh: float | None = None
    full_since: datetime | None = None
    cutoffs: int = 0
    last_cutoff: datetime | None = None
    guarding: bool = False
    # The slot in progress: its start, whether it heats (1 or 0) and why.
    slot: tuple[datetime, float, str] | None = None
    # Notices already sent: appointments ("id@start") and limits.
    notified: list[str] = field(default_factory=list)
    hold: Hold | None = None
    # Times the probe came back and was lost again within FLAP_WINDOW.
    flaps: int = 0
    # Readings since the probe came back, until it is trusted again, and
    # the first of them.
    confirming: list[tuple[datetime, float]] = field(default_factory=list)
    confirming_since: datetime | None = None
    # The highest of them, also of the ones that came too close together.
    returned: float | None = None

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation."""
        appointment = self.appointment
        return {
            "since": self.since.isoformat(),
            "last_temperature": self.last_temperature,
            "calibrated": self.calibrated,
            "unanchored": self.unanchored,
            "unstable": self.unstable,
            "updated": _iso(self.updated),
            "energy_kwh": self.energy_kwh,
            "cost": self.cost,
            "heating_seconds": self.heating_seconds,
            "heating": self.heating,
            "heating_since": _iso(self.heating_since),
            "source": self.source,
            "appointment": None
            if appointment is None
            else [appointment[0], appointment[1], appointment[2].isoformat()],
            "need_kwh": self.need_kwh,
            "need_drawn_kwh": self.need_drawn_kwh,
            "budget_kwh": self.budget_kwh,
            "stopped": self.stopped.value if self.stopped else None,
            "full_energy_kwh": self.full_energy_kwh,
            "full_since": _iso(self.full_since),
            "cutoffs": self.cutoffs,
            "last_cutoff": _iso(self.last_cutoff),
            "guarding": self.guarding,
            "slot": None
            if self.slot is None
            else [self.slot[0].isoformat(), self.slot[1], self.slot[2]],
            "notified": list(self.notified),
            "hold": self.hold.value if self.hold else None,
            "flaps": self.flaps,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Blind:
        """Rebuild an outage from :meth:`as_dict` output."""
        appointment = data.get("appointment")
        slot = data.get("slot")
        stopped = data.get("stopped")
        hold = data.get("hold")
        temperature = data.get("last_temperature")
        need = data.get("need_kwh")
        budget = data.get("budget_kwh")
        full = data.get("full_energy_kwh")
        return cls(
            since=datetime.fromisoformat(data["since"]),
            last_temperature=None if temperature is None else float(temperature),
            calibrated=bool(data.get("calibrated", False)),
            unanchored=bool(data.get("unanchored", False)),
            unstable=bool(data.get("unstable", False)),
            updated=_moment(data.get("updated")),
            energy_kwh=float(data.get("energy_kwh", 0.0)),
            cost=float(data.get("cost", 0.0)),
            heating_seconds=float(data.get("heating_seconds", 0.0)),
            heating=bool(data.get("heating", False)),
            heating_since=_moment(data.get("heating_since")),
            source=data.get("source"),
            appointment=None
            if not appointment
            else (
                str(appointment[0]),
                str(appointment[1]),
                datetime.fromisoformat(appointment[2]),
            ),
            need_kwh=None if need is None else float(need),
            need_drawn_kwh=float(data.get("need_drawn_kwh", 0.0)),
            budget_kwh=None if budget is None else float(budget),
            stopped=Stop(stopped) if stopped else None,
            full_energy_kwh=None if full is None else float(full),
            full_since=_moment(data.get("full_since")),
            cutoffs=int(data.get("cutoffs", 0)),
            last_cutoff=_moment(data.get("last_cutoff")),
            guarding=bool(data.get("guarding", False)),
            slot=None
            if not slot
            else (datetime.fromisoformat(slot[0]), float(slot[1]), str(slot[2])),
            notified=[str(item) for item in data.get("notified") or []],
            hold=Hold(hold) if hold else None,
            flaps=int(data.get("flaps", 0)),
        )


class ProbeFallback:
    """Follow the outages of the probe and decide the backup."""

    def __init__(self) -> None:
        """Start with the probe working."""
        self.blind: Blind | None = None
        # The last reliable reading (time, °C), while the probe works.
        self.last_reading: tuple[datetime, float] | None = None
        # Since when the reliable readings come without a break. None: not
        # known (nothing stored), so no time is taken for granted.
        self.reliable_since: datetime | None = None
        # The last outage that ended: the estimate against the measurement.
        self.last_report: dict[str, Any] | None = None
        # The outage that ended last, and when: one that follows soon goes
        # on from it.
        self.recent: tuple[datetime, Blind] | None = None

    # ------------------------------------------------------------------
    # The probe goes and comes back
    # ------------------------------------------------------------------

    def reading(self, now: datetime, temperature: float) -> None:
        """A reliable reading of the probe."""
        last = self.last_reading
        if (
            self.blind is not None  # trusted again from this reading
            or self.reliable_since is None
            or last is None
            or now - last[0] > RELIABLE_GAP
        ):
            self.reliable_since = now
        self.last_reading = (now, temperature)

    def reliable_for(self) -> timedelta | None:
        """How long the reliable readings came without a break; None: unknown."""
        if self.reliable_since is None or self.last_reading is None:
            return None
        return self.last_reading[0] - self.reliable_since

    def _outage(self, now: datetime, calibrated: bool, gap_only: bool) -> Blind:
        """Return the outage that starts now; nothing is changed here."""
        since, temperature = self.last_reading or (now, None)
        reliable = self.reliable_for()
        stable = reliable is not None and reliable >= RETURN_STABLE
        accepted = gap_only and not calibrated
        blind = Blind(
            since=since,
            last_temperature=temperature,
            calibrated=calibrated or (accepted and stable),
            unanchored=accepted,
            unstable=accepted and not stable,
        )
        recent = self.recent
        if recent is not None and now - recent[0] <= FLAP_WINDOW:
            # The same outage goes on: what bounds the backup stands.
            old = recent[1]
            # It was fit before, so it still is; unless the model went
            # uncertain in between, which asks for the stable time.
            if old.calibrated and (old.unanchored or not blind.unstable):
                blind.calibrated = True
                blind.unanchored = blind.unanchored or old.unanchored
                blind.unstable = False
            blind.flaps = old.flaps + 1
            blind.energy_kwh = old.energy_kwh
            blind.cost = old.cost
            blind.heating_seconds = old.heating_seconds
            blind.appointment = old.appointment
            blind.need_kwh = old.need_kwh
            blind.budget_kwh = old.budget_kwh
            blind.stopped = old.stopped
            blind.cutoffs = old.cutoffs
            blind.last_cutoff = old.last_cutoff
            blind.notified = list(old.notified)
        return blind

    def lost(self, now: datetime, *, calibrated: bool, gap_only: bool = False) -> Blind:
        """No reliable reading now: the outage in progress (a new one, or it).

        ``calibrated``: the model is calibrated. ``gap_only``: it is
        uncertain only by an earlier gap in the data (:func:`gap_only`);
        then it is accepted if the probe had been reliable for
        ``RETURN_STABLE`` before this outage.
        """
        if self.blind is None:
            self.blind = self._outage(now, calibrated, gap_only)
            self.recent = None
        self.blind.confirming.clear()
        self.blind.confirming_since = None
        self.blind.returned = None
        return self.blind

    def ready(
        self, data: FallbackInput, *, calibrated: bool, gap_only: bool = False
    ) -> Hold | None:
        """With the probe working: would the backup act if it were lost now?

        None: it would, for an appointment within its time. Otherwise the
        first condition that is not met, the same ones as in an outage; the
        ones that only an outage can tell (the estimate, the time without
        the probe, the appointment) are left out.
        """
        blind = self._outage(data.now, calibrated, gap_only)
        return self._hold(blind, data, None, given_up=True, preview=True)

    def confirm(self, now: datetime, temperature: float) -> bool:
        """A reading after an outage; True once the probe can be trusted.

        The device of the probe may restart several times in a row: several
        readings, a minute apart, close to each other.
        """
        blind = self.blind
        if blind is None:
            return True
        blind.returned = max(temperature, blind.returned or temperature)
        readings = blind.confirming
        if readings and now - readings[-1][0] < STABLE_INTERVAL:
            return False
        readings.append((now, temperature))
        blind.confirming_since = blind.confirming_since or now
        del readings[:-STABLE_READINGS]
        values = [value for _, value in readings]
        return (
            len(readings) >= STABLE_READINGS
            and max(values) - min(values) <= STABLE_SPREAD
            and (blind.flaps == 0 or now - blind.confirming_since >= FLAP_STABLE)
        )

    def recovered(
        self,
        now: datetime,
        *,
        estimate: Estimate | None,
        measured_liters: float | None,
        measured_temperature: float | None,
    ) -> dict[str, Any] | None:
        """The probe is trusted again: close the outage and keep its report."""
        blind, self.blind = self.blind, None
        if blind is None:
            return None
        blind.heating = False
        blind.heating_since = None
        self.recent = (now, blind)
        report: dict[str, Any] = {
            "since": blind.since.isoformat(),
            "recovered": now.isoformat(),
            "minutes": round((now - blind.since).total_seconds() / 60, 1),
            "backup_energy_kwh": round(blind.energy_kwh, 3),
            "backup_cost": round(blind.cost, 4),
            "backup_minutes": round(blind.heating_seconds / 60, 1),
            "backup_stopped": blind.stopped.value if blind.stopped else None,
            "probe_returns": blind.flaps,
            "thermostat_cutoffs": blind.cutoffs,
            "estimated_liters": None,
            "prudent_liters": None,
            "measured_liters": _rounded(measured_liters),
            "error_liters": None,
            "estimated_temperature": None,
            "measured_temperature": _rounded(measured_temperature),
            "error_temperature": None,
        }
        if estimate is not None:
            report["estimated_liters"] = round(estimate.liters, 1)
            report["prudent_liters"] = round(estimate.prudent_liters, 1)
            report["estimated_temperature"] = round(estimate.temperature, 1)
            if measured_liters is not None:
                # Positive: the estimate promised more than there was.
                report["error_liters"] = round(estimate.liters - measured_liters, 1)
            if measured_temperature is not None:
                report["error_temperature"] = round(
                    estimate.temperature - measured_temperature, 1
                )
        self.last_report = report
        return report

    def on_cutoff(self, now: datetime) -> None:
        """The thermostat cut during a heating of the backup: the tank is full."""
        blind = self.blind
        if blind is None:
            return
        blind.cutoffs += 1
        blind.last_cutoff = now
        blind.full_energy_kwh = None
        blind.full_since = None
        blind.guarding = False
        blind.slot = None
        blind.heating = False
        blind.heating_since = None

    # ------------------------------------------------------------------
    # Decision
    # ------------------------------------------------------------------

    def decide(self, data: FallbackInput) -> FallbackDecision:
        """Take one step of the outage in progress."""
        blind = self.blind
        if blind is None:
            return FallbackDecision()
        now = data.now
        events: list[FallbackEvent] = []
        elapsed = (
            (now - blind.updated).total_seconds() if blind.updated is not None else 0.0
        )
        blind.updated = now
        if blind.heating:
            blind.energy_kwh += max(0.0, data.heat_kwh)
            blind.cost += max(0.0, data.heat_kwh) * (data.price or 0.0)
            blind.heating_seconds += max(0.0, min(elapsed, 300.0))

        given_up = blind.flaps > 0 or now - blind.since >= data.min_outage
        appointment = self._appointment(blind, data) if given_up else None
        if (
            data.enabled
            and blind.stopped is None
            and blind.returned is not None
            and blind.returned >= data.max_temperature
        ):
            # One reading of the returning probe at the safety maximum is
            # enough: nothing more is heated without it in this outage. A
            # low one changes nothing.
            blind.stopped = Stop.PROBE_HOT
            if blind.heating:
                self._stop(blind, events, Stop.PROBE_HOT, now)
        hold = self._hold(blind, data, appointment, given_up)
        if hold is None and (stop := self._limit(blind, data)) is not None:
            if stop in LATCHED_STOPS:
                blind.stopped = stop
            hold = Hold.STOPPED
            self._stop(blind, events, stop, now)
        elif hold in _HOLD_STOPS and blind.heating:
            self._stop(blind, events, _HOLD_STOPS[hold], now)

        if given_up:
            # Told for the next appointment, covered by the backup or not.
            upcoming = min(
                (item for item in data.appointments if item.start > now),
                key=lambda item: item.start,
                default=None,
            )
            if upcoming is not None:
                covers = hold is None and upcoming is appointment
                self._notice(blind, data, upcoming, covers, events)

        if hold is not None:
            if blind.heating:
                self._end(blind, events, hold.value, now)
            blind.hold = hold
            blind.guarding = False
            return FallbackDecision(hold=hold, events=tuple(events))

        assert appointment is not None and data.estimate is not None
        blind.hold = None
        heat, source = self._schedule(blind, data, appointment)
        if heat and not blind.heating:
            blind.heating = True
            blind.heating_since = now
            blind.source = source
            events.append(
                FallbackEvent(
                    EVENT_STARTED,
                    {
                        "source": source,
                        "name": appointment.name,
                        "due": appointment.start,
                        "liters": data.estimate.prudent_liters,
                        "needed": appointment.liters + data.extra_liters,
                        "budget_kwh": blind.budget_kwh,
                    },
                )
            )
        elif not heat and blind.heating:
            self._end(blind, events, blind.source or SOURCE_PLANNED, now)
        return FallbackDecision(armed=True, heat=heat, events=tuple(events))

    def deadline(self, max_time: timedelta) -> datetime | None:
        """Until when the backup may heat in the outage in progress."""
        return None if self.blind is None else self.blind.since + max_time

    def _appointment(self, blind: Blind, data: FallbackInput) -> Guarded | None:
        """The next active appointment within the time without the probe."""
        limit = blind.since + data.max_time + JUST_AFTER
        upcoming = sorted(
            (item for item in data.appointments if data.now < item.start <= limit),
            key=lambda item: item.start,
        )
        return upcoming[0] if upcoming else None

    def _hold(
        self,
        blind: Blind,
        data: FallbackInput,
        appointment: Guarded | None,
        given_up: bool,
        *,
        preview: bool = False,
    ) -> Hold | None:
        """Return the first condition of the backup that is not met.

        ``preview``: before an outage (:meth:`ready`).
        """
        now = data.now
        if not data.enabled:
            return Hold.OPTION_OFF
        if not given_up:
            return Hold.WAITING
        if not data.acts:
            return Hold.MODE
        if data.away:
            return Hold.AWAY
        if not blind.calibrated:
            return Hold.PROBE_UNSTABLE if blind.unstable else Hold.NOT_CALIBRATED
        if data.cutoff_samples < MIN_CUTOFF_SAMPLES:
            return Hold.CUTOFF_NOT_LEARNED
        if data.last_cutoff is None or now - data.last_cutoff > MAX_CUTOFF_AGE:
            return Hold.CUTOFF_OLD
        if (
            blind.last_temperature is None
            or blind.last_temperature >= data.max_temperature
        ):
            return Hold.TOO_HOT
        if data.safety_cut is not False:
            return Hold.SAFETY_CUT
        if data.manual is None:
            return Hold.NO_REGULATOR
        if data.power is None:
            return Hold.NO_POWER
        if data.estimate is None and not preview:
            return Hold.NO_ESTIMATE
        if blind.stopped is not None:
            return Hold.STOPPED
        if preview:
            return None
        if now >= blind.since + data.max_time:
            return Hold.EXPIRED
        if appointment is None:
            return Hold.NO_APPOINTMENT
        return None

    def _limit(self, blind: Blind, data: FallbackInput) -> Stop | None:
        """Return the limit reached now, if any (the conditions hold)."""
        estimate = data.estimate
        assert estimate is not None
        if (
            data.outlet_temperature is not None
            and data.outlet_temperature > data.max_temperature
        ):
            return Stop.OUTLET_HOT
        drawing = data.power is not None and data.power > data.power_threshold
        if estimate.to_cutoff_kwh <= 0:
            if blind.full_energy_kwh is None or blind.full_since is None:
                blind.full_energy_kwh = blind.energy_kwh
                blind.full_since = data.now
            elif (
                blind.heating
                and drawing
                and (
                    blind.energy_kwh - blind.full_energy_kwh > OVERRUN_KWH
                    or data.now - blind.full_since > OVERRUN_TIME
                )
            ):
                # The thermostat should have cut by now.
                return Stop.OVERRUN
        else:
            blind.full_energy_kwh = None
            blind.full_since = None
        if (
            blind.heating
            and blind.budget_kwh is not None
            and blind.energy_kwh >= blind.budget_kwh
        ):
            return Stop.BUDGET
        return None

    def _schedule(
        self, blind: Blind, data: FallbackInput, appointment: Guarded
    ) -> tuple[bool, str]:
        """Return whether to heat now for the appointment, and why.

        Only what the prudent litres still miss is heated. It goes first to
        the slots in which the plan already heated from the grid before the
        appointment, in their order; what does not fit there goes to the
        cheapest slots that end before the appointment (the latest ones
        among equals). Inside the lead of the guardian the last check heats
        until the prudent litres cover the appointment.
        """
        estimate = data.estimate
        assert estimate is not None
        now = data.now
        power_kw = data.heater_power_w / 1000
        needed = appointment.liters + data.extra_liters
        missing_kwh = estimate.heat_for(needed)
        first = _slot_start(now)
        end = min(appointment.start, blind.since + data.max_time)
        capacity = power_kw * SLOT.total_seconds() / 3600

        key = (appointment.id, appointment.name, appointment.start)
        if blind.appointment != key:
            # Taken now: what it lacks, with the heat the tank loses until
            # then, is the base of the budget.
            hours = max(0.0, (appointment.start - now).total_seconds() / 3600)
            base = missing_kwh + estimate.loss_kw * hours
            blind.need_kwh = (blind.need_kwh or 0.0) + base
            if blind.appointment is None:
                blind.need_drawn_kwh = estimate.drawn_kwh
            blind.appointment = key
            blind.guarding = False
        margin_kwh = (
            uncertainty_liters(
                appointment.start - blind.since,
                estimate.drawn_liters,
                metered=estimate.metered,
                unanchored=blind.unanchored,
            )
            * estimate.kwh_per_liter
        )
        by_need = (
            (blind.need_kwh or 0.0)
            + margin_kwh
            + max(0.0, estimate.drawn_kwh - blind.need_drawn_kwh)
        )
        by_cutoff = blind.energy_kwh + max(0.0, estimate.to_cutoff_kwh) + OVERRUN_KWH
        blind.budget_kwh = min(by_need, by_cutoff)
        if blind.energy_kwh >= blind.budget_kwh or capacity <= 0:
            return False, SOURCE_PLANNED

        def room(start: datetime) -> float:
            if start != first:
                return capacity
            # Only what is left of the slot in progress.
            return power_kw * (first + SLOT - now).total_seconds() / 3600

        left = missing_kwh
        allocated: dict[datetime, str] = {}
        if blind.heating and blind.slot is not None and blind.slot[0] == first:
            # A slot in which it already heats goes on while more is missing.
            allocated[first] = blind.slot[2]
            left -= room(first)
        planned = sorted(
            item.start
            for item in data.planned
            if first <= item.start < end and item.kwh > 0
        )
        prices = dict(data.prices)
        others: list[datetime] = []
        moment = first
        while moment < end:
            others.append(moment)
            moment += SLOT
        # Cheapest first; unknown prices last; the latest among equals.
        others.sort(
            key=lambda start: (prices.get(start, float("inf")), -start.timestamp())
        )
        for source, starts in ((SOURCE_PLANNED, planned), (SOURCE_CHEAPEST, others)):
            for start in starts:
                if left <= MIN_EXTRA_KWH:
                    break
                if start in allocated:
                    continue
                allocated[start] = source
                left -= room(start)

        source = allocated.get(first, SOURCE_PLANNED)
        heat = first in allocated and missing_kwh > MIN_EXTRA_KWH
        blind.slot = (first, 1.0 if heat else 0.0, source)

        if data.lead > timedelta(0) and appointment.start - data.lead <= now:
            if estimate.prudent_liters >= needed:
                blind.guarding = False
            elif estimate.prudent_liters < needed - START_DEADBAND_L:
                blind.guarding = True
            if blind.guarding and (
                estimate.to_cutoff_kwh >= MIN_START_KWH
                or (blind.heating and estimate.to_cutoff_kwh > 0)
            ):
                return True, SOURCE_GUARDIAN
        else:
            blind.guarding = False
        if not blind.heating:
            # No heating starts with the estimate at the cut-off, or so near
            # it that the thermostat would not close.
            return heat and estimate.to_cutoff_kwh >= MIN_START_KWH, source
        if (
            not heat
            and estimate.to_cutoff_kwh <= 0
            and estimate.prudent_liters < needed - START_DEADBAND_L
        ):
            # The estimate gives the tank for full and the appointment is
            # not covered: the heating goes on until the thermostat cuts,
            # within the energy and the time it is given for that.
            return True, blind.source or source
        return heat, source

    def _notice(
        self,
        blind: Blind,
        data: FallbackInput,
        appointment: Guarded,
        covers: bool,
        events: list[FallbackEvent],
    ) -> None:
        """Tell once, two hours before an appointment, how it stands."""
        now = data.now
        if not appointment.start - NOTICE_LEAD <= now < appointment.start:
            return
        key = f"{appointment.id}@{appointment.start.isoformat()}"
        if key in blind.notified:
            return
        blind.notified.append(key)
        estimate = data.estimate
        needed = appointment.liters + data.extra_liters
        if estimate is not None and (
            estimate.prudent_liters >= needed - START_DEADBAND_L
        ):
            cover = COVER_COVERED
        elif covers:
            cover = COVER_BACKUP
        else:
            cover = COVER_CHECK
        events.append(
            FallbackEvent(
                EVENT_APPOINTMENT,
                {
                    "cover": cover,
                    "name": appointment.name,
                    "due": appointment.start,
                    "liters": None if estimate is None else estimate.prudent_liters,
                    "needed": needed,
                },
            )
        )

    def _stop(
        self, blind: Blind, events: list[FallbackEvent], stop: Stop, now: datetime
    ) -> None:
        key = f"stop:{stop.value}"
        told = key in blind.notified
        if not told:
            blind.notified.append(key)
        events.append(
            FallbackEvent(
                EVENT_STOPPED,
                {
                    "reason": stop.value,
                    "energy_kwh": blind.energy_kwh,
                    "notify": not told,
                    "name": blind.appointment[1] if blind.appointment else None,
                },
            )
        )

    def _end(
        self, blind: Blind, events: list[FallbackEvent], reason: str, now: datetime
    ) -> None:
        blind.heating = False
        blind.heating_since = None
        events.append(
            FallbackEvent(
                EVENT_ENDED,
                {
                    "reason": reason,
                    "energy_kwh": blind.energy_kwh,
                    "name": blind.appointment[1] if blind.appointment else None,
                },
            )
        )

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def as_dict(self) -> dict[str, Any]:
        """Return the state that must survive a restart."""
        reading = self.last_reading
        return {
            "blind": None if self.blind is None else self.blind.as_dict(),
            "last_reading": None
            if reading is None
            else [reading[0].isoformat(), reading[1]],
            "last_report": self.last_report,
            "recent": None
            if self.recent is None
            else [self.recent[0].isoformat(), self.recent[1].as_dict()],
            "reliable_since": _iso(self.reliable_since),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> ProbeFallback:
        """Restore the state saved with :meth:`as_dict`."""
        fallback = cls()
        try:
            if blind := data.get("blind"):
                fallback.blind = Blind.from_dict(blind)
            if reading := data.get("last_reading"):
                fallback.last_reading = (
                    datetime.fromisoformat(reading[0]),
                    float(reading[1]),
                )
            if recent := data.get("recent"):
                fallback.recent = (
                    datetime.fromisoformat(recent[0]),
                    Blind.from_dict(recent[1]),
                )
            fallback.reliable_since = _moment(data.get("reliable_since"))
        except (AttributeError, IndexError, KeyError, TypeError) as err:
            raise ValueError(f"probe fallback not readable: {err}") from err
        report = data.get("last_report")
        fallback.last_report = dict(report) if isinstance(report, dict) else None
        return fallback


def _slot_start(moment: datetime) -> datetime:
    """Return the start of the 15-minute slot containing ``moment``."""
    return moment.replace(
        minute=moment.minute - moment.minute % 15, second=0, microsecond=0
    )


def _iso(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def _moment(value: str | None) -> datetime | None:
    return None if not value else datetime.fromisoformat(value)


def _rounded(value: float | None) -> float | None:
    return None if value is None else round(value, 1)
