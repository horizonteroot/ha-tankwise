/** The TankWise card: the tank by layers, the figures, the target dial and the rows. */

import { LitElement, html, nothing, type PropertyValues, type TemplateResult } from "lit";

import { temperatureColor } from "./colors";
import { clamp, fetchConfig, finite, instant, isOn, numeric, usable } from "./data";
import { DIAL_HEIGHT, DIAL_WIDTH, renderDial, valueAt } from "./dial";
import {
  clock,
  duration,
  grouped,
  known,
  num,
  profileLanguage,
  resolveLanguage,
  sameLanguage,
  t,
} from "./i18n";
import { cardStyles } from "./styles";
import { renderTank } from "./tank";
import type { Block, CardConfig, HassEntity, HomeAssistant, Layer, TankWiseConfig } from "./types";

const RETRY_MS = 30000;
const NARROW = 400;
const WIDE = 620;
/** How long a layer's values stay on screen. */
const TIP_MS = 4000;
/** How long the dial keeps the user's target after sending it. */
const HOLD_MS = 8000;
const CANCEL_OFFER_MS = 6000;
/** How long the boost button stays disabled while TankWise confirms, at most. */
const LOCK_MS = 5000;
/** How long the notice of a boost that was not started stays on screen. */
const NOTICE_MS = 8000;

/** Enter and space press an element that stands in for a button. */
function activate(event: KeyboardEvent): void {
  if (event.key !== "Enter" && event.key !== " ") return;
  event.preventDefault();
  (event.currentTarget as HTMLElement).click();
}

const ICONS = {
  drop: html`<svg viewBox="0 0 24 24" fill="currentColor">
    <path d="M12 2.5c-3.6 4.4-6 7.6-6 11a6 6 0 0 0 12 0c0-3.4-2.4-6.6-6-11z"></path>
  </svg>`,
  clock: html`<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round">
    <circle cx="12" cy="12" r="8.5"></circle>
    <path d="M12 7.500V12l3 2"></path>
  </svg>`,
  sun: html`<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round">
    <circle cx="12" cy="12" r="4" fill="currentColor"></circle>
    <path d="M12 2.500v2.500M12 19v2.500M2.5 12H5M19 12h2.500M5.3 5.3 7 7M17 17l1.7 1.700M18.7 5.3 17 7M7 17l-1.7 1.7"></path>
  </svg>`,
  bolt: html`<svg viewBox="0 0 24 24" fill="currentColor">
    <path d="M13 2 4.5 13.500H11L10 22l8.5-11.500H12z"></path>
  </svg>`,
  flame: html`<svg viewBox="0 0 24 24" fill="currentColor">
    <path d="M12 2c1 3.5 5 5.5 5 10.500a5 5 0 0 1-10 0c0-1.8.800-3 1.7-4 .300 1.6 1.2 2.4 2 2.600C10.3 8.5 10.5 5 12 2z"></path>
  </svg>`,
  plug: html`<svg viewBox="0 0 24 24" fill="currentColor">
    <path d="M9 2v5H7v4a5 5 0 0 0 4 4.900V20h2v-4.100A5 5 0 0 0 17 11V7h-2V2h-2v5h-2V2z"></path>
  </svg>`,
  rocket: html`<svg viewBox="0 0 24 24" fill="currentColor">
    <path d="M13.1 2.6c3.3-.9 6.2-.7 8 .3.9 1.800 1.2 4.700.3 8-.700 2.500-2.600 4.800-5.400 6.600l.2 3.300-3.700 1.700-1.100-3.300-3-3-3.300-1.100 1.700-3.700 3.300.2c1.800-2.800 4.100-4.700 6.600-5.400zm2.400 4a2 2 0 1 0 0 4 2 2 0 0 0 0-4zM5.600 15.800c1.200.1 2.500 1.400 2.600 2.600-.900 1.700-2.800 2.500-5.200 2.600.100-2.400.900-4.300 2.600-5.200z"></path>
  </svg>`,
  tune: html`<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round">
    <path d="M4 7h8M17 7h3M4 17h3M12 17h8"></path>
    <circle cx="14.5" cy="7" r="2.3"></circle>
    <circle cx="9.5" cy="17" r="2.3"></circle>
  </svg>`,
};

export class TankWiseCard extends LitElement {
  static properties = {
    hass: { attribute: false },
    _config: { state: true },
    _tank: { state: true },
    _failed: { state: true },
    _layer: { state: true },
    _pending: { state: true },
    _dragging: { state: true },
    _deadline: { state: true },
    _sent: { state: true },
    _offerCancel: { state: true },
    _tick: { state: true },
    _lockedUntil: { state: true },
    _notice: { state: true },
  };

  static styles = cardStyles;

  hass?: HomeAssistant;
  /** Wait between releasing the dial and starting the boost, in ms. */
  countdownMs = 3000;

  protected _config?: CardConfig;
  protected _tank?: TankWiseConfig;
  protected _failed = false;
  protected _layer: number | null = null;
  /** Target the user is setting on the dial, not sent yet (or just sent). */
  protected _pending: number | null = null;
  protected _dragging = false;
  /** When the countdown ends, in ms; null: no countdown. */
  protected _deadline: number | null = null;
  /** Until when the target just sent is kept on the dial, in ms. */
  protected _sent: number | null = null;
  protected _offerCancel = false;
  protected _tick = 0;
  /** Until when the boost button waits for TankWise, in ms; null: free. */
  protected _lockedUntil: number | null = null;
  /** Temperature of the boost that was just not started; null: no notice. */
  protected _notice: number | null = null;

