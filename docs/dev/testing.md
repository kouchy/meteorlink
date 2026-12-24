# Tests and local demos

Everything below runs on a laptop (macOS or Linux): no camera, no [FMDT](https://github.com/alsoc/fmdt), no LDAP server. The suites
were last run together on Python 3.15 (macOS); Python 3.11 is the oldest version the code is written for
(`tomllib`).

## Set up

```bash
python3 -m venv ~/.venvs/meteorlink                        # once; Python 3.11 or newer
~/.venvs/meteorlink/bin/pip install -r requirements.txt    # once, and again when requirements.txt changes
PY=~/.venvs/meteorlink/bin/python
```

Optional tools, found on the `PATH`: **ffmpeg** and **ffprobe** (the videos, the demo and webcam drivers) and
**Node.js** (the check of the page, the test of the visitor's labels). What happens without them is in the last
column of the table below.

## The test suites

Each test is a plain script, run from the root of the repository. It prints one line per check or per test and its
last line is the verdict: `N checks, M failed`, `N tests, M failed`, `N passed, M failed` or `M failure(s)`. The
exit status is 0 only when nothing failed. Every suite works in temporary folders and with stand-ins for the
camera, FMDT, the disks, NetworkManager and LDAP: none touches a recorded night or the system.

| Command | Checks | Needs |
|---|---|---|
| `$PY -B dev/test_segz.py` | the `.binz` format: write, read, verify, recover, damaged files, the command line | |
| `$PY -B dev/test_logz.py` | the `.logz` format: the same, and `pack-night` | |
| `$PY -B dev/test_night.py` | `tools/night.py migrate`: the skeleton of a night of layout 1 (4 sessions, 154 FMDT runs) moved into layout 2 then 3 and back, byte for byte; a migration interrupted then finished or undone; the refusals (name taken, files still written, a process holding the night); the name of a night by the time zone of the site | |
| `$PY -B dev/test_live_tail.py` | the newest frame of a night being written (`replay.Night.refresh_tail`): a frame that comes is seen at once, a new segment within a tenth of a second | |
| `$PY -B dev/test_trajectories.py` | the trajectories of a finished FMDT run built again from `frame_logs.logz` when `trajectories.json` is missing; nothing saved from a cut or damaged file | |
| `$PY -B dev/test_display.py` | the image of a frame in the pages: with numpy, the same bytes as the pure Python way; the packed transfer (`pack=deflate`) gives the same pixels as the PNG | numpy (without it: nothing to compare, exit 0) |
| `$PY -B dev/test_rms.py`, `dev/test_formats_video.py`, `dev/test_video.py` | the RMS and video readers, the mp4 extracts | ffmpeg (without it: `test_formats_video` is skipped, `test_video` and `test_rms` run fewer checks) |
| `$PY -B dev/test_proposal.py` | proposals of labels (shared by Campaign and the Catalog) | |
| `$PY -B dev/test_drivers.py` | the camera drivers: the demo driver on small videos made by ffmpeg, the V4L2 driver on a fake sysfs and fake `ffmpeg`, `ffprobe`, `v4l2-ctl`, its direct reader on a fake kernel, the Basler driver around a fake `basler_meteor_night`; the folders written, segments (raw, zstd, lz4) read back, `.csv`, session file, status lines, FMDT stream, signals, exit statuses (about 1 min) | ffmpeg (without it: the tests on videos are marked `skip`) |
| `$PY -B dev/test_nightrun.py` | the night runner with fake drivers and a fake FMDT: to its end, stopped, a driver that fails or refuses, the FMDT crash loop given up, live values and pause, a crash of the runner (resumed), a reboot (resumed or not; a disk and a camera that come late, a disk that never comes, a stop while waiting), a shutdown, the per-frame logs packed after each run, the time log, without FMDT (about 3 min) | |
| `$PY -B dev/test_disks.py` | the disks and folders of the nights (`lsblk` and `udisksctl` simulated) | |
| `$PY -B dev/test_units.py` | the state of the systemd units (Logs), the disk of a night that is not mounted, the GPS receiver found by the installer (on pseudo terminals) | |
| `$PY -B dev/test_lock.py` | one Campaign per user: the lock `campaign.py serve` takes | |
| `$PY -B dev/test_roles.py` | the roles of Campaign (`meteorlink/roles.py`): the operator password and its file, the open mode, who may call a route, logins, wrong passwords counted per address | |
| `$PY -B dev/test_cpu.py` | the speed of the processor: the root program and what the page reads, on simulated files (ARM, Intel, AMD) |
| `dev/phone_audit.js` (pasted in the console of a browser 375 px wide) | the page on a phone: opens every tab, lists what is wider than the screen or too small for a finger (`static/ui/phone.css`, `static/app/phone.js`) | by hand: needs a browser |
| `$PY -B dev/test_bare.py` | Campaign on a machine that has Python alone (empty `PATH`, `python3 -S`): every route answers, nothing is an error, a camera made for the test records a night without detection | |
| `$PY -B dev/test_clipenc.py` | the relay that encodes the clips of FMDT aside (`campaign/clipenc/ffmpeg`), with a slow stand-in for ffmpeg: FMDT is not kept waiting, same clip, one encoding at a time, a video too long for the memory goes directly | |
| `$PY -B dev/test_optional.py` | the pre-flight checks and the time source on machines with and without a GPS, chrony, FMDT | |
| `$PY -B dev/test_connection.py` | the connections of the dashboard: several requests on one, closed with the answer after a refused POST, a failure, an image decoded during a night, a silence | |
| `$PY -B dev/test_wasm.py` | `static/app/vendor/zstd.wasm` run in Node.js: the grey image it makes of the compact form of a frame, for every shape of frame, and what it refuses (needs Node.js and Python 3.14, else says it did not run) | |
| `$PY -B dev/test_cores.py` | the cores kept for the cameras: the choice on simulated processors, the claims, the limit on the images decoded for the page; on Linux, real nights whose fake driver takes its core (about 1 min) | |
| `$PY -B dev/test_power.py` | the power of the machine: the root program and what Monitor shows, on simulated files | |
| `$PY -B dev/test_bluetooth.py` | pair, connect, disconnect and forget a Bluetooth device, against a fake `bluetoothctl` that behaves like bluez 5.85 (written by the test) | |
| `$PY -B dev/test_timesource.py`, `dev/test_machine_net.py` | the time source and the network parsers of the Machine tab, on outputs recorded once (`dev/net_samples.py`) | |
| `$PY -B dev/test_netconf.py`, `dev/test_netconf_scenarios.py` | the changes of the network of the Machine tab on a simulated NetworkManager (`dev/net_fake.py`): each rule, then whole role changes and 3000 random sequences (kept, undone, left to the deadline, Campaign restarted); `test_netconf_scenarios.py SEED` plays one sequence alone | |
| `$PY -B dev/test_catalog.py` | the Catalog end to end: descriptions, index, site, downloads, administration, proposals, versions; the data byte-identical after a walk through every address | |
| `$PY -B dev/test_accounts.py` | accounts on a mock LDAP directory: roles, groups, what each role may see and do | `ldap3` (without it: skipped, exit 0) |
| `$PY -B dev/test_manage.py` | the first installation of a Catalog from the web, the datasets added, removed and put back | |
| `$PY -B dev/test_runner.py` | the runner of requests with a fake FMDT (`dev/fake_fmdt.py`) | |
| `dev/test_install.sh` | the installation scripts, in a fake root with stub commands (about 30 s) | bash |
| `node dev/test_layer.mjs` | the visitor's own labels in the Catalog (IndexedDB in memory) | Node.js |

Everything at once, stopping at the first suite that fails:

```bash
for t in dev/test_*.py; do $PY -B "$t" > /tmp/out.txt 2>&1 || { echo "FAILED: $t"; tail -5 /tmp/out.txt; break; }; done
dev/test_install.sh && node dev/test_layer.mjs
```

On GitHub, `.github/workflows/tests.yml` runs the two static checks and pyflakes (no warning is allowed), every `dev/test_*.py`, `dev/test_install.sh`
and `dev/test_layer.mjs` on each push and pull request (Ubuntu, with ffmpeg and Node.js; the oldest Python the
code is written for and the one of the field machine). Run those of what you changed before you push.

## Static checks

```bash
python3 dev/check_names.py      # Python (package and drivers/): names defined nowhere, imports against the layers, cycles
python3 dev/check_page.py       # the scripts of the Campaign page and the modules it imports (shared with the Catalog)
```

Both end with `0 problem(s)`. `check_names.py` needs nothing (pyflakes is used when it is installed).
`check_page.py` needs Node.js (it stops without it) and runs the TypeScript compiler as a checker through
`npx --yes -p typescript@5`, which downloads it the first time: this is the one command of this page that needs the
network. `python3 dev/check_page.py --fix-imports` rewrites the `import` and `export` lines of the modules of
`static/app` after a function has moved (`dev/fix_imports.js`); `dev/check_modules.js` is the part of the check
that reads the modules, called by `check_page.py`, not run by hand.

## Other tools of `dev/`

| File | What for |
|---|---|
| `dev/mock_server.py`, `dev/run.sh` | the local demo of Campaign (below); `dev/README.md` says what is simulated |
| `dev/snapshot_api.py` | what a running Campaign answers to every read-only request, saved and compared before and after a change: `snapshot_api.py take URL before.json`, then `compare before.json after.json` |
| `dev/fake_fmdt.py` | a stand-in for `fmdt-detect` (it follows the brightest pixel): for the tests and the demonstrations, not a detector |
| `dev/net_samples.py`, `dev/net_fake.py` | recorded outputs of `nmcli`, `iw`, `ip`, `grdctl`; a NetworkManager that keeps profiles and checkpoints as the real one does |
| `dev/rms_fixture.py FOLDER` | makes up a small RMS night (FF files and an FTPdetectinfo) |
| `dev/world_map.py` | builds `static/catalog/world.js` (the land of the map) from Natural Earth |
| `dev/zstd_wasm/build.sh` | builds `static/app/vendor/zstd.wasm`, the zstd decoder of the frames, from the sources of zstd (needs clang for wasm32) |
| `dev/regress/` | the regression bench of the interface (below) |

## Local demos

**Campaign** without the machine: `dev/mock_server.py` serves the real page and answers every `/api/*` route with
simulated data of the same shape, a night that grows with the clock, meteors, labels, roles.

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
working tree, records the requests sent and the script errors, and compares the two: see `dev/regress/README.md`.

## Before a commit

1. The test suites of what you changed, and `check_names.py`, `check_page.py`.
2. A change of the interface: look at it in the demo, in every theme (Campaign: outdoor and indoor; the Catalog
   also has light).
3. A change of a route or a format: its test, and the documentation of the route or the format.
