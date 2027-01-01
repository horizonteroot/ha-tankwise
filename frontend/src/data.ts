/** Data access: the TankWise config of an entry and the states of its entities. */

import type { EntryInfo, HassEntity, HomeAssistant, TankWiseConfig } from "./types";

const UNUSABLE = new Set(["unknown", "unavailable", "", "none"]);

export function fetchEntries(hass: HomeAssistant): Promise<EntryInfo[]> {
  return hass.callWS<EntryInfo[]>({ type: "tankwise_heater/entries" });
}

export function fetchConfig(hass: HomeAssistant, entryId?: string): Promise<TankWiseConfig> {
  const message: Record<string, unknown> = { type: "tankwise_heater/config" };
  if (entryId) message.entry_id = entryId;
  return hass.callWS<TankWiseConfig>(message);
}

/** State object of an entity, undefined when it does not exist or is not usable. */
export function usable(
  hass: HomeAssistant | undefined,
  entityId: string | null | undefined,
): HassEntity | undefined {
  if (!hass || !entityId) return undefined;
  const state = hass.states[entityId];
  if (!state || UNUSABLE.has(state.state)) return undefined;
  return state;
}

/** A finite number, or null. */
export function finite(value: unknown): number | null {
  if (value === null || value === undefined || value === "") return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

export function numeric(
  hass: HomeAssistant | undefined,
  entityId: string | null | undefined,
): number | null {
  const state = usable(hass, entityId);
  return state ? finite(state.state) : null;
}

export function isOn(
  hass: HomeAssistant | undefined,
  entityId: string | null | undefined,
): boolean | null {
  const state = usable(hass, entityId);
  if (!state) return null;
  if (state.state === "on") return true;
  if (state.state === "off") return false;
  return null;
}

/** Milliseconds of an ISO time, or null. */
export function instant(value: unknown): number | null {
  if (typeof value !== "string" || !value) return null;
  const time = Date.parse(value);
  return Number.isFinite(time) ? time : null;
}

export function clamp(value: number, low: number, high: number): number {
  return Math.min(Math.max(value, low), high);
}
