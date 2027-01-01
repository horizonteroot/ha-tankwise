"""Backup without the tank probe: the estimate, the limits and the notices.

A water heater simulated behind the entities (``Heater``) closes the loop:
it heats while the manual mode is on and its thermostat is closed, loses
heat, and gives the probe, the power and the energy every minute.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
import logging
import math
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.persistent_notification import (
    _async_get_or_create_notifications,
)
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant.common import MockConfigEntry

from custom_components.tankwise_heater.const import (
    BOOTSTRAP_VERSION,
    CONF_APPOINTMENTS,
    CONF_ENERGY_SENSOR,
    CONF_EXPORT_POWER_SENSOR,
    CONF_HOT_WATER_VOLUME_SENSOR,
    CONF_INJECTION_PRICE_SENSOR,
    CONF_NOTIFY_EVENTS,
    CONF_OCCUPANCY_ENTITY,
    CONF_OUTLET_TEMPERATURE_SENSOR,
    CONF_PROBE_BACKUP,
    CONF_PROBE_BACKUP_HOURS,
    CONF_SAFETY_CUT_ENTITY,
    CONF_VOLUME,
    DEFAULT_PARAMETERS,
    DOMAIN,
    NOTICE_PROBE_APPOINTMENT,
    NOTICE_PROBE_PROBLEM,
)
from custom_components.tankwise_heater.diagnostics import (
    async_get_config_entry_diagnostics,
)
from custom_components.tankwise_heater.model.planning import Mode
from custom_components.tankwise_heater.model.probe_fallback import (
    UNCERTAINTY_UNANCHORED_L,
    uncertainty_liters,
)

from .conftest import (
    ENERGY,
    EXPORT_POWER,
    INJECTION,
    MANUAL,
    OCCUPANCY,
    POWER,
    PRICE,
    TEMPERATURE,
    set_input_states,
)
from .test_control import _prices

METER = "sensor.hot_water_meter_total"
OUTLET = "sensor.hot_water_outlet"
SAFETY = "binary_sensor.heater_safety_cut"
DEGRADED = "binary_sensor.tankwise_degraded_mode"
PROBLEM = "binary_sensor.tankwise_probe_problem"
LITERS = "sensor.tankwise_available_liters"
TANK = "sensor.tankwise_tank_temperature"
COST_TODAY = "sensor.tankwise_cost_today"
CELSIUS = {"unit_of_measurement": "°C", "device_class": "temperature"}
VOLUME = 100.0
CUTOFF = 65.6
KWH_PER_K = VOLUME * 4186 / 3.6e6
MORNING = {
    "id": "a1b2c3d4",
    "name": "Morning",
    "time": "06:30",
    "days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
    "liters": 55.0,
    "enabled": True,
    "duration": 60,
}
# The night of the real case: the probe gave its last reading at 01:55, its
# device was offline from 01:57 to 05:50.
START = "2026-12-23 01:20:00+01:00"
LOST = (1, 57)
BACK = (5, 50)
# The evening before, for an earlier outage of hours.
EVENING = "2026-12-22 20:00:00+01:00"


@pytest.fixture(autouse=True)
def info_log(caplog: pytest.LogCaptureFixture) -> None:
    """The logbook entries are INFO lines of the log too."""
    caplog.set_level(logging.INFO, logger="custom_components.tankwise_heater")


@pytest.fixture
def extra_options() -> dict[str, Any]:
    return {}


@pytest.fixture
def entry_options(extra_options: dict[str, Any]) -> dict[str, Any]:
    return {
        **DEFAULT_PARAMETERS,
        CONF_VOLUME: VOLUME,
        CONF_ENERGY_SENSOR: ENERGY,
        CONF_INJECTION_PRICE_SENSOR: INJECTION,
        CONF_EXPORT_POWER_SENSOR: EXPORT_POWER,
        CONF_APPOINTMENTS: [MORNING],
        CONF_NOTIFY_EVENTS: [NOTICE_PROBE_PROBLEM, NOTICE_PROBE_APPOINTMENT],
        CONF_PROBE_BACKUP: True,
        **extra_options,
    }


def stored_tank(now: datetime, temperature: float, **overrides: Any) -> dict[str, Any]:
    """A model calibrated before the night, its cut-off learned and recent."""
    cutoffs = [65.6, 64.7, 66.8, 65.5, 65.6]
    tank = {
        "format": 2,
        "equivalent_temperature": temperature,
        "ua": 0.9,
        "ua_covariance": 0.0005,
        "loss_windows": 5,
        "capacity_samples": [1.0, 1.0, 1.0],
        "heater_power_w": 1500.0,
        "heater_power_samples": 500,
        "cutoff_samples": cutoffs,
        "cutoff_times": [
            (now - timedelta(days=len(cutoffs) - index)).isoformat()
            for index in range(len(cutoffs))
        ],
        "uncertain": False,
        "calibration_count": 20,
        "last_calibration": (now - timedelta(days=1)).isoformat(),
        "last_valid_time": (now - timedelta(minutes=1)).isoformat(),
        "last_energy": 100.0,
        "consumptions": [],
    }
    tank.update(overrides)
    return tank


@dataclass
class Heater:
    """The water heater behind the entities, minute by minute."""

    hass: HomeAssistant
    entry: MockConfigEntry
    freezer: FrozenDateTimeFactory
    temperature: float
    cutoff: float = CUTOFF
    power_w: float = 1500.0
    energy: float = 100.0
    meter: float | None = None  # litres counted; None: no hot water meter
    probe: bool = True
    power_sensor: bool = True
    regulator: bool = True
    thermostat: bool = True  # False: it never cuts
    closed: bool = True
    orders: list[tuple[str, str]] = field(default_factory=list)
    heated_kwh: float = 0.0

    async def minute(self, *, draw_liters: float = 0.0, refresh: bool = True) -> None:
        """One minute of the heater, then one update of TankWise."""
        hass = self.hass
        manual = hass.states.get(MANUAL).state == "on"
        if self.temperature >= self.cutoff and self.thermostat:
            self.closed = False
        elif self.temperature <= self.cutoff - 3:
            self.closed = True
        power = self.power_w if manual and self.closed and self.regulator else 0.0
        heat = power / 1000 / 60
        self.energy += heat
        self.heated_kwh += heat
        # A mixed tank: each litre drawn leaves at the mean and comes in cold.
        self.temperature += heat / KWH_PER_K
        self.temperature -= draw_liters / VOLUME * (self.temperature - 15.0)
        self.temperature = 20 + (self.temperature - 20) * math.exp(
            -0.9 / (KWH_PER_K * 1000) / 60
        )
        if self.meter is not None:
            self.meter += draw_liters
        self.freezer.tick(timedelta(minutes=1))
        hass.states.async_set(
            TEMPERATURE,
            f"{self.temperature:.2f}" if self.probe else "unavailable",
            CELSIUS,
            force_update=True,
        )
        watts = {"unit_of_measurement": "W", "device_class": "power"}
        hass.states.async_set(
            POWER, f"{power:.0f}" if self.power_sensor else "unavailable", watts
        )
        hass.states.async_set(
            ENERGY,
            f"{self.energy:.4f}" if self.power_sensor else "unavailable",
            hass.states.get(ENERGY).attributes,
        )
        if self.meter is not None:
            hass.states.async_set(
                METER,
                f"{self.meter:.1f}" if self.meter >= 0 else "unavailable",
                {"unit_of_measurement": "L"},
            )
        if not self.regulator:
            hass.states.async_set(MANUAL, "unavailable")
        elif hass.states.get(MANUAL).state == "unavailable":
            hass.states.async_set(MANUAL, "off")
        if refresh:
            await self.entry.runtime_data.async_refresh()
            await hass.async_block_till_done()

    async def until(self, hour: int, minute: int = 0, **kwargs: Any) -> None:
        """Run until a local time of the night."""
        while True:
            local = dt_util.as_local(dt_util.utcnow())
            if (local.hour, local.minute) >= (hour, minute):
                return
            await self.minute(**kwargs)

    @property
    def switched(self) -> list[str]:
        """The orders to the manual mode, in order."""
        return [service for entity, service in self.orders if entity == MANUAL]


async def start(
    hass: HomeAssistant,
    entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
    *,
    temperature: float = 44.0,
    moment: str = START,
    cheap: tuple[int, ...] = (3,),
    meter: bool = False,
    mode: Mode = Mode.AUTO,
    tank: dict[str, Any] | None = None,
) -> Heater:
    """TankWise set up over a calibrated model, in a mode that acts."""
    freezer.move_to(moment)
    await hass.config.async_set_time_zone("Europe/Berlin")
    now = dt_util.utcnow()
    hass_storage[f"{DOMAIN}.{entry.entry_id}"] = {
        "version": 1,
        "minor_version": 1,
        "key": f"{DOMAIN}.{entry.entry_id}",
        "data": {
            "bootstrap": {"status": "done", "version": BOOTSTRAP_VERSION},
            "tank": {**stored_tank(now, temperature), **(tank or {})},
        },
    }
    set_input_states(hass, temperature=f"{temperature:.2f}", energy="100.0")
    hass.states.async_set(PRICE, "0.20", _prices(0.20, cheap, 0.08))
    hass.states.async_set(INJECTION, "0.05", _prices(0.05, (), 0.05))
    hass.states.async_set(EXPORT_POWER, "0", {"unit_of_measurement": "W"})
    hass.states.async_set(OUTLET, "22.0", CELSIUS)
    hass.states.async_set(SAFETY, "off")
    hass.states.async_set(OCCUPANCY, "on")
    if meter:
        hass.states.async_set(METER, "1000.0", {"unit_of_measurement": "L"})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    heater = Heater(hass, entry, freezer, temperature, meter=1000.0 if meter else None)

    # The orders reach the regulator: its manual mode follows them.
    async def _switch(call: Any) -> None:
        entities = call.data["entity_id"]
        for entity_id in [entities] if isinstance(entities, str) else entities:
            heater.orders.append((entity_id, call.service))
            if heater.regulator:
                hass.states.async_set(
                    entity_id,
                    "on" if call.service == "turn_on" else "off",
                    context=call.context,
                )

    hass.services.async_register("switch", "turn_on", _switch)
    hass.services.async_register("switch", "turn_off", _switch)
    await entry.runtime_data.async_set_mode(mode)
    await hass.async_block_till_done()
    return heater


def notices(hass: HomeAssistant) -> list[str]:
    return [
        item["message"] for item in _async_get_or_create_notifications(hass).values()
    ]


async def night(heater: Heater, *, back: tuple[int, int] | None = BACK) -> None:
    """The night of the real case, until the appointment starts."""
    await heater.until(*LOST)
    heater.probe = False
    if back is not None:
        await heater.until(*back)
        heater.probe = True
    await heater.until(6, 30)


def logbook(caplog: pytest.LogCaptureFixture) -> list[str]:
    return [
        record.getMessage()
        for record in caplog.records
        if record.filename == "messages.py"
    ]


def clock() -> tuple[int, int]:
    local = dt_util.as_local(dt_util.utcnow())
    return local.hour, local.minute


# ----------------------------------------------------------------------
# The real case
# ----------------------------------------------------------------------


async def test_real_case_with_the_backup_heats_at_three_and_covers_the_morning(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Probe down 01:57-05:50: the 3:00 heating runs and 6:30 is covered."""
    heater = await start(hass, mock_entry, freezer, hass_storage)
    coordinator = mock_entry.runtime_data
    await heater.until(*LOST)
    planned = sum(
        slot.grid_kwh
        for slot in coordinator.planner.plan.slots
        if dt_util.as_local(slot.start).hour == 3
        and dt_util.as_local(slot.start).day == 23
    )
    assert planned == pytest.approx(1.5, abs=0.1)
    heater.probe = False

    await heater.until(2, 30)
    # The measurements stay unavailable: the estimate is never one of them.
    assert hass.states.get(LITERS).state == "unavailable"
    assert hass.states.get(TANK).state == "unavailable"
    assert hass.states.get(DEGRADED).state == "on"
    degraded = hass.states.get(DEGRADED).attributes
    assert degraded["reason"] == "probe"
    assert degraded["backup_active"] is False
    assert degraded["backup_appointment"] == "Morning"
    assert degraded["backup_hold"] is None
    assert degraded["backup_energy_kwh"] == 0
    assert degraded["backup_max_energy_kwh"] > planned
    assert dt_util.parse_datetime(
        degraded["backup_deadline"]
    ) == dt_util.parse_datetime("2026-12-23 07:57:00+01:00")
    problem = hass.states.get(PROBLEM).attributes
    assert problem["estimate"]["estimated"] is True
    assert problem["estimate"]["prudent_liters"] < problem["estimate"]["liters"]
    assert heater.switched == []
    [outage] = notices(hass)
    assert "will heat with the backup for Morning (06:30)" in outage

    await heater.until(3, 5)
    assert heater.switched == ["turn_on"]
    assert hass.states.get(DEGRADED).attributes["backup_active"] is True
    await heater.until(4, 30)
    assert heater.switched == ["turn_on", "turn_off"]
    assert heater.heated_kwh == pytest.approx(planned, abs=0.05)
    estimate = coordinator.backup.estimate
    assert estimate.temperature == pytest.approx(heater.temperature, abs=0.5)

    await heater.until(*BACK)
    heater.probe = True
    before = list(heater.switched)
    heating = hass.states.get(MANUAL).state
    await heater.until(5, 52)
    # Not trusted at its first reading.
    assert coordinator.backup.blind
    assert hass.states.get(LITERS).state == "unavailable"
    await heater.until(5, 56)
    assert not coordinator.backup.blind
    assert float(hass.states.get(LITERS).state) > 0
    # The new plan goes on heating: the heater is not switched off and on.
    assert hass.states.get(MANUAL).state == heating == "on"
    assert heater.switched == before
    assert hass.states.get(DEGRADED).state == "off"

    await heater.until(6, 30)
    assert float(hass.states.get(LITERS).state) >= MORNING["liters"]
    assert heater.switched == ["turn_on", "turn_off", "turn_on", "turn_off"]
    report = coordinator.backup.fallback.last_report
    assert report["backup_energy_kwh"] == pytest.approx(1.68, abs=0.1)
    assert abs(report["error_liters"]) < 3
    assert abs(report["error_temperature"]) < 1
    assert report["backup_stopped"] is None
    diagnostics = await async_get_config_entry_diagnostics(hass, mock_entry)
    assert diagnostics["probe_backup"]["last_outage"] == report
    assert diagnostics["probe_backup"]["estimate"] is None
    # The energy of the backup is in the cost of the day like any heating.
    assert float(hass.states.get(COST_TODAY).state) == pytest.approx(
        heater.heated_kwh * 0.2, abs=0.12
    )
    lines = logbook(caplog)
    assert any(
        "Backup without the probe: heating for Morning (06:30), a heating the "
        "plan already had" in line
        for line in lines
    )
    assert any("The tank probe is trusted again" in line for line in lines)
    texts = notices(hass)
    assert sum("with the tank probe still down" in text for text in texts) == 1
    assert any("TankWise heats for it with the backup" in text for text in texts)


