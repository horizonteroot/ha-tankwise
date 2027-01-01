"""Heating plan in Home Assistant: prices, replanning, accounting and logbook.

The plan is computed again at every 15-minute slot and when something that
matters changes (tomorrow's prices arrive, a draw ends, the mode, occupancy,
an appointment or a setting changes, or the tank drifts from the plan). The
optimiser runs in the executor.

The decisions of the plan are accounted as they would have been executed
(planned cost, rescue recharges) and external orders on the regulator manual
mode that contradict the plan are logged. The controller (:mod:`.controller`)
executes the plan in the modes that act.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
import logging
import math
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant, State
from homeassistant.util import dt as dt_util

from .const import (
    CONF_AMBIENT_TEMPERATURE,
    CONF_ANTI_LEGIONELLA_AWAY,
    CONF_ANTI_LEGIONELLA_RETURN,
    CONF_APPOINTMENT_MARGIN_AT_GOOD_PRICE,
    CONF_BILLING_DAY,
    CONF_ENERGY_TERM_FACTOR,
    CONF_GRID_EXPORT_SENSOR,
    CONF_GRID_IMPORT_SENSOR,
    CONF_INJECTION_PRICE_SENSOR,
    CONF_OCCUPANCY_ENTITY,
    CONF_PRICE_SENSOR,
    CONF_REFERENCE_THERMOSTAT_HYSTERESIS,
    CONF_REFERENCE_THERMOSTAT_TEMPERATURE,
    CONF_RESCUE,
    CONF_RESCUE_MARGIN_LITERS,
    CONF_RESERVED_SURPLUS_ENTITY,
    CONF_SOLAR_DEVIATION_MINUTES,
    CONF_SOLAR_DEVIATION_THRESHOLD,
    CONF_SOLAR_FORECAST_ENTRIES,
    CONF_SOLAR_PRODUCTION_SENSOR,
    CONF_VOLUME,
    DEFAULT_MODE,
    REPLAN_DEVIATION,
    SETTING_COMFORT_MIN_TEMPERATURE,
    SETTING_MAX_TEMPERATURE,
    SETTING_RESERVE_LITERS,
    SETTING_SURPLUS_VALUE,
    SURPLUS_EXPORT_W,
)
from .coordination import MESSAGE_SURPLUS_FORECAST
from .messages import log, message
from .model.away import AwayChange, AwayTracker
from .model.compensation import (
    CompensationEstimate,
    CompensationTracker,
    billing_period,
    free_surplus_values,
)
from .model.forecast_correction import ForecastCorrection
from .model.ledger import Ledger
from .model.legionella import (
    SUNNY_SHARE,
    AwayPolicy,
    LegionellaTracker,
    choose_return_time,
    choose_time,
    heating_slots,
    return_cycle_due,
    target_temperature,
)
from .model.optimizer import Plan, PlanInput, PlanSlot, optimise
from .model.planning import HORIZON_SLOTS, Mode, build_plan_input, is_away
from .model.prices import DayPrices, SlotPrices, parse_hourly_prices, slot_prices
from .model.recalibration import (
    FILL_MARGIN,
    FULL_CHARGE_SOON,
    SOURCE_ANTI_LEGIONELLA,
    SOURCE_FULL_CHARGE,
    SOURCE_GRID,
    SOURCE_SUN,
    first_difference,
    full_charge_slot,
    stretch_energy,
)
from .model.reference import Reference
from .model.solar import (
    SolarModel,
    extend_forecast,
    parse_reserved_surplus,
    slot_surplus,
    subtract_reserve,
)
from .solar_forecast import async_hourly_forecast

if TYPE_CHECKING:
    from .coordinator import TankReadings, TankWiseCoordinator
    from .model.demand import DemandForecast
    from .model.tank import TankState

_LOGGER = logging.getLogger(__name__)

SLOT = timedelta(minutes=15)
# Grid energy (kWh) the surplus must save for the request to be high priority.
SOLAR_NEEDED_KWH = 0.1
PRIORITY_HIGH = "high"
PRIORITY_LOW = "low"
PRIORITY_NONE = "none"
# State of the anti-legionella protection (the Anti-legionella status sensor).
LEGIONELLA_DISABLED = "disabled"
LEGIONELLA_WEEKLY = "weekly"
LEGIONELLA_RETURN_PENDING = "return_pending"
LEGIONELLA_AWAY_PREFIX = "away_"
LEGIONELLA_STATES = (
    LEGIONELLA_DISABLED,
    LEGIONELLA_WEEKLY,
    LEGIONELLA_RETURN_PENDING,
    *(f"{LEGIONELLA_AWAY_PREFIX}{policy.value}" for policy in AwayPolicy),
)


def slot_start(moment: datetime) -> datetime:
    """Return the local start of the 15-minute slot containing ``moment``."""
    local = dt_util.as_local(moment)
    return local.replace(
        minute=local.minute - local.minute % 15, second=0, microsecond=0
    )


class Planner:
    """Plan, accounting and logbook of one TankWise entry."""

    def __init__(self, coordinator: TankWiseCoordinator) -> None:
        """Initialise the planner."""
        self.coordinator = coordinator
        self.hass: HomeAssistant = coordinator.hass
        self.mode = Mode(DEFAULT_MODE)
        self.compensation_cap = False
        # Automatic compensation cap: hourly export and import of the period.
        self.compensation = CompensationTracker()
        self.compensation_estimate: CompensationEstimate | None = None
        self._free_surplus = False
        self.plan: Plan | None = None
        self.plan_computed: datetime | None = None
        self.plan_reason: str | None = None
        self.prices: SlotPrices | None = None
        self.ledger = Ledger(dt_util.get_default_time_zone())
        # The same heater with a plain thermostat, simulated next to the
        # real one: what the saving is measured against.
        self.reference = Reference(dt_util.get_default_time_zone())
        self.solar = SolarModel(dt_util.get_default_time_zone())
        # Summed solar production forecast, kWh per local hour start.
        self.solar_forecast: dict[datetime, float] | None = None
        # The forecast of today corrected with the production really seen,
        # the factor the plan in force counts on and the surplus it expects
        # in each of its slots (kWh, already corrected).
        self.correction = ForecastCorrection(dt_util.get_default_time_zone())
        self.solar_factor = 1.0
        self.expected_solar: list[float] = []
        self.anti_legionella = True
        self.legionella = LegionellaTracker()
        self._legionella_impossible = False
        # Home away (occupancy off, or the holiday mode): its changes and
        # the return cycle that follows a long absence.
        self.away = AwayTracker()
        self.is_away = False
        # The plan needs the surplus for comfort (SolarSplit priority).
        self.solar_needed = False
        # Surplus SolarSplit reserves for the loads ahead of the water heater
        # (W per local hour start), and whether the plan in force counts on
        # the whole surplus: with the reserve it would be at risk, and while
        # it is at risk SolarSplit gives the water heater priority.
        self.reserved_surplus: dict[datetime, float] = {}
        # Where it came from: "protocol" (cooperative mode with SolarSplit),
        # "entity" (the Reserved surplus sensor) or None (no reserve known).
        self.reserve_source: str | None = None
        self.solar_priority = False
        self._requested: str | None = "start"
        self._tomorrow_known: bool | None = None
        self._draws = 0
        self._last_energy: float | None = None
        self._last_power: float | None = None
        self._last_time: datetime | None = None
        self._logged_rescues: set[str] = set()

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def restore(self, data: dict[str, Any]) -> None:
        """Restore the control state and the ledger."""
        try:
            self.mode = Mode(data.get("mode", DEFAULT_MODE))
        except ValueError:
            self.mode = Mode(DEFAULT_MODE)
        self.compensation_cap = bool(data.get("compensation_cap", False))
        if compensation := data.get("compensation"):
            try:
                self.compensation = CompensationTracker.from_dict(compensation)
            except (ValueError, TypeError, IndexError) as err:
                _LOGGER.warning("Discarding stored compensation accounting: %s", err)
        if ledger := data.get("ledger"):
            try:
                self.ledger = Ledger.from_dict(ledger, self.ledger.tz)
            except ValueError as err:
                _LOGGER.warning("Discarding stored cost accounting: %s", err)
        if reference := data.get("reference"):
            try:
                self.reference = Reference.from_dict(reference, self.ledger.tz)
            except ValueError as err:
                _LOGGER.warning("Discarding stored reference thermostat: %s", err)
        self.anti_legionella = bool(data.get("anti_legionella", True))
        if legionella := data.get("legionella"):
            try:
                self.legionella = LegionellaTracker.from_dict(legionella)
            except ValueError as err:
                _LOGGER.warning("Discarding stored anti-legionella state: %s", err)
        if away := data.get("away"):
            try:
                self.away = AwayTracker.from_dict(away)
            except ValueError as err:
                _LOGGER.warning("Discarding stored away state: %s", err)
        if solar := data.get("solar"):
            try:
                self.solar = SolarModel.from_dict(solar, self.ledger.tz)
            except ValueError as err:
                _LOGGER.warning("Discarding stored solar model: %s", err)

    def as_dict(self) -> dict[str, Any]:
        """Return the persistent control state."""
        return {
            "mode": self.mode.value,
            "compensation_cap": self.compensation_cap,
            "compensation": self.compensation.as_dict(),
            "ledger": self.ledger.as_dict(),
            "reference": self.reference.as_dict(),
            "solar": self.solar.as_dict(),
            "anti_legionella": self.anti_legionella,
            "legionella": self.legionella.as_dict(),
            "away": self.away.as_dict(),
        }

    # ------------------------------------------------------------------
    # Requests
    # ------------------------------------------------------------------

    def request(self, reason: str) -> None:
        """Ask for a new plan at the next update."""
        self._requested = reason

    # ------------------------------------------------------------------
    # Prices
    # ------------------------------------------------------------------

    def _day_prices(
        self, entity_id: str | None, today
    ) -> tuple[DayPrices | None, float | None]:
        if not entity_id:
            return None, None
        state: State | None = self.hass.states.get(entity_id)
        if state is None:
            return None, None
        try:
            current = float(state.state)
        except ValueError:
            current = None
        return parse_hourly_prices(state.attributes, today), current

    def _slot_prices(self, start: datetime) -> SlotPrices | None:
        coordinator = self.coordinator
        today = start.date()
        buy, current = self._day_prices(
            coordinator.config_entry.data.get(CONF_PRICE_SENSOR), today
        )
        if buy is None:
            return None
        injection, _ = self._day_prices(
            coordinator.config_entry.options.get(CONF_INJECTION_PRICE_SENSOR), today
        )
        return slot_prices(
            start,
            HORIZON_SLOTS,
            start.tzinfo,
            buy=buy,
            injection=injection,
            fixed_surplus_value=coordinator.settings[SETTING_SURPLUS_VALUE],
            compensation_cap_reached=self.compensation_cap,
            current_buy=current,
        )

    # ------------------------------------------------------------------
    # Update
    # ------------------------------------------------------------------

    def current_slot(self, now: datetime) -> PlanSlot | None:
        """Return the slot of the plan containing ``now``."""
        if self.plan is None:
            return None
        start = slot_start(now)
        for slot in self.plan.slots:
            if slot.start == start:
                return slot
        return None

    async def async_update(
        self,
        now: datetime,
        readings: TankReadings,
        tank: TankState,
        forecast: DemandForecast,
        workdays: dict,
        *,
        maintenance: bool = False,
    ) -> None:
        """Account the real cost and replan when needed.

        In a maintenance window the plan in force is kept (no replan for a
        deviation or a draw the restarting devices may have caused, so no
        rescue recharge either); it is made again once the window ends.
        """
        start = slot_start(now)
        self.prices = self._slot_prices(start)
        self._update_compensation(now, readings)
        energy, from_surplus = self._account_real(now, readings)
        self._update_reference(now, readings, tank, energy, from_surplus)
        await self._async_update_solar(now, readings, energy if from_surplus else 0.0)
        self.update_reserved_surplus()
        if self.legionella.update(now, readings.temperature):
            self.log("anti_legionella_done")
            self.request("legionella")
        await self._async_update_away(now, readings)

        reason = (
            None
            if maintenance and self.plan is not None
            else self._replan_reason(start, tank)
        )
        if self.mode is Mode.OFF:
            self.plan = None
        elif reason is not None and tank.available and self.prices is not None:
            await self._async_replan(start, reason, readings, tank, forecast, workdays)
        elif self.prices is None:
            self.plan = None

        if self.plan is not None and (slot := self.current_slot(now)) is not None:
            self.ledger.commit_slot(
                slot.start, grid_kwh=slot.grid_kwh, cost=slot.cost, rescue=slot.rescue
            )

    # ------------------------------------------------------------------
    # Home away and the return cycle
    # ------------------------------------------------------------------

    @property
    def away_policy(self) -> AwayPolicy:
        """Return the anti-legionella policy while the home is away."""
        try:
            return AwayPolicy(self.coordinator.parameters[CONF_ANTI_LEGIONELLA_AWAY])
        except ValueError:
            return AwayPolicy.OFF

    @property
    def legionella_status(self) -> str:
        """Return what the anti-legionella protection is doing now."""
        if not self.anti_legionella:
            return LEGIONELLA_DISABLED
        if self.away.return_pending:
            return LEGIONELLA_RETURN_PENDING
        if self.is_away:
            return f"{LEGIONELLA_AWAY_PREFIX}{self.away_policy.value}"
        return LEGIONELLA_WEEKLY

    async def _async_update_away(self, now: datetime, readings: TankReadings) -> None:
        """Follow the absences; plan and close the return cycle.

        One logbook entry when the home is left, with the policy in force;
        nothing is repeated while the absence lasts. When somebody is back
        and the last cycle is older than a week, the return cycle stays
        pending until the probe has done it: then the notice goes out, once.
        """
        coordinator = self.coordinator
        self.is_away = is_away(self.mode, readings.occupancy)
        known = (
            self.mode is Mode.HOLIDAY
            or readings.occupancy is not None
            or not coordinator.config_entry.options.get(CONF_OCCUPANCY_ENTITY)
        )
        change = self.away.update(now, away=self.is_away, known=known)
        if change is AwayChange.LEFT:
            self.log(
                f"away_legionella_{self.away_policy.value}"
                if self.anti_legionella
                else "away_no_grid"
            )
            self.request("away")
        elif change is AwayChange.RETURNED:
            last = self.legionella.last_cycle
            if (
                self.anti_legionella
                and coordinator.parameters[CONF_ANTI_LEGIONELLA_RETURN]
                and return_cycle_due(last, now)
            ):
                self.away.start_return(now)
                if last is None:
                    self.log("return_cycle_planned_unknown")
                else:
                    self.log("return_cycle_planned", days=f"{(now - last).days}")
            self.request("return")
        if not self.away.return_pending:
            return
        if not (
            self.anti_legionella and coordinator.parameters[CONF_ANTI_LEGIONELLA_RETURN]
        ):
            self.away.cancel_return()  # switched off meanwhile
            self.request("legionella")
        elif self.away.finish_return(self.legionella.last_cycle):
            self.log("return_cycle_done")
            self.request("legionella")
            await coordinator.notifier.async_return_flush()

    @property
    def free_surplus(self) -> float:
        """Compensation (€) that will not be paid this period: surplus for free.

        0 with the cap switch on (all the surplus is already free) or without
        the grid meters and the injection price.
        """
        estimate = self.compensation_estimate
        if self.compensation_cap or estimate is None:
            return 0.0
        return estimate.excess

    def _update_compensation(self, now: datetime, readings: TankReadings) -> None:
        """Account the grid energy of the period and estimate the cap."""
        coordinator = self.coordinator
        options = coordinator.config_entry.options
        if not (
            options.get(CONF_GRID_IMPORT_SENSOR)
            and options.get(CONF_GRID_EXPORT_SENSOR)
            and options.get(CONF_INJECTION_PRICE_SENSOR)
        ):
            self.compensation_estimate = None
            return
        utc = dt_util.as_utc(now)
        self.compensation.add_reading(
            utc,
            readings.grid_import,
            readings.grid_export,
            readings.price,
            readings.injection_price,
        )
        period = billing_period(
            utc, self.ledger.tz, int(coordinator.parameters[CONF_BILLING_DAY])
        )
        self.compensation_estimate = self.compensation.estimate(
            utc, period, float(coordinator.parameters[CONF_ENERGY_TERM_FACTOR])
        )
        free = self.free_surplus > 0
        if free != self._free_surplus:
            self._free_surplus = free
            self.request("compensation")

    def _replan_reason(self, start: datetime, tank: TankState) -> str | None:
        reason = self._requested
        draws = len(self.coordinator.model.consumptions)
        if reason is None and draws != self._draws:
            reason = "draw"
        if (
            reason is None
            and self.prices is not None
            and (self.prices.tomorrow_known != self._tomorrow_known)
        ):
            reason = "prices"
        if reason is None and (self.plan is None or self.plan.slots[0].start != start):
            reason = "slot"
        if (
            reason is None
            and self.plan is not None
            and tank.equivalent_temperature is not None
            and abs(self.plan.slots[0].temperature - tank.equivalent_temperature)
            > REPLAN_DEVIATION
        ):
            reason = "deviation"
        self._draws = draws
        return reason

    async def _async_replan(
        self,
        start: datetime,
        reason: str,
        readings: TankReadings,
        tank: TankState,
        forecast: DemandForecast,
        workdays: dict,
    ) -> None:
        coordinator = self.coordinator
        assert self.prices is not None and tank.equivalent_temperature is not None
        params = coordinator.tank_params_at(start)
        ambient = (
            readings.ambient_temperature
            if readings.ambient_temperature is not None
            else params.ambient_temperature
        )
        # The sun of the rest of today, as the production says it is going.
        self.solar_factor = self.correction.planned()
        data = build_plan_input(
            start=start,
            tz=start.tzinfo,
            mode=self.mode,
            temperature=tank.equivalent_temperature,
            volume_l=params.volume_l,
            mains_temperature=tank.mains_temperature,
            ambient_temperature=ambient,
            # Stratified tank: the energy floor is the mains water, and the
            # useful litres are those of the layers above comfort.
            comfort_temperature=tank.mains_temperature
            if tank.stratified
            else tank.useful_floor_temperature,
            shower_temperature=params.shower_temperature,
            # The mean of a full tank: the cut-off, less what a probe in the
            # sheath reads above the water.
            max_temperature=min(
                tank.full,
                coordinator.settings[SETTING_MAX_TEMPERATURE],
            ),
            heater_power_w=tank.heater_power_w,
            capacity_factor=tank.capacity_factor,
            usable_factor=tank.usable_factor,
            ua_w_per_k=tank.ua_w_per_k,
            prices=self.prices,
            forecast=forecast,
            appointments=coordinator.appointments,
            # With guests, the blocks that start before they leave ask for
            # more litres.
            guests=coordinator.guests_raise,
            guardian_liters=coordinator.guardian_liters,
            optional_margin=bool(
                coordinator.parameters[CONF_APPOINTMENT_MARGIN_AT_GOOD_PRICE]
            ),
            drawn=coordinator.drawn_between,
            workdays=workdays,
            occupied=readings.occupancy,
            reserve_liters=coordinator.settings[SETTING_RESERVE_LITERS],
            rescue=bool(coordinator.parameters[CONF_RESCUE]),
            rescue_margin_liters=float(
                coordinator.parameters[CONF_RESCUE_MARGIN_LITERS]
            ),
            solar_kwh=self.expected_surplus(
                start, tank.heater_power_w, self.reserved_surplus
            ),
            stratified=tank.stratified,
            # The useful layers: above the shower temperature plus its margin,
            # and after shortages hotter still.
            comfort_min_temperature=params.useful_threshold + tank.margin_temperature,
            top_excess=(
                tank.top_temperature - tank.equivalent_temperature
                if tank.top_temperature is not None
                else 0.0
            ),
            margin_liters=tank.margin_liters,
            mixing_tau_hours=tank.mixing_tau_hours,
            usable_curve=tank.usable_curve,
            # Two layers (a probe in the sheath with a hot water meter): the
            # plan counts the litres as the sensor of the water available.
            cold_liters=tank.thermocline_liters,
            usable_factor_now=tank.usable_factor_now,
            usable_curve_measured=tank.usable_curve_measured,
            hot_measured_hours=tank.hot_measured_hours,
        )
        if data is None:
            self.plan = None
            return
        if (excess := self.free_surplus) > 0:
            # Over the compensation cap: that much surplus would be exported
            # for nothing; only the part over the cap is free, and only in the
            # slots of the current billing period.
            assert self.compensation_estimate is not None
            period_end = self.compensation_estimate.period_end
            data = replace(
                data,
                surplus_value=free_surplus_values(
                    data.surplus_value,
                    data.solar_kwh or [],
                    excess,
                    slots=math.ceil((period_end - start) / SLOT),
                ),
            )
        if (legionella := self._legionella_target(start, tank, data)) is not None:
            data = replace(data, legionella=legionella)
        manual_since = coordinator.controller.state.manual_since
        if manual_since is not None and readings.manual_mode:
            data = replace(
                data,
                initial_run_slots=math.ceil((dt_util.utcnow() - manual_since) / SLOT),
            )
        recalibration = coordinator.controller.recalibration
        forced = reason == "prices"
        evaluate = recalibration.should_evaluate(dt_util.utcnow(), force=forced)
        if (
            not evaluate
            and recalibration.own_target
            and recalibration.planned is not None
            and 0 < (index := int((recalibration.planned - start) / SLOT)) < data.slots
        ):
            # The time already chosen: kept until it is worked out again,
            # and not moved once the tank is being filled for it.
            data = replace(data, full_target=index)
        plan = await self.hass.async_add_executor_job(optimise, data)
        if evaluate:
            plan, data = await self._async_plan_recalibration(
                start, tank, data, plan, forced=forced
            )
        self.solar_priority = False
        if plan.at_risk and self.reserved_surplus:
            # SolarSplit gives the water heater priority while the plan is at
            # risk: then the whole surplus reaches it. If that covers what the
            # reserve leaves at risk, that plan is the one in force (no grid
            # bought for sun that will come), and the risk flag stays on so
            # the priority holds.
            full = replace(
                data, solar_kwh=self.expected_surplus(start, tank.heater_power_w)
            )
            with_priority = await self.hass.async_add_executor_job(optimise, full)
            if with_priority.shortfall_kwh < plan.shortfall_kwh - 1e-6 or (
                with_priority.shortfall_kwh <= plan.shortfall_kwh + 1e-6
                and with_priority.cost < plan.cost - 1e-6
            ):
                plan, data, self.solar_priority = with_priority, full, True
        self.plan = plan
        self.expected_solar = list(data.solar_kwh or [])
        self.solar_needed = await self._async_solar_needed(data)
        self.plan_computed = dt_util.utcnow()
        self.plan_reason = reason
        self._requested = None
        self._tomorrow_known = self.prices.tomorrow_known
        self._log_rescues()

    async def _async_update_solar(
        self, now: datetime, readings: TankReadings, heater_solar_kwh: float
    ) -> None:
        """Read the solar forecast and learn the base load of each hour."""
        entries = self.coordinator.config_entry.options.get(
            CONF_SOLAR_FORECAST_ENTRIES, []
        )
        tz = self.ledger.tz
        previous = self.solar_forecast
        self.solar_forecast = (
            await async_hourly_forecast(self.hass, entries, tz) if entries else None
        )
        hour = dt_util.as_local(now).replace(minute=0, second=0, microsecond=0)
        self._update_correction(now, readings, hour)
        if self.solar_forecast is None:
            if previous is not None:
                self.request("solar")
            return
        if previous is None:
            self.request("solar")
        self.solar.observe(
            now,
            forecast_kwh=self.solar_forecast.get(hour, 0.0),
            export_total_kwh=readings.grid_export,
            heater_solar_kwh=heater_solar_kwh,
        )

    def _update_correction(
        self, now: datetime, readings: TankReadings, hour: datetime
    ) -> None:
        """Follow the real production; a new plan when it leaves the plan."""
        coordinator = self.coordinator
        configured = coordinator.config_entry.options.get(CONF_SOLAR_PRODUCTION_SENSOR)
        forecast = self.solar_forecast
        self.correction.observe(
            now,
            readings.solar_production if configured else None,
            forecast.get(hour, 0.0) if forecast is not None else None,
        )
        if self.correction.deviated(
            now,
            threshold=float(coordinator.parameters[CONF_SOLAR_DEVIATION_THRESHOLD])
            / 100,
            duration=timedelta(
                minutes=float(coordinator.parameters[CONF_SOLAR_DEVIATION_MINUTES])
            ),
        ):
            self.request("solar_deviation")

    def expected_surplus_at(self, now: datetime) -> float:
        """Return the surplus (W) the plan in force expects in the slot of now."""
        plan = self.plan
        if plan is None or not plan.slots:
            return 0.0
        index = round((slot_start(now) - plan.slots[0].start) / SLOT)
        if not 0 <= index < len(self.expected_solar):
            return 0.0
        return self.expected_solar[index] / 0.25 * 1000

    def update_reserved_surplus(self) -> None:
        """Read the surplus SolarSplit reserves for loads ahead of the heater.

        In a cooperative session it comes in SolarSplit's ``surplus_forecast``
        message; otherwise (or until the first one arrives) from the Reserved
        surplus sensor, if configured.
        """
        forecast = self.coordinator.coordination.received(MESSAGE_SURPLUS_FORECAST)
        if forecast is not None:
            reserved = parse_reserved_surplus(
                {"hours": forecast.get("reserved_if_not_urgent")}
            )
            source: str | None = "protocol"
        else:
            entity_id = self.coordinator.config_entry.options.get(
                CONF_RESERVED_SURPLUS_ENTITY
            )
            state = self.hass.states.get(entity_id) if entity_id else None
            reserved = parse_reserved_surplus(state.attributes) if state else {}
            source = "entity" if state is not None else None
        self.reserve_source = source
        if reserved != self.reserved_surplus:
            self.reserved_surplus = reserved
            self.request("reserved_surplus")

    def expected_surplus(
        self,
        start: datetime,
        heater_power_w: float,
        reserved: dict[datetime, float] | None = None,
    ) -> list[float]:
        """Expected solar surplus (kWh) per plan slot from ``start``.

        ``reserved``: W per hour that loads ahead of the water heater take
        (SolarSplit's Reserved surplus), subtracted from each hour.
        """
        if (
            self.solar_forecast is None
            or not self.coordinator.diverts_surplus
            or self.coordinator.solar_blocked
        ):
            # No forecast, no regulator to send the surplus to the element,
            # or the regulator output kept off while the home is away.
            return [0.0] * HORIZON_SLOTS
        forecast = extend_forecast(
            self.correction.apply(self.solar_forecast, start),
            start + timedelta(minutes=15 * HORIZON_SLOTS),
        )
        surplus = self.solar.surplus(forecast)
        if reserved:
            surplus = subtract_reserve(surplus, reserved)
        return slot_surplus(
            surplus,
            start,
            HORIZON_SLOTS,
            slot_minutes=15,
            max_kwh=heater_power_w / 1000 * 0.25,
        )

    async def _async_solar_needed(self, data: PlanInput) -> bool:
        """Return True if, without the surplus, the plan heats more from the grid.

        Compared until the next appointment block starts (or the whole
        horizon without blocks): the surplus then replaces grid energy that
        comfort needs, not only fills the tank.
        """
        plan = self.plan
        if plan is None or not any(data.solar_kwh or []):
            return False
        without = await self.hass.async_add_executor_job(
            optimise, replace(data, solar_kwh=None)
        )
        starts = [block.start for block in plan.blocks if block.start > data.start]
        until = min(starts) if starts else plan.slots[-1].start
        grid = sum(slot.grid_kwh for slot in plan.slots if slot.start < until)
        grid_without = sum(
            slot.grid_kwh for slot in without.slots if slot.start < until
        )
        return grid_without > grid + SOLAR_NEEDED_KWH

    def power_request(self, now: datetime, tank: TankState) -> tuple[float, str]:
        """Return the surplus power TankWise wants now (W) and its priority."""
        slot = self.current_slot(now)
        if (
            self.mode is Mode.OFF
            or slot is None
            or not slot.solar_allowed
            or slot.solar_kwh <= 0
        ):
            return 0.0, PRIORITY_NONE
        power = min(tank.heater_power_w, slot.solar_kwh / 0.25 * 1000)
        return round(power), PRIORITY_HIGH if self.solar_needed else PRIORITY_LOW

    async def _async_plan_recalibration(
        self,
        start: datetime,
        tank: TankState,
        data: PlanInput,
        plan: Plan,
        *,
        forced: bool = False,
    ) -> tuple[Plan, PlanInput]:
        """Choose when to heat to the thermostat cut-off, if it is worth it.

        ``plan`` is the plan without it. With an anti-legionella cycle or a
        full charge already in the plan, the recalibration goes with them
        and the plan does not change (a full charge is waited for a day at
        most, then only one about to end counts). Otherwise the tank must be
        full at the end of an hour with expected surplus, or of the cheapest
        grid hour outside the appointment blocks when no sunny hour is in
        the horizon; the plan is made once more with that target, and it is
        kept only if its whole extra cost (the fill over the plan without
        it, the surplus valued at what it is worth exported, plus the final
        stretch to the cut-off) is no more than the limit.

        A time of its own already chosen is kept while it is allowed and
        within the limit; ``forced`` (new prices) also looks for a better
        one.
        """
        recalibration = self.coordinator.controller.recalibration
        now = dt_util.utcnow()
        blocked = {
            slot
            for block in data.blocks
            for slot in range(max(0, block.first), min(data.slots, block.last))
        }
        per_hour = 60 // data.slot_minutes
        stretch_kwh = recalibration.stretch_kwh
        if stretch_kwh is None:
            stretch_kwh = stretch_energy(data.volume_l, data.capacity_factor)

        unreachable: set[int] = set()
        # Slots the element needs to fill the tank from where it is now: no
        # time before them can be met.
        needed = heating_slots(
            volume_l=data.volume_l,
            rise=data.max_temperature - FILL_MARGIN - data.initial_temperature,
            heater_power_w=tank.heater_power_w,
            capacity_factor=data.capacity_factor,
            slot_minutes=data.slot_minutes,
        )

        def stretch(index: int) -> float:
            """The final stretch after slot ``index``, at a prudent price."""
            window = data.buy[index : index + per_hour] or data.buy[-1:]
            return stretch_kwh * max(0.0, max(window))

        async def own(index: int) -> tuple[Plan, PlanInput, float, float, int | None]:
            """The plan with the tank full at ``index`` and what it costs."""
            with_target = replace(data, full_target=index)
            candidate = await self.hass.async_add_executor_job(optimise, with_target)
            fill = max(0.0, candidate.cost - plan.cost)
            total = fill + stretch(index)
            if candidate.slots[index].temperature < data.max_temperature - FILL_MARGIN:
                # The tank would not be full by then: the fill would be
                # paid and the heating to the cut-off would not start.
                unreachable.add(index)
                total = math.inf
            elif candidate.at_risk and not plan.at_risk:
                total = math.inf
            return (
                candidate,
                with_target,
                fill,
                total,
                first_difference(candidate, plan),
            )

        def accept(
            index: int,
            chosen: tuple[Plan, PlanInput, float, float, int | None],
            source: str,
        ) -> tuple[Plan, PlanInput]:
            candidate, with_target, fill, total, first = chosen
            moment = start + SLOT * index
            if recalibration.plan(
                now,
                moment,
                total,
                source,
                fill_cost=fill,
                fill_begins=None if first is None else start + SLOT * first,
            ):
                self._log_recalibration(moment, source, total)
            return candidate, with_target

        # The time of its own already chosen, while it is still allowed.
        kept: tuple[Plan, PlanInput, float, float, int | None] | None = None
        kept_index = 0
        kept_source = recalibration.source or SOURCE_GRID
        if recalibration.own_target and recalibration.planned is not None:
            kept_index = int((recalibration.planned - start) / SLOT)
            if 0 < kept_index < data.slots and not any(
                slot in blocked for slot in range(kept_index - per_hour, kept_index)
            ):
                kept = await own(kept_index)
                if kept[3] > recalibration.max_cost:
                    kept = None
            if kept is not None and not forced:
                return accept(kept_index, kept, kept_source)

        when: datetime | None = None
        source = SOURCE_GRID
        index: int | None = None
        if data.legionella is not None:
            index = data.legionella[0]
            when = start + SLOT * index
            source = SOURCE_ANTI_LEGIONELLA
        elif (index := full_charge_slot(plan, data.max_temperature)) is not None and (
            not recalibration.wait_over(now)
            or plan.slots[index].start <= now + FULL_CHARGE_SOON
        ):
            when, source = plan.slots[index].start, SOURCE_FULL_CHARGE
        if when is not None and index is not None:
            # Nothing to fill: only the final stretch is extra.
            total = stretch(index)
            if kept is not None and kept[3] <= total + 1e-6:
                return accept(kept_index, kept, kept_source)
            if total > recalibration.max_cost:
                recalibration.too_expensive(now, total)
            elif recalibration.plan(now, when, total, source):
                self._log_recalibration(when, source, total)
            return plan, data
        # Not in an appointment block, nor sooner than the tank can be filled.
        early = max(0, needed - per_hour)
        solar = [
            0.0 if slot in blocked or slot < early else value
            for slot, value in enumerate(data.solar_kwh or [0.0] * data.slots)
        ]
        heater_slot_kwh = tank.heater_power_w / 1000 * data.slot_minutes / 60
        moment = choose_time(
            start,
            start + SLOT * (data.slots - 2),
            slot_minutes=data.slot_minutes,
            buy=[
                math.inf if slot in blocked or slot < early else price
                for slot, price in enumerate(data.buy)
            ],
            surplus_value=data.surplus_value,
            solar_kwh=solar,
            heater_slot_kwh=heater_slot_kwh,
        )
        index = int((moment - start) / SLOT) if moment is not None else 0
        if moment is None or not 0 < index < data.slots:
            if kept is not None:
                return accept(kept_index, kept, kept_source)
            recalibration.no_time(now)
            return plan, data
        if kept is not None and index == kept_index:
            return accept(kept_index, kept, kept_source)
        sunny = all(
            solar[slot] >= SUNNY_SHARE * heater_slot_kwh
            for slot in range(index - per_hour, index)
        )
        source = SOURCE_SUN if sunny else SOURCE_GRID
        chosen = await own(index)
        if kept is not None and kept[3] <= chosen[3] + 1e-6:
            # New prices, and the time of before is still the better one.
            return accept(kept_index, kept, kept_source)
        if index in unreachable:
            recalibration.no_time(now)
            return plan, data
        if chosen[3] > recalibration.max_cost:
            recalibration.too_expensive(
                now, chosen[2] + stretch(index) if math.isinf(chosen[3]) else chosen[3]
            )
            return plan, data
        return accept(index, chosen, source)

    def _log_recalibration(self, when: datetime, source: str, cost: float) -> None:
        self.log(
            "recalibration_planned",
            time=dt_util.as_local(when).strftime("%H:%M"),
            source=message(self.hass, f"recalibration_source_{source}"),
            cost=f"{cost:.2f}",
        )

    def _legionella_target(
        self, start: datetime, tank: TankState, data: PlanInput
    ) -> tuple[int, float] | None:
        """Return the anti-legionella (slot, temperature) of the plan, if due.

        With the home away the policy of the option decides: no cycle,
        only in sunny hours, or as usual (the plan has no grid then). The
        return cycle goes before everything else: as soon as possible and
        before the first appointment.
        """
        if not self.anti_legionella:
            return None
        returning = self.away.return_pending
        policy = self.away_policy if self.is_away and not returning else None
        if not returning and (
            policy is AwayPolicy.OFF or not self.legionella.due(start)
        ):
            return None
        target = target_temperature(
            tank.cutoff_temperature,
            self.coordinator.settings[SETTING_MAX_TEMPERATURE],
        )
        if target is None:
            if not self._legionella_impossible:
                self._legionella_impossible = True
                self.log(
                    "anti_legionella_impossible",
                    cutoff=f"{tank.cutoff_temperature:.1f}",
                )
            self.away.cancel_return()  # it cannot be done either
            return None
        self._legionella_impossible = False
        # The cycle is followed on the probe; the plan works with the water.
        target -= tank.probe_offset
        solar_kwh = data.solar_kwh or [0.0] * data.slots
        heater_slot_kwh = tank.heater_power_w / 1000 * data.slot_minutes / 60
        if returning:
            starts = [block.first for block in data.blocks if block.first >= 0]
            index = choose_return_time(
                start,
                first_appointment=min(starts) if starts else None,
                needed_slots=heating_slots(
                    volume_l=data.volume_l,
                    rise=target - data.initial_temperature,
                    heater_power_w=tank.heater_power_w,
                    capacity_factor=data.capacity_factor,
                    slot_minutes=data.slot_minutes,
                ),
                slot_minutes=data.slot_minutes,
                buy=data.buy,
                surplus_value=data.surplus_value,
                solar_kwh=solar_kwh,
                heater_slot_kwh=heater_slot_kwh,
            )
            return (min(index, data.slots - 1), target)
        deadline = self.legionella.deadline(start)
        solar_only = policy is AwayPolicy.SOLAR_ONLY
        if solar_only and deadline <= start + timedelta(hours=1):
            # Overdue while away: the next sunny hour, whenever it comes.
            deadline = start + SLOT * data.slots
        moment = choose_time(
            start,
            deadline,
            slot_minutes=data.slot_minutes,
            buy=data.buy,
            surplus_value=data.surplus_value,
            solar_kwh=solar_kwh,
            heater_slot_kwh=heater_slot_kwh,
            allow_grid=not solar_only,
        )
        if moment is None:
            if solar_only:
                # No sunny hour: not done, and never moved to the grid.
                return None
            if deadline > start + timedelta(hours=1):
                # No sun expected and the deadline beyond the horizon: wait,
                # the sun may still do it.
                return None
            # Deadline already past: as soon as possible (in an hour).
            moment = start + timedelta(hours=1)
        index = int((moment - start) / SLOT)
        return (index, target) if 0 <= index < data.slots else None

    def _update_reference(
        self,
        now: datetime,
        readings: TankReadings,
        tank: TankState,
        energy: float,
        from_surplus: bool,
    ) -> None:
        """Advance the reference thermostat next to the real heater.

        Same tank, same draws and the same prices; the surplus it could
        have taken is what the house exports now plus what the real heater
        takes from the sun. Without an export sensor all of it is bought.
        """
        coordinator = self.coordinator
        parameters = coordinator.parameters
        prices = self.prices
        buy = readings.price
        if buy is None:
            buy = prices.buy[0] if prices else None
        surplus_value = prices.surplus[0] if prices else 0.0
        surplus_w: float | None = None
        if readings.export_power is not None:
            surplus_w = max(0.0, readings.export_power)
            if from_surplus:
                surplus_w += max(0.0, readings.power or 0.0)
        ambient = readings.ambient_temperature
        if ambient is None:
            ambient = float(parameters[CONF_AMBIENT_TEMPERATURE])
        self.reference.update(
            now,
            volume_l=float(parameters[CONF_VOLUME]),
            power_w=tank.heater_power_w,
            ua_w_per_k=tank.ua_w_per_k,
            mains=tank.mains_temperature,
            ambient=ambient,
            setpoint=float(parameters[CONF_REFERENCE_THERMOSTAT_TEMPERATURE]),
            hysteresis=float(parameters[CONF_REFERENCE_THERMOSTAT_HYSTERESIS]),
            minimum=coordinator.settings[SETTING_COMFORT_MIN_TEMPERATURE],
            real_kwh=energy,
            real_cost=energy * (surplus_value if from_surplus else (buy or 0.0)),
            draws=[
                (draw.start, draw.demand_kwh) for draw in coordinator.model.consumptions
            ],
            buy_price=buy,
            surplus_value=surplus_value,
            surplus_w=surplus_w,
            away=is_away(self.mode, readings.occupancy),
        )

    def _account_real(
        self, now: datetime, readings: TankReadings
    ) -> tuple[float, bool]:
        """Value the energy the water heater took since the last update.

        An attempt of the recalibration in progress gets it too: it runs
        from where the plan would have stopped, so all of it is extra.
        """
        energy = 0.0
        if readings.energy is not None:
            if self._last_energy is not None and readings.energy > self._last_energy:
                energy = readings.energy - self._last_energy
            self._last_energy = readings.energy
        elif (
            readings.power is not None
            and self._last_power is not None
            and self._last_time is not None
        ):
            hours = min((now - self._last_time).total_seconds(), 300) / 3600
            energy = max(0.0, (readings.power + self._last_power) / 2) * hours / 1000
        self._last_power = readings.power
        self._last_time = now
        prices = self.prices
        # The diverter in automatic mode heats only with surplus, and it
        # keeps the export close to zero while it does: exporting is not a
        # requirement then. In manual mode it is surplus only if still
        # exporting.
        from_surplus = (
            readings.manual_mode is False
            or (readings.export_power or 0.0) > SURPLUS_EXPORT_W
        )
        self.ledger.add_real(
            now,
            energy,
            from_surplus=from_surplus,
            buy_price=readings.price
            if readings.price is not None
            else (prices.buy[0] if prices else None),
            surplus_value=prices.surplus[0] if prices else 0.0,
        )
        buy = readings.price
        if buy is None:
            buy = prices.buy[0] if prices else 0.0
        self.coordinator.controller.recalibration.account(
            energy, (prices.surplus[0] if prices else 0.0) if from_surplus else buy
        )
        return energy, from_surplus

    # ------------------------------------------------------------------
    # Logbook
    # ------------------------------------------------------------------

    def log(self, key: str, **values: Any) -> None:
        """Write a logbook entry."""
        log(self.hass, self.coordinator.config_entry.title, key, **values)

    def _log_rescues(self) -> None:
        assert self.plan is not None
        for block in self.plan.blocks:
            if block.rescue_kwh <= 0 or block.id in self._logged_rescues:
                continue
            self._logged_rescues.add(block.id)
            self.log(
                "rescue",
                name=block.name,
                time=dt_util.as_local(block.start).strftime("%H:%M"),
                kwh=f"{block.rescue_kwh:.2f}",
                cost=f"{block.rescue_cost:.2f}",
            )

    def on_manual_mode(self, now: datetime, on: bool) -> None:
        """Log an external order on the manual mode that contradicts the plan."""
        slot = self.current_slot(now)
        if slot is None or self.mode is Mode.OFF:
            return
        if on and slot.grid_kwh <= 0:
            self.ledger.add_deviation(now)
            self.log("manual_on")
        elif not on and slot.grid_kwh > 0:
            self.ledger.add_deviation(now)
            self.log("manual_off")
