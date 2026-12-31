/** Texts of the card, in English and Spanish. */

import type { HomeAssistant } from "./types";

const EN = {
  loading: "Loading TankWise…",
  error: "TankWise is not available",
  error_hint: "Check that the integration is set up and loaded.",
  render_error: "TankWise could not draw this card",
  title: "Water heater",
  shower_at: "of shower at {temperature} °C",
  liters_unit: "L",
  charge: "Charge",
  mean: "Mean",
  useful: "Useful",
  outlet: "Outlet",
  inlet: "Inlet",
  layer: "{temperature} °C · {liters} L",
  comfort_line: "Comfort {temperature} °C",
  no_profile: "No data",
  target: "Target",
  target_plan_short: "Plan",
  target_boost: "Boost",
  now_at: "now {temperature}°",
  owner_idle: "TankWise · idle",
  owner_at: "Plan target · at {time}",
  owner_slot: "Plan target · {start}–{end}",
  owner_heating: "TankWise · heating",
  owner_boost: "Manual boost",
  owner_you: "Your target",
  dial_label: "Target temperature",
  dial_value: "{temperature} °C",
  decrease: "Lower the target by 1 °C",
  increase: "Raise the target by 1 °C",
  countdown: "Boost in {seconds} s",
  cancel: "Cancel",
  boost: "Boost",
  cancel_boost: "Cancel boost",
  boost_skipped: "Already at {temperature} °C · boost not started",
  starting: "Starting boost…",
  appointment: "Next appointment",
  appointment_line: "{name} · {time} · {liters} L",
  appointment_short: "{name} · {time}",
  appointment_temps: "Predicted {predicted} °C · needed {required} °C",
  appointment_predicted: "Predicted {predicted} °C",
  no_appointment: "No appointment in the plan",
  covered: "Covered",
  at_risk: "At risk",
  heating: "Heating",
  next_heating: "Next heating",
  heating_now: "Heating now · {power} W",
  heating_now_plain: "Heating now",
  boost_until: "Boost until {temperature}\u00a0°C",
  boost_plain: "Boost",
  boost_left: "~{minutes} min left",
  boost_waiting: "waiting for the confirmation…",
  until_time: "until {time}",
  nothing_planned: "Nothing planned",
  origin_solar: "Solar surplus",
  origin_grid: "Off-peak grid",
  origin_rescue: "Rescue",
  origin_boost: "Manual boost",
  tomorrow: "tomorrow",
  actuator: "Actuator",
  regulator: "Diverter",
  regulator_automatic: "Diverter · Automatic",
  regulator_manual: "Diverter · Manual",
  heater_switch: "Water heater switch",
  switch_on: "On",
  switch_off: "Off",
  unknown: "Unknown",
  today: "Today",
  shortages: "{count} water shortages · 7 days",
  shortage_one: "1 water shortage · 7 days",
  no_shortages: "No water shortages · 7 days",
  mode_auto: "Auto",
  mode_eco: "Eco",
  mode_comfort: "Comfort",
  mode_holiday: "Holiday",
  mode_shadow: "Shadow",
  mode_off: "Off",
  no_probe: "No probe",
  no_probe_backup: "No probe: heating with the backup",
  ed_entry: "TankWise entry",
  ed_only_entry: "(the only one)",
  ed_title: "Title",
  ed_theme: "Style",
  ed_theme_glass: "Dark",
  ed_theme_auto: "Follow the Home Assistant theme",
  ed_size: "Size",
  ed_size_full: "Full",
  ed_size_compact: "Compact",
  ed_language: "Language",
  ed_language_auto: "Automatic (your profile, then the server)",
  ed_language_es: "Spanish",
  ed_language_en: "English",
  ed_sections: "What the card shows",
  ed_show_dial: "Target temperature dial",
  ed_show_appointment: "Next appointment",
  ed_show_heating: "Heating",
  ed_show_boost_button: "Boost button",
  ed_show_actuator: "Actuator",
  ed_show_footer: "Cost and shortages",
  ed_behaviour: "Behaviour",
  ed_dial_readonly: "Read-only dial (no boost)",
  ed_animations: "Animations",
  ed_entities: "Entities (optional)",
  ed_entities_hint:
    "The card finds every entity from the TankWise entry. Fill one in only to replace it.",
};

