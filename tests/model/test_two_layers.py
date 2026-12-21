"""0.25: the tank in two layers with a probe in the sheath and a meter.

A real evening (17/12): a 100 L tank, a slow probe in the thermostat's sheath
some 30 L from the bottom, an immersion probe at the outlet and a hot water
meter. A 32 L shower left 68 L of water at 51 °C above 32 L of cold water,
and the model published 25 L of hot water available.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import pytest
from tankwise_model.outlet_calibration import CalibrationSample
from tankwise_model.profile import (
    cold_layer,
    layered_profile,
    layered_useful_liters,
)
from tankwise_model.tank import (
    ACCURACY_BASIS,
    HOT_ANCHOR_FRESH,
    SOURCE_NONE,
    SOURCE_OUTLET,
    SOURCE_SHEATH,
    TankModel,
    TankParams,
)

from .test_immersion_draw import _Immersion, _warming
from .test_tank_swap_outlet import START

MAINS = 16.0
SHEATH = TankParams(
    volume_l=100.0,
    mains_temperature=MAINS,
    cutoff_temperature=65.6,
    probe_at_top=False,
    probe_volume_below=0.3,
    capacity_factor=1.0,  # as learned there
)
OFFSET = 4.8  # °C the probe in the sheath reads above the water


def _house(*, probe: float, mean: float) -> _Immersion:
    """The installation, stratified by its outlet, with the model at ``mean``."""
    feed = _Immersion(probe=probe, params=SHEATH)
    model = feed.model
    model._cutoff_samples = [65.4, 65.6, 65.8]
    model.outlet_calibration.samples = [
        CalibrationSample(START, 59.75, 59.75 + OFFSET, 20.8, 0.8902)
    ]
    model._outlet_margins = [11.0, 11.2, 11.4]
    model._equivalent = mean
    model._hot = mean
    return feed


def _rest(feed: _Immersion, minutes: int, probe_end: float | None = None) -> None:
    """Minutes at rest; the probe moves evenly to ``probe_end``."""
    start = feed.probe
    for index in range(minutes):
        if probe_end is not None:
            feed.probe = start + (probe_end - start) * (index + 1) / minutes
        feed.minute()


def _shower_of_17_12(feed: _Immersion) -> None:
    """20:40-20:54: 32 L at 51.1 °C; the probe falls from 55 to 30.5 °C."""
    flows = [2, 2, 2, 2, 3, 3, 3, 3, 2, 2, 2, 2, 2, 2]
    assert sum(flows) == 32
    outlet = _warming(27.0, 51.1)
    for minute, flow in enumerate(flows):
        if minute >= 6:  # the cold water reaches the probe at 20:46
            feed.probe = 55.2 - (55.2 - 30.5) * (minute - 5) / 9
        feed.minute(flow, outlet)
    feed.probe = 30.5
    feed.rest(4)  # the draw is closed three minutes after its last litre


def _evening_of_17_12() -> _Immersion:
    """20:30: the model at 60.6 °C, the probe still settling at 55 °C."""
    feed = _house(probe=56.2, mean=60.6)
    _rest(feed, 10, probe_end=55.2)
    _shower_of_17_12(feed)
    return feed


# ---------------------------------------------------------------------------
# The two layers
# ---------------------------------------------------------------------------


def test_cold_layer_from_the_litres_and_the_energy() -> None:
    # 32 L came in under 68 L at 51.1 °C: the energy puts them at the mains.
    liters, cold = cold_layer(100.0, 39.87, 51.1, MAINS, 32.0)
    assert (liters, cold) == (32.0, pytest.approx(16.0, abs=0.1))
    # Heated from below: the same litres, warmer.
    liters, cold = cold_layer(100.0, 45.0, 51.1, MAINS, 32.0)
    assert (liters, cold) == (32.0, pytest.approx(32.0, abs=0.1))
    # Less energy than 32 L of cold water explain: there are more of them.
    liters, cold = cold_layer(100.0, 33.55, 51.1, MAINS, 32.0)
    assert (liters, cold) == (pytest.approx(50.0, abs=0.1), MAINS)
    # None counted: the energy alone gives them.
    assert cold_layer(100.0, 39.87, 51.1, MAINS, 0.0)[0] == pytest.approx(32, abs=0.1)
    # A tank at its mean has no cold layer.
    assert cold_layer(100.0, 51.1, 51.1, MAINS, 32.0) == (0.0, 51.1)


def test_useful_litres_of_two_layers() -> None:
    # 68 L at 51.1 °C give 99 L at 40 °C; the cold layer gives none.
    assert layered_useful_liters(
        100.0, 51.1, 32.0, 16.0, MAINS, 42.0, 40.0
    ) == pytest.approx(68 * (51.1 - 16) / 24)
    # A cold layer warmed above the useful threshold counts too.
    both = layered_useful_liters(100.0, 51.1, 32.0, 45.0, MAINS, 42.0, 40.0)
    assert both == pytest.approx((68 * 35.1 + 32 * 29) / 24)
    # A hot layer below the threshold is of no use.
    assert layered_useful_liters(100.0, 41.0, 32.0, 16.0, MAINS, 42.0, 40.0) == 0


def test_profile_of_two_layers_keeps_the_energy() -> None:
    profile = layered_profile(100.0, 51.1, 32.0, 16.0, 38.0)
    assert len(profile.layers) == 10
    assert [round(layer.temperature, 1) for layer in profile.layers[:4]] == [
        16.0,
        16.0,
        16.0,
        pytest.approx(16.0 * 0.2 + 51.1 * 0.8, abs=0.1),
    ]
    assert profile.layers[-1].temperature == 51.1
    assert profile.liters_above_comfort == 68.0
    assert profile.comfort_boundary_height == pytest.approx(0.32)
    assert not profile.uniform
    mean = sum(layer.temperature for layer in profile.layers) / 10
    assert mean == pytest.approx(0.32 * 16.0 + 0.68 * 51.1)


# ---------------------------------------------------------------------------
# 17/12: the shower of 20:40
# ---------------------------------------------------------------------------


def test_before_the_shower_the_tank_is_one_layer() -> None:
    feed = _house(probe=56.2, mean=60.6)
    _rest(feed, 10, probe_end=55.2)
    state = feed.state
    # The probe is still coming down after the heating: it corrects nothing.
    assert state.equivalent_temperature == pytest.approx(60.6, abs=0.1)
    assert state.thermocline_liters == pytest.approx(0, abs=0.5)
    assert state.reconcile_source == SOURCE_NONE
    assert state.liters_available == pytest.approx(157, abs=3)


def test_the_shower_of_17_12_leaves_the_hot_layer_in_place() -> None:
    feed = _evening_of_17_12()
    model, state = feed.model, feed.state
    event = model.consumptions[-1]
    assert event.liters == 32
    assert event.outlet_stable_temperature == pytest.approx(51.1, abs=0.2)

    # The energy is the outlet's: 68 L at 51 °C over 32 L of cold water.
    # (The model had 60.6 °C before the shower and the water left at 51 °C.)
    assert state.equivalent_temperature == pytest.approx(39.9, abs=0.5)
    reconciliation = model.last_draw_reconciliation
    assert reconciliation["reconcile_source"] == SOURCE_OUTLET
    assert reconciliation["mean_before"] > reconciliation["mean_after"]

    # The layers: the probe at 30.5 °C is in the cold water and says nothing
    # of the 68 L above it, which stay at what the outlet measured.
    assert model.thermocline_above_probe(SHEATH)
    assert state.thermocline_liters == pytest.approx(32, abs=1)
    assert state.hot_layer_temperature == pytest.approx(51.1, abs=0.3)
    assert state.reconcile_source == SOURCE_OUTLET
    assert state.top_temperature == pytest.approx(51.1, abs=0.3)

    # 0.24 published 25 L here. 68 L at 51 °C are 99 L at 40 °C, times k_use.
    assert state.usable_factor_now == pytest.approx(0.85)
    assert state.liters_available == pytest.approx(0.85 * 68 * 35.1 / 24, abs=3)
    assert state.liters_available > 60
    assert state.hot_liters == pytest.approx(0.85 * 68, abs=2)

    # The profile shows the step, with the energy of the model.
    profile = state.profile
    assert profile.layers[0].temperature == pytest.approx(16, abs=1.5)
    assert profile.layers[-1].temperature == pytest.approx(51.1, abs=0.3)
    assert profile.liters_above_comfort == pytest.approx(68, abs=1)


def test_the_cold_probe_never_lowers_the_hot_layer() -> None:
    feed = _evening_of_17_12()
    before = feed.state
    # An hour at rest with the probe at 30.5 °C, steady.
    _rest(feed, 60)
    after = feed.state
    assert after.reconcile_source == SOURCE_OUTLET
    assert after.thermocline_liters >= before.thermocline_liters - 0.1
    # Only the mixing at rest and the losses move the hot layer and the mean.
    assert after.hot_layer_temperature == pytest.approx(
        before.hot_layer_temperature, abs=2.0
    )
    assert after.equivalent_temperature == pytest.approx(
        before.equivalent_temperature, abs=0.3
    )
    assert after.liters_available > 60


def test_a_later_draw_confirms_the_hot_layer_once_the_outlet_is_steady() -> None:
    feed = _evening_of_17_12()
    # One litre is the water standing in the pipe: nothing is learned from it.
    feed.probe = 30.5
    feed.rest(6)
    hot = feed.state.hot_layer_temperature
    feed.minute(1, _warming(27.0, 40.0))
    feed.rest(4)
    assert feed.state.hot_layer_temperature == pytest.approx(hot, abs=0.3)
    # A draw long enough for the outlet to settle sets the hot layer: 53 °C.
    for _ in range(3):
        feed.minute(2, _warming(27.0, 53.0))
    feed.rest(4)
    state = feed.state
    assert state.reconcile_source == SOURCE_OUTLET
    assert state.hot_layer_temperature == pytest.approx(53.0, abs=0.5)
    # A hotter layer with the same energy is a thinner one: the thermocline
    # goes up a little more than the 7 L that came in.
    assert state.thermocline_liters == pytest.approx(41, abs=2.5)
    assert state.liters_available > 60


def test_the_drop_of_a_32_litre_shower_is_what_left_the_tank() -> None:
    """A tank really at 51 °C: 32 L of it are 47 L at the shower temperature."""
    feed = _house(probe=51.1 + OFFSET, mean=51.1)
    _rest(feed, 45)  # the probe is steady and agrees: the top is measured
    before = feed.state
    assert before.reconcile_source == SOURCE_SHEATH
    assert before.liters_theoretical == pytest.approx(100 * 35.1 / 24, abs=1)
    _shower_of_17_12(feed)
    after = feed.state
    drop = before.liters_theoretical - after.liters_theoretical
    assert 45 <= drop <= 60
    assert drop == pytest.approx(32 * 35.1 / 24, abs=2)
    # ... and the litres available fall by the same, times k_use.
    available = before.liters_available - after.liters_available
    assert available == pytest.approx(0.85 * drop, abs=3)


# ---------------------------------------------------------------------------
# The probe inside the hot layer
# ---------------------------------------------------------------------------


def test_a_steady_probe_in_a_uniform_tank_brings_the_hot_layer_down() -> None:
    """A uniform tank, a sip of 2 L, the probe at 50 °C: it is believed."""
    feed = _house(probe=50.0, mean=60.0)
    feed.minute(2, _warming(27.0, 60.0))  # too little to disturb the probe
    feed.rest(4)
    assert not feed.model.thermocline_above_probe(SHEATH)
    start = feed.state
    assert start.hot_layer_temperature == pytest.approx(60.0, abs=0.5)
    _rest(feed, 6 * 60)
    state = feed.state
    water = 50.0 - OFFSET
    assert state.reconcile_source == SOURCE_SHEATH
    assert state.hot_layer_temperature == pytest.approx(water + 1.0, abs=1.0)
    assert state.equivalent_temperature < start.equivalent_temperature - 8
    assert state.thermocline_liters == pytest.approx(2.5, abs=1.5)


def test_after_a_draw_the_probe_no_longer_tells_the_hot_layer() -> None:
    """0.27: 10 L drawn let mains water in next to the probe.

    20/12: 9 L from a uniform tank at 54 °C took the probe from 57.8 to
    49.4 °C; the model followed it down 4 °C in an hour, and the next draw
    came out at 52.6 °C.
    """
    feed = _house(probe=50.0, mean=60.0)
    for _ in range(2):
        feed.minute(5, _warming(27.0, 60.0))
    feed.rest(4)
    assert not feed.model.thermocline_above_probe(SHEATH)
    start = feed.state
    _rest(feed, 6 * 60)
    state = feed.state
    assert state.reconcile_source == SOURCE_OUTLET
    # Six hours of losses and of mixing with the 10 L below: not the 14 °C
    # down to the probe.
    assert state.hot_layer_temperature == pytest.approx(55.5, abs=1.0)
    assert state.equivalent_temperature > start.equivalent_temperature - 2.5
    assert state.thermocline_liters == pytest.approx(10, abs=2)


def test_a_probe_that_is_still_moving_corrects_nothing() -> None:
    feed = _house(probe=58.0, mean=60.0)
    # Falling a degree every ten minutes for two hours: never steady.
    _rest(feed, 120, probe_end=46.0)
    state = feed.state
    assert state.reconcile_source == SOURCE_NONE
    # Only the losses of two hours (UA 1 W/K): not the 14 °C to the probe.
    assert state.equivalent_temperature == pytest.approx(59.3, abs=0.3)


def test_a_probe_above_the_model_does_not_lower_it() -> None:
    feed = _house(probe=60.0 + OFFSET, mean=60.0)
    _rest(feed, 120)
    state = feed.state
    assert state.equivalent_temperature == pytest.approx(59.3, abs=0.3)  # losses
    assert state.reconcile_source == SOURCE_SHEATH  # it agrees: confirmed


def test_heating_merges_the_layers() -> None:
    feed = _evening_of_17_12()
    assert feed.state.thermocline_liters == pytest.approx(32, abs=1)
    # The element heats the cold water below until it reaches the hot one.
    model = feed.model
    model._equivalent = 51.0
    feed.rest(1)
    assert feed.state.thermocline_liters == pytest.approx(0, abs=0.1)
    assert feed.state.reconcile_source == SOURCE_NONE


def test_the_measured_top_goes_stale() -> None:
    feed = _evening_of_17_12()
    assert feed.model._hot_measured()
    feed.model._last_valid_time += HOT_ANCHOR_FRESH + timedelta(minutes=1)
    assert not feed.model._hot_measured()
    # A top the model only assumes is counted as before: tepid, less.
    assert feed.model.usable_factor_now(SHEATH) < 0.85


def test_the_layers_survive_a_restart() -> None:
    feed = _evening_of_17_12()
    restored = TankModel.from_dict(feed.model.as_dict())
    restored._outlet_configured = True  # known again from the first sample
    assert restored.layers(SHEATH) == feed.model.layers(SHEATH)
    assert restored.reconcile_source == SOURCE_OUTLET
    assert restored.liters_now(SHEATH) == pytest.approx(feed.model.liters_now(SHEATH))


def test_no_layers_with_the_probe_at_the_top() -> None:
    feed = _Immersion(probe=60.0)
    feed.draw(18, _warming(30.0, 60.0))
    assert feed.model.layers(feed.params) is None
    assert feed.state.thermocline_liters is None
    assert feed.state.reconcile_source is None


# ---------------------------------------------------------------------------
# Accuracy of the model
# ---------------------------------------------------------------------------


def test_no_accuracy_sample_with_the_cold_water_at_the_probe() -> None:
    feed = _evening_of_17_12()
    # 0.24 wrote one here: 157 L predicted, 42 L served plus the 25 L it had
    # just published, "90.5 L off".
    assert feed.model.accuracy_samples == []
    assert feed.state.accuracy_samples == 0


def test_a_small_draw_still_gives_an_accuracy_sample() -> None:
    feed = _house(probe=60.0 + OFFSET, mean=60.0)
    _rest(feed, 30)
    for _ in range(3):
        feed.minute(6, _warming(30.0, 60.0))  # 18 L: the probe is still hot
    feed.rest(4)
    assert not feed.model.thermocline_above_probe(SHEATH)
    [sample] = feed.model.accuracy_samples
    assert not sample["exact"]
    assert abs(sample["error_l"]) < 0.1 * sample["predicted_l"]


def test_a_shower_that_runs_out_is_always_a_sample() -> None:
    feed = _house(probe=45.0, mean=44.0)
    hot = _warming(27.0, 44.0)
    for minute in range(12):
        feed.probe = 45.0 if minute < 5 else 25.0
        feed.minute(4, hot if minute < 9 else (lambda _s: 30.0))
    feed.rest(4)
    [sample] = feed.model.accuracy_samples
    assert sample["exact"]


def test_samples_of_an_older_basis_are_dropped_once() -> None:
    feed = _house(probe=60.0 + OFFSET, mean=60.0)
    data = feed.model.as_dict()
    data["accuracy"] = [
        {
            "time": "2026-12-17T19:54:05+00:00",
            "predicted_l": 157.4,
            "measured_l": 66.9,
            "error_l": 90.5,
            "exact": False,
            "top": 60.6,
        }
    ]
    del data["accuracy_basis"]  # as 0.24 saved it
    restored = TankModel.from_dict(data)
    assert restored.accuracy_samples == []
    assert restored.accuracy_discarded == 1
    assert restored.accuracy() is None
    # Saved again with the basis: what is learned from now on is kept.
    again = restored.as_dict()
    assert again["accuracy_basis"] == ACCURACY_BASIS
    again["accuracy"] = data["accuracy"]
    kept = TankModel.from_dict(again)
    assert len(kept.accuracy_samples) == 1
    assert kept.accuracy_discarded == 0


def test_params_without_layers_are_unchanged() -> None:
    """No hot water meter: the linear profile, as before."""
    model = TankModel()
    model._outlet_margins = [8.0, 9.0, 10.0]
    model._outlet_configured = True
    model._equivalent = 43.9
    model._hot = 48.0
    params = replace(SHEATH, mains_temperature=15.9, cutoff_temperature=68.0)
    assert model.layers(params) is None
    assert model.raw_useful_liters(params) == pytest.approx(88, abs=2)


def test_a_measured_top_just_above_the_shower_is_still_tepid() -> None:
    """Measured or not, water at 45 °C mixes away: half of k_use."""
    feed = _house(probe=45.0 + OFFSET, mean=45.0)
    _rest(feed, 45)
    assert feed.state.reconcile_source == SOURCE_SHEATH
    assert feed.model._hot_measured()
    assert feed.state.usable_factor_now == pytest.approx(0.85 * 0.5)
