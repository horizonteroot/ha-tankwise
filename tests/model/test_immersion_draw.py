"""0.23: draws measured by an immersion outlet probe.

The probe reads the water itself, but only while it flows and once the water
standing in the pipe has left: at rest it drifts to the room temperature.
Each draw discards the purge of the pipe, measures the energy delivered,
reconciles the model with it and decides whether it was a shortage.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
import itertools
import math

import pytest
from tankwise_model.outlet_calibration import CalibrationSample
from tankwise_model.tank import (
    DISCARD_BELOW_MINIMUM,
    DISCARD_NOT_PURGED,
    MAX_USABLE_FACTOR,
    MEAN_CEILING_TOLERANCE,
    WATER_HEAT_CAPACITY_KWH_PER_L_K,
    ConsumptionEvent,
    TankModel,
    TankParams,
    TankSample,
)

from .test_tank_swap_outlet import START, _Feed

C = WATER_HEAT_CAPACITY_KWH_PER_L_K
MAINS = 15.9
TOP = TankParams(mains_temperature=MAINS, cutoff_temperature=68.0)
SHEATH = replace(TOP, probe_at_top=False)


class _Immersion(_Feed):
    """A feed whose outlet probe is an immersion one (gain 1.0 at once)."""

    def __init__(self, *, probe: float = 60.0, params: TankParams = TOP) -> None:
        self.inlet_draw: tuple[datetime, float] | None = None
        super().__init__(probe=probe, params=params, calibrated=False)
        self.model.outlet_calibration.reset(START - timedelta(days=1), immersion=True)

    def _sample(self, outlet, meter):
        return self.model.update(
            TankSample(
                timestamp=self.time,
                temperature=self.probe,
                power=self.power,
                energy=10.0,
                hot_water_volume=self.volume,
                meter_configured=True,
                outlet_configured=self.outlet_configured,
                outlet_readings=tuple(outlet),
                meter_readings=tuple(meter),
                inlet_draw=self.inlet_draw,
            ),
            self.params,
        )

    def draw(self, liters: int, outlet, per_minute: int = 6) -> ConsumptionEvent:
        while liters > 0:
            self.minute(min(per_minute, liters), outlet)
            liters -= per_minute
        self.rest(5)
        return self.model.consumptions[-1]


def _warming(standing: float, hot: float, tau: float = 15.0):
    """The probe in its fitting: from the pipe's water to the tank's.

    As measured on 16/12: from 34 to 57 °C in some 50 s, steady after that.
    """

    def outlet(seconds: float) -> float:
        return hot - (hot - standing) * math.exp(-seconds / tau)

    return outlet


def _then(first, seconds_first: float, value: float):
    """``first`` for a while, then the outlet at ``value``."""

    def outlet(seconds: float) -> float:
        return first(seconds) if seconds < seconds_first else value

    return outlet


# ---------------------------------------------------------------------------
# Purge and measured energy
# ---------------------------------------------------------------------------


def test_the_purge_is_found_and_the_energy_measured() -> None:
    feed = _Immersion(probe=60.0)
    draw = feed.draw(30, _warming(30.0, 60.0))
    assert draw.liters == 30
    # About 50 s at 6 L/min: the pipe's water and the probe warming up.
    assert draw.purge_liters is not None and 3 <= draw.purge_liters <= 7
    assert draw.outlet_stable_temperature == pytest.approx(60.0, abs=0.3)
    # The tank lost every litre at the steady temperature, also the purge's.
    assert draw.energy_kwh == pytest.approx(30 * C * (60.0 - MAINS), rel=0.01)
    # Delivered after the purge, against the learned mains temperature.
    assert draw.energy_measured_kwh == pytest.approx(
        (30 - draw.purge_liters) * C * (60.0 - MAINS), rel=0.02
    )
    assert draw.inlet_temperature is None
    assert not draw.shortage
    assert feed.model.purge_liters == draw.purge_liters
    stored = draw.as_dict()
    assert stored["purge_liters"] == draw.purge_liters
    assert ConsumptionEvent.from_dict(stored).energy_measured_kwh == pytest.approx(
        draw.energy_measured_kwh, abs=1e-4
    )


def test_the_inlet_of_the_draw_is_used_when_it_was_steady() -> None:
    feed = _Immersion(probe=60.0)
    while feed.volume < 1030:
        feed.minute(6, _warming(30.0, 60.0))
    # The inlet probe found the cold water steady at 17.5 °C in this draw.
    feed.inlet_draw = (feed.time, 17.5)
    feed.rest(5)
    [draw] = feed.model.consumptions
    assert draw.inlet_temperature == 17.5
    assert draw.energy_measured_kwh == pytest.approx(
        (30 - draw.purge_liters) * C * (60.0 - 17.5), rel=0.02
    )


def test_an_inlet_value_of_another_draw_is_not_used() -> None:
    feed = _Immersion(probe=60.0)
    feed.inlet_draw = (feed.time - timedelta(hours=5), 17.5)
    draw = feed.draw(30, _warming(30.0, 60.0))
    assert draw.inlet_temperature is None


def test_configured_purge_litres() -> None:
    feed = _Immersion(probe=60.0, params=replace(TOP, outlet_purge_liters=8.0))
    draw = feed.draw(30, _warming(30.0, 60.0))
    assert draw.purge_liters == 8
    assert feed.model.purge_liters is None  # not measured: configured


def test_a_hot_pipe_is_purged_at_once() -> None:
    """A second shower right after: the pipe already holds the tank's water."""
    feed = _Immersion(probe=60.0)
    draw = feed.draw(12, lambda seconds: 59.5)
    assert draw.purge_liters is not None and draw.purge_liters <= 2
    assert draw.outlet_stable_temperature == pytest.approx(59.5)


