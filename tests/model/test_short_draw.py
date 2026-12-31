"""0.33.3: a short draw does not cool the model.

An immersion outlet probe reads the water at the top of the tank only once
the pipe and its own fitting are warm. In a short draw they never are: the
reading is still rising when the tap closes. Such a reading says nothing
about the tank, so it lowers neither the mean nor the hot layer; the litres
and their energy are taken out as always.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta
import math

import pytest
from tankwise_model.tank import (
    OUTLET_SETTLED_RISE,
    OUTLET_SETTLED_WINDOW,
    SKIPPED_OUTLET_NOT_SETTLED,
    TankModel,
    TankParams,
    TankSample,
)

from .test_immersion_draw import _Immersion, _warming

MAINS = 15.9
SHEATH = TankParams(
    mains_temperature=MAINS,
    cutoff_temperature=68.0,
    probe_at_top=False,
    probe_volume_below=0.3,
)

# The outlet every 5 s from the moment the water ran, and the two pulses of
# the meter (1 L each), in seconds.
REAL_OUTLET = (
    37.625,
    43.375,
    47.3125,
    50.0625,
    52.0,
    53.5625,
    54.75,
    55.6875,
    56.4375,
    57.0625,
    57.5625,
    58.0,
    58.3125,
    58.5625,
    58.6875,
    58.75,
)
REAL_PULSES = (55.5, 70.5)


def _uniform(feed: _Immersion, temperature: float) -> None:
    """The tank in one layer at ``temperature`` (right after a cut-off)."""
    model = feed.model
    model._equivalent = temperature
    model._hot = temperature
    model._cold_liters = 0.0
    model._uniform = True
    feed.rest(1)


def _sheath_feed(temperature: float) -> _Immersion:
    feed = _Immersion(probe=temperature, params=SHEATH)
    _uniform(feed, temperature)
    return feed


def _cold_liters(model: TankModel, params: TankParams = SHEATH) -> float:
    layers = model.layers(params)
    assert layers is not None
    return layers[1]


def _replay(feed: _Immersion, outlet, pulses) -> None:
    """Feed readings (one every 5 s) and pulses given in seconds, by minute."""
    start = feed.time
    readings = [
        (start + timedelta(seconds=5 * (index + 1)), value)
        for index, value in enumerate(outlet)
    ]
    litres = [start + timedelta(seconds=seconds) for seconds in pulses]
    last = max(readings[-1][0], litres[-1])
    while feed.time < last:
        end = feed.time + timedelta(minutes=1)
        meter = []
        for moment in litres:
            if feed.time < moment <= end:
                feed.volume += 1.0
                meter.append((moment, feed.volume))
        window = [item for item in readings if feed.time < item[0] <= end]
        feed.time = end
        feed.state = feed._sample(window, meter)
    feed.rest(5)


def test_the_real_short_draw_takes_only_its_litres() -> None:
    """2 L in 80 s after a cut-off, the outlet at 58.75 °C and still rising."""
    feed = _sheath_feed(62.0)
    before = feed.state.equivalent_temperature
    assert before == pytest.approx(62.0, abs=0.1)
    _replay(feed, REAL_OUTLET, REAL_PULSES)
    [draw] = feed.model.consumptions
    assert draw.liters == 2
    # 2 L of mains water at 15.9 °C in 100 L: some 0.8 °C, not 4 °C.
    assert feed.state.equivalent_temperature == pytest.approx(61.2, abs=0.1)
    assert feed.state.top_temperature == pytest.approx(62.0, abs=0.1)
    assert _cold_liters(feed.model) == pytest.approx(2.0, abs=0.1)
    record = feed.model.last_draw_reconciliation
    assert record is not None
    assert record["correction_kwh"] == 0
    assert record["skipped_reason"] == SKIPPED_OUTLET_NOT_SETTLED
    assert record["outlet_settled"] is False
    # Saved and restored as it is.
    restored = TankModel.from_dict(feed.model.as_dict())
    assert restored.last_draw_reconciliation == record


@pytest.mark.parametrize("liters", [2, 3, 4, 5, 6, 8, 10, 12, 16, 20])
def test_the_cold_layer_is_what_was_drawn(liters: int) -> None:
    """From 60 °C at 4 L/min, the outlet warming from 31 °C (tau 20 s)."""
    feed = _sheath_feed(60.0)
    feed.draw(liters, _warming(31.0, 60.0, tau=20.0), per_minute=4)
    [draw] = feed.model.consumptions
    assert draw.liters == liters
    assert _cold_liters(feed.model) == pytest.approx(liters, abs=0.5)
    drop = draw.energy_kwh * feed.state.capacity_factor / SHEATH.heat_capacity
    assert feed.state.equivalent_temperature == pytest.approx(60.0 - drop, abs=0.3)
    assert feed.state.top_temperature == pytest.approx(60.0, abs=1.0)


def test_a_long_steady_draw_still_corrects_a_model_too_hot() -> None:
    """The model at 66.7 °C, 18 L leaving at a steady 59.75 °C."""
    feed = _Immersion(probe=66.0, params=SHEATH)
    feed.model._equivalent = 66.7
    feed.model._hot = 66.7
    feed.probe = 40.0
    draw = feed.draw(18, _warming(34.0, 59.75))
    state = feed.state
    drawn = draw.energy_kwh / SHEATH.heat_capacity * state.capacity_factor
    assert state.equivalent_temperature <= 59.75 - drawn + 0.3
    assert state.top_temperature == pytest.approx(59.75, abs=0.3)
    record = feed.model.last_draw_reconciliation
    assert record is not None and record["correction_kwh"] < -0.5
    assert record["outlet_settled"] is True
    assert "skipped_reason" not in record


def test_a_short_draw_does_not_correct_a_model_too_hot() -> None:
    """The same model, but 3 L only: the reading is the fitting warming up."""
    feed = _Immersion(probe=66.0, params=SHEATH)
    feed.model._equivalent = 66.7
    feed.model._hot = 66.7
    draw = feed.draw(3, _warming(34.0, 59.75, tau=20.0), per_minute=4)
    drawn = draw.energy_kwh / SHEATH.heat_capacity * feed.state.capacity_factor
    assert feed.state.equivalent_temperature == pytest.approx(66.7 - drawn, abs=0.2)
    assert feed.state.top_temperature == pytest.approx(66.7, abs=0.2)
    record = feed.model.last_draw_reconciliation
    assert record is not None
    assert record["skipped_reason"] == SKIPPED_OUTLET_NOT_SETTLED


def test_a_reading_above_the_model_counts_at_once() -> None:
    """The probe never reads more than the water: 2 L are enough to raise."""
    feed = _sheath_feed(55.0)
    feed.draw(2, lambda seconds: 58.0 + min(seconds, 40.0) * 0.02, per_minute=4)
    assert feed.state.top_temperature == pytest.approx(58.8, abs=0.3)
    record = feed.model.last_draw_reconciliation
    assert record is not None and "skipped_reason" not in record


def test_a_rising_reading_next_to_the_hot_layer_anchors_it() -> None:
    """Within the dead band of the hot layer the reading is believed."""
    feed = _sheath_feed(60.0)
    feed.probe = 59.0  # the hot layer is never colder than the sheath
    feed.draw(4, _warming(50.0, 59.6, tau=20.0), per_minute=4)
    assert 59.0 <= feed.state.top_temperature < 60.0
    assert _cold_liters(feed.model) == pytest.approx(4.0, abs=0.5)


def test_two_short_draws_in_a_row() -> None:
    """3 L and, 8 minutes later, 2 L: 5 L of cold water, the top untouched."""
    feed = _sheath_feed(60.0)
    feed.draw(3, _warming(31.0, 60.0, tau=20.0), per_minute=4)
    feed.rest(3)
    feed.draw(2, _warming(40.0, 60.0, tau=20.0), per_minute=4)
    first, second = feed.model.consumptions
    assert (first.liters, second.liters) == (3, 2)
    taken = (
        (first.energy_kwh + second.energy_kwh)
        * feed.state.capacity_factor
        / SHEATH.heat_capacity
    )
    assert feed.state.equivalent_temperature == pytest.approx(60.0 - taken, abs=0.3)
    assert feed.state.top_temperature == pytest.approx(60.0, abs=0.5)
    assert _cold_liters(feed.model) == pytest.approx(5.0, abs=0.5)


def test_a_short_draw_then_a_long_one() -> None:
    """The long draw settles and corrects; the short one before it did not."""
    feed = _sheath_feed(62.0)
    feed.draw(2, _warming(31.0, 58.0, tau=20.0), per_minute=4)
    assert feed.state.top_temperature == pytest.approx(62.0, abs=0.2)
    assert _cold_liters(feed.model) == pytest.approx(2.0, abs=0.3)
    feed.rest(3)
    feed.probe = 55.0  # the sheath, below the water at the top
    feed.draw(20, _warming(45.0, 58.0, tau=20.0), per_minute=4)
    short, long = feed.model.consumptions
    assert (short.liters, long.liters) == (2, 20)
    # The water at the top was at 58 °C all along.
    assert feed.state.top_temperature == pytest.approx(58.0, abs=0.3)
    record = feed.model.last_draw_reconciliation
    assert record is not None
    assert record["outlet_settled"] is True
    assert record["correction_kwh"] < 0
    taken = long.energy_kwh * feed.state.capacity_factor / SHEATH.heat_capacity
    assert feed.state.equivalent_temperature <= 58.0 - taken + 0.3
    # The cold layer holds at least the 22 L drawn.
    assert _cold_liters(feed.model) >= 21.5


def test_a_falling_outlet_is_settled() -> None:
    """The hot water running out is not a fitting warming up."""
    hot = _warming(31.0, 50.0, tau=10.0)

    def outlet(seconds: float) -> float:
        return hot(seconds) if seconds < 90 else max(30.0, 50.0 - (seconds - 90) / 6)

    feed = _Immersion(probe=60.0, params=replace(SHEATH))
    feed.model._equivalent = 60.0
    feed.model._hot = 60.0
    feed.probe = 30.0  # the cold water has reached the sheath
    feed.draw(24, outlet, per_minute=6)
    record = feed.model.last_draw_reconciliation
    assert record is not None and record["outlet_settled"] is True
    assert feed.state.top_temperature < 55.0


def test_the_rule() -> None:
    """30 s of readings, and at most 0.5 °C of rise over the last 30 s."""
    assert timedelta(seconds=30) == OUTLET_SETTLED_WINDOW
    assert OUTLET_SETTLED_RISE == 0.5
    # tau 20 s from 31 to 60 °C: 0.5 °C in 30 s from some 106 s on.
    seconds = 20.0 * math.log(29.0 * (math.exp(1.5) - 1) / 0.5)
    assert 100 < seconds < 110


def test_a_sample_without_readings_keeps_the_draw_unsettled() -> None:
    """Litres with no outlet reading at all: nothing to settle on."""
    feed = _sheath_feed(60.0)
    feed.volume += 2.0
    feed.time += timedelta(minutes=1)
    feed.state = feed.model.update(
        TankSample(
            timestamp=feed.time,
            temperature=feed.probe,
            power=0.0,
            energy=10.0,
            hot_water_volume=feed.volume,
            meter_configured=True,
            outlet_configured=True,
        ),
        SHEATH,
    )
    feed.rest(5)
    assert _cold_liters(feed.model) == pytest.approx(2.0, abs=0.3)
    assert feed.state.top_temperature == pytest.approx(60.0, abs=0.2)
