# Tests and local demos

Everything below runs on a laptop (macOS or Linux): no camera, no [FMDT](https://github.com/alsoc/fmdt), no LDAP server. Python 3.11
is the oldest version the code is written for (`tomllib`); GitHub runs the suites on 3.11 and on 3.14.

## Set up

```bash
python3 -m venv ~/.venvs/meteorlink                        # once; Python 3.11 or newer
~/.venvs/meteorlink/bin/pip install -r requirements.txt    # once, and again when requirements.txt changes
PY=~/.venvs/meteorlink/bin/python
```

Optional tools, found on the `PATH`: **ffmpeg** and **ffprobe** (the videos, the demo and webcam drivers) and
**Node.js** (the check of the page, the tests of the visitor's labels and of the WebAssembly decoder), a **C compiler**
(`cc`, for the test of the C module of the decoding). What happens without them is in the last column of the tables
below.

## The test suites

Each test is a plain script, run from the root of the repository:

```bash
$PY -B dev/test_segz.py        # one suite; -B: no __pycache__ written in the repository
```

It prints one line per check or per test and its last line is the verdict: `N checks, M failed`,
`N tests, M failed`, `N passed, M failed` or `M failure(s)` (`dev/test_units.py`, made with `unittest`: `OK` or
`FAILED`). The exit status is 0 only when nothing failed. Every
suite works in temporary folders and with stand-ins for the camera, FMDT, the disks, NetworkManager and LDAP: none
touches a recorded night or the system.

Find what you changed in the left column of the tables below, and run its suite. The last column says what a suite
needs beyond Python; an empty one means nothing.

### Recordings: formats, frames, viewer (`meteorlink/recording`)

| Suite | Checks | Needs |
|---|---|---|
| `dev/test_segz.py` | the `.binz` format: write, read, verify, recover, damaged files, the command line; the segments as the dashboard reads them; the check that a folder may be read, made again in the background (`review.night_allowed`) | a codec whose library is missing is said skipped |
| `dev/test_logz.py` | the `.logz` format: the same, and `pack-night` | |
| `dev/test_display.py` | the image of a frame in the pages: with numpy, the same bytes as the pure Python way; the compact form (bit planes) gives the same pixels as the PNG; the C module (`fastpix.c`), built here with and without zstd, gives the same bytes as Python and refuses a damaged frame | numpy (without it: nothing to compare, exit 0); a C compiler for the part on the C module |
| `dev/test_wasm.py` | `static/app/vendor/zstd.wasm` run in Node.js: the grey image it makes of the compact form of a frame, for every shape of frame, and what it refuses | Node.js and Python 3.14 (else it says it did not run) |
| `dev/test_live_tail.py` | the newest frame of a night being written (`replay.Night.refresh_tail`): a frame that comes is seen at once, a new segment within a tenth of a second; a night asked again and again is looked at whole only when something came into its folders (`Night.refresh`) | |
| `dev/test_trajectories.py` | the trajectories of a finished FMDT run built again from `frame_logs.logz` when `trajectories.json` is missing; nothing saved from a cut or damaged file | |
| `dev/test_follow.py` | the detections of a night followed by a page: the machine sends only what changed (`review.Followed`), and the page ends with the list of the machine (`static/app/replay/merge.js`, run by node on those answers) | Node.js |
| `dev/test_listing.py` | the list of the detections of a night going on, kept from one request to the next (`replay.Listing`, `FrameLogReader.changed`, `review.Followed`): at each step of a made-up run it is the list made from nothing, a request looks at a few tracks only, a track given is never changed; a request lists each folder of the night once (`layout.Paths.looked`), with what `glob` gave before | |
| `dev/test_night.py` | `tools/night.py migrate`: the skeleton of a night of layout 1 (4 sessions, 154 FMDT runs) moved into layout 2 then 3 and back, byte for byte; a migration interrupted then finished or undone; the refusals (name taken, files still written, a process holding the night); the name of a night by the time zone of the site | |
| `dev/test_rms.py`, `dev/test_formats_video.py`, `dev/test_video.py` | the RMS and video readers, the MP4 extracts | ffmpeg (without it: `test_formats_video` is skipped, `test_video` and `test_rms` run fewer checks) |
| `dev/test_proposal.py` | proposals of labels (shared by Campaign and the Catalog) | |

### Campaign: cameras and the night (`drivers`, `meteorlink/campaign`)

| Suite | Checks | Needs |
|---|---|---|
| `dev/test_drivers.py` | the camera drivers: the demo driver on small videos made by ffmpeg, the V4L2 driver on a fake sysfs and fake `ffmpeg`, `ffprobe`, `v4l2-ctl`, its direct reader on a fake kernel, the Basler driver around a fake `basler_meteor_night`; the folders written, segments (raw, zstd, lz4) read back, `.csv`, session file, status lines, FMDT stream, signals, exit statuses | ffmpeg (without it: the tests on videos are marked `skip`) |
| `dev/test_nightrun.py` | the night runner with fake drivers and a fake FMDT: to its end, stopped, a driver that fails or refuses, the FMDT crash loop given up, live values and pause, a crash of the runner (resumed), a reboot (resumed or not; a disk and a camera that come late, a disk that never comes, a stop while waiting), a shutdown, the per-frame logs packed after each run, the time log, without FMDT (a long suite: one test waits about 30 s between the starts of FMDT, as a real night does) | |
| `dev/test_clipenc.py` | the relay that encodes the clips of FMDT aside (`campaign/clipenc/ffmpeg`), with a slow stand-in for ffmpeg: FMDT is not kept waiting, same clip, one encoding at a time, a video too long for the memory goes directly | |
| `dev/test_disks.py` | the disks and folders of the nights (`lsblk` and `udisksctl` simulated) | |
| `dev/test_units.py` | the state of the systemd units (Logs), the disk of a night that is not mounted, a last night deleted since, the folders being recorded as the Viewer asks them (`night.recording_outs`: what `current_nights()` says, no process looked at), the GPS receiver found by the installer (on pseudo terminals), the curve of the power (means, steps of 15 s, the last hour) | |
| `dev/test_optional.py` | the pre-flight checks and the time source on machines with and without a GPS, chrony, FMDT | |
| `dev/test_bare.py` | Campaign on a machine that has Python alone (empty `PATH`, `python3 -S`): every route answers, nothing is an error, a camera made for the test records a night without detection | |

### Campaign: the server and the page (`meteorlink/web.py`, `roles.py`, `static`)

| Suite | Checks | Needs |
|---|---|---|
| `dev/test_connection.py` | the connections of the dashboard: several requests on one, closed with the answer after a refused POST, a failure, a silence; kept by the images decoded during a night | |
| `dev/test_roles.py` | the roles of Campaign (`meteorlink/roles.py`): the operator password and its file, the open mode, who may call a route, logins, wrong passwords counted per address | |
| `dev/test_lock.py` | one Campaign per user: the lock `campaign.py serve` takes | |
| `dev/phone_audit.js` | the page on a phone: opens every tab, lists what is wider than the screen or too small for a finger (`static/ui/phone.css`, `static/app/phone.js`) | by hand: pasted in the console of a browser 375 px wide |

### The machine (`meteorlink/machine`, `system`)

| Suite | Checks | Needs |
|---|---|---|
| `dev/test_cpu.py` | the speed of the processor: the root program and what the page reads, on simulated files (ARM, Intel, AMD); the mode Performance during nights, which the dashboard keeps itself | |
| `dev/test_cores.py` | the cores kept for the cameras: the choice on simulated processors, the claims, the images decoded for the page during a night (handed to low threads, a few at a time); on Linux, real nights whose fake driver takes its core | |
| `dev/test_power.py` | the power of the machine: the root program and what Monitor shows, on simulated files | |
| `dev/test_bluetooth.py` | pair, connect, disconnect and forget a Bluetooth device, against a fake `bluetoothctl` that behaves like bluez 5.85 (written by the test) | |
| `dev/test_timesource.py`, `dev/test_machine_net.py` | the time source and the network parsers of the Machine tab, on outputs recorded once (`dev/net_samples.py`) | |
| `dev/test_netconf.py`, `dev/test_netconf_scenarios.py` | the changes of the network of the Machine tab on a simulated NetworkManager (`dev/net_fake.py`): each rule, then whole role changes and 3000 random sequences (kept, undone, left to the deadline, Campaign restarted); `test_netconf_scenarios.py SEED` plays one sequence alone | |

### The Catalog (`meteorlink/catalog`, `static/catalog`)

| Suite | Checks | Needs |
|---|---|---|
| `dev/test_catalog.py` | the Catalog end to end: descriptions, index, site, downloads, administration, proposals, versions; the data byte-identical after a walk through every address | |
| `dev/test_accounts.py` | accounts on a mock LDAP directory: roles, groups, what each role may see and do | `ldap3` (without it: skipped, exit 0) |
| `dev/test_manage.py` | the first installation of a Catalog from the web, the datasets added, removed and put back | |
| `dev/test_runner.py` | the runner of requests with a fake FMDT (`dev/fake_fmdt.py`) | |
| `node dev/test_layer.mjs` | the visitor's own labels in the Catalog (IndexedDB in memory) | Node.js |

### The installation (`install`)

| Suite | Checks | Needs |
|---|---|---|
| `dev/test_install.sh` | `install.sh` and `uninstall.sh` without root and without Ubuntu: a fake root, a fake home and stub commands that keep a small state, so that a second run sees what the first one did; the C module of the decoding built, then removed. `KEEP=1` keeps the temporary folder | bash (the 3.2 of macOS is enough) |

### Everything at once

Stopping at the first suite that fails:

```bash
for t in dev/test_*.py; do
  $PY -B "$t" > /tmp/out.txt 2>&1 || { echo "FAILED: $t"; tail -5 /tmp/out.txt; break; }
done
dev/test_install.sh && node dev/test_layer.mjs
```

On GitHub, `.github/workflows/tests.yml` runs the two static checks and pyflakes (no warning is allowed), every
`dev/test_*.py`, `dev/test_install.sh` and `dev/test_layer.mjs` on each push and pull request, except when only the
documentation changed (`docs/`, `*.md`, `zensical.toml`, `requirements-docs.txt`): on Ubuntu, with ffmpeg,
Node.js and the zstd library (for the C module), on Python 3.11 (the oldest the code is written for) and 3.14 (the
one of the field machine). Run those of what you changed before you push.

## Static checks

```bash
python3 dev/check_names.py      # Python: names defined nowhere, layers, cycles of imports
python3 dev/check_page.py       # the scripts of the Campaign page and the modules it imports
```

Both end with `0 problem(s)` when all is well. `check_names.py` needs nothing. GitHub also runs pyflakes
(`python -m pyflakes campaign.py catalog.py nightrun.py tools meteorlink drivers dev`), which must say nothing.
`check_page.py` needs Node.js (it stops without it) and runs the TypeScript compiler as a checker through
`npx --yes -p typescript@5`, which downloads it the first time: apart from `pip install`, it is the only check of this page that
needs the network.

| Command | What it does |
|---|---|
| `python3 dev/check_page.py --syntax` | the syntax only, with Node.js alone |
| `python3 dev/check_page.py --fix-imports` | rewrites the `import` and `export` lines of the modules of `static/app` after a function has moved (`dev/fix_imports.js`), then checks the names |

`dev/check_modules.js` is the part of the check that reads the modules of `static/app` (only declarations outside
`init()`, the layers, the hooks): it is called by `check_page.py`, not run by hand.

## Other tools of `dev/`

| File | What for |
|---|---|
| `dev/mock_server.py`, `dev/run.sh` | the local demo of Campaign (below); `dev/README.md` says what is simulated |
| `dev/snapshot_api.py` | what a running Campaign answers to every read-only request, saved and compared before and after a change: `snapshot_api.py take URL before.json`, then `compare before.json after.json` |
| `dev/fake_fmdt.py` | a stand-in for `fmdt-detect` (it follows the brightest pixel): for the tests and the demonstrations, not a detector |
| `dev/net_samples.py`, `dev/net_fake.py` | recorded outputs of `nmcli`, `iw`, `ip`, `grdctl`; a NetworkManager that keeps profiles and checkpoints as the real one does |
| `dev/rms_fixture.py FOLDER` | makes up a small RMS night (FF files and an FTPdetectinfo) |
| `dev/world_map.py` | builds `static/catalog/world.js` (the land of the map) from Natural Earth |
| `dev/zstd_wasm/build.sh FOLDER` | builds `static/app/vendor/zstd.wasm`, the zstd decoder of the frames, from `dev/zstd_wasm/zstd_wasm.c` and the sources of zstd 1.5.7 unpacked in `FOLDER` (needs a clang that targets wasm32, and `wasm-ld`); `dev/zstd_wasm/include/` holds the three small headers that stand for a C library |
| `dev/regress/` | the regression bench of the interface (below) |

## Local demos

**Campaign** without the machine: `dev/mock_server.py` serves the real page and answers every `/api/*` route with
simulated data of the same shape, a night that grows with the clock, meteors, labels, roles. Python alone is enough;
with numpy the demo also makes the real sounds and the compact transfer of the frames.

```bash
dev/run.sh                                   # http://127.0.0.1:8765/
dev/run.sh --scenario running                # finished, idle, running, problems
dev/run.sh --operator-password secret        # with the roles
```

**Catalog** with simulated accounts: `--dev-roles` lets the page choose its role (visitor, annotator, validator, admin)
and reads a simulated directory (`directory.dev.toml`, `roles.dev.toml` in the catalog folder) instead of LDAP.

```bash
$PY catalog.py index CATALOG
$PY catalog.py serve CATALOG --dev-roles     # http://127.0.0.1:8080/
```

!!! todo "To come"
    A script that builds a small demo catalog (simulated nights, datasets, campaigns, events, accounts) in a
    temporary folder, so that anyone can start the Catalog in one command. Until then, `dev/test_catalog.py` shows
    how its fixture is made.

## The regression bench of the interface

`dev/regress/` operates every control of every tab of Campaign on the page of a reference commit and on the
working tree, records the requests sent and the script errors, and compares the two. It is run by hand, in a
browser, in three steps (the exact commands are in `dev/regress/README.md`):

1. Start the two demo servers: `dev/run.sh` (the working tree) and `dev/regress/run.sh main` (the reference commit,
   and the collector of the results).
2. In the console of each page, run `bench.js`; one page takes about five minutes, in a tab that stays visible.
3. Compare: `python3 dev/regress/compare.py`. A difference is a deliberate change or a regression.

The bench does not look at the screen: layout and style are checked by eye.

## Before a commit

1. The test suites of what you changed, and `check_names.py`, `check_page.py`.
2. A change of the interface: look at it in the demo, in every theme (Campaign: outdoor and indoor; the Catalog
   also has light).
3. A change of a route or a format: its test, and the documentation of the route or the format.
