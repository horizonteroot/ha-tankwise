"""Maintenance windows: nothing is learned while devices update or restart."""

from __future__ import annotations

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest
from tankwise_model.maintenance import (
    SOURCE_ENTITY,
    SOURCE_RESTART,
    SOURCE_UNAVAILABLE,
    MaintenanceTracker,
    is_uptime_sensor,
    uptime_seconds,
)
from tankwise_model.tank import TankModel, TankSample

from .simulator import PARAMS, TankSimulator, drive
from .test_tank_swap_outlet import MAINS, SHEATH, C, _Feed, _pipe_then

T0 = datetime(2026, 11, 25, 8, 55, tzinfo=UTC)
MARGIN = timedelta(minutes=10)


def _at(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


def test_script_running_and_margin_after() -> None:
    """The update script runs 09:55-09:56; the devices reboot until ~10:01."""
    tracker = MaintenanceTracker(MARGIN)
    assert not tracker.status(_at(0)).active
    tracker.entity(_at(0), True)
    status = tracker.status(_at(0.5))
    assert (status.active, status.source, status.until) == (True, SOURCE_ENTITY, None)
    tracker.entity(_at(1), False)
    status = tracker.status(_at(6))  # the Shelly without response, inside the margin
    assert (status.active, status.source, status.until) == (
        True,
        SOURCE_ENTITY,
        _at(11),
    )
    assert not tracker.status(_at(11)).active


def test_unknown_entity_opens_nothing() -> None:
    tracker = MaintenanceTracker(MARGIN)
    tracker.entity(_at(0), None)
    assert not tracker.status(_at(0)).active


def test_short_outage_is_maintenance() -> None:
    tracker = MaintenanceTracker(MARGIN)
    tracker.availability("probe", _at(0), available=False)
    status = tracker.status(_at(3))
    assert (status.active, status.source, status.devices) == (
        True,
        SOURCE_UNAVAILABLE,
        ("probe",),
    )
    tracker.availability("probe", _at(4), available=True)
    status = tracker.status(_at(5))
    assert (status.source, status.until) == (SOURCE_UNAVAILABLE, _at(14))
    assert not tracker.status(_at(14)).active


def test_long_outage_is_not_maintenance() -> None:
    """Beyond 15 minutes it is a real outage: the usual unknown-data rules."""
    tracker = MaintenanceTracker(MARGIN)
    tracker.availability("probe", _at(0), available=False)
    assert tracker.status(_at(14)).active
    assert not tracker.status(_at(16)).active
    tracker.availability("probe", _at(20), available=True)
    assert not tracker.status(_at(21)).active


def test_restart_from_uptime_in_seconds() -> None:
    tracker = MaintenanceTracker(MARGIN)
    tracker.uptime("diverter", _at(0), 31_000.0)
    tracker.uptime("diverter", _at(1), 31_060.0)
    tracker.uptime("diverter", _at(1.5), 31_058.0)  # jitter: not a restart
    assert not tracker.status(_at(2)).active
    tracker.uptime("diverter", _at(3), 12.0)
    status = tracker.status(_at(4))
    assert (status.source, status.until, status.devices) == (
        SOURCE_RESTART,
        _at(13),
        ("diverter",),
    )
    tracker.uptime("diverter", _at(4), None)  # unavailable: kept as it was
    tracker.uptime("diverter", _at(5), 130.0)
    assert tracker.status(_at(12)).active and not tracker.status(_at(13)).active


def test_restart_from_boot_time() -> None:
    tracker = MaintenanceTracker(MARGIN)
    boot = datetime(2026, 11, 22, 20, 12, 36, tzinfo=UTC)
    tracker.uptime("pump", _at(0), boot)
    tracker.uptime("pump", _at(1), boot + timedelta(seconds=1))  # rounding
    assert not tracker.status(_at(1)).active
    tracker.uptime("pump", _at(2), _at(1.9))
    assert tracker.status(_at(2)).source == SOURCE_RESTART


def _learning(model: TankModel) -> tuple:
    data = model.as_dict()
    return (
        data["heater_power_samples"],
        data["loss_windows"],
        len(data["capacity_samples"]),
        data["calibration_count"],
    )


def test_model_learns_nothing_in_a_maintenance_window() -> None:
    """A full heat-up and its cut-off inside the window: no power, losses, k_cap."""
    sim = TankSimulator(temperature=40.0)
    model = TankModel()
    drive(model, sim, 30)
    before = _learning(model)
    for _ in range(240):
        model.update(replace(sim.step(regulator=100), maintenance=True), PARAMS)
    for _ in range(120):
        model.update(replace(sim.step(), maintenance=True), PARAMS)
    assert _learning(model) == before
    # The same outside the window learns
    reference = TankModel()
    sim = TankSimulator(temperature=40.0)
    drive(reference, sim, 30)
    drive(reference, sim, 240, regulator=100)
    learned = _learning(reference)
    assert learned[0] > before[0] and learned[3] > before[3]


def test_draws_in_a_maintenance_window_are_not_shortages() -> None:
    sim = TankSimulator(temperature=35.0)
    model = TankModel()
    drive(model, sim, 60)
    for _ in range(15):
        model.update(replace(sim.step(draw_kw=9.0), maintenance=True), PARAMS)
    drive(model, sim, 60)
    draws = model.consumptions
    assert draws, "the draw is still detected"
    assert all(draw.maintenance and not draw.shortage for draw in draws)
    assert TankModel.from_dict(model.as_dict()).consumptions[-1].maintenance


# ---------------------------------------------------------------------------
# What keeps the window open, and a window of the tank probe alone
# ---------------------------------------------------------------------------


def test_uptime_says_when_a_device_restarted() -> None:
    tracker = MaintenanceTracker(MARGIN)
    assert not tracker.uptime("probe", _at(0), 31_000.0)  # the first report
    assert not tracker.uptime("probe", _at(1), 31_060.0)
    assert not tracker.uptime("probe", _at(2), None)
    assert tracker.uptime("probe", _at(3), 12.0)
    assert not tracker.uptime("probe", _at(4), 72.0)


def test_causes_name_every_device_and_the_entity() -> None:
    tracker = MaintenanceTracker(MARGIN)
    assert tracker.causes(_at(0)) == frozenset()
    tracker.uptime("probe", _at(0), 500.0)
    tracker.uptime("probe", _at(1), 5.0)
    assert tracker.causes(_at(2)) == {"probe"}
    # The meter's device goes down: the status names it alone, the causes
    # keep the probe's margin too.
    tracker.availability("meter", _at(3), available=False)
    assert tracker.status(_at(4)).devices == ("meter",)
    assert tracker.causes(_at(4)) == {"probe", "meter"}
    tracker.availability("meter", _at(5), available=True)
    assert tracker.causes(_at(12)) == {"meter"}  # the probe's margin is over
    assert tracker.causes(_at(16)) == frozenset()
    # The entity, and its margin after it goes off.
    tracker.entity(_at(20), True)
    assert tracker.causes(_at(21)) == {SOURCE_ENTITY}
    tracker.entity(_at(22), False)
    assert tracker.causes(_at(31)) == {SOURCE_ENTITY}
    assert tracker.causes(_at(32)) == frozenset()
    # Beyond 15 minutes an outage is no cause any more.
    tracker.availability("probe", _at(40), available=False)
    assert tracker.causes(_at(50)) == {"probe"}
    assert tracker.causes(_at(56)) == frozenset()


class _WindowFeed(_Feed):
    """The feed of the outlet tests, with a maintenance window on demand."""

    window: dict[str, bool] = {}  # noqa: RUF012

    def _sample(self, outlet, meter):
        return self.model.update(
            TankSample(
                timestamp=self.time,
                temperature=self.probe,
                power=self.power,
                energy=10.0,
                hot_water_volume=self.volume,
                meter_configured=True,
                outlet_configured=self.outlet_configured,
                outlet_readings=tuple(outlet),
                meter_readings=tuple(meter),
                **self.window,
            ),
            self.params,
        )


PROBE_ONLY = {"maintenance": True, "maintenance_probe_only": True}
ANY_DEVICE = {"maintenance": True}


def _shower(feed: _WindowFeed, window: dict[str, bool], outlet: float) -> None:
    """A 30 L shower in the 10 minutes after a restart."""
    feed.rest(10)
    feed.window = window
    feed.rest(2)
    for _ in range(5):
        feed.minute(6, _pipe_then(outlet))
    feed.rest(3)
    feed.window = {}
    feed.rest(10)


def test_shower_during_a_restart_of_the_tank_probe_counts() -> None:
    """Only the sheath probe restarted: the meter and the outlet measured it."""
    feed = _WindowFeed(probe=55.0, params=SHEATH)
    _shower(feed, PROBE_ONLY, 60.0)
    [draw] = feed.model.consumptions
    assert draw.liters == 30 and not draw.maintenance
    assert draw.energy_kwh == pytest.approx(30 * C * (60.0 - MAINS), rel=1e-6)
    # ... and it is demand: the usage profile learns every draw not flagged.
    assert not draw.shortage and not draw.shortage_ignored


def test_shortage_during_a_restart_of_the_tank_probe_counts() -> None:
    feed = _WindowFeed(probe=55.0, params=SHEATH)
    _shower(feed, PROBE_ONLY, 30.0)  # the water came out at 30 °C
    [draw] = feed.model.consumptions
    assert draw.shortage and not draw.maintenance
    assert draw.short_liters is not None and draw.short_liters > 20
    assert feed.model.margin_state["level"] == 1  # the plan's margin learns it


@pytest.mark.parametrize("outlet", [60.0, 30.0])
def test_shower_during_a_restart_of_another_device_does_not_count(
    outlet: float,
) -> None:
    """The meter's device, or a firmware update of them all: as before."""
    feed = _WindowFeed(probe=55.0, params=SHEATH)
    _shower(feed, ANY_DEVICE, outlet)
    [draw] = feed.model.consumptions
    assert draw.maintenance and not draw.shortage
    assert draw.shortage_ignored is (outlet < 40)
    # A shortage the window takes back does not raise the plan's margin
    # (until 0.31.0 it did: the margin was counted before the draw was flagged).
    assert feed.model.margin_state["level"] == 0
    restored = TankModel.from_dict(feed.model.as_dict()).consumptions[-1]
    assert restored.shortage_ignored is draw.shortage_ignored


def test_probe_window_without_a_trusted_outlet_probe_is_a_full_window() -> None:
    """No outlet probe, or one not calibrated yet: the draw needs the sheath."""
    for options in ({"outlet_configured": False}, {"calibrated": False}):
        feed = _WindowFeed(probe=55.0, params=SHEATH, **options)
        _shower(feed, PROBE_ONLY, 60.0)
        assert [draw.maintenance for draw in feed.model.consumptions] == [True]


def test_window_of_the_tank_probe_still_learns_nothing_from_the_probe() -> None:
    """Cut-off, heater power, losses and k_cap need the probe that restarted."""
    sim = TankSimulator(temperature=40.0)
    model = TankModel()
    drive(model, sim, 30)
    before = _learning(model)
    for _ in range(240):
        model.update(replace(sim.step(regulator=100), **PROBE_ONLY), PARAMS)
    for _ in range(120):
        model.update(replace(sim.step(), **PROBE_ONLY), PARAMS)
    assert _learning(model) == before


def test_k_use_and_stratification_are_not_learned_in_a_probe_window() -> None:
    feed = _WindowFeed(probe=55.0, params=SHEATH)
    reference = _WindowFeed(probe=55.0, params=SHEATH)
    _shower(feed, PROBE_ONLY, 60.0)
    _shower(reference, {}, 60.0)
    assert reference.model.usable_bounds or reference.model.outlet_usable_samples
    assert not feed.model.usable_bounds and not feed.model.outlet_usable_samples
    assert feed.model.outlet_stratification_samples == []


def test_clean_draws_in_a_window_do_not_lower_the_margin_either() -> None:
    feed = _WindowFeed(probe=55.0, params=SHEATH)
    _shower(feed, {}, 30.0)  # a real shortage: the margin goes up
    assert feed.model.margin_state["level"] == 1
    for _ in range(12):
        _shower(feed, ANY_DEVICE, 60.0)
    assert feed.model.margin_state == {
        **feed.model.margin_state,
        "level": 1,
        "clean_uses": 0,
    }


# ---------------------------------------------------------------------------
# Uptime sensors: which ones they are, and their units
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("object_id", "name", "device_class"),
    [
        # The three real ones: the probe (Home Assistant added "_2" and the
        # name carries the device's), the hot water meter and the regulator.
        ("termo_sensor_uptime_2", "Termo Sensor Uptime", "duration"),
        ("hot_water_meter_uptime", "Uptime", "duration"),
        ("diverter_uptime", "Uptime", None),
        ("uptime", None, None),
        ("tank_probe_uptime_13", None, "duration"),
        ("termo_tiempo", "Termo Tiempo de actividad", "duration"),
        ("esp_boot", "Tiempo encendido", "timestamp"),
        ("probe_up", "TANK PROBE UPTIME ", None),
    ],
)
def test_uptime_sensors_are_recognised(
    object_id: str, name: str | None, device_class: str | None
) -> None:
    assert is_uptime_sensor(object_id, (None, name), device_class)


