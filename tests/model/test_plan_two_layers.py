"""0.25.1: the plan counts the litres of a tank in two layers as the sensor.

The evening of 17/12 again: at 20:57, after a 32 L shower, the tank held 68 L
at 51.1 °C over 32 L of mains water (a 39.9 °C mean). The sensor of the water
available said 84 L; the plan turned that energy into litres with a linear
profile and, inside the evening appointment, counted only the energy above a
25 °C mean: some 62 L, and a rescue recharge at the peak price.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from tankwise_model.optimizer import Block, PlanInput, _Model, optimise
from tankwise_model.profile import cold_layer, layered_useful_liters
from tankwise_model.tank import (
    WATER_HEAT_CAPACITY_KWH_PER_L_K as C,
    TankModel,
)

from .test_two_layers import SHEATH, _evening_of_17_12

TZ = ZoneInfo("Europe/Berlin")
START = datetime(2026, 12, 17, 21, 0, tzinfo=TZ)
SLOTS = 48  # until 09:00
MAINS = 16.0
SHOWER = 40.0
THRESHOLD = 42.0
MEAN = 39.9
HOT = 51.1
COLD_LITERS = 32.0
FULL = 60.8
# k_use by the top as the model gives it there: a top the model only assumes
# counts for half below 48 °C; one a probe measured counts whole from 48 °C.
ASSUMED = ((40.0, 0.425), (48.0, 0.425), (58.0, 0.85))
MEASURED = ((40.0, 0.425), (47.5, 0.425), (48.0, 0.85))


def _kwh(liters: float) -> float:
    return liters * C * (SHOWER - MAINS)


def _evening(liters_left: float, **changes) -> PlanInput:
    """21:00 on 17/12: the evening appointment runs until 22:00."""
    demand = [0.0] * SLOTS
    for slot in range(4):
        demand[slot] = _kwh(liters_left) / 4
    # The peak price until 22:00, the night valley, then the morning.
    buy = [0.31] * 4 + [0.14] * 36 + [0.21] * 8
    data = PlanInput(
        start=START,
        initial_temperature=MEAN,
        volume_l=100.0,
        mains_temperature=MAINS,
        ambient_temperature=20.0,
        comfort_temperature=MAINS,
        shower_temperature=SHOWER,
        max_temperature=FULL,
        heater_power_w=1500,
        capacity_factor=1.0,
        usable_factor=0.85,
        ua_w_per_k=1.0,
        buy=buy,
        surplus_value=[0.05] * SLOTS,
        demand_kwh=demand,
        blocks=[
            Block(
                "evening",
                "Evening",
                first=-1,
                last=4,
                minimum_kwh=0.0,
                demand_kwh=_kwh(liters_left),
            )
        ],
        rescue=True,
        rescue_margin_kwh=_kwh(5),
        stratified=True,
        comfort_min_temperature=THRESHOLD,
        top_excess=HOT - MEAN,
        usable_curve=ASSUMED,
        terminal_price=0.0,
    )
    return replace(data, **changes)


def _layers(**changes) -> dict:
    """What 0.25.1 passes on top: the two layers and the sensor's k_use."""
    return {
        "cold_liters": COLD_LITERS,
        "usable_factor_now": 0.85,
        "usable_curve_measured": MEASURED,
        "hot_measured_hours": 2.7,
        **changes,
    }


def test_the_plan_counts_the_litres_of_the_sensor() -> None:
    model = _Model(_evening(60, **_layers()))
    energy = 100 * C * (MEAN - MAINS)
    sensor = 0.85 * layered_useful_liters(
        100.0,
        HOT,
        *cold_layer(100.0, MEAN, HOT, MAINS, COLD_LITERS),
        MAINS,
        THRESHOLD,
        SHOWER,
    )
    assert sensor == pytest.approx(84.5, abs=0.5)
    assert model.useful_liters(energy, 0) == pytest.approx(sensor, abs=0.5)
    # The linear profile of 0.25.0 held 25 L in the same energy.
    old = _Model(_evening(60))
    assert old.useful_liters(energy, 0) == pytest.approx(25, abs=4)


