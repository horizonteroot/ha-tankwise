"""Data update coordinator for TankWise.

Every 60 s the coordinator reads and normalises the input entities and feeds
them to the tank model. An input that is ``unavailable``/``unknown`` (or not
numeric) is reported as ``None``; the coordinator never fails because of it.
If the probe or the heater power is missing, the model freezes (safe mode)
and the tank entities become unavailable.

On the first start the tank model is rebuilt in the background from the
recorder history (see :mod:`.bootstrap`).
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import (
    CALLBACK_TYPE,
    Event,
    EventStateChangedData,
    EventStateReportedData,
    HassJob,
    HomeAssistant,
    State,
    callback,
)
from homeassistant.helpers import (
    device_registry as dr,
    entity_registry as er,
    issue_registry as ir,
)
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_state_report_event,
)
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator
from homeassistant.util import dt as dt_util

from . import coordination_data
from .bootstrap import BootstrapInfo, BootstrapStatus, async_bootstrap
from .compensation_history import async_import_compensation
from .const import (
    ACTUATOR_NONE,
    ACTUATOR_REGULATOR,
    ACTUATOR_SWITCH,
    BOOTSTRAP_DAYS,
    BOOTSTRAP_INPUT_WAIT,
    BOOTSTRAP_VERSION,
    CONF_ACTUATOR_SWITCH,
    CONF_ACTUATOR_TYPE,
    CONF_AMBIENT_SENSOR,
    CONF_AMBIENT_TEMPERATURE,
    CONF_APPOINTMENT_MARGIN_AT_GOOD_PRICE,
    CONF_APPOINTMENTS,
    CONF_COOPERATIVE_MODE,
    CONF_CUTOFF_POWER_THRESHOLD,
    CONF_CUTOFF_TEMPERATURE,
    CONF_ENERGY_SENSOR,
    CONF_EXPORT_POWER_SENSOR,
    CONF_GRID_EXPORT_SENSOR,
    CONF_GRID_IMPORT_SENSOR,
    CONF_GUESTS_LITERS_PER_PERSON,
    CONF_HEATER_SWITCH,
    CONF_HOT_WATER_FLOW_SENSOR,
    CONF_HOT_WATER_VOLUME_SENSOR,
    CONF_INJECTION_PRICE_SENSOR,
    CONF_INLET_MAX_AGE,
    CONF_INLET_MIN_DRAW_VOLUME,
    CONF_MAINS_SENSOR_PLACEMENT,
    CONF_MAINS_TEMPERATURE_SENSOR,
    CONF_MAINTENANCE_ENTITY,
    CONF_MAINTENANCE_MARGIN,
    CONF_MANUAL_MODE_SWITCH,
    CONF_MASTER_ENTITY,
    CONF_MODEL_ERROR_MIN_LITERS,
    CONF_NOTIFY_PROBE_MINUTES,
    CONF_NOTIFY_PROBE_RESTARTS,
    CONF_OCCUPANCY_ENTITY,
    CONF_OUTLET_PURGE_LITERS,
    CONF_OUTLET_TEMPERATURE_SENSOR,
    CONF_POWER_SENSOR,
    CONF_PRICE_SENSOR,
    CONF_PROBE_POSITION,
    CONF_PROBE_VOLUME_BELOW,
    CONF_PROFILE_DAYS,
    CONF_PROFILE_MODE,
    CONF_RATED_POWER,
    CONF_REGULATOR_ACTIVE_MODES,
    CONF_REGULATOR_MODE_ENTITY,
    CONF_REGULATOR_OUTPUT_SWITCH,
    CONF_REGULATOR_RESTART_REASON_SENSOR,
    CONF_REGULATOR_SENSOR,
    CONF_REGULATOR_UPTIME_SENSOR,
    CONF_RESCUE,
    CONF_SHORTAGE_MIN_LITERS,
    CONF_SHORTAGE_MIN_WH,
    CONF_SOLAR_HEATING_AWAY,
    CONF_SOLAR_PRODUCTION_SENSOR,
    CONF_TEMPERATURE_SENSOR,
    CONF_USABLE_FACTOR_DEFAULT,
    CONF_USEFUL_TEMPERATURE_MARGIN,
    CONF_VOLUME,
    CONF_WATER_REGION,
    CONF_WORKDAY_ENTITY,
    DEFAULT_INLET_MAX_AGE,
    DEFAULT_INLET_MIN_DRAW_VOLUME,
    DEFAULT_MAINTENANCE_MARGIN,
    DEFAULT_PARAMETERS,
    DEFAULT_SETTINGS,
    DOMAIN,
    EVENT_PLAN_AT_RISK,
    EVENT_POWER_REQUEST,
    EVENT_UNUSUAL_DEMAND,
    FORECAST_HOURS,
    ISSUE_FLOW_METER_SUSPECT,
    MAINS_AUTOMATIC,
    MAINS_SOURCE_MANUAL,
    MAINS_SOURCE_SENSOR,
    MAINS_SOURCE_TABLE,
    PART_ALL,
    PART_DEMAND,
    PART_LOSSES,
    PART_TANK,
    PEER_DOMAIN,
    PROBE_SHEATH,
    SETTING_BOOST_TARGET,
    SETTING_COMFORT_MIN_TEMPERATURE,
    SETTING_GUESTS_EXTRA_PEOPLE,
    SETTING_MAINS_WATER_TEMPERATURE,
    SETTING_MAX_TEMPERATURE,
    SETTING_RESERVE_LITERS,
    SETTING_SHOWER_TEMPERATURE,
    SHORTAGE_WINDOW,
    UNUSUAL_DEMAND_BEFORE_HOUR,
    UNUSUAL_DEMAND_FACTOR,
    UPDATE_INTERVAL,
    required_input_keys,
)
from .controller import TankWiseController
from .coordination import (
    DATA_CAPABILITIES,
    MESSAGE_CAPACITY_NOW,
    MESSAGE_GRID_HEATING_PLAN,
    MESSAGE_HEATER_NEED,
    MESSAGE_SOLAR_VALUE,
    MESSAGE_URGENCY,
    STATE_COOPERATIVE,
    Coordination,
)
from .coordination_requests import ANSWER_TIMEOUT, STATUS_REFUSED, Requests
from .inputs import (
    InputError,
    parse_bool,
    parse_measurement,
    parse_numeric,
    parse_text,
    state_unit,
)
from .model.appointments import (
    Appointment,
    AppointmentRequirement,
    AppointmentUsage,
    Breakdown,
    Suggestion,
    appointment_requirement,
    appointment_usage,
    breakdown,
    full_tank_liters,
    load_appointments,
    required_temperature,
    suggestion,
)
from .model.compensation import CompensationEstimate
from .model.control import PROBE_TIMEOUT
from .model.demand import (
    ATYPICAL_GUESTS,
    ATYPICAL_MANUAL,
    DayTypeMode,
    DemandForecast,
    DemandModel,
    DemandParams,
    DemandStatus,
)
from .model.guests import (
    Guests,
    Raise,
    appointment_factor,
    default_until,
    extra_energy,
)
from .model.ledger import Totals
from .model.maintenance import (
    SOURCE_ENTITY,
    MaintenanceStatus,
    MaintenanceTracker,
    is_uptime_sensor,
    uptime_seconds,
)
from .model.optimizer import Plan
from .model.planning import Mode, is_away, mode_factor, mode_quantile
from .model.probe_health import DAY, NOTICE_OUTAGE, WEEK, ProbeHealth, ProbeNotice
from .model.reclose import RecloseLearner
from .model.reference import Comparison
from .model.replay import (
    ROLE_AMBIENT,
    ROLE_ENERGY,
    ROLE_HOT_WATER_FLOW,
    ROLE_HOT_WATER_VOLUME,
    ROLE_MANUAL_MODE,
    ROLE_OCCUPANCY,
    ROLE_OUTLET_TEMPERATURE,
    ROLE_POWER,
    ROLE_REGULATOR,
    ROLE_REGULATOR_MODE,
    ROLE_REGULATOR_OUTPUT,
    ROLE_REGULATOR_RESTART_REASON,
    ROLE_REGULATOR_UPTIME,
    ROLE_TEMPERATURE,
    ROLE_WORKDAY,
)
from .model.tank import (
    DEFAULT_REGULATOR_ACTIVE_MODES,
    PowerDropDetector,
    TankModel,
    TankParams,
    TankSample,
    TankState,
)
from .model.temperature_error import (
    TemperatureErrorSummary,
    TemperatureErrorTracker,
    sample_from_draw,
)
from .model.water import (
    PLACEMENT_CISTERN,
    PLACEMENT_PIPE,
    MainsSensor,
    mains_water_temperature,
)
from .notifications import Notifier
from .planner import Planner
from .probe_backup import ProbeBackup
from .storage import TankWiseStore
from .temperature_error_history import async_import_temperature_error, update_entity

_LOGGER = logging.getLogger(__name__)

type TankWiseConfigEntry = ConfigEntry[TankWiseCoordinator]

RISK_APPOINTMENTS = "appointments"
RISK_DEMAND = "demand"
# The plan counts on the whole surplus: with the surplus SolarSplit reserves
# for the loads ahead of the water heater it would be at risk, and SolarSplit
# gives the water heater priority while this sensor is on.
RISK_SOLAR_PRIORITY = "solar_priority"
# Between two samples the entities that follow the actuator are written
# again when the power moves this much (W), or the output this much (% or W).
LIVE_POWER_STEP = 50.0
LIVE_REGULATOR_STEP = 1.0
# Where the power of the power request sensor comes from, besides the grid.
REQUEST_SURPLUS = "surplus"
REQUEST_NONE = "none"
# Model temperature error: a draw is compared once, when the model closes
# it (minutes after its last litre); and how long the update entity of the
# repository is waited for after the start before the history is read
# without it. It belongs to HACS or, since Home Assistant 2026.11, to the
# Marketplace that replaces it and takes over its entities.
TEMPERATURE_ERROR_FRESH = timedelta(minutes=15)
UPDATE_ENTITY_DOMAINS = frozenset({"hacs", "marketplace"})
UPDATE_ENTITY_WAIT = timedelta(minutes=5)
UPDATE_ENTITY_POLL = timedelta(seconds=10)


@dataclass(frozen=True, slots=True)
class TankReadings:
    """Normalised snapshot of the inputs.

    Temperatures are in °C, power in W and energy in kWh. ``None`` means the
    input is not configured or its state could not be used.
    """

    timestamp: datetime
    temperature: float | None
    power: float | None
    # Last time the probe reported a value (even an unchanged one).
    temperature_updated: datetime | None = None
    energy: float | None = None
    regulator: float | None = None
    manual_mode: bool | None = None
    heater_switch: bool | None = None
    regulator_output: bool | None = None
    master: bool | None = None
    occupancy: bool | None = None
    price: float | None = None
    injection_price: float | None = None
    grid_import: float | None = None
    grid_export: float | None = None
    export_power: float | None = None
    # Real solar production now (W); None without the sensor.
    solar_production: float | None = None
    ambient_temperature: float | None = None
    workday: bool | None = None
    # Hot water meter: cumulative litres and flow rate (L/min).
    hot_water_volume: float | None = None
    hot_water_flow: float | None = None

    @property
    def required_available(self) -> bool:
        """Return True when the inputs the model needs have a usable value."""
        return self.temperature is not None and self.power is not None


@dataclass(frozen=True, slots=True)
class TankWiseData:
    """Data published by the coordinator."""

    readings: TankReadings
    tank: TankState
    shortages_7d: int
    mains_source: str
    forecast: DemandForecast
    # P50 and P90 (kWh) of today: what was drawn so far plus the rest of
    # today; and of the rest of today alone.
    demand_today: tuple[float, float]
    demand_remaining: tuple[float, float]
    # Drawn so far today: kWh and litres (None: no hot water meter).
    observed_today: tuple[float, float | None] = (0.0, None)
    # P50 and P90 of a whole usual day of today's type (profile): kWh, litres.
    profile_today: tuple[float, float] = (0.0, 0.0)
    profile_liters_today: tuple[float, float] | None = None
    # What the guardian, the backup without the probe and the degraded rule
    # ask for each appointment (the litres they had before 0.33).
    appointment_usage: dict[str, AppointmentUsage] = field(default_factory=dict)
    appointment_requirements: dict[str, AppointmentRequirement] = field(
        default_factory=dict
    )
    # The litres of the next block of each appointment and where they come
    # from (the plan's block when it has one), the temperature they need and
    # the suggested litres.
    appointment_breakdowns: dict[str, Breakdown] = field(default_factory=dict)
    appointment_needs: dict[str, AppointmentRequirement] = field(default_factory=dict)
    appointment_suggestions: dict[str, Suggestion] = field(default_factory=dict)
    # Active appointments the tank cannot cover even with the rescue.
    at_risk: list[str] = field(default_factory=list)
    # Surplus power TankWise wants now (W) and its priority (SolarSplit).
    power_request: tuple[float, str] = (0.0, "none")
    # Last anti-legionella cycle really done (60 °C or more for an hour).
    legionella_last: datetime | None = None
    # What the anti-legionella protection is doing (weekly, away, return).
    legionella_status: str | None = None
    # Compensation and energy term of the billing period (None: no grid meters
    # or no injection price).
    compensation: CompensationEstimate | None = None
    # Why hot water cannot be guaranteed: "appointments", "demand",
    # "regulator_unavailable", "probe_unavailable" (empty: plan not at risk).
    risk_reasons: list[str] = field(default_factory=list)
    plan: Plan | None = None
    totals_today: Totals = field(default_factory=Totals)
    totals_month: Totals = field(default_factory=Totals)
    # Against the same heater with a plain thermostat: today, this month
    # and since the comparison started.
    reference_today: Comparison = field(default_factory=Comparison)
    reference_month: Comparison = field(default_factory=Comparison)
    reference_total: Comparison = field(default_factory=Comparison)
    # Maintenance window: devices updated or restarting, readings not learned.
    maintenance: MaintenanceStatus = field(default_factory=MaintenanceStatus)
    # The model's hot layer against the outlet over the last draws (None: no
    # draw measured yet).
    temperature_error: TemperatureErrorSummary | None = None
    # Guests mode: energy added to the demand of each day (kWh, 0: off) and
    # how much the appointments are raised (1: as they are).
    guests_extra_kwh: float = 0.0
    guests_factor: float = 1.0


class TankWiseCoordinator(DataUpdateCoordinator[TankWiseData]):
    """Read the TankWise inputs and run the tank model."""

    config_entry: TankWiseConfigEntry

    def __init__(self, hass: HomeAssistant, entry: TankWiseConfigEntry) -> None:
        """Initialise the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=UPDATE_INTERVAL,
        )
        # Integration version from manifest.json, shown on the device.
        self.sw_version: str | None = None
        self._unusable: set[str] = set()
        # The regulator may be switched off seconds after a thermostat
        # cut-off, so its state is captured at the instant the power falls
        # from state change events, not only every 60 s.
        self._drop_detector = PowerDropDetector(
            float(self.parameters[CONF_CUTOFF_POWER_THRESHOLD]),
            self.regulator_active_modes,
        )
        self._store = TankWiseStore(hass, entry.entry_id)
        self.model = TankModel()
        # The model's hot layer against the outlet, draw by draw; and when
        # this run started (the first draws after a start are not used).
        self.temperature_error = TemperatureErrorTracker()
        self._started = dt_util.utcnow()
        # Guests at home: the mode, how much the appointments that start
        # before its end rise with it, and the last day an unusual demand
        # was announced.
        self.guests = Guests()
        self.guests_raise = Raise()
        # What the guardian asks for each appointment (shower litres).
        self.guardian_liters: dict[str, float] = {}
        self._unusual_day: date | None = None
        self.settings: dict[str, float] = dict(DEFAULT_SETTINGS)
        self.bootstrap = BootstrapInfo(BootstrapStatus.PENDING)
        self._last_sample: TankSample | None = None
        # Entities that follow the actuator between two samples.
        self._live_listeners: list[Callable[[], None]] = []
        # The thermostat as last observed, for SolarSplit: open after a cut-off
        # until the element is seen drawing power again. Not saved: after a
        # start it is taken as closed until a cut-off is observed.
        self._thermostat = coordination_data.ThermostatWatch()
        # How far below its cut-off the thermostat closes again, learned.
        self.reclose = RecloseLearner()
        self.demand = DemandModel(dt_util.get_default_time_zone())
        # Workday status of the coming days, from the workday integration.
        self._workdays: dict[date, bool] = {}
        self.planner = Planner(self)
        # Coordination with SolarSplit: the session, and the data messages
        # (TankWise sends its need and receives SolarSplit's reserve).
        self.coordination = Coordination(
            hass,
            domain=DOMAIN,
            peer_domain=PEER_DOMAIN,
            entry_id=entry.entry_id,
            cooperative=bool(entry.options.get(CONF_COOPERATIVE_MODE, False)),
            regulator_entities=self._regulator_entities,
            maintenance=lambda: self.maintenance_status(dt_util.utcnow()).active,
            capabilities=DATA_CAPABILITIES,
            on_result=lambda payload: self.requests.on_result(payload),
        )
        # What TankWise asks of SolarSplit: the grid allowance of a planned
        # heating, and no sun while the home is away.
        self.requests = Requests(self.coordination, self._async_requests_changed)
        self._requests_timer: CALLBACK_TYPE | None = None
        # Cold water sensor (cistern or inlet pipe), and the readings of the
        # outlet probe and of the hot water meter since the last sample.
        self.mains_sensor = MainsSensor(
            entry.options.get(CONF_MAINS_SENSOR_PLACEMENT, PLACEMENT_CISTERN),
            **self._inlet_settings,
        )
        self._outlet_buffer: list[tuple[datetime, float]] = []
        self._meter_buffer: list[tuple[datetime, float]] = []
        self._bootstrap_task: asyncio.Task | None = None
        # Set before the task is created: Home Assistant starts it eagerly,
        # and it may report its progress before it is stored.
        self._bootstrap_in_progress = False
        # Stored sections that could not be read: kept as they were, never
        # overwritten, so an upgrade can never erase what was learned.
        self._unreadable: dict[str, Any] = {}
        self.controller = TankWiseController(self)
        # The tank probe is lost: the estimate, and the backup of the options.
        self.backup = ProbeBackup(self)
        self.notifier = Notifier(self)
        self.maintenance = MaintenanceTracker(
            timedelta(
                minutes=float(
                    entry.options.get(
                        CONF_MAINTENANCE_MARGIN, DEFAULT_MAINTENANCE_MARGIN
                    )
                )
            )
        )
        # Device ID -> name, of the devices whose restarts open a window.
        self.maintenance_devices: dict[str, str] = {}
        # The tank probe: its outages and the restarts of its device, which
        # is known once the listeners start, and whether that device gives
        # nothing else (then its windows do not touch the measured draws).
        self.probe_health = ProbeHealth()
        self._probe_device: str | None = None
        # The notice of an outage that waits for the backup to decide.
        self._outage_notice: ProbeNotice | None = None
        self._probe_device_alone = False
        # Uptime sensors of the probe's device, and the uptime sensors whose
        # unit is not known (said once): their restarts cannot be seen.
        self._probe_uptimes: list[str] = []
        self._uptime_unknown_units: set[str] = set()

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    async def _async_setup(self) -> None:
        """Restore the state saved before the last shutdown."""
        stored = await self._store.async_load() or {}
        for key, value in (stored.get("settings") or {}).items():
            if key in self.settings:
                self.settings[key] = float(value)
        if "bootstrap" in stored:
            try:
                self.bootstrap = BootstrapInfo.from_dict(stored["bootstrap"])
            except (KeyError, TypeError, ValueError) as err:
                _LOGGER.warning("Discarding stored bootstrap status: %s", err)
        if "tank" in stored:
            try:
                self.model = TankModel.from_dict(
                    stored["tank"], volume_l=float(self.parameters[CONF_VOLUME])
                )
            except ValueError as err:
                _LOGGER.warning("Stored tank state not readable, kept aside: %s", err)
                self._unreadable["tank"] = stored["tank"]
            else:
                if self.model.discarded_outlet_usable:
                    _LOGGER.info(
                        "Forgot %d k_use samples of the outlet learned with the "
                        "old criteria; the history import learns them again",
                        self.model.discarded_outlet_usable,
                    )
                if self.model.accuracy_discarded:
                    # Said once: the store is saved with the new basis.
                    _LOGGER.warning(
                        "Model accuracy: %d sample(s) taken before 0.25.0 were "
                        "discarded (they compared the model with its own "
                        "estimate after a large draw); the sensor is unknown "
                        "until the next measured draw. Nothing to do",
                        self.model.accuracy_discarded,
                    )
                if removed := self.model.purge_cutoffs(self.tank_params):
                    _LOGGER.info(
                        "Forgot %d learned cut-offs below the plausible range", removed
                    )
        if "demand" in stored:
            try:
                self.demand = DemandModel.from_dict(stored["demand"], self.demand.tz)
            except ValueError as err:
                _LOGGER.warning(
                    "Stored demand profile not readable, kept aside: %s", err
                )
                self._unreadable["demand"] = stored["demand"]
        if "reclose" in stored:
            try:
                self.reclose = RecloseLearner.from_dict(stored["reclose"])
            except ValueError as err:
                _LOGGER.warning("Discarding the stored reclose margin: %s", err)
        if "temperature_error" in stored:
            try:
                self.temperature_error = TemperatureErrorTracker.from_dict(
                    stored["temperature_error"]
                )
            except ValueError as err:
                _LOGGER.warning("Discarding the stored temperature error: %s", err)
        if "guests" in stored:
            try:
                self.guests = Guests.from_dict(stored["guests"])
                unusual = stored["guests"].get("unusual_day")
                self._unusual_day = date.fromisoformat(unusual) if unusual else None
            except (TypeError, ValueError) as err:
                _LOGGER.warning("Discarding the stored guests mode: %s", err)
        if "probe_health" in stored:
            try:
                self.probe_health = ProbeHealth.from_dict(stored["probe_health"])
            except ValueError as err:
                _LOGGER.warning("Discarding the stored probe health: %s", err)
        if "probe_backup" in stored:
            self.backup.restore(stored["probe_backup"])
        self._unreadable |= stored.get("unreadable") or {}
        self.planner.restore(stored.get("control") or {})
        self.controller.restore(stored.get("controller") or {})
        if mains := stored.get("mains_sensor"):
            try:
                self.mains_sensor = MainsSensor.from_dict(
                    mains, self.mains_sensor.placement, **self._inlet_settings
                )
            except (TypeError, ValueError) as err:
                _LOGGER.warning("Discarding the stored mains water sensor: %s", err)

    def _stored_data(self) -> dict[str, Any]:
        return {
            "mains_sensor": self.mains_sensor.as_dict(),
            "tank": self.model.as_dict(),
            "demand": self.demand.as_dict(),
            "settings": dict(self.settings),
            "bootstrap": self.bootstrap.as_dict(),
            "control": self.planner.as_dict(),
            "controller": self.controller.as_dict(),
            "reclose": self.reclose.as_dict(),
            "temperature_error": self.temperature_error.as_dict(),
            "probe_health": self.probe_health.as_dict(),
            "probe_backup": self.backup.as_dict(),
            "guests": {
                **self.guests.as_dict(),
                "unusual_day": self._unusual_day.isoformat()
                if self._unusual_day
                else None,
            },
            **({"unreadable": self._unreadable} if self._unreadable else {}),
        }

    async def async_save_now(self) -> None:
        """Persist the state immediately (e.g. on unload)."""
        await self._store.async_save(self._stored_data())

    # ------------------------------------------------------------------
    # Bootstrap from the recorder
    # ------------------------------------------------------------------

    @property
    def needs_bootstrap(self) -> bool:
        """Return True if the history must be imported (again).

        It is imported again when the last import was made with older models
        (e.g. TankWise 0.3 had no demand profile nor energy reconciliation),
        when it did not learn anything, or when a hot water meter was added
        (the draws of the imported days are measured again in litres).
        """
        if self.bootstrap.status in (
            BootstrapStatus.PENDING,
            BootstrapStatus.RUNNING,
            BootstrapStatus.EMPTY,
        ):
            return True
        if self.bootstrap.status is BootstrapStatus.NO_RECORDER:
            return False
        return self.bootstrap.version < BOOTSTRAP_VERSION or (
            self.meter_configured and not self.bootstrap.metered
        )

    @callback
    def async_start_compensation_import(self) -> None:
        """Add the missing past hours of the compensation from the statistics."""
        data = self.config_entry.data
        options = self.config_entry.options
        sensors = (
            options.get(CONF_GRID_IMPORT_SENSOR),
            options.get(CONF_GRID_EXPORT_SENSOR),
            data.get(CONF_PRICE_SENSOR),
            options.get(CONF_INJECTION_PRICE_SENSOR),
        )
        if not all(sensors):
            return

        async def _import() -> None:
            added = await async_import_compensation(
                self.hass,
                self.planner.compensation,
                import_sensor=sensors[0],
                export_sensor=sensors[1],
                buy_sensor=sensors[2],
                injection_sensor=sensors[3],
            )
            if added:
                _LOGGER.debug("Compensation: %d past hours imported", added)
                self._store.async_schedule_save(self._stored_data)
                await self.async_request_refresh()

        self.config_entry.async_create_background_task(
            self.hass, _import(), f"{DOMAIN} compensation import"
        )

    @callback
    def async_start_temperature_error_import(self) -> None:
        """Rebuild the temperature error samples from the history, once."""
        tracker = self.temperature_error
        if tracker.history_imported:
            return
        entity_id = er.async_get(self.hass).async_get_entity_id(
            "sensor", DOMAIN, f"{self.config_entry.entry_id}_last_draw"
        )
        if entity_id is None:
            return

        async def _import() -> None:
            await self._async_wait_for_update_entity()
            samples = await async_import_temperature_error(self.hass, entity_id)
            if samples is None:
                return  # no recorder, or not readable: tried again next start
            for sample in samples:
                tracker.add(sample)
            tracker.history_imported = True
            self._store.async_schedule_save(self._stored_data)
            if samples and self.data is not None:
                # Shown at once, without asking for a refresh (a history
                # import may be waiting for its own).
                self.data = replace(
                    self.data,
                    temperature_error=tracker.summary(
                        float(self.parameters[CONF_MODEL_ERROR_MIN_LITERS])
                    ),
                )
                self.async_update_listeners()

        self.config_entry.async_create_background_task(
            self.hass, _import(), f"{DOMAIN} temperature error import"
        )

    async def _async_wait_for_update_entity(self) -> None:
        """Wait for Home Assistant to start and for the update entity.

        The update entity of the repository says when the current model was
        installed. HACS or the Marketplace may add it some time after the
        start, and while it is unavailable it does not show its repository.
        Without either of them there is no such entity and nothing to wait
        for.
        """
        if not self.hass.is_running:
            started = self.hass.loop.create_future()

            @callback
            def _started(_hass: HomeAssistant) -> None:
                if not started.done():
                    started.set_result(None)

            cancel_started = async_at_started(self.hass, _started)
            try:
                await started
            finally:
                cancel_started()
        if UPDATE_ENTITY_DOMAINS.isdisjoint(self.hass.config.components):
            return
        deadline = self.hass.loop.time() + UPDATE_ENTITY_WAIT.total_seconds()
        while update_entity(self.hass) is None and self.hass.loop.time() < deadline:
            await asyncio.sleep(UPDATE_ENTITY_POLL.total_seconds())

    def _track_temperature_error(
        self, now: datetime, tank: TankState, *, maintenance: bool
    ) -> None:
        """Compare the model with the outlet for a draw that has just ended."""
        event = tank.last_consumption
        tracker = self.temperature_error
        if (
            event is None
            or now - event.end > TEMPERATURE_ERROR_FRESH
            or (tracker.last_seen is not None and event.start <= tracker.last_seen)
        ):
            return
        tracker.last_seen = event.start
        sample, reason = sample_from_draw(
            start=event.start,
            start_temperature=event.start_temperature,
            outlet_stable_temperature=event.outlet_stable_temperature,
            liters=event.liters,
            while_heating=event.while_heating,
            shortage=event.shortage,
            estimated=event.estimated,
            maintenance=maintenance or event.maintenance or event.meter_invalid,
            restarts=(self._started,),
        )
        if sample is None:
            _LOGGER.debug("Model temperature error: draw not used (%s)", reason)
            return
        tracker.add(sample)

    @property
    def bootstrap_in_progress(self) -> bool:
        """Return True while a history import runs or waits for its inputs."""
        return self._bootstrap_in_progress

    @callback
    def async_start_bootstrap(self) -> bool:
        """Import the history in the background; False if already running."""
        if self._bootstrap_in_progress:
            return False
        self._bootstrap_in_progress = True
        self._bootstrap_task = self.config_entry.async_create_background_task(
            self.hass, self._async_run_bootstrap_task(), f"{DOMAIN} history import"
        )
        self._async_bootstrap_changed()
        return True

    async def _async_run_bootstrap_task(self) -> None:
        """Run the import, then tell the entities it is no longer running."""
        try:
            await self.async_run_bootstrap()
        finally:
            self._bootstrap_in_progress = False
            self._async_bootstrap_changed()

    @callback
    def _async_bootstrap_changed(self) -> None:
        """Refresh the entities that show the import (once there is data)."""
        if self.data is not None:
            self.async_update_listeners()

    def _inputs_ready(self) -> bool:
        """Return True when the probe and the power have a usable value."""
        data = self.config_entry.data
        for key, kind in (
            (CONF_TEMPERATURE_SENSOR, "temperature"),
            (CONF_POWER_SENSOR, "power"),
        ):
            state = self.hass.states.get(data.get(key) or "")
            if state is None:
                return False
            try:
                parse_measurement(state.state, state_unit(state), kind)
            except InputError:
                return False
        return True

    async def _async_wait_for_inputs(self) -> bool:
        """Wait until the entry is complete and the inputs report values.

        Right after Home Assistant starts, the sensors of other integrations
        may not exist yet: their units would be unknown and the import would
        learn nothing.
        """
        if any(
            not self.config_entry.data.get(key)
            for key in required_input_keys(self.actuator_type)
        ):
            _LOGGER.info("History import postponed: the entry is not complete")
            return False
        if not self.hass.is_running:
            started = self.hass.loop.create_future()

            @callback
            def _started(_hass: HomeAssistant) -> None:
                if not started.done():
                    started.set_result(None)

            cancel_started = async_at_started(self.hass, _started)
            try:
                await started
            finally:
                cancel_started()
        ready = asyncio.Event()

        @callback
        def _check(_event: Event[EventStateChangedData] | None = None) -> None:
            if self._inputs_ready():
                ready.set()

        _check()
        if ready.is_set():
            return True
        data = self.config_entry.data
        unsubscribe = async_track_state_change_event(
            self.hass,
            [data[CONF_TEMPERATURE_SENSOR], data[CONF_POWER_SENSOR]],
            _check,
        )
        try:
            try:
                async with asyncio.timeout(BOOTSTRAP_INPUT_WAIT.total_seconds()):
                    await ready.wait()
            except TimeoutError:
                # Keep waiting: the import must not be lost until the next
                # restart because a sensor came back late.
                _LOGGER.warning(
                    "History import waiting: the probe or the power is not available"
                )
                await ready.wait()
        finally:
            unsubscribe()
        return True

    async def async_run_bootstrap(self) -> None:
        """Import the recorder history and merge it with what was learned."""
        if not await self._async_wait_for_inputs():
            return
        previous = self.bootstrap
        self.bootstrap = BootstrapInfo(BootstrapStatus.RUNNING)
        self._async_bootstrap_changed()
        data = self.config_entry.data
        options = self.config_entry.options
        roles = {
            ROLE_TEMPERATURE: data.get(CONF_TEMPERATURE_SENSOR),
            ROLE_POWER: data.get(CONF_POWER_SENSOR),
            ROLE_ENERGY: options.get(CONF_ENERGY_SENSOR),
            ROLE_REGULATOR: options.get(CONF_REGULATOR_SENSOR),
            ROLE_MANUAL_MODE: self.control_switch,
            ROLE_AMBIENT: options.get(CONF_AMBIENT_SENSOR),
            ROLE_OCCUPANCY: options.get(CONF_OCCUPANCY_ENTITY),
            ROLE_WORKDAY: options.get(CONF_WORKDAY_ENTITY),
            ROLE_REGULATOR_MODE: options.get(CONF_REGULATOR_MODE_ENTITY),
            ROLE_REGULATOR_UPTIME: options.get(CONF_REGULATOR_UPTIME_SENSOR),
            ROLE_REGULATOR_RESTART_REASON: options.get(
                CONF_REGULATOR_RESTART_REASON_SENSOR
            ),
            ROLE_REGULATOR_OUTPUT: options.get(CONF_REGULATOR_OUTPUT_SWITCH),
            ROLE_HOT_WATER_VOLUME: options.get(CONF_HOT_WATER_VOLUME_SENSOR),
            ROLE_HOT_WATER_FLOW: options.get(CONF_HOT_WATER_FLOW_SENSOR),
            ROLE_OUTLET_TEMPERATURE: options.get(CONF_OUTLET_TEMPERATURE_SENSOR),
        }
        info, result, demand = await async_bootstrap(
            self.hass,
            roles,
            self.tank_params_at,
            days=BOOTSTRAP_DAYS,
            tz=self.demand.tz,
            active_modes=self.regulator_active_modes,
            tank_since=self.model.tank_since,
            meter_invalid=self.model.meter_invalid,
            outlet_calibration=self.model.outlet_calibration,
        )
        if info.status is BootstrapStatus.DONE and result is not None:
            # Never lose learning: keep the better learned of each parameter.
            result.model.merge_learning(self.model)
            self.model = result.model
            if demand is not None:
                demand.merge(self.demand)
                self.demand = demand
            self.bootstrap = replace(info, version=BOOTSTRAP_VERSION)
            await self.async_save_now()
            await self.async_request_refresh()
            return
        if info.status is BootstrapStatus.EMPTY:
            # Nothing adopted; imported again at the next start.
            _LOGGER.warning(
                "The history import learned nothing from %d samples; "
                "keeping the current model",
                info.samples,
            )
            self.bootstrap = info
        elif previous.status is BootstrapStatus.DONE and info.status in (
            BootstrapStatus.NO_HISTORY,
            BootstrapStatus.FAILED,
        ):
            self.bootstrap = previous  # a failed re-import changes nothing
        else:
            self.bootstrap = replace(info, version=BOOTSTRAP_VERSION)
        self._store.async_schedule_save(self._stored_data)

    # ------------------------------------------------------------------
    # Event listeners
    # ------------------------------------------------------------------

    @callback
    def async_start_listeners(self) -> None:
        """Follow power, regulator and manual mode changes between samples."""
        detector = self._drop_detector
        options = self.config_entry.options
        power = self.config_entry.data.get(CONF_POWER_SENSOR)
        regulator = options.get(CONF_REGULATOR_SENSOR)
        manual = self.control_switch
        occupancy = options.get(CONF_OCCUPANCY_ENTITY)
        # Regulator health: only its availability, restarts and mode matter.
        health: dict[str, Callable[[datetime, State | None], None]] = {}
        for key, update in (
            (
                CONF_REGULATOR_MODE_ENTITY,
                lambda moment, state: detector.update_mode(moment, _text(state)),
            ),
            (
                CONF_REGULATOR_UPTIME_SENSOR,
                lambda moment, state: detector.update_uptime(moment, _numeric(state)),
            ),
            (
                CONF_REGULATOR_RESTART_REASON_SENSOR,
                lambda moment, state: detector.update_restart_reason(
                    moment, _text(state)
                ),
            ),
            (
                CONF_REGULATOR_OUTPUT_SWITCH,
                lambda moment, state: detector.update_output(moment, _boolean(state)),
            ),
        ):
            if entity_id := options.get(key):
                health[entity_id] = update
        now = dt_util.utcnow()
        for entity_id, update in health.items():
            update(now, self.hass.states.get(entity_id))
        if regulator:
            detector.update_regulator(now, _numeric(self.hass.states.get(regulator)))
        if manual:
            detector.update_manual(now, _boolean(self.hass.states.get(manual)))
        if power:
            detector.update_power(now, _power_watts(self.hass.states.get(power)))

        @callback
        def _async_changed(event: Event[EventStateChangedData]) -> None:
            new_state = event.data["new_state"]
            if new_state is None:
                return
            entity_id = event.data["entity_id"]
            if entity_id == regulator:
                detector.update_regulator(new_state.last_changed, _numeric(new_state))
            elif entity_id == manual:
                detector.update_manual(new_state.last_changed, _boolean(new_state))
                old_state = event.data["old_state"]
                old, new = _boolean(old_state), _boolean(new_state)
                moment = new_state.last_changed
                if (
                    old is not None
                    and new is not None
                    and old != new
                    # A regulator restarting in a maintenance window is not
                    # an external order nor a deviation from the plan.
                    and not self.maintenance_status(moment).active
                    and not self.controller.on_manual_change(moment, new)
                ):
                    self.planner.on_manual_mode(moment, new)
            elif entity_id == occupancy:
                self.async_request_replan("occupancy")
            elif (update := health.get(entity_id)) is not None:
                # last_updated: a restart may report the same reason again.
                update(new_state.last_updated, new_state)
            else:
                detector.update_power(new_state.last_changed, _power_watts(new_state))
            if entity_id in live:
                self._async_actuator_changed(force=entity_id == mode_entity)

        mode_entity = options.get(CONF_REGULATOR_MODE_ENTITY)
        live = {
            item
            for item in (
                power,
                regulator,
                manual,
                mode_entity,
                options.get(CONF_REGULATOR_OUTPUT_SWITCH),
            )
            if item
        }
        tracked = [
            entity_id
            for entity_id in (power, regulator, manual, occupancy, *health)
            if entity_id
        ]
        self.config_entry.async_on_unload(
            async_track_state_change_event(self.hass, tracked, _async_changed)
        )
        self.controller.async_start()
        self._async_start_maintenance()
        self._async_start_outlet()
        self._async_start_inlet()

    # ------------------------------------------------------------------
    # Maintenance window
    # ------------------------------------------------------------------

    def _async_start_maintenance(self) -> None:
        """Follow the maintenance entity and the devices of the inputs.

        A device that becomes unavailable, or whose uptime sensor goes back
        (a restart), opens a maintenance window. Its uptime sensors are found
        in the device registry: sensors of the device called uptime.
        """
        tracker = self.maintenance
        entity_id = self.config_entry.options.get(CONF_MAINTENANCE_ENTITY)
        entities = er.async_get(self.hass)
        devices = dr.async_get(self.hass)
        config = {**self.config_entry.data, **self.config_entry.options}
        inputs: dict[str, str] = {}  # entity -> device
        for key in MAINTENANCE_INPUT_KEYS:
            if (
                (input_id := config.get(key))
                and (entry := entities.async_get(input_id)) is not None
                and entry.device_id
            ):
                inputs[input_id] = entry.device_id
        uptimes: dict[str, str] = {}
        for device_id in set(inputs.values()):
            for entry in er.async_entries_for_device(entities, device_id):
                if _is_uptime(entry):
                    uptimes[entry.entity_id] = device_id
            if (device := devices.async_get(device_id)) is not None:
                self.maintenance_devices[device_id] = (
                    device.name_by_user or device.name or device_id
                )
        probe = config.get(CONF_TEMPERATURE_SENSOR)
        self._probe_device = inputs.get(probe)
        self._probe_uptimes = sorted(
            item
            for item, device_id in uptimes.items()
            if device_id == self._probe_device
        )
        self._probe_device_alone = self._probe_device is not None and not any(
            (entry := entities.async_get(item)) is not None
            and entry.device_id == self._probe_device
            for item in _configured_entities(config)
            if item != probe
        )

        def _availability(device_id: str, moment: datetime) -> None:
            available = not any(
                (state := self.hass.states.get(item)) is not None
                and state.state == STATE_UNAVAILABLE
                for item, device in inputs.items()
                if device == device_id
            )
            tracker.availability(device_id, moment, available)

        now = dt_util.utcnow()
        if entity_id:
            tracker.entity(now, _is_on(self.hass.states.get(entity_id)))
        for device_id in set(inputs.values()):
            _availability(device_id, now)
        for item, device_id in uptimes.items():
            tracker.uptime(device_id, now, self._uptime(self.hass.states.get(item)))

        @callback
        def _async_changed(event: Event[EventStateChangedData]) -> None:
            new_state = event.data["new_state"]
            item = event.data["entity_id"]
            moment = new_state.last_updated if new_state else dt_util.utcnow()
            if item == entity_id:
                tracker.entity(moment, _is_on(new_state))
            if item in inputs:
                _availability(inputs[item], moment)
            if (
                item in uptimes
                and tracker.uptime(uptimes[item], moment, self._uptime(new_state))
                and uptimes[item] == self._probe_device
            ):
                # A firmware update restarts it too: not the probe's fault.
                self.probe_health.restart(
                    moment, excused=SOURCE_ENTITY in tracker.causes(moment)
                )

        tracked = {*inputs, *uptimes, *([entity_id] if entity_id else [])}
        if tracked:
            self.config_entry.async_on_unload(
                async_track_state_change_event(
                    self.hass, sorted(tracked), _async_changed
                )
            )

    # ------------------------------------------------------------------
    # The actuator between two samples
    # ------------------------------------------------------------------

    @callback
    def async_add_live_listener(self, update: Callable[[], None]) -> Callable[[], None]:
        """Call ``update`` when the actuator changes; return how to stop."""
        self._live_listeners.append(update)

        @callback
        def _remove() -> None:
            if update in self._live_listeners:
                self._live_listeners.remove(update)

        return _remove

    @callback
    def async_update_live(self) -> None:
        """Write the entities that follow the actuator."""
        if self.data is None:
            return
        for update in list(self._live_listeners):
            update()

    @callback
    def _async_actuator_changed(self, *, force: bool = False) -> None:
        """Take the actuator as its entities give it now, without the model.

        The orders of TankWise reach the device a moment after they are
        sent, and the sample of the minute was read before them: the mode,
        the output and the power of the published data follow the entities,
        so the actuator sensor never waits for the next sample. Only what
        describes the actuator changes; the tank model keeps its samples.
        """
        data = self.data
        if data is None:
            return
        options = self.config_entry.options
        old = data.readings
        new = replace(
            old,
            power=self._read_measurement(
                self.config_entry.data.get(CONF_POWER_SENSOR), "power"
            ),
            regulator=self._read_float(options.get(CONF_REGULATOR_SENSOR)),
            manual_mode=self._read_bool(self.control_switch),
            regulator_output=self._read_bool(options.get(CONF_REGULATOR_OUTPUT_SWITCH)),
        )
        confirmed = self.controller.async_control_state(new.manual_mode)
        threshold = float(self.parameters[CONF_CUTOFF_POWER_THRESHOLD])
        if not (
            force
            or confirmed
            or new.manual_mode != old.manual_mode
            or new.regulator_output != old.regulator_output
            or _moved(old.power, new.power, LIVE_POWER_STEP)
            or _above(old.power, threshold) != _above(new.power, threshold)
            or _moved(old.regulator, new.regulator, LIVE_REGULATOR_STEP)
        ):
            return
        self.data = replace(data, readings=new)
        self.async_update_live()

    def requested_power(self) -> tuple[float, str]:
        """Return the power TankWise asks for now (W) and where from.

        From the grid while TankWise holds the actuator on (``boost``,
        ``guardian`` or ``grid``); else the surplus the plan wants
        (``surplus``), or nothing (``none``).
        """
        if (grid := self.controller.grid_request(self.data.tank)) is not None:
            return grid
        surplus = self.data.power_request[0]
        return surplus, REQUEST_SURPLUS if surplus > 0 else REQUEST_NONE

    def _regulator_entities(self) -> list[str]:
        """Regulator entities, announced to SolarSplit to tell the same heater."""
        options = self.config_entry.options
        return [
            entity
            for entity in (
                self.control_switch,
                options.get(CONF_REGULATOR_MODE_ENTITY),
                options.get(CONF_REGULATOR_OUTPUT_SWITCH),
                options.get(CONF_REGULATOR_SENSOR),
            )
            if entity
        ]

    def maintenance_status(self, now: datetime) -> MaintenanceStatus:
        """The maintenance window open now, if any."""
        return self.maintenance.status(now)

    # ------------------------------------------------------------------
    # Parameters and settings
    # ------------------------------------------------------------------

    @property
    def parameters(self) -> dict[str, Any]:
        """Return the installation parameters, filled with defaults."""
        return {**DEFAULT_PARAMETERS, **self.config_entry.options}

    # ------------------------------------------------------------------
    # Actuator: what switches the heating element
    # ------------------------------------------------------------------

    @property
    def actuator_type(self) -> str:
        """Return what switches the element: regulator, switch or none."""
        kind = self.config_entry.options.get(CONF_ACTUATOR_TYPE)
        return kind if kind in (ACTUATOR_SWITCH, ACTUATOR_NONE) else ACTUATOR_REGULATOR

    @property
    def control_switch(self) -> str | None:
        """Return the entity the heating orders go to.

        The manual mode of the regulator, or the plug of an on/off actuator:
        on, the element heats from the grid. None: nothing to switch.
        """
        kind = self.actuator_type
        if kind == ACTUATOR_REGULATOR:
            return self.config_entry.data.get(CONF_MANUAL_MODE_SWITCH) or None
        if kind == ACTUATOR_SWITCH:
            return self.config_entry.options.get(CONF_ACTUATOR_SWITCH) or None
        return None

    @property
    def heater_switch(self) -> str | None:
        """Return the switch that cuts the supply of the water heater.

        Behind a regulator, the one opened as a last resort. An on/off
        actuator has none of its own: the plug is what TankWise switches (a
        separate one may still be given, never the plug itself). Without an
        actuator TankWise switches nothing.
        """
        kind = self.actuator_type
        switch = self.config_entry.data.get(CONF_HEATER_SWITCH) or None
        if kind == ACTUATOR_NONE or switch == self.control_switch:
            return None
        return switch

    @property
    def no_sun_wanted(self) -> bool:
        """Return True while the sun should not heat the water: away, by option."""
        return (
            self.planner.is_away
            and not self.parameters[CONF_SOLAR_HEATING_AWAY]
            and self.diverts_surplus
        )

    @property
    def _has_output_switch(self) -> bool:
        return bool(self.config_entry.options.get(CONF_REGULATOR_OUTPUT_SWITCH))

    @property
    def output_blocked(self) -> bool:
        """Return True while TankWise itself keeps the regulator output off.

        The home is away, *Solar heating while away* is off and there is a
        regulator output switch to keep off. In a cooperative session
        SolarSplit keeps the sun out instead (``solar_opt_out``): the output
        is then left alone, or SolarSplit would keep the surplus reserved
        for an output that is off. TankWise switches it off there only when
        SolarSplit knows the message and does not carry it out. With a
        SolarSplit that does not know the message nothing is done, as
        before it existed.
        """
        if not self.no_sun_wanted or not self._has_output_switch:
            return False
        coordination = self.coordination
        if coordination.cooperative and not coordination.started:
            return False  # SolarSplit has not been greeted yet: wait for it
        if coordination.state != STATE_COOPERATIVE:
            return True
        return self.requests.opt_out_status == STATUS_REFUSED

    @property
    def solar_blocked(self) -> bool:
        """Return True while the sun is kept out of the tank: the plan counts on none.

        By SolarSplit in a cooperative session, as long as it knows the
        message and has not said no; else by TankWise through the regulator
        output switch, if there is one.
        """
        if not self.no_sun_wanted:
            return False
        if self.coordination.state != STATE_COOPERATIVE:
            return self._has_output_switch
        if not self.requests.opt_out_supported:
            return False
        return self.requests.opt_out_status != STATUS_REFUSED or self._has_output_switch

    def update_solar_opt_out(self, now: datetime, *, heating: bool) -> None:
        """Tell SolarSplit whether the water heater wants no sun now.

        Never while TankWise heats from the grid (a boost, the guardian, a
        planned heating with or without a grid allowance, a rescue, the
        anti-legionella cycle of the return): the refusal is withdrawn
        first, so it cannot hold that heating back.
        """
        self.requests.solar_opt_out(
            now, self.no_sun_wanted and self.controller.active and not heating
        )

    @callback
    def _async_requests_changed(self) -> None:
        """SolarSplit answered a request, or ended one: decide again now."""
        self.config_entry.async_create_task(
            self.hass, self.async_refresh(), f"{DOMAIN}_request_result"
        )

    @callback
    def async_watch_requests(self) -> None:
        """Look again when an answer of SolarSplit is overdue."""
        if not self.requests.awaiting or self._requests_timer is not None:
            return

        @callback
        def _overdue(_now: datetime) -> None:
            self._requests_timer = None
            if self.requests.awaiting:
                self._async_requests_changed()

        self._requests_timer = async_call_later(
            self.hass,
            ANSWER_TIMEOUT + timedelta(seconds=1),
            HassJob(_overdue, cancel_on_shutdown=True),
        )

    @callback
    def async_cancel_requests_timer(self) -> None:
        """Stop waiting for an answer (the entry is being unloaded)."""
        if self._requests_timer is not None:
            self._requests_timer()
            self._requests_timer = None

    @property
    def diverts_surplus(self) -> bool:
        """Return True if the surplus reaches the element by itself."""
        return self.actuator_type == ACTUATOR_REGULATOR

    def mains_water_temperature_at(self, moment: datetime) -> tuple[float, str]:
        """Return the mains water temperature (°C) and its source.

        The number entity, when set by hand; else the cold water sensor, when
        configured and with a value; else the regional table. A sensor on
        the inlet pipe has a value only while its last valid draw is recent.
        """
        manual = self.settings[SETTING_MAINS_WATER_TEMPERATURE]
        if manual != MAINS_AUTOMATIC:
            return manual, MAINS_SOURCE_MANUAL
        if (
            self.config_entry.options.get(CONF_MAINS_TEMPERATURE_SENSOR)
            and (measured := self.mains_sensor.temperature_at(dt_util.utcnow()))
            is not None
        ):
            return measured, MAINS_SOURCE_SENSOR
        local = dt_util.as_local(moment).date()
        return (
            mains_water_temperature(self.parameters.get(CONF_WATER_REGION), local),
            MAINS_SOURCE_TABLE,
        )

    def tank_params_at(self, moment: datetime) -> TankParams:
        """Return the tank model parameters at a given time."""
        parameters = self.parameters
        mains, _source = self.mains_water_temperature_at(moment)
        return TankParams(
            volume_l=float(parameters[CONF_VOLUME]),
            rated_power_w=float(parameters[CONF_RATED_POWER]),
            mains_temperature=mains,
            ambient_temperature=float(parameters[CONF_AMBIENT_TEMPERATURE]),
            comfort_min_temperature=self.settings[SETTING_COMFORT_MIN_TEMPERATURE],
            shower_temperature=self.settings[SETTING_SHOWER_TEMPERATURE],
            cutoff_temperature=float(parameters[CONF_CUTOFF_TEMPERATURE]),
            power_threshold_w=float(parameters[CONF_CUTOFF_POWER_THRESHOLD]),
            probe_at_top=parameters[CONF_PROBE_POSITION] != PROBE_SHEATH,
            usable_factor_default=float(parameters[CONF_USABLE_FACTOR_DEFAULT]),
            probe_volume_below=float(parameters[CONF_PROBE_VOLUME_BELOW]) / 100,
            useful_margin=float(parameters[CONF_USEFUL_TEMPERATURE_MARGIN]),
            outlet_purge_liters=float(parameters[CONF_OUTLET_PURGE_LITERS]),
            shortage_min_liters=float(parameters[CONF_SHORTAGE_MIN_LITERS]),
            shortage_min_wh=float(parameters[CONF_SHORTAGE_MIN_WH]),
        )

    @property
    def tank_params(self) -> TankParams:
        """Return the tank model parameters now."""
        return self.tank_params_at(dt_util.utcnow())

    @property
    def demand_params(self) -> DemandParams:
        """Return the settings of the demand profile."""
        parameters = self.parameters
        try:
            mode = DayTypeMode(parameters[CONF_PROFILE_MODE])
        except ValueError:
            mode = DayTypeMode.WORKDAY_WEEKEND
        return DemandParams(mode=mode, observations=int(parameters[CONF_PROFILE_DAYS]))

    @property
    def appointments(self) -> list[Appointment]:
        """Return the hot water appointments of the options."""
        return load_appointments(self.config_entry.options.get(CONF_APPOINTMENTS, []))

    def async_update_appointment(self, appointment_id: str, **changes: Any) -> None:
        """Change an appointment from its entities and store it in the options."""
        items = []
        for item in self.config_entry.options.get(CONF_APPOINTMENTS, []):
            if item.get("id") == appointment_id:
                item = {**item, **changes}
            items.append(item)
        self.hass.config_entries.async_update_entry(
            self.config_entry,
            options={**self.config_entry.options, CONF_APPOINTMENTS: items},
        )
        self.async_request_replan("appointment")
        if self.data is not None:
            usage = self._appointment_usage()
            requirements, at_risk = self._appointment_requirements(
                usage, self.data.tank, self.data.readings.occupancy
            )
            breakdowns, needs = self._appointment_breakdowns(
                self.data.tank, requirements
            )
            self.async_set_updated_data(
                replace(
                    self.data,
                    appointment_usage=usage,
                    appointment_requirements=requirements,
                    appointment_breakdowns=breakdowns,
                    appointment_needs=needs,
                    appointment_suggestions=self._appointment_suggestions(
                        self.data.tank
                    ),
                    at_risk=at_risk,
                )
            )

    @property
    def meter_configured(self) -> bool:
        """Return True if a hot water meter measures the draws."""
        return bool(self.config_entry.options.get(CONF_HOT_WATER_VOLUME_SENSOR))

    @property
    def outlet_configured(self) -> bool:
        """Return True if an outlet probe measures the water leaving, with the meter."""
        return self.meter_configured and bool(
            self.config_entry.options.get(CONF_OUTLET_TEMPERATURE_SENSOR)
        )

    def _async_start_outlet(self) -> None:
        """Keep every reading of the outlet probe and the meter between samples."""
        if not self.outlet_configured:
            return
        options = self.config_entry.options
        outlet = options[CONF_OUTLET_TEMPERATURE_SENSOR]
        meter = options[CONF_HOT_WATER_VOLUME_SENSOR]

        @callback
        def _async_changed(event: Event[EventStateChangedData]) -> None:
            new_state = event.data["new_state"]
            if new_state is None:
                return
            kind = "temperature" if event.data["entity_id"] == outlet else "volume"
            try:
                value = parse_measurement(new_state.state, state_unit(new_state), kind)
            except InputError:
                return
            buffer = (
                self._outlet_buffer if kind == "temperature" else self._meter_buffer
            )
            buffer.append((new_state.last_updated, value))
            del buffer[:-MAX_BUFFERED_READINGS]

        self.config_entry.async_on_unload(
            async_track_state_change_event(self.hass, [outlet, meter], _async_changed)
        )

    @property
    def _inlet_settings(self) -> dict[str, Any]:
        """Settings of a cold water sensor on the inlet pipe."""
        options = self.config_entry.options
        return {
            "min_volume_l": float(
                options.get(CONF_INLET_MIN_DRAW_VOLUME, DEFAULT_INLET_MIN_DRAW_VOLUME)
            ),
            "max_age": timedelta(
                days=int(options.get(CONF_INLET_MAX_AGE, DEFAULT_INLET_MAX_AGE))
            ),
        }

    def _async_start_inlet(self) -> None:
        """Follow a cold water sensor on the inlet pipe during the draws.

        At rest the pipe takes the temperature of the room, so the sensor is
        read only while the hot water flows: every flow rate and every
        reading goes to the model as it arrives (changed or just reported
        again), and the model keeps the draws that purged the pipe.
        """
        options = self.config_entry.options
        inlet = options.get(CONF_MAINS_TEMPERATURE_SENSOR)
        flow = options.get(CONF_HOT_WATER_FLOW_SENSOR)
        if not inlet or not flow or self.mains_sensor.placement != PLACEMENT_PIPE:
            return
        meter = options.get(CONF_HOT_WATER_VOLUME_SENSOR)

        def _measurement(state: State | None, kind: str) -> float | None:
            if state is None:
                return None
            try:
                return parse_measurement(state.state, state_unit(state), kind)
            except InputError:
                return None

        @callback
        def _async_reported(
            event: Event[EventStateChangedData] | Event[EventStateReportedData],
        ) -> None:
            new_state = event.data["new_state"]
            now = new_state.last_reported if new_state else dt_util.utcnow()
            sensor = self.mains_sensor
            if self.maintenance_status(now).active:
                sensor.abort()  # nothing is learned during maintenance
                return
            litres = (
                _measurement(self.hass.states.get(meter), "volume") if meter else None
            )
            if event.data["entity_id"] == flow:
                saved = sensor.flow(now, _measurement(new_state, "flow"), litres)
            elif sensor.drawing:
                saved = sensor.reading(
                    now, _measurement(new_state, "temperature"), litres
                )
            else:
                return  # at rest the reading is the room's: ignored
            if saved:
                self._store.async_schedule_save(self._stored_data)

        for track in (async_track_state_change_event, async_track_state_report_event):
            self.config_entry.async_on_unload(
                track(self.hass, [inlet, flow], _async_reported)
            )

    @property
    def regulator_active_modes(self) -> tuple[str, ...]:
        """Regulator modes that heat (a drop in another mode is not a cut-off)."""
        modes = self.config_entry.options.get(CONF_REGULATOR_ACTIVE_MODES)
        return tuple(modes) if modes else DEFAULT_REGULATOR_ACTIVE_MODES

    async def async_invalidate_flow_data(
        self, start: datetime, end: datetime
    ) -> dict[str, Any]:
        """The hot water meter was not valid from ``start`` to ``end`` (UTC).

        Its draws leave the usage profile (the days it touches are forgotten)
        and what was learned from its litres is taken back; from now on, and
        in a history import, the probe estimates the draws in it and nothing
        is learned there. Returns what was taken back.
        """
        summary = self.model.invalidate_meter(start, end)
        days = self.demand.discard(start, end)
        summary["days_forgotten"] = [day.isoformat() for day in days]
        _LOGGER.info(
            "Hot water meter data invalidated from %s to %s: %s", start, end, summary
        )
        self._update_meter_issue()
        await self.async_save_now()
        await self.async_replan("flow_data")
        return summary

    def _update_meter_issue(self) -> None:
        """Raise or clear the repair issue of a failing hot water meter."""
        identifier = f"{ISSUE_FLOW_METER_SUSPECT}_{self.config_entry.entry_id}"
        check = self.model.meter_check
        if not check.suspect:
            ir.async_delete_issue(self.hass, DOMAIN, identifier)
            return
        last = check.checks[-1] if check.checks else None
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            identifier,
            is_fixable=False,
            is_persistent=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=ISSUE_FLOW_METER_SUSPECT,
            translation_placeholders={
                "name": self.config_entry.title,
                "since": dt_util.as_local(check.suspect_since).strftime("%d/%m %H:%M")
                if check.suspect_since
                else "?",
                "counted": f"{last.counted_l:.0f}" if last else "?",
                "expected": f"{last.expected_l:.0f}" if last else "?",
            },
        )

    async def async_reset_usable_factor(self) -> int:
        """Forget the learned useful litres factor; return how many samples it had."""
        count = self.model.reset_usable_factor()
        _LOGGER.info("Useful litres factor reset (%d samples forgotten)", count)
        if self._last_sample is not None and self.data is not None:
            tank = self.model.update(self._last_sample, self.tank_params)
            self.async_set_updated_data(replace(self.data, tank=tank))
        await self.async_save_now()
        await self.async_replan("usable_factor")
        return count

    async def async_reset_outlet_calibration(self, *, immersion: bool = False) -> int:
        """The outlet probe was moved or replaced: calibrate it again.

        Returns how many calibration samples were forgotten.
        """
        count = self.model.outlet_calibration.reset(
            dt_util.utcnow(), immersion=immersion
        )
        _LOGGER.info(
            "Outlet probe calibration reset (%d samples forgotten)%s",
            count,
            "; immersion probe, gain 1.0" if immersion else "",
        )
        if self._last_sample is not None and self.data is not None:
            tank = self.model.update(self._last_sample, self.tank_params)
            self.async_set_updated_data(replace(self.data, tank=tank))
        await self.async_save_now()
        await self.async_replan("outlet_calibration")
        return count

    async def async_reset_cutoff_calibration(self) -> dict[str, int]:
        """The tank probe was replaced: learn the thermostat cut-off again.

        Forgets the cut-off samples and what was measured with that probe
        (its offset over the water); the heat losses, the heater power, the
        usage profile, the usable factor and the mains water temperature are
        kept. Returns how many samples were forgotten.
        """
        removed = self.model.reset_cutoff_calibration(dt_util.utcnow())
        _LOGGER.info(
            "Cut-off calibration reset (%d cut-off samples and %d offset "
            "samples forgotten)",
            removed["cutoff_samples"] + removed["discarded_cutoffs"],
            removed["offset_samples"],
        )
        if self._last_sample is not None and self.data is not None:
            tank = self.model.update(self._last_sample, self.tank_params)
            self.async_set_updated_data(replace(self.data, tank=tank))
        await self.async_save_now()
        await self.async_replan("cutoff_calibration")
        return removed

    async def async_discard_cutoff_sample(
        self, *, index: int | None = None, value: float | None = None
    ) -> float:
        """Forget one learned cut-off sample; the cut-off is computed again.

        Raises ValueError if no sample matches.
        """
        removed = self.model.discard_cutoff_sample(index=index, value=value)
        _LOGGER.info(
            "Cut-off sample %.2f °C discarded; %d left",
            removed,
            len(self.model.cutoff_samples),
        )
        if self._last_sample is not None and self.data is not None:
            # Same timestamp as the last sample: the derived values (cut-off,
            # charge, status) are recomputed without advancing the model.
            tank = self.model.update(self._last_sample, self.tank_params)
            self.async_set_updated_data(replace(self.data, tank=tank))
        await self.async_save_now()
        await self.async_replan("cutoff")
        return removed

    async def async_reset_learning(
        self,
        part: str,
        *,
        volume: float | None = None,
        rated_power: float | None = None,
        cutoff_temperature: float | None = None,
    ) -> None:
        """Forget learned data: losses, the demand profile, the tank or everything.

        ``tank`` is a new water heater: everything that depends on it is
        forgotten (the usage profile, the solar model, the compensation, the
        prices and the appointments are kept), and its volume, rated power and
        initial cut-off, when given, replace the ones in the options.
        """
        if part == PART_LOSSES:
            self.model.reset_losses()
        elif part == PART_DEMAND:
            self.demand.reset()
        elif part == PART_TANK:
            self.model.reset_tank(dt_util.utcnow())
            self.reclose.reset()
            self.temperature_error.reset()
        elif part == PART_ALL:
            self.model.reset_learning()
            self.reclose.reset()
            self.temperature_error.reset()
            self.demand.reset()
        _LOGGER.info("Learned data reset: %s", part)
        await self.async_save_now()
        if part == PART_TANK:
            changes = {
                key: value
                for key, value in (
                    (CONF_VOLUME, volume),
                    (CONF_RATED_POWER, rated_power),
                    (CONF_CUTOFF_TEMPERATURE, cutoff_temperature),
                )
                if value is not None
            }
            if changes:
                self.hass.config_entries.async_update_entry(
                    self.config_entry,
                    options={**self.config_entry.options, **changes},
                )
            self.planner.request("tank_reset")
        await self.async_request_refresh()

    @callback
    def async_request_replan(self, reason: str) -> None:
        """Compute a new plan soon (debounced refresh)."""
        self.planner.request(reason)
        self.hass.async_create_task(self.async_request_refresh())

    async def async_replan(self, reason: str = "manual") -> None:
        """Compute a new plan now (button and service)."""
        self.planner.request(reason)
        await self.async_refresh()

    # ------------------------------------------------------------------
    # Guests and atypical days
    # ------------------------------------------------------------------

    def guests_until(self, now: datetime) -> datetime | None:
        """The end of the guests mode (None: off).

        On without an end, the one it gets when switched on: 23:59 of the
        next day. The extra demand and the raised appointments stop there.
        """
        if not self.guests.enabled:
            return None
        return self.guests.until or default_until(now, self.demand.tz)

    def guests_extra_kwh(self, now: datetime) -> float:
        """Energy the extra people add to the demand of a day (0: mode off)."""
        if not self.guests.enabled:
            return 0.0
        params = self.tank_params_at(now)
        return extra_energy(
            self.settings[SETTING_GUESTS_EXTRA_PEOPLE],
            float(self.parameters[CONF_GUESTS_LITERS_PER_PERSON]),
            params.shower_temperature,
            params.mains_temperature,
        )

    async def async_set_guests(self, enabled: bool) -> None:
        """Switch the guests mode; today becomes an atypical day with it."""
        now = dt_util.utcnow()
        if enabled:
            self.guests.turn_on(now, self.demand.tz)
            self.demand.mark_atypical(dt_util.as_local(now).date(), ATYPICAL_GUESTS)
        else:
            self.guests.turn_off()
        _LOGGER.info(
            "Guests mode %s%s",
            "on" if enabled else "off",
            f" until {dt_util.as_local(self.guests.until):%Y-%m-%d %H:%M}"
            if self.guests.until
            else "",
        )
        await self.async_save_now()
        await self.async_replan("guests")

    async def async_set_guests_until(self, until: datetime) -> None:
        """Set when the guests mode ends by itself."""
        self.guests.until = dt_util.as_utc(until)
        await self.async_save_now()
        if self.guests.enabled:
            await self.async_replan("guests")
        else:
            self.async_update_listeners()

    async def async_mark_atypical_day(
        self, day: date | None, *, atypical: bool
    ) -> bool:
        """Leave a day out of the usage profile, or use it again.

        Today by default. Returns whether anything changed. The profile, the
        litres measured for the appointments and the plan follow at once.
        """
        day = day or dt_util.now().date()
        changed = (
            self.demand.mark_atypical(day, ATYPICAL_MANUAL)
            if atypical
            else self.demand.unmark_atypical(day)
        )
        if changed:
            _LOGGER.info(
                "%s %s as an atypical day", "Marked" if atypical else "Unmarked", day
            )
            await self.async_save_now()
            await self.async_replan("atypical_day")
        return changed

    async def _async_unusual_demand(
        self,
        now: datetime,
        today: date,
        observed: tuple[float, float | None],
        profile: tuple[float, float],
        profile_liters: tuple[float, float] | None,
    ) -> None:
        """Say once a day that much more water than usual is being used.

        Before 20:00, with the guests mode off, the day not marked, and a
        profile to compare with: today's draws over the P90 of the usual
        day by more than 20 %.
        """
        if (
            self.guests.enabled
            or self._unusual_day == today
            or today in self.demand.atypical_days
            or dt_util.as_local(now).hour >= UNUSUAL_DEMAND_BEFORE_HOUR
            or self.demand.status() is not DemandStatus.READY
            or profile[1] <= 0
            or observed[0] <= UNUSUAL_DEMAND_FACTOR * profile[1]
        ):
            return
        self._unusual_day = today
        self.hass.bus.async_fire(
            EVENT_UNUSUAL_DEMAND,
            {
                "entry_id": self.config_entry.entry_id,
                "name": self.config_entry.title,
                "date": today.isoformat(),
                "observed_kwh": round(observed[0], 3),
                "p90_kwh": round(profile[1], 3),
                "observed_liters": None
                if observed[1] is None
                else round(observed[1], 1),
                "p90_liters": round(profile_liters[1], 1) if profile_liters else None,
            },
        )
        await self.notifier.async_unusual_demand()

    async def async_set_mode(self, mode: Mode) -> None:
        """Change the operating mode."""
        self.planner.mode = mode
        await self.async_save_now()
        await self.async_replan("mode")

    async def async_set_anti_legionella(self, enabled: bool) -> None:
        """Enable or disable the weekly anti-legionella cycle."""
        self.planner.anti_legionella = enabled
        await self.async_save_now()
        await self.async_replan("anti_legionella")

    async def async_set_compensation_cap(self, reached: bool) -> None:
        """Mark whether the compensation cap of the month was reached."""
        self.planner.compensation_cap = reached
        await self.async_save_now()
        await self.async_replan("compensation_cap")

    async def async_set_setting(self, key: str, value: float) -> None:
        """Change a runtime setting (number entity) and refresh the state."""
        self.settings[key] = float(value)
        self._store.async_schedule_save(self._stored_data)
        self.async_request_replan("setting")
        if self.data is None or self._last_sample is None:
            return
        # Same timestamp as the last sample: the derived values are
        # recomputed with the new settings without advancing the model.
        tank = self.model.update(self._last_sample, self.tank_params)
        _mains, source = self.mains_water_temperature_at(dt_util.utcnow())
        self.async_set_updated_data(replace(self.data, tank=tank, mains_source=source))
        if key in (SETTING_BOOST_TARGET, SETTING_MAX_TEMPERATURE):
            # A boost in progress follows its target (and the safety maximum).
            await self.controller.async_retarget_boost()

    # ------------------------------------------------------------------
    # Update
    # ------------------------------------------------------------------

    async def _async_update_data(self) -> TankWiseData:
        """Read the inputs and advance the tank model."""
        measured = self._read_inputs()
        # The tank probe as the model and the control may trust it now.
        readings = self.backup.gate(measured.timestamp, measured)
        # With the backup on, nothing is learned from an outage of the probe.
        unlearned = self.backup.unlearned
        maintenance = self.maintenance_status(readings.timestamp)
        causes = self.maintenance.causes(readings.timestamp)
        options = self.config_entry.options
        if (
            options.get(CONF_MAINS_TEMPERATURE_SENSOR)
            and self.mains_sensor.placement == PLACEMENT_CISTERN
        ):
            self.mains_sensor.update(
                readings.timestamp,
                self._read_measurement(
                    options.get(CONF_MAINS_TEMPERATURE_SENSOR), "temperature"
                ),
            )
        outlet_readings, self._outlet_buffer = tuple(self._outlet_buffer), []
        meter_readings, self._meter_buffer = tuple(self._meter_buffer), []
        sample = TankSample(
            timestamp=readings.timestamp,
            temperature=readings.temperature,
            power=readings.power,
            energy=readings.energy,
            regulator=readings.regulator,
            manual_mode=readings.manual_mode,
            ambient_temperature=readings.ambient_temperature,
            power_drop=self._drop_detector.drop,
            regulator_configured=bool(
                self.control_switch
                or self.config_entry.options.get(CONF_REGULATOR_SENSOR)
            ),
            hot_water_volume=readings.hot_water_volume,
            hot_water_flow=readings.hot_water_flow,
            meter_configured=self.meter_configured,
            outlet_configured=self.outlet_configured,
            outlet_readings=outlet_readings,
            meter_readings=meter_readings,
            # Inlet probe on the pipe: the cold water of its last valid draw.
            inlet_draw=self.mains_sensor.draws[-1]
            if self.mains_sensor.placement == PLACEMENT_PIPE and self.mains_sensor.draws
            else None,
            maintenance=maintenance.active or unlearned,
            maintenance_probe_only=self._probe_only_window(causes, readings),
        )
        tank = self.model.update(sample, self.tank_params_at(readings.timestamp))
        self._update_meter_issue()
        self._last_sample = sample
        now = readings.timestamp
        self._track_temperature_error(
            now, tank, maintenance=maintenance.active or unlearned
        )
        self.demand.update(
            now,
            # A maintenance window, or an interval where the meter was not
            # valid, is not covered time: a day is learned without it.
            available=tank.available
            and not maintenance.active
            and not unlearned
            and not self.model.meter_invalid_at(now),
            occupied=readings.occupancy,
            draws=self.model.consumptions,
            workday=readings.workday,
            metered=self.meter_configured
            and readings.hot_water_volume is not None
            and not self.model.meter_ignored_at(now),
        )
        workdays = await self._async_workdays(now, readings.workday)
        params = self.demand_params
        today = dt_util.as_local(now).date()
        if self.guests.expire(now):
            _LOGGER.info("Guests mode off: its end has passed")
            self.planner.request("guests")
        if self.guests.enabled:
            # A day with guests at any time is not a usual one.
            self.demand.mark_atypical(today, ATYPICAL_GUESTS)
        guests_kwh = self.guests_extra_kwh(now)
        guests_until = self.guests_until(now)
        forecast = self.demand.forecast(
            now,
            params,
            hours=FORECAST_HOURS,
            occupied=readings.occupancy,
            workdays=workdays,
            extra_day_kwh=guests_kwh,
            extra_until=guests_until,
        )
        try:
            self.backup.step(now, sample, tank, forecast, self.tank_params_at(now))
        except Exception:  # never let the estimate stop the control loop
            _LOGGER.exception("Could not carry the estimate without the probe on")
            self.backup.estimate = None
        midnight = dt_util.start_of_local_day(today + timedelta(days=1))
        if readings.occupancy is False:
            profile_today: tuple[float, float] = (0.0, 0.0)
            profile_liters = None
        else:
            profile_today = self.demand.day_totals(
                today, now, params, workdays.get(today)
            )
            profile_liters = self.demand.day_liters(
                today, now, params, workdays.get(today)
            )
        observed_today = self._observed_today(today)
        # With guests the appointments rise as the day does over its P50.
        guests_factor = appointment_factor(guests_kwh, profile_today[0])
        tank_params = self.tank_params_at(now)
        self.guests_raise = Raise(
            guests_factor,
            full_tank_liters(
                volume_l=tank_params.volume_l,
                comfort_temperature=tank.mains_temperature
                if tank.stratified
                else tank.useful_floor_temperature,
                shower_temperature=tank_params.shower_temperature,
                mains_temperature=tank.mains_temperature,
                usable_factor=tank.usable_factor,
                max_temperature=tank.full,
            ),
            guests_until,
        )
        await self._async_unusual_demand(
            now, today, observed_today, profile_today, profile_liters
        )
        remaining = (
            forecast.window(now, midnight, 0.5),
            forecast.window(now, midnight, 0.9),
        )
        # What the guardian asks for goes into the plan too (the firm part
        # of a block with the margin only at a good price).
        usage = self._appointment_usage()
        requirements = self._guardian_requirements(usage, tank)
        self.guardian_liters = {
            key: requirement.liters for key, requirement in requirements.items()
        }
        await self.planner.async_update(
            now, readings, tank, forecast, workdays, maintenance=maintenance.active
        )
        _mains, source = self.mains_water_temperature_at(now)
        at_risk = self._appointments_at_risk(requirements, tank, readings.occupancy)
        breakdowns, needs = self._appointment_breakdowns(tank, requirements)
        await self.controller.async_update(
            now,
            readings,
            tank,
            requirements,
            workdays,
            maintenance=maintenance.active,
            at_risk=bool(at_risk)
            or bool(self.planner.plan and self.planner.plan.at_risk),
        )
        risk_reasons = self._risk_reasons(at_risk)
        await self.notifier.async_update(now, tank, risk_reasons, at_risk)
        await self._async_probe_health(now, measured, causes)
        power_request = self.planner.power_request(now, tank)
        # Heat is on offer: the regulator asks for power, the plan wants the
        # surplus, or it heats from the grid now.
        slot = self.planner.current_slot(now)
        self.reclose.update(
            now,
            power=sample.power,
            temperature=tank.equivalent_temperature,
            cutoff_temperature=tank.full,
            last_cutoff=tank.last_cutoff,
            offered=sample.regulator_demand
            or power_request[0] > 0
            or (slot is not None and slot.grid_kwh > 0),
            drawing=tank.drawing,
            maintenance=maintenance.active,
        )
        self._store.async_schedule_save(self._stored_data)
        if self.data is None or power_request != self.data.power_request:
            self.hass.bus.async_fire(
                EVENT_POWER_REQUEST,
                {
                    "entry_id": self.config_entry.entry_id,
                    "name": self.config_entry.title,
                    "power": power_request[0],
                    "priority": power_request[1],
                },
            )
        try:
            self._publish_coordination(now, tank, risk_reasons, power_request)
        except Exception:  # never let the messages stop the control loop
            _LOGGER.exception("Could not publish the coordination data")
        totals_today, totals_month = self.planner.ledger.current(now)
        reference = self.planner.reference.current(now)
        return TankWiseData(
            plan=self.planner.plan,
            totals_today=replace(totals_today),
            totals_month=replace(totals_month),
            reference_today=replace(reference[0]),
            reference_month=replace(reference[1]),
            reference_total=replace(reference[2]),
            readings=readings,
            tank=tank,
            shortages_7d=self._count_shortages(now),
            mains_source=source,
            forecast=forecast,
            # What was drawn today counts: the demand of today is never below it.
            demand_today=(
                observed_today[0] + remaining[0],
                observed_today[0] + remaining[1],
            ),
            demand_remaining=remaining,
            observed_today=observed_today,
            profile_today=profile_today,
            profile_liters_today=profile_liters,
            appointment_usage=usage,
            appointment_requirements=requirements,
            appointment_breakdowns=breakdowns,
            appointment_needs=needs,
            appointment_suggestions=self._appointment_suggestions(tank),
            at_risk=at_risk,
            risk_reasons=risk_reasons,
            power_request=power_request,
            legionella_last=self.planner.legionella.last_cycle,
            legionella_status=self.planner.legionella_status,
            maintenance=maintenance,
            compensation=self.planner.compensation_estimate,
            temperature_error=self.temperature_error.summary(
                float(self.parameters[CONF_MODEL_ERROR_MIN_LITERS])
            ),
            guests_extra_kwh=guests_kwh,
            guests_factor=guests_factor,
        )

    def _publish_coordination(
        self,
        now: datetime,
        tank: TankState,
        risk_reasons: list[str],
        power_request: tuple[float, str],
    ) -> None:
        """Send SolarSplit TankWise's data messages (only in a cooperative session)."""
        # Followed with or without a session, so it is right when one starts.
        power = None if self._last_sample is None else self._last_sample.power
        heating = self._thermostat.update(power, tank.last_cutoff)
        coordination = self.coordination
        if coordination.peer is None:
            return
        plan = self.planner.plan
        temperature = tank.equivalent_temperature
        cutoff = tank.full
        full = coordination_data.tank_full(temperature, cutoff)
        quarter = timedelta(minutes=15)
        coordination.publish(
            MESSAGE_HEATER_NEED,
            coordination_data.heater_need(
                now,
                plan,
                temperature=temperature,
                cutoff=cutoff,
                floor_temperature=tank.useful_floor_temperature,
                heat_capacity=self.tank_params_at(now).heat_capacity,
            ),
            every=quarter,
            changed=coordination_data.heater_need_changed,
        )
        coordination.publish(
            MESSAGE_CAPACITY_NOW,
            coordination_data.capacity_now(
                heater_power_w=tank.heater_power_w,
                full=full,
                off=self.planner.mode is Mode.OFF,
                wanted_w=power_request[0],
                accepts=coordination_data.accepts_heat(
                    temperature,
                    cutoff,
                    heating=heating,
                    cut_open=self._thermostat.cut_open,
                    margin=self.reclose.margin,
                ),
            ),
            every=timedelta(seconds=60),
            changed=coordination_data.capacity_changed,
        )
        # The guardian heats from the grid for an appointment: critical until
        # it starts, and a grid heating like the plan's.
        guarding = self.controller.guardian.active
        # The backup without the probe heats for an appointment like it.
        backup = None if guarding else self.backup.heating
        coordination.publish(
            MESSAGE_URGENCY,
            coordination_data.urgency(
                plan,
                risk_reasons,
                power_request[1],
                guardian_until=guarding.due
                if guarding
                else backup[1]
                if backup
                else None,
            ),
            every=quarter,
        )
        coordination.publish(
            MESSAGE_SOLAR_VALUE,
            coordination_data.solar_value(plan, cutoff=cutoff),
            every=quarter,
            changed=coordination_data.values_changed(0.005),
        )
        coordination.publish(
            MESSAGE_GRID_HEATING_PLAN,
            coordination_data.grid_heating_plan(
                plan,
                (guarding.started, guarding.due, tank.heater_power_w)
                if guarding
                else (backup[0], backup[1], tank.heater_power_w)
                if backup
                else None,
            ),
            every=quarter,
        )

    # ------------------------------------------------------------------
    # Tank probe
    # ------------------------------------------------------------------

    def _probe_only_window(
        self, causes: frozenset[str], readings: TankReadings
    ) -> bool:
        """Whether the window open now is the tank probe's alone.

        Only its device keeps it open, that device gives no other input, and
        the hot water meter and the outlet probe have a value now: what they
        measure does not depend on the device that restarted.
        """
        return (
            self._probe_device_alone
            and causes == {self._probe_device}
            and self.meter_configured
            and readings.hot_water_volume is not None
            and self.outlet_configured
            and _numeric(
                self.hass.states.get(
                    self.config_entry.options[CONF_OUTLET_TEMPERATURE_SENSOR]
                )
            )
            is not None
        )

    def _probe_silence(
        self, now: datetime, readings: TankReadings
    ) -> tuple[bool, datetime | None]:
        """Whether the tank probe has data now; if not, since when.

        Unavailable, unknown or not a number: since that state. Available
        but silent: once it has not reported for ``PROBE_TIMEOUT``, the
        limit of the controller, since its last report.
        """
        state = self.hass.states.get(
            self.config_entry.data.get(CONF_TEMPERATURE_SENSOR) or ""
        )
        if state is None:
            return False, None
        if readings.temperature is None:
            return False, state.last_changed
        if now - state.last_reported > PROBE_TIMEOUT:
            return False, state.last_reported
        return True, state.last_reported

    @property
    def _probe_limits(self) -> dict[str, Any]:
        parameters = self.parameters
        return {
            "outage_minutes": float(parameters[CONF_NOTIFY_PROBE_MINUTES]),
            "restart_limit": int(parameters[CONF_NOTIFY_PROBE_RESTARTS]),
        }

    async def _async_probe_health(
        self, now: datetime, readings: TankReadings, causes: frozenset[str]
    ) -> None:
        """Follow the probe's outages and restarts; send their notices."""
        data, moment = self._probe_silence(now, readings)
        notices = self.probe_health.observe(
            now,
            data=data,
            reading=moment if data else None,
            since=None if data else moment,
            window=self._probe_device is not None and self._probe_device in causes,
            # The maintenance entity (a firmware update) explains it all.
            excused=SOURCE_ENTITY in causes,
            **self._probe_limits,
        )
        backup = self.backup
        no_grid = self.controller.active
        for notice in notices:
            if notice.kind == NOTICE_OUTAGE and backup.waiting:
                # The backup has not decided yet: the notice waits for it
                # (ten minutes after the last reading at most).
                self._outage_notice = notice
                continue
            if (held := self._outage_notice) is not None:
                self._outage_notice = None
                await self.notifier.async_probe(held, no_grid=no_grid)
            await self.notifier.async_probe(notice, no_grid=no_grid, backup=backup)
        if (held := self._outage_notice) is not None and not backup.waiting:
            self._outage_notice = None
            await self.notifier.async_probe(held, no_grid=no_grid, backup=backup)

    def _uptime(self, state: State | None) -> float | datetime | None:
        """Seconds since boot, or the boot time, of an uptime sensor.

        A unit that is not known is not read as seconds: the sensor is left
        aside, and the log says so once.
        """
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return None
        try:
            value = float(state.state)
        except ValueError:
            moment = dt_util.parse_datetime(state.state)
            return dt_util.as_utc(moment) if moment is not None else None
        unit = state.attributes.get("unit_of_measurement")
        seconds = uptime_seconds(value, unit)
        if seconds is None:
            if state.entity_id not in self._uptime_unknown_units:
                self._uptime_unknown_units.add(state.entity_id)
                _LOGGER.warning(
                    "Uptime sensor %s has a unit that is not known (%s): the "
                    "restarts of its device cannot be detected with it",
                    state.entity_id,
                    unit,
                )
        else:
            self._uptime_unknown_units.discard(state.entity_id)
        return seconds

    @property
    def probe_uptime_sensor(self) -> str | None:
        """The uptime sensor that tells the restarts of the probe's device."""
        return next(
            (
                item
                for item in self._probe_uptimes
                if item not in self._uptime_unknown_units
            ),
            None,
        )

    def probe_report(self, now: datetime) -> dict[str, Any]:
        """The health of the tank probe, for its sensor and the diagnostics.

        Without a usable uptime sensor the restarts are unknown, not zero.
        """
        health = self.probe_health
        uptime = self.probe_uptime_sensor
        lost = [
            event
            for event in self.model.consumptions
            if event.maintenance
            and now - event.start <= WEEK
            and health.covers(event.start, event.end)
        ]
        return {
            "reason": health.reason(now, **self._probe_limits),
            "last_reading": _isoformat(health.last_reading),
            "uptime_sensor": uptime,
            "restarts_24h": health.restarts_in(now, DAY) if uptime else None,
            "restarts_7d": health.restarts_in(now, WEEK) if uptime else None,
            "last_restart": _isoformat(health.last_restart) if uptime else None,
            "last_outage_minutes": health.last_outage_minutes(now),
            "minutes_without_data_24h": health.minutes_without_data(now),
            "minutes_not_learned_24h": health.minutes_not_learned(now),
            "draws_not_learned_7d": len(lost),
            "shortages_ignored_7d": sum(1 for event in lost if event.shortage_ignored),
            # While the probe gives no data: the backup, and the tank as
            # estimated (never a measurement).
            **self.backup.status(),
            # Before an outage: whether the backup would act, and why not.
            **self.backup.readiness(),
            **(
                {"estimate": self.backup.estimate.as_dict()}
                if self.backup.estimate is not None
                else {}
            ),
        }

    def _risk_reasons(self, at_risk: list[str]) -> list[str]:
        """Collect why the plan is at risk; fire an event on new reasons."""
        reasons: list[str] = []
        plan = self.planner.plan
        if at_risk:
            reasons.append(RISK_APPOINTMENTS)
        elif plan is not None and plan.at_risk:
            reasons.append(RISK_DEMAND)
        if plan is not None and self.planner.solar_priority:
            reasons.append(RISK_SOLAR_PRIORITY)
        reasons += self.controller.risk_reasons
        announced = self.controller.announced_risks
        new = [reason for reason in reasons if reason not in announced]
        self.controller.announced_risks = list(reasons)
        if new:
            names = {item.id: item.name for item in self.appointments}
            self.hass.bus.async_fire(
                EVENT_PLAN_AT_RISK,
                {
                    "entry_id": self.config_entry.entry_id,
                    "name": self.config_entry.title,
                    "reasons": reasons,
                    "new_reasons": new,
                    "appointments": [names.get(item, item) for item in at_risk],
                },
            )
        return reasons

    def _appointment_requirements(
        self,
        usage: dict[str, AppointmentUsage],
        tank: TankState,
        occupancy: bool | None,
    ) -> tuple[dict[str, AppointmentRequirement], list[str]]:
        """What the guardian asks for each appointment, and those at risk."""
        requirements = self._guardian_requirements(usage, tank)
        return requirements, self._appointments_at_risk(requirements, tank, occupancy)

    def drawn_between(self, start: datetime, end: datetime) -> float:
        """Return the energy (kWh) of the draws that started in an interval."""
        return sum(
            draw.demand_kwh
            for draw in self.model.consumptions
            if start <= draw.start < end
        )

    def _appointment_suggestions(self, tank: TankState) -> dict[str, Suggestion]:
        """The suggested litres of each appointment: the P90 of its next block."""
        return {
            appointment.id: suggestion(
                appointment,
                self.demand,
                self.demand_params,
                dt_util.now(),
                workdays=self._workdays,
                shower_temperature=self.tank_params.shower_temperature,
                mains_temperature=tank.mains_temperature,
            )
            for appointment in self.appointments
        }

    def _appointment_breakdowns(
        self, tank: TankState, requirements: dict[str, AppointmentRequirement]
    ) -> tuple[dict[str, Breakdown], dict[str, AppointmentRequirement]]:
        """The litres of the next block of each appointment, and their temperature.

        The breakdown of the plan's block when the plan has one for the
        appointment; otherwise the same calculation for the next time it is
        due. The temperature is the estimate from the litres alone (the plan
        knows better: its block gives the one the entities show).
        """
        params = self.tank_params
        local = dt_util.now()
        mode = self.planner.mode
        plan = self.planner.plan
        planned: dict[str, Breakdown] = {}
        for block in plan.blocks if plan is not None else []:
            if isinstance(block.details, Breakdown):
                planned.setdefault(block.id.split("@", 1)[0], block.details)
        guests_kwh, guests_until = (
            self.guests_extra_kwh(local),
            self.guests_until(local),
        )
        breakdowns: dict[str, Breakdown] = {}
        needs: dict[str, AppointmentRequirement] = {}
        for appointment in self.appointments:
            details = planned.get(appointment.id)
            if details is None:
                due = appointment.next_due(local, self._workdays)
                if due is None:
                    continue
                guardian = requirements.get(appointment.id)
                details = breakdown(
                    appointment,
                    due,
                    self.demand.window_stats(
                        due,
                        due + appointment.duration,
                        local,
                        self.demand_params,
                        workdays=self._workdays,
                        extra_day_kwh=guests_kwh,
                        extra_until=guests_until,
                    ),
                    quantile=mode_quantile(mode),
                    factor=mode_factor(mode),
                    shower_temperature=params.shower_temperature,
                    mains_temperature=tank.mains_temperature,
                    margin_liters=tank.margin_liters,
                    reserve_liters=self.settings[SETTING_RESERVE_LITERS],
                    raised_liters=self.guests_raise.liters(appointment.liters, due),
                    guardian_liters=None if guardian is None else guardian.liters,
                    split=bool(self.parameters[CONF_APPOINTMENT_MARGIN_AT_GOOD_PRICE]),
                )
            breakdowns[appointment.id] = details
            temperature = required_temperature(
                details.liters,
                volume_l=params.volume_l,
                comfort_temperature=tank.mains_temperature
                if tank.stratified
                else tank.useful_floor_temperature,
                shower_temperature=params.shower_temperature,
                mains_temperature=tank.mains_temperature,
                usable_factor=tank.usable_factor,
                minimum_temperature=params.useful_threshold + tank.margin_temperature
                if tank.stratified
                else None,
            )
            needs[appointment.id] = AppointmentRequirement(
                liters=details.liters,
                source=details.source,
                temperature=temperature,
                feasible=temperature <= tank.full,
            )
        return breakdowns, needs

    def _guardian_requirements(
        self, usage: dict[str, AppointmentUsage], tank: TankState
    ) -> dict[str, AppointmentRequirement]:
        """Litres and temperature the guardian asks for each appointment.

        The litres it had before 0.33: the minimum or the P90 of the last
        four weeks, not the larger P90 of the plan. With guests, they rise
        only when the next start of the appointment is before the guests
        leave (as its block in the plan).
        """
        params = self.tank_params
        local = dt_util.now()
        return {
            appointment.id: appointment_requirement(
                appointment,
                usage.get(appointment.id),
                volume_l=params.volume_l,
                comfort_temperature=tank.mains_temperature
                if tank.stratified
                else tank.useful_floor_temperature,
                shower_temperature=params.shower_temperature,
                mains_temperature=tank.mains_temperature,
                usable_factor=tank.usable_factor,
                max_temperature=tank.full,
                minimum_temperature=params.useful_threshold + tank.margin_temperature
                if tank.stratified
                else None,
                guests_factor=self.guests_raise.factor_at(
                    appointment.next_due(local, self._workdays)
                ),
            )
            for appointment in self.appointments
        }

    def _appointments_at_risk(
        self,
        requirements: dict[str, AppointmentRequirement],
        tank: TankState,
        occupancy: bool | None,
    ) -> list[str]:
        """Return the appointments the tank cannot cover, even with the rescue."""
        params = self.tank_params
        at_risk: list[str] = []
        if is_away(self.planner.mode, occupancy):
            return at_risk  # appointments are suspended
        plan = self.planner.plan
        if plan is not None:
            # The plan knows the rescue recharge and the time left to heat.
            return sorted(
                {block.id.split("@", 1)[0] for block in plan.blocks if block.at_risk}
            )
        rescue = bool(self.parameters[CONF_RESCUE])
        for appointment in self.appointments:
            requirement = requirements[appointment.id]
            if not appointment.enabled or requirement.feasible:
                continue
            # Beyond a full tank: the rescue recharge may cover the rest.
            missing_kwh = params.heat_capacity * (requirement.temperature - tank.full)
            rescue_kwh = (
                tank.capacity_factor
                * tank.heater_power_w
                / 1000
                * appointment.duration.total_seconds()
                / 3600
            )
            if not rescue or missing_kwh > rescue_kwh:
                at_risk.append(appointment.id)
        return at_risk

    def _appointment_usage(self) -> dict[str, AppointmentUsage]:
        """Measure the litres used in the hour after each appointment."""
        now = dt_util.utcnow()
        params = self.tank_params_at(now)
        return {
            appointment.id: appointment_usage(
                appointment,
                self.demand,
                self.demand_params,
                now,
                shower_temperature=params.shower_temperature,
                mains_temperature=params.mains_temperature,
            )
            for appointment in self.appointments
        }

    async def _async_workdays(
        self, now: datetime, today_workday: bool | None
    ) -> dict[date, bool]:
        """Return the workday status of today and the next two days."""
        entity_id = self.config_entry.options.get(CONF_WORKDAY_ENTITY)
        today = dt_util.as_local(now).date()
        self._workdays = {
            day: value for day, value in self._workdays.items() if day >= today
        }
        if not entity_id:
            return {}
        if today_workday is not None:
            self._workdays[today] = today_workday
        for offset in (1, 2):
            day = today + timedelta(days=offset)
            if (
                day not in self._workdays
                and (value := await self._async_check_workday(entity_id, day))
                is not None
            ):
                self._workdays[day] = value
        return dict(self._workdays)

    async def _async_check_workday(self, entity_id: str, day: date) -> bool | None:
        """Ask the workday integration whether a date is a workday."""
        if not self.hass.services.has_service("workday", "check_date"):
            return None
        try:
            response = await self.hass.services.async_call(
                "workday",
                "check_date",
                {"check_date": day},
                target={"entity_id": entity_id},
                blocking=True,
                return_response=True,
            )
        except Exception as err:
            _LOGGER.debug("Workday check of %s failed: %s", day, err)
            return None
        value = (response or {}).get(entity_id, {}).get("workday")
        return value if isinstance(value, bool) else None

    def _observed_today(self, today: date) -> tuple[float, float | None]:
        """Return the energy and litres of the draws that started today."""
        draws = [
            event
            for event in self.model.consumptions
            if dt_util.as_local(event.start).date() == today
        ]
        energy = sum(event.energy_kwh for event in draws)
        if not self.meter_configured:
            return energy, None
        return energy, sum(event.liters or 0.0 for event in draws)

    def _count_shortages(self, now: datetime) -> int:
        return sum(
            1
            for event in self.model.consumptions
            if event.shortage and now - event.start <= SHORTAGE_WINDOW
        )

    def _read_inputs(self) -> TankReadings:
        """Read all configured inputs."""
        data = self.config_entry.data
        options = self.config_entry.options
        return TankReadings(
            timestamp=dt_util.utcnow(),
            temperature=self._read_measurement(
                data.get(CONF_TEMPERATURE_SENSOR), "temperature"
            ),
            temperature_updated=self._last_reported(data.get(CONF_TEMPERATURE_SENSOR)),
            power=self._read_measurement(data.get(CONF_POWER_SENSOR), "power"),
            energy=self._read_measurement(options.get(CONF_ENERGY_SENSOR), "energy"),
            regulator=self._read_float(options.get(CONF_REGULATOR_SENSOR)),
            manual_mode=self._read_bool(self.control_switch),
            heater_switch=self._read_bool(self.heater_switch),
            regulator_output=self._read_bool(options.get(CONF_REGULATOR_OUTPUT_SWITCH)),
            master=self._read_bool(options.get(CONF_MASTER_ENTITY)),
            occupancy=self._read_bool(options.get(CONF_OCCUPANCY_ENTITY)),
            price=self._read_float(data.get(CONF_PRICE_SENSOR)),
            injection_price=self._read_float(options.get(CONF_INJECTION_PRICE_SENSOR)),
            grid_import=self._read_measurement(
                options.get(CONF_GRID_IMPORT_SENSOR), "energy"
            ),
            grid_export=self._read_measurement(
                options.get(CONF_GRID_EXPORT_SENSOR), "energy"
            ),
            export_power=self._read_measurement(
                options.get(CONF_EXPORT_POWER_SENSOR), "power"
            ),
            solar_production=self._read_measurement(
                options.get(CONF_SOLAR_PRODUCTION_SENSOR), "power"
            ),
            ambient_temperature=self._read_measurement(
                options.get(CONF_AMBIENT_SENSOR), "temperature"
            ),
            workday=self._read_bool(options.get(CONF_WORKDAY_ENTITY)),
            hot_water_volume=self._read_measurement(
                options.get(CONF_HOT_WATER_VOLUME_SENSOR), "volume"
            ),
            hot_water_flow=self._read_measurement(
                options.get(CONF_HOT_WATER_FLOW_SENSOR), "flow"
            ),
        )

    def _read(self, entity_id: str | None, parse: Callable[[State], Any]) -> Any:
        """Read an entity with a parser; log once when it becomes unusable."""
        if not entity_id:
            return None
        state = self.hass.states.get(entity_id)
        if state is None:
            self._mark_unusable(entity_id, "entity not found")
            return None
        try:
            value = parse(state)
        except InputError as err:
            self._mark_unusable(entity_id, str(err))
            return None
        self._mark_usable(entity_id)
        return value

    def _last_reported(self, entity_id: str | None) -> datetime | None:
        """Return the last time an entity reported its state."""
        if not entity_id or (state := self.hass.states.get(entity_id)) is None:
            return None
        return state.last_reported

    def _read_measurement(self, entity_id: str | None, kind: str) -> float | None:
        return self._read(
            entity_id,
            lambda state: parse_measurement(state.state, state_unit(state), kind),
        )

    def _read_float(self, entity_id: str | None) -> float | None:
        return self._read(entity_id, lambda state: parse_numeric(state.state))

    def _read_bool(self, entity_id: str | None) -> bool | None:
        return self._read(entity_id, lambda state: parse_bool(state.state))

    def _mark_unusable(self, entity_id: str, reason: str) -> None:
        """Log once when an input becomes unusable."""
        if entity_id not in self._unusable:
            self._unusable.add(entity_id)
            _LOGGER.warning("Input %s is not usable (%s)", entity_id, reason)

    def _mark_usable(self, entity_id: str) -> None:
        """Log once when an input recovers."""
        if entity_id in self._unusable:
            self._unusable.discard(entity_id)
            _LOGGER.info("Input %s is usable again", entity_id)


