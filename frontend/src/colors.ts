/** Colour of the water by temperature. */

const SCALE: Array<[temperature: number, red: number, green: number, blue: number]> = [
  [10, 0x25, 0x63, 0xeb],
  [24, 0x06, 0xb6, 0xd4],
  [38, 0x14, 0xb8, 0xa6],
  [46, 0xf5, 0x9e, 0x0b],
  [56, 0xf9, 0x73, 0x16],
  [66, 0xef, 0x44, 0x44],
  [75, 0xbe, 0x12, 0x3c],
];

const hex = (value: number): string => Math.round(value).toString(16).padStart(2, "0");

/** Colour of water at a temperature (°C), interpolated along the scale. */
export function temperatureColor(temperature: number): string {
  const first = SCALE[0];
  const last = SCALE[SCALE.length - 1];
  if (!(temperature > first[0])) return `#${hex(first[1])}${hex(first[2])}${hex(first[3])}`;
  if (temperature >= last[0]) return `#${hex(last[1])}${hex(last[2])}${hex(last[3])}`;
  for (let i = 1; i < SCALE.length; i++) {
    const high = SCALE[i];
    if (temperature <= high[0]) {
      const low = SCALE[i - 1];
      const share = (temperature - low[0]) / (high[0] - low[0]);
      return `#${hex(low[1] + (high[1] - low[1]) * share)}${hex(
        low[2] + (high[2] - low[2]) * share,
      )}${hex(low[3] + (high[3] - low[3]) * share)}`;
    }
  }
  return "#be123c";
}

export const COLD = "#2563eb";
export const HEAT = "#ef4444";
export const AMBER = "#f59e0b";
