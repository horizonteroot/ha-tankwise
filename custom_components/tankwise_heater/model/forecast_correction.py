"""Correction of the solar forecast with the production really seen today.

A forecast is often far off on a given day: on a clear winter day the panels
give twice what it said, and the plan buys grid energy in hours that end up
with surplus. With a sensor of the real production the forecast of the rest
of the day is scaled by

    factor = real energy / forecast energy

over the last hour, smoothed and kept between 0.5 and 2. It applies to the
hours of today that are still to come; tomorrow keeps its forecast. Without
the sensor the factor is 1 and nothing changes.

The same samples tell when the plan in force no longer fits: when the real
production stays further than a threshold from what the plan counted on
(the forecast times the factor it was made with) for some time, a new plan
is asked for, at most once every :data:`MIN_REPLAN_INTERVAL`.

This module is pure Python and must not import Home Assistant.
"""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date, datetime, timedelta, tzinfo

FACTOR_MIN = 0.5
FACTOR_MAX = 2.0
# The factor compares the energy of this long.
WINDOW = timedelta(hours=1)
# ... and needs at least this much of it, with this much forecast energy.
MIN_SPAN = timedelta(minutes=15)
MIN_FORECAST_KWH = 0.05
# Samples further apart are not joined.
MAX_GAP = timedelta(minutes=5)
# The factor follows the ratio of the window with this time constant.
SMOOTHING = timedelta(minutes=10)
# Below this the production says nothing about a deviation (dawn, dusk).
MIN_POWER_W = 100.0
# New plans for a deviation are at least this far apart.
MIN_REPLAN_INTERVAL = timedelta(minutes=30)


class ForecastCorrection:
    """Factor of the day for the solar forecast, and deviations from the plan."""

    def __init__(self, tz: tzinfo) -> None:
        """Create a correction that knows nothing: factor 1."""
        self._tz = tz
        self.factor = 1.0
        # The factor the plan in force was made with.
        self.planned_factor = 1.0
        # (time, real W, forecast W) of the last hour.
        self._samples: list[tuple[datetime, float, float]] = []
        self._day: date | None = None
        self._last: datetime | None = None
        self._deviating_since: datetime | None = None
        self._last_replan: datetime | None = None
        # The last deviation seen, as a share of what the plan counted on.
        self.deviation: float | None = None

    @property
    def active(self) -> bool:
        """Return True while the real production is being followed."""
        return bool(self._samples)

    def observe(
        self, now: datetime, production_w: float | None, forecast_kwh: float | None
    ) -> None:
        """Account one sample: the real power and the forecast of this hour.

        ``production_w`` None (no sensor, or it has no value now) and
        ``forecast_kwh`` None (no forecast) are not samples: without enough
        of them the factor goes back to 1.
        """
        local = now.astimezone(self._tz)
        if self._day != local.date():
            # A new day: yesterday's sky says nothing about today's.
            self._day = local.date()
            self._samples.clear()
            self.factor = 1.0
            self._deviating_since = None
        if production_w is not None and forecast_kwh is not None:
            self._samples.append(
                (now, max(0.0, production_w), max(0.0, forecast_kwh) * 1000)
            )
        self._samples = [item for item in self._samples if now - item[0] <= WINDOW]
        target = self._ratio()
        elapsed = now - self._last if self._last is not None else SMOOTHING
        self._last = now
        if target is None:
            target = 1.0
            if not self._samples:
                self.factor = 1.0  # nothing to follow: exactly as without it
        share = min(1.0, max(0.0, elapsed / SMOOTHING))
        self.factor += share * (target - self.factor)
        self.factor = min(FACTOR_MAX, max(FACTOR_MIN, self.factor))
        self._follow_deviation(now, production_w, forecast_kwh)

    def _ratio(self) -> float | None:
        """Return real over forecast energy of the window, if it says enough."""
        real = forecast = 0.0
        span = timedelta(0)
        for before, after in zip(self._samples, self._samples[1:], strict=False):
            step = after[0] - before[0]
            if step <= timedelta(0) or step > MAX_GAP:
                continue
            hours = step / timedelta(hours=1)
            real += (before[1] + after[1]) / 2 * hours / 1000
            forecast += (before[2] + after[2]) / 2 * hours / 1000
            span += step
        if span < MIN_SPAN or forecast < MIN_FORECAST_KWH:
            return None
        return min(FACTOR_MAX, max(FACTOR_MIN, real / forecast))

    def _follow_deviation(
        self, now: datetime, production_w: float | None, forecast_kwh: float | None
    ) -> None:
        if production_w is None or forecast_kwh is None:
            self.deviation = None
            self._deviating_since = None
            return
        expected = forecast_kwh * 1000 * self.planned_factor
        if max(expected, production_w) < MIN_POWER_W:
            self.deviation = 0.0
        else:
            self.deviation = (production_w - expected) / max(expected, MIN_POWER_W)

    def deviated(self, now: datetime, *, threshold: float, duration: timedelta) -> bool:
        """Return True when a new plan is due: the production left the plan.

        The real production has been further than ``threshold`` (a share,
        0.3 = 30 %) from what the plan counted on for ``duration`` without a
        break, and the last plan made for this reason is not too recent. A
        sample back inside the threshold starts the count again, so a
        production that goes in and out of it asks for nothing.
        """
        if threshold <= 0 or self.deviation is None:
            self._deviating_since = None
            return False
        if abs(self.deviation) <= threshold:
            self._deviating_since = None
            return False
        self._deviating_since = self._deviating_since or now
        if now - self._deviating_since < duration:
            return False
        if abs(self.factor - self.planned_factor) < 0.02:
            # A new plan would count on the same sun (the factor is at its
            # limit, or has not moved yet): nothing to gain.
            return False
        if (
            self._last_replan is not None
            and now - self._last_replan < MIN_REPLAN_INTERVAL
        ):
            return False
        self._last_replan = now
        self._deviating_since = None
        return True

    def planned(self) -> float:
        """A plan is being made now: return the factor it counts on."""
        self.planned_factor = self.factor
        return self.factor

    def apply(
        self, forecast: Mapping[datetime, float], now: datetime
    ) -> dict[datetime, float]:
        """Return the forecast with today's hours still to come corrected.

        The hour in progress included; past hours and other days are left as
        they are.
        """
        factor = self.factor
        if factor == 1.0:
            return dict(forecast)
        today = now.astimezone(self._tz).date()
        result: dict[datetime, float] = {}
        for start, kwh in forecast.items():
            local = start.astimezone(self._tz)
            coming = local.date() == today and start + timedelta(hours=1) > now
            result[start] = kwh * factor if coming else kwh
        return result
