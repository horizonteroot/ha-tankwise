/** The target temperature dial: geometry and drawing. */

import { svg, nothing, type TemplateResult } from "lit";

import { COLD, HEAT, temperatureColor } from "./colors";
import { clamp } from "./data";

export const DIAL_WIDTH = 150;
export const DIAL_HEIGHT = 140;
export const CENTER_X = 75;
export const CENTER_Y = 74;
export const RADIUS = 60;
const STROKE = 9;
/** The arc starts at the bottom left and sweeps 270° clockwise. */
const START = 135;
const SWEEP = 270;
const SEGMENTS = 30;
/** The filled arc starts at the colour of this temperature (°C). */
const COLDEST = 10;

export interface DialView {
  minimum: number;
  maximum: number;
  /** Mean temperature of the tank now. */
  current: number | null;
  target: number | null;
  /** The stretch from the current temperature to the target is being heated. */
  heating: boolean;
  /** The target is the user's (a boost, or one being set): amber knob ring. */
  manual: boolean;
}

function point(angle: number, radius = RADIUS): [number, number] {
  const radians = (angle * Math.PI) / 180;
  return [CENTER_X + radius * Math.cos(radians), CENTER_Y + radius * Math.sin(radians)];
}

function angleOf(view: { minimum: number; maximum: number }, value: number): number {
  const span = view.maximum - view.minimum || 1;
  return START + SWEEP * clamp((value - view.minimum) / span, 0, 1);
}

function arc(from: number, to: number): string {
  const [x1, y1] = point(from);
  const [x2, y2] = point(to);
  const large = to - from > 180 ? 1 : 0;
  return `M${x1.toFixed(2)} ${y1.toFixed(2)}A${RADIUS} ${RADIUS} 0 ${large} 1 ${x2.toFixed(2)} ${y2.toFixed(2)}`;
}

/**
 * Value under a pointer, in whole degrees; null when the pointer is not on
 * the ring (the centre is a button of its own). `x` and `y` are in the
 * coordinates of the drawing. While dragging, any distance counts.
 */
export function valueAt(
  view: { minimum: number; maximum: number },
  x: number,
  y: number,
  dragging: boolean,
): number | null {
  const dx = x - CENTER_X;
  const dy = y - CENTER_Y;
  const distance = Math.sqrt(dx * dx + dy * dy);
  if (!dragging && (distance < RADIUS - 17 || distance > RADIUS + 16)) return null;
  let relative = ((Math.atan2(dy, dx) * 180) / Math.PI - START + 720) % 360;
  // The opening at the bottom belongs to the nearest end.
  if (relative > SWEEP) relative = relative > SWEEP + (360 - SWEEP) / 2 ? 0 : SWEEP;
  const value = view.minimum + (relative / SWEEP) * (view.maximum - view.minimum);
  return clamp(Math.round(value), Math.ceil(view.minimum), Math.floor(view.maximum));
}

export function renderDial(view: DialView): TemplateResult {
  const { current, target } = view;
  const currentAngle = current === null ? START : angleOf(view, current);
  const targetAngle = target === null ? null : angleOf(view, target);
  const currentColor = current === null ? COLD : temperatureColor(current);
  const targetColor = target === null ? "#8b93a1" : temperatureColor(target);
  const knobColor = view.heating ? HEAT : view.manual ? "#f59e0b" : targetColor;

  // The filled arc, from blue to the colour of the current temperature.
  const pieces: TemplateResult[] = [];
  if (current !== null && currentAngle > START + 0.5) {
    const count = Math.max(2, Math.ceil((SEGMENTS * (currentAngle - START)) / SWEEP));
    const step = (currentAngle - START) / count;
    for (let index = 0; index < count; index++) {
      const from = START + index * step;
      // A small overlap hides the joints.
      const to = Math.min(from + step + 0.6, currentAngle);
      pieces.push(
        svg`<path d=${arc(from, to)} stroke=${temperatureColor(
          COLDEST + ((index + 0.5) / count) * (Math.max(current, COLDEST) - COLDEST),
        )}></path>`,
      );
    }
  }
  const [startX, startY] = point(START);
  const [endX, endY] = point(currentAngle);
  const ahead = targetAngle !== null && current !== null && targetAngle > currentAngle + 0.5;
  const [knobX, knobY] = targetAngle === null ? [0, 0] : point(targetAngle);

  return svg`
    <defs>
      <filter id="tw-dial-glow" x="-30%" y="-30%" width="160%" height="160%">
        <feGaussianBlur stdDeviation="3.2"></feGaussianBlur>
      </filter>
    </defs>
    <path class="track" d=${arc(START, START + SWEEP)} stroke-width=${STROKE}></path>
    ${ahead
      ? svg`${view.heating
            ? svg`<path class="ahead-glow" d=${arc(currentAngle, targetAngle as number)} stroke-width=${STROKE + 3} filter="url(#tw-dial-glow)"></path>`
            : nothing}
          <path class="ahead ${view.heating ? "hot" : ""}" d=${arc(currentAngle, targetAngle as number)} stroke-width=${STROKE}></path>`
      : nothing}
    <g class="filled" fill="none" stroke-width=${STROKE}>${pieces}</g>
    ${pieces.length
      ? svg`<circle cx=${startX} cy=${startY} r=${STROKE / 2} fill=${COLD}></circle>
          <circle cx=${endX} cy=${endY} r=${STROKE / 2} fill=${currentColor}></circle>`
      : nothing}
    ${targetAngle !== null
      ? svg`<circle class="knob-halo ${view.heating ? "hot" : ""}" cx=${knobX} cy=${knobY} r="13" fill=${knobColor}></circle>
          <circle class="knob" cx=${knobX} cy=${knobY} r="8.5" stroke=${knobColor}></circle>
          <circle cx=${knobX} cy=${knobY} r="3" fill=${knobColor}></circle>`
      : nothing}
  `;
}