@pytest.mark.parametrize(
    ("object_id", "name", "device_class"),
    [
        ("pump_runtime", "Pump runtime", "duration"),
        ("filter_uptime_remaining", "Filter uptime remaining", "duration"),
        ("pump_uptime_today", "Uptime of the pump today", "duration"),
        ("heating_time", "Heating time", "duration"),
        ("last_shower_duration", "Last shower duration", "duration"),
        ("wifi_signal_2", "WiFi signal", "signal_strength"),
        ("tank_temperature", "Tank temperature", "temperature"),
        ("no_uptime_2x", "Nouptime", None),
        # Called uptime, but it measures something else.
        ("probe_uptime", "Uptime", "temperature"),
    ],
)
def test_other_sensors_are_not_uptime(
    object_id: str, name: str, device_class: str | None
) -> None:
    assert not is_uptime_sensor(object_id, (None, name), device_class)


@pytest.mark.parametrize(
    ("unit", "seconds"),
    [
        ("s", 1.0),
        ("sec", 1.0),
        ("seconds", 1.0),
        ("min", 60.0),
        ("minutes", 60.0),
        ("h", 3600.0),
        ("hours", 3600.0),
        ("d", 86400.0),
        ("day", 86400.0),
        ("days", 86400.0),
        ("ms", 0.001),
        ("Days", 86400.0),
        ("H", 3600.0),
        (" MIN ", 60.0),
        (None, 1.0),  # no unit at all: seconds, as ever
    ],
)
def test_uptime_units(unit: str | None, seconds: float) -> None:
    assert uptime_seconds(2.0, unit) == pytest.approx(2 * seconds)


@pytest.mark.parametrize("unit", ["weeks", "%", "°C", "fortnight"])
def test_unknown_uptime_unit_is_not_read_as_seconds(unit: str) -> None:
    assert uptime_seconds(1.77, unit) is None


def test_real_restart_with_the_uptime_in_days() -> None:
    """1.7688 days, then 0.0000418: 3.6 s after the boot."""
    tracker = MaintenanceTracker(MARGIN)
    assert not tracker.uptime("probe", _at(0), uptime_seconds(1.7681, "days"))
    assert not tracker.uptime("probe", _at(1), uptime_seconds(1.7688, "days"))
    assert tracker.uptime("probe", _at(2), uptime_seconds(0.0000418, "days"))
    assert tracker.status(_at(3)).source == SOURCE_RESTART
    # Read as seconds, the same fall is under the tolerance: never a restart.
    blind = MaintenanceTracker(MARGIN)
    blind.uptime("probe", _at(1), 1.7688)
    assert not blind.uptime("probe", _at(2), 0.0000418)
