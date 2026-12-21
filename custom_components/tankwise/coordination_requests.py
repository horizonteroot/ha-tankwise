"""TankWise's requests to SolarSplit in a cooperative session.

See docs/coordination-protocol.md.

Two requests of the water heater's side, each answered by SolarSplit with a
``request_result``:

* ``grid_allowance``: a planned grid heating that runs with the regulator in
  automatic takes some import from the grid on purpose. SolarSplit must know,
  or it would take that import for a lack of surplus.
* ``solar_opt_out``: the water heater wants no sun for now (the home is away
  and the sun must not heat the water).

Both are sent again every minute while they last, and again after a new hello
(SolarSplit drops them then). Without an answer for half a minute TankWise does
what it does when SolarSplit says no: manual mode at full power, and the
regulator output switched off by TankWise itself.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.util import dt as dt_util

from .coordination import (
    HEARTBEAT_INTERVAL,
    MESSAGE_GRID_ALLOWANCE,
    MESSAGE_REQUEST_RESULT,
    MESSAGE_SOLAR_OPT_OUT,
    SEND_TOLERANCE,
    STATE_COOPERATIVE,
    Coordination,
)

# SolarSplit answers at once: this long without an answer is a no.
ANSWER_TIMEOUT = timedelta(seconds=30)
# The allowance is sent again when it moves this much (W).
WATTS_STEP = 50.0

STATUS_PENDING = "pending"
STATUS_ACCEPTED = "accepted"
STATUS_REFUSED = "refused"
REASON_NO_ANSWER = "no_answer"
OPT_OUT_AWAY = "away"


@dataclass(slots=True)
class _Ask:
    """A request in force, as last sent, and what SolarSplit said."""

    epoch: int  # the session it was made in
    sent: datetime
    # Since when an answer is awaited; None once it has come.
    waiting: datetime | None
    status: str = STATUS_PENDING
    reason: str | None = None
    # Grid allowance: the heating run it is for, the W asked and accepted.
    id: str | None = None
    watts: float = 0.0
    until: datetime | None = None
    accepted_w: float | None = None
    trimmed: bool = False


def _iso(moment: datetime | None) -> str | None:
    return None if moment is None else dt_util.as_local(moment).isoformat()


class Requests:
    """The grid allowance and the refusal of the sun, as agreed with SolarSplit."""

    def __init__(
        self, coordination: Coordination, on_change: Callable[[], None] | None = None
    ) -> None:
        """Nothing is asked until the controller wants something."""
        self._coordination = coordination
        self._on_change = on_change
        self._allowance: _Ask | None = None
        self._opt_out: _Ask | None = None
        # Sending: an answer that comes meanwhile is read by the sender itself.
        self._busy = False

    # ------------------------------------------------------------------
    # What SolarSplit understands
    # ------------------------------------------------------------------

    def _supported(self, kind: str) -> bool:
        """SolarSplit announced the request and its answer, in a cooperative session."""
        coordination = self._coordination
        return coordination.can_send(kind) and coordination.peer_announced(
            MESSAGE_REQUEST_RESULT
        )

    @property
    def allowance_supported(self) -> bool:
        """Whether a grid allowance can be agreed with SolarSplit now."""
        return self._supported(MESSAGE_GRID_ALLOWANCE)

    @property
    def opt_out_supported(self) -> bool:
        """Whether SolarSplit can be told that the water heater wants no sun."""
        return self._supported(MESSAGE_SOLAR_OPT_OUT)

    def _send(self, kind: str, payload: dict[str, Any]) -> None:
        self._busy = True
        try:
            self._coordination.send(kind, payload)
        finally:
            self._busy = False

    def _timed_out(self, ask: _Ask, now: datetime) -> None:
        if (
            ask.status != STATUS_REFUSED
            and ask.waiting is not None
            and now - ask.waiting >= ANSWER_TIMEOUT
        ):
            ask.status, ask.reason = STATUS_REFUSED, REASON_NO_ANSWER

    @property
    def awaiting(self) -> bool:
        """Whether an answer is still awaited: the controller looks again soon."""
        return any(
            ask is not None and ask.status != STATUS_REFUSED and ask.waiting is not None
            for ask in (self._allowance, self._opt_out)
        )

    # ------------------------------------------------------------------
    # Grid allowance
    # ------------------------------------------------------------------

    def grid_allowance(
        self, now: datetime, request_id: str, watts: float, until: datetime
    ) -> float | None:
        """Ask for the allowance of a heating run; the W it may use now.

        None: SolarSplit does not know the message, said no, or did not answer
        (manual mode at full power). 0: the answer is awaited, nothing is
        imported meanwhile. Otherwise what SolarSplit accepted, which may be
        less than asked.
        """
        if not self.allowance_supported:
            self._allowance = None
            return None
        epoch = self._coordination.epoch
        ask = self._allowance
        if ask is None or ask.id != request_id or ask.epoch != epoch:
            if ask is not None and ask.epoch == epoch and ask.status != STATUS_REFUSED:
                self._release(ask)  # another run: the one before is over
            ask = self._allowance = _Ask(
                epoch=epoch,
                sent=now,
                waiting=now,
                id=request_id,
                watts=watts,
                until=until,
            )
            self._grant(ask)
        elif ask.status != STATUS_REFUSED and (
            now - ask.sent + SEND_TOLERANCE >= HEARTBEAT_INTERVAL
            or abs(watts - ask.watts) >= WATTS_STEP
            or until != ask.until
        ):
            ask.watts, ask.until, ask.sent = watts, until, now
            ask.waiting = ask.waiting or now
            self._grant(ask)
        self._timed_out(ask, now)
        if ask.status == STATUS_REFUSED:
            return None
        if ask.status == STATUS_PENDING or ask.accepted_w is None:
            return 0.0
        return min(watts, ask.accepted_w)

    def release_allowance(self) -> None:
        """The heating is over, or runs in manual mode: nothing is allowed any more."""
        ask, self._allowance = self._allowance, None
        if (
            ask is not None
            and ask.status != STATUS_REFUSED
            and ask.epoch == self._coordination.epoch
            and self.allowance_supported
        ):
            self._release(ask)

    def _grant(self, ask: _Ask) -> None:
        self._send(
            MESSAGE_GRID_ALLOWANCE,
            {
                "action": "grant",
                "id": ask.id,
                "watts": round(ask.watts),
                "until": _iso(ask.until),
            },
        )

    def _release(self, ask: _Ask) -> None:
        self._send(MESSAGE_GRID_ALLOWANCE, {"action": "release", "id": ask.id})

    # ------------------------------------------------------------------
    # Solar opt-out
    # ------------------------------------------------------------------

    def solar_opt_out(
        self,
        now: datetime,
        want: bool,
        *,
        reason: str = OPT_OUT_AWAY,
        until: datetime | None = None,
    ) -> None:
        """Tell SolarSplit whether the water heater wants no sun for now.

        Called every minute. ``want`` False withdraws it at once: before any
        heating from the grid, which it must never hold back.
        """
        ask = self._opt_out
        epoch = self._coordination.epoch
        payload = {"active": True, "reason": reason, "until": _iso(until)}
        if not want or not self.opt_out_supported:
            self._opt_out = None
            if ask is not None and ask.epoch == epoch and self.opt_out_supported:
                self._send(MESSAGE_SOLAR_OPT_OUT, {**payload, "active": False})
            return
        if ask is None or ask.epoch != epoch:
            ask = self._opt_out = _Ask(epoch=epoch, sent=now, waiting=now)
            self._send(MESSAGE_SOLAR_OPT_OUT, payload)
        elif now - ask.sent + SEND_TOLERANCE >= HEARTBEAT_INTERVAL:
            # Also after a no: SolarSplit may be able to do it now.
            ask.sent = now
            ask.waiting = ask.waiting or now
            self._send(MESSAGE_SOLAR_OPT_OUT, payload)
        self._timed_out(ask, now)

    @property
    def opt_out_status(self) -> str | None:
        """What SolarSplit said about the refusal of the sun; None: not asked."""
        if self._opt_out is None or not self.opt_out_supported:
            return None
        return self._opt_out.status

    # ------------------------------------------------------------------
    # Answers
    # ------------------------------------------------------------------

    def on_result(self, payload: dict[str, Any]) -> None:
        """A ``request_result`` of SolarSplit arrived."""
        request, status = payload.get("request"), payload.get("status")
        if request == MESSAGE_GRID_ALLOWANCE:
            ask = self._allowance
            if ask is None or payload.get("id") != ask.id:
                return
        elif request == MESSAGE_SOLAR_OPT_OUT:
            ask = self._opt_out
            if ask is None:
                return
        else:
            return
        if self._coordination.state != STATE_COOPERATIVE:
            return
        before = (ask.status, ask.accepted_w)
        ask.waiting = None
        reason = payload.get("reason")
        ask.reason = reason if isinstance(reason, str) else None
        if status == STATUS_ACCEPTED:
            ask.status = STATUS_ACCEPTED
            watts = payload.get("watts")
            numeric = isinstance(watts, int | float) and not isinstance(watts, bool)
            ask.accepted_w = float(watts) if numeric else ask.watts
            ask.trimmed = bool(payload.get("trimmed", False))
        else:
            # Rejected, or ended by SolarSplit (expired, paused, the power limit...).
            ask.status = STATUS_REFUSED
        if (
            (ask.status, ask.accepted_w) != before
            and not self._busy
            and self._on_change is not None
        ):
            self._on_change()

    # ------------------------------------------------------------------
    # Entities and diagnostics
    # ------------------------------------------------------------------

    def attributes(self) -> dict[str, Any]:
        """The requests in force, for the Coordination sensor."""
        allowance, opt_out = self._allowance, self._opt_out
        if self._coordination.state != STATE_COOPERATIVE:
            allowance = opt_out = None
        return {
            "grid_allowance": None
            if allowance is None
            else {
                "id": allowance.id,
                "watts": round(allowance.watts),
                "until": _iso(allowance.until),
                "status": allowance.status,
                "reason": allowance.reason,
                "accepted_w": None
                if allowance.accepted_w is None
                else round(allowance.accepted_w),
                "trimmed": allowance.trimmed,
            },
            "solar_opt_out": None
            if opt_out is None
            else {
                "active": True,
                "reason": OPT_OUT_AWAY,
                "status": opt_out.status,
                "answer": opt_out.reason,
            },
        }
