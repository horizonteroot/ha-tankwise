"""Constants for the TankWise integration."""

from __future__ import annotations

from datetime import timedelta
from typing import Final

DOMAIN: Final = "tankwise_heater"
# The domain until 0.33.5. Another integration of the Marketplace uses it, so
# an entry of that domain is TankWise's only if it has TankWise's own keys.
FORMER_DOMAIN: Final = "tankwise"
# Prefix of the entity IDs (``sensor.tankwise_stored_energy``). It is not the
# domain and does not follow it: the history, the statistics, the dashboards
# and the automations of every installation hang from these entity IDs.
ENTITY_ID_PREFIX: Final = "tankwise"

MANUFACTURER: Final = "Horizonte Root"
MODEL: Final = "TankWise"
CONFIGURATION_URL: Final = "https://github.com/horizonteroot/ha-tankwise"

UPDATE_INTERVAL: Final = timedelta(seconds=60)
CONFIG_ENTRY_VERSION: Final = 2
CONFIG_ENTRY_MINOR_VERSION: Final = 5

# ---------------------------------------------------------------------------
# Required inputs (config entry data, changed with "Reconfigure")
# ---------------------------------------------------------------------------
CONF_TEMPERATURE_SENSOR: Final = "temperature_sensor"
CONF_POWER_SENSOR: Final = "power_sensor"
CONF_HEATER_SWITCH: Final = "heater_switch"
CONF_MANUAL_MODE_SWITCH: Final = "manual_mode_switch"
CONF_PRICE_SENSOR: Final = "price_sensor"

REQUIRED_INPUT_KEYS: Final = (
    CONF_TEMPERATURE_SENSOR,
    CONF_POWER_SENSOR,
    CONF_HEATER_SWITCH,
    CONF_MANUAL_MODE_SWITCH,
    CONF_PRICE_SENSOR,
)
# The inputs every installation needs, whatever heats the tank.
BASE_INPUT_KEYS: Final = (
    CONF_TEMPERATURE_SENSOR,
    CONF_POWER_SENSOR,
    CONF_PRICE_SENSOR,
)
# The ones only a regulator needs: its manual mode and the switch that cuts
# the supply of the water heater behind it.
REGULATOR_INPUT_KEYS: Final = (CONF_HEATER_SWITCH, CONF_MANUAL_MODE_SWITCH)

# ---------------------------------------------------------------------------
# What switches the heating element (config entry options, 0.21)
# ---------------------------------------------------------------------------
CONF_ACTUATOR_TYPE: Final = "actuator_type"
# A regulator (solar diverter) with a manual mode: the installation TankWise
# was written for, and the default.
ACTUATOR_REGULATOR: Final = "regulator"
# A plug or relay that is on or off: on, the element heats from the grid.
ACTUATOR_SWITCH: Final = "switch"
# Nothing to switch: TankWise watches, learns and plans, and sends no orders.
ACTUATOR_NONE: Final = "none"
ACTUATOR_TYPES: Final = (ACTUATOR_REGULATOR, ACTUATOR_SWITCH, ACTUATOR_NONE)
# The plug or relay of an on/off actuator.
CONF_ACTUATOR_SWITCH: Final = "actuator_switch"
DEFAULT_ACTUATOR_TYPE: Final = ACTUATOR_REGULATOR


def required_input_keys(actuator_type: str | None) -> tuple[str, ...]:
    """Return the required inputs (config entry data) of an actuator type."""
    if (actuator_type or DEFAULT_ACTUATOR_TYPE) == ACTUATOR_REGULATOR:
        return REQUIRED_INPUT_KEYS
    return BASE_INPUT_KEYS


