"""Sensors for the TankWise tank state and learned parameters."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfEnergy,
    UnitOfPower,
    UnitOfTemperature,
    UnitOfVolume,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.typing import StateType
from homeassistant.util import dt as dt_util

from .bootstrap import BootstrapStatus
from .const import (
    CONF_AMBIENT_TEMPERATURE,
    CONF_CUTOFF_POWER_THRESHOLD,
    CONF_MODEL_ERROR_MIN_LITERS,
    CONF_REGULATOR_MODE_ENTITY,
    CONF_REGULATOR_SENSOR,
    CONF_TEMPERATURE_SENSOR,
    CONF_VOLUME,
    SETTING_MAX_TEMPERATURE,
    SHORTAGE_WINDOW,
    TARGET_MINIMUM,
)
from .coordination import STATES as COORDINATION_STATES
from .coordinator import TankWiseConfigEntry, TankWiseCoordinator, TankWiseData
from .diagnostics import risk_report
from .entity import AppointmentEntity, LiveEntity, TankWiseEntity
from .inputs import state_unit
from .model.actuator import ActuatorState, ActuatorStatus, actuator_state
from .model.demand import MIN_READY_DAYS, day_type
from .model.optimizer import Plan
from .model.tank import (
    MIN_BALANCE_SAMPLES,
    MIN_CUTOFF_SAMPLES,
    MIN_LOSS_WINDOWS,
    MIN_OUTLET_USABLE_SAMPLES,
    ModelStatus,
)
from .model.target import Target, current_target
from .planner import LEGIONELLA_STATES, Planner

PARALLEL_UPDATES = 0

UNIT_W_PER_K = "W/K"


@dataclass(frozen=True, kw_only=True)
class TankWiseSensorDescription(SensorEntityDescription):
    """Describe a TankWise sensor."""

    value_fn: Callable[[TankWiseData], StateType | Any]
    attributes_fn: Callable[[TankWiseCoordinator], dict[str, Any]] | None = None
    # Unavailable while the tank model is frozen (safe mode).
    requires_tank: bool = True


def _round(value: float | None, digits: int) -> float | None:
    return None if value is None else round(value, digits)


def _last_draw_attributes(coordinator: TankWiseCoordinator) -> dict[str, Any]:
    event = coordinator.data.tank.last_consumption
    if event is None:
        return {}
    return {
        "end": event.end.isoformat(),
        "energy_kwh": round(event.energy_kwh, 3),
        "start_temperature": round(event.start_temperature, 1),
        "min_temperature": round(event.min_temperature, 1),
        "shortage": event.shortage,
        "while_heating": event.while_heating,
        "slow": event.slow,
        "reconciled": event.reconciled is not None,
        "estimated": event.estimated,
        "liters": _round(event.liters, 1),
        # Immersion outlet probe: measured after the purge of the pipe.
        "energy_measured_kwh": _round(event.energy_measured_kwh, 3),
        "outlet_stable_temperature": _round(event.outlet_stable_temperature, 1),
        "purge_liters": _round(event.purge_liters, 1),
        "inlet_temperature": _round(event.inlet_temperature, 1),
    }


def _temperature_error_attributes(coordinator: TankWiseCoordinator) -> dict[str, Any]:
    """The model's hot layer against the outlet over the last draws."""
    summary = coordinator.data.temperature_error
    minimum = float(coordinator.parameters[CONF_MODEL_ERROR_MIN_LITERS])
    if summary is None:
        return {"samples": 0, "minimum_liters": minimum}
    last = summary.last
    return {
        "samples": summary.samples,
        "bias": round(summary.bias, 2),
        "max_abs_error": round(summary.max_abs_error, 1),
        "last_error": round(last.error, 1),
        "last_model_temperature": round(last.model, 1),
        "last_outlet_temperature": round(last.outlet, 1),
        "last_draw_start": last.start.isoformat(),
        "minimum_liters": minimum,
        "draws": [
            {
                "start": item.start.isoformat(),
                "liters": _round(item.liters, 1),
                "model": round(item.model, 1),
                "outlet": round(item.outlet, 1),
                "while_heating": item.while_heating,
            }
            for item in summary.listed
        ],
    }


def _ambient(coordinator: TankWiseCoordinator) -> float:
    reading = coordinator.data.readings.ambient_temperature
    if reading is not None:
        return reading
    return float(coordinator.parameters[CONF_AMBIENT_TEMPERATURE])


def _loss_attributes(coordinator: TankWiseCoordinator) -> dict[str, Any]:
    tank = coordinator.data.tank
    loss = tank.loss_power_w(_ambient(coordinator))
    return {
        "learning_windows": tank.loss_windows,
        "loss_power_w": round(loss, 1) if loss is not None else None,
    }


def _demand_today_attributes(coordinator: TankWiseCoordinator) -> dict[str, Any]:
    data = coordinator.data
    today = dt_util.now().date()
    params = coordinator.demand_params
    observed_kwh, observed_liters = data.observed_today
    liters = data.profile_liters_today
    return {
        "p50": round(data.demand_today[0], 3),
        "observed": round(observed_kwh, 3),
        "observed_liters": _round(observed_liters, 1),
        "remaining_p50": round(data.demand_remaining[0], 3),
        "remaining_p90": round(data.demand_remaining[1], 3),
        "profile_p50": round(data.profile_today[0], 3),
        "profile_p90": round(data.profile_today[1], 3),
        "profile_liters_p50": _round(liters[0], 1) if liters else None,
        "profile_liters_p90": _round(liters[1], 1) if liters else None,
        "day_type": day_type(today, params.mode, data.readings.workday),
        "observed_days": len(coordinator.demand.observations),
        "profile_status": coordinator.demand.status().value,
        # Days left out of the profile (guests, or marked by hand), and what
        # the guests mode adds to the forecast of a day now.
        "atypical_days": [day.isoformat() for day in coordinator.demand.atypical_days],
        "guests": coordinator.guests.enabled,
        "guests_extra_kwh": round(data.guests_extra_kwh, 3),
    }


