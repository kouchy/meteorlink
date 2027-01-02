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
| `dev/test_segz.py` | the `.binz` format: write, read, verify, recover, damaged files, the command line; the segments as the dashboard reads them; the check that a folder may be read, made again in the background (`review.night_allowed`); the list of the nights, whose summaries are kept while their folders do not change (`review.night_summary`) | a codec whose library is missing is said skipped |
| `dev/test_launches.py` | the records of the launches of a night (`recording/launches.py`): written and read back, the records that cannot be read, the part of the log of each launch and the segments it proves (a line cut short, a start that is the one of no record and the launches after it, a record that was removed or holds what it cannot, a driver that may still live, a segment announced twice), a log read only where it grew, the process session of a driver | |
| `dev/test_numbers.py` | the numbers of the frames of a night stand (`replay.Night`, `replay.Index`, `recording/removed.py`, `review.py`): the order of the segments (by launch with the records, by name without, the segments no launch announced), the segments whose images were removed and that keep their place (the register, its lines that say nothing, a file that wins over its line), the state of a night published whole and read by several threads, what names it and says when numbers moved (a segment that comes before others, one that goes, frames lost, another reader of the same folder), and the labels: refused without that name or when it does not stand, nothing written then; what is written for a frame the page did not move kept to the letter; a last frame that is not in the folder never replaced by the first; no label placed on a neighbour by its time; a frame given with the state it is numbered in, a label on a frame numbered after every state named refused; a last frame that came back; the frame at a time in a night that is not in the order of its times; the tracks of FMDT placed again when numbers moved; the holes of a night (`Night.holes`) and the video refused through one | |
| `dev/test_diskguard.py` | the guard of the disk of the drivers (`drivers/common/mldriver.py`): below the limit the recording is paused, not stopped; the room is asked again every 10 s; it starts again with the limit plus a margin, in a new segment that is announced; a write refused for want of room pauses too and leaves nothing that was not announced; any other error stops the recording for good; the status line says `PAUSED`, which Campaign reads |
| `dev/test_events.py` | an event (`recording/events.py`): its frames and its rows are the ones of the segments byte for byte (compressed, raw, several segments, a whole segment, the first frame of a launch); a `.csv` that is not as a driver writes it gives no event (row lost, two rows in one, rows and frames that do not match); what is refused, with nothing left; a stop before each step of the writing leaves no event or a whole one, and what it left is cleaned; frames that do not read back from the disk; an event is never written twice; `clean` next to whole events, a folder that cannot be listed or synced; `verify`; nothing in a folder that is read only, also when it is marked while an event is written |
| `dev/test_encode.py` | a file of raw frames encoded in a video (`recording/encode.py`): the high bits of every pixel format, with and without numpy; every codec on 8, 10 and 12 bits, read again in any order; lossless comes back bit for bit, high quality within its limits, a key frame every 25 frames; what is not encoded (a `.binz` not closed, a `.bin` cut short, a `.csv` that does not match, a colour format, no ffmpeg, no libx264); ffmpeg killed, stuck, or out of disk (programs made up in its place); each level of check finds what it is for (a frame less, other pixels, a file cut short); a stop before each step, the program killed, a name taken, a raw file that changes, a folder read only: the raw file is as it was and no video is left that was not checked | ffmpeg and ffprobe with libx264 (without them only the checks that need no video run) |
| `dev/test_vidseg.py` | a night whose segments were encoded (`recording/vidseg.py`, `recording/replay.py`): half of them, then all; every frame keeps its number, its segment, its rank and its time, the labels stay on the same frames, a frame of a video is the 8 high bits of before bit for bit in any order asked; the raw file is read while it is there; an event encoded; one decoding for all who ask for a block, the next blocks ready during a playback, two playbacks at once, what is made ready before one; the frames of a passage in a ZIP (`recording/extract.py`), raw or decoded, read again one by one; a video cut short or no ffmpeg is an error, not another frame. The videos are skipped without ffmpeg | ffmpeg and ffprobe with libx264 (without them only the checks that need no video run) |
| `dev/test_encoder.py` | the encoder of a night (`recording/encoder.py`). The events: stopped before each of its steps, killed at any moment, the disk that damages the video, a folder marked read only meanwhile: the event always reads back, and gives its frames; started again it finishes, nothing left over; only the events of a launch that asked; the program: its lock, its end, without ffmpeg; events verified without a pause while they are encoded. The segments of a full recording: the same stops, kills and damages, and every frame of the night keeps its number, its time and its image; only the closed segments of a launch proven to have written them; a night that records followed to its end; an encoder that is late says so and loses nothing; a later launch takes over | ffmpeg and ffprobe with libx264 (skipped without them) |
| `dev/test_keep.py` | which frames are kept when only the meteors are (`recording/keep.py`, `recording/fmdtlog.py`): the tracks of a run that are finished and kept (meteors, long meteors, logs without their table), the blocks of the index of FMDT and the one of a launch, the logs of a run against its session, the state of every frame, the events; then `dev/keep_sim.py` on small nights made by the test, with and without the records of their launches, and that it writes nothing in a night | |
| `dev/test_keeper.py` | the keeper in witness mode (`recording/keeper.py`), on a launch made up and played turn after turn: the events are the meteors with their margin, the short holes and the labels, each read back and verified; an event waits until its segments are closed and no track can touch it; a keeper killed at any turn and another one later: every frame to keep is in an event, none twice; raw and compressed segments; segments left alone (a `.csv` that does not say what the index says, a first frame that is not the one announced); runs of which nothing can be told; a launch nothing proves; a folder that is read only; one keeper at a time; **nothing of `recording/` is removed nor changed**. The mode that removes (`--mode meteors`, which nothing of Campaign starts): nothing goes when the record of the launch says `full`; the segments that go are the ones the witness names, each with its line in the register and its `.csv` left; nothing more goes once the launch is over without `--drain`; a keeper that starts again counts what went; a file that cannot be removed, an event that no longer reads back, labels that change, a folder that is read only, a keeper asked to end: the file stays; a register that does not say what the `.csv` says: the segment is left alone; the reader of the night gives a frame of a segment that went from the event that holds it, the same bytes |
| `dev/test_keeper_bench.py` | the bench of the keeper: launches made up at random from a seed (runs of FMDT ended or killed, holes, frames not stored, logs without their table, labels, a driver killed, an index and logs that do not lose the same end), each played with a keeper killed and started again at random moments. For each: the keeper never fails, every event reads back and no frame is in two events, what it wrote turn after turn is what a keeper that comes after the launch writes in one turn, every meteor FMDT examined is in an event with its margin, at no turn a segment "would go" while a frame of it kept in the end (or of a meteor, or of a label) was in no event, nothing of `recording/` changed. Each launch is then played again, the same to the last move, with a keeper that removes: the same is asked with "went or would go", what is left of `recording/` did not change, each segment that went has its `.csv` and its line in the register, the reader of the night gives every frame its number as before, the frames in its events are exactly the ones the witness kept, and nothing goes after the end of a launch that is not drained. 40 launches by default; `--nights 1000 --seed 1` for a long run (5 minutes), `--nights 1 --seed N` to play one again |
| `dev/test_ageing.py` | the ageing of the nights: the rule and who may ask for it, the nights never touched, what goes by age and by room, a clock that leaps; then the encoding killed at any moment, what changed meanwhile, events that fail, and the program as Campaign runs it | ffmpeg (without it: the decisions only) |
| `dev/test_codec.py` | the **Codec** of Start (`campaign/codec.py`): what the form asks and what is refused, what is said of a machine too slow for the camera, the checks before a night and the room of the disk; the measure: frames made here encoded at each speed, one at a time, nothing left in RAM, stopped by a night that starts; the encoder as Monitor shows it: what it does at each moment of a night, its warnings, the hours left of the disk, its journal in words | ffmpeg and ffprobe with libx264 (without them the measure is skipped) |
| `dev/test_keepmode.py` | **Keep: Meteors only** as Start asks it (`campaign/keepmode.py`): what the form asks and what is refused, the conditions of the mode, every preset shipped can use it, a folder that holds the other mode | |
| `dev/test_keeper_catchup.py` | the keeper and the second looks of FMDT, on a launch made up where FMDT was away with a meteor in the frames it did not see: a long hole is given to a second look once it is whole, one at a time and by parts; what it finds is kept and only then may the segments go; a passage that fails counts for nothing and is asked twice at most, not at once; one whose index does not name the frames asked counts for nothing; frames are read around the hole without a margin too; a keeper that starts again reads the passages that are there; a passage stops with its keeper, and by itself when the keeper is killed; what leaves the buffer without any look of FMDT is given up and said in the journal, not while FMDT is stopped on purpose, and a keeper that starts again reads it back |
| `dev/test_catchup.py` | the second look of FMDT (`recording/catchup.py`), with the stand-in for FMDT: the frames asked are given in order, converted to 8 bits as a driver does (fixed and automatic black level, `Mono12p` with numpy); the folder of the run is read as the one of any run (index, logs, command); an FMDT that fails, never opens its input or stops reading is told and killed; SIGTERM; what is refused before anything is written; nothing where the folder is read only |
| `dev/test_keep_alerts.py` | the alerts of a night that keeps the meteors only (`keeper_alerts` of `campaign/status.py`): FMDT stopped on purpose (nothing is removed meanwhile, and how long the disk holds), images removed without analysis, a state file of another keeper or with odd values |
| `dev/test_keepleft.py` | the buffer left by a night that kept the meteors only (`campaign/keepleft.py`): which nights hold one, the list of Monitor, the request that removes it and what it refuses (a path not listed, a night that records, a folder that is read only) |
| `dev/test_keeper_night.py` | the keeper, and the encoder, under the night runner, with the stand-in driver of `test_nightrun.py` and the real `tools/keeper.py`: the trial key (`campaign/keepkey.py`: which night it names, what it refuses: a folder that is read only, a night without detection, a driver that does not announce its segments, a file that is not a key); no key, no keeper; a plan that asks for one while the key is gone; **a keeper that is killed leaves the driver recording** and the night ends as always (`--restart`: it is started again after 30 s); at the end of the night the runner does not wait for the keeper and hands its last turn to a process of its own; Start asked for the meteors only: the launch recorded as one and a keeper that removes, stopped when the driver ends; a last turn that empties the buffer when the night reached its end and is a witness when it was stopped; a launch recorded in full with a witness, and a warning, when the conditions of the mode do not hold (a preset without `--trk-all`, a buffer too short) or when Start did not ask |
| `dev/test_logz.py` | the `.logz` format: the same, and `pack-night`; `--remove-logs` removes only what was verified, of a run that has ended, and ends a removal that was cut short | |
| `dev/test_schedule.py` | the scheduled nights: the position of the site (`campaign/site.py`); the scheduler (`campaign/schedule.py`) with a clock and a machine of the test, at chosen times of chosen evenings (started once, started late, failed and tried again, skipped, stopped, the clock stepping back or forth, a scheduler killed while it starts a night, notes lost or that cannot be written); then a real dashboard, a schedule for a place where it is night now, its scheduler and its night | the last part takes two minutes |
| `dev/test_twilight.py` | the night of an evening (`campaign/twilight.py`): dusk and dawn within 60 s of published tables for eight places and dates, the evenings without night, the polar night, the margin | |
| `dev/test_display.py` | the image of a frame in the pages: with numpy, the same bytes as the pure Python way; the compact form (bit planes) gives the same pixels as the PNG; the C module (`fastpix.c`), built here with and without zstd, gives the same bytes as Python and refuses a damaged frame | numpy (without it: nothing to compare, exit 0); a C compiler for the part on the C module |
| `dev/test_wasm.py` | `static/app/vendor/zstd.wasm` run in Node.js: the grey image it makes of the compact form of a frame, for every shape of frame, and what it refuses | Node.js and Python 3.14 (else it says it did not run) |
| `dev/test_live_tail.py` | the newest frame of a night being written (`replay.Night.refresh_tail`): a frame that comes is seen at once, a new segment within a tenth of a second; a night asked again and again is looked at whole only when something came into its folders (`Night.refresh`) | |
| `dev/test_trajectories.py` | the trajectories of a finished FMDT run built again from `frame_logs.logz` when `trajectories.json` is missing; nothing saved from a cut or damaged file | |
| `dev/test_follow.py` | the detections of a night followed by a page: the machine sends only what changed (`review.Followed`), and the page ends with the list of the machine (`static/app/replay/merge.js`, run by node on those answers) | Node.js |
| `dev/test_listing.py` | the list of the detections of a night going on, kept from one request to the next (`replay.Listing`, `FrameLogReader.changed`, `review.Followed`): at each step of a made-up run it is the list made from nothing, a request looks at a few tracks only, a track given is never changed; a request lists each folder of the night once (`layout.Paths.looked`), with what `glob` gave before | |
| `dev/test_night.py` | `tools/night.py migrate`: the skeleton of a night of layout 1 (4 sessions, 154 FMDT runs) moved into layout 2 then 3 and back, byte for byte; a migration interrupted then finished or undone; the refusals (name taken, files still written, a process holding the night); the name of a night by the time zone of the site | |
| `dev/test_clips.py` | the clips made when they are opened: their frames beside a stop or frames not kept, the cache and its bounds, the route (asked at once, refused, ffmpeg failing), the last meteors; nothing written in the night | ffmpeg (fewer checks without it) |
| `dev/test_making.py` | the videos and the ZIPs made for a page: their turn, stopped, out of room, downloaded, let go; who may ask a long one | |
| `dev/test_rms.py`, `dev/test_formats_video.py`, `dev/test_video.py` | the RMS and video readers, the MP4 extracts | ffmpeg (without it: `test_formats_video` is skipped, `test_video` and `test_rms` run fewer checks) |
| `dev/test_proposal.py` | proposals of labels (shared by Campaign and the Catalog) | |