# ---------------------------------------------------------------------------
# Recommended and optional inputs (config entry options)
# ---------------------------------------------------------------------------
CONF_ENERGY_SENSOR: Final = "energy_sensor"
CONF_REGULATOR_SENSOR: Final = "regulator_sensor"
CONF_MASTER_ENTITY: Final = "master_entity"
CONF_OCCUPANCY_ENTITY: Final = "occupancy_entity"
CONF_INJECTION_PRICE_SENSOR: Final = "injection_price_sensor"
CONF_GRID_IMPORT_SENSOR: Final = "grid_import_sensor"
CONF_GRID_EXPORT_SENSOR: Final = "grid_export_sensor"
CONF_EXPORT_POWER_SENSOR: Final = "export_power_sensor"
# Config entries whose hourly solar forecast is used (summed).
CONF_SOLAR_FORECAST_ENTRIES: Final = "solar_forecast_entries"
# Surplus that loads ahead of the water heater take (SolarSplit's Reserved
# surplus sensor: W per hour in its ``hours`` attribute).
CONF_RESERVED_SURPLUS_ENTITY: Final = "reserved_surplus_entity"
# Switch that enables the regulator output (FreeDS "PWM enabled"): off, the
# surplus goes to the grid instead of the water heater.
CONF_REGULATOR_OUTPUT_SWITCH: Final = "regulator_output_switch"
# Real solar production now (W or kW): corrects the forecast of the day
# and asks for a new plan when the sun leaves what the plan counted on.
CONF_SOLAR_PRODUCTION_SENSOR: Final = "solar_production_sensor"
# Number with the grid power the regulator aims at in automatic mode (W,
# positive: import). Raised during a planned grid heating in solar hours.
CONF_GRID_TARGET_ENTITY: Final = "grid_target_entity"
# Until 0.8: a daily forecast sensor, not usable for an hourly plan.
CONF_SOLAR_FORECAST_SENSOR: Final = "solar_forecast_sensor"
CONF_AMBIENT_SENSOR: Final = "ambient_sensor"
CONF_WORKDAY_ENTITY: Final = "workday_entity"
# Regulator health: a power drop while the regulator is unavailable,
# restarting, in a mode that does not heat or at 0 % is not a cut-off.
CONF_REGULATOR_MODE_ENTITY: Final = "regulator_mode_entity"
CONF_REGULATOR_ACTIVE_MODES: Final = "regulator_active_modes"
CONF_REGULATOR_UPTIME_SENSOR: Final = "regulator_uptime_sensor"
CONF_REGULATOR_RESTART_REASON_SENSOR: Final = "regulator_restart_reason_sensor"
# Hot water meter at the outlet of the tank: cumulative volume (L or m³) and,
# optionally, the flow rate. With it, draws are measured in litres.
CONF_HOT_WATER_VOLUME_SENSOR: Final = "hot_water_volume_sensor"
CONF_HOT_WATER_FLOW_SENSOR: Final = "hot_water_flow_sensor"
# Temperature probe on the hot water pipe at the outlet of the tank (with the
# meter: the energy of each litre, k_use and real shortages).
CONF_OUTLET_TEMPERATURE_SENSOR: Final = "outlet_temperature_sensor"
# Cold water temperature sensor (cistern or inlet pipe): replaces the table.
CONF_MAINS_TEMPERATURE_SENSOR: Final = "mains_temperature_sensor"
CONF_MAINS_SENSOR_PLACEMENT: Final = "mains_sensor_placement"
# Sensor on the inlet pipe: litres a draw needs to purge the pipe before its
# reading counts, and days the last valid draw is kept before the regional
# table is used again.
CONF_INLET_MIN_DRAW_VOLUME: Final = "inlet_min_draw_volume"
DEFAULT_INLET_MIN_DRAW_VOLUME: Final = 5.0  # L
CONF_INLET_MAX_AGE: Final = "inlet_max_age"
DEFAULT_INLET_MAX_AGE: Final = 7  # days
# Maintenance window: while this entity is on (a firmware update script, a
# helper...) and for the margin after, readings are not learned from.
CONF_MAINTENANCE_ENTITY: Final = "maintenance_entity"
CONF_MAINTENANCE_MARGIN: Final = "maintenance_margin"
DEFAULT_MAINTENANCE_MARGIN: Final = 10  # min

OPTIONAL_INPUT_KEYS: Final = (
    CONF_ENERGY_SENSOR,
    CONF_REGULATOR_SENSOR,
    CONF_MASTER_ENTITY,
    CONF_OCCUPANCY_ENTITY,
    CONF_INJECTION_PRICE_SENSOR,
    CONF_GRID_IMPORT_SENSOR,
    CONF_GRID_EXPORT_SENSOR,
    CONF_EXPORT_POWER_SENSOR,
    CONF_SOLAR_FORECAST_ENTRIES,
    CONF_RESERVED_SURPLUS_ENTITY,
    CONF_REGULATOR_OUTPUT_SWITCH,
    CONF_SOLAR_PRODUCTION_SENSOR,
    CONF_GRID_TARGET_ENTITY,
    CONF_AMBIENT_SENSOR,
    CONF_WORKDAY_ENTITY,
    CONF_REGULATOR_MODE_ENTITY,
    CONF_REGULATOR_ACTIVE_MODES,
    CONF_REGULATOR_UPTIME_SENSOR,
    CONF_REGULATOR_RESTART_REASON_SENSOR,
    CONF_HOT_WATER_VOLUME_SENSOR,
    CONF_HOT_WATER_FLOW_SENSOR,
    CONF_OUTLET_TEMPERATURE_SENSOR,
    CONF_MAINS_TEMPERATURE_SENSOR,
    CONF_MAINS_SENSOR_PLACEMENT,
    CONF_INLET_MIN_DRAW_VOLUME,
    CONF_INLET_MAX_AGE,
    CONF_MAINTENANCE_ENTITY,
    CONF_MAINTENANCE_MARGIN,
)

