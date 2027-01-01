"""Actuator: what switches the heating element, and what it is doing.

Three kinds of installation:

* ``regulator``: a regulator (solar diverter) with a manual mode. In
  automatic it sends the surplus to the element, between 0 and 100 %; in
  manual the element heats at full power from the grid.
* ``switch``: a plug or relay that is on or off.
* ``none``: nothing to switch; TankWise only watches.

This module is pure Python and must not import Home Assistant.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

REGULATOR = "regulator"
SWITCH = "switch"
NONE = "none"

PERCENT_UNIT = "%"
POWER_UNITS = {"W": 1.0, "kW": 1000.0}


class ActuatorStatus(StrEnum):
    """What the actuator is doing."""

    AUTOMATIC = "automatic"
    MANUAL = "manual"
    ON = "on"
    OFF = "off"
    NONE = "none"


@dataclass(frozen=True, slots=True)
class ActuatorState:
    """The actuator and its state (None: not known, or not of this kind)."""

    type: str
    status: ActuatorStatus | None
    mode: str | None = None  # regulator: "automatic" or "manual"
    percent: float | None = None  # regulator: share of the power, 0 to 100
    on: bool | None = None  # switch
    heating: bool = False  # the element draws power now


def regulator_percent(
    value: float | None,
    unit: str | None,
    heater_power_w: float,
) -> float | None:
    """Return the output of the regulator as a share of the power (0-100).

    ``value`` is what the regulator sensor reads: a percentage, or a power
    (then compared with the power of the element).
    """
    if value is None:
        return None
    if unit in POWER_UNITS:
        if heater_power_w <= 0:
            return None
        value = 100 * value * POWER_UNITS[unit] / heater_power_w
    elif unit not in (PERCENT_UNIT, None, ""):
        return None
    return max(0.0, min(100.0, value))


def actuator_state(
    kind: str,
    *,
    switch_on: bool | None,
    power_w: float | None,
    power_threshold_w: float,
    heater_power_w: float,
    regulator: float | None = None,
    regulator_unit: str | None = None,
) -> ActuatorState:
    """Return the state of the actuator.

    ``switch_on``: the manual mode of a regulator, or the plug of an on/off
    actuator (None: unavailable).
    """
    heating = power_w is not None and power_w > power_threshold_w
    if kind == NONE:
        return ActuatorState(NONE, ActuatorStatus.NONE, heating=heating)
    if kind == SWITCH:
        status = (
            None
            if switch_on is None
            else ActuatorStatus.ON
            if switch_on
            else ActuatorStatus.OFF
        )
        return ActuatorState(SWITCH, status, on=switch_on, heating=heating)
    percent = regulator_percent(regulator, regulator_unit, heater_power_w)
    if switch_on is None:
        return ActuatorState(REGULATOR, None, percent=percent, heating=heating)
    if switch_on:
        # Manual: full power, unless the sensor says otherwise.
        return ActuatorState(
            REGULATOR,
            ActuatorStatus.MANUAL,
            mode=ActuatorStatus.MANUAL.value,
            percent=100.0 if percent is None else percent,
            heating=heating,
        )
    return ActuatorState(
        REGULATOR,
        ActuatorStatus.AUTOMATIC,
        mode=ActuatorStatus.AUTOMATIC.value,
        percent=percent,
        heating=heating,
    )
