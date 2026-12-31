/** The water heater drawn in SVG: steel shell, water by layers, pipes and element. */

import { html, nothing, svg, type TemplateResult } from "lit";

import { COLD, temperatureColor } from "./colors";
import { clamp } from "./data";
import { num, t } from "./i18n";
import type { Layer } from "./types";

export interface TankView {
  layers: Layer[];
  /** Litres of the tank: its proportions follow them. */
  volume: number;
  /** Height of the comfort frontier, 0 to 1 from the bottom; null: no line. */
  boundary: number | null;
  comfort: number;
  outlet: number | null;
  inlet: number | null;
  heating: boolean;
  /** Layer whose values are shown, if any. */
  selected: number | null;
  lang: string;
  onLayer(index: number): void;
  /** A tap on the hot water outlet or on the cold water inlet. */
  onOutlet(): void;
  onInlet(): void;
}

export const VIEW_WIDTH = 172;
export const VIEW_HEIGHT = 314;
const AREA = 25000;
const MAX_HEIGHT = 250;
const WALL = 8;
/** Room above the tank. Both pipes and their pills are under it. */
const TOP = 10;
/** Length of the pipes under the bottom cap and height of a pill. */
const PIPE = 20;
const PILL = 20;

/** Size of the tank for a volume: a small one is squat, a large one slender. */
export function tankSize(volume: number): { width: number; height: number } {
  const litres = Number.isFinite(volume) && volume > 0 ? volume : 100;
  const ratio = clamp(1.4 + (litres - 50) * 0.012, 1.25, 2.8);
  const height = Math.min(MAX_HEIGHT, Math.sqrt(AREA * ratio));
  return { width: height / ratio, height };
}

/** Dark or light text for a pill of a colour. */
function ink(color: string): string {
  const part = (index: number): number => parseInt(color.slice(1 + index * 2, 3 + index * 2), 16);
  const luminance = (0.299 * part(0) + 0.587 * part(1) + 0.114 * part(2)) / 255;
  return luminance > 0.58 ? "#10131a" : "#ffffff";
}

function pillWidth(text: string | null): number {
  return text === null ? 0 : Math.max(44, text.length * 6.4 + 16);
}

function pill(
  x: number,
  y: number,
  text: string,
  color: string,
  name: string,
): TemplateResult {
  const width = pillWidth(text);
  return svg`<g class="pill ${name}">
    <rect x=${x - width / 2} y=${y} width=${width} height=${PILL} rx=${PILL / 2} fill=${color}></rect>
    <text x=${x} y=${y + 14} text-anchor="middle" fill=${ink(color)}>${text}</text>
  </g>`;
}

/** Height of a line of the comfort label and room around its text. */
const LABEL_LINE = 11;
const LABEL_PAD = 6;
/** Gap between the label and the wall of the window, and the dip tube. */
const LABEL_GAP = 4;

/** Width of the label of the comfort line for its longest line of text. */
function labelWidth(lines: string[]): number {
  return Math.max(...lines.map((line) => line.length)) * 5.6 + 2 * LABEL_PAD;
}

/**
 * Lines of the label of the comfort line: one when it fits in ``room``,
 * else the word above its figure.
 */
export function comfortLabel(text: string, room: number): string[] {
  const space = text.indexOf(" ");
  if (space < 0 || labelWidth([text]) <= room) return [text];
  return [text.slice(0, space), text.slice(space + 1)];
}

/** Tap area of a connection: its pipe under the tank and its pill. */
function port(
  name: string,
  label: string,
  pipeX: number,
  pillX: number,
  width: number,
  top: number,
  bottom: number,
  onTap: () => void,
): TemplateResult {
  const left = Math.min(pipeX - 9, pillX - width / 2 - 2);
  const right = Math.max(pipeX + 9, pillX + width / 2 + 2);
  return svg`<rect
    class="port ${name}"
    x=${left}
    y=${top}
    width=${right - left}
    height=${bottom - top}
    @click=${(event: Event) => {
      event.stopPropagation();
      onTap();
    }}
  ><title>${label}</title></rect>`;
}

