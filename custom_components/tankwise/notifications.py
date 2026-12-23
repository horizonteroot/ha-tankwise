"""Optional notices: the plan at risk, the guardian, shortages and the probe.

Each kind is sent only when it is chosen in the options. The notices go to
the notify entities or notify actions configured; without any, to a
persistent notification of Home Assistant. The texts are in ``messages.py``.
"""

from __future__ import annotations

from datetime import datetime, timedelta
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.components import persistent_notification
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util

from .const import (
    CONF_NOTIFY_EVENTS,
    CONF_NOTIFY_RISK_DEBOUNCE,
    CONF_NOTIFY_TARGETS,
    DOMAIN,
    NOTICE_GUARDIAN,
    NOTICE_PLAN_AT_RISK,
    NOTICE_PROBE_PROBLEM,
    NOTICE_RETURN_FLUSH,
    NOTICE_SHORTAGE,
    NOTICE_UNUSUAL_DEMAND,
)
from .messages import MESSAGES, message, number
from .model.probe_fallback import Hold
from .model.probe_health import NOTICE_OUTAGE, NOTICE_RECOVERED, ProbeNotice

if TYPE_CHECKING:
    from .coordinator import TankWiseCoordinator
    from .model.guardian import Intervention
    from .model.tank import ConsumptionEvent, TankState
    from .probe_backup import ProbeBackup

_LOGGER = logging.getLogger(__name__)

NOTIFY_DOMAIN = "notify"
SERVICE_SEND_MESSAGE = "send_message"
# Not a notice to choose in the options: the answer to a boost asked for.
NOTICE_BOOST_SKIPPED = "boost_skipped"