def test_the_tank_of_the_model_gives_the_plan_its_layers() -> None:
    """The real evening through the tank model, then into the plan."""
    feed = _evening_of_17_12()
    state = feed.state
    assert state.thermocline_liters == pytest.approx(32, abs=1)
    assert state.hot_layer_temperature == pytest.approx(51.1, abs=0.3)
    assert 2.5 < state.hot_measured_hours <= 3.0
    assert state.usable_curve_measured != state.usable_curve
    data = _evening(
        60,
        initial_temperature=state.equivalent_temperature,
        top_excess=state.top_temperature - state.equivalent_temperature,
        usable_curve=state.usable_curve,
        cold_liters=state.thermocline_liters,
        usable_factor_now=state.usable_factor_now,
        usable_curve_measured=state.usable_curve_measured,
        hot_measured_hours=state.hot_measured_hours,
    )
    plan = optimise(data)
    assert plan.slots[0].useful_liters == pytest.approx(state.liters_available, abs=1.0)
    assert plan.rescue_kwh == 0 and not plan.at_risk
    # A tank that is not followed in layers passes none on.
    assert TankModel().layers(SHEATH) is None


def test_no_rescue_for_the_night_when_the_water_is_there() -> None:
    """60 L left to serve until 22:00, 84 L in the tank: nothing to rescue."""
    before = optimise(_evening(60))
    after = optimise(_evening(60, **_layers()))
    # 0.25.0: the energy above a 25 °C mean gave 62 L, less the rescue
    # margin, so it bought the rest at the peak price.
    assert before.rescue_kwh > 0.15
    assert before.rescue_cost > 0.04
    assert after.rescue_kwh == 0
    assert after.rescue_cost == 0
    assert not after.at_risk
    assert after.blocks[0].predicted_liters == pytest.approx(84.5, abs=1)
    assert _grid_until(after, 4) == 0


def test_the_rescue_still_comes_when_the_tank_is_short() -> None:
    """100 L left to serve with 84 L in the tank: the rest is rescued."""
    plan = optimise(_evening(100, **_layers()))
    assert plan.rescue_kwh > 0.3
    assert any(slot.rescue for slot in plan.slots[:4])
    # ... but less than when the plan held 62 L for the same tank.
    assert plan.rescue_kwh < optimise(_evening(100)).rescue_kwh
    # Really short: 20 L of hot water left over 80 L of mains water.
    mean = MAINS + 0.2 * (HOT - MAINS)
    short = optimise(
        _evening(
            60,
            initial_temperature=mean,
            top_excess=HOT - mean,
            **_layers(cold_liters=80.0),
        )
    )
    assert short.slots[0].useful_liters == pytest.approx(25, abs=1)
    assert short.rescue_kwh > 0.5


def test_a_hot_layer_nobody_measured_counts_as_for_the_sensor() -> None:
    """Without a fresh measurement a tepid top gives a share: k_use now."""
    assumed = _layers(usable_factor_now=0.557, hot_measured_hours=0.0)
    model = _Model(_evening(60, **assumed))
    energy = 100 * C * (MEAN - MAINS)
    # 0.425 + (0.85 - 0.425) * 3.1 / 10 of the curve, times 99 L.
    assert model.useful_liters(energy, 0) == pytest.approx(0.557 * 99.4, abs=1.5)
    # Inside the appointment under way too: 55 L do not cover 60 L.
    assert optimise(_evening(60, **assumed)).rescue_kwh > 0
    # The measurement lapses along the horizon as well.
    fresh = _Model(_evening(60, **_layers(hot_measured_hours=0.5)))
    assert fresh.useful_liters(energy, 1) > 80
    assert fresh.useful_liters(energy, 3) < 65


