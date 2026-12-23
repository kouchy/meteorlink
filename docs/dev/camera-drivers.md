# Camera drivers

A **camera driver** puts a camera behind one door. It is a separate program that follows the contract of this
page; Campaign runs it, reads what it writes, and knows nothing else of the camera. A new camera is a new driver: a
folder with a manifest and a program, in any language.

This page is **contract 1**. Three drivers follow it: [`basler`](#the-basler-driver) (Basler cameras through pylon),
[`v4l2`](#the-v4l2-driver) (USB webcams on Linux) and [`demo`](#the-demo-driver) (videos played as a camera, for a
night without hardware). Campaign drives all of them the same way.

| You want to | Read |
|---|---|
| write a driver for another camera | [Writing a driver](#writing-a-driver), then [the manifest](#the-manifest) and [the commands](#commands) |
| know what a driver must write | [acquire](#acquire) and [FMDT](#fmdt) |
| know what happens around the driver during a night | [How Campaign runs a night](#how-campaign-runs-a-night) |

**Where the contract comes from.** MeteorLink Campaign was first written around one camera: a Basler acquired by
`basler_meteor_night` and started by a shell script, `run_night.sh`. The contract was written from what Campaign
expected of that program, so that the Basler acquisition became a driver without changing a byte of what a night
holds. Some names on this page (`run_night`, `acq`) come from there.

## What Campaign asks of a driver

| Campaign does | With | Where |
|---|---|---|
| List the cameras (Start, Viewer) | `<driver> probe` of every driver of `drivers/` (at most 20 s, its answer kept 10 s); a camera is `driver:id` | `campaign/drivers.py` |
| Check the camera before a night | `<driver> check --camera ID --settings F` (at most 60 s): its checks become lines of the pre-flight checks | `campaign/drivers.py`, `campaign/checks.py` |
| Apply the camera settings, without recording | `<driver> configure --camera ID --settings F [--reset] [--save FILE]` (at most 120 s) | `campaign/camera.py` |
| Show the camera before a night (live view) | `<driver> preview --out <RAM folder> --duration-min M`; Campaign reads the newest frame | `campaign/camera.py`, `campaign/live.py` |
| Record a night | the night runner runs `<driver> acquire --out <night>/<camera> --settings F --fmdt-fifo ...`, without an end: it stops the driver (SIGTERM) at the end of the night, which Monitor may move | `campaign/nightrun.py` |
| Follow the night | the pids of `run.json` (the night runner); the status lines of `acquisition.log`; `session_*.json`; `summary_*.txt` | `campaign/procs.py`, `campaign/night.py`, `campaign/acqlog.py`, `campaign/status.py` |
| Stop the night | `stop.json` and SIGTERM to the night runner, which passes SIGTERM to the driver | `campaign/nightctl.py`, `campaign/nightrun.py` |
| Restart FMDT with new settings | SIGUSR1 to the night runner, which sends SIGUSR1 to the driver: it closes the FIFO, FMDT ends, the runner starts it again | `campaign/fmdt.py`, `campaign/nightrun.py` |
| Know the settings, codecs, rates | the manifest (`driver.toml`), read by `drivers/common/mldriver.py` | `campaign/drivers.py` |
| Know that the camera stays there | `probe` again during the night: an error when the camera is no longer seen | `campaign/checks.py`, `campaign/status.py` |

What the folder of a camera holds is generic: [raw segments](../segment-format.md), their `.csv`, `session_*.json`,
`acquisition.log`. The readers of MeteorLink (Replay, Catalog, `meteorlink.recording.formats`) never ask which camera
wrote them.

**`--out` is the folder of one camera.** In a night of [layout 3](../users/night-layout.md) it is
`<night>/<camera name>/`: Campaign makes the night, names the folder after the camera and writes `night.json`; the
driver only fills the folder it is given (`recording/`, `acquisition/`, `config/`, `fmdt/live/`) and never looks
above it. This page calls that folder `--out`, or "the folder of the camera".

## The contract in one picture

![The contract of a camera driver: Campaign calls probe, check, configure and preview; the night runner calls acquire; the driver writes the folder of the camera, its log and the 8-bit frames for FMDT](../assets/diagrams/driver-contract.svg){ width="100%" }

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
disk from it. Every key is required unless said otherwise; `mldriver.check_manifest` is the check, and a driver
whose manifest fails it is never run (Start shows its error).

| Key | Holds |
|---|---|
| `contract` | `1` |
| `name` | short name: a lower case letter, then lower case letters, digits, `-` or `_` (`demo`, `v4l2`, `basler`) |
| `label`, `description` | what the operator reads |
| `binary` | the program, relative to the folder of the manifest |
| `platforms` | the `sys.platform` values it runs on: `linux`, `darwin`, `win32` |
| `kind` | `frames`: a stream of frames. Contract 1 defines nothing else ([event cameras](#event-cameras)) |
| `simulated` | `true` when the frames are not observations (the demo): Campaign says so, and relaxes for such a camera what only matters for observations (clock, GPS). The default of each camera of `probe`, which may say otherwise for one camera (the pylon emulator of the Basler driver) |
| `pixel_formats` | the formats it can write (PFNC names: `Mono8`, `Mono12p`, `Mono12`, `Mono16`...) |
| `fmdt` | `true` when it feeds FMDT in real time ([FMDT](#fmdt)); `false` while a driver is being written: its capture can be tried first, the FMDT feed comes after |
| `codecs` | the segments it can write: `none` (`seg_*.bin`), `zstd`, `lz4` (`seg_*.binz`); `none` always. Which ones this machine can write now (a library may be missing) is said by `check`: those are the choices of Start, where zstd is the default when it is among them |
| `needs` | optional: the programs that must be on the `PATH` |
| `[frame]` | `size`: where the frame size comes from: `settings` (width and height settings), `camera` (fixed by the camera or its own file), `input` (the videos of the demo); `min`, `max`: `[width, height]` |
| `[[rates]]` | at least one: `pixel_format`, `width`, `height`, `fps`, `gb_per_hour`: the raw data per hour, for the disk plan before a night. `gb_per_hour` must be `width × height × bytes per pixel × fps × 3600 / 10⁹`, within 1 % (checked) |
| `[[settings]]` | the settings the driver takes, one table each (below); `pixel_format` always |
| `[[checks]]` | optional: the pre-flight checks the driver runs (below) |
| `save_file` | optional: the name of a `string` setting that has `files`: `configure --save FILE` writes such a file ([configure](#configure)) |
| `reset` | optional, `true`: `configure --reset` puts the controls of the camera back to their defaults first ([configure](#configure)); Campaign's ↺ Reset uses it |
| `dedicated_core` | optional, `true`: the program knows how to use a core of its own. When the night has one, `METEORLINK_DEDICATED_CPUS` holds its processors (`3`, or `3,7`): the thread that takes the frames moves there by itself, before its library creates threads; every other thread stays on the processors the program was started on. Without the variable: nothing to do |
| `ram_mb` | optional: the frame pool of a night when `--ram-mb` is not given, in MB (Basler: 4096; the drivers of `mldriver.py` take it, else 1024). Campaign shows it as the default of **RAM frame pool** |

A **setting** is what the Camera tab shows as one field, without knowing the camera:

| Key | Holds |
|---|---|
| `name` | the key in the settings file: a lower case letter, then lower case letters, digits, `_` or `-` |
| `label`, `help` | the field and its explanation (both required) |
| `type` | `int`, `float`, `enum`, `bool`, `string` |
| `default` | the value when the settings file does not give it (required, and checked as any value) |
| `unit` | optional: `us`, `dB`, `frames/s`, `px`... |
| `min`, `max` | optional, numbers |
| `choices` | `enum` only, required: the values |
| `pattern` | optional, `string` only: a regular expression the whole value must match |
| `files` | optional, `string` only: the value names a file (relative: to the folder of the driver); a list of name patterns, relative to the folder of the driver, `["configs/*.pfs"]`. Campaign offers those files of the driver's folder and those saved from its page (`save_file`) |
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
not in `choices` is refused (exit status 1) before the camera is touched. A driver that has a file format of its own (the `.pfs` of pylon) declares a `string` setting that names such a
file.

## Commands

```text
<binary> probe     [--search DIR]...
<binary> check     [--camera ID] [--settings FILE] [--search DIR]...
<binary> configure [--camera ID] [--settings FILE] [--reset] [--save FILE]
<binary> preview   [--camera ID] [--settings FILE] --out DIR [--duration-min M] [options]
<binary> acquire   [--camera ID] [--settings FILE] --out DIR [--until UTC | --duration-min M] [options]
```

`--camera` is an id that `probe` gave. Campaign always gives it; without it a driver takes the first camera it
sees (the demo driver, whose cameras are playlists, asks for it). `--search` is for drivers
that must be told where to look (the demo driver: the folders of its playlists); others ignore it.

| Exit status | Means |
|---:|---|
| 0 | done: for `acquire` and `preview`, the end time came, the input ended (a demo playlist without loop), or SIGTERM / SIGINT |
| 1 | refused: usage error, a setting refused, no such camera, a program missing, a failed check. **No frame is written** in `--out` (empty folders may be: `basler_meteor_night` creates `recording/` before it opens the camera) |
| 2 | failed while recording: the frames written so far are good, the night did not go to its end (the frame size changed after the camera came back, for instance) |

A lost camera is not a failure: the driver says it in the log and opens it again every `--retry-s` seconds until the
end time.

### probe

The cameras the driver sees now, on stdout, in JSON:

```json
{"contract": 1, "driver": "v4l2", "cameras": [
  {"id": "/dev/v4l/by-id/usb-046d_HD_Pro_Webcam_C920_A1B2C3D4-video-index0", "model": "HD Pro Webcam C920",
   "serial": "A1B2C3D4", "simulated": false, "pixel_formats": ["Mono8"], "detail": "video0, serial A1B2C3D4"}]}
```

The id must not change when the camera is plugged again or the machine restarts: a night resumed after a restart
opens it by its id (a serial number, a link of `/dev/v4l/by-id`, a playlist and the name of a camera in it).
`id`, `model`, `serial` and `simulated` are always there; `name` (a name the camera carries itself: the
user-defined name of a Basler camera, the name of a demo camera in its playlist; the operator may give it another in
Campaign), `width`, `height`, `fps` (the size and rate of its frames when no setting sets them: the videos of a demo
camera; Campaign scales the `[[rates]]` of the manifest to them for the disk plan), `pixel_formats`, `detail` and
`problem` (why it cannot be used now, for instance no access to the device: Start refuses it, even forced) when the
driver knows them; `alert` (`error` or `warn`) when that problem must also be said in the notification center of
Campaign (a Basler camera on USB 2: a hardware fault to fix on the spot, not a setting). Campaign looks at the
drivers again every 5 min outside a night (not while a preview or a configuration runs), and at the driver of the night
during a night. `probe` takes no camera another program is using (the Basler driver opens each camera once, to
read its `limits`, only when none records and when no other program holds it).

`limits` (optional, per camera): what this camera takes of the settings of the manifest, one entry per setting it
narrows. The Camera tab and Start follow it:

| Entry | Means | The field |
|---|---|---|
| `{"off": true, "why": "..."}` | the camera cannot take this setting (no such control) | greyed, its value not sent: the camera keeps its own; `why` in its help |
| `{"min": a, "max": b, "step": s}` | the range of this camera, in the unit of the setting (`step` optional) | bounded; a value typed out of it is brought back into it when the field is left. The default of the manifest (`0`, `-1`: "as the camera has it") stays allowed |
| `{"names": [...]}` | for a free setting naming controls: the names this camera has | its help lists them |
| `"note": "..."` | with a range: what the camera offers, in words (the modes of a webcam) | added to its help |
| `"values": [...]` | with a range: the only values the camera takes (the frame rates of a webcam) | a value typed becomes the nearest one |
| `{"choices": [...]}` | for an `enum`: the choices this camera has | the others are greyed |
| `{"by": {"<setting>": {"<value>": entry, ...}}}` | the entry depends on the value of another setting (the range of the black level of a Basler camera follows its pixel format) | the entry of the value chosen; a value without one: off. The field follows when the other one changes |

A camera without `limits`, or a setting without an entry, is bounded by the manifest only. The driver still refuses
a value the camera cannot take (`configure`, `acquire`: exit status 1).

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
written. Prints what the camera took (read back from it), in JSON. This is `--configure-only` of `basler_meteor_night`.

`configure --reset`, for a driver whose manifest has `reset = true`: first puts every control of the camera back to the
default the camera gives (the V4L2 driver: each control `v4l2-ctl --list-ctrls` lists with a `default`, the automatic
ones first, those they make inactive left as they are), then applies the settings; `"reset"` in the JSON gives the
controls changed, as read back. The ↺ Reset button of Campaign's camera panel empties the fields of the settings that go
into the camera (not a file of settings: the `.pfs` of a Basler camera is kept), then calls `configure`, with
`--reset` when the driver has it.

`configure --save FILE`, for a driver whose manifest has `save_file`: applies the settings in the same way, then writes
what the camera took into `FILE`, a file of the kind the setting `save_file` names (a `.pfs` for the Basler driver,
`--save-pfs` of its program); `"saved"` in the JSON gives its path. Campaign puts it in
`~/.config/meteorlink/drivers/<driver>/` and lists it in that setting from then on.

```json
{"contract": 1, "driver": "v4l2", "camera": "/dev/video0",
 "applied": {"auto_exposure": 1, "exposure_time_absolute": 400, "gain": 200}}
```

### preview

Frames for the live view, **not a night**: `acquire` with other defaults, no [FMDT](https://github.com/alsoc/fmdt), and only the newest segments left on
the disk. Campaign gives a folder in RAM; the live view reads the newest frame of the newest segment
(`meteorlink/recording/frames.latest_frame`). Campaign asks for 10 minutes by default, 30 at most, and runs one
preview per camera.

| Option | Default | |
|---|---|---|
| `--out DIR` | required | a folder in RAM (`/dev/shm/...`), written as a night folder (below) |
| `--duration-min M` | 10 | a preview never runs for ever |
| `--segment-s S` | 2 | |
| `--keep N` | 2 | segments left on the disk: the newest N |
| `--status-s S` | 5 | |
| `--min-free-gb G` | 0.5 | |

### acquire

Records frames into `--out` until the end time, the end of the input, or SIGTERM / SIGINT.

| Option | Default | |
|---|---|---|
| `--out DIR` | required | the folder of the camera (`<night>/<camera>/`, created when missing): the driver writes in its sub-folders (below) |
| `--until YYYY-mm-ddTHH:MM:SS` | | UTC end time; or `--duration-min M`; neither: until SIGTERM, as the night runner does |
| `--segment-s S` | 120 | seconds of frames per segment (Start: **Segment length**, 10 to 3600 s) |
| `--status-s S` | 10 | seconds between two status lines |
| `--min-free-gb G` | 20 | below this free space, stop writing segments (the FMDT feed goes on) (Start: **Keep free on the disk**) |
| `--ram-mb MB` | the driver's (`ram_mb`) | frames waiting for the disk; when it is full a frame is lost (`overflow`). Basler: 4096 (about 50 s of Mono12p 1920 x 1200), the Python drivers 1024; a preview 256. Start: **RAM frame pool**, 64 MB to 80 % of the memory of the machine with 1.5 GB left for the rest (the driver's too) |
| `--retry-s S` | 5 | seconds between two tries to open a lost camera |
| `--compress CODEC` | `none` | `none`: `seg_*.bin`; `zstd` or `lz4`: `seg_*.binz`, lossless ([the format](../segment-format.md)). One of the `codecs` `check` gives: another is refused (exit status 1). Start offers the codecs of `check`, zstd first |
| `--compress-level N` | 1 | zstd level (1: fastest) or lz4 acceleration, 1 to 19 |
| `--fmdt-fifo PATH` | | feed FMDT through this FIFO ([FMDT](#fmdt)); none: no feed (tests, preview) |
| `--fmdt-shift N` | from the format | right shift to 8 bits: `Mono8` 0, `Mono10` 2, `Mono12` 4 (the presets of Campaign: `auto`, 2 for `Mono12*`), `Mono16` 8 |
| `--fmdt-black V\|auto` | 0 | black level subtracted before the shift (raw units), or `auto`: the median of the frame, measured again every `--fmdt-black-period` s |
| `--fmdt-black-period S` | 1 | seconds between two measures of the automatic black level |
| `--fmdt-black-offset V` | 0 | added to the automatic black level (raw units; negative: more of the background is kept) |
| `--fmdt-black-sigma S` | 2 | the automatic black level is raised by S times the sky noise (1.4826 × the median absolute deviation, raw units)... |
| `--fmdt-black-noise-free N` | 8 | ... minus N levels of noise (in 8-bit levels) left for FMDT to see: `black = median + offset + max(0, S × noise / 2^shift − N) × 2^shift` |
| `--fmdt-backlog N` | 50 | frames waiting for FMDT; older ones are dropped (`dropped`) |

**The files**, each in its folder ([Night layout](../users/night-layout.md)), so that a night is in order from its
first second, even when everything stops in the middle:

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

The driver creates the folders it writes in; the rest (`night.json` above `--out`, `time/` of the GPS and of
chrony, `config/fmdt_preset.json`, `fmdt/live/<run>/` of FMDT, `ground_truth/`) is Campaign's. The readers find
every file through `meteorlink/recording/layout.py`.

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
| `simulated` | of the camera (`Camera.simulated` in `mldriver.py`; the manifest gives the default of `probe`): a demo night says it here |
| `config`, `settings` | the settings file as given, relative to the night (`config/camera_config.toml`); the settings in use (as `camera_config_applied`) |
| `frame_rate`, `resulting_frame_rate` | asked, and given by the camera |
| `timestamp_tick_frequency`, `timestamp_source` | what `Camera_Timestamp` counts: `camera`, `kernel-monotonic`, `host-monotonic`, `simulated` |
| `segment_s`, `compression`, `compression_level` | |
| `fmdt_feed`, `fmdt_shift`, `fmdt_black`, `fmdt_black_offset`, `fmdt_black_sigma`, `fmdt_black_noise_free` | the FMDT feed: on or not, and its conversion to 8 bits |
| `ram_pool_frames`, `preview` | the frames the pool holds; `true` for the session of a preview |

A driver may add keys of its own (`basler_meteor_night` writes exposure, gain, gamma).

**The log.** The driver writes its log on **stderr**; whoever starts it appends stdout and stderr to
`<out>/acquisition/acquisition.log` (the night runner does, in the folder of the night). Campaign parses two kinds of lines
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

A driver feeds FMDT itself, in real time, while it records: each frame goes both to the disk and,
converted to 8 bits, into a FIFO that `fmdt-detect --vid-in-dec RAW-STREAM --vid-in-path <fifo>` reads.
The night runner creates the FIFO, starts FMDT, and starts it again when it ends while the acquisition runs. It
costs nothing more than the frames already in memory and never slows the recording:

- **A driver feeds FMDT** (`fmdt = true`): detection during the night is what MeteorLink is for. The shared library of
  the Python drivers does it, and so does `basler_meteor_night`. A driver being written may say `fmdt = false`, so that
  its capture can be tried before its FMDT feed exists: it refuses `--fmdt-fifo`, and Campaign records with it without
  detection during the night (FMDT can still run on the recorded segments afterwards). It is a step, not a kind of
  driver to keep.
- **Who does what.** The launcher (the night runner of Campaign) creates the FIFO, gives it with `--fmdt-fifo`,
  starts FMDT and restarts it. The driver only writes into the FIFO.
- **The stream** (RAW-STREAM of FMDT): a header of 16 bytes, `FMDTRAW1` then width and height as 32-bit little endian
  integers, then `width × height` bytes per frame, 8-bit gray: `max(0, raw − black) >> shift`.
- **Never slows the recording.** The driver opens the FIFO without blocking: no reader, no feed (`fmdt: OFF`, the
  frames count as offline). When FMDT is slower than the camera, the oldest waiting frames are dropped beyond
  `--fmdt-backlog` (`dropped`). When FMDT dies, the driver waits for a new reader and writes a new header.
- **The mapping.** Each frame sent is a row of `fmdt/live/fmdt_index.csv`:
  `FMDT_Session,FMDT_Frame,Frame_Index,Hardware_BlockID,Local_UT,Camera_Timestamp,FMDT_Black`. `FMDT_Session` counts the
  readers (a restart is a new session, its frames start at 0 again); the Replay places the tracks of FMDT on the frames
  of the night with it.
- **Restart with new settings**: SIGUSR1 (above). Campaign writes the new values for the night runner
  (`fmdt_live.json`), then signals it; the runner signals the driver.

Only the conversion to 8 bits depends on the format; the black level `auto` (median of the frame, smoothed) and the
noise margin (`--fmdt-black-offset`, `--fmdt-black-sigma`, `--fmdt-black-noise-free`) depend on nothing else. Both
`basler_meteor_night` and the Python library implement them; the values come from the FMDT preset of the night.

## Generic or camera-specific

| Generic: in Campaign or in the shared library | Camera-specific: in the driver |
|---|---|
| The night folder, its layout, its manifest (`night.json`) | Finding the cameras (`probe`): USB ids, pylon, `/dev/video*` |
| Clock, GPS, disks, pre-flight of the machine | The pre-flight of the camera: its program, its device, its access rights |
| Start, stop, end time: the night runner and its systemd unit | Opening the camera, applying settings, reading back what it took |
| FMDT: the FIFO, starting and restarting it, presets | Converting a frame to 8 bits (only the format matters) |
| The format of the segments, `.csv`, `session_*.json`, status lines, summary | The frame counter and the clock of the camera |
| The Camera tab, built from the manifest | The camera's own files (`.pfs`) |
| The live view, black level, compression estimate (from the segments) | Reconnection after the camera was lost |
| Replay, Catalog, readers | |

## Event cameras

An event camera (Prophesee, for instance) gives no frames: it gives a stream of events (x, y, time, polarity), each
pixel on its own, at rates that change with the scene. Nothing of `seg_*.bin`, `frame_bytes` or the RAW-STREAM of FMDT
fits it. Contract 1 is for **frames** (`kind = "frames"`); an event camera will need another kind, another recording
format and its own detection. It will be a contract 2 when samples or a specification are at hand.

## The drivers of this repository

| Driver | Written in | Built | Driven by Campaign |
|---|---|---|---|
| `basler` | Python (`meteorlink-basler`) around a C++ program (`basler_meteor_night`: pylon is a C++ SDK, and 25 frames/s of 1920 x 1200 in 12 bits is 86 MB/s to write without a loss) | on the machine, by the installer (step `basler-build`: `make -C drivers/basler basler_meteor_night`), again after a change of its sources; `deploy.sh` never sends a program built elsewhere and warns when it is missing or older than its sources | yes |
| `demo` | Python (ffmpeg decodes the videos) | nothing to build | yes |
| `v4l2` | Python (ffmpeg, or the kernel through `ioctl` and `mmap`) | nothing to build | yes |

A driver is one executable, the `binary` of its manifest: Campaign starts each one the same way
(`<binary> acquire --out NIGHT ...`), whatever its language.

### The demo driver

`drivers/demo/meteorlink-demo`: **cameras that play videos**. Its cameras are in playlists, TOML files; one file may
hold several cameras, each a `[[camera]]` with its `name` and its videos (of one size); each frame is decoded by
ffmpeg to 8-bit gray, paced at the frame rate, and written exactly as a real camera's. A whole demo night runs
without any camera, on Linux or macOS.

```toml
# a playlist file: in ~/.config/meteorlink/drivers/demo/, drivers/demo/playlists/, or the folder of --demo-playlists
model = "Demo camera"   # the defaults of its cameras
fps = 25           # 0: the rate of the first video
loop = true        # after the last video, start again; false: the acquisition ends with the playlist
realtime = true    # paced at fps; false: as fast as ffmpeg decodes (tests)

[[camera]]
name = "Geminids east"         # its name (letters, digits, space _ . -; 40 at most), one per file; id: FILE#NAME
[[camera.video]]
path = "videos/meteor_1.avi"   # relative to the playlist, absolute or ~/...: the videos may be anywhere
[[camera.video]]
path = "~/videos/meteor_2.avi"
repeat = 2

[[camera]]
name = "Pattern"
loop = false                   # a key of the camera wins over the one of the file
[[camera.video]]
path = "/data/pattern.mkv"

[[camera]]
name = "Samples"
loop = false                   # played once: the acquisition ends after the last video
folder = "~/videos/samples"    # every video of the folder, sorted by name (after its [[camera.video]], if any)
pattern = "*.avi"              # optional: the names to take (default: the usual video files)
```

A `folder` is read each time the playlist is (when the cameras are listed, when a night starts): a video added to it
is in the next start. Hidden files are left out (the `._NAME` files a Mac leaves on a disk are not videos).

A file of one camera may list its `[[video]]` at its top, without `[[camera]]` (the form of before; its id: the file,
its name: an optional `name` key). Campaign passes `--search` for the folder of `--demo-playlists` (else
`drivers/demo/playlists/`, or `$METEORLINK_DEMO_DIR`) and for `~/.config/meteorlink/drivers/demo/`, where playlists
stay whatever is deployed. A playlist with an error (two cameras of one name, a video missing) is listed with its
`problem`, never hidden.

`drivers/demo/example-playlist.toml` is a commented example. Settings: `pixel_format` (`Mono8`), `fps` (0: from the
playlist), `gain_db` (a digital gain, values clipped at 255). The frame size is the size of the videos.

- `Camera_Timestamp` is a simulated clock (frame k at k / fps, in ns), `Hardware_BlockID` the index of the frame:
  never a gap.
- Each video that starts is a line of the log: `(II) demo: frame 1250 is frame 0 of video 2/3 meteor_2.avi`, so that a
  frame of the night can be traced to its video.
- `simulated = true`: a night of the demo driver says it in `session_*.json` and in `probe`.
- `serial` is empty; the name of a camera is unique in its file, and Campaign compares names without case.

**What it replaced.** A demo night went through the Pylon camera emulator: Campaign extracted every frame of the demo
videos to PNG, wrote a `.pfs` for the emulator, and `run_night.sh` ran `basler_meteor_night` with `PYLON_CAMEMU=1
--serial 0815-0000`. The demo driver replaced all of this: no pylon, no PNG folder, no `.pfs`, the videos read as they
are. The **demo mode of Campaign is gone**: the demo is one camera of the list, and Campaign drives it exactly as a
real one (configure, preview, acquire, FMDT, Replay). What the demo mode did besides acquiring, the offline FMDT
markers of the demo videos and their own ground truth (`demo_videos.json`), went with it, on purpose: nothing is kept
that only a demo does. A demo night is recorded, then replayed and labelled as any night (marked *simulated*).

### The V4L2 driver

`drivers/v4l2/meteorlink-v4l2`: **any camera Linux sees as `/dev/videoN`** (UVC webcams and others, such as the camera
of a mini-PC). Each webcam plugged is a camera of `probe`; its id does not change when it is plugged again or the
machine restarts (`/dev/videoN` may): its link in `/dev/v4l/by-id/` when it has a serial number, else its link in
`/dev/v4l/by-path/` (the USB port: two webcams of one model without a serial number are told apart by their port, so
each must go back to its port). `/dev/videoN` is still accepted. Two **readers**, chosen by the setting `reader`, so
that Campaign passes the choice like any other setting:

| | `reader = "ffmpeg"` (default) | `reader = "direct"` |
|---|---|---|
| How | ffmpeg reads the device and writes 8-bit gray on a pipe (`-f v4l2 ... -vf extractplanes=y -f rawvideo -pix_fmt gray`) | the driver reads the device itself: the V4L2 system calls (`ioctl`, buffers mapped with `mmap`), Python standard library |
| Formats of the device | all: YUYV, MJPEG, NV12, gray... (the gray is their luma as the device sends it: `extractplanes=y`, not stretched from 16-235 to 0-255) | uncompressed only: GREY, YUYV, UYVY, NV12 (the gray is their luma, no conversion) |
| Frames lost by the device | not seen: `gaps` stays 0 | counted: `Hardware_BlockID` is the sequence number of the device |
| Time of a frame | when the driver read it; `Camera_Timestamp`: host monotonic clock | when the kernel took it (`Local_UT` corrected for the delay of the pipe); `timestamp_source = "kernel-monotonic"` |
| Needs | ffmpeg 5.1 or newer (`-fps_mode`), ffprobe | 64-bit Linux, nothing else |
| For | a first try, a webcam that gives MJPEG only | observing: every frame accounted for |

- **probe** reads `/sys/class/video4linux`: one camera per device (the node of index 0; index 1 is its metadata),
  with its name and the serial of its USB device.
- **limits** of each webcam (probe): `v4l2-ctl --list-ctrls`, which opens the device without taking it: `exposure_us` from the range of `exposure_time_absolute` (units of 100 us), `gain` from the control `gain`, `controls` the names of its other controls. A webcam without one of them, or v4l2-ctl missing, has it off, with why. `fps`, `width` and `height` from `v4l2-ctl --list-formats-ext` (discrete modes, those of a UVC camera): from the lowest to the highest the camera offers, its modes in `note`. A UVC camera takes only the rates of its list: asked another one, it gives the nearest (a camera of 15 or 30 fps gives 15 when asked 1).
- **Disk plan**: `probe` does not say the size and rate the device gives by itself, so while `width`, `height` or
  `fps` are left at 0 the disk plan of Start counts the first `[[rates]]` line of the manifest. Set them to get the
  rate of the mode asked.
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

`drivers/basler/`: **Basler monochrome cameras** (ace USB 3) through the pylon SDK. It was a repository of its
own, *basleracq*, and moved here with its history (`git subtree`). `basler_meteor_night` does the acquisition; `meteorlink-basler` turns the commands of the contract into its options and stays its parent
(it passes on SIGTERM, SIGINT, SIGUSR1, prunes the segments of a preview, and writes `config/camera_config.toml` once
the camera is open).

| Contract | `basler_meteor_night` |
|---|---|
| `probe` | `basler_meteor_night --list` (with `PYLON_CAMEMU=1`): the cameras pylon sees, none opened; the id is the serial of pylon, the one `--serial` opens. Matched with the USB devices of vendor `2676` in `/sys/bus/usb/devices` (by serial, or one on each side) for the port and the speed: below 5000 Mb/s, a `problem` (USB 2). The list of pylon is kept in `~/.cache/meteorlink/basler_cameras.json` and made again only when the Basler USB devices change or after 10 min (30 s after a failure, or a list with fewer cameras than on USB), **never while `basler_meteor_night` runs with a camera** (Campaign probes every 10 s during a night): then the cameras of the cache still on USB. Below 5000 Mb/s also `alert = "error"`. Without the program or when pylon fails: the USB devices, by their USB serial. The emulator last |
| `limits` (probe) | `basler_meteor_night --limits --serial SN`: the camera is opened to read the ranges of `ExposureTime`, `Gain` (dB), the pixel formats it has and the range of `BlackLevel` in each of them (the pixel format is set to read it, then put back; nothing else is written). Once per camera, when the list of pylon is made (never while `basler_meteor_night` runs), kept by serial in the cache of the list. A camera another program holds (pylon Viewer) has none until the next list. The frame rate and the gamma keep the bounds of the manifest |
| `check` | the program built, the camera seen (as `probe` lists it; on USB 3), `usbfs_memory_mb`, the `.pfs` file (`auto`, the default: `configs/<model>_meteor.pfs` of the model of the camera when it is shipped, else none and an exposure of a whole frame) |
| `configure --settings F` | `--configure-only --serial SN --config <pfs> --gain --gamma --fps --pixel-format [--exposure-us]`; prints its line `(II) camera settings:` |
| `preview --out DIR` | `--night-dir DIR --segment-s 2 --duration-min M ...` |
| `acquire --out NIGHT ...` | `--night-dir NIGHT --segment-s --until/--duration-min --fmdt-fifo --fmdt-shift --fmdt-black --fmdt-black-offset --fmdt-black-sigma --fmdt-black-noise-free --compress --compress-level` |
| `--camera ID` | `--serial ID`; `emulator`: the pylon camera emulator (`PYLON_CAMEMU=1`, serial `0815-0000`, Mono8, no `.pfs`), for trying the driver without a camera |
| settings | `pfs` (relative to `drivers/basler/`: the shipped ones are in `configs/`; a bare name of a shipped one, as written before they moved, is found there), `pixel_format` (`Mono12p`, `Mono8`, `Mono12`, `Mono16`), `fps`, `exposure_us` (0: from the `.pfs`), `gain` (dB or `max`), `gamma`, `black_level` (-1: from the `.pfs`) |
| `codecs` | `none`, and `zstd`, `lz4` when built in (`--help` says `Codecs built in:`) |

`--night-dir` is the one change of `basler_meteor_night` itself: the files go into the folders of the camera, and
`session_*.json` gains the keys of the contract (`driver`, `simulated` for the emulator, `timestamp_source = "camera"`,
`fmdt_feed`). Without it the program writes as before, in `--out-dir` (the nights of layout 1). The black level is a
setting the driver writes in a copy of the `.pfs` (`with_black_level`).
The program was compiled on macOS against the pylon framework; it has not run with a camera since this change.

## Writing a driver

A driver written in Python is two files: `drivers/common/mldriver.py` does everything that does not depend on the
camera (the command line, the manifest and the settings, the segments and their `.csv`, the session file, the
status lines, the FMDT feed for a `Mono8` camera, the signals). The driver says how to find its cameras and how to
read one frame. The example below is complete: a camera that gives frames of random noise. It needs no hardware, so
you can run every step of this section.

### 1. The manifest

`drivers/noise/driver.toml`:

```toml
contract = 1
name = "noise"
label = "Noise camera"
description = "Frames of random noise: the smallest driver, to learn the contract."
binary = "meteorlink-noise"
platforms = ["linux", "darwin"]
kind = "frames"
simulated = true                 # not observations
pixel_formats = ["Mono8"]
fmdt = true                      # mldriver.py feeds FMDT for a Mono8 camera
codecs = ["none", "zstd", "lz4"]

[frame]
size = "settings"                # the frame size comes from the settings width and height
min = [16, 16]
max = [4096, 4096]

[[rates]]                        # width x height x bytes per pixel x fps x 3600 / 1e9
pixel_format = "Mono8"
width = 640
height = 480
fps = 25
gb_per_hour = 27.6

[[settings]]
name = "pixel_format"
label = "Pixel format"
type = "enum"
choices = ["Mono8"]
default = "Mono8"
applies = "start"
help = "8-bit gray."

[[settings]]
name = "width"
label = "Width"
type = "int"
unit = "px"
min = 16
max = 4096
default = 640
applies = "start"
help = "Width of the frames."

[[settings]]
name = "height"
label = "Height"
type = "int"
unit = "px"
min = 16
max = 4096
default = 480
applies = "start"
help = "Height of the frames."

[[settings]]
name = "fps"
label = "Frame rate"
type = "float"
unit = "frames/s"
min = 1
max = 100
default = 25
applies = "start"
help = "Frames per second."

[[checks]]
name = "entropy"
level = "error"
what = "the system gives random bytes"
```

### 2. The program

`drivers/noise/meteorlink-noise` (executable: `chmod +x`):

```python
#!/usr/bin/env python3
"""meteorlink-noise: a MeteorLink camera driver whose camera gives frames of random noise (contract 1)."""

import os
import sys
import time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "common"))

import mldriver  # noqa: E402
from mldriver import TIMEOUT  # noqa: E402


class NoiseCamera(mldriver.Camera):
    model, serial, simulated = "Noise camera", "N0001", True

    def __init__(self, settings, stop):
        self.s, self.stop, self.k = settings, stop, 0

    def open(self):   # called once, and again after a lost camera
        self.t0 = time.monotonic()
        return {"width": self.s["width"], "height": self.s["height"],
                "pixel_format": self.s["pixel_format"], "fps": self.s["fps"]}

    def read(self, timeout):   # one frame, or TIMEOUT; None: the camera is lost (or the input is over)
        due = self.t0 + self.k / self.s["fps"]
        if self.stop.wait(max(0.0, min(timeout, due - time.monotonic()))) or time.monotonic() < due:
            return TIMEOUT
        self.k += 1
        return os.urandom(self.s["width"] * self.s["height"]), None, None   # frame, camera timestamp, block id

    def applied(self):   # config/camera_config_applied.toml and "settings" of session_*.json
        return dict(self.s)

    def describe(self):   # the line "(II) camera settings: ..." of acquisition.log
        return "%s | %dx%d Mono8 | %g fps" % (self.model, self.s["width"], self.s["height"], self.s["fps"])


class NoiseDriver(mldriver.Driver):
    def probe(self, args):   # the id must stay the same from one start to the next
        return [{"id": "noise0", "model": NoiseCamera.model, "serial": NoiseCamera.serial}]

    def check(self, args, settings):   # {name of a [[checks]] of the manifest: (passed, detail)}
        return {"entropy": (len(os.urandom(4)) == 4, "os.urandom answers")}

    def camera(self, cam_id, settings, stop):
        if cam_id not in (None, "noise0"):
            raise mldriver.DriverError("no such camera: %s" % cam_id)
        return NoiseCamera(settings, stop)


if __name__ == "__main__":
    sys.exit(mldriver.main(os.path.join(HERE, "driver.toml"), NoiseDriver()))
```

What `mldriver` asks of the two classes:

| Method | Must | Default |
|---|---|---|
| `Driver.probe(args)` | return the cameras seen now, `[{"id", "model", "serial", ...}]` ([probe](#probe)); `args.search` holds the `--search` folders | required |
| `Driver.camera(cam_id, settings, stop)` | return a `Camera`; `cam_id` is `None` when `--camera` was not given; `stop` is a `threading.Event` set when the command must end | required |
| `Driver.check(args, settings)` | return `{name: (passed, detail)}` for checks declared in `[[checks]]`; a name the manifest does not have is refused | no check |
| `Driver.configure(cam_id, settings)` | apply the settings of `applies = "camera"`, return what the camera took | nothing to set |
| `Driver.reset`, `Driver.save` | `configure --reset`, `configure --save` (manifest: `reset = true`, `save_file`) | refused |
| `Driver.codecs(manifest)`, `Driver.acquire(args, manifest, preview)` | for a camera that comes with its own recording program (as `drivers/basler/meteorlink-basler`) | those of `mldriver` |
| `Camera.open()` | open the camera, apply the settings, return `{"width", "height", "pixel_format", "fps"}`; called again after a lost camera | required |
| `Camera.read(timeout)` | return `(frame bytes, camera timestamp or None, block id or None)`, with a fourth value, the UTC of the frame in ns, when the camera knows it; `TIMEOUT` when no frame came in `timeout` seconds (return it promptly when `stop` is set); `None` when the camera is lost, or the input over (`self.input_over = True`) | required |
| `Camera.applied()`, `Camera.describe()`, `Camera.close()` | the settings in use; the text of the line `camera settings:`; release the camera | empty |

A refusal is `raise mldriver.DriverError("why")`: the message is logged as `(EE)` and the command ends with status 1.
Raise it in `open()` before anything is written when the camera cannot be used. The class attributes `model`,
`serial`, `simulated`, `timestamp_source` and `tick_hz` go into `session_*.json`.

### 3. Try it by hand

```bash
D=drivers/noise/meteorlink-noise
$D probe                                    # the JSON of the cameras; a bad manifest is said here, status 1
$D check                                    # the checks and the codecs this machine can write
$D acquire --out /tmp/night/Noise --duration-min 0.1 --segment-s 2 --status-s 2
python3 tools/segz.py info /tmp/night/Noise/recording/*.bin 2>/dev/null; ls -R /tmp/night/Noise
```

`acquire` prints its status lines and, at the end, its summary (150 frames at 25 frames/s for 6 s); the folder
holds `recording/seg_*.bin` and `.csv`, `acquisition/session_*.json` and `summary_*.txt`,
`config/camera_config_applied.toml`. The readers open it as any recording:

```python
from meteorlink.recording import formats
s = formats.open_session("/tmp/night/Noise")
print(s.frames, s.width, s.height, s.pixel_format, s.fps)     # 150 640 480 Mono8 25.0
```

Then stop it as Campaign does: start `acquire` without an end, send it SIGTERM, and check that it exits with
status 0 within a few seconds and that the last segment is whole.

### 4. See it in Campaign

Campaign lists every folder of `drivers/` that has a valid `driver.toml` (or of the folder given to
`campaign.py serve --drivers-dir`): restart it, and the camera is in Start and in Viewer, its settings
built from the manifest. Preview it, then record a short night with it. A driver whose manifest has an error is
never used: Start lists it with its error instead of its cameras.

### 5. For a real camera

- **The id must not change** when the camera is plugged again or the machine restarts: a serial number, never an
  index or a `/dev` name that follows the order of plugging.
- **A lost camera is not an error**: `read()` returns `None` (say why in `self.error`); `mldriver` logs it, calls
  `close()` then `open()` again every `--retry-s` seconds. Only a frame size that changed after the camera came back
  ends the acquisition (status 2).
- **Time**: give the camera timestamp and the frame counter when the camera has them (gaps are counted from the
  counter), and set `timestamp_source` and `tick_hz`.
- **`probe` must not disturb a recording**: Campaign runs it every 10 s during a night, to know that the camera is
  still there. Do not open a camera that records.
- **Other pixel formats**: `mldriver` writes any format of `BYTES_PER_PIXEL` to the disk, but feeds FMDT only from
  `Mono8`. A driver for a 12-bit camera converts for FMDT itself, as the Basler driver does, or says `fmdt = false`
  at first: Campaign then records with it without detection during the night.
- **In another language**, follow this page to the letter: the commands, the exit statuses, the files of
  [acquire](#acquire), the status lines, the signals. `basler_meteor_night --night-dir` is the example.

### 6. Tests and documentation

- `dev/test_drivers.py` runs each driver as Campaign does, with fake programs where the camera would be: add the
  cases of your driver there (its first test checks the manifests of the three drivers shipped, by name: add yours).
- Add the camera to [Cameras and dependencies](../users/cameras.md), and what it needs to the installer
  (`install/steps.sh`) when it needs a package.

## How Campaign runs a night

A start in Campaign checks the form (destination, end, the camera and its settings against the manifest, the codec,
the FMDT preset), runs `<driver> check`, then writes the **plan** of the night and starts the **night runner**
(`nightrun.py`, code in `meteorlink/campaign/nightrun.py`) in its own systemd user unit,
`meteorlink-night@<runner>.service`: **one runner per camera**, so that several cameras record at the same time,
each in `<night>/<camera name>/` (a night of layout 3). The runner id is made of the name of the camera and kept for
that camera (`nightctl.rid_for`). Campaign writes the template unit at each start (`ExecStart=python3 nightrun.py
run --state-dir <state> --runner %i`, `Restart=on-failure`, `KillMode=mixed`, `TimeoutStopSec=300`) and enables the
instance (`WantedBy=default.target`, for the restart after a reboot); without systemd, the runner is started in a
session of its own. The runner is the only parent of the night's programs: a crash or a restart of Campaign changes
nothing. Two runners never share a file: their FIFOs and the units that pack the FMDT logs carry the runner id;
`night.json` at the root of the night is written by the first one (an atomic rename, a temporary file each).

Everything goes through files of `<state>/nights/<runner>/` (`~/.local/state/meteorlink/nights/east/`), written
atomically (`<state>/night/`: the one runner of before, still read):

| File | Written by | What |
|---|---|---|
| `plan.json` | Campaign, at the start | the night: `plan_id`, `runner`, `out` (the folder of the camera), `layout` (3; none for a custom output folder), `night`, `camera_name`, `camera_key`, `camera_label`, `camera_model`, `camera_serial`, `until` / `duration_min`, `driver` (`name`, `binary`, `probe_args`), `camera`, `settings`, `compress`, `segment_s`, `min_free_gb`, `ram_mb` (when Start gave them), `time_log` (`gps_log` in the plans of before; `clock_log_s`, read but written by nothing yet: the period of the time log, 60 s), `force`, `mount` (the mount point of the disk of the night: the runner waits for it after a reboot), `simulated`, `restart_after_reboot`, `rate_gb_h`, `fmdt` (`enabled`, `bin`, `logs_dir`, the whole `preset`, `why_off`) |
| `run.json` | the runner | its state: `plan_id`, `status` (`starting`, `running`, `stopping`, `finished`, `refused`, `failed`, `interrupted`), `boot_id`, `launch`, the `pids` (runner, driver, FMDT, GPS), `error` and `error_id`, `events` (resumed after a crash or a reboot), `fmdt` (`state`, `run`, `params`, `quick_failures`) |
| `stop.json` | Campaign (Stop) | the night is to end; with SIGTERM to the runner |
| `fmdt_live.json`, `fmdt_paused` | Campaign (Monitor) | new FMDT values, FMDT stopped; with SIGUSR1 to the runner |
| `end_override.json` | Campaign (Monitor) | another end of the night, earlier or later: the runner reads it all along |
| `acknowledged.json` | Campaign (the bell) | the failures the operator has seen |
| `camera_settings.toml` | the runner | the settings file given to the driver |

The runner, in order: checks (the driver, FMDT, the disk of `--out` is not the internal one unless allowed or
simulated); `night.json` of the night and the folders of the camera; `config/fmdt_preset.json` (a copy of the
preset) and `config/camera.json` (which camera, by its name); the settings file; the clock (chrony synchronized,
unless forced or simulated; on a resume it waits up to 10 min; `time/chrony_start_<launch>.txt`); the FIFO; the
time log when the plan asks for it (`gpspipe -w` into `time/gps_<launch>.json`, and the clock as chrony sees it
every minute in `time/chrony_<launch>.csv`: [the time log](../users/night-layout.md#the-time-log)); FMDT
(`fmdt-detect --vid-in-dec RAW-STREAM --vid-in-path <fifo>`, its run in `fmdt/live/<launch>_run_<N>/`, its per-frame
logs on the internal disk); the driver (`acquire`, its stdout and stderr appended to `acquisition/acquisition.log`,
in a process group of its own); then FMDT, on its first turn. The night is `starting` until the driver has lived 8 s,
then `running`: a driver that refuses at once makes the start fail in the page. Its own log is
`acquisition/night_runner.log`.

- **FMDT** is started again each time it ends while the driver runs. An end after less than 60 s is a quick failure:
  the next start waits 2^k s; after 5 in a row FMDT is **given up** (`fmdt.state = "given_up"`, an error in Campaign
  until acknowledged); SIGUSR2 to the runner (Monitor, **Try FMDT again**) tries again. Its options: the 4 settings
  (of the live values, else the preset), the live options, the numeric `more` of the preset, then its options; FMDT
  keeps the first occurrence of an option. `fmdt_shift = "auto"` is 2 for the `Mono12*` formats, else the driver's.
- **The driver** ends with status 0 at its end time: the night is `finished`. Status 1 within its first 8 s of the first
  launch: `refused`. Any other end (status 1 or 2 later, a crash, a signal): `failed`, with the last `(EE)` lines of
  its log as the error. The runner never starts a failed driver again; Campaign raises **THE NIGHT STOPPED** as an
  error (`refused` too), repeated by sound until acknowledged. What decides is how the driver ended: a stop or a
  shutdown that comes while FMDT finishes changes nothing.
- **Stop**: SIGTERM to the driver (it closes its segments and the FIFO), FMDT is given up to 180 s to write its
  tracks, chrony is recorded at the end. A second SIGTERM (Campaign sends it only for **Force the stop**: a second
  plain Stop, from another page, signals nothing), or the driver still there
  240 s after the first, kills its process group (SIGKILL). At the end of the night the runner sends
  the same SIGTERM; a Stop or a shutdown meanwhile is not a second one, only Force the stop (`force` in `stop.json`)
  kills. SIGUSR1 reaches a driver only once it has lived 5 s (its handlers installed).
- **FMDT that cannot start** (its folders on a full internal disk): a quick failure of FMDT, the recording goes on.
- **The runner gone** (a crash that systemd does not start again: 5 in 10 min): its night is not final, it is not
  alive and `run.json` is two minutes old (not in the first 90 s of Campaign: at boot the runner may not have written
  yet): Campaign raises **THE NIGHT STOPPED**. A plan of another boot whose runner
  never started (a start that failed, then a reboot) never starts a night by itself: it is `failed`.
- **Crash of the runner**: systemd stops what it had started (the unit's processes) and starts it again
  (`Restart=on-failure`); same `boot_id`, so it resumes the night where it was (a new launch in the same folder).
  Without systemd (a Mac, a container) the runner runs in a session of its own: it outlives the dashboard, nothing
  restarts it; a runner started by hand on the same state stops first the driver, FMDT and `gpspipe` of the last launch, when they still run
  (checked by their command line). **Reboot**: another `boot_id`; with `restart_after_reboot` the
  runner resumes until the end of the night (the one set in Monitor, else the planned one; if it is not past), else the night is `failed` (an error: it was not
  restarted). A shutdown (SIGTERM from systemd, no `stop.json`) is `interrupted`.
- **On a resume** the runner waits, saying so in `run.json` (`waiting`, shown in Monitor): for the folder of the night
  on its disk (up to 15 min: after a reboot, Campaign mounts the disk when it starts), then for the camera in
  `<driver> probe` (up to 5 min: USB after a reboot), then for the clock (up to 10 min, then records anyway). The
  disk or the camera not there in time, or the end of the night first: `failed`, with why. A stop meanwhile ends it.
- **The per-frame logs of FMDT** of a run that has ended are packed into `fmdt/live/<run>/frame_logs.logz`
  (`tools/logz.py pack-night --run`, verified, the folder of the internal disk left as it is), one run at a time at a low
  priority. At the end of the night the runs left go to a process of their own (a transient systemd unit
  `meteorlink-pack-<launch>`), so that the runner ends at once; on a resume, the runs of the launches before that are
  not packed yet are packed first.
- **A driver with `fmdt = false`**: the night records without FMDT (`fmdt.why_off`), a warning in Campaign.

`dev/test_nightrun.py` runs the runner with fake drivers and a fake FMDT: end of the night, stop, failure, refusal,
the FMDT crash loop, live values and pause, a crash of the runner, a reboot (with a disk and a camera that come late,
or a disk that never comes), a stop while waiting, a shutdown, the packing of the per-frame logs, the time log.

![The cycle of a night: Start, the pre-flight checks, the plan, the states of the night runner](../assets/diagrams/night-cycle.svg){ width="100%" }

## Open questions

- **A driver in another language** must re-implement the generic part (segments, status lines, FMDT feed). If there
  are many, a small C library next to `drivers/basler/segz.hpp` would be the shared part.
- **Controls without v4l2-ctl.** The direct reader could set the V4L2 controls itself (`VIDIOC_QUERYCTRL`,
  `VIDIOC_S_CTRL`), so that a webcam needs nothing installed at all.
