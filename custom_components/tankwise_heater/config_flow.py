"""Config and options flow for TankWise."""

from __future__ import annotations

from collections.abc import Collection
from datetime import time, timedelta
from typing import Any
from uuid import uuid4

from homeassistant.components.binary_sensor import DOMAIN as BINARY_SENSOR_DOMAIN
from homeassistant.components.input_boolean import DOMAIN as INPUT_BOOLEAN_DOMAIN
from homeassistant.components.input_number import DOMAIN as INPUT_NUMBER_DOMAIN
from homeassistant.components.input_select import DOMAIN as INPUT_SELECT_DOMAIN
from homeassistant.components.number import DOMAIN as NUMBER_DOMAIN
from homeassistant.components.select import DOMAIN as SELECT_DOMAIN
from homeassistant.components.sensor import (
    DOMAIN as SENSOR_DOMAIN,
    SensorDeviceClass,
    SensorStateClass,
)
from homeassistant.components.switch import DOMAIN as SWITCH_DOMAIN
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import (
    ATTR_UNIT_OF_MEASUREMENT,
    CONF_NAME,
    CURRENCY_EURO,
    PERCENTAGE,
    UnitOfEnergy,
    UnitOfPower,
    UnitOfTemperature,
    UnitOfTime,
    UnitOfVolume,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers.selector import (
    BooleanSelector,
    EntitySelector,
    EntitySelectorConfig,
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TimeSelector,
)
from homeassistant.helpers.translation import async_get_translations
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import (
    EnergyConverter,
    PowerConverter,
    TemperatureConverter,
    VolumeConverter,
    VolumeFlowRateConverter,
)
import voluptuous as vol

from .const import (
    ACTUATOR_NONE,
    ACTUATOR_REGULATOR,
    ACTUATOR_SWITCH,
    ACTUATOR_TYPES,
    ADVANCED_PARAMETERS,
    CONF_ACTUATOR_SWITCH,
    CONF_ACTUATOR_TYPE,
    CONF_AMBIENT_SENSOR,
    CONF_AMBIENT_TEMPERATURE,
    CONF_ANTI_LEGIONELLA_AWAY,
    CONF_ANTI_LEGIONELLA_RETURN,
    CONF_APPOINTMENT_MARGIN_AT_GOOD_PRICE,
    CONF_APPOINTMENTS,
    CONF_BILLING_DAY,
    CONF_BOOST_AS_SHORTAGE,
    CONF_COOPERATIVE_MODE,
    CONF_CUTOFF_CALIBRATION_DAYS,
    CONF_CUTOFF_POWER_THRESHOLD,
    CONF_CUTOFF_TEMPERATURE,
    CONF_ENERGY_SENSOR,
    CONF_ENERGY_TERM_FACTOR,
    CONF_EXPORT_POWER_SENSOR,
    CONF_FORMER_ENTRY_ID,
    CONF_GRID_ALLOWANCE,
    CONF_GRID_EXPORT_SENSOR,
    CONF_GRID_IMPORT_SENSOR,
    CONF_GRID_TARGET_ENTITY,
    CONF_GUARDIAN_MINUTES,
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
    CONF_NOTIFY_EVENTS,
    CONF_NOTIFY_PROBE_MINUTES,
    CONF_NOTIFY_PROBE_RESTARTS,
    CONF_NOTIFY_RISK_DEBOUNCE,
    CONF_NOTIFY_TARGETS,
    CONF_OCCUPANCY_ENTITY,
    CONF_OUTLET_PURGE_LITERS,
    CONF_OUTLET_TEMPERATURE_SENSOR,
    CONF_POWER_SENSOR,
    CONF_PRICE_SENSOR,
    CONF_PROBE_BACKUP,
    CONF_PROBE_BACKUP_HOURS,
    CONF_PROBE_POSITION,
    CONF_PROBE_VOLUME_BELOW,
    CONF_PROFILE_DAYS,
    CONF_PROFILE_MODE,
    CONF_RATED_POWER,
    CONF_RECALIBRATION_MAX_COST,
    CONF_REFERENCE_THERMOSTAT_HYSTERESIS,
    CONF_REFERENCE_THERMOSTAT_TEMPERATURE,
    CONF_REGULATOR_ACTIVE_MODES,
    CONF_REGULATOR_MARGIN,
    CONF_REGULATOR_MODE_ENTITY,
    CONF_REGULATOR_OUTPUT_SWITCH,
    CONF_REGULATOR_RESTART_REASON_SENSOR,
    CONF_REGULATOR_SENSOR,
    CONF_REGULATOR_UPTIME_SENSOR,
    CONF_RESCUE,
    CONF_RESCUE_MARGIN_LITERS,
    CONF_RESERVED_SURPLUS_ENTITY,
    CONF_SAFETY_AUTOMATIONS,
    CONF_SAFETY_CUT_ENTITY,
    CONF_SHORTAGE_MIN_LITERS,
    CONF_SHORTAGE_MIN_WH,
    CONF_SOLAR_DEVIATION_MINUTES,
    CONF_SOLAR_DEVIATION_THRESHOLD,
    CONF_SOLAR_FORECAST_ENTRIES,
    CONF_SOLAR_HEATING_AWAY,
    CONF_SOLAR_PRODUCTION_SENSOR,
    CONF_TEMPERATURE_SENSOR,
    CONF_TRANSFER_SOURCE,
    CONF_USABLE_FACTOR_DEFAULT,
    CONF_USEFUL_TEMPERATURE_MARGIN,
    CONF_VOLUME,
    CONF_WATER_REGION,
    CONF_WORKDAY_ENTITY,
    CONFIG_ENTRY_MINOR_VERSION,
    CONFIG_ENTRY_VERSION,
    DEFAULT_ACTUATOR_TYPE,
    DEFAULT_INLET_MAX_AGE,
    DEFAULT_INLET_MIN_DRAW_VOLUME,
    DEFAULT_MAINTENANCE_MARGIN,
    DEFAULT_NAME,
    DEFAULT_PARAMETERS,
    DOMAIN,
    DOMAIN_CHANGE_URL,
    INTEGER_PARAMETERS,
    LEGIONELLA_AWAY_POLICIES,
    MAX_PROBE_BACKUP_HOURS,
    MIN_PROBE_BACKUP_HOURS,
    NOTICES,
    OPTIONAL_INPUT_KEYS,
    PROBE_POSITIONS,
    REGULATOR_INPUT_KEYS,
    SECTION_ADVANCED,
)
from .model.appointments import (
    DAY_HOLIDAY,
    DAY_WORKDAY,
    DEFAULT_LITERS,
    MAX_APPOINTMENTS,
    Appointment,
)
from .model.demand import WEEKDAY_NAMES, DayTypeMode
from .model.planning import Mode
from .model.tank import DEFAULT_REGULATOR_ACTIVE_MODES
from .model.water import PLACEMENT_PIPE, PLACEMENTS, REGIONS
from .solar_forecast import async_forecast_entries
from .transfer import (
    TransferRecord,
    async_load_records,
    former_entries,
    record_created,
    record_entry,
    record_mode,
    record_unique_id,
)

ENERGY_STATE_CLASSES = (SensorStateClass.TOTAL_INCREASING, SensorStateClass.TOTAL)
# A cumulative volume; pulse counters often publish it without a state class.
VOLUME_STATE_CLASSES = (
    SensorStateClass.TOTAL_INCREASING,
    SensorStateClass.TOTAL,
    None,
)
VOLUME_DEVICE_CLASSES = [
    SensorDeviceClass.WATER,
    SensorDeviceClass.VOLUME,
    SensorDeviceClass.VOLUME_STORAGE,
]

# A regulator output is a percentage; some integrations publish it unitless.
REGULATOR_UNITS: tuple[str | None, ...] = (PERCENTAGE, None)

ON_OFF_DOMAINS = [SWITCH_DOMAIN, INPUT_BOOLEAN_DOMAIN]
# A script is on while it runs (e.g. the one that updates the ESPHome devices).
MAINTENANCE_DOMAINS = [
    "script",
    INPUT_BOOLEAN_DOMAIN,
    BINARY_SENSOR_DOMAIN,
    SWITCH_DOMAIN,
]
STATE_DOMAINS = [INPUT_BOOLEAN_DOMAIN, SWITCH_DOMAIN, BINARY_SENSOR_DOMAIN]

# Notification targets: notify entities, and notify actions other than the
# ones that act on those entities.
NOTIFY_DOMAIN = "notify"
NOTIFY_ENTITY_ACTIONS = ("send_message",)

# State attribute with the state class of a sensor. Kept as a plain string:
# the constant of the sensor platform is deprecated, and the enum that
# replaces it does not exist in the oldest Home Assistant supported.
ATTR_STATE_CLASS = "state_class"

# Field of the step that chooses one of several copies of the former domain.
CONF_COPY = "copy"
# Modes in which TankWise plans and shows, but controls nothing.
PASSIVE_MODES = (Mode.SHADOW.value, Mode.OFF.value)

ERROR_ENTITY_NOT_FOUND = "entity_not_found"
ERROR_INVALID_UNIT = "invalid_unit"
ERROR_INVALID_STATE_CLASS = "invalid_state_class"
ERROR_NOT_NUMERIC = "not_numeric"
# The actuator type chosen needs this entity.
ERROR_REQUIRED_FOR_REGULATOR = "required_for_regulator"
ERROR_REQUIRED_FOR_SWITCH = "required_for_switch"
ERROR_REQUIRED_FOR_PIPE = "required_for_pipe"
# A regulator needs the entities of "Reconfigure" first.
ERROR_REGULATOR_INPUTS_MISSING = "regulator_inputs_missing"

CONF_APPOINTMENT = "appointment"
CONF_APPOINTMENT_NAME = "name"
CONF_APPOINTMENT_TIME = "time"
CONF_APPOINTMENT_DAYS = "days"
CONF_APPOINTMENT_LITERS = "liters"
CONF_APPOINTMENT_ENABLED = "enabled"
CONF_APPOINTMENT_DURATION = "duration"


def _sensor_selector(device_class: SensorDeviceClass | None = None) -> EntitySelector:
    if device_class is None:
        return EntitySelector(EntitySelectorConfig(domain=SENSOR_DOMAIN))
    return EntitySelector(
        EntitySelectorConfig(domain=SENSOR_DOMAIN, device_class=device_class)
    )


def _entity_selector(domains: list[str]) -> EntitySelector:
    return EntitySelector(EntitySelectorConfig(domain=domains))


def _number_selector(
    minimum: float, maximum: float, step: float, unit: str
) -> NumberSelector:
    return NumberSelector(
        NumberSelectorConfig(
            min=minimum,
            max=maximum,
            step=step,
            unit_of_measurement=unit,
            mode=NumberSelectorMode.BOX,
        )
    )


REQUIRED_INPUTS_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_TEMPERATURE_SENSOR): _sensor_selector(
            SensorDeviceClass.TEMPERATURE
        ),
        vol.Required(CONF_POWER_SENSOR): _sensor_selector(SensorDeviceClass.POWER),
        # Required with a regulator, checked by the flow: an on/off actuator
        # has no manual mode, and may have no separate power switch.
        vol.Optional(CONF_HEATER_SWITCH): _entity_selector(ON_OFF_DOMAINS),
        vol.Optional(CONF_MANUAL_MODE_SWITCH): _entity_selector(ON_OFF_DOMAINS),
        vol.Required(CONF_PRICE_SENSOR): _sensor_selector(),
    }
)