def test_draws_take_the_hot_layer_and_heating_warms_the_cold_one() -> None:
    model = _Model(_evening(60, **_layers()))
    energy = 100 * C * (MEAN - MAINS)
    liter = C * (HOT - MAINS)
    # 20 L of the hot layer gone: 48 L of it left.
    assert model.useful_liters(energy - 20 * liter, 0) == pytest.approx(
        0.85 * 48 * (HOT - MAINS) / 24, abs=0.5
    )
    # All of it gone: nothing, though the state still holds a mean.
    assert model.useful_liters(energy - 68 * liter, 0) == pytest.approx(0, abs=0.1)
    assert model.e_floor == 0
    # Heating warms the cold layer: of no use until it passes the threshold.
    warm = energy + 32 * C * 20  # the cold layer at 36 °C
    assert model.useful_liters(warm, 0) == pytest.approx(84.5, abs=0.5)
    useful = energy + 32 * C * 30  # ... at 46 °C
    assert model.useful_liters(useful, 0) > 115
    # One layer again, and on to a full tank: every litre of it.
    full = 100 * C * (FULL - MAINS)
    assert model.useful_liters(full, 0) == pytest.approx(
        0.85 * 100 * (FULL - MAINS) / 24, abs=0.5
    )
    liters = [model.useful_liters(index * 0.05, 0) for index in range(105)]
    assert liters == sorted(liters)


def test_the_hot_layer_cools_and_mixes_along_the_horizon() -> None:
    model = _Model(_evening(0, blocks=[], **_layers()))
    rest = [100 * C * (mean - MAINS) for mean in model.rest_mean]
    assert model.rest_mean[0] == MEAN and model.rest_mean[-1] < MEAN - 1
    now = model.useful_liters(rest[0], 0)
    later = model.useful_liters(rest[24], 24)  # six hours on
    assert later < now
    # The excess over the mean fades with the mixing: 11.2 °C, 4.1 °C at 6 h.
    assert model.top_excess[24] == pytest.approx(11.2 / 2.718, abs=0.2)


def test_a_full_tank_gives_an_appointment_what_the_sensor_says() -> None:
    """Tomorrow's appointment from a full tank: 159 L, not 127 L."""
    block = Block("m", "Morning", first=38, last=42, minimum_kwh=_kwh(55), demand_kwh=0)
    layered = optimise(_evening(0, blocks=[block], **_layers()))
    linear = optimise(_evening(0, blocks=[block]))
    assert layered.blocks[0].full_liters == pytest.approx(
        0.85 * 100 * (FULL - MAINS) / 24, abs=0.5
    )
    assert linear.blocks[0].full_liters == pytest.approx(
        0.85 * 100 * (FULL - 25.0) / 24, abs=0.5
    )
    # Both heat at night for it and arrive with the water.
    for plan in (layered, linear):
        assert not plan.at_risk
        assert plan.blocks[0].predicted_liters >= 55
        assert _grid_until(plan, 38) > 0
        assert plan.rescue_kwh == 0


def test_without_layers_the_plan_is_the_one_of_before() -> None:
    """Probe at the top or no meter: nothing changes."""
    base = _evening(60)
    same = replace(
        base,
        usable_factor_now=0.5,
        usable_curve_measured=MEASURED,
        hot_measured_hours=3.0,
    )
    first, second = optimise(base), optimise(same)
    assert [slot.grid_kwh for slot in first.slots] == [
        slot.grid_kwh for slot in second.slots
    ]
    assert [slot.useful_liters for slot in first.slots] == [
        slot.useful_liters for slot in second.slots
    ]
    mixed = optimise(replace(base, stratified=False, cold_liters=32.0))
    assert mixed.slots[0].useful_liters == pytest.approx(
        0.85 * 100 * (MEAN - MAINS) / 24, abs=0.5
    )


def _grid_until(plan, slot: int) -> float:
    return sum(item.grid_kwh for item in plan.slots[:slot])