def test_a_false_plateau_reopens_the_purge() -> None:
    """Steady for a moment at the pipe's 30 °C, then the hot water arrives."""

    def outlet(seconds: float) -> float:
        return 30.0 if seconds < 30 else _warming(30.0, 60.0)(seconds - 30)

    feed = _Immersion(probe=60.0)
    draw = feed.draw(30, outlet)
    assert not draw.shortage
    assert feed.model.discarded_shortages == []
    assert draw.outlet_stable_temperature == pytest.approx(60.0, abs=0.3)
    assert draw.energy_kwh == pytest.approx(30 * C * (60.0 - MAINS), rel=0.02)


# ---------------------------------------------------------------------------
# Reconciliation
# ---------------------------------------------------------------------------


def test_the_model_is_reconciled_with_the_water_delivered() -> None:
    """16/12: the model at 66.7 °C, the water left at 59.75 °C."""
    feed = _Immersion(probe=66.0, params=SHEATH)
    feed.model._equivalent = 66.7
    feed.model._hot = 66.7
    feed.probe = 40.0  # the cold water reaches the sheath
    draw = feed.draw(18, _warming(34.0, 59.75))
    state = feed.state
    drawn = draw.energy_kwh / SHEATH.heat_capacity * state.capacity_factor
    assert draw.outlet_stable_temperature == pytest.approx(59.75, abs=0.3)
    # The mean before the draw was at most the hottest water it gave.
    assert state.equivalent_temperature <= 59.75 - drawn + 0.3
    assert state.top_temperature == pytest.approx(59.75, abs=0.3)
    record = feed.model.last_draw_reconciliation
    assert record is not None and record["correction_kwh"] < -0.5
    assert record["mean_before"] > record["mean_after"]


def test_a_model_below_the_outlet_is_not_raised() -> None:
    feed = _Immersion(probe=50.0)
    before = feed.state.equivalent_temperature
    draw = feed.draw(12, _warming(34.0, 58.0))
    record = feed.model.last_draw_reconciliation
    assert record is not None and record["correction_kwh"] == 0
    drop = draw.energy_kwh * feed.state.capacity_factor / TOP.heat_capacity
    assert feed.state.equivalent_temperature == pytest.approx(before - drop, abs=0.3)


def test_the_probe_at_rest_does_not_touch_the_model() -> None:
    """Between draws the fitting drifts to the room: 37 °C, then 25 °C."""
    feed = _Immersion(probe=60.0, params=SHEATH)
    feed.draw(12, _warming(30.0, 60.0))
    mean = feed.state.equivalent_temperature
    top = feed.state.top_temperature
    draws = len(feed.model.consumptions)
    for minute in range(120):
        # ``minute()`` reads 22 °C at rest: far below the comfort temperature.
        feed.minute()
        assert feed.state.outlet_temperature >= mean - 1.0, minute
    assert len(feed.model.consumptions) == draws
    assert feed.model.discarded_shortages == []
    assert feed.model.margin_liters == 0.0
    # Two hours of standing losses, nothing else.
    assert mean - 1.0 <= feed.state.equivalent_temperature <= mean
    assert top - 1.5 <= feed.state.top_temperature <= top
    assert feed.model.usable_bounds == feed.model.usable_bounds[:1]
    assert feed.model.outlet_usable_samples == []


