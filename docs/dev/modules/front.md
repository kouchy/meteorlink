# Front end

The browser side of both applications lives in `static/` and is served as it is: plain JavaScript modules and
style sheets, no bundler, no npm, nothing fetched from another site (see [Technical choices](../choices.md)).

```text
static/
  index.html     the page of MeteorLink Campaign
  catalog.html   the page of MeteorLink Catalog
  ui/            design tokens, shared styles, icons, settings (both applications)
  app/           Campaign: base/ and replay/ are shared with the Catalog; vendor/ holds third-party code
  catalog/       the Catalog's own modules: routing, timelines, map and globe, viewer, the visitor's labels,
                 the page of the first installation (setup.html, setup.js)
```

## The two pages

**Campaign** (`static/index.html`) holds the markup of its five tabs (Monitor, Start, Viewer, Logs,
Machine). A short inline script sets the theme and the interface size before the first paint, then the page loads its
eight style sheets (`ui/tokens.css` first) and four modules:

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
refresh();
datetime();
machine();
...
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
module that owns a shared variable exports a setter (`setST`, `setPHASE`, `setDEF`, `setCUR_TAB` in
`base/core.js`, `setMInit` in `start/presets.js`). A shared object changed in place needs none: `R`, the state of the
viewer ([below](#the-viewer-its-modules-and-the-state-r)).

## The layers of `static/app`

![The layers of the browser side: static/app/base, imported by app/replay and by the Catalog, app/replay, imported by the tabs of Campaign and by the Catalog, and the hooks these two give back to base](../../assets/diagrams/dev-front-layers.svg){ width="100%" }

| Layer | What it holds | May import |
|---|---|---|
| `base/` | `core.js` (`$`, `esc`, `api`, page state, notifications, the dialog, disabled buttons, bubbles), `hooks.js`, `theme.js` (`store`, colours and sizes read from the tokens for canvases), `level.js` (Standard / Advanced: what a `data-adv` element hides, and when it does not; [below](#standard-and-advanced)), `refresh.js` (`every(fn)`, `refreshS()`: the refresh period chosen in ⚙, 5 s in the Catalog), `datetime.js` (a date picker drawn by the page) | `base/` |
| `replay/` | the viewer of a recorded night: `source.js` (state `R`), `load.js`, `merge.js` (the detections of a night followed: what changed is merged into the list held), `list.js`, `draw.js`, `overlays.js`, `navigate.js`, `groundtruth.js`, `panels.js`, `markup.js` (the HTML of the viewer, one copy for both pages), `video.js` | `base/`, `replay/` |
| the rest | drives the campaign: `shell.js` (tabs), `roles.js`, `monitor/` (`status.js`, `end.js`, `ageing.js`), `start/` (`form.js`, `tabs.js`: a tab per camera, `drivers.js`: the settings a driver declares, `camera.js`, `codec.js`: the videos and the measure of the encoder, `kind.js`, `presets.js`, `options.js`), `machine.js`, `cpu.js` (the processor and the cores of the acquisitions), `phone.js` (under 700 px: tables as cards, explanations on a long press, the gestures of the timeline; its rules are `ui/phone.css`), `storage.js` (disks and folders), `timesource.js`, `logs.js` and `logfmt.js` (the logs laid out), `sounds.js`, `availability.js`, `header.js`, `preview.js`, `clip.js`, `proposal.js`, `download.js` (the Download block of the Viewer), `making.js` (what is being made for it) | everything |
| `vendor/` | third-party code, as published: `fzstd.js` and `zstd.wasm`, the two zstd decoders of the frames ([Technical choices](../choices.md)); loaded by `replay/overlays.js` only when a frame comes packed with zstd | nothing |

A lower layer never imports a higher one. What it needs from above is a **hook** of `base/hooks.js`, an object of
functions that do nothing until a page gives them:

```js
export const up = {
  updActions() {},        // availability.js: every button that cannot work now is disabled and says why
  roleDenied() {},        // roles.js: an observer was refused, say it once
  ...
  gtApi() { return null; },     // the page answers for the labels itself; null: the server
  gtExport() { return false; }, // ... and downloads them itself (true: done)
  headers() { return {}; },     // headers of every request of api()
  infoQuery() { return ''; },   // more of the query of /api/replay/info
};
```

Campaign gives its hooks in `main.js`; the Catalog gives the ones it needs (`imageOver`, `timelineOver`, `gtApi`,
`gtExport`, `headers`, `infoQuery`) in `catalog/viewer.js`. A hook nobody gives stays a no-op, which is why
`replay/` runs without the campaign.

## Standard and Advanced

`<html data-level>` says how much of Campaign is shown (`base/level.js`; the Catalog sets none and shows everything). An
element that a beginner does not need is marked in its markup:

| Mark | In Standard |
|---|---|
| `data-adv` | hidden, unless one of its fields is not at its default (`levelMark()` then puts `data-changed`). The default is `data-def`, else what the markup says |
| `data-adv="state"` | hidden, unless the code that draws it puts `data-changed`: a black level that is not calibrated, FMDT to be started again |
| `data-adv="only"` | hidden |
| `data-std` | the other way round: a shorter text, shown in Standard only |

A new setting takes `data-adv` when a first night does without it. **What warns is never hidden**: a tile gets
`data-changed` with its level. Code that draws differently asks `std()`, and draws again at the event `ui-level`.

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

## The viewer: its modules and the state `R`

The viewer of a recorded night (`static/app/replay`) is ten modules around one object, `R` of `source.js`: the
source shown, what the server said of it, the frame shown. In the picture, an arrow towards `source.js`
is a module that writes `R`, the arrow that leaves it a module that draws from it (all of them read it); an arrow
between two layers means "imports".

![The layers of the browser side: the tabs of Campaign and the pages of the Catalog import app/replay, whose modules write and read the state R of source.js, and app/replay imports app/base](../../assets/diagrams/dev-front-modules.svg){ width="100%" }

| Field of `R` | What it is | Written by |
|---|---|---|
| `src` | the source shown: `{kind: 'night', folder}`, `{kind: 'catalog', d, s, readonly}` or `{kind: 'preview'}` | `rOpen` (`groundtruth.js`) |
| `info` | the answer of `/api/replay/info`: frames, segments (`bands`), the moments with no frame (`holes`: `rHoles`, `rDurOf`, `rSecs`, `rGone` in `source.js`), frame rate, `live`, the tracks detected (`detected`, with their `uids` and the `stamp` of the list when the machine gives them), and `gen`, the state of the night these numbers belong to (the labels have theirs in `GT.gen`; `moved` in an answer: `gtRenumbered` in `groundtruth.js` lets go of what the page holds) | `rLoadInfo` (`load.js`); `preview.js` for a camera |
| `g`, `img`, `meta` | the frame shown: its number on the timeline, its pixels, its facts (`X-Frame-Meta`) | `rShow` (`overlays.js`); `g` also by `rSeek`, `load.js`, a drag on the timeline (`navigate.js`) and `gtHere` (`groundtruth.js`: put back on the image shown before a label is made or moved); `img` and `meta` also by `preview.js` for a camera, and emptied by `rOpen` and `gtRenumbered` (`groundtruth.js`) |
| `gone`, `shownG` | the frame whose *not kept* picture is shown in place of an image, and the last frame shown (to tell when a hole is crossed) | `rFailed`, `rShow` (`overlays.js`); emptied by `rOpen` and `gtRenumbered` (`groundtruth.js`) |
| `era` | how many times the frames changed their numbers under the page: what was read before (a frame on its way, a label held by a field) is not taken afterwards | `gtRenumbered` and `rOpen` (`groundtruth.js`) |
| `v0`, `v1` | the part of the timeline in view | `load.js`, `navigate.js` (zoom), `overlays.js` |
| `follow`, `playing` | the newest frame of a running night is followed; a playback runs | `overlays.js`, `load.js`, `navigate.js`, `groundtruth.js` |
| `req` | counts the frames asked: an answer that is no longer the last one asked is not drawn | `rFetch`, the playback (`overlays.js`) |

`R` is one object, exported once and changed in place: no setter is needed, and the modules of `replay/` may import
each other in circles without harm (see [the one rule](#the-one-rule-of-staticapp)). From the console of the browser,
in Campaign, it is `window.__meteorlink.R`.

Three rules keep the answers in order, because several requests are always on their way:

- **An answer for another source is dropped.** `rLoadInfo` keeps the source it asked for and compares it with
  `R.src` when the answer comes; `rFetch` compares `R.info`.
- **Changes are merged only into the list they were made from.** While a night runs, `rLoadInfo` names the list it
  holds (`since`, [the API](../api.md#the-detections-of-a-night-being-followed)) and the machine answers with what
  changed. `rHeld` says which list may be named, and `rMerge` (both in `merge.js`) makes the new list from it; a track that did not change stays the same
  object, and when nothing changed the arrays are the same. If another answer replaced `R.info` meanwhile (the box
  "other objects" was ticked), the changes are dropped: the next request asks from the new list.
- **A frame that is no longer needed is cancelled.** Each frame asked by its number has its `AbortController`;
  `rCancel` stops the ones that have not come when the page moves elsewhere or the display settings change. The live
  image has none: one that comes after a newer one is dropped, not cancelled.
- **One slow request never piles up.** The list of a running night is asked again only when the answer before has
  come (`R.infoBusy`), and the labels of a recorded night every 2 s at most: each answer keeps the machine busy,
  and no image leaves it meanwhile.

## How the page learns of a new night

The server never calls the page: the page asks. One request, `/api/status`, is asked at each refresh period (⚙, 5 s
unless changed); the rest follows from what changed in its answer. Read the first line from left to right, then what
happens to the source shown; a camera preview has its own way, on the left:

![The status is asked at each refresh; when the folders that record have changed, the Source list is asked again. Another night shown: nothing moves. The same folder records again: opened again, live. A preview shown in the Viewer, when no preview runs any more and a night does: the night takes its place, without sourcesFollow](../../assets/diagrams/dev-front-new-night.svg){ width="100%" }

- **The person decides what is shown.** Somebody who labels last night is not thrown into the one that starts: the new
  night only appears in the Source list. The Viewer opened with no source yet takes the running night, else the
  preview when it runs, else the first of the list.
- **A preview gives way to the night only under the eyes of the person**: the Viewer must be the tab shown when the
  preview stops (`render` of `monitor/status.js`). From another tab, as when the night is started from Start, the
  preview stays the source and the night is chosen in the Source list.
- **The same folder, recorded again**, is another case: the page holds a finished night (`R.info.live` false) whose
  folder is in the list as running, so it is opened again.
- `rLoadInfo` never moves the frame shown, unless the newest one is followed (`R.follow`). It keeps the end of the
  timeline in view when it was in view.

## The timeline

`draw.js` draws the timeline on one canvas. It has one rule, the first line of the picture; every marker, band and line
is placed with it, and a click is placed back with its inverse (`navigate.js`):

![The timeline: segments as bands of two colours, a lane for the meteors of FMDT, a lane for the labels, a lane for the stars and noise; objects at the same time are stacked in rows, as many for the whole night; a line marks the frame shown](../../assets/diagrams/dev-front-timeline.svg){ width="100%" }

- **Zoom and move only change `v0` and `v1`.** The wheel zooms by 1.4 and keeps the frame under the pointer in place;
  the smallest view is 50 frames.
- **A click** on a meteor of FMDT goes a few frames before the object starts (before its label, when it has one; `rLeadOf`, 5 unless Draw says otherwise), so that
  the start is seen; on a label, to its first frame; on a star or noise, to the frame clicked. On stacked markers, the
  row under the pointer decides. Between the lanes, the shortest object near the pointer wins, as many frames before it: it
  is the hardest to aim at.
- **What the pointer is on is lit** (`R.hover`): `aim` of `navigate.js` says what a press would take, for the light and for
  the click alike.
- **A click on a cut** (4 px on each side) goes to the first frame after the hole. An object right under the pointer
  comes first, but on the arrow at the top. A press that moves less than 3 px is a click: it stays where it went.
- **A name** is written only where it covers no marker and no other name: after its marker, else before, else inside,
  else nowhere.
- **Stars and noise** may be 20 000 markers: they are drawn in two batches, one per colour.

## Undo in the page

The server keeps the whole history of the labels
([how it is read](recording.md#groundtruth-and-proposal-labels-made-by-hand)). The page adds a limit: Ctrl + Z must
undo what *this person* just did *here*. `GT.undo` holds the `seq` of the last 10 changes made in this page
(`GT_WINDOW`) since the source was opened; Ctrl + Z sends the last one.

1. The server undoes it when it is still the last change of the file. The page then goes to the object and selects it.
2. If somebody else changed the labels meanwhile, the server refuses. The page says so, empties its two lists and reads
   the labels again.
3. When the page made no change yet, Ctrl + Z does nothing. The button ↶ offers to undo the last change of the file, and
   asks first.

In the Catalog the same functions work on the visitor's own labels: `up.gtApi` answers in place of the server
([below](#the-catalogs-pages)).

## A frame, from the answer to the canvas

How the machine makes the answer is in
[Recording](recording.md#a-frame-from-the-disk-to-the-bytes-sent). This is what the page does with it; read the
picture from top to bottom, one column per way to unpack
(**Image ▾ Transfer compress** has four choices: two of them share the middle column).

![A frame in the page: fetched by rLoad, then unpacked by zstd.wasm, by JavaScript or as a PNG by the browser, into an ImageData or an ImageBitmap that rPaint puts on the canvas](../../assets/diagrams/dev-front-frame-page.svg){ width="100%" }

| Transfer compress | Asked to the server | Unpacked by |
|---|---|---|
| zstd (wasm), the default | `pack=zstd` | `vendor/zstd.wasm`: `zd_run` decompresses, `zd_image` rebuilds the pixels from the bit planes and the table of levels |
| zstd (js) | `pack=zstd` | `vendor/fzstd.js`, then `planesImage` in JavaScript |
| deflate | `pack=deflate` | `DecompressionStream` of the browser, then `planesImage` |
| none | nothing | a PNG, decoded by the browser (`createImageBitmap`) |

The default is zstd (wasm) where the browser has WebAssembly, else deflate; the choice is remembered (`r_pack`). The
two decoders are loaded the first time a frame needs them. When `zstd.wasm` cannot be used (no WebAssembly, the file
did not come or was refused), the page says so once in its console and unpacks in JavaScript, as zstd (js) does. When
it is the *server* that has no zstd (Python before 3.14) or no numpy, it sends a PNG whatever the page asked: the page
reads which form came in `pack` of `X-Frame-Meta`, not in its own choice.

Measured on images of 1920 × 1200 in Chrome on a laptop, except the last line (measured on a Wi-Fi link to the
machine):

| Choice | Why | Measure |
|---|---|---|
| The pixels are rebuilt by the module that decompressed them (`zd_image`), not in JavaScript | the planes are already in the memory of the module; one loop writes the 4 bytes of each pixel | from 11.9 to about 5.3 ms per image in the page (decompress 1.6 to 0.9, image 10.3 to 3.3, drawing 1 ms more) |
| **No `ImageBitmap`** of a compact form: the `ImageData` is kept and put on the canvas when the frame is shown | making a bitmap is one more copy of the image by the browser | that copy took 4 ms, about as long as everything else the page does to the frame |
| `putImageData` when the image has the size of the canvas (Resolution 1/1); else a canvas kept for that (`STAGE`), then `drawImage` enlarged | one copy and no scaling at full resolution; the enlarged frame is staged once and reused when only the drawings over it change | with the next line: a frame drawn in 1 ms instead of 5.5 |
| **No forced layout**: the width of the image on the screen is measured once (`rShownW`) and kept until a `ResizeObserver` says the canvas changed | `getBoundingClientRect()` at every frame made the browser lay out the whole page on the spot | 4 ms per frame with the list of a night under the image |
| One connection kept open (HTTP/1.1) instead of one per image | no handshake and no slow start of TCP for each image | 38 to 28 ms per image on a Wi-Fi link |

One limit of the last line, on the machine: a connection silent for 60 s is closed. During a night too the
connection is kept: the image is made by another thread, of a low priority, and not by the thread of the request
([the gate of the page](machine.md#the-gate-of-the-page)).

Frames are asked before they are needed. When a frame is shown, the 5 frames on each side of it are asked at once
(`AROUND`), so that a step with the arrows is drawn immediately; up to 24 frames that came are kept (`CACHE_MAX`),
under a key made of the source, the display settings and the frame number. A change of the settings changes the key:
no old image can come back.

## Live, playback and the images per second

**Live** (a running night followed, or a camera preview). `rLiveLoop` of `navigate.js` asks the newest frame
(`g = -1`) at every period of **refresh**, whether the one before has come or not, with at most `LIVE_PIPE` = 3
images on their way: the machine makes one while another travels, and the link is not idle while the page
decodes. Images are shown in the order asked. Follow the six requests of the picture:

![The live loop: requests 1 to 3 leave at each period; request 4 waits because three are on their way; request 5 comes after request 6 was shown and is dropped](../../assets/diagrams/dev-front-live-loop.svg){ width="100%" }

- Requests 1, 2 and 3 leave on time. Three are then on their way: request 4 waits for one of them to come and
  leaves at once. From there the pace is that of the images, and nothing is caught up.
- Request 5 comes after request 6 was shown: it is older than what the screen shows, and is dropped (`LIVE.seq`,
  `LIVE.shown`).

**Playback.** `rPlayLoop` of `overlays.js` keeps the speed of the night: each frame has the moment it must be
shown. Frames are asked ahead and shown in order. In the picture frame 9 takes 300 ms instead of 100; see how the loop
catches up. It is drawn without the spare time of step 1 and the allowance of step 4, which hide such a delay:

![A playback at 25 frames per second: frame 8 comes early and waits for its time; frame 9 is late; frames 10 to 12, already there, are shown at once after it; frame 13 is late, 14 and 15 are skipped, 16 and 17 are shown in time](../../assets/diagrams/dev-front-playback.svg){ width="100%" }

0. The clock starts when the first frames are ready. As soon as the page has stood on a frame for 0.15 s (`rPrepare`),
   and again when Play is pressed (4 s at most, 2 s without any progress), it asks `/api/replay/ready` until the answer is 1 (`rReady`): the blocks of a
   video are decoded meanwhile, and a bar at the foot of Play says how far that is (`rBar`). Frames read as they are
   are ready at once.
1. A frame is asked early enough to be there in time: its moment, less the time a frame takes to come (`lat`), less one
   refresh and 10 ms, less `SPARE` = 200 ms, so that one that is slow is not seen. `lat` is measured as the playback goes
   (0.8 × the old value + 0.2 × the last frame), on the time this playback waited: a frame the page already had counts for
   nothing, whatever it took to come before.
2. At most `PIPE` = 4 frames are on their way, and `HELD` = 10 on their way or waiting.
3. A frame that comes early waits for its moment; one that comes late is shown at once.
4. The next frame asked is the one after, or, when it would come more than `LATE` = 150 ms after its moment, the first
   that would not: frames are skipped, the clock of the night is kept.

While a frame asked by a move has not come, the image and its details are of the one before: after 0.15 s the details
are greyed and a mark turns over the image (`rStale`, the class `stale`).

**The images per second.** In the picture below (a small ARM machine recording a simulated camera), a running night is
the source (1) and **Live** (2) follows its newest frame; **refresh** (3) is the rate asked. The button beside it (4)
shows what the page really displays, in images per second, with a mark. The line under the timeline gives the size,
the transfer and the time of the image shown (here `12 kB zstd wasm · 34 ms`).

![The Viewer following a running night: the source (1), Live (2), refresh (3) and the images per second with its mark (4)](../../assets/screens/campaign-live-numbered.webp){ width="100%" }

`rRate` of `overlays.js` keeps two lists over a window of 3 s, or of 6 refreshes when that is longer: when each
refresh ended, and when each **new** image was shown. A refresh that brings the frame already shown is no new
image (`rNew` compares the segment and the frame number).

![The measure of the images per second: refreshes and new images over the window, the rate shown, and the three marks at 60 % and 90 % of the rate asked](../../assets/diagrams/dev-front-rate.svg){ width="100%" }

The mark follows the **worse of two ratios**: the new images shown against the rate asked, and the refreshes that ended
against the refreshes asked.

| Mark | The worse of the two | Meaning |
|---|---|---|
| green check | 90 % or more | the rate asked is held |
| yellow triangle | 60 % to 90 % | at the limit |
| red exclamation mark | below 60 % | not held |
| grey dot | fewer than 5 refreshes, or less than 60 % of the window | not judged yet |

Details that matter when you change it:

- A live view cannot show more new images than the camera makes. Asked faster, its new images are compared with the
  frame rate of the camera. Its refreshes are still compared with the refresh asked: a live view that shows every
  image of the camera may carry a yellow triangle.
- When the refreshes themselves come slower than asked (under 87 %), an image takes longer to come than the
  period. The tooltip then says how long and what to choose (a slower refresh, a smaller Resolution, a Transfer
  compress), and a notification says it once per choice when it lasts 2 s.
- The number has a place of constant width (one decimal, 999.9 at most) and is drawn again every 0.5 s at most:
  nothing moves around it.

### Where the time of an image goes

A click on the images per second opens a bubble with the time of one refresh, step by step. The steps of the machine
come with each image (`srv` of `X-Frame-Meta`) and the page times its own. For the wait between `fetch` and the
answer, the page asks the browser (Resource Timing, a `PerformanceObserver` on the requests of `frame.png`): from the
request sent to the first byte back, with the connection opened for it, less the steps of the machine, is the
**latency**. The rest of the wait was spent in the browser, before the request left or before the page took the
answer: the line **wait in the browser**. Without it a request the browser holds back (no connection free, a
computer that is busy) would be read as a slow network. A browser that does not give these times: the whole wait less
the machine is counted as the latency, and the line is not shown.

The picture was measured on the ARM test machine while it recorded a night of a simulated camera (2048 × 1536
`Mono8`, 25 images per second, zstd) and FMDT detected:

![The bubble of the images per second: the time of one refresh on the machine, on the network and in the page](../../assets/screens/campaign-rate.webp){ width="100%" }

| Where | Steps | Together |
|---|---|---|
| machine | read 0.1, decompress and check 4.6, image 1.0, bit planes 2.3, compress 0.8 | 8.8 ms |
| network | latency 12.3, download of 12 kB 1.9 | 14.2 ms |
| this page | wait in the browser 3.3, decompress 0.4, image 1.3, draw 0.3 | 5.3 ms |

- An image took 28.1 ms on average and one was asked every 40 ms: the 25 images per second asked were shown, the
  green check. Up to three are on their way at once, so one that takes longer than 40 ms does not stop the others.
- What is long is what is worth making faster: here the latency of the link, then decompressing.
- The wait in the browser is small here. It comes in bursts: a few seconds later the same page showed 80 ms on that
  line and 15 images per second, with the same machine and the same network.
- 12 kB an image, 2.5 Mbit/s: a simulated sky compresses well. A real one, with its noise, takes more.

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

Campaign offers Outdoor, Indoor and Light (default Outdoor). The Catalog offers Light, Dark (`indoor`) and Night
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
| `notify(level, msg, ms?)` | a toast at the top right (`info`, `ok`, `warn`, `error`), also kept in the notification center of Campaign; while the center is open, no toast: the message is lit in its history |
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
  if (r.error) notify('error', 'Indexer: ' + r.error); else …
```

```js
setDis('#camBtn', off || (run ? 'this camera records a night: it is in use' : …));
```

The Catalog imports `ask`, `notify` and `init as chrome` from `/app/base/core.js`; its own pages use small
`api(path)` and `post(path, body)` functions of `catalog/main.js`, which **throw** on an error (`throw new
Error(j.error || 'error ' + r.status)`), and add the role headers of the page.

## The Catalog's pages

`catalog/main.js` is a small router. The address names the page (it is stable: a publication may cite it), links
change it with `history.pushState`, and `route()` draws the view:

```js
if (p[0] === 'd' && /^v[1-9]\d{0,3}$/.test(p[2] || '')) await versionView(p[1], +p[2].slice(1));
else if (p[0] === 'd' && p[2]) { …; await sessionView(p[1], p[2], …, me); }   // ?g=<frame>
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
(`ctx`: the dataset and session shown) answers `/api/gt`, `/api/gt/save`, `/delete`, `/undo`, `/redo` in the same form
as the server of Campaign, with a history of its own (200 changes per session). The
visitor exports them as a file, imports one, or starts from a copy of the published labels. `node dev/test_layer.mjs`
tests it with an in-memory IndexedDB.

**The timelines** (`catalog/timeline.js`). `overview()` draws the home page: campaigns as bands holding their
datasets, events (showers) behind, over the years; `lanes()` draws a campaign, one line per dataset with its nights.
They are plain HTML links placed in time, so the keyboard and screen readers reach them as the mouse does, with a
bubble for the item under the pointer or the focus, and a zoom (buttons, or Ctrl/⌘ + wheel).

**The map** (`catalog/map.js`). `placesMap()` shows where the campaigns and datasets were recorded: Web Mercator,
dragged with the mouse or a finger, zoomed with its buttons or Ctrl/⌘ + wheel. Tiles come from the `[map]` address of
`catalog.toml` (the only other image source the CSP allows); without one, it draws the land of Natural Earth 1:110m
(`catalog/world.js`, public domain, made by `dev/world_map.py`) under a grid. The pins are HTML.

**The globe** (`catalog/globe.js`). The "3D" view of the map: the Earth in WebGL, no library. One sphere, a
texture drawn from the same `LAND`, a little light; zoomed in, a second texture is drawn for the region seen only, at
the screen's resolution. `project(lat, lon, st)` tells `map.js` where to put each HTML pin, or `null` on the far
side. Without WebGL, `makeGlobe()` returns `null` and the flat map stays.

## What the browser keeps

Nothing a night needs is kept in the browser: a page can be closed at any time. `localStorage` holds only the
comfort of one browser:

| Page | What is kept |
|---|---|
| both | the theme and the interface size (`ui_settings`); the display choices of the viewer: compression of the transfer, the two refresh choices, opacity of what is drawn, layout of the panels, filters of the list |
| Campaign | the refresh period of the page; the choices of the Start form (the FMDT preset is kept **per camera**); the name that signs the labels in open mode (`op_name`); the sounds; red light and dimming |
| Catalog | its own `catalog_*` keys: the labels shown, the name and e-mail typed with a proposal, the view of the map; with `--dev-roles`, the role and the account played |

Most go through `store` of `base/theme.js`, which never throws when the browser refuses its storage; some modules
(`start/form.js`, `start/camera.js`, the Catalog's pages) call `localStorage` themselves. The visitor's own
labels are not there but in IndexedDB ([above](#the-catalogs-pages)).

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
- **Look at it** in the demos (`dev/run.sh`, `catalog.py serve … --dev-roles`), in **every theme** (Outdoor, Indoor and Light
  in Campaign; Light, Dark and Night in the Catalog) and at a large and a small interface size: the bench does not
  look at the screen.
