"""Date and time entities: when the guests mode ends."""

from __future__ import annotations

from datetime import datetime

from homeassistant.components.datetime import DateTimeEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .coordinator import TankWiseConfigEntry
from .entity import TankWiseEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TankWiseConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the date and time entities."""
    async_add_entities([GuestsUntil(entry.runtime_data, "guests_until")])


class GuestsUntil(TankWiseEntity, DateTimeEntity):
    """When the guests mode switches itself off.

    Unknown while the mode is off and no end was set: switched on like that,
    the mode ends at 23:59 of the next day and this shows it.
    """

    _platform = "datetime"
    _attr_translation_key = "guests_until"

    @property
    def native_value(self) -> datetime | None:
        """Return the end of the guests mode."""
        return self.coordinator.guests.until

    async def async_set_value(self, value: datetime) -> None:
        """Set the end of the guests mode."""
        await self.coordinator.async_set_guests_until(value)
        self.async_write_ha_state()
