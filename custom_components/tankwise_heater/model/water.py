"""Mains (cold) water temperature by region and month.

Values are monthly averages in °C, approximated from the reference tables used
for domestic hot water sizing in Spain (UNE 94002 / CTE DB-HE4). Each value is
taken as the temperature in the middle of its month and interpolated linearly
between months. They are a starting point only: the temperature can be fixed
by hand with a number entity.
"""

from __future__ import annotations

import calendar
from datetime import date, datetime, timedelta
import math
from typing import Any

REGION_BALEARIC_ISLANDS = "balearic_islands"
REGION_MAINLAND = "mainland"
REGION_CANARY_ISLANDS = "canary_islands"
# There is no default region: it is chosen when TankWise is set up.

# January .. December
MAINS_WATER_TEMPERATURES: dict[str, tuple[float, ...]] = {
    # Palma de Mallorca
    REGION_BALEARIC_ISLANDS: (11, 11, 12, 13, 15, 18, 21, 22, 20, 17, 14, 12),
    # Generic mainland Spain (Madrid reference, conservative for inland areas)
    REGION_MAINLAND: (6, 7, 9, 11, 14, 17, 20, 19, 16, 12, 9, 7),
    # Las Palmas de Gran Canaria
    REGION_CANARY_ISLANDS: (15, 15, 16, 16, 17, 18, 19, 19, 19, 18, 17, 16),
}

REGIONS: tuple[str, ...] = tuple(MAINS_WATER_TEMPERATURES)


def _table(region: str | None) -> tuple[float, ...]:
    return MAINS_WATER_TEMPERATURES.get(
        region or "", MAINS_WATER_TEMPERATURES[REGION_MAINLAND]
    )


def monthly_mains_temperature(region: str | None, month: int) -> float:
    """Return the tabulated temperature (°C) of a region for a month (1-12).

    Unknown regions fall back to the generic mainland table.
    """
    if not 1 <= month <= 12:
        raise ValueError(f"month must be in 1..12, got {month}")
    return float(_table(region)[month - 1])


def _mid_month(year: int, month: int) -> float:
    """Return the ordinal (with fraction) of the middle of a month."""
    days = calendar.monthrange(year, month)[1]
    return date(year, month, 1).toordinal() + (days - 1) / 2


def mains_water_temperature(region: str | None, day: date) -> float:
    """Return the mains water temperature (°C) for a region and day.

    The monthly values are interpolated linearly between the middles of
    consecutive months.
    """
    table = _table(region)
    ordinal = day.toordinal()
    middle = _mid_month(day.year, day.month)
    if ordinal >= middle:
        year, month = (
            (day.year + 1, 1) if day.month == 12 else (day.year, day.month + 1)
        )
        before, after = (day.year, day.month), (year, month)
    else:
        year, month = (
            (day.year - 1, 12) if day.month == 1 else (day.year, day.month - 1)
        )
        before, after = (year, month), (day.year, day.month)
    start = _mid_month(*before)
    end = _mid_month(*after)
    fraction = (ordinal - start) / (end - start)
    low = table[before[1] - 1]
    high = table[after[1] - 1]
    return float(low + (high - low) * fraction)


# ---------------------------------------------------------------------------
# Measured mains water temperature
# ---------------------------------------------------------------------------

# Where the cold water sensor is.
PLACEMENT_CISTERN = "cistern"  # in the cistern (aljibe): the water itself
PLACEMENT_PIPE = "pipe"  # on the inlet pipe: the water only while it flows
PLACEMENTS = (PLACEMENT_CISTERN, PLACEMENT_PIPE)
# Readings outside this range are not cold mains water (sensor error).
MEASURED_MIN = 2.0
MEASURED_MAX = 35.0
# Cistern: a slow mean of the readings (the water changes slowly).
CISTERN_TAU = timedelta(hours=1)
# Pipe: at rest the pipe takes the temperature of the room and of the heat
# rising from the tank, so its readings count only while hot water is drawn
# (the flow rate of the hot water meter above this, L/min) ...
PIPE_FLOW_THRESHOLD = 1.0
# ... and only once the draw has purged the pipe: this many litres drawn
# (default; an option) and the reading steady, moving less than
# ``PIPE_STABLE_BAND`` over ``PIPE_STABLE_WINDOW``. A tap closed before that
# leaves a reading still on its way down: the draw is discarded.
PIPE_MIN_VOLUME_L = 5.0
PIPE_STABLE_BAND = 0.2  # °C
PIPE_STABLE_WINDOW = timedelta(seconds=30)
# The pipe never reads mains water above this (a narrower range than the
# cistern's: a warm reading here is the room, not the water).
PIPE_MEASURED_MAX = 30.0
# The mains temperature is the mean of the last valid draws, so that one odd
# draw does not move it at once; draws older than the maximum age (default;
# an option) are forgotten, and without any the regional table is used again.
PIPE_DRAWS_KEPT = 5
PIPE_MAX_AGE = timedelta(days=7)
# A flow rate not reported for this long is no longer trusted: the draw ends.
PIPE_FLOW_STALE = timedelta(minutes=5)