# ---------------------------------------------------------------------------
# Shortages
# ---------------------------------------------------------------------------


def test_two_litres_of_pipe_water_are_not_a_shortage() -> None:
    """10/12 22:25: 2 L at 25.9 °C right after a heating, the tank hot."""
    feed = _Immersion(probe=60.0)
    mean = feed.state.equivalent_temperature
    draw = feed.draw(2, lambda seconds: 25.9 + seconds * 0.15, per_minute=4)
    assert not draw.shortage
    assert draw.purge_liters is None  # never purged: nothing measured
    assert draw.short_liters is None
    [discarded] = feed.model.discarded_shortages
    assert discarded["reason"] == DISCARD_NOT_PURGED
    assert discarded["liters"] == 2
    assert feed.model.margin_liters == 0.0
    # The litres left at the model's temperature, not at the pipe's.
    assert draw.energy_kwh == pytest.approx(2 * C * (mean - MAINS), rel=0.02)


def test_one_litre_below_comfort_is_not_a_shortage() -> None:
    """The end of a shower touching the comfort temperature."""
    feed = _Immersion(probe=45.0)
    # 5 L at 45 °C, then 1 L at 33 °C.
    draw = feed.draw(6, _then(_warming(30.0, 45.0), 50, 33.0))
    assert not draw.shortage
    assert draw.short_liters is None and draw.missing_kwh == 0
    [discarded] = feed.model.discarded_shortages
    assert discarded["reason"] == DISCARD_BELOW_MINIMUM
    assert 0 < discarded["short_liters"] < TOP.shortage_min_liters
    assert feed.model.margin_liters == 0.0


def test_litres_below_comfort_after_the_purge_are_a_shortage() -> None:
    feed = _Immersion(probe=45.0)
    draw = feed.draw(18, _then(_warming(30.0, 45.0), 90, 30.0))
    assert draw.shortage
    assert draw.short_liters == pytest.approx(9, abs=1.5)
    assert draw.missing_kwh == pytest.approx(draw.short_liters * C * 10.0, rel=0.05)
    assert feed.model.discarded_shortages == []
    assert feed.model.margin_liters > 0


def test_a_cold_tank_is_a_shortage_once_purged() -> None:
    """The outlet never gets hot: steady at 31 °C, past the pipe's water."""
    feed = _Immersion(probe=31.0)
    draw = feed.draw(12, _warming(24.0, 31.0, tau=8.0))
    assert draw.shortage
    # After the purge limit (the reading never said "hot water").
    assert draw.purge_liters == 8
    assert draw.short_liters >= 3


def test_the_missing_energy_alone_makes_a_shortage() -> None:
    """Fewer litres than the minimum, but far from the shower temperature."""
    params = replace(TOP, shortage_min_liters=5.0, shortage_min_wh=40.0)
    feed = _Immersion(probe=45.0, params=params)
    draw = feed.draw(9, _then(_warming(30.0, 45.0), 70, 22.0))
    assert draw.short_liters < 5
    assert draw.missing_kwh * 1000 >= 40
    assert draw.shortage


def test_minimum_litres_without_an_outlet_probe() -> None:
    """Probe at the top, no outlet probe: 2 L with the probe cold is no shortage."""
    for liters, expected in ((2, False), (6, True)):
        feed = _Feed(probe=30.0, params=TOP, outlet_configured=False)
        feed.minute(liters)
        feed.rest(5)
        [draw] = feed.model.consumptions
        assert draw.shortage is expected
        assert len(feed.model.discarded_shortages) == (0 if expected else 1)


# ---------------------------------------------------------------------------
# Probe in the sheath: its offset over the water, and the full tank
# ---------------------------------------------------------------------------


def _sheath_model(offset_sample: bool = True) -> TankModel:
    model = TankModel()
    model._cutoff_samples = [65.4, 65.6, 65.8]
    model.outlet_calibration.reset(START - timedelta(days=1), immersion=True)
    if offset_sample:
        # 16/12 14:29: 64.56 °C expected from the cut-off, 59.75 °C delivered.
        model.outlet_calibration.samples = [
            CalibrationSample(START, 59.75, 64.56, 20.8, 0.8902)
        ]
    return model


