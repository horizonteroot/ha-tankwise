"""0.25.1: the model no longer drifts above the water between cut-offs.

The real 16-17/12 (``fixtures/sheath_2026-12-16_17.json``: the probe in the
sheath, the heater energy and the litres every five minutes, from the
thermostat cut-off of 16/12 at 11:50). A 100 L tank with a probe in the
sheath that reads 4.8 °C above the water, a hot water meter and an immersion
probe at the outlet. On 17/12 at 18:13 the model held 60.6 °C and a 43 L
shower came out at 52.7 °C: with the meter the probe never corrected the
model downwards, a 57 L draw and its reheat left it some 3 °C high, the tank
cooled faster at rest than the model, and each heating took the model back
to its ceiling, where the heating stopped before the thermostat opened, so
no cut-off came to correct it.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from tankwise_model.outlet_calibration import CalibrationSample
from tankwise_model.tank import (
    SOURCE_SHEATH,
    HeaterState,
    TankModel,
    TankParams,
    TankSample,
)

from .test_immersion_draw import _Immersion, _warming
from .test_tank_swap_outlet import START

FIXTURE = Path(__file__).parents[1] / "fixtures" / "sheath_2026-12-16_17.json"
MAINS = 16.0
SHEATH = TankParams(
    volume_l=100.0,
    mains_temperature=MAINS,
    cutoff_temperature=65.6,
    probe_at_top=False,
    probe_volume_below=0.3,
    capacity_factor=1.0,  # as learned there
)
OFFSET = 4.8  # °C the probe in the sheath reads above the water
FULL = 65.6 - OFFSET
OUTLET_16_12 = 59.75  # the 57 L draw of 16/12 at 14:29
OUTLET_17_12 = 52.7  # the 43 L shower of 17/12 at 18:13
BEFORE_SHOWER = 30 * 60 + 10  # minutes from 16/12 12:00 to 17/12 18:10


class _House(_Immersion):
    """The installation: energy meter, regulator and the heater's power."""

    energy = 100.0
    heating = False

    def _sample(self, outlet, meter):
        return self.model.update(
            TankSample(
                timestamp=self.time,
                temperature=self.probe,
                power=self.power,
                energy=self.energy,
                manual_mode=self.heating,
                regulator_configured=True,
                hot_water_volume=self.volume,
                meter_configured=True,
                outlet_configured=self.outlet_configured,
                outlet_readings=tuple(outlet),
                meter_readings=tuple(meter),
            ),
            self.params,
        )

    def heat(self, minutes: int, probe_end: float, watts: float = 1500.0) -> None:
        """Heat for some minutes; the probe moves evenly to ``probe_end``."""
        start = self.probe
        for index in range(minutes):
            self.probe = start + (probe_end - start) * (index + 1) / minutes
            self.energy += watts / 60000
            self.power, self.heating = watts, True
            self.minute()
        self.power, self.heating = 0.0, False


def _house(*, probe: float, mean: float) -> _House:
    """The tank with its cut-off and the offset of its probe learned."""
    feed = _House(probe=probe, params=SHEATH)
    model = feed.model
    model._cutoff_samples = [65.4, 65.6, 65.8]
    model.outlet_calibration.samples = [
        CalibrationSample(START, OUTLET_16_12, OUTLET_16_12 + OFFSET, 20.8, 0.8902)
    ]
    model._outlet_margins = [11.0, 11.2, 11.4]
    model._equivalent = mean
    model._hot = mean
    model._outlet_configured = True
    return feed


