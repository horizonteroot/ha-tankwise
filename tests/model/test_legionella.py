"""Anti-legionella cycle: tracking, deadline, target and chosen time."""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from tankwise_model.legionella import (
    LegionellaTracker,
    choose_time,
    target_temperature,
)

TZ = ZoneInfo("Europe/Berlin")
T0 = datetime(2026, 11, 18, 12, 0, tzinfo=TZ)


def _feed(tracker: LegionellaTracker, temperatures: list[float]) -> list[bool]:
    return [
        tracker.update(T0 + timedelta(minutes=minute), value)
        for minute, value in enumerate(temperatures)
    ]


def test_an_hour_above_60_is_a_cycle() -> None:
    tracker = LegionellaTracker()
    done = _feed(tracker, [61.0] * 30 + [59.6] + [61.0] * 30)  # noise tolerated
    assert done.count(True) == 1
    assert tracker.last_cycle == T0 + timedelta(minutes=60)
    assert tracker.deadline(T0) == tracker.last_cycle + timedelta(days=7)


def test_a_real_drop_restarts_the_hour() -> None:
    tracker = LegionellaTracker()
    assert not any(_feed(tracker, [61.0] * 40 + [58.0] + [61.0] * 40))
    assert tracker.last_cycle is None


def test_deadline_without_cycles_and_due() -> None:
    tracker = LegionellaTracker()
    tracker.update(T0, 45.0)
    assert tracker.deadline(T0) == T0 + timedelta(days=3)
    assert not tracker.due(T0)
    assert tracker.due(T0 + timedelta(days=1, hours=1))
    restored = LegionellaTracker.from_dict(tracker.as_dict())
    assert restored.first_seen == T0


def test_target_temperature() -> None:
    assert target_temperature(68.5, 72.0) == 61.5
    assert target_temperature(61.5, 72.0) == 61.0
    assert target_temperature(60.2, 72.0) is None


def test_choose_time_prefers_the_sun_then_the_cheapest_hour() -> None:
    start = T0.replace(hour=0)
    slots = 36 * 4
    buy = [0.20] * slots
    buy[3 * 4 : 4 * 4] = [0.08] * 4  # 03:00-04:00 cheap
    surplus = [0.05] * slots
    solar = [0.0] * slots
    common = {
        "slot_minutes": 15,
        "buy": buy,
        "surplus_value": surplus,
        "heater_slot_kwh": 0.375,
    }
    # No sun expected and the deadline beyond the horizon: wait for the sun.
    later = start + timedelta(days=2)
    assert choose_time(start, later, solar_kwh=solar, **common) is None
    # The deadline inside the horizon and no sun before it: the cheapest grid hour.
    moment = choose_time(start, start + timedelta(hours=30), solar_kwh=solar, **common)
    assert moment == start + timedelta(hours=4)
    solar[13 * 4 : 14 * 4] = [0.35] * 4  # sunny 13:00-14:00
    moment = choose_time(start, start + timedelta(days=2), solar_kwh=solar, **common)
    assert moment == start + timedelta(hours=14)
    # The deadline comes first.
    moment = choose_time(start, start + timedelta(hours=3), solar_kwh=solar, **common)
    assert moment is not None and moment <= start + timedelta(hours=3)


def _sunny_afternoon(tracker: LegionellaTracker, day: datetime) -> None:
    """02-12: heated by the sun, above 60 °C from 12:00 to 17:00 (peak 65.75)."""
    noon = day.replace(hour=12, minute=0)
    for minute in range(-60, 6 * 60):
        moment = noon + timedelta(minutes=minute)
        if minute < 0:
            value = 50.0 + minute / 10  # warming up below 60
        elif minute < 5 * 60:
            value = 60.5 + 5.25 * min(minute, 300 - minute) / 150
        else:
            value = 58.0  # cooling after 17:00
        tracker.update(moment, value)


