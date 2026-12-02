"""Useful litres on the real history of 28/11 - 2/12 (0.16.4).

On 2/12 at 04:00 the tank had a 33 °C mean after the evening showers. The
model counted every degree above the mains water: 62 L. The morning brought
five shortages (2, 2, 5, 25 and 5 L, almost all below 38 °C). The layered
profile counts only the water above the comfort temperature: a few litres,
less than the morning's draws. On the morning of 1/12 and the evenings of
1/12 and 2/12 (from 62-64 °C) there were no shortages, and the litres it
counts cover the draws.

Skipped unless the anonymised export of those days is in
``tests/fixtures/history_*``.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
import json

import pytest

from custom_components.tankwise.model.replay import (
    ROLE_HOT_WATER_VOLUME,
    ROLE_OUTLET_TEMPERATURE,
    replay,
)
from custom_components.tankwise.model.tank import (
    SHORTAGE_MARGIN_STEP_L,
    TankModel,
    TankParams,
    TankState,
)
from custom_components.tankwise.model.water import mains_water_temperature

from .history import find_export, load

EXPORT = find_export(roles=(ROLE_HOT_WATER_VOLUME, ROLE_OUTLET_TEMPERATURE))
COVERS = EXPORT is not None and date.fromisoformat(
    json.loads((EXPORT / "manifest.json").read_text(encoding="utf-8"))["end"]
) >= date(2026, 12, 2)
pytestmark = pytest.mark.skipif(not COVERS, reason="no export up to 2/12")
TANK_SINCE = datetime(2026, 11, 28, 22, 24, 17, tzinfo=UTC)
METER_INVALID = [
    (
        datetime(2026, 11, 28, 21, 0, tzinfo=UTC),
        datetime(2026, 11, 29, 13, 22, tzinfo=UTC),
    )
]


@pytest.fixture(scope="module")
def run() -> tuple[TankModel, list[tuple[datetime, TankState]]]:
    """Two imports, the second with the outlet calibration of the first."""
    assert EXPORT is not None
    history = load(EXPORT)

    def params_at(moment: datetime) -> TankParams:
        day = moment.astimezone(history.tz).date()
        return TankParams(
            mains_temperature=mains_water_temperature("balearic_islands", day),
            cutoff_temperature=68.0,
            probe_at_top=False,
        )

    first = TankModel()
    replay(
        history.series,
        params_at,
        model=first,
        active_modes=("Auto", "Manual"),
        tank_since=TANK_SINCE,
        meter_invalid=METER_INVALID,
    )
    model = TankModel()
    model.outlet_calibration.samples = list(first.outlet_calibration.samples)
    states: list[tuple[datetime, TankState]] = []
    replay(
        history.series,
        params_at,
        model=model,
        on_sample=lambda sample, state, _values: states.append(
            (sample.timestamp, state)
        ),
        active_modes=("Auto", "Manual"),
        tank_since=TANK_SINCE,
        meter_invalid=METER_INVALID,
    )
    return model, states


def _at(states, moment: datetime) -> TankState:
    return [state for when, state in states if when <= moment][-1]


def _drawn(model: TankModel, start: datetime, hours: float):
    """Litres drawn in a session, and whether any draw was a shortage."""
    end = start + timedelta(hours=hours)
    draws = [d for d in model.consumptions if start <= d.start < end]
    return sum(d.liters or 0 for d in draws), any(d.shortage for d in draws)


def test_the_tepid_morning_of_2_12_holds_a_few_litres(run) -> None:
    model, states = run
    state = _at(states, datetime(2026, 12, 2, 3, 0, tzinfo=UTC))  # 04:00
    assert state.stratified
    assert 32 < state.equivalent_temperature < 35
    span = 40 - state.mains_temperature
    before = (
        state.usable_factor
        * 100
        * (state.equivalent_temperature - state.mains_temperature)
        / span
    )
    assert before > 60  # the count of 0.16.3
    assert state.liters_available < 15
    # The hot layer of the evening (about 50 °C) mixed overnight: about 40 °C.
    assert state.top_temperature < 41
    liters, shortage = _drawn(model, datetime(2026, 12, 2, 4, 0, tzinfo=UTC), 3)
    assert liters >= 35
    assert shortage
    # The shortage is foreseen: less than the morning's draws.
    assert state.liters_available < liters - 20


@pytest.mark.parametrize(
    "start",
    [
        datetime(2026, 12, 1, 5, 0, tzinfo=UTC),  # morning of 1/12
        datetime(2026, 12, 1, 18, 15, tzinfo=UTC),  # evening of 1/12
        datetime(2026, 12, 2, 17, 25, tzinfo=UTC),  # evening of 2/12
    ],
)
def test_hot_sessions_are_covered(run, start: datetime) -> None:
    model, states = run
    state = _at(states, start)
    assert state.top_temperature > 58
    liters, shortage = _drawn(model, start, 3.5)
    assert liters >= 25
    assert not shortage
    assert state.liters_available > liters


def test_the_morning_of_2_12_raised_the_margin(run) -> None:
    """Its shortages (one session), and nothing learned from them for k_use:
    2 L draws (the pipe's water), draws while heating, and a profile that
    already held almost nothing (nothing to compare)."""
    model, _states = run
    assert model.margin_liters >= SHORTAGE_MARGIN_STEP_L
    assert model.margin_state["last_raise"].startswith("2026-12-02")
    assert model.outlet_usable_samples == []
