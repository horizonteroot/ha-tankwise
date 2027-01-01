"""Services of TankWise."""

from __future__ import annotations

from datetime import datetime

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import (
    HomeAssistant,
    ServiceCall,
    ServiceResponse,
    SupportsResponse,
    callback,
)
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.service import async_register_admin_service
from homeassistant.util import dt as dt_util
import voluptuous as vol

from .const import (
    ATTR_CONFIG_ENTRY_ID,
    ATTR_CUTOFF_TEMPERATURE,
    ATTR_DATE,
    ATTR_DURATION,
    ATTR_END,
    ATTR_IMMERSION,
    ATTR_INDEX,
    ATTR_LITERS,
    ATTR_PART,
    ATTR_RATED_POWER,
    ATTR_START,
    ATTR_TEMPERATURE,
    ATTR_VALUE,
    ATTR_VOLUME,
    DOMAIN,
    PART_ALL,
    RESET_PARTS,
    SERVICE_BOOST,
    SERVICE_CANCEL_BOOST,
    SERVICE_DISCARD_CUTOFF_SAMPLE,
    SERVICE_DISCARD_LAST_CUTOFF_SAMPLE,
    SERVICE_GET_PLAN,
    SERVICE_INVALIDATE_FLOW_DATA,
    SERVICE_MARK_ATYPICAL_DAY,
    SERVICE_REIMPORT_HISTORY,
    SERVICE_REPLAN,
    SERVICE_RESET_CUTOFF_CALIBRATION,
    SERVICE_RESET_LEARNING,
    SERVICE_RESET_OUTLET_CALIBRATION,
    SERVICE_RESET_USABLE_FACTOR,
    SERVICE_UNMARK_ATYPICAL_DAY,
)
from .coordinator import TankWiseConfigEntry
from .diagnostics import plan_report
from .transfer import answers_to

RESET_LEARNING_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string,
        vol.Optional(ATTR_PART, default=PART_ALL): vol.In(RESET_PARTS),
        vol.Optional(ATTR_VOLUME): vol.All(
            vol.Coerce(int), vol.Range(min=10, max=1000)
        ),
        vol.Optional(ATTR_RATED_POWER): vol.All(
            vol.Coerce(int), vol.Range(min=100, max=6000)
        ),
        vol.Optional(ATTR_CUTOFF_TEMPERATURE): vol.All(
            vol.Coerce(float), vol.Range(min=35, max=85)
        ),
    }
)


REPLAN_SCHEMA = vol.Schema({vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string})
ATYPICAL_DAY_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string,
        vol.Optional(ATTR_DATE): cv.date,
    }
)
INVALIDATE_FLOW_DATA_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string,
        vol.Required(ATTR_START): cv.datetime,
        vol.Required(ATTR_END): cv.datetime,
    }
)
GET_PLAN_SCHEMA = REPLAN_SCHEMA
RESET_OUTLET_CALIBRATION_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string,
        vol.Optional(ATTR_IMMERSION, default=False): cv.boolean,
    }
)
BOOST_SCHEMA = vol.Schema(
    {
        vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string,
        vol.Exclusive(ATTR_TEMPERATURE, "target"): vol.All(
            vol.Coerce(float), vol.Range(min=30, max=90)
        ),
        vol.Exclusive(ATTR_LITERS, "target"): vol.All(
            vol.Coerce(float), vol.Range(min=1, max=500)
        ),
        vol.Optional(ATTR_DURATION): vol.All(
            vol.Coerce(float), vol.Range(min=0, max=480)
        ),
    }
)


DISCARD_CUTOFF_SAMPLE_SCHEMA = vol.All(
    vol.Schema(
        {
            vol.Optional(ATTR_CONFIG_ENTRY_ID): cv.string,
            vol.Exclusive(ATTR_INDEX, "sample"): vol.Coerce(int),
            vol.Exclusive(ATTR_VALUE, "sample"): vol.Coerce(float),
        }
    ),
    cv.has_at_least_one_key(ATTR_INDEX, ATTR_VALUE),
)


def _loaded_entries(
    hass: HomeAssistant, call: ServiceCall
) -> list[TankWiseConfigEntry]:
    """Return the entries a service call applies to."""
    entries: list[TankWiseConfigEntry] = [
        entry
        for entry in hass.config_entries.async_entries(DOMAIN)
        if entry.state is ConfigEntryState.LOADED
    ]
    if entry_id := call.data.get(ATTR_CONFIG_ENTRY_ID):
        entries = [entry for entry in entries if answers_to(entry, entry_id)]
        if not entries:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="entry_not_loaded",
                translation_placeholders={"entry_id": entry_id},
            )
    return entries


