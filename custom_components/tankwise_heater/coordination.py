"""Coordination with the other energy integration on the same water heater.

Implements phases 2 and 3 of docs/coordination-protocol.md: detection, hello,
heartbeat, bye, the mode states and the data messages. Data received from the other
integration is only handed out while the session is cooperative: in any other state
each integration works as if it were alone.

The same module is kept in TankWise and SolarSplit; each one passes its own domain
and the other one's. Neither imports code from the other: they only exchange events
on the Home Assistant bus.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from logging import getLogger
from typing import Any

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers import entity_registry, issue_registry
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.util import dt as dt_util

_LOGGER = getLogger(__name__)

EVENT_COORDINATION = "energy_coordination"
PROTOCOL_VERSIONS: tuple[int, ...] = (1,)
HEARTBEAT_INTERVAL = timedelta(seconds=60)
HEARTBEAT_TIMEOUT = timedelta(minutes=5)

MESSAGE_HELLO = "hello"
MESSAGE_HEARTBEAT = "heartbeat"
MESSAGE_BYE = "bye"

# Data messages (phase 3), by the domain that sends them.
MESSAGE_HEATER_NEED = "heater_need"
MESSAGE_CAPACITY_NOW = "capacity_now"
MESSAGE_URGENCY = "urgency"
MESSAGE_SOLAR_VALUE = "solar_value"
MESSAGE_GRID_HEATING_PLAN = "grid_heating_plan"
MESSAGE_SOLAR_ALLOCATION = "solar_allocation"
MESSAGE_SURPLUS_FORECAST = "surplus_forecast"
MESSAGE_SOLAR_STATE = "solar_state"
MESSAGE_POWER_MARGIN = "power_margin"
# Requests of the water heater's side, and SolarSplit's answer to them: the import a
# planned grid heating takes on purpose, and no sun for now.
MESSAGE_GRID_ALLOWANCE = "grid_allowance"
MESSAGE_SOLAR_OPT_OUT = "solar_opt_out"
MESSAGE_REQUEST_RESULT = "request_result"
DATA_MESSAGES: dict[str, tuple[str, ...]] = {
    "tankwise_heater": (
        MESSAGE_HEATER_NEED,
        MESSAGE_CAPACITY_NOW,
        MESSAGE_URGENCY,
        MESSAGE_SOLAR_VALUE,
        MESSAGE_GRID_HEATING_PLAN,
        MESSAGE_GRID_ALLOWANCE,
        MESSAGE_SOLAR_OPT_OUT,
    ),
    "solarsplit": (
        MESSAGE_SOLAR_ALLOCATION,
        MESSAGE_SURPLUS_FORECAST,
        MESSAGE_SOLAR_STATE,
        MESSAGE_POWER_MARGIN,
        MESSAGE_REQUEST_RESULT,
    ),
}
# Requests and their answers: acted on when they arrive, not kept as "the last value".
REQUEST_MESSAGES: tuple[str, ...] = (MESSAGE_GRID_ALLOWANCE, MESSAGE_SOLAR_OPT_OUT)
# Both sides implement the nine data messages of the first releases, in the order they
# have always been announced; then the requests and their answer.
DATA_CAPABILITIES: tuple[str, ...] = (
    MESSAGE_HEATER_NEED,
    MESSAGE_CAPACITY_NOW,
    MESSAGE_URGENCY,
    MESSAGE_SOLAR_VALUE,
    MESSAGE_GRID_HEATING_PLAN,
    MESSAGE_SOLAR_ALLOCATION,
    MESSAGE_SURPLUS_FORECAST,
    MESSAGE_SOLAR_STATE,
    MESSAGE_POWER_MARGIN,
    MESSAGE_GRID_ALLOWANCE,
    MESSAGE_SOLAR_OPT_OUT,
    MESSAGE_REQUEST_RESULT,
)
# A changed value is sent at most once a minute. Update cycles are not exact, so
# an interval counts as elapsed a few seconds early.
MIN_SEND_INTERVAL = timedelta(seconds=60)
SEND_TOLERANCE = timedelta(seconds=5)

URGENCY_NONE = "none"
URGENCY_SOON = "soon"
URGENCY_CRITICAL = "critical"

STATE_INDEPENDENT = "independent"
STATE_PROPOSED = "proposed"
STATE_COOPERATIVE = "cooperative"
STATE_DEGRADED = "degraded"
STATES = [STATE_INDEPENDENT, STATE_PROPOSED, STATE_COOPERATIVE, STATE_DEGRADED]

ISSUE_AVAILABLE = "cooperative_available"
ISSUE_INCOMPATIBLE = "coordination_incompatible"

# Entries of the other domain that can talk (a hello is sent at the end of setup).
_PRESENT = (ConfigEntryState.LOADED, ConfigEntryState.SETUP_IN_PROGRESS)


@dataclass
class Peer:
    """The other integration's entry, as its last hello described it."""

    entry_id: str
    versions: tuple[int, ...]
    version: int | None  # agreed version; None: no version in common
    capabilities: tuple[str, ...]
    cooperative: bool
    regulator_entities: tuple[str, ...]
    same_heater: bool
    last_seen: datetime
    maintenance: bool = False
    stale: bool = False  # no heartbeat for HEARTBEAT_TIMEOUT, or a bye


