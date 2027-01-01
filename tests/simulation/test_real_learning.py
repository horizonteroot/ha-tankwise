"""k_use and heat losses on the real readings of 29/11-1/12 (opt-in).

Skipped unless an excerpt of the Home Assistant history is present in
``tests/fixtures/history_*_excerpt/excerpt.json`` (an anonymised export is
included). The synthetic tests in ``tests/model`` reproduce the same cases.
"""

from __future__ import annotations

from datetime import datetime, timedelta
import json
from pathlib import Path
from typing import Any

import pytest

from custom_components.tankwise_heater.model.tank import (
    TankModel,
    TankParams,
    TankSample,
)

FIXTURES = Path(__file__).parents[1] / "fixtures"
EXCERPTS = sorted(FIXTURES.glob("history_*_excerpt/excerpt.json"))
pytestmark = pytest.mark.skipif(not EXCERPTS, reason="no history excerpt")


@pytest.fixture(scope="module")
def excerpt() -> dict[str, Any]:
    return json.loads(EXCERPTS[-1].read_text(encoding="utf-8"))


def _params(data: dict[str, Any], ambient: float = 22.0) -> TankParams:
    return TankParams(
        volume_l=data["volume_l"],
        mains_temperature=data["mains"],
        cutoff_temperature=data["cutoff"],
        comfort_min_temperature=data["comfort"],
        shower_temperature=data["shower"],
        ambient_temperature=ambient,
        probe_at_top=False,
    )


def _points(rows: list[list[Any]]) -> list[tuple[datetime, float]]:
    return [(datetime.fromisoformat(moment), float(value)) for moment, value in rows]


def _last(points: list[tuple[datetime, float]], moment: datetime) -> float | None:
    values = [value for when, value in points if when <= moment]
    return values[-1] if values else None


def _replay_draw(data: dict[str, Any], draw: dict[str, Any]) -> TankModel:
    """Minute samples with the outlet and meter readings in between."""
    params = _params(data)
    probe, meter = _points(draw["probe"]), _points(draw["meter"])
    outlet = _points(draw["outlet"])
    model = TankModel()
    moment = datetime.fromisoformat(draw["start"])
    end = datetime.fromisoformat(draw["end"])
    previous = moment - timedelta(minutes=1)
    while moment <= end:
        model.update(
            TankSample(
                timestamp=moment,
                temperature=_last(probe, moment) or probe[0][1],
                power=0.0,
                energy=3430.0,
                hot_water_volume=_last(meter, moment),
                meter_configured=True,
                outlet_configured=True,
                outlet_readings=tuple(
                    item for item in outlet if previous < item[0] <= moment
                ),
                meter_readings=tuple(
                    item for item in meter if previous < item[0] <= moment
                ),
            ),
            params,
        )
        previous, moment = moment, moment + timedelta(minutes=1)
    return model


def test_small_draws_with_the_pipe_water_teach_no_k_use(excerpt) -> None:
    """30/11 10:10 (18 L) and 1/12 06:18 (6 L) gave k_use 0.5 in 0.15.0."""
    for draw in excerpt["draws"]:
        model = _replay_draw(excerpt, draw)
        assert model.consumptions, draw["name"]  # the draw was seen
        assert model.outlet_usable_samples == [], draw["name"]


def _replay_night(data: dict[str, Any], night: dict[str, Any]) -> TankModel:
    """5-minute means of the probe, then the heating starts (ends the window)."""
    params = _params(data, night["ambient"])
    model = TankModel()
    start = datetime.fromisoformat(night["start"])
    step = timedelta(minutes=night["step_minutes"])
    energy = 3431.855
    values = night["probe_means"]
    for index in range(len(values) + 3):
        heating = index >= len(values)
        energy += 1.5 * step.total_seconds() / 3600 if heating else 0.0
        model.update(
            TankSample(
                timestamp=start + step * index,
                temperature=values[min(index, len(values) - 1)],
                power=1500.0 if heating else 0.0,
                energy=energy,
                ambient_temperature=night["ambient"],
            ),
            params,
        )
    return model


def test_nights_after_a_shower_are_not_loss_windows(excerpt) -> None:
    """The sheath probe rose all night: stratification, not heat losses."""
    for night in excerpt["nights"]:
        model = _replay_night(excerpt, night)
        assert model.as_dict()["loss_windows"] == 0, night["name"]
        last = model.last_loss_rejection
        assert last is not None and last["reason"] == "rising", night["name"]
        assert last["slope_k_per_h"] > 0
