# meteorlink.campaign: driving a night

What starts, watches and stops a night of observation on the machine at the telescope: the camera, FMDT, the checks before the start, the status, the logs, the demo mode.

| Module | Role |
|---|---|
| [`meteorlink.campaign.acqlog`](#meteorlink.campaign.acqlog) | Incremental reading of acquisition.log: status lines and messages of the acquisition program. |
| [`meteorlink.campaign.camera`](#meteorlink.campaign.camera) | Camera: configuration (--configure-only), .pfs files and black level, preview acquisition when no night runs. |
| [`meteorlink.campaign.checks`](#meteorlink.campaign.checks) | Checks of the machine before a night: clock, GPS, camera on USB, and the pre-flight list. |
| [`meteorlink.campaign.demo`](#meteorlink.campaign.demo) | Demo mode of the meteor dashboard: replay recorded meteor videos (uncompressed AVI, gray8). |
| [`meteorlink.campaign.demomode`](#meteorlink.campaign.demomode) | Demo mode: the demo videos played by the camera emulator, their analysis and their preparation. |
| [`meteorlink.campaign.disks`](#meteorlink.campaign.disks) | External disks and night folders: where the nights are recorded, on whichever disk is mounted. |
| [`meteorlink.campaign.fmdt`](#meteorlink.campaign.fmdt) | FMDT: detection settings and presets, live wrapper, pause, command and terminal output of each run. |
| [`meteorlink.campaign.launch`](#meteorlink.campaign.launch) | Start and stop of a night, its end time, and the default values of the Start form. |
| [`meteorlink.campaign.live`](#meteorlink.campaign.live) | The frames being acquired (night or camera preview): latest image, pixels at 0, black level, compression estimate. |
| [`meteorlink.campaign.logs`](#meteorlink.campaign.logs) | Log view of the Logs tab: acquisition, console, preview and FMDT runs. |
| [`meteorlink.campaign.night`](#meteorlink.campaign.night) | State of the current night: session, running processes, meteors found, history of the counters. |
| [`meteorlink.campaign.options`](#meteorlink.campaign.options) | Options typed by hand in the Start form: which ones the script sets itself, typos, missing values. |
| [`meteorlink.campaign.procs`](#meteorlink.campaign.procs) | Processes of the night, read from /proc (works whoever started the night), and the tmux session. |
| [`meteorlink.campaign.reviewhost`](#meteorlink.campaign.reviewhost) | What MeteorLink Campaign answers to review/ (see review/host.py): the nights are on the disks, one may be running. |
| [`meteorlink.campaign.runnight`](#meteorlink.campaign.runnight) | What run_night.sh and the acquisition program accept: defaults of the script, its variables, emulator, codecs. |
| [`meteorlink.campaign.status`](#meteorlink.campaign.status) | Status of the night for the Monitor tab: machine load, paths, alerts, everything /api/status returns. |

## How it fits together

The night itself is not run by Python: `run_night.sh` (in the folder of the acquisition, `--acq-dir`) starts
`basler_meteor_night`, which writes the raw segments and feeds FMDT through a FIFO. This package starts that script
in its own tmux server, then only **watches**: everything it shows is read again from `/proc`, from the files of the
night and from `current.json` (`core.STATE_FILE`). The dashboard can be restarted, closed or opened from three
browsers at once: the night does not notice.

```mermaid
flowchart LR
  web["web.py routes"] --> launch["launch: start, stop, end time"]
  web --> status["status: build_status"]
  web --> checks["checks: preflight, clock, GPS"]
  web --> camera["camera: configure, preview"]
  web --> fmdt["fmdt: presets, apply live, pause"]
  web --> live["live: latest frame, black level"]
  web --> logs["logs: Logs tab"]
  web --> demomode["demomode, demo: demo videos"]
  launch -- "tmux in a systemd scope" --> rn[["run_night.sh: acquisition and FMDT"]]
  launch -- "current.json" --> night["night: current_night"]
  night --> procs["procs: scan_procs of /proc"]
  status --> night
  status --> acqlog["acqlog: acquisition.log"]
  status --> checks
  checks --> disks["disks: mounted disks, night folders"]
  launch --> options["options, runnight: what run_night.sh accepts"]
  reviewhost["reviewhost"] -- "Host of review" --> disks
  reviewhost --> night
```

**What the package must never do.** Hold the night in the dashboard process: a night started from the page lives in
`tmux -L meteorlink`, inside its own `systemd-run --user --scope`, so a restart of the service cannot touch it. Keep
state that `/proc` and the files can give: `current_night()` is rebuilt at every call, whoever started the night
(the page, or `run_night.sh` by hand). Put a value of the page on a command line unchecked: every option passes
`SAFE_OPTS_RE` and `shlex.quote`, every FMDT setting `check_fmdt_params`. Open the camera while a night runs. Write
in a night folder: the acquisition and FMDT do (the ground truth is `review`'s).

## The main modules

### launch: start and stop a night

`start_night(p)` (`POST /api/start`) checks the form: the night or the output folder, the disk (mounted), `--until`
or a duration, the raw format and the compression (what this build of the acquisition can write: `acq_codecs()`),
the hand-typed options (`options.check_options`), the FMDT settings, the camera `.pfs` file. It refuses a start
while a night runs, during a configuration of the camera, or less than `START_GRACE_S` seconds after another start.
Settings are passed to `run_night.sh` as environment variables, **only when they differ from the script's own
defaults** (`runnight.run_night_defaults()` reads them from the script), so that the script stays the reference. Then
`current.json` records what was started.

`stop_night(p)` sends SIGTERM to `run_night.sh` (a clean stop: the files are closed), to the acquisition too with
`escalate`. `set_night_end(p)` moves the end earlier; the thread `end_watch()`, started by `campaign.py`, stops the
night at that time.

### night and procs: the state, read again every time

```python
from meteorlink.campaign.night import current_night

night, procs, state = current_night()
night["running"], night["out"], night["end"]     # from /proc and current.json, whoever started the night
night["from_dashboard"]                           # started from the page (DASHBOARD_LAUNCH matches the tag)
[p["pid"] for p in procs["fmdt"]]                 # procs: run_night, acq, preview, configure, fmdt, gps, viewer
```

`procs.scan_procs()` reads `/proc/<pid>/cmdline` (and the environment of `run_night.sh`, for its `OUT`): it works
for a night started by another user session or by hand.

### checks: before the start

`preflight(pixfmt, hours, disk, night)` (`GET /api/preflight`) returns a list of `{"name", "level", "detail"}`,
`level` being `ok`, `warn` or `error`: the disks and the hours of recording they hold at the chosen format, a night
folder that already has segments, the clock (chrony, and the time source chosen on the Machine tab), the GPS fix,
the camera on USB and free (no Pylon Viewer, no preview), the programs, `usbfs` memory, tmux, linger. The Machine
tab shows them (section Pre-flight checks); before a start the page lists the checks in error in its confirmation. The server does not refuse a
start because of them: `start_night` has its own refusals.

A check is one call of `add()` inside `preflight()`. A command goes through `core.run` (it never raises: a missing
program is an answer, rc 127); a check also polled by the status is wrapped in `core.Cached`. A real one:

```python
    add("tmux", "ok" if shutil.which("tmux") else "error", shutil.which("tmux") or "not installed")
```

### status: what the Monitor tab shows

`build_status()` (`GET /api/status`) gathers the night, the processes, the last status lines of `acquisition.log`
(`acqlog`), FMDT runs and meteors, disks and their autonomy, clock, GPS, load of the machine (`SysMonitor`, a
thread) and the **alerts**. Every page asks it every 5 s (it is also how `roles` counts who is connected), and
`machine/sounds.py` reads it to play the sound of a new alert. An alert is one call, with a stable `key` when its
text carries numbers that change (the page flashes, the speaker sounds, only for a new key):

```python
            if acq["gaps_5min"] > 0:
                alert("error", "camera frame gaps: +%d in the last 5 min (total %d)" % (acq["gaps_5min"], last["gaps"]),
                      key="gaps|5")
```

### fmdt, camera, live, logs

- `fmdt`: the presets of the four settings (`fmdt_presets.json`), `apply_fmdt_live` (writes `fmdt_live.env`, then
  SIGUSR1 to the acquisition: FMDT ends cleanly and `run_night.sh` restarts it with the new values, the recording
  goes on), `fmdt_pause`, and `fmdt_live_wrapper`, a launcher that makes FMDT's console line-buffered for the Logs
  tab.
- `camera`: `basler_meteor_night --configure-only` (the `.pfs` file and its black level), and the preview, a short
  acquisition in `/dev/shm` when no night runs. `live`: the latest frame being written, pixels at 0, black level,
  estimate of the compression.
- `logs`: the Logs tab (acquisition, console of `run_night.sh`, preview, FMDT runs).
- `demo`, `demomode`: the demo night, recorded videos played through the Pylon camera emulator and the whole chain.
- `reviewhost`: `install()`, called by `campaign.py`, gives `review` a `CampaignHost` (the nights are on the disks,
  one may be running) and lets it follow the per-frame logs of FMDT.

## Where to change what

| Change | Files to touch | Tests and docs |
|---|---|---|
| A new check before the start | `preflight()` in `checks.py` (`add(name, level, detail)`) | the same check, simulated, in `preflight()` of `dev/mock_server.py`; [Campaign](../../users/campaign.md) |
| A new alert of the Monitor tab | `build_status()` in `status.py` (`alert(level, msg, key)`) | the `problems` scenario of `dev/mock_server.py`; [Campaign](../../users/campaign.md) |
| A new field of the Start form | `launch.start_night` (check, then an environment variable of `run_night.sh` only when not its default), `launch.defaults()`; `static/app/start/form.js` | `start_night` and `defaults` of `dev/mock_server.py` |
| A new option `run_night.sh` or the acquisition accepts | `runnight.py`, `options.py` (which options the form may type, which the script sets itself) | `/api/start/check` of `dev/mock_server.py` |
| A new value of `/api/status` | `status.build_status`; its reader in `static/app/monitor/status.js` | `dev/mock_server.py`; `dev/snapshot_api.py` compares it before and after |
| Something FMDT does during the night | `fmdt.py` (presets, live changes); the settings and their bounds are in `review/fmdtparams.py` | `dev/mock_server.py` |
| Disks and night folders | `disks.py` (the configuration `campaign.toml`, `lsblk` for the external disks, `udisksctl` to mount), `static/app/storage.js` (Machine → Disks and folders); the install step `polkit-disks` (`install/steps.sh`); `dev/test_disks.py` | [Installation](../../users/install.md), [Night layout](../../users/night-layout.md) |
| What `review` asks of Campaign | `reviewhost.py` | `python3 dev/check_names.py` |

Campaign has no test suite of its own: it needs the machine. Its routes are exercised against the simulated
machine of `dev/mock_server.py` (same JSON shapes) and by the [regression bench](../testing.md#the-regression-bench-of-the-interface);
`dev/snapshot_api.py` compares every read-only answer of the real dashboard before and after a change.

## Reference

::: meteorlink.campaign.acqlog
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.camera
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.checks
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.demo
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.demomode
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.disks
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.fmdt
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.launch
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.live
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.logs
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.night
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.options
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.procs
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.reviewhost
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.runnight
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.status
    options:
      show_root_heading: true
      heading_level: 3
