"""Heat losses by energy balance between two thermostat cut-offs."""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import timedelta
import json

import pytest
from tankwise_model.tank import (
    BALANCE_MIN_DURATION,
    DEFAULT_UA,
    WATER_HEAT_CAPACITY_KWH_PER_L_K,
    TankModel,
    TankParams,
    TankState,
)

from .simulator import PARAMS, TankSimulator, calibrate_outlet

CUTOFF = 60.0
TOP = replace(PARAMS, cutoff_temperature=CUTOFF)
SHEATH = replace(TOP, probe_at_top=False)
TRUE_UA = 1.4  # the model starts at DEFAULT_UA (1.0)


@dataclass
class _Rig:
    """The simulator with a hot water meter and an outlet probe."""

    sim: TankSimulator
    model: TankModel
    params: TankParams
    volume: float = 5000.0
    outlet: bool = True
    maintenance: bool = False
    state: TankState | None = None

    def minute(self, *, regulator: float = 0.0, liters: float = 0.0) -> None:
        sim = self.sim
        draw_kw = (
            liters
            * WATER_HEAT_CAPACITY_KWH_PER_L_K
            * (sim.temperature - self.params.mains_temperature)
            * 60
        )
        start, outlet = sim.time, sim.temperature  # the water leaving now
        sample = sim.step(regulator=regulator, draw_kw=draw_kw)
        meter, readings = [], []
        if liters:
            for index in range(1, int(liters) + 1):
                self.volume += 1.0
                moment = start + timedelta(seconds=60 * index / (int(liters) + 1))
                meter.append((moment, self.volume))
            if self.outlet:
                readings = [
                    (start + timedelta(seconds=second), outlet)
                    for second in range(5, 61, 5)
                ]
        self.state = self.model.update(
            replace(
                sample,
                hot_water_volume=self.volume,
                meter_configured=True,
                outlet_configured=True,
                meter_readings=tuple(meter),
                outlet_readings=tuple(readings),
                maintenance=self.maintenance,
            ),
            self.params,
        )

    def rest(self, minutes: int) -> None:
        for _ in range(minutes):
            self.minute()

    def shower(self, liters: int, per_minute: int = 8) -> None:
        while liters > 0:
            self.minute(liters=min(per_minute, liters))
            liters -= per_minute

    def fill(self) -> None:
        """Heat until the model confirms the cut-off."""
        before = self.model.as_dict()["calibration_count"]
        for _ in range(300):
            self.minute(regulator=100)
            if self.model.as_dict()["calibration_count"] > before:
                self.rest(5)
                return
        raise AssertionError("never full")


def _rig(params: TankParams = TOP) -> _Rig:
    sim = TankSimulator(temperature=40.0, cutoff=CUTOFF, ua=TRUE_UA, noise=0.2)
    rig = _Rig(sim, calibrate_outlet(TankModel()), params)
    rig.rest(5)
    rig.fill()
    return rig