  private _loading = false;
  private _loadedEntry?: string | null;
  private _retryAt = 0;
  private _sizer?: ResizeObserver;
  private _lastError?: string;
  private _timer?: number;
  private _tipTimer?: number;
  private _offerTimer?: number;
  private _lockTimer?: number;
  private _noticeTimer?: number;
  /** The boost when the button was pressed: a change of it ends the wait. */
  private _lockedFrom: string | null = null;
  /** End of the last boost the card has seen (undefined: none seen yet). */
  private _seenEnd: string | null | undefined;

  static getConfigElement(): HTMLElement {
    return document.createElement("tankwise-card-editor");
  }

  static getStubConfig(): Partial<CardConfig> {
    return {};
  }

  setConfig(config: CardConfig): void {
    if (!config) throw new Error("Invalid configuration");
    this._config = { ...config };
  }

  getCardSize(): number {
    return this._config?.size === "compact" ? 7 : 10;
  }

  getGridOptions(): Record<string, number | string> {
    return { columns: 12, min_columns: 6, rows: "auto", min_rows: 5 };
  }

  private get _lang(): string {
    return resolveLanguage(this.hass, this._config?.language);
  }

  connectedCallback(): void {
    super.connectedCallback();
    if ("ResizeObserver" in window && !this._sizer) {
      this._sizer = new ResizeObserver((entries) => {
        const width = entries[0].contentRect.width;
        if (!width) return;
        this.classList.toggle("tw-narrow", width <= NARROW);
        this.classList.toggle("tw-wide", width >= WIDE);
      });
      this._sizer.observe(this);
    }
  }

  disconnectedCallback(): void {
    super.disconnectedCallback();
    if (this._sizer) {
      this._sizer.disconnect();
      this._sizer = undefined;
    }
    this._stopTimer();
    window.clearTimeout(this._tipTimer);
    window.clearTimeout(this._offerTimer);
    window.clearTimeout(this._lockTimer);
    window.clearTimeout(this._noticeTimer);
    this._lockedUntil = null;
    this._notice = null;
    // Nothing is sent from a card that is no longer on screen.
    this._deadline = null;
    this._pending = null;
    this._sent = null;
    this._dragging = false;
  }

  protected willUpdate(changed: PropertyValues): void {
    if (changed.has("_config")) {
      const config = this._config;
      const theme = config?.theme === "auto" ? "auto" : "glass";
      if (this.getAttribute("theme") !== theme) this.setAttribute("theme", theme);
      this.classList.toggle("tw-compact", config?.size === "compact");
      this.classList.toggle("tw-still", config?.animations === false);
    }
    this._maybeLoad();
    this._followBoost();
    // The boost asked for is running: the dial follows TankWise again.
    if (this._sent !== null && this._pending !== null) {
      const reported = this._boostActive ? this._boostTarget() : null;
      if (reported !== null && Math.abs(reported - this._pending) < 0.5) {
        this._pending = null;
        this._sent = null;
      }
    }
  }

  protected shouldUpdate(changed: PropertyValues): boolean {
    if (changed.size > 1 || !changed.has("hass")) return true;
    const previous = changed.get("hass") as HomeAssistant | undefined;
    if (!previous || !this.hass || !this._tank) return true;
    const option = this._config?.language;
    if (
      resolveLanguage(previous, option) !== resolveLanguage(this.hass, option) ||
      profileLanguage(previous) !== profileLanguage(this.hass)
    ) {
      return true;
    }
    const ids: Array<string | null | undefined> = [
      ...Object.values(this._tank.entities),
      ...Object.values(this._config?.entities || {}),
    ];
    const actuator = this._entity("actuator");
    if (actuator) ids.push(actuator.attributes.entity_id);
    for (const id of ids) {
      if (id && previous.states[id] !== this.hass.states[id]) return true;
    }
    return false;
  }

  private _maybeLoad(): void {
    if (!this.hass || !this._config || this._loading) return;
    const wanted = this._config.entry_id || null;
    if (this._tank && this._loadedEntry === wanted) return;
    if (this._failed && this._loadedEntry === wanted && Date.now() < this._retryAt) return;
    this._loading = true;
    this._loadedEntry = wanted;
    fetchConfig(this.hass, wanted || undefined)
      .then((tank) => {
        this._tank = tank;
        this._failed = false;
      })
      .catch(() => {
        this._tank = undefined;
        this._failed = true;
        this._retryAt = Date.now() + RETRY_MS;
        window.setTimeout(() => this.requestUpdate(), RETRY_MS + 100);
      })
      .finally(() => {
        this._loading = false;
      });
  }

  // ------------------------------------------------------------------
  // Entities
  // ------------------------------------------------------------------

  private _eid(key: string): string | undefined {
    return this._config?.entities?.[key] || this._tank?.entities[key];
  }

  private _entity(key: string): HassEntity | undefined {
    return usable(this.hass, this._eid(key));
  }

  private _value(key: string): number | null {
    return numeric(this.hass, this._eid(key));
  }

