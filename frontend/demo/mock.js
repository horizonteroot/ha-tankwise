// Mock of Home Assistant for the demo page: the two TankWise WebSocket
// commands, the states of four moments of a water heater and the services the
// card calls, which are recorded and answered like the integration does.

const params = new URLSearchParams(location.search);
const HOUR = 3600000;

// case: hot (at rest), tepid (stratified at dawn, on/off switch), solar
// (heating with surplus), boost (manual boost).
const scene = params.get("case") || "hot";
const DEFAULT_NOW = { hot: "13:40", tepid: "01:30", solar: "13:40", boost: "13:40" };

// Freeze the time of day so that the demo always shows the same moment.
const [demoHour, demoMinute] = (params.get("now") || DEFAULT_NOW[scene] || "13:40")
  .split(":")
  .map(Number);
const RealDate = Date;
const frozen = new RealDate();
frozen.setHours(demoHour, demoMinute || 0, 0, 0);
const offset = frozen.getTime() - RealDate.now();
class DemoDate extends RealDate {
  constructor(...args) {
    if (args.length) super(...args);
    else super(RealDate.now() + offset);
  }
  static now() {
    return RealDate.now() + offset;
  }
}
window.Date = DemoDate;

const midnight = new Date();
midnight.setHours(0, 0, 0, 0);
const today = midnight.getTime();
/** ISO time of an hour of today (above 24: tomorrow). */
const at = (hours) => new Date(today + hours * HOUR).toISOString();
/** The next time it is that hour. */
const next = (hours) => at(today + hours * HOUR > Date.now() ? hours : hours + 24);

const language = params.get("lang") || "en";
const serverLanguage = params.get("server") || language;
const cardLanguage = params.get("language") || "auto";
const shown =
  cardLanguage === "auto"
    ? /^(es|en)/.test(language)
      ? language
      : /^(es|en)/.test(serverLanguage)
        ? serverLanguage
        : "en"
    : cardLanguage;
const spanish = shown.startsWith("es");

const volume = Number(params.get("volume")) || 100;
const MAINS = 12.1;
const COMFORT = 38;
const SHOWER = 40;
const MAXIMUM = 72;
const POWER = 1540;

const KEYS = {
  sensor: [
    "tank_temperature", "available_liters", "charge", "outlet_temperature",
    "mains_water_temperature", "target_temperature", "actuator", "plan",
    "next_heating", "cost_today", "water_shortages_7d",
  ],
  binary_sensor: ["plan_at_risk", "boost_active", "degraded_mode"],
  select: ["mode"],
  number: ["boost_target", "boost_duration", "max_temperature"],
  button: ["boost", "cancel_boost"],
  switch: ["boost_switch"],
};
const entities = {};
for (const [domain, keys] of Object.entries(KEYS)) {
  for (const key of keys) entities[key] = `${domain}.tankwise_${key}`;
}
entities.boost_switch = "switch.tankwise_boost";

/**
 * Layers of a linear profile from `bottom` to `top` (°C), bottom first: one
 * per 10 litres, like the integration.
 */
function profile(bottom, top) {
  const count = Math.min(Math.max(Math.round(volume / 10), 5), 20);
  const layers = [];
  for (let index = 0; index < count; index++) {
    const share = (index + 0.5) / count;
    layers.push({
      volume_l: Math.round((volume / count) * 10) / 10,
      temperature: Math.round((bottom + (top - bottom) * share) * 10) / 10,
    });
  }
  return layers;
}

/** Height of the comfort frontier of a linear profile, 0 to 1 from the bottom. */
function frontier(bottom, top) {
  if (bottom >= COMFORT) return 0;
  if (top <= COMFORT) return 1;
  return (COMFORT - bottom) / (top - bottom);
}

const regulator = (mode, percent, power) => ({
  state: mode,
  attributes: {
    type: "regulator",
    mode,
    regulator_mode: mode === "manual" ? "Manual" : "Auto",
    percent,
    on: null,
    heating: power > 50,
    power_w: power,
    entity_id: "switch.diverter_manual_mode",
  },
});
const plug = (on, power) => ({
  state: on ? "on" : "off",
  attributes: {
    type: "switch",
    mode: null,
    regulator_mode: null,
    percent: null,
    on,
    heating: power > 50,
    power_w: power,
    entity_id: "switch.water_heater_plug",
  },
});