def _model_status_attributes(coordinator: TankWiseCoordinator) -> dict[str, Any]:
    """Why the model is uncertain or learning, and what it has learned."""
    tank = coordinator.data.tank
    missing = []
    if tank.status is ModelStatus.UNCERTAIN:
        # A heating to the thermostat cut-off anchors the stored energy.
        missing.append("heating_to_cutoff")
    if not coordinator.model.losses_learned:
        missing.append("loss_windows")
    demand = coordinator.demand
    return {
        "reason": tank.status_reason,
        "missing": missing,
        "uncertain_since": tank.uncertain_since.isoformat()
        if tank.uncertain_since
        else None,
        "last_calibration": tank.last_calibration.isoformat()
        if tank.last_calibration
        else None,
        "calibration_count": tank.calibration_count,
        "samples": {
            "cutoff": len(tank.cutoff_samples),
            "heater_power": tank.heater_power_samples,
            "loss_windows": tank.loss_windows,
            "loss_balance": len(coordinator.model.balance_samples),
            "capacity_factor": tank.capacity_samples,
            "usable_factor": tank.usable_samples,
            # Draws that did not run out: lower bounds of k_use (0.16.4).
            "usable_bounds": tank.usable_bounds,
            # Mixing of the hot layer at rest, across quiet stretches.
            "mixing": tank.mixing_samples,
            "stratification": tank.stratification_samples,
            "outlet_stratification": tank.outlet_stratification_samples,
            "profile_days": len(demand.observations),
        },
        "samples_needed": {
            "cutoff": MIN_CUTOFF_SAMPLES,
            "loss_windows": MIN_LOSS_WINDOWS,
            # Or this many balances between cut-offs instead of the windows.
            "loss_balance": MIN_BALANCE_SAMPLES,
            "usable_factor": MIN_OUTLET_USABLE_SAMPLES,
            "profile_days": MIN_READY_DAYS,
        },
        # Time constant of the mixing of the hot layer at rest (h): 6 until
        # learned from the outlet across quiet stretches.
        "mixing_tau_hours": round(tank.mixing_tau_hours, 2),
        # Rest windows not used for the heat losses, by reason, and the last.
        "loss_rejections": coordinator.model.loss_rejections,
        "last_loss_rejection": coordinator.model.last_loss_rejection,
        # Intervals between cut-offs not used for the energy balance.
        "loss_balance_rejections": coordinator.model.balance_rejections,
        # The heating to the cut-off TankWise plans by itself when the model
        # needs one (off without a cost limit in the options): what it is
        # doing, when and how it is planned, its expected extra cost, the
        # limit, and the result of the last attempt.
        **coordinator.controller.recalibration.attributes(),
    }


def _cutoff_attributes(coordinator: TankWiseCoordinator) -> dict[str, Any]:
    tank = coordinator.data.tank
    controller = coordinator.controller
    return {
        "samples": [round(value, 1) for value in tank.cutoff_samples],
        "last_cutoff": tank.last_cutoff.isoformat() if tank.last_cutoff else None,
        "heating_peak": None
        if tank.heating_peak is None
        else round(tank.heating_peak, 1),
        "temperature_ceiling": None
        if tank.temperature_ceiling is None
        else round(tank.temperature_ceiling, 1),
        "calibration_due": controller.calibration_due(tank.timestamp, tank),
        "calibrating": controller.calibrating_since is not None,
        # How far below the cut-off the thermostat closes again: the median of
        # the drops observed (3 °C until the first one), and those drops.
        "reclose_margin": round(coordinator.reclose.margin, 1),
        "reclose_samples": [round(value, 1) for value in coordinator.reclose.samples],
        "last_reclose_rejection": coordinator.reclose.last_rejection,
    }


def _forecast_attributes(coordinator: TankWiseCoordinator) -> dict[str, Any]:
    forecast = coordinator.data.forecast
    return {
        "start": forecast.start.isoformat(),
        "end": forecast.end.isoformat(),
        "p50": round(forecast.total(0.5), 3),
        "slots": [
            {
                "start": slot.start.isoformat(),
                "p50": round(slot.p50, 3),
                "p90": round(slot.p90, 3),
            }
            for slot in forecast.slots
            if slot.p90 > 0 or slot.p50 > 0
        ],
    }


CURRENCY = "EUR"


def _expected_surplus_between(
    planner: Planner, plan: Plan, start: datetime, end: datetime
) -> float:
    """Surplus (kWh) the plan expects from ``start`` to ``end``."""
    return sum(
        kwh
        for slot, kwh in zip(plan.slots, planner.expected_solar, strict=False)
        if start <= slot.start < end
    )


def _expected_surplus_hours(planner: Planner, plan: Plan) -> dict[str, float]:
    """Surplus (kWh) the plan expects in each hour that has some."""
    hours: dict[str, float] = {}
    for slot, kwh in zip(plan.slots, planner.expected_solar, strict=False):
        if kwh <= 0:
            continue
        key = slot.start.replace(minute=0).isoformat()
        hours[key] = round(hours.get(key, 0.0) + kwh, 3)
    return hours