  private _moreInfo(entityId: string | null | undefined): void {
    if (!entityId) return;
    this.dispatchEvent(
      new CustomEvent("hass-more-info", {
        detail: { entityId },
        bubbles: true,
        composed: true,
      }),
    );
  }

  private _open(key: string): () => void {
    return () => this._moreInfo(this._eid(key));
  }

  /** A connection of the tank opens its own entity, or the tank's without one. */
  private _openPort(key: string): () => void {
    return () => this._moreInfo(this._eid(key) || this._eid("tank_temperature"));
  }

  // ------------------------------------------------------------------
  // Dial
  // ------------------------------------------------------------------

  private get _readonly(): boolean {
    return this._config?.dial_readonly === true || !this._eid("boost_target");
  }

  private _range(): { minimum: number; maximum: number } {
    const target = this._entity("target_temperature");
    const minimum = finite(target?.attributes.minimum) ?? 30;
    const maximum = this._value("max_temperature") ?? finite(target?.attributes.maximum) ?? 72;
    return { minimum, maximum: Math.max(maximum, minimum + 1) };
  }

  /** The boost switch, or the boost sensor without it: same state, same attributes. */
  private _boostEntity(): HassEntity | undefined {
    return this._entity("boost_switch") || this._entity("boost_active");
  }

  private get _boostActive(): boolean {
    const boost = this._boostEntity();
    if (boost && (boost.state === "on" || boost.state === "off")) return boost.state === "on";
    const active = isOn(this.hass, this._eid("boost_active"));
    if (active !== null) return active;
    return this._entity("target_temperature")?.attributes.source === "boost";
  }

  /** Target of the boost in progress, as the boost itself gives it. */
  private _boostTarget(): number | null {
    const own = finite(this._boostEntity()?.attributes.target_temperature);
    if (own !== null) return own;
    const target = this._entity("target_temperature");
    return target && target.attributes.source === "boost" ? finite(target.state) : null;
  }

  private _shownTarget(): number | null {
    if (this._pending !== null) return this._pending;
    if (this._boostActive) {
      const boost = this._boostTarget();
      if (boost !== null) return boost;
    }
    return this._value("target_temperature");
  }

  /** Whether the card can start and cancel a boost, with the switch or the buttons. */
  private get _canBoost(): boolean {
    return Boolean(this._eid("boost_switch") || (this._eid("boost") && this._eid("cancel_boost")));
  }

  private get _locked(): boolean {
    return this._lockedUntil !== null && Date.now() < this._lockedUntil;
  }

  /**
   * Follow the boost between two states: the button is free again as soon
   * as TankWise answers, and a boost that was not started is told.
   */
  private _followBoost(): void {
    const boost = this._boostEntity();
    if (!boost) return;
    const end: string | null = boost.attributes.end ?? null;
    const first = this._seenEnd === undefined;
    const answered = !first && end !== this._seenEnd;
    this._seenEnd = end;
    if (this._lockedUntil !== null && (boost.state !== this._lockedFrom || answered)) {
      this._unlock();
    }
    if (!answered || boost.attributes.end_reason !== "skipped_already_hot") return;
    // Not started: the dial goes back to TankWise and says why.
    this._stopTimer();
    this._deadline = null;
    this._pending = null;
    this._sent = null;
    this._notice = finite(boost.attributes.end_temperature) ?? this._value("tank_temperature");
    window.clearTimeout(this._noticeTimer);
    this._noticeTimer = window.setTimeout(() => (this._notice = null), NOTICE_MS);
  }

  private _lock(): void {
    this._lockedFrom = this._boostEntity()?.state ?? null;
    this._lockedUntil = Date.now() + LOCK_MS;
    window.clearTimeout(this._lockTimer);
    this._lockTimer = window.setTimeout(() => this._unlock(), LOCK_MS);
  }

  private _unlock(): void {
    window.clearTimeout(this._lockTimer);
    this._lockedUntil = null;
  }

  /** Start a boost: the switch when there is one, else the button. */
  private _startBoost(hass: HomeAssistant): Promise<unknown> {
    const boostSwitch = this._eid("boost_switch");
    if (boostSwitch) return hass.callService("switch", "turn_on", { entity_id: boostSwitch });
    const button = this._eid("boost");
    return button ? hass.callService("button", "press", { entity_id: button }) : Promise.resolve();
  }

  private _stopBoost(hass: HomeAssistant): Promise<unknown> {
    const boostSwitch = this._eid("boost_switch");
    if (boostSwitch) return hass.callService("switch", "turn_off", { entity_id: boostSwitch });
    const button = this._eid("cancel_boost");
    return button ? hass.callService("button", "press", { entity_id: button }) : Promise.resolve();
  }

  /** The boost button: one press, then it waits for TankWise to answer. */
  private _toggleBoost = (event: Event): void => {
    event.stopPropagation();
    const hass = this.hass;
    if (!hass || this._locked || !this._canBoost) return;
    const running = this._boostActive;
    this._offerCancel = false;
    this._notice = null;
    this._lock();
    Promise.resolve(running ? this._stopBoost(hass) : this._startBoost(hass)).catch((error) => {
      console.error("TankWise: the boost could not be switched", error);
      this._unlock();
    });
  };