@pytest.mark.parametrize("extra_options", [{CONF_PROBE_BACKUP: False}])
async def test_real_case_without_the_option_is_as_before(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Option off: nothing is heated without the probe, as in 0.31.1."""
    heater = await start(hass, mock_entry, freezer, hass_storage)
    coordinator = mock_entry.runtime_data
    await heater.until(*LOST)
    heater.probe = False
    await heater.until(*BACK)
    assert heater.switched == []
    assert heater.heated_kwh == 0
    assert hass.states.get(DEGRADED).attributes["backup_hold"] == "option_off"
    assert hass.states.get(DEGRADED).attributes["backup_deadline"] is None
    # The model was frozen where the last reading left it, as before.
    assert coordinator.data.tank.available is False
    texts = notices(hass)
    assert any(
        "does not heat from the grid until it is back." in text for text in texts
    )
    assert not any("backup" in text for text in texts if "since" in text)
    heater.probe = True
    await heater.minute()
    # Trusted at its first reading, and the guardian starts at once.
    assert coordinator.data.tank.available is True
    assert heater.switched == ["turn_on"]
    await heater.until(6, 30)
    assert float(hass.states.get(LITERS).state) < MORNING["liters"]
    assert not any("Backup without the probe" in line for line in logbook(caplog))


async def test_probe_never_returns(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
) -> None:
    """It heats for the appointment within its caps, and nothing after it."""
    heater = await start(hass, mock_entry, freezer, hass_storage)
    coordinator = mock_entry.runtime_data
    await night(heater, back=None)
    blind = coordinator.backup.fallback.blind
    assert heater.heated_kwh > 1.4
    assert blind.energy_kwh == pytest.approx(heater.heated_kwh, abs=0.03)
    assert blind.energy_kwh <= blind.budget_kwh
    # At 6:30 the simulated tank holds the appointment.
    assert heater.temperature > 55
    assert coordinator.backup.estimate.prudent_liters >= MORNING["liters"]
    spent = heater.heated_kwh
    await heater.until(9, 0)
    assert heater.heated_kwh == spent
    assert hass.states.get(MANUAL).state == "off"
    assert hass.states.get(DEGRADED).attributes["backup_hold"] == "expired"
    assert hass.states.get(DEGRADED).attributes["backup_active"] is False


# ----------------------------------------------------------------------
# What else fails, and the water drawn meanwhile
# ----------------------------------------------------------------------

METERED = {CONF_HOT_WATER_VOLUME_SENSOR: METER, CONF_OUTLET_TEMPERATURE_SENSOR: OUTLET}


@pytest.mark.parametrize("extra_options", [METERED])
async def test_probe_outlet_and_meter_fail_together(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
) -> None:
    """One device for them all: the backup needs none of the others."""
    heater = await start(hass, mock_entry, freezer, hass_storage, meter=True)
    coordinator = mock_entry.runtime_data
    await heater.until(*LOST)
    heater.probe = False
    heater.meter = -1.0  # unavailable
    hass.states.async_set(OUTLET, "unavailable")
    await heater.until(4, 30)
    estimate = coordinator.backup.estimate
    assert estimate.metered is False
    assert estimate.outlet_used is False
    assert heater.heated_kwh > 1.4
    assert hass.states.get(PROBLEM).attributes["estimate"]["draws_metered"] is False
    await heater.until(6, 30)
    assert heater.temperature > 55


@pytest.mark.parametrize("extra_options", [METERED])
async def test_long_shower_with_the_meter_is_counted(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
) -> None:
    """The litres of the meter lower the estimate, and more is heated."""
    heater = await start(hass, mock_entry, freezer, hass_storage, meter=True)
    coordinator = mock_entry.runtime_data
    await heater.until(*LOST)
    heater.probe = False
    await heater.until(4, 10)
    before = coordinator.backup.estimate
    for _ in range(10):
        await heater.minute(draw_liters=5.0)
    after = coordinator.backup.estimate
    assert after.metered is True
    assert after.drawn_liters == pytest.approx(50.0, abs=1)
    assert after.liters < before.liters - 20
    assert after.uncertainty_liters > before.uncertainty_liters + 4
    # Each litre is taken to leave at the temperature of the hot water (the
    # simulated tank mixes): the estimate stays on the prudent side.
    assert heater.temperature - 10 < after.temperature <= heater.temperature
    await heater.until(6, 30)
    blind = coordinator.backup.fallback.blind
    # The shower is paid again, within the budget, which grows with it.
    assert heater.heated_kwh > 2.5
    assert blind.energy_kwh <= blind.budget_kwh
    assert blind.stopped is None


async def test_long_shower_without_a_meter_is_bounded_by_the_budget(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
) -> None:
    """Nothing sees the shower: the estimate is told wrong when the probe is back."""
    heater = await start(hass, mock_entry, freezer, hass_storage)
    coordinator = mock_entry.runtime_data
    await heater.until(*LOST)
    heater.probe = False
    await heater.until(4, 10)
    for _ in range(10):
        await heater.minute(draw_liters=5.0)
    assert coordinator.backup.estimate.metered is False
    await heater.until(*BACK)
    blind = coordinator.backup.fallback.blind
    assert blind.energy_kwh <= blind.budget_kwh
    assert heater.temperature < CUTOFF
    heater.probe = True
    await heater.until(5, 56)
    report = coordinator.backup.fallback.last_report
    assert report["error_liters"] > 10  # the estimate promised more
    # The probe corrects the model, and the guardian heats on what is measured.
    assert coordinator.data.tank.equivalent_temperature == pytest.approx(
        heater.temperature, abs=1.5
    )
    assert hass.states.get(MANUAL).state == "on"


@pytest.mark.parametrize(("temperature", "heats"), [(65.0, False), (62.0, True)])
async def test_tank_already_hot_is_not_heated(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
    temperature: float,
    heats: bool,
) -> None:
    """Covered by the estimate: nothing; almost covered: only the last check."""
    heater = await start(
        hass, mock_entry, freezer, hass_storage, temperature=temperature
    )
    await heater.until(*LOST)
    heater.probe = False
    await heater.until(5, 40)
    assert heater.switched == []
    assert any("by the estimate it is covered" in text for text in notices(hass))
    highest = heater.temperature
    while clock() < (6, 30):
        await heater.minute()
        highest = max(highest, heater.temperature)
    assert bool(heater.switched) is heats
    assert heater.heated_kwh <= 0.6
    assert highest < CUTOFF + 0.5


# ----------------------------------------------------------------------
# Limits
# ----------------------------------------------------------------------


async def test_thermostat_cut_off_ends_the_backup_with_the_tank_full(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """No power for three minutes: full at the learned cut-off, no retry."""
    heater = await start(hass, mock_entry, freezer, hass_storage)
    coordinator = mock_entry.runtime_data
    await heater.until(*LOST)
    heater.probe = False
    heater.cutoff = 48.0  # it cuts long before the estimate expects it
    await heater.until(3, 40)
    assert heater.switched == ["turn_on", "turn_off"]
    assert any(
        "the thermostat cut off. The tank is taken as full at the learned "
        "cut-off (65.6 °C)" in line
        for line in logbook(caplog)
    )
    estimate = coordinator.backup.estimate
    assert estimate.temperature == pytest.approx(65.6, abs=0.3)
    assert estimate.to_cutoff_kwh < 0.1
    blind = coordinator.backup.fallback.blind
    assert blind.cutoffs == 1
    assert blind.stopped is None
    spent = heater.heated_kwh
    await heater.until(6, 30)
    assert heater.switched == ["turn_on", "turn_off"]
    assert heater.heated_kwh == spent
    assert not any(
        "backup without the tank probe has stopped" in text for text in notices(hass)
    )
    # Nothing of it was learned as a cut-off.
    assert len(coordinator.model.cutoff_samples) == 5


async def test_power_measurement_lost_stops_the_backup(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
    caplog: pytest.LogCaptureFixture,
) -> None:
    heater = await start(hass, mock_entry, freezer, hass_storage)
    await heater.until(*LOST)
    heater.probe = False
    await heater.until(3, 10)
    assert hass.states.get(MANUAL).state == "on"
    heater.power_sensor = False
    await heater.minute()
    await heater.minute()
    assert hass.states.get(MANUAL).state == "off"
    assert hass.states.get(DEGRADED).attributes["backup_hold"] == "no_power"
    assert any(
        "Backup without the probe stopped: the power of the element is not "
        "available" in line
        for line in logbook(caplog)
    )
    assert any(
        "The backup without the tank probe has stopped: the power of the "
        "element is not available" in text
        for text in notices(hass)
    )
    spent = heater.heated_kwh
    await heater.until(3, 40)
    assert heater.heated_kwh == spent


async def test_regulator_lost_stops_the_backup(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
) -> None:
    heater = await start(hass, mock_entry, freezer, hass_storage)
    coordinator = mock_entry.runtime_data
    await heater.until(*LOST)
    heater.probe = False
    await heater.until(3, 10)
    heater.regulator = False
    await heater.minute()
    await heater.minute()
    assert coordinator.backup.decision.heat is False
    assert hass.states.get(DEGRADED).attributes["backup_hold"] == "no_regulator"
    assert any("the regulator is not available" in text for text in notices(hass))


@pytest.mark.parametrize("extra_options", [{CONF_PROBE_BACKUP_HOURS: 2}])
async def test_longest_time_without_the_probe(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
) -> None:
    """Two hours from the last reading: the appointment is too far away."""
    heater = await start(hass, mock_entry, freezer, hass_storage)
    await night(heater, back=None)
    assert heater.heated_kwh == 0
    assert hass.states.get(DEGRADED).attributes["backup_hold"] == "expired"
    assert any("Check the water heater" in text for text in notices(hass))


# ----------------------------------------------------------------------
# Restart, and a probe that comes and goes
# ----------------------------------------------------------------------


async def test_restart_in_the_middle_of_the_backup(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
) -> None:
    """The counters, the estimate and the limits survive a reload."""
    heater = await start(hass, mock_entry, freezer, hass_storage)
    await heater.until(*LOST)
    heater.probe = False
    await heater.until(3, 20)
    backup = mock_entry.runtime_data.backup
    blind = backup.fallback.blind
    spent, since, budget = blind.energy_kwh, blind.since, blind.budget_kwh
    estimate = backup.estimate
    assert spent > 0.4

    assert await hass.config_entries.async_reload(mock_entry.entry_id)
    await hass.async_block_till_done()
    await heater.minute()
    backup = mock_entry.runtime_data.backup
    blind = backup.fallback.blind
    assert blind.since == since
    assert blind.energy_kwh >= spent
    assert blind.budget_kwh == pytest.approx(budget, abs=0.1)
    assert backup.estimate.temperature == pytest.approx(
        estimate.temperature + 0.2, abs=0.4
    )
    assert backup.estimate.since == since
    await heater.until(4, 30)
    # The planned heating ends where it would have ended.
    assert heater.heated_kwh == pytest.approx(1.5, abs=0.1)
    assert hass.states.get(MANUAL).state == "off"
    assert backup.estimate.temperature == pytest.approx(heater.temperature, abs=0.7)


async def test_probe_that_comes_and_goes(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
) -> None:
    """Up three minutes, down three: one heating, one notice of each kind."""
    heater = await start(hass, mock_entry, freezer, hass_storage)
    coordinator = mock_entry.runtime_data
    await heater.until(*LOST)
    heater.probe = False
    await heater.until(2, 40)
    while clock() < (4, 40):
        heater.probe = (clock()[1] // 3) % 2 == 0
        await heater.minute()
    heater.probe = False
    await heater.until(6, 30)
    # The planned heating in one piece, and the last check: nothing else.
    assert heater.switched[:2] == ["turn_on", "turn_off"]
    assert len(heater.switched) <= 4
    assert heater.heated_kwh >= 1.4
    blind = coordinator.backup.fallback.blind
    assert blind.energy_kwh <= blind.budget_kwh
    texts = notices(hass)
    assert sum("with the tank probe still down" in text for text in texts) == 1
    assert sum("has given no data since" in text for text in texts) == 1


# ----------------------------------------------------------------------
# When the backup must not act
# ----------------------------------------------------------------------


@pytest.mark.parametrize("extra_options", [{CONF_OCCUPANCY_ENTITY: OCCUPANCY}])
async def test_empty_home_is_not_heated(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
) -> None:
    heater = await start(hass, mock_entry, freezer, hass_storage)
    hass.states.async_set(OCCUPANCY, "off")
    await night(heater, back=None)
    assert heater.switched == []
    assert hass.states.get(DEGRADED).attributes["backup_hold"] in (
        "away",
        "no_appointment",
    )
    assert hass.states.get(DEGRADED).attributes["backup_active"] is False


@pytest.mark.parametrize("mode", [Mode.HOLIDAY, Mode.SHADOW, Mode.OFF])
async def test_modes_that_do_not_heat(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
    mode: Mode,
) -> None:
    heater = await start(hass, mock_entry, freezer, hass_storage, mode=mode)
    await night(heater, back=None)
    assert heater.switched == []
    assert heater.heated_kwh == 0
    assert mock_entry.runtime_data.backup.decision.hold.value == "mode"


@pytest.mark.parametrize("mode", [Mode.ECO, Mode.COMFORT])
async def test_eco_and_comfort_heat_like_auto(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
    mode: Mode,
) -> None:
    heater = await start(hass, mock_entry, freezer, hass_storage, mode=mode)
    await night(heater, back=None)
    assert heater.heated_kwh > 1.0
    assert mock_entry.runtime_data.backup.fallback.blind.stopped is None


OLD = (dt_util.parse_datetime("2026-12-01 12:00:00+00:00")).isoformat()


@pytest.mark.parametrize(
    ("extra_options", "tank", "hold"),
    [
        ({}, {"uncertain": True, "calibration_count": 0}, "not_calibrated"),
        (
            {},
            {"cutoff_samples": [65.6, 65.5], "cutoff_times": [OLD, OLD]},
            "cutoff_not_learned",
        ),
        ({}, {"cutoff_times": [OLD] * 5}, "cutoff_old"),
        ({CONF_SAFETY_CUT_ENTITY: SAFETY}, {}, "safety_cut"),
    ],
)
async def test_each_missing_condition_prevents_the_backup(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
    tank: dict[str, Any],
    hold: str,
) -> None:
    """Model, cut-off samples, cut-off age and the safety cut, one by one."""
    heater = await start(hass, mock_entry, freezer, hass_storage, tank=tank)
    if hold == "safety_cut":
        hass.states.async_set(SAFETY, "on")
    await night(heater, back=None)
    assert heater.switched == []
    assert heater.heated_kwh == 0
    assert hass.states.get(DEGRADED).attributes["backup_hold"] == hold
    texts = notices(hass)
    assert any("the backup does not act" in text for text in texts)
    assert any("Check the water heater" in text for text in texts)


async def test_last_reading_at_the_safety_maximum_prevents_the_backup(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
) -> None:
    heater = await start(hass, mock_entry, freezer, hass_storage)
    mock_entry.runtime_data.settings["max_temperature"] = 43.0
    await night(heater, back=None)
    assert heater.switched == []
    assert hass.states.get(DEGRADED).attributes["backup_hold"] == "too_hot"


@pytest.mark.parametrize("missing", ["power", "regulator"])
async def test_without_power_or_regulator_the_backup_does_not_start(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
    missing: str,
) -> None:
    heater = await start(hass, mock_entry, freezer, hass_storage)
    await heater.until(*LOST)
    heater.probe = False
    if missing == "power":
        heater.power_sensor = False
    else:
        heater.regulator = False
    await heater.until(6, 30)
    assert heater.heated_kwh == 0
    assert "turn_on" not in heater.switched
    assert hass.states.get(DEGRADED).attributes["backup_hold"] == f"no_{missing}"


# ----------------------------------------------------------------------
# SolarSplit
# ----------------------------------------------------------------------


async def test_backup_in_the_coordination_messages(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The messages there are: critical until the appointment, a grid heating."""
    heater = await start(hass, mock_entry, freezer, hass_storage)
    coordinator = mock_entry.runtime_data
    sent: dict[str, dict[str, Any]] = {}
    monkeypatch.setattr(
        coordinator.coordination,
        "publish",
        lambda kind, payload, **_: sent.__setitem__(kind, payload),
    )

    def publish() -> None:
        """What a session with SolarSplit would be sent now."""
        coordinator.coordination.peer = object()
        try:
            coordinator._publish_coordination(
                dt_util.utcnow(), coordinator.data.tank, [], (0.0, "none")
            )
        finally:
            coordinator.coordination.peer = None

    await heater.until(*LOST)
    heater.probe = False
    await heater.until(2, 30)
    publish()
    # Without the probe and without heating: the messages of 0.31.1.
    assert sent["urgency"] == {"level": "none", "reason": None, "until": None}
    started = dt_util.parse_datetime("2026-12-23 03:00:00+01:00")
    await heater.until(3, 10)
    publish()
    due = dt_util.parse_datetime("2026-12-23 06:30:00+01:00")
    assert sent["urgency"]["level"] == "critical"
    assert dt_util.parse_datetime(sent["urgency"]["until"]) == due
    slots = sent["grid_heating_plan"]["slots"]
    # A grid heating like the guardian's: from its start to the appointment.
    assert {
        "start": "2026-12-23T03:00:00+01:00",
        "end": "2026-12-23T06:30:00+01:00",
        "power_w": 1500,
    } in slots
    # The refusal of the sun never holds the heating of the backup back.
    assert coordinator.backup.heating == (started, due)


async def test_an_error_in_the_backup_never_stops_the_control(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The update goes on, without the probe nothing is heated, as before."""
    heater = await start(hass, mock_entry, freezer, hass_storage)
    coordinator = mock_entry.runtime_data
    await heater.until(*LOST)
    heater.probe = False
    await heater.until(3, 10)
    assert hass.states.get(MANUAL).state == "on"

    def broken(*_: Any, **__: Any) -> None:
        raise RuntimeError("broken")

    monkeypatch.setattr(coordinator.backup.fallback, "decide", broken)
    monkeypatch.setattr(coordinator.backup.shadow, "blind_step", broken)
    await heater.minute()
    await heater.minute()
    assert coordinator.last_update_success is True
    assert hass.states.get(MANUAL).state == "off"
    assert coordinator.backup.estimate is None
    assert hass.states.get(DEGRADED).state == "on"


# ----------------------------------------------------------------------
# A model left uncertain by an earlier outage
# ----------------------------------------------------------------------

# The model as an earlier long outage left it: calibrated before, uncertain
# by the gap in the data since.
AFTER_OUTAGE = {
    "uncertain": True,
    "uncertain_reason": "data_gap",
    "uncertain_since": "2026-12-22T05:50:00+01:00",
    "last_calibration": "2026-12-21T15:50:00+01:00",
}


async def stable_for(heater: Heater, minutes: int) -> None:
    """Run until the probe has been reliable for so long, then lose it."""
    fallback = heater.entry.runtime_data.backup.fallback
    while (fallback.reliable_for() or timedelta(0)) < timedelta(minutes=minutes):
        await heater.minute()
    assert fallback.reliable_for() == timedelta(minutes=minutes)
    heater.probe = False


@pytest.mark.parametrize("extra_options", [{CONF_PROBE_BACKUP: False}])
async def test_long_outage_then_thirty_stable_minutes_and_the_backup_acts(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """The real case: 233 minutes without the probe and the backup off.

    The model is left uncertain. The backup is switched on afterwards, the
    probe stays up, and the next outage finds the backup ready.
    """
    heater = await start(hass, mock_entry, freezer, hass_storage, moment=EVENING)
    await heater.until(20, 30)
    heater.probe = False
    while clock() != (0, 23):
        await heater.minute()
    assert heater.switched == []
    heater.probe = True
    await heater.minute()
    tank = mock_entry.runtime_data.data.tank
    assert (tank.status.value, tank.status_reason) == ("uncertain", "data_gap")
    hass.config_entries.async_update_entry(
        mock_entry, options={**mock_entry.options, CONF_PROBE_BACKUP: True}
    )
    await hass.async_block_till_done()
    coordinator = mock_entry.runtime_data
    assert coordinator.backup.enabled is True
    await heater.minute()
    assert hass.states.get(PROBLEM).attributes["backup_ready"] is False
    assert (
        hass.states.get(PROBLEM).attributes["backup_not_ready_reason"]
        == "probe_unstable"
    )

    await stable_for(heater, 30)
    assert hass.states.get(PROBLEM).attributes["backup_ready"] is True
    assert hass.states.get(PROBLEM).attributes["backup_not_ready_reason"] is None
    await heater.until(6, 30)
    blind = coordinator.backup.fallback.blind
    assert (blind.flaps, blind.calibrated, blind.unanchored) == (0, True, True)
    assert coordinator.data.tank.status.value == "uncertain"
    # It heated for the morning, within its budget and below the cut-off.
    assert heater.switched[0] == "turn_on"
    assert hass.states.get(MANUAL).state == "off"
    assert 0.5 < heater.heated_kwh <= blind.budget_kwh + 0.05
    assert blind.stopped is None
    # Never past the learned cut-off: there the backup ends by itself.
    assert heater.temperature <= CUTOFF + 0.1
    assert any("Backup without the probe" in line for line in logbook(caplog))


async def test_uncertain_by_an_outage_and_thirty_stable_minutes_heats_with_a_margin(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
) -> None:
    heater = await start(hass, mock_entry, freezer, hass_storage, tank=AFTER_OUTAGE)
    coordinator = mock_entry.runtime_data
    await heater.minute()
    assert coordinator.data.tank.status_reason == "data_gap"
    await stable_for(heater, 30)
    await heater.until(2, 30)
    blind = coordinator.backup.fallback.blind
    assert (blind.calibrated, blind.unanchored, blind.unstable) == (True, True, False)
    estimate = coordinator.backup.estimate
    plain = uncertainty_liters(
        estimate.timestamp - estimate.since, estimate.drawn_liters, metered=False
    )
    assert estimate.uncertainty_liters == pytest.approx(
        plain + UNCERTAINTY_UNANCHORED_L
    )
    await heater.until(6, 30)
    assert heater.switched[0] == "turn_on"
    assert 0.5 < heater.heated_kwh <= blind.budget_kwh + 0.05
    assert heater.temperature < CUTOFF


async def test_twenty_nine_stable_minutes_and_the_backup_does_not_act(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
) -> None:
    heater = await start(hass, mock_entry, freezer, hass_storage, tank=AFTER_OUTAGE)
    await stable_for(heater, 29)
    attributes = hass.states.get(PROBLEM).attributes
    assert attributes["backup_ready"] is False
    assert attributes["backup_not_ready_reason"] == "probe_unstable"
    await heater.until(6, 30)
    assert heater.switched == []
    assert heater.heated_kwh == 0
    assert hass.states.get(DEGRADED).attributes["backup_hold"] == "probe_unstable"
    assert hass.states.get(PROBLEM).attributes["backup_ready"] is False
    assert any(
        "had not given reliable readings for 30 minutes" in text
        for text in notices(hass)
    )


@pytest.mark.parametrize(
    ("tank", "status"),
    [
        ({"uncertain": True, "calibration_count": 0}, "uncertain"),
        (
            {"uncertain": True, "uncertain_reason": "never_calibrated"},
            "uncertain",
        ),
        (
            {
                "uncertain": True,
                "uncertain_reason": "tank_reset",
                "calibration_count": 0,
                "tank_since": "2026-12-22T10:00:00+01:00",
            },
            "learning",
        ),
        ({"loss_windows": 1}, "learning"),
        ({**AFTER_OUTAGE, "loss_windows": 1}, "uncertain"),
    ],
)
async def test_uncertain_for_other_reasons_and_learning_do_not_act(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
    tank: dict[str, Any],
    status: str,
) -> None:
    heater = await start(hass, mock_entry, freezer, hass_storage, tank=tank)
    await heater.minute()
    assert mock_entry.runtime_data.data.tank.status.value == status
    await stable_for(heater, 35)
    attributes = hass.states.get(PROBLEM).attributes
    assert attributes["backup_ready"] is False
    assert attributes["backup_not_ready_reason"] == "not_calibrated"
    await heater.until(6, 30)
    assert heater.switched == []
    assert heater.heated_kwh == 0
    assert hass.states.get(DEGRADED).attributes["backup_hold"] == "not_calibrated"


@pytest.mark.parametrize(("before", "acts"), [(20, True), (10, False)])
async def test_restart_between_the_two_outages(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
    before: int,
    acts: bool,
) -> None:
    """The stable minutes before a reload count; they are never made up."""
    heater = await start(hass, mock_entry, freezer, hass_storage, tank=AFTER_OUTAGE)
    fallback = mock_entry.runtime_data.backup.fallback
    while (fallback.reliable_for() or timedelta(0)) < timedelta(minutes=before):
        await heater.minute()
    assert await hass.config_entries.async_reload(mock_entry.entry_id)
    await hass.async_block_till_done()
    fallback = mock_entry.runtime_data.backup.fallback
    assert fallback.reliable_for() >= timedelta(minutes=before)
    for _ in range(12):
        await heater.minute()
    assert fallback.reliable_for() == timedelta(minutes=before + 12)
    assert hass.states.get(PROBLEM).attributes["backup_ready"] is acts
    heater.probe = False
    await heater.until(6, 30)
    assert bool(heater.switched) is acts
    hold = hass.states.get(DEGRADED).attributes["backup_hold"]
    assert hold == ("no_appointment" if acts else "probe_unstable")


async def test_restart_without_the_stable_time_stored_counts_from_zero(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
) -> None:
    """A long stop, or the store of 0.32.0: the minutes are not assumed."""
    heater = await start(hass, mock_entry, freezer, hass_storage, tank=AFTER_OUTAGE)
    await stable_for(heater, 31)
    heater.probe = True
    assert await hass.config_entries.async_unload(mock_entry.entry_id)
    await hass.async_block_till_done()
    stored = hass_storage[f"{DOMAIN}.{mock_entry.entry_id}"]["data"]
    assert stored["probe_backup"]["fallback"].pop("reliable_since")
    assert await hass.config_entries.async_setup(mock_entry.entry_id)
    await hass.async_block_till_done()
    fallback = mock_entry.runtime_data.backup.fallback
    assert fallback.reliable_for() in (None, timedelta(0))
    await heater.minute()
    assert hass.states.get(PROBLEM).attributes["backup_ready"] is False
    await stable_for(heater, 10)
    await heater.until(6, 30)
    assert heater.switched == []
    assert hass.states.get(DEGRADED).attributes["backup_hold"] == "probe_unstable"


async def test_probe_that_comes_and_goes_keeps_its_energy_and_its_limits(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
) -> None:
    """Accepted as uncertain, it goes on as one outage: nothing starts again."""
    heater = await start(hass, mock_entry, freezer, hass_storage, tank=AFTER_OUTAGE)
    coordinator = mock_entry.runtime_data
    await stable_for(heater, 30)
    await heater.until(3, 20)
    blind = coordinator.backup.fallback.blind
    spent, budget = blind.energy_kwh, blind.budget_kwh
    assert spent > 0.2
    # A limit stops it, and then the probe comes and goes for an hour.
    heater.thermostat = False
    blind.budget_kwh = blind.energy_kwh
    seen = set()
    while clock() < (4, 40):
        heater.probe = (clock()[1] // 8) % 2 == 0
        await heater.minute()
        blind = coordinator.backup.fallback.blind
        if blind is not None:
            seen.add(blind.flaps)
            assert blind.stopped is not None
            assert blind.unanchored is True
            # Without the probe nothing more is heated in this outage.
            assert not coordinator.backup.decision.heat
    assert max(seen) >= 2
    heater.probe = False
    await heater.minute()
    heated = heater.heated_kwh
    await heater.until(6, 30)
    blind = coordinator.backup.fallback.blind
    assert blind.stopped.value == "budget"
    assert blind.energy_kwh == pytest.approx(spent, abs=0.06)
    assert blind.energy_kwh <= budget + 0.06
    assert heater.heated_kwh == pytest.approx(heated, abs=0.03)


# ----------------------------------------------------------------------
# The probe is back but not trusted yet
# ----------------------------------------------------------------------


async def test_hot_reading_while_the_probe_is_confirmed_stops_the_backup(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """One reading at the safety maximum is enough, before it is trusted."""
    heater = await start(hass, mock_entry, freezer, hass_storage)
    coordinator = mock_entry.runtime_data
    await heater.until(*LOST)
    heater.probe = False
    await heater.until(3, 20)
    assert hass.states.get(MANUAL).state == "on"
    # The tank was much hotter than estimated: the probe says so at once.
    heater.temperature = coordinator.settings["max_temperature"] + 0.5
    heater.thermostat = False
    heater.probe = True
    await heater.minute()
    blind = coordinator.backup.fallback.blind
    assert blind is not None and len(blind.confirming) == 1
    assert blind.stopped.value == "probe_hot"
    assert hass.states.get(MANUAL).state == "off"
    assert heater.switched == ["turn_on", "turn_off"]
    assert hass.states.get(DEGRADED).attributes["backup_stopped"] == "probe_hot"
    lines = logbook(caplog)
    assert any(
        "the tank probe is back and reads the safety maximum or more" in line
        for line in lines
    )
    assert any("reads the safety maximum" in text for text in notices(hass))
    # Lost again: nothing more in this outage.
    heater.probe = False
    heated = heater.heated_kwh
    await heater.until(6, 30)
    assert heater.heated_kwh == heated
    assert heater.switched == ["turn_on", "turn_off"]


async def test_low_reading_while_the_probe_is_confirmed_changes_nothing(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
) -> None:
    """Neither a heating that the backup did not want, nor a wider limit."""
    heater = await start(hass, mock_entry, freezer, hass_storage)
    coordinator = mock_entry.runtime_data
    await heater.until(*LOST)
    heater.probe = False
    await heater.until(2, 30)
    blind = coordinator.backup.fallback.blind
    budget, since = blind.budget_kwh, blind.since
    assert hass.states.get(MANUAL).state == "off"
    real, heater.temperature = heater.temperature, 25.0
    heater.probe = True
    await heater.minute()
    heater.probe = False
    heater.temperature = real
    await heater.minute()
    blind = coordinator.backup.fallback.blind
    assert blind.since == since and blind.flaps == 0
    assert blind.last_temperature > 40
    assert blind.stopped is None
    assert blind.budget_kwh == pytest.approx(budget, abs=0.02)
    assert hass.states.get(MANUAL).state == "off"
    assert heater.switched == []
    await heater.until(6, 30)
    # The planned heating and the last check, as without that reading.
    assert heater.heated_kwh <= blind.budget_kwh + 0.05


# ----------------------------------------------------------------------
# Before the outage: is the backup ready?
# ----------------------------------------------------------------------


async def test_backup_ready_with_the_probe_working(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
) -> None:
    heater = await start(hass, mock_entry, freezer, hass_storage)
    await heater.minute()
    attributes = hass.states.get(PROBLEM).attributes
    assert attributes["backup_ready"] is True
    assert attributes["backup_not_ready_reason"] is None
    # Only on Tank probe problem.
    assert "backup_ready" not in hass.states.get(DEGRADED).attributes
    hass.states.async_set(POWER, "unavailable")
    await mock_entry.runtime_data.async_refresh()
    await hass.async_block_till_done()
    attributes = hass.states.get(PROBLEM).attributes
    assert (attributes["backup_ready"], attributes["backup_not_ready_reason"]) == (
        False,
        "no_power",
    )
    diagnostics = await async_get_config_entry_diagnostics(hass, mock_entry)
    report = diagnostics["probe_backup"]
    assert report["backup_not_ready_reason"] == "no_power"
    assert report["probe_reliable_minutes"] is not None
    # During the outage it says what the backup does.
    await night(heater, back=None)
    attributes = hass.states.get(PROBLEM).attributes
    assert attributes["backup_ready"] is False
    assert attributes["backup_not_ready_reason"] == attributes["backup_hold"]


@pytest.mark.parametrize(
    ("extra_options", "tank", "reason"),
    [
        ({}, {"uncertain": True, "calibration_count": 0}, "not_calibrated"),
        (
            {},
            {"cutoff_samples": [65.6, 65.5], "cutoff_times": [OLD, OLD]},
            "cutoff_not_learned",
        ),
        ({}, {"cutoff_times": [OLD] * 5}, "cutoff_old"),
        ({CONF_SAFETY_CUT_ENTITY: SAFETY}, {}, "safety_cut"),
        ({}, {}, "mode"),
        ({}, {}, "too_hot"),
    ],
)
async def test_backup_not_ready_gives_the_reason_of_the_backup(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
    tank: dict[str, Any],
    reason: str,
) -> None:
    heater = await start(
        hass,
        mock_entry,
        freezer,
        hass_storage,
        tank=tank,
        mode=Mode.SHADOW if reason == "mode" else Mode.AUTO,
    )
    if reason == "safety_cut":
        hass.states.async_set(SAFETY, "on")
    if reason == "too_hot":
        mock_entry.runtime_data.settings["max_temperature"] = 43.0
    await heater.minute()
    attributes = hass.states.get(PROBLEM).attributes
    assert attributes["backup_ready"] is False
    assert attributes["backup_not_ready_reason"] == reason
    assert notices(hass) == []


@pytest.mark.parametrize("extra_options", [{CONF_PROBE_BACKUP: False}])
async def test_backup_ready_with_the_option_off_and_no_notice(
    hass: HomeAssistant,
    mock_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    hass_storage: dict[str, Any],
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Off: it says so, tells nobody, and nothing else changes."""
    heater = await start(hass, mock_entry, freezer, hass_storage, tank=AFTER_OUTAGE)
    await heater.minute()
    attributes = hass.states.get(PROBLEM).attributes
    assert attributes["backup_ready"] is False
    assert attributes["backup_not_ready_reason"] == "option_off"
    await stable_for(heater, 35)
    assert notices(hass) == []
    await heater.until(*BACK)
    # As in 0.32.0: nothing heated, and the estimate without any margin.
    assert heater.switched == []
    assert heater.heated_kwh == 0
    coordinator = mock_entry.runtime_data
    estimate = coordinator.backup.estimate
    assert estimate.uncertainty_liters == pytest.approx(
        uncertainty_liters(
            estimate.timestamp - estimate.since, estimate.drawn_liters, metered=False
        )
    )
    attributes = hass.states.get(PROBLEM).attributes
    assert attributes["backup_not_ready_reason"] == "option_off"
    assert hass.states.get(DEGRADED).attributes["backup_hold"] == "option_off"
    # A hot reading stops nothing that was not there, and it is trusted at once.
    heater.temperature = 80.0
    heater.probe = True
    await heater.minute()
    assert coordinator.backup.fallback.blind is None
    assert coordinator.backup.fallback.recent[1].stopped is None
    assert not any("Backup without the probe" in line for line in logbook(caplog))
    assert not any(
        "backup" in text.lower() for text in notices(hass) if "since" in text
    )
