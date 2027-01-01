# Structure and conventions

## The repository

```text
campaign.py               MeteorLink Campaign: serve, set-operator-password
catalog.py                MeteorLink Catalog: check, fingerprint, index, serve, run-requests
nightrun.py               the night runner, started by Campaign in its own systemd unit
tools/                    command line tools, thin entry points into the package
  segz.py                 compressed raw segments (.binz)
  logz.py                 FMDT per-frame logs (.logz)
  keeper.py              the keeper of a launch (witness mode removes nothing)
  ageing.py              what the ageing of the nights has to do (prints it), and the program that does it
  encoder.py             the encoder of a night (the raw file of an event or of a segment replaced by a checked video)
  catchup.py             a second look of FMDT at frames of the segments (removes nothing)
  night.py                the folder of a night: migrate to layout 3
meteorlink/               the Python package
  core.py                 configuration, JSON files written atomically, commands
  roles.py  web.py        Campaign: roles, HTTP routes (docs/dev/api.md)
  recording/              reads a recorded night (shared by both applications)
    segz.py  logz.py      the code of the two tools above; layout.py: of night.py
    launches.py           the record of each start of the driver, and the segments of each launch
    removed.py            the register of the segments whose images were removed (read)
    events.py             an event: frames copied out of the segments as they are, written, read and checked
    encode.py             a file of raw frames encoded in a checked video (docs/video-format.md); removes nothing
    vidseg.py             a segment or an event that is such a video: listed with the others, read frame by frame through ffmpeg
    extract.py            the frames of a passage in a ZIP (bin, binz, FITS), with their times and metadata; those of a video are decoded
    ageing.py             the events of a night encoded once they are old or the disk short of room
    clips.py              the clip of an object, made when it is opened and kept in the state folder
    metadata.py           what is known of a passage taken away: metadata.json (docs/metadata-format.md)
    fmdtlog.py            the log FMDT writes for each frame, and the options of a run that change what it means
    keep.py               which frames are kept when only the meteors are: the decisions, nothing read nor written
    keeper.py             the keeper of a launch: writes its events, tells what could go; removes nothing in witness mode, the default
    encoder.py            the raw file of an event, or of a closed segment, replaced by a checked video, for the launches that asked for it
    encoded.py            the register of the segments that were encoded (recording/encoded.jsonl)
    catchup.py            a second look of FMDT: frames of the segments given again to a run of FMDT of its own
    fastpix.c  native.py  the slow steps of the decoding, in C (optional)
  campaign/               drives a night: drivers, night runner, FMDT, checks, status
    keepkey.py            the trial key of the keeper: a night recorded in full with a witness keeper
    ageing.py             what a start asks of the ageing of its events; and the turns taken at it between the nights
    making.py             the videos and the ZIPs made for a page before it downloads them: how far, stopped, kept for a while
    codec.py              Codec, as Start asks it: videos in the place of the raw files; the speed of the encoder measured
    keepmode.py           Keep = Meteors only, as Start asks it: its settings, when it is refused
    keepleft.py           the buffer a night of that mode kept when it did not reach its end: the list, its removal
    diskspeed.py          how fast the disks of the nights read and write, measured when a disk is mounted (Monitor, Disk free)
  machine/                the computer: network, audio, time source, processor, power
  catalog/                MeteorLink Catalog: index, site, accounts, proposals, runner
static/                   the browser side, served as it is (no build step)
  index.html              the page of Campaign
  catalog.html            the page of the Catalog
  ui/                     design tokens, styles, icons, settings (both applications); install/: the page as an
                          application of a phone (manifest, icons made by dev/make_icons.py)
  app/                    Campaign; base/ and replay/ are shared with the Catalog
    vendor/               third-party code: the zstd decoders (docs/dev/choices.md)
  catalog/                the Catalog's own pages
drivers/                  camera drivers, separate programs (docs/dev/camera-drivers.md)
  common/mldriver.py      the shared part of the drivers written in Python
  basler/                 Basler cameras: basler_acquire (C++, pylon), its driver
  demo/  v4l2/            videos played as a camera; USB webcams on Linux
presets/fmdt/             the FMDT presets shipped, one JSON file each
dev/                      tests, checks, demo servers (docs/dev/testing.md)
  zstd_wasm/              the source of static/app/vendor/zstd.wasm, and its build script
  regress/                the regression bench of the interface
docs/                     this documentation; assets/diagrams, assets/screens
zensical.toml             the configuration of the documentation site (Zensical)
includes/abbreviations.md the acronyms and their tooltips, on every page
overrides/main.html       the one change to the theme: the title of the home page
install/                  installation of a machine (Ubuntu 26.04), and its removal
scripts/start_dashboard.sh  Campaign as a service of the user
system/                   service files, the programs run as root, an nginx example
.github/                  the workflows, the issue and pull request templates
requirements.txt          the Python packages besides the standard library, and why
requirements-docs.txt     what builds the documentation site
```

Three things are made on a machine and are not in the repository: `meteorlink/recording/fastpix.so`, the C module
built by the installer; `basler_acquire` and `bin2binz` in `drivers/basler/`, built by its `Makefile`; and
`site/`, the documentation site once built.

## Layers

The package is in layers, and **an import never goes up**:

![The layers of the package, from meteorlink.core at the bottom to meteorlink.web at the top; the Catalog, on the side, imports recording and core](../assets/diagrams/dev-layers.svg){ width="100%" }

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

**Data are read-only.** While a night is recorded, the night runner and what it starts (the driver,
[FMDT](https://github.com/alsoc/fmdt), the packing of its logs) write in its folder. Afterwards the applications write
only two things there, both by Campaign: the ground truth (`ground_truth/`), and `trajectories.json` next to an FMDT
run, the tracks read once from its per-frame logs. The recorded frames are never changed; the tools a person runs
(`tools/`) are apart. A reader opens files for reading only; the Catalog writes only in its own folder.
`dev/test_catalog.py` checks that the data folder is byte-identical after a walk through every address of the
Catalog.

**A folder of the nights that is read only is never written.** The operator marks it in Machine → Disks and folders
(*write* not ticked). Every program of MeteorLink asks one question before it writes, creates or removes anything in
a night, `disks.read_only(path)` (through `host.read_only` in `recording`), each time, never from a value kept: the
Viewer for the labels and the trajectories, the page for a new folder, the night runner at each of its starts, the
tools of `tools/`. [How it is done](campaign-internals.md#a-folder-that-is-read-only). `dev/test_readonly.py` checks,
for each of them, that the tree of such a folder is byte-identical before and after.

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
