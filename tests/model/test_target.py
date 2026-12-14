"""Target temperature: what the tank is heated to, and who decides it (0.21)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from tankwise_model.control import DegradedTarget
from tankwise_model.optimizer import Plan, PlanSlot
from tankwise_model.target import (
    HeatOrigin,
    TargetSource,
    current_target,
    heating_runs,
)

START = datetime(2026, 12, 2, 2, 0, tzinfo=UTC)
SLOT = timedelta(minutes=15)


def _plan(
    temperatures: list[float],
    *,
    grid: dict[int, float] | None = None,
    solar: dict[int, float] | None = None,
    rescue: tuple[int, ...] = (),
    legionella: tuple[datetime, float, float] | None = None,
) -> Plan:
    slots = [
        PlanSlot(
            start=START + index * SLOT,
            grid_kwh=(grid or {}).get(index, 0.0),
            solar_kwh=(solar or {}).get(index, 0.0),
            solar_allowed=True,
            demand_kwh=0.0,
            temperature=temperature,
            useful_liters=0.0,
            cost=0.0,
            rescue=index in rescue,
            block=None,
            shortfall_kwh=0.0,
        )
        for index, temperature in enumerate(temperatures)
    ]
    return Plan(slots=slots, legionella=legionella)


def _target(now: datetime, plan: Plan | None, **kwargs):
    return current_target(
        now, plan=plan, cutoff_temperature=65.5, max_temperature=72.0, **kwargs
    )


# 31 °C at 02:00; the plan heats from the grid 04:15 - 05:00 up to 42 °C.
GRID_PLAN = _plan(
    [31.0] * 9 + [31.0, 34.7, 38.4, 42.0, 41.9, 41.8],
    grid={9: 0.385, 10: 0.385, 11: 0.385},
)


def test_plan_heating_scheduled() -> None:
    target = _target(START, GRID_PLAN)
    assert target.source is TargetSource.PLAN
    assert target.temperature == 42.0
    assert target.start == START + 9 * SLOT
    assert target.end == START + 12 * SLOT
    assert target.origin is HeatOrigin.GRID
    assert target.energy_kwh == 0.385 * 3


def test_plan_heating_in_progress_has_no_start() -> None:
    target = _target(START + 10 * SLOT, GRID_PLAN)
    assert target.source is TargetSource.PLAN
    assert target.temperature == 42.0
    assert target.start is None
    assert target.end == START + 12 * SLOT


def test_a_rescue_recharge_is_told_apart() -> None:
    plan = _plan([40.0, 40.0, 45.0, 45.0], grid={1: 0.4}, rescue=(1,))
    assert _target(START, plan).origin is HeatOrigin.RESCUE


def test_boost_wins_over_the_plan() -> None:
    end = START + timedelta(minutes=50)
    target = _target(START, GRID_PLAN, boost_target=60.0, boost_end=end)
    assert target.source is TargetSource.BOOST
    assert target.temperature == 60.0
    assert target.start is None and target.end == end
    assert target.origin is HeatOrigin.BOOST


def test_a_boost_never_goes_over_the_safety_maximum() -> None:
    target = current_target(
        START,
        plan=None,
        cutoff_temperature=65.5,
        max_temperature=58.0,
        boost_target=60.0,
    )
    assert target.temperature == 58.0


def test_anti_legionella_heating() -> None:
    due = START + 4 * SLOT
    plan = _plan(
        [50.0, 50.0, 55.0, 60.0, 64.5, 64.0],
        grid={1: 0.4, 2: 0.4, 3: 0.4},
        legionella=(due, 64.5, 64.5),
    )
    target = _target(START, plan)
    assert target.source is TargetSource.ANTI_LEGIONELLA
    assert target.temperature == 64.5
    assert target.start == START + SLOT
    # A heating long before the cycle is an ordinary one of the plan.
    later = _plan(
        [31.0, 31.0, 36.0, 42.0] + [41.0] * 30,
        grid={1: 0.4, 2: 0.4},
        legionella=(START + 30 * SLOT, 64.5, 64.5),
    )
    assert _target(START, later).source is TargetSource.PLAN


def test_idle_with_the_surplus_expected_next() -> None:
    """Nothing from the grid: the surplus the plan counts on, with its time."""
    plan = _plan(
        [60.4] * 4 + [60.0, 61.5, 63.2, 64.7, 64.6],
        solar={4: 0.2, 5: 0.3, 6: 0.3, 7: 0.01},
    )
    target = _target(START, plan)
    assert target.source is TargetSource.IDLE
    assert target.temperature == 64.7
    assert target.start == START + 4 * SLOT
    assert target.end == START + 7 * SLOT  # the trickle of slot 7 is no heating
    assert target.origin is HeatOrigin.SOLAR
    # Once the surplus heats, it is the heating of the plan in progress.
    heating = _target(START + 5 * SLOT, plan)
    assert heating.source is TargetSource.PLAN
    assert heating.start is None and heating.origin is HeatOrigin.SOLAR


def test_idle_with_nothing_expected_is_the_thermostat() -> None:
    target = _target(START, _plan([60.4] * 8))
    assert target.source is TargetSource.IDLE
    assert target.temperature == 65.5
    assert target.start is None and target.end is None and target.origin is None
    # No plan at all (no prices yet): the same.
    assert _target(START, None).source is TargetSource.IDLE


def test_surplus_the_plan_sells_is_not_a_heating() -> None:
    plan = _plan([60.0] * 4, solar={1: 0.3})
    plan.slots[1] = PlanSlot(
        **{
            **{
                name: getattr(plan.slots[1], name)
                for name in PlanSlot.__dataclass_fields__
            },
            "solar_allowed": False,
        }
    )
    assert heating_runs(plan) == []


def test_without_a_plan_the_degraded_rule_gives_the_target() -> None:
    due = START + timedelta(hours=3)
    start = START + timedelta(hours=2)
    waiting = DegradedTarget(
        heat=False, target=55.0, name="Morning", due=due, start=start
    )
    target = _target(START, None, degraded=waiting)
    assert target.source is TargetSource.PLAN
    assert (target.temperature, target.start, target.end) == (55.0, start, due)
    heating = DegradedTarget(
        heat=True, target=70.0, name="Morning", due=due, start=START
    )
    target = _target(START, None, degraded=heating)
    assert target.temperature == 65.5  # never above the thermostat cut-off
    assert target.start is None
