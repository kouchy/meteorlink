# Camera drivers

MeteorLink Campaign was written around one camera: a Basler acquired by `basler_meteor_night` (repository
*basleracq*) and started by `run_night.sh`. Everything Campaign knows of that camera is spread over its code: the
names of the programs, their options, a USB id, the `.pfs` files of pylon, the Pylon camera emulator for the demo.
Adding a webcam, or any other camera, would mean touching all of it.

A **camera driver** puts the camera behind one door. It is a separate program that follows the contract of this
page; Campaign runs it, reads what it writes, and knows nothing else of the camera. A new camera is a new driver: a
folder with a manifest and a program, in any language.

This page is **contract 1**. It is written from what Campaign expects today of `basler_meteor_night`, so that the
Basler acquisition can become a driver without changing a byte of what a night holds. Three drivers follow it:
[`basler`](#the-basler-driver) (the Basler cameras, formerly basleracq), [`demo`](#the-demo-driver) (videos played
as a camera) and [`v4l2`](#the-v4l2-driver) (USB webcams on Linux). Campaign does not use them yet: the last section
lists what it must change.

## What Campaign expects today

| Campaign does | How, today | Where |
|---|---|---|
| Check that the camera is there | `lsusb`, the Basler USB id `2676:ba02` | `campaign/checks.py` |
| Apply the camera settings, without recording | `basler_meteor_night --configure-only --config X.pfs [settings] [--save-pfs Y]` | `campaign/camera.py` |
| Show the camera before a night (live view) | `basler_meteor_night --out-dir <RAM folder> --segment-s 2 --duration-min N ...`; Campaign deletes all but the 2 newest segments, and reads the newest frame | `campaign/camera.py`, `campaign/live.py` |
| Record a night | `run_night.sh [--until UTC \| --duration-min N] [options]` in tmux, with variables (`OUT`, `CAM_PFS`, `CAM_OPTS`, `PIXEL_FORMAT`...); the script runs `basler_meteor_night` and FMDT | `campaign/launch.py`, `campaign/runnight.py` |
| Follow the night | the processes in `/proc` by program name; the status lines of `acquisition.log`; `session_*.json`; `summary_*.txt` | `campaign/procs.py`, `campaign/night.py`, `campaign/acqlog.py`, `campaign/status.py` |
| Stop the night | SIGTERM to `run_night.sh` (then to `basler_meteor_night`) | `campaign/launch.py` |
| Restart FMDT with new settings | SIGUSR1 to `basler_meteor_night`: it closes the FIFO, FMDT ends, `run_night.sh` starts it again | `campaign/fmdt.py` |
| Know the codecs and options | parse `basler_meteor_night --help` | `campaign/runnight.py`, `campaign/options.py` |
| Demo night | PNG frames extracted from the demo videos, a `.pfs` for the Pylon camera emulator, `PYLON_CAMEMU=1 --serial 0815-0000` | `campaign/demo.py`, `campaign/demomode.py` |

What a night folder holds is already generic: [raw segments](../segment-format.md), their `.csv`,
`session_*.json`, `acquisition.log`. The readers of MeteorLink (Replay, Catalog, `meteorlink.review.formats`) never
ask which camera wrote them. The contract keeps these files exactly as they are, places them in the folders of
[layout 2](../users/night-layout.md), and replaces the rest.

## The contract in one picture

```mermaid
flowchart LR
  C[Campaign] -- "probe, check, configure (JSON)" --> D[driver]
  C -- "preview / acquire --out NIGHT" --> D
  C -- "SIGTERM: stop · SIGUSR1: restart FMDT" --> D
  D -- "recording/, acquisition/, config/, fmdt/live/" --> N[(NIGHT)]
  D -- "stderr: status lines, (II)/(WW)/(EE)" --> L[NIGHT/acquisition/acquisition.log]
  D -- "8-bit frames, RAW-STREAM" --> F[FIFO] --> M[FMDT]
```

## A driver

A driver is a folder with two things:

```text
drivers/<name>/
  driver.toml        the manifest: what the driver is and what it offers
  <binary>           the program, named in the manifest (executable, any language)
```

The drivers of this repository are in `drivers/`. The ones written in Python share
`drivers/common/mldriver.py`, which holds everything that does not depend on the camera (see
[Writing a driver](#writing-a-driver)).

### The manifest

`driver.toml` is read **without running the driver**: Campaign lists the drivers, builds the Camera tab and plans the
disk from it. Every key is required unless said otherwise.

| Key | Holds |
|---|---|
| `contract` | `1` |
| `name` | short name, lower case: `demo`, `v4l2`, `basler` |
| `label`, `description` | what the operator reads |
| `binary` | the program, relative to the folder of the manifest |
| `platforms` | the `sys.platform` values it runs on: `linux`, `darwin`, `win32` |
| `kind` | `frames`: a stream of frames. Contract 1 defines nothing else ([event cameras](#event-cameras)) |
| `simulated` | `true` when the frames are not observations (the demo): Campaign and the Catalog must say so, never mix them with real nights |
| `pixel_formats` | the formats it can write (PFNC names: `Mono8`, `Mono12p`, `Mono12`, `Mono16`...) |
| `fmdt` | `true` when it feeds FMDT in real time ([FMDT](#fmdt)); `false` while a driver is being written: its capture can be tried first, the FMDT feed comes after |
| `codecs` | the segments it can write: `none` (`seg_*.bin`), `zstd`, `lz4` (`seg_*.binz`); `none` always. Which ones this machine can write now (a library may be missing) is said by `check` |
| `needs` | optional: the programs that must be on the `PATH` |
| `[frame]` | `size`: where the frame size comes from: `settings` (width and height settings), `camera` (fixed by the camera or its own file), `input` (the videos of the demo); `min`, `max`: `[width, height]` |
| `[[rates]]` | at least one: `pixel_format`, `width`, `height`, `fps`, `gb_per_hour`: the raw data per hour, for the disk plan before a night. `gb_per_hour` must be `width × height × bytes per pixel × fps × 3600 / 10⁹` (checked) |
| `[[settings]]` | the settings the driver takes, one table each (below); `pixel_format` always |
| `[[checks]]` | the pre-flight checks the driver runs (below) |

A **setting** is what the Camera tab shows as one field, without knowing the camera:

| Key | Holds |
|---|---|
| `name` | the key in the settings file: lower case, digits, `_` |
| `label`, `help` | the field and its explanation |
| `type` | `int`, `float`, `enum`, `bool`, `string` |
| `default` | the value when the settings file does not give it |
| `unit` | optional: `us`, `dB`, `frames/s`, `px`... |
| `min`, `max` | optional, numbers |
| `choices` | `enum` only: the values |
| `pattern` | optional, `string` only: a regular expression the whole value must match |
| `applies` | `camera`: `configure` sets it in the camera (exposure, gain); `start`: read when frames start (size, rate, format) |

A **check** is a line of the pre-flight list of the Start tab: `name`, `level` (`error` or `warn`: what a failure
means) and `what` (what it checks, shown before it runs). The driver runs them with `check`.

### The settings file

A flat TOML table, one key per setting of the manifest, written by Campaign from the Camera tab:

```toml
pixel_format = "Mono8"
width = 1280
height = 720
fps = 30.0
exposure_us = 40000
```

A setting not given takes its default. A name the manifest does not declare, a wrong type, a value out of range or
not in `choices` is refused (exit status 1) before the camera is touched. The settings file replaces the `.pfs` and
`CAM_OPTS` of today: a driver that has a file format of its own (the `.pfs` of pylon) can declare a `string` setting
that names it.

## Commands

```text
<binary> probe     [--search DIR]...
<binary> check     [--camera ID] [--settings FILE] [--search DIR]...
<binary> configure [--camera ID] [--settings FILE]
<binary> preview   [--camera ID] [--settings FILE] --out DIR [--duration-min M] [options]
<binary> acquire   [--camera ID] [--settings FILE] --out DIR [--until UTC | --duration-min M] [options]
```

`--camera` is an id that `probe` gave; without it, the first camera `probe` would give. `--search` is for drivers
that must be told where to look (the demo driver: the folders of its playlists); others ignore it.

| Exit status | Means |
|---:|---|
| 0 | done: for `acquire` and `preview`, the end time came, the input ended (a demo playlist without loop), or SIGTERM / SIGINT |
| 1 | refused: usage error, a setting refused, no such camera, a program missing, a failed check. **Nothing is written** in `--out` (it is not even created when the camera could not be opened) |
| 2 | failed while recording: the frames written so far are good, the night did not go to its end (the frame size changed after the camera came back, for instance) |

A lost camera is not a failure: the driver says it in the log and opens it again every `--retry-s` seconds until the
end time, as `basler_meteor_night` does today.

### probe

The cameras the driver sees now, on stdout, in JSON:

```json
{"contract": 1, "driver": "v4l2", "cameras": [
  {"id": "/dev/video0", "model": "HD Pro Webcam C920", "serial": "A1B2C3D4", "simulated": false,
   "pixel_formats": ["Mono8"]}]}
```

`id`, `model`, `serial` and `simulated` are always there; `width`, `height`, `pixel_formats`, `detail` and
`problem` (why it cannot be used now, for instance no access to the device) when the driver knows them. `probe`
opens no camera that another program could be using.

### check

The checks of the manifest, run now, in JSON. Each result has the shape of the pre-flight list of Campaign:
`{"name": ..., "level": "ok" | "warn" | "error", "detail": ...}`. Exit status 1 when one is at `error`. `codecs`: the
codecs of the manifest this machine can write now, the choices Campaign offers for the compression of the segments.

```json
{"contract": 1, "driver": "demo", "codecs": ["none", "zstd"], "checks": [
  {"name": "ffmpeg", "level": "ok", "detail": "/usr/bin/ffmpeg"},
  {"name": "playlist", "level": "error", "detail": "c.mkv is 48x24, the first video is 32x24: ..."}]}
```

The checks of the machine (clock, GPS, disks, other programs holding the camera) stay in Campaign: they do not depend
on the camera.

### configure

Applies the settings of `applies = "camera"` to the camera and **changes nothing else**: no frame is read, no file is
written. Prints what the camera took (read back from it), in JSON. This is `--configure-only` of today; `--save-pfs`
becomes the driver's own business (a `string` setting, or a file it writes where the settings say).

```json
{"contract": 1, "driver": "v4l2", "camera": "/dev/video0",
 "applied": {"auto_exposure": 1, "exposure_time_absolute": 400, "gain": 200}}
```

### preview

Frames for the live view, **not a night**: `acquire` with other defaults, no FMDT, and only the newest segments left on
the disk. Campaign gives a folder in RAM; the live view reads the newest frame of the newest segment, as it does today
(`meteorlink/review/frames.latest_frame`).

| Option | Default | |
|---|---|---|
| `--out DIR` | required | a folder in RAM (`/dev/shm/...`), written as a night folder (below) |
| `--duration-min M` | 10 | a preview never runs for ever |
| `--segment-s S` | 2 | |
| `--keep N` | 2 | segments left on the disk: the newest N (Campaign deletes them today) |
| `--status-s S` | 5 | |
| `--min-free-gb G` | 0.5 | |

### acquire

Records frames into `--out` until the end time, the end of the input, or SIGTERM / SIGINT.

| Option | Default | |
|---|---|---|
| `--out NIGHT` | required | the folder of the night (created when missing): the driver writes in its sub-folders (below) |
| `--until YYYY-mm-ddTHH:MM:SS` | | UTC end time; or `--duration-min M`; neither: until SIGTERM |
| `--segment-s S` | 120 | seconds of frames per segment |
| `--status-s S` | 10 | seconds between two status lines |
| `--min-free-gb G` | 20 | below this free space, stop writing segments (the FMDT feed goes on) |
| `--ram-mb MB` | 1024 | frames waiting for the disk; when it is full a frame is lost (`overflow`) |
| `--retry-s S` | 5 | seconds between two tries to open a lost camera |
| `--compress CODEC` | `none` | `none`: `seg_*.bin`; `zstd` or `lz4`: `seg_*.binz`, lossless ([the format](../segment-format.md)). One of the `codecs` `check` gives: another is refused (exit status 1). Campaign lets the operator choose, as today |
| `--compress-level N` | 1 | zstd level (1: fastest) or lz4 acceleration, 1 to 19 |
| `--fmdt-fifo PATH` | | feed FMDT through this FIFO ([FMDT](#fmdt)); none: no feed (tests, preview) |
| `--fmdt-shift N` | from the format | right shift to 8 bits: `Mono8` 0, `Mono10` 2, `Mono12` 4 (`run_night.sh` uses 2), `Mono16` 8 |
| `--fmdt-black V\|auto` | 0 | black level subtracted before the shift (raw units), or `auto`: the median of the frame, every `--fmdt-black-period` s |
| `--fmdt-backlog N` | 50 | frames waiting for FMDT; older ones are dropped (`dropped`) |

**The files** are those of today, each in its folder of [layout 2](../users/night-layout.md), so that a night is in
order from its first second, even when everything stops in the middle:

| File, in `--out` | What |
|---|---|
| `recording/seg_<UTC>.bin` | frames as the camera gave them, back to back, `frame_bytes` each, no header ([Raw segments](../segment-format.md)); `seg_<UTC>.binz` with `--compress` |
| `recording/seg_<UTC>.csv` | one row per frame, header `Local_UT,Hardware_BlockID,Status,Frame_Index,Camera_Timestamp` |
| `acquisition/session_<UTC>.json` | one per start of `acquire`: the geometry and the settings (below) |
| `acquisition/summary_<UTC>.txt` | the summary block, also printed on stdout at the end |
| `acquisition/acquisition.log` | written by the launcher, not the driver: its stdout and stderr ([the log](#acquire)) |
| `config/camera_config.<ext>` | the settings as given (`.toml`, or the camera's own format: `.pfs`) |
| `config/camera_config_applied.<ext>` | the settings as the camera took them |
| `fmdt/live/fmdt_index.csv` | with `--fmdt-fifo`: one row per frame sent to FMDT; a header line at every start of `acquire` |
| `time/clock_sync.csv` | optional: pairs of the camera clock and the host clock (`basler_meteor_night` writes it) |

The driver creates the folders it writes in; the rest of the night (`night.json`, `README.md`, `time/` of the GPS and
chrony, `fmdt/live/<run>/` of FMDT, `ground_truth/`) is Campaign's. The readers of MeteorLink read one folder today
(layout 1): they must learn layout 2 before Campaign uses the drivers (see [What Campaign will change](#what-campaign-will-change)).

`<UTC>` is `YYYYmmdd_HHMMSS.uuuuuu`, the time of the first frame of the segment (of the start, for the session file).
A file is written to a hidden temporary name and renamed when it is a state file (session, summary); segments grow
in place, as the readers expect.

**The `.csv` columns:**

| Column | Holds |
|---|---|
| `Local_UT` | UTC time of the frame on the host clock (disciplined by chrony and the GPS), `YYYYmmdd_HHMMSS.uuuuuu`: the time every reader uses |
| `Hardware_BlockID` | the frame counter of the camera: a jump is a frame the camera lost (`gaps`). A camera without counter: the index of the frame |
| `Status` | `OK` |
| `Frame_Index` | the index of the frame since the start of `acquire`, 0, 1, 2... (also when a frame was lost on the host side) |
| `Camera_Timestamp` | the camera's own clock, in ticks of `timestamp_tick_frequency`. A camera without clock: the host monotonic clock in ns |

**`session_<UTC>.json`**: the readers need `width`, `height`, `pixel_format`, `frame_bytes`,
`resulting_frame_rate` (numbers or strings that read as numbers). The contract adds, for every driver:

| Key | Holds |
|---|---|
| `start_utc` | ISO time of the start |
| `driver`, `driver_contract` | the name of the driver, `1` |
| `camera_id`, `camera_model`, `camera_serial` | as `probe` gives them; an id that is a path outside the night (a playlist of the demo) is written as its file name |
| `simulated` | from the manifest: a demo night says it here, where the Catalog will read it |
| `config`, `settings` | the settings file as given, relative to the night (`config/camera_config.toml`); the settings in use (as `camera_config_applied`) |
| `frame_rate`, `resulting_frame_rate` | asked, and given by the camera |
| `timestamp_tick_frequency`, `timestamp_source` | what `Camera_Timestamp` counts: `camera`, `kernel-monotonic`, `host-monotonic`, `simulated` |
| `segment_s`, `compression`, `compression_level` | |
| `fmdt_feed`, `fmdt_shift`, `fmdt_black` | the FMDT feed: on or not, and its conversion to 8 bits |
| `ram_pool_frames` | |

A driver may add keys of its own (`basler_meteor_night` writes exposure, gain, gamma).

**The log.** The driver writes its log on **stderr**; whoever starts it appends stdout and stderr to
`<out>/acquisition/acquisition.log`, as `run_night.sh` does today (in the folder of the night). Campaign parses two kinds of lines
(`meteorlink/campaign/acqlog.py`):

```text
[2026-12-13T21:30:15Z] (II) camera HD Pro Webcam C920 SN A1B2C3D4 opened
[2026-12-13T21:30:15Z] (II) camera settings: HD Pro Webcam C920 SN A1B2C3D4 | 1280x720 Mono8 | ...
[2026-12-13T21:30:25Z] grabbed=250 gaps=0 err=0 overflow=0 | disk: written=250 (25.0 fps) free=812.4GB pool_free=1137/1137 | fmdt: on sent=250 dropped=0 queue=0 black=3(auto)
[2026-12-13T21:31:02Z] (EE) camera error: ffmpeg ended (exit 1) -> retry in 5 s
```

- A **message**: `[UTC] (II|WW|EE) text`. The line `(II) camera settings: ...` is shown in Monitor as the settings of
  the camera; the `(EE)` lines of the last 10 minutes are listed as recent errors.
- A **status line**, every `--status-s` seconds while frames come: `grabbed` frames received, `gaps` frames the camera
  lost (from `Hardware_BlockID`), `err` frames received broken, `overflow` frames lost because the RAM queue was full,
  `written` frames written, the write rate, `DISABLED ` when segments are no longer written, `free` GB on the disk of
  `--out`, `pool_free/pool` free places in the RAM queue; with an FMDT feed, `fmdt: on|OFF sent dropped queue
  black[(auto)] [noise]`. Counters count from the start of `acquire`. No status line for 3 periods: Campaign says the
  camera is lost.
- Anything else (the summary block, messages of a library) is shown as it is.

**Signals:**

| Signal | The driver |
|---|---|
| SIGTERM, SIGINT | stops reading frames, writes what waits in RAM, closes the segment and its `.csv`, closes the FIFO (FMDT sees the end of its input and writes its tracks), writes the summary, exits 0, within a few seconds |
| SIGUSR1 | closes the FIFO only: FMDT ends cleanly; the driver waits 1.5 s, then for a new reader. The recording goes on. Not needed when `fmdt = false` |

**Time.** `Local_UT` is the host clock when the frame reached the driver: the latency of the camera and of its
transport is in it, the same for every frame. A camera with its own clock gives `Camera_Timestamp` and, if it can,
`clock_sync.csv` (pairs of its clock and the host clock), from which a finer UTC is computed later. The clock and the
GPS are checked by Campaign, never by the driver.

**What a driver never does:** write outside `--out` (and the FIFO it is given), start FMDT, check the clock, the GPS or
the disks of the machine, use the network.

## FMDT

Today `basler_meteor_night` feeds FMDT itself, in real time, while it records: each frame goes both to the disk and,
converted to 8 bits, into a FIFO that `fmdt-detect --vid-in-dec RAW-STREAM --vid-in-path <fifo>` reads.
`run_night.sh` creates the FIFO, starts FMDT, and starts it again when it ends while the acquisition runs. The contract
keeps this, because it costs nothing more than the frames already in memory and never slows the recording:

- **A driver feeds FMDT** (`fmdt = true`): detection during the night is what MeteorLink is for. The shared library of
  the Python drivers does it, and so does `basler_meteor_night`. A driver being written may say `fmdt = false`, so that
  its capture can be tried before its FMDT feed exists: it refuses `--fmdt-fifo`, and Campaign records with it without
  detection during the night (FMDT can still run on the recorded segments afterwards). It is a step, not a kind of
  driver to keep.
- **Who does what.** The launcher (today `run_night.sh`, later Campaign) creates the FIFO, gives it with
  `--fmdt-fifo`, starts FMDT and restarts it. The driver only writes into the FIFO.
- **The stream** (RAW-STREAM of FMDT): a header of 16 bytes, `FMDTRAW1` then width and height as 32-bit little endian
  integers, then `width × height` bytes per frame, 8-bit gray: `max(0, raw − black) >> shift`.
- **Never slows the recording.** The driver opens the FIFO without blocking: no reader, no feed (`fmdt: OFF`, the
  frames count as offline). When FMDT is slower than the camera, the oldest waiting frames are dropped beyond
  `--fmdt-backlog` (`dropped`). When FMDT dies, the driver waits for a new reader and writes a new header.
- **The mapping.** Each frame sent is a row of `fmdt/live/fmdt_index.csv`:
  `FMDT_Session,FMDT_Frame,Frame_Index,Hardware_BlockID,Local_UT,Camera_Timestamp,FMDT_Black`. `FMDT_Session` counts the
  readers (a restart is a new session, its frames start at 0 again); the Replay places the tracks of FMDT on the frames
  of the night with it.
- **Restart with new settings**: SIGUSR1 (above). Campaign writes the new values for the launcher, then signals the
  driver.

Only the conversion to 8 bits depends on the format; the black level `auto` (median of the frame, smoothed) and the
noise margin of `basler_meteor_night` (`--fmdt-black-sigma`, `--fmdt-black-noise-free`) depend on nothing else. The
Python library implements the median only, on `Mono8`.

## Generic or camera-specific

| Generic: in Campaign or in the shared library | Camera-specific: in the driver |
|---|---|
| The night folder, its layout, its manifest (`night.json`) | Finding the cameras (`probe`): USB ids, pylon, `/dev/video*` |
| Clock, GPS, disks, pre-flight of the machine | The pre-flight of the camera: its program, its device, its access rights |
| Start, stop, end time, tmux or systemd scope | Opening the camera, applying settings, reading back what it took |
| FMDT: the FIFO, starting and restarting it, presets | Converting a frame to 8 bits (only the format matters) |
| The format of the segments, `.csv`, `session_*.json`, status lines, summary | The frame counter and the clock of the camera |
| The Camera tab, built from the manifest | The camera's own files (`.pfs`) |
| The live view, black level, compression estimate (from the segments) | Reconnection after the camera was lost |
| Replay, Catalog, readers | |

## Event cameras

An event camera (Prophesee, for instance) gives no frames: it gives a stream of events (x, y, time, polarity), each
pixel on its own, at rates that change with the scene. Nothing of `seg_*.bin`, `frame_bytes` or the RAW-STREAM of FMDT
fits it. Contract 1 is for **frames** (`kind = "frames"`); an event camera will need another kind, another recording
format (`recording/` of [the night layout](../users/night-layout.md) and `sensor.kind = "event"` of `night.json` are
already named for it), and its own detection. It will be a contract 2 when samples or a specification are at hand.

## The drivers of this repository

| Driver | Written in | Built | Started by Campaign today |
|---|---|---|---|
| `basler` | Python (`meteorlink-basler`) around a C++ program (`basler_meteor_night`: pylon is a C++ SDK, and 25 frames/s of 1920 x 1200 in 12 bits is 86 MB/s to write without a loss) | on the machine, by the installer (step `basler-build`: `make -C drivers/basler basler_meteor_night`), again after a change of its sources; `deploy.sh` never sends a program built elsewhere and warns when it is missing or older than its sources | yes, the old way: `run_night.sh` of `drivers/basler` (`campaign.py --acq-dir`), not `meteorlink-basler` |
| `demo` | Python (ffmpeg decodes the videos) | nothing to build | no |
| `v4l2` | Python (ffmpeg, or the kernel through `ioctl` and `mmap`) | nothing to build | no |

A driver is one executable, the `binary` of its manifest: Campaign will start each one the same way
(`<binary> acquire --out NIGHT ...`), whatever its language. `run_night.sh` is not part of the contract: it is the
night of the Geminids 2026 (acquisition, FMDT loop, GPS log), which Campaign starts until it does that work itself for
any driver ([What Campaign will change](#what-campaign-will-change)).

### The demo driver

`drivers/demo/meteorlink-demo`: a **camera that plays videos**. Its "cameras" are playlists, TOML files that list
videos of one size; each frame is decoded by ffmpeg to 8-bit gray, paced at the frame rate, and written exactly as a
real camera's. A whole demo night runs without any camera, on Linux or macOS.

```toml
# drivers/demo/playlists/meteors.toml (probe looks in drivers/demo/playlists/ or in $METEORLINK_DEMO_DIR)
model = "Demo camera"
fps = 25           # 0: the rate of the first video
loop = true        # after the last video, start again; false: the acquisition ends with the playlist
realtime = true    # paced at fps; false: as fast as ffmpeg decodes (tests)

[[video]]
path = "videos/meteor_1.avi"   # relative to the playlist; any format ffmpeg reads
[[video]]
path = "videos/meteor_2.avi"
repeat = 2
```

`drivers/demo/example-playlist.toml` is a commented example. Settings: `pixel_format` (`Mono8`), `fps` (0: from the
playlist), `gain_db` (a digital gain, values clipped at 255). The frame size is the size of the videos.

- `Camera_Timestamp` is a simulated clock (frame k at k / fps, in ns), `Hardware_BlockID` the index of the frame:
  never a gap.
- Each video that starts is a line of the log: `(II) demo: frame 1250 is frame 0 of video 2/3 meteor_2.avi`, so that a
  frame of the night can be traced to its video.
- `simulated = true`: a night of the demo driver says it in `session_*.json` and in `probe`.

**What it replaces.** Today a demo night goes through the Pylon camera emulator: `campaign/demo.py` extracts every
frame of the demo videos to PNG (`FramePrep`), writes a `.pfs` for the emulator, and `run_night.sh` runs
`basler_meteor_night` with `PYLON_CAMEMU=1 --serial 0815-0000` (`simulate_camera.sh` of basleracq did the same by
hand, `replay_video.sh` fed FMDT only; both are gone). The demo driver replaces all of this: no pylon, no PNG folder, no `.pfs`,
the videos read as they are. With it, the **demo mode of Campaign can go**: the demo becomes one camera of the list,
and Campaign drives it exactly as a real one (configure, preview, acquire, FMDT, Replay). What `demo.py` does besides
acquiring, the offline FMDT markers of the demo videos (`Analyzer`) and their own ground truth (`demo_videos.json`),
goes with it, on purpose: nothing is kept that only a demo does. A demo night is recorded, then replayed and labelled
as any night.

### The V4L2 driver

`drivers/v4l2/meteorlink-v4l2`: **any camera Linux sees as `/dev/videoN`** (UVC webcams and others, such as the camera
of a mini-PC). Two **readers**, chosen by the setting `reader`, so that Campaign passes the choice like any other
setting:

| | `reader = "ffmpeg"` (default) | `reader = "direct"` |
|---|---|---|
| How | ffmpeg reads the device and writes 8-bit gray on a pipe (`-f v4l2 ... -f rawvideo -pix_fmt gray`) | the driver reads the device itself: the V4L2 system calls (`ioctl`, buffers mapped with `mmap`), Python standard library |
| Formats of the device | all: YUYV, MJPEG, NV12, gray... | uncompressed only: GREY, YUYV, UYVY, NV12 (the gray is their luma, no conversion) |
| Frames lost by the device | not seen: `gaps` stays 0 | counted: `Hardware_BlockID` is the sequence number of the device |
| Time of a frame | when the driver read it; `Camera_Timestamp`: host monotonic clock | when the kernel took it (`Local_UT` corrected for the delay of the pipe); `timestamp_source = "kernel-monotonic"` |
| Needs | ffmpeg 5.1 or newer (`-fps_mode`), ffprobe | 64-bit Linux, nothing else |
| For | a first try, a webcam that gives MJPEG only | observing: every frame accounted for |

- **probe** reads `/sys/class/video4linux`: one camera per device (the node of index 0; index 1 is its metadata),
  with its name and the serial of its USB device.
- **Settings**: `reader`, `input_format` (what the device sends: `auto`, `yuyv422`, `mjpeg`, `gray`...), `width`,
  `height`, `fps` (0: what the device gives by itself), `exposure_us` (0: left as the camera has it, often
  automatic; else manual exposure), `gain` (-1: left), `controls` (any other V4L2 control, `name=value,...`).
- **configure** sets the controls with `v4l2-ctl` (package `v4l-utils`): automatic exposure off, then exposure, gain
  and the others, each checked against the range the device gives; then reads them back. With no control asked,
  `v4l2-ctl` is not needed. `acquire` sets them too, every time the camera is opened.
- **Lost camera**: when ffmpeg ends or the device is gone (the webcam was unplugged), the driver opens it again every
  `--retry-s` seconds; the sequence of the device starts again, which is not counted as a gap.
- **On macOS, a trial only**: a camera id `avfoundation:N` reads the AVFoundation device N with `reader = "ffmpeg"`
  (`probe` lists them, through `ffmpeg -list_devices`). No control can be set.

The direct reader is tested on a fake kernel only (`dev/test_drivers.py`): the numbers of the ioctls and the layouts
of the structures are those of `linux/videodev2.h` on 64 bits, but no real webcam has been read yet.

### The Basler driver

`drivers/basler/`: **Basler monochrome cameras** (ace USB 3) through the pylon SDK. It was the repository
*basleracq*; it moved here with its history (`git subtree`). `basler_meteor_night` still does the acquisition, as
during the Geminids 2026; `meteorlink-basler` turns the commands of the contract into its options and stays its parent
(it passes on SIGTERM, SIGINT, SIGUSR1, prunes the segments of a preview, and writes `config/camera_config.toml` once
the camera is open).

| Contract | `basler_meteor_night` |
|---|---|
| `probe` | no pylon call: the USB devices of vendor `2676` in `/sys/bus/usb/devices` (model, serial, speed); the USB serial is the serial number pylon gives |
| `check` | the program built, the camera on USB (on USB 3), `usbfs_memory_mb`, the `.pfs` file |
| `configure --settings F` | `--configure-only --serial SN --config <pfs> --gain --gamma --fps --pixel-format [--exposure-us]`; prints its line `(II) camera settings:` |
| `preview --out DIR` | `--night-dir DIR --segment-s 2 --duration-min M ...` |
| `acquire --out NIGHT ...` | `--night-dir NIGHT --segment-s --until/--duration-min --fmdt-fifo --fmdt-shift --fmdt-black --compress --compress-level` |
| `--camera ID` | `--serial ID`; `emulator`: the pylon camera emulator (`PYLON_CAMEMU=1`, serial `0815-0000`, Mono8, no `.pfs`), for trying the driver without a camera |
| settings | `pfs` (relative to `drivers/basler/`), `pixel_format` (`Mono12p`, `Mono8`, `Mono12`, `Mono16`), `fps`, `exposure_us` (0: from the `.pfs`), `gain` (dB or `max`), `gamma`, `black_level` (-1: from the `.pfs`) |
| `codecs` | `none`, and `zstd`, `lz4` when built in (`--help` says `Codecs built in:`) |

`--night-dir` is the one change of `basler_meteor_night` itself: the files go into the folders of layout 2, and
`session_*.json` gains the keys of the contract (`driver`, `simulated` for the emulator, `timestamp_source = "camera"`,
`fmdt_feed`). Without it the program writes as before, in `--out-dir`, for `run_night.sh`. The black level that
Campaign writes today in a copy of the `.pfs` (`with_black_level`) is now a setting the driver applies the same way.
The program was compiled on macOS against the pylon framework; it has not run with a camera since this change.

## Writing a driver

1. Make a folder `drivers/<name>/` with its `driver.toml`: start from `drivers/v4l2/driver.toml`.
2. Write the program. In Python, `drivers/common/mldriver.py` does the generic part; the driver gives a `Driver`
   (`probe`, `check`, `configure`, `camera`) and a `Camera` (`open` gives the frame size, format and rate; `read`
   gives one frame). `drivers/demo/meteorlink-demo` is the smallest example. A camera that comes with its own
   recording program keeps it, as `drivers/basler/meteorlink-basler` does (`Driver.acquire`, `Driver.codecs`). In
   another language, follow this page; the files are those of `basler_meteor_night --night-dir`.
3. It may say `fmdt = false` at first: its capture is tried on its own, the FMDT feed comes next.
4. Test it as Campaign will run it: `dev/test_drivers.py` shows how, with fake programs where the camera would be.
5. Add it to [Cameras and dependencies](../users/cameras.md).

The library checks a manifest (`mldriver.check_manifest`) and a settings file (`mldriver.read_settings`) the way a
driver in any language should.

## What Campaign will change

Wiring Campaign to the drivers is the next step. Today Campaign only finds `run_night.sh` and `basler_meteor_night`
in `drivers/basler` (`campaign.py --acq-dir`), built there by the installer. Where Campaign calls the Basler
acquisition today, and what it will call:

| Today | Where | Will be |
|---|---|---|
| `CFG["acq_dir"]`, the folder of `run_night.sh` (`campaign.py --acq-dir`, default `drivers/basler`) | `campaign.py`, `core.py`, everywhere | the chosen driver: its manifest, read from `drivers/*/driver.toml` |
| `lsusb` and `2676:ba02` (`check_camera_usb`, `NO_CAMERA`) | `checks.py`, `camera.py`, `status.py` | `<driver> check`; the "camera on USB" alert from `probe` |
| `basler_meteor_night --configure-only ...`, `.pfs` lists, black level written in a `.pfs` copy | `camera.py` | `<driver> configure --settings <file>`; the `.pfs` and the black level become settings of the Basler driver |
| `basler_meteor_night --out-dir <RAM> --segment-s 2 ...`, `_prune_preview` | `camera.py` | `<driver> preview --out <RAM folder> --duration-min M` (the driver keeps the 2 newest segments) |
| `run_night.sh` in tmux, with `OUT`, `CAM_PFS`, `CAM_OPTS`, `PIXEL_FORMAT`... | `launch.py`, `runnight.py` | Campaign runs `<driver> acquire --out <night> --settings <file> --until ... --fmdt-fifo ...` itself, in its systemd scope; the generic part of `run_night.sh` (chrony at start and end, GPS log, FIFO, FMDT loop, the external disk check) moves into Campaign |
| `run_night_defaults()` read from `run_night.sh`, `acq_codecs()` and `help_options()` from `--help` | `runnight.py`, `options.py` | the manifest: settings with their defaults and ranges, `codecs`; the free "extra arguments" of the acquisition go |
| the processes found by name (`basler_meteor_night`, `--configure-only`, the preview folder) | `procs.py`, `night.py` | the pids Campaign started, kept in its state; the night is running while its driver process is |
| SIGUSR1 to the pid in `ACQ_PIDFILE` | `fmdt.py` | SIGUSR1 to the driver Campaign started |
| `GB_PER_HOUR`, `RAW_FORMATS` (Basler at 1920 × 1200) | `core.py`, `checks.py` | `rates` and `pixel_formats` of the manifest; the rate of a running night from `session_*.json` as today |
| Camera tab: fields of the Basler (exposure, gain, gamma, fps, format, `.pfs`) | `static/` | fields built from `[[settings]]` |
| Demo mode: `demo.py`, `demomode.py`, `DEMO`, `DEMO_PRESET`, the emulator (`emulator_params`, `EMULATOR_PFS`, `PYLON_CAMEMU`), `/api/demo/*`, `DASHBOARD_DEMO` | `demo.py`, `demomode.py`, `launch.py`, `camera.py`, `web.py`, `static/` | removed, with the ground truth of the demo videos (`demo_videos.json`): the demo is a camera of the demo driver. Its nights are marked `simulated`; the clock and GPS checks are warnings for a simulated camera |
| FMDT presets per Basler model (`CAMPAIGN_PRESET`, `DEMO_PRESET`) | `fmdt.py` | a preset per camera model (from `probe`), chosen in the Start tab |
| Compression of the segments: the choice of the Start form and of the preview, from `acq_codecs()` | `launch.py`, `camera.py`, `static/` | the same choice (none, zstd, lz4), its options from the `codecs` of `check`; passed as `--compress` |
| One folder per night read for everything: segments and `session_*.json` side by side, `acquisition.log`, `fmdt_index.csv` at its root | `review/frames.py`, `review/replay.py`, `review/formats/segments.py`, `campaign/live.py`, `campaign/status.py`, `campaign/fmdt.py` | the folders of layout 2: `recording/`, `acquisition/`, `config/`, `fmdt/live/` (with the migration of the older nights, `night.py migrate`) |

## Open questions

- **A driver in another language** must re-implement the generic part (segments, status lines, FMDT feed). If there
  are many, a small C library next to `drivers/basler/segz.hpp` would be the shared part.
- **Controls without v4l2-ctl.** The direct reader could set the V4L2 controls itself (`VIDIOC_QUERYCTRL`,
  `VIDIOC_S_CTRL`), so that a webcam needs nothing installed at all.
