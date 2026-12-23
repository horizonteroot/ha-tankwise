"""Binary sensors of TankWise."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .coordinator import TankWiseConfigEntry
from .entity import TankWiseEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TankWiseConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the TankWise binary sensors."""
    coordinator = entry.runtime_data
    async_add_entities(
        [
            PlanAtRiskSensor(coordinator, "plan_at_risk"),
            PlannedGridHeatingSensor(coordinator, "planned_grid_heating"),
            DegradedModeSensor(coordinator, "degraded_mode"),
            BoostActiveSensor(coordinator, "boost_active"),
            GuardianActiveSensor(coordinator, "guardian_active"),
            MaintenanceSensor(coordinator, "maintenance"),
            ProbeProblemSensor(coordinator, "probe_problem"),
        ]
    )


class PlanAtRiskSensor(TankWiseEntity, BinarySensorEntity):
    """On when hot water cannot be guaranteed for an active appointment.

    With a plan, an appointment block (or the demand outside blocks) cannot
    be covered even with the rescue recharge, or there is no time left to
    heat. Without a plan (no prices), an appointment needs more than a full
    tank plus what the rescue recharge can add during its block. Also on
    when the regulator is unavailable and an appointment depends on a
    planned heating, or the probe is unavailable before an appointment.
    """

    _platform = "binary_sensor"
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_translation_key = "plan_at_risk"

    @property
    def is_on(self) -> bool:
        """Return True if hot water cannot be guaranteed."""
        return bool(self.coordinator.data.risk_reasons)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return the appointments at risk and what they need."""
        data = self.coordinator.data
        names = {
            appointment.id: appointment.name
            for appointment in self.coordinator.appointments
        }
        return {
            "reasons": list(data.risk_reasons),
            "appointments": [
                {
                    "name": names.get(appointment_id, appointment_id),
                    "required_temperature": round(
                        data.appointment_requirements[appointment_id].temperature, 1
                    ),
                    "liters": round(
                        data.appointment_requirements[appointment_id].liters, 1
                    ),
                }
                for appointment_id in data.at_risk
            ],
            "cutoff_temperature": round(data.tank.full, 1),
        }


class PlannedGridHeatingSensor(TankWiseEntity, BinarySensorEntity):
    """On when the plan heats from the grid in the current slot."""

    _platform = "binary_sensor"
    _attr_device_class = BinarySensorDeviceClass.HEAT
    _attr_translation_key = "planned_grid_heating"

    @property
    def is_on(self) -> bool:
        """Return True if the current slot of the plan uses grid energy."""
        slot = self.coordinator.planner.current_slot(dt_util.utcnow())
        return slot is not None and slot.grid_kwh > 0

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return whether it is a rescue recharge and if surplus is allowed."""
        slot = self.coordinator.planner.current_slot(dt_util.utcnow())
        if slot is None:
            return {}
        return {
            "rescue": slot.rescue,
            "solar_allowed": slot.solar_allowed,
            "grid_kwh": round(slot.grid_kwh, 3),
        }


class DegradedModeSensor(TankWiseEntity, BinarySensorEntity):
    """On when TankWise acts without a plan (simple rule) or without probe."""

    _unrecorded_attributes = frozenset({"backup_energy_kwh", "backup_max_energy_kwh"})

    _platform = "binary_sensor"
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_translation_key = "degraded_mode"

    @property
    def is_on(self) -> bool:
        """Return True in degraded mode."""
        return self.coordinator.controller.degraded_reason is not None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return why, and what the simple rule is heating for."""
        controller = self.coordinator.controller
        attributes: dict[str, Any] = {"reason": controller.degraded_reason}
        target = controller.degraded
        if target is not None and target.target is not None:
            attributes |= {
                "target_temperature": round(target.target, 1),
                "appointment": target.name,
                "due": target.due.isoformat() if target.due else None,
                "heating_from": target.start.isoformat() if target.start else None,
            }
        # While the probe gives no data: what the backup of the options does.
        return attributes | self.coordinator.backup.status()


class BoostActiveSensor(TankWiseEntity, BinarySensorEntity):
    """On while a boost is in progress."""

    _platform = "binary_sensor"
    _attr_device_class = BinarySensorDeviceClass.HEAT
    _attr_translation_key = "boost_active"
    _unrecorded_attributes = frozenset({"expected_end", "minutes_left"})

    @property
    def is_on(self) -> bool:
        """Return True while boosting."""
        return self.coordinator.controller.boost is not None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """The boost in progress, or how the last one ended."""
        return self.coordinator.controller.boost_attributes(dt_util.utcnow())


class GuardianActiveSensor(TankWiseEntity, BinarySensorEntity):
    """On while the guardian heats for an appointment that was not covered."""

    _platform = "binary_sensor"
    _attr_device_class = BinarySensorDeviceClass.HEAT
    _attr_translation_key = "guardian_active"

    @property
    def is_on(self) -> bool:
        """Return True while the guardian asks for heating."""
        return self.coordinator.controller.guardian.heating

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return whether it is enabled and its last intervention."""
        controller = self.coordinator.controller
        last = controller.guardian.last
        attributes: dict[str, Any] = {"enabled": controller.guardian_enabled}
        if last is None:
            return attributes
        return {
            **attributes,
            "appointment": last.name,
            "due": last.due.isoformat(),
            "started": last.started.isoformat(),
            "available_liters": round(last.available_liters, 1),
            "needed_liters": round(last.needed_liters, 1),
            "ended": last.ended.isoformat() if last.ended else None,
            "end_reason": last.end_reason.value if last.end_reason else None,
            "end_liters": _round(last.end_liters),
        }


def _round(value: float | None) -> float | None:
    return None if value is None else round(value, 1)


class MaintenanceSensor(TankWiseEntity, BinarySensorEntity):
    """On during a maintenance window: devices updated or restarting.

    Meanwhile TankWise keeps its plan and its safeties but learns nothing
    and counts nothing against the plan.
    """

    _platform = "binary_sensor"
    _attr_device_class = BinarySensorDeviceClass.RUNNING
    _attr_translation_key = "maintenance"

    @property
    def is_on(self) -> bool:
        """Return True while a maintenance window is open."""
        return self.coordinator.data.maintenance.active

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return why (entity, unavailable or restart), until when and the devices."""
        status = self.coordinator.data.maintenance
        names = self.coordinator.maintenance_devices
        return {
            "source": status.source,
            "until": status.until.isoformat() if status.until else None,
            "devices": [names.get(device, device) for device in status.devices],
        }


class ProbeProblemSensor(TankWiseEntity, BinarySensorEntity):
    """On when the tank probe gives no data or its device keeps restarting.

    Without data for the minutes of the options, or with as many restarts in
    24 hours as the options say. It stays available while the probe is down,
    and its counters are kept across restarts of Home Assistant.
    """

    _platform = "binary_sensor"
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_translation_key = "probe_problem"

    @property
    def is_on(self) -> bool:
        """Return True while the probe is a problem."""
        return self.extra_state_attributes["reason"] is not None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return why, and what the outages and the restarts cost."""
        return self.coordinator.probe_report(dt_util.utcnow())
