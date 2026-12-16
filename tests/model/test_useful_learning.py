"""k_use from shortages and clean draws, and the margin after shortages (0.16.4).

Each draw measured at the outlet compares the shower litres it served above
the comfort temperature with the useful litres the model held when it
started (k_use = 1): a shortage gives the exact value, a draw that did not
run out a lower bound. Draws of 1-2 litres (the pipe's water) and draws while
heating teach nothing.
"""

from __future__ import annotations

from datetime import timedelta
import math

import pytest
from tankwise_model.tank import (
    CLEAN_USES_TO_LOWER,
    DEFAULT_USABLE_FACTOR,
    MAX_SHORTAGE_MARGIN_LEVEL,
    MAX_USABLE_FACTOR,
    MIN_USABLE_FACTOR,
    MIXING_TAU_RANGE,
    OUTLET_USABLE_BASIS,
    SHORTAGE_MARGIN_STEP_C,
    SHORTAGE_MARGIN_STEP_L,
    WATER_HEAT_CAPACITY_KWH_PER_L_K,
    ConsumptionEvent,
    TankModel,
)

from .test_tank_swap_outlet import MAINS, PARAMS, _Feed

SPAN = PARAMS.shower_temperature - MAINS


def _constant(value: float):
    """The pipe's water for 15 s, then the tank at ``value``."""

    def outlet(seconds: float) -> float:
        return 25.0 if seconds < 15 else value

    return outlet


def _draw(feed: _Feed, liters: int, outlet, per_minute: int = 6) -> None:
    while liters > 0:
        feed.minute(min(per_minute, liters), outlet)
        liters -= per_minute
    feed.rest(10)


def _later(feed: _Feed, hours: float) -> None:
    """Hours later (the samples resume a few minutes before the next draw)."""
    feed.time += timedelta(hours=hours)
    feed.rest(5)


def _predicted(probe: float) -> float:
    """Useful litres of a mixed tank at ``probe`` with k_use = 1."""
    return PARAMS.volume_l * (probe - PARAMS.comfort_min_temperature) / SPAN


def test_a_tank_that_never_reaches_comfort_is_an_exact_sample() -> None:
    """2/12-like: the model held 26 L, the outlet never passed 35 °C."""
    feed = _Feed(probe=45.0)
    _draw(feed, 12, _constant(35.0))
    [draw] = feed.model.consumptions
    assert draw.shortage
    # Nothing served above comfort: k_use 0, clamped to its minimum.
    assert feed.model.outlet_usable_samples == [MIN_USABLE_FACTOR]
    assert feed.model.usable_bounds == []


def test_a_draw_that_did_not_run_out_is_a_lower_bound() -> None:
    feed = _Feed(probe=50.0)
    _draw(feed, 24, _constant(50.0))
    [draw] = feed.model.consumptions
    assert not draw.shortage
    assert feed.model.outlet_usable_samples == []
    # 24 L at 50 °C (the first litre at the first settled reading: the
    # pipe's water is not read) of the 45 L it held.
    served = 24 * (50.0 - MAINS) / SPAN
    assert feed.model.usable_bounds == [pytest.approx(served / _predicted(50.0))]


def test_lower_bounds_alone_do_not_raise_k_use() -> None:
    """0.23: without exact samples the bounds leave the default alone.

    Nothing learned says the tank gives more than its profile holds: the
    bounds are capped (16/12: 1.005 and 1.216 made a full tank hold 212 L).
    """
    feed = _Feed(probe=45.0)
    _draw(feed, 24, _constant(45.0))
    assert len(feed.model.usable_bounds) == 1
    assert feed.state.usable_factor == DEFAULT_USABLE_FACTOR
    feed.model._equivalent = 45.0
    _draw(feed, 24, _constant(45.0))
    bounds = feed.model.usable_bounds
    assert len(bounds) == 2
    assert max(bounds) <= MAX_USABLE_FACTOR
    assert feed.state.usable_factor == DEFAULT_USABLE_FACTOR


def test_lower_bounds_raise_a_learned_k_use() -> None:
    """Over exact samples the second highest bound raises it, up to the cap."""
    feed = _Feed(probe=45.0)
    feed.model._outlet_usable_samples = [0.6, 0.6, 0.6]
    assert feed.model.usable_factor_for(PARAMS) == pytest.approx(0.6)
    feed.model._usable_bounds = [0.8]
    assert feed.model.usable_factor_for(PARAMS) == pytest.approx(0.6)
    feed.model._usable_bounds = [0.8, 0.7, 1.4]
    assert feed.model.usable_factor_for(PARAMS) == pytest.approx(0.8)
    feed.model._usable_bounds = [1.2, 1.4]
    assert feed.model.usable_factor_for(PARAMS) == MAX_USABLE_FACTOR


def test_draws_of_one_or_two_litres_teach_nothing() -> None:
    """2/12 05:37: 2 L from 42.6 to 35.5 °C; mostly the pipe's water."""
    feed = _Feed(probe=45.0)
    _draw(feed, 2, _constant(35.0))
    assert feed.model.outlet_usable_samples == []
    assert feed.model.usable_bounds == []
    assert feed.model.margin_liters == 0.0


