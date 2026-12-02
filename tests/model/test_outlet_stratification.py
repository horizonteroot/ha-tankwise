"""Stratification decided at the outlet (and the sheath probe as a hint).

The case of 30-11-2026: a vertical tank with the probe in the thermostat's
sheath, low by the cold water inlet, and an outlet probe. The probe fell 1.5
times what a mixed tank's would (the cold water piles up at the bottom), so
the criterion of a probe at the top (ratio up to 0.8) took it as mixed.
"""

from __future__ import annotations

from datetime import timedelta

import pytest
from tankwise_model.tank import (
    MIN_OUTLET_STRATIFICATION_SAMPLES,
    OUTLET_STRATIFIED_MARGIN,
    STRATIFICATION_BASIS_OUTLET,
    STRATIFICATION_BASIS_PROBE,
    STRATIFICATION_BASIS_SHEATH,
    TankModel,
)

from .test_tank_swap_outlet import PARAMS, SHEATH, START, _Feed, _pipe_then

HINT = [(60.0, 1.5)] * 3  # sheath probe falling 1.5 times a mixed tank's


def _hot_outlet(feed: _Feed, *, draws: int = 3, liters: int = 12) -> None:
    """Draws where the outlet stays at 60 °C; the sheath probe goes cold."""
    for _ in range(draws):
        feed.probe = 30.0
        for _ in range(liters // 6):
            feed.minute(6, _pipe_then(60.0))
        feed.rest(5)


def _mixed_outlet(feed: _Feed, *, draws: int = 3) -> None:
    """Draws where the outlet delivers the mean, a little less after the pipe."""

    def outlet(seconds: float) -> float:
        assert feed.model._equivalent is not None
        return 25.0 if seconds < 15 else feed.model._equivalent - 3.0

    for _ in range(draws):
        for _ in range(2):
            feed.minute(6, outlet)
        feed.rest(5)


def test_a_stratified_tank_is_measured_at_the_outlet() -> None:
    feed = _Feed(probe=60.0, params=SHEATH)
    _hot_outlet(feed, draws=MIN_OUTLET_STRATIFICATION_SAMPLES - 1)
    assert not feed.state.stratified  # two samples: not decided yet
    assert feed.state.stratification_basis is None
    assert feed.state.outlet_stratification_samples == 2

    _hot_outlet(feed, draws=1)
    state = feed.state
    assert state.outlet_stratification_samples == 3
    assert state.outlet_stratification_margin is not None
    assert state.outlet_stratification_margin >= OUTLET_STRATIFIED_MARGIN
    assert state.stratified
    assert state.stratification_basis == STRATIFICATION_BASIS_OUTLET
    # Its layers above the shower temperature plus its margin are useful.
    assert state.useful_floor_temperature == pytest.approx(SHEATH.useful_threshold)
    assert state.top_temperature is not None
    assert state.top_temperature > state.equivalent_temperature


def test_a_mixed_tank_is_measured_at_the_outlet() -> None:
    """The outlet follows the mean: mixed, even with the sheath hint."""
    feed = _Feed(probe=60.0, params=SHEATH)
    feed.model._stratification = list(HINT)
    feed.rest(1)
    assert feed.state.stratified  # the hint, before the outlet decides

    _mixed_outlet(feed)
    state = feed.state
    assert state.outlet_stratification_samples == 3
    assert state.outlet_stratification_margin is not None
    assert state.outlet_stratification_margin < OUTLET_STRATIFIED_MARGIN
    assert not state.stratified
    assert state.stratification_basis == STRATIFICATION_BASIS_OUTLET
    assert state.useful_floor_temperature == PARAMS.comfort_min_temperature


def test_small_draws_do_not_count() -> None:
    """Under 10 % of the volume the mean barely moves."""
    feed = _Feed(probe=60.0, params=SHEATH)
    _hot_outlet(feed, draws=4, liters=6)
    assert len(feed.model.consumptions) == 4
    assert feed.state.outlet_stratification_samples == 0


def test_draws_while_heating_do_not_count() -> None:
    feed = _Feed(probe=60.0, params=SHEATH)
    feed.minute(6, _pipe_then(60.0))
    assert feed.model._meter_draw is not None
    feed.model._meter_draw.heating = True
    feed.minute(6, _pipe_then(60.0))
    feed.rest(5)
    assert feed.state.outlet_stratification_samples == 0


@pytest.mark.parametrize(
    ("params", "outlet", "ratios", "stratified", "basis"),
    [
        # Outlet probe, sheath probe: the inverted ratio as a hint.
        (SHEATH, True, HINT, True, STRATIFICATION_BASIS_SHEATH),
        (SHEATH, True, [(60.0, 1.0)] * 3, False, STRATIFICATION_BASIS_SHEATH),
        (SHEATH, True, HINT[:2], False, None),
        # Outlet probe at the top: as before until the outlet decides.
        (PARAMS, True, HINT, False, STRATIFICATION_BASIS_PROBE),
        (PARAMS, True, [(60.0, 0.5)] * 3, True, STRATIFICATION_BASIS_PROBE),
        # Without an outlet probe: as before, wherever the probe is.
        (SHEATH, False, HINT, False, STRATIFICATION_BASIS_PROBE),
        (SHEATH, False, [(60.0, 0.5)] * 3, True, STRATIFICATION_BASIS_PROBE),
        (PARAMS, False, [(60.0, 0.5)] * 3, True, STRATIFICATION_BASIS_PROBE),
    ],
)
def test_before_the_outlet_decides(
    params, outlet: bool, ratios, stratified: bool, basis: str | None
) -> None:
    feed = _Feed(probe=60.0, params=params, outlet_configured=outlet)
    feed.model._stratification = list(ratios)
    feed.rest(1)
    assert feed.state.stratified is stratified
    assert feed.state.stratification_basis == basis


def test_outlet_samples_are_saved_merged_and_forgotten() -> None:
    feed = _Feed(probe=60.0, params=SHEATH)
    _hot_outlet(feed)
    model = feed.model
    margins = model.outlet_stratification_samples
    assert len(margins) == 3

    copy = TankModel.from_dict(model.as_dict())
    assert copy.outlet_stratification_samples == margins
    assert (
        copy.as_dict()["outlet_stratification_times"]
        == (model.as_dict()["outlet_stratification_times"])
    )

    # An import with fewer samples keeps the running ones.
    imported = TankModel()
    imported._outlet_margins = [0.5]
    imported.merge_learning(model)
    assert imported.outlet_stratification_samples == margins

    # A non valid meter takes back the samples learned in it.
    removed = copy.invalidate_meter(START, START + timedelta(days=1))
    assert removed["outlet_stratification"] == 3
    assert copy.outlet_stratification_samples == []

    model.reset_tank(START + timedelta(days=1))
    assert model.outlet_stratification_samples == []
