# Tests and local demos

Everything below runs on a laptop (macOS or Linux): no camera, no FMDT, no telescope, no LDAP server.

## Set up

```bash
python3 -m venv ~/.venv/meteorlink-dev
~/.venv/meteorlink-dev/bin/pip install -r requirements.txt
PY=~/.venv/meteorlink-dev/bin/python
```

ffmpeg and Node.js are optional: without them, the tests of the videos and of the page modules are skipped or
reduced.

## The test suites

Each test is a plain script: it prints one line per check and ends with `N checks, M failed` (exit status 1 if
any failed).

| Command | Checks |
|---|---|
| `$PY -B dev/test_catalog.py` | the Catalog end to end: descriptions, index, site, downloads, administration, proposals, versions; the data byte-identical after a walk through every address |
| `$PY -B dev/test_accounts.py` | accounts on a mock LDAP directory: roles, groups, what each role may see and do |
| `$PY -B dev/test_runner.py` | the runner of requests with a fake FMDT (`dev/fake_fmdt.py`) |
| `$PY -B dev/test_proposal.py` | proposals of labels (shared with Campaign) |
| `$PY -B dev/test_segz.py`, `dev/test_logz.py` | the two formats: write, read, verify, damaged files |
| `$PY -B dev/test_display.py` | the image of a frame in the pages: with numpy, the same PNG as the pure Python way |
| `$PY -B dev/test_rms.py`, `dev/test_formats_video.py`, `dev/test_video.py` | the RMS and video readers, the mp4 extracts |
| `$PY -B dev/test_timesource.py`, `dev/test_machine_net.py` | the time source and the network parsers of the Machine tab |
| `python3 -B dev/test_netconf.py`, `dev/test_netconf_scenarios.py` | the changes of the network of the Machine tab on a simulated NetworkManager (`dev/net_fake.py`): each rule, then whole role changes and 3000 random sequences (kept, undone, left to the deadline, Campaign restarted); `test_netconf_scenarios.py SEED` plays one sequence alone |
| `python3 -B dev/test_night.py` | `night.py migrate`: a skeleton of the night of 2026-12-13 (4 sessions, 154 FMDT runs) moved into layout 2 and back byte for byte, a migration interrupted then finished or undone, the refusals (name taken, files still written, a process holding the night), the name of a night by the time zone of the site |
| `python3 -B dev/test_drivers.py` | the camera drivers: the demo driver on small videos made by ffmpeg (skipped without it), the V4L2 driver on a fake sysfs and fake `ffmpeg`, `ffprobe`, `v4l2-ctl`, its direct reader on a fake kernel, the Basler driver around a fake `basler_meteor_night`; the folders of layout 2, segments (raw, zstd, lz4) read back, `.csv`, session file, status lines, FMDT stream, signals, exit statuses |
| `python3 -B dev/test_nightrun.py` | the night runner with fake drivers and a fake FMDT: to its end, stopped, a driver that fails or refuses, the FMDT crash loop given up, live values and pause, a crash of the runner (resumed), a reboot (resumed or not; a disk and a camera that come late, a disk that never comes, a stop while waiting), a shutdown, the per-frame logs packed after each run, without FMDT, the options of FMDT (about 2 min) |
| `python3 -B dev/test_lock.py` | one Campaign per user: the lock `campaign.py serve` takes |
| `python3 -B dev/test_disks.py` | the disks and folders of the nights (`lsblk` and `udisksctl` simulated) |
| `dev/test_install.sh` | the installation scripts, in a fake root with stub commands |
| `node dev/test_layer.mjs` | the visitor's own labels in the Catalog (IndexedDB in memory) |

## Static checks

```bash
python3 dev/check_names.py      # Python (package and drivers/): names defined nowhere, imports against the layers, cycles
python3 dev/check_page.py       # the scripts of the Campaign page and the modules it imports (shared with the Catalog)
```

## Local demos

**Campaign** without the machine: `dev/mock_server.py` serves the real page and answers every `/api/*` route with
simulated data of the same shape, a night that grows with the clock, meteors, labels, roles.

```bash
dev/run.sh                                   # http://127.0.0.1:8765/
dev/run.sh --scenario running                # finished, idle, running, problems
dev/run.sh --operator-password secret        # with the roles
```

**Catalog** with simulated accounts: `--dev-roles` lets the page choose its role (visitor, annotator, validator, admin)
and reads a simulated directory (`directory.dev.yaml`, `roles.dev.yaml` in the catalog folder) instead of LDAP.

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
2. A change of the interface: look at it in the demo, in the three themes.
3. A change of a route or a format: its test, and the documentation of the route or the format.
