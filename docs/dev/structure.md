# Structure and conventions

## The repository

```text
meteorlink/                 the repository
  campaign.py               MeteorLink Campaign: serve (the dashboard of the night), set-operator-password
  catalog.py                MeteorLink Catalog: check, fingerprint, index, serve, run-requests
  segz.py  logz.py          command line tools of the formats (raw segments, FMDT logs)
  night.py                  the folder of a night: migrate (layout 1 to layout 2); the code is review/layout.py
  nightrun.py               the night runner, started by Campaign in its own systemd unit; the code is campaign/nightrun.py
  meteorlink/               the Python package
    core.py                   shared state and helpers: configuration, JSON files written atomically, commands
    roles.py  web.py          Campaign: roles (operator, observer) and the HTTP routes
    review/                   reads a recorded night: formats, frames, replay, tracks, ground truth (shared)
    campaign/                 drives a night: the drivers, the night runner, FMDT and its presets, checks, status
    machine/                  the computer itself: network, audio, time source
    catalog/                  MeteorLink Catalog: index, site, accounts, downloads, proposals, runner
  static/                   the browser side, served as it is (no build step)
    ui/                       design tokens, shared styles, icons, settings (both applications)
    app/                      Campaign; app/base and app/replay are shared with the Catalog
    catalog/                  the Catalog's own pages: home, timeline, map, globe, viewer
    index.html  catalog.html  the two pages
  drivers/                  camera drivers (separate programs, docs/dev/camera-drivers.md)
    common/mldriver.py        the shared part of the drivers written in Python
    basler/                   Basler cameras: basler_meteor_night (C++, pylon) and its driver (formerly basleracq)
    demo/  v4l2/              videos played as a camera; USB webcams on Linux
  presets/fmdt/             the FMDT presets shipped with MeteorLink, one JSON file each
  dev/                      tests, static checks, demo servers, regression bench
  docs/                     this documentation (Zensical); zensical.toml at the root
  install/                  installation of a machine (Ubuntu 26.04), and its removal
  system/                   service files, polkit rules, an nginx example
```

## Layers

The package is in layers, and **an import never goes up**:

```mermaid
flowchart BT
  core[meteorlink.core] --> review[meteorlink.review]
  review --> campaign[meteorlink.campaign]
  review --> catalog[meteorlink.catalog]
  core --> machine[meteorlink.machine]
  machine --> campaign
```

- `meteorlink.review` reads recorded nights and must work without the rest: it imports only itself and
  `meteorlink.core`. What it needs from an application comes through `review/host.py`.
- `meteorlink.catalog` never imports `meteorlink.campaign` nor `meteorlink.machine`: the Catalog runs on a server
  with no camera.
- On the browser side, the modules of `static/app` are in three layers too: `base/` (helpers and state),
  `replay/` (shows and labels a night), the rest (drives the campaign). A lower layer reaches a higher one only
  through a hook of `base/hooks.js`.

`dev/check_names.py` and `dev/check_page.py` check these rules: run them before every commit.

## Conventions

**Language.** Code, comments, commit messages and this documentation are in English.

**Comments say why.** Each module starts with a docstring that says its role, what it may and may not do, and a
short example; a function's docstring says what it gives and what it refuses. Comments explain the reason of a
choice, a limit, a case that once went wrong.

**Data are read-only.** Nothing in MeteorLink writes in a recorded night except the acquisition, FMDT during the
night and the ground truth store. A reader opens files for reading only; the Catalog writes only in its own folder.
A test checks that the data folder is byte-identical after a run of each application.

**Generic code.** No disk name, night, user or path is written in the code: they come from the command line, the
configuration or the files of the night.

**Files written atomically.** A state or description file is written to a temporary file, then renamed: a crash
never leaves half a file.

**Errors are said.** A route answers `{"error": "..."}` with a status that fits; the page shows it. A refused
action changes nothing.

**Interface.** Colours and sizes only from the tokens (`var(--…)`, `rem`), never a raw colour or `px` in a
component. Every control is reachable with the keyboard and has a label. A module of `static/app` only declares
outside its `init()`.

**Commits.** One change per commit, its message says what and why; the tests and the static checks pass before it.
