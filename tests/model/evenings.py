"""A household with strong workday evenings and weak weekends.

Sixteen workdays of hot water (litres at 60 °C leaving the tank) in the
three hours of an evening appointment, 19:00 to 22:00: most evenings are
light, a few are heavy and one is very heavy, so the P90 of the block is
set by a single day. Weekends are light. Rounded figures on made-up dates.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from tankwise_model.appointments import Appointment
from tankwise_model.demand import SLOTS_PER_DAY, DayObservation, DemandModel

TZ = ZoneInfo("Europe/Berlin")
MAINS = 15.0
HOT = 60.0
SHOWER = 40.0
KWH_PER_LITER = 0.001163 * (HOT - MAINS)
# Hot litres in the hours 19, 20 and 21 of the last sixteen workdays, oldest
# first.
EVENINGS = (
    (10, 0, 0),
    (35, 10, 20),
    (10, 0, 5),
    (75, 5, 25),
    (0, 0, 25),
    (0, 0, 5),
    (55, 10, 10),
    (20, 0, 35),
    (0, 0, 0),
    (0, 0, 0),
    (30, 10, 0),
    (0, 0, 0),
    (0, 35, 0),
    (0, 20, 0),
    (0, 0, 35),
    (15, 5, 0),
)
WEEKEND = (5, 0, 0)
# Hot litres every day outside the block: a morning shower and a tap right
# before the evening block.
MORNING_LITERS = 25
AFTERNOON_LITERS = 6
TODAY = date(2026, 3, 24)  # a Tuesday
DAYS7 = frozenset({"mon", "tue", "wed", "thu", "fri", "sat", "sun"})
EVENING = Appointment("t", "Evening", time(19), DAYS7, 100, duration=timedelta(hours=3))
MORNING = Appointment("m", "Morning", time(6, 30), frozenset({"workday"}), 55)


def _observation(day: date, evening: tuple[int, int, int]) -> DayObservation:
    liters = [0.0] * SLOTS_PER_DAY
    liters[6 * 4 + 2] = MORNING_LITERS if day.weekday() < 5 else 0.0
    liters[18 * 4] = AFTERNOON_LITERS
    for hour, amount in zip((19, 20, 21), evening, strict=True):
        liters[hour * 4] = float(amount)
    return DayObservation(
        day,
        tuple(value * KWH_PER_LITER for value in liters),
        None,
        tuple(liters),
    )


def evening_profile(today: date = TODAY) -> tuple[DemandModel, datetime]:
    """Return the profile of the household and the local midnight of ``today``."""
    model = DemandModel(TZ)
    workdays = list(EVENINGS)
    day = today - timedelta(days=1)
    while workdays:
        if day.weekday() < 5:
            model._observations[day] = _observation(day, workdays.pop())
        else:
            model._observations[day] = _observation(day, WEEKEND)
        day -= timedelta(days=1)
    return model, datetime.combine(today, time.min, TZ)