class Coordination:
    """One integration's side of the coordination session."""

    def __init__(
        self,
        hass: HomeAssistant,
        *,
        domain: str,
        peer_domain: str,
        entry_id: str,
        cooperative: bool,
        regulator_entities: Callable[[], Iterable[str]],
        maintenance: Callable[[], bool] = lambda: False,
        capabilities: Iterable[str] = (),
        on_result: Callable[[dict[str, Any]], None] | None = None,
    ) -> None:
        """Set up the session; nothing is sent until async_start."""
        self.hass = hass
        self.domain = domain
        self.peer_domain = peer_domain
        self.entry_id = entry_id
        self.cooperative = cooperative
        self._regulator_entities = regulator_entities
        self._maintenance = maintenance
        self.capabilities = tuple(capabilities)
        self._on_result = on_result
        # Whether async_start has run: before it nobody has been greeted yet.
        self.started = False
        # Counts the sessions: a hello, or a session that becomes cooperative, starts a
        # new one, and the requests made in the one before must be made again.
        self.epoch = 0
        self.state = STATE_INDEPENDENT
        self.peer: Peer | None = None
        self.last_heartbeat: datetime | None = None  # last heartbeat received
        self.last_message: dict[str, Any] | None = None  # last message received
        self._was_cooperative = False
        self._seq = 0
        self._unsubs: list[CALLBACK_TYPE] = []
        self._listeners: list[Callable[[], None]] = []
        # Data messages: the last payload sent of each type and when, and the last
        # one received of each type from the peer and when.
        self._sent: dict[str, tuple[dict[str, Any], datetime]] = {}
        self._received: dict[str, tuple[dict[str, Any], datetime]] = {}

    # ------------------------------------------------------------------
    # Life cycle
    # ------------------------------------------------------------------

    async def async_start(self) -> None:
        """Listen, start the heartbeat and greet the other integration if loaded."""
        self._unsubs.append(
            self.hass.bus.async_listen(EVENT_COORDINATION, self._handle_event)
        )
        self._unsubs.append(
            async_track_time_interval(self.hass, self._tick, HEARTBEAT_INTERVAL)
        )
        if self._peer_entries():
            self._send(MESSAGE_HELLO, self._hello_payload(reply=False))
        self.started = True
        self._update()

    async def async_stop(self) -> None:
        """Say bye, stop listening and remove the issues of this entry."""
        if self.peer is not None and not self.peer.stale:
            self._send(MESSAGE_BYE, {}, to=self.peer.entry_id)
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        self._listeners.clear()
        for issue in (ISSUE_AVAILABLE, ISSUE_INCOMPATIBLE):
            issue_registry.async_delete_issue(
                self.hass, self.domain, self._issue_id(issue)
            )

    @callback
    def async_add_listener(self, listener: Callable[[], None]) -> CALLBACK_TYPE:
        """Call `listener` when the state or the last message changes."""
        self._listeners.append(listener)

        @callback
        def remove() -> None:
            if listener in self._listeners:
                self._listeners.remove(listener)

        return remove

    # ------------------------------------------------------------------
    # Public view
    # ------------------------------------------------------------------

    @property
    def agreed_version(self) -> int | None:
        """Version agreed with the peer; None without a session."""
        return None if self.peer is None else self.peer.version

    def attributes(self) -> dict[str, Any]:
        """Attributes of the Coordination sensor."""
        peer = self.peer
        return {
            "agreed_version": self.agreed_version,
            "last_heartbeat": None
            if self.last_heartbeat is None
            else self.last_heartbeat.isoformat(),
            "last_message": self.last_message,
            "peer": None
            if peer is None
            else {"domain": self.peer_domain, "entry_id": peer.entry_id},
            "peer_cooperative": None if peer is None else peer.cooperative,
            "cooperative_enabled": self.cooperative,
            "data_received": {
                kind: at.isoformat() for kind, (_, at) in sorted(self._received.items())
            },
        }

    def diagnostics(self) -> dict[str, Any]:
        """Data for the downloadable diagnostics."""
        peer = self.peer
        return {
            "state": self.state,
            **self.attributes(),
            "regulator_entities": sorted(self._own_entities()),
            "peer_detail": None
            if peer is None
            else {
                "versions": list(peer.versions),
                "capabilities": list(peer.capabilities),
                "regulator_entities": list(peer.regulator_entities),
                "same_heater": peer.same_heater,
                "last_seen": peer.last_seen.isoformat(),
                "maintenance": peer.maintenance,
                "stale": peer.stale,
            },
            "data_sent": {
                kind: {"time": at.isoformat(), "payload": payload}
                for kind, (payload, at) in sorted(self._sent.items())
            },
            "data_received_detail": {
                kind: {"time": at.isoformat(), "payload": payload}
                for kind, (payload, at) in sorted(self._received.items())
            },
        }

    # ------------------------------------------------------------------
    # Data messages (phase 3)
    # ------------------------------------------------------------------

    def can_send(self, kind: str) -> bool:
        """Whether a data message of this type goes out now.

        Only in a cooperative session, only the sender's own types, and only those
        the peer announced in its hello.
        """
        peer = self.peer
        return (
            self.state == STATE_COOPERATIVE
            and peer is not None
            and kind in DATA_MESSAGES.get(self.domain, ())
            and kind in self.capabilities
            and kind in peer.capabilities
        )

    def publish(
        self,
        kind: str,
        payload: dict[str, Any],
        *,
        every: timedelta,
        changed: Callable[[dict[str, Any], dict[str, Any]], bool] | None = None,
    ) -> bool:
        """Send a data message if it changed enough, or if `every` has elapsed.

        Call it on every update cycle with the current payload. A change goes out
        at most once a minute; `changed(old, new)` says whether it matters (by
        default, any difference). Returns True when the message was sent.
        """
        if not self.can_send(kind):
            return False
        assert self.peer is not None
        now = dt_util.utcnow()
        if (last := self._sent.get(kind)) is not None:
            previous, at = last
            age = now - at + SEND_TOLERANCE
            moved = (
                (previous != payload) if changed is None else changed(previous, payload)
            )
            if not ((moved and age >= MIN_SEND_INTERVAL) or age >= every):
                return False
        self._send(kind, payload, to=self.peer.entry_id)
        self._sent[kind] = (payload, now)
        return True

    def send(self, kind: str, payload: dict[str, Any]) -> bool:
        """Send a message at once (a request); False when it cannot go out."""
        if not self.can_send(kind):
            return False
        assert self.peer is not None
        self._send(kind, payload, to=self.peer.entry_id)
        return True

    def peer_announced(self, kind: str) -> bool:
        """Whether the peer of the session announced this message type in its hello."""
        return self.peer is not None and kind in self.peer.capabilities

    def received(self, kind: str) -> dict[str, Any] | None:
        """The last payload of this type from the peer; None outside cooperative."""
        if self.state != STATE_COOPERATIVE:
            return None
        found = self._received.get(kind)
        return None if found is None else found[0]

    def received_at(self, kind: str) -> datetime | None:
        """When the last payload of this type arrived; None outside cooperative."""
        if self.state != STATE_COOPERATIVE:
            return None
        found = self._received.get(kind)
        return None if found is None else found[1]

    # ------------------------------------------------------------------
    # Messages
    # ------------------------------------------------------------------

    def _send(self, kind: str, payload: dict[str, Any], to: str | None = None) -> None:
        version = (
            max(PROTOCOL_VERSIONS)
            if kind == MESSAGE_HELLO
            else (self.agreed_version or 1)
        )
        self.hass.bus.async_fire(
            EVENT_COORDINATION,
            {
                "protocol": version,
                "type": kind,
                "sender": self.domain,
                "entry_id": self.entry_id,
                "to": to,
                "sent_at": dt_util.utcnow().isoformat(),
                "payload": payload,
            },
        )

    def _hello_payload(self, reply: bool) -> dict[str, Any]:
        return {
            "versions": list(PROTOCOL_VERSIONS),
            "capabilities": list(self.capabilities),
            "cooperative": self.cooperative,
            "regulator_entities": sorted(self._own_entities()),
            "reply": reply,
        }

    @callback
    def _handle_event(self, event: Event) -> None:
        data = event.data
        sender, entry_id, kind = (
            data.get("sender"),
            data.get("entry_id"),
            data.get("type"),
        )
        if sender != self.peer_domain or not isinstance(entry_id, str):
            return  # our own messages, or another domain's
        if data.get("to") not in (None, self.entry_id):
            return
        if entry_id not in self._peer_entries():
            _LOGGER.debug(
                "Ignoring %s from %s %s: not a loaded entry", kind, sender, entry_id
            )
            return
        payload = data.get("payload") if isinstance(data.get("payload"), dict) else {}
        now = dt_util.utcnow()
        if kind == MESSAGE_HELLO:
            self._on_hello(entry_id, payload, now)
        elif kind == MESSAGE_HEARTBEAT:
            self._on_heartbeat(entry_id, payload, now)
        elif kind == MESSAGE_BYE:
            self._on_bye(entry_id)
        elif kind in DATA_MESSAGES.get(self.peer_domain, ()):
            if not self._on_data(entry_id, kind, payload, now):
                return
        else:
            return  # a message type of a later phase or version: ignored
        self.last_message = {"type": kind, "sender": sender, "time": now.isoformat()}
        self._update()
        if (
            kind == MESSAGE_REQUEST_RESULT
            and self.state == STATE_COOPERATIVE
            and self._on_result is not None
        ):
            self._on_result(payload)

    def _on_hello(self, entry_id: str, payload: dict[str, Any], now: datetime) -> None:
        versions = tuple(
            int(v) for v in payload.get("versions", ()) if isinstance(v, int)
        )
        common = set(versions) & set(PROTOCOL_VERSIONS)
        entities = tuple(
            str(e) for e in payload.get("regulator_entities", ()) if isinstance(e, str)
        )
        candidate = Peer(
            entry_id=entry_id,
            versions=versions,
            version=max(common) if common else None,
            capabilities=tuple(str(c) for c in payload.get("capabilities", ())),
            cooperative=bool(payload.get("cooperative", False)),
            regulator_entities=entities,
            same_heater=self._same_heater(entities),
            last_seen=now,
        )
        current = self.peer
        # A hello opens or renews the session: the other side may have lost what
        # it had, so everything is sent again, and what it sent before is dropped
        # until it sends it again.
        self._sent.clear()
        self._received.clear()
        self.epoch += 1
        if not (
            current is not None
            and current.entry_id != entry_id
            and self._in_session(current)
            and not current.stale
            and not candidate.same_heater
        ):
            # Another entry on another water heater does not replace a live session.
            self.peer = candidate
        if not payload.get("reply", False):
            self._send(MESSAGE_HELLO, self._hello_payload(reply=True), to=entry_id)

    def _on_data(
        self, entry_id: str, kind: str, payload: dict[str, Any], now: datetime
    ) -> bool:
        """Keep a data message from the peer of the session; False: ignored."""
        peer = self.peer
        if (
            peer is None
            or peer.entry_id != entry_id
            or peer.stale
            or not self._in_session(peer)
            or kind not in self.capabilities
        ):
            return False
        if kind != MESSAGE_REQUEST_RESULT:
            self._received[kind] = (payload, now)
        return True

    def _on_heartbeat(
        self, entry_id: str, payload: dict[str, Any], now: datetime
    ) -> None:
        peer = self.peer
        if peer is None or peer.entry_id != entry_id or peer.stale:
            # No session with it, or a lost one: a new hello, and its reply restores it.
            self._send(MESSAGE_HELLO, self._hello_payload(reply=False), to=entry_id)
            return
        peer.last_seen = now
        peer.cooperative = bool(payload.get("cooperative", peer.cooperative))
        peer.maintenance = bool(payload.get("maintenance", False))
        self.last_heartbeat = now

    def _on_bye(self, entry_id: str) -> None:
        if self.peer is not None and self.peer.entry_id == entry_id:
            self.peer.stale = True

    @callback
    def _tick(self, now: datetime) -> None:
        """Every 60 s: send the heartbeat and check the peer's."""
        peer = self.peer
        if peer is not None and peer.entry_id not in self._peer_entries():
            peer.stale = True  # its entry is gone (removed, disabled, failed)
        elif peer is not None and not peer.stale and self._in_session(peer):
            if dt_util.utcnow() - peer.last_seen >= HEARTBEAT_TIMEOUT:
                _LOGGER.info(
                    "No heartbeat from %s for %s", self.peer_domain, HEARTBEAT_TIMEOUT
                )
                peer.stale = True
            else:
                self._seq += 1
                self._send(
                    MESSAGE_HEARTBEAT,
                    {
                        "seq": self._seq,
                        "cooperative": self.cooperative,
                        "maintenance": self._in_maintenance(),
                    },
                    to=peer.entry_id,
                )
        self._update()

    # ------------------------------------------------------------------
    # State
    # ------------------------------------------------------------------

    def _evaluate(self) -> str:
        peer = self.peer
        if peer is None or peer.version is None or not peer.same_heater:
            return STATE_INDEPENDENT
        if peer.stale:
            if self._was_cooperative and peer.entry_id in self._peer_entries():
                return STATE_DEGRADED
            return STATE_INDEPENDENT
        if self.cooperative and peer.cooperative:
            return STATE_COOPERATIVE
        return STATE_PROPOSED

    @callback
    def _update(self) -> None:
        state = self._evaluate()
        if state == STATE_INDEPENDENT and self.peer is not None and self.peer.stale:
            self.peer = None  # a lost session that is not degraded is over
        if state != STATE_COOPERATIVE:
            self._received.clear()
            self._sent.clear()
        elif self.state != STATE_COOPERATIVE:
            self._sent.clear()  # a new cooperative session: send everything
            self.epoch += 1
        if state == STATE_COOPERATIVE:
            self._was_cooperative = True
        elif state in (STATE_INDEPENDENT, STATE_PROPOSED):
            self._was_cooperative = False
        if state != self.state:
            _LOGGER.info(
                "Coordination with %s: %s -> %s", self.peer_domain, self.state, state
            )
        self.state = state
        self._update_issues()
        for listener in list(self._listeners):
            listener()

    def _update_issues(self) -> None:
        peer = self.peer
        available = self.state == STATE_PROPOSED and not self.cooperative
        incompatible = peer is not None and peer.version is None and peer.same_heater
        placeholders = {"peer": _TITLES.get(self.peer_domain, self.peer_domain)}
        for issue, active in (
            (ISSUE_AVAILABLE, available),
            (ISSUE_INCOMPATIBLE, incompatible),
        ):
            if active:
                issue_registry.async_create_issue(
                    self.hass,
                    self.domain,
                    self._issue_id(issue),
                    is_fixable=False,
                    severity=issue_registry.IssueSeverity.WARNING,
                    translation_key=issue,
                    translation_placeholders=placeholders,
                )
            else:
                issue_registry.async_delete_issue(
                    self.hass, self.domain, self._issue_id(issue)
                )

    def _issue_id(self, issue: str) -> str:
        return f"{issue}_{self.entry_id}"

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _in_session(peer: Peer) -> bool:
        """A version in common and the same water heater: heartbeats are exchanged."""
        return peer.version is not None and peer.same_heater

    def _peer_entries(self) -> set[str]:
        """IDs of the other domain's entries that are loaded or being set up."""
        return {
            entry.entry_id
            for entry in self.hass.config_entries.async_entries(self.peer_domain)
            if entry.state in _PRESENT
        }

    def _own_entities(self) -> set[str]:
        return {entity for entity in self._regulator_entities() if entity}

    def _same_heater(self, theirs: Iterable[str]) -> bool:
        """The same regulator entity, or entities of the same device."""
        ours, theirs = self._own_entities(), set(theirs)
        if ours & theirs:
            return True
        registry = entity_registry.async_get(self.hass)

        def devices(entities: set[str]) -> set[str]:
            found = set()
            for entity_id in entities:
                if (
                    entry := registry.async_get(entity_id)
                ) is not None and entry.device_id:
                    found.add(entry.device_id)
            return found

        return bool(devices(ours) & devices(theirs))

    def _in_maintenance(self) -> bool:
        return bool(self._maintenance())


_TITLES = {"tankwise_heater": "TankWise", "solarsplit": "SolarSplit"}