# Readings of the outlet probe or the meter kept between two samples (a
# DS18B20 every 5 s gives 12 a minute; a long outage must not grow it).
MAX_BUFFERED_READINGS = 400

# Inputs whose devices are watched for maintenance (restarts, short outages).
MAINTENANCE_INPUT_KEYS = (
    CONF_TEMPERATURE_SENSOR,
    CONF_POWER_SENSOR,
    CONF_ENERGY_SENSOR,
    CONF_HEATER_SWITCH,
    CONF_MANUAL_MODE_SWITCH,
    CONF_ACTUATOR_SWITCH,
    CONF_REGULATOR_SENSOR,
    CONF_REGULATOR_MODE_ENTITY,
    CONF_REGULATOR_OUTPUT_SWITCH,
    CONF_REGULATOR_UPTIME_SENSOR,
    CONF_HOT_WATER_VOLUME_SENSOR,
    CONF_HOT_WATER_FLOW_SENSOR,
    CONF_OUTLET_TEMPERATURE_SENSOR,
    CONF_MAINS_TEMPERATURE_SENSOR,
)


def _configured_entities(config: Mapping[str, Any]) -> set[str]:
    """Every entity ID named in the configuration (single ones and lists)."""
    found: set[str] = set()
    for value in config.values():
        for item in value if isinstance(value, list) else [value]:
            if isinstance(item, str) and "." in item:
                found.add(item)
    return found


