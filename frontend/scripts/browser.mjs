// A headless Chrome or Chromium driven through its DevTools protocol with the
// WebSocket of Node, and the demo server next to it. No dependencies. Shared
// by the smoke test and the screenshots.
import { spawn } from "node:child_process";
import { existsSync, mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

export const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

export async function until(action, what, timeout = 30000) {
  const deadline = Date.now() + timeout;
  for (;;) {
    try {
      const result = await action();
      if (result) return result;
    } catch {
      // Not there yet.
    }
    if (Date.now() > deadline) throw new Error(`Timed out waiting for ${what}`);
    await sleep(100);
  }
}

function findChrome() {
  const candidates = [
    process.env.CHROME_BIN,
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "/usr/bin/google-chrome",
    "/usr/bin/google-chrome-stable",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
  ].filter(Boolean);
  return candidates.find((path) => existsSync(path));
}

/** Start the demo server and the browser; `stop()` ends both. */
export async function start(port) {
  const chrome = findChrome();
  if (!chrome) {
    console.error("No Chrome or Chromium found: set CHROME_BIN.");
    process.exit(2);
  }
  const debugPort = port + 1;
  const debug = `http://127.0.0.1:${debugPort}`;
  const profile = mkdtempSync(join(tmpdir(), "tankwise-browser-"));
  const server = spawn(process.execPath, [fileURLToPath(new URL("../demo/serve.mjs", import.meta.url))], {
    env: { ...process.env, PORT: String(port) },
    stdio: "ignore",
  });
  const browser = spawn(
    chrome,
    [
      "--headless",
      "--disable-gpu",
      "--no-sandbox",
      "--hide-scrollbars",
      "--no-first-run",
      "--force-color-profile=srgb",
      "--remote-allow-origins=*",
      `--remote-debugging-port=${debugPort}`,
      `--user-data-dir=${profile}`,
      "about:blank",
    ],
    { stdio: "ignore" },
  );
  const stop = async () => {
    server.kill();
    browser.kill();
    await sleep(300);
    rmSync(profile, { recursive: true, force: true });
  };
  try {
    await until(() => fetch(`${debug}/json/version`).then((response) => response.ok), "the browser");
    await until(
      () => fetch(`http://127.0.0.1:${port}/frontend/demo/`).then((response) => response.ok),
      "the demo server",
    );
  } catch (error) {
    await stop();
    throw error;
  }
  const version = await fetch(`${debug}/json/version`).then((response) => response.json());

  /** Open the demo with a query in a new tab. */
  async function open(query, { width = 1000, height = 1400, scale = 1, mobile = false } = {}) {
    // Current browsers want PUT here; old ones only know GET.
    let response = await fetch(`${debug}/json/new?about:blank`, { method: "PUT" });
    if (!response.ok) response = await fetch(`${debug}/json/new?about:blank`);
    const target = await response.json();
    const socket = new WebSocket(target.webSocketDebuggerUrl);
    await new Promise((resolve, reject) => {
      socket.addEventListener("open", resolve, { once: true });
      socket.addEventListener("error", () => reject(new Error("DevTools socket failed")), { once: true });
    });
    const pending = new Map();
    const log = [];
    let next = 0;
    socket.addEventListener("message", (event) => {
      const message = JSON.parse(event.data);
      if (message.id && pending.has(message.id)) {
        pending.get(message.id)(message);
        pending.delete(message.id);
      } else if (message.method === "Runtime.exceptionThrown") {
        const details = message.params.exceptionDetails;
        log.push(`${details.text} ${(details.exception && details.exception.description) || ""}`.trim());
      } else if (message.method === "Runtime.consoleAPICalled" && message.params.type === "error") {
        log.push(message.params.args.map((item) => item.description || item.value).join(" "));
      }
    });
    const send = (method, params = {}) =>
      new Promise((resolve, reject) => {
        const id = ++next;
        const timer = setTimeout(() => reject(new Error(`${method} got no answer`)), 15000);
        pending.set(id, (message) => {
          clearTimeout(timer);
          if (message.error) reject(new Error(`${method}: ${message.error.message}`));
          else resolve(message.result);
        });
        socket.send(JSON.stringify({ id, method, params }));
      });
    /** Value of an expression in the page (written for old browsers too). */
    const evaluate = async (expression) => {
      const result = await send("Runtime.evaluate", { expression, returnByValue: true, awaitPromise: true });
      if (result.exceptionDetails) {
        const details = result.exceptionDetails;
        throw new Error(`${details.text} ${(details.exception && details.exception.description) || ""}\n  in: ${expression}`);
      }
      return result.result.value;
    };
    const mouse = (type, x, y, buttons = 1) =>
      send("Input.dispatchMouseEvent", {
        type,
        x,
        y,
        button: type === "mouseMoved" && !buttons ? "none" : "left",
        buttons: type === "mouseReleased" ? 0 : buttons,
        clickCount: type === "mouseMoved" ? 0 : 1,
      });
    const tab = {
      send,
      evaluate,
      log,
      async close() {
        socket.close();
        await fetch(`${debug}/json/close/${target.id}`).catch(() => undefined);
      },
      async click(x, y) {
        await mouse("mousePressed", x, y);
        await mouse("mouseReleased", x, y);
      },
      /** Press at the first point, move through the others and release at the last. */
      async drag(points) {
        await mouse("mouseMoved", points[0][0], points[0][1], 0);
        await mouse("mousePressed", points[0][0], points[0][1]);
        for (const [x, y] of points.slice(1)) await mouse("mouseMoved", x, y);
        const last = points[points.length - 1];
        await mouse("mouseReleased", last[0], last[1]);
      },
      async key(key, code, keyCode) {
        const event = { key, code, windowsVirtualKeyCode: keyCode, nativeVirtualKeyCode: keyCode };
        await send("Input.dispatchKeyEvent", { type: "rawKeyDown", ...event });
        await send("Input.dispatchKeyEvent", { type: "keyUp", ...event });
      },
      async screenshot(clip, pixelRatio = 2) {
        const result = await send("Page.captureScreenshot", {
          format: "png",
          clip: { ...clip, scale: pixelRatio },
          captureBeyondViewport: true,
        });
        return Buffer.from(result.data, "base64");
      },
    };
    await send("Emulation.setDeviceMetricsOverride", { width, height, deviceScaleFactor: scale, mobile });
    await send("Runtime.enable");
    await send("Page.enable");
    await send("Page.navigate", { url: `http://127.0.0.1:${port}/frontend/demo/?${query}` });
    try {
      await until(() => evaluate("window.__ready === true"), `the demo page (${query})`);
      // Let the card fetch its config and draw.
      await until(
        () =>
          evaluate(
            "(window.__errors.length > 0) || Array.prototype.every.call(window.__cards || [], function (card) { return card.shadowRoot && card.shadowRoot.children.length > 0 && !/Loading/.test(card.shadowRoot.textContent); })",
          ),
        `the card (${query})`,
      );
      await sleep(150);
    } catch (error) {
      await tab.close();
      throw new Error(`${error.message}\n  browser console: ${JSON.stringify(log)}`);
    }
    return tab;
  }

  return { open, stop, version, chrome };
}
