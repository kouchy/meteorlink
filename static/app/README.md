# The script of the page

The page (`../index.html`) loads one module, `main.js`, which imports all the others. Nothing is built: the files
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

`python3 dev/check_page.py` checks the rule, the names (used but not imported, imported but not exported), and that
`main.js` imports every module and calls every `init()` once.

## In practice

- A new function or constant used by another file: write `export` in front of it, and import it where it is used.
- A variable that another file must change: an imported name cannot be assigned, so the file that declares it
  exports a setter (`setST`, `setPHASE`, `setDEF`, `setDEMOI` in `core.js`, `setMInit` in `start/presets.js`).
- A new listener, or anything to do once at start: in the `init()` of the file.
- A new file: import it in `main.js`, at its place in the list, and call its `init()` if it has one.
- From the console of the browser, the names of the modules are not reachable; `main.js` gives a few on purpose
  in `window.__meteorlink` (used by the regression bench).

## Files

| file | what |
|---|---|
| `core.js` | `$`, `esc`, `api`, notifications, confirmation dialog, disabled buttons, black level and calibration helpers |
| `datetime.js` | date and time picker drawn by the page |
| `machine.js` | Machine tab: audio, Bluetooth, indexer, checks, network, sound mixer |
| `shell.js` | tabs, `store`, theme, colours read from the theme, introductions of the tabs |
| `roles.js` | operator / observer, people connected, login, settings bubble |
| `monitor/status.js`, `monitor/end.js` | Monitor tab: status poll, tiles, charts; end of the mission |
| `sounds.js` | meteor chime, bank of sounds, mixer of this browser |
| `availability.js` | what is possible now (buttons disabled with their reason), external disks |
| `header.js` | full screen, clock |
| `start/form.js`, `start/demo.js`, `start/presets.js`, `start/kind.js`, `start/options.js` | Start tab |
| `logs.js` | Logs tab |
| `replay/source.js`, `load.js`, `list.js`, `draw.js`, `overlays.js`, `navigate.js`, `groundtruth.js`, `panels.js` | Camera / Replay tab |
| `clip.js` | meteor clip player |

Checks before a commit: `python3 dev/check_page.py` and the regression bench (`dev/regress/`).

Still to do: the modules depend on each other in circles (61 links go "backwards"). The Replay is to be untied
from the tabs that drive the mission, so that the catalogue can use it alone.