  private _dialPoint(event: PointerEvent): [number, number] | null {
    const ring = this.renderRoot.querySelector(".dial-ring svg");
    if (!ring) return null;
    const box = ring.getBoundingClientRect();
    if (!box.width || !box.height) return null;
    return [
      ((event.clientX - box.left) / box.width) * DIAL_WIDTH,
      ((event.clientY - box.top) / box.height) * DIAL_HEIGHT,
    ];
  }

  private _pointerDown = (event: PointerEvent): void => {
    if (this._readonly || (event.pointerType === "mouse" && event.button !== 0)) return;
    const at = this._dialPoint(event);
    if (!at) return;
    const value = valueAt(this._range(), at[0], at[1], false);
    if (value === null) return;
    event.preventDefault();
    try {
      (event.currentTarget as Element).setPointerCapture(event.pointerId);
    } catch {
      // Not every browser captures synthetic pointers.
    }
    this._stopTimer();
    this._deadline = null;
    this._sent = null;
    this._offerCancel = false;
    this._dragging = true;
    this._pending = value;
  };

  private _pointerMove = (event: PointerEvent): void => {
    if (!this._dragging) return;
    const at = this._dialPoint(event);
    if (!at) return;
    const value = valueAt(this._range(), at[0], at[1], true);
    if (value !== null) this._pending = value;
  };

  private _pointerUp = (event: PointerEvent): void => {
    if (!this._dragging) return;
    this._dragging = false;
    try {
      (event.currentTarget as Element).releasePointerCapture(event.pointerId);
    } catch {
      // Never captured.
    }
    this._startCountdown();
  };

  private _pointerCancel = (): void => {
    if (!this._dragging) return;
    this._dragging = false;
    this._cancelCountdown();
  };

  private _nudge(step: number): void {
    if (this._readonly) return;
    const range = this._range();
    const base = this._shownTarget() ?? this._value("tank_temperature") ?? range.minimum;
    this._pending = clamp(
      Math.round(base) + step,
      Math.ceil(range.minimum),
      Math.floor(range.maximum),
    );
    this._sent = null;
    this._offerCancel = false;
    this._startCountdown();
  }

  private _keyDown = (event: KeyboardEvent): void => {
    if (this._readonly) return;
    const range = this._range();
    switch (event.key) {
      case "ArrowUp":
      case "ArrowRight":
        this._nudge(1);
        break;
      case "ArrowDown":
      case "ArrowLeft":
        this._nudge(-1);
        break;
      case "PageUp":
        this._nudge(5);
        break;
      case "PageDown":
        this._nudge(-5);
        break;
      case "Home":
        this._nudge(Math.ceil(range.minimum) - Math.round(this._shownTarget() ?? range.minimum));
        break;
      case "End":
        this._nudge(Math.floor(range.maximum) - Math.round(this._shownTarget() ?? range.maximum));
        break;
      case "Escape":
        if (this._deadline === null) return;
        this._cancelCountdown();
        break;
      case "Enter":
        if (this._deadline === null) return;
        this._fire();
        break;
      default:
        return;
    }
    event.preventDefault();
  };

  private _startCountdown(): void {
    if (this._pending === null) return;
    this._deadline = Date.now() + this.countdownMs;
    this._stopTimer();
    this._timer = window.setInterval(() => {
      if (this._deadline !== null && Date.now() >= this._deadline) this._fire();
      else if (this._sent !== null && Date.now() >= this._sent) {
        // TankWise never confirmed the boost: back to its own target.
        this._sent = null;
        this._pending = null;
        this._stopTimer();
      } else if (this._deadline !== null) this._tick++;
      else if (this._sent === null) this._stopTimer();
    }, 100);
  }

  private _stopTimer(): void {
    if (this._timer !== undefined) {
      window.clearInterval(this._timer);
      this._timer = undefined;
    }
  }

  private _cancelCountdown = (): void => {
    this._stopTimer();
    this._deadline = null;
    this._pending = null;
    this._sent = null;
  };

  /** Start a boost at the target set on the dial, or retarget the running one. */
  private _fire(): void {
    const hass = this.hass;
    const value = this._pending;
    this._deadline = null;
    const number = this._eid("boost_target");
    if (!hass || value === null || !number) {
      this._cancelCountdown();
      return;
    }
    const running = this._boostActive;
    this._sent = Date.now() + HOLD_MS;
    this._notice = null;
    Promise.resolve(hass.callService("number", "set_value", { entity_id: number, value }))
      .then(() =>
        // A running boost is retargeted by TankWise from the number alone.
        running ? undefined : this._startBoost(hass),
      )
      .catch((error) => {
        console.error("TankWise: the boost could not be started", error);
        this._cancelCountdown();
      });
  }

  private _cancelBoost = (): void => {
    this._offerCancel = false;
    window.clearTimeout(this._offerTimer);
    if (!this.hass || !this._canBoost || this._locked) return;
    this._lock();
    Promise.resolve(this._stopBoost(this.hass)).catch((error) => {
      console.error("TankWise: the boost could not be cancelled", error);
      this._unlock();
    });
  };

  private _centre = (): void => {
    if (this._boostActive && !this._readonly && this._canBoost) {
      this._offerCancel = !this._offerCancel;
      window.clearTimeout(this._offerTimer);
      if (this._offerCancel) {
        this._offerTimer = window.setTimeout(() => (this._offerCancel = false), CANCEL_OFFER_MS);
      }
      return;
    }
    this._moreInfo(this._eid("target_temperature"));
  };

