"""Calibration of the outlet probe against full tanks after cut-offs."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from tankwise_model.outlet_calibration import (
    MAX_AGE,
    MIN_SAMPLES,
    OutletCalibration,
)

T0 = datetime(2026, 12, 1, 10, 37, tzinfo=UTC)  # the cut-off of 1/12
ROOM = 21.0
GAIN = 0.79  # the probe reads 79 % of the water's excess over the room
UA, CAPACITY = 0.8, 0.1163


class _Feed:
    """Minute samples of the meter, the raw outlet and the heater."""

    def __init__(self, calibration: OutletCalibration, start: datetime = T0) -> None:
        self.calibration = calibration
        self.time = start
        self.volume = 1000.0
        self.calibration.observe(self.time, **self._kwargs((), (), False))

    def _kwargs(self, readings, meter, heating):
        return {
            "readings": tuple(readings),
            "meter_readings": tuple(meter),
            "volume": self.volume,
            "heating": heating,
            "ambient": ROOM,
            "ua_w_per_k": UA,
            "heat_capacity_kwh_per_k": CAPACITY,
        }

    def minute(self, liters: int = 0, water: float = 63.0, heating=False) -> None:
        start = self.time
        meter, readings = [], []
        for index in range(1, liters + 1):
            self.volume += 1.0
            meter.append(
                (start + timedelta(seconds=60 * index / (liters + 1)), self.volume)
            )
        if liters:
            reading = ROOM + GAIN * (water - ROOM)
            readings = [
                (start + timedelta(seconds=second), reading)
                for second in range(5, 61, 5)
            ]
        self.time = start + timedelta(minutes=1)
        self.calibration.observe(self.time, **self._kwargs(readings, meter, heating))

    def rest(self, minutes: int, heating: bool = False) -> None:
        for _ in range(minutes):
            self.minute(heating=heating)

    def draw(self, liters: int, per_minute: int = 6, **kwargs) -> None:
        while liters > 0:
            self.minute(min(per_minute, liters), **kwargs)
            liters -= per_minute
        self.rest(5)


def _charge(calibration: OutletCalibration, hours: float = 3.0, day: int = 0) -> _Feed:
    start = T0 + timedelta(days=day)
    calibration.cutoff(start, 64.0)
    feed = _Feed(calibration, start)
    feed.rest(int(hours * 60))
    return feed


def test_long_draw_after_a_cut_off_gives_the_gain() -> None:
    calibration = OutletCalibration()
    feed = _charge(calibration)
    feed.minute(1)  # a hand wash first
    feed.rest(10)
    feed.draw(25)
    [sample] = calibration.samples
    # The tank cooled a little in 3 h: about 63.2 °C.
    assert 62.5 < sample.expected < 64.0
    assert sample.gain == pytest.approx(GAIN, abs=0.02)
    assert not calibration.calibrated  # one sample is not enough


def test_corrected_once_calibrated() -> None:
    calibration = OutletCalibration()
    for day in range(MIN_SAMPLES):
        _charge(calibration, day=day).draw(25)
    assert calibration.calibrated
    assert calibration.gain == pytest.approx(GAIN, abs=0.02)
    raw = ROOM + GAIN * (60.0 - ROOM)
    assert calibration.correct(raw, ROOM) == pytest.approx(60.0, abs=0.7)


def test_heating_before_the_draw_ends_the_charge() -> None:
    calibration = OutletCalibration()
    feed = _charge(calibration)
    feed.rest(30, heating=True)
    feed.rest(10)
    feed.draw(25)
    assert calibration.samples == []


def test_heating_starting_with_the_draw_is_fine() -> None:
    """1/12 14:32: the cold water closed the thermostat 26 s later."""
    calibration = OutletCalibration()
    feed = _charge(calibration)
    feed.minute(6, heating=True)
    feed.draw(20, heating=True)
    assert len(calibration.samples) == 1


def test_too_many_litres_before_or_too_late() -> None:
    calibration = OutletCalibration()
    feed = _charge(calibration)
    for _ in range(3):
        feed.draw(4)  # 12 L in small draws: the hot layer is no longer full
    feed.draw(25)
    assert calibration.samples == []
    late = OutletCalibration()
    _charge(late, hours=MAX_AGE.total_seconds() / 3600 + 1).draw(25)
    assert late.samples == []


def test_short_draw_is_not_a_sample() -> None:
    calibration = OutletCalibration()
    _charge(calibration).draw(8)
    assert calibration.samples == []


def test_implausible_gain_is_rejected() -> None:
    calibration = OutletCalibration()
    feed = _charge(calibration)
    feed.draw(25, water=30.0)  # the readings of a cold tank: gain about 0.2
    assert calibration.samples == []
    assert calibration.last_rejection["reason"] == "implausible"


def test_saved_and_restored() -> None:
    calibration = OutletCalibration()
    for day in range(MIN_SAMPLES):
        _charge(calibration, day=day).draw(25)
    copy = OutletCalibration.from_dict(calibration.as_dict())
    assert copy.as_dict() == calibration.as_dict()
    assert copy.calibrated
    assert copy.report()["gain"] == pytest.approx(calibration.gain, abs=1e-4)


def test_a_draw_already_known_is_not_counted_twice() -> None:
    """A history import seeded with the running calibration meets the same
    draws again: they are not added twice."""
    calibration = OutletCalibration()
    _charge(calibration).draw(25)
    _charge(calibration).draw(25)  # the same draw replayed
    assert len(calibration.samples) == 1


# ---------------------------------------------------------------------------
# Reset when the probe is moved or replaced (0.16.2)
# ---------------------------------------------------------------------------


def _calibrated() -> OutletCalibration:
    calibration = OutletCalibration()
    for day in range(MIN_SAMPLES):
        _charge(calibration, day=day).draw(25)
    assert calibration.calibrated
    return calibration


def test_reset_forgets_the_gain_until_two_new_samples() -> None:
    calibration = _calibrated()
    moved = T0 + timedelta(days=5)
    assert calibration.reset(moved) == MIN_SAMPLES
    assert calibration.samples == []
    assert calibration.gain is None
    assert not calibration.calibrated
    assert not calibration.usable_at(moved + timedelta(hours=1))
    _charge(calibration, day=6).draw(25)
    assert not calibration.calibrated  # one sample is not enough
    _charge(calibration, day=7).draw(25)
    assert calibration.calibrated
    assert calibration.gain == pytest.approx(GAIN, abs=0.02)


def test_draws_before_the_reset_are_not_samples() -> None:
    """A history import replays the old probe's draws: never samples again."""
    calibration = OutletCalibration()
    calibration.reset(T0 + timedelta(days=5))
    for day in range(MIN_SAMPLES):
        _charge(calibration, day=day).draw(25)
    assert calibration.samples == []
    assert not calibration.usable_at(T0 + timedelta(days=6))


