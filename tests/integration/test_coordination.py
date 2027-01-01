"""Coordination with SolarSplit (phases 2 and 3 of docs/coordination-protocol.md).

SolarSplit is simulated: a loaded config entry of its domain and a peer that only
talks through the ``energy_coordination`` events, as the real one does.
"""

from __future__ import annotations

from datetime import timedelta
import time
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import (
    device_registry as dr,
    entity_registry as er,
    issue_registry as ir,
)
import pytest
from pytest_homeassistant.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.tankwise_heater import planner as planner_module
from custom_components.tankwise_heater.const import (
    CONF_COOPERATIVE_MODE,
    CONF_REGULATOR_MODE_ENTITY,
    CONF_WATER_REGION,
    DOMAIN,
)
from custom_components.tankwise_heater.coordination import (
    DATA_MESSAGES,
    EVENT_COORDINATION,
)

from .conftest import set_input_states
from .test_plan import _setup as _setup_with_plan

SENSOR = "sensor.tankwise_coordination"
PEER_ID = "01KPEERSOLARSPLIT000000000"
MODE_ENTITY = "select.diverter_mode"
NOW = "2026-11-18 10:02:00+01:00"


class FakeSolarSplit:
    """SolarSplit's side of the protocol, driven by the test."""

    def __init__(
        self,
        hass: HomeAssistant,
        *,
        cooperative: bool = True,
        versions: tuple[int, ...] = (1,),
        entities: tuple[str, ...] = ("number.diverter_limit", MODE_ENTITY),
        capabilities: tuple[str, ...] = (),
    ) -> None:
        self.hass = hass
        self.capabilities = capabilities
        self.cooperative = cooperative
        self.versions = versions
        self.entities = entities
        self.received: list[dict[str, Any]] = []
        self.entry = MockConfigEntry(
            domain="solarsplit", entry_id=PEER_ID, state=ConfigEntryState.LOADED
        )
        self.entry.add_to_hass(hass)
        self._seq = 0
        hass.bus.async_listen(EVENT_COORDINATION, self._on_event)

    @callback
    def _on_event(self, event: Event) -> None:
        if event.data.get("sender") != DOMAIN:
            return
        self.received.append(dict(event.data))
        payload = event.data["payload"]
        if event.data["type"] == "hello" and not payload["reply"]:
            self.hello(reply=True, to=event.data["entry_id"])

    def _fire(self, kind: str, payload: dict[str, Any], to: str | None = None) -> None:
        self.hass.bus.async_fire(
            EVENT_COORDINATION,
            {
                "protocol": max(self.versions),
                "type": kind,
                "sender": "solarsplit",
                "entry_id": PEER_ID,
                "to": to,
                "sent_at": "2026-11-18T09:00:00+00:00",
                "payload": payload,
            },
        )

    def hello(self, reply: bool = False, to: str | None = None) -> None:
        self._fire(
            "hello",
            {
                "versions": list(self.versions),
                "capabilities": list(self.capabilities),
                "cooperative": self.cooperative,
                "regulator_entities": list(self.entities),
                "reply": reply,
            },
            to,
        )

    def heartbeat(self) -> None:
        self._seq += 1
        self._fire(
            "heartbeat",
            {"seq": self._seq, "cooperative": self.cooperative, "maintenance": False},
        )

    def bye(self) -> None:
        self._fire("bye", {})

    def data(self, kind: str, payload: dict[str, Any]) -> None:
        self._fire(kind, payload, to=None)

    def sent(self, kind: str) -> list[dict[str, Any]]:
        return [message for message in self.received if message["type"] == kind]


@pytest.fixture
def entry_options(entry_options: dict[str, Any]) -> dict[str, Any]:
    """The regulator's mode entity, and a region other than the former default."""
    return {
        **entry_options,
        CONF_REGULATOR_MODE_ENTITY: MODE_ENTITY,
        CONF_WATER_REGION: "mainland",
    }


