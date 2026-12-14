// Screenshots of the card for the README: four moments of a water heater, in
// the dark style, in the light theme of Home Assistant and on a phone.
//
// Usage: npm run build && node scripts/screenshots.mjs [directory]
//        CHROME_BIN=/path/to/chrome node scripts/screenshots.mjs
import { mkdirSync, writeFileSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

import { sleep, start } from "./browser.mjs";

const PORT = Number(process.env.PORT || 8147);
const output = process.argv[2] || fileURLToPath(new URL("../../images/card/", import.meta.url));
const CASES = ["hot", "tepid", "solar", "boost"];
const only = process.env.ONLY ? process.env.ONLY.split(",") : null;
const VARIANTS = {
  dark: { query: "theme=glass&mode=dark&width=440&pad=20", viewport: { width: 480, height: 900 } },
  light: { query: "theme=auto&mode=light&width=440&pad=20", viewport: { width: 480, height: 900 } },
  mobile: {
    query: "theme=glass&mode=dark&width=fill&pad=8",
    viewport: { width: 360, height: 800, mobile: true },
  },
};
const MEASURE =
  "(function () { var box = document.getElementById('stage').getBoundingClientRect(); return { width: document.documentElement.clientWidth, height: Math.ceil(box.bottom + box.top) }; })()";

mkdirSync(output, { recursive: true });
const browser = await start(PORT);
let failed = false;
try {
  for (const name of CASES) {
    for (const [variant, { query, viewport }] of Object.entries(VARIANTS)) {
      if (only && !only.includes(`${name}-${variant}`) && !only.includes(name) && !only.includes(variant)) continue;
      // The sheen is stopped so that every run gives the same picture.
      const tab = await browser.open(`case=${name}&lang=es&animations=0&${query}`, viewport);
      try {
        await sleep(400);
        const size = await tab.evaluate(MEASURE);
        const image = await tab.screenshot({ x: 0, y: 0, width: size.width, height: size.height });
        const file = join(output, `card-${name}-${variant}.png`);
        writeFileSync(file, image);
        console.log(`${file}  ${size.width}x${size.height}`);
        if (tab.log.length) console.log(`  console: ${JSON.stringify(tab.log)}`);
      } finally {
        await tab.close();
      }
    }
  }
} catch (error) {
  console.error(error.message || error);
  failed = true;
} finally {
  await browser.stop();
}
process.exit(failed ? 1 : 0);
