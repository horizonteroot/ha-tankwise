"""Recalibration: when a heating to the cut-off is needed, tried and given up."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from tankwise_model.optimizer import PlanInput, optimise
from tankwise_model.recalibration import (
    MAX_FAILURES,
    REASON_DATA_GAP,
    REASON_NO_CUTOFF,
    SOURCE_ANTI_LEGIONELLA,
    SOURCE_GRID,
    SOURCE_SUN,
    UNCERTAIN_DELAY,
    Need,
    Recalibration,
    Result,
    Status,
    first_difference,
    full_charge_slot,
    need,
    stretch_energy,
)

TZ = ZoneInfo("Europe/Berlin")
NOW = datetime(2026, 3, 24, 8, 0, tzinfo=TZ)
GAP = Need(REASON_DATA_GAP, "data_gap@1")
HOUR = timedelta(hours=1)


def _step(
    state: Recalibration,
    now: datetime = NOW,
    *,
    max_cost: float = 0.5,
    why: Need | None = GAP,
    blocked: bool = False,
    stable: bool = True,
    last_cutoff: datetime | None = None,
) -> bool:
    return state.update(
        now,
        now.date(),
        max_cost=max_cost,
        need=why,
        blocked=blocked,
        stable=stable,
        last_cutoff=last_cutoff,
    )


def _attempt(state: Recalibration, now: datetime, result: Result) -> None:
    """One whole attempt at ``now``: planned, started and ended."""
    _step(state, now)
    state.plan(now, now, 0.1, SOURCE_GRID)
    assert state.due(now)
    state.start(now, now.date())
    state.finish(now + HOUR, result)


def test_needed_after_half_a_day_uncertain_by_a_data_gap() -> None:
    since = NOW - UNCERTAIN_DELAY

    def reason(now: datetime, why: str | None, due: bool = False) -> str | None:
        found = need(
            now,
            uncertain_reason=why,
            uncertain_since=since,
            calibration_due=due,
            last_cutoff=None,
        )
        return None if found is None else found.reason

    assert reason(NOW - timedelta(minutes=1), REASON_DATA_GAP) is None
    assert reason(NOW, REASON_DATA_GAP) == REASON_DATA_GAP
    # Uncertain for another reason: a cut-off would not settle it.
    assert reason(NOW, "few_loss_windows") is None
    assert reason(NOW, None) is None
    # No cut-off for the days of the options.
    assert reason(NOW, None, due=True) == REASON_NO_CUTOFF


def test_off_without_a_cost_limit() -> None:
    state = Recalibration()
    assert not _step(state, max_cost=0.0)
    assert state.status is Status.OFF
    assert not state.eligible
    assert not state.should_evaluate(NOW)
    assert not state.due(NOW)


def test_waits_until_it_may_and_the_probe_is_stable() -> None:
    state = Recalibration()
    _step(state, why=None)
    assert state.status is Status.NOT_NEEDED
    for blocked, stable in ((True, True), (False, False)):
        _step(state, blocked=blocked, stable=stable)
        assert state.status is Status.WAITING
        assert not state.should_evaluate(NOW)
    _step(state)
    assert state.status is Status.WAITING
    assert state.should_evaluate(NOW)


def test_planned_then_run_to_the_cut_off() -> None:
    state = Recalibration()
    _step(state)
    when = NOW + 3 * HOUR
    assert state.plan(NOW, when, 0.12, SOURCE_SUN)
    assert not state.plan(NOW, when, 0.12, SOURCE_SUN)  # nothing new to log
    assert state.status is Status.PLANNED
    assert state.own_target
    # Worked out again an hour later, or at once when the prices change.
    assert not state.should_evaluate(NOW + timedelta(minutes=30))
    assert state.should_evaluate(NOW + timedelta(minutes=30), force=True)
    assert state.should_evaluate(NOW + HOUR)
    assert not state.due(when - timedelta(minutes=1))
    _step(state, when)
    assert state.due(when)

    attempt = state.start(when, when.date())
    assert state.status is Status.RUNNING
    assert attempt.reason == REASON_DATA_GAP
    state.account(0.4, 0.10)
    assert not state.over_budget
    cut = when + timedelta(minutes=20)
    done = state.finish(cut, Result.CUTOFF)
    assert done is not None
    assert (done.energy_kwh, round(done.cost, 3)) == (0.4, 0.04)
    assert state.failures == 0
    # The cut-off settles the model: nothing is needed any more.
    _step(state, cut, why=None, last_cutoff=cut)
    assert state.status is Status.NOT_NEEDED
    assert state.attributes()["last_recalibration"]["result"] == "cutoff"


def test_with_something_already_planned_no_target_of_its_own() -> None:
    state = Recalibration()
    _step(state)
    state.plan(NOW, NOW + HOUR, 0.0, SOURCE_ANTI_LEGIONELLA)
    assert state.status is Status.PLANNED
    assert not state.own_target


def test_too_expensive_is_looked_at_again() -> None:
    state = Recalibration()
    _step(state)
    state.too_expensive(NOW, 0.8)
    _step(state, NOW + timedelta(minutes=1))
    assert state.status is Status.TOO_EXPENSIVE
    assert state.attributes()["recalibration_estimated_cost"] == 0.8
    assert not state.due(NOW + HOUR)
    assert state.should_evaluate(NOW + HOUR)
    state.plan(NOW + HOUR, NOW + 2 * HOUR, 0.2, SOURCE_GRID)
    assert state.status is Status.PLANNED


def test_stops_at_the_cost_limit() -> None:
    state = Recalibration()
    _step(state, max_cost=0.2)
    state.plan(NOW, NOW, 0.1, SOURCE_GRID)
    state.start(NOW, NOW.date())
    state.account(0.5, 0.25)
    assert not state.over_budget
    state.account(0.4, 0.25)
    assert state.over_budget
    state.finish(NOW + HOUR, Result.BUDGET)
    assert state.failures == 1


def test_one_attempt_a_day() -> None:
    state = Recalibration()
    _attempt(state, NOW, Result.TIMEOUT)
    _step(state, NOW + 3 * HOUR)
    assert state.status is Status.WAITING
    assert not state.should_evaluate(NOW + 3 * HOUR)
    _step(state, NOW + timedelta(days=1))
    assert state.should_evaluate(NOW + timedelta(days=1))


def test_gives_up_after_three_attempts_without_a_cut_off() -> None:
    state = Recalibration()
    for day in range(MAX_FAILURES):
        _attempt(state, NOW + timedelta(days=day), Result.TIMEOUT)
    later = NOW + timedelta(days=MAX_FAILURES)
    assert _step(state, later)  # told once
    assert not _step(state, later + HOUR)
    assert state.status is Status.GIVEN_UP
    assert not state.should_evaluate(later + HOUR)
    # Still given up after a restart, and not told again.
    restored = Recalibration.from_dict(state.as_dict())
    assert not _step(restored, later + HOUR)
    assert restored.status is Status.GIVEN_UP
    # A cut-off, whoever heated, or a new reason: tried again.
    _step(restored, later + 2 * HOUR, last_cutoff=later + HOUR)
    assert restored.status is Status.WAITING
    assert not _step(state, later + HOUR, why=Need(REASON_NO_CUTOFF, "other"))
    assert state.status is Status.WAITING


def test_an_interruption_is_not_a_failure() -> None:
    state = Recalibration()
    _attempt(state, NOW, Result.INTERRUPTED)
    assert state.failures == 0
    assert state.last is not None
    assert state.last.result is Result.INTERRUPTED


def test_an_attempt_in_progress_survives_a_restart() -> None:
    state = Recalibration()
    _step(state)
    state.plan(NOW, NOW, 0.1, SOURCE_GRID)
    state.start(NOW, NOW.date())
    state.account(0.3, 0.2)

    restored = Recalibration.from_dict(state.as_dict())
    assert restored.running is not None
    assert restored.running.started == NOW
    assert restored.running.cost == state.running.cost
    _step(restored, NOW + timedelta(minutes=5))
    assert restored.status is Status.RUNNING
    restored.finish(NOW + HOUR, Result.TIMEOUT)
    # Not repeated today.
    _step(restored, NOW + 2 * HOUR)
    assert not restored.should_evaluate(NOW + 2 * HOUR)


def test_a_planned_time_missed_is_chosen_again() -> None:
    state = Recalibration()
    _step(state)
    state.plan(NOW, NOW + HOUR, 0.1, SOURCE_GRID)
    _step(state, NOW + 3 * HOUR)
    assert state.status is Status.WAITING
    assert state.should_evaluate(NOW + 3 * HOUR)


# ---------------------------------------------------------------------------
# The plan
# ---------------------------------------------------------------------------

SLOTS = 96


def _input(**changes) -> PlanInput:
    data = PlanInput(
        start=NOW.replace(hour=0),
        initial_temperature=50.0,
        volume_l=100,
        mains_temperature=14.0,
        ambient_temperature=20.0,
        comfort_temperature=38.0,
        shower_temperature=40.0,
        max_temperature=62.0,
        heater_power_w=1500,
        capacity_factor=1.0,
        usable_factor=1.0,
        ua_w_per_k=1.0,
        buy=[0.20] * 40 + [0.05] * 4 + [0.20] * (SLOTS - 44),
        surplus_value=[0.06] * SLOTS,
        demand_kwh=[0.0] * SLOTS,
    )
    return replace(data, **changes)


def test_the_plan_fills_the_tank_for_the_chosen_slot() -> None:
    base = optimise(_input())
    assert base.slots[44].temperature < 61.0

    plan = optimise(_input(full_target=44))
    assert plan.slots[44].temperature >= 61.5
    assert full_charge_slot(plan, 62.0) is not None
    # Bought in the cheap hour just before, and it is not a risk of the plan.
    assert sum(slot.grid_kwh for slot in plan.slots[40:44]) > 1.0
    assert not plan.at_risk
    assert 0 <= plan.cost - base.cost < 0.15


def test_the_plan_fills_the_tank_with_the_sun_when_there_is_some() -> None:
    solar = [0.0] * SLOTS
    for index in range(48, 60):
        solar[index] = 0.375
    base = optimise(_input(solar_kwh=solar))
    plan = optimise(_input(solar_kwh=solar, full_target=60))
    assert plan.slots[60].temperature >= 61.5
    # Nothing more bought for it: the sun fills the tank.
    assert plan.grid_kwh <= base.grid_kwh + 1e-6


def test_no_target_no_change() -> None:
    assert optimise(_input()) == optimise(_input(full_target=None))


# ---------------------------------------------------------------------------
# 0.33.1: the time holds, the wait ends, the limit is the sum
# ---------------------------------------------------------------------------


def _own(state: Recalibration, now: datetime, when: datetime, begins: datetime) -> None:
    """A time of its own: 0.20 € of fill and 0.10 € of final stretch."""
    _step(state, now)
    state.plan(now, when, 0.30, SOURCE_GRID, fill_cost=0.20, fill_begins=begins)


def test_a_time_holds_from_the_fill_to_an_hour_after_it() -> None:
    state = Recalibration()
    when, begins = NOW + 6 * HOUR, NOW + 5 * HOUR
    _own(state, NOW, when, begins)
    # Far from it: worked out again each hour, and at once with new prices.
    assert not state.should_evaluate(NOW + timedelta(minutes=30))
    assert state.should_evaluate(NOW + timedelta(minutes=30), force=True)
    assert state.should_evaluate(NOW + HOUR)
    # In the hour before the fill: with every plan (its cost is the one of
    # the last plan before it starts).
    state.evaluated = begins - timedelta(minutes=15)
    assert state.should_evaluate(begins - timedelta(minutes=1))
    # From the fill on it is not worked out again, whatever the prices.
    for moment in (begins, when - timedelta(minutes=1), when, when + HOUR):
        _step(state, moment)
        assert state.held(moment)
        assert not state.should_evaluate(moment, force=True)
        assert state.own_target
        assert state.planned == when
    assert state.due(when)


def test_any_source_holds_from_its_time() -> None:
    """The planner runs before the controller: it must find the time there."""
    state = Recalibration()
    _step(state)
    state.plan(NOW, NOW + HOUR, 0.1, SOURCE_ANTI_LEGIONELLA)
    assert state.should_evaluate(NOW + timedelta(minutes=59), force=True)
    assert not state.should_evaluate(NOW + HOUR, force=True)
    assert not state.should_evaluate(NOW + 2 * HOUR, force=True)
    assert state.due(NOW + 2 * HOUR)


def test_a_block_during_the_fill_does_not_drop_the_time() -> None:
    state = Recalibration()
    when, begins = NOW + 2 * HOUR, NOW + HOUR
    _own(state, NOW, when, begins)
    # Before the fill a block drops it: nothing was paid.
    _step(state, NOW + timedelta(minutes=30), blocked=True)
    assert state.status is Status.WAITING
    _own(state, NOW + timedelta(minutes=40), when, begins)
    # During the fill (the guardian heats a while, the probe hiccups) it
    # cannot start, but the time stands and the plan keeps its target.
    _step(state, begins + timedelta(minutes=10), blocked=True)
    assert (state.status, state.planned) == (Status.PLANNED, when)
    assert state.own_target
    assert not state.due(when)
    _step(state, when)
    assert state.due(when)


def test_another_reason_keeps_what_is_planned() -> None:
    """No cut-off for days, and then the gap is half a day old: one heating."""
    state = Recalibration()
    when = NOW + 2 * HOUR
    _step(state, why=Need(REASON_NO_CUTOFF, "no_cutoff@never"))
    state.plan(NOW, when, 0.3, SOURCE_GRID, fill_cost=0.2, fill_begins=NOW + HOUR)
    since = state.possible_since
    _step(state, NOW + HOUR + timedelta(minutes=30))
    assert (state.reason, state.planned) == (REASON_DATA_GAP, when)
    assert state.fill_cost == 0.2
    assert state.possible_since == since


def test_a_fill_that_ends_in_no_attempt_is_the_attempt_of_the_day() -> None:
    state = Recalibration()
    when, begins = NOW + 2 * HOUR, NOW + HOUR
    _own(state, NOW, when, begins)
    # The tank was filled, and an hour after the time nothing has started.
    _step(state, when + HOUR)
    assert state.status is Status.PLANNED
    after = when + HOUR + timedelta(minutes=1)
    _step(state, after)
    assert state.status is Status.WAITING
    missed = state.missed
    assert missed is state.last
    assert missed.result is Result.MISSED
    assert (missed.fill_cost, missed.cost, missed.total_cost) == (0.20, 0.0, 0.20)
    assert state.last_attempt_day == after.date()
    assert state.failures == 1
    assert not state.should_evaluate(after + 3 * HOUR)
    # The next day it may be tried again.
    _step(state, NOW + timedelta(days=1))
    assert state.should_evaluate(NOW + timedelta(days=1))


def test_a_time_never_reached_without_a_fill_is_no_attempt() -> None:
    state = Recalibration()
    _step(state)
    state.plan(NOW, NOW + HOUR, 0.1, SOURCE_ANTI_LEGIONELLA)
    _step(state, NOW + 2 * HOUR + timedelta(minutes=1))
    assert state.status is Status.WAITING
    assert state.last is None
    assert state.last_attempt_day is None
    assert state.should_evaluate(NOW + 2 * HOUR + timedelta(minutes=1))


def test_the_wait_for_a_full_charge_is_a_day_from_needed_and_possible() -> None:
    state = Recalibration()
    _step(state, blocked=True)
    assert state.possible_since is None
    assert not state.wait_over(NOW + timedelta(days=3))
    first = NOW + 2 * HOUR
    _step(state, first)
    assert state.possible_since == first
    # Blocks and attempts in between do not start it again.
    _step(state, first + HOUR, blocked=True)
    _step(state, first + 2 * HOUR)
    assert state.possible_since == first
    assert not state.wait_over(first + timedelta(hours=23, minutes=59))
    assert state.wait_over(first + timedelta(hours=24))
    # It survives a restart, and ends with the need.
    restored = Recalibration.from_dict(state.as_dict())
    assert restored.possible_since == first
    _step(state, first + 3 * HOUR, why=None)
    assert state.possible_since is None


def test_the_limit_is_for_the_fill_plus_the_final_stretch() -> None:
    state = Recalibration()
    when, begins = NOW + 2 * HOUR, NOW + HOUR
    _own(state, NOW, when, begins)
    _step(state, when)
    attempt = state.start(when, when.date())
    assert attempt.fill_cost == 0.20
    state.account(1.0, 0.25)  # 0.25 € of final stretch
    assert attempt.total_cost == pytest.approx(0.45)
    assert not state.over_budget  # the limit is 0.50
    state.account(0.2, 0.25)
    assert state.running.cost < 0.5 <= state.running.total_cost
    assert state.over_budget
    # A restart in the middle keeps both parts.
    restored = Recalibration.from_dict(state.as_dict())
    assert restored.running.fill_cost == 0.20
    assert restored.running.total_cost == pytest.approx(0.50)
    restored.max_cost = 0.5
    assert restored.over_budget
    done = state.finish(when + HOUR, Result.BUDGET)
    assert done.as_dict()["total_cost"] == pytest.approx(0.50)


def test_without_a_fill_only_the_stretch_counts() -> None:
    """With a full charge of the plan, or started before the fill began."""
    state = Recalibration()
    _own(state, NOW, NOW + 2 * HOUR, NOW + HOUR)
    attempt = state.start(NOW + timedelta(minutes=30), NOW.date())
    assert attempt.fill_cost == 0


def test_the_limit_set_to_zero_stops_the_attempt() -> None:
    state = Recalibration()
    _own(state, NOW, NOW, NOW)
    _step(state, NOW)
    state.start(NOW, NOW.date())
    assert not state.over_budget
    _step(state, NOW + timedelta(minutes=1), max_cost=0.0)
    assert state.status is Status.RUNNING
    assert state.over_budget
    state.finish(NOW + timedelta(minutes=1), Result.INTERRUPTED)
    assert state.failures == 0
    _step(state, NOW + timedelta(minutes=2), max_cost=0.0)
    assert state.status is Status.OFF


def test_the_final_stretch_is_learned_from_the_attempts() -> None:
    assert stretch_energy(100, 1.0) == pytest.approx(0.581, abs=0.001)
    state = Recalibration()
    assert state.stretch_kwh is None
    # One that did not reach the cut-off: it takes at least that much.
    _attempt(state, NOW, Result.TIMEOUT)
    assert state.stretch_kwh == 0
    _step(state, NOW + timedelta(days=1))
    state.plan(NOW + timedelta(days=1), NOW + timedelta(days=1), 0.1, SOURCE_GRID)
    state.start(NOW + timedelta(days=1), (NOW + timedelta(days=1)).date())
    state.account(0.9, 0.2)
    state.finish(NOW + timedelta(days=1, hours=1), Result.BUDGET)
    assert state.stretch_kwh == 0.9
    # One that did: what it took.
    day = NOW + timedelta(days=2)
    _step(state, day)
    state.plan(day, day, 0.1, SOURCE_GRID)
    state.start(day, day.date())
    state.account(0.3, 0.2)
    state.finish(day + HOUR, Result.CUTOFF)
    assert state.stretch_kwh == 0.3
    assert Recalibration.from_dict(state.as_dict()).stretch_kwh == 0.3


def test_a_store_of_0_33_0_is_read() -> None:
    """Without the new fields: no fill, no wait started, nothing learned."""
    state = Recalibration()
    _own(state, NOW, NOW + HOUR, NOW)
    data = state.as_dict()
    for key in ("fill_cost", "fill_begins", "possible_since", "stretch_kwh"):
        del data[key]
    restored = Recalibration.from_dict(data)
    assert (restored.fill_cost, restored.fill_begins) == (0.0, None)
    assert restored.possible_since is None
    assert restored.stretch_kwh is None
    assert restored.planned == NOW + HOUR


def test_first_difference_of_two_plans() -> None:
    base = optimise(_input(buy=[0.20] * SLOTS))
    target = optimise(_input(buy=[0.20] * SLOTS, full_target=40))
    first = first_difference(target, base)
    assert first is not None and 30 < first < 40
    assert first_difference(base, base) is None