const SCENES = {
  // a) Hot at rest: nothing from the grid, tomorrow's sun is the next heating.
  hot: {
    bottom: 58.6, top: 62.2, mean: 60.4, liters: 147, charge: 90, mode: "auto",
    actuator: regulator("automatic", 0, 0),
    target: {
      state: 65, source: "idle", start: at(35.5), end: at(37.2), heating: false,
      origin: "solar", energy_kwh: 0.6,
    },
    blocks: [["evening", 19, 100, 52.0, 59.6], ["morning", 5, 55, 41.5, 48.9]],
    cost: 0.42, shortages: 0,
  },
  // b) Tepid and stratified at dawn, with an on/off switch: the grid heats at 04:10.
  tepid: {
    bottom: 16, top: 46, mean: 31, liters: 37, charge: 23, mode: "auto",
    actuator: plug(false, 0),
    target: {
      state: 42, source: "plan", start: at(4 + 10 / 60), end: at(4 + 55 / 60),
      heating: false, origin: "grid", energy_kwh: 1.2,
    },
    blocks: [["morning", 5, 55, 41.5, 42.3], ["evening", 19, 100, 52.0, 58.4]],
    cost: 0.07, shortages: 1,
  },
  // c) Heating with solar surplus, the regulator in automatic at 72 %.
  solar: {
    bottom: 49.2, top: 55.8, mean: 52.5, liters: 125, charge: 76, mode: "auto",
    actuator: regulator("automatic", 72, 1110),
    target: {
      state: 64.7, source: "plan", start: null, end: at(15 + 20 / 60), heating: true,
      origin: "solar", energy_kwh: 1.5,
    },
    blocks: [["evening", 19, 100, 52.0, 62.8], ["morning", 5, 55, 41.5, 50.2]],
    cost: 0.18, shortages: 0,
  },
  // d) Manual boost, the regulator in manual at 100 %.
  boost: {
    bottom: 40.2, top: 49.4, mean: 44.8, liters: 98, charge: 60, mode: "auto",
    actuator: regulator("manual", 100, POWER),
    target: {
      state: 60, source: "boost", start: null, end: at(14 + 35 / 60), heating: true,
      origin: "boost", energy_kwh: 1.8,
    },
    boost: true,
    blocks: [["evening", 19, 100, 52.0, 60.0], ["morning", 5, 55, 41.5, 47.8]],
    cost: 0.61, shortages: 0,
  },
};
const data = SCENES[scene] || SCENES.hot;
const NAMES = {
  morning: spanish ? "Mañana" : "Morning",
  evening: spanish ? "Tarde" : "Evening",
};

// actuator: regulator | switch | none replaces the one of the case.
const actuatorOption = params.get("actuator");
let actuator = data.actuator;
if (actuatorOption === "none") {
  actuator = {
    state: "none",
    attributes: {
      type: "none", mode: null, regulator_mode: null, percent: null, on: null,
      heating: false, power_w: null, entity_id: null,
    },
  };
} else if (actuatorOption === "switch") actuator = plug(data.target.heating, data.actuator.attributes.power_w);
else if (actuatorOption === "regulator") actuator = regulator("automatic", 0, 0);

// Without the tank probe the measurements are unavailable, as with no profile.
const probeLost = Boolean(params.get("probe"));
const empty = params.get("profile") === "none" || probeLost;
// uniform=1: a mixed tank, every layer at the mean.
const uniform = params.get("uniform") === "1";
const bottom = uniform ? data.mean : data.bottom;
const top = uniform ? data.mean : data.top;
// boundary=0.97: the comfort frontier at that height, whatever the profile.
const boundary = params.get("boundary") ? Number(params.get("boundary")) : frontier(bottom, top);

const states = {};
function put(key, state, attributes = {}) {
  const entity_id = entities[key];
  states[entity_id] = { entity_id, state: String(state), attributes };
}

