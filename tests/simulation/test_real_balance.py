"""UA by energy balance on the real history since 28/11 (opt-in).

Skipped unless a history export with the hot water meter and the outlet
probe is in ``tests/fixtures/history_*`` (an anonymised export is included).
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from custom_components.tankwise.model.outlet_calibration import OutletCalibration
from custom_components.tankwise.model.replay import (
    ROLE_HOT_WATER_VOLUME,
    ROLE_OUTLET_TEMPERATURE,
    replay,
)
from custom_components.tankwise.model.tank import TankModel, TankParams
from custom_components.tankwise.model.water import mains_water_temperature

from .history import find_export, load

EXPORT = find_export(roles=(ROLE_HOT_WATER_VOLUME, ROLE_OUTLET_TEMPERATURE))
pytestmark = pytest.mark.skipif(EXPORT is None, reason="no export with a meter")
# The new water heater, and the meter invalidated by hand (from the store).
TANK_SINCE = datetime(2026, 11, 28, 22, 24, 17, tzinfo=UTC)
METER_INVALID = [
    (
        datetime(2026, 11, 28, 21, 0, tzinfo=UTC),
        datetime(2026, 11, 29, 13, 22, tzinfo=UTC),
    )
]


def _replay(calibration: OutletCalibration | None = None) -> TankModel:
    assert EXPORT is not None
    history = load(EXPORT)

    def params_at(moment: datetime) -> TankParams:
        day = moment.astimezone(history.tz).date()
        return TankParams(
            mains_temperature=mains_water_temperature("balearic_islands", day),
            cutoff_temperature=68.0,
            probe_at_top=False,
        )

    tank = TankModel()
    if calibration is not None:
        tank.outlet_calibration.samples = list(calibration.samples)
    replay(
        history.series,
        params_at,
        model=tank,
        active_modes=("Auto", "Manual"),
        tank_since=TANK_SINCE,
        meter_invalid=METER_INVALID,
    )
    return tank


@pytest.fixture(scope="module")
def first() -> TankModel:
    """The import of 0.15.2: it learns the outlet probe's calibration."""
    return _replay()


@pytest.fixture(scope="module")
def model(first: TankModel) -> TankModel:
    """The import after the upgrade, seeded with the running calibration."""
    return _replay(first.outlet_calibration)


def _local(text: str) -> datetime:
    return datetime.fromisoformat(text).astimezone(UTC)


def test_cut_offs_of_29_11(model: TankModel) -> None:
    """The cut-offs at about 11:36 and 16:09 local (seen a few minutes later)."""
    times = [moment for moment, _ in model._cutoffs]
    for expected in ("2026-11-29T11:40+01:00", "2026-11-29T16:13+01:00"):
        assert any(abs((t - _local(expected)).total_seconds()) < 600 for t in times)


def test_without_the_calibration_the_outlet_is_not_used(first: TankModel) -> None:
    """Until 1/12 14:32 the probe was not calibrated: no interval is used."""
    assert first.outlet_calibration.gain == pytest.approx(0.787, abs=0.02)
    assert first.balance_samples == []
    assert first.balance_rejections.get("outlet_uncalibrated", 0) >= 1


def test_balance_with_the_corrected_outlet(model: TankModel) -> None:
    """29/11 16:13 to 1/12 11:37 (43 h) with the readings corrected: about
    0.92 W/K (1.69 with the raw readings). 19 single litres had no outlet
    reading: +-0.040 W/K random, +-0.053 systematic, +-0.067 in all."""
    assert len(model.outlet_calibration.samples) == 2  # not counted twice
    assert model.balance_rejections.get("maintenance", 0) >= 1  # 11:40-16:13
    [sample] = [item for item in model.balance_samples if item["hours"] > 40]
    assert sample["ua_w_per_k"] == pytest.approx(0.92, abs=0.05)
    assert sample["unmeasured_liters"] == 19
    assert sample["ua_uncertainty_random"] == pytest.approx(0.040, abs=0.005)
    assert sample["ua_uncertainty_systematic"] == pytest.approx(0.053, abs=0.005)
    assert sample["ua_uncertainty_w_per_k"] == pytest.approx(0.067, abs=0.005)
    # The probe in the sheath: the balance is UA from its first sample.
    assert model.ua == pytest.approx(sample["ua_w_per_k"])
    assert model.losses_learned
