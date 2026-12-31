// Smoke test of the card in a real browser.
//
// Serves the repository, loads the demo page in a headless Chrome or Chromium
// and checks what the card draws and what it asks Home Assistant to do: the
// tank by layers and its connections, the rows, the languages, the editor and the target dial
// (drag, keyboard, countdown, cancelling and the boost services). The mouse
// and the keyboard are the browser's own, sent through its DevTools protocol.
//
// Usage: node scripts/smoke.mjs            (looks for an installed Chrome)
//        CHROME_BIN=/path/to/chrome node scripts/smoke.mjs
import { sleep, start, until } from "./browser.mjs";

const PORT = Number(process.env.PORT || 8137);
/** Countdown of the dial in the tests, in ms (3000 in the card). */
const COUNTDOWN = 900;

const failures = [];
function check(name, condition, detail) {
  if (condition) console.log(`  ok    ${name}`);
  else {
    console.log(`  FAIL  ${name}${detail === undefined ? "" : `: ${JSON.stringify(detail)}`}`);
    failures.push(name);
  }
}

// Helpers the page gets; plain old JavaScript, for old browsers too.
const PRELUDE = `(function () {
  var root = function () { return window.__cards[0].shadowRoot; };
  window.T = {
    root: root,
    one: function (selector) { return root().querySelector(selector); },
    count: function (selector) { return root().querySelectorAll(selector).length; },
    text: function (selector) {
      var node = root().querySelector(selector);
      return node ? node.textContent.replace(/\\s+/g, " ").trim() : null;
    },
    texts: function (selector) {
      return Array.prototype.map.call(root().querySelectorAll(selector), function (node) {
        return node.textContent.replace(/\\s+/g, " ").trim();
      });
    },
    attr: function (selector, name) {
      var node = root().querySelector(selector);
      return node ? node.getAttribute(name) : null;
    },
    box: function (selector) {
      var node = root().querySelector(selector);
      if (!node) return null;
      var box = node.getBoundingClientRect();
      return { x: box.left, y: box.top, width: box.width, height: box.height };
    },
    // The label of the comfort line: its text, and whether it is inside the
    // window of the tank (also inside its round corners), right of the dip
    // tube of the outlet, with every line of text inside its box.
    comfortLabel: function () {
      var rect = root().querySelector(".tank .comfort-label rect");
      var texts = root().querySelectorAll(".tank .comfort-label text");
      var win = root().querySelector(".tank .window");
      var dip = root().querySelector(".tank .inner .dip");
      if (!rect || !texts.length || !win || !dip) return { ok: false, missing: true };
      var l = rect.getBoundingClientRect(), w = win.getBoundingClientRect(), d = dip.getBoundingClientRect();
      var scale = (w.right - w.left) / Number(win.getAttribute("width"));
      var r = Number(win.getAttribute("rx")) * scale;
      // Width of the window at a height, round corners included.
      var inset = function (y) {
        var edge = Math.min(y - w.top, w.bottom - y);
        if (edge >= r) return 0;
        if (edge < 0) return Infinity;
        return r - Math.sqrt(r * r - (r - edge) * (r - edge));
      };
      var inside = l.top >= w.top && l.bottom <= w.bottom && l.left > d.right &&
        l.right <= w.right - inset(l.top) + 0.5 && l.right <= w.right - inset(l.bottom) + 0.5;
      var fits = true, parts = [];
      Array.prototype.forEach.call(texts, function (node) {
        var b = node.getBoundingClientRect();
        parts.push(node.textContent.replace(/\\s+/g, " ").trim());
        if (b.left < l.left + 2 || b.right > l.right - 2 || b.top < l.top - 0.5 || b.bottom > l.bottom + 0.5) fits = false;
      });
      return {
        ok: inside && fits, inside: inside, fits: fits, text: parts.join(" "), lines: texts.length,
        fontSize: parseFloat(getComputedStyle(texts[0]).fontSize),
        box: [l.left, l.top, l.right, l.bottom], window: [w.left, w.top, w.right, w.bottom], dip: d.right,
        textWidth: texts[0].getBoundingClientRect().width
      };
    },
    // Boxes of the connections of the tank, and whether they are where a
    // vertical water heater has them: both under the tank, the outlet on the
    // left, the inlet on the right, nothing overlapping.
    ports: function () {
      var box = function (selector) {
        var node = root().querySelector(selector);
        if (!node) return null;
        var b = node.getBoundingClientRect();
        return { left: b.left, right: b.right, top: b.top, bottom: b.bottom };
      };
      var apart = function (a, b) {
        return a.right <= b.left || b.right <= a.left || a.bottom <= b.top || b.bottom <= a.top;
      };
      var p = {
        shell: box(".tank .shell"), shadow: box(".tank .shadow"), svg: box("svg.tank"),
        outletPipe: box(".tank .pipe.outlet"), inletPipe: box(".tank .pipe.inlet"),
        outletPill: box(".tank .pill.outlet rect"), inletPill: box(".tank .pill.inlet rect"),
        dip: box(".tank .inner .dip"), stub: box(".tank .inner .stub"),
        baffle: box(".tank .inner .baffle"), coil: box(".tank .coil"), water: box(".tank .window")
      };
      for (var key in p) if (!p[key]) return { missing: key };
      var middle = (p.shell.left + p.shell.right) / 2;
      // Half the stroke of the element, in pixels.
      var stroke = 2 * (p.svg.right - p.svg.left) / 172;
      return {
        nothingOnTop: p.outletPipe.top > p.shell.top + 20 && p.inletPipe.top > p.shell.top + 20 &&
          root().querySelectorAll(".tank .pipe").length === 2,
        outletLeft: p.outletPipe.right < middle && p.outletPill.right < p.inletPill.left &&
          (p.outletPill.left + p.outletPill.right) / 2 < middle,
        inletRight: p.inletPipe.left > middle && (p.inletPill.left + p.inletPill.right) / 2 > middle,
        below: p.outletPipe.bottom > p.shell.bottom + 4 && p.inletPipe.bottom > p.shell.bottom + 4 &&
          p.outletPill.top >= p.shell.bottom && p.inletPill.top >= p.shell.bottom &&
          Math.abs(p.outletPill.top - p.inletPill.top) < 0.5,
        pillsApart: p.inletPill.left - p.outletPill.right >= 3,
        clearOfShadow: apart(p.outletPill, p.shadow) && apart(p.inletPill, p.shadow),
        underTheirPipes: p.outletPill.top >= p.outletPipe.bottom && p.inletPill.top >= p.inletPipe.bottom,
        inside: p.outletPill.left >= p.svg.left && p.inletPill.right <= p.svg.right &&
          p.outletPill.bottom <= p.svg.bottom + 0.5 && p.inletPill.bottom <= p.svg.bottom + 0.5,
        dipToTheTop: p.dip.right < middle && p.dip.top - p.water.top < 0.12 * (p.water.bottom - p.water.top),
        shortInlet: p.stub.left > middle && p.water.bottom - p.baffle.top < 0.2 * (p.water.bottom - p.water.top),
        coilBetween: p.coil.left - stroke > p.dip.right && p.coil.right + stroke < p.baffle.left &&
          p.coil.right + stroke < p.stub.left
      };
    },
    calls: function () {
      return window.__calls.map(function (call) {
        return call.domain + "." + call.service + ":" + call.data.entity_id +
          (call.data.value === undefined ? "" : "=" + call.data.value);
      });
    }
  };
  return true;
})()`;

