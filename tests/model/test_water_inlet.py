"""Cold water sensor on the inlet pipe: only purged, steady draws count."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from tankwise_model.water import (
    PIPE_DRAWS_KEPT,
    PLACEMENT_CISTERN,
    PLACEMENT_PIPE,
    MainsSensor,
)

START = datetime(2026, 12, 15, 21, 0, tzinfo=ZoneInfo("Europe/Berlin"))
REST = 21.2  # the pipe at rest: the room and the heat rising from the tank


def _cooling(mains: float, tau: float = 12.0) -> Callable[[float], float]:
    """Reading of the pipe ``seconds`` into a draw: it falls towards the mains."""
    return lambda seconds: mains + (REST - mains) * 0.5 ** (seconds / tau)


def _draw(
    sensor: MainsSensor,
    start: datetime,
    seconds: int,
    reading: Callable[[float], float | None],
    *,
    flow: float = 9.3,
    meter: float | None = None,
    step: int = 2,
) -> bool:
    """A tap open for ``seconds``: flow rate and reading every ``step`` s.

    Returns True if the draw was kept as valid.
    """
    kept = False
    for elapsed in range(0, seconds, step):
        now = start + timedelta(seconds=elapsed)
        litres = None if meter is None else meter + flow * elapsed / 60
        kept |= sensor.flow(now, flow, litres)
        value = reading(elapsed)
        kept |= sensor.reading(now, None if value is None else round(value, 1), litres)
    end = start + timedelta(seconds=seconds)
    kept |= sensor.flow(
        end, 0.0, None if meter is None else meter + flow * seconds / 60
    )
    return kept


def test_readings_at_rest_are_ignored() -> None:
    """Without a draw the pipe reads the room: never the mains water."""
    sensor = MainsSensor(PLACEMENT_PIPE)
    for minute in range(24 * 60):
        now = START + timedelta(minutes=minute)
        sensor.flow(now, 0.0)
        assert not sensor.reading(now, 19.0)
    assert sensor.temperature_at(START + timedelta(days=1)) is None
    assert sensor.draws == ()


def test_short_draw_is_discarded() -> None:
    """The basin tap of 15/12: 9.3 L/min for 26 s, the reading still falling."""
    sensor = MainsSensor(PLACEMENT_PIPE)
    # 21.2 °C down to 17.1 °C in 26 s, on its way to 13 °C.
    assert not _draw(sensor, START, 26, _cooling(13.0, tau=26.0), meter=1000.0)
    assert sensor.temperature_at(START + timedelta(minutes=1)) is None


def test_long_draw_gives_its_lowest_steady_reading() -> None:
    sensor = MainsSensor(PLACEMENT_PIPE)
    assert _draw(sensor, START, 240, _cooling(13.0))
    [(end, value)] = sensor.draws
    assert end == START + timedelta(seconds=240)
    assert value == pytest.approx(13.0, abs=0.1)
    assert sensor.temperature_at(end) == value


def test_steady_but_not_purged_is_discarded() -> None:
    """A trickle: the reading is steady, but the pipe was not purged."""
    sensor = MainsSensor(PLACEMENT_PIPE)
    # 1.5 L/min for 3 minutes: 4.5 L, below the 5 L default.
    assert not _draw(sensor, START, 180, lambda _s: 19.0, flow=1.5)
    # With a 4 L minimum the same draw counts.
    sensor = MainsSensor(PLACEMENT_PIPE, min_volume_l=4.0)
    assert _draw(sensor, START, 180, lambda _s: 19.0, flow=1.5)


def test_volume_is_the_meters_when_there_is_one() -> None:
    """The flow rate says 9 L, the meter only 3 L: the meter is believed."""
    sensor = MainsSensor(PLACEMENT_PIPE)
    kept = False
    for elapsed in range(0, 60, 2):
        now = START + timedelta(seconds=elapsed)
        kept |= sensor.flow(now, 9.0, 500.0 + 3.0 * elapsed / 60)
        kept |= sensor.reading(now, 13.0)
    kept |= sensor.flow(START + timedelta(seconds=60), 0.0, 503.0)
    assert not kept


def test_flow_below_the_threshold_is_not_a_draw() -> None:
    sensor = MainsSensor(PLACEMENT_PIPE, min_volume_l=1.0)
    assert not _draw(sensor, START, 600, lambda _s: 19.0, flow=0.8)
    assert not sensor.drawing


def test_readings_out_of_range_and_unavailable_are_dropped() -> None:
    sensor = MainsSensor(PLACEMENT_PIPE)
    # A sensor error (85 °C, -127 °C) or water that is not cold: never kept.
    for wrong in (85.0, -127.0, 31.0, 1.5):
        assert not _draw(sensor, START, 240, lambda _s, wrong=wrong: wrong)

    # Unavailable in the middle of the draw: steady again only 30 s later.
    def gap(seconds: float) -> float | None:
        if seconds < 100:
            return _cooling(13.0)(seconds)
        return None if seconds < 110 else 14.0

    sensor = MainsSensor(PLACEMENT_PIPE)
    kept = False
    for elapsed in range(0, 130, 2):
        now = START + timedelta(seconds=elapsed)
        kept |= sensor.flow(now, 9.3)
        kept |= sensor.reading(now, gap(elapsed))
    # 20 s after the gap: the 14.0 °C is not yet known to be steady, but the
    # 13 °C before the gap was.
    kept |= sensor.flow(START + timedelta(seconds=130), 0.0)
    assert kept
    assert sensor.draws[0][1] == pytest.approx(13.0, abs=0.1)
    # Unavailable from the start to the end: nothing.
    sensor = MainsSensor(PLACEMENT_PIPE)
    assert not _draw(sensor, START, 240, lambda _s: None)


def test_flow_unavailable_ends_the_draw() -> None:
    sensor = MainsSensor(PLACEMENT_PIPE)
    for elapsed in range(0, 20, 2):
        now = START + timedelta(seconds=elapsed)
        sensor.flow(now, 9.3)
        sensor.reading(now, 13.0)
    assert sensor.drawing
    assert not sensor.flow(START + timedelta(seconds=20), None)
    assert not sensor.drawing
    # The readings after it are at rest again.
    assert not sensor.reading(START + timedelta(seconds=120), 13.0)
    assert sensor.draws == ()


def test_silent_flow_rate_is_not_trusted() -> None:
    """The flow sensor stops reporting mid-draw: the pipe warming is not kept."""
    sensor = MainsSensor(PLACEMENT_PIPE)
    sensor.flow(START, 9.3)
    sensor.reading(START, 20.0)
    # Ten minutes later the pipe is at rest, steady at the room temperature.
    for minute in range(10, 20):
        assert not sensor.reading(START + timedelta(minutes=minute), 19.5)
    assert not sensor.drawing
    assert sensor.draws == ()


def test_sensor_that_reports_only_changes() -> None:
    """No report for 40 s at 13.1 °C: the last reading held all that time."""
    sensor = MainsSensor(PLACEMENT_PIPE)
    readings = {0: 21.0, 5: 17.0, 10: 14.5, 15: 13.4, 20: 13.1}
    for elapsed in range(0, 62, 2):
        now = START + timedelta(seconds=elapsed)
        sensor.flow(now, 9.3)
        if elapsed in readings:
            sensor.reading(now, readings[elapsed])
    assert sensor.flow(START + timedelta(seconds=62), 0.0)
    assert sensor.draws[0][1] == 13.1


def test_mean_of_the_last_valid_draws() -> None:
    """One odd draw does not move the value at once."""
    sensor = MainsSensor(PLACEMENT_PIPE)
    moment = START
    for _ in range(4):
        assert _draw(sensor, moment, 120, lambda _s: 13.0)
        moment += timedelta(hours=6)
    assert sensor.temperature_at(moment) == pytest.approx(13.0)
    assert _draw(sensor, moment, 120, lambda _s: 18.0)
    assert sensor.temperature_at(moment) == pytest.approx(14.0)
    # Only the last ones are kept.
    for _ in range(PIPE_DRAWS_KEPT):
        moment += timedelta(hours=6)
        assert _draw(sensor, moment, 120, lambda _s: 12.0)
    assert len(sensor.draws) == PIPE_DRAWS_KEPT
    assert sensor.temperature_at(moment) == pytest.approx(12.0)


def test_old_draws_expire() -> None:
    """Without a valid draw in 7 days the table is used again (None)."""
    sensor = MainsSensor(PLACEMENT_PIPE)
    assert _draw(sensor, START, 120, lambda _s: 13.0)
    later = START + timedelta(days=3)
    assert _draw(sensor, later, 120, lambda _s: 15.0)
    assert sensor.temperature_at(START + timedelta(days=6)) == pytest.approx(14.0)
    # The first draw is now too old: only the second one counts.
    assert sensor.temperature_at(START + timedelta(days=8)) == pytest.approx(15.0)
    assert sensor.temperature_at(START + timedelta(days=11)) is None
    longer = MainsSensor.from_dict(
        sensor.as_dict(), PLACEMENT_PIPE, max_age=timedelta(days=30)
    )
    assert longer.temperature_at(START + timedelta(days=11)) == pytest.approx(14.0)


def test_kept_across_a_restart() -> None:
    sensor = MainsSensor(PLACEMENT_PIPE)
    assert _draw(sensor, START, 120, lambda _s: 13.0)
    moment = START + timedelta(hours=1)
    copy = MainsSensor.from_dict(sensor.as_dict(), PLACEMENT_PIPE)
    assert copy.draws == sensor.draws
    assert copy.temperature_at(moment) == pytest.approx(13.0)
    # A change of placement starts again.
    cistern = MainsSensor.from_dict(sensor.as_dict(), PLACEMENT_CISTERN)
    assert cistern.temperature_at(moment) is None


def test_value_stored_by_an_older_version_is_not_restored() -> None:
    """Before 0.22 the pipe kept the coldest reading of any draw, or a mean of
    the readings at rest: neither is known to be mains water."""
    stored = {
        "placement": "pipe",
        "value": 17.1,
        "slow": 19.6,
        "last": "2026-12-15T22:10:00+01:00",
    }
    sensor = MainsSensor.from_dict(stored, PLACEMENT_PIPE)
    assert sensor.temperature_at(START) is None
    # The cistern's mean is kept as it was.
    stored["placement"] = "cistern"
    assert (
        MainsSensor.from_dict(stored, PLACEMENT_CISTERN).temperature_at(START) == 17.1
    )
