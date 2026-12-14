"""The temperature profile in layers published for the card (0.21)."""

from __future__ import annotations

import pytest
from tankwise_model.profile import layer_count, tank_profile, useful_liters
from tankwise_model.tank import (
    WATER_HEAT_CAPACITY_KWH_PER_L_K,
    TankModel,
    TankParams,
)

MAINS, COMFORT, SHOWER = 12.1, 38.0, 40.0
C = WATER_HEAT_CAPACITY_KWH_PER_L_K


def _stored(volume: float, mean: float) -> float:
    return volume * C * (mean - MAINS)


def test_the_layers_follow_the_volume() -> None:
    """One layer per 10 L: nothing assumes a 100 L tank."""
    assert [layer_count(volume) for volume in (50, 80, 100, 150, 300)] == [
        5,
        8,
        10,
        15,
        30,
    ]
    assert layer_count(15) == 4 and layer_count(500) == 30
    for volume in (50.0, 100.0, 150.0):
        profile = tank_profile(volume, 31.0, 46.0, MAINS, COMFORT)
        assert len(profile.layers) == round(volume / 10)
        assert sum(layer.volume_l for layer in profile.layers) == pytest.approx(volume)
        assert profile.volume_l == volume


def test_hot_uniform_tank() -> None:
    """Mean 60.4 °C, mixed: every layer at the mean, all of it above comfort."""
    profile = tank_profile(100.0, 60.4, None, MAINS, COMFORT)
    assert profile.uniform
    assert [layer.temperature for layer in profile.layers] == [60.4] * 10
    assert profile.liters_above_comfort == 100.0
    assert profile.comfort_boundary_height == 0.0
    assert profile.energy_kwh(MAINS, C) == pytest.approx(_stored(100.0, 60.4))


def test_a_uniform_tank_below_comfort_has_nothing_above_it() -> None:
    profile = tank_profile(100.0, 31.0, None, MAINS, COMFORT)
    assert profile.uniform
    assert profile.liters_above_comfort == 0.0
    assert profile.comfort_boundary_height == 1.0


def test_tepid_stratified_tank() -> None:
    """At dawn: mean about 31 °C under a 46 °C top, from 16 °C at the bottom."""
    profile = tank_profile(100.0, 31.0, 46.0, MAINS, COMFORT)
    assert not profile.uniform
    temperatures = [layer.temperature for layer in profile.layers]
    assert temperatures == sorted(temperatures)  # bottom to top
    assert temperatures[0] == pytest.approx(17.5)
    assert temperatures[-1] == pytest.approx(44.5)
    # The 38 °C boundary: 8/30 of the height from the top.
    assert profile.liters_above_comfort == pytest.approx(26.7, abs=0.1)
    assert profile.comfort_boundary_height == pytest.approx(0.733, abs=0.001)
    assert profile.energy_kwh(MAINS, C) == pytest.approx(_stored(100.0, 31.0))


def test_a_hot_layer_over_mains_water() -> None:
    """Little energy under a hot top: mains water below the thermocline."""
    profile = tank_profile(100.0, 23.3, 60.0, MAINS, COMFORT)
    temperatures = [layer.temperature for layer in profile.layers]
    assert temperatures[:5] == pytest.approx([MAINS] * 5)
    assert temperatures[-1] > 50
    assert 0 < profile.comfort_boundary_height < 1
    assert profile.energy_kwh(MAINS, C) == pytest.approx(_stored(100.0, 23.3))


@pytest.mark.parametrize("volume", [50.0, 100.0, 150.0])
@pytest.mark.parametrize(
    ("mean", "top"),
    [(60.4, 62.2), (31.0, 46.0), (23.3, 60.0), (47.5, 54.5), (40.0, 40.0)],
)
def test_the_energy_of_the_layers_is_the_energy_of_the_tank(
    volume: float, mean: float, top: float
) -> None:
    profile = tank_profile(volume, mean, top, MAINS, COMFORT)
    assert profile.energy_kwh(MAINS, C) == pytest.approx(
        _stored(volume, mean), rel=1e-9
    )


def test_it_is_the_profile_the_useful_litres_are_counted_on() -> None:
    """With the threshold at the comfort temperature both agree on the share."""
    for mean, top in ((31.0, 46.0), (23.3, 60.0), (35.0, 41.0)):
        profile = tank_profile(100.0, mean, top, MAINS, COMFORT)
        liters = useful_liters(100.0, mean, top, MAINS, COMFORT, SHOWER)
        # Useful litres are zero exactly when nothing is above the threshold.
        assert (liters > 0) == (profile.liters_above_comfort > 0)


def _model(mean: float, *, stratified: bool, offset: float = 0.0) -> TankModel:
    model = TankModel()
    model._equivalent = mean
    if stratified:
        model._stratification = [(66.0, 0.5)] * 15
        model._stratification_offset = offset
    return model


@pytest.mark.parametrize("volume", [50.0, 100.0, 150.0])
def test_the_model_publishes_its_own_profile(volume: float) -> None:
    params = TankParams(volume_l=volume, mains_temperature=MAINS)
    # Mixed (nothing learned): uniform at the mean.
    mixed = _model(60.4, stratified=False).profile(params)
    assert mixed is not None and mixed.uniform
    assert mixed.energy_kwh(MAINS, C) == pytest.approx(params.heat_capacity * 48.3)
    # Stratified: the top the model knows, and the same energy.
    model = _model(31.0, stratified=True, offset=15.0)
    assert model.is_stratified(params)
    layered = model.profile(params)
    assert layered is not None and not layered.uniform
    assert len(layered.layers) == round(volume / 10)
    assert layered.layers[-1].temperature > 31.0 > layered.layers[0].temperature
    assert layered.energy_kwh(MAINS, C) == pytest.approx(
        params.heat_capacity * (31.0 - MAINS)
    )


def test_no_mean_no_profile() -> None:
    """Probe missing since the start: there is no mean to draw."""
    assert TankModel().profile(TankParams()) is None
