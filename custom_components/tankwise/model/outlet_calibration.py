"""Calibration of the outlet probe against a full tank.

An outlet probe on the brass fitting of the hot water outlet loses heat to
the room: it reads less than the water leaving the tank, more so the hotter
the water. On 1/12 the thermostat cut the heating at 65 °C and the tank
stayed full at about 63 °C, yet during a 25 L draw the outlet never read more
than 54.8 °C (room at 21.3 °C).

After each thermostat cut-off the tank is full at a known temperature. The
first long draw after it (``MIN_LITERS`` or more, with no heating between
the cut-off and the draw, and few litres drawn since) is a calibration
sample: the plateau of the outlet while the hot water flows against the
tank temperature then (the cut-off cooled by the losses since). The probe
is taken to lose a fixed share of its excess over the room:

    reading - T_room = gain · (T_water - T_room)

so ``T_water = T_room + (reading - T_room) / gain``, with ``gain`` the
median of the samples. Until there are ``MIN_SAMPLES`` of them the probe is
not used by the model (draws, stratification, k_use, shortages); the
readings are only collected for the calibration.

When the probe is moved or replaced the calibration is reset: the gain and
its samples are forgotten, and the readings before the reset (of the old
probe or position) are never used again, not even by a history import. An
immersion probe (in direct contact with the water) can be declared at the
reset: it is calibrated at once with a gain of 1.0, and the samples are
still learned only to warn if they stray from it by more than
``IMMERSION_TOLERANCE``.

This module is pure Python and must not import Home Assistant.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
import math
from statistics import median
from typing import Any

MIN_LITERS = 10.0  # a long draw: the pipe's water is long gone
# Litres already drawn since the cut-off before the draw: the hot layer at the
# top is still the full charge up to about this many.
MAX_LITERS_BEFORE = 10.0
MAX_AGE = timedelta(hours=12)  # since the cut-off
# The plateau is looked for in the first litres of the draw (the hot layer).
PLATEAU_LITERS = 15.0
SETTLE = timedelta(seconds=15)  # the pipe's standing water leaves first
FLOW_WINDOW = timedelta(seconds=15)  # a reading this close to a litre flows
DRAW_END = timedelta(minutes=3)
MIN_EXCESS = 15.0  # °C of the tank over the room, to tell a gain
GAIN_RANGE = (0.5, 1.1)
MIN_SAMPLES = 2
MAX_SAMPLES = 10
IMMERSION_GAIN = 1.0
IMMERSION_TOLERANCE = 0.05  # share of the gain


@dataclass(frozen=True, slots=True)
class CalibrationSample:
    """One long draw after a cut-off."""

    time: datetime
    reading: float  # plateau of the outlet (raw)
    expected: float  # tank temperature then
    ambient: float
    gain: float

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON-serialisable representation."""
        return {
            "time": self.time.isoformat(),
            "reading": round(self.reading, 2),
            "expected": round(self.expected, 2),
            "ambient": round(self.ambient, 1),
            "gain": round(self.gain, 4),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> CalibrationSample:
        """Rebuild a sample from :meth:`as_dict` output."""
        return cls(
            time=datetime.fromisoformat(data["time"]),
            reading=float(data["reading"]),
            expected=float(data["expected"]),
            ambient=float(data["ambient"]),
            gain=float(data["gain"]),
        )


@dataclass(slots=True)
class _Charge:
    """The full charge since the last cut-off, waiting for a long draw."""

    time: datetime
    temperature: float
    liters_before: float = 0.0


@dataclass(slots=True)
class _Draw:
    start: datetime  # first litre
    last_litre: datetime
    expected: float
    ambient: float
    liters: float = 0.0
    litres: list[datetime] = field(default_factory=list)
    readings: list[tuple[datetime, float]] = field(default_factory=list)


class OutletCalibration:
    """Learn the gain of the outlet probe from long draws after cut-offs."""

    def __init__(self) -> None:
        """Start uncalibrated."""
        self.samples: list[CalibrationSample] = []
        self.last_rejection: dict[str, Any] | None = None
        self.last_reading: tuple[datetime, float] | None = None  # raw
        # Set by a reset: an immersion probe, and since when the probe is
        # this one (the readings before belong to another probe or place).
        self.immersion = False
        self.reset_at: datetime | None = None
        # Runtime
        self._charge: _Charge | None = None
        self._draw: _Draw | None = None
        self._volume: float | None = None

    # ------------------------------------------------------------------
    # Correction
    # ------------------------------------------------------------------

    @property
    def calibrated(self) -> bool:
        """Return True once the probe can be trusted (corrected)."""
        return self.immersion or len(self.samples) >= MIN_SAMPLES

    def usable_at(self, moment: datetime) -> bool:
        """Return True if a reading taken then can be used (corrected)."""
        return self.calibrated and (self.reset_at is None or moment >= self.reset_at)

    @property
    def learned_gain(self) -> float | None:
        """Median gain of the samples (None: no samples)."""
        if not self.samples:
            return None
        return median(sample.gain for sample in self.samples)

    @property
    def gain(self) -> float | None:
        """Share of its excess over the room the probe reads (None: unknown)."""
        if self.immersion:
            return IMMERSION_GAIN
        return self.learned_gain

    @property
    def immersion_mismatch(self) -> bool:
        """An immersion probe whose samples stray from a gain of 1.0."""
        learned = self.learned_gain
        return (
            self.immersion
            and len(self.samples) >= MIN_SAMPLES
            and learned is not None
            and abs(learned - IMMERSION_GAIN) > IMMERSION_TOLERANCE * IMMERSION_GAIN
        )

    def correct(self, reading: float, ambient: float) -> float:
        """Return the water temperature for a raw reading (calibrated only)."""
        gain = self.gain
        if gain is None or not self.calibrated:
            return reading
        return ambient + (reading - ambient) / gain

    def reset(self, now: datetime, *, immersion: bool = False) -> int:
        """The probe was moved or replaced: forget the gain and its samples.

        ``immersion``: the probe is in direct contact with the water; it is
        calibrated at once with a gain of 1.0. Returns how many samples were
        forgotten.
        """
        count = len(self.samples)
        self.samples = []
        self.last_rejection = None
        self.immersion = immersion
        self.reset_at = now
        self._charge = None
        self._draw = None
        return count

    def merge(self, other: OutletCalibration) -> None:
        """Take the samples of a history import (this one's reset wins)."""
        known = list(self.samples)
        for sample in other.samples:
            if self.reset_at is not None and sample.time < self.reset_at:
                continue  # another probe, or the probe elsewhere
            if not any(abs(item.time - sample.time) < DRAW_END for item in known):
                known.append(sample)
        self.samples = sorted(known, key=lambda sample: sample.time)[-MAX_SAMPLES:]

    # ------------------------------------------------------------------
    # Learning
    # ------------------------------------------------------------------

    def abandon(self) -> None:
        """The litres cannot be trusted now (meter not valid): wait for the
        next cut-off."""
        self._charge = None
        self._draw = None

    def cutoff(self, now: datetime, temperature: float) -> None:
        """The thermostat cut the heating: the tank is full at ``temperature``."""
        self._charge = _Charge(now, temperature)
        self._draw = None

    def observe(
        self,
        now: datetime,
        *,
        readings: tuple[tuple[datetime, float], ...],
        meter_readings: tuple[tuple[datetime, float], ...],
        volume: float | None,
        heating: bool,
        ambient: float,
        ua_w_per_k: float,
        heat_capacity_kwh_per_k: float,
    ) -> None:
        """Take one sample: raw outlet readings, meter litres, heating."""
        if readings:
            self.last_reading = max(readings)
        litres = self._new_litres(now, meter_readings, volume)
        draw = self._draw
        if draw is not None and not litres and now - draw.last_litre > DRAW_END:
            self._finish(draw)
            draw = self._draw = None
        charge = self._charge
        if charge is None:
            return
        if now - charge.time > MAX_AGE:
            self._charge = None
            return
        if draw is None:
            if not litres:
                if heating:
                    # Heated again before a long draw: the charge is no
                    # longer the cut-off (the next cut-off starts another).
                    self._charge = None
                return
            # Litres in this sample: the water flowed first. The cold water
            # entering often closes the thermostat seconds later (1/12 14:32:
            # 26 s); that heating does not reach the top for minutes.
            hours = (litres[0] - charge.time).total_seconds() / 3600
            expected = ambient + (charge.temperature - ambient) * math.exp(
                -ua_w_per_k * hours / (heat_capacity_kwh_per_k * 1000)
            )
            draw = self._draw = _Draw(litres[0], litres[0], expected, ambient)
        for moment in litres:
            draw.litres.append(moment)
            draw.liters += 1.0
            draw.last_litre = moment
        if draw.liters <= PLATEAU_LITERS:
            for moment, value in readings:
                if moment >= draw.start + SETTLE and any(
                    abs(moment - item) <= FLOW_WINDOW for item in draw.litres
                ):
                    draw.readings.append((moment, value))

    def _new_litres(
        self,
        now: datetime,
        meter_readings: tuple[tuple[datetime, float], ...],
        volume: float | None,
    ) -> list[datetime]:
        """Times of the litres counted since the last sample (one per litre)."""
        if volume is None:
            return []
        previous, self._volume = self._volume, volume
        if previous is None or volume <= previous or volume - previous > 100:
            return []
        times: list[datetime] = []
        last = previous
        for moment, value in sorted(meter_readings):
            while value > last and len(times) < volume - previous:
                times.append(moment)
                last += 1.0
        while len(times) < int(volume - previous):
            times.append(now)
        return times

    def _finish(self, draw: _Draw) -> None:
        """A draw ended: a sample if it was long enough, else count its litres."""
        charge = self._charge
        if charge is None:
            return
        if draw.liters < MIN_LITERS:
            charge.liters_before += draw.liters
            if charge.liters_before > MAX_LITERS_BEFORE:
                self._charge = None
            return
        self._charge = None  # one sample per charge
        if self.reset_at is not None and draw.start < self.reset_at:
            return  # another probe, or the probe elsewhere
        reason = None
        values = [value for _, value in sorted(draw.readings)]
        if charge.liters_before > MAX_LITERS_BEFORE:
            reason = "drawn_before"
        elif len(values) < 3:
            reason = "no_readings"
        elif draw.expected - draw.ambient < MIN_EXCESS:
            reason = "low_excess"
        plateau = (
            max(
                sorted(values[index : index + 3])[1] for index in range(len(values) - 2)
            )
            if len(values) >= 3
            else None
        )
        gain = (
            (plateau - draw.ambient) / (draw.expected - draw.ambient)
            if plateau is not None and draw.expected > draw.ambient
            else None
        )
        if reason is None and (
            gain is None or not GAIN_RANGE[0] <= gain <= GAIN_RANGE[1]
        ):
            reason = "implausible"
        details = {
            "time": draw.start.isoformat(),
            "liters": draw.liters,
            "reading": None if plateau is None else round(plateau, 2),
            "expected": round(draw.expected, 2),
            "ambient": round(draw.ambient, 1),
            "gain": None if gain is None else round(gain, 4),
        }
        if reason is not None:
            self.last_rejection = {"reason": reason, **details}
            return
        assert plateau is not None and gain is not None
        if any(abs(sample.time - draw.start) < DRAW_END for sample in self.samples):
            return  # already known (a history import seeded with it)
        self.samples.append(
            CalibrationSample(draw.start, plateau, draw.expected, draw.ambient, gain)
        )
        del self.samples[:-MAX_SAMPLES]

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def as_dict(self) -> dict[str, Any]:
        """Return the state that must survive a restart."""
        return {
            "samples": [sample.as_dict() for sample in self.samples],
            "last_rejection": self.last_rejection,
            "immersion": self.immersion,
            "reset_at": None if self.reset_at is None else self.reset_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> OutletCalibration:
        """Restore the state saved with :meth:`as_dict`."""
        calibration = cls()
        calibration.samples = [
            CalibrationSample.from_dict(item) for item in data.get("samples", [])
        ][-MAX_SAMPLES:]
        last = data.get("last_rejection")
        calibration.last_rejection = dict(last) if isinstance(last, dict) else None
        calibration.immersion = bool(data.get("immersion", False))
        reset_at = data.get("reset_at")
        calibration.reset_at = datetime.fromisoformat(reset_at) if reset_at else None
        return calibration

    def report(self) -> dict[str, Any]:
        """What is published: the gain, the samples and the last rejection."""
        gain = self.gain
        learned = self.learned_gain
        return {
            "calibrated": self.calibrated,
            "gain": None if gain is None else round(gain, 4),
            "immersion": self.immersion,
            "reset_at": None if self.reset_at is None else self.reset_at.isoformat(),
            # With an immersion probe: what the samples say, and a warning
            # when they stray from 1.0 by more than the tolerance.
            "learned_gain": None if learned is None else round(learned, 4),
            "immersion_mismatch": self.immersion_mismatch,
            "immersion_tolerance": IMMERSION_TOLERANCE if self.immersion else None,
            "samples": [sample.as_dict() for sample in self.samples],
            "samples_needed": MIN_SAMPLES,
            "last_rejection": self.last_rejection,
            "raw_reading": None
            if self.last_reading is None
            else round(self.last_reading[1], 2),
        }
