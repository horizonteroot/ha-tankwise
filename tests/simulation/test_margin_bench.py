"""The appointment margin bench on a made-up household.

Sixteen workday evenings of a household whose evening use varies a lot, and
then two days served by the plan, with the margin of the appointments firm
and bought only at a good price. The option must leave part of the margin
out before a dear evening and never cost a shortage for it.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from custom_components.tankwise_heater.model.prices import SlotPrices

from .margin_bench import (
    HEADER,
    Case,
    evening_draws,
    line,
    observation,
    simulate,
    totals,
)

TZ = ZoneInfo("Europe/Berlin")
FIRST = date(2026, 3, 2)  # a Monday
# Hot litres at 19, 20 and 21 h. Sixteen workday evenings, two of them
# long, and quiet weekends: the guardian (every day of four weeks together)
# asks for less than the workday evenings use at their P90.
USUAL = [(20, 15, 0), (15, 20, 5), (25, 15, 0), (20, 20, 5)]
LONG = (30, 40, 10)
LONG_DAYS = (5, 9)
WEEKEND = (10, 5, 0)
# The two days served: a usual evening and a long one.
SERVED = [(20, 15, 5), LONG]


def _workdays(first: date, count: int) -> list[date]:
    days, day = [], first
    while len(days) < count:
        if day.weekday() < 5:
            days.append(day)
        day += timedelta(days=1)
    return days


def _prices(local: datetime) -> SlotPrices:
    """Cheap nights, a dear evening, and nothing for the surplus."""
    buy = []
    for slot in range(144):
        hour = (local + timedelta(minutes=15 * slot)).hour
        buy.append(0.08 if hour < 6 else 0.30 if 17 <= hour < 22 else 0.16)
    return SlotPrices(local, buy, [0.0] * 144, True)


def _case() -> Case:
    work = _workdays(FIRST, 16)
    past = {
        day: LONG if index in LONG_DAYS else USUAL[index % len(USUAL)]
        for index, day in enumerate(work)
    }
    weekends = {
        day: WEEKEND
        for offset in range((work[-1] - FIRST).days + 3)
        if (day := FIRST + timedelta(days=offset)).weekday() >= 5
    }
    seed_draws = evening_draws(past | weekends, TZ)
    served = _workdays(max(weekends) + timedelta(days=1), len(SERVED))
    return Case(
        name="made-up household",
        tz=TZ,
        draws=evening_draws(dict(zip(served, SERVED, strict=True)), TZ),
        start=datetime.combine(served[0], time.min, TZ),
        end=datetime.combine(served[-1] + timedelta(days=1), time.min, TZ),
        prices=_prices,
        seed=[
            observation(day, seed_draws, TZ, day in past)
            for day in sorted(past | weekends)
        ],
        workday=lambda day: day.weekday() < 5,
        # The profile stays the one of the days before.
        atypical=frozenset(served),
    )


def test_the_margin_at_a_good_price_costs_no_shortage() -> None:
    case = _case()
    firm = simulate(case, optional=False)
    split = simulate(case, optional=True)
    off, on = totals(firm), totals(split)
    table = "\n".join(
        (HEADER, line("margin firm", firm), line("at a good price", split))
    )

    # Part of the margin is left out before the dear evening...
    assert off["margin_left_liters"] == 0
    assert on["margin_left_liters"] > 5, table
    # ...and nobody runs out of hot water for it, not on the long evening.
    assert on["shortages"] <= off["shortages"], table
    assert on["short_liters"] <= off["short_liters"] + 1.0, table
    assert off["grid_kwh"] > 2
    # When the long evening does come the rescue pays for it: a little.
    assert on["cost"] <= off["cost"] + 0.10, table