def _isoformat(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat()


def _is_uptime(entry: er.RegistryEntry) -> bool:
    """Whether a registry entry is a device's uptime sensor."""
    if entry.domain != "sensor":
        return False
    return is_uptime_sensor(
        entry.entity_id.split(".", 1)[1],
        (entry.translation_key, entry.original_name, entry.name),
        entry.device_class or entry.original_device_class,
    )


def _is_on(state: State | None) -> bool | None:
    """On (a script while it runs), off, or None if unknown."""
    if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
        return None
    return state.state == "on"


def _moved(old: float | None, new: float | None, step: float) -> bool:
    """Return True if a reading appeared, vanished or moved by ``step``."""
    if old is None or new is None:
        return old is not new
    return abs(new - old) >= step


def _above(value: float | None, threshold: float) -> bool:
    return value is not None and value > threshold


def _numeric(state: State | None) -> float | None:
    """Return the numeric value of a state, or None."""
    if state is None:
        return None
    try:
        return parse_numeric(state.state)
    except InputError:
        return None


def _text(state: State | None) -> str | None:
    """Return a text state (mode, reason), or None if unavailable."""
    if state is None:
        return None
    try:
        return parse_text(state.state)
    except InputError:
        return None


def _boolean(state: State | None) -> bool | None:
    """Return the on/off value of a state, or None."""
    if state is None:
        return None
    try:
        return parse_bool(state.state)
    except InputError:
        return None


def _power_watts(state: State | None) -> float | None:
    """Return a power state in W, or None."""
    if state is None:
        return None
    try:
        return parse_measurement(state.state, state_unit(state), "power")
    except InputError:
        return None