let browser;
async function open(query, viewport) {
  const tab = await browser.open(/(^|&)lang=/.test(query) ? query : `lang=en&${query}`, viewport);
  await tab.evaluate(PRELUDE);
  tab.clean = async () => {
    const errors = await tab.evaluate("window.__errors");
    const noise = /ResizeObserver loop/;
    return [...errors, ...tab.log].filter((error) => !noise.test(error));
  };
  tab.now = () => tab.evaluate("Number(T.attr('.dial-ring', 'aria-valuenow'))");
  /** Point of the ring of the dial for a temperature, in page coordinates. */
  tab.ringPoint = async (value, minimum = 30, maximum = 72) => {
    const box = await tab.evaluate("T.box('.dial-ring svg')");
    const angle = ((135 + (270 * (value - minimum)) / (maximum - minimum)) * Math.PI) / 180;
    return [
      box.x + ((75 + 60 * Math.cos(angle)) / 150) * box.width,
      box.y + ((74 + 60 * Math.sin(angle)) / 140) * box.height,
    ];
  };
  tab.centreOf = async (selector) => {
    const box = await tab.evaluate(`T.box(${JSON.stringify(selector)})`);
    return [box.x + box.width / 2, box.y + box.height / 2];
  };
  tab.clickOn = async (selector) => {
    const [x, y] = await tab.centreOf(selector);
    await tab.click(x, y);
    await sleep(80);
  };
  /** Checks the connections of the tank; `name` says which drawing it is. */
  tab.checkPorts = async (name) => {
    const ports = await tab.evaluate("T.ports()");
    const wrong = Object.keys(ports).filter((key) => ports[key] !== true);
    check(`${name}: outlet on the left, inlet on the right, both under the tank, nothing overlapping`, wrong.length === 0, ports);
  };
  tab.focusDial = () => tab.evaluate("T.one('.dial-ring').focus(), true");
  tab.arrow = async (direction) => {
    const codes = { Up: 38, Down: 40, Left: 37, Right: 39 };
    await tab.key(`Arrow${direction}`, `Arrow${direction}`, codes[direction]);
    await sleep(60);
  };
  return tab;
}

async function run(name, query, body, viewport) {
  console.log(name);
  const tab = await open(query, viewport);
  try {
    await body(tab);
    const errors = await tab.clean();
    check("no errors", errors.length === 0, errors);
  } catch (error) {
    check(`ran to the end`, false, String(error.message || error));
  } finally {
    await tab.close();
  }
}

