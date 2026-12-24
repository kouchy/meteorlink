# Guide for coding agents

MeteorLink records meteor cameras through the night (MeteorLink Campaign) and publishes the recordings as datasets
(MeteorLink Catalog). Read `docs/dev/structure.md` and `docs/dev/testing.md` first; the user documentation is in
`docs/`, built with Zensical (`zensical.toml`).

## Rules that protect the data

- **Never write in a recorded night.** Readers open files for reading only. A night is precious and cannot be
  recorded again.
- **Never start an acquisition, FMDT, the night runner (`nightrun.py`, `meteorlink-night@*.service`) or a camera**, and never deploy to the field machine, unless the
  person you work for asks for exactly that.
- **Never delete** a night, a dataset, a catalog folder or a log. Use the demos and temporary folders for tests.
- No disk name, night, user or absolute path in the code: they come from the command line or the configuration.

## Layout and layers

- `meteorlink/recording/` reads nights and is shared: it imports only itself and `meteorlink.core`.
- `meteorlink/catalog/` never imports `meteorlink.campaign` nor `meteorlink.machine`.
- A camera is a driver in `drivers/`, a separate program (`docs/dev/camera-drivers.md`): Campaign knows no camera.
- Where a file of a night is: only `meteorlink/recording/layout.py` knows (`docs/users/night-layout.md`).
- `static/app/base` < `static/app/replay` < the rest of `static/app`: a module imports only its layer and those
  before it; outside its `init()` a module only declares.
- The Catalog serves only the files listed in `STATIC_FILES` (`meteorlink/catalog/web.py`): a new file of the page
  must be added there.

## Checks to run

```bash
python3 dev/check_names.py          # names and layers of the Python code
python3 dev/check_page.py           # the scripts of the page of Campaign and the modules the Catalog shares
python3 -B dev/test_catalog.py      # and the test suite of what you changed (see docs/dev/testing.md)
```

Every suite ends with its verdict (`N checks, M failed`, `N tests, M failed`, `N passed, M failed`,
`M failure(s)`, or the `OK` / `FAILED` of `unittest` for `dev/test_units.py`) and exits with 0 only when nothing
failed. Do not commit while one fails; do not weaken a check to make it pass. `check_page.py` needs Node.js.

## Conventions

- Code, comments, commit messages and documentation in English. Comments say *why*.
- Each module starts with a docstring: its role, what it may not do, a short example. The API reference of the
  documentation is read from the docstrings: keep them true.
- Python: standard library and numpy; any other package optional, with its reason in `requirements.txt`.
- Browser: plain ES modules, no build step, no resource from another site; colours and sizes only from
  `static/ui/tokens.css` (`var(--…)`, `rem`); check every theme (outdoor and indoor in Campaign; light too in
  the Catalog).
- Files of state are written atomically (temporary file, then rename). Errors are answered as
  `{"error": "..."}` and shown by the page.
- A route that changes something is protected by default (Campaign: operators; Catalog: `POST_NEEDS` and
  `accounts.CAN`).
- Update the documentation of a route, a format or a command in the same commit as the change.