ACTUATOR_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_ACTUATOR_TYPE, default=DEFAULT_ACTUATOR_TYPE): SelectSelector(
            SelectSelectorConfig(
                options=list(ACTUATOR_TYPES),
                translation_key=CONF_ACTUATOR_TYPE,
                mode=SelectSelectorMode.LIST,
            )
        ),
        vol.Optional(CONF_ACTUATOR_SWITCH): _entity_selector(ON_OFF_DOMAINS),
    }
)

USER_SCHEMA = (
    vol.Schema({vol.Required(CONF_NAME, default=DEFAULT_NAME): TextSelector()})
    .extend(REQUIRED_INPUTS_SCHEMA.schema)
    .extend(ACTUATOR_SCHEMA.schema)
)

OPTIONAL_INPUTS_SCHEMA = vol.Schema(
    {
        vol.Optional(CONF_ENERGY_SENSOR): _sensor_selector(SensorDeviceClass.ENERGY),
        vol.Optional(CONF_REGULATOR_SENSOR): _entity_selector(
            [SENSOR_DOMAIN, NUMBER_DOMAIN, INPUT_NUMBER_DOMAIN]
        ),
        vol.Optional(CONF_MASTER_ENTITY): _entity_selector(STATE_DOMAINS),
        vol.Optional(CONF_OCCUPANCY_ENTITY): _entity_selector(STATE_DOMAINS),
        vol.Optional(CONF_INJECTION_PRICE_SENSOR): _sensor_selector(),
        vol.Optional(CONF_GRID_IMPORT_SENSOR): _sensor_selector(
            SensorDeviceClass.ENERGY
        ),
        vol.Optional(CONF_GRID_EXPORT_SENSOR): _sensor_selector(
            SensorDeviceClass.ENERGY
        ),
        vol.Optional(CONF_EXPORT_POWER_SENSOR): _sensor_selector(
            SensorDeviceClass.POWER
        ),
        vol.Optional(CONF_SOLAR_PRODUCTION_SENSOR): _sensor_selector(
            SensorDeviceClass.POWER
        ),
        vol.Optional(CONF_RESERVED_SURPLUS_ENTITY): _sensor_selector(
            SensorDeviceClass.POWER
        ),
        vol.Optional(CONF_AMBIENT_SENSOR): _sensor_selector(
            SensorDeviceClass.TEMPERATURE
        ),
        vol.Optional(CONF_WORKDAY_ENTITY): EntitySelector(
            EntitySelectorConfig(domain=BINARY_SENSOR_DOMAIN, integration="workday")
        ),
        vol.Optional(CONF_REGULATOR_OUTPUT_SWITCH): _entity_selector(
            [SWITCH_DOMAIN, INPUT_BOOLEAN_DOMAIN]
        ),
        vol.Optional(CONF_GRID_TARGET_ENTITY): _entity_selector(
            [NUMBER_DOMAIN, INPUT_NUMBER_DOMAIN]
        ),
        vol.Optional(CONF_REGULATOR_MODE_ENTITY): _entity_selector(
            [SELECT_DOMAIN, INPUT_SELECT_DOMAIN]
        ),
        vol.Optional(CONF_REGULATOR_ACTIVE_MODES): SelectSelector(
            SelectSelectorConfig(
                options=list(DEFAULT_REGULATOR_ACTIVE_MODES),
                multiple=True,
                custom_value=True,
                mode=SelectSelectorMode.DROPDOWN,
            )
        ),
        vol.Optional(CONF_REGULATOR_UPTIME_SENSOR): _sensor_selector(),
        vol.Optional(CONF_REGULATOR_RESTART_REASON_SENSOR): _sensor_selector(),
        vol.Optional(CONF_HOT_WATER_VOLUME_SENSOR): EntitySelector(
            EntitySelectorConfig(
                domain=SENSOR_DOMAIN, device_class=VOLUME_DEVICE_CLASSES
            )
        ),
        vol.Optional(CONF_HOT_WATER_FLOW_SENSOR): _sensor_selector(),
        vol.Optional(CONF_OUTLET_TEMPERATURE_SENSOR): _sensor_selector(
            SensorDeviceClass.TEMPERATURE
        ),
        vol.Optional(CONF_MAINS_TEMPERATURE_SENSOR): _sensor_selector(
            SensorDeviceClass.TEMPERATURE
        ),
        vol.Optional(CONF_MAINS_SENSOR_PLACEMENT): SelectSelector(
            SelectSelectorConfig(
                options=list(PLACEMENTS),
                translation_key=CONF_MAINS_SENSOR_PLACEMENT,
                mode=SelectSelectorMode.LIST,
            )
        ),
        vol.Optional(
            CONF_INLET_MIN_DRAW_VOLUME, default=DEFAULT_INLET_MIN_DRAW_VOLUME
        ): _number_selector(1, 50, 0.5, UnitOfVolume.LITERS),
        vol.Optional(
            CONF_INLET_MAX_AGE, default=DEFAULT_INLET_MAX_AGE
        ): _number_selector(1, 60, 1, UnitOfTime.DAYS),
        vol.Optional(CONF_MAINTENANCE_ENTITY): _entity_selector(MAINTENANCE_DOMAINS),
        vol.Optional(
            CONF_MAINTENANCE_MARGIN, default=DEFAULT_MAINTENANCE_MARGIN
        ): _number_selector(0, 120, 1, UnitOfTime.MINUTES),
    }
)


