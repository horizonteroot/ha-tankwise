"""The heater switch is only closed again after TankWise's own cut.

A switch that something else opened (the user's safety automation that cuts
the water heater's supply) is never closed: when in doubt it stays open and a
repair issue says why.
"""

from __future__ import annotations

from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import Context, HomeAssistant, ServiceCall
from homeassistant.helpers import issue_registry as ir
import pytest
from pytest_homeassistant.common import (
    MockConfigEntry,
    async_mock_service,
)

from custom_components.tankwise_heater.const import (
    CONF_APPOINTMENTS,
    CONF_ENERGY_SENSOR,
    CONF_EXPORT_POWER_SENSOR,
    CONF_INJECTION_PRICE_SENSOR,
    CONF_SAFETY_CUT_ENTITY,
    DEFAULT_PARAMETERS,
    DOMAIN,
)
from custom_components.tankwise_heater.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.tankwise_heater.model.control import CutHold
from custom_components.tankwise_heater.model.planning import Mode

from .conftest import ENERGY, EXPORT_POWER, HEATER_SWITCH, INJECTION, MANUAL
from .test_control import EVENING, _minute, _orders, _setup

SAFETY_CUT = "binary_sensor.heater_safety_cut"
# Cheap hours 14:00-16:00 and an appointment at 17:00: the plan heats now.
HEATING = "2026-11-18 14:31:00+01:00"
CLOSE = (HEATER_SWITCH, "turn_on")
CUT = (HEATER_SWITCH, "turn_off")


@pytest.fixture
def entry_options() -> dict[str, Any]:
    return {
        **DEFAULT_PARAMETERS,
        CONF_ENERGY_SENSOR: ENERGY,
        CONF_INJECTION_PRICE_SENSOR: INJECTION,
        CONF_EXPORT_POWER_SENSOR: EXPORT_POWER,
        CONF_APPOINTMENTS: [EVENING],
    }


@pytest.fixture
def switch_calls() -> list[list[ServiceCall]]:
    return []


def _with_safety_cut(entry: MockConfigEntry) -> MockConfigEntry:
    return MockConfigEntry(
        domain=entry.domain,
        title=entry.title,
        unique_id=entry.unique_id,
        version=entry.version,
        minor_version=entry.minor_version,
        data=dict(entry.data),
        options={**entry.options, CONF_SAFETY_CUT_ENTITY: SAFETY_CUT},
    )


def _issue(hass: HomeAssistant, entry: MockConfigEntry, kind: str):
    return ir.async_get(hass).async_get_issue(DOMAIN, f"{kind}_{entry.entry_id}")


def _stored(hass_storage: dict[str, Any], entry: MockConfigEntry) -> dict[str, Any]:
    return hass_storage[f"{DOMAIN}.{entry.entry_id}"]["data"]["controller"]


async def _lose_regulator(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    calls: list,
) -> None:
    """TankWise heats and the regulator becomes unavailable; one minute passes."""
    freezer.move_to(HEATING)
    await _setup(hass, entry, calls)
    assert _orders(calls) == [(MANUAL, "turn_on")]
    hass.states.async_set(MANUAL, "unavailable")
    await _minute(hass, entry, freezer, power="1500")
    assert CUT not in _orders(calls)  # within the margin


async def _own_cut(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    calls: list,
) -> Context:
    """The regulator is lost and TankWise opens the heater switch itself."""
    await _lose_regulator(hass, entry, freezer, calls)
    await _minute(hass, entry, freezer, 2)
    (cut,) = [call for call in calls[1] if call.data["entity_id"] == HEATER_SWITCH]
    assert not entry.runtime_data.controller.state.heater_cut
    # The switch goes off with the context of TankWise's order.
    hass.states.async_set(HEATER_SWITCH, "off", context=cut.context)
    hass.states.async_set(POWER_OFF[0], "0", hass.states.get(POWER_OFF[0]).attributes)
    await hass.async_block_till_done()
    state = entry.runtime_data.controller.state
    assert state.heater_cut and state.cut_context == cut.context.id
    return cut.context