def test_a_sunny_afternoon_counts_and_no_cycle_is_planned_the_next_day() -> None:
    tracker = LegionellaTracker()
    tracker.last_cycle = T0 - timedelta(days=6)  # the previous one: due tomorrow
    day = T0 + timedelta(days=1)
    _sunny_afternoon(tracker, day)
    end = day.replace(hour=16, minute=59)
    # The whole period counts, from wherever the energy came: the last cycle
    # is its end, and the next one is due a week later.
    assert tracker.last_cycle == end
    assert tracker.last_period is not None
    assert tracker.last_period.start == day.replace(hour=12, minute=0)
    assert tracker.last_period.peak == 65.75
    next_morning = day + timedelta(days=1, hours=-6)  # 03-12 at 06:00
    assert tracker.deadline(next_morning) == end + timedelta(days=7)
    assert not tracker.due(next_morning)
    assert not tracker.due(next_morning + timedelta(days=4))


def test_a_restart_does_not_break_a_hot_period() -> None:
    tracker = LegionellaTracker()
    _feed(tracker, [61.0] * 40)
    # Home Assistant restarts: 5 minutes without readings, the state saved.
    restored = LegionellaTracker.from_dict(tracker.as_dict())
    later = T0 + timedelta(minutes=45)
    done = [restored.update(later + timedelta(minutes=m), 61.0) for m in range(20)]
    assert done.count(True) == 1
    assert restored.last_period is not None and restored.last_period.start == T0


def test_a_long_gap_breaks_a_hot_period() -> None:
    tracker = LegionellaTracker()
    _feed(tracker, [61.0] * 40)
    later = T0 + timedelta(minutes=40 + 20)  # 20 minutes without readings
    done = [tracker.update(later + timedelta(minutes=m), 61.0) for m in range(40)]
    assert not any(done)
    assert tracker.last_cycle is None


def test_the_sun_before_the_deadline_wins_over_a_cheaper_grid_hour() -> None:
    start = T0.replace(hour=0)
    slots = 36 * 4
    buy = [0.20] * slots
    buy[3 * 4 : 4 * 4] = [0.02] * 4  # 03:00-04:00 almost free
    surplus = [0.08] * slots  # the sun is worth more exported than that hour
    solar = [0.0] * slots
    solar[12 * 4 : 13 * 4] = [0.35] * 4  # sunny 12:00-13:00
    moment = choose_time(
        start,
        start + timedelta(hours=30),
        slot_minutes=15,
        buy=buy,
        surplus_value=surplus,
        solar_kwh=solar,
        heater_slot_kwh=0.375,
    )
    assert moment == start + timedelta(hours=13)


def _choice(minute: int, *, sunny: bool, deadline_slots: int = 142) -> datetime | None:
    """Choose over 36 hours from a start at ``minute`` past 10:00."""
    start = T0.replace(hour=10, minute=minute)
    slots = 36 * 4
    hours = [(start + timedelta(minutes=15 * slot)).hour for slot in range(slots)]
    solar = [0.0] * slots
    if sunny:
        solar = [0.35 if hour == 13 else 0.0 for hour in hours]
    return choose_time(
        start,
        start + timedelta(minutes=15 * deadline_slots),
        slot_minutes=15,
        buy=[0.08 if hour == 3 else 0.20 for hour in hours],  # 03:00-04:00 cheap
        surplus_value=[0.05] * slots,
        solar_kwh=solar,
        heater_slot_kwh=0.375,
    )


@pytest.mark.parametrize("minute", [0, 15, 30, 45])
def test_a_deadline_inside_the_horizon_whatever_the_quarter(minute: int) -> None:
    """The deadline two slots before the end of the horizon is inside it.

    Whether a whole hour falls between the deadline and the end of the
    horizon depends on the quarter the plan starts at; the grid hour must
    not.
    """
    day = T0.replace(hour=0, minute=0)
    # No sun: the cheapest grid hour, 03:00-04:00 of the next day.
    assert _choice(minute, sunny=False) == day + timedelta(days=1, hours=4)
    # With sun: the sunny hour comes first (13:00-14:00 today).
    assert _choice(minute, sunny=True) == day + timedelta(hours=14)


@pytest.mark.parametrize("minute", [0, 15, 30, 45])
@pytest.mark.parametrize("beyond", [0, 1, 4 * 24])
def test_a_deadline_beyond_the_horizon_never_takes_the_grid(
    minute: int, beyond: int
) -> None:
    """At the end of the horizon or after it: the sun may still come."""
    assert _choice(minute, sunny=False, deadline_slots=144 + beyond) is None
    assert _choice(minute, sunny=True, deadline_slots=144 + beyond) is not None
