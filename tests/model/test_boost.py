"""Boost state: end conditions, energy and persistence."""

from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from tankwise_model.boost import (
    SKIP_MARGIN,
    Boost,
    BoostEnd,
    BoostOutcome,
    BoostRecord,
    already_hot,
    hottest,
)

T0 = datetime(2026, 11, 18, 20, 0, tzinfo=ZoneInfo("Europe/Berlin"))


def test_end_reasons() -> None:
    boost = Boost(T0, 60.0, T0 + timedelta(minutes=90), 40.0)
    assert boost.end_reason(T0 + timedelta(minutes=10), 50.0) is None
    assert boost.end_reason(T0 + timedelta(minutes=10), 60.0) is BoostEnd.TARGET
    assert boost.end_reason(T0 + timedelta(minutes=90), 55.0) is BoostEnd.DURATION
    unlimited = Boost(T0, 60.0, None, 40.0)
    assert unlimited.end_reason(T0 + timedelta(hours=5), 55.0) is None
    assert unlimited.end_reason(T0, None) is None


def test_energy_and_cost() -> None:
    boost = Boost(T0, 60.0, None, 40.0)
    boost = boost.account(T0 + timedelta(minutes=1), 1500.0, 0.2)
    boost = boost.account(T0 + timedelta(minutes=2), 1500.0, 0.2)
    assert boost.energy_kwh == pytest.approx(0.05)
    assert boost.cost == pytest.approx(0.01)
    # A long gap (restart) counts at most five minutes.
    boost = boost.account(T0 + timedelta(hours=1), 1500.0, 0.2)
    assert boost.energy_kwh == pytest.approx(0.05 + 0.125)
    assert boost.account(T0 + timedelta(hours=1), None, 0.2) == boost


def test_round_trip() -> None:
    boost = Boost(T0, 61.0, T0 + timedelta(minutes=30), None, 0.4, 0.1, T0)
    assert Boost.from_dict(boost.as_dict()) == boost
    with pytest.raises(ValueError):
        Boost.from_dict({"target": 60})


def test_a_boost_is_not_worth_starting_at_its_target() -> None:
    assert SKIP_MARGIN == 0.5
    # 17/12: the tank at 60.9 °C and a boost to 60 °C.
    assert already_hot(60.9, 60.0)
    assert already_hot(60.0, 60.0)
    assert already_hot(59.5, 60.0)
    assert not already_hot(59.4, 60.0)
    assert not already_hot(None, 60.0)
    # The probe or the mean of the tank, whichever is known and hotter.
    assert hottest(58.2, 60.9) == 60.9
    assert hottest(None, 60.9) == 60.9
    assert hottest(None, None) is None


@pytest.mark.parametrize(
    ("end", "outcome"),
    [
        (BoostEnd.TARGET, "reached_target"),
        (BoostEnd.THERMOSTAT, "thermostat_cutoff"),
        (BoostEnd.DURATION, "deadline"),
        (BoostEnd.SAFETY, "safety"),
        (BoostEnd.CANCELLED, "cancelled"),
    ],
)
def test_record_of_a_finished_boost(end: BoostEnd, outcome: str) -> None:
    deadline = T0 + timedelta(minutes=90)
    boost = Boost(T0, 60.0, deadline, 40.0, 0.4, 0.08, T0)
    record = boost.finished(T0 + timedelta(minutes=20), end, 57.3)
    assert record.outcome.value == outcome
    assert (record.start, record.end) == (T0, T0 + timedelta(minutes=20))
    assert (record.target, record.deadline, record.temperature) == (
        60.0,
        deadline,
        57.3,
    )
    assert (record.energy_kwh, record.cost) == (0.4, 0.08)


def test_record_round_trip() -> None:
    record = BoostRecord(T0, T0, 60.0, BoostOutcome.SKIPPED_ALREADY_HOT, None, 60.9)
    assert BoostRecord.from_dict(record.as_dict()) == record
    with pytest.raises(ValueError):
        BoostRecord.from_dict({**record.as_dict(), "outcome": "other"})
    with pytest.raises(ValueError):
        BoostRecord.from_dict({"target": 60})