class Notifier:
    """Send the notices chosen in the options."""

    def __init__(self, coordinator: TankWiseCoordinator) -> None:
        """Initialise the notifier."""
        self.coordinator = coordinator
        self.hass = coordinator.hass
        # Plan at risk: since when, and whether it was already notified.
        self._risk_since: datetime | None = None
        self._risk_notified = False
        # The last shortage seen (the first update only takes note of it).
        self._last_shortage: datetime | None = None
        self._started = False

    def enabled(self, kind: str) -> bool:
        """Return True if the notices of a kind are sent."""
        return kind in (self.coordinator.parameters.get(CONF_NOTIFY_EVENTS) or [])

    async def async_update(
        self,
        now: datetime,
        tank: TankState,
        risk_reasons: list[str],
        at_risk: list[str],
    ) -> None:
        """Follow the plan at risk (debounced) and the shortages."""
        await self._async_risk(now, risk_reasons, at_risk)
        await self._async_shortage(tank.last_consumption)
        self._started = True

    async def _async_risk(
        self, now: datetime, reasons: list[str], at_risk: list[str]
    ) -> None:
        if not reasons:
            self._risk_since = None
            self._risk_notified = False
            return
        self._risk_since = self._risk_since or now
        debounce = timedelta(
            minutes=float(self.coordinator.parameters[CONF_NOTIFY_RISK_DEBOUNCE])
        )
        if self._risk_notified or now - self._risk_since < debounce:
            return
        self._risk_notified = True
        if not self.enabled(NOTICE_PLAN_AT_RISK):
            return
        names = {item.id: item.name for item in self.coordinator.appointments}
        texts = [self._risk_text(reason) for reason in reasons]
        appointments = ", ".join(names.get(item, item) for item in at_risk)
        key = (
            "notify_plan_at_risk_appointments"
            if appointments
            else "notify_plan_at_risk"
        )
        await self.async_send(
            NOTICE_PLAN_AT_RISK,
            message(
                self.hass, key, reasons="; ".join(texts), appointments=appointments
            ),
        )

    def _risk_text(self, reason: str) -> str:
        key = f"risk_{reason}"
        return message(self.hass, key) if key in MESSAGES["en"] else reason

    async def _async_shortage(self, event: ConsumptionEvent | None) -> None:
        if event is None or not event.shortage:
            return
        if self._last_shortage is not None and event.start <= self._last_shortage:
            return
        self._last_shortage = event.start
        if not self._started or event.maintenance or event.meter_invalid:
            return  # already there at the start, or not a real one
        if not self.enabled(NOTICE_SHORTAGE):
            return
        time = dt_util.as_local(event.end).strftime("%H:%M")
        if event.short_liters is not None:
            text = message(
                self.hass,
                "notify_shortage_measured",
                time=time,
                liters=f"{event.short_liters:.0f}",
                temperature=f"{event.min_temperature:.0f}",
            )
        else:
            text = message(self.hass, "notify_shortage", time=time)
        await self.async_send(NOTICE_SHORTAGE, text)

    async def async_guardian(self, intervention: Intervention) -> None:
        """The guardian started to heat for an appointment."""
        if not self.enabled(NOTICE_GUARDIAN):
            return
        await self.async_send(
            NOTICE_GUARDIAN,
            message(
                self.hass,
                "notify_guardian",
                name=intervention.name,
                time=dt_util.as_local(intervention.due).strftime("%H:%M"),
                available=f"{intervention.available_liters:.0f}",
                needed=f"{intervention.needed_liters:.0f}",
            ),
        )

    async def async_unusual_demand(self) -> None:
        """Much more hot water than a usual day is being used today."""
        if not self.enabled(NOTICE_UNUSUAL_DEMAND):
            return
        await self.async_send(
            NOTICE_UNUSUAL_DEMAND, message(self.hass, "notify_unusual_demand")
        )

    async def async_return_flush(self) -> None:
        """The return cycle is done: the taps must run before the first shower."""
        if not self.enabled(NOTICE_RETURN_FLUSH):
            return
        await self.async_send(
            NOTICE_RETURN_FLUSH, message(self.hass, "notify_return_flush")
        )

    async def async_probe(
        self, notice: ProbeNotice, *, no_grid: bool, backup: ProbeBackup | None = None
    ) -> None:
        """The tank probe gives no data, is back, or keeps restarting.

        ``no_grid``: TankWise is in a mode that acts, so without the probe
        nothing is heated from the grid. ``backup``: with its option on,
        the notice says whether it will heat, and for which appointment.
        """
        if not self.enabled(NOTICE_PROBE_PROBLEM):
            return
        if notice.kind == NOTICE_OUTAGE:
            assert notice.since is not None
            time = dt_util.as_local(notice.since).strftime("%H:%M")
            covering = backup.covering() if backup is not None else None
            if backup is None or not backup.enabled or not no_grid:
                text = message(
                    self.hass,
                    "notify_probe_outage_no_grid" if no_grid else "notify_probe_outage",
                    time=time,
                )
            elif covering is not None:
                text = message(
                    self.hass,
                    "notify_probe_outage_backup",
                    time=time,
                    name=covering[0],
                    due=dt_util.as_local(covering[1]).strftime("%H:%M"),
                )
            else:
                hold = backup.decision.hold or Hold.WAITING
                text = message(
                    self.hass,
                    "notify_probe_outage_no_backup",
                    time=time,
                    reason=backup.hold_text(hold),
                )
        elif notice.kind == NOTICE_RECOVERED:
            assert notice.duration is not None
            text = message(
                self.hass,
                "notify_probe_recovered",
                duration=self._duration(notice.duration),
            )
        else:
            text = message(self.hass, "notify_probe_restarts", count=notice.restarts)
        # Each kind in its own persistent notification: the recovery does
        # not hide the outage it closes.
        await self.async_send(f"{NOTICE_PROBE_PROBLEM}_{notice.kind}", text)

    def _duration(self, value: timedelta) -> str:
        minutes = max(1, round(value.total_seconds() / 60))
        if minutes < 60:
            return message(self.hass, "duration_minutes", minutes=minutes)
        return message(
            self.hass, "duration_hours", hours=minutes // 60, minutes=minutes % 60
        )

    async def async_boost_skipped(self, temperature: float, target: float) -> None:
        """A boost was asked for with the tank already at its target.

        Whoever asked must know why nothing happens: always a persistent
        notification, and also the notification targets when there are any.
        """
        entry = self.coordinator.config_entry
        key = (
            "notify_boost_skipped_above"
            if temperature > target
            else "notify_boost_skipped_close"
        )
        text = message(
            self.hass,
            key,
            temperature=number(self.hass, temperature),
            target=number(self.hass, target),
        )
        title = message(self.hass, "notify_title", name=entry.title)
        persistent_notification.async_create(
            self.hass,
            text,
            title=title,
            notification_id=f"{DOMAIN}_{entry.entry_id}_{NOTICE_BOOST_SKIPPED}",
        )
        for target_id in self.coordinator.parameters.get(CONF_NOTIFY_TARGETS) or []:
            await self._async_send_to(str(target_id), title, text)

    async def async_send(self, kind: str, text: str) -> None:
        """Send a notice to every target, or as a persistent notification."""
        entry = self.coordinator.config_entry
        title = message(self.hass, "notify_title", name=entry.title)
        targets = [
            str(target)
            for target in self.coordinator.parameters.get(CONF_NOTIFY_TARGETS) or []
        ]
        sent = False
        for target in targets:
            sent = await self._async_send_to(target, title, text) or sent
        if not sent:
            persistent_notification.async_create(
                self.hass,
                text,
                title=title,
                notification_id=f"{DOMAIN}_{entry.entry_id}_{kind}",
            )

    async def _async_send_to(self, target: str, title: str, text: str) -> bool:
        """Send to a notify entity or a notify action; False if it failed."""
        domain, _, name = target.partition(".")
        data: dict[str, Any] = {"message": text, "title": title}
        if domain == NOTIFY_DOMAIN and self.hass.states.get(target) is not None:
            service = SERVICE_SEND_MESSAGE
            data["entity_id"] = target
        elif name and self.hass.services.has_service(domain, name):
            service = name
        else:
            _LOGGER.warning("Notification target %s not found", target)
            return False
        try:
            await self.hass.services.async_call(domain, service, data, blocking=True)
        except (HomeAssistantError, ValueError) as err:
            _LOGGER.warning("Could not notify %s: %s", target, err)
            return False
        return True