def test_draws_while_heating_teach_nothing() -> None:
    """2/12 06:56: 25 L while heating, minimum 29 °C."""
    feed = _Feed(probe=45.0)
    feed.power = 1500.0
    _draw(feed, 24, _constant(35.0))
    [draw] = feed.model.consumptions
    assert draw.while_heating
    assert draw.shortage
    assert feed.model.outlet_usable_samples == []
    assert feed.model.usable_bounds == []


def test_a_rising_pipe_is_not_a_fall() -> None:
    """A cold pipe warming up below comfort before the hot water arrives."""

    def outlet(seconds: float) -> float:
        return min(50.0, 20.0 + seconds / 2)  # 50 °C after a minute

    feed = _Feed(probe=50.0)
    _draw(feed, 24, outlet)
    [draw] = feed.model.consumptions
    assert not draw.shortage
    assert feed.model.outlet_usable_samples == []
    assert len(feed.model.usable_bounds) == 1


def test_shortages_raise_the_margin_once_per_session() -> None:
    feed = _Feed(probe=45.0)
    _draw(feed, 6, _constant(35.0))
    assert feed.model.margin_liters == SHORTAGE_MARGIN_STEP_L
    assert feed.state.margin_liters == SHORTAGE_MARGIN_STEP_L
    assert feed.state.margin_temperature == SHORTAGE_MARGIN_STEP_C
    # Another shortage of the same morning: the same session.
    feed.model._equivalent = 45.0
    _draw(feed, 6, _constant(35.0))
    assert feed.model.margin_liters == SHORTAGE_MARGIN_STEP_L
    # The next day: a second step.
    _later(feed, 20)
    feed.model._equivalent = 45.0
    _draw(feed, 6, _constant(35.0))
    assert feed.model.margin_liters == 2 * SHORTAGE_MARGIN_STEP_L


def test_the_margin_has_a_maximum() -> None:
    feed = _Feed(probe=45.0)
    for _ in range(MAX_SHORTAGE_MARGIN_LEVEL + 2):
        feed.model._equivalent = 45.0
        _draw(feed, 6, _constant(35.0))
        _later(feed, 20)
    assert (
        feed.model.margin_liters == MAX_SHORTAGE_MARGIN_LEVEL * SHORTAGE_MARGIN_STEP_L
    )


def test_clean_draws_in_a_row_lower_the_margin() -> None:
    feed = _Feed(probe=45.0)
    _draw(feed, 6, _constant(35.0))
    assert feed.model.margin_liters == SHORTAGE_MARGIN_STEP_L
    for index in range(CLEAN_USES_TO_LOWER):
        _later(feed, 8)
        feed.probe = 60.0
        feed.model._equivalent = 60.0
        feed.model._hot = 60.0
        _draw(feed, 18, _constant(60.0))
        expected = 0.0 if index == CLEAN_USES_TO_LOWER - 1 else SHORTAGE_MARGIN_STEP_L
        assert feed.model.margin_liters == expected
    assert not any(draw.shortage for draw in feed.model.consumptions[1:])


def test_samples_bounds_and_margin_are_saved() -> None:
    feed = _Feed(probe=45.0)
    _draw(feed, 12, _constant(35.0))
    feed.model._equivalent = 50.0
    _later(feed, 8)
    _draw(feed, 24, _constant(50.0))
    data = feed.model.as_dict()
    assert data["outlet_usable_basis"] == OUTLET_USABLE_BASIS
    restored = TankModel.from_dict(data)
    assert restored.outlet_usable_samples == feed.model.outlet_usable_samples
    assert restored.usable_bounds == feed.model.usable_bounds
    assert restored.margin_state == feed.model.margin_state
    assert restored.margin_liters == SHORTAGE_MARGIN_STEP_L


def test_outlet_samples_of_the_former_basis_are_forgotten() -> None:
    """Until the shower temperature over the energy above the mains water."""
    model = TankModel()
    data = model.as_dict() | {"outlet_usable_samples": [0.5, 0.6, 0.7]}
    del data["outlet_usable_basis"]
    restored = TankModel.from_dict(data)
    assert restored.outlet_usable_samples == []
    assert restored.discarded_outlet_usable == 3
    data["outlet_usable_basis"] = OUTLET_USABLE_BASIS
    assert TankModel.from_dict(data).outlet_usable_samples == [0.5, 0.6, 0.7]


def test_an_import_keeps_the_larger_margin() -> None:
    running = _Feed(probe=45.0)
    imported = _Feed(probe=45.0)
    for _ in range(2):
        imported.model._equivalent = 45.0
        _draw(imported, 6, _constant(35.0))
        _later(imported, 20)
    running.model.merge_learning(imported.model)
    assert running.model.margin_liters == 2 * SHORTAGE_MARGIN_STEP_L


# ---------------------------------------------------------------------------
# Mixing of the hot layer at rest, learned
# ---------------------------------------------------------------------------