# ---------------------------------------------------------------------------
# Installation parameters (config entry options)
# ---------------------------------------------------------------------------
CONF_VOLUME: Final = "volume"
CONF_RATED_POWER: Final = "rated_power"
CONF_WATER_REGION: Final = "water_region"  # no default: chosen at setup
# Cooperative mode with SolarSplit (docs/coordination-protocol.md).
CONF_COOPERATIVE_MODE: Final = "cooperative_mode"
# Safety automations (they only switch the heater or the manual mode off) that
# are not reported as conflicting automations.
CONF_SAFETY_AUTOMATIONS: Final = "safety_automations"
# Entity that the user's safety automation switches on when it cuts the water
# heater's supply: while it is on (or unknown) TankWise never closes the heater
# switch nor switches the manual mode on.
CONF_SAFETY_CUT_ENTITY: Final = "safety_cut_entity"
# Where the probe is: at the top (it sees the water leaving) or in the
# thermostat's sheath, low in the tank next to the element.
CONF_PROBE_POSITION: Final = "probe_position"
PROBE_TOP: Final = "top"
PROBE_SHEATH: Final = "sheath"
PROBE_POSITIONS: Final = (PROBE_TOP, PROBE_SHEATH)
CONF_AMBIENT_TEMPERATURE: Final = "ambient_temperature"
CONF_CUTOFF_TEMPERATURE: Final = "cutoff_temperature"
CONF_CUTOFF_POWER_THRESHOLD: Final = "cutoff_power_threshold"
CONF_PROFILE_MODE: Final = "profile_mode"
CONF_PROFILE_DAYS: Final = "profile_days"
# Rescue recharge inside appointment blocks (off: strict mode).
CONF_RESCUE: Final = "rescue"
# Shower litres a rescue adds over the draws it must cover.
CONF_RESCUE_MARGIN_LITERS: Final = "rescue_margin_liters"
# A boost raises the demand forecast like a hot water shortage.
CONF_BOOST_AS_SHORTAGE: Final = "boost_as_shortage"
# Minutes the regulator may be unavailable before the heater switch is opened.
CONF_REGULATOR_MARGIN: Final = "regulator_margin"
# Days without a thermostat cut-off before a planned full charge is let run
# until the thermostat cuts (0: never).
CONF_CUTOFF_CALIBRATION_DAYS: Final = "cutoff_calibration_days"
# k_use while none is learned, with the probe in the thermostat's sheath.
CONF_USABLE_FACTOR_DEFAULT: Final = "usable_factor_default"
# Share of the volume below a probe in the thermostat's sheath (%).
CONF_PROBE_VOLUME_BELOW: Final = "probe_volume_below"
# Stratified tank: useful layers at least this much above the shower
# temperature (°C; the pipe loses some on the way).
CONF_USEFUL_TEMPERATURE_MARGIN: Final = "useful_temperature_margin"
# Day of the month the billing period starts (1: the calendar month).
CONF_BILLING_DAY: Final = "billing_day"
# Factor applied to the computed energy term for the compensation cap (the
# purchase price may include tolls and charges the cap does not count).
CONF_ENERGY_TERM_FACTOR: Final = "energy_term_factor"

