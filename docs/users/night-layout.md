# The folder of a night

A night is one folder that holds **everything** about it: what the sensor produced, how it was recorded, the time
references, what FMDT detected and the ground truth. It can be copied, archived or published as it is: no file of
a night names a path outside of it.

!!! note "Layout 2"
    This page describes **layout 2**, the one MeteorLink writes: Campaign (its night runner and the camera
    drivers) records every new night in it, and every reader of
    MeteorLink (Replay, the Catalog, `segz.py`, `logz.py`) reads it. The nights of December 2026 were recorded in the
    first layout, every file at the root: `night.py migrate` moves them into this one (below). A folder that is not
    in layout 2 (an extract downloaded from the Catalog, a night not migrated yet) is still read as one flat folder.

    `meteorlink/review/layout.py` is the one place that knows the folders: every reader and writer asks it.

## The tree

```text
<night>/
  README.md                 what is here; generated from night.json, never edited by hand
  night.json                the manifest: layout version, identity of the night, every file with size and SHA-256
  recording/                what the sensor produced
    seg_<UTC>.binz            frames, lossless (see Raw segments)
    seg_<UTC>.csv             one row per frame: Local_UT, Hardware_BlockID, Status, Frame_Index, Camera_Timestamp
  acquisition/              how it was recorded
    session_<UTC>.json  summary_<UTC>.txt  acquisition.log  night_runner.log
  config/
    camera_config.<ext>  camera_config_applied.<ext>  fmdt_preset.json  camera.json (the camera, by its name)
  time/
    gps_<UTC>.json  gps.log  chrony_start_<UTC>.txt  chrony_end_<UTC>.txt  clock_sync.csv
  calibration/              dark frames, black level; later astrometry, flats
  fmdt/                     everything that comes from FMDT
    index.csv                 the runs of the night
    live/<run>/               what FMDT detected during the night: tracks.txt, frame_logs.logz, fmdt_params.txt, ...
    offline/<name>/           FMDT run again later, with other parameters
    meteor_clips/             short videos of the meteors
  ground_truth/
    ground_truth.json  ground_truth.history.jsonl
```

- **`recording/`**, not `frames/`: an event camera produces a stream of events, not frames. The format of its
  files is said in `night.json`.
- **Recorded, then produced**: `recording/`, `acquisition/`, `config/`, `time/`, `calibration/`, `fmdt/live/` and
  `fmdt/index.csv` never change after the night: they are frozen, and their fingerprints are in the manifest.
  `fmdt/offline/`, `fmdt/meteor_clips/` and `ground_truth/` evolve.
- **Paths**: every path written in a file of the night is relative to its root.
- **Name**: the folder of a new night is named after the date of its evening, local time of the site
  (`2026-12-13`): until 08:00 a night is still the one of the evening before. The time zone of the site is chosen in
  **Machine → Disks and folders** (empty: the one of the machine); only the names of the nights use it. Nothing
  depends on the name: the identity of the night is in `night.json`.
- **During the night**, each `fmdt/live/<run>/` holds a `log_path.txt`: the folder of the FMDT per-frame logs on the
  internal disk (one file per frame is too much for the data disk), read while the run goes on. Once the run has
  ended, the night runner packs them in `fmdt/live/<run>/frame_logs.logz` and verifies it (the folder on the internal
  disk is left as it is); `logz.py pack-night` does the same by hand for older nights. The migration removes
  `log_path.txt` from the nights whose logs are packed.

## `night.json`

| Key | Holds |
|---|---|
| `layout` | `2` |
| `night` | id, start and end (UTC), the sessions (start, end, frames), the total of frames |
| `sensor` | kind (`frame` or `event`), model, width, height, pixel format, frame rate; optics and position (from the GPS) when known |
| `recording` | format (`meteorlink-segments`), codec |
| `files` | every file: relative path, size, SHA-256, `frozen` (true for the recorded part) |
| `written_by` | the version of MeteorLink, the date |

## Moving a night of layout 1 into layout 2

The nights of December 2026 were recorded with every file at the root of their folder (`13/`, `12/`). `night.py
migrate` moves them into the folders above and renames the folder after its date. It only **renames, on the same
disk**: nothing is copied and the segments are not read, so it takes seconds.

```bash
python3 night.py migrate --dry-run NIGHT    # what would be done: the moves by folder, the files rewritten, the new name
python3 night.py migrate NIGHT              # does it
python3 night.py migrate --undo NIGHT       # the night as it was before, byte for byte
```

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
- **Anything else** stays where it is and is reported.
- **Safety**: refused when a process holds a file of the night (Linux), when a file changed less than 2 minutes ago
  (`--force` if the night is really over), or when a name it needs is taken. Before the first change the whole plan,
  with the former content of every file it rewrites or removes, is written in `layout_migration.json` at the root of
  the night: interrupted, the command run again finishes the migration, and `--undo` goes back from any point.

## Checking a copy

```bash
night.py check NIGHT            # the disk against the manifest: missing, extra, size, SHA-256
night.py check --quick NIGHT    # without reading the contents again
night.py describe NIGHT         # (re)writes night.json and README.md
```

!!! todo "To be written"
    `night.py check` and `night.py describe` come with `night.json`. `night.py migrate` (above) exists.