  private _selectLayer = (index: number): void => {
    window.clearTimeout(this._tipTimer);
    if (this._layer === index) {
      this._layer = null;
      return;
    }
    this._layer = index;
    this._tipTimer = window.setTimeout(() => (this._layer = null), TIP_MS);
  };

  // ------------------------------------------------------------------
  // Drawing
  // ------------------------------------------------------------------

  protected render(): TemplateResult {
    try {
      const result = this._renderCard();
      this._lastError = undefined;
      return result;
    } catch (error) {
      const detail = error instanceof Error ? error.message : String(error);
      if (detail !== this._lastError) {
        this._lastError = detail;
        console.error("TankWise: the card could not be drawn", error);
      }
      return html`<ha-card>
        <div class="message">
          <b>${t(this._lang, "render_error")}</b>
          <code>${detail}</code>
        </div>
      </ha-card>`;
    }
  }

  private _renderCard(): TemplateResult {
    const lang = this._lang;
    const config = this._config;
    if (!config || !this.hass) return html``;
    if (!this._tank) {
      return html`<ha-card>
        <div class="message">
          ${this._failed
            ? html`<b>${t(lang, "error")}</b>${t(lang, "error_hint")}`
            : t(lang, "loading")}
        </div>
      </ha-card>`;
    }
    const tank = this._tank;
    const temperature = this._entity("tank_temperature");
    const attributes = temperature?.attributes || {};
    const layers: Layer[] = Array.isArray(attributes.layers) ? attributes.layers : [];
    const top = layers.length ? finite(layers[layers.length - 1].temperature) : null;
    const topColor = top === null ? null : temperatureColor(top);
    const volume = finite(attributes.tank_volume_l) ?? finite(tank.volume) ?? 100;
    const mean = temperature ? finite(temperature.state) : null;
    const target = this._entity("target_temperature");
    const heating = target?.attributes.heating === true;
    const rows = [
      config.show_appointment !== false ? this._renderAppointment(lang) : nothing,
      config.show_heating !== false ? this._renderHeating(lang, target) : nothing,
      config.show_actuator !== false ? this._renderActuator(lang) : nothing,
    ].filter((row) => row !== nothing);

    return html`<ha-card>
      <div class="header">
        <span class="drop">${ICONS.drop}</span>
        <span class="title">${config.title || t(lang, "title")}</span>
        <span class="pills">${this._renderProbe(lang)}${this._renderMode(lang)}</span>
      </div>
      <div class="main">
        <div class="tank-box" @click=${this._open("tank_temperature")}>
          ${renderTank({
            layers,
            volume,
            boundary: finite(attributes.comfort_boundary_height),
            comfort: finite(attributes.comfort_temperature) ?? 38,
            outlet: finite(attributes.outlet_temperature) ?? this._value("outlet_temperature"),
            inlet: finite(attributes.inlet_temperature) ?? this._value("mains_water_temperature"),
            heating,
            selected: this._layer,
            lang,
            onLayer: this._selectLayer,
            onOutlet: this._openPort("outlet_temperature"),
            onInlet: this._openPort("mains_water_temperature"),
          })}
        </div>
        <div class="side">
          ${this._renderFigures(lang, mean, volume, attributes, topColor)}
          ${config.show_dial !== false ? this._renderDial(lang, mean, target, heating) : nothing}
        </div>
      </div>
      ${rows.length ? html`<div class="rows">${rows}</div>` : nothing}
      ${config.show_footer !== false ? this._renderFooter(lang) : nothing}
    </ha-card>`;
  }

  /**
   * The tank probe gives no data: said in the header, with the backup when
   * it heats. The figures stay empty: an estimate is never shown as data.
   */
  private _renderProbe(lang: string): TemplateResult | typeof nothing {
    const degraded = this._entity("degraded_mode");
    if (degraded?.state !== "on" || degraded.attributes.reason !== "probe") return nothing;
    const backup = degraded.attributes.backup_active === true;
    return html`<button
      class="pill probe ${backup ? "orange" : "amber"}"
      @click=${this._open("degraded_mode")}
    >
      ${t(lang, backup ? "no_probe_backup" : "no_probe")}
    </button>`;
  }

  private _renderMode(lang: string): TemplateResult | typeof nothing {
    const mode = this._entity("mode");
    if (!mode) return nothing;
    const key = `mode_${mode.state}`;
    const own = known(key) ? t(lang, key) : undefined;
    let text = own ?? mode.state;
    // Home Assistant translates into the language of the profile; when the
    // card speaks another one, it names the mode itself.
    if (!own || sameLanguage(lang, profileLanguage(this.hass))) {
      try {
        text = this.hass?.formatEntityState?.(mode) ?? text;
      } catch {
        // Keep the card's own name.
      }
    }
    const quiet = mode.state === "shadow" || mode.state === "off";
    return html`<button class="pill mode ${quiet ? "" : "teal"}" @click=${this._open("mode")}>
      ${text}
    </button>`;
  }