# Guardian (0.23): minutes before each appointment at which the useful litres
# are checked with measured data; short of them, it heats (0: no guardian).
CONF_GUARDIAN_MINUTES: Final = "guardian_minutes"
# Notices (0.23): which ones are sent, to which notify entities or actions
# (none: a persistent notification), and how long the plan must stay at risk
# before its notice goes out.
CONF_NOTIFY_EVENTS: Final = "notify_events"
CONF_NOTIFY_TARGETS: Final = "notify_targets"
CONF_NOTIFY_RISK_DEBOUNCE: Final = "notify_risk_debounce"
NOTICE_PLAN_AT_RISK: Final = "plan_at_risk"
NOTICE_GUARDIAN: Final = "guardian"
NOTICE_SHORTAGE: Final = "shortage"
NOTICE_UNUSUAL_DEMAND: Final = "unusual_demand"
# The return cycle is done: let the hot taps run before the first shower.
NOTICE_RETURN_FLUSH: Final = "return_flush"
# The tank probe gives no data, is back, or its device keeps restarting
# (0.31): after this many minutes without data, and from this many restarts
# in 24 hours (0: never).
NOTICE_PROBE_PROBLEM: Final = "probe_problem"
CONF_NOTIFY_PROBE_MINUTES: Final = "notify_probe_minutes"
CONF_NOTIFY_PROBE_RESTARTS: Final = "notify_probe_restarts"
# An appointment two hours away with the tank probe still down (0.32):
# covered by the estimate, heated by the backup, or to be checked by hand.
# It also tells when a limit stops the backup.
NOTICE_PROBE_APPOINTMENT: Final = "probe_appointment"
NOTICES: Final = (
    NOTICE_PLAN_AT_RISK,
    NOTICE_GUARDIAN,
    NOTICE_SHORTAGE,
    NOTICE_UNUSUAL_DEMAND,
    NOTICE_RETURN_FLUSH,
    NOTICE_PROBE_PROBLEM,
    NOTICE_PROBE_APPOINTMENT,
)
# Backup without the tank probe (0.32): heat for the next appointment from
# the estimate, with the thermostat of the water heater as the only
# temperature limit; and the longest time without the probe it covers,
# counted from the last reading (h).
CONF_PROBE_BACKUP: Final = "probe_backup"
CONF_PROBE_BACKUP_HOURS: Final = "probe_backup_hours"
MIN_PROBE_BACKUP_HOURS: Final = 1
MAX_PROBE_BACKUP_HOURS: Final = 12
# Home away (0.28): the occupancy entity is off, or the mode is holiday.
# Anti-legionella cycles while away: off, solar_only or normal.
CONF_ANTI_LEGIONELLA_AWAY: Final = "anti_legionella_away"
LEGIONELLA_AWAY_OFF: Final = "off"
LEGIONELLA_AWAY_SOLAR_ONLY: Final = "solar_only"
LEGIONELLA_AWAY_NORMAL: Final = "normal"
LEGIONELLA_AWAY_POLICIES: Final = (
    LEGIONELLA_AWAY_OFF,
    LEGIONELLA_AWAY_SOLAR_ONLY,
    LEGIONELLA_AWAY_NORMAL,
)
# An anti-legionella cycle when somebody is back after more than a week
# without one, before the water is used.
CONF_ANTI_LEGIONELLA_RETURN: Final = "anti_legionella_return"
# The solar surplus heats the water while away. Off: the regulator output
# is switched off for the absence (it needs the regulator output switch).
CONF_SOLAR_HEATING_AWAY: Final = "solar_heating_away"
# Immersion outlet probe (0.23): litres of water standing in the pipe that
# leave before the tank's (0: found in each draw from the readings).
CONF_OUTLET_PURGE_LITERS: Final = "outlet_purge_liters"
# A shortage counts from this many litres below the comfort temperature, or
# this much energy missing to reach the shower temperature (0.23).
CONF_SHORTAGE_MIN_LITERS: Final = "shortage_min_liters"
CONF_SHORTAGE_MIN_WH: Final = "shortage_min_wh"
# Model temperature error (0.25.2): draws under these litres are left out of
# the published error (they are kept, so the option can be changed later).
CONF_MODEL_ERROR_MIN_LITERS: Final = "model_error_min_liters"
# Guests mode (0.26): litres at the shower temperature each extra person
# adds to the demand of a day.
CONF_GUESTS_LITERS_PER_PERSON: Final = "guests_liters_per_person"

# Planned grid heating in solar hours (0.29): the regulator stays in
# automatic with its grid target raised to the import the plan allows,
# instead of manual mode at full power. It needs the grid target entity.
CONF_GRID_ALLOWANCE: Final = "grid_allowance"
# Solar forecast (0.29): a new plan when the real production stays this far
# (%) from what the plan counted on for this long (min). 0 %: never.
CONF_SOLAR_DEVIATION_THRESHOLD: Final = "solar_deviation_threshold"
CONF_SOLAR_DEVIATION_MINUTES: Final = "solar_deviation_minutes"

# Appointments (0.33): the litres of a block above its firm part are bought
# only where they are worth their price.
CONF_APPOINTMENT_MARGIN_AT_GOOD_PRICE: Final = "appointment_margin_at_good_price"
# Recalibration (0.33): the most a heating to the thermostat cut-off may cost
# over the plan (€) when the model needs one. 0: never.
CONF_RECALIBRATION_MAX_COST: Final = "recalibration_max_cost"
# Savings (0.33): the plain thermostat the real cost is compared with.
CONF_REFERENCE_THERMOSTAT_TEMPERATURE: Final = "reference_thermostat_temperature"
CONF_REFERENCE_THERMOSTAT_HYSTERESIS: Final = "reference_thermostat_hysteresis"

