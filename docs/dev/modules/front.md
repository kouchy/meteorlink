# Front end

The browser side of both applications lives in `static/` and is served as it is: plain JavaScript modules and
style sheets, no bundler, no npm, nothing fetched from another site (see [Technical choices](../choices.md)).

```text
static/
  index.html     the page of MeteorLink Campaign
  catalog.html   the page of MeteorLink Catalog
  ui/            design tokens, shared styles, icons, settings (both applications)
  app/           Campaign: base/ and replay/ are shared with the Catalog; vendor/ holds third-party code
  catalog/       the Catalog's own modules: routing, timelines, map and globe, viewer, the visitor's labels
```

## The two pages

**Campaign** (`static/index.html`) holds the markup of its five tabs (Monitor, Start, Machine, Viewer,
Logs). A short inline script sets the theme and the interface size before the first paint, then the page loads its
style sheets and four modules:

```html
<script type="module" src="app/main.js"></script>
<script type="module" src="ui/icons.js"></script>
<script type="module" src="ui/settings.js"></script>
<script type="module" src="ui/glyphs.js"></script>
```

`app/main.js` imports every module of `static/app`, gives the hooks of `base/hooks.js`, then calls the `init()` of
each module in a fixed order:

```js
// What base/ and replay/ ask of the campaign (see base/hooks.js): given before anything runs.
up.updActions = updActions;
up.roleDenied = roleDenied;
...
replayMarkup();   // first: the other init() look up its elements
core();
datetime();
machine();
```

**Catalog** (`static/catalog.html`) is a shell: a header, an empty `<main id="view">` filled by the router, and the
`#tab-replay` section where the viewer of a session is mounted. Its policy (`Content-Security-Policy` of
`meteorlink/catalog/web.py`) forbids inline scripts, so the theme is applied before the first paint by a plain
script, `catalog/theme.js`, and the rest are modules: `ui/settings.js`, `ui/icons.js`, `ui/glyphs.js`,
`catalog/main.js`. The paths are absolute (`/ui/…`, `/app/…`): the Catalog's addresses are `/d/<dataset>/…`.

## The one rule of `static/app`

**Outside its `init()`, a module only declares**: its imports, its functions, and constants whose value depends on
nothing that can change (no call, no read of the page, of the storage or of another module). Everything that runs
at start (listeners, first drawing, values read from `localStorage`) is in `export function init()`.

The modules import each other in circles (the tabs call each other). A function imported in a circle is harmless;
a value computed while a module loads depends on which module loaded first. With the rule, nothing is computed at
load time, and the only order left is the one written in `main.js`. An imported name cannot be assigned, so the
module that owns a shared variable exports a setter (`setST`, `setPHASE`, `setDEF`, `setNet`, `setCUR_TAB` in
`base/core.js`).

## The layers of `static/app`

```mermaid
flowchart BT
  ui["static/ui<br/>tokens, styles, icons, settings"]
  base["app/base<br/>core, hooks, theme, datetime"]
  replay["app/replay<br/>viewer of a recorded night, labels"]
  campaign["app/* (the rest)<br/>tabs of Campaign"]
  catalog["static/catalog<br/>pages of the Catalog"]
  base --> replay --> campaign
  base --> catalog
  replay --> catalog
  campaign -. "fills up.* (main.js)" .-> base
  catalog -. "fills up.* (viewer.js)" .-> base
```

| Layer | What it holds | May import |
|---|---|---|
| `base/` | `core.js` (`$`, `esc`, `api`, page state, notifications, the dialog, disabled buttons, bubbles), `hooks.js`, `theme.js` (`store`, colours and sizes read from the tokens for canvases), `refresh.js` (`every(fn)`, `refreshS()`: the refresh period chosen in ⚙, 5 s in the Catalog), `datetime.js` (a date picker drawn by the page) | `base/` |
| `replay/` | the viewer of a recorded night: `source.js` (state `R`), `load.js`, `list.js`, `draw.js`, `overlays.js`, `navigate.js`, `groundtruth.js`, `panels.js`, `markup.js` (the HTML of the viewer, one copy for both pages), `video.js` | `base/`, `replay/` |
| the rest | drives the campaign: `shell.js` (tabs), `roles.js`, `monitor/` (`status.js`, `end.js`), `start/` (`form.js`, `tabs.js`: a tab per camera, `drivers.js`: the settings a driver declares, `camera.js`, `kind.js`, `presets.js`, `options.js`), `machine.js`, `cpu.js` (the processor and the cores of the acquisitions), `phone.js` (under 700 px: tables as cards, explanations on a long press, the gestures of the timeline; its rules are `ui/phone.css`), `storage.js` (disks and folders), `timesource.js`, `logs.js`, `sounds.js`, `availability.js`, `header.js`, `preview.js`, `clip.js`, `proposal.js`, `video.js` | everything |
| `vendor/` | third-party code, as published: `fzstd.js` and `zstd.wasm`, the two zstd decoders of the frames ([Technical choices](../choices.md)); loaded by `replay/overlays.js` only when a frame comes packed with zstd | nothing |

