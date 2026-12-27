# Inside Campaign

What keeps a night running when the page is closed, where Campaign keeps its files, and how several people share the
labels: for whoever changes it, or looks for the cause of a problem. How to use it is in the
[user guide](../users/campaign/index.md); the modules are in [meteorlink.campaign](modules/campaign.md), the routes in
[the HTTP API](api.md).

Campaign is Python with the standard library, and runs the same on x86-64 and on ARM64. It is used on an Intel mini
PC with Basler cameras, and was tried on a Raspberry Pi 5 (8 GB, Ubuntu Server 26.04), a small and cheap machine to
try it on.

## The service and the options of `campaign.py serve`

On the field machine the dashboard is a systemd **user** service, started at boot:

```bash
# once: writes and enables meteorlink-campaign.service
install/install.sh --profile campaign --only service

scripts/start_dashboard.sh          # restarts it (after an update); never stops a running night
scripts/start_dashboard.sh stop     # stops the dashboard only
scripts/start_dashboard.sh status   # or: journalctl --user -u meteorlink-campaign -f
```

Anywhere else, start it by hand: `python3 campaign.py serve`. One runs per user: a second one is refused, and names
the process of the first (stop the service first, `systemctl --user stop meteorlink-campaign`).

| Option of `campaign.py serve` | What | Default |
|---|---|---|
| `--port` | port of the page | `8765` |
| `--bind` | address listened on (`127.0.0.1`: the machine itself only) | `0.0.0.0` |
| `--config` | the folders of the nights and the disks, chosen in **Machine → Disks and folders** | `~/.config/meteorlink/campaign.toml` |
| `--base` | one more folder of the nights, for this run only (written first by Start, never saved) | none |
| `--drivers-dir` | the camera drivers, one folder each with its `driver.toml` | `drivers/` of MeteorLink |
| `--fmdt-bin` | the FMDT program | `fmdt-detect-opt-no-fail`, in `../fmdt/build/bin/` (next to the folder of MeteorLink) |
| `--preview-root` | where the camera preview writes | `/dev/shm/meteor_preview` |
| `--no-net-watch` | the network connections are neither watched nor settled: for a test server beside an installed Campaign (`dev/soak.py`) | watched |
| `--demo-playlists` | a folder of playlists of the demo cameras (driver `demo`); those of `~/.config/meteorlink/drivers/demo/` are read too | the folder named by the environment variable `METEORLINK_DEMO_DIR` when it is set, else `drivers/demo/playlists` |
| `-v` | one line per request | off |

## The processes and who talks to whom

Campaign is two kinds of processes: the dashboard, one for the machine, and a night runner per camera that records.
In the picture, look at what crosses the gap between the two grey groups: only files and signals. Nothing of a
night lives in the dashboard.

![Browsers talk in HTTP to campaign.py serve, one process with the HTTP server, the monitor of the machine SYSMON and five watchers; each camera that records has its own systemd unit with the night runner, which starts the camera driver, FMDT and the time log; Campaign asks the runner through files and signals and reads run.json; the driver, FMDT and the runner write the folder of the night, which the HTTP server only reads, except the labels and trajectories.json, which it writes](../assets/diagrams/dev-campaign-processes.svg){ width="100%" }

Two things are not in the picture, since they belong to no night: Campaign also starts the driver for a moment to ask
it something (`probe`, `check`, `configure`), and a camera preview (`<driver> preview`) runs in a session of its own
and writes in `/dev/shm`.

The threads `campaign.py serve` starts, beside one thread per connection of a browser:

| Watcher | Looks every | Does |
|---|---|---|
| `SYSMON` (`status.SysMonitor`) | 5 s, or as often as a page asks (0.5 s at least) | measures the machine; reads the temperature every second; keeps Campaign off the cores of the cameras |
| `machine` | 10 s | connects the preferred Bluetooth speaker again; follows the order of the audio outputs |
| `netconf` | 15 s | applies the order of the sources of Internet; follows the source in use |
| `sounds` (several threads) | 5 s and 0.25 s | plays the sound of a new alert, of a new meteor; keeps a Bluetooth speaker awake |
| `cpu` | 5 s | follows the mode *Performance during nights* |
| `automount` | 10 s | mounts the known disks marked *automatic* that come |

Four choices keep the page out of the way of the night:

