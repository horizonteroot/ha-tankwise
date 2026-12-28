"""Hot water appointments: "hot water ready by" times set by the user.

An appointment opens a block of usage (e.g. 17:00 for 3 hours) on some days
of the week, or on workdays/holidays when a workday sensor is configured.
Its minimum litres (at the shower temperature, 40 °C by default) must be
available at the start of the block and cover the whole block without
reheating within it. The optimiser treats it as a hard constraint (phase 3).

The litres of a block come from one place, :func:`breakdown`: the demand of
the block on the past days of the same type as its day (the sample of the
plan, :class:`~.demand.WindowStats`), the minimum set by the user, the raise
of the guests and the margin after shortages. The plan, the suggested
litres, the temperature needed and the insufficient capacity all read it.

The guardian, the backup without the probe and the degraded rule keep the
litres they had before 0.33 (:func:`appointment_usage` and
:func:`appointment_requirement`: the minimum or the P90 of the last four
weeks on the days the appointment applies, whatever their type), so they do
not ask for the larger P90 of the plan shortly before an appointment, at
whatever price.

This module is pure Python and must not import Home Assistant.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
import re
from typing import Any
import unicodedata

from .demand import (
    SLOT_MINUTES,
    SLOTS_PER_DAY,
    WEEKDAY_NAMES,
    DemandModel,
    DemandParams,
    WindowStats,
    day_type,
    is_workday,
    slot_of,
    weighted_quantile,
)
from .tank import WATER_HEAT_CAPACITY_KWH_PER_L_K

MAX_APPOINTMENTS = 6
DAY_WORKDAY = "workday"
DAY_HOLIDAY = "holiday"
DAY_OPTIONS = (*WEEKDAY_NAMES, DAY_WORKDAY, DAY_HOLIDAY)
DEFAULT_DURATION = timedelta(hours=1)
MIN_DURATION = timedelta(minutes=15)
MAX_DURATION = timedelta(hours=12)
USAGE_WEEKS = 4
DEFAULT_LITERS = 50.0


@dataclass(frozen=True, slots=True)
class Appointment:
    """Water ready by a time on some days."""

    id: str
    name: str
    time: time
    days: frozenset[str]
    liters: float
    enabled: bool = True
    duration: timedelta = DEFAULT_DURATION

    @property
    def slug(self) -> str:
        """Return an ASCII identifier derived from the name (for entity IDs)."""
        return slugify(self.name) or self.id

    def applies(self, day: date, workday: bool | None = None) -> bool:
        """Return True if the appointment is due on ``day``.

        ``workday`` comes from the workday sensor; without it, workdays are
        Monday to Friday.
        """
        if WEEKDAY_NAMES[day.weekday()] in self.days:
            return True
        working = is_workday(day, workday)
        return (DAY_WORKDAY in self.days and working) or (
            DAY_HOLIDAY in self.days and not working
        )

    def next_due(
        self,
        now: datetime,
        workdays: Mapping[date, bool] | None = None,
        *,
        days_ahead: int = 8,
    ) -> datetime | None:
        """Return the next time (local, ``now``'s zone) the water must be ready."""
        if not self.enabled or not self.days:
            return None
        workdays = workdays or {}
        for offset in range(days_ahead):
            day = now.date() + timedelta(days=offset)
            due = datetime.combine(day, self.time, now.tzinfo)
            if due > now and self.applies(day, workdays.get(day)):
                return due
        return None

    def as_dict(self) -> dict[str, Any]:
        """Return the representation stored in the config entry options."""
        return {
            "id": self.id,
            "name": self.name,
            "time": self.time.strftime("%H:%M"),
            "days": [day for day in DAY_OPTIONS if day in self.days],
            "liters": self.liters,
            "enabled": self.enabled,
            "duration": int(self.duration.total_seconds() // 60),
        }

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> Appointment:
        """Build from :meth:`as_dict` output. Raises ValueError if invalid."""
        try:
            days = frozenset(str(day) for day in data["days"])
            if not days <= set(DAY_OPTIONS):
                raise ValueError(f"unknown days {sorted(days - set(DAY_OPTIONS))}")
            minutes = float(data.get("duration", DEFAULT_DURATION.total_seconds() / 60))
            duration = timedelta(minutes=minutes)
            if not MIN_DURATION <= duration <= MAX_DURATION:
                raise ValueError(f"duration out of range: {minutes} min")
            return cls(
                id=str(data["id"]),
                name=str(data["name"]),
                time=time.fromisoformat(str(data["time"])),
                days=days,
                liters=float(data["liters"]),
                enabled=bool(data.get("enabled", True)),
                duration=duration,
            )
        except (KeyError, TypeError, ValueError) as err:
            raise ValueError(f"invalid appointment: {err}") from err


def load_appointments(items: Sequence[Mapping[str, Any]]) -> list[Appointment]:
    """Build the valid appointments of a stored list (invalid ones skipped)."""
    result = []
    for item in items[:MAX_APPOINTMENTS]:
        try:
            result.append(Appointment.from_dict(item))
        except ValueError:
            continue
    return result


def slugify(text: str) -> str:
    """Return a lowercase ASCII slug (``¡Baño! niños`` → ``bano_ninos``)."""
    ascii_text = (
        unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    )
    return re.sub(r"[^a-z0-9]+", "_", ascii_text.lower()).strip("_")


def liters_from_energy(
    energy_kwh: float, shower_temperature: float, mains_temperature: float
) -> float:
    """Return the litres at the shower temperature equivalent to an energy."""
    span = shower_temperature - mains_temperature
    if span <= 0:
        return 0.0
    return energy_kwh / (WATER_HEAT_CAPACITY_KWH_PER_L_K * span)


def energy_from_liters(
    liters: float, shower_temperature: float, mains_temperature: float
) -> float:
    """Return the energy (kWh) of some litres at the shower temperature."""
    span = max(0.0, shower_temperature - mains_temperature)
    return liters * WATER_HEAT_CAPACITY_KWH_PER_L_K * span


@dataclass(frozen=True, slots=True)
class AppointmentUsage:
    """Water drawn during the block of an appointment on the observed days."""

    p50: float | None
    p90: float | None
    days: int
    # Litres that left the tank, on the days measured by a hot water meter,
    # and their equivalent at the shower temperature.
    hot_p50: float | None = None
    hot_p90: float | None = None
    hot_days: int = 0
    shower_p50: float | None = None
    shower_p90: float | None = None

    @property
    def suggested(self) -> float | None:
        """Return the suggested litres at the shower temperature (P90).

        From the measured draws when a hot water meter measured some days,
        otherwise from the draws estimated from the probe.
        """
        if self.shower_p90 is not None:
            return self.shower_p90
        return self.p90

    @property
    def suggested_p50(self) -> float | None:
        """Return the P50 matching :attr:`suggested`."""
        if self.shower_p90 is not None:
            return self.shower_p50
        return self.p50


def appointment_usage(
    appointment: Appointment,
    demand: DemandModel,
    params: DemandParams,
    now: datetime,
    *,
    shower_temperature: float,
    mains_temperature: float,
    weeks: int = USAGE_WEEKS,
) -> AppointmentUsage:
    """Measure the litres drawn during the block, as the guardian counts them.

    Kept as it was before 0.33 for the guardian, the backup without the
    probe and the degraded rule (see the module docstring); everything else
    reads :func:`breakdown`. Only the observed days of the last ``weeks``
    weeks on which the appointment applies are used, weighted by recency
    like the profile.
    """
    today = now.astimezone(demand.tz).date()
    oldest = today - timedelta(weeks=weeks)
    first = slot_of(datetime.combine(today, appointment.time))
    last = first + max(
        1, int(appointment.duration.total_seconds() // 60 // SLOT_MINUTES)
    )
    days = [
        obs
        for obs in demand.observations
        if oldest <= obs.day < today and appointment.applies(obs.day, obs.workday)
    ]
    if not days:
        return AppointmentUsage(None, None, 0)
    # The same shortage uplift as the plan, so both agree on the litres.
    factors = demand.slot_factors(now)
    liters = [
        liters_from_energy(
            sum(
                obs.slots[index] * factors[index]
                for index in range(max(0, first), min(SLOTS_PER_DAY, last))
            ),
            shower_temperature,
            mains_temperature,
        )
        for obs in days
    ]
    weights = [demand.weight(obs, now, params) for obs in days]
    metered = [obs for obs in days if obs.liters is not None]
    block = range(max(0, first), min(SLOTS_PER_DAY, last))
    hot = [
        sum((obs.liters or ())[index] * factors[index] for index in block)
        for obs in metered
    ]
    # On a metered day the energy of each slot is that of its measured draws,
    # litres_tank · c · (T_tank at the start - T_mains): divided by
    # c · (T_shower - T_mains) it is their equivalent at the shower temperature.
    shower = [
        liters_from_energy(
            sum(obs.slots[index] * factors[index] for index in block),
            shower_temperature,
            mains_temperature,
        )
        for obs in metered
    ]
    hot_weights = [demand.weight(obs, now, params) for obs in metered]
    return AppointmentUsage(
        p50=weighted_quantile(liters, weights, 0.5),
        p90=weighted_quantile(liters, weights, 0.9),
        days=len(days),
        hot_p50=weighted_quantile(hot, hot_weights, 0.5) if hot else None,
        hot_p90=weighted_quantile(hot, hot_weights, 0.9) if hot else None,
        hot_days=len(metered),
        shower_p50=weighted_quantile(shower, hot_weights, 0.5) if shower else None,
        shower_p90=weighted_quantile(shower, hot_weights, 0.9) if shower else None,
    )


SOURCE_MINIMUM = "minimum"  # the litres set by the user
SOURCE_USAGE = "usage"  # the demand of the block on the past days
SOURCE_GUESTS = "guests"  # the minimum, raised by the guests


@dataclass(frozen=True, slots=True)
class Breakdown:
    """Where the litres of an appointment block come from.

    Litres at the shower temperature. ``liters`` is what the plan asks for
    at the start of the block: the larger of the minimum (with the raise of
    the guests) and the usage of the block (the quantile of the mode), plus
    the margin after shortages. With the margin only at a good price it is
    split in ``firm_liters``, which the plan must have, and
    ``optional_liters``, bought only where it is worth it; ``probability``
    is the share of past days that drew more than the firm part.
    """

    due: datetime
    liters: float
    minimum_liters: float
    guests_liters: float
    p50_liters: float
    p90_liters: float
    usage_liters: float
    margin_liters: float
    source: str
    p90_day: date | None
    days: int
    metered_days: int
    guardian_liters: float | None
    reserve_liters: float
    split: bool
    firm_liters: float
    optional_liters: float
    probability: float
    # What the plan takes, as draw energy (kWh).
    minimum_kwh: float
    demand_kwh: float
    firm_kwh: float | None
    hot_p50: float | None = None
    hot_p90: float | None = None
    in_progress: bool = False

    def as_dict(self) -> dict[str, Any]:
        """Return the breakdown for the attributes of the entities."""
        return {
            "liters": round(self.liters, 1),
            "liters_source": self.source,
            "minimum_liters": round(self.minimum_liters, 1),
            "guests_liters": round(self.guests_liters, 1),
            "p50_liters": round(self.p50_liters, 1),
            "p90_liters": round(self.p90_liters, 1),
            "usage_liters": round(self.usage_liters, 1),
            "shortage_margin_liters": round(self.margin_liters, 1),
            "p90_day": None if self.p90_day is None else self.p90_day.isoformat(),
            "days": self.days,
            "metered_days": self.metered_days,
            "guardian_liters": None
            if self.guardian_liters is None
            else round(self.guardian_liters, 1),
            "firm_liters": round(self.firm_liters, 1),
            "optional_liters": round(self.optional_liters, 1),
            "optional_probability": round(self.probability, 2),
        }


def breakdown(
    appointment: Appointment,
    due: datetime,
    stats: WindowStats,
    *,
    quantile: float,
    factor: float,
    shower_temperature: float,
    mains_temperature: float,
    margin_liters: float = 0.0,
    reserve_liters: float = 0.0,
    raised_liters: float | None = None,
    guardian_liters: float | None = None,
    split: bool = False,
    remaining: WindowStats | None = None,
    drawn_kwh: float = 0.0,
) -> Breakdown:
    """Return the litres of the block of an appointment that starts at ``due``.

    ``stats``: the demand of the whole block on the past days of the type
    of its day. ``quantile`` and ``factor``: those of the mode (P90 in
    ``auto``, P50 in ``eco``, P90 plus 20 % in ``comfort``).
    ``raised_liters``: the minimum with the raise of the guests (None: no
    guests). ``guardian_liters``: what the guardian asks for this
    appointment, without the reserve.

    ``split`` (the margin only at a good price): the firm part is what the
    guardian would ask for at the last minute (its litres plus the reserve)
    and never less than the P50 of the block, nor more than the block asks
    for without the option; the margin after shortages goes on top of it.

    ``remaining`` (a block in progress): the demand from now to its end;
    ``drawn_kwh`` is the energy drawn since it started. The block then has
    no start to arrive at: it asks for the demand left and, when split,
    for what is left of the firm part, never below the P50 left.
    """

    def to_liters(energy: float) -> float:
        return liters_from_energy(energy, shower_temperature, mains_temperature)

    def to_energy(liters: float) -> float:
        return energy_from_liters(liters, shower_temperature, mains_temperature)

    minimum = appointment.liters if raised_liters is None else raised_liters
    usage_kwh = (stats.p50 if quantile < 0.9 else stats.p90) * factor
    base_kwh = max(to_energy(minimum), usage_kwh)
    firm_base_kwh = base_kwh
    is_split = False
    if split and guardian_liters is not None:
        firm_base_kwh = min(
            base_kwh, max(to_energy(guardian_liters + reserve_liters), stats.p50)
        )
        is_split = firm_base_kwh < base_kwh - 1e-6
    probability = stats.share_above(firm_base_kwh) if is_split else 0.0
    source = (
        SOURCE_USAGE
        if usage_kwh > to_energy(minimum)
        else SOURCE_GUESTS
        if minimum > appointment.liters
        else SOURCE_MINIMUM
    )
    minimum_kwh, demand_kwh = to_energy(minimum), usage_kwh
    firm_kwh = firm_base_kwh if is_split else None
    asked_kwh = base_kwh
    if remaining is not None:
        # In progress: no minimum to arrive with, the demand left.
        minimum_kwh = 0.0
        demand_kwh = (remaining.p50 if quantile < 0.9 else remaining.p90) * factor
        asked_kwh = demand_kwh
        if is_split:
            firm_kwh = min(
                demand_kwh, max(firm_base_kwh - max(0.0, drawn_kwh), remaining.p50)
            )
            firm_base_kwh = firm_kwh
        else:
            firm_base_kwh = asked_kwh
    return Breakdown(
        due=due,
        liters=to_liters(asked_kwh) + margin_liters,
        minimum_liters=appointment.liters,
        guests_liters=max(0.0, minimum - appointment.liters),
        p50_liters=to_liters(stats.p50),
        p90_liters=to_liters(stats.p90),
        usage_liters=to_liters(usage_kwh),
        margin_liters=margin_liters,
        source=source,
        p90_day=stats.p90_day,
        days=stats.days,
        metered_days=stats.metered_days,
        guardian_liters=guardian_liters,
        reserve_liters=reserve_liters,
        split=is_split,
        firm_liters=to_liters(firm_base_kwh) + margin_liters,
        optional_liters=max(0.0, to_liters(asked_kwh - firm_base_kwh)),
        probability=probability,
        minimum_kwh=minimum_kwh,
        demand_kwh=demand_kwh,
        firm_kwh=firm_kwh,
        hot_p50=stats.hot_p50,
        hot_p90=stats.hot_p90,
        in_progress=remaining is not None,
    )


@dataclass(frozen=True, slots=True)
class DayTypeUsage:
    """Litres (shower temperature) of a block on the past days of one type."""

    day_type: str
    due: datetime  # the next time the appointment falls on a day of the type
    p50: float | None
    p90: float | None
    days: int
    metered_days: int
    p90_day: date | None
    hot_p50: float | None = None
    hot_p90: float | None = None

    def as_dict(self) -> dict[str, Any]:
        """Return the figures for the attributes of the entity."""
        return {
            "next": self.due.isoformat(),
            "p50": None if self.p50 is None else round(self.p50, 1),
            "p90": None if self.p90 is None else round(self.p90, 1),
            "days": self.days,
            "metered_days": self.metered_days,
            "p90_day": None if self.p90_day is None else self.p90_day.isoformat(),
        }


@dataclass(frozen=True, slots=True)
class Suggestion:
    """The suggested litres of an appointment: the P90 of its next block.

    Always the P90 of the past days of the type of the day it next falls on,
    whatever the mode, so it does not move when the mode changes; with the
    figures of every type of day the appointment applies on.
    """

    next: DayTypeUsage | None
    by_type: dict[str, DayTypeUsage]


def suggestion(
    appointment: Appointment,
    demand: DemandModel,
    params: DemandParams,
    now: datetime,
    *,
    workdays: Mapping[date, bool] | None = None,
    shower_temperature: float,
    mains_temperature: float,
    days_ahead: int = 8,
) -> Suggestion:
    """Return the suggested litres of the next times an appointment is due.

    ``now`` is local. One entry per type of day among the next
    ``days_ahead`` days the appointment applies on, each from the sample the
    plan uses for a block on that day.
    """
    workdays = workdays or {}
    by_type: dict[str, DayTypeUsage] = {}
    first: DayTypeUsage | None = None
    if not appointment.enabled or not appointment.days:
        return Suggestion(None, {})
    for offset in range(days_ahead):
        day = now.date() + timedelta(days=offset)
        due = datetime.combine(day, appointment.time, now.tzinfo)
        if due <= now or not appointment.applies(day, workdays.get(day)):
            continue
        kind = day_type(day, params.mode, workdays.get(day))
        if kind in by_type:
            continue
        stats = demand.window_stats(
            due, due + appointment.duration, now, params, workdays=workdays
        )
        known = stats.days > 0
        usage = DayTypeUsage(
            day_type=kind,
            due=due,
            p50=liters_from_energy(stats.p50, shower_temperature, mains_temperature)
            if known
            else None,
            p90=liters_from_energy(stats.p90, shower_temperature, mains_temperature)
            if known
            else None,
            days=stats.days,
            metered_days=stats.metered_days,
            p90_day=stats.p90_day,
            hot_p50=stats.hot_p50,
            hot_p90=stats.hot_p90,
        )
        by_type[kind] = usage
        first = first or usage
    return Suggestion(first, by_type)


@dataclass(frozen=True, slots=True)
class AppointmentRequirement:
    """What the tank needs when an appointment block starts."""

    liters: float  # useful litres at the shower temperature
    source: str  # "minimum" (set by the user) or "usage" (P90 of the block)
    temperature: float  # tank temperature needed at the start of the block
    feasible: bool  # reachable below the learned thermostat cut-off


def required_temperature(
    liters: float,
    *,
    volume_l: float,
    comfort_temperature: float,
    shower_temperature: float,
    mains_temperature: float,
    usable_factor: float,
    minimum_temperature: float | None = None,
) -> float:
    """Return the tank temperature that gives ``liters`` useful litres.

    Inverse of the useful litres: L = k_use * V * (T - T_comfort) /
    (T_shower - T_mains). ``comfort_temperature`` is the useful floor: the
    comfort temperature of a mixed tank, or the mains water when the tank is
    stratified (the useful energy is then k_use times the energy above it).
    ``minimum_temperature`` (stratified, 0.16.4): the comfort temperature; a
    heated tank is uniform above the element, so no water below it is useful.
    """
    span = max(0.0, shower_temperature - mains_temperature)
    needed = comfort_temperature + liters * span / (volume_l * usable_factor)
    if minimum_temperature is not None and liters > 0:
        needed = max(needed, minimum_temperature + 0.1)
    return needed


def full_tank_liters(
    *,
    volume_l: float,
    comfort_temperature: float,
    shower_temperature: float,
    mains_temperature: float,
    usable_factor: float,
    max_temperature: float,
) -> float:
    """Return the useful litres of a full tank (see :func:`required_temperature`)."""
    span = shower_temperature - mains_temperature
    if span <= 0:
        return 0.0
    return max(
        0.0, usable_factor * volume_l * (max_temperature - comfort_temperature) / span
    )


def appointment_requirement(
    appointment: Appointment,
    usage: AppointmentUsage | None,
    *,
    volume_l: float,
    comfort_temperature: float,
    shower_temperature: float,
    mains_temperature: float,
    usable_factor: float,
    max_temperature: float,
    minimum_temperature: float | None = None,
    guests_factor: float = 1.0,
) -> AppointmentRequirement:
    """Litres and temperature needed at the start of the appointment block.

    The litres are the larger of the minimum set by the user and the P90 of
    the litres used during the block (a quantile of the whole block, never a
    sum of hourly quantiles; measured by the meter when there is one).
    ``guests_factor`` (guests at home) raises them, up to what a full tank
    gives.
    """
    suggested = usage.suggested if usage is not None else None
    measured = suggested if suggested is not None else 0.0
    liters, source = (
        (measured, "usage")
        if measured > appointment.liters
        else (appointment.liters, "minimum")
    )
    if guests_factor > 1.0 and liters > 0:
        capacity = full_tank_liters(
            volume_l=volume_l,
            comfort_temperature=comfort_temperature,
            shower_temperature=shower_temperature,
            mains_temperature=mains_temperature,
            usable_factor=usable_factor,
            max_temperature=max_temperature,
        )
        liters = max(liters, min(liters * guests_factor, capacity))
    temperature = required_temperature(
        liters,
        volume_l=volume_l,
        comfort_temperature=comfort_temperature,
        shower_temperature=shower_temperature,
        mains_temperature=mains_temperature,
        usable_factor=usable_factor,
        minimum_temperature=minimum_temperature,
    )
    return AppointmentRequirement(
        liters=liters,
        source=source,
        temperature=temperature,
        feasible=temperature <= max_temperature,
    )