async def _start(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    set_input_states(hass)
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def _tick(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, seconds: float = 60
) -> None:
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    # The periodic refresh is a background task, and it waits for the optimiser
    # in the executor when the plan is due (a new slot): without waiting for
    # it here, a slow run leaves it unfinished, the next minutes get no
    # refresh, and what is sent depends on the real clock.
    await hass.async_block_till_done(wait_background_tasks=True)


def _state(hass: HomeAssistant) -> str:
    return hass.states.get(SENSOR).state


def _issues(hass: HomeAssistant) -> set[str]:
    return {
        issue_id.rsplit("_", 1)[0]
        for (domain, issue_id) in ir.async_get(hass).issues
        if domain == DOMAIN
        and issue_id.startswith(("cooperative_available", "coordination_incompatible"))
    }


def _with_cooperative(
    entry_options: dict[str, Any], mock_entry: MockConfigEntry
) -> MockConfigEntry:
    return MockConfigEntry(
        domain=mock_entry.domain,
        title=mock_entry.title,
        unique_id=mock_entry.unique_id,
        version=mock_entry.version,
        minor_version=mock_entry.minor_version,
        data=dict(mock_entry.data),
        options={**entry_options, CONF_COOPERATIVE_MODE: True},
    )


@pytest.fixture
def cooperative_entry(
    entry_options: dict[str, Any], mock_entry: MockConfigEntry
) -> MockConfigEntry:
    """A TankWise entry with cooperative mode on."""
    return _with_cooperative(entry_options, mock_entry)


async def test_alone_it_never_leaves_independent(
    hass: HomeAssistant,
    cooperative_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Without SolarSplit: independent, no message on the bus, no issue."""
    events: list[Event] = []
    hass.bus.async_listen(EVENT_COORDINATION, events.append)
    await _start(hass, cooperative_entry)
    for _ in range(10):
        await _tick(hass, freezer)
    state = hass.states.get(SENSOR)
    assert state.state == "independent"
    assert state.attributes["agreed_version"] is None
    assert state.attributes["last_heartbeat"] is None
    assert state.attributes["cooperative_enabled"] is True
    assert events == []
    assert _issues(hass) == set()


async def test_both_with_cooperative_off_only_propose(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """Both on the same heater, the option off here: proposed and a notice."""
    peer = FakeSolarSplit(hass)
    await _start(hass, mock_entry)
    assert len(peer.sent("hello")) == 1  # greeted at setup, answered by the peer
    assert _state(hass) == "proposed"
    assert _issues(hass) == {"cooperative_available"}
    assert mock_entry.options[CONF_COOPERATIVE_MODE] is False  # never enabled by itself
    for _ in range(3):
        peer.heartbeat()
        await _tick(hass, freezer)
    assert _state(hass) == "proposed"
    assert hass.states.get(SENSOR).attributes["agreed_version"] == 1


async def test_peer_with_cooperative_off_is_proposed_without_notice(
    hass: HomeAssistant,
    cooperative_entry: MockConfigEntry,
) -> None:
    """On here and off in SolarSplit: proposed; the notice is SolarSplit's."""
    FakeSolarSplit(hass, cooperative=False)
    await _start(hass, cooperative_entry)
    assert _state(hass) == "proposed"
    assert _issues(hass) == set()


async def test_both_enabled_hello_and_cooperative(
    hass: HomeAssistant,
    cooperative_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Hello, version 1 agreed, cooperative; a heartbeat every 60 s."""
    peer = FakeSolarSplit(hass)
    await _start(hass, cooperative_entry)
    (hello,) = peer.sent("hello")
    assert hello["protocol"] == 1
    assert hello["entry_id"] == cooperative_entry.entry_id
    assert hello["payload"]["versions"] == [1]
    assert hello["payload"]["cooperative"] is True
    assert MODE_ENTITY in hello["payload"]["regulator_entities"]
    assert _state(hass) == "cooperative"
    assert _issues(hass) == set()

    peer.heartbeat()
    await _tick(hass, freezer)
    await _tick(hass, freezer)
    beats = peer.sent("heartbeat")
    assert [beat["payload"]["seq"] for beat in beats] == [1, 2]
    assert all(beat["to"] == PEER_ID for beat in beats)
    attributes = hass.states.get(SENSOR).attributes
    assert attributes["agreed_version"] == 1
    assert attributes["last_heartbeat"] is not None
    assert attributes["last_message"]["type"] == "heartbeat"
    assert attributes["last_message"]["sender"] == "solarsplit"
    assert attributes["peer"] == {"domain": "solarsplit", "entry_id": PEER_ID}


async def test_every_message_carries_the_new_domain(
    hass: HomeAssistant,
    cooperative_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """0.34.0: TankWise is ``tankwise_heater`` on the bus (SolarSplit 0.16.5).

    SolarSplit tells TankWise by the ``sender`` of its messages, and the data
    messages TankWise may send are listed under its own domain.
    """
    peer = FakeSolarSplit(hass, capabilities=ALL_DATA)
    await _start(hass, cooperative_entry)
    peer.heartbeat()
    await _tick(hass, freezer)
    assert _state(hass) == "cooperative"
    kinds = {message["type"] for message in peer.received}
    assert {"hello", "heartbeat"} <= kinds
    # Data messages too, not only the session: they are filtered by domain.
    assert kinds & set(DATA_MESSAGES[DOMAIN])
    assert {message["sender"] for message in peer.received} == {"tankwise_heater"}
    assert set(DATA_MESSAGES) == {"tankwise_heater", "solarsplit"}
    assert "tankwise" not in DATA_MESSAGES
    assert await hass.config_entries.async_unload(cooperative_entry.entry_id)
    await hass.async_block_till_done()
    assert peer.sent("bye")[-1]["sender"] == "tankwise_heater"


async def test_option_switched_on_later_in_solarsplit(
    hass: HomeAssistant,
    cooperative_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Proposed until SolarSplit's heartbeat says its option is on."""
    peer = FakeSolarSplit(hass, cooperative=False)
    await _start(hass, cooperative_entry)
    assert _state(hass) == "proposed"
    peer.cooperative = True
    peer.heartbeat()
    await hass.async_block_till_done()
    assert _state(hass) == "cooperative"


async def test_incompatible_versions(
    hass: HomeAssistant,
    cooperative_entry: MockConfigEntry,
) -> None:
    """No version in common: independent and an issue, until one is agreed."""
    peer = FakeSolarSplit(hass, versions=(2,))
    await _start(hass, cooperative_entry)
    assert _state(hass) == "independent"
    assert _issues(hass) == {"coordination_incompatible"}

    peer.versions = (1, 2)
    peer.hello()
    await hass.async_block_till_done()
    assert _state(hass) == "cooperative"
    assert hass.states.get(SENSOR).attributes["agreed_version"] == 1
    assert _issues(hass) == set()


async def test_other_water_heater_stays_independent(
    hass: HomeAssistant,
    cooperative_entry: MockConfigEntry,
) -> None:
    """SolarSplit on another regulator: two unrelated installations."""
    FakeSolarSplit(hass, entities=("number.other_limit", "select.other_mode"))
    await _start(hass, cooperative_entry)
    assert _state(hass) == "independent"
    assert _issues(hass) == set()


async def test_same_regulator_device_through_other_entities(
    hass: HomeAssistant,
    cooperative_entry: MockConfigEntry,
) -> None:
    """Different entities of the same regulator device are the same water heater."""
    other = MockConfigEntry(domain="esphome")
    other.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=other.entry_id, identifiers={("esphome", "diverter")}
    )
    registry = er.async_get(hass)
    for platform, key, object_id in (
        ("select", "mode", "diverter_mode"),
        ("number", "limit", "pwm_limit"),
    ):
        registry.async_get_or_create(
            platform, "esphome", key, device_id=device.id, suggested_object_id=object_id
        )
    FakeSolarSplit(hass, entities=("number.pwm_limit",))
    await _start(hass, cooperative_entry)
    assert _state(hass) == "cooperative"


async def test_lost_heartbeat_degrades_and_recovers(
    hass: HomeAssistant,
    cooperative_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """5 min without a heartbeat: degraded; back, a new hello and cooperative."""
    peer = FakeSolarSplit(hass)
    await _start(hass, cooperative_entry)
    assert _state(hass) == "cooperative"
    for _ in range(4):
        await _tick(hass, freezer)
    assert _state(hass) == "cooperative"  # 4 min: still within the timeout
    await _tick(hass, freezer)
    assert _state(hass) == "degraded"
    sent = len(peer.received)
    await _tick(hass, freezer)
    assert len(peer.received) == sent  # no heartbeat to a lost peer

    peer.heartbeat()  # SolarSplit is back: a heartbeat alone does not restore it
    await hass.async_block_till_done()
    (hello,) = peer.received[sent:]  # TankWise greets it again...
    assert hello["type"] == "hello"
    assert hello["payload"]["reply"] is False
    assert _state(hass) == "cooperative"  # ...and the reply restores the session


async def test_reload_of_tankwise_recovers_by_itself(
    hass: HomeAssistant,
    cooperative_entry: MockConfigEntry,
) -> None:
    """A reload says bye and greets again: cooperative without any action."""
    peer = FakeSolarSplit(hass)
    await _start(hass, cooperative_entry)
    assert _state(hass) == "cooperative"
    assert await hass.config_entries.async_reload(cooperative_entry.entry_id)
    await hass.async_block_till_done()
    assert [message["type"] for message in peer.received[-2:]] == ["bye", "hello"]
    assert _state(hass) == "cooperative"


async def test_reload_of_solarsplit_recovers_by_itself(
    hass: HomeAssistant,
    cooperative_entry: MockConfigEntry,
) -> None:
    """SolarSplit's bye: degraded at once; its hello after the reload: cooperative."""
    peer = FakeSolarSplit(hass)
    await _start(hass, cooperative_entry)
    peer.bye()
    await hass.async_block_till_done()
    assert _state(hass) == "degraded"
    peer.hello()
    await hass.async_block_till_done()
    assert _state(hass) == "cooperative"
    assert peer.received[-1]["payload"]["reply"] is True


async def test_solarsplit_removed_goes_back_to_independent(
    hass: HomeAssistant,
    cooperative_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Degraded while SolarSplit's entry is loaded; independent once it is gone."""
    peer = FakeSolarSplit(hass)
    await _start(hass, cooperative_entry)
    peer.bye()
    await hass.async_block_till_done()
    assert _state(hass) == "degraded"
    peer.entry.mock_state(hass, ConfigEntryState.NOT_LOADED)
    await _tick(hass, freezer)
    assert _state(hass) == "independent"
    assert hass.states.get(SENSOR).attributes["peer"] is None


async def test_messages_of_unknown_entries_are_ignored(
    hass: HomeAssistant,
    cooperative_entry: MockConfigEntry,
) -> None:
    """A hello from an entry that is not a loaded SolarSplit entry is ignored."""
    await _start(hass, cooperative_entry)
    hass.bus.async_fire(
        EVENT_COORDINATION,
        {
            "protocol": 1,
            "type": "hello",
            "sender": "solarsplit",
            "entry_id": "not-loaded",
            "to": None,
            "payload": {"versions": [1], "cooperative": True, "reply": True},
        },
    )
    await hass.async_block_till_done()
    assert _state(hass) == "independent"


async def test_no_planning_decision_changes(
    hass: HomeAssistant,
    cooperative_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """The same inputs give the same plan and the same control, cooperative or not."""
    freezer.move_to(NOW)
    await _setup_with_plan(hass, cooperative_entry)
    coordinator = cooperative_entry.runtime_data
    await coordinator.async_refresh()
    alone = coordinator.planner.plan
    assert alone is not None and _state(hass) == "independent"
    control = {
        entity_id: hass.states.get(entity_id).state
        for entity_id in (
            "select.tankwise_mode",
            "switch.diverter_manual_mode",
            "switch.water_heater",
        )
    }

    peer = FakeSolarSplit(hass)
    peer.hello()
    await hass.async_block_till_done()
    assert _state(hass) == "cooperative"
    coordinator.planner.request("test")
    await coordinator.async_refresh()
    await hass.async_block_till_done()
    assert coordinator.planner.plan == alone
    assert {entity_id: hass.states.get(entity_id).state for entity_id in control} == (
        control
    )


async def test_incompatible_issue_stays_while_solarsplit_is_there(
    hass: HomeAssistant,
    cooperative_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """No heartbeats without a common version, and the issue does not time out."""
    peer = FakeSolarSplit(hass, versions=(2,))
    await _start(hass, cooperative_entry)
    for _ in range(10):
        await _tick(hass, freezer)
    assert _state(hass) == "independent"
    assert _issues(hass) == {"coordination_incompatible"}
    assert peer.sent("heartbeat") == []
    peer.entry.mock_state(hass, ConfigEntryState.NOT_LOADED)
    await _tick(hass, freezer)
    assert _issues(hass) == set()


# ----------------------------------------------------------------------
# Phase 3: data messages
# ----------------------------------------------------------------------

TANKWISE_DATA = (
    "heater_need",
    "capacity_now",
    "urgency",
    "solar_value",
    "grid_heating_plan",
)
ALL_DATA = (
    *TANKWISE_DATA,
    "solar_allocation",
    "surplus_forecast",
    "solar_state",
    "power_margin",
)
RESERVED = "sensor.solarsplit_reserved_surplus"
DAY = "2026-11-18"


def _surplus_forecast(watts: float) -> dict[str, Any]:
    """SolarSplit's forecast: ``watts`` reserved from 11:00 to 14:00, heater urgent."""
    hours = {f"{DAY}T{hour:02d}:00:00+01:00": watts for hour in range(11, 14)}
    return {
        "hours": {key: {"expected_w": 3000.0, "reserved_w": 0.0} for key in hours},
        "reserved_if_not_urgent": hours,
    }


async def test_hello_announces_the_data_messages(
    hass: HomeAssistant, cooperative_entry: MockConfigEntry
) -> None:
    """TankWise implements every data message of version 1, and its requests."""
    peer = FakeSolarSplit(hass)
    await _start(hass, cooperative_entry)
    (hello,) = peer.sent("hello")
    capabilities = hello["payload"]["capabilities"]
    # The nine of the first releases come first, as they always did.
    assert sorted(capabilities[:9]) == sorted(ALL_DATA)
    assert capabilities[9:] == ["grid_allowance", "solar_opt_out", "request_result"]


async def test_no_data_to_a_peer_that_did_not_announce_it(
    hass: HomeAssistant,
    cooperative_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A SolarSplit of phase 2 announces nothing: TankWise sends it no data."""
    freezer.move_to(NOW)
    peer = FakeSolarSplit(hass)
    await _setup_with_plan(hass, cooperative_entry)
    for _ in range(3):
        peer.heartbeat()
        await _tick(hass, freezer)
    assert _state(hass) == "cooperative"
    assert not any(peer.sent(kind) for kind in TANKWISE_DATA)


async def test_data_messages_sent_in_cooperative_mode(
    hass: HomeAssistant,
    cooperative_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Need, capacity, urgency, value of the sun and grid heating, to the peer."""
    freezer.move_to(NOW)
    peer = FakeSolarSplit(hass, capabilities=ALL_DATA)
    await _setup_with_plan(hass, cooperative_entry)
    peer.heartbeat()
    await _tick(hass, freezer)
    assert _state(hass) == "cooperative"
    for kind in TANKWISE_DATA:
        (message,) = peer.sent(kind)
        assert message["to"] == PEER_ID
        assert message["protocol"] == 1
        assert message["entry_id"] == cooperative_entry.entry_id

    need = peer.sent("heater_need")[0]["payload"]
    assert set(need) == {
        "energy_kwh",
        "deadline",
        "target_temperature",
        "tank_temperature",
        "full",
    }
    assert need["full"] is False
    assert need["tank_temperature"] is not None
    capacity = peer.sent("capacity_now")[0]["payload"]
    assert capacity["max_w"] > 0
    assert 0 <= capacity["wanted_w"] <= capacity["max_w"]
    assert capacity["accepts_heat"] is True
    assert capacity["heater_w"] == capacity["max_w"]
    assert peer.sent("urgency")[0]["payload"]["level"] in ("none", "soon", "critical")
    heating = peer.sent("grid_heating_plan")[0]["payload"]["slots"]
    plan = cooperative_entry.runtime_data.planner.plan
    assert len(heating) == len(plan.heatings())
    assert all(slot["power_w"] > 0 for slot in heating)
    values = peer.sent("solar_value")[0]["payload"]["hours"]
    assert values and all(value >= 0 for value in values.values())

    # Capacity goes with every heartbeat; the need only on change or every 15 min.
    for _ in range(3):
        peer.heartbeat()
        await _tick(hass, freezer)
    assert len(peer.sent("capacity_now")) == 4
    assert len(peer.sent("heater_need")) == 1
    for _ in range(12):
        peer.heartbeat()
        await _tick(hass, freezer)
    assert len(peer.sent("heater_need")) == 2


async def test_heater_need_is_resent_whatever_the_optimiser_takes(
    hass: HomeAssistant,
    cooperative_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The 15 min resend does not depend on how long the planning takes.

    The plan is made again at 10:15, in the executor. On a busy machine that
    refresh used to be left unfinished by the test, and the resend of 10:18
    never came.
    """
    real = planner_module.optimise

    def slow(data: Any) -> Any:
        time.sleep(0.2)
        return real(data)

    freezer.move_to(NOW)
    peer = FakeSolarSplit(hass, capabilities=ALL_DATA)
    await _setup_with_plan(hass, cooperative_entry)
    monkeypatch.setattr(planner_module, "optimise", slow)
    for minute in range(1, 17):
        peer.heartbeat()
        await _tick(hass, freezer)
        # One refresh a minute, each one finished: capacity goes with all.
        assert len(peer.sent("capacity_now")) == minute
        # Sent at 10:03, again at 10:18 and not before.
        assert len(peer.sent("heater_need")) == (2 if minute == 16 else 1)


async def test_reserve_comes_through_the_protocol(
    hass: HomeAssistant,
    entry_options: dict[str, Any],
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Cooperative: the reserve is SolarSplit's message; degraded: the sensor again."""
    from custom_components.tankwise_heater.const import CONF_RESERVED_SURPLUS_ENTITY

    freezer.move_to(NOW)
    hass.states.async_set(
        RESERVED,
        "500",
        {"hours": {}, "hours_if_not_urgent": {f"{DAY}T12:00:00+01:00": 500.0}},
    )
    entry = _with_cooperative(
        {**entry_options, CONF_RESERVED_SURPLUS_ENTITY: RESERVED}, mock_entry
    )
    peer = FakeSolarSplit(hass, capabilities=ALL_DATA)
    await _setup_with_plan(hass, entry)
    planner = entry.runtime_data.planner
    # No message yet: the sensor stands in.
    assert planner.reserve_source == "entity"
    assert list(planner.reserved_surplus.values()) == [500.0]

    peer.data("surplus_forecast", _surplus_forecast(1200.0))
    peer.heartbeat()
    await _tick(hass, freezer)
    assert planner.reserve_source == "protocol"
    assert sorted(planner.reserved_surplus.values()) == [1200.0] * 3
    assert planner.plan_reason == "reserved_surplus"
    attributes = hass.states.get(SENSOR).attributes
    assert "surplus_forecast" in attributes["data_received"]

    # SolarSplit goes silent: degraded, and TankWise goes on with what it has alone.
    for _ in range(6):
        await _tick(hass, freezer)
    assert _state(hass) == "degraded"
    assert planner.reserve_source == "entity"
    assert list(planner.reserved_surplus.values()) == [500.0]
    assert hass.states.get(SENSOR).attributes["data_received"] == {}


async def test_data_from_another_entry_is_ignored(
    hass: HomeAssistant,
    cooperative_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """Data from an entry that is not the peer of the session counts for nothing."""
    freezer.move_to(NOW)
    peer = FakeSolarSplit(hass, capabilities=ALL_DATA)
    await _setup_with_plan(hass, cooperative_entry)
    hass.bus.async_fire(
        EVENT_COORDINATION,
        {
            "protocol": 1,
            "type": "surplus_forecast",
            "sender": "solarsplit",
            "entry_id": "01KSOMEONEELSE00000000000",
            "to": None,
            "sent_at": "2026-11-18T09:00:00+00:00",
            "payload": _surplus_forecast(1500.0),
        },
    )
    peer.heartbeat()
    await _tick(hass, freezer)
    assert cooperative_entry.runtime_data.planner.reserved_surplus == {}
    assert hass.states.get(SENSOR).attributes["data_received"] == {}


async def test_no_data_and_no_reserve_from_the_protocol_when_proposed(
    hass: HomeAssistant, mock_entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    """Cooperative mode off here: nothing is sent and SolarSplit's data is not used."""
    freezer.move_to(NOW)
    peer = FakeSolarSplit(hass, capabilities=ALL_DATA)
    await _setup_with_plan(hass, mock_entry)
    peer.data("surplus_forecast", _surplus_forecast(1200.0))
    peer.heartbeat()
    await _tick(hass, freezer)
    assert _state(hass) == "proposed"
    assert not any(peer.sent(kind) for kind in TANKWISE_DATA)
    assert mock_entry.runtime_data.planner.reserved_surplus == {}