async def _optional_inputs_schema(hass: HomeAssistant) -> vol.Schema:
    """Optional inputs, with the config entries that give a solar forecast."""
    entries = await async_forecast_entries(hass)
    if not entries:
        return OPTIONAL_INPUTS_SCHEMA
    return OPTIONAL_INPUTS_SCHEMA.extend(
        {
            vol.Optional(CONF_SOLAR_FORECAST_ENTRIES): SelectSelector(
                SelectSelectorConfig(
                    options=[
                        SelectOptionDict(value=entry_id, label=label)
                        for entry_id, label in entries
                    ],
                    multiple=True,
                    mode=SelectSelectorMode.LIST,
                )
            )
        }
    )


WATER_REGION_SELECTOR = SelectSelector(
    SelectSelectorConfig(
        options=list(REGIONS),
        translation_key=CONF_WATER_REGION,
        mode=SelectSelectorMode.DROPDOWN,
    )
)

# The region has no default: the user chooses it when setting TankWise up.
REGION_SCHEMA = vol.Schema({vol.Required(CONF_WATER_REGION): WATER_REGION_SELECTOR})

PARAMETERS_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_VOLUME): _number_selector(10, 500, 1, UnitOfVolume.LITERS),
        vol.Required(CONF_WATER_REGION): WATER_REGION_SELECTOR,
        vol.Required(CONF_PROBE_POSITION): SelectSelector(
            SelectSelectorConfig(
                options=list(PROBE_POSITIONS),
                translation_key=CONF_PROBE_POSITION,
                mode=SelectSelectorMode.LIST,
            )
        ),
        vol.Required(CONF_RESCUE): BooleanSelector(),
        vol.Required(CONF_BOOST_AS_SHORTAGE): BooleanSelector(),
        vol.Required(CONF_COOPERATIVE_MODE): BooleanSelector(),
        vol.Optional(CONF_SAFETY_AUTOMATIONS): EntitySelector(
            EntitySelectorConfig(domain="automation", multiple=True)
        ),
        # Home away: the occupancy entity is off, or the mode is holiday.
        vol.Required(CONF_ANTI_LEGIONELLA_AWAY): SelectSelector(
            SelectSelectorConfig(
                options=list(LEGIONELLA_AWAY_POLICIES),
                translation_key=CONF_ANTI_LEGIONELLA_AWAY,
                mode=SelectSelectorMode.LIST,
            )
        ),
        vol.Required(CONF_ANTI_LEGIONELLA_RETURN): BooleanSelector(),
        vol.Required(CONF_SOLAR_HEATING_AWAY): BooleanSelector(),
        vol.Required(CONF_GRID_ALLOWANCE): BooleanSelector(),
        vol.Required(CONF_APPOINTMENT_MARGIN_AT_GOOD_PRICE): BooleanSelector(),
        vol.Required(CONF_RECALIBRATION_MAX_COST): _number_selector(
            0, 2, 0.05, CURRENCY_EURO
        ),
        vol.Required(CONF_GUARDIAN_MINUTES): _number_selector(
            0, 180, 5, UnitOfTime.MINUTES
        ),
        vol.Optional(CONF_NOTIFY_EVENTS): SelectSelector(
            SelectSelectorConfig(
                options=list(NOTICES),
                translation_key=CONF_NOTIFY_EVENTS,
                multiple=True,
                mode=SelectSelectorMode.LIST,
            )
        ),
        # The notification targets go here (see _parameters_schema).
        vol.Required(CONF_NOTIFY_RISK_DEBOUNCE): _number_selector(
            0, 120, 1, UnitOfTime.MINUTES
        ),
        vol.Required(CONF_NOTIFY_PROBE_MINUTES): _number_selector(
            1, 120, 1, UnitOfTime.MINUTES
        ),
        vol.Required(CONF_NOTIFY_PROBE_RESTARTS): NumberSelector(
            NumberSelectorConfig(min=0, max=50, step=1, mode=NumberSelectorMode.BOX)
        ),
        # Backup without the tank probe: off by default.
        vol.Required(CONF_PROBE_BACKUP): BooleanSelector(),
        vol.Required(CONF_PROBE_BACKUP_HOURS): _number_selector(
            MIN_PROBE_BACKUP_HOURS, MAX_PROBE_BACKUP_HOURS, 1, UnitOfTime.HOURS
        ),
        vol.Required(SECTION_ADVANCED): section(
            vol.Schema(
                {
                    vol.Required(CONF_RATED_POWER): _number_selector(
                        100, 6000, 10, UnitOfPower.WATT
                    ),
                    vol.Required(CONF_AMBIENT_TEMPERATURE): _number_selector(
                        0, 40, 0.5, UnitOfTemperature.CELSIUS
                    ),
                    vol.Required(CONF_CUTOFF_TEMPERATURE): _number_selector(
                        35, 85, 0.5, UnitOfTemperature.CELSIUS
                    ),
                    vol.Required(CONF_CUTOFF_POWER_THRESHOLD): _number_selector(
                        0, 500, 1, UnitOfPower.WATT
                    ),
                    vol.Required(CONF_PROFILE_MODE): SelectSelector(
                        SelectSelectorConfig(
                            options=[mode.value for mode in DayTypeMode],
                            translation_key=CONF_PROFILE_MODE,
                            mode=SelectSelectorMode.DROPDOWN,
                        )
                    ),
                    vol.Required(CONF_PROFILE_DAYS): _number_selector(4, 60, 1, "d"),
                    vol.Required(CONF_REGULATOR_MARGIN): _number_selector(
                        1, 30, 1, UnitOfTime.MINUTES
                    ),
                    vol.Optional(CONF_SAFETY_CUT_ENTITY): EntitySelector(
                        EntitySelectorConfig(
                            domain=["binary_sensor", "input_boolean", "switch"]
                        )
                    ),
                    vol.Required(CONF_CUTOFF_CALIBRATION_DAYS): _number_selector(
                        0, 60, 1, "d"
                    ),
                    vol.Required(CONF_PROBE_VOLUME_BELOW): _number_selector(
                        0, 90, 5, PERCENTAGE
                    ),
                    vol.Required(CONF_USEFUL_TEMPERATURE_MARGIN): _number_selector(
                        0, 10, 0.5, UnitOfTemperature.CELSIUS
                    ),
                    vol.Required(CONF_RESCUE_MARGIN_LITERS): _number_selector(
                        0, 30, 1, UnitOfVolume.LITERS
                    ),
                    vol.Required(CONF_BILLING_DAY): NumberSelector(
                        NumberSelectorConfig(
                            min=1, max=28, step=1, mode=NumberSelectorMode.BOX
                        )
                    ),
                    vol.Required(CONF_ENERGY_TERM_FACTOR): NumberSelector(
                        NumberSelectorConfig(
                            min=0.1, max=2.0, step=0.01, mode=NumberSelectorMode.BOX
                        )
                    ),
                    vol.Required(CONF_USABLE_FACTOR_DEFAULT): NumberSelector(
                        NumberSelectorConfig(
                            min=0.5, max=1.0, step=0.01, mode=NumberSelectorMode.BOX
                        )
                    ),
                    vol.Required(CONF_OUTLET_PURGE_LITERS): _number_selector(
                        0, 10, 0.1, UnitOfVolume.LITERS
                    ),
                    vol.Required(CONF_SHORTAGE_MIN_LITERS): _number_selector(
                        0, 20, 0.5, UnitOfVolume.LITERS
                    ),
                    vol.Required(CONF_SHORTAGE_MIN_WH): _number_selector(
                        0, 500, 10, UnitOfEnergy.WATT_HOUR
                    ),
                    vol.Required(CONF_MODEL_ERROR_MIN_LITERS): _number_selector(
                        0, 30, 0.5, UnitOfVolume.LITERS
                    ),
                    vol.Required(CONF_SOLAR_DEVIATION_THRESHOLD): _number_selector(
                        0, 100, 5, PERCENTAGE
                    ),
                    vol.Required(CONF_SOLAR_DEVIATION_MINUTES): _number_selector(
                        5, 120, 5, UnitOfTime.MINUTES
                    ),
                    vol.Required(CONF_GUESTS_LITERS_PER_PERSON): _number_selector(
                        5, 150, 5, UnitOfVolume.LITERS
                    ),
                    vol.Required(
                        CONF_REFERENCE_THERMOSTAT_TEMPERATURE
                    ): _number_selector(40, 80, 1, UnitOfTemperature.CELSIUS),
                    vol.Required(
                        CONF_REFERENCE_THERMOSTAT_HYSTERESIS
                    ): _number_selector(1, 20, 0.5, UnitOfTemperature.CELSIUS),
                }
            ),
            {"collapsed": True},
        ),
    }
)