def test_the_offset_of_the_sheath_probe_is_what_the_outlet_measured() -> None:
    model = _sheath_model()
    assert model.probe_offset(SHEATH) == pytest.approx(4.81)
    assert model.full_temperature(SHEATH) == pytest.approx(65.6 - 4.81)
    assert model.mean_ceiling(SHEATH) == pytest.approx(
        65.6 - 4.81 + MEAN_CEILING_TOLERANCE
    )
    # The cut-off itself stays as the probe reads it.
    assert model.cutoff_temperature(SHEATH) == pytest.approx(65.6)
    # Not for a probe at the top, nor without an immersion outlet probe.
    assert model.probe_offset(TOP) == 0.0
    assert _sheath_model(offset_sample=False).probe_offset(SHEATH) == 0.0
    clamp_on = _sheath_model()
    clamp_on.outlet_calibration.immersion = False
    assert clamp_on.probe_offset(SHEATH) == 0.0


def test_a_cutoff_sets_the_mean_in_water_terms() -> None:
    model = _sheath_model()
    model._probe = 66.2
    model._equivalent = 50.0
    model._calibrate(START, regulator_confirmed=True, params=SHEATH)
    # (The median with the new sample: 65.7 °C.)
    assert model._equivalent == pytest.approx(65.7 - 4.81 + MEAN_CEILING_TOLERANCE)
    assert model._equivalent == model.mean_ceiling(SHEATH)
    # The cut-off sample is the probe's reading; the next offset sample is
    # compared with the probe again.
    assert model.cutoff_samples[-1] == 66.2
    assert model.outlet_calibration._charge.temperature == pytest.approx(
        model._equivalent + 4.81
    )


def test_full_tank_holds_what_its_energy_gives() -> None:
    """Case e (16/12 17:10): 212 L "available" from a full 100 L tank.

    Full at the cut-off the shower litres are V (T_full - T_mains) /
    (T_shower - T_mains) times k_use, with k_use never above 1.
    """
    model = _sheath_model()
    model._outlet_margins = [8.0, 9.0, 10.0]  # stratified, by the outlet
    model._outlet_configured = True
    model._usable_bounds = [1.005, 1.216]  # the bounds of the 0.22 store
    model._probe = 63.1
    model._equivalent = 66.7  # what 0.22 had
    model._hot = 66.7
    model._equivalent = model._clamp_temperature(model._equivalent, SHEATH)
    model._hot = model._clamp_temperature(model._hot, SHEATH)
    state = model._state(START, SHEATH, available=True)
    full = 65.6 - 4.81
    assert state.equivalent_temperature <= full + MEAN_CEILING_TOLERANCE
    assert state.full == pytest.approx(full)
    assert state.usable_factor == SHEATH.usable_factor_default <= MAX_USABLE_FACTOR
    span = SHEATH.shower_temperature - MAINS
    ideal = SHEATH.volume_l * (state.equivalent_temperature - MAINS) / span
    assert state.liters_available == pytest.approx(0.85 * ideal, rel=0.01)
    assert state.liters_available < 165
    # As hot water, not more than the tank holds.
    assert state.hot_liters == pytest.approx(85.0, abs=1.0)
    assert state.charge_percent == pytest.approx(100.0, abs=2.0)


def test_mean_never_above_the_cutoff_while_heating() -> None:
    feed = _Feed(probe=60.0, params=TOP, outlet_configured=False)
    feed.model._cutoff_samples = [65.4, 65.6, 65.8]
    feed.power = 1500.0
    energy = 10.0
    for _ in range(600):
        energy += 0.025
        feed.time += timedelta(minutes=1)
        state = feed.model.update(
            TankSample(
                timestamp=feed.time,
                temperature=min(64.0, feed.probe),
                power=1500.0,
                energy=energy,
                regulator=100.0,
                regulator_configured=True,
            ),
            TOP,
        )
        assert state.equivalent_temperature <= 65.6 + MEAN_CEILING_TOLERANCE + 1e-9
    assert state.equivalent_temperature == pytest.approx(66.1)


# ---------------------------------------------------------------------------
# A tepid tank (case a) and the accuracy of the model
# ---------------------------------------------------------------------------


def _tepid() -> TankModel:
    """10/12 06:35: the mean at 43.9 °C, the top at 48 °C."""
    model = _sheath_model(offset_sample=False)
    model._outlet_margins = [8.0, 9.0, 10.0]
    model._outlet_configured = True
    model._probe = 30.0
    model._equivalent = 43.9
    model._hot = 48.0
    return model