# Options flow section with the parameters most users never change.
SECTION_ADVANCED: Final = "advanced"
ADVANCED_PARAMETERS: Final = (
    "rated_power",
    "ambient_temperature",
    "cutoff_temperature",
    "cutoff_power_threshold",
    "profile_mode",
    "profile_days",
    "regulator_margin",
    "safety_cut_entity",
    "cutoff_calibration_days",
    "usable_factor_default",
    "probe_volume_below",
    "useful_temperature_margin",
    "rescue_margin_liters",
    "billing_day",
    "energy_term_factor",
    "outlet_purge_liters",
    "shortage_min_liters",
    "shortage_min_wh",
    "model_error_min_liters",
    "guests_liters_per_person",
    "solar_deviation_threshold",
    "solar_deviation_minutes",
    "reference_thermostat_temperature",
    "reference_thermostat_hysteresis",
)

# Hot water appointments (list of dicts in the options).
CONF_APPOINTMENTS: Final = "appointments"

DEFAULT_NAME: Final = "TankWise"
DEFAULT_VOLUME: Final = 100  # L
DEFAULT_RATED_POWER: Final = 1500  # W, initial value (then learned)
DEFAULT_PROBE_POSITION: Final = PROBE_TOP
DEFAULT_AMBIENT_TEMPERATURE: Final = 20.0  # °C, without an ambient sensor
DEFAULT_CUTOFF_TEMPERATURE: Final = 68.0  # °C, initial value (then learned)
DEFAULT_CUTOFF_POWER_THRESHOLD: Final = 50  # W
DEFAULT_PROFILE_MODE: Final = "workday_weekend"
DEFAULT_PROFILE_DAYS: Final = 16
DEFAULT_RESCUE: Final = True
DEFAULT_RESCUE_MARGIN_LITERS: Final = 5  # L
DEFAULT_REGULATOR_MARGIN: Final = 2  # min
DEFAULT_CUTOFF_CALIBRATION_DAYS: Final = 7
DEFAULT_BOOST_AS_SHORTAGE: Final = False
DEFAULT_USABLE_FACTOR_DEFAULT: Final = 0.85
DEFAULT_PROBE_VOLUME_BELOW: Final = 30  # %
DEFAULT_USEFUL_TEMPERATURE_MARGIN: Final = 2.0  # °C
DEFAULT_BILLING_DAY: Final = 1
DEFAULT_ENERGY_TERM_FACTOR: Final = 1.0
DEFAULT_COOPERATIVE_MODE: Final = False
DEFAULT_GUARDIAN_MINUTES: Final = 45  # min
DEFAULT_NOTIFY_RISK_DEBOUNCE: Final = 10  # min
DEFAULT_NOTIFY_PROBE_MINUTES: Final = 5  # min
DEFAULT_NOTIFY_PROBE_RESTARTS: Final = 3  # in 24 h, 0: never
DEFAULT_PROBE_BACKUP: Final = False
DEFAULT_PROBE_BACKUP_HOURS: Final = 6  # h
DEFAULT_OUTLET_PURGE_LITERS: Final = 0.0  # L, 0: automatic
DEFAULT_SHORTAGE_MIN_LITERS: Final = 3.0  # L
DEFAULT_SHORTAGE_MIN_WH: Final = 50  # Wh
DEFAULT_MODEL_ERROR_MIN_LITERS: Final = 3.0  # L
DEFAULT_GUESTS_LITERS_PER_PERSON: Final = 40.0  # L at the shower temperature
DEFAULT_ANTI_LEGIONELLA_AWAY: Final = LEGIONELLA_AWAY_OFF
DEFAULT_ANTI_LEGIONELLA_RETURN: Final = True
DEFAULT_SOLAR_HEATING_AWAY: Final = True
DEFAULT_GRID_ALLOWANCE: Final = True
DEFAULT_SOLAR_DEVIATION_THRESHOLD: Final = 30  # %
DEFAULT_SOLAR_DEVIATION_MINUTES: Final = 15  # min
DEFAULT_APPOINTMENT_MARGIN_AT_GOOD_PRICE: Final = False
DEFAULT_RECALIBRATION_MAX_COST: Final = 0.0  # €, 0: never
DEFAULT_REFERENCE_THERMOSTAT_TEMPERATURE: Final = 60.0  # °C
DEFAULT_REFERENCE_THERMOSTAT_HYSTERESIS: Final = 5.0  # °C