def _plan_attributes(coordinator: TankWiseCoordinator) -> dict[str, Any]:
    planner = coordinator.planner
    plan = coordinator.data.plan
    attributes: dict[str, Any] = {
        "mode": planner.mode.value,
        "computed_at": planner.plan_computed.isoformat()
        if planner.plan_computed
        else None,
        "reason": planner.plan_reason,
        "tomorrow_prices": planner.prices.tomorrow_known if planner.prices else None,
        "deviations_today": coordinator.data.totals_today.deviations,
        # A maintenance window keeps the plan in force (source, or None).
        "maintenance": coordinator.data.maintenance.source,
    }
    if plan is None:
        return attributes
    return attributes | {
        "grid_kwh": round(plan.grid_kwh, 3),
        "rescue_kwh": round(plan.rescue_kwh, 3),
        "rescue_cost": round(plan.rescue_cost, 3),
        "at_risk": plan.at_risk,
        "risks": risk_report(coordinator, plan),
        # Compact summary; the slot by slot plan is in the diagnostics and
        # the tankwise_heater.get_plan service (too big for a state attribute).
        "end": plan.slots[-1].start.isoformat() if plan.slots else None,
        # The factor the forecast of the rest of today was multiplied by
        # (the real production against the forecast; 1 without the sensor)
        # and the surplus the plan counts on, already corrected: per hour,
        # and in each grid heating.
        "solar_forecast_factor": round(planner.solar_factor, 2),
        "expected_surplus": _expected_surplus_hours(planner, plan),
        "heatings": [
            {
                "start": heating.start.isoformat(),
                "end": heating.end.isoformat(),
                "kwh": round(heating.energy_kwh, 2),
                "cost": round(heating.cost, 3),
                "rescue": heating.rescue,
                "expected_surplus_kwh": round(
                    _expected_surplus_between(
                        planner, plan, heating.start, heating.end
                    ),
                    2,
                ),
            }
            for heating in plan.heatings()
        ],
        "blocks": [
            {
                "name": block.name,
                "start": block.start.isoformat(),
                # Shower litres the block asks for (the appointment's, or the
                # demand of the block when it is higher) and where they come
                # from; with the margin only at a good price, the firm part
                # and the margin the plan leaves out.
                "liters": round(block.required_liters),
                **_block_breakdown(block),
                "required_temperature": round(block.required_temperature, 1),
                "predicted_temperature": round(block.predicted_temperature, 1),
                "at_risk": block.at_risk,
                # Shower litres that do not fit in a full tank: the plan
                # arrives full and reheats between the draws.
                "capacity_short_liters": round(block.capacity_short_liters, 1),
            }
            for block in plan.blocks
        ],
        # The plan counts on the whole surplus (SolarSplit's priority while
        # the plan is at risk); with the reserve it would be at risk.
        "solar_priority": coordinator.planner.solar_priority,
    }


def _profile_attributes(coordinator: TankWiseCoordinator) -> dict[str, Any]:
    """The temperature profile of the tank in layers, from the bottom up.

    The profile of the model (the one the useful litres are counted on), so
    nothing has to work it out again: a card draws these layers as they are.
    """
    tank = coordinator.data.tank
    profile = tank.profile
    attributes: dict[str, Any] = {
        "tank_volume_l": float(coordinator.parameters[CONF_VOLUME]),
        "outlet_temperature": _round(tank.outlet_temperature, 1),
        "inlet_temperature": round(tank.mains_temperature, 1),
        "comfort_temperature": coordinator.tank_params.comfort_min_temperature,
        # The two layers of a tank with a probe in the sheath and a hot water
        # meter (None otherwise): the cold water below, the hot water above
        # it, what last set the hot layer (outlet, sheath or none) and the
        # temperature of the lower layer (0.27; the mean of a uniform tank).
        "thermocline_liters": _round(tank.thermocline_liters, 1),
        "hot_layer_temperature": _round(tank.hot_layer_temperature, 1),
        "reconcile_source": tank.reconcile_source,
        "lower_layer_temperature": _round(tank.lower_layer_temperature, 1),
    }
    if profile is None:
        return attributes | {
            "layers": [],
            "uniform": True,
            "liters_above_comfort": None,
            "comfort_boundary_height": None,
        }
    return attributes | {
        "layers": [
            {
                "volume_l": round(layer.volume_l, 2),
                "temperature": round(layer.temperature, 1),
            }
            for layer in profile.layers
        ],
        "uniform": profile.uniform,
        "liters_above_comfort": round(profile.liters_above_comfort, 1),
        "comfort_boundary_height": round(profile.comfort_boundary_height, 3),
    }


# A draw this close to a block, outside it, is reported as near it.
NEAR_BLOCK = timedelta(hours=2)


def _blocks_of(
    coordinator: TankWiseCoordinator, moment: datetime
) -> tuple[str | None, str | None]:
    """The appointment whose block contains ``moment``, or the nearest one.

    Returns (block, near block): the second only when the first is None and
    a block starts or ends within :data:`NEAR_BLOCK` of ``moment``.
    """
    local = dt_util.as_local(moment)
    nearest: tuple[timedelta, str] | None = None
    for appointment in coordinator.appointments:
        if not appointment.enabled:
            continue
        for offset in (-1, 0, 1):
            day = local.date() + timedelta(days=offset)
            if not appointment.applies(day):
                continue
            due = datetime.combine(day, appointment.time, local.tzinfo)
            end = due + appointment.duration
            if due <= local < end:
                return appointment.name, None
            gap = due - local if local < due else local - end
            if gap <= NEAR_BLOCK and (nearest is None or gap < nearest[0]):
                nearest = (gap, appointment.name)
    return None, nearest[1] if nearest else None


def _shortage_attributes(coordinator: TankWiseCoordinator) -> dict[str, Any]:
    """The shortages of the last 7 days: when, litres, litres short and block."""
    now = dt_util.utcnow()
    return {
        "events": [
            {
                "start": dt_util.as_local(event.start).isoformat(),
                "end": dt_util.as_local(event.end).isoformat(),
                "liters": round(event.liters, 1) if event.liters is not None else None,
                # Litres that came out below the comfort temperature (outlet
                # probe; None without it) and the energy they lacked.
                "short_liters": (
                    round(event.short_liters, 1)
                    if event.short_liters is not None
                    else None
                ),
                "missing_kwh": round(event.missing_kwh, 3),
                "min_temperature": round(event.min_temperature, 1),
                "block": _blocks_of(coordinator, event.start)[0],
                "near_block": _blocks_of(coordinator, event.start)[1],
            }
            for event in coordinator.model.consumptions
            if event.shortage and now - event.start <= SHORTAGE_WINDOW
        ]
    }


def _block_breakdown(block: Any) -> dict[str, Any]:
    """Where the litres of a block of the plan come from.

    The breakdown the plan was made with (minimum, P50 and P90 of the block,
    margin after shortages, guests, what sets the litres and the day that
    sets the P90) and, with the margin only at a good price, the litres of
    margin the plan leaves out and why.
    """
    details = getattr(block, "details", None)
    if details is None:
        return {}
    return {
        key: value for key, value in details.as_dict().items() if key != "liters"
    } | {
        "in_progress": details.in_progress,
        "optional_left_liters": round(block.optional_left_liters, 1),
        "optional_left_reason": block.optional_reason,
    }


def _insufficient_capacity(data: TankWiseData) -> float | None:
    """Shower litres the most demanding block of the plan cannot fit in a full tank."""
    if data.plan is None:
        return None
    return round(
        max((block.capacity_short_liters for block in data.plan.blocks), default=0.0),
        1,
    )


