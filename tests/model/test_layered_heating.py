"""0.27: heating by layers, and what the probe in the sheath can correct.

The real 18-20/12 (``fixtures/sheath_2026-12-18_20.json``: the probe in the
sheath, the heater energy and the litres every five minutes, with the steady
temperature the outlet measured in each draw that purged the pipe). A 100 L
tank with the element at the bottom, a slow probe in the thermostat's sheath
some 30 L from the bottom (4.8 °C above the water of a uniform tank), a hot
water meter and an immersion probe at the outlet.

On Sunday 20/12 two draws found the water of the top some 7 °C hotter than
the model:

* 16:47, 19 L at 57.2 °C against 50.1 °C. Nine minutes before, a 2 L draw
  had read 51.6 °C "steady" at the outlet, with the fitting still warming up,
  and the hot layer was set there.
* 22:26, 18 L at 52.6 °C against 45.0 °C. The heating had left the tank
  uniform at 54 °C at 19:01; 9 L drawn afterwards let mains water in next to
  the probe, which fell from 57.8 to 49.4 °C, and at rest the model followed
  it down (4 °C in an hour) as if the whole tank had cooled.
"""

from __future__ import annotations

from dataclasses import replace
import json
from pathlib import Path

import pytest
from tankwise_model.outlet_calibration import CalibrationSample
from tankwise_model.tank import (
    OUTLET_LOWER_MIN_L,
    SHEATH_UNIFORM_MAX_DRAW_L,
    SOURCE_OUTLET,
    SOURCE_SHEATH,
    HeaterState,
    TankModel,
)

from .test_immersion_draw import _warming
from .test_sheath_drift import OFFSET, SHEATH, _House, _house
from .test_tank_swap_outlet import START

FIXTURE = Path(__file__).parents[1] / "fixtures" / "sheath_2026-12-18_20.json"
# As learned there: mains water, cut-off, losses and mixing at rest.
PARAMS = replace(SHEATH, mains_temperature=16.6, cutoff_temperature=65.5)
UA = 0.996  # W/K
MIXING_TAU = 24.0  # h
DAY_20_15H = 3315  # minutes from 18/12 07:45 to 20/12 15:00
DAY = 24 * 60


def _minute(day: int, hour: int, minute: int = 0) -> int:
    """Minutes from the start of the fixture (18/12 07:45) to that moment."""
    return (day - 18) * DAY + hour * 60 + minute - (7 * 60 + 45)


def _data() -> dict:
    return json.loads(FIXTURE.read_text())


