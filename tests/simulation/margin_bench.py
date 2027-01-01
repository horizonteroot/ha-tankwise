"""Bench of the appointment margin: the plan against a list of real draws.

A simulated tank serves the draws minute by minute while the plan is made
again every 15 minutes with what is known then, as live: the profile learns
each day once it is over, the guardian checks every appointment before it
starts, and the rescue recharge acts inside the blocks. The same days are
run with the margin of the appointments firm (as before 0.33) and bought
only at a good price, and compared: cost, rescue recharges, guardian
heatings, hot water shortages and the litres that came out below comfort.

The tank is an energy bucket: every draw takes its energy out, down to the
mean temperature below which a stratified tank gives no more useful water
(``Heater.floor``); what a draw asks for below it is a shortage. The plan
counts the useful litres the same way.

A :class:`Case` is a list of draws, the prices and the surplus of each
moment, the heater and its appointments. The draws can come from an
exported history replayed by the tank model, from an export with a hot
water meter read straight from the meter (:func:`metered_draws`), or from
the hot litres of a few evenings, hour by hour (:func:`evening_draws`),
spread in showers or drawn in one go. ``test_margin_bench.py`` runs it on a
made-up household.
"""

from __future__ import annotations

from bisect import bisect_right
from collections.abc import Callable, Mapping, Sequence
import csv
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta, tzinfo
import math
from pathlib import Path

from custom_components.tankwise_heater.model.appointments import (
    Appointment,
    appointment_usage,
)
from custom_components.tankwise_heater.model.demand import (
    SLOTS_PER_DAY,
    DayObservation,
    DemandModel,
    DemandParams,
)
from custom_components.tankwise_heater.model.optimizer import Plan, optimise
from custom_components.tankwise_heater.model.planning import Mode, build_plan_input
from custom_components.tankwise_heater.model.prices import SlotPrices, slot_prices

from .bench import PriceTimeline

KWH_PER_LITER_K = 0.001163
SHOWER = 40.0
SHORTAGE_MIN_LITERS = 3.0  # as the default of the integration
GUARDIAN_DEADBAND_L = 2.0
DAYS7 = frozenset({"mon", "tue", "wed", "thu", "fri", "sat", "sun"})
# A morning shower on workdays and the evening of the whole household.
DEFAULT_APPOINTMENTS = (
    Appointment("m", "Morning", time(6, 30), frozenset({"workday"}), 50),
    Appointment("t", "Evening", time(19), DAYS7, 100, duration=timedelta(hours=3)),
)


@dataclass(frozen=True, slots=True)
class Draw:
    """Hot water drawn: when, for how long and its energy over the mains."""

    start: datetime
    minutes: int
    kwh: float


@dataclass(frozen=True, slots=True)
class Heater:
    """The simulated water heater."""

    volume_l: float = 100.0
    power_w: float = 1500.0
    full: float = 61.0  # mean temperature of a full tank
    mains: float = 15.0
    ambient: float = 18.0
    ua_w_per_k: float = 1.0
    # Mean temperature below which the tank gives no more useful water.
    floor: float = 21.0

    @property
    def capacity(self) -> float:
        """Return the heat capacity (kWh/K)."""
        return self.volume_l * KWH_PER_LITER_K

    @property
    def liter_kwh(self) -> float:
        """Return the energy of a litre at the shower temperature."""
        return KWH_PER_LITER_K * (SHOWER - self.mains)


@dataclass(slots=True)
class DayResult:
    """One simulated local day."""

    day: date
    cost: float = 0.0
    grid_kwh: float = 0.0
    solar_kwh: float = 0.0
    rescue_kwh: float = 0.0
    rescue_cost: float = 0.0
    guardian_kwh: float = 0.0
    guardian_cost: float = 0.0
    dear_kwh: float = 0.0  # grid energy in the hour before the evening block
    shortages: int = 0
    short_liters: float = 0.0
    drawn_liters: float = 0.0  # shower litres asked for
    margin_left_liters: float = 0.0  # of the blocks that started this day


