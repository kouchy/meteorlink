# The folder of a night

A night is one folder that holds **everything** about it: what each camera produced, how it was recorded, the time
references, what [FMDT](https://github.com/alsoc/fmdt) detected and the ground truth. It can be copied, archived or
published as it is: nothing outside of the folder is needed to read it. (Some of its files name
the machine, the camera or people: [before you publish a night](#before-you-publish-a-night).)

| You want to | Read |
|---|---|
| find a file of a night, or know who wrote it | [The tree](#the-tree) |
| know where Campaign will write, or record somewhere else | [Where Campaign writes a night](#where-campaign-writes-a-night) |
| record again into a folder that holds a recording | [Adding to a folder that exists already](#adding-to-a-folder-that-exists-already) |
| copy a night to another computer or to a server | [Take a night to another computer](#take-a-night-to-another-computer) |
| give a night to others: what it says of you | [Before you publish a night](#before-you-publish-a-night) |
| open a night of an older layout (no `night.json` in it) | [Moving an older night into layout 3](#moving-an-older-night-into-layout-3) |

The folder is the same whatever machine recorded it, x86-64 or ARM: a night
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
    events/           the meteors kept aside (a night that keeps the meteors only)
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
| `launch_<n>.json` | the night runner, before each start of the driver | the record of that start (a **launch**): its number and its name, where `acquisition.log` stood, then the runs of FMDT and its end. With the lines of the log, it tells which launch wrote a segment, whatever the clock said |
| `night_runner.log` | the night runner | what the night runner did |

**`config/`**: with which settings.

| File | Written by | Holds |
|---|---|---|
| `camera.json` | the night runner, at each launch | which camera recorded: driver, name, model, serial number, simulated or not |
| `fmdt_preset.json` | the night runner | the FMDT preset of the night (when the detection is on) |
| `camera_config.toml` | the driver | the settings asked in Start |
| `camera_config.pfs` | the Basler driver | the `.pfs` file loaded in the camera, when one was given |
| `camera_config_applied.<ext>` | the driver | the settings as the camera took them (`.pfs` for Basler, `.toml` else) |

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
| `catchup/<launch>_c<k>/` | in a night that has a keeper (it keeps the meteors only, or is recorded in full with the trial of that mode): a second look of FMDT at frames it did not see while the night recorded (it was away for more than a short while). The folder of a run, with `job.json` (the frames asked), `index.csv` (the frames given) and `state.json` (how it ended) |
| `meteor_clips/` | short videos of the meteors, `<launch>_run<n>_meteor_<id>_track_<id>.mp4`, in the nights recorded by the versions before: FMDT is not asked for clips any more, the folder stays empty |

**`ground_truth/`**: made at the first label, by the Viewer: `ground_truth.json` and `ground_truth.history.jsonl`
([Tracks and ground truth](formats.md#tracks-and-ground-truth)).

A few rules that hold for the whole tree:

- **`recording/`**, not `frames/`: an event camera produces a stream of events, not frames.
- **Recorded, then produced**: `recording/`, `acquisition/`, `config/` and `time/` never change once the night is over,
  except `night_runner.log`, which grows until the last logs of FMDT are packed, and except `recording/` in a night
  that keeps [the meteors only](#a-night-that-keeps-the-meteors-only). `fmdt/live/` is completed after it
  (`frame_logs.logz` when the packing ends, `trajectories.json` when the night is first opened in the Viewer; neither
  in a [folder that is read only](campaign/prepare.md#a-folder-that-is-read-only));
  `ground_truth/` changes with every label.
- **Paths**: a reader finds every file from the folder of the camera, never by a path of the machine.

### One run of FMDT

The night runner starts FMDT again when it ends, and when you change its settings or pause it during the night: each
start is a run, with its folder `fmdt/live/<launch>_run_<n>/`.

| File | Written by | Holds |
|---|---|---|
| `fmdt_params.txt`, `command.txt` | the night runner | the detection settings of the run; its whole command line |
| `args.json` | the night runner | FMDT and its options, as a list: what a second look of FMDT at frames this run did not see is started with |
| `tracks.txt`, `stderr.log` | FMDT | the tracks (its standard output); its progress and errors |
| `tracks_2_rois.txt` | FMDT | the regions of each track |
| `log_path.txt` | the night runner | where the per-frame logs of the run are on the internal disk, during the night |
| `frame_logs.logz` | `tools/logz.py`, started by the night runner once the run has ended | the per-frame logs, packed ([format](../fmdt-log-format.md)) |
| `trajectories.json` | the Viewer of Campaign | the positions of each track, frame by frame, read from the per-frame logs; built again from `frame_logs.logz` when it is missing |

**Per-frame logs.** FMDT writes one small file per frame, too many for the data disk: during the night they go to
the internal disk, and `log_path.txt` says where. Once a run has ended, the night runner packs them in
`frame_logs.logz`, verifies it, then removes the small files from the internal disk (only those it has just
verified, byte for byte: a run whose files differ keeps them all). The diagram shows who packs a
run, by what happens to the night: only the last two cases (**You**) ask something of you.

![Who packs the per-frame logs of a run. The run ends during the night: the night runner. The night ends: a process of its own, which goes on after the night. The machine restarts and the night resumes, or it is started again in its folder: the night runner. The night is not started again: you, with tools/logz.py pack-night. A packing fails: you, with the same command](../assets/diagrams/data-log-packing.svg){ width="100%" }

When the night runner alone crashes, the night resumes by itself. After a restart of the machine, it does so only when
**Restart acquisition automatically after reboot** was ticked in Start and its end is not past. Pressing Start again in
the same folder is a new start, not a resume, but it packs the runs left unpacked before it all the same. A night that
is not started again keeps its last runs unpacked. A packing may also fail: the run then has no `frame_logs.logz`, and a
line `(WW) per-frame logs of FMDT … not packed` in `acquisition/night_runner.log` often says so. In both cases, pack by
hand on the machine that recorded the night, from the folder of MeteorLink:

```bash
python3 tools/logz.py pack-night <night>
```

With `--remove-logs` the small files are removed from the internal disk once packed and verified, as the night runner
does; without it they are left in place.

### The time log

`time/chrony_<launch>.csv` holds one line a minute, and a last one when the night ends. Its 19 columns:

| Columns | What |
|---|---|
| `utc` | the UTC time of the machine, `2026-12-20T17:49:50.123Z` |
| `source_chosen` | the time source chosen in Campaign: `gps`, `internet`, `manual`, `both` or `none` |
| `ref_id`, `ref_name`, `stratum`, `ref_time` | the source chrony follows at that minute |
| `system_offset_s`, `last_offset_s`, `rms_offset_s` | how far the clock is from its source, in seconds |
| `freq_ppm`, `residual_freq_ppm`, `skew_ppm` | the drift of the clock chrony corrects |
| `root_delay_s`, `root_dispersion_s`, `update_interval_s`, `leap_status` | the quality of the path to the source |
| `watched_source`, `watched_offset_s`, `watched_error_s` | the best source chrony only watches at that minute, how far it sees the clock, and how sure that is, in seconds |

The 14 columns from `ref_id` to `leap_status` are the values of `chronyc -c tracking`, in its order.
`system_offset_s` above 0: the clock of the machine is slow of its source. A line with only the first two values is
a minute when chrony did not answer.

The last three come from `chronyc -c sources`: among the sources that are only watched (the ones that are not
chosen as the time source), the one that answers with the smallest error. `watched_offset_s` above 0: the clock of
the machine is **ahead** of that source, the other way round from `system_offset_s`. They are empty when no watched
source answers. With the **manual** time source chrony follows nothing: `leap_status` reads `Not synchronised`, the
columns of the source followed are empty or zero, and `watched_offset_s` is what tells how far the clock set by
hand is from a real source, when a GPS or a network is there to be watched.

The file is written when **Time log** is ticked in Start (it is by default), whatever the source of the clock: a GPS,
Internet servers, or a clock set by hand. The GPS files are written with it on a machine that has `gpspipe` (a
machine set up with a GPS). `chrony_start_*.txt` and `chrony_end_*.txt` are written at every launch, ticked or not,
when the machine has chrony. With the manual time source the first one is written without chrony too, and says
when and how the clock was set.

The diagram shows where each file of `time/` comes from: follow the arrows from the sources (left) to the files
(right).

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

In the screenshot, section **1** holds **Night (folder)** and **Custom output folder**. Section **3** begins with the
camera; scroll down in it for the field **Name (its folder in the night)** and for **Folder of the nights**. The bar at
the bottom says where the files will go: *data in …*.

- **The time zone of the site** is chosen in **Machine → Site** (empty: the one of the machine); only
  the names of the nights use it ([The name of a night](time.md#the-name-of-a-night)).
- **A camera keeps its name**: give it before its first night. A new name is a new folder in the next night.
- **Several cameras** started together record the same night, each in its folder. `night.json` is written by the
  first one that starts.

### A custom output folder

For a trial, or a recording that is not a night, type a **Custom output folder** in section 1 of Start. It replaces
the night: the files of the camera go **directly** in that folder (`recording/`, `acquisition/`...), without
`night.json` above it. The diagram shows the three cases: read each column from what is typed (top) to the folders
that are written (bottom).

![What is typed in Custom output folder and where the camera records: left empty, the night and the camera folder; a name, a folder of that name inside the folder of the nights; a path that begins with / or ~/ is refused](../assets/diagrams/data-output-folder.svg){ width="100%" }

| You type | The camera records in |
|---|---|
| nothing | `<folder of the nights>/<night>/<camera name>/` |
| a name: `trial-1`, `tests/lens-2` | `<folder of the nights>/trial-1/`: inside the folder of the nights chosen for the camera |
| a path that begins with `/` or `~/` | nowhere: it is refused |

Campaign writes only in the folders of the nights chosen in **Machine**, **Disks and folders**, and only in those
open for writing: what is typed here is a name inside one of them, never a path. To record somewhere else, add that
folder in **Machine** first, then choose it for the camera.

Campaign refuses, with a message that says why:

- a path (`/data/trial`, `~/trial`);
- a name that leaves the folder of the nights (`../elsewhere`), or that goes through a link to a folder outside it;
- a name whose first folder is the name of a night (`2026-12-13`, `2026-12-13/East`): choose that night in **Night
  (folder)** instead, or another name (`2026-12-13-test` is accepted);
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
| `acquisition/launch_<n>.json` | adds a new file, with the next number; the one of the launch before is closed once nothing of its driver is left |
| `config/camera.json`, `fmdt_preset.json`, `camera_config*` | rewrites them: they describe the last launch (the settings of each acquisition stay in its `session_<time>.json`) |
| `ground_truth/` | untouched |

The readers put the segments of the folder end to end in time order: the frames of the new acquisition come after
those of the first, with a jump of time between them ([Frames](formats.md#frames)). This is also what happens when
a night starts again by itself after a power cut (**Restart acquisition automatically after reboot**, in Start).

Campaign refuses to add when the folder was recorded by **another camera** (its `config/camera.json` names it): two
cameras never share a folder. Give the camera another name, or another folder.

## Take a night to another computer

A night is a plain folder: any tool that copies folders will do.

1. **Wait for the end.** The night is over, and every folder of `fmdt/live/` holds a `frame_logs.logz`. A run without
   one still has its per-frame logs on the internal disk of the machine: [pack it](#one-run-of-fmdt) before you leave.
2. **Copy the whole folder `<night>/`**, under the same name. Either carry the disk: click **Unmount** in **Machine →
   Disks and folders**, unplug it, plug it into the other computer. Or copy through the network, from the other
   computer:

    ```bash
    rsync -rt --progress \
        <user>@<machine>:<folder of the nights>/<night> \
        <destination>/
    ```

    Put a path that holds spaces between quotes. Interrupted, the same command goes on with the files that are missing.

3. **Compare the copy with the original**, while you still have both. It compares the content of every
   file, copies nothing, and lists those that differ or are missing in the copy. No line: the copy is complete and exact.

    ```bash
    rsync -rcn --itemize-changes \
        <user>@<machine>:<folder of the nights>/<night>/ \
        <destination>/<night>/
    ```

4. Later, without the original, check the compressed frames on their own, from the folder of MeteorLink:

    ```bash
    python3 tools/segz.py verify <destination>/<night>
    ```

    Each frame is decoded and compared with its checksum. Only the `.binz` files have one: a `.bin`, a `.csv` or a label
    cannot be checked this way, which is why step 3 matters.

### A night that keeps the meteors only

With **Keep: Meteors only** ([Start](campaign/start.md#keep-the-full-recording-or-the-meteors-only)), `recording/` does
not hold the whole night: the file of images of a segment (`seg_*.bin` or `.binz`) is removed once nothing of it is to
be kept, while the night records and when it reaches its end. Its `seg_*.csv` stays, so the time and the number of
every frame of the night are kept. What is kept of the images is in **`events/`**:

| File | Holds |
|---|---|
| `evt_<time>_L<launch>_F<frame>.binz` (or `.bin`), `.csv`, `.json` | one event: the frames of a meteor with its margin, of a short moment FMDT did not look at, or of a passage that was labelled; their rows of the `.csv` of the segments, as they were; and its sheet (why it is kept, where it comes from) |
| `removed.jsonl` | the register: one line per segment whose images were removed, written before the file goes |
| `keeper.jsonl`, `keeper_state.json` | the journal and the state of the keeper, the program that writes the events and removes the images |
| `evt_….mkv`, `evt_….mkv.json` | in the place of the `.binz` or `.bin` of an event that was [encoded](../video-format.md): its frames in a video, and what says which one it is. The `.csv` and the `.json` stay |
| `encoder.jsonl`, `encoder_state.json` | the journal and the state of the encoder, the program that makes these videos |

The Viewer reads such a night as any other: a frame that is in an event is shown from it, the others are said to be
*not kept*. To copy such a night, take the whole folder of the camera, `events/` included: `recording/` alone holds
only what was not removed yet.

### A full recording whose segments were encoded

The raw file of a segment may have been replaced by a [video](../video-format.md): `seg_<time>.mkv` is then in the
place of the `.binz` or `.bin`, next to the same `.csv`. `recording/encoded.jsonl` has a line for each one: the raw file it
replaced, the size and the SHA-256 of the video, and how it was compared with the raw file before that one was removed.
`events/` then holds only `encoder.jsonl` and `encoder_state.json`, the journal and the state of the encoder.

To take a passage of such a night as plain frames, read without `ffmpeg`, use the **Download** block of the [Viewer](viewer.md#take-the-frames).

To take **one camera** only, copy its whole folder `<night>/<camera>/`. Do not copy `recording/` alone: the size of the
image and the pixel format are in `acquisition/session_*.json`, and the times in the `.csv` files.

### Before you publish a night

Some files say something about the machine, the site, the camera or the people who labelled. Change them **in the copy**
you publish, never in the original:

| File | What it tells | In the copy |
|---|---|---|
| `acquisition/acquisition.log`, `acquisition/night_runner.log` | the command lines of the night, with folders of the machine; the serial number of the camera | remove |
| `command.txt`, `log_path.txt`, `stderr.log` of each run of FMDT | the folders of the program, of the night, of the per-frame logs | remove |
| `tracks.txt` of each run of FMDT | the same folders, in the lines that begin with `#` at its head | **keep**: it holds the tracks. Delete the lines that begin with `#` |
| `time/gps_<launch>.json` | what the GPS said, which can include the **position of the site** | remove |
| `config/camera.json` | the serial number of the camera | remove |
| `acquisition/session_*.json` | the serial number: `camera_serial`, and `camera_id` (a Basler camera, a USB camera that has one) | **keep**: the readers need it. Empty these two values (`""`) |
| `ground_truth/ground_truth.json` | who made and last changed each label (`created_by`, `author`); a note may name who proposed it | keep for the labels; take the names out |
| `ground_truth/ground_truth.history.jsonl` | who made each change (`author`) | remove |

The name of the folder of the camera may hold the serial number too: a camera you never named gets its model and its
serial number as a name.

[MeteorLink Catalog](catalog/index.md) gives its visitors none of these files as they are: it serves the segments, their
times and a session file made anew, without serial number. It shows who made the labels only when
[a setting](catalog/administration.md#settings) says so. The name of a visitor whose proposal was accepted, written in
the note of the label, is shown unless another setting hides it (`names.publish_proposers`).

## `night.json`

```json
{
 "layout": 3,
 "night": "2026-12-20",
 "about": "a night of MeteorLink: a folder per camera (docs/users/night-layout.md)",
 "campaign": "Geminids 2026"
}
```

Written by the night runner of the first camera that starts in a night (and by `tools/night.py migrate`): `layout`
(`3`), `night` (the name of the folder) and `about` (one sentence that says what the folder is). `campaign` is there
only when a **Campaign name** was typed in Start: the name of what the night is part of. It is the one key written
after the night was made: a start that gives a name the file does not hold writes the file again with it, the other
keys kept (the last name given stays; a start without a name changes nothing). A camera started with a [custom output folder](#a-custom-output-folder) records the folder of a camera
alone, without `night.json`.

!!! todo "Planned, not written yet"
    A fuller manifest (the sessions, the sensor, the format, the size and SHA-256 of every file) with two commands,
    `tools/night.py describe` to write it and `tools/night.py check` to compare a copy with it; and two more folders,
    `calibration/` (dark frames, later astrometry and flats) and `fmdt/offline/` (FMDT run again later with other
    settings). None of them exists today: `tools/night.py` has one command, `migrate`.

## Moving an older night into layout 3

`tools/night.py migrate` moves a night of layout 2 into the folder of its camera, and a night of layout 1 (every file
at the root: `13/`, `12/`) first into the folders of layout 2, renaming it after its date, then into the folder of its
camera. It **renames, on the same disk**: the segments are neither copied nor read, so it takes seconds. From layout 1
it also rewrites `session_*.json` and removes each `log_path.txt`; a journal keeps their former content for `--undo`.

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
  recorded into the night, or once a new file or folder has appeared directly in the folder of the camera:
  `ground_truth/`, made by a first label, for instance).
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

Next: read the frames of a night [from Python](python.md), or see how far [its times](time.md) can be trusted.