put("tank_temperature", empty ? "unavailable" : data.mean, {
  unit_of_measurement: "°C",
  layers: empty ? [] : profile(bottom, top),
  tank_volume_l: volume,
  uniform,
  comfort_temperature: COMFORT,
  liters_above_comfort: Math.round(volume * (1 - boundary) * 10) / 10,
  comfort_boundary_height: Math.round(boundary * 1000) / 1000,
  outlet_temperature: top,
  inlet_temperature: MAINS,
});
put("available_liters", probeLost ? "unavailable" : Math.round((data.liters * volume) / 100), {
  unit_of_measurement: "L",
  shower_temperature: SHOWER,
});
put("charge", probeLost ? "unavailable" : data.charge, { unit_of_measurement: "%" });
put("outlet_temperature", top, { unit_of_measurement: "°C" });
put("mains_water_temperature", MAINS, { unit_of_measurement: "°C" });
put("target_temperature", data.target.state, {
  unit_of_measurement: "°C",
  source: data.target.source,
  start: data.target.start,
  end: data.target.end,
  heating: data.target.heating,
  origin: data.target.origin,
  energy_kwh: data.target.energy_kwh,
  minimum: 30,
  maximum: MAXIMUM,
});
put("actuator", actuator.state, actuator.attributes);
put("plan", "ok", {
  blocks: data.blocks.map(([name, hour, liters, required, predicted]) => ({
    name: NAMES[name],
    start: next(hour),
    liters,
    required_temperature: required,
    predicted_temperature: predicted,
    at_risk: false,
    capacity_short_liters: 0,
  })),
  heatings: data.target.origin === "grid"
    ? [{ start: data.target.start, end: data.target.end, kwh: data.target.energy_kwh, cost: 0.11, rescue: false }]
    : [],
});
put("next_heating", data.target.origin === "grid" ? data.target.start : "unknown", {});
put("cost_today", data.cost, { unit_of_measurement: "€" });
put("water_shortages_7d", params.get("shortages") || data.shortages, {});
put("plan_at_risk", params.get("risk") === "1" ? "on" : "off", {});
// probe=lost: the tank probe gives no data; probe=backup: and the backup heats.
const probe = probeLost ? params.get("probe") : null;
put(
  "degraded_mode",
  probe ? "on" : "off",
  probe ? { reason: "probe", backup_active: probe === "backup" } : { reason: null },
);
/** Attributes of the boost switch and the boost sensor: a boost in progress, or none yet. */
function boostAttributes(target, running) {
  return {
    target_temperature: running ? target : null,
    start: running ? new Date(Date.now() - 20 * 60000).toISOString() : null,
    expected_end: running ? new Date(Date.now() + 55 * 60000).toISOString() : null,
    deadline: running ? new Date(Date.now() + 70 * 60000).toISOString() : null,
    minutes_left: running ? 55 : null,
    energy_kwh: running ? 0.5 : null,
    cost: running ? 0.06 : null,
    end: null,
    end_reason: null,
    end_temperature: null,
  };
}
put("boost_active", data.boost ? "on" : "off", boostAttributes(60, Boolean(data.boost)));
put("boost_switch", data.boost ? "on" : "off", boostAttributes(60, Boolean(data.boost)));
put("mode", params.get("tankmode") || data.mode, { options: ["auto", "eco", "comfort", "holiday", "shadow", "off"] });
put("boost_target", 60, { min: 30, max: 75, step: 1, unit_of_measurement: "°C" });
put("boost_duration", 90, { min: 0, max: 240, step: 5, unit_of_measurement: "min" });
put("max_temperature", MAXIMUM, { min: 50, max: 80, step: 1, unit_of_measurement: "°C" });
put("boost", "unknown", {});
put("cancel_boost", "unknown", {});
// fail=1: a state the card cannot draw, to see its error message.
if (params.get("fail") === "1") {
  states[entities.tank_temperature].attributes.layers = [{ volume_l: 10, temperature: 40 }];
  Object.defineProperty(states[entities.available_liters], "attributes", {
    get() {
      throw new Error("Demo failure");
    },
  });
}

const MODE_TEXT = {
  en: { auto: "Auto", eco: "Eco", comfort: "Comfort", holiday: "Holiday", shadow: "Shadow", off: "Off" },
  es: { auto: "Auto", eco: "Eco", comfort: "Confort", holiday: "Vacaciones", shadow: "Sombra", off: "Apagado" },
};