def test_a_tepid_tank_holds_fewer_useful_litres() -> None:
    """Case a: 74 L predicted, the shower ran cold after some 30 L."""
    model = _tepid()
    raw = model.raw_useful_liters(SHEATH)
    assert raw == pytest.approx(88, abs=2)  # the profile; 0.22 said 0.85 of it
    assert 0.85 * raw == pytest.approx(74, abs=2)
    # Without samples: half the default for a tepid tank. The 30 L of hot
    # water served at some 45 °C were 36 L at the shower temperature.
    before = model.liters_now(SHEATH)
    assert before == pytest.approx(raw * 0.85 * 0.5, rel=0.01)
    assert before == pytest.approx(36, abs=3)
    # A hot tank keeps the default.
    assert model.usable_factor_for(SHEATH) == 0.85
    assert model.usable_factor_at(SHEATH, 62.0) == 0.85
    # Two draws that ran out near that temperature: about 30 L of 74.
    model._outlet_usable_samples = [0.42, 0.40]
    model._outlet_usable_tops = [47.0, 49.5]
    assert model.usable_factor_at(SHEATH, 48.0) == pytest.approx(0.41)
    assert model.liters_now(SHEATH) == pytest.approx(0.41 * raw, abs=0.5)
    # ... which say nothing of a tank 15 °C hotter (too few to be "in use").
    assert model.usable_factor_at(SHEATH, 63.0) == 0.85
    curve = model.usable_curve(SHEATH)
    assert curve and all(
        second[1] >= first[1] for first, second in itertools.pairwise(curve)
    )
    assert curve[-1][1] == 0.85


def test_tepid_samples_are_scaled_for_a_hot_tank() -> None:
    """Three exact samples, all tepid: the hot tank is not taken as that bad."""
    model = _tepid()
    model._outlet_usable_samples = [0.42, 0.40, 0.44]
    model._outlet_usable_tops = [47.0, 46.0, 45.0]
    share = TankModel._tepid_share(SHEATH, 46.0)
    assert model.usable_factor_for(SHEATH) == pytest.approx(0.42 / share, rel=0.05)
    assert model.usable_factor_for(SHEATH) <= MAX_USABLE_FACTOR
    # Samples of before 0.23 have no temperature: used as they are.
    model._outlet_usable_tops = []
    assert model.usable_factor_for(SHEATH) == pytest.approx(0.42)


def test_a_shower_that_runs_out_is_an_exact_sample_with_its_temperature() -> None:
    feed = _Immersion(probe=46.0)
    feed.model._outlet_margins = [8.0, 9.0, 10.0]
    feed.minute()
    predicted = feed.state.liters_available
    draw = feed.draw(30, _then(_warming(30.0, 46.0), 200, 33.0))
    assert draw.shortage
    [sample] = feed.model.outlet_usable_samples
    assert feed.model._outlet_usable_tops == [pytest.approx(46.0, abs=0.5)]
    [accuracy] = feed.model.accuracy_samples
    assert accuracy["exact"]
    assert accuracy["predicted_l"] == pytest.approx(predicted, abs=0.1)
    assert accuracy["error_l"] == pytest.approx(
        accuracy["predicted_l"] - accuracy["measured_l"], abs=0.11
    )
    state = feed.state
    assert state.accuracy_samples == 1
    assert state.accuracy_error_liters == pytest.approx(abs(accuracy["error_l"]))
    assert state.accuracy_error_percent == pytest.approx(
        100 * abs(accuracy["error_l"]) / accuracy["predicted_l"]
    )
    assert sample == pytest.approx(
        max(
            0.3, accuracy["measured_l"] / feed.model.accuracy_samples[0]["predicted_l"]
        ),
        abs=0.35,
    )


def test_accuracy_of_a_draw_that_did_not_run_out() -> None:
    feed = _Immersion(probe=60.0)
    feed.draw(18, _warming(30.0, 60.0))
    [accuracy] = feed.model.accuracy_samples
    assert not accuracy["exact"]
    # A model that agrees with the water: served plus what is left.
    assert abs(accuracy["error_l"]) < 0.1 * accuracy["predicted_l"]
    restored = TankModel.from_dict(feed.model.as_dict())
    assert restored.accuracy_samples == feed.model.accuracy_samples
    assert restored.purge_liters == feed.model.purge_liters
    assert restored.last_draw_reconciliation == feed.model.last_draw_reconciliation
