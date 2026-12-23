/** Look of the card: dark by default, or the Home Assistant theme. */

import { css } from "lit";

// Written for old WebViews too (Chromium 80): no `inset`, no `aspect-ratio`,
// no `gap` in flex containers (grids and margins instead), no `color-mix()`.
export const cardStyles = css`
  :host {
    display: block;
    --tw-bg: linear-gradient(165deg, #1a1e27 0%, #151821 100%);
    --tw-border: #262b37;
    --tw-radius: 22px;
    --tw-shadow: 0 12px 34px rgba(0, 0, 0, 0.32), inset 0 1px 0 rgba(255, 255, 255, 0.04);
    --tw-text: #eef1f6;
    --tw-muted: #8d96a6;
    --tw-tile: #11141b;
    --tw-tile-border: rgba(255, 255, 255, 0.035);
    --tw-track: #272c38;
    --tw-surface: #171a23;
    --tw-button: #222734;
    --tw-button-border: #323848;
    --tw-teal: #14b8a6;
    --tw-teal-soft: rgba(20, 184, 166, 0.14);
    --tw-amber: #f59e0b;
    --tw-amber-soft: rgba(245, 158, 11, 0.14);
    --tw-orange: #f97316;
    --tw-orange-soft: rgba(249, 115, 22, 0.15);
    --tw-red: #ef4444;
    --tw-red-soft: rgba(239, 68, 68, 0.15);
    --tw-blue: #3b82f6;
    --tw-blue-soft: rgba(59, 130, 246, 0.15);
    --tw-yellow: #facc15;
    --tw-yellow-soft: rgba(250, 204, 21, 0.13);
    --tw-grey-soft: rgba(141, 150, 166, 0.13);
    --tw-idle: #596177;
    --tw-font: var(
      --paper-font-body1_-_font-family,
      var(--ha-font-family-body, Inter, system-ui, -apple-system, "Segoe UI", Roboto, sans-serif)
    );
    --tw-figures: "Space Grotesk", var(--tw-font);
  }
  :host([theme="auto"]) {
    --tw-bg: var(--ha-card-background, var(--card-background-color, #fff));
    --tw-border: var(--ha-card-border-color, var(--divider-color, #e0e0e0));
    --tw-radius: var(--ha-card-border-radius, 12px);
    --tw-shadow: var(--ha-card-box-shadow, none);
    --tw-text: var(--primary-text-color, #1c1c1c);
    --tw-muted: var(--secondary-text-color, #6b7280);
    --tw-tile: rgba(127, 127, 127, 0.09);
    --tw-tile-border: rgba(127, 127, 127, 0.1);
    --tw-track: rgba(127, 127, 127, 0.22);
    --tw-surface: var(--card-background-color, #fff);
    --tw-button: rgba(127, 127, 127, 0.12);
    --tw-button-border: rgba(127, 127, 127, 0.28);
    --tw-teal: #0d9488;
    --tw-amber: #d97706;
    --tw-orange: #ea580c;
    --tw-red: #dc2626;
    --tw-blue: #2563eb;
    --tw-yellow: #ca8a04;
    --tw-idle: rgba(127, 127, 127, 0.5);
  }
  ha-card {
    display: block;
    position: relative;
    overflow: hidden;
    box-sizing: border-box;
    height: 100%;
    padding: 18px;
    color: var(--tw-text);
    background: var(--tw-bg);
    border: 1px solid var(--tw-border);
    border-radius: var(--tw-radius);
    box-shadow: var(--tw-shadow);
    font-family: var(--tw-font);
    -webkit-font-smoothing: antialiased;
  }
  :host(.tw-narrow) ha-card {
    padding: 14px;
  }
  button {
    font: inherit;
    color: inherit;
    background: none;
    border: 0;
    padding: 0;
    margin: 0;
    cursor: pointer;
    text-align: inherit;
    -webkit-tap-highlight-color: transparent;
  }
  [role="button"] {
    cursor: pointer;
    -webkit-tap-highlight-color: transparent;
  }
  button:focus-visible,
  [role="button"]:focus-visible,
  .dial-ring:focus-visible {
    outline: 2px solid var(--tw-teal);
    outline-offset: 2px;
  }
  .message {
    padding: 28px 12px;
    text-align: center;
    color: var(--tw-muted);
  }
  .message b {
    display: block;
    color: var(--tw-text);
    margin-bottom: 4px;
  }
  .message code {
    display: block;
    margin-top: 8px;
    font-size: 12px;
    white-space: pre-wrap;
    word-break: break-word;
    color: var(--tw-red);
  }

  /* Header */
  .header {
    display: grid;
    grid-template-columns: auto minmax(0, 1fr) auto;
    align-items: center;
    gap: 10px;
    margin-bottom: 12px;
  }
  .pills {
    display: flex;
    flex-wrap: wrap;
    justify-content: flex-end;
    gap: 6px;
  }
  .drop {
    width: 30px;
    height: 30px;
    border-radius: 10px;
    display: grid;
    place-items: center;
    color: var(--tw-amber);
    background: var(--tw-amber-soft);
  }
  .drop svg {
    width: 18px;
    height: 18px;
  }
  .title {
    font-size: 18px;
    font-weight: 650;
    letter-spacing: 0.01em;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .pill {
    display: inline-block;
    padding: 5px 11px;
    border-radius: 999px;
    font-size: 12px;
    font-weight: 650;
    line-height: 1.2;
    white-space: nowrap;
    color: var(--tw-muted);
    background: var(--tw-grey-soft);
  }
  .pill.teal {
    color: var(--tw-teal);
    background: var(--tw-teal-soft);
  }
  .pill.red {
    color: var(--tw-red);
    background: var(--tw-red-soft);
  }
  .pill.amber {
    color: var(--tw-amber);
    background: var(--tw-amber-soft);
  }
  .pill.orange {
    color: var(--tw-orange);
    background: var(--tw-orange-soft);
  }

  /* Main row: the tank and the figures */
  .main {
    display: grid;
    grid-template-columns: minmax(0, 0.82fr) minmax(0, 1fr);
    gap: 14px;
    align-items: center;
  }
  :host(.tw-narrow) .main {
    grid-template-columns: minmax(0, 0.74fr) minmax(170px, 1fr);
    gap: 8px;
  }
  :host(.tw-wide) .main {
    grid-template-columns: minmax(0, 1fr) minmax(0, 1.1fr);
    gap: 22px;
  }
  .tank-box {
    display: block;
    width: 100%;
    max-width: 250px;
    margin: 0 auto;
  }
  .tank {
    display: block;
    width: 100%;
    height: auto;
    overflow: visible;
  }
  .tank stop {
    transition: stop-color 1.4s ease;
  }
  .tank .pill text,
  .tank .tip text,
  .tank .comfort-label text,
  .tank .empty {
    font-family: var(--tw-figures);
    font-size: 11px;
    font-weight: 700;
  }
  .tank .empty {
    fill: #7b8494;
    font-weight: 600;
  }
  .tank .pill rect {
    stroke: rgba(0, 0, 0, 0.25);
    transition: fill 1.4s ease;
  }
  .tank .layer {
    fill: transparent;
    cursor: pointer;
  }
  .tank .port {
    fill: transparent;
    cursor: pointer;
  }
  .tank .inner {
    pointer-events: none;
  }
  .tank .inner .dip,
  .tank .inner .stub {
    fill: rgba(255, 255, 255, 0.14);
    stroke: rgba(255, 255, 255, 0.6);
    stroke-width: 0.9;
  }
  .tank .inner .baffle {
    fill: rgba(255, 255, 255, 0.72);
  }
  .tank .layer.selected {
    fill: rgba(255, 255, 255, 0.16);
    stroke: rgba(255, 255, 255, 0.85);
    stroke-width: 1;
  }
  .tank .comfort {
    stroke: #ffffff;
    stroke-width: 1.5;
    stroke-dasharray: 5 4;
    pointer-events: none;
  }
  .tank .comfort-label {
    pointer-events: none;
  }
  .tank .comfort-label rect {
    fill: rgba(8, 10, 16, 0.62);
  }
  .tank .comfort-label text {
    fill: #ffffff;
    font-size: 9.5px;
  }
  .tank .hatch,
  .tank .glass,
  .tank .sheen,
  .tank .ember,
  .tank .element {
    pointer-events: none;
  }
  .tank .tip rect {
    fill: rgba(8, 10, 16, 0.9);
    stroke: rgba(255, 255, 255, 0.3);
  }
  .tank .tip text {
    fill: #ffffff;
  }
  .tank .coil {
    fill: none;
    stroke: #717a8a;
    stroke-width: 4;
    stroke-linecap: round;
    stroke-linejoin: round;
  }
  .tank .element.on .coil {
    stroke: url(#tw-hot);
  }
  .tank .coil-glow {
    fill: none;
    stroke: #fb923c;
    stroke-width: 9;
    stroke-linecap: round;
    opacity: 0.9;
  }
  .tank .bubble {
    fill: rgba(255, 255, 255, 0.75);
    opacity: 0;
    animation: tw-bubble 3s ease-in infinite;
  }
  .tank .sheen {
    animation: tw-sheen 7s linear infinite;
  }
  .tank .coil-glow,
  .tank .ember {
    animation: tw-pulse 2.2s ease-in-out infinite;
  }
  @keyframes tw-bubble {
    0% {
      transform: translateY(0);
      opacity: 0;
    }
    15% {
      opacity: 0.8;
    }
    100% {
      transform: translateY(var(--tw-rise, -120px));
      opacity: 0;
    }
  }
  @keyframes tw-sheen {
    0% {
      transform: translateY(0);
    }
    100% {
      transform: translateY(var(--tw-travel, -300px));
    }
  }
  @keyframes tw-pulse {
    0%,
    100% {
      opacity: 0.6;
    }
    50% {
      opacity: 1;
    }
  }

  .side {
    display: grid;
    gap: 10px;
    min-width: 0;
    justify-items: stretch;
  }
  .liters {
    display: block;
    width: 100%;
    text-align: left;
  }
  .liters .figure {
    font-family: var(--tw-figures);
    font-size: 52px;
    font-weight: 700;
    line-height: 0.95;
    letter-spacing: -0.02em;
    font-variant-numeric: tabular-nums;
    transition: color 1.4s ease;
  }
  .liters .unit {
    font-size: 20px;
    font-weight: 600;
    margin-left: 4px;
    opacity: 0.85;
  }
  .liters .caption {
    display: block;
    margin-top: 4px;
    font-size: 12.5px;
    color: var(--tw-muted);
  }
  :host(.tw-narrow) .liters .figure {
    font-size: 46px;
  }
  .charge {
    display: block;
    width: 100%;
  }
  .charge .line {
    display: flex;
    justify-content: space-between;
    font-size: 12px;
    color: var(--tw-muted);
    margin-bottom: 5px;
  }
  .charge .line b {
    color: var(--tw-text);
    font-family: var(--tw-figures);
    font-weight: 650;
  }
  .bar {
    height: 8px;
    border-radius: 999px;
    background: var(--tw-track);
    overflow: hidden;
  }
  .bar > i {
    display: block;
    height: 100%;
    border-radius: 999px;
    background-image: linear-gradient(90deg, #14b8a6 0%, #f59e0b 62%, #ef4444 100%);
    background-repeat: no-repeat;
    transition: width 1s ease;
  }
  .bar.orange > i {
    background: var(--tw-orange);
  }
  .tiles {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 8px;
  }
  .tile {
    display: block;
    background: var(--tw-tile);
    border: 1px solid var(--tw-tile-border);
    border-radius: 14px;
    padding: 8px 10px;
    min-width: 0;
  }
  .tile .k {
    display: block;
    font-size: 11px;
    color: var(--tw-muted);
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .tile .v {
    display: block;
    margin-top: 2px;
    font-family: var(--tw-figures);
    font-size: 17px;
    font-weight: 650;
    font-variant-numeric: tabular-nums;
    white-space: nowrap;
  }

  /* Dial: drawn at 150 x 140 and scaled to the width of its column. */
  .dial {
    --tw-dial-scale: 1.3;
    justify-self: center;
    width: 100%;
    max-width: 230px;
  }
  :host(.tw-narrow) .dial {
    --tw-dial-scale: 1.14;
  }
  :host(.tw-compact) .dial {
    --tw-dial-scale: 1;
  }
  .dial-box {
    position: relative;
    width: calc(150px * var(--tw-dial-scale));
    height: calc(140px * var(--tw-dial-scale));
    margin: 0 auto;
  }
  .dial-ring {
    position: absolute;
    left: 0;
    top: 0;
    width: calc(150px * var(--tw-dial-scale));
    height: calc(140px * var(--tw-dial-scale));
    border-radius: 50%;
  }
  .dial-ring svg {
    display: block;
    width: calc(150px * var(--tw-dial-scale));
    height: calc(140px * var(--tw-dial-scale));
    overflow: visible;
  }
  .dial.interactive .dial-ring {
    touch-action: none;
    cursor: grab;
  }
  .dial.dragging .dial-ring {
    cursor: grabbing;
  }
  .dial .track {
    fill: none;
    stroke: var(--tw-track);
    stroke-linecap: round;
  }
  .dial .ahead {
    fill: none;
    stroke: var(--tw-idle);
    stroke-linecap: round;
  }
  .dial .ahead.hot {
    stroke: #ef4444;
  }
  .dial .ahead-glow {
    fill: none;
    stroke: #ef4444;
    stroke-linecap: round;
    opacity: 0.75;
    animation: tw-pulse 2.2s ease-in-out infinite;
  }
  .dial .knob {
    fill: var(--tw-surface);
    stroke-width: 3;
  }
  .dial .knob-halo {
    opacity: 0.18;
  }
  .dial .knob-halo.hot {
    opacity: 0.32;
  }
  .dial-centre {
    position: absolute;
    left: 50%;
    top: calc(74px * var(--tw-dial-scale));
    width: calc(92px * var(--tw-dial-scale));
    height: calc(92px * var(--tw-dial-scale));
    margin: calc(-46px * var(--tw-dial-scale)) 0 0 calc(-46px * var(--tw-dial-scale));
    border-radius: 50%;
    display: grid;
    align-content: center;
    justify-items: center;
    text-align: center;
  }
  .dial-centre .cap {
    font-size: calc(9px * var(--tw-dial-scale));
    font-weight: 700;
    letter-spacing: 0.14em;
    text-transform: uppercase;
    color: var(--tw-muted);
  }
  .dial-centre .big {
    font-family: var(--tw-figures);
    font-size: calc(31px * var(--tw-dial-scale));
    font-weight: 700;
    line-height: 1.08;
    letter-spacing: -0.02em;
    font-variant-numeric: tabular-nums;
  }
  .dial-centre .now {
    font-size: calc(11px * var(--tw-dial-scale));
    color: var(--tw-muted);
    font-variant-numeric: tabular-nums;
  }
  .step {
    position: absolute;
    top: calc(113px * var(--tw-dial-scale));
    width: calc(27px * var(--tw-dial-scale));
    height: calc(27px * var(--tw-dial-scale));
    border-radius: 50%;
    box-sizing: border-box;
    text-align: center;
    font-size: calc(18px * var(--tw-dial-scale));
    line-height: calc(24px * var(--tw-dial-scale));
    font-weight: 600;
    background: var(--tw-button);
    border: 1px solid var(--tw-button-border);
    color: var(--tw-text);
  }
  .step.minus {
    left: calc(38px * var(--tw-dial-scale));
  }
  .step.plus {
    left: calc(85px * var(--tw-dial-scale));
  }
  .step:active {
    transform: scale(0.94);
  }
  .owner {
    min-height: 26px;
    margin-top: 6px;
    display: grid;
    place-items: center;
    text-align: center;
    font-size: 12px;
    font-weight: 600;
    color: var(--tw-muted);
  }
  .owner.amber {
    color: var(--tw-amber);
  }
  .owner.hot {
    color: var(--tw-red);
  }
  .owner button {
    padding: 5px 11px;
    border-radius: 999px;
    font-size: 12px;
    font-weight: 650;
    white-space: nowrap;
    color: var(--tw-amber);
    background: var(--tw-amber-soft);
    border: 1px solid rgba(245, 158, 11, 0.35);
  }
  .owner .notice {
    line-height: 1.25;
  }
  .dial-centre .cap.boost {
    color: var(--tw-amber);
  }
  .owner button.danger {
    color: var(--tw-red);
    background: var(--tw-red-soft);
    border-color: rgba(239, 68, 68, 0.35);
  }

  /* Lower rows */
  .rows {
    display: grid;
    gap: 8px;
    margin-top: 14px;
  }
  .row {
    display: grid;
    grid-template-columns: auto minmax(0, 1fr) auto;
    align-items: center;
    gap: 11px;
    width: 100%;
    box-sizing: border-box;
    background: var(--tw-tile);
    border: 1px solid var(--tw-tile-border);
    border-radius: 14px;
    padding: 10px 12px;
  }
  .row .icon {
    width: 34px;
    height: 34px;
    border-radius: 11px;
    display: grid;
    place-items: center;
    color: var(--tw-muted);
    background: var(--tw-grey-soft);
  }
  .row .icon svg {
    width: 19px;
    height: 19px;
  }
  .row .icon.teal {
    color: var(--tw-teal);
    background: var(--tw-teal-soft);
  }
  .row .icon.yellow {
    color: var(--tw-yellow);
    background: var(--tw-yellow-soft);
  }
  .row .icon.blue {
    color: var(--tw-blue);
    background: var(--tw-blue-soft);
  }
  .row .icon.amber {
    color: var(--tw-amber);
    background: var(--tw-amber-soft);
  }
  .row .icon.orange {
    color: var(--tw-orange);
    background: var(--tw-orange-soft);
  }
  .row .icon.red {
    color: var(--tw-red);
    background: var(--tw-red-soft);
  }
  .row .text {
    min-width: 0;
  }
  .row .first {
    display: block;
    font-size: 14px;
    font-weight: 620;
    line-height: 1.25;
  }
  .row .second {
    display: block;
    margin-top: 2px;
    font-size: 12px;
    color: var(--tw-muted);
    line-height: 1.3;
  }
  .boost-toggle {
    display: inline-flex;
    align-items: center;
    gap: 5px;
    padding: 7px 12px;
    border-radius: 999px;
    font-size: 12px;
    font-weight: 650;
    line-height: 1.2;
    white-space: nowrap;
    cursor: pointer;
    color: var(--tw-amber);
    background: transparent;
    border: 1px solid rgba(245, 158, 11, 0.55);
    transition:
      background 0.15s,
      color 0.15s,
      opacity 0.15s;
  }
  .boost-toggle svg {
    width: 14px;
    height: 14px;
    flex: none;
  }
  .boost-toggle.on {
    color: #1b1300;
    background: var(--tw-amber);
    border-color: var(--tw-amber);
  }
  .boost-toggle.waiting {
    opacity: 0.5;
    cursor: progress;
  }
  :host(.tw-narrow) .boost-toggle {
    padding: 6px 9px;
  }
  .row .bar {
    margin-top: 7px;
    height: 6px;
  }
  .row .percent {
    font-family: var(--tw-figures);
    font-size: 17px;
    font-weight: 650;
    font-variant-numeric: tabular-nums;
    color: var(--tw-orange);
  }
  .row .percent.zero {
    color: var(--tw-muted);
  }
  .footer {
    display: grid;
    grid-template-columns: auto minmax(0, 1fr);
    gap: 10px;
    align-items: center;
    margin-top: 12px;
    padding: 0 4px;
    font-size: 12.5px;
    color: var(--tw-muted);
  }
  .footer b {
    color: var(--tw-text);
    font-family: var(--tw-figures);
    font-weight: 650;
    font-size: 14px;
    margin-left: 3px;
  }
  .footer .shortages {
    justify-self: end;
    text-align: right;
  }
  .footer .shortages.some {
    color: var(--tw-orange);
    font-weight: 650;
  }

  /* Compact */
  :host(.tw-compact) .tiles,
  :host(.tw-compact) .row .second,
  :host(.tw-compact) .liters .caption {
    display: none;
  }
  :host(.tw-compact) .liters .figure {
    font-size: 40px;
  }
  :host(.tw-compact) .tank-box {
    max-width: 150px;
  }
  :host(.tw-compact) .rows {
    margin-top: 10px;
    gap: 6px;
  }
  :host(.tw-compact) .row {
    padding: 7px 10px;
  }
  :host(.tw-compact) .row .icon {
    width: 28px;
    height: 28px;
    border-radius: 9px;
  }
  :host(.tw-compact) .header {
    margin-bottom: 6px;
  }
  :host(.tw-compact) .side {
    gap: 7px;
  }

  /* No motion */
  :host(.tw-still) .tank .bubble,
  :host(.tw-still) .tank .sheen,
  :host(.tw-still) .tank .coil-glow,
  :host(.tw-still) .tank .ember,
  :host(.tw-still) .dial .ahead-glow {
    animation: none;
  }
  :host(.tw-still) .tank .sheen {
    display: none;
  }
  /* Still bubbles, each one at a height of its way up. */
  :host(.tw-still) .tank .bubble {
    opacity: 0.55;
    transform: translateY(calc(var(--tw-rise, -120px) * var(--tw-at, 0.5)));
  }
  :host(.tw-still) .tank stop,
  :host(.tw-still) .bar > i {
    transition: none;
  }
  @media (prefers-reduced-motion: reduce) {
    .tank .sheen {
      animation: none;
      display: none;
    }
    .tank .bubble {
      animation: none;
      opacity: 0.55;
      transform: translateY(calc(var(--tw-rise, -120px) * var(--tw-at, 0.5)));
    }
    .tank .coil-glow,
    .tank .ember,
    .dial .ahead-glow {
      animation: none;
    }
    .tank stop,
    .bar > i {
      transition: none;
    }
  }
`;
