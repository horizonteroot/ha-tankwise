"""Controller in Home Assistant: executes the plan on the regulator.

Reads what :class:`.model.control.Controller` needs, sends its orders to the
regulator manual mode and the heater switch, writes them to the logbook and
keeps the repair issues of the controller up to date. It acts only in the
modes that act (auto, eco, comfort and holiday); in shadow mode it only
gives the regulator back if TankWise had it in manual mode. A boost (the
user wants hot water now) acts in every mode except off.

It also tells the model who touches the heater switch (its state changes and
the orders sent to it, with their context), so that TankWise only closes
again a cut that it made itself and nobody touched since, and reads the
safety cut entity. A change of that mark is saved at once.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
import logging
import math
from typing import TYPE_CHECKING, Any

from homeassistant.const import (
    ATTR_AREA_ID,
    ATTR_DEVICE_ID,
    ATTR_DOMAIN,
    ATTR_ENTITY_ID,
    ATTR_FLOOR_ID,
    ATTR_LABEL_ID,
    ATTR_SERVICE,
    ATTR_SERVICE_DATA,
    ENTITY_MATCH_ALL,
    EVENT_CALL_SERVICE,
    SERVICE_TOGGLE,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
)
from homeassistant.core import (
    CALLBACK_TYPE,
    Context,
    Event,
    EventStateChangedData,
    HassJob,
    HomeAssistant,
    callback,
)
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
)
from homeassistant.util import dt as dt_util

from .const import (
    ACTUATOR_SWITCH,
    CONF_BOOST_AS_SHORTAGE,
    CONF_CUTOFF_CALIBRATION_DAYS,
    CONF_CUTOFF_POWER_THRESHOLD,
    CONF_GRID_ALLOWANCE,
    CONF_GRID_TARGET_ENTITY,
    CONF_GUARDIAN_MINUTES,
    CONF_RATED_POWER,
    CONF_RECALIBRATION_MAX_COST,
    CONF_REGULATOR_MARGIN,
    CONF_REGULATOR_OUTPUT_SWITCH,
    CONF_SAFETY_AUTOMATIONS,
    CONF_SAFETY_CUT_ENTITY,
    DOMAIN,
    EVENT_BOOST_FINISHED,
    EVENT_BOOST_SKIPPED,
    EVENT_BOOST_STARTED,
    EVENT_GUARDIAN,
    ISSUE_CONFLICTING_AUTOMATIONS,
    ISSUE_HEATER_CUT_OPEN,
    ISSUE_HEATER_SWITCH_OFF,
    ISSUE_REGULATOR_LOST,
    SETTING_BOOST_DURATION,
    SETTING_BOOST_TARGET,
    SETTING_MAX_TEMPERATURE,
    SETTING_RESERVE_LITERS,
)
from .coordination import STATE_COOPERATIVE
from .inputs import InputError, parse_bool
from .messages import log, message
from .model.actuator import ActuatorStatus
from .model.appointments import required_temperature
from .model.boost import (
    Boost,
    BoostEnd,
    BoostOutcome,
    BoostRecord,
    already_hot,
    hottest,
)
from .model.control import (
    DEGRADED_LOOKAHEAD,
    PROBE_TIMEOUT,
    SAFETY_REASONS,
    Action,
    ControlInput,
    Controller,
    CutHold,
    DegradedTarget,
    Due,
    Order,
    Reason,
    degraded_target,
    heating_time,
)
from .model.demand import ShortageMark
from .model.guardian import EVENT_STARTED, Guarded, Guardian, Intervention
from .model.planning import Mode, is_away
from .model.recalibration import (
    PROBE_STABLE,
    START_MARGIN,
    Attempt as RecalibrationAttempt,
    Recalibration,
    Result as RecalibrationResult,
    Status as RecalibrationStatus,
    need as recalibration_need,
)
from .model.tank import ModelStatus

if TYPE_CHECKING:
    from .coordinator import TankReadings, TankWiseCoordinator
    from .model.appointments import AppointmentRequirement
    from .model.tank import TankState

_LOGGER = logging.getLogger(__name__)

AUTOMATION_DOMAIN = "automation"
CONFLICT_CHECK = timedelta(minutes=5)
ACTIVE_MODES = frozenset({Mode.AUTO, Mode.ECO, Mode.COMFORT, Mode.HOLIDAY})
SLOT = timedelta(minutes=15)
# A slot planned at (almost) full power is heated whole.
WHOLE_SLOT_MINUTES = 14.0
# After a (re)start the prices and the tank model may take a moment: no
# degraded mode before this.
STARTUP_GRACE = timedelta(minutes=5)

DEGRADED_PROBE = "probe"
DEGRADED_NO_PLAN = "no_plan"
RISK_REGULATOR = "regulator_unavailable"
RISK_PROBE = "probe_unavailable"
# Orders for the heater switch from something else: they end TankWise's own cut.
SERVICE_SET_VALUE = "set_value"
SWITCH_SERVICES = frozenset({SERVICE_TURN_ON, SERVICE_TURN_OFF, SERVICE_TOGGLE})
INDIRECT_TARGETS = (ATTR_DEVICE_ID, ATTR_AREA_ID, ATTR_FLOOR_ID, ATTR_LABEL_ID)


# In a maintenance window, an appointment this close still makes a missing
# probe or regulator a real risk for the plan.
MAINTENANCE_RISK_HORIZON = timedelta(hours=1)
# Cut-off calibration: the plan ends a full charge with the model this close
# to the cut-off; the heating then goes on until the thermostat cuts, for
# this long at most.
CALIBRATION_FULL_MARGIN = 0.5  # °C
CALIBRATION_MAX = timedelta(hours=2)
# An order for the actuator is shown as pending until its entity confirms
# it, for this long at most.
PENDING_TIMEOUT = timedelta(seconds=10)

# Who asks for the power of the power request sensor.
REQUEST_BOOST = "boost"
REQUEST_GUARDIAN = "guardian"
REQUEST_GRID = "grid"


def _on_off(value: str) -> bool | None:
    """Return an on/off state, or None when it is unknown or unavailable."""
    try:
        return parse_bool(value)
    except InputError:
        return None


def issue_id(kind: str, entry_id: str) -> str:
    """Return the repair issue ID of an entry."""
    return f"{kind}_{entry_id}"


# Expected surplus (W) below which a planned grid heating is not worth a
# grid allowance: it runs in manual mode at full power.
MIN_ALLOWANCE_SURPLUS_W = 100.0


class TankWiseController:
    """Execute the plan of one TankWise entry."""

    def __init__(self, coordinator: TankWiseCoordinator) -> None:
        """Initialise the controller."""
        self.coordinator = coordinator
        self.hass: HomeAssistant = coordinator.hass
        self.state = Controller()
        self.degraded_reason: str | None = None
        self.risk_reasons: list[str] = []
        # Reasons already announced with the plan at risk event (persisted,
        # so a restart does not announce them again).
        self.announced_risks: list[str] = []
        self.boost: Boost | None = None
        # The last boost that ended or was not started, kept until the next.
        self.last_boost: BoostRecord | None = None
        # The state ordered to the actuator and not confirmed by it yet.
        self._pending: bool | None = None
        self._pending_cancel: CALLBACK_TYPE | None = None
        # Guardian of the appointments, and its switch.
        self.guardian = Guardian()
        self.guardian_enabled = True
        # Conflicting automations, when they were checked and the safety
        # automations excluded then (a change of the option checks again).
        self._conflicts: tuple[list[str], datetime | None, tuple[str, ...]] = (
            [],
            None,
            (),
        )
        self._started: datetime | None = None
        # The grid allowance in force has its logbook entry.
        self._allowance_logged = False
        # A maintenance window explains a missing probe or regulator.
        self._excused = False
        # A full charge let run until the thermostat cuts (cut-off calibration).
        self.calibrating_since: datetime | None = None
        # A heating to the cut-off planned by TankWise itself, within a cost
        # limit (off unless the option sets one).
        self.recalibration = Recalibration()
        self._recalibration_blocked = False
        self._recalibration_changed = False
        # Why the heater switch stays open after a cut of TankWise.
        self.heater_open: CutHold | None = None
        # The next start of each active appointment, as the guardian saw them.
        self._guarded: list[Guarded] = []

    # ------------------------------------------------------------------
    # Heater switch: who touches it
    # ------------------------------------------------------------------

    @callback
    def async_start(self) -> None:
        """Watch the heater switch and the safety cut entity."""
        entry = self.coordinator.config_entry
        switch = self.coordinator.heater_switch
        safety = self.safety_cut_entity
        entry.async_on_unload(self._async_clear_pending)
        if not switch:
            return
        domains = {switch.split(".", 1)[0], "homeassistant"}

        @callback
        def _async_changed(event: Event[EventStateChangedData]) -> None:
            old_state = event.data["old_state"]
            new_state = event.data["new_state"]
            if old_state is None or new_state is None:
                return  # entity added or removed, not a change of its state
            if old_state.state == new_state.state:
                return
            if event.data["entity_id"] == safety:
                if _on_off(new_state.state) and self.state.on_safety_cut():
                    self._async_save_cut()
            elif self.state.on_heater_switch(
                _on_off(new_state.state), new_state.context.id
            ):
                self._async_save_cut()

        @callback
        def _async_called(event: Event) -> None:
            data = event.data
            if (
                data.get(ATTR_SERVICE) not in SWITCH_SERVICES
                or data.get(ATTR_DOMAIN) not in domains
            ):
                return
            service_data = data.get(ATTR_SERVICE_DATA) or {}
            entities = service_data.get(ATTR_ENTITY_ID) or []
            if isinstance(entities, str):
                entities = [entities]
            # A target that is not a list of entities may include the switch.
            if (
                switch in entities
                or ENTITY_MATCH_ALL in entities
                or any(service_data.get(key) for key in INDIRECT_TARGETS)
            ) and self.state.on_heater_switch_order(event.context.id):
                self._async_save_cut()

        entry.async_on_unload(
            async_track_state_change_event(
                self.hass, [item for item in (switch, safety) if item], _async_changed
            )
        )
        entry.async_on_unload(
            self.hass.bus.async_listen(EVENT_CALL_SERVICE, _async_called)
        )

    @callback
    def _async_save_cut(self) -> None:
        """Save the mark of TankWise's own cut at once, not after the delay."""
        self.coordinator.config_entry.async_create_task(
            self.hass, self.coordinator.async_save_now(), f"{DOMAIN}_save_heater_cut"
        )

    @property
    def safety_cut_entity(self) -> str | None:
        """Return the safety cut entity of the options, if any."""
        return self.coordinator.parameters.get(CONF_SAFETY_CUT_ENTITY) or None

    def safety_cut(self) -> bool | None:
        """Return the safety cut: on, off (or no entity) or None if unknown."""
        if (entity_id := self.safety_cut_entity) is None:
            return False
        state = self.hass.states.get(entity_id)
        return _on_off(state.state) if state is not None else None

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def restore(self, data: dict[str, Any]) -> None:
        """Restore what TankWise had switched before a restart."""
        try:
            self.state = Controller.from_dict(data)
        except (TypeError, ValueError) as err:
            _LOGGER.warning("Discarding stored controller state: %s", err)
        self.announced_risks = [str(item) for item in data.get("announced_risks", [])]
        since = data.get("calibrating_since")
        self.calibrating_since = dt_util.parse_datetime(since) if since else None
        if boost := data.get("boost"):
            try:
                self.boost = Boost.from_dict(boost)
            except ValueError as err:
                _LOGGER.warning("Discarding stored boost: %s", err)
        if last_boost := data.get("last_boost"):
            try:
                self.last_boost = BoostRecord.from_dict(last_boost)
            except ValueError as err:
                _LOGGER.warning("Discarding stored boost record: %s", err)
        if recalibration := data.get("recalibration"):
            try:
                self.recalibration = Recalibration.from_dict(recalibration)
            except ValueError as err:
                _LOGGER.warning("Discarding stored recalibration state: %s", err)
        self.guardian_enabled = bool(data.get("guardian_enabled", True))
        if guardian := data.get("guardian"):
            try:
                self.guardian = Guardian.from_dict(guardian)
            except (KeyError, TypeError, ValueError) as err:
                _LOGGER.warning("Discarding stored guardian state: %s", err)

    def as_dict(self) -> dict[str, Any]:
        """Return the persistent state."""
        return {
            **self.state.as_dict(),
            "announced_risks": list(self.announced_risks),
            "boost": self.boost.as_dict() if self.boost else None,
            "last_boost": self.last_boost.as_dict() if self.last_boost else None,
            "guardian_enabled": self.guardian_enabled,
            "guardian": self.guardian.as_dict(),
            "calibrating_since": self.calibrating_since.isoformat()
            if self.calibrating_since
            else None,
            "recalibration": self.recalibration.as_dict(),
        }

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    @property
    def active(self) -> bool:
        """Return True if the current mode acts on the regulator.

        Never without an actuator: there is nothing to send orders to.
        """
        return (
            self.coordinator.planner.mode in ACTIVE_MODES
            and self.coordinator.control_switch is not None
        )

    @property
    def degraded(self) -> DegradedTarget | None:
        """Return what the degraded rule wants, while in degraded mode."""
        return self.state.degraded if self.degraded_reason else None

    @property
    def regulator_margin(self) -> timedelta:
        """Return how long the regulator may be unavailable."""
        return timedelta(
            minutes=float(self.coordinator.parameters[CONF_REGULATOR_MARGIN])
        )

    def on_manual_change(self, now: datetime, value: bool) -> bool:
        """Record a manual mode change; return True if TankWise caused it."""
        return self.state.on_manual_change(now, value)

    # ------------------------------------------------------------------
    # Orders waiting for the actuator, and the power asked for
    # ------------------------------------------------------------------

    @property
    def pending_mode(self) -> str | None:
        """Return the state ordered to the actuator that it has not confirmed.

        ``manual`` or ``automatic`` for a regulator, ``on`` or ``off`` for an
        on/off actuator; None when nothing is waiting.
        """
        if self._pending is None:
            return None
        if self.coordinator.actuator_type == ACTUATOR_SWITCH:
            status = ActuatorStatus.ON if self._pending else ActuatorStatus.OFF
        else:
            status = (
                ActuatorStatus.MANUAL if self._pending else ActuatorStatus.AUTOMATIC
            )
        return status.value

    @callback
    def _async_clear_pending(self) -> None:
        self._pending = None
        if self._pending_cancel is not None:
            self._pending_cancel()
            self._pending_cancel = None

    @callback
    def _async_order_sent(self, entity_id: str, on: bool) -> None:
        """An order went out: it is pending until the entity reports it.

        The service call returns when the order is sent, not when the device
        has obeyed: the state of the entity follows a moment later.
        """
        self._async_clear_pending()
        state = self.hass.states.get(entity_id)
        if state is not None and _on_off(state.state) is on:
            return

        @callback
        def _expired(_now: datetime) -> None:
            self._pending_cancel = None
            if self._pending is None:
                return
            self._pending = None
            _LOGGER.debug(
                "%s did not confirm the order within %s", entity_id, PENDING_TIMEOUT
            )
            self.coordinator.async_update_live()

        self._pending = on
        self._pending_cancel = async_call_later(
            self.hass, PENDING_TIMEOUT, HassJob(_expired, cancel_on_shutdown=True)
        )

    @callback
    def async_control_state(self, value: bool | None) -> bool:
        """The actuator reported its state; True if it confirms the order."""
        if self._pending is None or value is not self._pending:
            return False
        self._async_clear_pending()
        return True

    def grid_request(self, tank: TankState) -> tuple[float, str] | None:
        """Return the power TankWise asks from the grid now (W) and for what.

        While TankWise holds the actuator on (manual mode at full power): a
        boost, the guardian, or a heating of the plan or of the degraded
        rule. None: it asks for nothing from the grid.
        """
        if self.coordinator.control_switch is None:
            return None
        if (allowing := self.state.allowing) is not None and allowing > 0:
            # A grid allowance: the import the plan allows, not full power.
            return float(round(allowing)), REQUEST_GRID
        if not self.state.desired:
            return None
        power = tank.heater_power_w or float(
            self.coordinator.parameters[CONF_RATED_POWER]
        )
        source = (
            REQUEST_BOOST
            if self.boost is not None
            else REQUEST_GUARDIAN
            if self.guardian.heating
            else REQUEST_GRID
        )
        return float(round(power)), source

    # ------------------------------------------------------------------
    # Update
    # ------------------------------------------------------------------

    async def async_update(
        self,
        now: datetime,
        readings: TankReadings,
        tank: TankState,
        requirements: dict[str, AppointmentRequirement],
        workdays: dict,
        *,
        maintenance: bool = False,
        at_risk: bool = False,
    ) -> None:
        """Decide and send the orders of this minute.

        In a maintenance window a missing probe or regulator is expected: it
        does not put TankWise in degraded mode nor the plan at risk by itself,
        only when the plan is really at risk (an appointment or the demand
        it cannot cover, or an appointment within the hour).
        """
        coordinator = self.coordinator
        active = self.active
        temperature = self._fresh_temperature(now, readings)
        max_temperature = coordinator.settings[SETTING_MAX_TEMPERATURE]
        plan_heat = self._plan_heat(now, tank)
        self._update_recalibration(now, readings, tank, temperature, maintenance)
        plan_heat = self._calibration(
            now, tank, plan_heat, readings.temperature, maintenance
        )
        if self._started is None:
            # A restart in the middle of a grid allowance: the original grid
            # target goes back before anything else is decided.
            await self.async_restore_grid_target()
        self._started = self._started or now
        if plan_heat is None and now - self._started < STARTUP_GRACE:
            plan_heat = False  # wait for the prices and the model
        dues, no_appointments = self._dues(now, requirements, readings, workdays)
        self._excused = maintenance and not (
            at_risk or any(item.due - now <= MAINTENANCE_RISK_HORIZON for item in dues)
        )

        safety_cut = self.safety_cut()
        switch_state = self.hass.states.get(coordinator.heater_switch or "")
        cut_state = self.state.cut_state
        target_original = self.state.grid_target_original

        if (boost := self.boost) is not None:
            if coordinator.planner.mode is Mode.OFF:
                self._finish_boost(now, BoostEnd.CANCELLED, temperature)
            elif safety_cut is not False:
                self._finish_boost(now, BoostEnd.SAFETY, temperature)
            else:
                self.boost = boost = boost.account(now, readings.power, readings.price)
                if (end := boost.end_reason(now, temperature)) is not None:
                    self._finish_boost(now, end, temperature)

        # Without a plan the degraded rule already heats before each
        # appointment: the guardian only watches over a plan.
        guardian = await self._async_guardian(
            now,
            tank,
            requirements,
            readings,
            workdays,
            can_act=plan_heat is not None and safety_cut is False,
        )
        # The probe is lost: the backup of the options, for one appointment.
        backup = await coordinator.backup.async_decide(
            now,
            readings,
            tank,
            self._guarded,
            extra_liters=coordinator.settings[SETTING_RESERVE_LITERS]
            + tank.margin_liters,
            safety_cut=safety_cut,
        )
        blind = backup.armed and temperature is None
        estimate = coordinator.backup.estimate
        degraded: DegradedTarget | None = None
        if plan_heat is None and temperature is not None:
            state = self.state
            degraded = degraded_target(
                dt_util.as_local(now),
                temperature,
                dues,
                use_fallback=no_appointments,
                max_temperature=min(tank.cutoff_temperature, max_temperature),
                heat_capacity=coordinator.tank_params.heat_capacity,
                heater_power_w=tank.heater_power_w,
                capacity_factor=tank.capacity_factor,
                heating=bool(state.desired and state.degraded is not None),
            )
        self._update_degraded_reason(
            None
            if not active or (temperature is None and self._excused)
            else DEGRADED_PROBE
            if temperature is None
            else DEGRADED_NO_PLAN
            if plan_heat is None
            else None
        )

        # The refusal of the sun never holds a heating from the grid back:
        # SolarSplit is told before any order of this step goes out.
        coordinator.update_solar_opt_out(
            now,
            heating=self.boost is not None
            or guardian
            or bool(plan_heat)
            or bool(degraded is not None and degraded.heat)
            or (blind and backup.heat),
        )
        decision = self.state.step(
            ControlInput(
                now=now,
                active=active,
                temperature=temperature,
                power=readings.power,
                manual=readings.manual_mode,
                heater_switch=readings.heater_switch,
                plan_heat=plan_heat,
                degraded=degraded,
                max_temperature=max_temperature,
                power_threshold=float(
                    coordinator.parameters[CONF_CUTOFF_POWER_THRESHOLD]
                ),
                regulator_margin=self.regulator_margin,
                boost=self.boost is not None,
                guardian=guardian,
                sell_surplus=self._sell_surplus(now, tank),
                output=readings.regulator_output,
                block_surplus=coordinator.output_blocked,
                grid_allowance=self._grid_allowance(
                    now,
                    tank,
                    heating=plan_heat is True and self.boost is None and not guardian,
                ),
                grid_target=self._grid_target(),
                maintenance=maintenance,
                heater_switch_context=switch_state.context.id
                if switch_state is not None
                else None,
                safety_cut=safety_cut,
                blind=blind,
                blind_heat=blind and backup.heat,
                blind_temperature=estimate.temperature
                if blind and estimate is not None
                else None,
                blind_cutoff=estimate.full_temperature
                if blind and estimate is not None
                else None,
            )
        )
        for order in decision.orders:
            await self._async_execute(order)
            if blind and order.reason is Reason.CUTOFF:
                # The thermostat cut a heating of the backup: its own entry.
                await coordinator.backup.async_on_cutoff(now)
                continue
            self._log_order(order, now, readings, tank, degraded)
            if self.boost is not None and order.reason in SAFETY_REASONS:
                end = (
                    BoostEnd.THERMOSTAT
                    if order.reason is Reason.CUTOFF
                    else BoostEnd.SAFETY
                )
                self._finish_boost(now, end, temperature)

        self._update_issues(now, active and decision.heater_switch_off)
        self._update_heater_open(decision.heater_open)
        changed, self._recalibration_changed = self._recalibration_changed, False
        if (
            changed
            or self.state.cut_state != cut_state
            or self.state.grid_target_original != target_original
        ):
            # Saved at once: a restart must know what to give back.
            await coordinator.async_save_now()
        self.risk_reasons = self._risk_reasons(now, temperature, dues, degraded)
        coordinator.async_watch_requests()

    async def _async_guardian(
        self,
        now: datetime,
        tank: TankState,
        requirements: dict[str, AppointmentRequirement],
        readings: TankReadings,
        workdays: dict,
        *,
        can_act: bool,
    ) -> bool:
        """Check the next appointments; return True while the guardian heats.

        Some minutes before each appointment (the *Guardian* option) the
        useful litres the model holds now must cover the appointment, the
        reserve and the margin after shortages. Short of them the guardian
        asks for heating, through the order of a planned grid heating, until
        they are covered, the tank is full or the appointment starts.
        """
        coordinator = self.coordinator
        mode = coordinator.planner.mode
        suspended = is_away(mode, readings.occupancy) or mode is Mode.OFF
        local = dt_util.as_local(now)
        guarded = [
            Guarded(
                appointment.id,
                appointment.name,
                due,
                requirements[appointment.id].liters,
            )
            for appointment in ([] if suspended else coordinator.appointments)
            if appointment.enabled
            and appointment.days
            and appointment.id in requirements
            and (due := appointment.next_due(local, workdays)) is not None
        ]
        self._guarded = guarded
        equivalent = tank.equivalent_temperature
        event = self.guardian.update(
            now,
            enabled=self.guardian_enabled,
            lead=timedelta(
                minutes=float(coordinator.parameters[CONF_GUARDIAN_MINUTES])
            ),
            appointments=guarded,
            available_liters=tank.liters_available if tank.available else None,
            extra_liters=coordinator.settings[SETTING_RESERVE_LITERS]
            + tank.margin_liters,
            full=self.state.full_latch is not None
            or (
                equivalent is not None
                and equivalent >= tank.full - CALIBRATION_FULL_MARGIN
            ),
            can_act=can_act and self.active and self.boost is None,
        )
        if event is not None:
            await self._async_guardian_event(*event)
        return self.guardian.heating

    async def _async_guardian_event(
        self, kind: str, intervention: Intervention
    ) -> None:
        """Log, announce and save a guardian intervention that started or ended."""
        coordinator = self.coordinator
        entry = coordinator.config_entry
        time = dt_util.as_local(intervention.due).strftime("%H:%M")
        if kind == EVENT_STARTED:
            log(
                self.hass,
                entry.title,
                "guardian_started",
                name=intervention.name,
                time=time,
                available=f"{intervention.available_liters:.0f}",
                needed=f"{intervention.needed_liters:.0f}",
            )
            await coordinator.notifier.async_guardian(intervention)
        else:
            assert intervention.end_reason is not None
            log(
                self.hass,
                entry.title,
                "guardian_ended",
                name=intervention.name,
                reason=message(
                    self.hass, f"guardian_end_{intervention.end_reason.value}"
                ),
                liters=f"{intervention.end_liters:.0f}"
                if intervention.end_liters is not None
                else "?",
            )
        self.hass.bus.async_fire(
            EVENT_GUARDIAN,
            {
                "entry_id": entry.entry_id,
                "name": entry.title,
                "event": kind,
                **intervention.as_dict(),
            },
        )
        # At once: a restart must find the intervention, not start another.
        await coordinator.async_save_now()

    async def async_set_guardian(self, enabled: bool) -> None:
        """Switch the guardian on or off (an intervention ends at the next step)."""
        self.guardian_enabled = enabled
        await self.coordinator.async_save_now()
        await self.coordinator.async_refresh()

    def calibration_due(self, now: datetime, tank: TankState) -> bool:
        """Return True if no thermostat cut-off was seen for the set days."""
        days = int(self.coordinator.parameters[CONF_CUTOFF_CALIBRATION_DAYS])
        if days <= 0:
            return False
        last = tank.last_cutoff
        return last is None or now - last >= timedelta(days=days)

    def _calibration(
        self,
        now: datetime,
        tank: TankState,
        plan_heat: bool | None,
        temperature: float | None,
        maintenance: bool,
    ) -> bool | None:
        """Let a planned full charge run until the thermostat cuts.

        When the plan ends a grid heating with the model at the cut-off and
        no cut-off was seen for the set days, the heating goes on until the
        thermostat cuts (the controller then ends the manual mode, and the
        model learns the cut-off), for :data:`CALIBRATION_MAX` at most.
        """
        state = self.state
        recalibration = self.recalibration
        usable = (
            self.active
            and not maintenance
            and temperature is not None
            and plan_heat is not None
            and self.boost is None
        )
        if self.calibrating_since is not None:
            since = self.calibrating_since
            cut = tank.last_cutoff is not None and tank.last_cutoff >= since
            # An attempt of the recalibration also stops at its cost limit
            # and when nothing may be started any more (away, the backup...).
            attempt = recalibration.running is not None
            over = attempt and recalibration.over_budget
            blocked = attempt and self._recalibration_blocked
            if (
                usable
                and not cut
                and state.full_latch is None
                and now - since < CALIBRATION_MAX
                and not over
                and not blocked
            ):
                return True
            self.calibrating_since = None
            done = cut or state.full_latch is not None
            _LOGGER.info(
                "Cut-off calibration ended: %s",
                "thermostat cut-off" if done else "stopped",
            )
            if attempt:
                self._end_recalibration(
                    now,
                    RecalibrationResult.CUTOFF
                    if done
                    # The limit set to zero meanwhile: switched off, not failed.
                    else RecalibrationResult.INTERRUPTED
                    if over and recalibration.max_cost <= 0
                    else RecalibrationResult.BUDGET
                    if over
                    else RecalibrationResult.TIMEOUT
                    if now - since >= CALIBRATION_MAX
                    else RecalibrationResult.INTERRUPTED,
                )
            return plan_heat
        equivalent = tank.equivalent_temperature
        # With a cost limit the recalibration decides when to try: once a
        # day, and no more after giving up.
        limited = recalibration.max_cost > 0
        if (
            usable
            and plan_heat is False
            and state.desired
            and state.degraded is None
            and equivalent is not None
            and equivalent >= tank.full - CALIBRATION_FULL_MARGIN
            and self.calibration_due(now, tank)
            and (not limited or recalibration.may_start)
        ):
            self.calibrating_since = now
            _LOGGER.info(
                "Cut-off calibration: no thermostat cut-off since %s, heating "
                "until the thermostat cuts",
                tank.last_cutoff,
            )
            if limited:
                self._start_recalibration(now)
            return True
        if (
            usable
            and plan_heat is False
            and state.degraded is None
            and recalibration.due(now)
            and equivalent is not None
            and equivalent >= tank.full - START_MARGIN
        ):
            # The time the planner chose: the plan has filled the tank (or
            # holds it full), and the heating goes on to the cut-off.
            self.calibrating_since = now
            self._start_recalibration(now)
            return True
        return plan_heat

    def _update_recalibration(
        self,
        now: datetime,
        readings: TankReadings,
        tank: TankState,
        temperature: float | None,
        maintenance: bool,
    ) -> None:
        """Follow whether the model needs a heating to the cut-off, and if it may.

        Never while away or in holiday, in a mode that does not act, in a
        maintenance window, in degraded mode, without the probe, with the
        backup without the probe on, during a boost or while the guardian
        heats; and only with the probe reading without a break for a while.
        """
        coordinator = self.coordinator
        recalibration = self.recalibration
        max_cost = float(coordinator.parameters[CONF_RECALIBRATION_MAX_COST])
        if (
            max_cost <= 0
            and recalibration.status is RecalibrationStatus.OFF
            and recalibration.running is None
        ):
            return
        if recalibration.running is not None and self.calibrating_since is None:
            # An attempt with no heating behind it (an old store): closed.
            self._end_recalibration(now, RecalibrationResult.INTERRUPTED)
        mode = coordinator.planner.mode
        fallback = coordinator.backup.fallback
        self._recalibration_blocked = (
            not self.active
            or is_away(mode, readings.occupancy)
            or maintenance
            or temperature is None
            or self.degraded_reason is not None
            or fallback.blind is not None
            or self.boost is not None
            or self.guardian.heating
            or self.safety_cut() is not False
        )
        reliable = fallback.reliable_for()
        uncertain = tank.status is ModelStatus.UNCERTAIN
        gave_up = recalibration.update(
            now,
            dt_util.as_local(now).date(),
            max_cost=max_cost,
            need=recalibration_need(
                now,
                uncertain_reason=tank.status_reason if uncertain else None,
                uncertain_since=tank.uncertain_since,
                calibration_due=self.calibration_due(now, tank),
                last_cutoff=tank.last_cutoff,
            ),
            blocked=self._recalibration_blocked,
            stable=reliable is not None and reliable >= PROBE_STABLE,
            last_cutoff=tank.last_cutoff,
        )
        if (missed := recalibration.missed) is not None:
            # The tank was filled for it and the heating never started.
            recalibration.missed = None
            self._log_recalibration_end(missed)
            self._recalibration_changed = True
        if gave_up:
            log(
                self.hass,
                coordinator.config_entry.title,
                "recalibration_given_up",
                count=recalibration.failures,
            )
            self._recalibration_changed = True

    def _start_recalibration(self, now: datetime) -> None:
        """Start the attempt of today: logged, and saved at once."""
        attempt = self.recalibration.start(now, dt_util.as_local(now).date())
        log(
            self.hass,
            self.coordinator.config_entry.title,
            "recalibration_started",
            reason=message(self.hass, f"recalibration_reason_{attempt.reason}"),
        )
        # A restart must find the attempt, not make another one.
        self._recalibration_changed = True

    def _end_recalibration(self, now: datetime, result: RecalibrationResult) -> None:
        """End the attempt in progress: logged, with its real extra cost."""
        attempt = self.recalibration.finish(now, result)
        if attempt is None:
            return
        self._log_recalibration_end(attempt)
        self._recalibration_changed = True

    def _log_recalibration_end(self, attempt: RecalibrationAttempt) -> None:
        """Write how an attempt ended, with its whole extra cost."""
        assert attempt.result is not None
        log(
            self.hass,
            self.coordinator.config_entry.title,
            "recalibration_ended",
            result=message(self.hass, f"recalibration_result_{attempt.result.value}"),
            kwh=f"{attempt.energy_kwh:.2f}",
            cost=f"{attempt.total_cost:.2f}",
        )

    def _fresh_temperature(self, now: datetime, readings: TankReadings) -> float | None:
        """Return the probe temperature, or None if missing or not updated."""
        updated = readings.temperature_updated
        if updated is not None and now - updated > PROBE_TIMEOUT:
            return None
        return readings.temperature

    def _grid_target(self) -> float | None:
        """Return the grid target of the regulator now (W), if it has one."""
        entity_id = self.coordinator.config_entry.options.get(CONF_GRID_TARGET_ENTITY)
        state = self.hass.states.get(entity_id) if entity_id else None
        if state is None:
            return None
        try:
            value = float(state.state)
        except ValueError:
            return None
        return value if math.isfinite(value) else None

    def _grid_allowance(
        self, now: datetime, tank: TankState, *, heating: bool
    ) -> float | None:
        """Return the import (W) the planned grid heating of now may take.

        Alone, what the plan allows (:meth:`_plan_allowance`). In a
        cooperative session SolarSplit must agree to it first (it would take
        the import for a lack of surplus and switch other loads off, and its
        limit of the regulator would hold the import back): TankWise asks
        while the plan heats (``heating``), uses what SolarSplit accepts,
        which may be less, and tells it when the heating ends. None, and
        manual mode at full power: SolarSplit does not know the message,
        says no or does not answer in half a minute. 0: allowed, nothing to
        import yet (the answer is awaited).
        """
        coordinator = self.coordinator
        coordination, requests = coordinator.coordination, coordinator.requests
        allowance = self._plan_allowance(now, tank)
        if coordination.state != STATE_COOPERATIVE:
            requests.release_allowance()
            if (
                allowance is not None
                and coordination.cooperative
                and not coordination.started
            ):
                return 0.0  # SolarSplit has not been greeted yet: wait for it
            return allowance
        if allowance is None or not heating or self.state.allowance_refused:
            requests.release_allowance()
            return None
        start, end = self._heating_run(now)
        granted = requests.grid_allowance(
            now, dt_util.as_local(start).isoformat(), allowance, end
        )
        if granted is None or granted <= 0:
            return granted
        state = self.hass.states.get(
            coordinator.config_entry.options.get(CONF_GRID_TARGET_ENTITY) or ""
        )
        try:
            lowest = float(state.attributes.get("min", 0.0)) if state else 0.0
        except TypeError, ValueError:
            return None
        return granted if granted >= lowest else None

    def _heating_run(self, now: datetime) -> tuple[datetime, datetime]:
        """Return the start and end of the planned grid heating run of now."""
        plan = self.coordinator.planner.plan
        for run in plan.heatings() if plan is not None else []:
            if run.start <= now < run.end:
                return run.start, run.end
        slot = self.coordinator.planner.current_slot(now)
        start = now if slot is None else slot.start
        return start, start + SLOT

    def _plan_allowance(self, now: datetime, tank: TankState) -> float | None:
        """Return the import (W) the plan allows the grid heating of now.

        The heater power less the surplus the plan expects in this slot
        (already corrected with the real production): with the regulator in
        automatic and its grid target there, the heating takes the surplus
        there is and only the rest from the grid. None, and the heating
        runs in manual mode at full power as always: without the grid
        target entity or with the option off, without surplus expected, in
        a rescue recharge and when the regulator would not take the value.
        """
        coordinator = self.coordinator
        entity_id = coordinator.config_entry.options.get(CONF_GRID_TARGET_ENTITY)
        if (
            not entity_id
            or not coordinator.parameters[CONF_GRID_ALLOWANCE]
            or not coordinator.diverts_surplus
        ):
            return None
        planner = coordinator.planner
        slot = planner.current_slot(now)
        if slot is None or slot.grid_kwh <= 0 or slot.rescue or not tank.available:
            return None
        surplus = planner.expected_surplus_at(now)
        if surplus < MIN_ALLOWANCE_SURPLUS_W or tank.heater_power_w <= 0:
            return None  # no sun worth leaving the manual mode for
        allowance = max(0.0, tank.heater_power_w - surplus)
        state = self.hass.states.get(entity_id)
        if state is None or self._grid_target() is None:
            return None
        try:
            highest = float(state.attributes.get("max", allowance))
            lowest = float(state.attributes.get("min", 0.0))
        except TypeError, ValueError:
            return None
        if not lowest <= allowance <= highest:
            return None  # the regulator would not take it
        return allowance

    async def async_restore_grid_target(self) -> None:
        """Put the original grid target back now (start-up and unload).

        A restart or an unload in the middle of a grid allowance leaves the
        regulator with a raised target and nobody watching it: the original
        was saved, and it goes back before anything else. If the regulator
        cannot take it now, the controller keeps trying every minute.
        """
        original = self.state.grid_target_original
        if original is None:
            return
        current = self._grid_target()
        differs = current is None or abs(current - original) > 1.0
        if differs and not await self._async_set_grid_target(original):
            return
        self.state.grid_target_restored()
        log(
            self.hass,
            self.coordinator.config_entry.title,
            "allowance_restored",
            value=f"{original:.0f}",
        )
        await self.coordinator.async_save_now()

    async def _async_set_grid_target(self, value: float) -> bool:
        """Set the grid target of the regulator; False if it could not be."""
        entity_id = self.coordinator.config_entry.options.get(CONF_GRID_TARGET_ENTITY)
        if not entity_id or self.hass.states.get(entity_id) is None:
            return False
        domain = entity_id.split(".", 1)[0]
        if not self.hass.services.has_service(domain, SERVICE_SET_VALUE):
            return False
        try:
            await self.hass.services.async_call(
                domain,
                SERVICE_SET_VALUE,
                {"entity_id": entity_id, "value": value},
                blocking=True,
                context=Context(),
            )
        except (HomeAssistantError, ValueError) as err:
            _LOGGER.warning("Could not set %s to %s: %s", entity_id, value, err)
            return False
        return True

    def _sell_surplus(self, now: datetime, tank: TankState) -> bool:
        """Return True if the plan lets the surplus go to the grid now."""
        planner = self.coordinator.planner
        if planner.plan is None or not tank.available:
            return False
        slot = planner.current_slot(now)
        return slot is not None and not slot.solar_allowed

    def _plan_heat(self, now: datetime, tank: TankState) -> bool | None:
        """Return whether the plan heats from the grid now (None: no plan)."""
        planner = self.coordinator.planner
        if planner.plan is None or not tank.available:
            return None
        slot = planner.current_slot(now)
        if slot is None:
            return None
        if slot.grid_kwh <= 0 or tank.heater_power_w <= 0:
            return False
        minutes = slot.grid_kwh / (tank.heater_power_w / 1000) * 60
        if minutes >= WHOLE_SLOT_MINUTES:
            return True
        return now - slot.start < timedelta(minutes=minutes)

    def _dues(
        self,
        now: datetime,
        requirements: dict[str, AppointmentRequirement],
        readings: TankReadings,
        workdays: dict,
    ) -> tuple[list[Due], bool]:
        """Return the next appointments and whether there are none at all."""
        if is_away(self.coordinator.planner.mode, readings.occupancy):
            return [], False  # appointments suspended, no fixed windows either
        local = dt_util.as_local(now)
        enabled = [
            appointment
            for appointment in self.coordinator.appointments
            if appointment.enabled and appointment.days
        ]
        dues = [
            Due(appointment.name, due, requirements[appointment.id].temperature)
            for appointment in enabled
            if appointment.id in requirements
            and (due := appointment.next_due(local, workdays)) is not None
        ]
        return dues, not enabled

    # ------------------------------------------------------------------
    # Boost
    # ------------------------------------------------------------------

    def boost_target(
        self, temperature: float | None = None, liters: float | None = None
    ) -> float:
        """Return the boost target (°C), limited to the safety maximum."""
        coordinator = self.coordinator
        if temperature is not None:
            target = float(temperature)
        elif liters is not None:
            params = coordinator.tank_params
            data = coordinator.data
            target = required_temperature(
                float(liters),
                volume_l=params.volume_l,
                comfort_temperature=(
                    (
                        data.tank.mains_temperature
                        if data.tank.stratified
                        else data.tank.useful_floor_temperature
                    )
                    if data
                    else params.comfort_min_temperature
                ),
                shower_temperature=params.shower_temperature,
                mains_temperature=params.mains_temperature,
                usable_factor=data.tank.usable_factor if data else 1.0,
                minimum_temperature=params.useful_threshold
                + data.tank.margin_temperature
                if data and data.tank.stratified
                else None,
            )
        else:
            target = coordinator.settings[SETTING_BOOST_TARGET]
        return min(target, coordinator.settings[SETTING_MAX_TEMPERATURE])

    def expected_boost_end(self, now: datetime) -> datetime | None:
        """Return when the boost should reach its target (or its deadline)."""
        boost = self.boost
        data = self.coordinator.data
        if boost is None or data is None:
            return None
        temperature = self._fresh_temperature(now, data.readings)
        if temperature is None:
            return boost.deadline
        end = now + heating_time(
            temperature,
            boost.target,
            heat_capacity=self.coordinator.tank_params.heat_capacity,
            heater_power_w=data.tank.heater_power_w,
            capacity_factor=data.tank.capacity_factor,
        )
        return min(end, boost.deadline) if boost.deadline else end

    async def async_start_boost(
        self,
        *,
        temperature: float | None = None,
        liters: float | None = None,
        duration: float | None = None,
    ) -> bool:
        """Heat now up to the boost target; False if not needed."""
        coordinator = self.coordinator
        if coordinator.planner.mode is Mode.OFF:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="boost_mode_off"
            )
        if coordinator.control_switch is None:
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key="boost_no_actuator"
            )
        now = dt_util.utcnow()
        target = self.boost_target(temperature, liters)
        minutes = (
            float(duration)
            if duration is not None
            else coordinator.settings[SETTING_BOOST_DURATION]
        )
        deadline = now + timedelta(minutes=minutes) if minutes > 0 else None
        data = coordinator.data
        current = self._fresh_temperature(now, data.readings) if data else None
        title = coordinator.config_entry.title
        # The probe, or the mean of the tank that the entities show: the
        # boost is not started when either is already at the target.
        tank = data.tank if data and data.tank.available else None
        mean = tank.equivalent_temperature if tank else None
        if already_hot(reached := hottest(current, mean), target):
            assert reached is not None
            await self._async_skip_boost(now, reached, target)
            return False
        previous = self.boost
        self.boost = Boost(
            start=previous.start if previous else now,
            target=target,
            deadline=deadline,
            start_temperature=previous.start_temperature if previous else current,
            energy_kwh=previous.energy_kwh if previous else 0.0,
            cost=previous.cost if previous else 0.0,
            last_update=now,
        )
        self.state.start_boost()
        limit = (
            message(
                self.hass,
                "boost_limit",
                time=dt_util.as_local(deadline).strftime("%H:%M"),
            )
            if deadline
            else ""
        )
        log(self.hass, title, "boost_started", target=f"{target:.1f}", limit=limit)
        self.hass.bus.async_fire(
            EVENT_BOOST_STARTED,
            {
                "entry_id": coordinator.config_entry.entry_id,
                "name": title,
                "target": round(target, 1),
                "temperature": current,
                "deadline": deadline.isoformat() if deadline else None,
            },
        )
        if previous is None and coordinator.parameters[CONF_BOOST_AS_SHORTAGE]:
            coordinator.demand.add_mark(
                ShortageMark(now, now + timedelta(minutes=15), reason="boost")
            )
        await coordinator.async_refresh()
        return True

    async def _async_skip_boost(
        self, now: datetime, temperature: float, target: float
    ) -> None:
        """The tank is already at the boost target: say so and switch nothing."""
        coordinator = self.coordinator
        entry = coordinator.config_entry
        log(
            self.hass,
            entry.title,
            "boost_not_needed",
            temperature=f"{temperature:.1f}",
            target=f"{target:.1f}",
        )
        if self.boost is None:
            self.last_boost = BoostRecord(
                start=now,
                end=now,
                target=target,
                outcome=BoostOutcome.SKIPPED_ALREADY_HOT,
                temperature=temperature,
            )
        self.hass.bus.async_fire(
            EVENT_BOOST_SKIPPED,
            {
                "entry_id": entry.entry_id,
                "name": entry.title,
                "temperature": round(temperature, 1),
                "target": round(target, 1),
            },
        )
        # The switch and the boost sensor show the reason at once.
        if coordinator.data is not None:
            coordinator.async_update_listeners()
        await coordinator.notifier.async_boost_skipped(temperature, target)
        await coordinator.async_save_now()

    def boost_attributes(self, now: datetime) -> dict[str, Any]:
        """Return the attributes of the boost switch and the boost sensor.

        The boost in progress; without one, the last boost (how it ended,
        or why it was not started), kept until the next one.
        """
        attributes: dict[str, Any] = dict.fromkeys(
            (
                "target_temperature",
                "start",
                "expected_end",
                "deadline",
                "minutes_left",
                "energy_kwh",
                "cost",
                "end",
                "end_reason",
                "end_temperature",
            )
        )
        if (boost := self.boost) is not None:
            end = self.expected_boost_end(now)
            return attributes | {
                "target_temperature": round(boost.target, 1),
                "start": boost.start.isoformat(),
                "expected_end": end.isoformat() if end else None,
                "deadline": boost.deadline.isoformat() if boost.deadline else None,
                "minutes_left": max(0, math.ceil((end - now).total_seconds() / 60))
                if end
                else None,
                "energy_kwh": round(boost.energy_kwh, 3),
                "cost": round(boost.cost, 3),
            }
        if (last := self.last_boost) is not None:
            return attributes | {
                "target_temperature": round(last.target, 1),
                "start": last.start.isoformat(),
                "deadline": last.deadline.isoformat() if last.deadline else None,
                "energy_kwh": round(last.energy_kwh, 3),
                "cost": round(last.cost, 3),
                "end": last.end.isoformat(),
                "end_reason": last.outcome.value,
                "end_temperature": round(last.temperature, 1)
                if last.temperature is not None
                else None,
            }
        return attributes

    async def async_retarget_boost(self) -> bool:
        """Give the boost in progress the target of the boost target number.

        Moving the target while a boost runs changes where it stops; nothing
        else of the boost changes (start, deadline, energy). False if there
        is no boost.
        """
        boost = self.boost
        if boost is None:
            return False
        target = self.boost_target()
        if target == boost.target:
            return True
        self.boost = replace(boost, target=target)
        log(
            self.hass,
            self.coordinator.config_entry.title,
            "boost_retargeted",
            target=f"{target:.1f}",
        )
        await self.coordinator.async_refresh()
        return True

    async def async_cancel_boost(self) -> bool:
        """Cancel the boost in progress; False if there was none."""
        if self.boost is None:
            return False
        now = dt_util.utcnow()
        data = self.coordinator.data
        temperature = self._fresh_temperature(now, data.readings) if data else None
        self._finish_boost(now, BoostEnd.CANCELLED, temperature)
        await self.coordinator.async_refresh()
        return True

    async def async_toggle_boost(self) -> None:
        """Start a boost, or cancel the one in progress (one push button)."""
        if self.boost is not None:
            await self.async_cancel_boost()
        else:
            await self.async_start_boost()

    def _finish_boost(
        self, now: datetime, end: BoostEnd, temperature: float | None
    ) -> None:
        boost = self.boost
        if boost is None:
            return
        self.boost = None
        self.last_boost = boost.finished(now, end, temperature)
        coordinator = self.coordinator
        title = coordinator.config_entry.title
        log(
            self.hass,
            title,
            "boost_finished",
            reason=message(self.hass, f"boost_reason_{end.value}"),
            temperature=f"{temperature:.1f}" if temperature is not None else "?",
            kwh=f"{boost.energy_kwh:.2f}",
            cost=f"{boost.cost:.2f}",
        )
        self.hass.bus.async_fire(
            EVENT_BOOST_FINISHED,
            {
                "entry_id": coordinator.config_entry.entry_id,
                "name": title,
                "reason": end.value,
                "target": round(boost.target, 1),
                "temperature": temperature,
                "energy_kwh": round(boost.energy_kwh, 3),
                "cost": round(boost.cost, 3),
                "duration_min": round((now - boost.start).total_seconds() / 60),
            },
        )
        # Replan with the energy already stored.
        coordinator.planner.request("boost")

    # ------------------------------------------------------------------
    # Orders
    # ------------------------------------------------------------------

    async def _async_execute(self, order: Order) -> None:
        if order.action in (Action.GRID_TARGET, Action.GRID_TARGET_RESTORE):
            assert order.value is not None
            done = await self._async_set_grid_target(order.value)
            if not done and order.action is Action.GRID_TARGET:
                # Not accepted: this heating goes on in manual mode.
                self.state.allowance_failed()
                log(self.hass, self.coordinator.config_entry.title, "allowance_failed")
            return
        if order.action in (Action.MANUAL_ON, Action.MANUAL_OFF):
            entity_id = self.coordinator.control_switch
        elif order.action in (Action.OUTPUT_ON, Action.OUTPUT_OFF):
            entity_id = self.coordinator.config_entry.options.get(
                CONF_REGULATOR_OUTPUT_SWITCH
            )
        else:
            entity_id = self.coordinator.heater_switch
        if not entity_id:
            return
        on = order.action in (Action.MANUAL_ON, Action.HEATER_ON, Action.OUTPUT_ON)
        context = Context()
        if order.action is Action.HEATER_OFF:
            # The cut is TankWise's own only if the switch goes off with
            # this context.
            self.state.cut_ordered(context.id)
        try:
            await self.hass.services.async_call(
                entity_id.split(".", 1)[0],
                SERVICE_TURN_ON if on else SERVICE_TURN_OFF,
                {"entity_id": entity_id},
                blocking=True,
                context=context,
            )
        except (HomeAssistantError, ValueError) as err:
            _LOGGER.warning("Could not switch %s: %s", entity_id, err)
            return
        if order.action in (Action.MANUAL_ON, Action.MANUAL_OFF):
            self._async_order_sent(entity_id, on)

    def _log_order(
        self,
        order: Order,
        now: datetime,
        readings: TankReadings,
        tank: TankState,
        degraded: DegradedTarget | None,
    ) -> None:
        reason = order.reason
        if reason is Reason.REGULATOR_BACK and order.action is Action.MANUAL_OFF:
            return  # one entry for both orders
        if reason in (Reason.BOOST, Reason.BOOST_DONE, Reason.HEAT):
            return  # the boost has its own entries; output on before heating
        if reason in (Reason.GUARDIAN, Reason.GUARDIAN_DONE):
            return  # the guardian has its own entries
        if reason in (Reason.BACKUP, Reason.BACKUP_DONE):
            return  # the backup without the probe has its own entries
        if order.action is Action.OUTPUT_ON and reason is Reason.MODE:
            return  # one entry for the mode change
        if order.action is Action.MANUAL_OFF and reason is Reason.ALLOWANCE:
            return  # the entry of the grid target says it
        if order.action is Action.GRID_TARGET:
            if self._allowance_logged:
                return  # the allowance follows the surplus: one entry
            self._allowance_logged = True
        elif order.action is Action.GRID_TARGET_RESTORE:
            if not self._allowance_logged:
                return  # repeated until the regulator takes it: one entry
            self._allowance_logged = False
        values: dict[str, Any] = {}
        key = reason.value
        temperature = readings.temperature
        if reason is Reason.PLAN:
            values = self._plan_values(now)
        elif reason is Reason.DEGRADED and degraded is not None:
            due = dt_util.as_local(degraded.due) if degraded.due else None
            values = {
                "target": f"{degraded.target or 0:.1f}",
                "time": due.strftime("%H:%M") if due else "",
            }
            if degraded.name is None:
                key = "degraded_fixed"
            else:
                values["name"] = degraded.name
        elif reason in (Reason.DEGRADED_DONE, Reason.CUTOFF):
            values = {"temperature": f"{temperature or 0:.1f}"}
        elif reason is Reason.MAX_TEMPERATURE:
            values = {
                "temperature": f"{temperature or 0:.1f}",
                "max": f"{self.coordinator.settings[SETTING_MAX_TEMPERATURE]:.1f}",
            }
        elif reason is Reason.MODE:
            values = {"mode": self.coordinator.planner.mode.value}
        elif reason is Reason.SELL:
            slot = self.coordinator.planner.current_slot(now)
            prices = self.coordinator.planner.prices
            values = {"price": f"{prices.surplus[0]:.3f}" if prices else "?"}
            del slot
        elif reason is Reason.ALLOWANCE:
            values = {
                **self._plan_values(now),
                "watts": f"{order.value or 0:.0f}",
                "surplus": f"{self.coordinator.planner.expected_surplus_at(now):.0f}",
            }
        elif reason is Reason.ALLOWANCE_DONE:
            values = {"value": f"{order.value or 0:.0f}"}
        elif reason is Reason.REGULATOR_LOST:
            lost = self.state.lost_since or now
            values = {"minutes": round((now - lost).total_seconds() / 60)}
        log(self.hass, self.coordinator.config_entry.title, key, **values)

    def _plan_values(self, now: datetime) -> dict[str, Any]:
        planner = self.coordinator.planner
        plan = planner.plan
        heating = next(
            (
                run
                for run in (plan.heatings() if plan else [])
                if run.start <= now < run.end
            ),
            None,
        )
        slot = planner.current_slot(now)
        price = (slot.cost / slot.grid_kwh) if slot and slot.grid_kwh > 0 else 0.0
        return {
            "end": dt_util.as_local(heating.end).strftime("%H:%M") if heating else "",
            "kwh": f"{heating.energy_kwh:.2f}" if heating else "0",
            "price": f"{price:.3f}",
        }

    def _update_degraded_reason(self, reason: str | None) -> None:
        if reason == self.degraded_reason:
            return
        previous, self.degraded_reason = self.degraded_reason, reason
        title = self.coordinator.config_entry.title
        if reason is not None:
            log(self.hass, title, f"degraded_on_{reason}")
        elif previous is not None and self.active:
            log(self.hass, title, "degraded_off")

    # ------------------------------------------------------------------
    # Repair issues and plan at risk
    # ------------------------------------------------------------------

    def conflicting_automations(self) -> list[str]:
        """Enabled automations that switch what TankWise controls.

        They would fight the controller: the regulator manual mode, its
        output switch or the heater switch. Automations that only start a
        boost (e.g. from the blueprint) do not refer to them. The safety
        automations of the options (they only switch things off) are left
        out, even if they no longer exist or were renamed.
        """
        if AUTOMATION_DOMAIN not in self.hass.config.components:
            return []
        from homeassistant.components.automation import (
            automations_with_entity,
        )

        entry = self.coordinator.config_entry
        controlled = [
            self.coordinator.control_switch,
            self.coordinator.heater_switch,
            entry.options.get(CONF_REGULATOR_OUTPUT_SWITCH),
        ]
        found: set[str] = set()
        for entity_id in controlled:
            if entity_id:
                found.update(automations_with_entity(self.hass, entity_id))
        excluded = set(self.safety_automations)
        return sorted(
            automation
            for automation in found
            if automation not in excluded
            and (state := self.hass.states.get(automation)) is not None
            and state.state == "on"
        )

    @property
    def safety_automations(self) -> tuple[str, ...]:
        """Automations the options mark as safety automations (not conflicts)."""
        value = self.coordinator.parameters.get(CONF_SAFETY_AUTOMATIONS) or ()
        if isinstance(value, str):
            value = (value,)
        return tuple(sorted(str(item) for item in value if item))

    @property
    def conflicts(self) -> list[str]:
        """The conflicting automations found by the last check."""
        return list(self._conflicts[0])

    def _update_issues(self, now: datetime, heater_switch_off: bool) -> None:
        entry = self.coordinator.config_entry
        placeholders = {"name": entry.title}
        excluded = self.safety_automations
        if not self.active:
            self._conflicts = ([], None, ())  # checked at once when it acts
        elif (
            self._conflicts[1] is None
            or now - self._conflicts[1] >= CONFLICT_CHECK
            or self._conflicts[2] != excluded
        ):
            self._conflicts = (self.conflicting_automations(), now, excluded)
        conflicts = self._conflicts[0]
        identifier = issue_id(ISSUE_CONFLICTING_AUTOMATIONS, entry.entry_id)
        if conflicts:
            names = [
                f"- {state.name if (state := self.hass.states.get(item)) else item}"
                f" (`{item}`)"
                for item in conflicts
            ]
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                identifier,
                is_fixable=False,
                is_persistent=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key=ISSUE_CONFLICTING_AUTOMATIONS,
                translation_placeholders={
                    **placeholders,
                    "automations": "\n".join(names),
                },
            )
        else:
            ir.async_delete_issue(self.hass, DOMAIN, identifier)
        for kind, present in (
            (ISSUE_HEATER_SWITCH_OFF, heater_switch_off),
            (ISSUE_REGULATOR_LOST, self.state.repeated_cuts(now)),
        ):
            identifier = issue_id(kind, entry.entry_id)
            if present:
                ir.async_create_issue(
                    self.hass,
                    DOMAIN,
                    identifier,
                    is_fixable=False,
                    is_persistent=False,
                    severity=ir.IssueSeverity.WARNING,
                    translation_key=kind,
                    translation_placeholders=placeholders,
                )
            else:
                ir.async_delete_issue(self.hass, DOMAIN, identifier)

    def _update_heater_open(self, reason: CutHold | None) -> None:
        """Report a cut of TankWise that it does not close again, in any mode."""
        entry = self.coordinator.config_entry
        identifier = issue_id(ISSUE_HEATER_CUT_OPEN, entry.entry_id)
        if reason is None:
            self.heater_open = None
            ir.async_delete_issue(self.hass, DOMAIN, identifier)
            return
        text = message(self.hass, f"cut_hold_{reason.value}")
        if reason is not self.heater_open:
            log(self.hass, entry.title, "heater_cut_open", reason=text)
        self.heater_open = reason
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            identifier,
            is_fixable=False,
            is_persistent=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=ISSUE_HEATER_CUT_OPEN,
            translation_placeholders={"name": entry.title, "reason": text},
        )

    def _risk_reasons(
        self,
        now: datetime,
        temperature: float | None,
        dues: list[Due],
        degraded: DegradedTarget | None,
    ) -> list[str]:
        """Reasons, besides the plan itself, why an appointment is at risk."""
        reasons: list[str] = []
        if self.coordinator.planner.mode is Mode.OFF or self._excused:
            return reasons
        if self.coordinator.control_switch is None:
            return reasons  # no actuator: nothing to lose, nothing acts
        if self.state.regulator_lost(
            now, self.regulator_margin
        ) and self._heating_before_appointment(now, temperature, degraded):
            reasons.append(RISK_REGULATOR)
        if (
            self.active
            and temperature is None
            and any(item.due - now <= DEGRADED_LOOKAHEAD for item in dues)
        ):
            reasons.append(RISK_PROBE)
        return reasons

    def _heating_before_appointment(
        self, now: datetime, temperature: float | None, degraded: DegradedTarget | None
    ) -> bool:
        """Return True if an appointment needs grid heating before it starts."""
        plan = self.coordinator.planner.plan
        if plan is not None:
            upcoming = [block for block in plan.blocks if block.start > now]
            if not upcoming:
                return False
            first = min(block.start for block in upcoming)
            return any(
                slot.grid_kwh > 0 and now - SLOT < slot.start < first
                for slot in plan.slots
            )
        return (
            degraded is not None
            and degraded.name is not None
            and degraded.target is not None
            and temperature is not None
            and temperature < degraded.target
        )
