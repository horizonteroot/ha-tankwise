"""The grid allowance and the solar opt-out agreed with SolarSplit.

SolarSplit is simulated, as in test_coordination.py: a peer that answers the
requests on the ``energy_coordination`` bus the way the test tells it to.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import Event, HomeAssistant, callback
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.tankwise.const import (
    CONF_ANTI_LEGIONELLA_RETURN,
    CONF_COOPERATIVE_MODE,
    CONF_REGULATOR_OUTPUT_SWITCH,
    CONF_SOLAR_HEATING_AWAY,
    DOMAIN,
)

from . import test_away as away, test_grid_allowance as allowance
from .conftest import MANUAL, OCCUPANCY, OUTPUT
from .test_coordination import FakeSolarSplit
from .test_grid_allowance import (
    MANUAL_ON,
    ORIGINAL,
    TARGET,
    _minute,
    _target,
)
from .test_solar import DAY, forecast_entries  # noqa: F401

SENSOR = "sensor.tankwise_coordination"
OLD = (
    "energy_need",
    "storage_capacity",
    "urgency",
    "solar_value",
    "grid_run_plan",
    "solar_allocation",
)
NEW = (*OLD, "grid_allowance", "solar_opt_out", "request_result")
COOPERATIVE = {CONF_COOPERATIVE_MODE: True}
NO_SUN = {**COOPERATIVE, CONF_SOLAR_HEATING_AWAY: False}


class Peer(FakeSolarSplit):
    """A SolarSplit that answers the requests as the test says.

    ``grant`` and ``opt_out``: ``"accepted"``, a reason to reject with, or
    None to say nothing. ``watts``: what is accepted of a grant, if less.
    """

    def __init__(
        self,
        hass: HomeAssistant,
        *,
        capabilities: tuple[str, ...] = NEW,
        grant: str | None = "accepted",
        watts: float | None = None,
        opt_out: str | None = "accepted",
    ) -> None:
        super().__init__(hass, entities=(MANUAL,), capabilities=capabilities)
        self.grant = grant
        self.watts = watts
        self.opt_out = opt_out
        # The orders sent to the entities, to tell what came first.
        self.calls: list[Any] = []
        self.order: list[tuple[str, Any, int]] = []

    @callback
    def _on_event(self, event: Event) -> None:
        super()._on_event(event)
        if event.data.get("sender") != DOMAIN:
            return
        kind, payload = event.data["type"], event.data["payload"]
        if kind == "grid_allowance":
            self.order.append((kind, payload["action"], len(self.calls)))
            if payload["action"] == "release":
                self._answer(kind, payload["id"], "ended", "released")
            elif self.grant == "accepted":
                asked = payload["watts"]
                watts = asked if self.watts is None else min(asked, self.watts)
                self._answer(
                    kind, payload["id"], "accepted", watts=watts, trimmed=watts < asked
                )
            elif self.grant is not None:
                self._answer(kind, payload["id"], "rejected", self.grant)
        elif kind == "solar_opt_out":
            self.order.append((kind, payload["active"], len(self.calls)))
            if not payload["active"]:
                self._answer(kind, None, "ended", "released")
            elif self.opt_out == "accepted":
                self._answer(kind, None, "accepted")
            elif self.opt_out is not None:
                self._answer(kind, None, "rejected", self.opt_out)

    def _answer(
        self,
        request: str,
        request_id: str | None,
        status: str,
        reason: str | None = None,
        **more: Any,
    ) -> None:
        self.data(
            "request_result",
            {
                "request": request,
                "id": request_id,
                "status": status,
                "reason": reason,
                "until": None,
                **more,
            },
        )

    def payloads(self, kind: str) -> list[dict[str, Any]]:
        return [message["payload"] for message in self.sent(kind)]


async def _beat(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    peer: Peer,
    minutes: int = 1,
) -> None:
    """Minutes of a healthy session: SolarSplit's heartbeat, then TankWise's turn."""
    for _ in range(minutes):
        peer.heartbeat()
        await _minute(hass, entry, freezer)


def _attribute(hass: HomeAssistant, name: str) -> Any:
    return hass.states.get(SENSOR).attributes[name]


# ----------------------------------------------------------------------
# 1. Grid allowance
# ----------------------------------------------------------------------


@pytest.fixture
def extra_options() -> dict[str, Any]:
    return dict(COOPERATIVE)


@pytest.fixture
def sun() -> bool | None:
    """None: the home of test_grid_allowance.py. Else the one of test_away.py."""
    return None


@pytest.fixture
def entry_options(
    extra_options: dict[str, Any],
    sun: bool | None,
    forecast_entries: list[str],  # noqa: F811
) -> dict[str, Any]:
    if sun is None:
        return allowance.entry_options.__wrapped__(extra_options, forecast_entries)
    return away.entry_options.__wrapped__(extra_options, sun, forecast_entries)


async def test_the_allowance_is_asked_and_used_when_solarsplit_accepts(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    peer = Peer(hass)
    calls = await allowance._setup(hass, mock_entry, freezer)
    assert hass.states.get(SENSOR).state == "cooperative"
    controller = mock_entry.runtime_data.controller
    # The regulator stays in automatic, with the import SolarSplit agreed to.
    assert calls == [_target(1250.0)]
    assert controller.state.allowing == 1250
    grant = peer.payloads("grid_allowance")[0]
    assert grant["action"] == "grant"
    assert grant["watts"] == 1250
    # Until the end of the heating run the plan has for now.
    assert grant["until"] == f"{DAY}T16:15:00+01:00"
    assert grant["id"].startswith(f"{DAY}T15:")
    assert _attribute(hass, "grid_allowance") == {
        "id": grant["id"],
        "watts": 1250,
        "until": grant["until"],
        "status": "accepted",
        "reason": None,
        "accepted_w": 1250,
        "trimmed": False,
    }

    # Renewed with every heartbeat, for the same heating run.
    await _beat(hass, mock_entry, freezer, peer, 3)
    grants = peer.payloads("grid_allowance")
    assert len(grants) == 4
    assert {message["id"] for message in grants} == {grant["id"]}
    assert {message["action"] for message in grants} == {"grant"}
    assert calls == [_target(1250.0)]


async def test_a_trimmed_allowance_is_the_one_used(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """The power limit of the house leaves room for 800 W of the 1250 asked."""
    peer = Peer(hass, watts=800)
    calls = await allowance._setup(hass, mock_entry, freezer)
    assert peer.payloads("grid_allowance")[0]["watts"] == 1250
    assert calls == [_target(800.0)]
    assert mock_entry.runtime_data.controller.state.allowing == 800
    status = _attribute(hass, "grid_allowance")
    assert status["accepted_w"] == 800 and status["trimmed"] is True
    await _beat(hass, mock_entry, freezer, peer, 2)
    assert calls == [_target(800.0)]


async def test_a_rejected_allowance_is_manual_mode(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    peer = Peer(hass, grant="grid_limit")
    calls = await allowance._setup(hass, mock_entry, freezer)
    assert len(peer.payloads("grid_allowance")) == 1
    assert calls == [MANUAL_ON]
    assert mock_entry.runtime_data.controller.state.allowing is None
    status = _attribute(hass, "grid_allowance")
    assert status["status"] == "refused" and status["reason"] == "grid_limit"
    # Not asked again for this heating run, and nothing to release.
    await _beat(hass, mock_entry, freezer, peer, 3)
    assert len(peer.payloads("grid_allowance")) == 1
    assert calls == [MANUAL_ON]


async def test_an_allowance_ended_by_solarsplit_goes_on_in_manual_mode(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    peer = Peer(hass)
    calls = await allowance._setup(hass, mock_entry, freezer)
    grant = peer.payloads("grid_allowance")[0]
    assert calls == [_target(1250.0)]
    peer._answer("grid_allowance", grant["id"], "ended", "grid_limit")
    await hass.async_block_till_done()
    assert calls == [_target(1250.0), MANUAL_ON, _target(ORIGINAL)]


async def test_a_solarsplit_without_the_capability_is_manual_mode(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """An older SolarSplit: everything as before the message existed."""
    peer = Peer(hass, capabilities=OLD)
    calls = await allowance._setup(hass, mock_entry, freezer)
    assert hass.states.get(SENSOR).state == "cooperative"
    await _beat(hass, mock_entry, freezer, peer, 2)
    assert calls == [MANUAL_ON]
    assert peer.payloads("grid_allowance") == []
    assert _attribute(hass, "grid_allowance") is None


async def test_without_an_answer_in_half_a_minute_it_is_manual_mode(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    peer = Peer(hass, grant=None)
    calls = await allowance._setup(hass, mock_entry, freezer)
    assert len(peer.payloads("grid_allowance")) == 1
    # Waiting: the regulator is left in automatic and nothing is imported.
    assert calls == []
    assert _attribute(hass, "grid_allowance")["status"] == "pending"
    freezer.tick(timedelta(seconds=20))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert calls == []
    freezer.tick(timedelta(seconds=12))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert calls == [MANUAL_ON]
    status = _attribute(hass, "grid_allowance")
    assert status["status"] == "refused" and status["reason"] == "no_answer"


async def test_the_allowance_is_released_when_its_heating_ends(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """At 16:00 the sun the plan counted on is over: manual mode from there."""
    peer = Peer(hass)
    calls = await allowance._setup(hass, mock_entry, freezer, time="15:56")
    grant = peer.payloads("grid_allowance")[0]
    assert calls == [_target(1250.0)]
    await _beat(hass, mock_entry, freezer, peer, 5)
    last = peer.payloads("grid_allowance")[-1]
    assert last == {"action": "release", "id": grant["id"]}
    assert calls == [_target(1250.0), MANUAL_ON, _target(ORIGINAL)]
    assert _attribute(hass, "grid_allowance") is None
    # Told once, and nothing more is asked for the rest of the heating.
    await _beat(hass, mock_entry, freezer, peer, 3)
    messages = peer.payloads("grid_allowance")
    assert messages[-1] == last
    assert [message["action"] for message in messages].count("release") == 1


async def test_a_boost_releases_the_allowance(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    peer = Peer(hass)
    calls = await allowance._setup(hass, mock_entry, freezer)
    await hass.services.async_call(DOMAIN, "boost", {"temperature": 60}, blocking=True)
    await hass.async_block_till_done()
    await _beat(hass, mock_entry, freezer, peer)
    assert peer.payloads("grid_allowance")[-1]["action"] == "release"
    assert calls == [_target(1250.0), MANUAL_ON, _target(ORIGINAL)]


async def test_a_restart_in_the_middle_asks_again_and_keeps_the_original_target(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Home Assistant stops without a word in the middle of the heating."""
    peer = Peer(hass)
    calls = await allowance._setup(hass, mock_entry, freezer)
    controller = mock_entry.runtime_data.controller

    async def _killed() -> None:
        return None

    monkeypatch.setattr(controller, "async_restore_grid_target", _killed)
    assert await hass.config_entries.async_unload(mock_entry.entry_id)
    await hass.async_block_till_done()
    assert calls == [_target(1250.0)]
    assert float(hass.states.get(TARGET).state) == 1250
    before = len(peer.payloads("grid_allowance"))

    # Back five minutes later: a new session, and SolarSplit forgot the grant.
    freezer.move_to(f"{DAY} 15:06:00+01:00")
    assert await hass.config_entries.async_setup(mock_entry.entry_id)
    await hass.async_block_till_done()
    await _beat(hass, mock_entry, freezer, peer)
    assert hass.states.get(SENSOR).state == "cooperative"
    controller = mock_entry.runtime_data.controller
    again = peer.payloads("grid_allowance")[before:]
    assert again and again[-1]["action"] == "grant"
    # The target the regulator had before the heating is the one remembered,
    # not the allowance left in it by the stop.
    assert controller.state.grid_target_original == ORIGINAL
    assert float(hass.states.get(TARGET).state) == 1250
    assert controller.state.allowing == 1250

    # ... and the one given back when the heating ends.
    freezer.move_to(f"{DAY} 15:59:30+01:00")
    await _beat(hass, mock_entry, freezer, peer, 2)
    assert peer.payloads("grid_allowance")[-1]["action"] == "release"
    assert calls[-1] == _target(ORIGINAL)
    assert float(hass.states.get(TARGET).state) == ORIGINAL
    assert controller.state.grid_target_original is None


