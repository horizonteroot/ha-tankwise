"""Safety automations: left out of the conflicting automations repair."""

from __future__ import annotations

from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.tankwise.const import (
    CONF_ENERGY_SENSOR,
    CONF_EXPORT_POWER_SENSOR,
    CONF_INJECTION_PRICE_SENSOR,
    CONF_SAFETY_AUTOMATIONS,
    DEFAULT_PARAMETERS,
    DOMAIN,
)
from custom_components.tankwise.diagnostics import (
    async_get_config_entry_diagnostics,
)

from .conftest import ENERGY, EXPORT_POWER, HEATER_SWITCH, INJECTION, MANUAL
from .test_control import _setup

OLD_BOOST = "automation.old_regulator_boost"
TRIAC_CUT = "automation.stuck_triac_cut"
NOW = "2026-11-18 10:00:00+01:00"


@pytest.fixture
def entry_options() -> dict[str, Any]:
    return {
        **DEFAULT_PARAMETERS,
        CONF_ENERGY_SENSOR: ENERGY,
        CONF_INJECTION_PRICE_SENSOR: INJECTION,
        CONF_EXPORT_POWER_SENSOR: EXPORT_POWER,
    }


@pytest.fixture
def switch_calls() -> list[list[ServiceCall]]:
    return []


def _automation(
    automation_id: str, alias: str, action: str, entity_id: str
) -> dict[str, Any]:
    return {
        "id": automation_id,
        "alias": alias,
        "triggers": [{"trigger": "event", "event_type": automation_id}],
        "actions": [{"action": action, "target": {"entity_id": entity_id}}],
    }


async def _automations(hass: HomeAssistant) -> None:
    """An old boost that fights the controller, and a stuck-triac safety cut."""
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": [
                _automation(
                    "old_boost", "Old regulator boost", "switch.turn_on", MANUAL
                ),
                _automation(
                    "triac_cut", "Stuck triac cut", "switch.turn_off", HEATER_SWITCH
                ),
            ]
        },
    )
    await hass.async_block_till_done()


def _issue(hass: HomeAssistant, entry: MockConfigEntry) -> ir.IssueEntry | None:
    return ir.async_get(hass).async_get_issue(
        DOMAIN, f"conflicting_automations_{entry.entry_id}"
    )


def _with_safety(entry: MockConfigEntry, safety: list[str]) -> MockConfigEntry:
    return MockConfigEntry(
        domain=entry.domain,
        title=entry.title,
        unique_id=entry.unique_id,
        version=entry.version,
        minor_version=entry.minor_version,
        data=dict(entry.data),
        options={**entry.options, CONF_SAFETY_AUTOMATIONS: safety},
    )


def test_option_is_empty_by_default() -> None:
    assert DEFAULT_PARAMETERS[CONF_SAFETY_AUTOMATIONS] == []


async def test_without_the_option_both_are_conflicts(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    switch_calls: list,
) -> None:
    freezer.move_to(NOW)
    await _automations(hass)
    await _setup(hass, mock_entry, switch_calls)
    controller = mock_entry.runtime_data.controller
    assert controller.conflicting_automations() == [OLD_BOOST, TRIAC_CUT]
    assert controller.safety_automations == ()
    assert _issue(hass, mock_entry) is not None


async def test_excluded_automation_is_not_a_conflict(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    switch_calls: list,
) -> None:
    """The safety cut is left out; the old boost is still reported."""
    freezer.move_to(NOW)
    await _automations(hass)
    entry = _with_safety(mock_entry, [TRIAC_CUT])
    await _setup(hass, entry, switch_calls)
    assert entry.runtime_data.controller.conflicting_automations() == [OLD_BOOST]
    issue = _issue(hass, entry)
    assert issue is not None
    assert OLD_BOOST in issue.translation_placeholders["automations"]
    assert TRIAC_CUT not in issue.translation_placeholders["automations"]

    diagnostics = await async_get_config_entry_diagnostics(hass, entry)
    assert diagnostics["controller"]["conflicting_automations"] == [OLD_BOOST]
    assert diagnostics["controller"]["safety_automations"] == [TRIAC_CUT]


async def test_repair_clears_when_every_conflict_is_excluded(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    switch_calls: list,
) -> None:
    freezer.move_to(NOW)
    await _automations(hass)
    entry = _with_safety(mock_entry, [OLD_BOOST, TRIAC_CUT])
    await _setup(hass, entry, switch_calls)
    assert entry.runtime_data.controller.conflicting_automations() == []
    assert _issue(hass, entry) is None


async def test_changing_the_option_updates_the_repair_at_once(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    switch_calls: list,
) -> None:
    """The cached check is redone when the option changes, without waiting."""
    freezer.move_to(NOW)
    await _automations(hass)
    await _setup(hass, mock_entry, switch_calls)
    assert _issue(hass, mock_entry) is not None

    # Same moment: only the option changed (no reload, no time passed).
    hass.config_entries.async_update_entry(
        mock_entry,
        options={
            **mock_entry.options,
            CONF_SAFETY_AUTOMATIONS: [OLD_BOOST, TRIAC_CUT],
        },
    )
    await mock_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    assert _issue(hass, mock_entry) is None


@pytest.mark.parametrize(
    "safety",
    [
        ["automation.deleted_long_ago"],  # removed
        [TRIAC_CUT, "automation.stuck_triac_cut_old_name"],  # renamed since
        [""],  # an empty entry
    ],
)
async def test_missing_or_renamed_safety_automation_is_harmless(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    switch_calls: list,
    safety: list[str],
) -> None:
    freezer.move_to(NOW)
    await _automations(hass)
    entry = _with_safety(mock_entry, safety)
    await _setup(hass, entry, switch_calls)
    expected = [OLD_BOOST] if TRIAC_CUT in safety else [OLD_BOOST, TRIAC_CUT]
    assert entry.runtime_data.controller.conflicting_automations() == expected
    assert _issue(hass, entry) is not None
    await async_get_config_entry_diagnostics(hass, entry)