DEFAULT_PARAMETERS: Final = {
    CONF_VOLUME: DEFAULT_VOLUME,
    CONF_RATED_POWER: DEFAULT_RATED_POWER,
    CONF_PROBE_POSITION: DEFAULT_PROBE_POSITION,
    CONF_AMBIENT_TEMPERATURE: DEFAULT_AMBIENT_TEMPERATURE,
    CONF_CUTOFF_TEMPERATURE: DEFAULT_CUTOFF_TEMPERATURE,
    CONF_CUTOFF_POWER_THRESHOLD: DEFAULT_CUTOFF_POWER_THRESHOLD,
    CONF_PROFILE_MODE: DEFAULT_PROFILE_MODE,
    CONF_PROFILE_DAYS: DEFAULT_PROFILE_DAYS,
    CONF_RESCUE: DEFAULT_RESCUE,
    CONF_RESCUE_MARGIN_LITERS: DEFAULT_RESCUE_MARGIN_LITERS,
    CONF_REGULATOR_MARGIN: DEFAULT_REGULATOR_MARGIN,
    CONF_CUTOFF_CALIBRATION_DAYS: DEFAULT_CUTOFF_CALIBRATION_DAYS,
    CONF_BOOST_AS_SHORTAGE: DEFAULT_BOOST_AS_SHORTAGE,
    CONF_USABLE_FACTOR_DEFAULT: DEFAULT_USABLE_FACTOR_DEFAULT,
    CONF_PROBE_VOLUME_BELOW: DEFAULT_PROBE_VOLUME_BELOW,
    CONF_USEFUL_TEMPERATURE_MARGIN: DEFAULT_USEFUL_TEMPERATURE_MARGIN,
    CONF_BILLING_DAY: DEFAULT_BILLING_DAY,
    CONF_ENERGY_TERM_FACTOR: DEFAULT_ENERGY_TERM_FACTOR,
    CONF_COOPERATIVE_MODE: DEFAULT_COOPERATIVE_MODE,
    CONF_ACTUATOR_TYPE: DEFAULT_ACTUATOR_TYPE,
    CONF_SAFETY_AUTOMATIONS: [],
    CONF_SAFETY_CUT_ENTITY: None,
    CONF_GUARDIAN_MINUTES: DEFAULT_GUARDIAN_MINUTES,
    CONF_NOTIFY_EVENTS: [],
    CONF_NOTIFY_TARGETS: [],
    CONF_NOTIFY_RISK_DEBOUNCE: DEFAULT_NOTIFY_RISK_DEBOUNCE,
    CONF_NOTIFY_PROBE_MINUTES: DEFAULT_NOTIFY_PROBE_MINUTES,
    CONF_NOTIFY_PROBE_RESTARTS: DEFAULT_NOTIFY_PROBE_RESTARTS,
    CONF_PROBE_BACKUP: DEFAULT_PROBE_BACKUP,
    CONF_PROBE_BACKUP_HOURS: DEFAULT_PROBE_BACKUP_HOURS,
    CONF_OUTLET_PURGE_LITERS: DEFAULT_OUTLET_PURGE_LITERS,
    CONF_SHORTAGE_MIN_LITERS: DEFAULT_SHORTAGE_MIN_LITERS,
    CONF_SHORTAGE_MIN_WH: DEFAULT_SHORTAGE_MIN_WH,
    CONF_MODEL_ERROR_MIN_LITERS: DEFAULT_MODEL_ERROR_MIN_LITERS,
    CONF_GUESTS_LITERS_PER_PERSON: DEFAULT_GUESTS_LITERS_PER_PERSON,
    CONF_ANTI_LEGIONELLA_AWAY: DEFAULT_ANTI_LEGIONELLA_AWAY,
    CONF_ANTI_LEGIONELLA_RETURN: DEFAULT_ANTI_LEGIONELLA_RETURN,
    CONF_SOLAR_HEATING_AWAY: DEFAULT_SOLAR_HEATING_AWAY,
    CONF_GRID_ALLOWANCE: DEFAULT_GRID_ALLOWANCE,
    CONF_SOLAR_DEVIATION_THRESHOLD: DEFAULT_SOLAR_DEVIATION_THRESHOLD,
    CONF_SOLAR_DEVIATION_MINUTES: DEFAULT_SOLAR_DEVIATION_MINUTES,
    CONF_APPOINTMENT_MARGIN_AT_GOOD_PRICE: DEFAULT_APPOINTMENT_MARGIN_AT_GOOD_PRICE,
    CONF_RECALIBRATION_MAX_COST: DEFAULT_RECALIBRATION_MAX_COST,
    CONF_REFERENCE_THERMOSTAT_TEMPERATURE: DEFAULT_REFERENCE_THERMOSTAT_TEMPERATURE,
    CONF_REFERENCE_THERMOSTAT_HYSTERESIS: DEFAULT_REFERENCE_THERMOSTAT_HYSTERESIS,
}
INTEGER_PARAMETERS: Final = (
    CONF_VOLUME,
    CONF_PROBE_VOLUME_BELOW,
    CONF_RATED_POWER,
    CONF_CUTOFF_POWER_THRESHOLD,
    CONF_PROFILE_DAYS,
    CONF_REGULATOR_MARGIN,
    CONF_CUTOFF_CALIBRATION_DAYS,
    CONF_BILLING_DAY,
    CONF_RESCUE_MARGIN_LITERS,
    CONF_GUARDIAN_MINUTES,
    CONF_NOTIFY_RISK_DEBOUNCE,
    CONF_NOTIFY_PROBE_MINUTES,
    CONF_NOTIFY_PROBE_RESTARTS,
    CONF_PROBE_BACKUP_HOURS,
    CONF_SHORTAGE_MIN_WH,
    CONF_SOLAR_DEVIATION_THRESHOLD,
    CONF_SOLAR_DEVIATION_MINUTES,
)