- **A unit of its own per camera.** The runner is the only parent of the driver and of FMDT: restarting the
  dashboard cannot touch them ([below](#a-night-does-not-depend-on-the-page)).
- **The images of the page at a low priority.** During a night, what a request decodes runs at a low priority, a
  few at a time ([the gate](modules/machine.md#the-gate-of-the-page)).
- **A core for the camera**, when asked: the thread of the driver that takes the frames is alone on it
  ([a core per camera](modules/machine.md#a-core-per-camera)).
- **The meteor clips encoded aside**, so that FMDT never waits for a video
  ([below](#the-meteor-clips-are-encoded-aside)).

A browser keeps its connections to the dashboard open (HTTP/1.1): an image of the Viewer does not pay for a new
connection each time. A connection silent for 60 s is closed.

## A night does not depend on the page

A start writes the plan of the night of a camera and starts its **night runner** (`nightrun.py`) in its own systemd
user unit. **One runner per camera**: several cameras record at the same time, each in its folder of the night, and
each can be stopped alone.

| What | Where |
|---|---|
| the plan, written at Start | `~/.local/state/meteorlink/nights/<runner>/plan.json` |
| what the runner does, written by it | `nights/<runner>/run.json`, and `acquisition/night_runner.log` in the folder of its camera |
| its unit | `meteorlink-night@<runner>.service`; the template `meteorlink-night@.service` is written by Campaign at each start, in `~/.config/systemd/user/` |
| its console | `journalctl --user -u 'meteorlink-night@*' -f` |

The runner is named after the camera, in lower case: `east`, `geminids-west`.

The picture shows two cameras that record at the same time. Read each column from top to bottom: nothing crosses from
one to the other, so one camera can fail, or be stopped, without the other. What they share is at the bottom.

![Two columns, one per camera: a state folder with the plan and the state, a systemd unit with the night runner, the camera driver and FMDT, and a folder in the night; below, what they share: night.json, the clock, the file of the claimed cores and the encoding of the clips](../assets/diagrams/dev-campaign-cameras.svg){ width="100%" }

- **What a runner does.** It starts the camera driver, FMDT and the time log (the clock every minute, the GPS),
  restarts FMDT when it ends, and stops the driver at the end of the night.
- **What does not stop it.** Closing the browser, restarting or a crash of the dashboard, losing the RDP / SSH
  link: the dashboard only reads `run.json`.
- **A crash of the runner itself** is restarted by systemd after 5 s (`Restart=on-failure`, five times in ten
  minutes at most) and the night goes on in the same folder.
- **Linger** keeps the services of the user alive when every RDP or SSH session is closed (the pre-flight checks
  warn if it is off).
- **Without systemd for the user**, the runner is started in a session of its own: it outlives the dashboard, but
  is never restarted after a crash or a reboot.

The unit of before (`meteorlink-night.service`, one camera) is disabled at the first start of a runner.

The picture shows the life of one night. The rounded boxes of the grey group are the states its runner writes in
`run.json`; the dashed line is a night that goes on after its runner was cut.

![The cycle of a night: Start, the pre-flight checks and the plan start a night runner, which goes from starting to running, stopping and finished, or to refused, failed or interrupted; a night interrupted, or cut while running, goes back to starting in the same folder](../assets/diagrams/night-cycle.svg){ width="100%" }

| State | Means |
|---|---|
| *starting* | the runner checks, starts the driver; a night resumed also [waits](#after-a-reboot) for its disk, its camera, the clock |
| *running* | the driver has lived 8 s or more: it records |
| *stopping* | the driver closes its segments, FMDT writes its tracks |
| *finished* | its end, or stopped, or the end of the input of the camera (a demo playlist without loop) |
| *refused* | a check or the driver refused the first start: nothing recorded. A night resumed that cannot start is *failed* |
| *failed* | the driver stopped while recording; or the machine restarted and the night was not to be resumed, or could not be |
| *interrupted* | a clean shutdown: resumed at the next start when the night is to be resumed |

A power cut or a crash of the runner leaves no time to write a state: `run.json` still says *running*. The next runner
compares the `boot_id` kept there with that of the machine, to know which of the two it was
([After a reboot](#after-a-reboot)).

## What a start goes through

Three parts look at a start, one after the other. Read the picture from left to right: the first only advises, the
other two refuse.

![Three guards before a night records: the page asks GET /api/preflight, whose problems are advice shown in the confirmation; POST /api/start builds the plan and answers 400 or 409 when it cannot; the night runner checks the programs, the disk and the clock again and says refused](../assets/diagrams/dev-campaign-start.svg){ width="100%" }

1. **The pre-flight checks** (`GET /api/preflight`, `checks.preflight`). The page asks them for each camera when
   **Start** is clicked, and lists the failed ones and the warnings in its confirmation. They are advice: the
   button **Start despite the failed checks** goes on. The same list is in **Machine → Pre-flight checks**.
2. **The plan** (`POST /api/start`, `launch.plan_of`). Campaign checks every value again and builds `plan.json`.
   What cannot be is refused, and nothing is started: a camera that records already, a camera not seen by its
   driver, a setting outside the manifest, a check of the driver in error (a camera on USB 2), a RAM pool too
   large, a folder of the nights that cannot be written.
3. **The runner** (`nightrun.py`). It checks that the programs of the driver and of FMDT are there and that the disk
   of the night is mounted, makes the folders, and reads the clock: not synchronized, the night is *refused* unless
   **Start even if the clock is not synchronized** was ticked or the camera is simulated. With the manual time
   source the clock is the one set by hand: the night is refused when that clock cannot be trusted (never set,
   lost in a power cut), with the same two exceptions. The page waits up to 25 s for its answer.

The next picture is the first step in detail. At the top, how the checks choose the question the page asks. At the
bottom, why **Start despite the failed checks** exists: some failed checks stop nothing, the others are refused by the
second or the third part all the same. The case of pylon Viewer is the one to know: the night is *running*, but the
driver records nothing until the camera is let go.

![A click on Start asks the pre-flight checks of each camera: an error gives Start anyway?, a folder that holds a recording gives Add to a folder that exists already?, else Start the night?; below, the failed checks sorted by who refuses them: nobody, POST /api/start, or the night runner](../assets/diagrams/dev-campaign-preflight.svg){ width="100%" }

With several cameras, the last question is *Start 2 cameras?*.

Two rules of the destination:

- **A folder that already holds a recording** (the same camera, the same night, started again) is not refused: the
  new launch adds its files to it. The check carries `appends`, and the confirmation becomes **Add to a folder that
  exists already?**, with the button **Add to the existing recording**.
- **A custom output folder** replaces the night folder for one camera. It is a name inside the folder of the nights
  chosen: it cannot leave that folder (not through `..`, not through a link), and cannot look like the name of a
  night (`2026-12-13`). A path that begins with `/` or `~/` is refused: nothing sent to Start makes Campaign write
  outside the folders declared in `campaign.toml` and open for writing.

Each step in detail: [launch and nightctl](modules/campaign.md#launch-and-nightctl-start-and-stop-a-night),
[checks](modules/campaign.md#checks-before-the-start).

## Scheduled nights

A schedule records a night every evening for one camera, from dusk to dawn, between two dates or without end. Start
makes it (**Schedule**, *Multiple nights*: one `POST /api/schedule` per tab), Monitor lists them and cancels them, the
Stop button of the header stops nights and cancels schedules in one window (`static/app/schedule.js`). The status
carries them (`schedules` in `/api/status`), and what is wrong with them as alerts (`schedule.problems`).

- **The schedule** is a file, `STATE_DIR/nights/<runner>/schedule.json`: what Start sends for a night (camera,
  settings, FMDT preset, folder of the nights), the first and the last evening, the twilight (`civil`, `nautical`,
  `astronomical`: the Sun 6, 12 or 18 degrees under the horizon) and a margin.
- **The scheduler** is a process per camera, `campaign.py schedule --runner <runner>`, in its own systemd user unit
  `meteorlink-schedule@<runner>.service`, written and enabled by Campaign: started again at boot and after a crash.
  The dashboard may be stopped or updated, the nights go on. Without systemd it is a process in a session of its own.
- **Each evening** it takes the position of the site, computes the night (`campaign/twilight.py`), waits for its
  start, and starts the night as Start does: same checks, same plan, same night runner. Monitor follows it as any
  night. When the night ends it notes how, then starts itself again (`os.execv`); it does so too a minute after the
  files of MeteorLink changed: the next night runs the code of the day.
- **Nothing is kept in memory** from one look to the next (every 30 s at most): the schedule, the clock and its notes
  (`schedule_state.json`: the evenings recorded, skipped or being tried) are read again, and the decision made again.
  Killed or restarted at any moment, the scheduler comes back to the same decision. An evening that was recorded is
  never recorded twice, even when the clock steps back: only a clock set by hand opens it again (the manual time
  source, below).
- **The position** (`campaign/site.py`): the fix of the GPS; without a fix, the position typed
  (`/api/machine/site`); without one either, the last fix the GPS gave. A position typed can be forced. Without any,
  the scheduler waits and says so. The night keeps it in `config/schedule.json`, with the evening and the twilight.
- **An evening is skipped**, and said in the history, when the Sun does not go far enough under the horizon (summer at
  high latitudes), or when the night could not be started (camera or disk not there): tried again while the night
  lasts, every 5 minutes for the first six tries, then every 15 minutes. A night that fails while recording is tried
  again the same way. So is a night whose driver ended by itself with status 0 (the end of its input) more than two
  minutes before the end of the night: the runner says how a night finished (`ended_by` in `run.json`: `stop`,
  `time` or `driver`, and `driver_ended`, when the driver did), and only the first two close the evening. **Stop
  night** asked while a night ends by itself (the dashboard then writes `stop.json` without a signal) closes the
  evening too. Between two tries there is no night to stop: cancelling the schedule is what ends the tries.
- **The clock** is looked at before each start, by the rule of the runner, so that no night is started to be
  refused. Synchronized, or nothing can tell (no chrony, and systemd does not say), it is used. Not synchronized,
  the schedule waits for it, and the alert is an error once the machine has been up for 10 minutes. Three schedules
  start all the same after these 10 minutes, as their runner would: one made with **Start even if the clock is not
  synchronized** (`force` in its request), one of a simulated camera (`simulated` in `schedule.json`), and any
  schedule on a machine without chrony. A warning then says the times may be wrong, and each night keeps
  `clock_synchronized` in its `config/schedule.json` (`null` where nothing can tell).
- **A clock back in time.** The notes keep the last time the clock was synchronized (`clock`: `synchronized`, `at`,
  `wrong`, `long`, `sid`; `at` is noted again every 10 minutes). Not synchronized and seen more than 2 minutes
  before that time, the clock is wrong for sure (a machine without a clock of its own that lost its power starts
  again from an old date): no night starts, whatever the schedule. It stays wrong once it has gone past that time
  (it is late by as long as the machine was off), until it is synchronized. The alert is an error once the machine
  has been up for 10 minutes: before that chrony may just not have had its time. What a schedule noted is not for
  the next one (`sid`). With no source of time, the way out is to stop the night that waits, choose **Manual** as
  the time source and set the time: the schedule then starts the night of the evening again. Without chrony the
  runner does not check the clock, and the schedule never says it wrong: unless the time source is manual, where
  the clock set by hand is checked by its note, chrony or not.
- **The manual time source.** The scheduler asks the same question as the runner (`timesource.trust`, through
  `checks.check_clock`): a clock set by hand that can be trusted is a clock that is synchronized. One that cannot
  (never set, lost in a power cut) keeps the nights from starting, and nothing is waited for: no source will ever
  set it, so the alert is an error at once, with what to do (`clock.why` in the notes), and a schedule made to
  start all the same starts at once. The clock is asked again as soon as it was set (`Deps.clock_set`: the last
  setting by hand in the note of the clock), not minutes later. A setting may move the clock by days and needs
  the night stopped: the evenings the clock of before gave for done, whose night is not over by the new clock,
  are open again (`reopened` in the history, `Scheduler.reopens`). The night stopped to set the clock starts
  again, and an evening recorded under a wrong date is not taken for done when it comes. Only the evenings of the
  schedule are (`first` to `last`), and not a night that ended at its end, also when that end was moved earlier
  from Monitor (`ended_by`, `ended_at` in the history). A schedule whose last night was stopped does not end
  before that night is over (`waiting`: `STOPPED_WAIT`, which is no alert), or the setting would find no schedule
  to start it again. A clock set past the last evening ends the schedule all the same: once the clock is right
  the night of the evening is started by hand, and the schedule made again for the evenings to come (`create()`
  does not open again an evening given for done). A note of the clock that cannot be read for a moment is not a setting (`Deps.clock_set`: `False`); one
  that is damaged is no note (`None`: the clock is to be set, and that setting is a new one).
- **A clock its note takes for good and a night knows wrong.** A time restored at the start of the machine can be
  after the last time the dashboard noted (`seen`, every 10 min) and before the last time the night wrote. The
  runner that resumes sees it (`clock_behind`), ends its night in error, and says the clock lost beside the note
  (`timesource.say_lost`: `manual_time.json.lost`, for the setting the note holds; the dashboard alone writes the
  note). `read_note()` gives it as `lost`: the scheduler, Start and Monitor all read a clock to be set, and no
  other night is recorded by it. A night that is not resumed (stopped or over while its runner was down, no
  restart after a reboot asked) says it too, when its runner is started. A clock set **after** the night last
  wrote is behind because it was set so: the night goes on by it. `Runner.set_since_floor` tells it by the
  setting itself: the clock is never set while a runner lives, so a setting that is not the one the note held
  when the night last took its clock (`clock_note_at` in `run.json`, the `at` of that setting) was made since.
- **The runner has the same rule for a night it resumes** (where chrony is installed). At its start it compares the
  clock with the last time the night wrote (`updated` in `run.json`): more than 2 minutes before it when that night
  ran by a synchronized clock (`clock_synced`: chrony then keeps the clock of the machine in step, `rtcsync` in the
  chrony.conf of Debian and Ubuntu; Monitor and the install check of the step `chrony-gps` say it when that line is
  missing, `timesource.rtc_kept`), more than 6 hours when it did not. A clock that was never synchronized and the
  one the machine keeps while it is off drift apart, by minutes in a month: that is not a clock that was lost,
  which starts again from an old date, months back as a rule. The time is kept as `clock_floor`, and a clock seen before it as
  `clock_behind`, from the first write of the resume until the clock is found good: through a crash of the runner,
  a shutdown, a wait for the disk. With the manual time source nothing is waited for (`Runner.by_hand`): a night
  that resumes with a clock that cannot be trusted any more, or that is before the last time the night wrote, ends
  in error before it waits for its disk, and the clock is then free to be set (it cannot be while a night runner
  lives). A night that ran with the clock not checked goes on so. `run.json` says what makes the clock good
  (`clock_by`: `chrony` or `manual`) and, by hand, the setting (`clock_set`); `time/chrony_start_<launch>.txt`
  says it too. A clock that is only not synchronized is waited for 10 minutes, then the night is
  recorded all the same. One that was seen behind is waited for without a limit (`clock_wrong` after 10 minutes:
  the alert of the night is then an error, and its schedule does not say it a second time), until it is
  synchronized, the night is stopped, or its end comes by that clock (it is late: the night is over, `finished`
  without a start of the driver). The scheduler takes the word of the runner of its own night (`clock_behind`) as
  it takes its own: a machine that never had a synchronized clock has no `at` to compare with.
- **The name of a launch** is the time the runner started, by the clock of the machine. It names the files of the
  launch (`time/chrony_<launch>.csv`, `fmdt/live/<launch>_run_<n>/`) and Monitor reads it as a time (the log since
  then, the runs of FMDT of this launch). A resume that waited (the disk, the camera, the clock) takes its name
  again when the clock was set by more than 5 seconds meanwhile (`Runner.name_again`, looked at every 5 seconds
  of a wait): a machine that started from an old date would else hide the launch behind the ones before. Nothing is
  recorded under the first name. A clock set once the night records leaves the name as it is: on a machine without
  chrony, or after a night was recorded all the same with a clock that was only not synchronized.
- **How often.** The clock is asked every 10 minutes while it is synchronized; while it is not, at each look
  during the first 10 minutes of the machine or while it is said wrong, every 2 minutes after that. A look during which
  the clock moved by more than a minute (chrony stepped it) decides nothing about the next night. *Not
  synchronized* is what chrony says from its start to its first synchronization: a GPS lost while the machine runs
  leaves the clock synchronized, on its last fix (the alert **GPS LOST** says it).
- **Linger** (`loginctl enable-linger`, a required step of `install.sh`): without it the unit of the scheduler stops
  with the last session of the user and does not start with the machine. An alert says so as long as a schedule goes
  on (`linger` in `GET /api/schedule`; the test of the Machine tab).
- **A night is known by its plan**: `plan.json` of the runner says the evening it is the night of. A scheduler killed
  while it started a night, or whose notes were lost, finds the night again and does not start the evening twice.
- **Nothing ends the scheduler but its schedule**: a fault of a look is written in its journal and the next look comes
  30 s later; systemd starts it again without limit; notes that cannot be written (a disk that is full) are written at
  a later look. A scheduler that is killed while its schedule goes on ends as a failure, and is started again. A
  schedule with a last evening ends only with a clock that is synchronized.
- **One start at a time** on the machine (`STATE_DIR/start.lock`): the cameras of a site have the same dusk, and
  start one after the other. A start that hangs is waited for 3 minutes, not more.
- **The disks**: the dashboard mounts the disks of the nights; when it does not run, the scheduler does it before a
  start and during the night (a night resumed after a restart waits for its disk). The folder of the nights is the one
  chosen when the schedule was created: never another one.
- **Stop night** stops the night of this evening; the schedule goes on the next evening. `POST /api/schedule/stop`
  ends the schedule and leaves the night going on alone.
- **A night by hand** is refused for a camera that has a schedule. A schedule sent again for the same camera replaces
  the first one: the night going on is left alone, the new choices are for the next one. An evening recorded to its
  end, or stopped, is not recorded again by the new schedule; one the first schedule skipped is looked at again.

## The folders and the disks: `campaign.toml`

**Machine → Disks and folders** writes this file. A folder on an external disk is kept as the UUID of its file system
and the path inside it, not as a path of the machine: the place where a disk is mounted changes with its label, and
two disks may have the same label.

```toml
# ~/.config/meteorlink/campaign.toml (written by the page; edit it by hand only while Campaign is stopped)
[[folders]]
disk = "5E2C-91A0"                # on this external disk (UUID); path is inside it ("" for its root)
path = "meteors/2026/cam1"
write = true                      # Start may record in it
default = true                    # the one Start offers first

[[folders]]
path = "/data/archive/nights"     # no disk: an absolute path
write = false                     # read only: MeteorLink writes nothing in it

[[disks]]
uuid = "5E2C-91A0"
label = "FIELD-SSD"               # as it was when added
automount = true
```

The picture shows how such an entry becomes a path again, each time the folders are read (`disks.folders`). The box
at the right of each question is the state the page shows when the answer is no.

![An entry with the UUID of a disk and a path: is a disk with this UUID plugged in, is it mounted, is the folder there, can it be written; each no gives a state: not plugged in, not mounted, missing, read-only; else ok](../assets/diagrams/dev-campaign-disks.svg){ width="100%" }

A folder without `disk` only answers the last two questions.

### A folder that is read only

A folder whose `write` is false, or that cannot be written now (state `read-only`), is **read only**: no program of
MeteorLink writes, makes or removes anything in it. The rule is one question, `disks.read_only(path)`, asked before
each write and never kept, since the operator may change the mark at any time. It answers `None`, or why:

| Answer | When |
|---|---|
| `None` | `path` is in a folder of the list that is marked for writing and can be written, or in no folder of the list |
| not marked for writing | its folder has `write = false` |
| cannot be written now | the rights of the folder, or a disk mounted read-only |
| the folders are not known | `campaign.toml` cannot be read, or one of its folders is not understood (`disks._clean`): which folder is closed is not known, so every path is read only until it can. The same when a folder that is read only is on a disk, `lsblk` fails and the kernel does not say what is mounted (no `/dev/disk/by-uuid`, no `/proc/self/mounts`); a disk the kernel does not know by its UUID is taken as not plugged in. An error that may pass without the file changing (its rights, too many files open) is not kept: the file is read again at the next question |

The folder of a path is the most precise one of the list that holds it, links resolved: a folder marked for writing
inside one that is read only can be written, and the reverse. The same place named twice is read only if one of the
two is: in the file, by a link, or by `--base` (the line of the file is then the one shown, with its box; when the
file marks that folder for writing, the line is the one of this run, and it carries the box of the line of the
file). The page shows one line per place, and what is asked of it (`write`, `remove`) is done to every line of the
file for that place; the place is the default one when one of its lines is. A folder added inside one that is read
only starts read only.

A folder holds a path by its name **or by what it is** (`disks._place`: device and inode of each folder above the
path): on a file system that ignores the case of the names (exFAT, FAT, APFS), or with a disk mounted at two places,
one folder has several names, and a name written another way must not escape the mark. A folder of the list on an
external disk is placed where `lsblk` says the disk is mounted, else where the kernel says it is
(`disks.kernel_mounts`, from `/proc/self/mounts`): `lsblk` may fail, answers at most every 2 s, names one mount
point per device (the kernel has them all: the one where the folder is, is taken), and the mark must not go away
with it.

While the file cannot be read, the three routes that write it (`folder`, `disk`, `timezone`) answer 409 and leave it
as it is: written over, it would lose its folders and their marks. `disks.save` flushes the file to the disk before
it replaces the old one, so that a power cut does not leave it empty.

| Who writes in a night | What it does in a folder that is read only |
|---|---|
| The labels (`recording.groundtruth.Store`) | every change is refused before anything is touched, on the disk, in memory and in the copy of the state folder; the routes answer 403 and `GET /api/gt` says `readonly` with the reason, so the page shows the labels with its buttons off |
| The trajectories of a run (`replay._save_trajectories`) | written in `~/.local/state/meteorlink/traj_cache/` instead of next to the run, and read from there; the 500 newest files are kept |
| A new folder (`disks.make_dir`) | refused (403) |
| The preview of a camera (`camera.start_preview`) | refused (403) when the server was told to keep the previews in such a folder (`--preview-root`; by default they are in memory). What is left of a preview that ended is not removed from a folder marked read only since |
| Start (`launch.plan_of`) | the night is refused |
| The night runner (`nightrun.Runner.check`) | asks at each of its starts, a resume too: the night is refused, nothing is made, and what a launch before left running is stopped. When the question itself fails, the night is refused too. The plan carries where the folders are kept (`folders_cfg`: the file of the server, `--base`) |
| The tools (`tools/segz.py`, `logz.py`, `night.py`) | refuse what writes; they read the folders of the account that runs them (`disks.install_marks`), from the file named by `METEORLINK_CAMPAIGN_CONFIG` when there is one (the runner gives the file of the server to the packing it starts). `night.py migrate` moves a whole night: it is refused too when a folder that is read only is inside the night (`read_only(path, tree=True)`), and a night that would get a new name in a folder that is read only is not begun (`--keep-name` moves it where it is) |

**The mark is not set under a writer.** Unticking *write*, and taking the folder out of the list, are refused (409)
while a night records where the mark of the folder decides, while programs of a night outlive a runner that crashed
(`nightrun.left_running`), while the preview of a camera is kept there (`--preview-root`), and while a program
**says** it writes there (`recording/writers.py`): the packing of the
per-frame logs, handed over at the end of a night, and each tool of `tools/` (`host.announce`, called before each
question by `segz`, `logz` and `night.py`). Such a program holds a lock on a file of its own in
`~/.local/state/meteorlink/writers/` that names the folder and the program; the lock goes with the process, however
it ends. The order makes it safe without a lock shared by all: a writer **says** that it writes, **then asks** whether
its folder is read only; Campaign **writes** the mark, **then looks** for writers, and takes the mark back when it
finds one. Whatever the order of the two, one sees the other. The runner waits, at its end, for the packing it hands
over to have said so (two minutes at most). When that packing is a unit of its own (`systemd-run --user`), the runner
gives it its `HOME` and its `XDG_CONFIG_HOME` (`nightrun.Runner.unit_env`): a unit starts with the environment of the
user manager, not with the one of the runner, and the packing must say that it writes where the runner looks, and
read the same file of the folders. A program that cannot say so (the disk of the state folder is full) is told, and goes on: its
own look at the mark is then all that protects the folder.

The server itself says nothing in that list: it would say it for ever. Its own writes (a label, the trajectories of
a run, a new folder, the start of a preview) are short and made under one lock, `disks.CHANGE` (`host.writing`),
which each change of `campaign.toml` holds from its reading to its writing: the mark is never written between the
look of the server and its write, and two changes of the page never write over each other.

What the mark does not do: the disk stays mounted for writing, and nothing stops a program that is not MeteorLink.
Among the programs of MeteorLink, three are outside the rule: a camera driver or `bin2binz` started by hand with the
folder as its output; a tool run from another account, which reads another `campaign.toml`; and, on a machine
without systemd only, the encoders of the last clips of a night whose runner crashed or stopped waiting for them
(with systemd they end with the unit of the night).

`dev/test_readonly.py` compares the tree of a folder that is read only before and after the labels, the trajectories,
a new folder, the runner and the tools; the preview and Start are in `dev/test_drivers.py`
(`test_campaign_previews`), a night resumed in `dev/test_nightrun.py` (`test_folder_read_only`).

## Where detections are read from during a night

During a night, a meteor is placed on the timeline once its track is finished (from the per-frame logs of FMDT,
4 to 8 s after the meteor); before that it is outlined, from the time of its clip. When the run ends, `tracks.txt`
is used. The positions of each track are kept in `trajectories.json` of the run; when that file is missing for a
finished run (a night copied without it), the Viewer builds it again from the packed per-frame logs
(`frame_logs.logz`).

## What each control does exactly

The user guide says how to use the page; here are the exact rules, limits and files.

### After a reboot

- Back by themselves: the dashboard, gpsd, chrony, the USB memory setting. Wait for the GPS fix and the clock sync.
- A night that was running comes back only if it was started with **Restart acquisition automatically after
  reboot** (Start, section 5). Without the option the night ends, with an error in the notification center: start it
  again from Start.
- An external disk is mounted by GNOME only when a desktop session is open. The dashboard mounts the known disks
  marked *automatic* at start and whenever they are plugged in (**Machine → Disks and folders**); without a desktop
  session this needs the polkit rule of the install step `polkit-disks`.

The picture shows what the night runner does when systemd starts it again, after a reboot or after a crash of its own
(`Runner.decide`, then `Runner.main`). First three questions, then three waits with one check between them.

![The runner started again: a night over already is left; one stopped or whose end is less than 60 seconds away is finished; after a restart of the machine without the option it is failed; else the runner waits for the disk, 15 minutes at most, checks that the driver and FMDT are there, waits for the camera, 5 minutes, and the clock, 10 minutes, then records in the same folder](../assets/diagrams/dev-campaign-resume.svg){ width="100%" }

- **A crash needs no option.** The option is only asked for when the machine restarted: a runner that crashed goes on
  with its night in any case.
- **A night planned that never began** (the machine restarted before its runner wrote anything) is *failed* at once:
  start it again from Start.
- **Why wait at all.** At boot the runner may start before the dashboard has mounted the disk, before the camera is
  seen on the USB bus, and before chrony has a source. Monitor says what it waits for.
- **Why the clock is different.** A night without its disk or its camera records nothing: it fails, with an error in
  the notification center. A night with a doubtful clock is still worth having: it records, and its log says so.
- **While it waits**, **Stop night** ends the night. A wait for the disk or the camera also gives up when the planned
  end is less than 60 s away: the night has failed.
- **A night just started waits for none of the three**: what is missing is refused at once, while somebody is there
  to put it right.

### The blocks of the Machine tab

The blocks, in the order of the page:

| Block | What |
|---|---|
| Pre-flight checks | the checks Start runs, for the camera and the folder of the current tab of Start: folders, clock, GPS, camera, FMDT, night runner |
| Disks and folders | where the nights are recorded and read, and the external disks; see below |
| Processor | its mode (**Automatic**, **Performance**, **Performance during nights**) and its **Highest frequency**; **Cores of the cameras**: the cores kept for the acquisitions. The modes need the install step `cpu` |
| Site | the position of the machine, for the scheduled nights, and the time zone of the site, for the names of the nights (below, with the folders) |
| Time | the one time source the clock follows: **GPS** (in the field) or **Internet** servers (those of Ubuntu, or up to 8 of your own), or **Manual** (no source is followed: the clock is set by hand in the same section); a change restarts chrony and is refused during a night. It needs the install step `timesource`. What a night keeps of the clock: [the time log](../users/night-layout.md#the-time-log) |
| Audio output of the machine, Bluetooth | the speaker of the machine; search and pair a Bluetooth device (speaker, keyboard, mouse). Each is shown when its programs are there (`pw-dump`; `bluetoothctl`): on a machine without a graphical interface, after the installer steps `audio` and `bluetooth` |
| Sounds (mixer) | one sound per event (meteor, error, warning, reminder), played by the machine and/or by this browser |
| File indexer (GNOME localsearch) | costly, keep it off during a night |
| Network | every interface and its role; **Change…**; **Order of the Internet sources**. See below |
| Remote desktop (RDP) | read only: how the machine is reached; what needs rights is shown as a command to type |
| Machine configuration | the settings of the machine, checked read only |

**The Network block** shows every interface (Ethernet, Wi-Fi, a phone by USB) with its role (serves a network or is
a client of one), its address and link, the devices it serves, which one brings Internet, which one this page comes
through, and where the name of the machine (`NAME.local`) answers. The Wi-Fi in detail (its settings, the devices
connected) is under **Details**, on the line of the Wi-Fi.

- **Change…** sets the role of an Ethernet port (serves a network: DHCP and Internet shared; or client: DHCP or a
  fixed address) or of the Wi-Fi (access point: name, passphrase, band 2.4 or 5 GHz, channel, width; or client of a
  network seen or typed, the known networks with their priority).
- Every change is **undone by itself after 2 minutes** unless it is kept from the page (NetworkManager does it, even
  if Campaign stops). The way back in chosen at the installation (step `net-roles`) is never changed. The changes
  need the install step `polkit-net`. How it works:
  [netconf](modules/machine.md#the-change-undoes-itself).
- While the machine is the access point its card does not look around: type the name of the network to join. The
  access point and a client connection at once are not offered: a known network in reach wins, the access point
  comes back when none is.
- **Order of the Internet sources**: the sources in order (Ethernet ports, the Wi-Fi as client, a phone shared by
  USB). The first one connected is used, the next ones take over in that order; an alert when Internet is lost, and
  for 10 minutes when a source further in the list takes over.

### Folders, disks and time zone

- **Folders of the nights.** Each one holds night folders (`<folder>/<night>/<camera>`, a night being named after the
  date of its evening, `2026-12-13`, and holding a folder per camera, named after it: [The folder of a
  night](../users/night-layout.md)). The Viewer reads them all; Start records
  in the default one (the green ★) unless another one is chosen in its list, and only in those ticked *write*. **Add a
  folder…** opens a folder browser (the home folder, each external disk, the whole machine), where a new folder can
  also be made. A folder on an external disk is kept as the UUID of the disk plus the path inside it: it is found
  again wherever the disk is mounted next time (another label, a second disk of the same name). Taking a folder out of
  the list deletes nothing; it is refused while the night records in it. A folder on the disk of the system is
  accepted as any other (the check says *internal disk, shared with the system*); a folder whose own disk is not
  mounted is refused, so that a night never fills the disk of the system by mistake.
- **Time zone of the site** (shown in the section **Site**, with the position). The nights are named after the date of their evening, local time of the site: until
  08:00 a night is still the one of the evening before. It is chosen in a list of the time zones, each with its
  offset, filtered by what is typed, then **Save**; the note says the zone used and the name tonight's night would
  take. Only the name of the folder follows the local time: every time recorded in it is in UTC, the names of the files
  included. *(this machine)*, the first line: the time zone of the machine. It is kept in
  `campaign.toml` (`site_time_zone`); the clock and the time zone of the system are not changed.
- **External disks.** The disks plugged in (USB, Thunderbolt...: removable or hot-plugged; never an internal one, nor
  the one the system runs on, such as the SD card of a Raspberry Pi),
  and the known ones that are not. **Mount** / **Unmount** (before unplugging; refused while the night records on
  it); *automatic*: mounted at start and whenever it is plugged in. A disk unmounted from the page is not mounted
  again until it is unplugged. A disk is known by the UUID of its file system, not by its label; **Forget** takes a
  known disk that is not plugged in out of the list.
- **A disk cut while it was written.** exFAT and FAT have no journal: writing on damaged tables can lose the files that
  are still there, and only the kernel log says that a volume was not properly unmounted. Hence the look before
  writing drawn below (`disks._mount`).
- Without a desktop session (at boot, over SSH) udisks needs the polkit rule of the install step `polkit-disks`,
  which lets the user of the dashboard mount any external disk.

![Mounting a disk: one with a journal is mounted for writing; an exFAT or FAT one is first mounted read-only, and mounted again for writing only when the kernel log does not say that it was not properly unmounted; else it stays read-only until Allow writing](../assets/diagrams/dev-campaign-mount.svg){ width="100%" }

Two limits of this look:

- The kernel log is read by the members of the groups `adm` or `systemd-journal`. A log that cannot be read says
  nothing, and the disk is mounted for writing.
- A disk found already mounted (by the desktop, or before Campaign was restarted) is looked up in that log from the
  moment it was plugged in. Campaign raises the alert, but leaves the disk as it is mounted.

### The camera preview, the presets and the names

- **A preview per camera, several at once.** The **Camera ▾** menu of the toolbar, next to **Image ▾**, lists the
  cameras with what each one does (recording a night, preview, idle) and whether it is simulated; the one chosen is
  the camera of the **Camera settings** panel, and its image is the one shown.
- **The commands are in the playback bar**, in the place of Play: **▶ Start preview**, **■ Stop preview**,
  **■ Stop all** (when two or more run), and how many minutes a preview lasts. Like the playback bar of a night, its
  grip ⠿ moves it above the image or back under it.
- **A camera that records a night has no preview**: watch it in **Source: Current night**, with **● Live**. Starting
  the night of a camera stops its preview only.
- **The Camera settings panel** shows the settings of the driver of the camera chosen, with the values of Start for
  that camera. **↻ Restart the preview** opens the camera again with them. **Apply & read back** writes them into
  the camera (the `configure` command of the driver) and shows the values it took. **↺ Reset** puts them back to
  their defaults and applies them (a webcam also gets its factory controls back). The panel docks at the left, under
  or at the right of the image (◧ ⬓ ◨).
- **A driver that keeps its settings in a file of its own** (a `.pfs` for a Basler camera): **Apply & save** also
  saves the configuration the camera took in a new file, in `~/.config/meteorlink/drivers/<driver>/`. The field of
  that file (**Camera file (.pfs)**) then lists it, with the files of the driver, here and in Start; any path can
  still be typed.

**Camera preset** (same panel, and in each tab of Start): a named set of settings of a driver, saved on this machine
in `~/.config/meteorlink/camera_presets/<driver>/`, for every driver (a Basler camera, a webcam, a demo camera). Choose
one: its values fill the fields (a setting it does not hold takes its default). **Save the preset** saves the fields
as they are under the name typed (a preset of that name is overwritten after a question); **Delete** removes the
one chosen. The list shows the preset whose values are those of the fields, and none as soon as a field differs.
For a Basler camera, a `.pfs` (Apply & save) is the configuration written into the camera; a camera preset is the
fields of the page, the `.pfs` among them.

**Name of this camera** (same panel): a name of your own for the camera chosen, on this machine (East, Zenith, Roof
webcam…), saved in `~/.config/meteorlink/camera_names.json`. It is shown in the camera lists and in Monitor and
written in the night (`config/camera.json`). It names the folder of the camera in each night (`<night>/<name>/`): give
it before the first night of the camera, so that all its nights use the same folder. Unique on the machine (case
ignored); letters, digits, space `_ . -`, 40 at most. Empty: the camera's own name (a demo camera of a playlist, the
user-defined name of a Basler camera, set in pylon Viewer), else a name made of its model and serial number.

### The Start tab

**Camera and its settings.** The list holds the cameras the drivers see now, as `driver:camera` ([Cameras and
dependencies](../users/cameras.md)); a simulated camera (the demo videos, the pylon emulator) is marked *SIMULATED*:
it records a night like a camera, without a sky. The fields under it come from the manifest of its driver
(`driver.toml`: for a Basler, the `.pfs`, the pixel format, the frame rate, the exposure, the gain, the gamma and the
black level); a field left empty keeps the default shown in grey, and a range is the one the camera itself gives. The
values are kept in the browser, **per camera**: a black level or a camera file does not go to another camera of the
same driver. Viewer shows the same values for the same camera. The line under them gives the raw data rate of these
settings (from the manifest), how many hours the chosen folder holds and how much the night needs until its stop time.

**Compression.** `none` writes `seg_*.bin`; `zstd` or `lz4` ask the driver to write lossless `seg_*.binz`
([format](../segment-format.md)); the list holds the codecs the driver can write, and starts on `zstd` when the driver
has it and no choice was made in this browser. **Measure the compression** reads the frames of the camera of the tab
and reports the ratio, the GB per hour, the hours the disk would hold and the speed of this machine; nothing is
written, and the result stays in the tab of that camera. The frames: those of its night when it records (the camera is
not disturbed), else of its preview when it runs (with the settings of that preview), else of a preview of about 20 s
opened for the measure with the settings of the tab, then closed. That last one asks first when the camera is real, or
when other cameras record or are previewed (the preview and the measure may slow them down).

**Segment length, RAM frame pool** (under the compression) and **Keep free on the disk** (section 1); empty: the
driver's, kept from one night to the next. The segment length is the time of one raw file (120 s; 10 to 3600). Below
the free space to keep (20 GB) the driver stops writing segments, FMDT goes on. The RAM frame pool holds the frames
while the disk is slow for a moment (Basler: 4096 MB, about 50 s at 311 GB/h); the note says how many seconds it holds
and how much of the memory of the machine it takes: on a small machine (a Raspberry Pi) take less. Start refuses a
pool above 80 % of the memory or that leaves less than 1.5 GB to the rest, the driver's included.

**A camera on USB 2** (a Basler camera on a USB 2 port, or a USB 3 camera that came back at USB 2 speed after a bad
contact) cannot carry its frames: Start refuses it, even forced, and the notification center shows an error that
says to plug it into a USB 3 port (blue inside), on a USB 3 cable. During a night, the same error for its camera:
frames may be lost.

**Black level** (a driver with a `black_level` setting: Basler). At 0 the camera cuts the dark half of the sky noise.
Start a camera preview and raise the value until the Monitor tile *Pixels at 0* reads 0 %; aim for 5 to 8 times the
noise. **Calibrate the black level** finds it by itself, in the dark only (night sky or cap on), in about 30 s, and
writes it in the setting. -1: the value of the `.pfs`. The original `.pfs` is never changed. One calibration is
kept per camera: the note next to the button says whether the level of the field is the calibrated one, and the
confirmation of Start warns when a real camera starts with another one.

**FMDT presets.** A preset is a file that holds every setting of FMDT for a camera and a lens: the 4 detection
settings (`--ccl-hyst-lo`, `--ccl-hyst-hi`, `--knn-d`, `--trk-ddev`), the other numeric ones (`--trk-angle`,
`--mrp-s-min`, ...), any other option of `fmdt-detect`, whether FMDT writes a clip of each meteor and the frames kept
around the meteor in it, the conversion to 8 bits (shift, black level: `auto` or a value) and the noise margin of the
automatic black level. Its name says what it is for, e.g. `fmdt_sen_acA1920-40um_lens_12_5mm_1_4f` (sensor, lens). The
list offers first the presets made for the model of the camera. Those shipped with MeteorLink are in `presets/fmdt/`;
**See / edit** shows every value of the one chosen and saves the values changed as a preset of yours, in
`~/.config/meteorlink/fmdt_presets/` (a shipped preset keeps its values: save it under another name). The other
options are checked while typing against the `--help` of FMDT: an unknown option, a missing value, or one the night
sets itself (input, output, logs) refuses the save. The preset used is copied into the night
(`config/fmdt_preset.json`). A camera whose driver cannot feed FMDT (`fmdt = false` in its manifest) records without
detection: Start says so, and a warning stays in the notification center during the night.

**Several cameras.** Each camera records its own night, in its folder `<night>/<its name>/`, with its own runner.
Above the sections Camera and Detection, a tab per camera to start, and **+ Add a camera** last: it adds a tab with
the first camera that is free (in no other tab, not recording). Each tab holds the choices of its camera: the camera,
the settings of its driver, its **folder of the nights** (two cameras may record on two disks: each then has its own
`<folder>/<night>/`), the compression, the segment length, the RAM pool, the black level, the FMDT preset or **No
detection**; **×** removes a tab. A camera in a tab cannot be chosen in another one. A custom output folder is for one
tab only. The tabs and their choices are kept in the browser. **Start** launches every tab at once, after the
pre-flight checks of each camera: the confirmation says once what is common to all (the disk, the GPS, the clock, the
stop time) and then each camera with its own checks and choices; each one then says whether it started. To add a
camera to the ones that record, start it alone later (a tab with it only): Start refuses only a camera that records
already, and names the tab that does. A camera preview or configuration is refused only on a camera that records.

Above the button, one line per camera of the tabs says what will start and in which folder: **REAL NIGHT** (a real
camera) or **SIMULATED NIGHT** (no real camera). The button says the same, and how many cameras: **▶ Start the
REAL night (2 cameras)**. Clicking it runs the pre-flight checks; the confirmation lists the failed checks and
the warnings. Once started, the page goes to Monitor.

### Alerts, failures and stops

Alerts (gaps, FMDT off or dropping frames, disk full before the planned end, clock not locked on the GPS, GPS without
fix, camera missing, memory short, ...) go to the notification center: the bell flashes and the alert shows a few
seconds (in the center itself when it is open). The load of the machine raises one when less than 2 GB of memory is available (an error under 1 GB), when
memory is under pressure (pages read back from the swap, more than 100 a second for 30 s, or programs stalled
by the kernel for memory), when the CPU stays above 90 % for a minute, or above 90 °C.

**When the night stops by itself.** If the camera driver fails (camera unplugged, program crash, disk error), the
night runner stops the night, without starting it again: **THE NIGHT STOPPED** is raised as an error in the
notification center, with what the driver said, and its sound repeats until someone acknowledges it (opening the
bell, or the button of the mixer). Not acknowledged, it is raised again when Campaign starts again; acknowledged, it
stays as a warning until the next night.

**When FMDT ends by itself.** The recording does not depend on FMDT, so the runner starts it again. The question is how
to tell an accident from a program that can never run (a wrong option, a missing library). The time it lived answers:
follow the left of the picture for an accident, the bottom right for a crash loop.

![When FMDT ends: asked for, or after 60 seconds or more, it is started again after 1.5 seconds; after less, it is started again after 2, 4, 8 then 16 seconds; the fifth quick failure in a row gives it up, the recording going on, until Try FMDT again is clicked](../assets/diagrams/dev-campaign-fmdt-restarts.svg){ width="100%" }

A preset can ask for a **periodic restart** (`restart_h`, hours; `Runner.fmdt_period`): FMDT keeps every track of its
run and goes through them at each frame, so a long run slows down. After that long, the runner asks the driver to
close the FIFO as for new values (SIGUSR1); FMDT ends cleanly, a new run starts, and the run that ended is packed. It
is never a failure of FMDT, never done in the last five minutes of the night, nor while FMDT is stopped from Monitor.

An FMDT given up raises the same kind of error as a night that stopped. The wait doubles so that a crash loop does not
load the machine, and one run of a minute is enough to forget the failures before it (`Runner.fmdt_ended`).

**Stop night** (header) ends the night cleanly: the driver closes its segments, FMDT writes its tracks and the summary
appears in Monitor. When several cameras record, or a camera has a schedule, the button reads **Stop…** and one
window lists the nights that record and the schedules. Without any schedule, the night shown in Monitor is ticked;
with one, nothing is. Its button says what it will do, and **Everything** ticks it all. The others go on. A night
that is stopping is listed apart; ticking it there **forces the stop**: the camera driver is killed at once (the segment being written may be cut). A driver
that has not ended 4 min after the stop is killed by the night runner anyway. The end of the night works in the same
way: the runner stops the driver cleanly at the time set.

**What the runner does at the end** (`Runner.finish`). At the left of the picture, the order in which things are closed:
each step waits for the one that feeds it, and each wait has a limit. At the right, how the last status is chosen: the
first question answered yes gives it.

![Left, the driver is stopped, FMDT reads to its end, the last clips are encoded, the time log is closed and the per-frame logs are handed over to be packed; right, the status: interrupted when the system stopped the night, else finished, else refused when the driver refused the first start, else failed](../assets/diagrams/dev-campaign-night-end.svg){ width="100%" }

- **A stop hides no failure.** When the driver failed by itself and **Stop night** was clicked just after, the night is
  *failed*: a stop counts only when the driver ended because of it, or with the exit code 0.
- **The end time wins over an exit code**: a driver that did not end cleanly at the planned end still gives *finished*,
  with its exit code in the outcome.
- **The packing goes to a unit of its own** (`meteorlink-pack-…`), so that the night is over without waiting for it.
  During a shutdown there is no time for it: the next launch in the same folder (a resume, or a new Start) packs what is
  left, or `tools/logz.py pack-night` by hand. A run whose `frame_logs.logz.part` is there is left alone: another
  packing is at it.
- **The frame files are removed once packed** (`pack-night --remove-logs`): each one was just compared, byte for byte,
  with what `frame_logs.logz` holds, the run has ended and the packed file is on the disk. A removal cut short (the
  end of the night, a shutdown) is ended at the next start in the same folder: a run that is packed and whose log
  folder is still there is given to the packing again. Left in place, a night would leave about a million files on the internal disk, and
  nights in a row would fill it. The Viewer reads a run that has ended from its packed logs.
- **The list of the nights is not made again for every request** (`review.night_summary`): listing and measuring the
  segments of every night costs more with each night recorded. The summary of a night that is not being recorded is
  kept while the dates of its folders (segments, session files, clips) and its ground truth file stay the same, for
  5 minutes at most, and never while a folder changed in the last 3 seconds.

### The meteor clips are encoded aside

**The problem.** FMDT writes the clip of a meteor by piping its frames to `ffmpeg`, and waits for the encoding: 2 to
5 s on a Raspberry Pi 5 for 35 frames of 3 Mpixels. During that time it reads no frame, and the driver drops what
waits beyond `--fmdt-backlog`.

**What the runner does.** It puts `meteorlink/campaign/clipenc/` first in the `PATH` of FMDT, so the `ffmpeg` FMDT
starts is ours:

1. It takes the frames as fast as FMDT gives them and keeps them in memory (`/dev/shm/meteorlink_clips_<uid>/`, else
   the runtime folder of the user).
2. It returns at once: FMDT goes back to its frames.
3. The real `ffmpeg` encodes them in the background with the very options FMDT gave, one clip at a time on the
   machine, at the lowest priority.

In the picture, compare how long FMDT reads no frame (the middle box of its line), before and after.

![Two time lines: FMDT alone waits 2 to 5 seconds for ffmpeg and the driver drops frames; with clipenc/ffmpeg first in the PATH, FMDT gives its frames to memory and reads on, while the real ffmpeg encodes the clip in the background](../assets/diagrams/dev-campaign-clips.svg){ width="100%" }

The clip is the same file, a few seconds later. FMDT itself is not changed: it gives one frame of the clip per frame
it reads, so only the encoder kept it waiting.

**The limits.**

- Beyond 1 GB of frames for one video, or under 1 GB of memory available, it feeds the real `ffmpeg` directly, as
  before.
- At the end of a night the runner waits for the last clips (1 minute at most; they end with the unit of the
  night). Frames left by an encoding that was killed are removed at the next night.
- Four environment variables, for the runner and the tests: `METEORLINK_CLIP_SPOOL`, the folder;
  `METEORLINK_CLIP_TAG`, whose frames they are; `METEORLINK_CLIP_SPOOL_MAX` and `METEORLINK_CLIP_MEM_MIN`, the two
  bounds.

**Measured** on a Raspberry Pi 5 (2048 x 1536, 25 frames/s). Before: FMDT stopped 2.6 to 5 s per clip and 32 frames
or more were dropped each time. With it: one pause of less than half a second is left when a clip ends, and no frame
is dropped.

**Nights without clips.** A preset may say that FMDT writes no clip (`clips = false`; **Clip of each meteor** in its
editor): FMDT is started without `--vid-ext-path`, and nothing is lost, the Viewer shows every meteor from the
recorded frames. Monitor and the chime then count the meteors from what FMDT says of each frame (`Tracks =
['meteor': N, ...]`, the end of `stderr.log` of each run: `layout.meteors_without_clips`), tracks still going on
included, so the count may move by one where the clips only counted finished meteors.

**Clip player.** Loop, speed ×0.1 to ×1, previous / next clip, full screen, download of the original file. FMDT writes
H.264 4:4:4, which browsers cannot play: the dashboard converts each clip once for the browser; the original is not
changed. Keys: [shortcuts](../users/shortcuts.md#meteor-clip-player).

## Operators and sessions

Module `meteorlink/roles.py` (server), `static/app/roles.js` (page).

The picture shows how a browser goes from one role to the other, and what each role may ask of the server. At the
left, the machine where no operator password was ever set.

![Without a password everybody is operator; with one, a browser arrives as an observer, becomes an operator with the password and a free name, and an observer again by logging out, after 24 hours unseen, when the dashboard restarts or when somebody changes the password; an observer may use every GET and three POST routes](../assets/diagrams/dev-campaign-roles.svg){ width="100%" }

- A browser is known by a random token in a cookie (`HttpOnly`: the page script never sees it; `SameSite=Strict`:
  another site cannot make the browser act with it).
- Each login and each logout gives a **new token**: the token used before the login is never promoted.
- The sessions live in the **memory** of the dashboard. After a restart, the operators are observers again and the
  page says so. An operator not seen for 24 hours logs in again.
- A **name** stays taken for 2 minutes after its operator was last seen (a page in a background tab is slowed down by
  the browser); then somebody else can take it, and the old session ends.
- The password is stored as a salted hash (scrypt, else PBKDF2) in
  `~/.local/state/meteorlink/operator_password.json`, mode `0600`. It is never logged nor returned.
- Five wrong passwords from one address within a minute, sent one after the other or all at once: that address is
  refused until a minute has passed since the first of them. Each wrong password also waits half a second.

### What the server enforces

For an observer the page dims the main action buttons, hides the Start tab and the settings of the Machine tab, but
the **server** decides:

- every `POST` is for operators. An observer gets `403 {"error": "operator only", "need": "operator"}`, and the page
  shows one dialog that offers to log in;
- the exceptions are a short list, `roles.OPEN_POST`: `/api/auth/login`, `/api/auth/logout`, and
  `/api/start/check` (it only checks the options of the Start form);
- a `POST` route added later is protected without anything to remember;
- the `GET` routes only read, and stay open to observers;
- the name that signs a label is set by the server: the operator's login name, never a name sent by the page. In
  open mode only, the server takes the name the page sends.

The local demo (`dev/mock_server.py`) uses the same module, with the password kept in memory
(`dev/run.sh --operator-password secret`, see [Tests and local demos](testing.md)).

## Labels saved by several people

The server side is `meteorlink/recording/groundtruth.py` (class `Store`) and `meteorlink/recording/review.py` (routes
`/api/gt/*`); the page side is `static/app/replay/groundtruth.js`.

### Where the labels are

In `<night>/<camera>/ground_truth/`:

| File | What |
|---|---|
| `ground_truth.json` | the labels of the camera for that night (one entry per object) |
| `ground_truth.history.jsonl` | every change, one JSON line each, never rewritten |

A copy, with its own history, is kept on the internal disk: `night_<name>.json` in
`~/.local/state/meteorlink/ground_truth/`.

A label carries `author` (who saved it last) and `created_by` (who made it). Every history line carries `seq` (its
number), `time_utc`, `action` (`add`, `update`, `delete`, `undo`, `redo`); an add, update or delete carries the label
`before` and `after`, an undo or redo the `seq` it reverses (`of`) and what it was (`undone` / `redone`); and `author`
(who made that change, an undo included) when the name is known. Labels written before the names existed have no
author: they stay valid.

### One change at a time

Each save, delete, undo or redo is **one change** of the store:

1. the server takes the lock of the store: two requests at the same moment are done one after the other, none is
   lost;
2. it reads the file again if it changed on disk since its last reading (another dashboard, a copy, an edit by hand);
3. it writes the whole file atomically (temporary file, `fsync`, rename), then the copy;
4. it appends the line of the history.

If the file cannot be written, the change is forgotten and the page gets an error. A damaged file is never replaced
by an empty one: reading it fails, and nothing is written over it.

### When you see the labels of the others

There is no push from the server. The page **asks** for the labels:

- after each of its own changes (the answer carries the whole list);
- at each refresh of the page while the *Viewer* tab is shown: every **5 seconds** unless ⚙ *Refresh every* says
  otherwise, and never more often than every 2 seconds, since the machine reads the whole file for each answer
  (during a running night, with the refresh of the timeline), unless a save of this page is under way.

So a label saved by somebody else appears on your screen within about 5 seconds. While another tab of the dashboard
is shown, nothing is asked; back on *Viewer*, the labels are asked again at the next refresh.

### Two people on the same label

There is **no lock on a label and no version check**. A save replaces the whole label (class, frames, points,
note, links): **the last save wins**. The version it replaced is not lost: it is the `before` of that line of the
history, with the name of who saved it.

If the label you are editing was deleted by somebody else meanwhile, your save is refused ("this ground truth entry
does not exist any more"), and the page loads the labels again.

### Undo and redo

The history of the file is one list for everybody. `Ctrl+Z` (`Cmd+Z` on macOS; `Ctrl+Shift+Z` or `Ctrl+Y` to redo)
works on it with two rules:

- the page undoes **only its own changes**, the last 10 made since it was opened: a `Ctrl+Z` too many never undoes
  older work;
- the server undoes only the **most recent change of the file** that is not undone yet. The page sends the number
  (`seq`) of the change it means. If somebody else changed the ground truth since, the server refuses: "the ground
  truth was changed elsewhere meanwhile: nothing was undone". The page then forgets its undo and redo steps and loads
  the labels again. It never undoes the change of somebody else by mistake.

Any new change, by anybody, empties the redo list. An undo puts the label back as it was, with the author it had; the
history line of the undo names who undid.

With no change made in the page yet, the *Undo* button offers (after a question) to undo the last change recorded
in the file, whoever made it.

### What is guaranteed, and what is not

| Guaranteed | Not guaranteed |
|---|---|
| two changes at the same moment are both kept, one after the other | two edits of the same label are not merged: the last save wins |
| every change is in the history, with who made it and when | the labels of the others appear only when the page asks (about 5 s) |
| an undo never undoes another change than the one the page meant | |
| the `id` and the `num` of a label in the file are given once and never reused, even after a delete (the G1, G2... shown are ranks in time, and move) | |
| the file is never half-written, and never replaced by an empty one | |
| the labels are signed by the server, not by the page | |
| a note being typed stays as it is (text and caret) when the labels of the others arrive, and goes into any save of its label made before it is saved | |
| one MeteorLink Campaign per user: a second `campaign.py serve` is refused (it would write the same nights, and the lock of the labels holds inside one process) | two machines writing the same night folder (a shared network disk) are not supported |