type Key = keyof typeof EN;

const ES: Record<Key, string> = {
  loading: "Cargando TankWise…",
  error: "TankWise no está disponible",
  error_hint: "Comprueba que la integración está configurada y cargada.",
  render_error: "TankWise no ha podido dibujar esta tarjeta",
  title: "Termo",
  shower_at: "de ducha a {temperature} °C",
  liters_unit: "L",
  charge: "Carga",
  mean: "Media",
  useful: "Útil",
  outlet: "Salida",
  inlet: "Entrada",
  layer: "{temperature} °C · {liters} L",
  comfort_line: "Confort {temperature} °C",
  no_profile: "Sin datos",
  target: "Objetivo",
  target_plan_short: "Plan",
  target_boost: "Boost",
  now_at: "ahora {temperature}°",
  owner_idle: "TankWise · en reposo",
  owner_at: "Objetivo del plan · a las {time}",
  owner_slot: "Objetivo del plan · {start}–{end}",
  owner_heating: "TankWise · calentando",
  owner_boost: "Boost manual",
  owner_you: "Tu objetivo",
  dial_label: "Temperatura objetivo",
  dial_value: "{temperature} °C",
  decrease: "Bajar el objetivo 1 °C",
  increase: "Subir el objetivo 1 °C",
  countdown: "Boost en {seconds} s",
  cancel: "Cancelar",
  boost: "Boost",
  cancel_boost: "Cancelar boost",
  boost_skipped: "Ya está a {temperature} °C · boost no iniciado",
  starting: "Lanzando el boost…",
  appointment: "Próxima cita",
  appointment_line: "{name} · {time} · {liters} L",
  appointment_short: "{name} · {time}",
  appointment_temps: "Prevista {predicted} °C · necesaria {required} °C",
  appointment_predicted: "Prevista {predicted} °C",
  no_appointment: "Sin citas en el plan",
  covered: "Cubierta",
  at_risk: "En riesgo",
  heating: "Calentamiento",
  next_heating: "Próximo calentamiento",
  heating_now: "Calentando ahora · {power} W",
  heating_now_plain: "Calentando ahora",
  boost_until: "Boost hasta {temperature}\u00a0°C",
  boost_plain: "Boost",
  boost_left: "quedan ~{minutes} min",
  boost_waiting: "esperando la confirmación…",
  until_time: "hasta las {time}",
  nothing_planned: "Nada programado",
  origin_solar: "Excedente solar",
  origin_grid: "Red en valle",
  origin_rescue: "Rescate",
  origin_boost: "Boost manual",
  tomorrow: "mañana",
  actuator: "Actuador",
  regulator: "Derivador",
  regulator_automatic: "Derivador · Automático",
  regulator_manual: "Derivador · Manual",
  heater_switch: "Enchufe del termo",
  switch_on: "Encendido",
  switch_off: "Apagado",
  unknown: "Desconocido",
  today: "Hoy",
  shortages: "{count} faltas de agua · 7 días",
  shortage_one: "1 falta de agua · 7 días",
  no_shortages: "Sin faltas de agua · 7 días",
  mode_auto: "Auto",
  mode_eco: "Eco",
  mode_comfort: "Confort",
  mode_holiday: "Vacaciones",
  mode_shadow: "Sombra",
  mode_off: "Apagado",
  no_probe: "Sin sonda",
  no_probe_backup: "Sin sonda: calentando con respaldo",
  ed_entry: "Entrada de TankWise",
  ed_only_entry: "(la única)",
  ed_title: "Título",
  ed_theme: "Estilo",
  ed_theme_glass: "Oscuro",
  ed_theme_auto: "El tema de Home Assistant",
  ed_size: "Tamaño",
  ed_size_full: "Completo",
  ed_size_compact: "Compacto",
  ed_language: "Idioma",
  ed_language_auto: "Automático (tu perfil y, si no, el servidor)",
  ed_language_es: "Español",
  ed_language_en: "Inglés",
  ed_sections: "Qué muestra la tarjeta",
  ed_show_dial: "Dial de temperatura objetivo",
  ed_show_appointment: "Próxima cita",
  ed_show_heating: "Calentamiento",
  ed_show_boost_button: "Botón de boost",
  ed_show_actuator: "Actuador",
  ed_show_footer: "Coste y faltas de agua",
  ed_behaviour: "Comportamiento",
  ed_dial_readonly: "Dial solo de lectura (sin boost)",
  ed_animations: "Animaciones",
  ed_entities: "Entidades (opcional)",
  ed_entities_hint:
    "La tarjeta encuentra todas las entidades desde la entrada de TankWise. Rellena una solo para sustituirla.",
};

