"""Switch entities: the boost, the settings and each appointment."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from .const import SETTING_GUESTS_EXTRA_PEOPLE
from .coordinator import TankWiseConfigEntry
from .entity import AppointmentEntity, TankWiseEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TankWiseConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the boost switch, the settings and one switch per appointment."""
    coordinator = entry.runtime_data
    async_add_entities(
        [
            BoostSwitch(coordinator, "boost_switch", "boost"),
            CompensationCapSwitch(coordinator, "compensation_cap"),
            AntiLegionellaSwitch(coordinator, "anti_legionella"),
            GuardianSwitch(coordinator, "guardian"),
            GuestsSwitch(coordinator, "guests"),
            *(
                AppointmentSwitch(coordinator, appointment, "enabled")
                for appointment in coordinator.appointments
            ),
        ]
    )


class BoostSwitch(TankWiseEntity, SwitchEntity):
    """The boost: on starts it, off cancels it, and its state is the boost's.

    One control for a dashboard: it is on exactly while a boost is in
    progress, and goes off the moment the boost ends, whatever the reason.
    Its attributes are those of the boost sensor.
    """

    _platform = "switch"
    _attr_translation_key = "boost"
    _unrecorded_attributes = frozenset({"expected_end", "minutes_left"})

    @property
    def is_on(self) -> bool:
        """Return True while boosting."""
        return self.coordinator.controller.boost is not None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """The boost in progress, or how the last one ended."""
        return self.coordinator.controller.boost_attributes(dt_util.utcnow())

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Start a boost with the boost target and duration numbers."""
        controller = self.coordinator.controller
        if controller.boost is None:
            await controller.async_start_boost()
        # Not started (the tank is already hot): back to off at once.
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Cancel the boost in progress."""
        await self.coordinator.controller.async_cancel_boost()
        self.async_write_ha_state()


class AppointmentSwitch(AppointmentEntity, SwitchEntity):
    """Whether the appointment is active."""

    _platform = "switch"

    _attr_entity_category = EntityCategory.CONFIG

    @property
    def is_on(self) -> bool | None:
        """Return True if the appointment is active."""
        appointment = self.appointment
        return appointment.enabled if appointment else None

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Activate the appointment."""
        self.coordinator.async_update_appointment(self._appointment_id, enabled=True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Suspend the appointment."""
        self.coordinator.async_update_appointment(self._appointment_id, enabled=False)


class CompensationCapSwitch(TankWiseEntity, SwitchEntity):
    """The surplus compensation cap of the month was reached: surplus is free."""

    _platform = "switch"
    _attr_translation_key = "compensation_cap"
    _attr_entity_category = EntityCategory.CONFIG

    @property
    def is_on(self) -> bool:
        """Return True when the surplus is worth nothing."""
        return self.coordinator.planner.compensation_cap

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Mark the cap as reached."""
        await self.coordinator.async_set_compensation_cap(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Mark the cap as not reached."""
        await self.coordinator.async_set_compensation_cap(False)


class GuardianSwitch(TankWiseEntity, SwitchEntity):
    """The guardian: a last check, with measured data, before each appointment."""

    _platform = "switch"
    _attr_translation_key = "guardian"
    _attr_entity_category = EntityCategory.CONFIG

    @property
    def is_on(self) -> bool:
        """Return True when the guardian checks the appointments."""
        return self.coordinator.controller.guardian_enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enable the guardian."""
        await self.coordinator.controller.async_set_guardian(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disable the guardian (an intervention in progress ends)."""
        await self.coordinator.controller.async_set_guardian(False)


class GuestsSwitch(TankWiseEntity, SwitchEntity):
    """Guests at home: more demand until its end, and atypical days.

    While it is on the forecast and the appointments are raised by the extra
    people, and each day is left out of the usage profile. It goes off by
    itself at the end set (23:59 of the next day when none was set).
    """

    _platform = "switch"
    _attr_translation_key = "guests"

    @property
    def is_on(self) -> bool:
        """Return True while the guests mode is on."""
        return self.coordinator.guests.enabled

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Until when, and what the mode adds."""
        coordinator = self.coordinator
        until = coordinator.guests.until
        return {
            "until": dt_util.as_local(until).isoformat() if until else None,
            "extra_people": int(coordinator.settings[SETTING_GUESTS_EXTRA_PEOPLE]),
            "extra_kwh_per_day": round(coordinator.data.guests_extra_kwh, 2),
            "appointment_factor": round(coordinator.data.guests_factor, 2),
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Switch the guests mode on."""
        await self.coordinator.async_set_guests(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Switch the guests mode off."""
        await self.coordinator.async_set_guests(False)


class AntiLegionellaSwitch(TankWiseEntity, SwitchEntity):
    """Weekly anti-legionella cycle: 60 °C or more for an hour."""

    _platform = "switch"
    _attr_translation_key = "anti_legionella"
    _attr_entity_category = EntityCategory.CONFIG

    @property
    def is_on(self) -> bool:
        """Return True when the cycle is planned."""
        return self.coordinator.planner.anti_legionella

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Plan the weekly cycle."""
        await self.coordinator.async_set_anti_legionella(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Do not plan it."""
        await self.coordinator.async_set_anti_legionella(False)