  private _renderFigures(
    lang: string,
    mean: number | null,
    volume: number,
    attributes: Record<string, any>,
    topColor: string | null,
  ): TemplateResult {
    const liters = this._entity("available_liters");
    const shower = finite(liters?.attributes.shower_temperature) ?? 40;
    const charge = this._value("charge");
    const above = finite(attributes.liters_above_comfort);
    const useful = above === null || !volume ? null : clamp((above / volume) * 100, 0, 100);
    const share = charge === null ? 0 : clamp(charge, 0, 100);
    return html`<button class="liters" @click=${this._open("available_liters")}>
        <span class="figure" style=${topColor ? `color:${topColor}` : ""}
          >${num(lang, liters ? finite(liters.state) : null, 0)}<span class="unit"
            >${t(lang, "liters_unit")}</span
          ></span
        >
        <span class="caption">${t(lang, "shower_at", { temperature: num(lang, shower, 0) })}</span>
      </button>
      <button class="charge" @click=${this._open("charge")}>
        <span class="line"
          ><span>${t(lang, "charge")}</span><b>${num(lang, charge, 0)} %</b></span
        >
        <span class="bar" style="display:block"
          ><i
            style="width:${share}%;background-size:${share > 0 ? 10000 / share : 100}% 100%"
          ></i
        ></span>
      </button>
      <div class="tiles">
        <button class="tile mean" @click=${this._open("tank_temperature")}>
          <span class="k">${t(lang, "mean")}</span>
          <span class="v">${num(lang, mean, 1)} °C</span>
        </button>
        <button class="tile useful" @click=${this._open("tank_temperature")}>
          <span class="k">${t(lang, "useful")}</span>
          <span class="v">${num(lang, useful, 0)} %</span>
        </button>
      </div>`;
  }

  private _renderDial(
    lang: string,
    mean: number | null,
    target: HassEntity | undefined,
    heating: boolean,
  ): TemplateResult {
    const range = this._range();
    const shown = this._shownTarget();
    const boost = this._boostActive;
    const readonly = this._readonly;
    const setting = this._pending !== null;
    const source = target?.attributes.source;
    const start = instant(target?.attributes.start);
    const end = instant(target?.attributes.end);
    const planned = source === "plan" || source === "anti_legionella";
    // Whose target the dial shows: the boost's, the plan's, or the user's.
    const cap =
      setting || (!boost && !planned)
        ? t(lang, "target")
        : t(lang, boost ? "target_boost" : "target_plan_short");

    let owner: TemplateResult | string;
    let ownerClass = "";
    if (this._deadline !== null) {
      const seconds = Math.max(1, Math.ceil((this._deadline - Date.now()) / 1000));
      owner = html`<button class="countdown" @click=${this._cancelCountdown}>
        ${t(lang, "countdown", { seconds })} · ${t(lang, "cancel")}
      </button>`;
    } else if (this._dragging) {
      owner = t(lang, "owner_you");
      ownerClass = "amber";
    } else if (setting) {
      owner = t(lang, "starting");
      ownerClass = "amber";
    } else if (this._notice !== null && !boost) {
      owner = html`<span class="notice"
        >${t(lang, "boost_skipped", { temperature: num(lang, this._notice, 1) })}</span
      >`;
      ownerClass = "amber";
    } else if (this._offerCancel && boost) {
      owner = html`<button class="danger cancel-boost" @click=${this._cancelBoost}>
        ${t(lang, "cancel_boost")}
      </button>`;
    } else if (boost || source === "boost") {
      owner = t(lang, "owner_boost");
      ownerClass = "amber";
    } else if (heating) {
      owner = t(lang, "owner_heating");
      ownerClass = "hot";
    } else if (planned && start !== null) {
      // Whose target it is, and the slot it applies to.
      owner =
        end !== null && end > start
          ? t(lang, "owner_slot", { start: clock(start), end: clock(end) })
          : t(lang, "owner_at", { time: clock(start) });
    } else {
      owner = t(lang, "owner_idle");
    }

    const whole = shown !== null && Math.abs(shown - Math.round(shown)) < 0.05;
    const text = shown === null ? "—" : `${num(lang, shown, whole ? 0 : 1)}°`;
    const valueText =
      shown === null ? "" : t(lang, "dial_value", { temperature: num(lang, shown, whole ? 0 : 1) });
    return html`<div
      class="dial ${readonly ? "readonly" : "interactive"} ${this._dragging ? "dragging" : ""}"
    >
      <div class="dial-box">
        <div
          class="dial-ring"
          role="slider"
          tabindex=${readonly ? -1 : 0}
          aria-label=${t(lang, "dial_label")}
          aria-valuemin=${range.minimum}
          aria-valuemax=${range.maximum}
          aria-valuenow=${shown === null ? range.minimum : shown}
          aria-valuetext=${valueText}
          aria-readonly=${readonly ? "true" : "false"}
          @keydown=${this._keyDown}
          @pointerdown=${this._pointerDown}
          @pointermove=${this._pointerMove}
          @pointerup=${this._pointerUp}
          @pointercancel=${this._pointerCancel}
        >
          <svg viewBox="0 0 ${DIAL_WIDTH} ${DIAL_HEIGHT}" aria-hidden="true">
            ${renderDial({
              minimum: range.minimum,
              maximum: range.maximum,
              current: mean,
              target: shown,
              heating: heating && !setting,
              manual: setting || boost,
            })}
          </svg>
        </div>
        <div class="dial-centre" role="button" tabindex="0" @keydown=${activate} @click=${this._centre}>
          <span class="cap ${boost && !setting ? "boost" : ""}">${cap}</span>
          <span class="big">${text}</span>
          <span class="now">${t(lang, "now_at", { temperature: num(lang, mean, 1) })}</span>
        </div>
        ${readonly
          ? nothing
          : html`<button
                class="step minus"
                aria-label=${t(lang, "decrease")}
                @click=${() => this._nudge(-1)}
              >
                −
              </button>
              <button
                class="step plus"
                aria-label=${t(lang, "increase")}
                @click=${() => this._nudge(1)}
              >
                +
              </button>`}
      </div>
      <div class="owner ${ownerClass}" aria-live="polite">${owner}</div>
    </div>`;
  }