def _replay(until: int) -> _House:
    """The two days, minute by minute, up to ``until`` minutes from 12:00."""
    rows = json.loads(FIXTURE.read_text())["rows"]
    # Ten minutes after the cut-off: the model at the probe, less its offset.
    feed = _house(probe=rows[0][1], mean=FULL)
    previous = rows[0][1]
    for minute, probe, heater_wh, liters in rows:
        if minute >= until:
            break
        hot = OUTLET_16_12 if minute < 600 else OUTLET_17_12
        # A litre or two never purge the pipe: the outlet says nothing then.
        outlet = _warming(30.0, hot, tau=15.0 if liters > 3 else 600.0)
        flows = [liters // 5 + (1 if index < liters % 5 else 0) for index in range(5)]
        for index, flow in enumerate(flows):
            feed.probe = previous + (probe - previous) * (index + 1) / 5
            feed.energy += heater_wh / 5000
            feed.power = heater_wh * 12.0
            feed.heating = heater_wh > 0
            feed.minute(flow, outlet if flow else None)
        previous = probe
    return feed


def test_the_fixture_is_the_two_days() -> None:
    data = json.loads(FIXTURE.read_text())
    rows = data["rows"]
    assert data["columns"] == ["minute", "probe_mean", "heater_wh", "liters"]
    assert [row[0] for row in rows] == list(range(0, 5 * len(rows), 5))
    # 16/12: the 57 L draw and 3.5 kWh to reheat it; no cut-off after 11:50.
    assert sum(row[3] for row in rows if 140 <= row[0] < 170) == 57
    assert sum(row[2] for row in rows if 150 <= row[0] < 360) == pytest.approx(
        3560, abs=60
    )
    # ... the thermostat opens at 65.6 °C.
    assert max(row[1] for row in rows if row[0] >= 150) < 64.5


def test_without_the_probe_the_model_ends_at_its_ceiling(monkeypatch) -> None:
    """What happened: nothing but a cut-off lowered the model.

    The real one was worse, 60.6 °C: it also kept the 2.6 °C that the update
    to 0.23.0 left it above its new ceiling that evening (the offset of the
    probe came into force with the model still in the probe's terms), and
    its learned losses are lower than the ones this replay learns.
    """
    monkeypatch.setattr(TankModel, "_sheath_layers", lambda *args: None)
    after_reheat = _replay(5 * 60).state
    # 16/12 17:00: the reheat took it to its ceiling with the probe, and the
    # thermostat next to it, 1.8 °C below the cut-off.
    assert after_reheat.equivalent_temperature == pytest.approx(FULL + 0.5, abs=0.1)
    feed = _replay(BEFORE_SHOWER)
    assert feed.probe - OFFSET == pytest.approx(52.2, abs=0.3)
    assert feed.state.equivalent_temperature > OUTLET_17_12 + 1
    assert feed.state.reconcile_source == "none"


def test_the_model_stays_with_the_water_from_the_cutoff_on() -> None:
    feed = _replay(BEFORE_SHOWER)
    state = feed.state
    # Not more than 3 °C above the 52.7 °C the shower then measured.
    assert state.equivalent_temperature <= OUTLET_17_12 + 3
    assert state.hot_layer_temperature == pytest.approx(OUTLET_17_12, abs=1.5)
    assert state.reconcile_source == SOURCE_SHEATH
    # ... nor below it by more: the probe is no excuse to lose the energy.
    assert state.equivalent_temperature >= OUTLET_17_12 - 3


@pytest.mark.parametrize(
    ("until", "probe"),
    [
        (5 * 60 + 30, 63.4),  # 16/12 17:30, after the reheat
        (17 * 60, 54.8),  # 17/12 05:00, after the night
        (20 * 60, 59.3),  # 17/12 08:00, after the morning heatings
        (26 * 60, 55.9),  # 17/12 14:00
    ],
)
def test_the_hot_layer_is_never_far_from_the_probe(until: int, probe: float) -> None:
    feed = _replay(until)
    assert feed.probe == pytest.approx(probe, abs=0.4)
    assert feed.state.hot_layer_temperature <= feed.probe - OFFSET + 2.5
    assert feed.state.equivalent_temperature <= feed.probe - OFFSET + 2.5


def test_the_shower_of_17_12_then_measures_the_hot_layer() -> None:
    feed = _replay(BEFORE_SHOWER + 20)
    assert feed.state.reconcile_source == "outlet"
    assert feed.state.hot_layer_temperature == pytest.approx(OUTLET_17_12, abs=0.5)
    assert feed.state.thermocline_liters > 40


# ---------------------------------------------------------------------------
# While the element heats
# ---------------------------------------------------------------------------


def test_heating_cannot_carry_the_model_past_the_probe() -> None:
    """18/12 06:45: an hour of heating, the probe at 61-62 °C, no cut-off."""
    feed = _house(probe=57.0, mean=56.0)
    feed.rest(40)
    feed.heat(60, probe_end=62.0)
    assert feed.model._heater.state is not HeaterState.IDLE
    # 1.5 kWh would be 12.9 °C more: the ceiling. The thermostat next to the
    # probe is still closed at 62 °C, so the water is about 57 °C.
    assert feed.state.equivalent_temperature == pytest.approx(
        62.0 - OFFSET + 1.0, abs=1.5
    )
    assert feed.state.equivalent_temperature < feed.model.mean_ceiling(SHEATH) - 1.5
    # Heating says nothing of the layers and measures no hot layer.
    assert feed.state.reconcile_source == "none"


def test_heating_still_raises_a_model_below_the_probe() -> None:
    feed = _house(probe=45.0, mean=40.0)
    feed.rest(40)
    feed.heat(30, probe_end=52.0)
    # 0.75 kWh: 6.4 °C, none of it taken away.
    assert feed.state.equivalent_temperature == pytest.approx(46.3, abs=0.4)


def _reheat_after_a_long_draw() -> _House:
    feed = _house(probe=57.0, mean=52.0)
    feed.rest(40)
    feed.draw(40, _warming(30.0, 52.0))
    feed.probe = 28.0
    feed.rest(40)
    assert feed.state.thermocline_liters == pytest.approx(40, abs=2)
    feed.heat(30, probe_end=40.0)
    return feed


def test_the_probe_in_the_lower_layer_does_not_touch_the_hot_one(
    monkeypatch,
) -> None:
    """After a long draw the probe is in the lower layer: it follows that one.

    0.27: the lower layer is not above what the probe reads while the
    element heats (less its offset, plus the dead band); the hot layer above
    it is the outlet's business.
    """
    state = _reheat_after_a_long_draw().state
    monkeypatch.setattr(TankModel, "_sheath_layers", lambda *args: None)
    alone = _reheat_after_a_long_draw().state
    assert state.hot_layer_temperature == pytest.approx(
        alone.hot_layer_temperature, abs=0.05
    )
    assert state.hot_layer_temperature > 49
    # 0.75 kWh into 40 L would leave them at 43 °C; the probe reads 40 °C,
    # so the water around it is at 35 °C.
    assert alone.lower_layer_temperature == pytest.approx(43.0, abs=1.0)
    assert state.lower_layer_temperature == pytest.approx(40.0 - OFFSET, abs=1.5)
    assert state.thermocline_liters == pytest.approx(40, abs=2)


def test_a_cutoff_still_sets_the_model_at_the_probe() -> None:
    """No power with the regulator asking for it: the thermostat opened."""
    feed = _house(probe=60.0, mean=55.0)
    feed.rest(40)
    feed.heat(40, probe_end=65.6)
    count = feed.model._calibration_count
    feed.heating = True  # the regulator still asks; the element takes nothing
    for _ in range(6):
        feed.minute()
    assert feed.model._calibration_count == count + 1
    assert feed.state.equivalent_temperature == pytest.approx(FULL, abs=0.6)
