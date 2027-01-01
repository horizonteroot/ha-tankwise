/** Visual editor of the card. */

import { LitElement, css, html, type TemplateResult } from "lit";

import { fetchEntries } from "./data";
import { resolveLanguage, t, type TextKey } from "./i18n";
import type { EntryInfo, HomeAssistant } from "./types";

type AnyConfig = Record<string, any>;

const SECTIONS = [
  "show_dial",
  "show_appointment",
  "show_heating",
  "show_boost_button",
  "show_actuator",
  "show_footer",
];
const LANGUAGES = ["auto", "es", "en"];
/** Options and the value they have when they are left out of the YAML. */
const DEFAULTS: AnyConfig = {
  theme: "glass",
  size: "full",
  language: "auto",
  show_dial: true,
  show_appointment: true,
  show_heating: true,
  show_boost_button: true,
  show_actuator: true,
  show_footer: true,
  dial_readonly: false,
  animations: true,
};
/** Entities that can be replaced, by key, and the domain of each. */
const OVERRIDES: Array<[key: string, domain: string]> = [
  ["tank_temperature", "sensor"],
  ["available_liters", "sensor"],
  ["charge", "sensor"],
  ["target_temperature", "sensor"],
  ["actuator", "sensor"],
  ["plan", "sensor"],
  ["next_heating", "sensor"],
  ["cost_today", "sensor"],
  ["water_shortages_7d", "sensor"],
  ["plan_at_risk", "binary_sensor"],
  ["boost_active", "binary_sensor"],
  ["boost_switch", "switch"],
  ["mode", "select"],
  ["boost_target", "number"],
  ["boost_duration", "number"],
  ["max_temperature", "number"],
  ["boost", "button"],
  ["cancel_boost", "button"],
];

export class TankWiseCardEditor extends LitElement {
  static properties = {
    hass: { attribute: false },
    _config: { state: true },
    _entries: { state: true },
  };

  hass?: HomeAssistant;
  protected _config: AnyConfig = {};
  protected _entries?: EntryInfo[];
  private _asked = false;

  setConfig(config: AnyConfig): void {
    this._config = { ...config };
  }

  protected willUpdate(): void {
    if (this.hass && !this._asked) {
      this._asked = true;
      fetchEntries(this.hass)
        .then((entries) => (this._entries = entries))
        .catch(() => (this._entries = []));
    }
  }

  private _emit(config: AnyConfig): void {
    this._config = config;
    this.dispatchEvent(
      new CustomEvent("config-changed", {
        detail: { config },
        bubbles: true,
        composed: true,
      }),
    );
  }

  private _set(key: string, value: unknown): void {
    const config: AnyConfig = { ...this._config };
    // The defaults are left out: the YAML stays short.
    if (value === "" || value === undefined || value === null || value === DEFAULTS[key]) {
      delete config[key];
    } else config[key] = value;
    this._emit(config);
  }

  private _setEntity(key: string, value: unknown): void {
    const config: AnyConfig = { ...this._config };
    const entities: Record<string, string> = { ...(config.entities || {}) };
    if (typeof value === "string" && value.trim()) entities[key] = value.trim();
    else delete entities[key];
    if (Object.keys(entities).length) config.entities = entities;
    else delete config.entities;
    this._emit(config);
  }

  /** The editor speaks the language of the card it edits. */
  private get _lang(): string {
    return resolveLanguage(this.hass, this._config.language);
  }

  private _entrySelector(): TemplateResult {
    const lang = this._lang;
    const label = t(lang, "ed_entry");
    if (customElements.get("ha-selector")) {
      return html`<ha-selector
        .hass=${this.hass}
        .selector=${{ config_entry: { integration: "tankwise_heater" } }}
        .value=${this._config.entry_id}
        .label=${label}
        .required=${false}
        @value-changed=${(event: CustomEvent) => {
          event.stopPropagation();
          this._set("entry_id", event.detail.value);
        }}
      ></ha-selector>`;
    }
    const entries = this._entries || [];
    return html`<label class="field">
      <span>${label}</span>
      <select
        data-key="entry_id"
        @change=${(event: Event) => this._set("entry_id", (event.target as HTMLSelectElement).value)}
      >
        <option value="" ?selected=${!this._config.entry_id}>
          ${entries.length === 1 ? `${entries[0].title} ${t(lang, "ed_only_entry")}` : "—"}
        </option>
        ${entries.map(
          (entry) =>
            html`<option value=${entry.entry_id} ?selected=${entry.entry_id === this._config.entry_id}>
              ${entry.title}
            </option>`,
        )}
      </select>
    </label>`;
  }

  private _select(key: string, label: TextKey, options: Array<[string, TextKey]>): TemplateResult {
    const lang = this._lang;
    const current = this._config[key] ?? DEFAULTS[key];
    return html`<label class="field">
      <span>${t(lang, label)}</span>
      <select
        data-key=${key}
        @change=${(event: Event) => this._set(key, (event.target as HTMLSelectElement).value)}
      >
        ${options.map(
          ([value, text]) =>
            html`<option value=${value} ?selected=${current === value}>${t(lang, text)}</option>`,
        )}
      </select>
    </label>`;
  }

