# static/app — the scripts of the page

The page (`../index.html`) asks for one script, `app.js`: the server puts these files end to end, in the order of
`ORDER` (`appjs.py`), and announces each one by a comment line. They make **one script with one global scope**, as
when they were a single file: a file may use anything the others define. The order only matters for what runs while
the script loads (a statement outside any function).

Why not one `<script>` per file: an answer of the server could arrive between two files and call a function that is
not loaded yet. A new file must be added to `ORDER` (`check_page.py` reports a file that is not).

| file | what |
|---|---|
| `core.js` | `$`, `store`, `esc`, `api`, notifications, confirmation dialog, disabled buttons, black level and calibration helpers |
| `datetime.js` | date and time picker drawn by the page |
| `machine.js` | Machine tab: audio, Bluetooth, indexer, checks, network, sound mixer |
| `shell.js` | tabs, theme, colours read from the theme, introductions of the tabs |
| `roles.js` | operator / observer, people connected, login, settings bubble |
| `monitor/status.js`, `monitor/end.js` | Monitor tab: status poll, tiles, charts; end of the mission |
| `sounds.js` | meteor chime, bank of sounds, mixer of this browser |
| `availability.js` | what is possible now (buttons disabled with their reason), external disks |
| `header.js` | full screen, clock |
| `start/form.js`, `start/demo.js`, `start/presets.js`, `start/kind.js`, `start/options.js` | Start tab |
| `logs.js` | Logs tab |
| `replay/source.js`, `load.js`, `list.js`, `draw.js`, `overlays.js`, `navigate.js`, `groundtruth.js`, `panels.js` | Camera / Replay tab |
| `clip.js` | meteor clip player |

Checks before a commit: `python3 devdemo/check_page.py` (syntax, names used but defined nowhere) and the regression
bench (`devdemo/regress/`).

Next step: real modules (`import` / `export`), one file at a time, so that each file says what it needs.
