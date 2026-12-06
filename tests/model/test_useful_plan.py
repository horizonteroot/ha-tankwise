"""The plan counts the useful litres of the layers above comfort (0.16.4).

The night of 1-2/12: after the evening showers the tank had a 33.5 °C mean
and a hot layer 6.4 °C above it that mixed away overnight. Counting the energy
above the mains water (0.16.3) the plan saw 64 L and heated almost nothing;
by morning the water at the top was below 38 °C.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from tankwise_model.optimizer import PlanInput, optimise

TZ = ZoneInfo("Europe/Berlin")
START = datetime(2026, 12, 2, 0, 45, tzinfo=TZ)
SLOTS = 45  # until 12:00
MAINS, COMFORT, SHOWER = 12.9, 38.0, 40.0
C = 0.001163


def _kwh(liters: float) -> float:
    return liters * C * (SHOWER - MAINS)


def _slot(clock: str) -> int:
    hour, minute = map(int, clock.split(":"))
    moment = START.replace(hour=hour, minute=minute)
    return int((moment - START) / timedelta(minutes=15))


def _input(**changes) -> PlanInput:
    demand = [0.0] * SLOTS
    demand[_slot("07:00")] = _kwh(25)  # the morning shower
    buy = [
        0.10 if 2 <= (START + timedelta(minutes=15 * i)).hour < 6 else 0.25
        for i in range(SLOTS)
    ]
    data = PlanInput(
        start=START,
        initial_temperature=33.5,
        volume_l=100,
        mains_temperature=MAINS,
        ambient_temperature=20.0,
        comfort_temperature=MAINS,  # the energy floor of a stratified tank
        shower_temperature=SHOWER,
        max_temperature=65.0,
        heater_power_w=1500,
        capacity_factor=0.9,
        usable_factor=0.85,
        ua_w_per_k=0.95,
        buy=buy,
        surplus_value=[0.05] * SLOTS,
        demand_kwh=demand,
        reserve_kwh=_kwh(10),
        stratified=True,
        comfort_min_temperature=COMFORT,
        top_excess=6.4,
        # The energy left at the end is worth nothing: only the demand heats.
        terminal_price=0.0,
    )
    for key, value in changes.items():
        object.__setattr__(data, key, value)
    return data


def _grid_before(plan, clock: str) -> float:
    return sum(slot.grid_kwh for slot in plan.slots[: _slot(clock)])


def test_energy_above_the_mains_water_saw_no_need_to_heat() -> None:
    """0.16.3: 64 useful litres at a 33.5 °C mean, so no heating."""
    plan = optimise(_input(stratified=False))
    assert _grid_before(plan, "07:00") == 0
    assert plan.slots[0].useful_liters == pytest.approx(
        0.85 * 100 * (33.5 - MAINS) / (SHOWER - MAINS), abs=0.1
    )


def test_a_tepid_tank_is_heated_before_the_morning_shower() -> None:
    plan = optimise(_input())
    # Now: only the top of the profile, a few litres that fade by morning.
    assert plan.slots[0].useful_liters < 15
    assert plan.slots[_slot("06:00")].useful_liters >= 0
    assert _grid_before(plan, "07:00") > 0.5
    # In the cheap hours, and enough for the shower and the reserve.
    assert (
        sum(slot.grid_kwh for slot in plan.slots[_slot("06:00") : _slot("07:00")]) == 0
    )
    assert plan.slots[_slot("07:00")].useful_liters >= 25 + 10 - 0.5
    assert not plan.at_risk


def test_the_margin_after_shortages_heats_more() -> None:
    """One step: 10 L more, and the useful layers 2 °C hotter.

    Without the degrees the litres alone would change nothing here: a tank
    just above 38 °C already holds 51 L, lukewarm.
    """
    plain = optimise(_input())
    assert plain.slots[_slot("07:00")].temperature == pytest.approx(38.5, abs=0.3)
    litres_only = optimise(_input(margin_liters=10.0))
    assert _grid_before(litres_only, "07:00") == pytest.approx(
        _grid_before(plain, "07:00")
    )
    margin = optimise(_input(margin_liters=10.0, comfort_min_temperature=COMFORT + 2))
    assert _grid_before(margin, "07:00") > _grid_before(plain, "07:00") + 0.2
    assert margin.slots[_slot("07:00")].temperature > COMFORT + 2
    assert margin.slots[_slot("07:00")].useful_liters >= 25 + 10 + 10 - 0.5


def test_a_hot_tank_needs_nothing_either_way() -> None:
    """A full tank: the same litres as before, no heating."""
    for stratified in (True, False):
        plan = optimise(
            _input(initial_temperature=60.0, top_excess=1.0, stratified=stratified)
        )
        assert _grid_before(plan, "07:00") == 0
    new = optimise(_input(initial_temperature=60.0, top_excess=0.0))
    old = optimise(_input(initial_temperature=60.0, top_excess=0.0, stratified=False))
    assert new.slots[0].useful_liters == pytest.approx(old.slots[0].useful_liters)
