"""The tank probe is lost: the estimate and the backup inside Home Assistant.

The decisions are in :mod:`.model.probe_fallback`. Here the estimate is
carried on every minute on a copy of the tank model (the model itself stays
frozen, as always without the probe), the backup is given what it needs to
decide, and its events go to the logbook and to the notices. Everything
that bounds the backup survives a restart.
"""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.util import dt as dt_util

from .const import (
    CONF_CUTOFF_POWER_THRESHOLD,
    CONF_GUARDIAN_MINUTES,
    CONF_OUTLET_TEMPERATURE_SENSOR,
    CONF_PROBE_BACKUP,
    CONF_PROBE_BACKUP_HOURS,
    CONF_RATED_POWER,
    NOTICE_PROBE_APPOINTMENT,
    NOTICE_PROBE_PROBLEM,
    SETTING_MAX_TEMPERATURE,
)
from .inputs import InputError, parse_measurement, state_unit
from .messages import log, message
from .model.control import PROBE_TIMEOUT
from .model.guardian import Guarded
from .model.planning import Mode, is_away
from .model.probe_fallback import (
    EVENT_APPOINTMENT,
    EVENT_ENDED,
    EVENT_STARTED,
    EVENT_STOPPED,
    Estimate,
    FallbackDecision,
    FallbackInput,
    Hold,
    PlannedHeat,
    ProbeFallback,
    gap_only,
    uncertainty_liters,
)
from .model.tank import ModelStatus, TankModel, TankParams, TankSample, TankState

if TYPE_CHECKING:
    from .coordinator import TankReadings, TankWiseCoordinator
    from .model.demand import DemandForecast

_LOGGER = logging.getLogger(__name__)

# kWh to warm one litre of water one degree.
KWH_PER_LITER_K = 4186 / 3.6e6
SLOT = timedelta(minutes=15)
# Modes in which the backup may heat: the ones that heat for the appointments.
BACKUP_MODES = (Mode.AUTO, Mode.ECO, Mode.COMFORT)
REPLAN_PROBE_BACK = "probe_back"


