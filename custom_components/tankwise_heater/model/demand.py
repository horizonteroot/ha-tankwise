"""Hot water demand: learned usage profile and forecast.

The profile is built from observed days. Each observed day is the energy of
its detected draws spread over 96 local slots of 15 minutes. A day only
counts when the tank model was running for most of it and the home was
occupied, so a partial day does not look like a day without showers.

Days are grouped by type: per weekday, workday/weekend, or all alike. With a
workday sensor, holidays are grouped with the weekend (or with Sundays in
the per-weekday grouping) whatever the day of the week.

Forecasts of the days of the same type:

* the P50/P90 of a slot is the weighted mean shape of the days (the mean
  demand of each slot) scaled so that the day adds up to the P50/P90 of the
  daily total: ``slot = shape · Q(total) / mean(total)``. Both quantiles
  share the shape, so the P90 is never below the P50 in any slot or window
  and peaks at the same time. Summing per-slot quantiles instead would put a
  shower in every slot where one ever happened (showers move by 15 to 30
  minutes); taking increments of a quantile of the cumulative curve is not
  a quantile either (it can give a P90 below the P50 when the heavy days
  shower earlier);
* the demand of a window (e.g. until the next price valley) is the quantile
  of that window across past days, which keeps the correlation between the
  slots of a day.

With a hot water meter, each observed day also keeps the litres that left
the tank in each slot (the energy still drives the plan; the litres are
compared with the appointments).

Recent days weigh more (half-life of three weeks). A draw that left the water
below the comfort temperature raises the forecast of its slots by 20 %; the
uplift fades out in two weeks. With the home unoccupied the forecast is zero.

A day can be marked as atypical (guests at home, a party): it is still
observed and kept, but it is left out of the profile, of the litres measured
for the appointments and of the shortage uplift, as if it had not been
observed. Unmarking it brings it back. The marks expire with the history.

The forecast can carry an extra demand per day (guests): it is spread over
the slots as the usual day of that type, up to a given instant.

This module is pure Python and must not import Home Assistant.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from enum import StrEnum
import math
from typing import Any

from .tank import ConsumptionEvent

STORAGE_FORMAT = 1

SLOT_MINUTES = 15
SLOTS_PER_DAY = 24 * 60 // SLOT_MINUTES
SLOT = timedelta(minutes=SLOT_MINUTES)

DEFAULT_OBSERVATIONS = 16  # days of each type used for the profile
DEFAULT_HALF_LIFE_DAYS = 21.0
SHORTAGE_FACTOR = 1.2
SHORTAGE_DECAY = timedelta(days=14)
SHORTAGE_SPREAD_SLOTS = 1  # also raise the neighbouring slots (time jitter)
MIN_TYPE_OBSERVATIONS = 3  # below this, days of every type are used
MIN_READY_DAYS = 7
MIN_DAY_COVERAGE = timedelta(hours=20)
# Days are closed the next morning, once the night heating has reconciled
# the energy of the evening draws.
FINALIZE_DELAY = timedelta(hours=9)
MAX_STEP = timedelta(minutes=5)  # longer gaps do not count as coverage
HISTORY_DAYS = 120

Q50 = 0.5
Q90 = 0.9

# Why a day is atypical: marked by hand, or the guests mode was on.
ATYPICAL_MANUAL = "manual"
ATYPICAL_GUESTS = "guests"
# Without a profile yet, an extra demand is spread evenly over these slots
# (07:00 to 23:00).
EXTRA_FIRST_SLOT = 7 * 60 // SLOT_MINUTES
EXTRA_LAST_SLOT = 23 * 60 // SLOT_MINUTES

WEEKDAY_NAMES = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


class DayTypeMode(StrEnum):
    """How days are grouped in the profile."""

    WEEKDAY = "weekday"
    WORKDAY_WEEKEND = "workday_weekend"
    ALL = "all"


class DemandStatus(StrEnum):
    """Whether the profile has enough days."""

    LEARNING = "learning"
    READY = "ready"


def is_workday(day: date, workday: bool | None) -> bool:
    """Return whether a day is a workday (calendar fallback without sensor)."""
    if workday is not None:
        return workday
    return day.weekday() < 5


def day_type(day: date, mode: DayTypeMode, workday: bool | None = None) -> str:
    """Return the profile group of a day.

    ``workday`` comes from a workday sensor (None: not known). A holiday on a
    weekday is grouped with Sundays (per weekday) or with the weekend.
    """
    if mode is DayTypeMode.ALL:
        return "all"
    working = is_workday(day, workday)
    if mode is DayTypeMode.WORKDAY_WEEKEND:
        return "workday" if working else "weekend"
    if working or day.weekday() >= 5:
        return WEEKDAY_NAMES[day.weekday()]
    return "sun"


@dataclass(frozen=True, slots=True)
class DemandParams:
    """Settings of the demand profile."""

    mode: DayTypeMode = DayTypeMode.WORKDAY_WEEKEND
    observations: int = DEFAULT_OBSERVATIONS
    half_life_days: float = DEFAULT_HALF_LIFE_DAYS


@dataclass(frozen=True, slots=True)
class DayObservation:
    """Energy drawn (kWh) in each local slot of an observed day."""

    day: date
    slots: tuple[float, ...]
    workday: bool | None = None
    # Litres that left the tank in each slot (None: no meter that day).
    liters: tuple[float, ...] | None = None

    @property
    def total(self) -> float:
        """Return the energy drawn in the day."""
        return sum(self.slots)

    @property
    def total_liters(self) -> float | None:
        """Return the litres drawn in the day (None: not measured)."""
        return None if self.liters is None else sum(self.liters)

    def window_liters(self, first: int, last: int) -> float | None:
        """Return the litres drawn between two slots (``last`` excluded)."""
        if self.liters is None:
            return None
        return sum(self.liters[max(0, first) : min(SLOTS_PER_DAY, last)])

    def window(self, first: int, last: int) -> float:
        """Return the energy drawn between two slots (``last`` excluded)."""
        return sum(self.slots[max(0, first) : min(SLOTS_PER_DAY, last)])


@dataclass(frozen=True, slots=True)
class ShortageMark:
    """A draw that left the water below the comfort temperature."""

    start: datetime
    end: datetime
    reason: str = "shortage"


@dataclass(frozen=True, slots=True)
class ForecastSlot:
    """Forecast demand of one slot (kWh)."""

    start: datetime
    p50: float
    p90: float


@dataclass(frozen=True, slots=True)
class WindowStats:
    """The demand of a window across the past days of its type (kWh).

    ``p50`` and ``p90`` are the quantiles the plan uses for that window.
    ``p90_day`` is the past day whose total is the P90, ``days`` how many
    days were used and ``metered_days`` how many of them a hot water meter
    measured; ``hot_p50`` and ``hot_p90`` are the litres that left the tank
    on those. ``extra`` is the part added on top of the past days (guests).
    """

    p50: float
    p90: float
    days: int = 0
    metered_days: int = 0
    p90_day: date | None = None
    extra: float = 0.0
    hot_p50: float | None = None
    hot_p90: float | None = None
    totals: tuple[float, ...] = ()
    weights: tuple[float, ...] = ()

    def share_above(self, value: float) -> float:
        """Return the weighted share of the past days that drew more than ``value``."""
        total = sum(self.weights)
        if total <= 0:
            return 0.0
        above = sum(
            weight
            for amount, weight in zip(self.totals, self.weights, strict=True)
            if amount > value + 1e-9
        )
        return above / total


@dataclass(slots=True)
class _DayCurves:
    """Adjusted observations of the days of one type, with their weights."""

    rows: list[list[float]]
    weights: list[float]
    slots_p50: list[float] = field(default_factory=list)
    slots_p90: list[float] = field(default_factory=list)
    # Rebuilt from the slots: cumulative[i] is the demand before slot i.
    cumulative_p50: list[float] = field(default_factory=list)
    cumulative_p90: list[float] = field(default_factory=list)
    # Extra demand of each slot (guests), on top of the past days (empty:
    # none), and the weighted mean shape of the day.
    extra: list[float] = field(default_factory=list)
    shape: list[float] = field(default_factory=list)
    # The day of each row and, on the days a hot water meter measured, the
    # litres that left the tank in each slot (adjusted like the rows).
    dates: list[date] = field(default_factory=list)
    liters: list[list[float] | None] = field(default_factory=list)

    def stats(self, first: int, last: int) -> WindowStats:
        """Describe the demand between two slots across the past days.

        The same totals and weights as :meth:`window`, so its P50 and P90
        are the ones the plan uses, with the day that sets the P90, the
        number of days and the litres measured by the meter.
        """
        first = max(0, first)
        if last <= first:
            return WindowStats(0.0, 0.0)
        extra = sum(self.extra[first:last])
        if not self.rows:
            return WindowStats(extra, extra, extra=extra)
        totals = [sum(row[first:last]) for row in self.rows]
        index = _quantile_index(totals, self.weights, Q90)
        metered = [
            (sum(liters[first:last]), weight)
            for liters, weight in zip(self.liters, self.weights, strict=False)
            if liters is not None
        ]
        hot = [value for value, _ in metered]
        hot_weights = [weight for _, weight in metered]
        return WindowStats(
            p50=weighted_quantile(totals, self.weights, Q50) + extra,
            p90=weighted_quantile(totals, self.weights, Q90) + extra,
            days=len(totals),
            metered_days=len(metered),
            p90_day=self.dates[index]
            if index is not None and index < len(self.dates)
            else None,
            extra=extra,
            hot_p50=weighted_quantile(hot, hot_weights, Q50) if hot else None,
            hot_p90=weighted_quantile(hot, hot_weights, Q90) if hot else None,
            totals=tuple(total + extra for total in totals),
            weights=tuple(self.weights),
        )

    def window(self, first: int, last: int, quantile: float) -> float:
        """Quantile of the demand between slots ``first`` and ``last`` (excl.).

        The quantile of the window totals of the past days, not a difference
        of cumulative points: monotone in the quantile (P90 >= P50), and the
        whole day gives the same totals as :meth:`DemandModel.day_totals`.
        Used for appointment blocks and the demand left today.
        """
        if last <= first:
            return 0.0
        extra = sum(self.extra[max(0, first) : last])
        if not self.rows:
            return extra
        totals = [sum(row[first:last]) for row in self.rows]
        return weighted_quantile(totals, self.weights, quantile) + extra


@dataclass(slots=True)
class DemandForecast:
    """Forecast for the next hours, slot by slot."""

    start: datetime
    slots: list[ForecastSlot]
    occupied: bool
    tz: tzinfo
    days: dict[date, _DayCurves] = field(default_factory=dict, repr=False)

    @property
    def end(self) -> datetime:
        """Return the end of the horizon."""
        return (self.start.astimezone(UTC) + SLOT * len(self.slots)).astimezone(self.tz)

    def total(self, quantile: float = Q90) -> float:
        """Return the demand of the whole horizon."""
        return self.window(self.start, self.end, quantile)

    def window(self, start: datetime, end: datetime, quantile: float = Q90) -> float:
        """Return the demand between two instants of the horizon.

        Within a day the quantile is taken across past days (correlation of
        the slots is kept); across days the quantiles are added, which is
        conservative.
        """
        if not self.occupied or end <= start:
            return 0.0
        moment = max(start, self.start).astimezone(self.tz)
        end = min(end, self.end).astimezone(self.tz)
        total = 0.0
        while moment < end:
            day = moment.date()
            midnight = datetime.combine(day + timedelta(days=1), time.min, self.tz)
            stop = min(end, midnight)
            curves = self.days.get(day)
            if curves is not None:
                last = SLOTS_PER_DAY if stop >= midnight else _slot_index_ceil(stop)
                total += curves.window(_slot_index(moment), last, quantile)
            moment = stop
        return total

    def stats(self, start: datetime, end: datetime) -> WindowStats:
        """Describe the demand between two instants, as :meth:`window` adds it.

        The window is not cut at the start of the horizon (a block already
        in progress is described whole), only to the days the forecast
        knows. Across days the quantiles are added, and the days described
        are those of the part with the largest P90.
        """
        if not self.occupied or end <= start:
            return WindowStats(0.0, 0.0)
        moment = start.astimezone(self.tz)
        end = end.astimezone(self.tz)
        parts: list[WindowStats] = []
        while moment < end:
            day = moment.date()
            midnight = datetime.combine(day + timedelta(days=1), time.min, self.tz)
            stop = min(end, midnight)
            curves = self.days.get(day)
            if curves is not None:
                last = SLOTS_PER_DAY if stop >= midnight else _slot_index_ceil(stop)
                parts.append(curves.stats(_slot_index(moment), last))
            moment = stop
        if not parts:
            return WindowStats(0.0, 0.0)
        if len(parts) == 1:
            return parts[0]
        main = max(parts, key=lambda part: part.p90)
        others = sum(part.p90 for part in parts if part is not main)
        return WindowStats(
            p50=sum(part.p50 for part in parts),
            p90=sum(part.p90 for part in parts),
            days=main.days,
            metered_days=main.metered_days,
            p90_day=main.p90_day,
            extra=sum(part.extra for part in parts),
            hot_p50=main.hot_p50,
            hot_p90=main.hot_p90,
            totals=tuple(total + others for total in main.totals),
            weights=main.weights,
        )


def _quantile_index(
    values: Sequence[float], weights: Sequence[float], quantile: float
) -> int | None:
    """Return the position of the value :func:`weighted_quantile` returns."""
    order = sorted(
        range(len(values)), key=lambda index: (values[index], weights[index])
    )
    total = sum(weights)
    if not order or total <= 0:
        return None
    target = quantile * total
    accumulated = 0.0
    for index in order:
        accumulated += weights[index]
        if accumulated >= target - 1e-9:
            return index
    return order[-1]


def weighted_quantile(
    values: Sequence[float], weights: Sequence[float], quantile: float
) -> float:
    """Return the weighted quantile (inverted CDF) of the values."""
    if not values:
        return 0.0
    pairs = sorted(zip(values, weights, strict=True))
    total = sum(weight for _, weight in pairs)
    if total <= 0:
        return 0.0
    target = quantile * total
    accumulated = 0.0
    for value, weight in pairs:
        accumulated += weight
        if accumulated >= target - 1e-9:
            return value
    return pairs[-1][0]


def slot_of(moment: datetime) -> int:
    """Return the slot index (0-95) of a local time."""
    return _slot_index(moment)


def _slot_index(moment: datetime) -> int:
    return (moment.hour * 60 + moment.minute) // SLOT_MINUTES


def _slot_index_ceil(moment: datetime) -> int:
    seconds = moment.hour * 3600 + moment.minute * 60 + moment.second
    return min(SLOTS_PER_DAY, math.ceil(seconds / (SLOT_MINUTES * 60)))


def _slot_start(moment: datetime) -> datetime:
    return moment.replace(
        minute=moment.minute - moment.minute % SLOT_MINUTES, second=0, microsecond=0
    )


def spread_draws(
    day: date,
    draws: Iterable[ConsumptionEvent],
    tz: tzinfo,
    value: Callable[[ConsumptionEvent], float] = lambda draw: draw.demand_kwh,
) -> list[float]:
    """Spread the energy (or ``value``) of the draws over a local day's slots.

    The energy of a draw is what the household wanted: what it drew plus,
    for a shortage measured at the outlet, the energy the litres that came
    out below comfort lacked to reach the shower temperature. So a shortage
    corrects the demand it was short of, not only nudges it.
    """
    slots = [0.0] * SLOTS_PER_DAY
    day_start = datetime.combine(day, time.min, tz).astimezone(UTC)
    day_end = datetime.combine(day + timedelta(days=1), time.min, tz).astimezone(UTC)
    for draw in draws:
        start = draw.start.astimezone(UTC)
        end = draw.end.astimezone(UTC)
        if end <= start:
            if day_start <= start < day_end:
                slots[_slot_index(start.astimezone(tz))] += value(draw)
            continue
        duration = (end - start).total_seconds()
        moment = start
        while moment < end:
            local = moment.astimezone(tz)
            boundary = (_slot_start(local) + SLOT).astimezone(UTC)
            step_end = min(end, boundary)
            if day_start <= moment < day_end:
                slots[_slot_index(local)] += (
                    value(draw) * (step_end - moment).total_seconds() / duration
                )
            moment = step_end
    return slots


@dataclass(slots=True)
class _Coverage:
    covered: timedelta = timedelta(0)
    occupied: timedelta = timedelta(0)
    workday: bool | None = None
    metered: timedelta = timedelta(0)  # with a hot water meter
    excluded: bool = False  # touched by an interval of bad data: not learned


class DemandModel:
    """Learned usage profile, updated with the tank model draws."""

    def __init__(self, tz: tzinfo) -> None:
        """Create an empty profile for a local time zone."""
        self._tz = tz
        self._observations: dict[date, DayObservation] = {}
        self._marks: list[ShortageMark] = []
        self._coverage: dict[date, _Coverage] = {}
        self._last_update: datetime | None = None
        self._last_draw_start: datetime | None = None
        # Days left out of the profile, with the reason.
        self._atypical: dict[date, str] = {}

    @property
    def tz(self) -> tzinfo:
        """Return the local time zone of the profile."""
        return self._tz

    # ------------------------------------------------------------------
    # Learning
    # ------------------------------------------------------------------

    @property
    def observations(self) -> list[DayObservation]:
        """Return the observed days the profile uses, oldest first.

        Atypical days are not among them.
        """
        return [
            self._observations[day]
            for day in sorted(self._observations)
            if day not in self._atypical
        ]

    @property
    def all_observations(self) -> list[DayObservation]:
        """Return every observed day kept, atypical ones too, oldest first."""
        return [self._observations[day] for day in sorted(self._observations)]

    @property
    def atypical_days(self) -> list[date]:
        """Return the days marked as atypical, oldest first."""
        return sorted(self._atypical)

    @property
    def atypical(self) -> dict[date, str]:
        """Return the atypical days with the reason of each."""
        return {day: self._atypical[day] for day in sorted(self._atypical)}

    def mark_atypical(self, day: date, reason: str = ATYPICAL_MANUAL) -> bool:
        """Leave a day out of the profile; False if it already was.

        The day is still observed and kept: unmarking it brings it back.
        """
        if day in self._atypical:
            return False
        self._atypical[day] = reason
        return True

    def unmark_atypical(self, day: date) -> bool:
        """Use a day in the profile again; False if it was not marked."""
        return self._atypical.pop(day, None) is not None

    @property
    def marks(self) -> list[ShortageMark]:
        """Return the active shortage (or boost) marks."""
        return list(self._marks)

    def status(self) -> DemandStatus:
        """Return whether the profile has enough days."""
        if len(self.observations) < MIN_READY_DAYS:
            return DemandStatus.LEARNING
        return DemandStatus.READY

    def update(
        self,
        moment: datetime,
        *,
        available: bool,
        occupied: bool | None,
        draws: Sequence[ConsumptionEvent],
        workday: bool | None = None,
        metered: bool = False,
    ) -> None:
        """Account one sample: coverage, new shortages and finished days.

        ``occupied`` None means unknown (no occupancy entity): occupied.
        ``workday`` is the workday sensor state (None: no sensor).
        ``metered``: a hot water meter measures the draws (litres are kept).
        """
        local = moment.astimezone(self._tz)
        previous = self._last_update
        self._last_update = local
        coverage = self._coverage.setdefault(local.date(), _Coverage())
        if workday is not None:
            coverage.workday = workday
        if previous is not None and local > previous:
            step = min(local - previous, MAX_STEP)
            if metered:
                coverage.metered += step
            if available:
                coverage.covered += step
                if occupied is not False:
                    coverage.occupied += step

        for draw in draws:
            if (
                self._last_draw_start is not None
                and draw.start <= self._last_draw_start
            ):
                continue
            self._last_draw_start = draw.start
            if draw.shortage:
                self.add_mark(ShortageMark(draw.start, draw.end))

        for day in sorted(self._coverage):
            day_end = datetime.combine(day + timedelta(days=1), time.min, self._tz)
            if local < day_end + FINALIZE_DELAY:
                break
            self._finalize(day, draws)

        self._prune(local)

    def add_mark(self, mark: ShortageMark) -> None:
        """Raise the forecast around a draw (shortage, or a boost if enabled)."""
        if any(existing.start == mark.start for existing in self._marks):
            return
        self._marks.append(mark)

    def _finalize(self, day: date, draws: Sequence[ConsumptionEvent]) -> None:
        coverage = self._coverage.pop(day)
        if (
            coverage.excluded
            or coverage.covered < MIN_DAY_COVERAGE
            or coverage.occupied < MIN_DAY_COVERAGE
        ):
            return
        # Draws during a maintenance window may be artefacts of the devices
        # restarting, and draws measured by a meter that was not valid are
        # wrong: not learned.
        day_draws = [
            draw
            for draw in draws
            if not draw.maintenance
            and not draw.meter_invalid
            and draw.start.astimezone(self._tz).date() == day
        ]
        liters = None
        if coverage.metered >= MIN_DAY_COVERAGE:
            liters = tuple(
                spread_draws(day, day_draws, self._tz, lambda draw: draw.liters or 0.0)
            )
        self._observations[day] = DayObservation(
            day,
            tuple(spread_draws(day, day_draws, self._tz)),
            coverage.workday,
            liters,
        )

    def _prune(self, now: datetime) -> None:
        oldest = now.date() - timedelta(days=HISTORY_DAYS)
        for day in [day for day in self._observations if day < oldest]:
            del self._observations[day]
        # The marks expire with the history the profile is built from.
        for day in [day for day in self._atypical if day < oldest]:
            del self._atypical[day]
        self._marks = [
            mark for mark in self._marks if now - mark.start < SHORTAGE_DECAY
        ]

    def merge(self, other: DemandModel) -> None:
        """Add the days and marks of ``other`` that this profile lacks.

        Used after a history import, so that days observed before the
        imported period are not lost.
        """
        for day, observation in other._observations.items():
            self._observations.setdefault(day, observation)
        for mark in other._marks:
            self.add_mark(mark)
        for day, reason in other._atypical.items():
            self._atypical.setdefault(day, reason)

    def discard(self, start: datetime, end: datetime) -> list[date]:
        """Forget the days that touch an interval of bad data.

        Their observations go, the days still being covered are not learned,
        and the shortage marks of the interval go too. Returns the days
        forgotten.
        """
        first = start.astimezone(self._tz).date()
        last = end.astimezone(self._tz).date()
        gone = [day for day in self._observations if first <= day <= last]
        for day in gone:
            del self._observations[day]
        for day, coverage in self._coverage.items():
            if first <= day <= last:
                coverage.excluded = True
                gone.append(day)
        self._marks = [mark for mark in self._marks if not (start <= mark.start <= end)]
        return sorted(set(gone))

    def reset(self) -> None:
        """Forget the learned profile."""
        self._observations.clear()
        self._marks.clear()
        self._coverage.clear()

    # ------------------------------------------------------------------
    # Forecast
    # ------------------------------------------------------------------

    def similar_days(
        self,
        day: date,
        params: DemandParams,
        workday: bool | None = None,
    ) -> list[DayObservation]:
        """Return the last observed days of the same type before ``day``."""
        group = day_type(day, params.mode, workday)
        earlier = [obs for obs in self.observations if obs.day < day]
        candidates = [
            obs
            for obs in earlier
            if day_type(obs.day, params.mode, obs.workday) == group
        ]
        if len(candidates) < MIN_TYPE_OBSERVATIONS:
            candidates = earlier
        return candidates[-params.observations :]

    def weight(
        self, observation: DayObservation, now: datetime, params: DemandParams
    ) -> float:
        """Return the recency weight of an observed day."""
        age = (now.astimezone(self._tz).date() - observation.day).days
        return 0.5 ** (age / params.half_life_days)

    def _curves(
        self,
        day: date,
        now: datetime,
        params: DemandParams,
        workday: bool | None,
        *,
        extra_kwh: float = 0.0,
        extra_until: datetime | None = None,
    ) -> _DayCurves:
        """Weighted, shortage-adjusted observations for a day of the forecast.

        ``extra_kwh``: demand added to the day (guests), spread as the usual
        day, in the slots that start before ``extra_until`` (None: all).
        """
        curves = self._base_curves(day, now, params, workday)
        if extra_kwh <= 0:
            return curves
        shape = curves.shape
        total = sum(shape)
        if total <= 0:
            shape = [
                1.0 if EXTRA_FIRST_SLOT <= index < EXTRA_LAST_SLOT else 0.0
                for index in range(SLOTS_PER_DAY)
            ]
            total = sum(shape)
        midnight = datetime.combine(day, time.min, self._tz)
        curves.extra = [
            extra_kwh * value / total
            if extra_until is None
            or (midnight.astimezone(UTC) + SLOT * index) < extra_until
            else 0.0
            for index, value in enumerate(shape)
        ]
        for slots, cumulative in (
            (curves.slots_p50, curves.cumulative_p50),
            (curves.slots_p90, curves.cumulative_p90),
        ):
            raised = [
                value + extra
                for value, extra in zip(
                    slots or [0.0] * SLOTS_PER_DAY, curves.extra, strict=True
                )
            ]
            slots[:] = raised
            cumulative[:] = _accumulate(raised)
        return curves

    def _base_curves(
        self,
        day: date,
        now: datetime,
        params: DemandParams,
        workday: bool | None,
    ) -> _DayCurves:
        """The curves of the usual day, with no extra demand."""
        candidates = self.similar_days(day, params, workday)
        factors = self.slot_factors(now)
        rows = [
            [value * factor for value, factor in zip(obs.slots, factors, strict=True)]
            for obs in candidates
        ]
        weights = [self.weight(obs, now, params) for obs in candidates]
        curves = _DayCurves(rows, weights)
        curves.dates = [obs.day for obs in candidates]
        curves.liters = [
            None
            if obs.liters is None
            else [
                value * factor
                for value, factor in zip(obs.liters, factors, strict=True)
            ]
            for obs in candidates
        ]
        weight_total = sum(weights)
        if not rows or weight_total <= 0:
            return curves
        # Weighted mean shape of the days, and the quantiles of the totals.
        shape = [
            sum(row[index] * weight for row, weight in zip(rows, weights, strict=True))
            / weight_total
            for index in range(SLOTS_PER_DAY)
        ]
        mean_total = sum(shape)
        curves.shape = shape
        totals = [sum(row) for row in rows]
        for quantile, slots, cumulative in (
            (Q50, curves.slots_p50, curves.cumulative_p50),
            (Q90, curves.slots_p90, curves.cumulative_p90),
        ):
            scale = (
                weighted_quantile(totals, weights, quantile) / mean_total
                if mean_total > 0
                else 0.0
            )
            slots.extend(value * scale for value in shape)
            cumulative.extend(_accumulate(slots))
        return curves

    def slot_factors(self, now: datetime) -> list[float]:
        """Return the shortage uplift of each slot of the day.

        Marks do not compound: several shortages around the same time raise
        the slot once, by the largest (most recent) uplift, never above
        ``SHORTAGE_FACTOR``.
        """
        factors = [1.0] * SLOTS_PER_DAY
        for mark in self._marks:
            if mark.start.astimezone(self._tz).date() in self._atypical:
                continue  # a shortage with guests says nothing of a usual day
            age = now - mark.start
            if age < timedelta(0) or age >= SHORTAGE_DECAY:
                continue
            uplift = 1 + (SHORTAGE_FACTOR - 1) * (1 - age / SHORTAGE_DECAY)
            start = mark.start.astimezone(self._tz)
            end = max(mark.end.astimezone(self._tz), start)
            first = _slot_index(start) - SHORTAGE_SPREAD_SLOTS
            last = _slot_index(end) + SHORTAGE_SPREAD_SLOTS
            for index in range(first, last + 1):
                slot = index % SLOTS_PER_DAY
                factors[slot] = max(factors[slot], uplift)
        return factors

    def forecast(
        self,
        now: datetime,
        params: DemandParams,
        *,
        hours: float = 36,
        occupied: bool | None = True,
        workdays: Mapping[date, bool] | None = None,
        extra_day_kwh: float = 0.0,
        extra_until: datetime | None = None,
    ) -> DemandForecast:
        """Return the P50/P90 demand of each slot from ``now`` on.

        ``workdays`` gives the workday status of the days of the horizon
        (from a workday sensor); missing days follow the calendar.
        ``extra_day_kwh``: demand added to each day (guests) until
        ``extra_until``, spread over the slots as the usual day.
        """
        workdays = workdays or {}
        local = now.astimezone(self._tz)
        start = _slot_start(local)
        result = DemandForecast(
            start=start, slots=[], occupied=occupied is not False, tz=self._tz
        )
        moment = start
        for _ in range(int(hours * 60 // SLOT_MINUTES)):
            day = moment.date()
            curves = result.days.get(day)
            if curves is None:
                curves = self._curves(
                    day,
                    local,
                    params,
                    workdays.get(day),
                    extra_kwh=extra_day_kwh,
                    extra_until=extra_until,
                )
                result.days[day] = curves
            index = _slot_index(moment)
            if result.occupied and curves.slots_p50:
                p50 = curves.slots_p50[index]
                p90 = curves.slots_p90[index]
            else:
                p50 = p90 = 0.0
            result.slots.append(ForecastSlot(moment, max(0.0, p50), max(0.0, p90)))
            moment = (moment.astimezone(UTC) + SLOT).astimezone(self._tz)
        return result

    def window_stats(
        self,
        start: datetime,
        end: datetime,
        now: datetime,
        params: DemandParams,
        *,
        workdays: Mapping[date, bool] | None = None,
        extra_day_kwh: float = 0.0,
        extra_until: datetime | None = None,
    ) -> WindowStats:
        """Describe the demand between two instants, on any day.

        The same curves as :meth:`forecast` builds for those days, so a
        window inside the horizon of the plan gives the figures of the plan.
        """
        workdays = workdays or {}
        local = now.astimezone(self._tz)
        first = start.astimezone(self._tz)
        last = end.astimezone(self._tz)
        result = DemandForecast(start=first, slots=[], occupied=True, tz=self._tz)
        day = first.date()
        while day <= last.date():
            result.days[day] = self._curves(
                day,
                local,
                params,
                workdays.get(day),
                extra_kwh=extra_day_kwh,
                extra_until=extra_until,
            )
            day += timedelta(days=1)
        return result.stats(first, last)

    def day_liters(
        self,
        day: date,
        now: datetime,
        params: DemandParams,
        workday: bool | None = None,
    ) -> tuple[float, float] | None:
        """Return the P50 and P90 of the litres of a day (None: not measured).

        Only the similar days measured by a hot water meter are used.
        """
        days = [
            obs
            for obs in self.similar_days(day, params, workday)
            if obs.liters is not None
        ]
        if not days:
            return None
        totals = [sum(obs.liters or ()) for obs in days]
        weights = [self.weight(obs, now, params) for obs in days]
        return (
            weighted_quantile(totals, weights, Q50),
            weighted_quantile(totals, weights, Q90),
        )

    def day_totals(
        self,
        day: date,
        now: datetime,
        params: DemandParams,
        workday: bool | None = None,
    ) -> tuple[float, float]:
        """Return the P50 and P90 of the total demand of a local day."""
        curves = self._curves(day, now, params, workday)
        if not curves.cumulative_p50:
            return 0.0, 0.0
        return curves.cumulative_p50[-1], curves.cumulative_p90[-1]

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def as_dict(self) -> dict[str, Any]:
        """Return the persistent part of the profile."""
        data: dict[str, Any] = {
            "format": STORAGE_FORMAT,
            "observations": [
                {
                    "day": obs.day.isoformat(),
                    "workday": obs.workday,
                    "slots": [round(value, 4) for value in obs.slots],
                    **(
                        {"liters": [round(value, 2) for value in obs.liters]}
                        if obs.liters is not None
                        else {}
                    ),
                }
                for obs in self.all_observations
            ],
            "marks": [
                {
                    "start": mark.start.isoformat(),
                    "end": mark.end.isoformat(),
                    "reason": mark.reason,
                }
                for mark in self._marks
            ],
            "coverage": {
                day.isoformat(): {
                    "covered": cov.covered.total_seconds(),
                    "occupied": cov.occupied.total_seconds(),
                    "workday": cov.workday,
                    "metered": cov.metered.total_seconds(),
                    **({"excluded": True} if cov.excluded else {}),
                }
                for day, cov in self._coverage.items()
            },
            "last_update": _iso(self._last_update),
            "last_draw_start": _iso(self._last_draw_start),
        }
        if self._atypical:
            # 0.26: a new key, only when a day is marked (an older version
            # ignores it, and a store without marks stays as it was).
            data["atypical"] = {
                day.isoformat(): reason for day, reason in self.atypical.items()
            }
        return data

    @classmethod
    def from_dict(cls, data: dict[str, Any], tz: tzinfo) -> DemandModel:
        """Restore a profile saved with :meth:`as_dict`.

        Raises ValueError if the data is not usable.
        """
        try:
            if data.get("format") != STORAGE_FORMAT:
                raise ValueError(f"unsupported format {data.get('format')!r}")
            model = cls(tz)
            for item in data["observations"]:
                slots = tuple(float(value) for value in item["slots"])
                if len(slots) != SLOTS_PER_DAY:
                    raise ValueError("wrong number of slots")
                day = date.fromisoformat(item["day"])
                workday = item.get("workday")
                liters = None
                if item.get("liters") is not None:
                    liters = tuple(float(value) for value in item["liters"])
                    if len(liters) != SLOTS_PER_DAY:
                        raise ValueError("wrong number of litre slots")
                model._observations[day] = DayObservation(
                    day, slots, None if workday is None else bool(workday), liters
                )
            for item in data["marks"]:
                model._marks.append(
                    ShortageMark(
                        datetime.fromisoformat(item["start"]),
                        datetime.fromisoformat(item["end"]),
                        str(item.get("reason", "shortage")),
                    )
                )
            for day, item in data["coverage"].items():
                workday = item.get("workday")
                model._coverage[date.fromisoformat(day)] = _Coverage(
                    timedelta(seconds=float(item["covered"])),
                    timedelta(seconds=float(item["occupied"])),
                    None if workday is None else bool(workday),
                    timedelta(seconds=float(item.get("metered", 0.0))),
                    bool(item.get("excluded", False)),
                )
            model._last_update = _from_iso(data["last_update"])
            model._last_draw_start = _from_iso(data["last_draw_start"])
            for day, reason in (data.get("atypical") or {}).items():
                model._atypical[date.fromisoformat(day)] = str(reason)
        except (KeyError, TypeError, ValueError, AttributeError) as err:
            raise ValueError(f"invalid demand data: {err}") from err
        return model


def _accumulate(values: Sequence[float]) -> Iterable[float]:
    total = 0.0
    yield total
    for value in values:
        total += value
        yield total


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value is not None else None


def _from_iso(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None