async function main() {
  console.log(`Browser: ${browser.version.Browser} (${browser.chrome})`);

  await run("Hot at rest, regulator", "case=hot", async (tab) => {
    const defined = await tab.evaluate(
      "['tankwise-card', 'tankwise-card-editor'].filter(function (name) { return !!customElements.get(name); }).length",
    );
    check("the card and its editor are defined", defined === 2, defined);
    const picker = await tab.evaluate(
      "(window.customCards || []).filter(function (card) { return card.type === 'tankwise-card'; }).length",
    );
    check("listed in the card picker", picker === 1, picker);
    check("drawn in an ha-card", (await tab.evaluate("T.count('ha-card')")) === 1 && !(await tab.evaluate("T.one('.message')")));
    check("title and mode", (await tab.evaluate("T.text('.title')")) === "Water heater" && (await tab.evaluate("T.text('.mode')")) === "Auto");
    check("ten layers for 100 L", (await tab.evaluate("T.attr('svg.tank', 'data-layers')")) === "10" && (await tab.evaluate("T.count('.tank .layer')")) === 10);
    check("everything above comfort: no line", (await tab.evaluate("T.count('.tank .comfort')")) === 0 && (await tab.evaluate("T.count('.tank .hatch')")) === 0);
    check("outlet and inlet pills", (await tab.evaluate("T.text('.tank .pill.outlet')")) === "62.2°" && (await tab.evaluate("T.text('.tank .pill.inlet')")) === "12.1°");
    await tab.checkPorts("hot");
    check("element off", (await tab.evaluate("T.count('.tank .element.off')")) === 1 && (await tab.evaluate("T.count('.tank .bubble')")) === 0);
    const figure = await tab.evaluate("T.text('.liters .figure')");
    check("147 shower litres at 40 °C", figure === "147L" || figure === "147 L", figure);
    check("caption", (await tab.evaluate("T.text('.liters .caption')")) === "of shower at 40 °C");
    check("charge, mean and useful share", (await tab.evaluate("T.text('.charge b')")) === "90 %" && (await tab.evaluate("T.text('.tile.mean .v')")) === "60.4 °C" && (await tab.evaluate("T.text('.tile.useful .v')")) === "100 %", await tab.evaluate("T.texts('.tile .v')"));
    check("dial: target 65°, now 60.4°, idle", (await tab.evaluate("T.text('.dial-centre .big')")) === "65°" && (await tab.evaluate("T.text('.dial-centre .now')")) === "now 60.4°" && (await tab.evaluate("T.text('.owner')")) === "TankWise · idle", await tab.evaluate("T.texts('.dial-centre span, .owner')"));
    check("dial is a slider from 30 to 72", (await tab.evaluate("T.attr('.dial-ring', 'role')")) === "slider" && (await tab.evaluate("T.attr('.dial-ring', 'aria-valuemin')")) === "30" && (await tab.evaluate("T.attr('.dial-ring', 'aria-valuemax')")) === "72" && (await tab.now()) === 65 && (await tab.evaluate("T.attr('.dial-ring', 'aria-valuetext')")) === "65 °C");
    check("not heating: the stretch to the target is grey", (await tab.evaluate("T.count('.dial .ahead')")) === 1 && (await tab.evaluate("T.count('.dial .ahead.hot')")) === 0);
    check("next appointment covered", (await tab.evaluate("T.text('.row.appointment .first')")) === "Evening · 19:00 · 100 L" && (await tab.evaluate("T.text('.row.appointment .second')")) === "Predicted 59.6 °C · needed 52.0 °C" && (await tab.evaluate("T.text('.row.appointment .pill')")) === "Covered", await tab.evaluate("T.texts('.row.appointment span')"));
    check("next heating from the sun", /^11:30 · 1 h 42 min · 0\.6 kWh$/.test(await tab.evaluate("T.text('.row.heating .first')")) && /Solar surplus/.test(await tab.evaluate("T.text('.row.heating .second')")) && (await tab.evaluate("T.count('.row.heating .icon.yellow')")) === 1, await tab.evaluate("T.texts('.row.heating span')"));
    check("regulator in automatic at 0 %", (await tab.evaluate("T.text('.row.actuator .first')")) === "Diverter · Automatic" && (await tab.evaluate("T.text('.row.actuator .percent')")) === "0 %");
    check("footer", (await tab.evaluate("T.text('.footer .cost')")) === "Today0.42 €" || (await tab.evaluate("T.text('.footer .cost')")) === "Today 0.42 €", await tab.evaluate("T.text('.footer .cost')"));
    check("no shortages, not highlighted", (await tab.evaluate("T.text('.footer .shortages')")) === "No water shortages · 7 days" && (await tab.evaluate("T.count('.footer .shortages.some')")) === 0);

    await tab.clickOn(".row.appointment");
    await tab.clickOn(".footer .cost");
    await tab.clickOn(".row.actuator");
    const opened = await tab.evaluate("window.__events.map(function (event) { return event.entityId; })");
    check("blocks open the more-info of their entity", opened.join() === "sensor.tankwise_plan,sensor.tankwise_cost_today,switch.diverter_manual_mode", opened);

    const [x, y] = await tab.centreOf(".tank .layer[data-index='9']");
    await tab.click(x, y);
    await sleep(120);
    check("tapping a layer shows its temperature and litres", (await tab.evaluate("T.text('.tank .tip')")) === "62.0 °C · 10 L", await tab.evaluate("T.text('.tank .tip')"));

    // The connections open their own entities: the pill and the pipe of each.
    await tab.evaluate("window.__events.length = 0, true");
    for (const selector of [".tank .pill.outlet rect", ".tank .pipe.outlet", ".tank .pill.inlet rect", ".tank .pipe.inlet"]) {
      const box = await tab.evaluate(`T.box(${JSON.stringify(selector)})`);
      // The lower end of the pipe: the rest is behind the tank.
      await tab.click(box.x + box.width / 2, box.y + box.height - 3);
      await sleep(80);
    }
    const ports = await tab.evaluate("window.__events.map(function (event) { return event.entityId; })");
    check("outlet and inlet open the outlet and the mains water temperatures", ports.join() === "sensor.tankwise_outlet_temperature,sensor.tankwise_outlet_temperature,sensor.tankwise_mains_water_temperature,sensor.tankwise_mains_water_temperature", ports);
    check("the dial fills its column", (await tab.evaluate("T.box('.dial-ring svg').width")) === 195, await tab.evaluate("T.box('.dial-ring svg')"));
  });

  await run("Tank proportions follow the volume", "case=hot&volume=50", async (tab) => {
    check("five layers for 50 L", (await tab.evaluate("T.attr('svg.tank', 'data-layers')")) === "5");
    await tab.checkPorts("50 L");
    const squat = Number(await tab.evaluate("T.attr('svg.tank', 'data-ratio')"));
    const other = await open("case=hot&volume=150");
    try {
      check("fifteen layers for 150 L", (await other.evaluate("T.attr('svg.tank', 'data-layers')")) === "15");
      const ports = await other.evaluate("T.ports()");
      check("150 L: the same connections", Object.keys(ports).every((key) => ports[key] === true), ports);
      const slender = Number(await other.evaluate("T.attr('svg.tank', 'data-ratio')"));
      check("50 L is squatter than 150 L", squat < 1.6 && slender > 2.3, [squat, slender]);
    } finally {
      await other.close();
    }
  });

  await run("Tepid and stratified, on/off switch", "case=tepid", async (tab) => {
    check("comfort line with its label", (await tab.evaluate("T.count('.tank .comfort')")) === 1 && (await tab.evaluate("T.texts('.tank .comfort-label text').join(' ')")) === "Comfort 38 °C" && (await tab.evaluate("T.count('.tank .hatch')")) === 1);
    await tab.checkPorts("tepid");
    const label = await tab.evaluate("T.comfortLabel()");
    check("the label of the comfort line is inside the tank, clear of the dip tube", label.ok === true, label);
    const line = Number(await tab.evaluate("T.attr('.tank .comfort', 'y1')"));
    const water = await tab.evaluate("[Number(T.attr('.tank .water', 'y')), Number(T.attr('.tank .water', 'height'))]");
    const height = 1 - (line - water[0]) / water[1];
    check("the line is at the height of the frontier", Math.abs(height - 0.733) < 0.01, height);
    check("37 litres, 27 % useful", /^37 ?L$/.test(await tab.evaluate("T.text('.liters .figure')")) && (await tab.evaluate("T.text('.tile.useful .v')")) === "27 %");
    check("target scheduled at 04:10", (await tab.evaluate("T.text('.dial-centre .big')")) === "42°" && (await tab.evaluate("T.text('.owner')")) === "Plan target · 04:10–04:55", await tab.evaluate("T.text('.owner')"));
    check("morning appointment", (await tab.evaluate("T.text('.row.appointment .first')")) === "Morning · 05:00 · 55 L");
    check("grid heating: time, duration, energy and origin", (await tab.evaluate("T.text('.row.heating .first')")) === "04:10 · 45 min · 1.2 kWh" && (await tab.evaluate("T.text('.row.heating .second')")) === "Next heating · Off-peak grid" && (await tab.evaluate("T.count('.row.heating .icon.blue')")) === 1, await tab.evaluate("T.texts('.row.heating span')"));
    check("switch row: off", (await tab.evaluate("T.text('.row.actuator.switch .first')")) === "Water heater switch" && (await tab.evaluate("T.text('.row.actuator.switch .pill')")) === "Off" && (await tab.evaluate("T.count('.row.actuator.regulator')")) === 0);
    check("one shortage, highlighted", (await tab.evaluate("T.text('.footer .shortages.some')")) === "1 water shortage · 7 days");
  });

  // The label says what the line is, in both languages, in squat and slender
  // tanks and with the line next to either cap.
  for (const lang of ["en", "es"]) {
    const word = lang === "es" ? "Confort" : "Comfort";
    for (const volume of [50, 100, 200]) {
      for (const boundary of [null, 0.97, 0.03]) {
        const where = boundary === null ? "" : `&boundary=${boundary}`;
        await run(`Comfort label: ${lang}, ${volume} L${boundary === null ? "" : `, line at ${boundary}`}`, `case=tepid&lang=${lang}&volume=${volume}${where}`, async (tab) => {
          const label = await tab.evaluate("T.comfortLabel()");
          check("it names the line", label.text === `${word} 38 °C`, label.text);
          check("inside the tank, clear of the dip tube and of the corners, the text inside it", label.ok === true, label);
          check("legible", label.fontSize >= 9.5, label.fontSize);
          check(volume === 50 ? "one line in a squat tank" : "one or two lines", volume === 50 ? label.lines === 1 : label.lines <= 2, label.lines);
        });
      }
    }
  }

  await run("Uniform profiles and no actuator", "case=tepid&uniform=1&actuator=none&risk=1", async (tab) => {
    check("everything below comfort: no line", (await tab.evaluate("T.count('.tank .comfort')")) === 0 && (await tab.evaluate("T.count('.tank .layer')")) === 10);
    check("no actuator: the row is not there", (await tab.evaluate("T.count('.row.actuator')")) === 0 && (await tab.evaluate("T.count('.row')")) === 2);
    check("plan at risk", (await tab.evaluate("T.text('.row.appointment .pill.red')")) === "At risk");
  });

  await run("Tank probe lost", "case=hot&probe=lost", async (tab) => {
    check("no probe: said in the header, next to the mode", (await tab.evaluate("T.text('.pill.probe.amber')")) === "No probe" && (await tab.evaluate("T.text('.mode')")) === "Auto");
    check("no estimate shown as data", (await tab.evaluate("T.count('.tank .layer')")) === 0 && !/\d/.test(await tab.evaluate("T.text('.liters .figure')")), await tab.evaluate("T.text('.liters .figure')"));
  });

  await run("Tank probe lost, the backup heats", "case=hot&probe=backup&lang=es", async (tab) => {
    check("no probe: heating with the backup", (await tab.evaluate("T.text('.pill.probe.orange')")) === "Sin sonda: calentando con respaldo");
  });

  await run("Tank probe working", "case=hot", async (tab) => {
    check("no pill of the probe", (await tab.evaluate("T.count('.pill.probe')")) === 0);
  });

  await run("Sections switched off, compact", "case=hot&dial=0&actuator=0&footer=0&appointment=0&heating=0&size=compact", async (tab) => {
    check("nothing but the tank and the figures", (await tab.evaluate("T.count('.dial')")) === 0 && (await tab.evaluate("T.count('.row')")) === 0 && (await tab.evaluate("T.count('.footer')")) === 0 && (await tab.evaluate("T.count('svg.tank')")) === 1);
    check("compact", await tab.evaluate("window.__cards[0].classList.contains('tw-compact') && getComputedStyle(T.one('.tiles')).display === 'none'"));
    await tab.checkPorts("compact");
  });

  for (const name of ["hot", "tepid", "solar", "boost"]) {
    await run(`Compact: ${name}`, `case=${name}&size=compact`, async (tab) => {
      await tab.checkPorts(`compact ${name}`);
      check("the compact dial keeps its size", (await tab.evaluate("T.box('.dial-ring svg').width")) === 150);
    });
    await run(`Compact on a phone: ${name}`, `case=${name}&size=compact&width=fill&pad=8`, async (tab) => {
      await tab.checkPorts(`compact, 360 px, ${name}`);
    }, { width: 360, height: 800, mobile: true });
  }

  await run("Heating with surplus", "case=solar", async (tab) => {
    await tab.checkPorts("solar");
    check("element glowing with bubbles", (await tab.evaluate("T.count('svg.tank.heating .element.on .coil-glow')")) === 1 && (await tab.evaluate("T.count('.tank .bubble')")) > 3);
    check("dial: red stretch to 64.7°, heating", (await tab.evaluate("T.count('.dial .ahead.hot')")) === 1 && (await tab.evaluate("T.count('.dial .ahead-glow')")) === 1 && (await tab.evaluate("T.text('.dial-centre .big')")) === "64.7°" && (await tab.evaluate("T.text('.owner.hot')")) === "TankWise · heating");
    check("heating now with the sun", (await tab.evaluate("T.text('.row.heating .first')")) === "Heating now · 1110 W" && (await tab.evaluate("T.text('.row.heating .second')")) === "Solar surplus · until 15:20" && (await tab.evaluate("T.count('.row.heating .icon.yellow')")) === 1, await tab.evaluate("T.texts('.row.heating span')"));
    check("regulator in automatic at 72 %", (await tab.evaluate("T.text('.row.actuator .first')")) === "Diverter · Automatic" && (await tab.evaluate("T.text('.row.actuator .percent')")) === "72 %" && (await tab.evaluate("T.one('.row.actuator .bar i').style.width")) === "72%");
  });

  await run("No motion", "case=solar&animations=0", async (tab) => {
    check("animations off", await tab.evaluate("window.__cards[0].classList.contains('tw-still') && getComputedStyle(T.one('.tank .sheen')).display === 'none' && getComputedStyle(T.one('.tank .coil-glow')).animationName === 'none'"));
  });

  await run("Languages", "case=boost&lang=es", async (tab) => {
    await tab.checkPorts("boost");
    check("Spanish from the profile", (await tab.evaluate("T.text('.title')")) === "Termo" && (await tab.evaluate("T.text('.owner')")) === "Boost manual" && (await tab.evaluate("T.text('.row.heating .first')")) === "Boost hasta 60 °C" && (await tab.evaluate("T.text('.row.heating .second')")) === "quedan ~55 min · 1.540 W" && (await tab.evaluate("T.text('.dial-centre .cap')")) === "Boost" && (await tab.evaluate("T.text('.boost-toggle')")) === "Cancelar boost" && (await tab.evaluate("T.text('.row.actuator .first')")) === "Derivador · Manual" && (await tab.evaluate("T.text('.liters .caption')")) === "de ducha a 40 °C" && (await tab.evaluate("T.text('.tile.mean .v')")) === "44,8 °C", await tab.evaluate("T.texts('.row .first, .row .second, .owner')"));
    let other = await open("case=tepid&lang=fr&server=es");
    try {
      check("falls back to the server", (await other.evaluate("T.text('.row.actuator .pill')")) === "Apagado" && (await other.evaluate("T.text('.owner')")) === "Objetivo del plan · 04:10–04:55");
    } finally {
      await other.close();
    }
    other = await open("case=hot&lang=fr&server=de");
    try {
      check("and then to English", (await other.evaluate("T.text('.title')")) === "Water heater");
    } finally {
      await other.close();
    }
    other = await open("case=hot&lang=es&language=en&tankmode=shadow");
    try {
      check("the option wins over the profile", (await other.evaluate("T.text('.title')")) === "Water heater" && (await other.evaluate("T.text('.mode')")) === "Shadow" && (await other.evaluate("T.count('.mode.teal')")) === 0, await other.evaluate("T.text('.mode')"));
    } finally {
      await other.close();
    }
  });

  await run("No profile and a failure while drawing", "case=hot&profile=none", async (tab) => {
    check("an empty tank, not an error", (await tab.evaluate("T.count('.tank .layer')")) === 0 && (await tab.evaluate("T.text('.tank .empty')")) === "No data" && !(await tab.evaluate("T.one('.message')")));
    const other = await browser.open("lang=en&case=hot&fail=1");
    try {
      await other.evaluate(PRELUDE);
      check("an error message inside the card, not an empty space", (await other.evaluate("T.count('ha-card')")) === 1 && /TankWise could not draw this card/.test(await other.evaluate("T.text('.message')")), await other.evaluate("T.text('.message')"));
    } finally {
      await other.close();
    }
  });

  await run("Phone, 360 px", "case=tepid&width=fill&pad=8", async (tab) => {
    const fits = await tab.evaluate(
      "(function () { var card = T.one('ha-card'); var box = card.getBoundingClientRect(); var inside = Array.prototype.every.call(T.root().querySelectorAll('.main > *, .row, .dial-box, .footer'), function (node) { var b = node.getBoundingClientRect(); return b.left >= box.left - 0.5 && b.right <= box.right + 0.5; }); return { width: box.width, page: document.documentElement.scrollWidth, inside: inside, narrow: window.__cards[0].classList.contains('tw-narrow') }; })()",
    );
    check("fits without overflowing", fits.inside && fits.page <= 360 && fits.width <= 344 && fits.narrow, fits);
    check("the dial fits its column", Math.abs((await tab.evaluate("T.box('.dial-ring svg').width")) - 171) < 0.01 && (await tab.evaluate("(function () { var d = T.one('.dial-box').getBoundingClientRect(), s = T.one('.side').getBoundingClientRect(); return d.left >= s.left && d.right <= s.right; })()")), await tab.evaluate("T.box('.dial-ring svg')"));
    await tab.checkPorts("360 px");
  }, { width: 360, height: 800, mobile: true });

  for (const name of ["hot", "solar", "boost"]) {
    await run(`Phone, 360 px: ${name}`, `case=${name}&width=fill&pad=8`, async (tab) => {
      await tab.checkPorts(`360 px, ${name}`);
    }, { width: 360, height: 800, mobile: true });
  }

  await run("Editor", "case=hot&view=editor", async (tab) => {
    const labels = await tab.evaluate("T.texts('.field > span, legend, .check span, summary')");
    check("offers every option", ["TankWise entry", "Title", "Style", "Size", "Language", "Target temperature dial", "Next appointment", "Heating", "Boost button", "Actuator", "Cost and shortages", "Read-only dial (no boost)", "Animations", "Entities (optional)"].every((label) => labels.includes(label)), labels);
    const change = (selector, assignment) =>
      tab.evaluate(`(function () { var node = T.one(${JSON.stringify(selector)}); ${assignment}; node.dispatchEvent(new Event('change', { bubbles: true })); return true; })()`);
    const last = () => tab.evaluate("(function () { var events = window.__events.filter(function (event) { return event.type === 'config-changed'; }); return events.length ? events[events.length - 1].config : null; })()");
    await change("select[data-key='theme']", "node.value = 'auto'");
    check("config-changed with the theme", (await last()).theme === "auto", await last());
    await change("input[data-key='show_dial']", "node.checked = false");
    await change("input[data-key='dial_readonly']", "node.checked = true");
    await change("select[data-key='size']", "node.value = 'compact'");
    await change("input[data-key='animations']", "node.checked = false");
    await change("select[data-key='entry_id']", "node.value = 'demo'");
    await change("input[data-entity='boost_target']", "node.value = 'number.other_target'");
    let config = await last();
    check("every option reaches the config", config.show_dial === false && config.dial_readonly === true && config.size === "compact" && config.animations === false && config.entry_id === "demo" && config.entities.boost_target === "number.other_target" && config.type === "custom:tankwise-card", config);
    await change("select[data-key='theme']", "node.value = 'glass'");
    await change("input[data-key='show_dial']", "node.checked = true");
    await change("input[data-key='dial_readonly']", "node.checked = false");
    await change("select[data-key='size']", "node.value = 'full'");
    await change("input[data-key='animations']", "node.checked = true");
    await change("select[data-key='entry_id']", "node.value = ''");
    await change("input[data-entity='boost_target']", "node.value = ''");
    config = await last();
    check("defaults are left out of the YAML", Object.keys(config).join() === "type", config);
  });

  const dial = `countdown=${COUNTDOWN}`;

  await run("Dial: keyboard, countdown and boost", `case=hot&${dial}`, async (tab) => {
    await tab.focusDial();
    await tab.arrow("Up");
    await tab.arrow("Right");
    check("arrows raise the target", (await tab.now()) === 67 && (await tab.evaluate("T.text('.dial-centre .big')")) === "67°", await tab.now());
    check("countdown with a way out", /^Boost in \d s · Cancel$/.test(await tab.evaluate("T.text('.owner .countdown')")), await tab.evaluate("T.text('.owner')"));
    check("nothing is sent before the countdown ends", (await tab.evaluate("T.calls()")).length === 0);
    await until(async () => (await tab.evaluate("T.calls()")).length >= 2, "the boost calls", 5000).catch(() => undefined);
    await sleep(150);
    const calls = await tab.evaluate("T.calls()");
    check("then the boost target and the boost switch", calls.join() === "number.set_value:number.tankwise_boost_target=67,switch.turn_on:switch.tankwise_boost", calls);
    check("the dial follows the boost", (await tab.evaluate("T.text('.owner')")) === "Manual boost" && (await tab.now()) === 67 && (await tab.evaluate("T.count('.owner .countdown')")) === 0, await tab.evaluate("T.text('.owner')"));
  });

  await run("Dial: cancelling the countdown", `case=hot&${dial}`, async (tab) => {
    await tab.focusDial();
    await tab.arrow("Down");
    await tab.arrow("Left");
    check("arrows lower the target", (await tab.now()) === 63);
    await tab.clickOn(".owner .countdown");
    check("cancelled: back to the target of TankWise", (await tab.now()) === 65 && (await tab.evaluate("T.text('.owner')")) === "TankWise · idle", await tab.evaluate("T.text('.owner')"));
    await tab.arrow("Up");
    await tab.key("Escape", "Escape", 27);
    await sleep(60);
    check("Escape cancels too", (await tab.now()) === 65 && (await tab.evaluate("T.count('.owner .countdown')")) === 0);
    await sleep(COUNTDOWN + 400);
    check("no service is called", (await tab.evaluate("T.calls()")).length === 0, await tab.evaluate("T.calls()"));
  });

  await run("Dial: dragging", `case=hot&${dial}`, async (tab) => {
    const from = await tab.ringPoint(65);
    const through = await tab.ringPoint(58);
    const to = await tab.ringPoint(50);
    await tab.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: from[0], y: from[1], button: "none", buttons: 0 });
    await tab.send("Input.dispatchMouseEvent", { type: "mousePressed", x: from[0], y: from[1], button: "left", buttons: 1, clickCount: 1 });
    await tab.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: through[0], y: through[1], button: "left", buttons: 1 });
    await sleep(60);
    check("the target follows the pointer", (await tab.now()) === 58 && (await tab.evaluate("T.text('.owner')")) === "Your target" && (await tab.evaluate("T.count('.dial.dragging')")) === 1, [await tab.now(), await tab.evaluate("T.text('.owner')")]);
    await tab.send("Input.dispatchMouseEvent", { type: "mouseMoved", x: to[0], y: to[1], button: "left", buttons: 1 });
    await sleep(COUNTDOWN + 300);
    check("no countdown while the dial is held", (await tab.evaluate("T.calls()")).length === 0 && (await tab.evaluate("T.count('.owner .countdown')")) === 0);
    await tab.send("Input.dispatchMouseEvent", { type: "mouseReleased", x: to[0], y: to[1], button: "left", buttons: 0, clickCount: 1 });
    await until(() => tab.evaluate("T.count('.owner .countdown') === 1"), "the countdown", 2000).catch(() => undefined);
    check("released at 50°: the countdown starts", (await tab.now()) === 50 && (await tab.evaluate("T.count('.owner .countdown')")) === 1, await tab.now());
    await until(async () => (await tab.evaluate("T.calls()")).length >= 2, "the boost calls", 5000).catch(() => undefined);
    const calls = await tab.evaluate("T.calls()");
    check("boost at the target set", calls.join() === "number.set_value:number.tankwise_boost_target=50,switch.turn_on:switch.tankwise_boost", calls);
  });

  await run("Dial: the opening, the ends and the buttons", `case=hot&${dial}&react=0`, async (tab) => {
    const box = await tab.evaluate("T.box('.dial-ring svg')");
    const from = await tab.ringPoint(65);
    // Far to the right and below the end of the arc: the maximum.
    await tab.drag([from, await tab.ringPoint(70), [box.x + box.width * 0.86, box.y + box.height * 0.97]]);
    await sleep(60);
    check("dragging past the end stops at the maximum", (await tab.now()) === 72, await tab.now());
    await tab.clickOn(".owner .countdown");
    const [cx, cy] = await tab.centreOf(".dial-centre");
    await tab.click(cx, cy);
    await sleep(80);
    const events = await tab.evaluate("window.__events");
    check("the centre is not the ring: it opens the target", (await tab.now()) === 65 && events.length === 1 && events[0].entityId === "sensor.tankwise_target_temperature", events);
    await tab.clickOn(".step.minus");
    await tab.clickOn(".step.minus");
    await tab.clickOn(".step.plus");
    check("− and + move it by one degree", (await tab.now()) === 64, await tab.now());
    check("with their names", (await tab.evaluate("T.attr('.step.minus', 'aria-label')")) === "Lower the target by 1 °C" && (await tab.evaluate("T.attr('.step.plus', 'aria-label')")) === "Raise the target by 1 °C");
    await tab.focusDial();
    await tab.key("Enter", "Enter", 13);
    await sleep(150);
    const calls = await tab.evaluate("T.calls()");
    check("Enter starts it at once", calls.join() === "number.set_value:number.tankwise_boost_target=64,switch.turn_on:switch.tankwise_boost", calls);
    check("waiting for TankWise", (await tab.evaluate("T.text('.owner')")) === "Starting boost…", await tab.evaluate("T.text('.owner')"));
  });

  await run("Dial: a boost in progress", `case=boost&${dial}`, async (tab) => {
    check("starts at the boost target", (await tab.now()) === 60 && (await tab.evaluate("T.text('.owner.amber')")) === "Manual boost");
    await tab.focusDial();
    await tab.arrow("Up");
    await tab.arrow("Up");
    await until(async () => (await tab.evaluate("T.calls()")).length >= 1, "the call", 5000).catch(() => undefined);
    await sleep(300);
    let calls = await tab.evaluate("T.calls()");
    check("moving the dial only changes the target (no button)", calls.join() === "number.set_value:number.tankwise_boost_target=62", calls);
    check("the boost goes on at the new target", (await tab.now()) === 62 && (await tab.evaluate("T.text('.owner')")) === "Manual boost" && (await tab.evaluate("T.text('.row.heating .first')")) === "Boost until 62 °C" && (await tab.evaluate("T.text('.row.heating .second')")) === "~55 min left · 1,540 W", await tab.evaluate("T.texts('.owner, .row.heating .first, .row.heating .second')"));
    const [cx, cy] = await tab.centreOf(".dial-centre");
    await tab.click(cx, cy);
    await sleep(100);
    check("the centre offers to cancel the boost", (await tab.evaluate("T.text('.owner .cancel-boost')")) === "Cancel boost" && (await tab.evaluate("window.__events.length")) === 0, await tab.evaluate("T.text('.owner')"));
    await tab.clickOn(".owner .cancel-boost");
    await sleep(150);
    calls = await tab.evaluate("T.calls()");
    check("and cancels it with the switch", calls.length === 2 && calls[1] === "switch.turn_off:switch.tankwise_boost", calls);
    check("back to TankWise", (await tab.evaluate("T.text('.owner')")) === "TankWise · idle" && (await tab.evaluate("T.count('.owner .cancel-boost')")) === 0, await tab.evaluate("T.text('.owner')"));
  });

  await run("Boost button: one control with the state of the boost", "case=hot&answer=1500", async (tab) => {
    check("off: it offers a boost", (await tab.evaluate("T.text('.boost-toggle')")) === "Boost" && (await tab.evaluate("T.attr('.boost-toggle', 'aria-pressed')")) === "false" && (await tab.evaluate("T.count('.boost-toggle.on')")) === 0 && (await tab.evaluate("T.attr('.boost-toggle', 'aria-disabled')")) === "false");
    check("the target of the dial is the plan's or TankWise's own", (await tab.evaluate("T.text('.dial-centre .cap')")) === "Target", await tab.evaluate("T.text('.dial-centre .cap')"));
    await tab.clickOn(".boost-toggle");
    check("pressed: disabled while TankWise answers", (await tab.evaluate("T.attr('.boost-toggle', 'aria-disabled')")) === "true" && (await tab.evaluate("T.count('.boost-toggle.waiting')")) === 1 && (await tab.evaluate("T.attr('.boost-toggle', 'aria-busy')")) === "true");
    // While it waits the button takes the click and drops it: nothing is sent
    // and the row behind it does not open.
    await tab.clickOn(".boost-toggle");
    await tab.clickOn(".boost-toggle");
    let calls = await tab.evaluate("T.calls()");
    check("pressing again sends nothing more", calls.join() === "switch.turn_on:switch.tankwise_boost", calls);
    check("and the row behind the button does not open", (await tab.evaluate("window.__events.length")) === 0, await tab.evaluate("window.__events"));
    await until(() => tab.evaluate("T.text('.boost-toggle') === 'Cancel boost'"), "the boost", 3000).catch(() => undefined);
    check("on: it offers to cancel, free again", (await tab.evaluate("T.text('.boost-toggle')")) === "Cancel boost" && (await tab.evaluate("T.attr('.boost-toggle', 'aria-pressed')")) === "true" && (await tab.evaluate("T.count('.boost-toggle.on')")) === 1 && (await tab.evaluate("T.attr('.boost-toggle', 'aria-disabled')")) === "false");
    check("the dial says BOOST with the boost target", (await tab.evaluate("T.text('.dial-centre .cap.boost')")) === "Boost" && (await tab.evaluate("T.text('.dial-centre .big')")) === "60°" && (await tab.evaluate("T.text('.owner.amber')")) === "Manual boost", await tab.evaluate("T.texts('.dial-centre span, .owner')"));
    check("the status line: target, time left and power", (await tab.evaluate("T.text('.row.heating .first')")) === "Boost until 60 °C" && (await tab.evaluate("T.text('.row.heating .second')")) === "~55 min left · 1,540 W" && (await tab.evaluate("T.text('.row.actuator .first')")) === "Diverter · Manual", await tab.evaluate("T.texts('.row .first, .row .second')"));
    await tab.clickOn(".boost-toggle");
    await until(() => tab.evaluate("T.text('.boost-toggle') === 'Boost'"), "the cancellation", 3000).catch(() => undefined);
    calls = await tab.evaluate("T.calls()");
    check("cancelled with the same switch", calls.join() === "switch.turn_on:switch.tankwise_boost,switch.turn_off:switch.tankwise_boost" && (await tab.evaluate("T.text('.boost-toggle')")) === "Boost" && (await tab.evaluate("T.text('.owner')")) === "TankWise · idle", calls);
    check("no errors", (await tab.clean()).length === 0, await tab.clean());
  });

  await run("Boost button: the tank is already hot", "case=hot&hot=1&lang=es", async (tab) => {
    await tab.clickOn(".boost-toggle");
    await sleep(200);
    const calls = await tab.evaluate("T.calls()");
    check("the boost is asked for once", calls.join() === "switch.turn_on:switch.tankwise_boost", calls);
    check("and the card says why it did not start", (await tab.evaluate("T.text('.owner.amber .notice')")) === "Ya está a 60,9 °C · boost no iniciado" && (await tab.evaluate("T.text('.boost-toggle')")) === "Boost" && (await tab.evaluate("T.attr('.boost-toggle', 'aria-disabled')")) === "false", await tab.evaluate("T.texts('.owner, .boost-toggle')"));
    check("no errors", (await tab.clean()).length === 0, await tab.clean());
  });

  await run("Boost button: the target of the plan and its slot", "case=tepid&lang=es", async (tab) => {
    check("labelled as the plan's, with the slot it applies to", (await tab.evaluate("T.text('.dial-centre .cap')")) === "Plan" && (await tab.evaluate("T.text('.owner')")) === "Objetivo del plan · 04:10–04:55", await tab.evaluate("T.texts('.dial-centre .cap, .owner')"));
  });

  await run("Boost button: one line in the compact card", "case=boost&size=compact", async (tab) => {
    check("target, time left and power together", (await tab.evaluate("T.text('.row.heating .first')")) === "Boost until 60 °C · ~55 min left · 1,540 W", await tab.evaluate("T.text('.row.heating .first')"));
  });

  await run("Boost button: hidden when asked, and with a read-only dial", "case=hot&boost_button=0", async (tab) => {
    check("no button with the option off", (await tab.evaluate("T.count('.boost-toggle')")) === 0 && (await tab.evaluate("T.count('.row.heating')")) === 1);
    const other = await open("case=hot&readonly=1");
    try {
      check("nor with a read-only dial", (await other.evaluate("T.count('.boost-toggle')")) === 0);
    } finally {
      await other.close();
    }
  });

  await run("Dial: read only", `case=hot&${dial}&readonly=1`, async (tab) => {
    check("no − and +", (await tab.evaluate("T.count('.step')")) === 0 && (await tab.evaluate("T.attr('.dial-ring', 'aria-readonly')")) === "true" && (await tab.evaluate("T.count('.dial.readonly')")) === 1);
    await tab.drag([await tab.ringPoint(65), await tab.ringPoint(55), await tab.ringPoint(45)]);
    await tab.focusDial();
    await tab.arrow("Up");
    await tab.key("Enter", "Enter", 13);
    await sleep(COUNTDOWN + 400);
    check("nothing moves and nothing is called", (await tab.now()) === 65 && (await tab.evaluate("T.calls()")).length === 0 && (await tab.evaluate("T.count('.owner .countdown')")) === 0, [await tab.now(), await tab.evaluate("T.calls()")]);
  });

  await run("Dial: the production countdown is 3 s", "case=hot", async (tab) => {
    check("3000 ms unless told otherwise", (await tab.evaluate("window.__cards[0].countdownMs")) === 3000);
    await tab.clickOn(".step.plus");
    check("says 3 s", (await tab.evaluate("T.text('.owner .countdown')")) === "Boost in 3 s · Cancel", await tab.evaluate("T.text('.owner')"));
    await sleep(1300);
    check("counts down", (await tab.evaluate("T.text('.owner .countdown')")) === "Boost in 2 s · Cancel" && (await tab.evaluate("T.calls()")).length === 0, await tab.evaluate("T.text('.owner')"));
    await tab.clickOn(".owner .countdown");
  });
}

// Whatever happens, the run ends.
const watchdog = setTimeout(() => {
  console.error("The smoke test took too long");
  process.exit(1);
}, 240000);
watchdog.unref();

try {
  browser = await start(PORT);
  await main();
} catch (error) {
  console.error(error.message || error);
  failures.push("run");
} finally {
  if (browser) await browser.stop();
}
if (failures.length) {
  console.error(`\n${failures.length} check(s) failed`);
  process.exit(1);
}
console.log("\nAll checks passed");
process.exit(0);
