"""Solar forecast corrected with the real production, and its deviations."""

from __future__ import annotations

from datetime import datetime, timedelta
import itertools
from zoneinfo import ZoneInfo

import pytest
from tankwise_model.forecast_correction import (
    FACTOR_MAX,
    FACTOR_MIN,
    MIN_REPLAN_INTERVAL,
    ForecastCorrection,
)

TZ = ZoneInfo("Europe/Berlin")
NOON = datetime(2026, 12, 21, 12, 0, tzinfo=TZ)
MINUTE = timedelta(minutes=1)
THRESHOLD = {"threshold": 0.3, "duration": timedelta(minutes=15)}


def _feed(
    correction: ForecastCorrection,
    start: datetime,
    minutes: int,
    production_w: float | None,
    forecast_kwh: float | None = 1.25,
) -> datetime:
    """One sample a minute; return the time of the last one."""
    now = start
    for step in range(minutes):
        now = start + step * MINUTE
        correction.observe(now, production_w, forecast_kwh)
    return now


def _forecast() -> dict[datetime, float]:
    """1.25 kWh every hour from 09:00 to 16:00, today and tomorrow."""
    day = NOON.replace(hour=0)
    return {
        day + timedelta(days=offset, hours=hour): 1.25
        for offset in (0, 1)
        for hour in range(9, 16)
    }


def test_without_the_sensor_nothing_changes() -> None:
    correction = ForecastCorrection(TZ)
    now = _feed(correction, NOON, 90, None)
    assert correction.factor == 1.0
    assert not correction.active
    assert correction.apply(_forecast(), now) == _forecast()
    assert not correction.deviated(now, **THRESHOLD)
    assert correction.deviation is None


def test_without_a_forecast_nothing_changes() -> None:
    correction = ForecastCorrection(TZ)
    _feed(correction, NOON, 90, 2780.0, None)
    assert correction.factor == 1.0


def test_more_sun_than_forecast_raises_the_factor() -> None:
    """21/12: 2780 W of panels against a forecast of 1250 W for the hour."""
    correction = ForecastCorrection(TZ)
    now = _feed(correction, NOON, 14, 2780.0)
    assert correction.factor == 1.0  # a quarter of an hour is needed
    now = _feed(correction, now + MINUTE, 46, 2780.0)
    # 2780 / 1250 is 2.2: held at the limit.
    assert correction.factor == pytest.approx(FACTOR_MAX, abs=0.02)
    corrected = correction.apply(_forecast(), now)
    today = NOON.replace(hour=0)
    # The hour in progress and the rest of today; not the past, not tomorrow.
    assert corrected[today.replace(hour=11)] == 1.25
    assert corrected[today.replace(hour=12)] == pytest.approx(2.5, abs=0.03)
    assert corrected[today.replace(hour=15)] == pytest.approx(2.5, abs=0.03)
    assert corrected[today.replace(hour=12) + timedelta(days=1)] == 1.25


def test_less_sun_than_forecast_lowers_the_factor() -> None:
    correction = ForecastCorrection(TZ)
    now = _feed(correction, NOON, 60, 875.0)  # 70 % of the forecast
    assert correction.factor == pytest.approx(0.7, abs=0.02)
    now = _feed(correction, now + MINUTE, 90, 100.0)  # a covered sky
    assert correction.factor == pytest.approx(FACTOR_MIN, abs=0.02)
    assert correction.apply(_forecast(), now)[NOON.replace(hour=15)] < 0.65


def test_the_factor_is_smoothed() -> None:
    correction = ForecastCorrection(TZ)
    now = _feed(correction, NOON, 16, 2500.0)
    first = correction.factor
    assert 1.0 < first < 1.5  # it does not jump to 2 with the first ratio
    _feed(correction, now + MINUTE, 5, 2500.0)
    assert first < correction.factor < 2.0


def test_a_new_day_starts_at_one() -> None:
    correction = ForecastCorrection(TZ)
    _feed(correction, NOON, 60, 2780.0)
    assert correction.factor > 1.9
    correction.observe(NOON + timedelta(days=1, hours=-3), 0.0, 0.0)
    assert correction.factor == 1.0


def test_the_sensor_lost_goes_back_to_one() -> None:
    correction = ForecastCorrection(TZ)
    now = _feed(correction, NOON, 60, 2780.0)
    _feed(correction, now + MINUTE, 70, None)
    assert correction.factor == 1.0


def test_a_sustained_deviation_asks_for_a_new_plan() -> None:
    correction = ForecastCorrection(TZ)
    asked: list[datetime] = []
    for step in range(180):
        now = NOON + step * MINUTE
        correction.observe(now, 2780.0, 1.25)
        if correction.deviated(now, **THRESHOLD):
            if not asked:
                # Measured against the plan in force: the plain forecast.
                assert correction.deviation == pytest.approx(1.224, abs=0.01)
            asked.append(now)
            correction.planned()  # the new plan counts on the factor of now
    # After a quarter of an hour, as soon as the factor has something to
    # say. The factor was still on its way up, so once more half an hour
    # later; from then on the plan counts on twice the forecast, 2780 W is
    # within 30 % of it and nothing more is asked for.
    assert [(moment - NOON) // MINUTE for moment in asked] == [15, 45]
    assert asked[1] - asked[0] >= MIN_REPLAN_INTERVAL
    assert correction.planned_factor > 1.9
    assert abs(correction.deviation) < 0.3


def test_two_plans_for_this_reason_are_half_an_hour_apart() -> None:
    correction = ForecastCorrection(TZ)
    asked: list[datetime] = []
    for step in range(120):
        now = NOON + step * MINUTE
        # Twice the forecast for forty minutes, then a third of it.
        correction.observe(now, 2500.0 if step < 40 else 400.0, 1.25)
        if correction.deviated(now, **THRESHOLD):
            asked.append(now)
            correction.planned()
    assert len(asked) >= 2
    gaps = [later - earlier for earlier, later in itertools.pairwise(asked)]
    assert min(gaps) >= MIN_REPLAN_INTERVAL


def test_a_production_in_and_out_of_the_threshold_asks_for_nothing() -> None:
    correction = ForecastCorrection(TZ)
    asked = 0
    for step in range(180):
        now = NOON + step * MINUTE
        # Ten minutes 45 % over the forecast, five minutes at it.
        watts = 1810.0 if step % 15 < 10 else 1250.0
        correction.observe(now, watts, 1.25)
        asked += correction.deviated(now, **THRESHOLD)
    assert asked == 0
    assert correction.factor > 1.1  # the factor still follows the sun


def test_a_production_far_below_asks_for_a_new_plan_too() -> None:
    correction = ForecastCorrection(TZ)
    asked = 0
    for step in range(45):
        now = NOON + step * MINUTE
        correction.observe(now, 500.0, 1.25)
        asked += correction.deviated(now, **THRESHOLD)
    assert asked == 1
    assert correction.deviation == pytest.approx(-0.6, abs=0.01)


def test_no_deviation_with_the_threshold_at_zero_or_without_sun() -> None:
    correction = ForecastCorrection(TZ)
    asked = 0
    for step in range(60):
        now = NOON + step * MINUTE
        correction.observe(now, 2780.0, 1.25)
        asked += correction.deviated(now, threshold=0.0, duration=timedelta(minutes=15))
    assert asked == 0
    # Dusk: 60 W against a forecast of 20 W is three times it, and nothing.
    night = ForecastCorrection(TZ)
    for step in range(60):
        now = NOON.replace(hour=17) + step * MINUTE
        night.observe(now, 60.0, 0.02)
        asked += night.deviated(now, **THRESHOLD)
    assert asked == 0