POWER_OFF = ("sensor.heater_power",)


async def _regulator_back(
    hass: HomeAssistant, entry: MockConfigEntry, freezer: FrozenDateTimeFactory
) -> None:
    hass.states.async_set(MANUAL, "off")
    await _minute(hass, entry, freezer)


async def test_own_cut_is_saved_at_once_and_closed_when_the_regulator_returns(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    switch_calls: list,
    hass_storage: dict[str, Any],
) -> None:
    context = await _own_cut(hass, mock_entry, freezer, switch_calls)
    # Saved without waiting for the delayed save (no time has passed).
    stored = _stored(hass_storage, mock_entry)
    assert stored["heater_cut"] is True
    assert stored["cut_context"] == context.id

    await _regulator_back(hass, mock_entry, freezer)
    assert CLOSE in _orders(switch_calls)
    stored = _stored(hass_storage, mock_entry)
    assert stored["heater_cut"] is False and stored["cut_context"] is None
    assert _issue(hass, mock_entry, "heater_cut_open") is None


async def test_cut_by_something_else_within_the_margin_is_never_closed(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    switch_calls: list,
) -> None:
    """The switch is already open when TankWise would cut: no order, no mark."""
    await _lose_regulator(hass, mock_entry, freezer, switch_calls)
    hass.states.async_set(HEATER_SWITCH, "off", context=Context())
    await _minute(hass, mock_entry, freezer, 2, power="0")
    await _minute(hass, mock_entry, freezer, power="0")
    assert CUT not in _orders(switch_calls)
    state = mock_entry.runtime_data.controller.state
    assert not state.heater_cut and state.cuts == []

    await _regulator_back(hass, mock_entry, freezer)
    await _minute(hass, mock_entry, freezer, 5)
    assert CLOSE not in _orders(switch_calls)
    assert _issue(hass, mock_entry, "heater_switch_off") is not None
    assert _issue(hass, mock_entry, "heater_cut_open") is None


async def test_switch_opened_by_another_context_after_the_order_is_not_marked(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    switch_calls: list,
) -> None:
    await _lose_regulator(hass, mock_entry, freezer, switch_calls)
    await _minute(hass, mock_entry, freezer, 2)
    assert CUT in _orders(switch_calls)
    hass.states.async_set(HEATER_SWITCH, "off", context=Context())
    await hass.async_block_till_done()
    assert not mock_entry.runtime_data.controller.state.heater_cut

    await _regulator_back(hass, mock_entry, freezer)
    assert CLOSE not in _orders(switch_calls)
    assert _issue(hass, mock_entry, "heater_switch_off") is not None


async def test_order_by_something_else_after_the_cut_is_never_closed(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    switch_calls: list,
    hass_storage: dict[str, Any],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """A safety automation switches off a switch that is already off.

    The state does not change, so only the order tells that the cut is no
    longer TankWise's alone.
    """
    await _own_cut(hass, mock_entry, freezer, switch_calls)
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": HEATER_SWITCH}, blocking=True
    )
    await hass.async_block_till_done()
    state = mock_entry.runtime_data.controller.state
    assert not state.heater_cut and state.cut_released is CutHold.TOUCHED
    stored = _stored(hass_storage, mock_entry)  # saved at once
    assert stored["heater_cut"] is False and stored["cut_released"] == "touched"

    await _regulator_back(hass, mock_entry, freezer)
    await _minute(hass, mock_entry, freezer, 5)
    assert CLOSE not in _orders(switch_calls)
    issue = _issue(hass, mock_entry, "heater_cut_open")
    assert issue is not None
    assert "something else switched it" in issue.translation_placeholders["reason"]
    assert _issue(hass, mock_entry, "heater_switch_off") is None
    assert "The heater switch is not closed again" in caplog.text
    diagnostics = await async_get_config_entry_diagnostics(hass, mock_entry)
    assert diagnostics["controller"]["heater_open"] == "touched"

    # Somebody closes it: nothing left to report.
    hass.states.async_set(HEATER_SWITCH, "on", context=Context())
    await _minute(hass, mock_entry, freezer)
    assert _issue(hass, mock_entry, "heater_cut_open") is None
    assert _stored(hass_storage, mock_entry)["cut_released"] is None