@dataclass(slots=True)
class Case:
    """What a simulation runs on."""

    name: str
    tz: tzinfo
    draws: list[Draw]
    start: datetime
    end: datetime
    prices: Callable[[datetime], SlotPrices | None]
    heater: Heater = field(default_factory=Heater)
    surplus: Callable[[datetime], float] = lambda _moment: 0.0  # kWh that minute
    seed: Sequence[DayObservation] = ()
    workday: Callable[[date], bool | None] = lambda _day: None
    atypical: frozenset[date] = frozenset()
    appointments: Sequence[Appointment] = DEFAULT_APPOINTMENTS


def observation(
    day: date, draws: Sequence[Draw], tz: tzinfo, workday: bool | None
) -> DayObservation:
    """Return the observed day of the profile for the draws of ``day``."""
    slots = [0.0] * SLOTS_PER_DAY
    for draw in draws:
        for offset in range(max(1, draw.minutes)):
            local = (draw.start + timedelta(minutes=offset)).astimezone(tz)
            if local.date() == day:
                slots[(local.hour * 60 + local.minute) // 15] += draw.kwh / max(
                    1, draw.minutes
                )
    return DayObservation(day, tuple(slots), workday)


def simulate(
    case: Case,
    *,
    optional: bool,
    reserve_liters: float = 10.0,
    guardian_minutes: float = 45.0,
    rescue_margin_liters: float = 5.0,
    profile_days: int = 16,
    events: list[str] | None = None,
) -> list[DayResult]:
    """Run the plan over the draws of a case; return the days.

    ``events``: a list that gets a line for each time the guardian starts
    and for each block as the plan arrives at it.
    """
    tz, heater = case.tz, case.heater
    capacity, liter_kwh = heater.capacity, heater.liter_kwh
    params = DemandParams(observations=profile_days)
    demand = DemandModel(tz)
    for seeded in case.seed:
        demand._observations[seeded.day] = seeded
    by_minute: dict[datetime, list[tuple[int, float]]] = {}
    for index, draw in enumerate(case.draws):
        begin = draw.start.replace(second=0, microsecond=0)
        for offset in range(max(1, draw.minutes)):
            by_minute.setdefault(begin + timedelta(minutes=offset), []).append(
                (index, draw.kwh / max(1, draw.minutes))
            )
    short_by_draw: dict[int, float] = {}
    counted: set[int] = set()
    e_floor = capacity * (heater.floor - heater.mains)
    e_max = capacity * (heater.full - heater.mains)
    energy = e_max
    results: dict[date, DayResult] = {}
    plan: Plan | None = None
    prices: SlotPrices | None = None
    guardian: dict[str, datetime] = {}  # appointment id -> due it heats for
    guardian_liters: dict[str, float] = {}
    run = 0
    learned: date | None = None
    workdays: dict[date, bool] = {}

    def drawn_between(start: datetime, end: datetime) -> float:
        return sum(draw.kwh for draw in case.draws if start <= draw.start < end)

    moment = case.start
    while moment < case.end:
        local = moment.astimezone(tz)
        today = local.date()
        result = results.setdefault(today, DayResult(today))
        if learned != today:
            # The day before is over: the profile learns it.
            yesterday = today - timedelta(days=1)
            if learned is not None and yesterday not in case.atypical:
                demand._observations[yesterday] = observation(
                    yesterday, case.draws, tz, case.workday(yesterday)
                )
            learned = today
            workdays = {
                day: known
                for offset in range(3)
                if (known := case.workday(day := today + timedelta(days=offset)))
                is not None
            }
        if local.minute % 15 == 0:
            prices = case.prices(local) or prices
            if prices is not None:
                guardian_liters = {
                    appointment.id: max(
                        appointment.liters,
                        appointment_usage(
                            appointment,
                            demand,
                            params,
                            local,
                            shower_temperature=SHOWER,
                            mains_temperature=heater.mains,
                        ).suggested
                        or 0.0,
                    )
                    for appointment in case.appointments
                }
                data = build_plan_input(
                    start=local,
                    tz=tz,
                    mode=Mode.AUTO,
                    temperature=heater.mains + energy / capacity,
                    volume_l=heater.volume_l,
                    mains_temperature=heater.mains,
                    ambient_temperature=heater.ambient,
                    comfort_temperature=heater.floor,
                    shower_temperature=SHOWER,
                    max_temperature=heater.full,
                    heater_power_w=heater.power_w,
                    capacity_factor=1.0,
                    usable_factor=1.0,
                    ua_w_per_k=heater.ua_w_per_k,
                    prices=prices,
                    forecast=demand.forecast(
                        local, params, hours=36, workdays=workdays
                    ),
                    appointments=case.appointments,
                    workdays=workdays,
                    occupied=True,
                    reserve_liters=reserve_liters,
                    rescue=True,
                    rescue_margin_liters=rescue_margin_liters,
                    guardian_liters=guardian_liters,
                    optional_margin=optional,
                    drawn=drawn_between,
                )
                assert data is not None
                plan = optimise(replace(data, initial_run_slots=-(-run // 15)))
                for block in plan.blocks:
                    if block.start == local:
                        result.margin_left_liters += block.optional_left_liters
                        if events is not None:
                            events.append(
                                f"{local:%d %H:%M} block {block.name}:"
                                f" asks {block.required_liters:.0f} L,"
                                f" firm {block.firm_liters:.0f} L,"
                                f" has {block.predicted_liters:.0f} L"
                            )

        slot = plan.slots[0] if plan is not None else None
        price = prices.buy[0] if prices is not None else 0.0
        available = max(0.0, energy - e_floor) / liter_kwh
        room = max(0.0, e_max - energy)
        minute_kwh = heater.power_w / 1000 / 60

        # The guardian: a last check with what the tank holds now.
        for appointment in case.appointments:
            due = appointment.next_due(local, workdays)
            needed = guardian_liters.get(appointment.id, appointment.liters)
            needed += reserve_liters
            active = guardian.get(appointment.id)
            if active is not None and (
                local >= active or available >= needed or room < minute_kwh
            ):
                del guardian[appointment.id]
            elif (
                active is None
                and due is not None
                and due - timedelta(minutes=guardian_minutes) <= local < due
                and available < needed - GUARDIAN_DEADBAND_L
                and room >= minute_kwh
            ):
                guardian[appointment.id] = due
                if events is not None:
                    events.append(
                        f"{local:%d %H:%M} guardian for {appointment.name}:"
                        f" {available:.0f} L of {needed:.0f} L"
                    )
        guarding = bool(guardian)

        planned = 0.0
        if slot is not None and slot.grid_kwh > 0:
            minutes = slot.grid_kwh / minute_kwh
            if minutes >= 14.5 or local.minute % 15 < minutes:
                planned = minute_kwh
        grid = min(room, planned or (minute_kwh if guarding else 0.0))
        run = run + 1 if grid > 0 else 0
        result.grid_kwh += grid
        result.cost += grid * price
        if planned and slot is not None and slot.rescue:
            result.rescue_kwh += grid
            result.rescue_cost += grid * price
        elif not planned and guarding:
            result.guardian_kwh += grid
            result.guardian_cost += grid * price
        if local.hour == 18:
            result.dear_kwh += grid

        solar = 0.0
        if slot is None or slot.solar_allowed:
            solar = min(max(0.0, room - grid), max(0.0, case.surplus(moment)))
        result.solar_kwh += solar
        if prices is not None:
            result.cost += solar * prices.surplus[0]

        temperature = heater.mains + energy / capacity
        energy += grid + solar
        energy -= heater.ua_w_per_k * (temperature - heater.ambient) / 60 / 1000
        for index, asked in by_minute.get(moment.replace(second=0, microsecond=0), ()):
            delivered = min(asked, max(0.0, energy - e_floor))
            energy -= delivered
            result.drawn_liters += asked / liter_kwh
            missing = (asked - delivered) / liter_kwh
            if missing > 0:
                result.short_liters += missing
                short_by_draw[index] = short_by_draw.get(index, 0.0) + missing
                if index not in counted and short_by_draw[index] >= SHORTAGE_MIN_LITERS:
                    counted.add(index)
                    result.shortages += 1
        energy = max(0.0, min(e_max, energy))
        moment += timedelta(minutes=1)
    return [results[day] for day in sorted(results)]


# ----------------------------------------------------------------------
# Draws
# ----------------------------------------------------------------------


def evening_draws(
    days: Mapping[date, Sequence[float]],
    tz: tzinfo,
    *,
    first_hour: int = 19,
    hot: float = 60.0,
    mains: float = 15.0,
    in_one_go: bool = False,
    flow_l_min: float = 7.0,
) -> list[Draw]:
    """Turn the hot litres of each hour of some evenings into draws.

    Spread in showers of up to 35 litres across each hour (a few litres are
    a tap), or ``in_one_go``: everything in a row from the first hour, the
    worst case for the tank.
    """
    kwh = KWH_PER_LITER_K * (hot - mains)
    draws: list[Draw] = []
    for day, hours in sorted(days.items()):
        if in_one_go:
            total = float(sum(hours))
            if total > 0:
                draws.append(
                    Draw(
                        datetime.combine(day, time(first_hour), tz),
                        max(1, math.ceil(total / flow_l_min)),
                        total * kwh,
                    )
                )
            continue
        for offset, liters in enumerate(hours):
            if liters <= 0:
                continue
            hour = datetime.combine(day, time(first_hour + offset), tz)
            if liters < 5:
                draws.append(Draw(hour + timedelta(minutes=20), 1, liters * kwh))
                continue
            showers = math.ceil(liters / 35)
            for index in range(showers):
                draws.append(
                    Draw(
                        hour + timedelta(minutes=5 + index * (50 // showers)),
                        max(1, math.ceil(liters / showers / flow_l_min)),
                        liters / showers * kwh,
                    )
                )
    return draws


def _numeric(path: Path) -> tuple[list[datetime], list[float]]:
    """Read the valid numeric states of an exported role, oldest first."""
    times: list[datetime] = []
    values: list[float] = []
    with path.open(encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            try:
                value = float(row["state"])
            except ValueError:
                continue  # unavailable, unknown or empty
            if math.isfinite(value):
                times.append(datetime.fromisoformat(row["last_changed"]))
                values.append(value)
    return times, values


def _booleans(path: Path) -> tuple[list[datetime], list[bool]]:
    times: list[datetime] = []
    values: list[bool] = []
    with path.open(encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            if row["state"] in ("on", "off"):
                times.append(datetime.fromisoformat(row["last_changed"]))
                values.append(row["state"] == "on")
    return times, values


def _at(times: Sequence[datetime], values: Sequence, moment: datetime, default=None):
    index = bisect_right(times, moment) - 1
    return values[index] if index >= 0 else default


def metered_draws(folder: Path, *, mains: float, gap_s: float = 90.0) -> list[Draw]:
    """Read the draws of an export from its hot water meter.

    Each rise of the meter is hot water that left the tank, worth its litres
    times the tank temperature over the mains (the probe reading then,
    between 35 and 65 °C; 60 °C without one). Rises less than ``gap_s``
    apart are one draw. Readings that are not numbers, and a meter that
    goes back or jumps by more than 100 litres, are left out.
    """
    times, values = _numeric(folder / "hot_water_volume.csv")
    probe_times, probe = _numeric(folder / "temperature.csv")
    draws: list[Draw] = []
    current: tuple[datetime, datetime, float] | None = None
    for index in range(1, len(times)):
        liters = values[index] - values[index - 1]
        if not 0 < liters <= 100:
            continue
        moment = times[index]
        hot = min(65.0, max(35.0, _at(probe_times, probe, moment, 60.0)))
        kwh = liters * KWH_PER_LITER_K * (hot - mains)
        if current is not None and (moment - current[1]).total_seconds() <= gap_s:
            current = (current[0], moment, current[2] + kwh)
            continue
        if current is not None:
            draws.append(_draw(current))
        current = (moment, moment, kwh)
    if current is not None:
        draws.append(_draw(current))
    return draws


def _draw(run: tuple[datetime, datetime, float]) -> Draw:
    start, end, kwh = run
    return Draw(start, max(1, math.ceil((end - start).total_seconds() / 60)), kwh)


def export_surplus(folder: Path) -> Callable[[datetime], float]:
    """Return the real surplus (kWh a minute) an export had at each instant.

    The exported power plus what the heater took with the diverter in
    automatic mode: what a plan that lets the sun in would have got.
    """
    export_times, export = _numeric(folder / "export_power.csv")
    power_times, power = _numeric(folder / "power.csv")
    manual_times, manual = _booleans(folder / "manual_mode.csv")

    def surplus(moment: datetime) -> float:
        watts = max(0.0, _at(export_times, export, moment, 0.0))
        if not _at(manual_times, manual, moment, False):
            watts += max(0.0, _at(power_times, power, moment, 0.0))
        return watts / 1000 / 60

    return surplus


def export_prices(
    folder: Path, tz: tzinfo, shift: Callable[[datetime], datetime] = lambda m: m
) -> Callable[[datetime], SlotPrices | None]:
    """Return the prices of each slot as the export's price sensors gave them.

    ``shift`` maps the instant simulated to the instant of the export whose
    prices it gets (for draws of other days than those exported).
    """
    buy = PriceTimeline(folder / "price.csv")
    injection_path = folder / "injection_price.csv"
    injection = PriceTimeline(injection_path) if injection_path.exists() else None

    def prices(local: datetime) -> SlotPrices | None:
        source = shift(local)
        day_buy, now = buy.at(source, source.date())
        result = slot_prices(
            source,
            144,
            tz,
            buy=day_buy,
            injection=injection.at(source, source.date())[0] if injection else None,
            fixed_surplus_value=None,
            compensation_cap_reached=False,
            current_buy=now,
        )
        if result is None:
            return None
        return SlotPrices(local, result.buy, result.surplus, result.tomorrow_known)

    return prices


def export_workday(folder: Path, tz: tzinfo) -> Callable[[date], bool | None]:
    """Return the workday sensor of an export, day by day (noon)."""
    path = folder / "workday.csv"
    if not path.exists():
        return lambda _day: None
    times, values = _booleans(path)

    def workday(day: date) -> bool | None:
        return _at(times, values, datetime.combine(day, time(12), tz))

    return workday


# ----------------------------------------------------------------------
# Report
# ----------------------------------------------------------------------


def totals(days: Sequence[DayResult]) -> dict[str, float]:
    """Add the days of a run."""
    keys = (
        "cost",
        "grid_kwh",
        "solar_kwh",
        "rescue_kwh",
        "rescue_cost",
        "guardian_kwh",
        "guardian_cost",
        "dear_kwh",
        "shortages",
        "short_liters",
        "margin_left_liters",
    )
    return {key: sum(getattr(day, key) for day in days) for key in keys}


HEADER = (
    "                         cost €  grid kWh  sun kWh  rescue kWh  rescue €"
    "  guardian kWh  18-19h kWh  shortages  litres short"
)


def line(label: str, days: Sequence[DayResult]) -> str:
    """Return one row of the table."""
    total = totals(days)
    return (
        f"{label:<24} {total['cost']:6.2f}  {total['grid_kwh']:8.2f}"
        f"  {total['solar_kwh']:7.2f}  {total['rescue_kwh']:10.2f}"
        f"  {total['rescue_cost']:8.2f}  {total['guardian_kwh']:12.2f}"
        f"  {total['dear_kwh']:10.2f}  {int(total['shortages']):9d}"
        f"  {total['short_liters']:12.1f}"
    )
