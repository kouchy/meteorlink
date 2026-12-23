# meteorlink.campaign: driving a night

What starts, watches and stops a night of observation on the machine with the camera(s): the cameras through their
drivers, the night runner, [FMDT](https://github.com/alsoc/fmdt) and its presets, the checks before the start, the status, the logs.

| Module | Role |
|---|---|
| [`meteorlink.campaign.acqlog`](#meteorlink.campaign.acqlog) | Incremental reading of acquisition.log: status lines and messages of the camera driver. |
| [`meteorlink.campaign.camera`](#meteorlink.campaign.camera) | The camera outside a night, through its driver: apply its settings (configure), and the preview of the live view. |
| [`meteorlink.campaign.camnames`](#meteorlink.campaign.camnames) | The names the operator gives to the cameras: a name is shown in the pages and is the folder of the camera in a night. |
| [`meteorlink.campaign.campresets`](#meteorlink.campaign.campresets) | Camera presets: a named set of settings of a camera driver, for any driver, made in Start or in Viewer. |
| [`meteorlink.campaign.checks`](#meteorlink.campaign.checks) | Checks of the machine before a night: clock, GPS, the camera through its driver, and the pre-flight list. |
| [`meteorlink.campaign.disks`](#meteorlink.campaign.disks) | External disks and night folders: where the nights are recorded, on whichever disk is mounted. |
| [`meteorlink.campaign.drivers`](#meteorlink.campaign.drivers) | The camera drivers of this machine: their manifests, the cameras they see, their checks and settings. |
| [`meteorlink.campaign.fmdt`](#meteorlink.campaign.fmdt) | FMDT during a night: its runs, the values applied live, pause, the terminal output of each run. |
| [`meteorlink.campaign.launch`](#meteorlink.campaign.launch) | Start and stop of a night, its end time, and what the Start form begins with. |
| [`meteorlink.campaign.live`](#meteorlink.campaign.live) | The frames being acquired (night or camera preview): latest image, pixels at 0, black level, compression estimate. |
| [`meteorlink.campaign.logs`](#meteorlink.campaign.logs) | Log view of the Logs tab: acquisition, night runner, preview and FMDT runs. |
| [`meteorlink.campaign.night`](#meteorlink.campaign.night) | State of the current night: what the night runner says, meteors found, history of the counters. |
| [`meteorlink.campaign.nightctl`](#meteorlink.campaign.nightctl) | Campaign's side of the night runner: the plan of a night, the unit, start, stop, signals, acknowledgements. |
| [`meteorlink.campaign.nightname`](#meteorlink.campaign.nightname) | The name of the folder of a night: the date of its evening, local time of the site. |
| [`meteorlink.campaign.nightrun`](#meteorlink.campaign.nightrun) | The night runner: what records a night, apart from the dashboard. |
| [`meteorlink.campaign.options`](#meteorlink.campaign.options) | The options of fmdt-detect as its --help says them, and the check of the options typed in the page. |
| [`meteorlink.campaign.presets`](#meteorlink.campaign.presets) | FMDT presets: one JSON file each, every setting FMDT gets during a night for one sensor and one lens. |
| [`meteorlink.campaign.procs`](#meteorlink.campaign.procs) | The processes of the night, from what the night runner says, and those of the preview. |
| [`meteorlink.campaign.recordinghost`](#meteorlink.campaign.recordinghost) | What MeteorLink Campaign answers to recording/ (see recording/host.py): the nights are on the disks, one may be running. |
| [`meteorlink.campaign.status`](#meteorlink.campaign.status) | Status of the night for the Monitor tab: machine load, paths, alerts, everything /api/status returns. |

## How it fits together

The night itself is not run by the web server: a start writes the **plan** of the night and starts the **night
runner** (`nightrun.py`) in its own systemd user unit, `meteorlink-night@<runner>.service`, one per camera that
records (several cameras at once, `nightctl.py`). The runner starts the camera
driver (`<driver> acquire`), which writes the raw segments and feeds FMDT through a FIFO, starts and restarts FMDT,
records the GPS and the clock (the time log, `time/chrony_<launch>.csv`, a line a minute), and writes its state in
`run.json`. Plan and state of a runner are in `<state>/nights/<runner>/`. The web server only **watches**:
everything it shows is read again from `plan.json`, `run.json` and the files of the night. The dashboard can be restarted, crash,
or be opened from three browsers at once: the night does not notice. The contract of the drivers and the files of
the runner: [Camera drivers](../camera-drivers.md); what is written in the night:
[Night layout](../../users/night-layout.md); the routes: [the HTTP API](../api.md).

![The cycle of a night: the Start tab, the pre-flight checks, the plan, the states of the night runner](../../assets/diagrams/night-cycle.svg){ width="100%" }

```mermaid
flowchart LR
  web["web.py routes"] --> launch["launch: start, stop, end time"]
  web --> status["status: build_status"]
  web --> checks["checks: preflight, clock, GPS"]
  web --> camera["camera: configure, preview"]
  web --> fmdt["fmdt: apply live, pause, retry"]
  web --> presets["presets: FMDT presets"]
  web --> live["live: latest frame, black level"]
  web --> logs["logs: Logs tab"]
  launch --> camnames["camnames: the name of a camera, its folder"]
  launch --> drivers["drivers: manifests, probe, check"]
  camera --> drivers
  checks --> drivers
  launch -- "plan.json" --> nightctl["nightctl: unit, start, stop, signals"]
  nightctl -- "systemd --user" --> runner[["nightrun.py: driver, FMDT, GPS, clock"]]
  runner -- "run.json" --> night["night: current_night"]
  night --> procs["procs: pids of run.json"]
  status --> night
  status --> acqlog["acqlog: acquisition.log"]
  status --> checks
  checks --> disks["disks: mounted disks, night folders"]
  recordinghost["recordinghost"] -- "Host of recording" --> disks
  recordinghost --> night
```

**What the package must never do.** Hold the night in the dashboard process: the runner is the only parent of the
driver and of FMDT, in a unit of its own, so a restart of the service cannot touch it. Keep state that the files of
the runner can give: `current_night()` is rebuilt at every call from `plan.json` and `run.json`. Put a value of the
page on a command line unchecked: the settings are checked against the manifest of the driver
(`drivers.check_settings`) and written in a settings file, the FMDT options against `fmdt-detect --help`
(`presets.check_fmdt_options`). Know a camera: what is camera-specific is in its driver. Open the camera while a
night runs. Write in a night folder: the driver, FMDT and the runner do (the ground truth is `recording`'s).

## The main modules

### launch and nightctl: start and stop a night

`start_night(p)` (`POST /api/start`) starts one camera, or several at once when the body has `cameras: [...]`
(`start_several`: one entry per camera with its own settings, codec, FMDT preset and folder of the nights, on top
of the choices common to all; one start after the other, each with its own result). For each camera `plan_of`
builds the plan: the folder of the nights (the one sent, else the default one of `disks`), the night and, in it,
the folder of the camera (its name, `camnames`: layout 3), or a custom output folder; the end or a duration; the
camera (`drivers.camera`, seen now by its driver), its settings (`drivers.check_settings`), the checks of the
driver (`drivers.check`: an error refuses the start), the codec (one of those the driver writes), the FMDT preset
(or no detection: asked, or a driver with `fmdt = false`). Then `nightctl.start(plan, rid)` writes `plan.json` and
the unit of the runner `rid`, starts it, and `wait_started` waits for the runner to say `running` (or why it
refused).

`stop_night(p)` stops the night of one camera (`runner`), of several (`runners`) or of all (`all`):
`nightctl.stop(rid)` writes `stop.json` and sends SIGTERM to the runner, which stops the driver cleanly.
`set_night_end(p)` moves the end of one runner, earlier or later (`end_override.json`): the runner reads it all along and stops
the driver itself at the end of the night, so that the end holds even while the dashboard is down.

### night and procs: the state, read again every time

```python
from meteorlink.campaign.night import current_night

night, procs, state = current_night()        # the first night Monitor shows; current_night(rid): the one of a runner
night["running"], night["status"], night["out"], night["end"]   # from plan.json and run.json
night["error"], night["error_id"], night["fmdt_state"]           # a failure, FMDT given up
[p["pid"] for p in procs["fmdt"]]                                # procs: run_night (the runner), acq, preview, configure, fmdt, gps, viewer
```

`current_nights()` gives the same for every runner Monitor shows. `procs.scan_procs()` takes the pids of the
`run.json` of every runner (alive ones only), the previews from `previews/<id>.json` (a preview
per camera, the id a hash of the camera key; `preview.json` of the versions before is still read).

### checks: before the start

`preflight(camera, settings, hours, folder, night, keep_gb)` (`GET /api/preflight`) returns a list of
`{"name", "level", "detail"}`, `level` being `ok`, `warn` or `error`: the folders of the nights and the hours of
recording they hold at the rate of the camera (from the manifest), a night folder that already has segments, the
clock (chrony, and the time source chosen on the Machine tab), the GPS fix (both only warnings for a simulated
camera), the checks of the driver (`Camera: <name>`), the camera free, a driver without FMDT, the FMDT program, the
night runner (systemd, linger). The Machine tab shows them; before a start the page lists them in its
confirmation. The server does not refuse a start because of them: `start_night` has its own refusals.

A check is one call of `add()` inside `preflight()`. A command goes through `core.run` (it never raises: a missing
program is an answer, rc 127); a check also polled by the status is wrapped in `core.Cached`.

### status: what the Monitor tab shows

`build_status()` (`GET /api/status`) gathers the night, the processes, the last status lines of `acquisition.log`
(`acqlog`), FMDT runs and meteors, disks and their autonomy, clock, GPS, load of the machine (`SysMonitor`, a
thread), the paths of **Files & folders** (`paths_info`; `past_paths(folder)`, `GET /api/paths?folder=`, gives those
of an acquisition recorded before) and the **alerts**. Every page asks it every 5 s, or as chosen in ⚙ *Refresh every*, and says so (`?every=`): `SysMonitor` measures as often as the
fastest page open (0.5 s at least, 5 s when nobody asks), and passes it on to `meteorlink-power`; what it shows of the
processor is the mean over `SysMonitor.WINDOW` (10 s: `sys.cpu_pct`, `iowait_pct`, the busiest core `cpu_max_pct` and
`cpu_max_core`, the window really covered `cpu_window_s`); the curves and the alerts stay on
means over 5 s. A slow value (the GPS) is read in the background (`Cached.recent`). (It is also how `roles` counts who is connected), and
`machine/sounds.py` reads it to play the sound of a new alert. An alert is one call, with a stable `key` when its
text carries numbers that change (the page flashes, the speaker sounds, only for a new key):

```python
            if acq["gaps_5min"] > 0:
                alert("error", "camera frame gaps: +%d in the last 5 min (total %d)" % (acq["gaps_5min"], last["gaps"]),
                      key="gaps|5")
```

A failure of the night or FMDT given up has the key `night-failed|<error_id>`: an error until acknowledged
(`/api/sounds/ack` also writes `acknowledged.json` through `nightctl.acknowledge`), then a warning; `sounds.py`
raises an unacknowledged one again when Campaign starts.

### drivers, presets, fmdt, camera, live, logs

- `drivers`: the manifests of `drivers/*/driver.toml` (read by `drivers/common/mldriver.py`), `probe` of each driver
  (kept 10 s), `cameras()` for the page, `check`, `configure`, the settings file, the data rate of a set of settings.
- `camnames`: the names of the cameras (`<config>/camera_names.json`), unique on the machine, fit to name a folder.
  `campresets`: the camera presets, named sets of settings of a driver.
- `disks`: the folders of the nights and the disks (`campaign.toml`); `automount_loop`, a thread of
  `campaign.py serve`, mounts the known disks that come.
- `presets`: the FMDT presets, shipped (`presets/fmdt/`) and of the user (`<config>/fmdt_presets/`); `check` of a
  preset, `save`, `delete`, `listing` for the page.
- `fmdt`: `apply_fmdt_live` (writes `fmdt_live.json`, then SIGUSR1 to the runner: FMDT ends cleanly and starts again
  with the new values, the recording goes on), `fmdt_pause`, `fmdt_retry`, the runs of FMDT and their terminal
  output for the Logs tab.
- `camera`: `<driver> configure`, and the preview, a short acquisition in `/dev/shm` when no night runs. `live`: the
  latest frame being written, pixels at 0, black level, estimate of the compression.
- `logs`: the Logs tab (acquisition, night runner, preview, FMDT runs).
- `recordinghost`: `install()`, called by `campaign.py`, gives `recording` a `CampaignHost` (the nights are on the disks,
  one may be running) and lets it follow the per-frame logs of FMDT.

## Where to change what

| Change | Files to touch | Tests and docs |
|---|---|---|
| A new check before the start | `preflight()` in `checks.py` (`add(name, level, detail)`) | the same check, simulated, in `preflight()` of `dev/mock_server.py`; [Campaign](../campaign-internals.md) |
| A new alert of the Monitor tab | `build_status()` in `status.py` (`alert(level, msg, key)`) | the `problems` scenario of `dev/mock_server.py`; [Campaign](../campaign-internals.md) |
| A new field of the Start form | `launch.plan_of` (check it, put it in the plan), `nightrun.py` (use it), `launch.defaults()`; `static/app/start/form.js`, and `static/app/start/tabs.js` when each camera has its own value | `start_night` and `defaults` of `dev/mock_server.py`; `dev/test_nightrun.py` |
| A new camera | a driver in `drivers/` ([Camera drivers](../camera-drivers.md)): nothing in Campaign | `dev/test_drivers.py` |
| A new setting of FMDT in the presets | `presets.check`, `nightrun.start_fmdt`, the editor of `static/app/start/presets.js` | `dev/test_nightrun.py` |
| A new file written in the night | `nightrun.py`; its row in `status.night_rows` (Files & folders); `recording/layout.py` if a reader needs its path | `dev/test_nightrun.py`; [Night layout](../../users/night-layout.md) |
| A new route | `meteorlink/web.py`, `roles.OPEN_POST` if an observer may post it | [the HTTP API](../api.md); `dev/mock_server.py` |
| A new value of `/api/status` | `status.build_status`; its reader in `static/app/monitor/status.js` | `dev/mock_server.py`; `dev/snapshot_api.py` compares it before and after |
| The systemd services shown in Logs | `units.py`, `static/app/logs.js` (`loadUnits`) | `dev/test_units.py`; `units_view` of `dev/mock_server.py` |
| Disks and night folders | `disks.py` (the configuration `campaign.toml`, `lsblk` for the external disks, `udisksctl` to mount), `static/app/storage.js` (Machine → Disks and folders); the install step `polkit-disks` (`install/steps.sh`); `dev/test_disks.py` | [Installation](../../users/install.md), [Night layout](../../users/night-layout.md) |
| What `recording` asks of Campaign | `recordinghost.py` | `python3 dev/check_names.py` |

The night runner has its own tests (`dev/test_nightrun.py`, fake drivers and a fake FMDT); the rest of Campaign
needs the machine. Its routes are exercised against the simulated machine of `dev/mock_server.py` (same JSON shapes)
and by the [regression bench](../testing.md#the-regression-bench-of-the-interface); `dev/snapshot_api.py` compares
every read-only answer of the real dashboard before and after a change.

## Reference

::: meteorlink.campaign.acqlog
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.camera
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.camnames
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.campresets
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.checks
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.disks
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.drivers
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

::: meteorlink.campaign.nightctl
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.nightname
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.nightrun
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.options
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.presets
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.procs
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.recordinghost
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.status
    options:
      show_root_heading: true
      heading_level: 3