  private _renderAppointment(lang: string): TemplateResult {
    const plan = this._entity("plan");
    const blocks: Block[] = Array.isArray(plan?.attributes.blocks) ? plan!.attributes.blocks : [];
    const now = Date.now();
    const block =
      blocks.find((item) => (instant(item.start) ?? 0) > now) || (blocks.length ? blocks[0] : null);
    if (!block) {
      return html`<div role="button" tabindex="0" @keydown=${activate} class="row appointment" @click=${this._open("plan")}>
        <span class="icon">${ICONS.clock}</span>
        <span class="text"><span class="first">${t(lang, "no_appointment")}</span></span>
        <span></span>
      </div>`;
    }
    const start = instant(block.start);
    const liters = finite(block.liters);
    const values = {
      name: block.name,
      time: start === null ? "—" : clock(start),
      liters: num(lang, liters, 0),
    };
    const predicted = finite(block.predicted_temperature);
    const required = finite(block.required_temperature);
    const second =
      predicted !== null && required !== null
        ? t(lang, "appointment_temps", {
            predicted: num(lang, predicted, 1),
            required: num(lang, required, 1),
          })
        : predicted !== null
          ? t(lang, "appointment_predicted", { predicted: num(lang, predicted, 1) })
          : t(lang, "appointment");
    const risk = isOn(this.hass, this._eid("plan_at_risk")) ?? block.at_risk === true;
    return html`<div role="button" tabindex="0" @keydown=${activate}
      class="row appointment"
      aria-label=${t(lang, "appointment")}
      @click=${this._open("plan")}
    >
      <span class="icon ${risk ? "red" : "teal"}">${ICONS.clock}</span>
      <span class="text">
        <span class="first"
          >${t(lang, liters === null ? "appointment_short" : "appointment_line", values)}</span
        >
        <span class="second">${second}</span>
      </span>
      <span class="pill ${risk ? "red" : "teal"}">${t(lang, risk ? "at_risk" : "covered")}</span>
    </div>`;
  }

  private _renderHeating(lang: string, target: HassEntity | undefined): TemplateResult {
    const attributes = target?.attributes || {};
    const actuator = this._entity("actuator");
    const power = finite(actuator?.attributes.power_w);
    const watts = power !== null && power > 0 ? Math.round(power) : null;
    const origin: string | null = attributes.origin || null;
    const start = instant(attributes.start);
    const end = instant(attributes.end);
    const originKey = `origin_${origin}`;
    const originText = origin && known(originKey) ? t(lang, originKey) : "";
    const boost = this._boostActive;
    const pending = typeof actuator?.attributes.pending_mode === "string";
    let icon = ICONS.bolt;
    let tone = "";
    let first: string;
    let second = "";

    if (boost) {
      // Boost until 60 °C · ~12 min left · 1,500 W
      icon = ICONS.flame;
      tone = "amber";
      const details = this._boostEntity()?.attributes || {};
      const goal = this._boostTarget() ?? this._value("boost_target");
      const parts = [
        goal === null
          ? t(lang, "boost_plain")
          : t(lang, "boost_until", { temperature: num(lang, goal, goal % 1 ? 1 : 0) }),
      ];
      const expected = instant(details.expected_end);
      const left =
        expected !== null ? (expected - Date.now()) / 60000 : finite(details.minutes_left);
      if (left !== null) {
        parts.push(t(lang, "boost_left", { minutes: Math.max(1, Math.ceil(left)) }));
      }
      if (watts !== null) parts.push(`${grouped(lang, watts)} W`);
      if (pending) parts.push(t(lang, "boost_waiting"));
      // One line where the second is not shown; else the target on its own.
      const single = this._config?.size === "compact";
      first = single ? parts.join(" · ") : parts[0];
      second = single ? "" : parts.slice(1).join(" · ");
    } else if (attributes.heating === true) {
      // A heating of the plan that has not started is not what heats now:
      // only the surplus may arrive before its slot.
      const running = start === null;
      const solar = origin === "solar" && (running || actuator?.attributes.mode !== "manual");
      const own = running || solar;
      icon = solar ? ICONS.sun : ICONS.bolt;
      tone = solar ? "yellow" : "blue";
      first =
        watts === null ? t(lang, "heating_now_plain") : t(lang, "heating_now", { power: watts });
      second = [
        own ? originText : "",
        !running || end === null ? "" : t(lang, "until_time", { time: clock(end) }),
      ]
        .filter(Boolean)
        .join(" · ");
      if (pending && !second) second = t(lang, "boost_waiting");
    } else if (start !== null) {
      const solar = origin === "solar";
      icon = solar ? ICONS.sun : ICONS.bolt;
      tone = solar ? "yellow" : "blue";
      const energy = finite(attributes.energy_kwh);
      const parts = [clock(start)];
      if (end !== null && end > start) parts.push(duration((end - start) / 60000));
      if (energy !== null) parts.push(`${num(lang, energy, 1)} kWh`);
      first = parts.join(" · ");
      const day = new Date(start).toDateString() === new Date().toDateString();
      second = [
        t(lang, "next_heating") + (day ? "" : ` (${t(lang, "tomorrow")})`),
        originText,
      ]
        .filter(Boolean)
        .join(" · ");
    } else {
      first = t(lang, "nothing_planned");
      second = t(lang, "heating");
    }
    return html`<div role="button" tabindex="0" @keydown=${activate}
      class="row heating"
      aria-label=${t(lang, "heating")}
      @click=${this._open(this._eid("next_heating") ? "next_heating" : "target_temperature")}
    >
      <span class="icon ${tone}">${icon}</span>
      <span class="text">
        <span class="first">${first}</span>
        ${second ? html`<span class="second">${second}</span>` : nothing}
      </span>
      ${this._renderBoostButton(lang, boost)}
    </div>`;
  }

