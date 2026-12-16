"""Two coherent cut-offs are enough, and nothing goes beyond them.

The case of 30-11-2026: a new water heater with two cut-offs learned (63.9
and 64.2 °C) kept the configured 68 °C; at full power the model reached
68 °C with the probe at 65.2 °C and the plan predicted 67.8 °C.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest
from tankwise_model.optimizer import optimise
from tankwise_model.replay import (
    ROLE_POWER,
    ROLE_REGULATOR,
    ROLE_TEMPERATURE,
    StateChange,
    replay,
)
from tankwise_model.tank import MEAN_CEILING_TOLERANCE, TankModel

from .simulator import PARAMS, TankSimulator, feed
from .test_optimizer import _input

TZ = ZoneInfo("Europe/Berlin")
TWO = [63.942133632884286, 64.21865461090147]
CONFIGURED = replace(PARAMS, cutoff_temperature=68.0)


def _model(samples: list[float]) -> TankModel:
    model = TankModel()
    model._cutoff_samples = list(samples)
    return model


@pytest.mark.parametrize(
    ("samples", "expected"),
    [
        ([], 68.0),  # nothing observed: the configured one
        ([64.0], 65.0),  # one: the configured one, below the ceiling
        (TWO, (TWO[0] + TWO[1]) / 2),  # two within 1 °C: their mean
        ([62.5, 64.0], 65.0),  # two apart: the configured one, below the ceiling
        ([64.0, 64.5, 63.0], 64.0),  # three: the median
    ],
)
def test_cutoff_temperature(samples: list[float], expected: float) -> None:
    assert _model(samples).cutoff_temperature(CONFIGURED) == pytest.approx(expected)


def test_ceiling_is_the_highest_cutoff_observed_plus_one() -> None:
    assert _model([]).temperature_ceiling(CONFIGURED) == 69.0
    assert _model(TWO).temperature_ceiling(CONFIGURED) == pytest.approx(TWO[1] + 1)


def test_model_never_goes_beyond_the_ceiling_while_heating() -> None:
    """Full power, the model overestimating the heat (as on 30-11-2026)."""
    sim = TankSimulator(
        temperature=45.0, cutoff=75.0, heating_efficiency=0.6, noise=0.3
    )
    model = _model(TWO)
    ceiling = TWO[1] + 1
    # 0.23: the mean stops at the learned cut-off plus a small tolerance.
    mean_ceiling = (TWO[0] + TWO[1]) / 2 + MEAN_CEILING_TOLERANCE
    assert model.mean_ceiling(CONFIGURED) == pytest.approx(mean_ceiling)
    highest = 0.0
    for _ in range(150):
        state = feed(model, sim.run(1, regulator=100.0), CONFIGURED)
        assert state.equivalent_temperature is not None
        highest = max(highest, state.equivalent_temperature)
        assert state.cutoff_temperature <= ceiling
    assert mean_ceiling - 0.2 <= highest <= mean_ceiling + 1e-9  # it reached it


def test_mean_ceiling_before_the_cutoff_is_learned() -> None:
    """One sample or none: the old ceiling (highest reading plus one)."""
    assert _model([]).mean_ceiling(CONFIGURED) == 69.0
    assert _model([64.0]).mean_ceiling(CONFIGURED) == 65.0


def test_plan_never_predicts_beyond_the_cutoff() -> None:
    """The model above the learned cut-off: the plan starts from the cut-off."""
    cutoff = (TWO[0] + TWO[1]) / 2
    plan = optimise(_input(initial_temperature=68.0, max_temperature=cutoff))
    assert max(slot.temperature for slot in plan.slots) <= cutoff + 1e-6


# ---------------------------------------------------------------------------
# The sample is the probe at the cut-off, not three minutes later
# ---------------------------------------------------------------------------

# 29-11-2026 11:15-11:45 (local time): the thermostat cut at 11:36:23 with
# the regulator at 100 %; the probe in the sheath kept rising to 64.75 °C
# for a minute, then fell. The sample learned live was 63.94 °C.
_PROBE = [
    ("11:15:21", 60.71), ("11:16:21", 60.88), ("11:17:21", 61.21),
    ("11:18:51", 61.17), ("11:19:51", 61.33), ("11:20:21", 61.5),
    ("11:21:21", 61.67), ("11:21:51", 61.92), ("11:23:21", 62.08),
    ("11:23:51", 62.25), ("11:25:21", 62.25), ("11:25:51", 62.38),
    ("11:26:21", 62.54), ("11:26:51", 62.75), ("11:27:51", 62.83),
    ("11:28:21", 62.96), ("11:28:51", 63.0), ("11:29:51", 63.08),
    ("11:30:21", 63.25), ("11:30:51", 63.54), ("11:31:21", 63.75),
    ("11:33:21", 63.83), ("11:33:51", 63.96), ("11:34:21", 64.08),
    ("11:34:51", 64.21), ("11:35:21", 64.25), ("11:35:51", 64.33),
    ("11:36:21", 64.46), ("11:36:51", 64.63), ("11:37:21", 64.75),
    ("11:38:21", 64.5), ("11:38:51", 64.25), ("11:39:21", 64.29),
    ("11:39:51", 64.17), ("11:40:21", 64.08), ("11:40:51", 64.21),
    ("11:41:21", 64.25), ("11:41:51", 64.33), ("11:42:21", 64.46),
    ("11:43:21", 64.33), ("11:43:51", 64.21), ("11:44:21", 64.13),
]  # fmt: skip
_LIVE = (datetime(2026, 11, 29, 10, 39, 47, tzinfo=UTC), 63.942133632884286)


def _at(hhmmss: str) -> datetime:
    hour, minute, second = (int(part) for part in hhmmss.split(":"))
    return datetime(2026, 11, 29, hour, minute, second, tzinfo=TZ)


def _series() -> dict[str, list[StateChange]]:
    return {
        ROLE_TEMPERATURE: [StateChange(_at("11:15:00"), 60.63)]
        + [StateChange(_at(moment), value) for moment, value in _PROBE],
        ROLE_POWER: [
            StateChange(_at("11:15:00"), 1550.0),
            StateChange(_at("11:36:23"), 0.0),
        ],
        ROLE_REGULATOR: [
            StateChange(_at("11:15:00"), 100.0),
            StateChange(_at("11:40:20"), 0.0),
        ],
    }


@pytest.mark.parametrize("meter_invalid", [False, True])
def test_reimport_takes_the_probe_at_the_cutoff(meter_invalid: bool) -> None:
    """The real cut-off of 29-11: ~64.6 °C, not 63.9 °C (also in an interval
    where the hot water meter was not valid: the cut-off does not need it)."""
    invalid = [(_at("08:00:00"), _at("14:22:00"))] if meter_invalid else []
    result = replay(_series(), CONFIGURED, end=_at("11:45:00"), meter_invalid=invalid)
    [(moment, value)] = result.model._cutoffs
    assert 64.4 <= value <= 64.8
    assert abs((moment - _LIVE[0]).total_seconds()) <= 120

    # Merged with the running model: the recomputed sample replaces it.
    running = _model([])
    running._cutoffs = [_LIVE]
    result.model.merge_learning(running)
    assert result.model.cutoff_samples == (value,)


def test_ceiling_covers_the_probe_while_still_heating() -> None:
    """30-11-2026: the probe reached 65.2 °C with the element still drawing
    power; the ceiling is at least 66.2 °C with cut-offs at 64.6-64.8 °C."""
    sim = TankSimulator(temperature=60.0, cutoff=75.0, noise=0.0)
    model = _model([64.6, 64.8])
    for _ in range(40):
        feed(model, sim.run(1, regulator=100.0), CONFIGURED)
        if sim.temperature >= 65.2:
            break
    assert model.heating_peak == pytest.approx(65.2, abs=0.3)
    assert model.temperature_ceiling(CONFIGURED) == pytest.approx(
        model.heating_peak + 1
    )
    copy = TankModel.from_dict(model.as_dict())
    assert copy.heating_peak == model.heating_peak
    # A single spike while heating is not the peak.
    spiky = _model([64.6, 64.8])
    for _ in range(3):
        feed(spiky, sim.run(1, regulator=100.0), CONFIGURED)
    spiky.update(replace(sim.step(regulator=100.0), temperature=85.0), CONFIGURED)
    feed(spiky, sim.run(1, regulator=100.0), CONFIGURED)
    assert spiky.heating_peak is not None and spiky.heating_peak < 70.0
