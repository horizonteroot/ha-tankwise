"""0.23: the probe in the thermostat's sheath as a continuous anchor.

It reads inside the tank all the time (the outlet and inlet probes only
while the water flows): it bounds the model from below, its deficit under
the mean at rest gives the time constant of the mixing across a quiet night,
and what was learned with it can be forgotten when the sensor is replaced.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
import math
from zoneinfo import ZoneInfo

import pytest
from tankwise_model.outlet_calibration import CalibrationSample
from tankwise_model.profile import TOP_MIXING_TAU
from tankwise_model.tank import (
    REASON_NEVER_CALIBRATED,
    ModelStatus,
    TankModel,
    TankParams,
    TankSample,
)

TZ = ZoneInfo("Europe/Berlin")
START = datetime(2026, 12, 10, 22, 30, tzinfo=TZ)
MAINS = 15.9
SHEATH = TankParams(
    mains_temperature=MAINS, cutoff_temperature=68.0, probe_at_top=False
)


class _Night:
    """Minute samples of a tank at rest, with a hot water meter."""

    def __init__(self, *, mean: float, top: float, probe: float) -> None:
        self.model = TankModel()
        self.time = START
        self.volume = 5000.0
        self.power = 0.0
        self.energy = 100.0
        self.state = self.sample(probe)
        self.model._equivalent = mean
        self.model._hot = top

    def sample(self, probe: float):
        self.time += timedelta(minutes=1)
        self.state = self.model.update(
            TankSample(
                timestamp=self.time,
                temperature=probe,
                power=self.power,
                energy=self.energy,
                hot_water_volume=self.volume,
                meter_configured=True,
            ),
            SHEATH,
        )
        return self.state

    def rest(self, hours: float, probe) -> None:
        """``probe(hours since the start of the rest)`` gives the reading."""
        for minute in range(int(hours * 60)):
            self.sample(probe(minute / 60))


def _mixing(mean: float, start: float, tau: float):
    """The sheath warming towards the mean as the tank mixes."""
    return lambda hours: mean - (mean - start) * math.exp(-hours / tau)


def test_the_mixing_is_learned_from_a_quiet_night() -> None:
    """After the evening showers: the sheath cold, the top hot, 8 h of rest."""
    night = _Night(mean=36.0, top=52.0, probe=22.0)
    assert night.state.mixing_samples == 0
    assert night.state.mixing_tau_hours == TOP_MIXING_TAU.total_seconds() / 3600
    night.rest(8, _mixing(35.5, 22.0, tau=4.0))
    assert night.model.mixing_samples == []  # still resting
    # The morning shower ends the stretch.
    night.volume += 3
    night.sample(night.model._probe)
    [tau] = night.model.mixing_samples
    assert tau == pytest.approx(4.0, abs=0.8)
    assert night.state.mixing_tau_hours == pytest.approx(tau)
    restored = TankModel.from_dict(night.model.as_dict())
    assert restored.mixing_samples == [pytest.approx(tau, abs=0.001)]


def test_a_short_rest_or_a_flat_probe_teach_nothing() -> None:
    short = _Night(mean=36.0, top=52.0, probe=22.0)
    short.rest(2, _mixing(35.5, 22.0, tau=4.0))
    short.volume += 3
    short.sample(short.model._probe)
    assert short.model.mixing_samples == []
    flat = _Night(mean=36.0, top=52.0, probe=22.0)
    flat.rest(8, lambda hours: 22.0)
    flat.volume += 3
    flat.sample(22.0)
    assert flat.model.mixing_samples == []
    assert flat.model.last_mixing_rejection["reason"] == "no_decay"
    assert flat.model.last_mixing_rejection["source"] == "sheath"


def test_a_heating_ends_the_stretch_without_learning_from_it() -> None:
    night = _Night(mean=36.0, top=52.0, probe=22.0)
    night.rest(1, _mixing(35.5, 22.0, tau=4.0))
    night.power = 1500.0
    for _ in range(30):
        night.energy += 0.025
        night.sample(night.model._probe + 0.3)
    assert night.model.mixing_samples == []
    assert night.model._sheath_rest is None


def test_a_mixed_tank_has_nothing_to_learn() -> None:
    """The sheath at the mean: no deficit to follow."""
    night = _Night(mean=45.0, top=45.0, probe=45.0)
    night.rest(6, lambda hours: 45.0 - 0.1 * hours)
    assert night.model._sheath_rest is None
    assert night.model.mixing_samples == []


def test_the_sheath_bounds_the_model_from_below() -> None:
    """The mean is at least what the water above the probe holds."""
    night = _Night(mean=30.0, top=30.0, probe=50.0)
    night.rest(0.5, lambda hours: 50.0)
    floor = 0.3 * MAINS + 0.7 * 50.0
    assert night.state.equivalent_temperature == pytest.approx(floor, abs=0.3)
    assert night.state.top_temperature >= 49.5


def test_with_an_offset_the_bounds_are_in_water_terms() -> None:
    night = _Night(mean=30.0, top=30.0, probe=50.0)
    night.model._cutoff_samples = [65.4, 65.6, 65.8]
    night.model.outlet_calibration.reset(START - timedelta(days=1), immersion=True)
    night.model.outlet_calibration.samples = [
        CalibrationSample(START, 59.75, 64.56, 20.8, 0.8902)
    ]
    night.model._equivalent = 30.0
    night.model._hot = 30.0
    night.rest(0.5, lambda hours: 50.0)
    floor = 0.3 * MAINS + 0.7 * (50.0 - 4.81)
    assert night.state.probe_offset == pytest.approx(4.81)
    assert night.state.equivalent_temperature == pytest.approx(floor, abs=0.3)
    assert night.state.top_temperature == pytest.approx(50.0 - 4.81, abs=0.5)
    # The probe is published as it reads.
    assert night.state.probe_temperature == pytest.approx(50.0, abs=0.2)


def test_reset_of_the_cutoff_calibration_keeps_everything_else() -> None:
    """The MAX6675 thermocouple is replaced by another sensor."""
    night = _Night(mean=45.0, top=50.0, probe=40.0)
    model = night.model
    model._cutoff_samples = [65.4, 65.6, 65.8]
    model._discarded_cutoffs = [(None, 71.0)]
    model._heating_peak = 66.8
    model._heating_peak_time = START
    model._ua = 0.996
    model._loss_windows = 5
    model._heater_power_w = 1525.26
    model._heater_power_samples = 400
    model._capacity_samples = [1.0] * 10
    model._mixing_samples = [5.0]
    model._stratification = [(60.0, 1.3)] * 4
    model._outlet_usable_samples = [0.8, 0.8, 0.8]
    model._uncertain = False
    model._calibration_count = 20
    model.outlet_calibration.reset(START - timedelta(days=1), immersion=True)
    model.outlet_calibration.samples = [
        CalibrationSample(START, 59.75, 64.56, 20.8, 0.8902)
    ]
    night.sample(40.0)
    draws = len(model.consumptions)
    assert model.probe_offset(SHEATH) > 4

    removed = model.reset_cutoff_calibration(night.time)

    assert removed == {
        "cutoff_samples": 3,
        "discarded_cutoffs": 1,
        "offset_samples": 1,
    }
    assert model.cutoff_samples == ()
    assert model.heating_peak is None
    assert model.cutoff_temperature(SHEATH) == 68.0  # the configured one again
    assert model.probe_offset(SHEATH) == 0.0
    assert model.outlet_calibration.immersion  # still an immersion probe
    assert model.outlet_calibration.calibrated
    # Everything else is as it was.
    assert model.ua == 0.996
    assert model._loss_windows == 5
    assert model.heater_power(SHEATH) == 1525.26
    assert model.capacity_factor(SHEATH) == 1.0
    assert model.mixing_samples == [5.0]
    assert len(model.stratification_samples) == 4
    assert model.outlet_usable_samples == [0.8, 0.8, 0.8]
    assert len(model.consumptions) == draws
    # Uncertain until a heating reaches the thermostat cut-off again.
    state = night.sample(40.0)
    assert state.status is ModelStatus.UNCERTAIN
    assert state.status_reason == REASON_NEVER_CALIBRATED
    assert state.equivalent_temperature == pytest.approx(45.0, abs=1.0)
    restored = TankModel.from_dict(model.as_dict())
    assert restored.cutoff_samples == ()
    assert restored.ua == 0.996


def test_reset_keeps_the_gain_of_a_clamp_on_outlet_probe() -> None:
    """Its gain is the fitting's heat loss: not the tank probe's business."""
    model = TankModel()
    sample = CalibrationSample(START, 52.0, 60.0, 20.0, 0.8)
    model.outlet_calibration.samples = [sample, replace(sample, time=START)]
    model._cutoff_samples = [65.4, 65.6, 65.8]
    removed = model.reset_cutoff_calibration(START)
    assert removed["offset_samples"] == 0
    assert len(model.outlet_calibration.samples) == 2
    assert model.outlet_calibration.calibrated