def _ema(
    previous: float | None, value: float, elapsed: timedelta, tau: timedelta
) -> float:
    if previous is None:
        return value
    alpha = 1.0 - math.exp(-max(elapsed.total_seconds(), 0.0) / tau.total_seconds())
    return previous + alpha * (value - previous)


class MainsSensor:
    """Mains water temperature from a sensor in the cistern or on the pipe.

    In the cistern, ``update`` takes a reading every sample. On the pipe,
    ``flow`` takes every flow rate of the hot water meter and ``reading``
    every reading of the sensor, as they arrive: readings outside a draw are
    ignored.
    """

    def __init__(
        self,
        placement: str = PLACEMENT_CISTERN,
        *,
        min_volume_l: float = PIPE_MIN_VOLUME_L,
        max_age: timedelta = PIPE_MAX_AGE,
    ) -> None:
        """Start without a value."""
        self.placement = placement if placement in PLACEMENTS else PLACEMENT_CISTERN
        self.min_volume_l = min_volume_l
        self.max_age = max_age
        self._value: float | None = None  # cistern: slow mean
        self._last: datetime | None = None
        # Pipe: the last valid draws (end, °C), oldest first.
        self._draws: list[tuple[datetime, float]] = []
        # Pipe, draw in progress: start, last flow rate and its time, litres
        # integrated from the flow rate, meter at the start and now, readings
        # since the last gap and the lowest steady temperature seen.
        self._draw_start: datetime | None = None
        self._flow: float = 0.0
        self._flow_time: datetime | None = None
        self._draw_litres: float = 0.0
        self._meter_start: float | None = None
        self._meter: float | None = None
        self._draw_readings: list[tuple[datetime, float]] = []
        self._draw_min: float | None = None

    # -- value ---------------------------------------------------------

    def temperature_at(self, now: datetime) -> float | None:
        """Return the mains water temperature, or None if it is not known.

        On the pipe: the mean of the last valid draws that are not older
        than the maximum age.
        """
        if self.placement == PLACEMENT_CISTERN:
            return self._value
        recent = [value for end, value in self._draws if now - end <= self.max_age]
        if not recent:
            return None
        return sum(recent) / len(recent)

    @property
    def draws(self) -> tuple[tuple[datetime, float], ...]:
        """Pipe: the valid draws kept (end, °C), oldest first."""
        return tuple(self._draws)

    @property
    def drawing(self) -> bool:
        """Pipe: a draw is in progress."""
        return self._draw_start is not None

    # -- cistern -------------------------------------------------------

    def update(self, now: datetime, reading: float | None) -> None:
        """Cistern: take a reading (None: unavailable)."""
        if self.placement != PLACEMENT_CISTERN:
            return
        if reading is None or not MEASURED_MIN <= reading <= MEASURED_MAX:
            return
        elapsed = now - self._last if self._last is not None else timedelta(0)
        self._last = now
        self._value = _ema(self._value, reading, elapsed, CISTERN_TAU)

    # -- pipe ----------------------------------------------------------

    def flow(
        self, now: datetime, flow: float | None, meter: float | None = None
    ) -> bool:
        """Pipe: take the flow rate of the hot water (L/min; None: unknown).

        ``meter`` is the cumulative volume of the hot water meter (L), when
        there is one: the litres of the draw are then the meter's, otherwise
        the flow rate integrated over time. Returns True when a draw has just
        ended and was valid (there is a new value to save).
        """
        if self.placement != PLACEMENT_PIPE:
            return False
        if self._draw_start is not None and self._stale(now):
            # The flow rate went silent: what it said is not known to hold.
            committed = self._end_draw(self._flow_time or now)
        else:
            committed = False
            if self._draw_start is not None and self._flow_time is not None:
                minutes = (now - self._flow_time).total_seconds() / 60.0
                self._draw_litres += self._flow * max(minutes, 0.0)
        drawing = flow is not None and flow > PIPE_FLOW_THRESHOLD
        if meter is not None:
            self._meter = meter
        if drawing:
            if self._draw_start is None:
                self._draw_start = now
                self._draw_litres = 0.0
                self._meter_start = self._meter
                self._draw_readings = []
                self._draw_min = None
            self._flow = float(flow or 0.0)
            self._flow_time = now
            self._check_steady(now)
            return committed
        if self._draw_start is not None:
            committed = self._end_draw(now)
        return committed

    def reading(
        self, now: datetime, reading: float | None, meter: float | None = None
    ) -> bool:
        """Pipe: take a reading of the sensor (None: unknown or unavailable).

        Ignored outside a draw. A reading that is missing or not credible
        opens a gap: the reading must be steady again after it. Returns True
        when the draw was ended here (flow rate gone silent) and was valid.
        """
        if self.placement != PLACEMENT_PIPE or self._draw_start is None:
            return False
        if self._stale(now):
            return self._end_draw(self._flow_time or now)
        if meter is not None:
            self._meter = meter
        if reading is None or not MEASURED_MIN <= reading <= PIPE_MEASURED_MAX:
            self._draw_readings = []
            return False
        self._draw_readings.append((now, reading))
        self._check_steady(now)
        return False

    def abort(self) -> None:
        """Pipe: drop the draw in progress (maintenance: nothing is learned)."""
        self._draw_start = None
        self._flow_time = None
        self._draw_readings = []
        self._draw_min = None

    def _stale(self, now: datetime) -> bool:
        return self._flow_time is not None and now - self._flow_time > PIPE_FLOW_STALE

    def _draw_volume(self, now: datetime) -> float:
        """Litres drawn so far: the meter's, else the integrated flow rate."""
        if (
            self._meter is not None
            and self._meter_start is not None
            and self._meter >= self._meter_start
        ):
            return self._meter - self._meter_start
        litres = self._draw_litres
        if self._flow_time is not None:
            minutes = (now - self._flow_time).total_seconds() / 60.0
            litres += self._flow * max(minutes, 0.0)
        return litres

    def _check_steady(self, now: datetime) -> None:
        """Keep the reading if the pipe is purged and it is steady now.

        Steady: over the last ``PIPE_STABLE_WINDOW`` (the reading in force
        when the window opens and those after it) it moved less than
        ``PIPE_STABLE_BAND``. A sensor that reports only its changes stays
        at its last reading meanwhile.
        """
        if self._draw_volume(now) < self.min_volume_l:
            return
        opens = now - PIPE_STABLE_WINDOW
        before = [
            index for index, (at, _) in enumerate(self._draw_readings) if at <= opens
        ]
        if not before:
            return  # no reading of this draw is 30 s old yet
        window = [value for _, value in self._draw_readings[before[-1] :]]
        # Readings before the window are of no more use.
        del self._draw_readings[: before[-1]]
        if max(window) - min(window) >= PIPE_STABLE_BAND:
            return
        steady = min(window)
        if self._draw_min is None or steady < self._draw_min:
            self._draw_min = steady

    def _end_draw(self, end: datetime) -> bool:
        """Close the draw; keep its lowest steady temperature, if it had one."""
        value = self._draw_min
        self.abort()
        if value is None:
            return False
        self._draws.append((end, round(value, 2)))
        del self._draws[:-PIPE_DRAWS_KEPT]
        return True

    # -- persistence ---------------------------------------------------

    def as_dict(self) -> dict[str, Any]:
        """Return the state that must survive a restart."""
        if self.placement == PLACEMENT_PIPE:
            return {
                "placement": self.placement,
                "draws": [[end.isoformat(), value] for end, value in self._draws],
            }
        # The cistern's keys are the ones every version has stored ("slow"
        # was the pipe's mean at rest before 0.22, always None here).
        return {
            "placement": self.placement,
            "value": self._value,
            "slow": None,
            "last": self._last.isoformat() if self._last else None,
        }

    @classmethod
    def from_dict(
        cls,
        data: dict[str, Any],
        placement: str,
        *,
        min_volume_l: float = PIPE_MIN_VOLUME_L,
        max_age: timedelta = PIPE_MAX_AGE,
    ) -> MainsSensor:
        """Restore the state; a change of placement starts again.

        A pipe value stored before 0.22 (the coldest reading of a draw of any
        length, or a mean of the readings at rest) is not restored: it was
        not known to be mains water.
        """
        sensor = cls(placement, min_volume_l=min_volume_l, max_age=max_age)
        if data.get("placement") != sensor.placement:
            return sensor
        if sensor.placement == PLACEMENT_PIPE:
            for end, value in data.get("draws") or []:
                sensor._draws.append((datetime.fromisoformat(end), float(value)))
            del sensor._draws[:-PIPE_DRAWS_KEPT]
            return sensor
        value, last = data.get("value"), data.get("last")
        sensor._value = None if value is None else float(value)
        sensor._last = datetime.fromisoformat(last) if last else None
        return sensor