A lower layer never imports a higher one. What it needs from above is a **hook** of `base/hooks.js`, an object of
functions that do nothing until a page gives them:

```js
export const up = {
  updActions() {},        // availability.js: every button that cannot work now is disabled and says why
  roleDenied() {},        // roles.js: an observer was refused, say it once
  ...
  gtApi() { return null; },     // a page keeps the ground truth itself (path, body) -> Promise of the server's answer; null: the server. Catalog: the visitor's own labels
  headers() { return {}; },     // headers of every request of api() (Catalog: the role the page says, with --dev-roles)
```

Campaign gives its hooks in `main.js`; the Catalog gives the ones it needs (`imageOver`, `timelineOver`, `gtApi`,
`gtExport`, `headers`, `infoQuery`) in `catalog/viewer.js`. A hook nobody gives stays a no-op, which is why
`replay/` runs without the campaign.

## What the Catalog shares

The Catalog serves **only** the files listed in `STATIC_FILES` of `meteorlink/catalog/web.py`; any other address
under `static/` is a 404 (the modules that drive a campaign are not a visitor's business). Besides its own
`catalog/*`, it loads:

| From | Files |
|---|---|
| `static/ui` | `tokens.css`, `dashboard.css`, `base.css`, `replay.css`, `icons.js`, `glyphs.js`, `settings.js` |
| `static/app/base` | `core.js`, `hooks.js`, `refresh.js`, `theme.js` |
| `static/app/replay` | `source`, `load`, `list`, `draw`, `overlays`, `navigate`, `groundtruth`, `panels`, `markup`, `video` |
| `static/app/vendor` | `fzstd.js`, `zstd.wasm` (the policy of the Catalog allows `'wasm-unsafe-eval'` for the second) |

`catalog/viewer.js` mounts the viewer of Campaign once and runs its `init()` functions in Campaign's order:

```js
NET.server = 'the site';   // in the messages of the viewer (MeteorLink Campaign says 'the dashboard')
mountReplay($('#r_mount'));
core(); palLoad(); panels(); groundtruth(); overlays(); navigate();
```

## Design tokens and themes

Every colour, size and effect comes from `static/ui/tokens.css`. A component uses only `var(--…)` for colours and
`rem` for lengths: that is what lets a theme or the interface size change everywhere at once. The tokens give four
text levels (`--text-strong`, `--text`, `--text-muted`, `--text-faint`), three surfaces (`--surface-1..3`), the
states (`--ok`, `--warn`, `--err`, `--info` with their `-bg` and `-border`), one colour per class of object
(`--c-meteor`, `--c-false`, `--c-plane`…), and the colours of canvases (`--tl-*` for the timeline, `--ch-*` for charts).

A theme is a set of values under `<html data-theme="…">`:

| Theme | For | Look |
|---|---|---|
| `outdoor` | the observing site, at night | nearly black, low luminance, no glass (blur costs GPU, highlights hurt night vision); Campaign adds red light and dimming (`roles.js`), only in this theme |
| `indoor` | post-processing in a lit room | still dark so that the sky images read well, more contrast, vivid colours, frosted glass (`--glass-blur`) |
| `light` | reading the Catalog by day | a light page; the sky images keep their black background, the object colours stay vivid on both |

Campaign offers Outdoor and Indoor (default Outdoor). The Catalog offers Light, Dark (`indoor`) and Night
(`outdoor`); `catalog.html` says `data-theme="indoor"`, and a visitor who never chose follows the system's
light/dark preference.

**Interface size.** `1rem = 14px × --ui-scale`, and every length is in `rem`, so the slider "Interface size"
(80 % to 160 %) scales text, controls, spacing and icons together. `ui/settings.js` keeps both settings in
`localStorage` (`ui_settings`) and wires the controls by attributes, without ids:

```html
<span class="seg" role="group" aria-label="Theme"><button type="button" data-ui-theme="outdoor">…</button>…</span>
<input type="range" data-ui-scale aria-label="Interface size"><span class="v" data-ui-scale-value></span>
```

A canvas cannot follow CSS: it reads the tokens and redraws when they change. `ui/settings.js` gives
`uiSettings.color('--c-meteor')`, `uiSettings.px(10)` and `uiSettings.subscribe(fn)`; inside `static/app`,
`base/theme.js` gives the same as `tok(name)`, `US(n)` and `palLoad()`, which fills the colour tables `GTC`, `FKC`,
`PAL` used by the replay.

## Icons

`static/ui/icons.js` embeds a subset of [Lucide](https://lucide.dev) (version 1.92.0, ISC licence, notice kept in
the file): one family, one stroke width, the colour of the text around, no request. Use the element in HTML, or
`icon()` in a template built in JavaScript:

```text
<ui-icon name="bell"></ui-icon>            sized by --icon (1em of the text by default), follows "Interface size"
<ui-icon name="bell" size="lg"></ui-icon>  sm | md | lg
icon('bell')                               the same as an HTML string, for templates built in JavaScript
```

A missing name draws an empty square and warns once in the console. To add one, copy its `<svg>` content from the
`lucide-static` package of the same version into `ICONS`. `ui/glyphs.js` is transitional: it replaces the
pictogram characters still written by older code (`▶`, `🗑`, `⚠`…) with the matching icon.

## Helpers every module uses (`base/core.js`)

| Helper | What it does |
|---|---|
| `$(sel)`, `esc(s)` | `querySelector`; HTML-escape a value before putting it in a template |
| `api(path, body?)` | `GET`, or `POST` of JSON when `body` is given; **never throws**: `{error}` when the server cannot be reached or refuses; adds `up.headers()` |
| `notify(level, msg, ms?)` | a toast at the top right (`info`, `ok`, `warn`, `error`), also kept in the notification centre of Campaign |
| `ask({title, html, yes, no, danger})` | the confirmation dialog, a `Promise<boolean>` |
| `setDis(sel, reason)` | disable a control and say why in its tooltip; `''` enables it again |
| `busy(btn, fn)` | one request at a time per button |
| `placePop(pop, btn)` | place a bubble under its button, always entirely on screen |
| `init()` | the "chrome" of a page: inserts the toasts and the dialog after `<main>` once, and wires the keys of the dialog |

Real uses, from `machine.js` and `availability.js`:

```js
$('#mcIdxFlush').onclick = () => busy($('#mcIdxFlush'), async () => {
  if (!await ask({title: 'Empty the indexer cache?', danger: true, yes: 'Delete', html: …})) return;
  …
  if (r.error) notify('error', 'Indexer: ' + r.error); else if (!r.cancel) notify('ok', 'Indexer cache emptied: ' + fmtBytes(r.freed_bytes) + ' freed');
```

```js
setDis('#camBtn', off || (run ? 'a night is running: the camera is in use' : pv ? 'the camera preview is running: stop it first' : noCam));
```

The Catalog imports `ask`, `notify` and `init as chrome` from `/app/base/core.js`; its own pages use small
`api(path)` and `post(path, body)` functions of `catalog/main.js`, which **throw** on an error (`throw new
Error(j.error || 'error ' + r.status)`), and add the role headers of the page.

## The Catalog's pages

`catalog/main.js` is a small router. The address names the page (it is stable: a publication may cite it), links
change it with `history.pushState`, and `route()` draws the view:

```js
if (p[0] === 'd' && /^v[1-9]\d{0,3}$/.test(p[2] || '')) await versionView(p[1], +p[2].slice(1));
else if (p[0] === 'd' && p[2]) { const g = new URLSearchParams(location.search).get('g'); await sessionView(p[1], p[2], g === null ? null : +g || 0, me); }
else if (p[0] === 'd' && p[1]) await datasetView(p[1]);
else if (p[0] === 'c' && p[1] && !p[2]) await groupView('campaign', p[1]);
else if (p[0] === 'e' && p[1] && !p[2]) await groupView('event', p[1]);
else if (p[0] === 'admin' && p.length <= 2 && (CAT.dev_roles || CAT.account)) await adminView(p[1]);
else if (p[0] === 'objects' && p.length === 1) await objectsView();
```

`/` is the list of datasets, `/c/` a campaign, `/e/` an event, `/d/<dataset>` a dataset, `/d/<dataset>/v<n>` one of
its versions, `/d/<dataset>/<session>?g=<frame>` the viewer, `/objects` the search of labelled objects, `/admin/…`
the administration. `/h/<fingerprint>` is answered by the server, and old `#/d/…` addresses are redirected. Each call
of `route()` takes a sequence number, so a slow answer for a page the visitor already left shows nothing. Every text
from the server is written through `esc()`: no description is ever HTML.

**The visitor's own labels** (`catalog/layer.js`). A visitor may label a session without an account. The labels
are kept in the browser (IndexedDB, database `meteorlink-catalog`, one entry per dataset/session) and never sent.
The viewer edits them as it edits a ground truth: `viewer.js` gives `up.gtApi`, and `layer.answer(path, body, ctx)`
(`ctx`: the dataset and session shown) answers `/api/gt`, `/api/gt/save`, `/delete`, `/undo`, `/redo` in the same form as the server of Campaign. The
visitor exports them as a file, imports one, or starts from a copy of the published labels. `node dev/test_layer.mjs`
tests it with an in-memory IndexedDB.

**The timelines** (`catalog/timeline.js`). `overview()` draws the home page: campaigns as bands holding their
datasets, events (showers) behind, over the years; `lanes()` draws a campaign, one line per dataset with its nights.
They are plain HTML links placed in time, so the keyboard and screen readers reach them as the mouse does, with a
bubble for the item under the pointer or the focus, and a zoom (buttons, or Ctrl/⌘ + wheel).

**The map** (`catalog/map.js`). `placesMap()` shows where the campaigns and datasets were recorded: Web Mercator,
dragged with the mouse or a finger, zoomed with its buttons. Tiles come from the `[map]` address of
`catalog.toml` (the only other image source the CSP allows); without one, it draws the land of Natural Earth 1:110m
(`catalog/world.js`, public domain, made by `dev/world_map.py`) under a grid. The pins are HTML.

**The globe** (`catalog/globe.js`). The "3D" view of the map: the Earth in WebGL, no library. One sphere, a
texture drawn from the same `LAND`, a little light; zoomed in, a second texture is drawn for the region seen only, at
the screen's resolution. `project(lat, lon, st)` tells `map.js` where to put each HTML pin, or `null` on the far
side. Without WebGL, `makeGlobe()` returns `null` and the flat map stays.

## What the browser keeps

Nothing a night needs is kept in the browser: a page can be closed at any time. `localStorage` holds only the
comfort of one browser: the theme and the interface size (`ui_settings`), and in Campaign the choices of the Start
form and of the viewer (display settings, opacity of what is drawn, compression of the transfer of the frames),
kept **per camera** where the camera matters (`store` of `base/theme.js`). The Catalog also keeps the visitor's own
labels (IndexedDB, below).

## Adding a module or a file

1. **Pick its layer.** Helpers with no knowledge of tabs go in `app/base/`; anything about showing or labelling a
   recorded night goes in `app/replay/`; the rest of Campaign in `app/`; a page of the Catalog only in `catalog/`.
2. **Only declarations at the top level**; what runs at start goes in `export function init()`.
3. **Import it in `app/main.js`**, in its layer's block, and call its `init()` there (once). A lower layer that
   needs something above declares a hook in `base/hooks.js` and calls `up.name()`; `main.js` (or
   `catalog/viewer.js`) gives it. If the function is generic, move it down to `base/` instead.
4. **A file the Catalog loads** (a new `catalog/*.js`, or a new module of `app/base` or `app/replay`): add it to
   `STATIC_FILES` in `meteorlink/catalog/web.py`, or it is a 404 there. `dev/test_catalog.py` follows the imports of
   the viewer and fails if one is not served.
5. **Moved a function between files?** `python3 dev/check_page.py --fix-imports` rewrites the `import` lines and
   `export` keywords. Nothing to edit by hand.
6. Styles: tokens only, `rem` lengths, a label and keyboard access on every control.

## Checking a change

- `python3 dev/check_page.py` (needs Node.js) checks the scripts of the Campaign page: syntax (`node --check`), names used but
  defined nowhere or not exported (the TypeScript compiler through `npx`, on the JavaScript as it is), and through
  `dev/check_modules.js` the rules of `static/app`: only declarations outside `init()`, `init()` exported, no import
  upwards, every module imported by `main.js` and its `init()` called once, every hook of `base/hooks.js` given
  (by `main.js` or `catalog/viewer.js`) and none undeclared. It also checks that every literal selector of
  `app/`, `catalog/` and `ui/` reads as a CSS selector.
- **The regression bench** (`dev/regress/`) runs the page of a reference commit and of the working tree on the
  demo server, operates every control of every tab of Campaign, and compares the requests sent and the script
  errors: see `dev/regress/README.md` and [Tests and local demos](../testing.md).
- **Look at it** in the demos (`dev/run.sh`, `catalog.py serve … --dev-roles`), in **every theme** (Outdoor and Indoor in Campaign; Light, Dark and Night in the Catalog) and at a
  large and a small interface size: the bench does not look at the screen.