  /** Boost / Cancel boost: one button with the state of the boost. */
  private _renderBoostButton(lang: string, boost: boolean): TemplateResult {
    if (this._config?.show_boost_button === false || this._readonly || !this._canBoost) {
      return html`<span></span>`;
    }
    // Not the disabled attribute: old browsers hand the click on a disabled
    // button to the row behind it. The button takes the click and drops it.
    const locked = this._locked;
    return html`<button
      class="boost-toggle ${boost ? "on" : ""} ${locked ? "waiting" : ""}"
      aria-pressed=${boost ? "true" : "false"}
      aria-busy=${locked ? "true" : "false"}
      aria-disabled=${locked ? "true" : "false"}
      @click=${this._toggleBoost}
      @keydown=${(event: KeyboardEvent) => event.stopPropagation()}
    >
      ${ICONS.rocket}<span>${t(lang, boost ? "cancel_boost" : "boost")}</span>
    </button>`;
  }

  private _renderActuator(lang: string): TemplateResult | typeof nothing {
    const actuator = this._entity("actuator");
    const type: string = actuator?.attributes.type || this._tank?.actuator_type || "none";
    if (type === "none") return nothing;
    const attributes = actuator?.attributes || {};
    const open = (): void =>
      this._moreInfo(attributes.entity_id || this._eid("actuator"));
    if (type === "switch") {
      const on: boolean | null =
        typeof attributes.on === "boolean"
          ? attributes.on
          : actuator?.state === "on"
            ? true
            : actuator?.state === "off"
              ? false
              : null;
      const power = finite(attributes.power_w);
      return html`<div role="button" tabindex="0" @keydown=${activate}
        class="row actuator switch"
        aria-label=${t(lang, "actuator")}
        @click=${open}
      >
        <span class="icon ${on ? "orange" : ""}">${ICONS.plug}</span>
        <span class="text">
          <span class="first">${t(lang, "heater_switch")}</span>
          ${power !== null && on
            ? html`<span class="second">${Math.round(power)} W</span>`
            : nothing}
        </span>
        <span class="pill ${on ? "orange" : ""}"
          >${t(lang, on === null ? "unknown" : on ? "switch_on" : "switch_off")}</span
        >
      </div>`;
    }
    const mode: string | null = attributes.mode || (actuator ? actuator.state : null);
    const percent = finite(attributes.percent);
    const share = percent === null ? 0 : clamp(percent, 0, 100);
    const name =
      mode === "manual"
        ? t(lang, "regulator_manual")
        : mode === "automatic"
          ? t(lang, "regulator_automatic")
          : t(lang, "regulator");
    return html`<div role="button" tabindex="0" @keydown=${activate}
      class="row actuator regulator"
      aria-label=${t(lang, "actuator")}
      @click=${open}
    >
      <span class="icon ${share > 0 ? "orange" : ""}">${ICONS.tune}</span>
      <span class="text">
        <span class="first">${name}</span>
        <span class="bar orange" style="display:block"><i style="width:${share}%"></i></span>
      </span>
      <span class="percent ${share > 0 ? "" : "zero"}">${percent === null ? "—" : `${num(lang, percent, 0)} %`}</span>
    </div>`;
  }

  private _renderFooter(lang: string): TemplateResult {
    const cost = this._entity("cost_today");
    const unit = cost?.attributes.unit_of_measurement || "€";
    const shortages = this._value("water_shortages_7d");
    const count = shortages === null ? null : Math.round(shortages);
    return html`<div class="footer">
      <button class="cost" @click=${this._open("cost_today")}>
        ${t(lang, "today")}<b>${num(lang, cost ? finite(cost.state) : null, 2)} ${unit}</b>
      </button>
      <button
        class="shortages ${count ? "some" : ""}"
        @click=${this._open("water_shortages_7d")}
      >
        ${count === null
          ? ""
          : count === 0
            ? t(lang, "no_shortages")
            : count === 1
              ? t(lang, "shortage_one")
              : t(lang, "shortages", { count })}
      </button>
    </div>`;
  }
}
