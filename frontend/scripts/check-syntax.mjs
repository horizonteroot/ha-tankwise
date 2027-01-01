// Fails when a file is not valid ES2019: the bundle must parse on the old
// WebViews of wall tablets (Chromium 80 and later).
// Usage: node scripts/check-syntax.mjs [file...]
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { parse } from "acorn";

const ECMA_VERSION = 2019;
const root = new URL("..", import.meta.url);
const defaults = [
  "../custom_components/tankwise_heater/frontend/tankwise-card.js",
  "demo/mock.js",
];
const files = process.argv.slice(2).length
  ? process.argv.slice(2)
  : defaults.map((file) => fileURLToPath(new URL(file, root)));

let failed = false;
for (const file of files) {
  const code = readFileSync(file, "utf8");
  try {
    parse(code, { ecmaVersion: ECMA_VERSION, sourceType: "module" });
    console.log(`ok    ES${ECMA_VERSION}  ${file}`);
  } catch (error) {
    failed = true;
    const at = typeof error.pos === "number" ? code.slice(Math.max(error.pos - 40, 0), error.pos + 40) : "";
    console.error(`FAIL  ES${ECMA_VERSION}  ${file}\n      ${error.message}\n      …${at}…`);
  }
}
process.exit(failed ? 1 : 0);