class ProbeBackup:
    """Follow the outages of the tank probe of one TankWise entry."""

    def __init__(self, coordinator: TankWiseCoordinator) -> None:
        """Start with the probe working."""
        self.coordinator = coordinator
        self.hass = coordinator.hass
        self.fallback = ProbeFallback()
        # The copy of the tank model carried on without the probe, and what
        # it gives now. A copy saved before a restart waits in ``_overlay``.
        self.shadow: TankModel | None = None
        self.estimate: Estimate | None = None
        self._overlay: dict[str, Any] | None = None
        self.decision = FallbackDecision()
        # Since the last reading: litres and energy drawn, element energy,
        # whether a meter counted every litre and whether the outlet probe
        # took part.
        self._drawn_liters = 0.0
        self._drawn_kwh = 0.0
        self._heat_kwh = 0.0
        self._metered = True
        self._outlet_used = False
        self._last_step: datetime | None = None
        self._last_volume: float | None = None
        # Element energy of this step, for the counters of the backup.
        self._step_heat = 0.0
        self._recovering = False
        # With the probe working: why the backup would not act if it were
        # lost now (None: it would), once it has been worked out.
        self._ready: tuple[Hold | None] | None = None

    # ------------------------------------------------------------------
    # Options and state
    # ------------------------------------------------------------------

    @property
    def enabled(self) -> bool:
        """Return True if the backup is switched on in the options."""
        return bool(self.coordinator.parameters[CONF_PROBE_BACKUP])

    @property
    def max_time(self) -> timedelta:
        """Return the longest time without the probe."""
        return timedelta(
            hours=float(self.coordinator.parameters[CONF_PROBE_BACKUP_HOURS])
        )

    @property
    def blind(self) -> bool:
        """Return True while an outage of the probe is in progress."""
        return self.fallback.blind is not None

    @property
    def waiting(self) -> bool:
        """Return True while the backup has not given the probe up yet."""
        return self.enabled and self.blind and self.decision.hold is Hold.WAITING

    @property
    def unlearned(self) -> bool:
        """Return True while nothing may be learned (the option is on).

        The outage, and the step in which the probe is trusted again.
        """
        return self.enabled and (self.blind or self._recovering)

    @property
    def heating(self) -> tuple[datetime, datetime] | None:
        """Return (since, appointment) while the backup heats."""
        blind = self.fallback.blind
        if (
            blind is None
            or not self.decision.heat
            or blind.appointment is None
            or blind.heating_since is None
        ):
            return None
        return blind.heating_since, blind.appointment[2]

    def restore(self, data: dict[str, Any]) -> None:
        """Restore the outage in progress saved before a restart."""
        try:
            self.fallback = ProbeFallback.from_dict(data.get("fallback") or {})
        except ValueError as err:
            _LOGGER.warning("Discarding the stored probe backup: %s", err)
            return
        if self.fallback.blind is None:
            return
        overlay = data.get("overlay")
        self._overlay = dict(overlay) if isinstance(overlay, dict) else None
        self._drawn_liters = float(data.get("drawn_liters") or 0.0)
        self._drawn_kwh = float(data.get("drawn_kwh") or 0.0)
        self._heat_kwh = float(data.get("heat_kwh") or 0.0)
        self._metered = bool(data.get("metered", True))
        self._outlet_used = bool(data.get("outlet_used", False))
        step = data.get("last_step")
        self._last_step = dt_util.parse_datetime(step) if step else None
        volume = data.get("last_volume")
        self._last_volume = None if volume is None else float(volume)

    def as_dict(self) -> dict[str, Any]:
        """Return the state that must survive a restart."""
        shadow = self.shadow
        return {
            "fallback": self.fallback.as_dict(),
            "overlay": shadow.blind_overlay() if shadow is not None else self._overlay,
            "drawn_liters": self._drawn_liters,
            "drawn_kwh": self._drawn_kwh,
            "heat_kwh": self._heat_kwh,
            "metered": self._metered,
            "outlet_used": self._outlet_used,
            "last_step": self._last_step.isoformat() if self._last_step else None,
            "last_volume": self._last_volume,
        }

    def _clear(self) -> None:
        self.shadow = None
        self.estimate = None
        self._overlay = None
        self.decision = FallbackDecision()
        self._drawn_liters = self._drawn_kwh = self._heat_kwh = 0.0
        self._metered = True
        self._outlet_used = False
        self._last_step = None
        self._last_volume = None
        self._step_heat = 0.0

    # ------------------------------------------------------------------
    # Every minute
    # ------------------------------------------------------------------

    def gate(self, now: datetime, readings: TankReadings) -> TankReadings:
        """Follow the probe; return the readings the model and the control see.

        With the option on, a probe that is back is not trusted until it
        has given several stable readings, and a probe that stopped
        reporting is no reading at all. With the option off the readings
        are returned as they are.
        """
        coordinator = self.coordinator
        fallback = self.fallback
        self._recovering = False
        updated = readings.temperature_updated
        fresh = (
            None
            if updated is not None and now - updated > PROBE_TIMEOUT
            else readings.temperature
        )
        if fresh is None:
            fallback.lost(now, **self._model_fit())
        elif fallback.blind is None:
            fallback.reading(now, fresh)
            return readings
        elif not self.enabled or fallback.confirm(now, fresh):
            self._recovering = True
            fallback.reading(now, fresh)
            blind = fallback.blind
            if (
                self.enabled
                and self.shadow is not None
                and (blind.energy_kwh > 0 or blind.cutoffs)
            ):
                # What the element put in without the probe is only in the
                # estimate: the returning probe corrects it from there.
                try:
                    coordinator.model.adopt_estimate(self.shadow.blind_overlay())
                except ValueError as err:
                    _LOGGER.warning("Estimate not adopted: %s", err)
            return readings
        return replace(readings, temperature=None) if self.enabled else readings

    def _model_fit(self) -> dict[str, bool]:
        """Return whether the model is fit for the backup, and by which way."""
        coordinator = self.coordinator
        tank = coordinator.data.tank if coordinator.data is not None else None
        return {
            "calibrated": tank is not None
            and tank.available
            and tank.status is ModelStatus.CALIBRATED,
            "gap_only": gap_only(tank, losses_learned=coordinator.model.losses_learned),
        }

    def step(
        self,
        now: datetime,
        sample: TankSample,
        tank: TankState,
        forecast: DemandForecast,
        params: TankParams,
    ) -> None:
        """Carry the estimate on one step, or close the outage that ended."""
        fallback = self.fallback
        blind = fallback.blind
        if blind is None:
            return
        if self._recovering:
            estimate = self.estimate
            measured = tank.liters_available if tank.available else None
            report = fallback.recovered(
                now,
                estimate=estimate,
                measured_liters=measured,
                measured_temperature=tank.equivalent_temperature
                if tank.available
                else None,
            )
            if self.enabled:
                if report and estimate is not None and measured is not None:
                    log(
                        self.hass,
                        self.coordinator.config_entry.title,
                        "probe_trusted",
                        minutes=f"{report['minutes']:.0f}",
                        estimated=f"{estimate.liters:.0f}",
                        measured=f"{measured:.0f}",
                    )
                self.coordinator.planner.request(REPLAN_PROBE_BACK)
            self._clear()
            return
        if self.shadow is None:
            self.shadow = self.coordinator.model.blind_copy()
            if self.shadow is not None and self._overlay is not None:
                try:
                    self.shadow.apply_blind_overlay(self._overlay)
                except ValueError as err:
                    _LOGGER.warning("Stored estimate not readable: %s", err)
            self._overlay = None
        shadow = self.shadow
        if shadow is None:
            self.estimate = None
            return
        previous = self._last_step or blind.since
        self._last_step = now
        metered = sample.meter_configured and sample.hot_water_volume is not None
        draw_kwh = 0.0
        blind_sample = replace(sample, temperature=None, maintenance=True)
        if not metered:
            # No litres counted: the prudent demand of the usage profile.
            self._metered = False
            self._last_volume = None
            if now > previous:
                draw_kwh = max(0.0, forecast.window(previous, now, 0.9))
            blind_sample = replace(
                blind_sample,
                meter_configured=False,
                hot_water_volume=None,
                hot_water_flow=None,
                meter_readings=(),
            )
        result = shadow.blind_step(blind_sample, params, draw_kwh=draw_kwh)
        if result is None:
            self.estimate = None
            return
        state, heat = result
        self._step_heat += heat
        self._heat_kwh += heat
        if sample.outlet_readings:
            self._outlet_used = True
        mains = state.mains_temperature
        if metered:
            volume = sample.hot_water_volume
            assert volume is not None
            if self._last_volume is not None and volume > self._last_volume:
                liters = volume - self._last_volume
                hot = state.hot_layer_temperature or state.equivalent_temperature
                self._drawn_liters += liters
                self._drawn_kwh += (
                    liters * KWH_PER_LITER_K * max(0.0, (hot or mains) - mains)
                )
            self._last_volume = volume
        elif draw_kwh > 0:
            span = max(5.0, params.shower_temperature - mains)
            self._drawn_kwh += draw_kwh
            self._drawn_liters += draw_kwh / (KWH_PER_LITER_K * span)
        self.estimate = self._estimate(now, state, params)

    def _estimate(
        self, now: datetime, state: TankState, params: TankParams
    ) -> Estimate | None:
        blind = self.fallback.blind
        shadow = self.shadow
        mean = state.equivalent_temperature
        if blind is None or shadow is None or mean is None:
            return None
        liters = state.liters_available or 0.0
        full = state.full_temperature or state.cutoff_temperature
        capacity = params.heat_capacity / max(0.1, state.capacity_factor)
        to_cutoff = max(0.0, capacity * (full - mean))
        curve = shadow.heat_curve(params)
        per_liter = KWH_PER_LITER_K * max(
            5.0, params.shower_temperature - state.mains_temperature
        )
        if curve and curve[-1][1] - liters > 1.0:
            per_liter = max(per_liter, curve[-1][0] / (curve[-1][1] - liters))
        return Estimate(
            timestamp=now,
            since=blind.since,
            liters=liters,
            uncertainty_liters=uncertainty_liters(
                now - blind.since,
                self._drawn_liters,
                metered=self._metered,
                # Only the backup accepts an uncertain model, with a margin.
                unanchored=self.enabled and blind.unanchored,
            ),
            temperature=mean,
            full_temperature=full,
            to_cutoff_kwh=to_cutoff,
            kwh_per_liter=per_liter,
            drawn_liters=self._drawn_liters,
            drawn_kwh=self._drawn_kwh,
            metered=self._metered,
            heat_kwh=self._heat_kwh,
            outlet_used=self._outlet_used,
            loss_kw=max(
                0.0, state.ua_w_per_k * (full - params.ambient_temperature) / 1000
            ),
            heat_curve=curve,
        )

    # ------------------------------------------------------------------
    # The backup
    # ------------------------------------------------------------------

    async def async_decide(
        self,
        now: datetime,
        readings: TankReadings,
        tank: TankState,
        guarded: list[Guarded],
        *,
        extra_liters: float,
        safety_cut: bool | None,
    ) -> FallbackDecision:
        """Take the step of the backup; log and tell what it did."""
        if self.fallback.blind is None:
            self.decision = FallbackDecision()
            try:
                self._ready = (
                    self.fallback.ready(
                        self._input(
                            now,
                            readings,
                            tank,
                            guarded,
                            extra_liters=extra_liters,
                            safety_cut=safety_cut,
                        ),
                        **self._model_fit(),
                    ),
                )
            except Exception:  # never let the backup stop the control loop
                _LOGGER.exception("Could not tell whether the backup is ready")
                self._ready = None
            return self.decision
        self._ready = None
        heat_kwh, self._step_heat = self._step_heat, 0.0
        try:
            self.decision = self.fallback.decide(
                self._input(
                    now,
                    readings,
                    tank,
                    guarded,
                    extra_liters=extra_liters,
                    safety_cut=safety_cut,
                    heat_kwh=heat_kwh,
                )
            )
        except Exception:  # never let the backup stop the control loop
            _LOGGER.exception("Could not decide the backup without the probe")
            self.decision = FallbackDecision(hold=Hold.NO_ESTIMATE)
        if self.decision.events:
            await self._async_events(self.decision)
        return self.decision

    def _input(
        self,
        now: datetime,
        readings: TankReadings,
        tank: TankState,
        guarded: list[Guarded],
        *,
        extra_liters: float,
        safety_cut: bool | None,
        heat_kwh: float = 0.0,
    ) -> FallbackInput:
        """Return what the backup sees now."""
        coordinator = self.coordinator
        controller = coordinator.controller
        planner = coordinator.planner
        parameters = coordinator.parameters
        mode = planner.mode
        upcoming = min(
            (item.start for item in guarded if item.start > now), default=None
        )
        plan = planner.plan
        planned: list[PlannedHeat] = []
        if (
            plan is not None
            and upcoming is not None
            # A plan that takes the tank to the anti-legionella target
            # first is not for the appointment: none of it is run.
            and not (plan.legionella is not None and plan.legionella[0] < upcoming)
        ):
            planned = [
                PlannedHeat(slot.start, slot.grid_kwh)
                for slot in plan.slots
                if slot.grid_kwh > 0 and not slot.rescue and slot.start < upcoming
            ]
        prices = planner.prices
        return FallbackInput(
            now=now,
            enabled=self.enabled,
            max_time=self.max_time,
            min_outage=PROBE_TIMEOUT,
            acts=controller.active
            and mode in BACKUP_MODES
            and controller.boost is None,
            away=is_away(mode, readings.occupancy),
            power=readings.power,
            manual=readings.manual_mode,
            safety_cut=safety_cut,
            max_temperature=coordinator.settings[SETTING_MAX_TEMPERATURE],
            power_threshold=float(parameters[CONF_CUTOFF_POWER_THRESHOLD]),
            estimate=self.estimate,
            cutoff_samples=len(tank.cutoff_samples),
            last_cutoff=tank.last_cutoff,
            appointments=guarded,
            extra_liters=extra_liters,
            lead=timedelta(minutes=float(parameters[CONF_GUARDIAN_MINUTES]))
            if controller.guardian_enabled
            else timedelta(0),
            planned=planned,
            prices=[
                (prices.start + index * SLOT, price)
                for index, price in enumerate(prices.buy)
            ]
            if prices is not None
            else [],
            heater_power_w=tank.heater_power_w or float(parameters[CONF_RATED_POWER]),
            heat_kwh=heat_kwh,
            price=readings.price,
            outlet_temperature=self._outlet_temperature(),
        )

    def _outlet_temperature(self) -> float | None:
        """Return the outlet probe now; None without one or without data."""
        entity_id = self.coordinator.config_entry.options.get(
            CONF_OUTLET_TEMPERATURE_SENSOR
        )
        state = self.hass.states.get(entity_id) if entity_id else None
        if state is None:
            return None
        try:
            return parse_measurement(state.state, state_unit(state), "temperature")
        except InputError:
            return None

    async def async_on_cutoff(self, now: datetime) -> None:
        """The thermostat cut during a heating of the backup: the tank is full."""
        coordinator = self.coordinator
        self.fallback.on_cutoff(now)
        params = coordinator.tank_params_at(now)
        if self.shadow is not None:
            self.shadow.assume_full(params)
            state = self.shadow.blind_step(
                TankSample(timestamp=now, temperature=None, power=0.0), params
            )
            if state is not None:
                self.estimate = self._estimate(now, state[0], params)
        temperature = (
            self.estimate.full_temperature if self.estimate is not None else None
        )
        log(
            self.hass,
            coordinator.config_entry.title,
            "backup_cutoff",
            temperature=f"{temperature:.1f}" if temperature is not None else "?",
        )
        await coordinator.async_save_now()

    async def _async_events(self, decision: FallbackDecision) -> None:
        """Write the events of the backup in the logbook and send its notices."""
        coordinator = self.coordinator
        hass = self.hass
        title = coordinator.config_entry.title
        notifier = coordinator.notifier
        for event in decision.events:
            data = event.data
            if event.kind == EVENT_STARTED:
                budget = data.get("budget_kwh")
                log(
                    hass,
                    title,
                    "backup_started",
                    name=data["name"],
                    time=_clock(data["due"]),
                    reason=message(hass, f"backup_source_{data['source']}"),
                    liters=f"{data['liters']:.0f}",
                    needed=f"{data['needed']:.0f}",
                    budget=f"{budget:.2f}" if budget is not None else "?",
                )
            elif event.kind == EVENT_ENDED:
                reason = data["reason"]
                key = f"backup_end_{reason}"
                if key in _END_KEYS:
                    text = message(hass, key)
                else:
                    text = message(
                        hass, "backup_end_other", hold=self.hold_text(Hold(reason))
                    )
                log(
                    hass,
                    title,
                    "backup_ended",
                    name=data.get("name") or "?",
                    reason=text,
                    kwh=f"{data['energy_kwh']:.2f}",
                )
            elif event.kind == EVENT_STOPPED:
                reason = message(hass, f"backup_stop_{data['reason']}")
                log(hass, title, "backup_stopped", reason=reason)
                if data.get("notify") and (
                    notifier.enabled(NOTICE_PROBE_APPOINTMENT)
                    or notifier.enabled(NOTICE_PROBE_PROBLEM)
                ):
                    await notifier.async_send(
                        f"{NOTICE_PROBE_APPOINTMENT}_stopped",
                        message(hass, "notify_backup_stopped", reason=reason),
                    )
            elif event.kind == EVENT_APPOINTMENT and notifier.enabled(
                NOTICE_PROBE_APPOINTMENT
            ):
                liters = data.get("liters")
                await notifier.async_send(
                    NOTICE_PROBE_APPOINTMENT,
                    message(
                        hass,
                        f"notify_probe_appointment_{data['cover']}",
                        name=data["name"],
                        time=_clock(data["due"]),
                        liters=f"{liters:.0f}" if liters is not None else "?",
                        needed=f"{data['needed']:.0f}",
                    ),
                )
        # At once: a restart must find the counters, not start again.
        await coordinator.async_save_now()

    def hold_text(self, hold: Hold) -> str:
        """Return why the backup does not act, in the language of the home."""
        return message(self.hass, f"backup_hold_{hold.value}")

    # ------------------------------------------------------------------
    # What the entities and the notices show
    # ------------------------------------------------------------------

    def covering(self) -> tuple[str, datetime] | None:
        """Return (name, start) of the appointment the backup will heat for."""
        blind = self.fallback.blind
        if blind is None or not self.decision.armed or blind.appointment is None:
            return None
        return blind.appointment[1], blind.appointment[2]

    def status(self) -> dict[str, Any]:
        """Return the backup in the outage in progress, for the attributes."""
        blind = self.fallback.blind
        if blind is None:
            return {}
        hold = self.decision.hold or blind.hold
        covering = self.covering()
        deadline = self.fallback.deadline(self.max_time)
        return {
            "backup_enabled": self.enabled,
            "backup_active": self.decision.heat,
            "backup_appointment": covering[0] if covering else None,
            "backup_due": covering[1].isoformat() if covering else None,
            "backup_energy_kwh": round(blind.energy_kwh, 3),
            "backup_max_energy_kwh": round(blind.budget_kwh, 3)
            if blind.budget_kwh is not None and covering
            else None,
            "backup_deadline": deadline.isoformat()
            if deadline is not None and self.enabled
            else None,
            "backup_hold": hold.value if hold else None,
            "backup_stopped": blind.stopped.value if blind.stopped else None,
        }

    def readiness(self) -> dict[str, Any]:
        """Return whether the backup would act, before the probe is lost.

        With the probe down it is what the backup does now. ``backup_ready``
        is None until the first step has worked it out.
        """
        hold: Hold | None
        if self.fallback.blind is not None:
            ready, hold = self.decision.armed, self.decision.hold
        elif not self.enabled:
            ready, hold = False, Hold.OPTION_OFF
        elif self._ready is None:
            ready, hold = None, None
        else:
            hold = self._ready[0]
            ready = hold is None
        return {
            "backup_ready": ready,
            "backup_not_ready_reason": hold.value if hold else None,
        }

    def report(self) -> dict[str, Any]:
        """Return the estimate and the backup, for the diagnostics."""
        blind = self.fallback.blind
        reliable = self.fallback.reliable_for()
        return {
            "enabled": self.enabled,
            **self.readiness(),
            "probe_reliable_minutes": None
            if reliable is None
            else round(reliable.total_seconds() / 60, 1),
            "max_hours": self.max_time.total_seconds() / 3600,
            "outage": None if blind is None else blind.as_dict(),
            "status": self.status(),
            "estimate": None if self.estimate is None else self.estimate.as_dict(),
            "last_outage": self.fallback.last_report,
        }


_END_KEYS = frozenset(
    f"backup_end_{reason}"
    for reason in (
        "planned",
        "cheapest",
        "guardian",
        "cutoff",
        "stopped",
        "expired",
        "no_appointment",
    )
)


def _clock(moment: datetime) -> str:
    return dt_util.as_local(moment).strftime("%H:%M")