export function renderTank(view: TankView): TemplateResult {
  const { width, height } = tankSize(view.volume);
  const cx = VIEW_WIDTH / 2;
  const x = cx - width / 2;
  const y = TOP + (MAX_HEIGHT - height) / 2;
  const radius = Math.min(width * 0.36, 40);
  const wx = x + WALL;
  const wy = y + WALL;
  const ww = width - 2 * WALL;
  const wh = height - 2 * WALL;
  const wr = Math.max(radius - WALL, 6);
  const bottom = wy + wh;

  const layers = view.layers.filter(
    (layer) => Number.isFinite(layer.volume_l) && layer.volume_l > 0 && Number.isFinite(layer.temperature),
  );
  const total = layers.reduce((sum, layer) => sum + layer.volume_l, 0);
  const filled = layers.length > 0 && total > 0;
  const top = filled ? layers[layers.length - 1].temperature : null;
  const topColor = top === null ? "#5b6474" : temperatureColor(top);

  // Each layer as a band, bottom first; the gradient goes through their centres.
  let below = 0;
  const bands = layers.map((layer, index) => {
    const start = below / total;
    below += layer.volume_l;
    const end = below / total;
    return { index, layer, start, end, color: temperatureColor(layer.temperature) };
  });

  const boundary =
    filled && view.boundary !== null && view.boundary > 0.005 && view.boundary < 0.995
      ? view.boundary
      : null;
  const boundaryY = boundary === null ? 0 : bottom - wh * boundary;

  // Both connections are in the bottom cap, as in a vertical electric water
  // heater seen from the front: hot outlet on the left, cold inlet on the right.
  const spread = clamp(ww * 0.36, 28, 40);
  const outletX = cx - spread;
  const inletX = cx + spread;
  const outletText = view.outlet === null ? null : `${num(view.lang, view.outlet, 1)}°`;
  const inletText = view.inlet === null ? null : `${num(view.lang, view.inlet, 1)}°`;
  const outletWidth = pillWidth(outletText);
  const inletWidth = pillWidth(inletText);
  // The pills hang under their pipes, moved apart when their texts are long.
  const pillSpread = Math.max(spread, (outletWidth + inletWidth) / 4 + 3);
  const pipeTop = y + height - 6;
  const pipeBottom = y + height + PIPE;
  const pillY = pipeBottom + 4;

  // Inside the water: the outlet takes the water from the top through a dip
  // tube, the inlet lets the cold water out near the bottom, under a baffle.
  const TUBE = 5;
  const BAFFLE = 5.5;
  const reach = Math.max(0, spread + TUBE / 2 - (ww / 2 - wr));
  const cap = wr - Math.sqrt(Math.max(0, wr * wr - reach * reach));
  const dipTop = wy + cap + 8;
  const inletTop = bottom - 16;

  // The element stands between the two pipes, clear of them and of the baffle.
  const loop = Math.min(7, (spread - BAFFLE - 6) / 3);
  const coilBottom = bottom - 1;
  const coilTop = coilBottom - 26;
  const coil =
    `M${cx - 3 * loop} ${coilBottom}V${coilTop}a${loop} ${loop} 0 0 1 ${2 * loop} 0V${coilBottom - 9}` +
    `a${loop} ${loop} 0 0 0 ${2 * loop} 0V${coilTop}a${loop} ${loop} 0 0 1 ${2 * loop} 0V${coilBottom}`;
  const rise = -Math.round(wh * 0.62);
  const bubbles = [-19, -11, -3, 5, 12, 19, 0];

  const selected = bands.find((band) => band.index === view.selected);
  const tip = selected
    ? t(view.lang, "layer", {
        temperature: num(view.lang, selected.layer.temperature, 1),
        liters: num(view.lang, selected.layer.volume_l, selected.layer.volume_l % 1 ? 1 : 0),
      })
    : "";
  const tipWidth = Math.max(84, tip.length * 6.2 + 18);
  // The label of the comfort line says what the line is, so that its figure
  // is not taken for the temperature of the water. It sits against the right
  // wall, clear of the dip tube of the outlet: in one line when it fits
  // there, else in two.
  const labelRight = wx + ww - LABEL_GAP;
  const labelLines = comfortLabel(
    t(view.lang, "comfort_line", { temperature: num(view.lang, view.comfort, 0) }),
    labelRight - (outletX + TUBE / 2 + LABEL_GAP),
  );
  const labelW = labelWidth(labelLines);
  const labelH = labelLines.length * LABEL_LINE + 4;
  // It goes above the line, or below when there is no room, and never into
  // the round corners of the window, which would cut it.
  const corner = Math.max(LABEL_GAP, wr - Math.sqrt(Math.max(0, wr * wr - (wr - LABEL_GAP + 1) ** 2)));
  const labelY = clamp(
    boundaryY - LABEL_GAP - labelH < wy + corner ? boundaryY + LABEL_GAP : boundaryY - LABEL_GAP - labelH,
    wy + corner,
    bottom - corner - labelH,
  );
  const tipY = selected
    ? clamp(bottom - wh * ((selected.start + selected.end) / 2) - 11, wy + 4, bottom - 26)
    : 0;

  return html`<svg
    class="tank ${view.heating ? "heating" : ""}"
    viewBox="0 0 ${VIEW_WIDTH} ${VIEW_HEIGHT}"
    role="img"
    aria-label=${`${t(view.lang, "title")} ${Math.round(view.volume)} L`}
    data-layers=${bands.length}
    data-ratio=${(height / width).toFixed(2)}
  >
    <defs>
      <linearGradient id="tw-steel" x1="0" y1="0" x2="1" y2="0">
        <stop offset="0" stop-color="#2b313d"></stop>
        <stop offset="0.1" stop-color="#6f7989"></stop>
        <stop offset="0.27" stop-color="#d5dbe4"></stop>
        <stop offset="0.4" stop-color="#9aa4b3"></stop>
        <stop offset="0.62" stop-color="#4d5565"></stop>
        <stop offset="0.82" stop-color="#7a8494"></stop>
        <stop offset="0.93" stop-color="#454c5a"></stop>
        <stop offset="1" stop-color="#232832"></stop>
      </linearGradient>
      <linearGradient id="tw-shade" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0" stop-color="#ffffff" stop-opacity="0.22"></stop>
        <stop offset="0.18" stop-color="#ffffff" stop-opacity="0"></stop>
        <stop offset="0.8" stop-color="#000000" stop-opacity="0"></stop>
        <stop offset="1" stop-color="#000000" stop-opacity="0.38"></stop>
      </linearGradient>
      <pattern id="tw-brush" width="200" height="3" patternUnits="userSpaceOnUse">
        <rect width="200" height="1" fill="#ffffff" opacity="0.07"></rect>
        <rect y="1.6" width="200" height="0.7" fill="#000000" opacity="0.1"></rect>
      </pattern>
      <pattern
        id="tw-hatch"
        width="7"
        height="7"
        patternUnits="userSpaceOnUse"
        patternTransform="rotate(45)"
      >
        <rect width="3" height="7" fill="#05070c" opacity="0.42"></rect>
      </pattern>
      <linearGradient id="tw-water" gradientUnits="userSpaceOnUse" x1="0" y1=${bottom} x2="0" y2=${wy}>
        ${bands.map(
          (band, index) =>
            svg`<stop
              offset=${index === 0 ? 0 : index === bands.length - 1 ? 1 : (band.start + band.end) / 2}
              style="stop-color:${band.color}"
            ></stop>`,
        )}
      </linearGradient>
      <linearGradient id="tw-glass" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0" stop-color="#ffffff" stop-opacity="0.5"></stop>
        <stop offset="0.5" stop-color="#ffffff" stop-opacity="0.18"></stop>
        <stop offset="1" stop-color="#ffffff" stop-opacity="0.04"></stop>
      </linearGradient>
      <linearGradient id="tw-depth" x1="0" y1="0" x2="1" y2="0">
        <stop offset="0" stop-color="#000000" stop-opacity="0.34"></stop>
        <stop offset="0.22" stop-color="#000000" stop-opacity="0"></stop>
        <stop offset="0.7" stop-color="#000000" stop-opacity="0"></stop>
        <stop offset="1" stop-color="#000000" stop-opacity="0.42"></stop>
      </linearGradient>
      <linearGradient id="tw-sheen" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0" stop-color="#ffffff" stop-opacity="0"></stop>
        <stop offset="0.5" stop-color="#ffffff" stop-opacity="0.2"></stop>
        <stop offset="1" stop-color="#ffffff" stop-opacity="0"></stop>
      </linearGradient>
      <linearGradient id="tw-hot" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0" stop-color="#fde68a"></stop>
        <stop offset="1" stop-color="#f97316"></stop>
      </linearGradient>
      <radialGradient id="tw-ember" cx="0.5" cy="0.9" r="0.6">
        <stop offset="0" stop-color="#fb923c" stop-opacity="0.75"></stop>
        <stop offset="1" stop-color="#fb923c" stop-opacity="0"></stop>
      </radialGradient>
      <filter id="tw-glow" x="-60%" y="-60%" width="220%" height="220%">
        <feGaussianBlur stdDeviation="4"></feGaussianBlur>
      </filter>
      <clipPath id="tw-window">
        <rect x=${wx} y=${wy} width=${ww} height=${wh} rx=${wr}></rect>
      </clipPath>
    </defs>

    <!-- Pipes, both under the bottom cap: hot outlet on the left, cold inlet on the right. -->
    <g class="pipes">
      <g class="pipe outlet">
        <rect x=${outletX - 5} y=${pipeTop} width="10" height=${pipeBottom - pipeTop} fill="url(#tw-steel)"></rect>
        <rect x=${outletX - 8} y=${y + height - 1} width="16" height="5" rx="1.5" fill="url(#tw-steel)"></rect>
      </g>
      <g class="pipe inlet">
        <rect x=${inletX - 5} y=${pipeTop} width="10" height=${pipeBottom - pipeTop} fill="url(#tw-steel)"></rect>
        <rect x=${inletX - 8} y=${y + height - 1} width="16" height="5" rx="1.5" fill="url(#tw-steel)"></rect>
      </g>
    </g>

    <!-- Wall brackets and shell. -->
    <ellipse class="shadow" cx=${cx} cy=${y + height + 3} rx=${width * 0.46} ry="5" fill="#000000" opacity="0.28"></ellipse>
    <rect class="shell" x=${x} y=${y} width=${width} height=${height} rx=${radius} fill="url(#tw-steel)"></rect>
    <rect x=${x} y=${y} width=${width} height=${height} rx=${radius} fill="url(#tw-brush)"></rect>
    <rect x=${x} y=${y} width=${width} height=${height} rx=${radius} fill="url(#tw-shade)"></rect>
    <rect
      x=${x + 0.5}
      y=${y + 0.5}
      width=${width - 1}
      height=${height - 1}
      rx=${radius}
      fill="none"
      stroke="#ffffff"
      stroke-opacity="0.16"
    ></rect>

    <!-- The inside, through the wall. -->
    <rect class="window" x=${wx} y=${wy} width=${ww} height=${wh} rx=${wr} fill="#0c0f15"></rect>
    <g clip-path="url(#tw-window)">
      ${filled
        ? svg`<rect class="water" x=${wx} y=${wy} width=${ww} height=${wh} fill="url(#tw-water)"></rect>`
        : svg`<rect x=${wx} y=${wy} width=${ww} height=${wh} fill="#1c212b"></rect>
            <text class="empty" x=${cx} y=${wy + wh / 2} text-anchor="middle">${t(view.lang, "no_profile")}</text>`}
      ${boundary !== null
        ? svg`<rect class="hatch" x=${wx} y=${boundaryY} width=${ww} height=${bottom - boundaryY} fill="url(#tw-hatch)"></rect>`
        : nothing}
      ${view.heating
        ? svg`<ellipse class="ember" cx=${cx} cy=${bottom - 8} rx=${ww * 0.6} ry="46" fill="url(#tw-ember)"></ellipse>`
        : nothing}
      <rect x=${wx} y=${wy} width=${ww} height=${wh} fill="url(#tw-depth)"></rect>
      ${filled
        ? svg`<rect class="sheen" x=${wx} y=${bottom} width=${ww} height="70" fill="url(#tw-sheen)" style="--tw-travel:${-(wh + 70)}px"></rect>`
        : nothing}

      <!-- Heating element. -->
      <g class="element ${view.heating ? "on" : "off"}">
        ${view.heating
          ? svg`<path d=${coil} class="coil-glow" filter="url(#tw-glow)"></path>`
          : nothing}
        <path d=${coil} class="coil"></path>
        ${view.heating
          ? bubbles.map(
              (offset, index) =>
                svg`<circle
                  class="bubble"
                  cx=${cx + offset}
                  cy=${coilTop - 2}
                  r=${1.4 + (index % 3) * 0.6}
                  style="--tw-rise:${rise + index * 7}px;--tw-at:${(0.12 + ((index * 5) % 7) * 0.13).toFixed(2)};animation-delay:${(index * 0.43).toFixed(2)}s;animation-duration:${(2.6 + (index % 4) * 0.5).toFixed(1)}s"
                ></circle>`,
            )
          : nothing}
      </g>

      <!-- Glass highlight on the left of the water. -->
      <rect
        class="glass"
        x=${wx + ww * 0.09}
        y=${wy + 8}
        width=${Math.max(6, ww * 0.13)}
        height=${wh - 16}
        rx=${Math.max(3, ww * 0.065)}
        fill="url(#tw-glass)"
      ></rect>
      <rect x=${wx + ww * 0.27} y=${wy + 14} width="2" height=${wh * 0.42} rx="1" fill="#ffffff" opacity="0.2"></rect>

      <!-- Dip tube of the outlet, up to the top cap, and the short inlet with its baffle. -->
      <g class="inner">
        <rect
          class="dip"
          x=${outletX - TUBE / 2}
          y=${dipTop}
          width=${TUBE}
          height=${bottom - dipTop + 2}
          rx=${TUBE / 2}
        ></rect>
        <rect class="stub" x=${inletX - TUBE / 2} y=${inletTop} width=${TUBE} height=${bottom - inletTop + 2} rx="1"></rect>
        <rect class="baffle" x=${inletX - BAFFLE} y=${inletTop - 5} width=${2 * BAFFLE} height="2.4" rx="1.2"></rect>
      </g>

      ${bands.map(
        (band) =>
          svg`<rect
            class="layer ${band.index === view.selected ? "selected" : ""}"
            x=${wx}
            y=${bottom - wh * band.end}
            width=${ww}
            height=${wh * (band.end - band.start)}
            data-index=${band.index}
            @click=${(event: Event) => {
              event.stopPropagation();
              view.onLayer(band.index);
            }}
          ></rect>`,
      )}

      ${boundary !== null
        ? svg`<line class="comfort" x1=${wx} x2=${wx + ww} y1=${boundaryY} y2=${boundaryY}></line>
            <g class="comfort-label" data-lines=${labelLines.length}>
              <rect x=${labelRight - labelW} y=${labelY} width=${labelW} height=${labelH} rx="7.5"></rect>
              ${labelLines.map(
                (line, index) =>
                  svg`<text x=${labelRight - labelW / 2} y=${labelY + 11 + index * LABEL_LINE} text-anchor="middle">${line}</text>`,
              )}
            </g>`
        : nothing}
    </g>
    <rect x=${wx} y=${wy} width=${ww} height=${wh} rx=${wr} fill="none" stroke="#05070b" stroke-opacity="0.75" stroke-width="1.5"></rect>

    <!-- Seams of the caps. -->
    <path
      d="M${x + 1} ${y + radius * 0.92}h${WALL - 1}M${x + width - WALL} ${y + radius * 0.92}h${WALL - 1}M${x + 1} ${y + height - radius * 0.92}h${WALL - 1}M${x + width - WALL} ${y + height - radius * 0.92}h${WALL - 1}"
      stroke="#0b0e14"
      stroke-opacity="0.55"
      stroke-width="1.2"
    ></path>

    ${outletText ? pill(cx - pillSpread, pillY, outletText, topColor, "outlet") : nothing}
    ${inletText ? pill(cx + pillSpread, pillY, inletText, COLD, "inlet") : nothing}
    ${port(
      "outlet",
      t(view.lang, "outlet"),
      outletX,
      cx - pillSpread,
      outletWidth,
      y + height + 1,
      outletText ? pillY + PILL + 2 : pipeBottom + 2,
      view.onOutlet,
    )}
    ${port(
      "inlet",
      t(view.lang, "inlet"),
      inletX,
      cx + pillSpread,
      inletWidth,
      y + height + 1,
      inletText ? pillY + PILL + 2 : pipeBottom + 2,
      view.onInlet,
    )}

    ${selected
      ? svg`<g class="tip" pointer-events="none">
          <rect x=${cx - tipWidth / 2} y=${tipY} width=${tipWidth} height="22" rx="11"></rect>
          <text x=${cx} y=${tipY + 15} text-anchor="middle">${tip}</text>
        </g>`
      : nothing}
  </svg>`;
}