# ---------------------------------------------------------------------------
# Runtime settings (number entities, persisted in the store)
# ---------------------------------------------------------------------------
SETTING_SHOWER_TEMPERATURE: Final = "shower_temperature"
SETTING_COMFORT_MIN_TEMPERATURE: Final = "comfort_min_temperature"
SETTING_MAINS_WATER_TEMPERATURE: Final = "mains_water_temperature"
SETTING_RESERVE_LITERS: Final = "reserve_liters"
SETTING_SURPLUS_VALUE: Final = "surplus_value"
SETTING_MAX_TEMPERATURE: Final = "max_temperature"
SETTING_BOOST_TARGET: Final = "boost_target"
SETTING_BOOST_DURATION: Final = "boost_duration"  # min, 0: no limit
SETTING_GUESTS_EXTRA_PEOPLE: Final = "guests_extra_people"

MAINS_AUTOMATIC: Final = 0.0  # mains water number value meaning "use the table"

DEFAULT_SETTINGS: Final[dict[str, float]] = {
    SETTING_SHOWER_TEMPERATURE: 40.0,
    SETTING_COMFORT_MIN_TEMPERATURE: 38.0,
    SETTING_MAINS_WATER_TEMPERATURE: MAINS_AUTOMATIC,
    # Useful litres always kept for unplanned taps.
    SETTING_RESERVE_LITERS: 10.0,
    # €/kWh of the surplus when there is no injection price sensor.
    SETTING_SURPLUS_VALUE: 0.0,
    # Safety: the manual mode ends above this for one minute. Above the
    # thermostat cut-off (68-70 °C on the reference tank, the probe reads up
    # to ~70 °C then), so the thermostat stays the normal stop.
    SETTING_MAX_TEMPERATURE: 72.0,
    SETTING_BOOST_TARGET: 60.0,
    SETTING_BOOST_DURATION: 90.0,
    # Guests mode: people at home on top of the usual ones.
    SETTING_GUESTS_EXTRA_PEOPLE: 2.0,
}

# Control state (select and switch entities, persisted in the store)
DEFAULT_MODE: Final = "shadow"

MAINS_SOURCE_TABLE: Final = "table"
MAINS_SOURCE_MANUAL: Final = "manual"
MAINS_SOURCE_SENSOR: Final = "sensor"

# ---------------------------------------------------------------------------
# Storage, bootstrap and repairs
# ---------------------------------------------------------------------------
STORAGE_VERSION: Final = 1
STORAGE_SAVE_DELAY: Final = 300  # s
# Transfer copy written when an entry is deleted (see transfer.py).
# The transfer copy that 0.33.5 wrote, under its own domain, when its entry
# was deleted (``transfer.py``).
TRANSFER_STORAGE_KEY: Final = f"{FORMER_DOMAIN}.transfer"
TRANSFER_STORAGE_VERSION: Final = 1
TRANSFER_FORMAT: Final = 1
# In the data of an entry created from a copy, until its first good load: the
# ``source_entry_id`` of the record it recovers.
CONF_TRANSFER_SOURCE: Final = "transfer_source"
# In the data of an entry created from a copy, for good: the ID of the entry
# the copy was taken from. Cards and actions that were configured with that ID
# (``entry_id`` of the card, ``config_entry_id`` of an action) keep working.
CONF_FORMER_ENTRY_ID: Final = "former_entry_id"

BOOTSTRAP_DAYS: Final = 10
# Raised when the models change enough for the history to be imported again
# (2: demand profile, energy reconciliation and stricter cut-off detection;
# 3: imports of 0.6 that ran before the inputs existed learned nothing;
# 4: rest windows ended by a slow draw no longer inflate the heat losses;
# 7: cut-off samples at the cut and the heating peak, 0.14.2, and imports
# with an outlet probe that failed before 0.14.3).
BOOTSTRAP_VERSION: Final = 10
# The import waits this long for the probe and the power after a start.
BOOTSTRAP_INPUT_WAIT: Final = timedelta(minutes=30)
SHORTAGE_WINDOW: Final = timedelta(days=7)