def _appointment_schema(with_workday: bool) -> vol.Schema:
    days = [*WEEKDAY_NAMES, *((DAY_WORKDAY, DAY_HOLIDAY) if with_workday else ())]
    return vol.Schema(
        {
            vol.Required(CONF_APPOINTMENT_NAME): TextSelector(),
            vol.Required(CONF_APPOINTMENT_TIME): TimeSelector(),
            vol.Required(CONF_APPOINTMENT_DAYS): SelectSelector(
                SelectSelectorConfig(
                    options=days,
                    multiple=True,
                    translation_key=CONF_APPOINTMENT_DAYS,
                    mode=SelectSelectorMode.LIST,
                )
            ),
            vol.Required(CONF_APPOINTMENT_DURATION): _number_selector(
                15, 720, 15, UnitOfTime.MINUTES
            ),
            vol.Required(CONF_APPOINTMENT_LITERS): _number_selector(
                0, 300, 5, UnitOfVolume.LITERS
            ),
            vol.Required(CONF_APPOINTMENT_ENABLED): BooleanSelector(),
        }
    )


def _validate_measurement(
    hass: HomeAssistant,
    entity_id: str,
    valid_units: Collection[str | None],
    state_classes: Collection[str] | None = None,
) -> str | None:
    """Return an error key if the entity is not a usable measurement."""
    state = hass.states.get(entity_id)
    if state is None:
        return ERROR_ENTITY_NOT_FOUND
    if state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) not in valid_units:
        return ERROR_INVALID_UNIT
    if (
        state_classes is not None
        and state.attributes.get(ATTR_STATE_CLASS) not in state_classes
    ):
        return ERROR_INVALID_STATE_CLASS
    return None


