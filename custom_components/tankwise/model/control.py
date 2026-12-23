"""Controller: turns the plan into orders for the regulator, with safeties.

Every minute the controller decides whether the regulator (e.g. FreeDS)
must be in manual mode (full power from the grid) or in automatic mode
(surplus only):

* With a plan, it heats during the planned minutes of the current slot
  (a whole slot, or its first half).
* Without a plan (no prices, tank model not available) it falls back to the
  degraded rule: before each active appointment, heat up to the temperature
  the appointment needs (limited to the learned thermostat cut-off), starting
  as early as the learned power requires. Only when there are no
  appointments: fixed last-resort windows (50 °C at dawn, full in the
  afternoon).
* Safeties, whoever switched the manual mode on: temperature above the
  safety maximum for one minute, thermostat cut-off (no power for three
  minutes), more than two hours in manual mode, probe unavailable or not
  updated. They are never skipped.
* Boost: the user asked for hot water now. It heats in every mode the
  caller allows (also shadow and holiday), with the same safeties.
* Selling the surplus: when the plan prefers to export the surplus (the
  injection pays more than heating later costs), the regulator output is
  switched off; it is switched on again afterwards and before any heating.
* Grid allowance: a planned grid heating in hours with expected surplus,
  when the regulator has a grid target, leaves the regulator in automatic
  and raises that target to the import the plan allows (the heater power
  less the expected surplus) instead of manual mode at full power. The
  regulator keeps regulating: with more sun it imports less, and with
  less sun or another load it does not import more than allowed. The
  original target is kept (and saved) and put back when the heating ends,
  whatever ends it; a target that is not accepted falls back to manual
  mode. Never for a boost, the guardian, a rescue or the degraded rule.
* Home away without solar heating (an option): the regulator output is
  switched off for the whole absence and on again when somebody is back,
  only if TankWise switched it off. A boost still switches it on. In a
  cooperative session SolarSplit keeps the sun out instead (its limit of
  the regulator goes to its minimum) and the output is left alone.
* Backup without the probe (0.32, an option): with the probe lost, the
  caller may authorise heating for the next appointment (``blind``, see
  :mod:`.probe_fallback`). Then the missing probe does not end a manual mode
  that TankWise itself switched on, and the thermostat cut-off and the
  longest time in manual mode keep ruling. Without that authorisation
  nothing changes: no probe, no grid heating.
* Regulator lost: if the regulator becomes unavailable while TankWise had it
  in manual mode (or the element heats outside the plan) and is still
  unavailable after a margin, the heater switch is opened as a last resort.
  When the regulator comes back it is set to automatic and the heater
  switch is closed again, but only a cut that TankWise made itself and
  nobody touched since (see :class:`Controller`). A switch that TankWise
  did not open is never closed: when in doubt it stays open and the reason
  is reported.
* Safety cut entity: while it is on, unknown or unavailable the heater
  switch is never closed and the manual mode is never switched on.

Orders are sent on changes of the desired state (and retried if they did
not take effect), so an external order is respected until the next change;
the safeties still apply to it.

This module is pure Python and must not import Home Assistant.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from enum import StrEnum
from typing import Any

SAFETY_CONFIRM = timedelta(minutes=1)
CUTOFF_CONFIRM = timedelta(minutes=3)
MAX_MANUAL = timedelta(hours=2)
LONG_RUN_PAUSE = timedelta(minutes=15)
PROBE_TIMEOUT = timedelta(minutes=10)
RETRY_AFTER = timedelta(minutes=2)
# Our own order is recognised in the state change it causes this long after.
OWN_ORDER_WINDOW = timedelta(seconds=30)
# Grid allowance: below this (W) the surplus covers the heating and the
# grid target is left alone; the target is sent again when the allowance
# moves this much; and a target not seen on the regulator this long after
# the order was not accepted.
MIN_ALLOWANCE_W = 25.0
ALLOWANCE_STEP_W = 50.0
ALLOWANCE_CONFIRM = timedelta(seconds=30)
TARGET_TOLERANCE_W = 1.0
# After a thermostat cut-off or the safety maximum, no grid heating until
# the tank cools this much (°C).
FULL_HYSTERESIS = 3.0
# Degraded rule: a heating starts only this far below the target (°C) and
# the time it needs is stretched by this factor plus a fixed margin.
DEGRADED_RESTART = 1.0
DEGRADED_TIME_FACTOR = 1.25
DEGRADED_TIME_MARGIN = timedelta(minutes=15)
DEGRADED_LOOKAHEAD = timedelta(hours=24)
# Last resort without appointments: (from, to, target °C or None = cut-off).
FALLBACK_WINDOWS: tuple[tuple[time, time, float | None], ...] = (
    (time(4, 0), time(6, 15), 50.0),
    (time(15, 0), time(16, 0), None),
)
# Heater switch cuts that make the regulator losses a repair issue.
REPEATED_CUTS = 3
REPEATED_CUTS_WINDOW = timedelta(days=7)


class Action(StrEnum):
    """Order for an actuator."""

    MANUAL_ON = "manual_on"
    MANUAL_OFF = "manual_off"
    HEATER_OFF = "heater_off"
    HEATER_ON = "heater_on"
    OUTPUT_OFF = "output_off"
    OUTPUT_ON = "output_on"
    # Grid target of the regulator: raised for a grid allowance, put back.
    GRID_TARGET = "grid_target"
    GRID_TARGET_RESTORE = "grid_target_restore"


class Reason(StrEnum):
    """Why an order was given."""

    PLAN = "plan"
    PLAN_DONE = "plan_done"
    DEGRADED = "degraded"
    DEGRADED_DONE = "degraded_done"
    MODE = "mode"
    MAX_TEMPERATURE = "max_temperature"
    CUTOFF = "cutoff"
    TOO_LONG = "too_long"
    PROBE_LOST = "probe_lost"
    REGULATOR_LOST = "regulator_lost"
    REGULATOR_BACK = "regulator_back"
    BOOST = "boost"
    BOOST_DONE = "boost_done"
    SELL = "sell"
    SELL_DONE = "sell_done"
    HEAT = "heat"
    AWAY = "away"
    AWAY_DONE = "away_done"
    ALLOWANCE = "allowance"
    ALLOWANCE_DONE = "allowance_done"
    GUARDIAN = "guardian"
    GUARDIAN_DONE = "guardian_done"
    BACKUP = "backup"
    BACKUP_DONE = "backup_done"


class CutHold(StrEnum):
    """Why a heater switch that TankWise opened is not closed again."""

    # Given up for good: the cut is no longer TankWise's.
    TOUCHED = "touched"  # switched, or ordered, by something else since
    SAFETY_CUT = "safety_cut"  # the safety cut entity went on
    CONTEXT = "context"  # its last change is not TankWise's cut
    # Waiting: closed as soon as the condition clears.
    SAFETY_UNKNOWN = "safety_unknown"  # safety cut entity unknown
    PROBE = "probe"  # probe unavailable
    TOO_HOT = "too_hot"  # tank at or above the safety maximum


# Safeties that end the manual mode (and a boost).
SAFETY_REASONS = frozenset(
    {
        Reason.MAX_TEMPERATURE,
        Reason.CUTOFF,
        Reason.TOO_LONG,
        Reason.PROBE_LOST,
        Reason.REGULATOR_LOST,
    }
)


@dataclass(frozen=True, slots=True)
class Order:
    """An order for an actuator and its reason."""

    action: Action
    reason: Reason
    # The grid target to set (W), for the grid target orders.
    value: float | None = None


@dataclass(frozen=True, slots=True)
class Due:
    """An appointment the degraded rule heats for."""

    name: str
    due: datetime
    temperature: float  # needed at ``due``


@dataclass(frozen=True, slots=True)
class DegradedTarget:
    """What the degraded rule wants now."""

    heat: bool
    target: float | None = None
    name: str | None = None  # appointment, or None for a fixed window
    due: datetime | None = None
    start: datetime | None = None


def heating_time(
    temperature: float,
    target: float,
    *,
    heat_capacity: float,
    heater_power_w: float,
    capacity_factor: float,
) -> timedelta:
    """Time the element needs to take the tank from one temperature to another."""
    if target <= temperature or heater_power_w <= 0:
        return timedelta(0)
    hours = (
        heat_capacity
        * (target - temperature)
        / (capacity_factor * heater_power_w / 1000)
    )
    return timedelta(hours=hours)


def degraded_target(
    now: datetime,
    temperature: float,
    dues: Sequence[Due],
    *,
    use_fallback: bool,
    max_temperature: float,
    heat_capacity: float,
    heater_power_w: float,
    capacity_factor: float,
    heating: bool,
) -> DegradedTarget:
    """Return what the degraded rule wants (``now`` in local time).

    ``dues`` are the next times of the active appointments; ``use_fallback``
    is True only when there are no active appointments at all.
    ``max_temperature`` is the learned cut-off (limited to the safety
    maximum). ``heating`` tells whether the rule is already heating, for the
    hysteresis.
    """

    def wants(target: float) -> bool:
        threshold = target if heating else target - DEGRADED_RESTART
        return temperature < threshold

    candidates: list[DegradedTarget] = []
    for item in sorted(dues, key=lambda due: due.due):
        if not now < item.due <= now + DEGRADED_LOOKAHEAD:
            continue
        target = min(item.temperature, max_temperature)
        needed = heating_time(
            temperature,
            target,
            heat_capacity=heat_capacity,
            heater_power_w=heater_power_w,
            capacity_factor=capacity_factor,
        )
        start = item.due - needed * DEGRADED_TIME_FACTOR - DEGRADED_TIME_MARGIN
        if start <= now and wants(target):
            return DegradedTarget(
                heat=True, target=target, name=item.name, due=item.due, start=start
            )
        candidates.append(
            DegradedTarget(
                heat=False, target=target, name=item.name, due=item.due, start=start
            )
        )
    if use_fallback:
        for begin, end, value in FALLBACK_WINDOWS:
            start = now.replace(
                hour=begin.hour, minute=begin.minute, second=0, microsecond=0
            )
            finish = now.replace(
                hour=end.hour, minute=end.minute, second=0, microsecond=0
            )
            target = max_temperature if value is None else min(value, max_temperature)
            if start <= now < finish:
                return DegradedTarget(
                    heat=wants(target), target=target, due=finish, start=start
                )
    return candidates[0] if candidates else DegradedTarget(heat=False)


@dataclass(frozen=True, slots=True)
class ControlInput:
    """What the controller sees at one step."""

    now: datetime
    # The mode acts on the regulator (auto, eco, comfort, holiday).
    active: bool
    # Probe temperature; None when unavailable or not updated.
    temperature: float | None
    power: float | None
    # Regulator manual mode; None when the regulator is unavailable.
    manual: bool | None
    heater_switch: bool | None
    # The plan heats from the grid now; None when there is no plan.
    plan_heat: bool | None
    # Degraded rule, used when there is no plan.
    degraded: DegradedTarget | None
    max_temperature: float  # safety maximum
    power_threshold: float  # W, below it the element is not heating
    regulator_margin: timedelta
    # A boost is in progress: heat now, in any mode (even shadow).
    boost: bool = False
    # The guardian asks for heating before an appointment (0.23): as a
    # planned heating, in the modes that act and with every safety.
    guardian: bool = False
    # The plan lets the solar surplus go to the grid now (sell it).
    sell_surplus: bool = False
    # Regulator output switch (None: not configured or unavailable).
    output: bool | None = None
    # The home is away and the sun must not heat the water meanwhile: the
    # regulator output stays off until somebody is back.
    block_surplus: bool = False
    # Grid allowance (W) for the planned grid heating of now: the import the
    # plan allows with the regulator in automatic. None: not applicable (no
    # grid target entity, no surplus expected, a rescue, SolarSplit said no...).
    # 0: allowed, with nothing to import yet (SolarSplit's answer is awaited).
    grid_allowance: float | None = None
    # The grid target of the regulator now (W); None: unknown or none.
    grid_target: float | None = None
    # A maintenance window is open: safeties still act, but a cut is not
    # counted as a sign of a lost regulator.
    maintenance: bool = False
    # Context of the last state change of the heater switch.
    heater_switch_context: str | None = None
    # Safety cut entity: True while on, None while unknown or unavailable,
    # False while off or when there is none.
    safety_cut: bool | None = False
    # The probe is lost and the backup is authorised to heat without it
    # (every condition of the option holds); ``blind_heat``: it wants to
    # heat now. ``blind_temperature`` is the estimated mean of the tank and
    # ``blind_cutoff`` the learned cut-off: what a thermostat cut-off leaves
    # as the latch, and what releases it, while there is no reading.
    blind: bool = False
    blind_heat: bool = False
    blind_temperature: float | None = None
    blind_cutoff: float | None = None


@dataclass(slots=True)
class Decision:
    """Orders of one step and the problems found."""

    orders: list[Order] = field(default_factory=list)
    # The heater switch is open and TankWise did not open it.
    heater_switch_off: bool = False
    # The heater switch is open after a cut of TankWise that it does not
    # close again, and why.
    heater_open: CutHold | None = None

    def add(self, action: Action, reason: Reason, value: float | None = None) -> None:
        """Add an order."""
        self.orders.append(Order(action, reason, value))


class Controller:
    """State machine of the orders sent to the regulator and heater switch.

    The heater switch is only closed again after a cut that is TankWise's
    own. ``heater_cut`` is that mark, with the context of the order that
    opened the switch (``cut_context``):

    * it is set when the switch was on, TankWise ordered it off and the
      switch then went off with the context of that order
      (:meth:`cut_ordered`, :meth:`on_heater_switch`);
    * it is dropped for good by any later change of the switch with another
      context, by an order for the switch from something else
      (:meth:`on_heater_switch_order`) and by the safety cut entity going on
      (:meth:`on_safety_cut`). ``cut_released`` keeps why, until the switch
      is seen on again.

    A switch that is off without the mark was opened by something else and
    is never closed.
    """

    def __init__(self) -> None:
        """Initialise the controller."""
        # Persistent: TankWise switched the manual mode on / the switch off.
        self.owns_manual = False
        self.owns_output_off = False
        # The output is off for the absence (not to sell the surplus).
        self.output_off_away = False
        # The grid target the regulator had before a grid allowance raised
        # it: put back when the allowance ends. None: nothing to put back.
        self.grid_target_original: float | None = None
        self.heater_cut = False
        self.cut_context: str | None = None
        self.cut_released: CutHold | None = None
        self.cuts: list[datetime] = []
        # Runtime state.
        self.desired: bool | None = None
        self.degraded: DegradedTarget | None = None
        self.lost_since: datetime | None = None
        self.manual_since: datetime | None = None
        self.full_latch: float | None = None
        self.pause_until: datetime | None = None
        self._low_since: datetime | None = None
        self._hot_since: datetime | None = None
        self._command: tuple[bool, datetime] | None = None
        self._overridden = False
        self._boosting = False
        self._guarding = False
        # Grid allowance in force (W), the target last ordered and when, and
        # whether the regulator refused it during this heating.
        self.allowing: float | None = None
        self._target_command: tuple[float, datetime] | None = None
        self._allowance_failed = False
        # Cut ordered and not confirmed yet: context of the order, when it
        # was decided and whether it counts as a lost regulator.
        self._cut_pending: str | None = None
        self._cut_time: datetime | None = None
        self._cut_counts = False

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def as_dict(self) -> dict[str, Any]:
        """Return the state that must survive a restart."""
        return {
            "owns_manual": self.owns_manual,
            "owns_output_off": self.owns_output_off,
            "output_off_away": self.output_off_away,
            "grid_target_original": self.grid_target_original,
            "heater_cut": self.heater_cut,
            "cut_context": self.cut_context,
            "cut_released": self.cut_released.value if self.cut_released else None,
            "cuts": [moment.isoformat() for moment in self.cuts],
        }

    @property
    def cut_state(self) -> tuple[bool, str | None, CutHold | None]:
        """Return what must be saved at once when it changes."""
        return self.heater_cut, self.cut_context, self.cut_released

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Controller:
        """Rebuild the controller from :meth:`as_dict` output."""
        controller = cls()
        controller.owns_manual = bool(data.get("owns_manual", False))
        context = data.get("cut_context")
        controller.cut_context = str(context) if context else None
        released = data.get("cut_released")
        controller.cut_released = CutHold(released) if released else None
        controller.heater_cut = bool(data.get("heater_cut", False))
        if controller.heater_cut and controller.cut_context is None:
            # A cut stored without its context cannot be told from one made
            # by something else: it is not closed.
            controller._release(CutHold.CONTEXT)
        controller.owns_output_off = bool(data.get("owns_output_off", False))
        controller.output_off_away = controller.owns_output_off and bool(
            data.get("output_off_away", False)
        )
        original = data.get("grid_target_original")
        controller.grid_target_original = (
            float(original) if isinstance(original, int | float) else None
        )
        controller.cuts = [
            datetime.fromisoformat(value) for value in data.get("cuts", [])
        ]
        return controller

    # ------------------------------------------------------------------
    # Events
    # ------------------------------------------------------------------

    def start_boost(self) -> None:
        """A boost starts: an earlier cut-off no longer blocks the heating.

        If the tank is still full the thermostat cuts off again in a few
        minutes and the boost ends.
        """
        self.full_latch = None

    def regulator_lost(self, now: datetime, margin: timedelta) -> bool:
        """Return True if the regulator has been unavailable beyond the margin."""
        return self.lost_since is not None and now - self.lost_since >= margin

    def repeated_cuts(self, now: datetime) -> bool:
        """Return True if the heater switch had to be opened too often lately."""
        self.cuts = [
            moment for moment in self.cuts if now - moment <= REPEATED_CUTS_WINDOW
        ]
        return len(self.cuts) >= REPEATED_CUTS

    def cut_ordered(self, context: str) -> None:
        """The order to open the heater switch is being sent with this context."""
        self._cut_pending = context

    def on_heater_switch(self, value: bool | None, context: str | None) -> bool:
        """Record a state change of the heater switch.

        ``value`` is None when the switch became unknown or unavailable.
        Returns True if the mark of TankWise's own cut changed.
        """
        before = self.cut_state
        pending, self._cut_pending = self._cut_pending, None
        if value:
            # Closed again: nothing is left to give back or to report.
            self.heater_cut = False
            self.cut_context = None
            self.cut_released = None
        elif pending is not None:
            if value is False and context == pending:
                self.heater_cut = True
                self.cut_context = pending
                self.cut_released = None
                if self._cut_counts and self._cut_time is not None:
                    self.cuts.append(self._cut_time)
        elif self.heater_cut and context != self.cut_context:
            self._release(CutHold.TOUCHED)
        return self.cut_state != before

    def on_heater_switch_order(self, context: str | None) -> bool:
        """Something ordered the heater switch on or off; True if the mark changed.

        An order that does not change the state (off when it is already off)
        is not seen as a state change, but the cut is no longer TankWise's.
        """
        if context is not None and context in (self._cut_pending, self.cut_context):
            return False
        self._cut_pending = None
        if not self.heater_cut:
            return False
        self._release(CutHold.TOUCHED)
        return True

    def on_safety_cut(self) -> bool:
        """The safety cut entity went on; return True if the mark changed."""
        self._cut_pending = None
        if not self.heater_cut:
            return False
        self._release(CutHold.SAFETY_CUT)
        return True

    def _release(self, reason: CutHold) -> None:
        """Give TankWise's own cut up: it is never closed by TankWise."""
        self.heater_cut = False
        self.cut_context = None
        self.cut_released = reason

    def _cut_hold(self, data: ControlInput) -> CutHold | None:
        """Return why TankWise's own cut cannot be closed now, if anything."""
        if (
            data.heater_switch is not False
            or data.heater_switch_context is None
            or data.heater_switch_context != self.cut_context
        ):
            return CutHold.CONTEXT
        if data.safety_cut is None:
            return CutHold.SAFETY_UNKNOWN
        if data.temperature is None:
            return CutHold.PROBE
        if data.temperature >= data.max_temperature:
            return CutHold.TOO_HOT
        return None

    def on_manual_change(self, now: datetime, value: bool) -> bool:
        """Record a manual mode change; return True if TankWise caused it."""
        command = self._command
        if (
            command is not None
            and command[0] == value
            and timedelta(0) <= now - command[1] <= OWN_ORDER_WINDOW
        ):
            return True
        # External order: respected until the desired state changes.
        self._overridden = True
        if not value:
            self.owns_manual = False
        return False

    # ------------------------------------------------------------------
    # Step
    # ------------------------------------------------------------------

    def step(self, data: ControlInput) -> Decision:
        """Decide the orders for this minute."""
        decision = Decision()
        if data.safety_cut and self.heater_cut:
            self._release(CutHold.SAFETY_CUT)
        if data.heater_switch:
            # Closed (again): nothing is left to give back or to report.
            self.heater_cut = False
            self.cut_context = None
            self.cut_released = None
        self.allowing = None
        self._step(data, decision)
        self._grid_target(data, decision)
        closing = any(order.action is Action.HEATER_ON for order in decision.orders)
        if data.heater_switch is False and not self.heater_cut and not closing:
            if self.cut_released is not None:
                decision.heater_open = self.cut_released
            else:
                decision.heater_switch_off = True
        return decision

    def _step(self, data: ControlInput, decision: Decision) -> None:
        now = data.now
        boost_ended = self._boosting and not data.boost
        self._boosting = data.boost
        guardian_ended = self._guarding and not data.guardian
        self._guarding = data.guardian
        active = data.active or data.boost

        if data.manual is None:
            if self.lost_since is None:
                self.lost_since = now
        else:
            self.lost_since = None
        if data.manual:
            self.manual_since = self.manual_since or now
        else:
            self.manual_since = None
            self._low_since = None
            self._hot_since = None

        # The regulator is back after TankWise opened the heater switch: set
        # to automatic and, in any mode, the switch closed again. Only its
        # own cut, untouched since, with the probe below the safety maximum
        # and no safety cut.
        if self.heater_cut and data.manual is not None:
            if data.manual:
                self._send(decision, Action.MANUAL_OFF, Reason.REGULATOR_BACK, now)
            self.owns_manual = False
            self.desired = None
            hold = self._cut_hold(data)
            if hold is None:
                decision.add(Action.HEATER_ON, Reason.REGULATOR_BACK)
                self.heater_cut = False
                self.cut_context = None
            elif hold is CutHold.CONTEXT:
                self._release(hold)
            else:
                decision.heater_open = hold  # waiting
            return

        if not active:
            self.degraded = None
            self._output(decision, data, sell=False, heat=False, reason=Reason.MODE)
            if self.owns_manual and data.manual:
                reason = Reason.BOOST_DONE if boost_ended else Reason.MODE
                self._send(decision, Action.MANUAL_OFF, reason, now)
            self.owns_manual = False
            self.desired = None
            return

        if data.manual is None:
            heating = data.power is not None and data.power > data.power_threshold
            outside_plan = heating and not self.desired
            if (
                # Only a switch that is on can be opened by TankWise: one
                # that is already off was opened by something else. The
                # order is repeated while the switch stays on.
                data.heater_switch
                and self.regulator_lost(now, data.regulator_margin)
                and (self.owns_manual or outside_plan)
            ):
                decision.add(Action.HEATER_OFF, Reason.REGULATOR_LOST)
                self._cut_time = now
                self._cut_counts = not data.maintenance
            return

        desired, reason_on, reason_off = self._desired(data)
        if boost_ended:
            reason_off = Reason.BOOST_DONE
        elif guardian_ended:
            reason_off = Reason.GUARDIAN_DONE

        # Safeties on the manual mode, whoever switched it on.
        if data.manual and (safety := self._safety(data)) is not None:
            self._send(decision, Action.MANUAL_OFF, safety, now)
            self.owns_manual = False
            self.desired = False
            return

        self._output(
            decision, data, sell=data.sell_surplus, heat=desired, reason=Reason.SELL
        )
        # A planned heating with a grid allowance: the regulator stays in
        # automatic and its grid target does the heating.
        self.allowing = self._allowance(data, desired, reason_on)
        if self.allowing is not None:
            desired = False
            reason_off = Reason.ALLOWANCE
        changed = desired != self.desired
        if changed:
            self._overridden = False
        retry = (
            not self._overridden
            and self._command is not None
            and self._command[0] == desired
            and now - self._command[1] >= RETRY_AFTER
        )
        if desired and not data.manual:
            if changed or retry:
                self._send(decision, Action.MANUAL_ON, reason_on, now)
        elif desired and data.manual:
            self.owns_manual = True  # taken over, switched off at the end
        elif not desired and data.manual and self.owns_manual and (changed or retry):
            self._send(decision, Action.MANUAL_OFF, reason_off, now)
        self.desired = desired

    def _desired(self, data: ControlInput) -> tuple[bool, Reason, Reason]:
        """Return whether to heat from the grid now, and the order reasons."""
        now = data.now
        blind = data.blind and data.temperature is None
        if blind:
            # Only the backup heats without the probe: not a boost, not the
            # plan, not the degraded rule.
            self.degraded = None
            desired = data.blind_heat
            reasons = Reason.BACKUP, Reason.BACKUP_DONE
        elif data.boost:
            desired = True
            reasons = Reason.BOOST, Reason.BOOST_DONE
        elif data.guardian and data.plan_heat is not None:
            self.degraded = None
            desired = True
            reasons = Reason.GUARDIAN, Reason.GUARDIAN_DONE
        elif data.plan_heat is not None:
            self.degraded = None
            desired = data.plan_heat
            reasons = Reason.PLAN, Reason.PLAN_DONE
        else:
            self.degraded = data.degraded
            desired = bool(data.degraded and data.degraded.heat)
            reasons = Reason.DEGRADED, Reason.DEGRADED_DONE
        if data.safety_cut is not False:
            desired = False  # safety cut on or unknown: no manual mode
        reference = data.blind_temperature if blind else data.temperature
        if reference is None:
            desired = desired and blind
        elif (
            self.full_latch is not None
            and reference <= self.full_latch - FULL_HYSTERESIS
        ):
            self.full_latch = None
        if self.full_latch is not None:
            desired = False
        if self.pause_until is not None:
            if now < self.pause_until:
                desired = False
            else:
                self.pause_until = None
        return desired, *reasons

    def _allowance(
        self, data: ControlInput, desired: bool, reason: Reason
    ) -> float | None:
        """Return the grid allowance (W) this heating runs with, if any.

        Only a heating of the plan: a boost, the guardian and the degraded
        rule heat in manual mode at full power, and so does the plan once
        the regulator has refused the target during this heating.
        """
        if not desired:
            self._allowance_failed = False  # the next heating tries again
            return None
        if (
            reason is not Reason.PLAN
            or data.grid_allowance is None
            or data.grid_target is None
            or self._allowance_failed
            or data.temperature is None
            or data.temperature > data.max_temperature
        ):
            return None
        command = self._target_command
        if (
            command is not None
            and abs(data.grid_target - command[0]) > TARGET_TOLERANCE_W
            and data.now - command[1] >= ALLOWANCE_CONFIRM
        ):
            # The regulator does not show the target ordered: not accepted.
            self._allowance_failed = True
            return None
        return max(0.0, data.grid_allowance)

    @property
    def allowance_refused(self) -> bool:
        """Whether the regulator refused the grid target during this heating."""
        return self._allowance_failed

    def allowance_failed(self) -> None:
        """The order for the grid target could not be sent: manual mode."""
        self._allowance_failed = True
        self._target_command = None

    def grid_target_restored(self) -> None:
        """The original grid target was put back (at start-up or unload)."""
        self.grid_target_original = None
        self._target_command = None

    def _grid_target(self, data: ControlInput, decision: Decision) -> None:
        """Order the grid target of the allowance, or put the original back.

        The original is taken from the regulator the first time the target
        is raised, and kept until the regulator shows it again: the order to
        put it back is repeated every step until then, so a positive target
        never outlives its heating.
        """
        allowance = self.allowing
        if allowance is not None and allowance >= MIN_ALLOWANCE_W:
            value = float(round(allowance))
            command = self._target_command
            if command is not None and abs(command[0] - value) < ALLOWANCE_STEP_W:
                return
            if data.grid_target is None:
                return
            if self.grid_target_original is None:
                self.grid_target_original = data.grid_target
            decision.add(Action.GRID_TARGET, Reason.ALLOWANCE, value)
            self._target_command = (value, data.now)
            return
        self._target_command = None
        original = self.grid_target_original
        if original is None:
            return
        if (
            data.grid_target is not None
            and abs(data.grid_target - original) <= TARGET_TOLERANCE_W
        ):
            self.grid_target_original = None
            return
        decision.add(Action.GRID_TARGET_RESTORE, Reason.ALLOWANCE_DONE, original)

    def _safety(self, data: ControlInput) -> Reason | None:
        """Return the safety that ends the manual mode now, if any."""
        now = data.now
        temperature = data.temperature
        if temperature is None:
            # Without the probe only a manual mode of TankWise's own backup
            # goes on: the thermostat of the water heater is the limit.
            if not (data.blind and self.owns_manual):
                return Reason.PROBE_LOST
            self._hot_since = None
        elif temperature > data.max_temperature:
            self._hot_since = self._hot_since or now
            if now - self._hot_since >= SAFETY_CONFIRM:
                self.full_latch = temperature
                return Reason.MAX_TEMPERATURE
        else:
            self._hot_since = None
        if data.power is not None and data.power <= data.power_threshold:
            self._low_since = self._low_since or now
            if now - self._low_since >= CUTOFF_CONFIRM:
                self.full_latch = (
                    temperature if temperature is not None else data.blind_cutoff
                )
                return Reason.CUTOFF
        else:
            self._low_since = None
        if self.manual_since is not None and now - self.manual_since >= MAX_MANUAL:
            self.pause_until = now + LONG_RUN_PAUSE
            return Reason.TOO_LONG
        return None

    def _output(
        self,
        decision: Decision,
        data: ControlInput,
        *,
        sell: bool,
        heat: bool,
        reason: Reason,
    ) -> None:
        """Switch the regulator output: off to sell the surplus, on to heat.

        Also off while the home is away and the sun must not heat the water
        (``block_surplus``): then only an output that was on is switched
        off and taken as TankWise's own, so one that was already off stays
        off when somebody is back.
        """
        if data.output is None:
            return
        if heat:
            if not data.output:
                decision.add(Action.OUTPUT_ON, Reason.HEAT)
            self.owns_output_off = self.output_off_away = False
        elif data.block_surplus and data.active:
            if data.output and not self.owns_output_off:
                decision.add(Action.OUTPUT_OFF, Reason.AWAY)
                self.owns_output_off = self.output_off_away = True
        elif sell and data.active:
            if data.output and not self.owns_output_off:
                decision.add(Action.OUTPUT_OFF, Reason.SELL)
            self.owns_output_off = True
            self.output_off_away = False
        elif self.owns_output_off:
            if not data.output:
                decision.add(
                    Action.OUTPUT_ON,
                    Reason.AWAY_DONE
                    if self.output_off_away
                    else Reason.SELL_DONE
                    if reason is Reason.SELL
                    else reason,
                )
            self.owns_output_off = self.output_off_away = False

    def _send(
        self, decision: Decision, action: Action, reason: Reason, now: datetime
    ) -> None:
        decision.add(action, reason)
        on = action is Action.MANUAL_ON
        self._command = (on, now)
        self.owns_manual = on
