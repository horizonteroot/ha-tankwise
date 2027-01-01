/** Minimal types of what the card uses from Home Assistant and TankWise. */

export interface HassEntity {
  entity_id: string;
  state: string;
  attributes: Record<string, any>;
  last_changed?: string;
  last_updated?: string;
}

export interface HomeAssistant {
  states: Record<string, HassEntity>;
  language?: string;
  locale?: { language: string };
  config?: { language?: string };
  themes?: { darkMode?: boolean };
  callWS<T>(message: Record<string, unknown>): Promise<T>;
  callService(
    domain: string,
    service: string,
    data?: Record<string, unknown>,
  ): Promise<unknown>;
  formatEntityState?(stateObj: HassEntity, state?: string): string;
}

export type ActuatorType = "regulator" | "switch" | "none";

/** Answer of the `tankwise_heater/config` command. */
export interface TankWiseConfig {
  entry_id: string;
  title: string;
  /** Litres of the tank. */
  volume: number;
  actuator_type: ActuatorType;
  /** Entity ID of every TankWise entity the card reads, by key. */
  entities: Record<string, string>;
}

export interface EntryInfo {
  entry_id: string;
  title: string;
}

export type Theme = "glass" | "auto";
export type Size = "full" | "compact";
export type LanguageOption = "auto" | "es" | "en";

export interface CardConfig {
  type: string;
  entry_id?: string;
  title?: string;
  theme?: Theme;
  size?: Size;
  language?: LanguageOption;
  show_dial?: boolean;
  show_appointment?: boolean;
  show_heating?: boolean;
  show_actuator?: boolean;
  show_footer?: boolean;
  /** The Boost / Cancel boost button of the heating row. */
  show_boost_button?: boolean;
  dial_readonly?: boolean;
  animations?: boolean;
  /** Entities that replace the ones found from the config entry, by key. */
  entities?: Record<string, string>;
}

/** One layer of the tank, as the integration publishes them (bottom first). */
export interface Layer {
  volume_l: number;
  temperature: number;
}

/** An appointment block of the plan. */
export interface Block {
  name: string;
  start: string;
  liters?: number | null;
  required_temperature?: number | null;
  predicted_temperature?: number | null;
  at_risk?: boolean;
  capacity_short_liters?: number | null;
}
