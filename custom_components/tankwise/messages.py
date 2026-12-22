"""Logbook messages of TankWise (English and Spanish)."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.core import HomeAssistant

from .const import DOMAIN

_LOGGER = logging.getLogger(__package__)

LOGBOOK_DOMAIN = "logbook"

MESSAGES: dict[str, dict[str, str]] = {
    "en": {
        "rescue": "Rescue recharge planned for {name} ({time}): {kwh} kWh, {cost} €",
        "manual_on": "The regulator manual mode was switched on outside the plan",
        "manual_off": (
            "The regulator manual mode was switched off during a planned heating"
        ),
        "plan": "Heating from the grid until {end} (plan: {kwh} kWh at {price} €/kWh)",
        "plan_done": "Regulator back to automatic: the planned heating is over",
        "degraded": "Degraded mode: heating to {target} °C for {name} ({time})",
        "degraded_fixed": "Degraded mode: heating to {target} °C until {time}",
        "degraded_done": "Degraded mode: heating finished at {temperature} °C",
        "mode": "Regulator back to automatic: mode changed to {mode}",
        "max_temperature": (
            "Safety: {temperature} °C is above the maximum of {max} °C, "
            "regulator back to automatic"
        ),
        "cutoff": "Thermostat cut-off at {temperature} °C, regulator back to automatic",
        "too_long": (
            "Safety: more than 2 hours in manual mode, "
            "regulator back to automatic for 15 minutes"
        ),
        "probe_lost": (
            "Safety: the tank temperature is not available, regulator back to automatic"
        ),
        "regulator_lost": (
            "The regulator has been unavailable for {minutes} min: "
            "heater switch opened as a last resort"
        ),
        "regulator_back": (
            "The regulator is back: set to automatic and heater switch closed again"
        ),
        "heater_cut_open": "The heater switch is not closed again: {reason}",
        "cut_hold_touched": (
            "something else switched it, or it became unavailable, after "
            "TankWise opened it"
        ),
        "cut_hold_safety_cut": "the safety cut entity went on",
        "cut_hold_context": (
            "its last change is not TankWise's cut (for example, after a "
            "restart of Home Assistant)"
        ),
        "cut_hold_safety_unknown": (
            "the safety cut entity is unknown or unavailable; it is closed "
            "when the entity is off again"
        ),
        "cut_hold_probe": (
            "the tank temperature is not available; it is closed when the probe is back"
        ),
        "cut_hold_too_hot": (
            "the tank is at the safety maximum; it is closed when the tank cools"
        ),
        "degraded_on_probe": (
            "Degraded mode: the tank temperature is not available, "
            "no grid heating until it is back"
        ),
        "degraded_on_no_plan": (
            "Degraded mode: there is no plan (prices or tank model missing), "
            "simple rule before each appointment"
        ),
        "degraded_off": "Degraded mode over: back to the plan",
        "anti_legionella_done": "Anti-legionella cycle done: 60 °C or more for an hour",
        "anti_legionella_impossible": (
            "The anti-legionella cycle cannot be planned: the thermostat cuts off "
            "at {cutoff} °C, below 60 °C"
        ),
        "away_no_grid": "Home empty: no grid heating until somebody is back",
        "away_legionella_off": (
            "Home empty: no grid heating and no anti-legionella cycles until "
            "somebody is back (a cycle the sun does still counts)"
        ),
        "away_legionella_solar_only": (
            "Home empty: no grid heating; anti-legionella cycles only in hours "
            "with enough sun"
        ),
        "away_legionella_normal": (
            "Home empty: no grid heating; the weekly anti-legionella cycle "
            "goes on with the sun only"
        ),
        "return_cycle_planned": (
            "Somebody is back after {days} days without an anti-legionella "
            "cycle: a return cycle is planned before the hot water is used"
        ),
        "return_cycle_planned_unknown": (
            "Somebody is back and no anti-legionella cycle is known: a return "
            "cycle is planned before the hot water is used"
        ),
        "return_cycle_done": (
            "Return cycle done: let the hot water run at every tap before the "
            "first shower"
        ),
        "notify_return_flush": (
            "The water has been through the anti-legionella cycle: let the hot "
            "water run at every tap for a couple of minutes before the first "
            "shower."
        ),
        "allowance": (
            "Heating until {end} with the regulator in automatic and a grid "
            "allowance of {watts} W ({surplus} W of surplus expected; plan: "
            "{kwh} kWh at {price} €/kWh)"
        ),
        "allowance_done": (
            "Grid target of the regulator back to {value} W: the heating with a "
            "grid allowance is over"
        ),
        "allowance_restored": (
            "Grid target of the regulator back to {value} W: a grid allowance "
            "was left in force (restart or reload)"
        ),
        "allowance_failed": (
            "The regulator did not take the grid target: this heating goes on "
            "in manual mode"
        ),
        "away": "Home empty and no solar heating while away: regulator output off",
        "away_done": (
            "Regulator output on again: the solar heating is no longer held back"
        ),
        "sell": (
            "Selling the solar surplus ({price} €/kWh pays more than heating "
            "later): regulator output off"
        ),
        "sell_done": "Regulator output on again: the surplus heats the water",
        "boost_started": "Boost: heating to {target} °C{limit}",
        "boost_limit": " (at most until {time})",
        "boost_retargeted": "Boost: the target is now {target} °C",
        "boost_not_needed": (
            "Boost not needed: the water is already at {temperature} °C "
            "(target {target} °C)"
        ),
        "boost_finished": (
            "Boost finished ({reason}) at {temperature} °C: {kwh} kWh, {cost} €"
        ),
        "boost_reason_target": "target reached",
        "boost_reason_thermostat": "thermostat cut-off",
        "boost_reason_duration": "maximum duration",
        "boost_reason_safety": "safety",
        "boost_reason_cancelled": "cancelled",
        "notify_boost_skipped_above": (
            "The water heater is already at {temperature} °C, above the boost "
            "target ({target} °C). The boost was not started."
        ),
        "notify_boost_skipped_close": (
            "The water heater is already at {temperature} °C, as good as at the "
            "boost target ({target} °C). The boost was not started."
        ),
        "guardian_started": (
            "Guardian: heating for {name} ({time}): {available} useful L "
            "available, {needed} L needed"
        ),
        "guardian_ended": (
            "Guardian: heating for {name} finished ({reason}) at {liters} useful L"
        ),
        "guardian_end_covered": "appointment covered",
        "guardian_end_full": "tank full",
        "guardian_end_appointment": "the appointment started",
        "guardian_end_cancelled": "appointment cancelled",
        "guardian_end_disabled": "guardian switched off",
        "guardian_end_mode": "TankWise cannot act now",
        "guardian_end_unknown": "useful litres unknown",
        "notify_title": "TankWise: {name}",
        "notify_plan_at_risk": "The hot water plan is at risk: {reasons}.",
        "notify_plan_at_risk_appointments": (
            "The hot water plan is at risk ({appointments}): {reasons}."
        ),
        "risk_appointments": "an appointment will not be covered in time",
        "risk_demand": "the expected demand will not be covered",
        "risk_solar_priority": "waiting for a solar surplus that may not come",
        "risk_regulator_unavailable": "the regulator is unavailable",
        "risk_probe_unavailable": "the tank temperature is unavailable",
        "notify_shortage_measured": (
            "Hot water ran short at {time}: about {liters} L missing, "
            "the water fell to {temperature} °C."
        ),
        "notify_shortage": "Hot water ran short at {time}.",
        "notify_probe_outage": (
            "The tank probe has given no data since {time}. The tank model is "
            "frozen until it is back."
        ),
        "notify_probe_outage_no_grid": (
            "The tank probe has given no data since {time}. The tank model is "
            "frozen and TankWise does not heat from the grid until it is back."
        ),
        "notify_probe_recovered": (
            "The tank probe is back after {duration} without data."
        ),
        "notify_probe_restarts": (
            "The device of the tank probe has restarted {count} times in the "
            "last 24 hours. Check its power supply and its cable."
        ),
        "duration_minutes": "{minutes} min",
        "duration_hours": "{hours} h {minutes} min",
        "notify_unusual_demand": (
            "More hot water than usual is being used today. Are there guests? "
            "Switch Guests on or mark the day as atypical."
        ),
        "notify_guardian": (
            "Guardian: heating now for {name} ({time}). {available} useful L "
            "available, {needed} L needed."
        ),
    },
    "es": {
        "rescue": (
            "Recarga de rescate prevista para {name} ({time}): {kwh} kWh, {cost} €"
        ),
        "manual_on": "El modo manual del regulador se encendió fuera del plan",
        "manual_off": (
            "El modo manual del regulador se apagó durante un calentamiento planificado"
        ),
        "plan": "Calentando de red hasta las {end} (plan: {kwh} kWh a {price} €/kWh)",
        "plan_done": "Regulador en automático: terminó el calentamiento planificado",
        "degraded": "Modo degradado: calentando hasta {target} °C para {name} ({time})",
        "degraded_fixed": (
            "Modo degradado: calentando hasta {target} °C hasta las {time}"
        ),
        "degraded_done": "Modo degradado: calentamiento terminado a {temperature} °C",
        "mode": "Regulador en automático: el modo pasó a {mode}",
        "max_temperature": (
            "Seguridad: {temperature} °C supera el máximo de {max} °C, "
            "regulador en automático"
        ),
        "cutoff": "Corte del termostato a {temperature} °C, regulador en automático",
        "too_long": (
            "Seguridad: más de 2 horas en modo manual, "
            "regulador en automático durante 15 minutos"
        ),
        "probe_lost": (
            "Seguridad: la temperatura del termo no está disponible, "
            "regulador en automático"
        ),
        "regulator_lost": (
            "El regulador lleva {minutes} min sin estar disponible: "
            "se abre el interruptor del termo como último recurso"
        ),
        "regulator_back": (
            "El regulador ha vuelto: en automático y el interruptor del termo "
            "cerrado de nuevo"
        ),
        "heater_cut_open": "El interruptor del termo no se vuelve a cerrar: {reason}",
        "cut_hold_touched": (
            "otra cosa lo cambió, o dejó de estar disponible, después de que "
            "TankWise lo abriera"
        ),
        "cut_hold_safety_cut": "la entidad de corte de seguridad se activó",
        "cut_hold_context": (
            "su último cambio no es el corte de TankWise (por ejemplo, tras "
            "reiniciar Home Assistant)"
        ),
        "cut_hold_safety_unknown": (
            "la entidad de corte de seguridad es desconocida o no está "
            "disponible; se cierra cuando vuelva a estar apagada"
        ),
        "cut_hold_probe": (
            "la temperatura del depósito no está disponible; se cierra cuando "
            "vuelva la sonda"
        ),
        "cut_hold_too_hot": (
            "el depósito está en el máximo de seguridad; se cierra cuando se enfríe"
        ),
        "degraded_on_probe": (
            "Modo degradado: la temperatura del termo no está disponible, "
            "no se calienta de red hasta que vuelva"
        ),
        "degraded_on_no_plan": (
            "Modo degradado: no hay plan (faltan precios o el modelo del termo), "
            "regla simple antes de cada cita"
        ),
        "degraded_off": "Fin del modo degradado: se vuelve al plan",
        "anti_legionella_done": (
            "Ciclo antilegionela hecho: 60 °C o más durante una hora"
        ),
        "anti_legionella_impossible": (
            "No se puede planificar el ciclo antilegionela: el termostato corta a "
            "{cutoff} °C, por debajo de 60 °C"
        ),
        "away_no_grid": (
            "Casa vacía: sin calentar desde la red hasta que vuelva alguien"
        ),
        "away_legionella_off": (
            "Casa vacía: sin calentar desde la red y sin ciclos antilegionela "
            "hasta que vuelva alguien (un ciclo que haga el sol sigue contando)"
        ),
        "away_legionella_solar_only": (
            "Casa vacía: sin calentar desde la red; ciclos antilegionela solo "
            "en horas con sol suficiente"
        ),
        "away_legionella_normal": (
            "Casa vacía: sin calentar desde la red; el ciclo antilegionela "
            "semanal sigue solo con el sol"
        ),
        "return_cycle_planned": (
            "Ha vuelto alguien tras {days} días sin ciclo antilegionela: se "
            "planifica un ciclo de vuelta antes de usar el agua caliente"
        ),
        "return_cycle_planned_unknown": (
            "Ha vuelto alguien y no consta ningún ciclo antilegionela: se "
            "planifica un ciclo de vuelta antes de usar el agua caliente"
        ),
        "return_cycle_done": (
            "Ciclo de vuelta hecho: deja correr el agua caliente de cada grifo "
            "antes de la primera ducha"
        ),
        "notify_return_flush": (
            "El agua ya ha pasado el ciclo antilegionela: deja correr el agua "
            "caliente de cada grifo un par de minutos antes de la primera ducha."
        ),
        "allowance": (
            "Calentando hasta las {end} con el regulador en automático y una "
            "importación autorizada de {watts} W (excedente previsto: {surplus} W; "
            "plan: {kwh} kWh a {price} €/kWh)"
        ),
        "allowance_done": (
            "Objetivo de red del regulador de nuevo en {value} W: terminó el "
            "calentamiento con importación autorizada"
        ),
        "allowance_restored": (
            "Objetivo de red del regulador de nuevo en {value} W: había quedado "
            "una importación autorizada en vigor (reinicio o recarga)"
        ),
        "allowance_failed": (
            "El regulador no aceptó el objetivo de red: este calentamiento "
            "sigue en modo manual"
        ),
        "away": (
            "Casa vacía y sin calentar con sol durante la ausencia: salida del "
            "regulador apagada"
        ),
        "away_done": (
            "Salida del regulador encendida de nuevo: ya no se retiene el "
            "calentamiento con sol"
        ),
        "sell": (
            "Vendiendo el excedente solar ({price} €/kWh paga más que calentar "
            "después): salida del regulador apagada"
        ),
        "sell_done": "Salida del regulador encendida: el excedente calienta el agua",
        "boost_started": "Boost: calentando hasta {target} °C{limit}",
        "boost_limit": " (como mucho hasta las {time})",
        "boost_retargeted": "Boost: el objetivo pasa a {target} °C",
        "boost_not_needed": (
            "Boost innecesario: el agua ya está a {temperature} °C "
            "(objetivo {target} °C)"
        ),
        "boost_finished": (
            "Boost terminado ({reason}) a {temperature} °C: {kwh} kWh, {cost} €"
        ),
        "boost_reason_target": "objetivo alcanzado",
        "boost_reason_thermostat": "corte del termostato",
        "boost_reason_duration": "duración máxima",
        "boost_reason_safety": "seguridad",
        "boost_reason_cancelled": "cancelado",
        "notify_boost_skipped_above": (
            "El termo ya está a {temperature} °C, por encima del objetivo del "
            "boost ({target} °C). No se ha iniciado."
        ),
        "notify_boost_skipped_close": (
            "El termo ya está a {temperature} °C, prácticamente en el objetivo "
            "del boost ({target} °C). No se ha iniciado."
        ),
        "guardian_started": (
            "Guardián: calentando para {name} ({time}): hay {available} L útiles "
            "y hacen falta {needed} L"
        ),
        "guardian_ended": (
            "Guardián: fin del calentamiento para {name} ({reason}) "
            "con {liters} L útiles"
        ),
        "guardian_end_covered": "cita cubierta",
        "guardian_end_full": "termo lleno",
        "guardian_end_appointment": "empezó la cita",
        "guardian_end_cancelled": "cita cancelada",
        "guardian_end_disabled": "guardián desactivado",
        "guardian_end_mode": "TankWise no puede actuar ahora",
        "guardian_end_unknown": "litros útiles desconocidos",
        "notify_title": "TankWise: {name}",
        "notify_plan_at_risk": "El plan de agua caliente está en riesgo: {reasons}.",
        "notify_plan_at_risk_appointments": (
            "El plan de agua caliente está en riesgo ({appointments}): {reasons}."
        ),
        "risk_appointments": "una cita no se cubrirá a tiempo",
        "risk_demand": "la demanda prevista no se cubrirá",
        "risk_solar_priority": "se espera un excedente solar que puede no llegar",
        "risk_regulator_unavailable": "el regulador no está disponible",
        "risk_probe_unavailable": "la temperatura del termo no está disponible",
        "notify_shortage_measured": (
            "Faltó agua caliente a las {time}: unos {liters} L de menos, "
            "el agua bajó a {temperature} °C."
        ),
        "notify_shortage": "Faltó agua caliente a las {time}.",
        "notify_probe_outage": (
            "La sonda del termo no da datos desde las {time}. El modelo del "
            "termo está congelado hasta que vuelva."
        ),
        "notify_probe_outage_no_grid": (
            "La sonda del termo no da datos desde las {time}. El modelo del "
            "termo está congelado y TankWise no calienta de red hasta que vuelva."
        ),
        "notify_probe_recovered": (
            "La sonda del termo ha vuelto tras {duration} sin datos."
        ),
        "notify_probe_restarts": (
            "El dispositivo de la sonda del termo se ha reiniciado {count} veces "
            "en las últimas 24 horas. Revisa su alimentación y su cable."
        ),
        "duration_minutes": "{minutes} min",
        "duration_hours": "{hours} h {minutes} min",
        "notify_unusual_demand": (
            "Hoy se está gastando más agua caliente de lo normal. ¿Hay visitas? "
            "Activa Visitas o marca el día como atípico."
        ),
        "notify_guardian": (
            "Guardián: calentando ahora para {name} ({time}). Hay {available} L "
            "útiles y hacen falta {needed} L."
        ),
    },
}


def message(hass: HomeAssistant, key: str, /, **values: Any) -> str:
    """Return a message in the language of Home Assistant."""
    language = "es" if (hass.config.language or "").startswith("es") else "en"
    return MESSAGES[language][key].format(**values)


def number(hass: HomeAssistant, value: float, decimals: int = 1) -> str:
    """Return a number for a notice, with the decimal mark of the language.

    A whole number is written without decimals (60, not 60.0).
    """
    text = f"{value:.{decimals}f}"
    if decimals and float(text) == round(value):
        text = f"{value:.0f}"
    spanish = (hass.config.language or "").startswith("es")
    return text.replace(".", ",") if spanish else text


def log(hass: HomeAssistant, title: str, key: str, /, **values: Any) -> None:
    """Write a logbook entry (if the logbook is loaded) and an INFO log."""
    text = message(hass, key, **values)
    _LOGGER.info(text)
    if LOGBOOK_DOMAIN not in hass.config.components:
        return
    from homeassistant.components.logbook import async_log_entry

    async_log_entry(hass, title, text, DOMAIN)