  private _check(key: string): TemplateResult {
    const checked = (this._config[key] ?? DEFAULTS[key]) === true;
    return html`<label class="check">
      <input
        type="checkbox"
        data-key=${key}
        .checked=${checked}
        @change=${(event: Event) => this._set(key, (event.target as HTMLInputElement).checked)}
      />
      <span>${t(this._lang, `ed_${key}` as TextKey)}</span>
    </label>`;
  }

  private _entityField(key: string, domain: string): TemplateResult {
    const value: string = (this._config.entities || {})[key] || "";
    if (customElements.get("ha-selector")) {
      return html`<ha-selector
        .hass=${this.hass}
        .selector=${{ entity: { domain } }}
        .value=${value || undefined}
        .label=${key}
        .required=${false}
        @value-changed=${(event: CustomEvent) => {
          event.stopPropagation();
          this._setEntity(key, event.detail.value);
        }}
      ></ha-selector>`;
    }
    return html`<label class="field">
      <span>${key}</span>
      <input
        type="text"
        data-entity=${key}
        placeholder=${`${domain}.…`}
        .value=${value}
        @change=${(event: Event) => this._setEntity(key, (event.target as HTMLInputElement).value)}
      />
    </label>`;
  }

  protected render(): TemplateResult {
    if (!this.hass) return html``;
    const lang = this._lang;
    const config = this._config;
    return html`<div class="form">
      ${this._entrySelector()}
      <label class="field">
        <span>${t(lang, "ed_title")}</span>
        <input
          type="text"
          data-key="title"
          .value=${config.title || ""}
          @change=${(event: Event) => this._set("title", (event.target as HTMLInputElement).value.trim())}
        />
      </label>
      ${this._select("theme", "ed_theme", [
        ["glass", "ed_theme_glass"],
        ["auto", "ed_theme_auto"],
      ])}
      ${this._select("size", "ed_size", [
        ["full", "ed_size_full"],
        ["compact", "ed_size_compact"],
      ])}
      ${this._select(
        "language",
        "ed_language",
        LANGUAGES.map((code) => [code, `ed_language_${code}` as TextKey] as [string, TextKey]),
      )}
      <fieldset>
        <legend>${t(lang, "ed_sections")}</legend>
        ${SECTIONS.map((section) => this._check(section))}
      </fieldset>
      <fieldset>
        <legend>${t(lang, "ed_behaviour")}</legend>
        ${this._check("dial_readonly")} ${this._check("animations")}
      </fieldset>
      <details ?open=${Boolean(config.entities && Object.keys(config.entities).length)}>
        <summary>${t(lang, "ed_entities")}</summary>
        <p class="hint">${t(lang, "ed_entities_hint")}</p>
        <div class="entities">
          ${OVERRIDES.map(([key, domain]) => this._entityField(key, domain))}
        </div>
      </details>
    </div>`;
  }

  static styles = css`
    .form {
      display: grid;
      gap: 16px;
      color: var(--primary-text-color);
    }
    .field {
      display: grid;
      gap: 6px;
      font-size: 13px;
    }
    .field > span,
    legend,
    .hint {
      color: var(--secondary-text-color);
      font-size: 12px;
    }
    input[type="text"],
    select {
      font: inherit;
      font-size: 14px;
      color: var(--primary-text-color);
      background: var(--input-fill-color, var(--secondary-background-color, transparent));
      border: 1px solid var(--divider-color, rgba(127, 127, 127, 0.4));
      border-radius: 8px;
      padding: 10px 12px;
      min-height: 42px;
      box-sizing: border-box;
      width: 100%;
    }
    input[type="text"]:focus,
    select:focus {
      outline: 2px solid var(--primary-color);
      outline-offset: -1px;
    }
    fieldset {
      border: 1px solid var(--divider-color, rgba(127, 127, 127, 0.4));
      border-radius: 8px;
      margin: 0;
      padding: 8px 12px 12px;
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(210px, 1fr));
      gap: 6px 12px;
    }
    .check {
      display: grid;
      grid-template-columns: auto 1fr;
      align-items: center;
      gap: 8px;
      font-size: 14px;
      min-height: 32px;
      cursor: pointer;
    }
    .check input {
      width: 18px;
      height: 18px;
      accent-color: var(--primary-color);
    }
    details {
      border: 1px solid var(--divider-color, rgba(127, 127, 127, 0.4));
      border-radius: 8px;
      padding: 10px 12px;
    }
    summary {
      cursor: pointer;
      font-size: 14px;
    }
    .hint {
      margin: 8px 0 12px;
    }
    .entities {
      display: grid;
      grid-template-columns: repeat(auto-fill, minmax(230px, 1fr));
      gap: 12px;
    }
  `;
}
