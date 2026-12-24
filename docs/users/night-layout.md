# The folder of a night

A night is one folder that holds **everything** about it: what each camera produced, how it was recorded, the time
references, what [FMDT](https://github.com/alsoc/fmdt) detected and the ground truth. It can be copied, archived or published as it is: no file of
a night names a path outside of it.

!!! note "Layout 3"
    This page describes **layout 3**, the one MeteorLink writes: a night holds **one folder per camera**, named
    after the camera (its name in Campaign, Viewer), so that several cameras can record the same night. The
    folder of a camera holds what the whole night held in layout 2. Campaign (its night runner and the camera
    drivers) records every new night in it; every reader of MeteorLink (Replay, the Catalog, `tools/segz.py`, `tools/logz.py`)
    reads the folder of a camera, and Replay lists each camera of a night as a source (`2026-12-20/East`).

    Older nights: layout 1 (every file at the root, the nights of December 2026 before their migration) and
    layout 2 (the folders below at the root of the night, one camera). `tools/night.py migrate` moves them into layout 3
    (below). A night of layout 2 is still read as it is; Campaign refuses to record into one (it would mix two
    layouts): migrate it first. A folder in no layout (an extract downloaded from the Catalog) is read as one flat
    folder.

    `meteorlink/recording/layout.py` is the one place that knows the folders: every reader and writer asks it.

## The tree

![The folder of a night: night.json and one folder per camera, which holds recording, acquisition, config, time, fmdt and ground_truth](../assets/diagrams/night-layout.svg){ width="100%" }

```text
<night>/                    the date of its evening: 2026-12-20
  night.json                what this folder is: {"layout": 3, "night": "2026-12-20", "about": "..."}
  <camera>/                 a folder per camera, its name: East, Geminids west, acA1920-40um 40000000...
    (as below)
```

The folder of a camera, with who writes each file:

```text
<camera>/
  recording/                what the sensor produced (the camera driver)
    seg_<time>.binz           frames, lossless (see Raw segments); seg_<time>.bin when recorded without compression
    seg_<time>.csv            one row per frame: Local_UT, Hardware_BlockID, Status, Frame_Index, Camera_Timestamp
  acquisition/              how it was recorded
    session_<time>.json       the driver, at each of its starts: the camera, the geometry of the frames, the settings
    summary_<time>.txt        the driver, when it ends
    acquisition.log           what the driver said
    night_runner.log          what the night runner did
  config/
    camera.json               the night runner: which camera recorded (driver, name, model, serial number, simulated)
    fmdt_preset.json          the night runner: the FMDT preset of the night (when the detection is on)
    camera_config.<ext>  camera_config_applied.<ext>
                              the driver: the settings asked, and those the camera took (.pfs for Basler, .toml else)
  time/                     the night runner, except clock_sync.csv
    chrony_start_<launch>.txt  chrony_end_<launch>.txt
                              the clock of the machine (chronyc tracking) at both ends of a launch
    chrony_<launch>.csv       option Time log: the clock every minute (below)
    gps_<launch>.json  gps.log
                              option Time log: what the GPS says (gpspipe -w), and the errors of gpspipe
    clock_sync.csv            the Basler driver: the clock of the camera against the clock of the machine
  fmdt/                     everything that comes from FMDT
    live/                     what FMDT detected during the night
      fmdt_index.csv            the driver: which acquired frame each frame sent to FMDT is
      <launch>_run_<n>/         one folder per start of FMDT (below)
    meteor_clips/             short videos of the meteors: <launch>_run<n>_meteor_<id>_track_<id>.mp4
  ground_truth/             made at the first label
    ground_truth.json  ground_truth.history.jsonl
```

`<time>` is the UTC time of the first frame of the file, to the microsecond (`20261220_174951.123456`). `<launch>`
is the UTC time at which the night runner started, to the second (`20261220_174950`): a night resumed after a crash
or a reboot has several launches, in the same folder.

One run of FMDT, `fmdt/live/<launch>_run_<n>/`:

| File | Written by | Holds |
|---|---|---|
| `fmdt_params.txt`, `command.txt` | the night runner | the detection settings of the run; its whole command line |
| `tracks.txt`, `stderr.log` | FMDT | the tracks (its standard output); its progress and errors |
| `tracks_2_rois.txt` | FMDT | the regions of each track |
| `log_path.txt` | the night runner | where the per-frame logs of the run are on the internal disk, during the night |
| `frame_logs.logz` | `tools/logz.py`, started by the night runner once the run has ended | the per-frame logs, packed ([format](../fmdt-log-format.md)) |
| `trajectories.json` | Replay of Campaign | the positions of each track, frame by frame, read from the per-frame logs; built again from `frame_logs.logz` when it is missing |

- **`recording/`**, not `frames/`: an event camera produces a stream of events, not frames.
- **Recorded, then produced**: `recording/`, `acquisition/`, `config/` and `time/` never change once the night is
  over. `fmdt/live/` is completed after it (`frame_logs.logz` when the packing ends, `trajectories.json` when the
  night is first replayed); `ground_truth/` changes with every label.
- **Paths**: a path written in a file of the night is relative to the folder of its camera, except
  `log_path.txt`, which names a folder of the internal disk.
- **Name of the night**: the date of its evening, local time of the site (`2026-12-13`): until 08:00 a night is
  still the one of the evening before. The time zone of the site is chosen in **Machine → Disks and folders**
  (empty: the one of the machine); only the names of the nights use it.
- **Name of the folder of a camera**: the name of the camera in Campaign (Viewer, **Name of this
  camera**): 1 to 40 letters, digits, spaces, `_`, `.` or `-`, beginning with a letter or a digit, and not a name of
  this layout (`recording`, `fmdt`, `night.json`...).
- **Per-frame logs**: FMDT writes one small file per frame, too many for the data disk: during the night they go to
  the internal disk, and `log_path.txt` says where. Once a run has ended, the night runner packs them in
  `frame_logs.logz` and verifies it (the folder on the internal disk is left as it is). A shutdown of the machine
  leaves the last runs unpacked: the next launch of the same night packs them, and `tools/logz.py pack-night` does it by
  hand.

### The time log

`time/chrony_<launch>.csv` holds one line a minute, and a last one when the night ends: the UTC time of the
machine (`utc`), the time source chosen in Campaign (`source_chosen`: `gps`, `internet`, `both` or `none`), then the
14 values of `chronyc -c tracking`:

```text
utc,source_chosen,ref_id,ref_name,stratum,ref_time,system_offset_s,last_offset_s,rms_offset_s,freq_ppm,residual_freq_ppm,skew_ppm,root_delay_s,root_dispersion_s,update_interval_s,leap_status
```

`system_offset_s` above 0: the clock of the machine is slow of its source. A line with only the first two values
is a minute when chrony did not answer. The file and the GPS files are written when **Time log** is ticked in Start
(it is by default); `chrony_start_*.txt` and `chrony_end_*.txt` always are.

![The time sources of the machine and the files of time/](../assets/diagrams/time-sources.svg){ width="100%" }

### How a folder is recognised

| The folder holds | It is read as |
|---|---|
| `night.json` (or the journal `layout3_migration.json`) | a night of layout 3: each sub-folder that is the folder of a camera is one recording |
| `recording/` (or the journal `layout_migration.json`) | the folder of a camera; alone, a night of layout 2 |
| `seg_<date>_<time>...` or `session_<date>_<time>...` at its root | a night of layout 1 |
| anything else | one flat folder (an extract downloaded from the Catalog) |

A reader of frames (`formats.open_session`, Replay, the Catalog) opens **the folder of a camera**, not the night:
`2026-12-20/East`. `tools/segz.py` and `tools/logz.py pack-night` also take the night and go through its cameras.

## `night.json`

Written by the night runner of the first camera that starts in a night (and by `tools/night.py migrate`), never rewritten
after that: `layout` (`3`), `night` (the name of the folder) and `about` (one sentence that says what the folder is).
A camera started with a custom output folder records the folder of a camera alone, without `night.json`. A path that begins
with `/` or `~/` is taken as it is; any other is a name inside the folder of the nights chosen for the camera, which
it cannot leave, and which cannot be the name of a night (a date).

!!! todo "Planned, not written yet"
    A fuller manifest (the sessions, the sensor, the format, the size and SHA-256 of every file) with two commands,
    `tools/night.py describe` to write it and `tools/night.py check` to compare a copy with it; and two more folders,
    `calibration/` (dark frames, later astrometry and flats) and `fmdt/offline/` (FMDT run again later with other
    settings). None of them exists today: `tools/night.py` has one command, `migrate`.

## Moving an older night into layout 3

`tools/night.py migrate` moves a night of layout 2 into the folder of its camera, and a night of layout 1 (every file at
the root: `13/`, `12/`) first into the folders of layout 2, renaming it after its date, then into the folder of its
camera. It only **renames, on the same disk**: nothing is copied and the segments are not read, so it takes seconds.

```bash
python3 tools/night.py migrate --dry-run --camera NAME NIGHT   # what would be done
python3 tools/night.py migrate --camera NAME NIGHT             # does it
python3 tools/night.py migrate --undo NIGHT                    # layout 3 back to 2; once more: 2 back to 1, byte for byte
```

- **`--camera NAME`**: the camera that recorded the night, the name of its folder: the name the camera has in
  Campaign (Viewer), so that its next nights go in a folder of the same name. A night of layout 2 recorded
  by Campaign names it in `config/camera.json`: `--camera` is then not needed. Several nights of one camera:
  `tools/night.py migrate --camera NAME NIGHT1 NIGHT2`.
- **Layout 2 to 3**: every entry of the night moves into `<camera>/`, `night.json` is written; the journal
  `layout3_migration.json` at the root of the night lets `--undo` put it back (refused once another camera has
  recorded into the night, or once anything was written in the folder of the camera since, a label for instance).
  The copy of the ground truth that Campaign keeps aside is now kept per camera of each
  night.

### From layout 1 to layout 2

| From layout 1 | To layout 2 |
|---|---|
| `seg_*.binz`, `seg_*.bin`, `seg_*.csv` | `recording/` |
| `session_*.json`, `summary_*.txt`, `acquisition.log` | `acquisition/` |
| `*.pfs` | `config/` |
| `gps_*.json`, `gps.log`, `gps.csv`, `chrony_start_*.txt`, `chrony_end_*.txt`, `clock_sync.csv` | `time/` |
| `fmdt_index.csv`, `fmdt/<launch>_run_<n>/` | `fmdt/live/` |
| `meteors/` | `fmdt/meteor_clips/` |
| `ground_truth.json`, `ground_truth.history.jsonl` | `ground_truth/` |

- **Paths of the machine** are taken out: in `session_*.json`, `config` becomes `config/camera_config.pfs` and
  `fmdt_fifo` is emptied; each `fmdt/<run>/log_path.txt` (the folder of the frame logs on the internal disk) is removed,
  the logs being in `frame_logs.logz` next to it. A run without `frame_logs.logz` is reported. Paths still written in
  other text files (`acquisition.log`) are reported and left as they are: they tell what happened that night.
- **The name** is the date of the evening, local time of the site (`--tz Europe/Paris`; default: the time zone of
  the machine); before 08:00 the night is still the one of the day before. `--name` or `--keep-name` choose otherwise.
- **Anything else** stays where it is and is reported; the move to layout 3 then takes it into the folder of the
  camera with the rest. `--name` is for one night at a time. A night of layout 1 needs `--camera`.
- **Safety**: refused when a process holds a file of the night (Linux), when a file changed less than 2 minutes ago
  (`--force` if the night is really over; it never overrides a process that holds a file), or when a name it needs is taken. Before the first change the whole plan,
  with the former content of every file it rewrites or removes, is written in `layout_migration.json` at the root of
  the night: interrupted, the command run again finishes the migration, and `--undo` goes back from any point.
