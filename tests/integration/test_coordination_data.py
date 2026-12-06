"""Payloads of TankWise's data messages (phase 3 of docs/coordination-protocol.md)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from custom_components.tankwise import coordination_data as data
from custom_components.tankwise.model.optimizer import BlockResult, Plan, PlanSlot

START = datetime(2026, 11, 18, 9, 0, tzinfo=UTC)
STEP = timedelta(minutes=15)


def _slot(
    index: int,
    *,
    grid: float = 0.0,
    cost: float = 0.0,
    solar: bool = True,
    temperature: float = 45.0,
    shortfall: float = 0.0,
) -> PlanSlot:
    return PlanSlot(
        start=START + STEP * index,
        grid_kwh=grid,
        solar_kwh=0.0,
        solar_allowed=solar,
        demand_kwh=0.0,
        temperature=temperature,
        useful_liters=50.0,
        cost=cost,
        rescue=False,
        block=None,
        shortfall_kwh=shortfall,
    )


def _block(start: datetime, required: float) -> BlockResult:
    return BlockResult(
        id="evening@1",
        name="Evening",
        start=start,
        required_temperature=required,
        predicted_temperature=50.0,
        predicted_liters=40.0,
        rescue_kwh=0.0,
        rescue_cost=0.0,
        shortfall_kwh=0.0,
    )


def test_heater_need_targets_the_next_block() -> None:
    """The energy up to the block's temperature, capped at the cut-off."""
    plan = Plan(
        slots=[_slot(0)], blocks=[_block(START + timedelta(hours=8), required=62.0)]
    )
    need = data.heater_need(
        START,
        plan,
        temperature=51.0,
        cutoff=65.0,
        floor_temperature=40.0,
        heat_capacity=0.116,
    )
    assert need["target_temperature"] == 62.0
    assert need["energy_kwh"] == round(0.116 * 11, 2)
    assert need["deadline"] is not None
    assert need["full"] is False


def test_heater_need_without_a_block_and_full_tank() -> None:
    """No block: the floor and no deadline. Near the cut-off: full."""
    need = data.heater_need(
        START,
        None,
        temperature=64.5,
        cutoff=65.0,
        floor_temperature=40.0,
        heat_capacity=0.116,
    )
    assert need == {
        "energy_kwh": 0.0,
        "deadline": None,
        "target_temperature": 40.0,
        "tank_temperature": 64.5,
        "full": True,
    }
    assert (
        data.capacity_now(heater_power_w=1500, full=True, off=False, wanted_w=900)[
            "max_w"
        ]
        == 0
    )


def test_urgency_levels() -> None:
    """Critical only for the plan's own reasons; soon while it needs the sun."""
    plan = Plan(slots=[_slot(0), _slot(1, shortfall=0.5)])
    critical = data.urgency(plan, ["demand"], "low")
    assert critical["level"] == "critical"
    assert critical["reason"] == "demand"
    assert critical["until"] is not None
    assert data.urgency(plan, ["regulator_unavailable"], "high") == {
        "level": "soon",
        "reason": "solar_needed",
        "until": None,
    }
    assert data.urgency(None, [], "low")["level"] == "none"


def test_solar_value_prices_the_later_grid_heating() -> None:
    """Sun before a grid heating saves its price; after it, or with no room, 0."""
    slots = [_slot(i) for i in range(4)]  # 09:00, free
    slots += [_slot(4 + i, solar=False) for i in range(4)]  # 10:00, surplus sold
    slots += [_slot(8 + i, grid=0.375, cost=0.075) for i in range(4)]  # 11:00, grid
    slots += [_slot(12 + i, temperature=65.0) for i in range(4)]  # 12:00, full
    values = data.solar_value(Plan(slots=slots), cutoff=65.0)["hours"]
    assert list(values.values()) == [0.2, 0.0, 0.0, 0.0]


def test_grid_heating_plan_power() -> None:
    """A run of grid slots gives its period and mean power."""
    slots = [_slot(0), _slot(1, grid=0.375, cost=0.07), _slot(2, grid=0.375), _slot(3)]
    (run,) = data.grid_heating_plan(Plan(slots=slots))["slots"]
    assert run["power_w"] == 1500
    assert datetime.fromisoformat(run["end"]) - datetime.fromisoformat(
        run["start"]
    ) == timedelta(minutes=30)


def test_change_tests() -> None:
    """Small drifts are not changes worth a message."""
    need = {"energy_kwh": 1.0, "deadline": None, "target_temperature": 50.0}
    assert not data.heater_need_changed(need, {**need, "energy_kwh": 1.05})
    assert data.heater_need_changed(need, {**need, "energy_kwh": 1.2})
    assert not data.capacity_changed(
        {"max_w": 1500, "wanted_w": 0}, {"max_w": 1520, "wanted_w": 20}
    )
    assert data.capacity_changed(
        {"max_w": 1500, "wanted_w": 0}, {"max_w": 0, "wanted_w": 0}
    )
    changed = data.values_changed(0.005)
    assert not changed({"hours": {"a": 0.1}}, {"hours": {"a": 0.102}})
    assert changed({"hours": {"a": 0.1}}, {"hours": {"b": 0.1}})