def _day(rig: _Rig, hours: int = 14) -> None:
    """Showers in the evening and the morning, rest, then a full charge."""
    rig.rest(60)
    rig.shower(40)
    rig.rest(hours * 60 // 2)
    rig.shower(30)
    rig.rest(hours * 60 // 2)
    rig.fill()


def test_ua_from_the_balance_between_two_cut_offs() -> None:
    rig = _rig()
    _day(rig)
    [sample] = rig.model.balance_samples
    assert sample["hours"] >= 14
    assert sample["liters"] == pytest.approx(70, abs=1)
    assert sample["ua_w_per_k"] == pytest.approx(TRUE_UA, rel=0.15)
    assert sample["losses_kwh"] > 0
    # Combined with the rest windows: UA moved from the default towards it.
    assert rig.model.ua > DEFAULT_UA


def test_short_interval_is_not_used() -> None:
    rig = _rig()
    rig.rest(60)
    rig.shower(40)
    rig.rest(120)
    rig.fill()
    assert rig.model.balance_samples == []
    assert rig.model.balance_rejections == {"short": 1}
    last = rig.model.last_balance_rejection
    assert last["reason"] == "short"
    assert last["hours"] < BALANCE_MIN_DURATION.total_seconds() / 3600


def test_maintenance_window_invalidates_the_interval() -> None:
    rig = _rig()
    rig.rest(60)
    rig.maintenance = True
    rig.rest(10)
    rig.maintenance = False
    _day(rig)
    assert rig.model.balance_samples == []
    assert rig.model.balance_rejections == {"maintenance": 1}


def test_draws_without_outlet_readings_invalidate_the_interval() -> None:
    """40 of 110 litres without an outlet reading: more than 10 %."""
    rig = _rig()
    rig.outlet = False
    rig.rest(60)
    rig.shower(40)
    rig.outlet = True
    _day(rig)
    assert rig.model.balance_samples == []
    assert rig.model.balance_rejections == {"no_outlet": 1}
    assert rig.model.last_balance_rejection["unmeasured_liters"] == 40


def test_a_litre_without_outlet_readings_is_tolerated() -> None:
    """Home Assistant records the probe only when it changes: a single litre
    often has no reading. It is counted at the model's temperature."""
    rig = _rig()
    rig.rest(60)
    rig.outlet = False
    rig.minute(liters=1)
    rig.outlet = True
    _day(rig)
    [sample] = rig.model.balance_samples
    assert sample["unmeasured_liters"] == 1
    assert 0 < sample["ua_uncertainty_w_per_k"] <= 0.15
    assert sample["ua_w_per_k"] == pytest.approx(TRUE_UA, rel=0.15)


def test_meter_invalidated_by_hand_invalidates_the_interval() -> None:
    rig = _rig()
    rig.rest(60)
    start = rig.sim.time
    rig.shower(40)
    rig.model.invalidate_meter(start, rig.sim.time)
    _day(rig)
    assert rig.model.balance_samples == []
    assert rig.model.last_balance_rejection["reason"] == "meter_invalid"


def test_sheath_probe_uses_the_balance_as_main_source() -> None:
    rig = _rig(SHEATH)
    _day(rig)
    _day(rig)
    samples = [item["ua_w_per_k"] for item in rig.model.balance_samples]
    assert len(samples) == 2
    assert rig.model.ua == pytest.approx(sum(samples) / 2)  # median of two
    assert rig.model.ua == pytest.approx(TRUE_UA, rel=0.15)
    assert rig.model.loss_evidence >= 2


def test_balance_survives_a_restart() -> None:
    rig = _rig()
    _day(rig)
    copy = TankModel.from_dict(json.loads(json.dumps(rig.model.as_dict())))
    assert copy.balance_samples == rig.model.balance_samples
    assert copy.balance_rejections == rig.model.balance_rejections
    rig.model.reset_losses()
    assert rig.model.balance_samples == []


def test_uncalibrated_outlet_probe_is_not_used() -> None:
    """Its readings would be low (10 °C on 1/12): losses too high."""
    sim = TankSimulator(temperature=40.0, cutoff=CUTOFF, ua=TRUE_UA, noise=0.2)
    rig = _Rig(sim, TankModel(), TOP)
    rig.rest(5)
    rig.fill()
    _day(rig)
    assert rig.model.balance_samples == []
    assert rig.model.balance_rejections == {"outlet_uncalibrated": 1}


def test_one_large_draw_without_readings_adds_too_much_uncertainty() -> None:
    """20 of 110 litres in one draw without readings (under 20 %): their
    error does not average out across draws, too uncertain."""
    rig = _rig()
    rig.rest(60)
    rig.outlet = False
    rig.shower(20)
    rig.outlet = True
    _day(rig)
    assert rig.model.balance_samples == []
    last = rig.model.last_balance_rejection
    assert last["reason"] == "no_outlet"
    assert last["unmeasured_liters"] == 20
    assert last["ua_uncertainty_w_per_k"] > 0.15
    assert last["ua_uncertainty_random"] > last["ua_uncertainty_systematic"]


# ---------------------------------------------------------------------------
# 0.16.1: the balance decides UA and the status with the probe in the sheath
# ---------------------------------------------------------------------------

_BALANCE_1_12 = {  # the sample of 29/11 16:13 to 1/12 11:37 in 0.16.0
    "start": "2026-11-29T15:12:32+00:00",
    "end": "2026-12-01T10:37:32+00:00",
    "hours": 43.42,
    "losses_kwh": 1.252,
    "kelvin_hours": 1269.4,
    "ua_w_per_k": 0.987,
}


def _running_with_a_rest_window() -> TankModel:
    """The running model of 1/12: one rest window, UA 0.746 W/K."""
    model = TankModel()
    model._ua, model._ua_covariance, model._loss_windows = 0.746, 0.00106, 1
    model._uncertain = False
    return model


def _one_sample(model: TankModel, params: TankParams) -> TankState:
    rig = _Rig(TankSimulator(temperature=50.0, cutoff=CUTOFF), model, params)
    rig.minute()
    assert rig.state is not None
    return rig.state


def test_sheath_uses_the_first_balance_and_leaves_learning() -> None:
    rig = _rig(SHEATH)
    assert rig.model.status_reason() == "few_loss_windows"
    _day(rig)
    [sample] = rig.model.balance_samples
    assert rig.model.ua == pytest.approx(sample["ua_w_per_k"])
    assert rig.model.losses_learned
    assert rig.model.status_reason() == "calibrated"


def test_import_merged_with_a_rest_window_follows_the_balance() -> None:
    """0.16.0: the import brought the balance (0.987) but the merge kept the
    running UA of one rest window (0.746) and the status stayed learning."""
    imported = TankModel()
    imported._balance_samples = [dict(_BALANCE_1_12)]
    imported.merge_learning(_running_with_a_rest_window())
    assert [item["ua_w_per_k"] for item in imported.balance_samples] == [0.987]
    state = _one_sample(imported, SHEATH)
    assert state.ua_w_per_k == pytest.approx(0.987)
    assert imported.losses_learned
    imported._uncertain = False  # the tank calibrated (cut-offs): not learning
    assert imported.status_reason() == "calibrated"


def test_probe_at_the_top_combines_the_imported_balance() -> None:
    imported = TankModel()
    imported._balance_samples = [dict(_BALANCE_1_12)]
    imported.merge_learning(_running_with_a_rest_window())
    state = _one_sample(imported, TOP)
    assert 0.746 < state.ua_w_per_k < 0.987  # one window and one balance


def test_the_same_balance_on_both_sides_is_kept_once() -> None:
    imported = TankModel()
    imported._balance_samples = [dict(_BALANCE_1_12)]
    running = _running_with_a_rest_window()
    running._balance_samples = [dict(_BALANCE_1_12)]
    imported.merge_learning(running)
    assert len(imported.balance_samples) == 1