@pytest.mark.parametrize(
    "service_data",
    [
        {"entity_id": [HEATER_SWITCH, "switch.other"]},
        {"entity_id": "all"},
        {"area_id": "boiler_room"},
    ],
)
async def test_any_order_that_may_reach_the_switch_ends_the_mark(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    switch_calls: list,
    service_data: dict[str, Any],
) -> None:
    await _own_cut(hass, mock_entry, freezer, switch_calls)
    await hass.services.async_call("switch", "turn_off", service_data, blocking=True)
    await hass.async_block_till_done()
    assert not mock_entry.runtime_data.controller.state.heater_cut


async def test_orders_for_other_switches_keep_the_mark(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    switch_calls: list,
) -> None:
    await _own_cut(hass, mock_entry, freezer, switch_calls)
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": "switch.other"}, blocking=True
    )
    await hass.async_block_till_done()
    assert mock_entry.runtime_data.controller.state.heater_cut


async def test_state_change_by_something_else_after_the_cut_is_never_closed(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    switch_calls: list,
) -> None:
    """The relay restarts (unavailable, then off): TankWise cannot tell."""
    await _own_cut(hass, mock_entry, freezer, switch_calls)
    hass.states.async_set(HEATER_SWITCH, "unavailable")
    hass.states.async_set(HEATER_SWITCH, "off")
    await hass.async_block_till_done()
    assert not mock_entry.runtime_data.controller.state.heater_cut

    await _regulator_back(hass, mock_entry, freezer)
    assert CLOSE not in _orders(switch_calls)
    assert _issue(hass, mock_entry, "heater_cut_open") is not None


async def test_own_cut_waits_for_the_probe(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    switch_calls: list,
) -> None:
    await _own_cut(hass, mock_entry, freezer, switch_calls)
    hass.states.async_set(MANUAL, "off")
    await _minute(hass, mock_entry, freezer, temperature="unavailable")
    assert CLOSE not in _orders(switch_calls)
    issue = _issue(hass, mock_entry, "heater_cut_open")
    assert "temperature is not available" in issue.translation_placeholders["reason"]
    await _minute(hass, mock_entry, freezer, temperature="72.5")
    assert CLOSE not in _orders(switch_calls)
    issue = _issue(hass, mock_entry, "heater_cut_open")
    assert "safety maximum" in issue.translation_placeholders["reason"]

    await _minute(hass, mock_entry, freezer, temperature="45.0")
    assert CLOSE in _orders(switch_calls)
    assert _issue(hass, mock_entry, "heater_cut_open") is None


@pytest.mark.parametrize("safety", ["on", "unknown", "unavailable", None])
async def test_safety_cut_entity_blocks_the_manual_mode(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    switch_calls: list,
    safety: str | None,
) -> None:
    """On, unknown, unavailable or missing: TankWise does not heat."""
    entry = _with_safety_cut(mock_entry)
    if safety is not None:
        hass.states.async_set(SAFETY_CUT, safety)
    freezer.move_to(HEATING)
    await _setup(hass, entry, switch_calls)
    await _minute(hass, entry, freezer, 3)
    assert _orders(switch_calls) == []
    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    assert diagnostics["controller"]["safety_cut_entity"] == SAFETY_CUT
    assert diagnostics["controller"]["safety_cut"] is (True if safety == "on" else None)

    hass.states.async_set(SAFETY_CUT, "off")
    await _minute(hass, entry, freezer)
    assert _orders(switch_calls) == [(MANUAL, "turn_on")]


