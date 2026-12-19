# The folder of a night

A night is one folder that holds **everything** about it: what the sensor produced, how it was recorded, the time
references, what FMDT detected and the ground truth. It can be copied, archived or published as it is: no file of
a night names a path outside of it.

!!! warning "Layout 2, being put in place"
    This page describes **layout 2**, the one MeteorLink keeps from now on. It is being implemented: the nights of
    December 2026 were recorded in the first layout and are migrated to this one (`night.py migrate`). Only one
    layout is supported: MeteorLink is in beta.

## The tree

```text
<night>/
  README.md                 what is here; generated from night.json, never edited by hand
  night.json                the manifest: layout version, identity of the night, every file with size and SHA-256
  recording/                what the sensor produced
    seg_<UTC>.binz            frames, lossless (see Raw segments)
    seg_<UTC>.csv             one row per frame: Local_UT, Hardware_BlockID, Status, Frame_Index, Camera_Timestamp
  acquisition/              how it was recorded
    session_<UTC>.json  summary_<UTC>.txt  acquisition.log
  config/
    camera_config.pfs  camera_config_applied.pfs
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
- **Name**: the folder of a new night is named by its date (`2026-12-13`). Nothing depends on it: the identity of the
  night is in `night.json`.

## `night.json`

| Key | Holds |
|---|---|
| `layout` | `2` |
| `night` | id, start and end (UTC), the sessions (start, end, frames), the total of frames |
| `sensor` | kind (`frame` or `event`), model, width, height, pixel format, frame rate; optics and position (from the GPS) when known |
| `recording` | format (`meteorlink-segments`), codec |
| `files` | every file: relative path, size, SHA-256, `frozen` (true for the recorded part) |
| `written_by` | the version of MeteorLink, the date |

## Checking a copy

```bash
night.py check NIGHT            # the disk against the manifest: missing, extra, size, SHA-256
night.py check --quick NIGHT    # without reading the contents again
night.py describe NIGHT         # (re)writes night.json and README.md
night.py migrate --dry-run NIGHT   # layout 1 to layout 2: renames only, on the same disk; --undo
```

!!! todo "To be written"
    The commands above are being written with layout 2. This section will give their exact options and output.