function supported(language: string | undefined | null): language is string {
  const code = (language || "").toLowerCase();
  return code.startsWith("es") || code.startsWith("en");
}

export function isSpanish(language: string): boolean {
  return language.toLowerCase().startsWith("es");
}

/** Language the user picked in their Home Assistant profile. */
export function profileLanguage(hass?: HomeAssistant): string | undefined {
  return hass?.locale?.language || hass?.language || undefined;
}

/**
 * Language of the card. With `es` or `en` in its options, that one. Otherwise
 * the language of the user profile; if it is missing or the card is not
 * translated into it, the language of the server; and failing that, English.
 */
export function resolveLanguage(hass: HomeAssistant | undefined, option?: string): string {
  if (option === "es" || option === "en") return option;
  const profile = profileLanguage(hass);
  if (supported(profile)) return profile;
  const server = hass?.config?.language;
  if (supported(server)) return server;
  return "en";
}

/** Whether two language tags are the same language (es-419 and es are). */
export function sameLanguage(a: string | undefined, b: string | undefined): boolean {
  if (!a || !b) return false;
  return a.toLowerCase().split("-")[0] === b.toLowerCase().split("-")[0];
}

/** Text of a key in a language. */
export function t(
  language: string,
  key: Key,
  values: Record<string, string | number> = {},
): string {
  let text = (isSpanish(language) ? ES : EN)[key] ?? EN[key] ?? key;
  for (const [name, value] of Object.entries(values)) {
    text = text.replace(`{${name}}`, String(value));
  }
  return text;
}

/** Whether a key exists (state names are looked up by a built key). */
export function known(key: string): key is Key {
  return key in EN;
}

/** Format a number with the decimal separator of the language. */
export function num(
  language: string,
  value: number | null | undefined,
  decimals = 1,
): string {
  if (value === null || value === undefined || !Number.isFinite(value)) {
    return "—";
  }
  const text = value.toFixed(decimals);
  return isSpanish(language) ? text.replace(".", ",") : text;
}

/** A whole number with the thousands separator of the language (1,500 or 1.500). */
export function grouped(language: string, value: number): string {
  const text = String(Math.round(Math.abs(value))).replace(
    /\B(?=(\d{3})+(?!\d))/g,
    isSpanish(language) ? "." : ",",
  );
  return value < 0 ? `-${text}` : text;
}

/** Local time of day, `HH:MM`. */
export function clock(time: number): string {
  const date = new Date(time);
  const pad = (value: number): string => String(value).padStart(2, "0");
  return `${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

/** A duration in minutes as `50 min` or `1 h 40 min`. */
export function duration(minutes: number): string {
  const whole = Math.max(0, Math.round(minutes));
  if (whole < 60) return `${whole} min`;
  const hours = Math.floor(whole / 60);
  const rest = whole % 60;
  return rest ? `${hours} h ${rest} min` : `${hours} h`;
}

export type { Key as TextKey };