async def test_safety_cut_entity_going_on_ends_the_manual_mode_and_the_boost(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    switch_calls: list,
) -> None:
    entry = _with_safety_cut(mock_entry)
    hass.states.async_set(SAFETY_CUT, "off")
    freezer.move_to(HEATING)
    await _setup(hass, entry, switch_calls)
    assert _orders(switch_calls) == [(MANUAL, "turn_on")]
    hass.states.async_set(MANUAL, "on")
    await _minute(hass, entry, freezer, power="1500")

    hass.states.async_set(SAFETY_CUT, "on")
    await _minute(hass, entry, freezer, power="1500")
    assert (MANUAL, "turn_off") in _orders(switch_calls)

    hass.states.async_set(MANUAL, "off")
    controller = entry.runtime_data.controller
    await controller.async_start_boost()
    await hass.async_block_till_done()
    assert controller.boost is None
    assert _orders(switch_calls).count((MANUAL, "turn_on")) == 1


async def test_safety_cut_entity_on_ends_the_mark_for_good(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    switch_calls: list,
    hass_storage: dict[str, Any],
) -> None:
    entry = _with_safety_cut(mock_entry)
    hass.states.async_set(SAFETY_CUT, "off")
    await _own_cut(hass, entry, freezer, switch_calls)

    hass.states.async_set(SAFETY_CUT, "on")
    await hass.async_block_till_done()
    state = entry.runtime_data.controller.state
    assert not state.heater_cut and state.cut_released is CutHold.SAFETY_CUT
    assert _stored(hass_storage, entry)["cut_released"] == "safety_cut"  # at once

    # Off again and the regulator back: the cut is no longer TankWise's.
    hass.states.async_set(SAFETY_CUT, "off")
    await _regulator_back(hass, entry, freezer)
    await _minute(hass, entry, freezer, 5)
    assert CLOSE not in _orders(switch_calls)
    issue = _issue(hass, entry, "heater_cut_open")
    assert "safety cut entity went on" in issue.translation_placeholders["reason"]


@pytest.mark.parametrize("safety", ["unknown", "unavailable"])
async def test_safety_cut_entity_unknown_keeps_the_switch_open_meanwhile(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    switch_calls: list,
    safety: str,
) -> None:
    entry = _with_safety_cut(mock_entry)
    hass.states.async_set(SAFETY_CUT, "off")
    await _own_cut(hass, entry, freezer, switch_calls)

    hass.states.async_set(SAFETY_CUT, safety)
    await _regulator_back(hass, entry, freezer)
    await _minute(hass, entry, freezer, 5)
    assert CLOSE not in _orders(switch_calls)
    assert entry.runtime_data.controller.state.heater_cut
    issue = _issue(hass, entry, "heater_cut_open")
    assert "unknown or unavailable" in issue.translation_placeholders["reason"]

    hass.states.async_set(SAFETY_CUT, "off")
    await _minute(hass, entry, freezer)
    assert CLOSE in _orders(switch_calls)
    assert _issue(hass, entry, "heater_cut_open") is None


@pytest.mark.parametrize("mode", [Mode.SHADOW, Mode.OFF])
async def test_no_cut_in_shadow_nor_off(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    switch_calls: list,
    mode: Mode,
) -> None:
    """The regulator is lost while the element heats: TankWise does not act."""
    freezer.move_to(HEATING)
    await _setup(hass, mock_entry, switch_calls, mode=mode)
    hass.states.async_set(MANUAL, "unavailable")
    await _minute(hass, mock_entry, freezer, power="1500")
    await _minute(hass, mock_entry, freezer, 5, power="1500")
    await _minute(hass, mock_entry, freezer, 5, power="1500")
    assert _orders(switch_calls) == []
    assert not mock_entry.runtime_data.controller.state.heater_cut