ISSUE_MISSING_INPUTS: Final = "missing_required_inputs"
# How to come from 0.33.x, whose domain was another one.
DOMAIN_CHANGE_URL: Final = (
    "https://github.com/horizonteroot/ha-tankwise/blob/main/docs/domain-change.md"
)
ISSUE_HEATER_SWITCH_OFF: Final = "heater_switch_off"
ISSUE_REGULATOR_LOST: Final = "regulator_lost"
# The heater switch stays open after a cut of TankWise that it does not close.
ISSUE_HEATER_CUT_OPEN: Final = "heater_cut_open"
ISSUE_CONFLICTING_AUTOMATIONS: Final = "conflicting_automations"
# The hot water meter counts much less than the probes show.
ISSUE_FLOW_METER_SUSPECT: Final = "flow_meter_suspect"

# Events
EVENT_PLAN_AT_RISK: Final = f"{DOMAIN}_plan_at_risk"
EVENT_POWER_REQUEST: Final = f"{DOMAIN}_power_request"
EVENT_BOOST_STARTED: Final = f"{DOMAIN}_boost_started"
EVENT_BOOST_FINISHED: Final = f"{DOMAIN}_boost_finished"
EVENT_BOOST_SKIPPED: Final = f"{DOMAIN}_boost_skipped"
EVENT_GUARDIAN: Final = f"{DOMAIN}_guardian"
EVENT_UNUSUAL_DEMAND: Final = f"{DOMAIN}_unusual_demand"
# Unusual demand: today's draws this far above the P90 of the usual day,
# before this local hour.
UNUSUAL_DEMAND_FACTOR: Final = 1.2
UNUSUAL_DEMAND_BEFORE_HOUR: Final = 20

# Services
SERVICE_RESET_LEARNING: Final = "reset_learning"
ATTR_CONFIG_ENTRY_ID: Final = "config_entry_id"
ATTR_PART: Final = "part"
PART_LOSSES: Final = "losses"
PART_DEMAND: Final = "demand"
PART_ALL: Final = "all"
# A new water heater: everything that depends on the tank, not the usage.
PART_TANK: Final = "tank"
RESET_PARTS: Final = (PART_LOSSES, PART_DEMAND, PART_TANK, PART_ALL)
# Optional data of the new water heater (reset_learning with part tank).
ATTR_VOLUME: Final = "volume"
ATTR_RATED_POWER: Final = "rated_power"
ATTR_CUTOFF_TEMPERATURE: Final = "cutoff_temperature"

SERVICE_REPLAN: Final = "replan"
SERVICE_MARK_ATYPICAL_DAY: Final = "mark_atypical_day"
SERVICE_UNMARK_ATYPICAL_DAY: Final = "unmark_atypical_day"
ATTR_DATE: Final = "date"
SERVICE_GET_PLAN: Final = "get_plan"
SERVICE_REIMPORT_HISTORY: Final = "reimport_history"
SERVICE_BOOST: Final = "boost"
SERVICE_CANCEL_BOOST: Final = "cancel_boost"
SERVICE_DISCARD_LAST_CUTOFF_SAMPLE: Final = "discard_last_cutoff_sample"
SERVICE_DISCARD_CUTOFF_SAMPLE: Final = "discard_cutoff_sample"
SERVICE_RESET_USABLE_FACTOR: Final = "reset_usable_factor"
SERVICE_RESET_OUTLET_CALIBRATION: Final = "reset_outlet_calibration"
SERVICE_RESET_CUTOFF_CALIBRATION: Final = "reset_cutoff_calibration"
SERVICE_INVALIDATE_FLOW_DATA: Final = "invalidate_flow_data"
ATTR_START: Final = "start"
ATTR_END: Final = "end"
ATTR_INDEX: Final = "index"
ATTR_VALUE: Final = "value"
ATTR_TEMPERATURE: Final = "temperature"
ATTR_LITERS: Final = "liters"
ATTR_DURATION: Final = "duration"
ATTR_IMMERSION: Final = "immersion"

# Forecast horizon
FORECAST_HOURS: Final = 36

# Planning
REPLAN_DEVIATION: Final = 3.0  # °C between the plan and the tank
SURPLUS_EXPORT_W: Final = 50.0  # exporting above this: heating with surplus

# Target temperature sensor: the lower end of its scale (°C).
TARGET_MINIMUM: Final = 30.0

# The other integration of the coordination protocol (docs/coordination-protocol.md).
PEER_DOMAIN: Final = "solarsplit"