const config = {
  entry_id: "demo",
  title: "TankWise",
  volume,
  actuator_type: actuator.attributes.type,
  entities,
};

/** Every service call, for the smoke test. */
export const calls = [];
window.__calls = calls;
let cards = [];
export function setCards(list) {
  cards = list;
}

function replace(key, state, attributes) {
  const previous = states[entities[key]];
  states[entities[key]] = {
    entity_id: previous.entity_id,
    state: String(state),
    attributes: attributes ? { ...previous.attributes, ...attributes } : previous.attributes,
  };
}

/** Hand the cards a new `hass`, like Home Assistant does on every change. */
function push() {
  hass = { ...hass, states: { ...states } };
  window.__hass = hass;
  for (const card of cards) card.hass = hass;
}

// What the integration does with the calls of the card; ?react=0 leaves the
// states alone.
const react = params.get("react") !== "0";
// ?answer=ms: how long TankWise takes to answer a call (0: at once).
const answer = Number(params.get("answer")) || 0;
// ?hot=1: the tank is already at the boost target, so a boost is not started.
const alreadyHot = params.get("hot") === "1";
const before = { ...data.target };
function boostState(state, attributes) {
  replace("boost_active", state, attributes);
  replace("boost_switch", state, attributes);
}
function startBoost() {
  const target = Number(states[entities.boost_target].state);
  if (alreadyHot && states[entities.boost_switch].state !== "on") {
    const now = new Date().toISOString();
    boostState("off", {
      ...boostAttributes(target, false),
      target_temperature: target, start: now, end: now,
      end_reason: "skipped_already_hot", end_temperature: 60.9,
    });
    return;
  }
  boostState("on", boostAttributes(target, true));
  replace("target_temperature", target, {
    source: "boost", start: null, end: new Date(Date.now() + 1.5 * HOUR).toISOString(),
    heating: true, origin: "boost",
  });
  replace("actuator", "manual", { mode: "manual", percent: 100, power_w: POWER, heating: true });
}
function cancelBoost() {
  if (states[entities.boost_switch].state !== "on") return;
  const running = states[entities.boost_switch].attributes;
  boostState("off", {
    ...running, expected_end: null, minutes_left: null,
    end: new Date().toISOString(), end_reason: "cancelled", end_temperature: data.mean,
  });
  replace("target_temperature", before.source === "boost" ? 65 : before.state, {
    source: before.source === "boost" ? "idle" : before.source,
    start: before.source === "boost" ? null : before.start,
    end: before.source === "boost" ? null : before.end,
    heating: before.source === "boost" ? false : before.heating,
    origin: before.source === "boost" ? null : before.origin,
  });
  replace("actuator", "automatic", { mode: "automatic", percent: 0, power_w: 0, heating: false });
}

export let hass = {
  states: { ...states },
  language,
  locale: { language },
  config: { language: serverLanguage },
  themes: { darkMode: params.get("mode") !== "light" },
  // Home Assistant translates states into the language of the profile.
  formatEntityState: (stateObj) =>
    MODE_TEXT[language.startsWith("es") ? "es" : "en"][stateObj.state] || stateObj.state,
  async callWS(message) {
    switch (message.type) {
      case "tankwise_heater/entries":
        return [{ entry_id: "demo", title: "TankWise" }];
      case "tankwise_heater/config":
        return config;
      default:
        throw new Error(`Unknown command ${message.type}`);
    }
  },
  async callService(domain, service, serviceData) {
    calls.push({ domain, service, data: serviceData });
    if (!react) return;
    if (answer) await new Promise((resolve) => setTimeout(resolve, answer));
    const id = serviceData && serviceData.entity_id;
    if (domain === "number" && service === "set_value" && id === entities.boost_target) {
      replace("boost_target", serviceData.value);
      // A running boost follows its number.
      if (states[entities.boost_active].state === "on") startBoost();
    } else if (
      (domain === "button" && service === "press" && id === entities.boost) ||
      (domain === "switch" && service === "turn_on" && id === entities.boost_switch)
    ) {
      startBoost();
    } else if (
      (domain === "button" && service === "press" && id === entities.cancel_boost) ||
      (domain === "switch" && service === "turn_off" && id === entities.boost_switch)
    ) {
      cancelBoost();
    }
    push();
  },
};
window.__hass = hass;