def _after_quiet(feed: _Feed, minutes: int, outlet: float) -> None:
    """Rest for ``minutes``, then a 12 L draw at ``outlet``."""
    feed.rest(minutes)
    _draw(feed, 12, _constant(outlet))


def test_a_quiet_stretch_teaches_the_mixing_time_constant() -> None:
    feed = _Feed(probe=40.0)
    _draw(feed, 12, _constant(60.0))  # the top is now at 60 °C
    when, top, mean = feed.model._mixing_anchor
    assert top == 60.0
    feed.rest(240)
    start_mean = feed.model._equivalent
    start = feed.time
    _draw(feed, 12, _constant(50.0))
    hours = (start - when).total_seconds() / 3600
    expected = hours / math.log((60.0 - mean) / (50.0 - start_mean))
    assert feed.model.mixing_samples == [pytest.approx(expected, abs=0.05)]
    assert feed.state.mixing_tau_hours == pytest.approx(expected, abs=0.05)
    assert feed.state.mixing_samples == 1


def test_heating_or_a_short_rest_teaches_nothing() -> None:
    feed = _Feed(probe=40.0)
    _draw(feed, 12, _constant(60.0))
    _after_quiet(feed, 120, 50.0)  # two hours: too short
    assert feed.model.mixing_samples == []
    feed.rest(60)
    feed.power = 1500.0
    feed.rest(10)
    feed.power = 0.0
    _after_quiet(feed, 240, 50.0)  # heated in between
    assert feed.model.mixing_samples == []
    assert feed.state.mixing_tau_hours == pytest.approx(6.0)


def test_the_time_constant_is_bounded() -> None:
    feed = _Feed(probe=40.0)
    _draw(feed, 12, _constant(60.0))
    # Almost no decay over four hours: far beyond 24 h, clamped.
    feed.rest(240)
    mean = feed.model._equivalent
    _draw(feed, 12, _constant(59.9 + (mean - feed.model._equivalent)))
    assert feed.model.mixing_samples == [MIXING_TAU_RANGE[1]]


def test_an_outlier_is_dropped_once_there_are_three() -> None:
    model = TankModel()
    model._mixing_samples = [6.0, 6.5, 5.5]
    draw = _fake_draw(model, hours=4, before=10.0, after=9.6)  # ~98 h
    model._learn_mixing(draw)
    assert model.mixing_samples == [6.0, 6.5, 5.5]
    assert model.last_mixing_rejection["reason"] == "outlier"
    model._learn_mixing(_fake_draw(model, hours=4, before=10.0, after=5.0))
    assert len(model.mixing_samples) == 4
    assert model.mixing_tau_hours == pytest.approx((18.0 + 4 / math.log(2)) / 4)


def test_the_mixing_samples_are_saved() -> None:
    model = TankModel()
    model._mixing_samples = [5.0, 7.0]
    restored = TankModel.from_dict(model.as_dict())
    assert restored.mixing_samples == [5.0, 7.0]
    assert restored.mixing_tau_hours == 6.0
    # Stored before 0.16.4: the initial value.
    data = model.as_dict()
    del data["mixing"]
    assert TankModel.from_dict(data).mixing_tau_hours == 6.0


def _fake_draw(model: TankModel, *, hours: float, before: float, after: float):
    from datetime import UTC, datetime

    from tankwise_model.tank import _MeterDraw

    start = datetime(2026, 12, 2, 5, 0, tzinfo=UTC)
    draw = _MeterDraw(start=start, last_flow=start, outlet=40.0)
    draw.liters = 10.0
    draw.start_equivalent = 30.0
    draw.outlet_peak = 30.0 + after
    draw.mixing_anchor = (start - timedelta(hours=hours), 30.0 + before, 30.0)
    return draw


def test_a_shortage_records_the_litres_and_energy_missing() -> None:
    """12 L at 35 °C: litres below comfort and what they lacked to 40 °C."""
    feed = _Feed(probe=45.0)
    _draw(feed, 12, _constant(35.0))
    [draw] = feed.model.consumptions
    assert draw.shortage
    assert draw.short_liters is not None and 10 <= draw.short_liters <= 12
    lacked = draw.short_liters * WATER_HEAT_CAPACITY_KWH_PER_L_K * (
        PARAMS.shower_temperature - 35.0
    )
    assert draw.missing_kwh == pytest.approx(lacked)
    # The demand the household had: what it drew plus what was missing.
    assert draw.demand_kwh == pytest.approx(draw.energy_kwh + lacked)
    again = ConsumptionEvent.from_dict(draw.as_dict())
    assert again.short_liters == pytest.approx(draw.short_liters, abs=0.05)
    assert again.missing_kwh == pytest.approx(draw.missing_kwh, abs=1e-4)


def test_a_draw_without_shortage_records_nothing_missing() -> None:
    feed = _Feed(probe=50.0)
    _draw(feed, 24, _constant(50.0))
    [draw] = feed.model.consumptions
    assert not draw.shortage
    assert draw.short_liters is None and draw.missing_kwh == 0.0
    assert draw.demand_kwh == draw.energy_kwh
