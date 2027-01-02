# The script of the page

The page (`../index.html`) loads one module of this folder, `main.js`, which imports all the others. Nothing is built: the files
are served as they are.

## The one rule

**Outside its `init()` function, a module only declares**: its imports, its functions, and constants or variables
whose value depends on nothing that can change (no call, no read of the page, of the storage of the browser or of a
value of another module). What must run when the page starts (listeners, first drawing, values read from the
storage) is in `export function init()`, and `main.js` calls the `init()` of every module, in a fixed order.

Why: these modules import each other in circles (the tabs call each other). A function imported in a circle is
harmless, a value computed while a module loads is not: it depends on which module loaded first. With the rule,
nothing is computed while the modules load, so their order never matters; the only order left is the one written
in `main.js`, which is the order in which the page has always started.

## Three layers

| layer | what | may import |
|---|---|---|
| `base/` | helpers and state shared by everything; knows nothing of the tabs | `base/` |
| `replay/` | shows and annotates a recorded night; knows nothing of the night in progress | `base/`, `replay/` |
| the rest | drives the campaign: Monitor, Start, Machine, Logs, camera preview, roles, sounds, the tabs | everything |

What a lower layer needs from a higher one is a **hook** of `base/hooks.js`: `up.updActions()`, `up.previewInfo()`...
`main.js` gives every hook before anything runs. A hook that is not given does nothing: `replay/` can be loaded
without the campaign (this is what MeteorLink Catalog does: `../catalog/viewer.js` gives the hooks it needs).

`python3 dev/check_page.py` checks the rule of `init()`, the layers, the hooks (declared, given, used), the names
(used but not imported, imported but not exported), and that `main.js` imports every module and calls every
`init()` once.

## In practice

- A function moved to another file, or newly used by another file: run `python3 dev/check_page.py --fix-imports`.
  It rewrites the `import` lines and the `export` keywords from what each file uses. Nothing to edit by hand.
- A variable that another file must change: an imported name cannot be assigned, so the file that declares it
  exports a setter (`setST`, `setPHASE`, `setDEF`, `setCUR_TAB` in `base/core.js`, `setMInit` in
  `start/presets.js`).
- A new listener, or anything to do once at start: in the `init()` of the file.
- A new file: import it in `main.js`, in its layer, and call its `init()` if it has one.
- `replay/` needs something of the campaign: declare a hook in `base/hooks.js`, call `up.name()`, give it in
  `main.js`. If the function is generic, move it down to `base/` instead.
- From the console of the browser, the names of the modules are not reachable; `main.js` gives a few on purpose
  in `window.__meteorlink` (used by the regression bench).

## Files

| file | what |
|---|---|
| `base/core.js` | `$`, `esc`, `api`, state of the page (`ST`, `DEF`, tab shown...), notifications, confirmation dialog, disabled buttons, bubbles |
| `base/level.js` | Standard / Advanced: how much of the page is shown |
| `base/theme.js` | `store`, colours and sizes read from the theme |
| `base/refresh.js` | `every`, `refreshS`: the refresh period of the page (⚙) |
| `base/datetime.js` | date and time picker drawn by the page |
| `base/hooks.js` | what the lower layers ask of the campaign |
| `replay/source.js`, `load.js`, `merge.js`, `list.js`, `draw.js`, `overlays.js`, `navigate.js`, `groundtruth.js`, `panels.js`, `markup.js`, `marks.js`, `passage.js`, `video.js` | a recorded night: frames, timeline, list of objects, ground truth; the HTML of the viewer (one copy for both applications); the video of an extract |
| `vendor/fzstd.js`, `vendor/zstd.wasm` | third-party zstd decoders of the frames, with their licences; loaded by `replay/overlays.js` when asked |
| `preview.js` | what the Viewer tab shows of the campaign itself: the camera preview |
| `shell.js` | the tabs, the introductions of the tabs |
| `roles.js` | operator / observer, people connected, login, settings bubble |
| `monitor/status.js`, `monitor/meteors.js`, `monitor/end.js` | Monitor tab: status poll, tiles, charts; the last meteors; end of the night |
| `sounds.js` | meteor chime, bank of sounds, mixer of this browser |
| `machine.js` | Machine tab: audio, Bluetooth, indexer, checks, network and the roles of its interfaces, sound mixer |
| `cpu.js` | Machine tab: the speed of the processor, the cores kept for the acquisitions |
| `phone.js` | under 700 px: tables as cards, explanations on a long press, the gestures of the timeline (rules: `ui/phone.css`) |
| `storage.js` | Machine tab: disks and folders of the nights, the time zone of the site (shown in the section Site) |
| `timesource.js` | Machine tab: the time source (GPS, Internet or Manual), the clock set by hand |
| `availability.js` | what is possible now (buttons disabled with their reason), external disks |
| `header.js` | full screen, clock |
| `start/form.js`, `tabs.js`, `drivers.js`, `presets.js`, `kind.js`, `options.js`, `camera.js`, `codec.js`, `ageing.js` | Start tab; `ageing.js`: what becomes of the events later; `tabs.js`: a tab per camera; `drivers.js`: the cameras and the settings their drivers declare; `camera.js`: black level and compression measured on the camera; `codec.js`: raw files or 8-bit videos, and the speed of the encoder measured |
| `logs.js` | Logs tab: the table of the services and of their programs, where a log is chosen, and its text |
| `logfmt.js` | the text of a log laid out: entries, levels, what stands out (no page: `dev/test_logfmt.mjs`) |
| `clip.js` | meteor clip player |
| `making.js` | a video or a ZIP being made: how far it is, in the Download block or in a bubble, then its download |
| `proposal.js` | labels proposed by somebody else, compared with the ground truth |
| `download.js` | the Download block of the Viewer: what is selected, and a video, the frames, the labels or the metadata of it |

Checks before a commit: `python3 dev/check_page.py` and the regression bench (`dev/regress/`).

Still to do:
- inside `replay/` and inside the campaign, modules still import each other in circles (harmless with the rule of
  `init()`, but they hide what depends on what);
- `replay/` still knows the kinds of sources of the campaign (`preview`, `demo`) in its `if`s, and its list of
  sources comes from the server of the campaign: to be put behind one "source" object (the Catalog works around it
  with its hooks).
