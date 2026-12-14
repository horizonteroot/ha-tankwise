"""Actuator: what switches the element and what it is doing (0.21)."""

from __future__ import annotations

import pytest
from tankwise_model.actuator import (
    NONE,
    REGULATOR,
    SWITCH,
    ActuatorStatus,
    actuator_state,
    regulator_percent,
)


def _state(kind: str, **kwargs):
    values = {
        "switch_on": False,
        "power_w": 0.0,
        "power_threshold_w": 50.0,
        "heater_power_w": 1540.0,
    }
    return actuator_state(kind, **{**values, **kwargs})


def test_regulator_in_automatic_with_its_output() -> None:
    state = _state(REGULATOR, regulator=72.0, regulator_unit="%", power_w=1108.0)
    assert state.type == REGULATOR
    assert state.status is ActuatorStatus.AUTOMATIC
    assert (state.mode, state.percent, state.on) == ("automatic", 72.0, None)
    assert state.heating


def test_regulator_in_manual_is_full_power() -> None:
    state = _state(REGULATOR, switch_on=True, power_w=1540.0)
    assert state.status is ActuatorStatus.MANUAL
    assert (state.mode, state.percent) == ("manual", 100.0)
    # ... unless its sensor says what it gives.
    assert _state(REGULATOR, switch_on=True, regulator=98.0).percent == 98.0


def test_regulator_unavailable_is_unknown() -> None:
    state = _state(REGULATOR, switch_on=None)
    assert state.status is None and state.mode is None


def test_on_off_switch() -> None:
    on = _state(SWITCH, switch_on=True, power_w=1540.0)
    assert (on.type, on.status, on.on, on.heating) == (
        SWITCH,
        ActuatorStatus.ON,
        True,
        True,
    )
    assert on.mode is None and on.percent is None
    off = _state(SWITCH, switch_on=False)
    assert (off.status, off.on, off.heating) == (ActuatorStatus.OFF, False, False)
    assert _state(SWITCH, switch_on=None).status is None


def test_no_actuator() -> None:
    state = _state(NONE, switch_on=None, power_w=1500.0)
    assert (state.type, state.status) == (NONE, ActuatorStatus.NONE)
    assert state.on is None and state.percent is None
    assert state.heating  # the thermostat still heats by itself


@pytest.mark.parametrize(
    ("value", "unit", "expected"),
    [
        (72.0, "%", 72.0),
        (72.0, None, 72.0),
        (130.0, "%", 100.0),
        (-3.0, "%", 0.0),
        (770.0, "W", 50.0),
        (1.54, "kW", 100.0),
        (40.0, "°C", None),
        (None, "%", None),
    ],
)
def test_regulator_percent(
    value: float | None, unit: str | None, expected: float | None
) -> None:
    assert regulator_percent(value, unit, 1540.0) == expected