def _validate_exists(hass: HomeAssistant, entity_id: str) -> str | None:
    if hass.states.get(entity_id) is None:
        return ERROR_ENTITY_NOT_FOUND
    return None


def _validate_numeric(hass: HomeAssistant, entity_id: str) -> str | None:
    """A price may be unavailable for a moment, but never non-numeric."""
    state = hass.states.get(entity_id)
    if state is None:
        return ERROR_ENTITY_NOT_FOUND
    if state.state in ("unavailable", "unknown"):
        return None
    try:
        float(state.state)
    except ValueError:
        return ERROR_NOT_NUMERIC
    return None


def _validate_required_inputs(
    hass: HomeAssistant,
    user_input: dict[str, Any],
    actuator_type: str = DEFAULT_ACTUATOR_TYPE,
) -> dict[str, str]:
    """Validate the required inputs of an actuator type.

    A regulator needs its manual mode and the power switch of the water
    heater. The other types do not: the power switch is checked if given.
    """
    errors: dict[str, str] = {}
    checks = {
        CONF_TEMPERATURE_SENSOR: _validate_measurement(
            hass, user_input[CONF_TEMPERATURE_SENSOR], TemperatureConverter.VALID_UNITS
        ),
        CONF_POWER_SENSOR: _validate_measurement(
            hass, user_input[CONF_POWER_SENSOR], PowerConverter.VALID_UNITS
        ),
        CONF_PRICE_SENSOR: _validate_numeric(hass, user_input[CONF_PRICE_SENSOR]),
    }
    for key in REGULATOR_INPUT_KEYS:
        if entity_id := user_input.get(key):
            checks[key] = _validate_exists(hass, entity_id)
        elif actuator_type == ACTUATOR_REGULATOR:
            checks[key] = ERROR_REQUIRED_FOR_REGULATOR
    for key, error in checks.items():
        if error:
            errors[key] = error
    return errors


def _validate_actuator(
    hass: HomeAssistant, user_input: dict[str, Any]
) -> dict[str, str]:
    """Validate the switch of an on/off actuator."""
    if user_input.get(CONF_ACTUATOR_TYPE) != ACTUATOR_SWITCH:
        return {}
    if not (entity_id := user_input.get(CONF_ACTUATOR_SWITCH)):
        return {CONF_ACTUATOR_SWITCH: ERROR_REQUIRED_FOR_SWITCH}
    if error := _validate_exists(hass, entity_id):
        return {CONF_ACTUATOR_SWITCH: error}
    return {}


def _actuator_options(user_input: dict[str, Any]) -> dict[str, Any]:
    """The actuator options to store: the type, and the switch of an on/off one."""
    kind = user_input.get(CONF_ACTUATOR_TYPE) or DEFAULT_ACTUATOR_TYPE
    options: dict[str, Any] = {CONF_ACTUATOR_TYPE: kind}
    if kind == ACTUATOR_SWITCH:
        options[CONF_ACTUATOR_SWITCH] = user_input[CONF_ACTUATOR_SWITCH]
    return options


def _required_data(user_input: dict[str, Any], actuator_type: str) -> dict[str, Any]:
    """The required inputs to store (config entry data) for an actuator type.

    The manual mode belongs to a regulator only. A cleared entity is stored
    as None, so an update of the entry forgets the one it had.
    """
    data = {
        key: value
        for key, value in user_input.items()
        if key not in (CONF_ACTUATOR_TYPE, CONF_ACTUATOR_SWITCH)
    }
    for key in REGULATOR_INPUT_KEYS:
        data[key] = user_input.get(key) or None
    if actuator_type != ACTUATOR_REGULATOR:
        data[CONF_MANUAL_MODE_SWITCH] = None
    if actuator_type == ACTUATOR_NONE:
        data[CONF_HEATER_SWITCH] = None
    return data


def _validate_optional_inputs(
    hass: HomeAssistant, user_input: dict[str, Any]
) -> dict[str, str]:
    """Validate units and state classes of the optional inputs."""
    measurement_checks: dict[
        str, tuple[Collection[str | None], Collection[str] | None]
    ] = {
        CONF_ENERGY_SENSOR: (EnergyConverter.VALID_UNITS, ENERGY_STATE_CLASSES),
        CONF_GRID_IMPORT_SENSOR: (EnergyConverter.VALID_UNITS, ENERGY_STATE_CLASSES),
        CONF_GRID_EXPORT_SENSOR: (EnergyConverter.VALID_UNITS, ENERGY_STATE_CLASSES),
        CONF_EXPORT_POWER_SENSOR: (PowerConverter.VALID_UNITS, None),
        CONF_SOLAR_PRODUCTION_SENSOR: (PowerConverter.VALID_UNITS, None),
        CONF_AMBIENT_SENSOR: (TemperatureConverter.VALID_UNITS, None),
        CONF_REGULATOR_SENSOR: (REGULATOR_UNITS, None),
        CONF_HOT_WATER_VOLUME_SENSOR: (
            VolumeConverter.VALID_UNITS,
            VOLUME_STATE_CLASSES,
        ),
        CONF_HOT_WATER_FLOW_SENSOR: (VolumeFlowRateConverter.VALID_UNITS, None),
        CONF_OUTLET_TEMPERATURE_SENSOR: (TemperatureConverter.VALID_UNITS, None),
        CONF_MAINS_TEMPERATURE_SENSOR: (TemperatureConverter.VALID_UNITS, None),
    }
    errors: dict[str, str] = {}
    for key, (units, state_classes) in measurement_checks.items():
        if (entity_id := user_input.get(key)) and (
            error := _validate_measurement(hass, entity_id, units, state_classes)
        ):
            errors[key] = error
    for key in (CONF_INJECTION_PRICE_SENSOR,):
        if (entity_id := user_input.get(key)) and (
            error := _validate_numeric(hass, entity_id)
        ):
            errors[key] = error
    for key in (
        CONF_MASTER_ENTITY,
        CONF_OCCUPANCY_ENTITY,
        CONF_WORKDAY_ENTITY,
        CONF_REGULATOR_OUTPUT_SWITCH,
        CONF_GRID_TARGET_ENTITY,
        CONF_REGULATOR_MODE_ENTITY,
        CONF_REGULATOR_UPTIME_SENSOR,
        CONF_REGULATOR_RESTART_REASON_SENSOR,
        CONF_RESERVED_SURPLUS_ENTITY,
    ):
        if (entity_id := user_input.get(key)) and (
            error := _validate_exists(hass, entity_id)
        ):
            errors[key] = error
    # On the inlet pipe the sensor counts only during the draws, which are
    # seen with the flow rate of the hot water meter.
    if (
        user_input.get(CONF_MAINS_TEMPERATURE_SENSOR)
        and user_input.get(CONF_MAINS_SENSOR_PLACEMENT) == PLACEMENT_PIPE
        and not user_input.get(CONF_HOT_WATER_FLOW_SENSOR)
    ):
        errors[CONF_HOT_WATER_FLOW_SENSOR] = ERROR_REQUIRED_FOR_PIPE
    return errors