def _insufficient_capacity_attributes(
    coordinator: TankWiseCoordinator,
) -> dict[str, Any]:
    """Every block of the plan: litres needed, what a full tank gives, short."""
    plan = coordinator.data.plan
    return {
        "blocks": [
            {
                "name": block.name,
                "start": block.start.isoformat(),
                "required_liters": round(block.required_liters, 1),
                "full_tank_liters": round(block.full_liters, 1),
                "short_liters": round(block.capacity_short_liters, 1),
                "rescue_kwh": round(block.rescue_kwh, 3),
                **_block_breakdown(block),
            }
            for block in (plan.blocks if plan is not None else [])
        ]
    }


def _legionella_status_attributes(coordinator: TankWiseCoordinator) -> dict[str, Any]:
    planner = coordinator.planner
    away = planner.away
    return {
        "away": planner.is_away,
        "away_since": away.since.isoformat() if away.away and away.since else None,
        "away_policy": planner.away_policy.value,
        "return_cycle_pending": away.return_pending,
        "return_cycle_since": away.return_since.isoformat()
        if away.return_since
        else None,
        "solar_heating_blocked": coordinator.solar_blocked,
    }


def _legionella_attributes(coordinator: TankWiseCoordinator) -> dict[str, Any]:
    planner = coordinator.planner
    now = dt_util.utcnow()
    plan = coordinator.data.plan
    planned = plan.legionella if plan is not None else None
    tracker = planner.legionella
    return {
        "enabled": planner.anti_legionella,
        "status": planner.legionella_status,
        "return_cycle_pending": planner.away.return_pending,
        "deadline": tracker.deadline(now).isoformat(),
        "planned_at": planned[0].isoformat() if planned else None,
        "planned_temperature": round(planned[1], 1) if planned else None,
        # The cycles are read from the tank probe itself (not the model): any
        # period at 60 °C or more for an hour counts, solar, grid or boost.
        "temperature_source": "probe",
        "probe_entity": coordinator.config_entry.data.get(CONF_TEMPERATURE_SENSOR),
        "last_period": tracker.last_period.as_dict() if tracker.last_period else None,
        "current_period": tracker.current.as_dict() if tracker.current else None,
    }


def _next_heating(data: TankWiseData) -> Any:
    heating = data.plan.next_heating() if data.plan else None
    return heating.start if heating else None


def _next_heating_attributes(coordinator: TankWiseCoordinator) -> dict[str, Any]:
    plan = coordinator.data.plan
    heating = plan.next_heating() if plan else None
    if heating is None:
        return {}
    return {
        "end": heating.end.isoformat(),
        "duration_min": round((heating.end - heating.start).total_seconds() / 60),
        "energy_kwh": round(heating.energy_kwh, 3),
        "cost": round(heating.cost, 3),
        "rescue": heating.rescue,
    }


def _money(
    description_key: str,
    value_fn: Callable[[TankWiseData], Any],
    attributes_fn: Callable[[TankWiseCoordinator], dict[str, Any]] | None = None,
) -> TankWiseSensorDescription:
    return TankWiseSensorDescription(
        key=description_key,
        translation_key=description_key,
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement=CURRENCY,
        suggested_display_precision=2,
        value_fn=value_fn,
        attributes_fn=attributes_fn,
        requires_tank=False,
    )


def _reference_attributes(
    coordinator: TankWiseCoordinator, period: str
) -> dict[str, Any]:
    """Both sides of the comparison with a plain thermostat over a period.

    The same heater simulated with a thermostat that heats whenever it
    asks: since when both sides are counted, the energy and cost of each,
    the saving as a share of the reference cost, the hot water the
    reference could not have served, the minutes without data (nothing is
    simulated for them) and the thermostat it is compared with.
    """
    data = coordinator.data
    if data is None:
        return {}
    comparison = getattr(data, period)
    reference = coordinator.planner.reference
    percentage = comparison.percentage
    return {
        "since": None if comparison.since is None else comparison.since.isoformat(),
        "real_kwh": round(comparison.real_kwh, 2),
        "real_cost": round(comparison.real_cost, 2),
        "reference_kwh": round(comparison.reference_kwh, 2),
        "reference_cost": round(comparison.reference_cost, 2),
        "percentage": None if percentage is None else round(percentage, 1),
        "unserved_kwh": round(comparison.unserved_kwh, 2),
        "minutes_without_data": round(comparison.gap_minutes),
        "reference_temperature": reference.setpoint,
        "reference_hysteresis": reference.hysteresis,
    }


def _compensation(data: TankWiseData, key: str) -> float | None:
    """Compensation, energy term or projected margin of the billing period."""
    estimate = data.compensation
    if estimate is None:
        return None
    return round(getattr(estimate, key), 2)


def _compensation_attributes(coordinator: TankWiseCoordinator) -> dict[str, Any]:
    estimate = coordinator.data.compensation
    if estimate is None:
        return {}
    return {
        "period_start": estimate.period_start.isoformat(),
        "period_end": estimate.period_end.isoformat(),
        "projected_compensation": round(estimate.projected_compensation, 2),
        "projected_energy_term": round(estimate.projected_energy_term, 2),
        "margin_now": round(estimate.margin_now, 2),
        "energy_term_factor": estimate.energy_term_factor,
        "energy_term_without_factor": round(
            estimate.energy_term / estimate.energy_term_factor, 2
        )
        if estimate.energy_term_factor
        else None,
        "free_surplus": round(coordinator.planner.free_surplus, 2),
        "hours_learned": estimate.hours_learned,
    }


