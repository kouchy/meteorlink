# Structure and conventions

## The repository

```text
meteorlink/                 the repository
  campaign.py               MeteorLink Campaign: serve (the dashboard of the night), set-operator-password
  catalog.py                MeteorLink Catalog: check, fingerprint, index, serve, run-requests
  nightrun.py               the night runner, started by Campaign in its own systemd unit; the code is campaign/nightrun.py
  tools/                    command line tools, each a thin entry point into the package (tools/README.md)
    segz.py                 the compressed raw segments (.binz); the code is recording/segz.py
    logz.py                 the FMDT per-frame logs (.logz); the code is recording/logz.py
    night.py                the folder of a night: migrate (layout 1 or 2 to layout 3); the code is recording/layout.py
  meteorlink/               the Python package
    core.py                   shared state and helpers: configuration, JSON files written atomically, commands
    roles.py  web.py          Campaign: roles (operator, observer) and the HTTP routes (docs/dev/api.md)
    recording/                reads a recorded night: formats, frames, replay, tracks, ground truth (shared)
      fastpix.c  native.py      the slow steps of the decoding, in C (optional: built by install.sh, loaded by native.py)
    campaign/                 drives a night: the drivers, the night runner, FMDT and its presets, checks, status
      clipenc/ffmpeg            put before ffmpeg in the PATH of FMDT: its clips are encoded aside, FMDT does not wait
    machine/                  the computer itself: network and its roles, audio, sounds, time source, processor and
                              the cores kept for the cameras, power
    catalog/                  MeteorLink Catalog: index, site, accounts, downloads, proposals, runner
  static/                   the browser side, served as it is (no build step)
    ui/                       design tokens, shared styles, icons, settings (both applications)
    app/                      Campaign; app/base and app/replay are shared with the Catalog
      vendor/                   third-party code kept in the repository: the zstd decoders (docs/dev/choices.md)
    catalog/                  the Catalog's own pages: home, timeline, map, globe, viewer, first installation
    index.html  catalog.html  the two pages
  drivers/                  camera drivers (separate programs, docs/dev/camera-drivers.md)
    common/mldriver.py        the shared part of the drivers written in Python
    basler/                   Basler cameras: basler_meteor_night (C++, pylon) and its driver
    demo/  v4l2/              videos played as a camera; USB webcams on Linux
  presets/fmdt/             the FMDT presets shipped with MeteorLink, one JSON file each
  dev/                      tests, static checks, demo servers, regression bench (docs/dev/testing.md)
    zstd_wasm/                the source of static/app/vendor/zstd.wasm and the script that builds it
    regress/                  the regression bench of the interface
  docs/                     this documentation, in Markdown; assets/diagrams (SVG) and assets/screens (screenshots)
  zensical.toml             the configuration of the documentation site (Zensical)
  includes/abbreviations.md the acronyms and their tooltips, added to every page of the documentation
  overrides/main.html       the one change to the theme of the documentation: the title of its home page
  install/                  installation of a machine (Ubuntu 26.04), and its removal
  scripts/start_dashboard.sh  Campaign as a service of the user: install, start, stop, status, logs
  system/                   service files, the root programs of the time source, of the processor and of the power
                            measure, the chrony script for the NTP servers a network gives, an nginx example
  .github/                  the workflows (tests; this documentation, built and published), issue and pull request templates
  requirements.txt          the Python packages besides the standard library, each with its reason
  requirements-docs.txt     what builds the documentation site
  README.md  CHANGELOG.md  CONTRIBUTING.md  AGENTS.md  LICENSE  SECURITY.md  CODE_OF_CONDUCT.md  CITATION.cff
```

Two things are made on a machine and are not in the repository: `meteorlink/recording/fastpix.so`, the C module
built by the installer, and `site/`, the documentation site once built.

## Layers

The package is in layers, and **an import never goes up**:

```mermaid
flowchart BT
  core[meteorlink.core] --> recording[meteorlink.recording]
  core --> machine[meteorlink.machine]
  recording --> machine
  recording --> campaign[meteorlink.campaign]
  machine --> campaign
  recording --> catalog[meteorlink.catalog]
  campaign --> web[meteorlink.web, meteorlink.roles]
  machine --> web
  recording --> web
```

An arrow goes from a module to one that may import it.

- `meteorlink.recording` reads recorded nights and must work without the rest: it imports only itself and
  `meteorlink.core`. What it needs from an application comes through `recording/host.py`.
- `meteorlink.catalog` never imports `meteorlink.campaign` nor `meteorlink.machine`: the Catalog runs on a server
  with no camera. Its routes are in `meteorlink/catalog/web.py`.
- `meteorlink.machine` imports `meteorlink.core` and one module of the recordings, `recording.layout` (the sounds need
  the folder of a night). What it needs from the campaign (is a night running?) is handed to it by `campaign.py`.
- `meteorlink.web` and `meteorlink.roles` are Campaign's HTTP side, above everything else; nothing imports them
  but `campaign.py` (and `web`, which imports `roles`).
- The camera drivers (`drivers/`) are separate programs: they never import the package, and the package talks to
  them only through their command line ([camera drivers](camera-drivers.md)).
- On the browser side, the modules of `static/app` are in three layers too: `base/` (helpers and state),
  `replay/` (shows and labels a night), the rest (drives the campaign). A lower layer reaches a higher one only
  through a hook of `base/hooks.js`.

`dev/check_names.py` refuses the two imports that matter most (`meteorlink.recording` may import only itself and
`meteorlink.core`; `meteorlink.catalog` only itself, `meteorlink.core` and `meteorlink.recording`), any relative import
in these two packages and any cycle of imports at load time. The other rules above are kept by review, not by a
tool. `dev/check_page.py` checks the layers of the browser side. Run both before every commit
([tests and checks](testing.md)).

## Conventions

**Language.** Code, comments, commit messages and this documentation are in English.

**Comments say why.** Each module starts with a docstring that says its role, what it may and may not do, and a
short example; a function's docstring says what it gives and what it refuses. Comments explain the reason of a
choice, a limit, a case that once went wrong.

**Data are read-only.** Nothing in MeteorLink writes in a recorded night except the acquisition, [FMDT](https://github.com/alsoc/fmdt) during the
night and the ground truth store. A reader opens files for reading only; the Catalog writes only in its own folder.
`dev/test_catalog.py` checks that the data folder is byte-identical after a walk through every address of the
Catalog; Campaign has no such test yet.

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