def _local(moment: datetime) -> datetime:
    """A time without a time zone is local time (as the UI sends it), in UTC."""
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=dt_util.get_default_time_zone())
    return dt_util.as_utc(moment)


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register the TankWise services."""

    async def _reset_learning(call: ServiceCall) -> None:
        for entry in _loaded_entries(hass, call):
            await entry.runtime_data.async_reset_learning(
                call.data[ATTR_PART],
                volume=call.data.get(ATTR_VOLUME),
                rated_power=call.data.get(ATTR_RATED_POWER),
                cutoff_temperature=call.data.get(ATTR_CUTOFF_TEMPERATURE),
            )

    # Administrators only: it forgets what was learned and, for the tank,
    # writes the volume, the power and the cut-off temperature of the options.
    # A call with no user (an automation, a script) is let through.
    async_register_admin_service(
        hass, DOMAIN, SERVICE_RESET_LEARNING, _reset_learning, RESET_LEARNING_SCHEMA
    )

    async def _replan(call: ServiceCall) -> None:
        for entry in _loaded_entries(hass, call):
            await entry.runtime_data.async_replan("service")

    hass.services.async_register(DOMAIN, SERVICE_REPLAN, _replan, REPLAN_SCHEMA)

    async def _atypical_day(call: ServiceCall) -> ServiceResponse:
        """Leave a day out of the usage profile (today by default), or back."""
        atypical = call.service == SERVICE_MARK_ATYPICAL_DAY
        day = call.data.get(ATTR_DATE) or dt_util.now().date()
        result = {}
        for entry in _loaded_entries(hass, call):
            coordinator = entry.runtime_data
            changed = await coordinator.async_mark_atypical_day(day, atypical=atypical)
            result[entry.entry_id] = {
                "date": day.isoformat(),
                "changed": changed,
                "atypical_days": [
                    item.isoformat() for item in coordinator.demand.atypical_days
                ],
            }
        return result if call.return_response else None

    for service in (SERVICE_MARK_ATYPICAL_DAY, SERVICE_UNMARK_ATYPICAL_DAY):
        hass.services.async_register(
            DOMAIN,
            service,
            _atypical_day,
            ATYPICAL_DAY_SCHEMA,
            supports_response=SupportsResponse.OPTIONAL,
        )

    async def _get_plan(call: ServiceCall) -> ServiceResponse:
        return {
            "plans": [
                {
                    "config_entry_id": entry.entry_id,
                    "name": entry.title,
                    **plan_report(entry.runtime_data),
                }
                for entry in _loaded_entries(hass, call)
            ]
        }

    hass.services.async_register(
        DOMAIN,
        SERVICE_GET_PLAN,
        _get_plan,
        GET_PLAN_SCHEMA,
        supports_response=SupportsResponse.ONLY,
    )

    async def _reimport_history(call: ServiceCall) -> None:
        running = [
            entry.title
            for entry in _loaded_entries(hass, call)
            if not entry.runtime_data.async_start_bootstrap()
        ]
        if running:
            # The others were started; these were already importing.
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="history_import_running",
                translation_placeholders={"names": ", ".join(running)},
            )

    hass.services.async_register(
        DOMAIN, SERVICE_REIMPORT_HISTORY, _reimport_history, REPLAN_SCHEMA
    )

    async def _boost(call: ServiceCall) -> None:
        for entry in _loaded_entries(hass, call):
            await entry.runtime_data.controller.async_start_boost(
                temperature=call.data.get(ATTR_TEMPERATURE),
                liters=call.data.get(ATTR_LITERS),
                duration=call.data.get(ATTR_DURATION),
            )

    hass.services.async_register(DOMAIN, SERVICE_BOOST, _boost, BOOST_SCHEMA)

    async def _discard(
        call: ServiceCall, *, index: int | None, value: float | None
    ) -> ServiceResponse:
        results = []
        for entry in _loaded_entries(hass, call):
            coordinator = entry.runtime_data
            try:
                removed = await coordinator.async_discard_cutoff_sample(
                    index=index, value=value
                )
            except ValueError as err:
                samples = coordinator.model.cutoff_samples
                raise ServiceValidationError(
                    translation_domain=DOMAIN,
                    translation_key="cutoff_sample_not_found",
                    translation_placeholders={
                        "name": entry.title,
                        "samples": ", ".join(f"{sample:.1f}" for sample in samples)
                        or "-",
                    },
                ) from err
            results.append(
                {
                    "config_entry_id": entry.entry_id,
                    "name": entry.title,
                    "removed": round(removed, 2),
                    "cutoff_samples": [
                        round(sample, 2) for sample in coordinator.model.cutoff_samples
                    ],
                }
            )
        return {"results": results}

    async def _discard_last(call: ServiceCall) -> ServiceResponse:
        return await _discard(call, index=-1, value=None)

    hass.services.async_register(
        DOMAIN,
        SERVICE_DISCARD_LAST_CUTOFF_SAMPLE,
        _discard_last,
        REPLAN_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )

    async def _discard_sample(call: ServiceCall) -> ServiceResponse:
        return await _discard(
            call, index=call.data.get(ATTR_INDEX), value=call.data.get(ATTR_VALUE)
        )

    hass.services.async_register(
        DOMAIN,
        SERVICE_DISCARD_CUTOFF_SAMPLE,
        _discard_sample,
        DISCARD_CUTOFF_SAMPLE_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )

    async def _reset_usable_factor(call: ServiceCall) -> ServiceResponse:
        results = []
        for entry in _loaded_entries(hass, call):
            coordinator = entry.runtime_data
            removed = await coordinator.async_reset_usable_factor()
            results.append(
                {
                    "config_entry_id": entry.entry_id,
                    "name": entry.title,
                    "samples_removed": removed,
                    "usable_factor": round(coordinator.data.tank.usable_factor, 3)
                    if coordinator.data
                    else None,
                }
            )
        return {"results": results}

    hass.services.async_register(
        DOMAIN,
        SERVICE_RESET_USABLE_FACTOR,
        _reset_usable_factor,
        REPLAN_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )

    async def _reset_outlet_calibration(call: ServiceCall) -> ServiceResponse:
        results = []
        for entry in _loaded_entries(hass, call):
            coordinator = entry.runtime_data
            removed = await coordinator.async_reset_outlet_calibration(
                immersion=call.data[ATTR_IMMERSION]
            )
            calibration = coordinator.model.outlet_calibration
            results.append(
                {
                    "config_entry_id": entry.entry_id,
                    "name": entry.title,
                    "samples_removed": removed,
                    "calibrated": calibration.calibrated,
                    "gain": calibration.gain,
                    "immersion": calibration.immersion,
                }
            )
        return {"results": results}

    hass.services.async_register(
        DOMAIN,
        SERVICE_RESET_OUTLET_CALIBRATION,
        _reset_outlet_calibration,
        RESET_OUTLET_CALIBRATION_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )

    async def _reset_cutoff_calibration(call: ServiceCall) -> ServiceResponse:
        results = []
        for entry in _loaded_entries(hass, call):
            removed = await entry.runtime_data.async_reset_cutoff_calibration()
            results.append(
                {"config_entry_id": entry.entry_id, "name": entry.title, **removed}
            )
        return {"results": results}

    hass.services.async_register(
        DOMAIN,
        SERVICE_RESET_CUTOFF_CALIBRATION,
        _reset_cutoff_calibration,
        REPLAN_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )

    async def _invalidate_flow_data(call: ServiceCall) -> ServiceResponse:
        start, end = (_local(call.data[key]) for key in (ATTR_START, ATTR_END))
        if end <= start:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="invalid_interval"
            )
        results = []
        for entry in _loaded_entries(hass, call):
            coordinator = entry.runtime_data
            summary = await coordinator.async_invalidate_flow_data(start, end)
            results.append(
                {"config_entry_id": entry.entry_id, "name": entry.title, **summary}
            )
        return {"results": results}

    hass.services.async_register(
        DOMAIN,
        SERVICE_INVALIDATE_FLOW_DATA,
        _invalidate_flow_data,
        INVALIDATE_FLOW_DATA_SCHEMA,
        supports_response=SupportsResponse.OPTIONAL,
    )

    async def _cancel_boost(call: ServiceCall) -> None:
        for entry in _loaded_entries(hass, call):
            await entry.runtime_data.controller.async_cancel_boost()

    hass.services.async_register(
        DOMAIN, SERVICE_CANCEL_BOOST, _cancel_boost, REPLAN_SCHEMA
    )