def _clean_optional_inputs(user_input: dict[str, Any]) -> dict[str, Any]:
    """Keep only the optional inputs actually selected."""
    cleaned = {
        key: user_input[key] for key in OPTIONAL_INPUT_KEYS if user_input.get(key)
    }
    # The margin is stored only when it is not the default (0 included).
    margin = user_input.get(CONF_MAINTENANCE_MARGIN)
    if margin is None or int(margin) == DEFAULT_MAINTENANCE_MARGIN:
        cleaned.pop(CONF_MAINTENANCE_MARGIN, None)
    else:
        cleaned[CONF_MAINTENANCE_MARGIN] = int(margin)
    # Likewise for the inlet pipe settings: stored only when changed.
    volume = user_input.get(CONF_INLET_MIN_DRAW_VOLUME)
    if volume is None or float(volume) == DEFAULT_INLET_MIN_DRAW_VOLUME:
        cleaned.pop(CONF_INLET_MIN_DRAW_VOLUME, None)
    else:
        cleaned[CONF_INLET_MIN_DRAW_VOLUME] = float(volume)
    age = user_input.get(CONF_INLET_MAX_AGE)
    if age is None or int(age) == DEFAULT_INLET_MAX_AGE:
        cleaned.pop(CONF_INLET_MAX_AGE, None)
    else:
        cleaned[CONF_INLET_MAX_AGE] = int(age)
    return cleaned


def _notify_targets(hass: HomeAssistant) -> list[str]:
    """Return the notify entities and the notify actions of this system."""
    entities = sorted(hass.states.async_entity_ids(NOTIFY_DOMAIN))
    actions = sorted(
        f"{NOTIFY_DOMAIN}.{name}"
        for name in hass.services.async_services_for_domain(NOTIFY_DOMAIN)
        if name not in NOTIFY_ENTITY_ACTIONS
    )
    return [*entities, *(action for action in actions if action not in entities)]


def _parameters_schema(hass: HomeAssistant, chosen: list[str]) -> vol.Schema:
    """Return the parameters form, with the notification targets on offer.

    The targets are the notify entities and notify actions that exist now,
    plus the ones already chosen; any other can be typed.
    """
    targets = _notify_targets(hass)
    targets += [target for target in chosen if target not in targets]
    fields: dict[Any, Any] = {}
    for key, value in PARAMETERS_SCHEMA.schema.items():
        if key == CONF_NOTIFY_RISK_DEBOUNCE:
            fields[vol.Optional(CONF_NOTIFY_TARGETS)] = SelectSelector(
                SelectSelectorConfig(
                    options=targets,
                    multiple=True,
                    custom_value=True,
                    mode=SelectSelectorMode.DROPDOWN,
                )
            )
        fields[key] = value
    return vol.Schema(fields)


def _clean_parameters(user_input: dict[str, Any]) -> dict[str, Any]:
    """Normalise parameter types coming from number selectors."""
    parameters = dict(user_input)
    for key in INTEGER_PARAMETERS:
        parameters[key] = int(parameters[key])
    return parameters


class TankWiseConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the TankWise config flow."""

    VERSION = CONFIG_ENTRY_VERSION
    MINOR_VERSION = CONFIG_ENTRY_MINOR_VERSION

    def __init__(self) -> None:
        """Initialise the flow."""
        self._data: dict[str, Any] = {}
        self._actuator: dict[str, Any] = {}
        self._region: str | None = None
        # Copies left by the former domain that can be recovered, and the one
        # chosen, with its data and options migrated to this version.
        self._records: list[TransferRecord] = []
        self._record: TransferRecord | None = None
        self._recovered_data: dict[str, Any] = {}
        self._recovered_options: dict[str, Any] = {}
        self._from_scratch = False

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> TankWiseOptionsFlow:
        """Return the options flow handler."""
        return TankWiseOptionsFlow()

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Offer the copy of the former domain, or select the required inputs."""
        if user_input is None and not self._from_scratch:
            # Two controllers on one water heater cannot live together.
            if former_entries(self.hass):
                return self.async_abort(
                    reason="former_entry",
                    description_placeholders={"url": DOMAIN_CHANGE_URL},
                )
            configured = {entry.unique_id for entry in self._async_current_entries()}
            self._records = [
                record
                for record in await async_load_records(self.hass)
                if record_unique_id(record) not in configured
            ]
            if self._records:
                return await self.async_step_recover()
        errors: dict[str, str] = {}
        if user_input is not None:
            await self.async_set_unique_id(user_input[CONF_TEMPERATURE_SENSOR])
            self._abort_if_unique_id_configured()
            kind = user_input.get(CONF_ACTUATOR_TYPE) or DEFAULT_ACTUATOR_TYPE
            errors = _validate_required_inputs(self.hass, user_input, kind)
            errors.update(_validate_actuator(self.hass, user_input))
            if not errors:
                self._data = _required_data(user_input, kind)
                self._actuator = _actuator_options(user_input)
                return await self.async_step_region()

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(USER_SCHEMA, user_input),
            errors=errors,
        )

    async def async_step_recover(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Recover the data of the former domain, or start from scratch."""
        return self.async_show_menu(
            step_id="recover",
            menu_options=["recover_copy", "scratch"],
            description_placeholders={
                "copies": "\n".join(
                    f"- {self._copy_label(record)}" for record in self._records
                )
            },
        )

    def _copy_label(self, record: TransferRecord) -> str:
        """Name and date of a copy, in the time zone of Home Assistant."""
        created = record_created(record)
        if created is None:
            return str(record["entry"]["title"])
        local = dt_util.as_local(created)
        return f"{record['entry']['title']} ({local:%Y-%m-%d %H:%M})"

    async def async_step_recover_copy(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose the copy (with several), and check that its inputs exist."""
        if len(self._records) > 1 and user_input is None:
            return self.async_show_form(
                step_id="recover_copy",
                data_schema=vol.Schema(
                    {
                        vol.Required(CONF_COPY): SelectSelector(
                            SelectSelectorConfig(
                                options=[
                                    SelectOptionDict(
                                        value=str(index),
                                        label=self._copy_label(record),
                                    )
                                    for index, record in enumerate(self._records)
                                ],
                                mode=SelectSelectorMode.LIST,
                            )
                        )
                    }
                ),
            )
        index = int(user_input[CONF_COPY]) if user_input else 0
        self._record = self._records[index]
        self._recovered_data, self._recovered_options = record_entry(self._record)
        await self.async_set_unique_id(record_unique_id(self._record))
        self._abort_if_unique_id_configured()
        if self._recovered_input_errors(self._recovered_data):
            return await self.async_step_recover_inputs()
        return await self._async_step_recover_confirm()

    def _recovered_input_errors(self, data: dict[str, Any]) -> dict[str, str]:
        """Errors of the required inputs of the copy (an entity that is gone)."""
        kind = self._recovered_options.get(CONF_ACTUATOR_TYPE) or DEFAULT_ACTUATOR_TYPE
        missing = {
            key: ERROR_ENTITY_NOT_FOUND
            for key in (CONF_TEMPERATURE_SENSOR, CONF_POWER_SENSOR, CONF_PRICE_SENSOR)
            if not data.get(key)
        }
        if missing:
            return missing
        return _validate_required_inputs(self.hass, data, kind)

    async def async_step_recover_inputs(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """A required entity of the copy is gone: choose the inputs again."""
        kind = self._recovered_options.get(CONF_ACTUATOR_TYPE) or DEFAULT_ACTUATOR_TYPE
        if user_input is not None:
            errors = _validate_required_inputs(self.hass, user_input, kind)
            if not errors:
                await self.async_set_unique_id(user_input[CONF_TEMPERATURE_SENSOR])
                self._abort_if_unique_id_configured()
                self._recovered_data = {
                    **self._recovered_data,
                    **_required_data(user_input, kind),
                }
                return await self._async_step_recover_confirm()
            values = user_input
        else:
            errors = self._recovered_input_errors(self._recovered_data)
            values = {
                key: value
                for key, value in self._recovered_data.items()
                if value and key not in errors
            }
        return self.async_show_form(
            step_id="recover_inputs",
            data_schema=self.add_suggested_values_to_schema(
                REQUIRED_INPUTS_SCHEMA, values
            ),
            errors=errors,
        )

    async def _async_step_recover_confirm(self) -> ConfigFlowResult:
        """Go to the last step: the one of a mode that acts, or of one that does not."""
        if record_mode(self._record or {}) in PASSIVE_MODES:
            return await self.async_step_recover_confirm_passive()
        return await self.async_step_recover_confirm()

    async def _async_confirm(
        self, step_id: str, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        record = self._record
        assert record is not None
        if user_input is not None:
            return self.async_create_entry(
                title=record["entry"]["title"],
                data={
                    **self._recovered_data,
                    CONF_TRANSFER_SOURCE: record["source_entry_id"],
                    CONF_FORMER_ENTRY_ID: record["source_entry_id"],
                },
                options=self._recovered_options,
            )
        mode = record_mode(record) or Mode.SHADOW.value
        names = await async_get_translations(
            self.hass, self.hass.config.language, "entity", {DOMAIN}
        )
        return self.async_show_form(
            step_id=step_id,
            data_schema=vol.Schema({}),
            description_placeholders={
                "name": record["entry"]["title"],
                "copy": self._copy_label(record),
                "mode": names.get(
                    f"component.{DOMAIN}.entity.select.mode.state.{mode}", mode
                ),
            },
        )

    async def async_step_recover_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Last step of a recovery into a mode that controls the water heater."""
        return await self._async_confirm("recover_confirm", user_input)

    async def async_step_recover_confirm_passive(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Last step of a recovery into Shadow or Off: TankWise will not act."""
        return await self._async_confirm("recover_confirm_passive", user_input)

    async def async_step_scratch(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Set up a new water heater instead of recovering a copy.

        The copy is left where it is: it is offered again the next time
        TankWise is added.
        """
        self._from_scratch = True
        return await self.async_step_user()

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the required inputs of an existing entry."""
        entry = self._get_reconfigure_entry()
        kind = entry.options.get(CONF_ACTUATOR_TYPE) or DEFAULT_ACTUATOR_TYPE
        errors: dict[str, str] = {}
        if user_input is not None:
            new_unique_id = user_input[CONF_TEMPERATURE_SENSOR]
            if new_unique_id != entry.unique_id:
                await self.async_set_unique_id(new_unique_id)
                self._abort_if_unique_id_configured()
            errors = _validate_required_inputs(self.hass, user_input, kind)
            if not errors:
                return self.async_update_reload_and_abort(
                    entry,
                    unique_id=new_unique_id,
                    data_updates=_required_data(user_input, kind),
                )

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                REQUIRED_INPUTS_SCHEMA,
                user_input if user_input is not None else entry.data,
            ),
            errors=errors,
        )

    async def async_step_region(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose the mains water region (no default)."""
        if user_input is not None:
            self._region = user_input[CONF_WATER_REGION]
            return await self.async_step_inputs()
        return self.async_show_form(step_id="region", data_schema=REGION_SCHEMA)

    async def async_step_inputs(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Select the recommended and optional inputs."""
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = _validate_optional_inputs(self.hass, user_input)
            if not errors:
                return self.async_create_entry(
                    title=self._data[CONF_NAME],
                    data=self._data,
                    options={
                        **DEFAULT_PARAMETERS,
                        **self._actuator,
                        CONF_WATER_REGION: self._region,
                        **_clean_optional_inputs(user_input),
                    },
                )

        return self.async_show_form(
            step_id="inputs",
            data_schema=self.add_suggested_values_to_schema(
                await _optional_inputs_schema(self.hass), user_input
            ),
            errors=errors,
        )


class TankWiseOptionsFlow(OptionsFlowWithReload):
    """Handle TankWise options: parameters, inputs and hot water appointments."""

    def __init__(self) -> None:
        """Initialise the options flow."""
        self._editing: str | None = None

    def _save(self, **changes: Any) -> ConfigFlowResult:
        return self.async_create_entry(data={**self.config_entry.options, **changes})

    @property
    def _appointments(self) -> list[dict[str, Any]]:
        return list(self.config_entry.options.get(CONF_APPOINTMENTS, []))

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose what to change."""
        return self.async_show_menu(
            step_id="init",
            menu_options=["parameters", "inputs", "actuator", "appointments"],
        )

    async def async_step_actuator(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose what switches the heating element."""
        errors: dict[str, str] = {}
        entry = self.config_entry
        if user_input is not None:
            errors = _validate_actuator(self.hass, user_input)
            if user_input.get(CONF_ACTUATOR_TYPE) == ACTUATOR_REGULATOR and not all(
                entry.data.get(key) for key in REGULATOR_INPUT_KEYS
            ):
                errors["base"] = ERROR_REGULATOR_INPUTS_MISSING
            if not errors:
                options = {
                    key: value
                    for key, value in entry.options.items()
                    if key != CONF_ACTUATOR_SWITCH
                }
                return self.async_create_entry(
                    data={**options, **_actuator_options(user_input)}
                )
        current = {
            CONF_ACTUATOR_TYPE: entry.options.get(CONF_ACTUATOR_TYPE)
            or DEFAULT_ACTUATOR_TYPE,
            CONF_ACTUATOR_SWITCH: entry.options.get(CONF_ACTUATOR_SWITCH),
        }
        return self.async_show_form(
            step_id="actuator",
            data_schema=self.add_suggested_values_to_schema(
                ACTUATOR_SCHEMA, user_input if user_input is not None else current
            ),
            errors=errors,
        )

    async def async_step_parameters(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Edit the installation parameters (advanced ones folded)."""
        if user_input is not None:
            flat = {
                key: value
                for key, value in user_input.items()
                if key != SECTION_ADVANCED
            }
            flat.update(user_input.get(SECTION_ADVANCED, {}))
            # A cleared list is missing from the input: store it empty.
            safety = flat.get(CONF_SAFETY_AUTOMATIONS) or []
            flat[CONF_SAFETY_AUTOMATIONS] = list(safety)
            # A cleared entity is missing too: store that there is none.
            flat[CONF_SAFETY_CUT_ENTITY] = flat.get(CONF_SAFETY_CUT_ENTITY) or None
            for key in (CONF_NOTIFY_EVENTS, CONF_NOTIFY_TARGETS):
                flat[key] = [str(item).strip() for item in flat.get(key) or []]
            return self._save(**_clean_parameters(flat))

        current = {**DEFAULT_PARAMETERS, **self.config_entry.options}
        schema = _parameters_schema(
            self.hass, list(current.get(CONF_NOTIFY_TARGETS) or [])
        )
        suggested = {
            key: value for key, value in current.items() if key in schema.schema
        }
        suggested[SECTION_ADVANCED] = {
            key: current[key] for key in ADVANCED_PARAMETERS if current[key] is not None
        }
        return self.async_show_form(
            step_id="parameters",
            data_schema=self.add_suggested_values_to_schema(schema, suggested),
        )

    async def async_step_inputs(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Edit the recommended and optional inputs."""
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = _validate_optional_inputs(self.hass, user_input)
            if not errors:
                options = {
                    key: value
                    for key, value in self.config_entry.options.items()
                    if key not in OPTIONAL_INPUT_KEYS
                }
                return self.async_create_entry(
                    data={**options, **_clean_optional_inputs(user_input)}
                )

        return self.async_show_form(
            step_id="inputs",
            data_schema=self.add_suggested_values_to_schema(
                await _optional_inputs_schema(self.hass),
                user_input if user_input is not None else self.config_entry.options,
            ),
            errors=errors,
        )

    async def async_step_appointments(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Add, edit or remove hot water appointments."""
        options = ["add_appointment"]
        if self._appointments:
            options += ["edit_appointment", "remove_appointment"]
        return self.async_show_menu(step_id="appointments", menu_options=options)

    async def async_step_add_appointment(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Add an appointment (at most six)."""
        if len(self._appointments) >= MAX_APPOINTMENTS:
            return self.async_abort(reason="too_many_appointments")
        self._editing = None
        return await self.async_step_appointment()

    async def async_step_edit_appointment(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose the appointment to edit."""
        if user_input is not None:
            self._editing = user_input[CONF_APPOINTMENT]
            return await self.async_step_appointment()
        return self.async_show_form(
            step_id="edit_appointment",
            data_schema=vol.Schema(
                {vol.Required(CONF_APPOINTMENT): self._appointment_selector()}
            ),
        )

    async def async_step_remove_appointment(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Choose the appointments to remove."""
        if user_input is not None:
            removed = set(user_input[CONF_APPOINTMENT])
            return self._save(
                **{
                    CONF_APPOINTMENTS: [
                        item
                        for item in self._appointments
                        if item.get("id") not in removed
                    ]
                }
            )
        return self.async_show_form(
            step_id="remove_appointment",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_APPOINTMENT): self._appointment_selector(
                        multiple=True
                    )
                }
            ),
        )

    def _appointment_selector(self, *, multiple: bool = False) -> SelectSelector:
        return SelectSelector(
            SelectSelectorConfig(
                options=[
                    SelectOptionDict(
                        value=item["id"], label=f"{item['name']} ({item['time']})"
                    )
                    for item in self._appointments
                ],
                multiple=multiple,
                mode=SelectSelectorMode.LIST,
            )
        )

    async def async_step_appointment(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Edit the fields of an appointment."""
        with_workday = bool(self.config_entry.options.get(CONF_WORKDAY_ENTITY))
        errors: dict[str, str] = {}
        current = next(
            (item for item in self._appointments if item.get("id") == self._editing),
            None,
        )
        if user_input is not None:
            if not user_input[CONF_APPOINTMENT_DAYS]:
                errors[CONF_APPOINTMENT_DAYS] = "no_days"
            elif not str(user_input[CONF_APPOINTMENT_NAME]).strip():
                errors[CONF_APPOINTMENT_NAME] = "no_name"
            else:
                item = Appointment(
                    id=current["id"] if current else uuid4().hex[:8],
                    name=str(user_input[CONF_APPOINTMENT_NAME]).strip(),
                    time=time.fromisoformat(user_input[CONF_APPOINTMENT_TIME]),
                    days=frozenset(user_input[CONF_APPOINTMENT_DAYS]),
                    liters=float(user_input[CONF_APPOINTMENT_LITERS]),
                    enabled=bool(user_input[CONF_APPOINTMENT_ENABLED]),
                    duration=timedelta(
                        minutes=float(user_input[CONF_APPOINTMENT_DURATION])
                    ),
                ).as_dict()
                items = [
                    item if existing.get("id") == item["id"] else existing
                    for existing in self._appointments
                ]
                if current is None:
                    items.append(item)
                return self._save(**{CONF_APPOINTMENTS: items})

        if user_input is not None:
            suggested = user_input
        elif current is not None:
            suggested = {
                CONF_APPOINTMENT_NAME: current["name"],
                CONF_APPOINTMENT_TIME: f"{current['time']}:00",
                CONF_APPOINTMENT_DAYS: current["days"],
                CONF_APPOINTMENT_LITERS: current["liters"],
                CONF_APPOINTMENT_DURATION: current.get("duration", 60),
                CONF_APPOINTMENT_ENABLED: current.get("enabled", True),
            }
        else:
            suggested = {
                CONF_APPOINTMENT_DAYS: list(WEEKDAY_NAMES),
                CONF_APPOINTMENT_LITERS: DEFAULT_LITERS,
                CONF_APPOINTMENT_DURATION: 60,
                CONF_APPOINTMENT_ENABLED: True,
            }
        return self.async_show_form(
            step_id="appointment",
            data_schema=self.add_suggested_values_to_schema(
                _appointment_schema(with_workday), suggested
            ),
            errors=errors,
        )
