"""Layered profile of a stratified tank: useful litres above comfort (0.16.4)."""

from __future__ import annotations

import pytest
from tankwise_model.profile import (
    TOP_MIXING_TAU,
    relaxed_top,
    uniform_mean_for,
    useful_liters,
)

V, MAINS, COMFORT, SHOWER = 100.0, 12.9, 38.0, 40.0
SPAN = SHOWER - MAINS


def _useful(mean: float, top: float) -> float:
    return useful_liters(V, mean, top, MAINS, COMFORT, SHOWER)


@pytest.mark.parametrize(("mean", "top"), [(60.0, 60.0), (62.0, 64.0), (47.5, 54.5)])
def test_a_tank_above_comfort_counts_all_its_energy(mean: float, top: float) -> None:
    """Every layer above 38 °C: the litres of the energy above the mains water."""
    assert _useful(mean, top) == pytest.approx(V * (mean - MAINS) / SPAN)


def test_a_uniform_tank_below_comfort_holds_nothing() -> None:
    assert _useful(37.9, 37.9) == 0.0
    assert _useful(32.6, 32.6) == 0.0


def test_a_tepid_stratified_tank_holds_only_its_top() -> None:
    """2/12 04:00: mean 32.6 °C. The old count was 72.7 L (k_use = 1)."""
    old = V * (32.6 - MAINS) / SPAN
    assert old == pytest.approx(72.7, abs=0.1)
    # With the hot layer the model kept (42.9 °C) and once mixed (39 °C).
    assert _useful(32.6, 42.9) == pytest.approx(24.2, abs=0.2)
    assert _useful(32.6, 39.0) == pytest.approx(7.4, abs=0.2)
    assert _useful(32.6, 38.0) == 0.0


def test_a_small_hot_layer_over_cold_water() -> None:
    """Mean 23.3 °C, top 60 °C: only the top part of the thermocline counts."""
    liters = _useful(23.3, 60.0)
    assert 0 < liters < V * (23.3 - MAINS) / SPAN
    # Thermocline over 2 * 10.4 / 47.1 = 44 % of the volume, from 60 °C down
    # to the mains water; 20.6 of those 44 L are above 38 °C, at 49 °C on
    # average: 27.5 litres at the shower temperature.
    assert liters == pytest.approx(27.5, abs=0.1)


def test_more_energy_or_a_hotter_top_never_gives_less() -> None:
    previous = 0.0
    for tenth in range(130, 650):
        value = _useful(tenth / 10, max(tenth / 10, 45.0))
        assert value >= previous - 1e-9
        previous = value
    assert _useful(33.0, 41.0) > _useful(33.0, 39.0)


def test_the_hot_layer_mixes_at_rest() -> None:
    tau = TOP_MIXING_TAU.total_seconds() / 3600
    assert relaxed_top(34.0, 49.8, 0) == 49.8
    assert relaxed_top(34.0, 49.8, tau) == pytest.approx(
        34.0 + 15.8 / 2.71828, abs=0.01
    )
    # 1/12 22:00 to 2/12 04:00: about 40 °C, close to the 38-39 °C measured at
    # 05:17 (after 4 L had been drawn).
    assert relaxed_top(34.0, 49.8, 6.1) == pytest.approx(39.7, abs=0.2)
    assert relaxed_top(40.0, 35.0, 3) == 40.0  # never below the mean


def test_uniform_mean_for_some_litres() -> None:
    """What a heating must reach: the comfort temperature at least."""
    assert uniform_mean_for(
        50,
        volume_l=V,
        mains=MAINS,
        threshold=COMFORT,
        shower=SHOWER,
        usable_factor=0.85,
    ) == pytest.approx(COMFORT + 0.1)
    hot = uniform_mean_for(
        140,
        volume_l=V,
        mains=MAINS,
        threshold=COMFORT,
        shower=SHOWER,
        usable_factor=0.85,
    )
    assert hot == pytest.approx(MAINS + 140 * SPAN / (V * 0.85))
    assert 0.85 * _useful(hot, hot) == pytest.approx(140)
