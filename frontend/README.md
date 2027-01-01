# TankWise card

Sources of `tankwise-card`, the Lovelace card that ships with the integration,
and of its visual editor. They are written in TypeScript with Lit and compiled
into a single minified ES module,
`custom_components/tankwise_heater/frontend/tankwise-card.js`, which is committed:
installing the integration needs no build step. The integration serves that
file and registers it as a dashboard resource by itself.

| File | What it holds |
| --- | --- |
| `src/card.ts` | The card: config of the entry, states, rows and the behaviour of the dial |
| `src/tank.ts` | The water heater in SVG: shell, water by layers, comfort line, the two pipes under the tank with their inner tubes, element |
| `src/dial.ts` | Geometry and drawing of the target temperature dial |
| `src/colors.ts` | Colour of the water by temperature |
| `src/editor.ts` | Visual editor |
| `src/i18n.ts` | Texts in English and Spanish |
| `src/styles.ts` | Look: dark by default, or the Home Assistant theme |
| `src/data.ts`, `src/types.ts` | WebSocket commands, state helpers and types |

## What the card reads

The card only needs the config entry. It asks the integration for the rest
with two WebSocket commands, `tankwise_heater/entries` (the entries, for the editor)
and `tankwise_heater/config` (volume of the tank, type of actuator and the entity ID
of every TankWise entity by key), so renamed entities keep working. Nothing is
computed again in the browser: the layers, the comfort frontier, the target and
the state of the actuator come from the attributes of the sensors.

A boost from the dial uses the entities that already exist: it writes
`number.tankwise_boost_target` and presses `button.tankwise_boost`; while a
boost runs it only writes the number, and it cancels with
`button.tankwise_cancel_boost`.

## Browser support

The bundle must load on the old WebViews of wall tablets: **Chromium 80 or
later**. That means:

- **ES2019 syntax only.** Lit ships ES2021 (`??=` and the like), so the build
  lowers the whole bundle, Lit included, with TypeScript after bundling
  (`rollup.config.mjs`). No polyfills are added: do not use APIs newer than
  Chromium 80 without a guard.
- **CSS that degrades.** No `inset`, `aspect-ratio`, `color-mix()` or `gap` in
  flex containers (grids and margins instead), and no `<button>` laid out as a
  grid or a flex container: the rows are `div`s with `role="button"`.
- **Never an empty space.** `render()` catches what the card throws and shows
  the error inside an `ha-card`.
- **No fonts or files from elsewhere.** The figures use Space Grotesk only
  when the dashboard already has it; otherwise the font of the theme.

## Build

```bash
cd frontend
npm ci
npm run build
```

`npm run check` type-checks the sources and `npm run watch` rebuilds on every
change. `npm run syntax` checks that the bundle parses as ES2019. The build is
deterministic and the `Frontend` workflow fails when the committed bundle does
not match the sources, so rebuild and commit the bundle together with any
change under `frontend/src/`. `package.json` carries the version of the
integration.

## Tests

`npm run smoke` loads the demo in a headless Chrome or Chromium (set
`CHROME_BIN` to pick one) and checks what the card draws and what it asks Home
Assistant to do, with the mouse and the keyboard of the browser itself:

- the four moments of the demo (hot at rest, tepid and stratified, heating
  with surplus, manual boost): figures, layers, comfort line, pills, rows;
- the connections of the tank: the outlet on the left and the inlet on the
  right, both under the tank, their pills clear of each other and of the
  shadow, the element between the inner tubes, in the four moments, in the
  compact size and at 360 px, and the entity each one opens;
- the number of layers and the proportions of the tank for 50, 100 and 150 L;
- the actuator row for a regulator, an on/off switch and none;
- sections switched off, the compact size, no motion and a 360 px phone;
- the languages (profile, server, the option of the card) and the editor
  (every option reaches the config; defaults are left out);
- the dial: dragging, the arrows, − and +, the countdown and cancelling it,
  the exact service calls, a boost in progress (only the number is written,
  the centre offers to cancel it) and the read-only dial;
- an error message instead of an empty card when drawing fails.

The countdown of the dial is three seconds; the tests shorten it with the
`countdownMs` property of the card (`?countdown=` in the demo). The `Frontend`
workflow runs the test twice, in the current Chrome and in Chromium 80.

## Demo

```bash
npm run build
npm run demo
```

Then open <http://127.0.0.1:8125/frontend/demo/>. The page loads the built
bundle with a mock of Home Assistant, so no Home Assistant is needed. The mock
records the service calls and answers them like the integration (a boost
starts, follows its number and is cancelled). Query parameters:

| Parameter | Values | Default |
| --- | --- | --- |
| `case` | `hot`, `tepid`, `solar`, `boost` | `hot` |
| `view` | `card`, `editor`, `all` | `card` |
| `theme` | `glass`, `auto` | `glass` |
| `mode` | `dark`, `light` (page background and theme colours) | `dark` |
| `size` | `full`, `compact` | `full` |
| `lang` | language of the user profile: `en`, `es`, … | `en` |
| `server` | language of the server | same as `lang` |
| `language` | option of the card: `auto`, `es`, `en` | `auto` |
| `volume` | litres of the tank: `50`, `100`, `150`, … | `100` |
| `actuator` | `regulator`, `switch`, `none` | the one of the case |
| `uniform` | `1`: a mixed tank, every layer at the mean | |
| `profile` | `none`: no layers published | |
| `risk` | `1`: the plan is at risk | |
| `shortages` | water shortages of the last 7 days | the one of the case |
| `tankmode` | operating mode: `auto`, `eco`, `comfort`, `holiday`, `shadow`, `off` | `auto` |
| `readonly` | `1`: read-only dial | |
| `animations` | `0`: no motion | |
| `dial`, `appointment`, `heating`, `actuator`, `footer` | `0`: hide that part (`actuator=0`) | |
| `countdown` | countdown of the dial in ms | `3000` |
| `react` | `0`: the mock records the calls but changes no state | |
| `fail` | `1`: a state the card cannot draw, to see its error message | |
| `width` | width of the card in pixels, or `fill` | `440` |
| `pad` | padding of the page in pixels | `24` |
| `now` | time of day shown, `HH:MM` | by case |

The demo is not part of the bundle.

## Screenshots

```bash
npm run build
node scripts/screenshots.mjs
```

writes the twelve pictures of the README into `images/card/`: the four cases
in the dark style, in the light theme of Home Assistant and on a 360 px phone.
The card is in English in them. To try another language, ask for it and give
a directory of your own, so that the pictures of the repository stay as they
are:

```bash
node scripts/screenshots.mjs --lang=es /tmp/card-es
```