def test_immersion_probe_is_calibrated_at_once_with_gain_one() -> None:
    calibration = _calibrated()
    moved = T0 + timedelta(days=5)
    calibration.reset(moved, immersion=True)
    assert calibration.calibrated
    assert calibration.gain == 1.0
    assert calibration.samples == []
    assert not calibration.usable_at(moved - timedelta(minutes=1))
    assert calibration.usable_at(moved)
    assert calibration.correct(55.0, ROOM) == 55.0
    report = calibration.report()
    assert report["immersion"] is True
    assert report["learned_gain"] is None
    assert report["immersion_mismatch"] is False


def test_immersion_probe_keeps_learning_and_warns_off_one() -> None:
    """Samples at 0.79 against an immersion probe: warned, the gain stays 1.0."""
    calibration = OutletCalibration()
    calibration.reset(T0 - timedelta(days=1), immersion=True)
    _charge(calibration).draw(25)
    assert not calibration.immersion_mismatch  # one sample does not warn
    _charge(calibration, day=1).draw(25)
    assert calibration.gain == 1.0
    assert calibration.learned_gain == pytest.approx(GAIN, abs=0.02)
    assert calibration.immersion_mismatch
    assert calibration.report()["immersion_mismatch"] is True


def test_immersion_probe_near_one_does_not_warn() -> None:
    calibration = OutletCalibration()
    calibration.reset(T0 - timedelta(days=1), immersion=True)
    for day in range(3):
        feed = _charge(calibration, day=day)
        # A reading 0.97 of the excess: within the 5 %.
        feed.draw(25, water=ROOM + (63.0 - ROOM) * 0.97 / GAIN)
    assert len(calibration.samples) == 3
    assert calibration.learned_gain == pytest.approx(0.97, abs=0.02)
    assert not calibration.immersion_mismatch


def test_reset_survives_a_restart() -> None:
    calibration = OutletCalibration()
    moved = T0 + timedelta(days=5)
    calibration.reset(moved, immersion=True)
    restored = OutletCalibration.from_dict(calibration.as_dict())
    assert restored.immersion
    assert restored.reset_at == moved
    assert restored.gain == 1.0
    # Saved by 0.16.1: no reset.
    old = OutletCalibration.from_dict({"samples": [], "last_rejection": None})
    assert not old.immersion
    assert old.reset_at is None


def test_merge_keeps_the_reset_and_drops_older_imported_samples() -> None:
    """An import that started before the reset brings the old probe's samples."""
    imported = _calibrated()
    running = OutletCalibration()
    running.reset(T0 + timedelta(days=5))
    _charge(running, day=6).draw(25)
    running.merge(imported)
    assert [sample.time.day for sample in running.samples] == [7]
    assert not running.calibrated
    # Samples after the reset are joined (the same draw only once).
    later = OutletCalibration.from_dict(running.as_dict())
    _charge(later, day=7).draw(25)
    running.merge(later)
    assert len(running.samples) == 2
    assert running.calibrated