### Campaign: cameras and the night (`drivers`, `meteorlink/campaign`)

| Suite | Checks | Needs |
|---|---|---|
| `dev/test_drivers.py` | the camera drivers: the demo driver on small videos made by ffmpeg, the V4L2 driver on a fake sysfs and fake `ffmpeg`, `ffprobe`, `v4l2-ctl`, its direct reader on a fake kernel, the Basler driver around a fake `basler_acquire`; the folders written, segments (raw, zstd, lz4) read back, `.csv`, session file, status lines, FMDT stream, signals, exit statuses | ffmpeg (without it: the tests on videos are marked `skip`) |
| `dev/test_nightrun.py` | the night runner with fake drivers and a fake FMDT: to its end, stopped, a full disk (the night waits, or stops when Start asked for it), a driver that fails or refuses, the FMDT crash loop given up, live values and pause, a crash of the runner (resumed), a reboot (resumed or not; a disk and a camera that come late, a disk that never comes, a stop while waiting), a shutdown, the per-frame logs packed after each run, the time log, without FMDT (a long suite: one test waits about 30 s between the starts of FMDT, as a real night does). The record of each launch as the runner writes it: a night to its end, a resume, a driver of a launch before that still lives, a record that cannot be written and the launch after it, records and a plan that hold what they cannot, a program of the driver that outlives it. A runner the tests start never uses the systemd of the machine, even when the tests are themselves run in a unit: the one that hands its packing to a unit is given stand-ins for `systemd-run` and `systemctl`, which start it as a unit does, in the environment of the user manager | |
| `dev/test_disks.py` | the disks and folders of the nights (`lsblk` and `udisksctl` simulated) | |
| `dev/test_diskspeed.py` | the speeds of the disks (`campaign/diskspeed.py`): one file written, read again and removed whatever happens; nothing while a night records, a measure that stops when one starts; nothing in a folder that is read only, which cannot be marked so while it is measured; one measure at a time; a disk measured once when it is mounted; what is kept per disk and shown by Monitor | |
| `dev/test_readonly.py` | a folder of the nights that is read only: which paths are, then each writer of a night (the labels and their routes, the trajectories of a run, a new folder, the runner, `tools/segz.py`, `logz.py` and `night.py` run as commands) leaves the tree of the folder byte-identical; a folder on an external disk when `lsblk` fails, the same folder under another name, `--base`, a file that cannot be read or is not understood; *write* is not unticked under a night, a driver left by a crash, a packing or a tool, and a program killed frees it | |
| `dev/test_units.py` | the state of the systemd units (Logs) and the log each line opens, with and without systemd, the disk of a night that is not mounted, a last night deleted since, the folders being recorded as the Viewer asks them (`night.recording_outs`: what `current_nights()` says, no process looked at), the GPS receiver found by the installer (on pseudo terminals), the curve of the power (means, steps of 15 s, the last hour) | |
| `dev/test_optional.py` | the pre-flight checks and the time source on machines with and without a GPS, chrony, FMDT | |
| `dev/test_bare.py` | Campaign on a machine that has Python alone (empty `PATH`, `python3 -S`): every route answers, nothing is an error, a camera made for the test records a night without detection. On a machine whose time source is manual it checks nothing and says so (`NOT RUN`): the files of chrony cannot be hidden from its server | |
| `dev/test_soak.py` | the endurance bench (`dev/soak.py`, [below](#the-endurance-bench)): its verdict on series made by hand (a leak, a level with noise, a step, a memory that settles), its table read back, and two real nights of a few seconds through the real server | |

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
| `node dev/test_logfmt.mjs` | the logs laid out in the Logs tab: journals, logs of the runner, traces of Python, levels, hostile lines | Node.js |
| `node dev/test_passage.mjs` | the passage chosen with two marks in the timeline: the marks, and the limits, which are those of the server | Node.js |

### The installation (`install`)

| Suite | Checks | Needs |
|---|---|---|
| `dev/test_install.sh` | `install.sh` and `uninstall.sh` without root and without Ubuntu: a fake root, a fake home and stub commands that keep a small state, so that a second run sees what the first one did; the C module of the decoding built, then removed. `KEEP=1` keeps the temporary folder | bash (the 3.2 of macOS is enough) |

### The short set and the long suites

`dev/run_tests.py` runs them, every suite whatever the ones before did, and says how long each one took:

```bash
$PY dev/run_tests.py            # the short set: the static checks and every suite but the long ones
$PY dev/run_tests.py --full     # everything: the short set, then the long suites
$PY dev/run_tests.py --long     # the long suites alone
$PY dev/run_tests.py --list     # what each set holds
```

| Set | What | How long | When |
|---|---|---|---|
| short | `check_names.py`, `check_page.py`, pyflakes, every `dev/test_*.py` that is not long, `dev/test_layer.mjs`, `dev/test_logfmt.mjs`, `dev/test_passage.mjs` | about 2 min 30 | at each change |
| long | `test_nightrun.py` (13 min), `test_keeper_night.py` (1 min), `test_drivers.py`, `test_schedule.py`, `test_twilight.py`, `test_soak.py` (1 min 30), `test_install.sh` | about 18 min | before a push, and when the night runner, the drivers, the schedule or the installer are changed |

The long suites are named in one place, `LONG` in `dev/run_tests.py`: a new suite is in the short set unless it
is added there (more than half a minute: add it). `--python` may be given several times, to run the suites under
several Pythons at once (`--python ~/v311/bin/python --python ~/v314/bin/python`); `check_names.py` and pyflakes
run under each, `check_page.py`, `test_install.sh`, `test_layer.mjs`, `test_logfmt.mjs` and `test_passage.mjs` once. pyflakes, bash and Node.js are used when they are installed,
and said *NOT RUN* at the end when they are not. The end of what a failed suite printed is shown, the exit status
is then 1, and what each suite printed is kept in a folder named on the last line (`--keep`: also when everything
passed). Ctrl-C stops the run.

On GitHub, `.github/workflows/tests.yml` runs the two static checks and pyflakes (no warning is allowed), every
`dev/test_*.py`, `dev/test_install.sh`, `dev/test_layer.mjs`, `dev/test_logfmt.mjs` and `dev/test_passage.mjs` on each push and pull request, except when only the
documentation changed (`docs/`, `*.md`, `zensical.toml`, `requirements-docs.txt`): on Ubuntu, with ffmpeg,
Node.js and the zstd library (for the C module), on Python 3.11 (the oldest the code is written for) and 3.14 (the
one of the field machine): the short set and the long suites, always. Run the short set at each change, and
the long suites before you push. Every suite runs, whatever the ones
before did; the last lines a failed suite printed about its failures are said again as an error on the page of the
run, and in its summary: no need to open the log to know which check failed.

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
| `dev/soak.py` | the endurance bench: many short nights in a row, and what grows from one to the next (below) |
| `dev/keep_sim.py` | what a night that keeps only its meteors would hold of a night recorded in full: events and their size, labels of class meteor held or not, long meteors, frames FMDT did not examine, where the index of FMDT and the logs do not agree. Read only: the report goes to the standard output and to `--out`, refused inside the night |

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

## The endurance bench

Campaign is meant to record night after night for months: nothing may grow with the number of nights. `dev/soak.py`
records many short nights in a row through the real server and says what grows.

```bash
$PY -B dev/soak.py --nights 200                 # about an hour and a half: 200 nights of 25 s
$PY -B dev/soak.py --nights 100 --dir ~/soak --nights-dir /mnt/disk/soak \
    --fmdt-bin ~/software/fmdt/build/bin/fmdt-detect-opt-no-fail
$PY -B dev/soak.py --report ~/soak/soak.csv     # the verdict of a run again, nothing run
```

With `--keeper --keeper-removes` each night is asked as Start asks for the meteors only (no trial key; a buffer of
5 min, the least Start takes: a night shorter than it removes nothing while it records, and its last turn empties its
buffer when it reaches its end): the same judge, which then also asks that
each segment without images was said by the keeper and is in the register. With `--keeper` each night is given a keeper in witness mode (the bench writes the trial key of
`campaign/keepkey.py` in its own configuration folder), and is judged once it is over by `soak.keeper_check`, which
reads what the night left and none of the code of the keeper: every meteor of the final tracks table of FMDT is in an
event with its margin, and the keeper never said it would remove a segment while a frame to keep of it was in no
event yet. A night whose runner was started again has several launches, each numbering its frames from 0: the judge
takes a frame as (its launch, its `Frame_Index`), and wants the last turn of every launch to have ended well.
`--meteor-every-s` spaces the points that cross the sky of the camera of the bench, so that whole
segments hold nothing to keep. The stand-in `dev/fake_fmdt.py` writes its per-frame logs as FMDT lays them out (the
objects of the frame with their track and its type, the associations): what a keeper decides from. The preset of the
bench has `--trk-all`, without which a keeper counts no frame as examined.

**What it starts.** `campaign.py serve` in a folder of its own (`--dir`, kept; without it a temporary folder,
removed; `--nights-dir` puts the nights elsewhere, on the disk to try: the folder of the bench itself needs a file
system with symbolic links and FIFOs, which exFAT has not), with a home of its own: its state, its configuration and the per-frame logs of FMDT are those of the
bench, not yours. Its `PATH` holds only a few readers and encoders (`PROGRAMS` in the script): no `systemctl`, no
`pkexec`, no `udisksctl`; and the server is started with `--no-net-watch`, so that it leaves the network connections
alone. So the bench starts no unit, mounts no disk and sets nothing of the machine. It signals only its server and
the processes whose command names its folders, and waits for them to end before it removes a temporary folder.

Beside an **installed Campaign** of the same user, two things are shared, and worth knowing:

- the installed Campaign sees a night of the bench as a night of the machine (it looks at the processes): with the
  processor mode **Performance during nights** it sets the processor to Performance while the bench records, and it
  refuses a change of the time source meanwhile;

**A night of the bench.** It is started by `/api/start`, as the Start tab does, in a folder named after a date that
moves by one day each time (`2031-01-01`, `2031-01-02`...), with a camera made for the bench (a driver on
`drivers/common/mldriver.py`: the real writer of the segments and the real feed of FMDT) and `dev/fake_fmdt.py`, or
the real FMDT with `--fmdt-bin`, or a real driver with `--drivers-dir` and `--camera`. While it records, a thread
asks the server what a page asks during a night: the status, the list of the nights, the folders, the timeline of
the night and its newest frame. The night ends by itself; the bench waits for the logs of FMDT to be packed.

**What it notes.** One row of `soak.csv` per night:

| Columns | What |
|---|---|
| `srv_rss_mb`, `srv_fds`, `srv_threads` | the memory, the open files and the threads of the server |
| `procs`, `procs_rss_mb` | the processes of the bench left after the night (the server alone is expected), and their memory |
| `state_files`, `state_kb`, `config_files`, `runtime_files`, `srv_log_kb` | the state folder, the configuration, the FIFOs, the log of the server |
| `share_files`, `share_kb` | the per-frame logs of FMDT, which a night writes on the internal disk |
| `status_ms`, `sources_ms`, `storage_ms`, `info_ms`, `frame_ms` (and `*_max_ms`) | the answer times of the server during the night, median and worst |
| `night_s`, `unpacked_runs`, `errors`, `status` | how long the night took, the runs of FMDT left unpacked, the requests that failed, how the night ended |
| `nights_files`, `nights_kb` | the folder of the nights: it grows by design, one folder per night |

**The verdict.** For each quantity: its robust slope per night (the median of the slopes of all the pairs of
nights), over the nights after a warm-up (the first fifth: the caches fill, the memory of Python settles). It
**grows** when that slope adds up, over the nights judged, to more than the noise allowed for it (2 files, 3 MB of
memory, 15 ms: `COLUMNS` in the script) and the second half of these nights is above the first. The last third of
the run is judged alone as well: a leak that starts late is a leak. The table also gives the slope over 365
nights, for you to judge.

A run sees only the leaks its length allows: with 200 nights, a memory that takes less than 0.02 MB per night, or a
folder that takes fewer than one file every 80 nights, is said bounded. The report prints that limit. What is
cleaned now and then (a saw-tooth) is bounded, and said so.

What went wrong apart from what grows is listed under the table: a night that did not finish, a request of the page
that failed, a run of FMDT left unpacked, a Traceback of the server. The exit code is 2 when a night did not
finish; else, with `--strict`, 1 when a quantity that should be bounded grows or something went wrong.

The bench does not kill anything at random and does not restart the machine: the resumes of a night are tested by
`dev/test_nightrun.py`. A run on a small machine with its real disk says more than one on a laptop: the answer times
depend on the disk.

## A trial of the ageing with short days

The [ageing](modules/campaign.md#ageing-the-old-events-of-the-nights-that-asked-for-it) counts in days, one at least: seeing it work by
itself takes days. For a trial on a test machine, `METEORLINK_AGEING_DAY_S` in the environment of Campaign gives the length of a day of
the rules, in seconds, from 60 to less than 86400: with 1800, an event asked to be compressed after one day is old enough half an hour
after it was recorded, and one that failed is tried again half an hour later. It is compressed at the next look of Campaign: every ten
minutes, when no camera records, and not in the hour that follows a start of Campaign (the clock has to go on an hour without a leap;
this is not shortened). Only the ageing reads it; the clock of the machine, the
times of the frames and the nights are not concerned. Any other value is ignored.

```sh
systemctl --user set-environment METEORLINK_AGEING_DAY_S=1800   # no file is written: it lasts until it is unset or the machine restarts
systemctl --user restart meteorlink-campaign
# ... the trial ...
systemctl --user unset-environment METEORLINK_AGEING_DAY_S
systemctl --user restart meteorlink-campaign
```

While it is set, **Old events** in Monitor has a line **TRIAL** in yellow, even when no night asked for the ageing, and
`GET /api/ageing` gives `trial_day_s`. Logging out does not clear it, and neither does a restart or an update of Campaign: unset it
when the trial ends.

It shortens the rule of **every** night that asked for the ageing, on every disk plugged in: a rule of 30 days becomes 15 hours. Never
on a machine that records a mission, and never with a disk of a mission plugged in, unless its folder is read-only in Machine: its
events would lose their raw files much sooner than asked. `tools/ageing.py` run by hand from a terminal does not have the variable
and counts real days: put it before the command (`METEORLINK_AGEING_DAY_S=1800 python3 tools/ageing.py ...`) to see what Campaign sees.

## Before a commit

1. The test suites of what you changed, and `check_names.py`, `check_page.py`.
2. A change of the interface: look at it in the demo, in every theme (Campaign: outdoor and indoor; the Catalog
   also has light).
3. A change of a route or a format: its test, and the documentation of the route or the format.
