# meteorlink.campaign: driving a night

What starts, watches and stops a night of observation on the machine with the camera(s): the cameras through their
drivers, the night runner, [FMDT](https://github.com/alsoc/fmdt) and its presets, the checks before the start, the
status, the logs.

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
| [`meteorlink.campaign.schedule`](#meteorlink.campaign.schedule) | Scheduled nights: every evening the night of a camera is started at dusk and ends at dawn, by itself. |
| [`meteorlink.campaign.site`](#meteorlink.campaign.site) | Where the machine is: the position the scheduled nights are computed from. |
| [`meteorlink.campaign.status`](#meteorlink.campaign.status) | Status of the night for the Monitor tab: machine load, paths, alerts, everything /api/status returns. |
| [`meteorlink.campaign.twilight`](#meteorlink.campaign.twilight) | When is it night: the dusk and the dawn of an evening, from the date, the position and how dark it must be. |
| [`meteorlink.campaign.units`](#meteorlink.campaign.units) | The systemd units the campaign relies on, as systemd tells them now (Logs tab). |


All of it is Python of the standard library and runs the same on x86-64 and ARM64. What knows a camera, or a
processor, is in the drivers.

## How it fits together

The night itself is not run by the web server. A start writes the **plan** of the night and starts the **night
runner** (`nightrun.py`) in its own systemd user unit, `meteorlink-night@<runner>.service`, one per camera that
records (several cameras at once, `nightctl.py`). The web server only **watches**: everything it shows is read again
from `plan.json`, `run.json` and the files of the night. The dashboard can be restarted, crash, or be opened from
three browsers at once: the night does not notice.

The first picture shows who runs where. Look at the two grey groups: the process of Campaign on the left, the unit
of one camera on the right, and between them only files and signals.

![Browsers talk in HTTP to campaign.py serve, which holds the HTTP server, the monitor of the machine and five watchers; each camera that records has its own systemd unit with the night runner, which starts the camera driver, FMDT and the time log; Campaign asks the runner through files and signals and reads run.json; the driver, FMDT and the runner write the folder of the night, where the HTTP server writes only the labels and trajectories.json](../../assets/diagrams/dev-campaign-processes.svg){ width="100%" }

The runner starts the camera driver (`<driver> acquire`), which writes the raw segments and feeds FMDT through a
FIFO. It starts and restarts FMDT, records the GPS and the clock (the time log, `time/chrony_<launch>.csv`, a line
a minute), and writes its state in `run.json`. Plan and state of a runner are in `<state>/nights/<runner>/`:

| File | Written by | Says |
|---|---|---|
| `plan.json` | Campaign, at Start | everything the night needs: folder, end, camera, settings, FMDT |
| `run.json` | the runner | its status, its pids, what it waits for, its error |
| `stop.json` | Campaign | this plan must stop (then SIGTERM). A second Stop signals nothing; **Force the stop** (`force`) sends a second SIGTERM, which kills the driver |
| `end_override.json` | Campaign | the end of the night, moved; read all along |
| `fmdt_live.json` | Campaign | new values for FMDT (then SIGUSR1: FMDT alone restarts) |
| `fmdt_paused` | Campaign | FMDT is paused (then SIGUSR1) |
| `camera_settings.toml` | the runner | the settings of the camera, given to the driver |

SIGUSR2 asks the runner to try again an FMDT it gave up.

The second picture is the life of one night: the states the runner goes through, in `run.json`.

![The cycle of a night: the Start tab, the pre-flight checks, the plan, the states of the night runner; a night interrupted, or cut while running, starts again in the same folder](../../assets/diagrams/night-cycle.svg){ width="100%" }

The contract of the drivers and the files of the runner: [Camera drivers](../camera-drivers.md); what is written in
the night: [Night layout](../../users/night-layout.md); the routes: [the HTTP API](../api.md).

The last picture shows which module calls which.

![The modules of meteorlink.campaign: what the routes of web.py call, and what launch, camera, checks and status call in turn, down to the night runner and its run.json](../../assets/diagrams/dev-campaign-modules.svg){ width="100%" }

**What the package must never do.** Hold the night in the dashboard process: the runner is the only parent of the
driver and of FMDT, in a unit of its own, so a restart of the service cannot touch it. Keep state that the files of
the runner can give: `current_night()` is rebuilt at every call from `plan.json` and `run.json`. Put a value of the
page on a command line unchecked: the settings are checked against the manifest of the driver
(`drivers.check_settings`) and written in a settings file, the FMDT options against `fmdt-detect --help`
(`presets.check_fmdt_options`). Know a camera: what is camera-specific is in its driver. Open a camera that
records. Write in a night folder: the driver, FMDT and the runner do. The two files the dashboard writes there are
`recording`'s: the ground truth, and `trajectories.json` in the folder of a finished FMDT run. Write anything in a
[folder of the nights that is read only](../campaign-internals.md#a-folder-that-is-read-only): `disks.read_only(path)`
is asked before each write.

## The main modules

### launch and nightctl: start and stop a night

`start_night(p)` (`POST /api/start`) starts one camera, or several at once when the body has `cameras: [...]`
(`start_several`: one entry per camera with its own settings, codec, FMDT preset and folder of the nights, on top
of the choices common to all; one start after the other, each with its own result). One start runs at a time
(`START_LOCK`: a second one is answered 409).

For each camera, `_start_night` does this, in order:

1. **Refuses what cannot be** (409): the camera records already, or a camera is being configured. A preview of that
   camera is stopped.
2. **Builds the plan** (`plan_of`), or says why not (400):
    - the destination: the folder of the nights (the one sent, else the default one of `disks`), the night and, in
      it, the folder of the camera (its name, `camnames`: layout 3); or a custom output folder
      (`disks.custom_out`: a name inside the folder of the nights, which it cannot leave; a path that begins with
      `/` or `~/` is refused);
    - the end (`until`, UTC) or a duration;
    - the camera (`drivers.camera`, seen now by its driver) and its settings (`drivers.check_settings`);
    - the checks of the driver (`drivers.check`: an error refuses the start);
    - the codec (one of those the driver writes) and the recording options, each within its bounds;
    - the FMDT preset, or no detection: asked, a driver with `fmdt = false`, or FMDT not built;
    - the cores a camera may take (`cores.config()`), copied in the plan.

    Two refusals protect a night that exists: one in layout 2 (it has no folder per camera, `night.py migrate` first),
    and a folder that holds the recording of another camera (`other_camera`: a name given since to another camera).
    The plan built, 409 when its folder is being recorded by another camera, or when its runner records.
3. **Forgets the end of the night before** (`set_end_override(rid, None)`), and puts the processor in
   *performance* when that mode is chosen (`cpu.sync(night=True)`).
4. **Starts the runner**: `nightctl.start(plan, rid)` writes `plan.json` and the unit of the runner `rid`, and
   starts it.
5. **Waits** up to 25 s (`wait_started`) for the runner to say `running`, or why it refused (400 with
   `"refused": true`). No answer in 25 s: the start is accepted with the status `starting`, and Monitor
   tells the rest. A night just started waits for nothing; only a night resumed waits for its disk, its camera and
   the clock ([After a reboot](../campaign-internals.md#after-a-reboot)).

A start is guarded three times, by three different parts. Read the picture from left to right: the first guard only
advises, the other two refuse.

![Three guards before a night records: the page asks GET /api/preflight, whose problems are advice shown in the confirmation; POST /api/start builds the plan and answers 400 or 409 when it cannot; the night runner checks the programs, the disk and the clock again and says refused](../../assets/diagrams/dev-campaign-start.svg){ width="100%" }

Why three: the pre-flight list is for the eyes of the operator, who may have a reason to go on (a test without GPS).
The plan must be right, or the runner would record something else than what was asked. And the runner checks again
because it may start much later, alone, after a reboot.

`stop_night(p)` stops the night of one camera (`runner`), of several (`runners`) or of all (`all`):
`nightctl.stop(rid)` writes `stop.json` and sends SIGTERM to the runner, which stops the driver cleanly.
`set_night_end(p)` moves the end of one runner, earlier or later (`end_override.json`): the runner reads it all along
and stops the driver itself at the end of the night, so that the end holds even while the dashboard is down.
What is closed then, in which order, and how the last status is chosen:
[Alerts, failures and stops](../campaign-internals.md#alerts-failures-and-stops).

### night and procs: the state, read again every time

```python
from meteorlink.campaign.night import current_night

# the first night Monitor shows; current_night(rid): the one of a runner
night, procs, state = current_night()
# from plan.json and run.json
night["running"], night["status"], night["out"], night["end"]
# a failure, FMDT given up
night["error"], night["error_id"], night["fmdt_state"]
# procs: run_night (the runner), acq (the driver), preview, configure, fmdt, gps, viewer
[p["pid"] for p in procs["fmdt"]]
```

`current_nights()` gives the same for every runner Monitor shows. `procs.scan_procs()` takes the pids of the
`run.json` of every runner (alive ones only), the previews from `previews/<id>.json` (a preview
per camera, the id a hash of the camera key; `preview.json` of the versions before is still read).
Pylon Viewer, which holds the camera, is the one program looked for by name among every process of the machine:
that walk is most of the time of `scan_procs` (10 to 20 ms for 190 processes on the ARM test machine), and the status,
the logs and the images of the live view of Monitor all ask it. It is made every 2 s at most (`procs.VIEWERS`);
what is about to use the camera (a start, a preview, the checks of Start) passes `fresh=True` and looks now.

The Viewer asks one thing at each request: which folders are being recorded. `night.recording_outs()` answers
from the plan and the state of each runner, without `scan_procs`: the `out` of the nights `current_nights()`
gives as running, in the same order (`recordinghost.CampaignHost.running_night`). `current_nights()` took 17 ms of
processor of each request of the page that follows a night on the ARM test machine, the walk through the processes
for 10 of them.

### checks: before the start

`preflight(camera, settings, hours, folder, night, keep_gb, out)` (`GET /api/preflight`) returns a list of
`{"name", "level", "detail"}`, `level` being `ok`, `warn` or `error`:

| Check | Looks at |
|---|---|
| `Folder <name>`, `Folder of the nights`, or `Output folder` | the folders of the nights, or the custom output folder: can it be written, and the hours of recording it holds at the rate of the camera (from the manifest), `keep_gb` left free |
| `Night folder <night>` | the night can take this camera (not a night of layout 2). When the folder of the camera already has segments: a warning with `appends`, its path, since a new launch adds its files to that recording. The page then asks **Add to a folder that exists already?** (the same for an `Output folder`) |
| `Clock (chrony)`, `GPS` | chrony synchronized, and on the time source chosen on the Machine tab; the GPS fix (only when the machine has a GPS). Both only warn for a simulated camera |
| `Clock (set by hand)` | instead of `Clock (chrony)` with the manual time source, unless chrony synchronizes the clock all the same: the clock set by hand can be trusted (`timesource.trust`), when and how it was set. A warning when it was set more than 7 days ago, when a source chrony only watches sees it more than 1 s away, or when the machine has a GPS |
| `Camera`, `Camera settings`, `Camera: <name>` | the camera is seen by its driver, its settings fit the manifest, and each check of the driver |
| `Detection (FMDT)`, `FMDT` | a driver that does not feed FMDT; the FMDT program built |
| `Pylon Viewer`, `Camera free` | nothing else holds the camera |
| `usbfs memory`, `USB power` | the memory Linux gives to USB transfers (1000 MB or more, or no limit); on a Raspberry Pi, the current its devices may ask against what its ports give |
| `Night runner`, `Session` | systemd for the user; linger, so that the night outlives the sessions |

The Machine tab shows them (**Pre-flight checks**); before a start the page lists them in its confirmation. The
server does not refuse a start because of them: `start_night` has its own refusals
([above](#launch-and-nightctl-start-and-stop-a-night)). Which failed check is refused later, and by whom, is drawn in
[Inside Campaign](../campaign-internals.md#what-a-start-goes-through).

A check is one call of `add()` inside `preflight()`. A command goes through `core.run` (it never raises: a missing
program is an answer, rc 127); a check also polled by the status is wrapped in `core.Cached`.

### status: what the Monitor tab shows

`build_status()` (`GET /api/status`) gathers the night, the processes, the last status lines of `acquisition.log`
(`acqlog`), FMDT runs and meteors, disks and their autonomy, clock, GPS, load of the machine (`SysMonitor`, a
thread), the paths of **Files & folders** (`paths_info`; `past_paths(folder)`, `GET /api/paths?folder=`, gives those
of an acquisition recorded before) and the **alerts**.

The picture says where the number of each tile comes from. Read it line by line: a tile is never fresher than the
source at its left, however often the page asks.

![Seven sources read by build_status and the tiles they give: plan.json and run.json the header; acquisition.log the camera, the gaps, the disk write, the RAM pool and FMDT; the newest frame the pixels at 0; the clips or the count of FMDT the meteors; the folders the free disk; chronyc and gpspipe the clock and the GPS; the thread SYSMON the processor, the power and the memory](../../assets/diagrams/dev-campaign-status.svg){ width="100%" }

So the frame rate of the tile *Camera* is the mean between the last two status lines of the driver, about 10 s, even
on a page refreshed every second. `camera_status()` makes the block of one camera, `build_status()` calls it for each
one shown and adds what belongs to the machine: the hours left on a disk divide its free space by the rates of **all**
the cameras that write on it (none recording on it: no hours). Each line of a disk also carries `speed`, what
`diskspeed.py` measured of it: once when the disk is mounted (`watch_loop`, a thread of `campaign.py serve` that looks
at the disks every 10 s), and when an operator asks (`POST /api/disks/speed`). One file is written, synced as it
goes, read again and removed in a folder of the nights of the disk that is open for writing; never while a camera
records (`disks.running_outs`, asked again a few times a second: a night that starts ends the measure), never in a
folder that is read only, never on a disk found not properly unmounted (`disks.UNCLEAN`) or not looked at yet.
(A disk found already mounted is judged on the kernel log since it was plugged in; what the log says before
Campaign itself mounted the disk and saw it clean does not count: `disks_clean.json` of the state folder keeps
where the log ended before that mount, for this boot of the machine.)
The watch forgets a disk only once it is no longer mounted, and concludes nothing from a look that cannot tell
(`lsblk` failed, the configuration cannot be read). The lock of the marks is held for the question only: the folder is noted in
`disks.MEASURED`, which refuses to mark it read only or to unmount its disk meanwhile. Kept per disk (`disks.disk_id`) in
`disk_speed.json` of the state folder.

The next picture is the last line of the one above in detail: how `SysMonitor` turns counters into numbers. At the
top, who sets the pace and who uses the result; at the bottom, the same readings used twice, over 10 s and over 5 s.

![The pages say how often they ask, the shortest period sets how often the counters are read; the tiles show the difference with 10 seconds ago, the curves get one point every 5 seconds, the alerts look at a minute of points and at the temperature of 30 seconds](../../assets/diagrams/dev-campaign-measures.svg){ width="100%" }

Why counters: those of Linux only grow, so the difference between two readings is the exact mean of what happened
between them, however many readings there were. A page that asks twice a second makes the tile move sooner, not jump
more.

- **How often.** Every page asks it every 5 s, or as chosen in ⚙ *Refresh every*, and says so (`?every=`).
  `SysMonitor` measures as often as the fastest page open (0.5 s at least, 5 s when nobody asks), and passes it on
  to `meteorlink-power`.
- **Over which time.** What it shows of the processor is the mean over `SysMonitor.WINDOW` (10 s: `sys.cpu_pct`,
  `iowait_pct`, the busiest core `cpu_max_pct` and `cpu_max_core`, the window really covered `cpu_window_s`); the
  curves and the alerts stay on means over 5 s. The curve of the power is kept apart (`sys.power_hour`): the other
  curves cover 6 h in 360 points, this one the last hour, one mean every 15 s (`POWER_S`, `POWER_STEP`).
- **Slow values** (the GPS) are read in the background (`Cached.recent`): the status never waits for them.
- **Who else reads it.** `roles` counts who is connected from it, and `machine/sounds.py` reads it to play the sound
  of a new alert.
- **The same thread** keeps Campaign off the cores claimed by the cameras (`cores.Follower`).

An alert is one call, with a stable `key` when its text carries numbers that change (the page flashes, the speaker
sounds, only for a new key). The alerts of one camera are in `camera_alerts()`, those of the machine in
`build_status()`:

```python
# camera_alerts()
if acq["gaps_5min"] > 0:
    alert("error", "camera frame gaps: +%d in the last 5 min (total %d)"
          % (acq["gaps_5min"], last["gaps"]), key="gaps|5")
```

In `camera_alerts()`, `alert` adds the runner to the key (`gaps|5@east`), and the name of the camera to the message when
several are shown: the same trouble on two cameras is two alerts. Only the keys `night-failed|...` stay as they are.

A failure of the night or FMDT given up has the key `night-failed|<error_id>`: an error until acknowledged
(`/api/sounds/ack` also writes `acknowledged.json` through `nightctl.acknowledge`), then a warning; `sounds.py`
raises an unacknowledged one again when Campaign starts.

### codec: videos in the place of the raw files

`codec.py` reads what Start asks (`asked`), says why it cannot be (`refusal`: no ffmpeg with libx264, or without the encoder
asked, a pixel format that is not gray or has fewer bits than asked, a driver that does not announce its segments) and puts `"codec": {"quality", "speed"}` in the plan. The night
runner writes it in the record of each launch, which is what the [encoder](recording.md#encoder-the-events-and-the-segments-in-videos)
obeys. A scheduled evening that cannot be encoded is recorded raw: `codec_why` in the plan, said in the log of the night.

`measure()` takes the last frames of the preview of a camera (150 at most, 25 at least, or 2 s of them for a slow camera), writes them in
`/dev/shm` as a segment of 150 frames (50 for H.265, several times slower), there and back (fewer for large frames: 400 MB at most, 115 frames of 1920 x 1200 Mono12p), and runs `python3 -m meteorlink.recording.encode` on it: a process of its own, which encodes and
compares it at each speed as during a night. It is refused while a camera records, and killed when a night starts. The results are in `codec_speed.json` of the
state folder, by camera, with the size, the pixel format and the rate of the frames: a camera whose settings say something
else is said to be not measured. (A camera that does not say its size is taken for the one measured: the texts name that size.)

`qualities()` is what the form is made of: each quality of `encode.QUALITIES` with its codec, its bits, whether it is without loss,
its speeds, and why this machine cannot make it. The page shows three lists (codec, bits, quality) and sends the name they make.

`say()` makes the checks of the pre-flight: too slow (less than the rate of the camera), fast enough alone only (less than
`MARGIN` times it), and the free space to keep when it is less than what the encoder and the driver need on a disk that
fills. A warning in every case. `MARGIN` is 2: with the camera and the detection beside it, the encoder does about half of
what was measured alone (Raspberry Pi 5). How late it ends, the raw files that wait and `rate_left()`, what stays on the
disk for each hour of night, are counted at that speed.

**In Monitor.** `info()` reads what the night runner wrote of the encoder (`encoder` of `run.json`: its pid, its launch, why there is
none) and the state file the encoder writes (`events/encoder_state.json`), and says in one word (`phase`) what it does. `alerts()`
makes the warnings, `log_lines()` the text of its journal for Logs (`which=encoder`), and `stays()` the gigabytes per hour that stay on
the disk, which the hours left are counted with: the videos of what is encoded, the files of the driver for what is not. A segment is late
when it waits more than 10 minutes and more than twice its own length.

### ageing: the old events of the nights that asked for it

`ageing.py` reads what a start asks (`asked`: `age_days`, `age_free_gb`, `age_codec`, `age_speed`: `start/ageing.js`), and puts the
rule in the plan, which the night runner writes in the record of the launch.

`loop()`, a thread of `campaign.py serve`, asks [`recording/ageing.py`](recording.md#ageing-what-becomes-of-the-events-later) every ten minutes, when no
camera records, what is to be done. `work()` then starts `tools/ageing.py --do`, a program of its own at the lowest priority (`nice` 19, `ionice` idle),
and reads what it says. It is stopped as soon as a camera records or the ageing is paused, killed 10 s later if it has not ended, and ends with
Campaign. The pause and the totals are in `STATE_DIR/ageing.json`; a file that cannot be read means paused. `GET /api/ageing` says what is to be
done and what is going on, `POST /api/ageing` pauses it, or lets it go on at once. `shown()` is what `/api/status` gives Monitor (`monitor/ageing.js`): null
when no night asked for it. A [trial](../testing.md#a-trial-of-the-ageing-with-short-days) may shorten the days of the rules: the state then has
`trial_day_s`, and Monitor says so.

### making: a file made before it is downloaded

`making.py` makes the videos and the ZIPs the Viewer asks (`/api/replay/make`), each in a thread.
No browser waits for hours for the first byte of a download: the page asks how far it is, then downloads the file. A long video (more than
`video.MAX_FRAMES`) has a turn of its own, so that the clips and the short ones do not wait for it. The free space is looked at before, less what those being
made still have to write, and every 50 frames: under what is kept free it ends. Its thread has a low priority from its start. `estimate()` gives about the size and the time of a video, from what was measured on real nights, then from the last one
made of that night (`learn`).

`roots()` says where: a hidden folder, `.meteorlink-making`, of the default folder of the nights, when it has the room (50 GB are left free),
else `STATE_DIR/making/` (1 GB left free). It is taken only when it is marked for writing and no night records on its disk; a night that
begins there ends the file being made, and those that wait there go. The ageing begins nothing while there is one: the room it takes is not for long. `disks.MAKING` holds the folder of each such file: while one is made, its folder of the nights cannot be marked
read only, nor removed from the list, nor its disk unmounted (409); a file that only waits for its download is let go instead (`leave`). It is noted under `disks.CHANGE`,
then the mark is read, as for the speed of a disk. What a Campaign that was stopped left is removed when it starts, or when
the disk comes back (`sweep_nights`): only the files of this machine, never in a folder that is read only.

### drivers, presets, fmdt, camera, live, logs

- `drivers`: the manifests of `drivers/*/driver.toml` (read by `drivers/common/mldriver.py`, and read again only
  when the file changes: the status asks them at each refresh), `probe` of each driver (kept 10 s), `cameras()` for the page, `check`, `configure`, the settings file, the data rate of a set of settings.
- `camnames`: the names of the cameras (`<config>/camera_names.json`), unique on the machine, fit to name a folder.
  `campresets`: the camera presets, named sets of settings of a driver.
- `disks`: the folders of the nights and the disks (`campaign.toml`); `automount_loop`, a thread of
  `campaign.py serve`, mounts the known disks that come.
- `presets`: the FMDT presets, shipped (`presets/fmdt/`) and of the user (`<config>/fmdt_presets/`); `check` of a
  preset, `save`, `delete`, `listing` for the page.
- `fmdt`: `apply_fmdt_live` (writes `fmdt_live.json`, then SIGUSR1 to the runner: FMDT ends cleanly and starts again
  with the new values, the recording goes on), `fmdt_pause`, `fmdt_retry`, the runs of FMDT and their terminal
  output for the Logs tab. What the runner does when FMDT ends is drawn in
  [Inside Campaign](../campaign-internals.md#alerts-failures-and-stops).
- `camera`: `<driver> configure`, and the preview, a short acquisition in `/dev/shm` of a camera that does not
  record (one per camera, several at once). `live`: the latest frame being written, pixels at 0, black level, estimate
  of the compression.
- `logs`: the text of a log of the Logs tab (acquisition, night runner, encoder, preview, FMDT runs, journals). `units`: the table
  it is chosen in (`GET /api/units`): the systemd units, read only with `systemctl show`, and under a night the logs of its programs.
- `recordinghost`: `install()`, called by `campaign.py`, gives `recording` a `CampaignHost` (the nights are on the
  disks, one may be running) and lets it follow the per-frame logs of FMDT.

## Where to change what

| Change | Files to touch | Tests and docs |
|---|---|---|
| A new check before the start | `preflight()` in `checks.py` (`add(name, level, detail)`) | the same check, simulated, in `preflight()` of `dev/mock_server.py`; [Campaign](../campaign-internals.md) |
| A new alert of the Monitor tab | in `status.py`, `alert(level, msg, key)`: in `camera_alerts()` for a camera, in `build_status()` for the machine | the `problems` scenario of `dev/mock_server.py`; [Campaign](../campaign-internals.md) |
| A new field of the Start form | `launch.plan_of` (check it, put it in the plan), `nightrun.py` (use it), `launch.defaults()`; `static/app/start/form.js`, and `static/app/start/tabs.js` when each camera has its own value | `start_night` and `defaults` of `dev/mock_server.py`; `dev/test_nightrun.py` |
| A new camera | a driver in `drivers/` ([Camera drivers](../camera-drivers.md)): nothing in Campaign | `dev/test_drivers.py` |
| A new setting of FMDT in the presets | `presets.check`, `nightrun.start_fmdt`, the editor of `static/app/start/presets.js` | `dev/test_nightrun.py` |
| A new file written in the night | `nightrun.py`; its row in `status.night_rows` (Files & folders); `recording/layout.py` if a reader needs its path | `dev/test_nightrun.py`; [Night layout](../../users/night-layout.md) |
| A new route | `meteorlink/web.py`, `roles.OPEN_POST` if an observer may post it | [the HTTP API](../api.md); `dev/mock_server.py` |
| A new value of `/api/status` | `status.build_status`; its reader in `static/app/monitor/status.js` | `dev/mock_server.py`; `dev/snapshot_api.py` compares it before and after |
| How a log is laid out | `static/app/logfmt.js` (`parseLog`, `logHtml`), drawn by `drawLog` of `static/app/logs.js`; the server gives the lines as they are | `node dev/test_logfmt.mjs`; `journal_lines` of `dev/mock_server.py` |
| The systemd services shown in Logs | `units.py`, `static/app/logs.js` (`loadUnits`) | `dev/test_units.py`; `units_view` of `dev/mock_server.py` |
| Disks and night folders | `disks.py` (the configuration `campaign.toml`, `lsblk` for the external disks, `udisksctl` to mount), `static/app/storage.js` (Machine → Disks and folders); the install step `polkit-disks` (`install/steps.sh`); `dev/test_disks.py` | [Installation](../../users/install.md), [Night layout](../../users/night-layout.md) |
| What `recording` asks of Campaign | `recordinghost.py` | `python3 dev/check_names.py` |

The night runner has its own tests (`dev/test_nightrun.py`, fake drivers and a fake FMDT), and so have the disks
and folders (`dev/test_disks.py`), and the units (`dev/test_units.py`): none needs a camera ([Tests and local demos](../testing.md#the-test-suites)). What only the
machine can tell (a real camera, a real disk, systemd) is tried on it. The routes are exercised against the simulated
machine of `dev/mock_server.py` (same JSON shapes) and by the [regression
bench](../testing.md#the-regression-bench-of-the-interface); `dev/snapshot_api.py` compares every read-only answer of
the real dashboard before and after a change.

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

::: meteorlink.campaign.schedule
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.site
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.status
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.twilight
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.campaign.units
    options:
      show_root_heading: true
      heading_level: 3
