# The folder of a night

A night is one folder that holds **everything** about it: what each camera produced, how it was recorded, the time
references, what [FMDT](https://github.com/alsoc/fmdt) detected and the ground truth. It can be copied, archived or
published as it is: no file of a night names a path outside of it.

| You want to | Read |
|---|---|
| find a file of a night, or know who wrote it | [The tree](#the-tree) |
| know where Campaign will write, or record somewhere else | [Where Campaign writes a night](#where-campaign-writes-a-night) |
| record again into a folder that holds a recording | [Adding to a folder that exists already](#adding-to-a-folder-that-exists-already) |
| open a night recorded before December 2026 | [Moving an older night into layout 3](#moving-an-older-night-into-layout-3) |

The folder is the same whatever machine recorded it, an x86-64 PC or an ARM64 board such as a Raspberry Pi 5: a night
is copied from one to the other and read there as it is.

!!! note "Layout 3"
    This page describes **layout 3**, the one MeteorLink writes: a night holds **one folder per camera**, named
    after the camera, so that several cameras can record the same night. The folder of a camera holds what the whole
    night held in layout 2. Campaign (its night runner and the camera drivers) records every new night in it; every
    reader of MeteorLink (the Viewer, the Catalog, `tools/segz.py`, `tools/logz.py`) reads the folder of a camera, and
    the Viewer lists each camera of a night as a source (`2026-12-20/East`).

    Older nights: layout 1 (every file at the root, the nights of December 2026 before their migration) and
    layout 2 (the folders below at the root of the night, one camera). `tools/night.py migrate` moves them into
    layout 3 ([below](#moving-an-older-night-into-layout-3)). A night of layout 2 is still read as it is; Campaign
    refuses to record into one (it would mix two layouts): migrate it first. A folder in no layout (an extract
    downloaded from the Catalog) is read as one flat folder.

    `meteorlink/recording/layout.py` is the one place that knows the folders: every reader and writer asks it.

## The tree

A night holds `night.json` and one folder per camera. In the diagram, look at the six folders of a camera: each one
answers one question about the night.

![The folder of a night: night.json and one folder per camera, which holds recording, acquisition, config, time, fmdt and ground_truth](../assets/diagrams/night-layout.svg){ width="100%" }

```text
<night>/              the date of its evening: 2026-12-20
  night.json          what this folder is
  <camera>/           a folder per camera, its name: East, Zenith...
    recording/        what the sensor produced
    acquisition/      how it was recorded
    config/           with which settings
    time/             how right the clock was
    fmdt/             what FMDT detected
    ground_truth/     what you labelled
```

The folder of a camera, file by file. `<time>` is the UTC time of the first frame of the file, to the microsecond
(`20261220_174951.123456`). `<launch>` is the UTC time at which the night runner started, to the second
(`20261220_174950`): a night resumed after a crash or a reboot has several launches, in the same folder.

**`recording/`**: what the sensor produced, written by the camera driver.

| File | Holds |
|---|---|
| `seg_<time>.binz` | the frames, compressed without loss ([Raw segments](../segment-format.md)); `seg_<time>.bin` when recorded without compression |
| `seg_<time>.csv` | one row per frame: `Local_UT`, `Hardware_BlockID`, `Status`, `Frame_Index`, `Camera_Timestamp` ([Time](time.md#the-time-of-a-frame)) |

**`acquisition/`**: how it was recorded.

| File | Written by | Holds |
|---|---|---|
| `session_<time>.json` | the driver, at each of its starts | the camera, the geometry of the frames, the settings |
| `summary_<time>.txt` | the driver, when it ends | its summary: the frames grabbed, written, lost |
| `acquisition.log` | the night runner | what the driver said |
| `night_runner.log` | the night runner | what the night runner did |

**`config/`**: with which settings.

| File | Written by | Holds |
|---|---|---|
| `camera.json` | the night runner, at each launch | which camera recorded: driver, name, model, serial number, simulated or not |
| `fmdt_preset.json` | the night runner | the FMDT preset of the night (when the detection is on) |
| `camera_config.<ext>` | the driver | the settings asked (`.pfs` for Basler, `.toml` else) |
| `camera_config_applied.<ext>` | the driver | the settings as the camera took them |

**`time/`**: how right the clock was ([The time log](#the-time-log)). The night runner writes it, except
`clock_sync.csv`.

| File | Holds |
|---|---|
| `chrony_start_<launch>.txt`, `chrony_end_<launch>.txt` | the clock of the machine (`chronyc tracking`) at both ends of a launch |
| `chrony_<launch>.csv` | option **Time log**: the clock every minute |
| `gps_<launch>.json`, `gps.log` | option **Time log**, with a GPS: what the GPS says (`gpspipe -w`), and the errors of `gpspipe` |
| `clock_sync.csv` | the Basler driver: the clock of the camera against the clock of the machine |

**`fmdt/`**: everything that comes from FMDT.

| File or folder | Holds |
|---|---|
| `live/fmdt_index.csv` | the driver: which acquired frame each frame sent to FMDT is |
| `live/<launch>_run_<n>/` | one folder per start of FMDT ([below](#one-run-of-fmdt)) |
| `meteor_clips/` | short videos of the meteors, `<launch>_run<n>_meteor_<id>_track_<id>.mp4`, when the FMDT preset asks for clips |

**`ground_truth/`**: made at the first label, by the Viewer: `ground_truth.json` and `ground_truth.history.jsonl`
([Tracks and ground truth](formats.md#tracks-and-ground-truth)).

A few rules that hold for the whole tree:

- **`recording/`**, not `frames/`: an event camera produces a stream of events, not frames.
- **Recorded, then produced**: `recording/`, `acquisition/`, `config/` and `time/` never change once the night is
  over. `fmdt/live/` is completed after it (`frame_logs.logz` when the packing ends, `trajectories.json` when the
  night is first opened in the Viewer); `ground_truth/` changes with every label.
- **Paths**: a path written in a file of the night is relative to the folder of its camera, except
  `log_path.txt`, which names a folder of the internal disk.

### One run of FMDT

The night runner starts FMDT again when it ends, and when you change its settings or pause it during the night: each
start is a run, with its folder `fmdt/live/<launch>_run_<n>/`.

| File | Written by | Holds |
|---|---|---|
| `fmdt_params.txt`, `command.txt` | the night runner | the detection settings of the run; its whole command line |
| `tracks.txt`, `stderr.log` | FMDT | the tracks (its standard output); its progress and errors |
| `tracks_2_rois.txt` | FMDT | the regions of each track |
| `log_path.txt` | the night runner | where the per-frame logs of the run are on the internal disk, during the night |
| `frame_logs.logz` | `tools/logz.py`, started by the night runner once the run has ended | the per-frame logs, packed ([format](../fmdt-log-format.md)) |
| `trajectories.json` | the Viewer of Campaign | the positions of each track, frame by frame, read from the per-frame logs; built again from `frame_logs.logz` when it is missing |

**Per-frame logs.** FMDT writes one small file per frame, too many for the data disk: during the night they go to
the internal disk, and `log_path.txt` says where. Once a run has ended, the night runner packs them in
`frame_logs.logz` and verifies it (the folder on the internal disk is left as it is). A shutdown of the machine
leaves the last runs unpacked: the next launch of the same night packs them, and `tools/logz.py pack-night` does it
by hand.

### The time log

`time/chrony_<launch>.csv` holds one line a minute, and a last one when the night ends. Its 16 columns:

| Columns | What |
|---|---|
| `utc` | the UTC time of the machine, `2026-12-20T17:49:50.123Z` |
| `source_chosen` | the time source chosen in Campaign: `gps`, `internet`, `both` or `none` |
| `ref_id`, `ref_name`, `stratum`, `ref_time` | the source chrony follows at that minute |
| `system_offset_s`, `last_offset_s`, `rms_offset_s` | how far the clock is from its source, in seconds |
| `freq_ppm`, `residual_freq_ppm`, `skew_ppm` | the drift of the clock chrony corrects |
| `root_delay_s`, `root_dispersion_s`, `update_interval_s`, `leap_status` | the quality of the path to the source |

The last 14 are the values of `chronyc -c tracking`, in its order. `system_offset_s` above 0: the clock of the
machine is slow of its source. A line with only the first two values is a minute when chrony did not answer.

The file is written when **Time log** is ticked in Start (it is by default), whatever the source of the clock: a GPS,
Internet servers. The GPS files are written with it on a machine that has `gpspipe` (a machine set up with a GPS).
`chrony_start_*.txt` and `chrony_end_*.txt` are written at every launch, ticked or not, when the machine has chrony.

The diagram shows where each file of `time/` comes from: follow the arrows from the sources (top) to the files
(bottom).

![The time sources of the machine and the files of time/](../assets/diagrams/time-sources.svg){ width="100%" }

What these files tell about a night is in [Time](time.md#can-the-time-of-a-night-be-trusted).

### How a folder is recognised

| The folder holds | It is read as |
|---|---|
| `night.json` (or the journal `layout3_migration.json`) | a night of layout 3: each sub-folder that is the folder of a camera is one recording |
| `recording/` (or the journal `layout_migration.json`) | the folder of a camera; alone, a night of layout 2 |
| `seg_<date>_<time>...` or `session_<date>_<time>...` at its root | a night of layout 1 |
| anything else | one flat folder (an extract downloaded from the Catalog) |

A reader of frames (`formats.open_session`, the Viewer, the Catalog) opens **the folder of a camera**, not the night:
`2026-12-20/East`. `tools/segz.py` and `tools/logz.py pack-night` also take the night and go through its cameras.

## Where Campaign writes a night

Three things you choose make the path of a recording:

```text
<folder of the nights>/<night>/<camera name>/
```

| Part | Where it is chosen | Rule |
|---|---|---|
| folder of the nights | **Machine → Disks and folders**, then **Folder of the nights** of each camera in Start | each camera has its own: two cameras may write on two disks |
| night | **Night (folder)** in Start, section 1 Destination | the date of its evening, local time of the site (`2026-12-13`): until 08:00 a night is still the one of the evening before |
| camera name | **Name (its folder in the night)** in Start (the same as **Name of this camera** in the Viewer) | 1 to 40 letters, digits, spaces, `_`, `.` or `-`; begins with a letter or a digit, does not end with a space or a dot; not a name of this layout (`recording`, `fmdt`, `night.json`...) |

![The Start tab: the sections Destination (1), Duration (2) and Camera (3), numbered by the form itself](../assets/screens/campaign-start.webp){ width="100%" }

In the screenshot, section **1** holds **Night (folder)** and **Custom output folder**; section **3** holds the name
of the camera and its **Folder of the nights**.

- **The time zone of the site** is chosen in **Machine → Disks and folders** (empty: the one of the machine); only
  the names of the nights use it ([The name of a night](time.md#the-name-of-a-night)).
- **A camera keeps its name**: give it before its first night. A new name is a new folder in the next night.
- **Several cameras** started together record the same night, each in its folder. `night.json` is written by the
  first one that starts.

### A custom output folder

For a trial, or a recording that is not a night, type a **Custom output folder** in section 1 of Start. It replaces
the night: the files of the camera go **directly** in that folder (`recording/`, `acquisition/`...), without
`night.json` above it. The diagram shows the three cases: read each column from what is typed (top) to the folders
that are written (bottom).

![What is typed in Custom output folder and where the camera records: left empty, the night and the camera folder; a name, a folder of that name inside the folder of the nights; a path that begins with / or ~/, that folder as it is](../assets/diagrams/data-output-folder.svg){ width="100%" }

| You type | The camera records in |
|---|---|
| nothing | `<folder of the nights>/<night>/<camera name>/` |
| a name: `trial-1`, `tests/lens-2` | `<folder of the nights>/trial-1/`: inside the folder of the nights chosen for the camera |
| a path that begins with `/` or `~/` | that folder, taken as it is |

Campaign refuses, with a message that says why:

- a name that leaves the folder of the nights (`../elsewhere`);
- a name that begins with the name of a night (`2026-12-13`, `2026-12-13/East`): choose that night in **Night
  (folder)** instead, or another name;
- a name, when the folder of the nights cannot be written now (a disk that is not there);
- a custom output folder with several cameras: it is the folder of **one** camera. Start several cameras in a night.

The Viewer and the readers open such a folder like the folder of a camera. The per-frame logs of FMDT go to the
internal disk under the name of the folder, as they do for a night.

### Adding to a folder that exists already

Start the same camera again in a night it has already recorded (the same **Night (folder)**, or the same custom
output folder) and the new acquisition is **added** to the folder. Nothing is erased. Before it starts, Campaign
asks:

1. The pre-flight checks show a warning: *`<folder>` already contains N raw segments: a new launch adds its files to
   this recording*.
2. The confirmation is titled **Add to a folder that exists already?** and says: *This folder exists already and
   holds a recording […]. The new acquisition is added to it: nothing is erased, the Viewer shows both one after the
   other, as one night. For a night of its own, cancel and give another name.*
3. **Add to the existing recording** starts; **Cancel** goes back to the form, where you choose another night or
   another name.

What a new launch does to the files of the folder:

| Files | A new launch |
|---|---|
| `recording/seg_*`, `acquisition/session_*.json`, `summary_*.txt` | adds new files, named after their time |
| `time/chrony_*_<launch>.*`, `time/gps_<launch>.json`, `fmdt/live/<launch>_run_<n>/` | adds new files, named after the launch |
| `acquisition.log`, `night_runner.log`, `time/gps.log`, `time/clock_sync.csv`, `fmdt/live/fmdt_index.csv` | goes on at the end of the file |
| `config/camera.json`, `fmdt_preset.json`, `camera_config*` | rewrites them: they describe the last launch (the settings of each acquisition stay in its `session_<time>.json`) |
| `ground_truth/` | untouched |

The readers put the segments of the folder end to end in time order: the frames of the new acquisition come after
those of the first, with a jump of time between them ([Frames](formats.md#frames)). This is also what happens when
a night starts again by itself after a power cut (**Restart acquisition automatically after reboot**, in Start).

Campaign refuses to add when the folder was recorded by **another camera** (its `config/camera.json` names it): two
cameras never share a folder. Give the camera another name, or another folder.

## `night.json`

```json
{
 "layout": 3,
 "night": "2026-12-20",
 "about": "a night of MeteorLink: a folder per camera (docs/users/night-layout.md)"
}
```

Written by the night runner of the first camera that starts in a night (and by `tools/night.py migrate`), never
rewritten after that: `layout` (`3`), `night` (the name of the folder) and `about` (one sentence that says what the
folder is). A camera started with a [custom output folder](#a-custom-output-folder) records the folder of a camera
alone, without `night.json`.

!!! todo "Planned, not written yet"
    A fuller manifest (the sessions, the sensor, the format, the size and SHA-256 of every file) with two commands,
    `tools/night.py describe` to write it and `tools/night.py check` to compare a copy with it; and two more folders,
    `calibration/` (dark frames, later astrometry and flats) and `fmdt/offline/` (FMDT run again later with other
    settings). None of them exists today: `tools/night.py` has one command, `migrate`.

## Moving an older night into layout 3

`tools/night.py migrate` moves a night of layout 2 into the folder of its camera, and a night of layout 1 (every file
at the root: `13/`, `12/`) first into the folders of layout 2, renaming it after its date, then into the folder of its
camera. It only **renames, on the same disk**: nothing is copied and the segments are not read, so it takes seconds.

1. Look at what would be done; nothing is written:

    ```bash
    python3 tools/night.py migrate --dry-run --camera NAME NIGHT
    ```

2. Do it:

    ```bash
    python3 tools/night.py migrate --camera NAME NIGHT
    ```

3. Open the night in the Viewer. To go back: `--undo` puts layout 3 back to 2; once more, 2 back to 1, byte for byte.

    ```bash
    python3 tools/night.py migrate --undo NIGHT
    ```

- **`--camera NAME`**: the camera that recorded the night, the name of its folder: the name the camera has in
  Campaign, so that its next nights go in a folder of the same name. A night of layout 2 recorded by Campaign names
  it in `config/camera.json`: `--camera` is then not needed. Several nights of one camera:
  `tools/night.py migrate --camera NAME NIGHT1 NIGHT2`.
- **Layout 2 to 3**: every entry of the night moves into `<camera>/`, `night.json` is written; the journal
  `layout3_migration.json` at the root of the night lets `--undo` put it back (refused once another camera has
  recorded into the night, or once anything was written in the folder of the camera since, a label for instance).
  The copy of the ground truth that Campaign keeps aside is now kept per camera of each night.

### From layout 1 to layout 2

| From layout 1 | To layout 2 |
|---|---|
| `seg_*.binz`, `seg_*.bin`, `seg_*.csv` | `recording/` |
| `session_*.json`, `summary_*.txt`, `acquisition.log` | `acquisition/` |
| `*.pfs` | `config/` |
| `gps_*.json`, `gps.log`, `gps.csv`, `chrony_*.txt`, `chrony_*.csv`, `clock_sync.csv` | `time/` |
| `fmdt_index.csv`, `fmdt/<launch>_run_<n>/` | `fmdt/live/` |
| `meteors/` | `fmdt/meteor_clips/` |
| `ground_truth.json`, `ground_truth.history.jsonl` | `ground_truth/` |

- **Paths of the machine** are taken out: in `session_*.json`, `config` becomes `config/camera_config.pfs` and
  `fmdt_fifo` is emptied; each `fmdt/<run>/log_path.txt` (the folder of the frame logs on the internal disk) is
  removed, the logs being in `frame_logs.logz` next to it. A run without `frame_logs.logz` is reported. Paths still
  written in other text files (`acquisition.log`) are reported and left as they are: they tell what happened that
  night.
- **The name** is the date of the evening, local time of the site (`--tz Europe/Paris`; default: the time zone of
  the machine); before 08:00 the night is still the one of the day before. `--name` or `--keep-name` choose otherwise.
- **Anything else** stays where it is and is reported; the move to layout 3 then takes it into the folder of the
  camera with the rest. `--name` is for one night at a time. A night of layout 1 needs `--camera`.
- **Safety**: refused when a process holds a file of the night (Linux), when a file changed less than 2 minutes ago
  (`--force` if the night is really over; it never overrides a process that holds a file), or when a name it needs is
  taken. Before the first change the whole plan, with the former content of every file it rewrites or removes, is
  written in `layout_migration.json` at the root of the night: interrupted, the command run again finishes the
  migration, and `--undo` goes back from any point.