@pytest.mark.parametrize("mode", [Mode.SHADOW, Mode.OFF])
async def test_own_cut_is_closed_when_the_regulator_returns_in_shadow_or_off(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    switch_calls: list,
    mode: Mode,
) -> None:
    """TankWise gives back what it took, like the manual mode."""
    await _own_cut(hass, mock_entry, freezer, switch_calls)
    await mock_entry.runtime_data.async_set_mode(mode)
    await hass.async_block_till_done()
    assert CLOSE not in _orders(switch_calls)  # the regulator is still lost

    await _regulator_back(hass, mock_entry, freezer)
    assert CLOSE in _orders(switch_calls)
    assert not mock_entry.runtime_data.controller.state.heater_cut


@pytest.mark.parametrize("mode", [Mode.SHADOW, Mode.OFF])
async def test_touched_cut_stays_open_in_shadow_or_off_with_its_issue(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    switch_calls: list,
    mode: Mode,
) -> None:
    await _own_cut(hass, mock_entry, freezer, switch_calls)
    await mock_entry.runtime_data.async_set_mode(mode)
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": HEATER_SWITCH}, blocking=True
    )
    await _regulator_back(hass, mock_entry, freezer)
    assert CLOSE not in _orders(switch_calls)
    assert _issue(hass, mock_entry, "heater_cut_open") is not None


async def test_mark_and_context_survive_a_reload(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    switch_calls: list,
) -> None:
    context = await _own_cut(hass, mock_entry, freezer, switch_calls)
    old = mock_entry.runtime_data.controller

    assert await hass.config_entries.async_reload(mock_entry.entry_id)
    await hass.async_block_till_done()
    controller = mock_entry.runtime_data.controller
    assert controller is not old
    assert controller.state.heater_cut
    assert controller.state.cut_context == context.id
    calls = [
        async_mock_service(hass, "switch", service)
        for service in ("turn_on", "turn_off")
    ]

    await _regulator_back(hass, mock_entry, freezer)
    assert CLOSE in _orders(calls)
    assert not mock_entry.runtime_data.controller.state.heater_cut


async def test_touched_mark_survives_a_reload(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    switch_calls: list,
) -> None:
    await _own_cut(hass, mock_entry, freezer, switch_calls)
    await hass.services.async_call(
        "switch", "turn_off", {"entity_id": HEATER_SWITCH}, blocking=True
    )
    await hass.async_block_till_done()

    assert await hass.config_entries.async_reload(mock_entry.entry_id)
    await hass.async_block_till_done()
    state = mock_entry.runtime_data.controller.state
    assert not state.heater_cut and state.cut_released is CutHold.TOUCHED
    calls = [
        async_mock_service(hass, "switch", service)
        for service in ("turn_on", "turn_off")
    ]
    await _regulator_back(hass, mock_entry, freezer)
    assert CLOSE not in _orders(calls)
    assert _issue(hass, mock_entry, "heater_cut_open") is not None


async def test_cut_whose_last_change_is_not_the_cut_is_not_closed(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    switch_calls: list,
) -> None:
    """As after a restart of Home Assistant: the state has a new context."""
    await _own_cut(hass, mock_entry, freezer, switch_calls)
    await hass.config_entries.async_unload(mock_entry.entry_id)
    # Nobody is watching: the switch state is written again.
    hass.states.async_set(HEATER_SWITCH, "off", force_update=True, context=Context())
    hass.states.async_remove(HEATER_SWITCH)
    hass.states.async_set(HEATER_SWITCH, "off")
    assert await hass.config_entries.async_setup(mock_entry.entry_id)
    await hass.async_block_till_done()
    calls = [
        async_mock_service(hass, "switch", service)
        for service in ("turn_on", "turn_off")
    ]
    assert mock_entry.runtime_data.controller.state.heater_cut

    await _regulator_back(hass, mock_entry, freezer)
    assert CLOSE not in _orders(calls)
    issue = _issue(hass, mock_entry, "heater_cut_open")
    assert "not TankWise's cut" in issue.translation_placeholders["reason"]