class _Replay:
    """The fixture minute by minute, from a state the real model recorded."""

    def __init__(self, first: int, until: int | None = None) -> None:
        data = _data()
        rows = [row for row in data["rows"] if row[0] >= first]
        start = next(item for item in data["model"] if item[0] == first)
        feed = _House(probe=rows[0][1], params=PARAMS)
        model = feed.model
        model._cutoff_samples = [65.4, 65.5, 65.6]
        model.outlet_calibration.samples = [
            CalibrationSample(START, 59.75, 59.75 + OFFSET, 20.8, 0.8902)
        ]
        model._outlet_margins = [11.0, 11.2, 11.4]
        model._mixing_samples = [MIXING_TAU]
        model._balance_samples = [{"ua_w_per_k": UA}]
        _, model._equivalent, model._hot, model._cold_liters = start
        model._outlet_configured = True
        self.feed = feed
        # Per minute: the mean and the hot layer after it.
        self.mean: dict[int, float] = {}
        self.hot: dict[int, float] = {}
        previous = rows[0][1]
        for minute, probe, heater_wh, liters, outlet in rows:
            if until is not None and minute >= until:
                break
            # A draw that did not purge the pipe gave no reading of the tank.
            curve = _warming(30.0, outlet) if outlet else (lambda seconds: None)
            flows = [liters // 5 + (index < liters % 5) for index in range(5)]
            for index, flow in enumerate(flows):
                feed.probe = previous + (probe - previous) * (index + 1) / 5
                feed.energy += heater_wh / 5000
                feed.power = heater_wh * 12.0
                feed.heating = heater_wh > 0
                feed.minute(flow, curve if flow else None)
                state = feed.state
                self.mean[minute + index] = state.equivalent_temperature
                self.hot[minute + index] = state.hot_layer_temperature
            previous = probe

    def before(self, minute: int) -> float:
        """The hot layer before the five minutes ``minute`` is in."""
        return self.hot[minute - minute % 5 - 1]


@pytest.fixture(scope="module")
def afternoon() -> _Replay:
    """20/12 from 15:00, from the model as it was then."""
    return _Replay(DAY_20_15H)


@pytest.fixture(scope="module")
def three_days() -> _Replay:
    """18/12 07:45 to 20/12 24:00."""
    return _Replay(0)


def test_the_fixture_is_the_three_days() -> None:
    data = _data()
    rows = data["rows"]
    assert data["columns"] == ["minute", "probe_mean", "heater_wh", "liters", "outlet"]
    assert [row[0] for row in rows] == list(range(0, 5 * len(rows), 5))
    assert rows[-1][0] == _minute(20, 23, 55)
    # 20/12: 40 L at 16:13, the 2 L of 16:38, 19 L at 16:47, 18 L at 22:26.
    assert sum(row[3] for row in rows if _minute(20, 16, 10) <= row[0] < 3405) == 40
    assert [row[3:] for row in rows if row[0] == _minute(20, 16, 35)] == [[2, 51.6]]
    assert sum(row[3] for row in rows if row[0] in (3420, 3425)) == 19
    assert sum(row[3] for row in rows if row[0] >= _minute(20, 22, 25)) == 19
    # Heating from 16:13 to 19:01, some 1.5 kW; none after that.
    heated = [row[2] for row in rows if _minute(20, 17) <= row[0] < _minute(20, 19)]
    assert sum(heated) / 2 == pytest.approx(1500, abs=60)
    assert not sum(row[2] for row in rows if row[0] > _minute(20, 19))
    # The 18 draws of 8 L or more behind the sensor: 1.34 °C off, bias -0.82.
    errors = [model - outlet for _, _, model, outlet, _ in data["samples"]]
    assert len(errors) == 18
    assert sum(abs(error) for error in errors) / 18 == pytest.approx(1.34, abs=0.01)
    assert sum(errors) / 18 == pytest.approx(-0.82, abs=0.01)


# ---------------------------------------------------------------------------
# Sunday 20/12
# ---------------------------------------------------------------------------


def test_20_12_the_draw_of_16_47_finds_the_hot_layer(afternoon: _Replay) -> None:
    """While the element heats the 42 L below: 57.2 °C came out."""
    assert afternoon.before(_minute(20, 16, 47)) == pytest.approx(57.2, abs=2.0)
    # The 2 L of 16:38 did not lower it, and the lower layer is far below.
    assert afternoon.hot[_minute(20, 16, 44)] > 57.0
    assert afternoon.mean[_minute(20, 16, 44)] < 50.0


def test_20_12_the_other_draws_while_heating_still_agree(afternoon: _Replay) -> None:
    assert afternoon.before(_minute(20, 16, 13)) == pytest.approx(58.6, abs=2.0)
    assert afternoon.before(_minute(20, 17, 12)) == pytest.approx(56.4, abs=1.5)
    # 17:48: the hot layer has run out, 43.8 °C comes out and the tank is one
    # layer, which the heating takes to 54 °C by 19:01 (53.9 °C at 19:20).
    assert afternoon.hot[_minute(20, 17, 59)] == pytest.approx(
        afternoon.mean[_minute(20, 17, 59)], abs=0.1
    )
    assert afternoon.before(_minute(20, 19, 20)) == pytest.approx(53.9, abs=1.5)


def test_20_12_at_rest_the_model_only_loses_its_losses(afternoon: _Replay) -> None:
    """20:00 to 21:00, the probe steady at 49 °C: it had lost 4 °C."""
    drop = afternoon.mean[_minute(20, 20)] - afternoon.mean[_minute(20, 21)]
    assert 0.1 < drop < 1.0
    # UA 1.0 W/K, 29 °C over the room: 0.25 °C in the hour.
    assert drop == pytest.approx(0.25, abs=0.1)
    hot = afternoon.hot[_minute(20, 20)] - afternoon.hot[_minute(20, 21)]
    assert 0.1 < hot < 1.0


def test_20_12_the_draw_of_22_26_finds_the_hot_layer(afternoon: _Replay) -> None:
    assert afternoon.before(_minute(20, 22, 26)) == pytest.approx(52.6, abs=2.0)
    # ... and the draw measures it: the outlet still sets the hot layer.
    assert afternoon.hot[_minute(20, 22, 34)] == pytest.approx(52.6, abs=0.3)
    assert afternoon.feed.state.reconcile_source == SOURCE_OUTLET


def test_the_error_of_the_18_draws(three_days: _Replay) -> None:
    """*Model temperature error* over the real draws of 8 L or more.

    The sensor read 1.34 °C (bias -0.82, the worst 7.6). This replay gives
    0.26.2 an error of 1.24 °C (bias -0.19, the worst 6.8): it starts from
    the model of 18/12 at 07:45 and has no thermostat cut-off to help it.
    """
    samples = _data()["samples"]
    errors = [three_days.before(minute) - outlet for minute, _, _, outlet, _ in samples]
    mean = sum(abs(error) for error in errors) / len(errors)
    assert mean == pytest.approx(0.75, abs=0.1)
    assert sum(errors) / len(errors) == pytest.approx(0.64, abs=0.15)
    assert max(abs(error) for error in errors) < 2.0
    # The two of 20/12 that were 7 °C off.
    assert abs(errors[15]) < 2.0
    assert abs(errors[17]) < 2.0


# ---------------------------------------------------------------------------
# Heating by layers
# ---------------------------------------------------------------------------


def _drawn(liters: int = 40) -> _House:
    """A tank at 57 °C after a draw: hot water over the mains water."""
    feed = _house(probe=57.0 + OFFSET, mean=57.0)
    feed.rest(40)
    if liters > 25:
        feed.probe = 28.0  # the cold water reaches the probe
    feed.draw(liters, _warming(30.0, 57.0))
    return feed


def test_heating_warms_the_lower_layer_and_leaves_the_hot_one() -> None:
    feed = _drawn()
    before = feed.state
    assert before.thermocline_liters == pytest.approx(40, abs=1)
    assert before.lower_layer_temperature == pytest.approx(16.0, abs=1.0)
    feed.probe = 28.0
    feed.rest(40)
    start = feed.state
    # 30 minutes at 1.5 kW into the 40 L below: 16 °C more, the probe with it.
    feed.heat(30, probe_end=36.0 + OFFSET)
    state = feed.state
    assert feed.model._heater.state is HeaterState.HEATING
    assert state.thermocline_liters == pytest.approx(40, abs=1)
    assert state.lower_layer_temperature == pytest.approx(
        start.lower_layer_temperature + 16.0, abs=1.5
    )
    # The hot layer: half an hour of losses, no more.
    assert state.hot_layer_temperature == pytest.approx(
        start.hot_layer_temperature, abs=0.2
    )
    assert state.hot_layer_temperature < start.hot_layer_temperature
    assert state.reconcile_source == SOURCE_OUTLET


def test_the_layers_merge_when_the_lower_one_reaches_the_hot_one() -> None:
    feed = _drawn()
    feed.probe = 28.0
    feed.rest(40)
    hot = feed.state.hot_layer_temperature
    # 1.7 kWh take the 40 L from 16 to 53 °C; then the whole tank heats.
    feed.heat(64, probe_end=52.0 + OFFSET)
    almost = feed.state
    assert almost.thermocline_liters == pytest.approx(40, abs=1)
    assert almost.lower_layer_temperature < almost.hot_layer_temperature - 1.0
    assert almost.hot_layer_temperature == pytest.approx(hot, abs=0.4)
    assert not feed.model._uniform
    feed.heat(40, probe_end=60.0 + OFFSET)
    state = feed.state
    assert state.thermocline_liters == 0
    assert state.lower_layer_temperature == state.hot_layer_temperature
    assert state.hot_layer_temperature == state.equivalent_temperature
    # One layer at 56.5 °C when they met, and 16 more minutes of the element.
    assert state.equivalent_temperature > hot + 1.0
    assert feed.model._uniform


def test_the_lower_layer_follows_the_probe_while_heating() -> None:
    """Energy counted that the probe does not see is not in the lower layer."""
    feed = _drawn()
    feed.probe = 28.0
    feed.rest(40)
    hot = feed.state.hot_layer_temperature
    # An hour at 1.5 kW would take the 40 L to 51 °C; the probe, in the same
    # water as the thermostat, says 40 °C.
    feed.heat(60, probe_end=40.0 + OFFSET)
    state = feed.state
    assert state.lower_layer_temperature == pytest.approx(41.0, abs=1.5)
    assert state.hot_layer_temperature == pytest.approx(hot, abs=0.4)


# ---------------------------------------------------------------------------
# The probe in the sheath at rest
# ---------------------------------------------------------------------------


def _rest(feed: _House, minutes: int, probe: float) -> None:
    feed.probe = probe
    feed.rest(minutes)


def test_after_a_cutoff_the_probe_corrects_the_hot_layer() -> None:
    """Uniform: the probe is in the water the outlet will give."""
    feed = _house(probe=60.0, mean=55.0)
    feed.rest(40)
    feed.heat(40, probe_end=65.6)
    feed.heating = True  # the regulator still asks; the element takes nothing
    for _ in range(6):
        feed.minute()
    feed.heating = False
    assert feed.model._uniform
    assert feed.state.equivalent_temperature == pytest.approx(60.8, abs=0.6)
    # The water cools faster than the model: 54 °C at the probe, less 4.8.
    feed.minute(1, lambda seconds: None)  # a sip changes nothing
    _rest(feed, 6 * 60, probe=54.0)
    state = feed.state
    assert state.reconcile_source == SOURCE_SHEATH
    assert state.hot_layer_temperature == pytest.approx(54.0 - OFFSET + 0.5, abs=0.7)


@pytest.mark.parametrize("liters", [5, 12])
def test_after_a_draw_the_probe_leaves_the_hot_layer_alone(liters: int) -> None:
    """The 20/12 at 19:20: a uniform tank, a draw, the probe 8 °C down."""
    feed = _house(probe=54.0 + OFFSET, mean=54.0)
    feed.rest(40)
    assert feed.state.reconcile_source == SOURCE_SHEATH
    feed.draw(liters, _warming(30.0, 54.0))
    assert liters >= SHEATH_UNIFORM_MAX_DRAW_L
    assert not feed.model._uniform
    mean = feed.state.equivalent_temperature
    _rest(feed, 3 * 60, probe=49.4)
    state = feed.state
    assert state.reconcile_source == SOURCE_OUTLET
    # Three hours of losses (and of mixing with the few litres below): not
    # the 8 °C down to the probe.
    assert state.hot_layer_temperature > 51.0
    assert mean - state.equivalent_temperature == pytest.approx(0.8, abs=0.3)


def _partial_reheat_then_rest() -> _House:
    feed = _drawn()
    feed.probe = 28.0
    feed.rest(40)
    # As if 1.2 kWh had been counted into the 40 L: 44 °C. The probe, at
    # rest and steady, reads 35 °C: the water around it is at 30 °C.
    feed.model._equivalent += 10.4
    feed.minute()
    assert feed.state.lower_layer_temperature == pytest.approx(44.0, abs=1.0)
    _rest(feed, 4 * 60, probe=30.0 + OFFSET)
    return feed


def test_with_two_layers_the_probe_corrects_only_the_lower_one(monkeypatch) -> None:
    """A partial reheat: the model holds the lower layer warmer than it is."""
    state = _partial_reheat_then_rest().state
    monkeypatch.setattr(TankModel, "_sheath_layers", lambda *args: None)
    alone = _partial_reheat_then_rest().state
    # Without the probe the lower layer only gains what the hot one mixes in.
    assert alone.lower_layer_temperature > 44.0
    assert state.lower_layer_temperature == pytest.approx(32.5, abs=2.0)
    assert state.thermocline_liters == pytest.approx(40, abs=1)
    # The hot layer: four hours of losses and of mixing, as without a probe.
    # It mixes with colder water below (the default 6 h; 24 h learned in the
    # real tank), which is the only way the probe reaches it.
    assert state.hot_layer_temperature == pytest.approx(
        alone.hot_layer_temperature, abs=3.0
    )
    assert state.hot_layer_temperature > 30.0 + 15
    assert state.reconcile_source == SOURCE_OUTLET


def test_a_heating_makes_the_tank_uniform_again() -> None:
    feed = _drawn(liters=6)
    assert not feed.model._uniform
    feed.probe = 55.0
    feed.rest(40)
    feed.heat(20, probe_end=58.0 + OFFSET)  # 0.5 kWh: the 6 L and some more
    assert feed.state.thermocline_liters == 0
    assert feed.model._uniform
    # ... so the probe holds the model again, heating and at rest.
    _rest(feed, 3 * 60, probe=52.0 + OFFSET)
    assert feed.state.reconcile_source == SOURCE_SHEATH
    assert feed.state.hot_layer_temperature == pytest.approx(53.0, abs=0.7)


# ---------------------------------------------------------------------------
# The outlet in a draw of a litre or two
# ---------------------------------------------------------------------------


def test_two_litres_do_not_lower_the_hot_layer() -> None:
    """20/12 16:38: "steady" at 51.6 °C with the tank at 57.5 °C."""
    feed = _drawn()
    assert feed.state.hot_layer_temperature == pytest.approx(57.0, abs=0.3)
    feed.rest(20)
    hot = feed.state.hot_layer_temperature
    assert hot > 55.5
    feed.draw(2, _warming(30.0, 51.6), per_minute=1)
    event = feed.model.consumptions[-1]
    assert event.liters == 2 < OUTLET_LOWER_MIN_L
    assert event.outlet_stable_temperature == pytest.approx(51.6, abs=0.3)
    # Seven minutes of mixing with the water below, not the 4 °C to 51.6.
    assert feed.state.hot_layer_temperature == pytest.approx(hot, abs=0.5)


def test_two_litres_can_raise_the_hot_layer() -> None:
    """The probe never reads more than the water."""
    feed = _drawn()
    feed.model._hot = 50.0
    feed.rest(1)
    feed.draw(2, _warming(30.0, 56.0), per_minute=1)
    assert feed.state.hot_layer_temperature == pytest.approx(56.0, abs=0.5)
    assert feed.state.reconcile_source == SOURCE_OUTLET


def test_three_litres_lower_the_hot_layer() -> None:
    feed = _drawn()
    feed.rest(20)
    feed.draw(4, _warming(30.0, 51.6), per_minute=2)
    assert feed.state.hot_layer_temperature == pytest.approx(51.6, abs=0.3)


# ---------------------------------------------------------------------------
# Across restarts and updates
# ---------------------------------------------------------------------------


def test_uniform_survives_a_restart() -> None:
    feed = _drawn(liters=6)
    assert not feed.model._uniform
    stored = feed.model.as_dict()
    assert stored["uniform"] is False
    assert not TankModel.from_dict(stored)._uniform
    feed = _house(probe=60.0, mean=55.0)
    assert TankModel.from_dict(feed.model.as_dict())._uniform


@pytest.mark.parametrize(
    ("cold_liters", "uniform"), [(None, True), (0.0, True), (2.0, True), (45.2, False)]
)
def test_a_store_of_0_26_starts_from_its_layers(cold_liters, uniform) -> None:
    feed = _drawn()
    stored = feed.model.as_dict()
    del stored["uniform"]
    stored["cold_liters"] = cold_liters
    assert TankModel.from_dict(stored)._uniform is uniform
