"""Calibration of the outlet probe on the real history since 28/11 (opt-in).

Skipped unless a history export with the hot water meter and the outlet
probe is in ``tests/fixtures/history_*`` (an anonymised export is included).
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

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
TANK_SINCE = datetime(2026, 11, 28, 22, 24, 17, tzinfo=UTC)
METER_INVALID = [
    (
        datetime(2026, 11, 28, 21, 0, tzinfo=UTC),
        datetime(2026, 11, 29, 13, 22, tzinfo=UTC),
    )
]


@pytest.fixture(scope="module")
def model() -> TankModel:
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
    replay(
        history.series,
        params_at,
        model=tank,
        active_modes=("Auto", "Manual"),
        tank_since=TANK_SINCE,
        meter_invalid=METER_INVALID,
    )
    return tank


def test_outlet_gain_from_the_long_draws_after_cut_offs(model: TankModel) -> None:
    """29/11 16:25 (55.6 °C read, tank 64.5) and 1/12 14:32 (54.8, 64.0)."""
    calibration = model.outlet_calibration
    times = [sample.time.astimezone(UTC) for sample in calibration.samples]
    assert any(
        abs((t - datetime(2026, 11, 29, 15, 25, 50, tzinfo=UTC)).total_seconds()) < 120
        for t in times
    )
    assert any(
        abs((t - datetime(2026, 12, 1, 13, 32, 26, tzinfo=UTC)).total_seconds()) < 120
        for t in times
    )
    assert calibration.calibrated
    assert calibration.gain == pytest.approx(0.787, abs=0.02)
    # A raw 52.5 °C with the room at 21.6 °C is water at about 61 °C.
    assert calibration.correct(52.5, 21.6) == pytest.approx(60.9, abs=0.5)


def test_no_suspect_meter_from_the_night_heating(model: TankModel) -> None:
    """30/11 04:56: the outlet warmed by conduction during the heating."""
    assert [
        check.result for check in model.meter_check.checks if check.kind == "outlet"
    ] == []
    assert not model.meter_check.suspect


def test_corrected_outlet_sees_the_hot_layer(model: TankModel) -> None:
    """With the raw readings the outlet margin was -3.8 °C on 1/12."""
    margins = model.outlet_stratification_samples
    assert margins and all(margin > 0 for margin in margins)