# ----------------------------------------------------------------------
# 2. Solar opt-out
# ----------------------------------------------------------------------


async def _away_beat(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    peer: Peer,
    minutes: int = 1,
) -> None:
    for _ in range(minutes):
        peer.heartbeat()
        await away._refresh(hass, entry, freezer)


async def _leave(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    peer: Peer,
    **setup: Any,
) -> list[tuple[str, str]]:
    """Start TankWise with somebody home, and leave."""
    calls = await away._setup(hass, entry, freezer, **setup)
    peer.calls = calls
    assert hass.states.get(SENSOR).state == "cooperative"
    assert peer.payloads("solar_opt_out") == []
    peer.heartbeat()
    await away._occupancy(hass, entry, freezer, "off")
    return calls


def _solar_kwh(entry: MockConfigEntry) -> float:
    return sum(slot.solar_kwh for slot in entry.runtime_data.planner.plan.slots)


@pytest.mark.parametrize("sun", [True])
@pytest.mark.parametrize("extra_options", [NO_SUN])
async def test_away_without_solar_heating_solarsplit_is_told(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    peer = Peer(hass)
    calls = await _leave(hass, mock_entry, freezer, peer)
    coordinator = mock_entry.runtime_data
    sent = peer.payloads("solar_opt_out")
    assert sent[0] == {"active": True, "reason": "away", "until": None}
    assert all(message == sent[0] for message in sent)
    # SolarSplit keeps the sun out: the output is left alone.
    assert calls == []
    assert not coordinator.output_blocked
    assert coordinator.solar_blocked
    assert _attribute(hass, "solar_opt_out") == {
        "active": True,
        "reason": "away",
        "status": "accepted",
        "answer": None,
    }
    # Sent again with every heartbeat; the plan counts on no sun.
    await _away_beat(hass, mock_entry, freezer, peer, 3)
    assert len(peer.payloads("solar_opt_out")) == len(sent) + 3
    assert _solar_kwh(mock_entry) == 0
    assert calls == []

    peer.heartbeat()
    await away._occupancy(hass, mock_entry, freezer, "on")
    assert peer.payloads("solar_opt_out")[-1]["active"] is False
    assert not coordinator.solar_blocked
    assert _attribute(hass, "solar_opt_out") is None
    assert calls == []
    withdrawn = len(peer.payloads("solar_opt_out"))
    await _away_beat(hass, mock_entry, freezer, peer, 2)
    assert len(peer.payloads("solar_opt_out")) == withdrawn
    assert _solar_kwh(mock_entry) > 1.0


@pytest.mark.parametrize("sun", [True])
@pytest.mark.parametrize(
    "extra_options", [{**NO_SUN, CONF_REGULATOR_OUTPUT_SWITCH: None}]
)
async def test_the_opt_out_needs_no_output_switch(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    peer = Peer(hass)
    calls = await _leave(hass, mock_entry, freezer, peer)
    assert peer.payloads("solar_opt_out")[-1]["active"] is True
    assert mock_entry.runtime_data.solar_blocked
    assert _solar_kwh(mock_entry) == 0
    assert calls == []


@pytest.mark.parametrize("sun", [True])
@pytest.mark.parametrize("extra_options", [NO_SUN])
async def test_a_refused_opt_out_switches_the_output_off(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """SolarSplit is in shadow mode: TankWise does it itself, as alone."""
    peer = Peer(hass, opt_out="shadow")
    calls = await _leave(hass, mock_entry, freezer, peer)
    coordinator = mock_entry.runtime_data
    assert coordinator.output_blocked and coordinator.solar_blocked
    assert calls == [(OUTPUT, "turn_off")]
    hass.states.async_set(OUTPUT, "off")
    assert _attribute(hass, "solar_opt_out")["answer"] == "shadow"

    # SolarSplit starts acting: it takes over and the output comes back.
    peer.opt_out = "accepted"
    await _away_beat(hass, mock_entry, freezer, peer, 2)
    assert not coordinator.output_blocked and coordinator.solar_blocked
    assert calls == [(OUTPUT, "turn_off"), (OUTPUT, "turn_on")]


@pytest.mark.parametrize("sun", [True])
@pytest.mark.parametrize("extra_options", [NO_SUN])
async def test_an_opt_out_without_an_answer_switches_the_output_off(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    peer = Peer(hass, opt_out=None)
    calls = await away._setup(hass, mock_entry, freezer)
    hass.states.async_set(OCCUPANCY, "off")
    await mock_entry.runtime_data.async_replan("test")
    await hass.async_block_till_done()
    assert peer.payloads("solar_opt_out")[-1]["active"] is True
    # Waiting for the answer: nothing is touched yet.
    assert calls == []
    assert _attribute(hass, "solar_opt_out")["status"] == "pending"
    await _away_beat(hass, mock_entry, freezer, peer)
    assert calls == [(OUTPUT, "turn_off")]
    assert _attribute(hass, "solar_opt_out")["answer"] == "no_answer"


@pytest.mark.parametrize("sun", [True])
@pytest.mark.parametrize("extra_options", [NO_SUN])
async def test_with_a_solarsplit_without_the_capability_nothing_is_done(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """An older SolarSplit: as in 0.29.0, the output is left alone."""
    peer = Peer(hass, capabilities=OLD)
    calls = await _leave(hass, mock_entry, freezer, peer)
    await _away_beat(hass, mock_entry, freezer, peer, 2)
    coordinator = mock_entry.runtime_data
    assert peer.payloads("solar_opt_out") == []
    assert not coordinator.solar_blocked and not coordinator.output_blocked
    assert calls == []
    assert _solar_kwh(mock_entry) > 1.0


@pytest.mark.parametrize("sun", [True])
@pytest.mark.parametrize("extra_options", [NO_SUN])
async def test_a_degraded_session_switches_the_output_off(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """SolarSplit stops answering: TankWise is on its own again."""
    peer = Peer(hass)
    calls = await _leave(hass, mock_entry, freezer, peer)
    assert calls == []
    for _ in range(6):
        await away._refresh(hass, mock_entry, freezer)
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(SENSOR).state == "degraded"
    assert mock_entry.runtime_data.output_blocked
    assert calls == [(OUTPUT, "turn_off")]


@pytest.mark.parametrize("sun", [True])
@pytest.mark.parametrize("extra_options", [NO_SUN])
async def test_a_boost_while_away_withdraws_the_opt_out_first(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    peer = Peer(hass)
    calls = await _leave(hass, mock_entry, freezer, peer)
    assert set(peer.order) == {("solar_opt_out", True, 0)}

    await hass.services.async_call(DOMAIN, "boost", {"temperature": 60}, blocking=True)
    await hass.async_block_till_done()
    peer.heartbeat()
    await away._refresh(hass, mock_entry, freezer)
    assert calls == [(MANUAL, "turn_on")]
    # Withdrawn before the order to heat went out.
    assert peer.order[-1] == ("solar_opt_out", False, 0)
    assert _attribute(hass, "solar_opt_out") is None
    hass.states.async_set(MANUAL, "on")
    await _away_beat(hass, mock_entry, freezer, peer, 2)
    assert peer.order[-1] == ("solar_opt_out", False, 0)

    # The boost over, the home still empty: no sun again.
    await hass.services.async_call(DOMAIN, "cancel_boost", {}, blocking=True)
    await hass.async_block_till_done()
    hass.states.async_set(MANUAL, "off")
    await _away_beat(hass, mock_entry, freezer, peer, 2)
    assert peer.order[-1][:2] == ("solar_opt_out", True)
    assert calls == [(MANUAL, "turn_on"), (MANUAL, "turn_off")]


@pytest.mark.parametrize("sun", [False])
@pytest.mark.parametrize(
    "extra_options", [{**NO_SUN, CONF_ANTI_LEGIONELLA_RETURN: True}]
)
async def test_the_opt_out_is_withdrawn_before_the_return_cycle(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """Back after ten days: the cycle of the return heats from the grid."""
    peer = Peer(hass)
    calls = await _leave(
        hass, mock_entry, freezer, peer, buy=away._hourly(0.20, h13=0.05, h14=0.05)
    )
    planner = mock_entry.runtime_data.planner
    away._last_cycle(mock_entry, 10)
    assert set(peer.order) == {("solar_opt_out", True, 0)}

    peer.heartbeat()
    await away._occupancy(hass, mock_entry, freezer, "on")
    assert planner.away.return_pending
    assert planner.plan.legionella is not None
    assert peer.order[-1] == ("solar_opt_out", False, 0)
    assert calls == []

    # The cycle starts hours later, in the cheap ones, with nothing held back.
    freezer.move_to(f"{DAY} 13:20:00+01:00")
    for _ in range(2):
        peer.heartbeat()
        await _minute(hass, mock_entry, freezer)  # the probe keeps reporting
    assert calls == [(MANUAL, "turn_on")]
    assert peer.order[-1] == ("solar_opt_out", False, 0)
