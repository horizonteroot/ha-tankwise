"""Buttons: boost, cancel boost, replan, import the history again and reset the
outlet probe calibration."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import DOMAIN
from .coordinator import TankWiseConfigEntry
from .entity import TankWiseEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: TankWiseConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the buttons."""
    coordinator = entry.runtime_data
    async_add_entities(
        [
            BoostButton(coordinator, "boost"),
            CancelBoostButton(coordinator, "cancel_boost"),
            ReplanButton(coordinator, "replan"),
            ReimportHistoryButton(coordinator, "reimport_history"),
            ResetOutletCalibrationButton(coordinator, "reset_outlet_calibration"),
            ResetCutoffCalibrationButton(coordinator, "reset_cutoff_calibration"),
            MarkTodayAtypicalButton(coordinator, "mark_today_atypical"),
        ]
    )


class BoostButton(TankWiseEntity, ButtonEntity):
    """Heat now; pressed again while the boost runs, cancel it."""

    _platform = "button"
    _attr_translation_key = "boost"

    async def async_press(self) -> None:
        """Start or cancel the boost."""
        await self.coordinator.controller.async_toggle_boost()


class CancelBoostButton(TankWiseEntity, ButtonEntity):
    """Cancel the boost in progress."""

    _platform = "button"
    _attr_translation_key = "cancel_boost"

    async def async_press(self) -> None:
        """Cancel the boost."""
        await self.coordinator.controller.async_cancel_boost()


class ReplanButton(TankWiseEntity, ButtonEntity):
    """Compute the heating plan now."""

    _platform = "button"
    _attr_translation_key = "replan"

    async def async_press(self) -> None:
        """Replan."""
        await self.coordinator.async_replan("button")


class ReimportHistoryButton(TankWiseEntity, ButtonEntity):
    """Import the recorder history again (merged with what was learned)."""

    _platform = "button"
    _attr_translation_key = "reimport_history"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    async def async_press(self) -> None:
        """Start the import in the background (an error if already running)."""
        if not self.coordinator.async_start_bootstrap():
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="history_import_running",
                translation_placeholders={"names": self.coordinator.config_entry.title},
            )


class ResetOutletCalibrationButton(TankWiseEntity, ButtonEntity):
    """The outlet probe was moved or replaced: calibrate it again."""

    _platform = "button"
    _attr_translation_key = "reset_outlet_calibration"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    async def async_press(self) -> None:
        """Forget the gain and its samples (the probe is not used until then)."""
        await self.coordinator.async_reset_outlet_calibration()


class ResetCutoffCalibrationButton(TankWiseEntity, ButtonEntity):
    """The tank probe was replaced: learn the thermostat cut-off again."""

    _platform = "button"
    _attr_translation_key = "reset_cutoff_calibration"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    async def async_press(self) -> None:
        """Forget the cut-off and what depends on the tank probe."""
        await self.coordinator.async_reset_cutoff_calibration()


class MarkTodayAtypicalButton(TankWiseEntity, ButtonEntity):
    """Today is not a usual day: leave it out of the usage profile."""

    _platform = "button"
    _attr_translation_key = "mark_today_atypical"

    async def async_press(self) -> None:
        """Mark today as an atypical day."""
        await self.coordinator.async_mark_atypical_day(None, atypical=True)