SENSORS: tuple[TankWiseSensorDescription, ...] = (
    TankWiseSensorDescription(
        key="stored_energy",
        translation_key="stored_energy",
        device_class=SensorDeviceClass.ENERGY_STORAGE,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value_fn=lambda data: data.tank.stored_energy_kwh,
    ),
    TankWiseSensorDescription(
        key="useful_energy",
        translation_key="useful_energy",
        device_class=SensorDeviceClass.ENERGY_STORAGE,
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value_fn=lambda data: data.tank.useful_energy_kwh,
    ),
    TankWiseSensorDescription(
        key="charge",
        translation_key="charge",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        value_fn=lambda data: data.tank.charge_percent,
    ),
    TankWiseSensorDescription(
        key="available_liters",
        translation_key="available_liters",
        device_class=SensorDeviceClass.VOLUME_STORAGE,
        native_unit_of_measurement=UnitOfVolume.LITERS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        value_fn=lambda data: data.tank.liters_available,
        attributes_fn=lambda coordinator: {
            "shower_temperature": coordinator.tank_params.shower_temperature,
            "comfort_min_temperature": coordinator.tank_params.comfort_min_temperature,
            "mains_water_temperature": round(
                coordinator.data.tank.mains_temperature, 1
            ),
            "theoretical_liters": (
                round(coordinator.data.tank.liters_theoretical, 1)
                if coordinator.data.tank.liters_theoretical is not None
                else None
            ),
            "usable_factor": round(coordinator.data.tank.usable_factor, 3),
            # The factor in force now (it depends on how hot the top is).
            "usable_factor_now": _round(coordinator.data.tank.usable_factor_now, 3),
            # The state is litres at the shower temperature (mixed with cold
            # water); these are the litres of hot water as they leave the tank.
            "hot_liters": _round(coordinator.data.tank.hot_liters, 1),
            # Stratified: useful down to the mains water (times k_use).
            "stratified": coordinator.data.tank.stratified,
            # Below it no water is useful (stratified: the layers above it).
            "useful_floor_temperature": round(
                coordinator.data.tank.useful_floor_temperature, 1
            ),
            # Water at the top (what leaves first), and the litres the plan
            # adds to every requirement after recent shortages.
            "top_temperature": _round(coordinator.data.tank.top_temperature, 1),
            "shortage_margin_liters": coordinator.data.tank.margin_liters,
            "shortage_margin_temperature": coordinator.data.tank.margin_temperature,
        },
    ),
    TankWiseSensorDescription(
        key="tank_temperature",
        translation_key="tank_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=lambda data: data.tank.equivalent_temperature,
        attributes_fn=lambda coordinator: _profile_attributes(coordinator),
    ),
    TankWiseSensorDescription(
        key="outlet_temperature",
        translation_key="outlet_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        value_fn=lambda data: data.tank.outlet_temperature,
        attributes_fn=lambda coordinator: {
            "stratification_ratio": round(
                coordinator.data.tank.stratification_ratio, 3
            ),
            "stratified": coordinator.data.tank.stratified,
            "stratification_basis": coordinator.data.tank.stratification_basis,
            "outlet_stratification_margin": _round(
                coordinator.data.tank.outlet_stratification_margin, 1
            ),
            # The probe reads less than the water: corrected once calibrated.
            "outlet_calibrated": coordinator.model.outlet_calibration.calibrated,
            "outlet_gain": _round(coordinator.model.outlet_calibration.gain, 3),
            "outlet_immersion": coordinator.model.outlet_calibration.immersion,
            "outlet_calibration_samples": len(
                coordinator.model.outlet_calibration.samples
            ),
            "outlet_raw_reading": coordinator.model.outlet_calibration.report()[
                "raw_reading"
            ],
        },
    ),
    TankWiseSensorDescription(
        key="model_status",
        translation_key="model_status",
        device_class=SensorDeviceClass.ENUM,
        options=[status.value for status in ModelStatus],
        value_fn=lambda data: data.tank.status.value,
        attributes_fn=_model_status_attributes,
    ),
    TankWiseSensorDescription(
        key="last_draw",
        translation_key="last_draw",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda data: (
            data.tank.last_consumption.start if data.tank.last_consumption else None
        ),
        attributes_fn=_last_draw_attributes,
        requires_tank=False,
    ),
    TankWiseSensorDescription(
        key="water_shortages_7d",
        translation_key="water_shortages_7d",
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda data: data.shortages_7d,
        attributes_fn=lambda coordinator: _shortage_attributes(coordinator),
        requires_tank=False,
    ),
    TankWiseSensorDescription(
        key="insufficient_capacity",
        translation_key="insufficient_capacity",
        native_unit_of_measurement=UnitOfVolume.LITERS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        value_fn=lambda data: _insufficient_capacity(data),
        attributes_fn=lambda coordinator: _insufficient_capacity_attributes(
            coordinator
        ),
    ),
    TankWiseSensorDescription(
        key="demand_today",
        translation_key="demand_today",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value_fn=lambda data: data.demand_today[1],
        attributes_fn=_demand_today_attributes,
        requires_tank=False,
    ),
    TankWiseSensorDescription(
        key="demand_forecast",
        translation_key="demand_forecast",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        value_fn=lambda data: data.forecast.total(0.9),
        attributes_fn=_forecast_attributes,
        requires_tank=False,
    ),
    TankWiseSensorDescription(
        key="plan",
        translation_key="plan",
        device_class=SensorDeviceClass.MONETARY,
        native_unit_of_measurement=CURRENCY,
        suggested_display_precision=2,
        value_fn=lambda data: data.plan.cost if data.plan else None,
        attributes_fn=_plan_attributes,
        requires_tank=False,
    ),
    TankWiseSensorDescription(
        key="next_heating",
        translation_key="next_heating",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=_next_heating,
        attributes_fn=_next_heating_attributes,
        requires_tank=False,
    ),
    TankWiseSensorDescription(
        key="last_anti_legionella",
        translation_key="last_anti_legionella",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=lambda data: data.legionella_last,
        attributes_fn=_legionella_attributes,
        requires_tank=False,
    ),
    TankWiseSensorDescription(
        key="anti_legionella_status",
        translation_key="anti_legionella_status",
        device_class=SensorDeviceClass.ENUM,
        options=list(LEGIONELLA_STATES),
        value_fn=lambda data: data.legionella_status,
        attributes_fn=_legionella_status_attributes,
        requires_tank=False,
    ),
    _money("cost_today", lambda data: data.totals_today.real_cost),
    _money("cost_month", lambda data: data.totals_month.real_cost),
    _money("planned_cost_today", lambda data: data.totals_today.planned_cost),
    _money("planned_cost_month", lambda data: data.totals_month.planned_cost),
    _money(
        "estimated_savings_month",
        lambda data: data.totals_month.real_cost - data.totals_month.planned_cost,
    ),
    _money("rescue_cost_month", lambda data: data.totals_month.rescue_cost),
    _money(
        "reference_cost_today",
        lambda data: data.reference_today.reference_cost,
        lambda coordinator: _reference_attributes(coordinator, "reference_today"),
    ),
    _money(
        "reference_cost_month",
        lambda data: data.reference_month.reference_cost,
        lambda coordinator: _reference_attributes(coordinator, "reference_month"),
    ),
    _money(
        "reference_savings_today",
        lambda data: data.reference_today.savings,
        lambda coordinator: _reference_attributes(coordinator, "reference_today"),
    ),
    _money(
        "reference_savings_month",
        lambda data: data.reference_month.savings,
        lambda coordinator: _reference_attributes(coordinator, "reference_month"),
    ),
    _money(
        "reference_savings_total",
        lambda data: data.reference_total.savings,
        lambda coordinator: _reference_attributes(coordinator, "reference_total"),
    ),
    _money(
        "compensation_period",
        lambda data: _compensation(data, "compensation"),
        _compensation_attributes,
    ),
    _money(
        "energy_term_period",
        lambda data: _compensation(data, "energy_term"),
        _compensation_attributes,
    ),
    _money(
        "compensation_margin",
        lambda data: _compensation(data, "margin"),
        _compensation_attributes,
    ),
    TankWiseSensorDescription(
        key="rescue_energy_month",
        translation_key="rescue_energy_month",
        native_unit_of_measurement=UnitOfEnergy.KILO_WATT_HOUR,
        suggested_display_precision=2,
        value_fn=lambda data: data.totals_month.rescue_kwh,
        requires_tank=False,
    ),
    TankWiseSensorDescription(
        key="heat_loss_coefficient",
        translation_key="heat_loss_coefficient",
        entity_registry_enabled_default=False,
        native_unit_of_measurement=UNIT_W_PER_K,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.tank.ua_w_per_k,
        attributes_fn=_loss_attributes,
        requires_tank=False,
    ),
    TankWiseSensorDescription(
        key="heater_power",
        translation_key="heater_power",
        entity_registry_enabled_default=False,
        device_class=SensorDeviceClass.POWER,
        native_unit_of_measurement=UnitOfPower.WATT,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=0,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.tank.heater_power_w,
        requires_tank=False,
    ),
    TankWiseSensorDescription(
        key="cutoff_temperature",
        translation_key="cutoff_temperature",
        entity_registry_enabled_default=False,
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.tank.cutoff_temperature,
        attributes_fn=lambda coordinator: _cutoff_attributes(coordinator),
        requires_tank=False,
    ),
    TankWiseSensorDescription(
        key="model_accuracy",
        translation_key="model_accuracy",
        native_unit_of_measurement=UnitOfVolume.LITERS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.tank.accuracy_error_liters,
        attributes_fn=lambda coordinator: {
            "error_percent": _round(coordinator.data.tank.accuracy_error_percent, 1),
            "bias_liters": _round(coordinator.data.tank.accuracy_bias_liters, 1),
            "samples": coordinator.data.tank.accuracy_samples,
            "probe_offset": round(coordinator.data.tank.probe_offset, 1),
            "purge_liters": _round(coordinator.data.tank.purge_liters, 1),
            "discarded_shortages": coordinator.data.tank.discarded_shortages,
        },
        requires_tank=False,
    ),
    TankWiseSensorDescription(
        key="model_temperature_error",
        translation_key="model_temperature_error",
        # A difference of temperatures: no device class, so it is never
        # converted as a temperature (°F would add 32).
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: (
            round(data.temperature_error.error, 2) if data.temperature_error else None
        ),
        attributes_fn=lambda coordinator: _temperature_error_attributes(coordinator),
        requires_tank=False,
    ),
    TankWiseSensorDescription(
        key="capacity_factor",
        translation_key="capacity_factor",
        entity_registry_enabled_default=False,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=2,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.tank.capacity_factor,
        attributes_fn=lambda coordinator: {
            "samples": coordinator.data.tank.capacity_samples
        },
        requires_tank=False,
    ),
    TankWiseSensorDescription(
        key="mains_water_temperature",
        translation_key="mains_water_temperature",
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        state_class=SensorStateClass.MEASUREMENT,
        suggested_display_precision=1,
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data: data.tank.mains_temperature,
        attributes_fn=lambda coordinator: {"source": coordinator.data.mains_source},
        requires_tank=False,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TankWiseConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the TankWise sensors."""
    coordinator = entry.runtime_data
    async_add_entities(
        [
            *(
                (
                    TankTemperatureSensor
                    if description.key == "tank_temperature"
                    else TankWiseSensor
                )(coordinator, description)
                for description in SENSORS
            ),
            TargetTemperatureSensor(coordinator, "target_temperature"),
            ActuatorSensor(coordinator, "actuator"),
            PowerRequestSensor(coordinator, "power_request"),
            HistoryImportSensor(coordinator, "history_import"),
            CoordinationSensor(coordinator, "coordination"),
            *(
                SuggestedLitersSensor(coordinator, appointment, "suggested_liters")
                for appointment in coordinator.appointments
            ),
            *(
                RequiredTemperatureSensor(
                    coordinator, appointment, "required_temperature"
                )
                for appointment in coordinator.appointments
            ),
            *(
                PredictedTemperatureSensor(
                    coordinator, appointment, "predicted_temperature"
                )
                for appointment in coordinator.appointments
            ),
        ]
    )


class TankWiseSensor(TankWiseEntity, SensorEntity):
    """A sensor derived from the coordinator data."""

    _platform = "sensor"
    # Home Assistant reads this at class creation: it cannot be per instance.
    # The demand forecast lists its slots; the recorder keeps the totals.
    _unrecorded_attributes = frozenset({"slots", "heatings", "blocks", "risks"})

    entity_description: TankWiseSensorDescription

    def __init__(
        self,
        coordinator: TankWiseCoordinator,
        description: TankWiseSensorDescription,
    ) -> None:
        """Initialise the sensor."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def available(self) -> bool:
        """Tank values are unavailable while the model is frozen (safe mode)."""
        if not super().available:
            return False
        return not self.entity_description.requires_tank or (
            self.coordinator.data.tank.available
        )

    @property
    def native_value(self) -> StateType | Any:
        """Return the sensor value."""
        return self.entity_description.value_fn(self.coordinator.data)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return the reference values the sensor value is derived from."""
        if (attributes_fn := self.entity_description.attributes_fn) is None:
            return None
        return attributes_fn(self.coordinator)


class TankTemperatureSensor(TankWiseSensor):
    """The mean temperature of the tank, with its profile in layers.

    The profile is what the mean is made of, so it lives here: one entity
    gives a card the whole picture of the tank. It changes every minute and
    is of no use in the history, so the recorder leaves it out.
    """

    _unrecorded_attributes = frozenset(
        {
            "layers",
            "tank_volume_l",
            "uniform",
            "comfort_temperature",
            "liters_above_comfort",
            "comfort_boundary_height",
            "outlet_temperature",
            "inlet_temperature",
        }
    )


class TargetTemperatureSensor(LiveEntity, SensorEntity):
    """The temperature the tank is being heated to, or will be next."""

    _platform = "sensor"
    _attr_translation_key = "target_temperature"
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 1
    _unrecorded_attributes = frozenset(
        {"start", "end", "heating", "origin", "energy_kwh", "minimum", "maximum"}
    )

    def _target(self) -> Target:
        coordinator = self.coordinator
        controller = coordinator.controller
        now = dt_util.utcnow()
        boost = controller.boost
        return current_target(
            now,
            plan=coordinator.data.plan,
            cutoff_temperature=coordinator.data.tank.full,
            max_temperature=coordinator.settings[SETTING_MAX_TEMPERATURE],
            boost_target=boost.target if boost else None,
            boost_end=controller.expected_boost_end(now) if boost else None,
            degraded=controller.degraded,
        )

    @property
    def native_value(self) -> float | None:
        """Return the target in force."""
        return _round(self._target().temperature, 1)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Who decides the target, and when its heating starts and ends."""
        coordinator = self.coordinator
        target = self._target()
        power = coordinator.data.readings.power
        return {
            "source": target.source.value,
            "start": target.start.isoformat() if target.start else None,
            "end": target.end.isoformat() if target.end else None,
            "heating": power is not None
            and power > float(coordinator.parameters[CONF_CUTOFF_POWER_THRESHOLD]),
            "origin": target.origin.value if target.origin else None,
            "energy_kwh": _round(target.energy_kwh, 2),
            "minimum": TARGET_MINIMUM,
            "maximum": coordinator.settings[SETTING_MAX_TEMPERATURE],
        }


class PowerRequestSensor(LiveEntity, SensorEntity):
    """The power TankWise asks for now, from the grid or from the surplus.

    The rated power of the element while TankWise holds the actuator on (a
    boost, the guardian, a heating of the plan); else the surplus the plan
    wants. ``surplus_w`` and ``priority`` are what SolarSplit is asked for.
    """

    _platform = "sensor"
    _attr_translation_key = "power_request"
    _attr_device_class = SensorDeviceClass.POWER
    _attr_native_unit_of_measurement = UnitOfPower.WATT
    _attr_state_class = SensorStateClass.MEASUREMENT

    @property
    def native_value(self) -> float:
        """Return the power asked for."""
        return self.coordinator.requested_power()[0]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Where the power is asked from, and the surplus wanted."""
        surplus, priority = self.coordinator.data.power_request
        return {
            "source": self.coordinator.requested_power()[1],
            "surplus_w": surplus,
            "priority": priority,
        }


class ActuatorSensor(LiveEntity, SensorEntity):
    """What switches the heating element, and what it is doing."""

    _platform = "sensor"
    _attr_translation_key = "actuator"
    _attr_device_class = SensorDeviceClass.ENUM
    _unrecorded_attributes = frozenset(
        {"percent", "power_w", "heating", "pending_mode"}
    )

    def __init__(self, coordinator: TankWiseCoordinator, key: str) -> None:
        """Initialise the sensor."""
        super().__init__(coordinator, key)
        self._attr_options = [status.value for status in ActuatorStatus]

    def _state(self) -> ActuatorState:
        coordinator = self.coordinator
        data = coordinator.data
        regulator = coordinator.config_entry.options.get(CONF_REGULATOR_SENSOR)
        return actuator_state(
            coordinator.actuator_type,
            switch_on=data.readings.manual_mode,
            power_w=data.readings.power,
            power_threshold_w=float(
                coordinator.parameters[CONF_CUTOFF_POWER_THRESHOLD]
            ),
            heater_power_w=data.tank.heater_power_w,
            regulator=data.readings.regulator,
            regulator_unit=state_unit(self.hass.states.get(regulator))
            if regulator
            else None,
        )

    @property
    def native_value(self) -> str | None:
        """Automatic or manual, on or off, or none."""
        status = self._state().status
        return status.value if status else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """The kind of actuator, its mode, and its output or state."""
        coordinator = self.coordinator
        state = self._state()
        mode_entity = coordinator.config_entry.options.get(CONF_REGULATOR_MODE_ENTITY)
        mode_state = (
            self.hass.states.get(mode_entity)
            if mode_entity and state.type == "regulator"
            else None
        )
        return {
            "type": state.type,
            "mode": state.mode,
            # The state TankWise ordered and the actuator has not confirmed.
            "pending_mode": coordinator.controller.pending_mode,
            # The regulator's own mode, as its entity gives it.
            "regulator_mode": mode_state.state
            if mode_state is not None
            and mode_state.state not in ("unknown", "unavailable")
            else None,
            "percent": _round(state.percent, 0),
            "on": state.on,
            "heating": state.heating,
            "power_w": _round(coordinator.data.readings.power, 0),
            # The entity TankWise switches (None: nothing to switch).
            "entity_id": coordinator.control_switch,
        }


# Shown while an import waits for the probe and the power to report values.
HISTORY_IMPORT_WAITING = "waiting"


class CoordinationSensor(TankWiseEntity, SensorEntity):
    """State of the coordination with SolarSplit (docs/coordination-protocol.md)."""

    _platform = "sensor"
    _attr_translation_key = "coordination"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_options = COORDINATION_STATES
    _unrecorded_attributes = frozenset({"last_message"})

    async def async_added_to_hass(self) -> None:
        """Follow the coordination state, not only the coordinator's updates."""
        await super().async_added_to_hass()
        self.async_on_remove(
            self.coordinator.coordination.async_add_listener(self.async_write_ha_state)
        )

    @property
    def available(self) -> bool:
        """The coordination state is known even without the tank's data."""
        return True

    @property
    def native_value(self) -> str:
        """Independent, proposed, cooperative or degraded."""
        return self.coordinator.coordination.state

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Agreed version, last heartbeat and message, and the requests in force."""
        return {
            **self.coordinator.coordination.attributes(),
            **self.coordinator.requests.attributes(),
        }


class HistoryImportSensor(TankWiseEntity, SensorEntity):
    """Outcome of the last history import, or the one in progress."""

    _platform = "sensor"
    _attr_translation_key = "history_import"
    _attr_device_class = SensorDeviceClass.ENUM
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator: TankWiseCoordinator, key: str) -> None:
        """Initialise the sensor."""
        super().__init__(coordinator, key)
        self._attr_options = [
            *(status.value for status in BootstrapStatus),
            HISTORY_IMPORT_WAITING,
        ]

    @property
    def native_value(self) -> str:
        """Return the import status."""
        status = self.coordinator.bootstrap.status
        if not self.coordinator.bootstrap_in_progress:
            # Saved while running, then restarted: imported again.
            if status is BootstrapStatus.RUNNING:
                return BootstrapStatus.PENDING.value
            return status.value
        if status is not BootstrapStatus.RUNNING:
            return HISTORY_IMPORT_WAITING
        return status.value

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the summary of the import (the last one while waiting)."""
        info = self.coordinator.bootstrap.as_dict()
        info.pop("status")
        return info


class SuggestedLitersSensor(AppointmentEntity, SensorEntity):
    """Litres drawn in the block of an appointment: the P90 of its next day.

    From the days the plan uses for the next time the appointment is due
    (those of the same type as that day), always the P90 whatever the mode.
    """

    _platform = "sensor"

    _attr_device_class = SensorDeviceClass.VOLUME_STORAGE
    _attr_native_unit_of_measurement = UnitOfVolume.LITERS
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 0

    @property
    def native_value(self) -> float | None:
        """Return the P90 of the litres used in the next block."""
        suggested = self.coordinator.data.appointment_suggestions.get(
            self._appointment_id
        )
        if suggested is None or suggested.next is None:
            return None
        return suggested.next.p90

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the P50, the days used and the figures of each type of day."""
        suggested = self.coordinator.data.appointment_suggestions.get(
            self._appointment_id
        )
        if suggested is None or suggested.next is None:
            return {}
        usage = suggested.next
        return {
            "next": usage.due.isoformat(),
            "day_type": usage.day_type,
            "p50": _round(usage.p50, 1),
            "days": usage.days,
            # How many of those days a hot water meter measured, and the
            # litres that left the tank on them.
            "metered_days": usage.metered_days,
            "hot_days": usage.metered_days,
            "hot_liters_p50": _round(usage.hot_p50, 1),
            "hot_liters_p90": _round(usage.hot_p90, 1),
            "p90_day": usage.p90_day.isoformat() if usage.p90_day else None,
            "source": "meter" if usage.metered_days else "probe",
            "by_day_type": {
                kind: item.as_dict() for kind, item in suggested.by_type.items()
            },
        }


def _plan_block(plan: Any, appointment_id: str) -> Any:
    """The next block of an appointment in the plan (None: not in it)."""
    if plan is None:
        return None
    return next(
        (block for block in plan.blocks if block.id.split("@", 1)[0] == appointment_id),
        None,
    )


class RequiredTemperatureSensor(AppointmentEntity, SensorEntity):
    """Tank temperature needed when the appointment block starts."""

    _platform = "sensor"
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 1

    @property
    def native_value(self) -> float | None:
        """Return the temperature that gives the litres of the block.

        The one of the plan's block when there is a plan (it knows the
        layers, the top and the margin after shortages): the same value the
        predicted temperature sensor shows as ``required_temperature``.
        Without a plan, the estimate from the litres alone.
        """
        block = _plan_block(self.coordinator.data.plan, self._appointment_id)
        if block is not None:
            return block.required_temperature
        requirement = self.coordinator.data.appointment_needs.get(self._appointment_id)
        return requirement.temperature if requirement else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the litres it covers, where they come from and if they fit.

        The litres are those of the temperature shown: the plan's block
        when there is one, with its breakdown.
        """
        data = self.coordinator.data
        requirement = data.appointment_needs.get(self._appointment_id)
        details = data.appointment_breakdowns.get(self._appointment_id)
        if requirement is None or details is None:
            return {}
        block = _plan_block(data.plan, self._appointment_id)
        full = data.tank.full
        attributes = details.as_dict() | {
            "in_progress": details.in_progress,
            "cutoff_temperature": round(full, 1),
            "feasible": requirement.feasible,
            "source": "plan" if block else "estimate",
        }
        if block is not None:
            attributes |= {
                "liters": round(block.required_liters, 1),
                "feasible": block.required_temperature <= full,
                "firm_temperature": _round(block.firm_temperature, 1),
                "optional_left_liters": round(block.optional_left_liters, 1),
                "optional_left_reason": block.optional_reason,
            }
        return attributes


class PredictedTemperatureSensor(AppointmentEntity, SensorEntity):
    """Tank temperature the plan expects at the next start of the block."""

    _platform = "sensor"
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_native_unit_of_measurement = UnitOfTemperature.CELSIUS
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_suggested_display_precision = 1

    def _block(self) -> Any:
        return _plan_block(self.coordinator.data.plan, self._appointment_id)

    @property
    def native_value(self) -> float | None:
        """Return the planned temperature when the block starts."""
        block = self._block()
        return block.predicted_temperature if block else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the block start, litres, rescue and risk."""
        block = self._block()
        if block is None:
            return {}
        return {
            "start": block.start.isoformat(),
            "predicted_liters": round(block.predicted_liters),
            "required_temperature": round(block.required_temperature, 1),
            "rescue_kwh": round(block.rescue_kwh, 3),
            "rescue_cost": round(block.rescue_cost, 3),
            "at_risk": block.at_risk,
        }
