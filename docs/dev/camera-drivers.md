# Camera drivers

A **camera driver** is a separate program that knows one kind of camera. MeteorLink Campaign runs it, reads what it
writes, and knows nothing else of the camera. A new camera is a new driver: a folder with a manifest and a program, in
any language.

Three drivers ship in `drivers/`: [`demo`](#the-demo-driver) (videos played as a camera, for a night without
hardware), [`v4l2`](#the-v4l2-driver) (USB webcams on Linux) and [`basler`](#the-basler-driver) (Basler cameras through
pylon). They run on x86-64 and on 64-bit ARM. The two written in Python need nothing built; the
installer builds the program of the Basler driver on the machine itself.

To write a driver, read the first two sections. All the rest is the reference of **contract 1**: open it when you need
an answer.

| You want to | Read |
|---|---|
| write the smallest driver and see it in Campaign | [A driver in five minutes](#a-driver-in-five-minutes) |
| write one for a real camera | [Writing a driver](#writing-a-driver) |
| look up a key, an option, a file, a signal | [The manifest](#the-manifest), [Commands](#commands), [What `acquire` writes](#what-acquire-writes), [FMDT](#fmdt) |
| know what happens around the driver | [What Campaign asks of a driver](#what-campaign-asks-of-a-driver), [How Campaign runs a night](#how-campaign-runs-a-night) |
| set up one of the three drivers | [The drivers of this repository](#the-drivers-of-this-repository) |

## A driver in five minutes

This camera gives frames of random noise: it needs no hardware. Make the folder `drivers/noise/`, with two files.

`driver.toml`, the **manifest**: what the driver is and what it offers.

```toml
contract = 1
name = "noise"                   # the name of the folder
label = "Noise camera"
description = "Frames of random noise, to learn the contract."
binary = "meteorlink-noise"      # the program, in this folder
platforms = ["linux", "darwin"]
kind = "frames"
simulated = true                 # not observations
pixel_formats = ["Mono8"]
fmdt = true                      # mldriver.py feeds FMDT, the detection
codecs = ["none", "zstd", "lz4"]

[frame]
size = "camera"                  # the camera fixes the size
min = [640, 480]
max = [640, 480]

[[rates]]                        # raw data per hour, for the disk plan
pixel_format = "Mono8"
width = 640
height = 480
fps = 25
gb_per_hour = 27.6

[[settings]]                     # the one setting every driver has
name = "pixel_format"
label = "Pixel format"
type = "enum"
choices = ["Mono8"]
default = "Mono8"
applies = "start"
help = "8-bit gray."
```

`meteorlink-noise`, the **program**:

```python
#!/usr/bin/env python3
import os, sys, time

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "common"))
import mldriver


class NoiseCamera(mldriver.Camera):
    model, serial, simulated = "Noise camera", "N0001", True

    def __init__(self, settings, stop):
        self.settings, self.stop = settings, stop

    def open(self):
        self.t0, self.k = time.monotonic(), 0
        return {"width": 640, "height": 480, "pixel_format": "Mono8", "fps": 25}

    def read(self, timeout):   # wait for the time of frame k, then give it
        wait = self.t0 + self.k / 25 - time.monotonic()
        if self.stop.wait(max(0, min(wait, timeout))) or wait > timeout:
            return mldriver.TIMEOUT
        self.k += 1
        return os.urandom(640 * 480), None, None   # frame, camera clock, frame counter


class NoiseDriver(mldriver.Driver):
    def probe(self, args):   # the cameras seen now
        return [{"id": "noise0", "model": "Noise camera", "serial": "N0001"}]

    def camera(self, cam_id, settings, stop):
        return NoiseCamera(settings, stop)


sys.exit(mldriver.main(os.path.join(HERE, "driver.toml"), NoiseDriver()))
```

Then make it executable, and ask it for its cameras:

```bash
chmod +x drivers/noise/meteorlink-noise
drivers/noise/meteorlink-noise probe
```

It answers with `noise0`, in JSON. In Campaign, open Start and press **Look again**: the camera is in the list
**Camera**, marked *SIMULATED*, ready for a preview or a short night. That is a whole driver.

`drivers/common/mldriver.py`, the library the `demo` and `v4l2` drivers share, did the rest: the command line, the
checks of the manifest and of the settings, the segments and their `.csv`, the session file, the status lines, the feed
of FMDT (for `Mono8` frames), the signals.

## Writing a driver

### What a driver answers

A driver is one program with five commands:

| Command | The driver |
|---|---|
| `probe` | lists the cameras it sees now, in JSON |
| `check` | runs its pre-flight checks and says which codecs it can write, in JSON |
| `configure` | puts the settings into the camera, records nothing |
| `preview` | writes frames in a folder in RAM, for the live view |
| `acquire` | records a night into the folder it is given, until it is told to stop |

Look at the picture from left to right: who calls the driver, then what the driver writes.

![The contract of a camera driver: Campaign reads driver.toml and calls probe, check, configure and preview; the night runner calls acquire; the driver writes the folder of the camera, its log and the 8-bit frames for FMDT](../assets/diagrams/driver-contract.svg){ width="100%" }

### Try it by hand

`probe` and `check` change nothing. `acquire` records: here for 6 s, a segment every 2 s.

```bash
D=drivers/noise/meteorlink-noise
$D check      # the codecs this machine can write
$D acquire --out /tmp/night/Noise --duration-min 0.1 \
    --segment-s 2 --status-s 2 --min-free-gb 1
ls -R /tmp/night/Noise
```

`--min-free-gb 1`: by default a driver writes no segment on a disk with less than 20 GB free. `acquire` prints a status
line every 2 s on its standard error and, at the end, its summary (about 150 frames). The folder then holds:

| In `/tmp/night/Noise/` | What |
|---|---|
| `recording/seg_*.bin`, `seg_*.csv` | the frames, a new pair every 2 s, and the time of each frame |
| `acquisition/session_*.json` | the size, the format and the rate of the frames |
| `acquisition/summary_*.txt` | the summary |
| `config/camera_config_applied.toml` | the settings in use (none yet: see the next step) |

The readers of MeteorLink open it as any recording (from the root of the repository):

```python
from meteorlink.recording import formats
s = formats.open_session("/tmp/night/Noise")
print(s.frames, s.width, s.height, s.pixel_format, s.fps)
# about 150, then 640 480 Mono8 25.0
```

Then stop it as Campaign does, with SIGTERM. The status must be 0 and the last segment whole:

```bash
$D acquire --out /tmp/night/Noise2 --min-free-gb 1 &
sleep 10; kill -TERM $!; wait $!; echo "status $?"
```

### Add a setting and a check

A setting is declared once, in the manifest. Campaign makes its field, checks its value and gives it to the driver.
Follow one setting, the frame rate, from left to right:

![One setting from the manifest to the camera: the table fps of driver.toml becomes the field Frame rate of Start, bounded by min, max and by the limits of probe; Campaign checks the value typed, the night runner writes it in camera_settings.toml, and the driver reads it as settings fps](../assets/diagrams/dev-driver-form.svg){ width="100%" }

Add to `driver.toml`:

```toml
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
level = "error"                  # a failure refuses the night
what = "the system gives random bytes"
```

In the program, `settings` always holds every setting of the manifest, with its default when none was given. These
methods of `NoiseCamera` replace or complete those above:

```python
    def open(self):
        self.t0, self.k = time.monotonic(), 0
        return {"width": 640, "height": 480, "pixel_format": "Mono8",
                "fps": self.settings["fps"]}

    def read(self, timeout):
        wait = self.t0 + self.k / self.settings["fps"] - time.monotonic()
        if self.stop.wait(max(0, min(wait, timeout))) or wait > timeout:
            return mldriver.TIMEOUT
        self.k += 1
        return os.urandom(640 * 480), None, None

    def applied(self):    # config/camera_config_applied.toml and session_*.json
        return dict(self.settings)

    def describe(self):   # the settings of the camera, as Monitor shows them
        return "%s | 640x480 Mono8 | %g fps" % (self.model, self.settings["fps"])
```

And this one goes into `NoiseDriver`:

```python
    def check(self, args, settings):   # {name of a [[checks]]: (passed, detail)}
        return {"entropy": (len(os.urandom(4)) == 4, "os.urandom answers")}
```

Try them: `check` now lists `entropy`, and a rate out of range is refused with status 1.

```bash
echo 'fps = 500.0' > /tmp/noise.toml
$D check --settings /tmp/noise.toml   # setting fps: 500 is above its maximum 100
```

### See it in Campaign

Campaign lists every folder of `drivers/` (or of the folder given to `campaign.py serve --drivers-dir`) that has a
`driver.toml`, on the systems its `platforms` name. It reads the manifests again at each **Look again**: no restart is
needed. The camera is in the list **Camera** of Start (section 4, below) and of the panel **Camera settings** of the
Viewer. Preview it (**▶ Start preview** in the Viewer), then record a short night with it.

![The Start tab of MeteorLink Campaign: the sections Destination (1), Duration (2) and Camera (3); the list Camera shows a camera of the demo driver, marked SIMULATED, with the button Look again beside it](../assets/screens/campaign-start.webp){ width="100%" }

A driver whose manifest has an error is never used: Start lists it with its error instead of its cameras.

### What `mldriver` asks of the two classes

| Method | Must | Default |
|---|---|---|
| `Driver.probe(args)` | return the cameras seen now, `[{"id", "model", "serial", ...}]` ([probe](#probe)); `args.search` holds the `--search` folders | required |
| `Driver.camera(cam_id, settings, stop)` | return a `Camera`; `cam_id` is `None` when `--camera` was not given; `stop` is a `threading.Event` set when the command must end | required |
| `Driver.check(args, settings)` | return `{name: (passed, detail)}` for checks declared in `[[checks]]`; a name the manifest does not have is refused | no check |
| `Driver.configure(cam_id, settings)` | apply the settings of `applies = "camera"`, return what the camera took | nothing to set |
| `Driver.reset(cam_id)`, `Driver.save(cam_id, settings, path)` | `configure --reset`, `configure --save` (manifest: `reset = true`, `save_file`) | refused |
| `Driver.codecs(manifest)`, `Driver.features(manifest)`, `Driver.acquire(args, manifest, preview)` | for a camera that comes with its own recording program (as `drivers/basler/meteorlink-basler`) | those of `mldriver` |
| `Camera.open()` | open the camera, apply the settings, return `{"width", "height", "pixel_format", "fps"}`; called again after a lost camera | required |
| `Camera.read(timeout)` | return `(frame bytes, camera timestamp or None, block id or None)`, with a fourth value, the UTC of the frame in ns, when the camera knows it; `TIMEOUT` when no frame came in `timeout` seconds (return it promptly when `stop` is set); `None` when the camera is lost, or the input over (`self.input_over = True`) | required |
| `Camera.applied()`, `Camera.describe()`, `Camera.close()` | the settings in use; the text of the line `camera settings:`; release the camera | empty |

A refusal is `raise mldriver.DriverError("why")`: the message is logged as `(EE)` and the command ends with status 1.
Raise it in `open()` before anything is written when the camera cannot be used. The class attributes `model`,
`serial`, `simulated`, `timestamp_source` and `tick_hz` go into `session_*.json`; `public_id` is the id written
there when the id given is a path outside the night (a playlist of the demo driver).

`mldriver.FfmpegReader` gives the frames of an ffmpeg process that writes 8-bit gray on its standard output: the
`demo` driver and the `ffmpeg` reader of the `v4l2` driver are built on it. `drivers/demo/meteorlink-demo` is
the shortest real driver to read next.

### For a real camera

- **The id must not change** when the camera is plugged again or the machine restarts: a serial number, never an
  index or a `/dev` name that follows the order of plugging.
- **Refuse an id you do not know** (`cam_id` in `Driver.camera`), with `raise mldriver.DriverError("no such camera: ...")`:
  the noise driver, with its one camera, does not look at it.
- **A lost camera is not an error**: `read()` returns `None` (say why in `self.error`); `mldriver` logs it, calls
  `close()` then `open()` again every `--retry-s` seconds. Only a frame size that changed after the camera came back
  ends the acquisition (status 2).
- **Time**: give the camera timestamp and the frame counter when the camera has them (gaps are counted from the
  counter), and set `timestamp_source` and `tick_hz`.
- **`probe` must not disturb a recording**: Campaign runs it during a night, at most every 10 s, to know that the
  camera is still there. Do not open a camera that records.
- **Other pixel formats**: `mldriver` writes any format of `BYTES_PER_PIXEL` to the disk, but feeds FMDT only from
  `Mono8`. A driver for a 12-bit camera converts for FMDT itself, as the Basler driver does, or says `fmdt = false`
  at first: Campaign then records with it without detection during the night.
- **Find your files from the path of the program**, not from the working directory: Campaign starts `preview` and
  the night runner starts `acquire` in the folder of the driver, but `probe`, `check` and `configure` run wherever
  Campaign runs.
- **In another language**, follow this page to the letter: the commands, the exit statuses, the files of
  [acquire](#what-acquire-writes), the status lines, the signals. `basler_acquire --night-dir` is the example.

### Tests and documentation

- `dev/test_drivers.py` runs each driver as Campaign does, with fake programs where the camera would be. Its first
  test loads the manifest of **every** folder of `drivers/`, yours too (the name of the manifest must be the name
  of the folder, and the binary executable): add the cases of your driver after it.
- Add the camera to [Cameras and dependencies](../users/cameras.md), and what it needs to the installer
  (`install/steps.sh`) when it needs a package.

## The manifest

The reference starts here: nothing below has to be read before a first driver works.

`driver.toml` is read **without running the driver**: Campaign lists the drivers, builds the fields of the camera
(Start, section **Camera**; Viewer, panel **Camera settings**) and plans the disk from it. Every key is required
unless said otherwise; `mldriver.check_manifest` is the check, and a driver whose manifest fails it is never run
(Start shows its error).

| Key | Holds |
|---|---|
| `contract` | `1` |
| `name` | short name: a lower case letter, then lower case letters, digits, `-` or `_` (`demo`, `v4l2`, `basler`); give the folder the same name |
| `label`, `description` | what the operator reads |
| `binary` | the program, relative to the folder of the manifest |
| `platforms` | the `sys.platform` values it runs on: `linux`, `darwin`, `win32`. On another system Campaign does not list the driver |
| `kind` | `frames`: a stream of frames. Contract 1 defines nothing else ([event cameras](#event-cameras)) |
| `simulated` | `true` when the frames are not observations (the demo): Campaign says so, and relaxes for such a camera what only matters for observations (the clock and the GPS: their pre-flight checks become warnings, and the night runner does not wait for the clock). The default of each camera of `probe`, which may say otherwise for one camera (the pylon emulator of the Basler driver) |
| `pixel_formats` | the formats it can write, PFNC names among `Mono8`, `Mono10`, `Mono10p`, `Mono12`, `Mono12p`, `Mono16`. The readers of MeteorLink read `Mono8`, `Mono12p`, `Mono12` and `Mono16` |
| `fmdt` | `true` when it feeds FMDT in real time ([FMDT](#fmdt)); `false` while a driver is being written: its capture can be tried first, the FMDT feed comes after |
| `codecs` | the segments it can write: `none` (`seg_*.bin`), `zstd`, `lz4` (`seg_*.binz`); `none` always. Which ones this machine can write now (a library may be missing) is said by `check`: those are the choices of Start, where zstd is the default when it is among them |
| `needs` | optional, a list of program names: a note for the reader. Nothing checks it: a missing program is found by a `[[checks]]` of the driver |
| `[frame]` | `size`: where the frame size comes from: `settings` (width and height settings), `camera` (fixed by the camera or its own file), `input` (the videos of the demo); `min`, `max`: `[width, height]` |
| `[[rates]]` | at least one: `pixel_format`, `width`, `height`, `fps`, `gb_per_hour`: the raw data per hour, for the disk plan before a night. `gb_per_hour` must be `width × height × bytes per pixel × fps × 3600 / 10⁹`, within 1 % (checked) |
| `[[settings]]` | the settings the driver takes, one table each (below); `pixel_format` always |
| `[[checks]]` | optional: the pre-flight checks the driver runs (below) |
| `save_file` | optional: the name of a `string` setting that has `files`: `configure --save FILE` writes such a file ([configure](#configure)) |
| `reset` | optional, `true`: `configure --reset` puts the controls of the camera back to their defaults first ([configure](#configure)); Campaign's ↺ Reset uses it |
| `dedicated_core` | optional, `true`: the program knows how to use a core of its own ([a core for the camera](#a-core-for-the-camera)) |
| `ram_mb` | optional, 16 to 1048576: the frame pool of a night when `--ram-mb` is not given, in MB (Basler: 4096; the drivers of `mldriver.py` take it, else 1024). Campaign shows it as the default of **RAM frame pool** |

A **setting** is what Campaign shows as one field, without knowing the camera:

| Key | Holds |
|---|---|
| `name` | the key in the settings file: a lower case letter, then lower case letters, digits, `_` or `-` |
| `label`, `help` | the field and its explanation (both required) |
| `type` | `int`, `float`, `enum`, `bool`, `string` |
| `default` | the value when the settings file does not give it (required, and checked as any value) |
| `unit` | optional: `us`, `dB`, `frames/s`, `px`... |
| `min`, `max` | optional, for `int` and `float` |
| `choices` | `enum` only, required: the values |
| `pattern` | optional, `string` only: a regular expression the whole value must match |
| `files` | optional, `string` only: the value names a file (relative: to the folder of the driver); a list of name patterns, relative to the folder of the driver, `["configs/*.pfs"]`. Campaign offers those files of the driver's folder and those saved from its page (`save_file`) |
| `applies` | `camera`: `configure` sets it in the camera (exposure, gain); `start`: read when frames start (size, rate, format) |

A **check** is a line of the pre-flight checks: `name`, `level` (`error` or `warn`: what a failure means) and `what`
(what it checks). The driver runs them with `check`.

### The settings file

A flat TOML table, one key per setting of the manifest, written by Campaign from the fields of the camera (a file of
its state folder; the night runner writes `camera_settings.toml` in the state folder of the night):

```toml
pixel_format = "Mono8"
width = 1280
height = 720
fps = 30.0
exposure_us = 40000
```

A setting not given takes its default. A name the manifest does not declare, a wrong type, a value out of range or
not in `choices` is refused (exit status 1) before the camera is touched. Campaign checks the values the same way
before it writes the file, with the same code (`mldriver.check_value`). A driver that has a file format of its own
(the `.pfs` of pylon) declares a `string` setting that names such a file.

Campaign also keeps **camera presets**, named sets of these settings
(`~/.config/meteorlink/camera_presets/<driver>/`, `campaign/campresets.py`): they are Campaign's, a driver never
sees them. A setting a newer manifest no longer declares is dropped when a preset is loaded.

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
| 1 | refused: usage error, a setting refused, no such camera, a program missing, a failed check. **No frame is written** in `--out` (empty folders may be: `basler_acquire` creates `recording/` before it opens the camera) |
| 2 | failed while recording: the frames written so far are good, the night did not go to its end (the frame size changed after the camera came back, for instance). The Basler driver also gives 2 when its program ends with any other status (a crash) |

The picture below follows one driver through time. Read the upper band first (the short commands before a night),
then the lower band from left to right (one `acquire` for the whole night), then its second row: how `acquire`
ended decides what the night runner writes in `run.json`.

![The life of a driver process: before a night, the short commands probe, check, configure and preview; during a night, acquire opens the camera, records, gets SIGTERM and exits with 0; the night runner then says refused, failed, interrupted or finished](../assets/diagrams/dev-driver-life.svg){ width="100%" }

A lost camera is not a failure: the driver says it in the log and opens it again every `--retry-s` seconds until the
end time.

**The answers are JSON on the standard output, the log goes to the standard error.** Campaign reads both outputs of
`probe`, `check` and `configure` together and keeps what lies between the first `{` and the last `}`: write no
brace in the log lines of these three commands. The night runner, when it waits for the camera after a reboot,
reads the standard output of `probe` alone.

### probe

The cameras the driver sees now, on stdout, in JSON:

```json
{"contract": 1, "driver": "v4l2", "cameras": [
  {"id": "/dev/v4l/by-id/usb-046d_HD_Pro_Webcam_C920_A1B2C3D4-video-index0", "model": "HD Pro Webcam C920",
   "serial": "A1B2C3D4", "simulated": false, "pixel_formats": ["Mono8"], "detail": "video0, serial A1B2C3D4"}]}
```

The id must not change when the camera is plugged again or the machine restarts: a night resumed after a restart
opens it by its id (a serial number, a link of `/dev/v4l/by-id`, a playlist and the name of a camera in it).

| Key of a camera | Holds |
|---|---|
| `id`, `model`, `serial` | always there (`serial` may be empty) |
| `simulated` | when missing, the one of the manifest |
| `name` | optional: a name the camera carries itself (the user-defined name of a Basler camera, the name of a demo camera in its playlist); the operator may give it another in Campaign |
| `width`, `height`, `fps` | optional: the size and rate of its frames when no setting sets them (the videos of a demo camera); Campaign scales the `[[rates]]` of the manifest to them for the disk plan |
| `pixel_formats`, `detail` | optional: its formats; a short text shown beside it |
| `problem` | optional: why it cannot be used now (no access to the device, for instance): Start refuses it, even forced |
| `alert` | optional, `error` or `warn`: the problem must also be said in the notification center of Campaign (a Basler camera on USB 2: a hardware fault to fix on the spot, not a setting) |
| `limits` | optional: what this camera takes of the settings (below) |

Campaign looks at the drivers again every 5 min outside a night (not while a preview or a configuration runs), and at
the driver of the night during a night. `probe` takes no camera another program is using (the Basler driver opens
each camera once, to read its `limits`, only when none records and when no other program holds it).

`limits` (optional, per camera): what this camera takes of the settings of the manifest, one entry per setting it
narrows. The fields of the camera, in Start and in the Viewer, follow it:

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

The checks of the manifest, run now, in JSON. Each result has the shape of the pre-flight checks of Campaign:
`{"name": ..., "level": "ok" | "warn" | "error", "detail": ...}`. Exit status 1 when one is at `error`. `codecs`: the
codecs of the manifest this machine can write now, the choices Campaign offers for the compression of the segments.

```json
{"contract": 1, "driver": "demo", "codecs": ["none", "zstd"], "features": ["fmdt_run", "segment_lines"], "checks": [
  {"name": "ffmpeg", "level": "ok", "detail": "/usr/bin/ffmpeg"},
  {"name": "playlist", "level": "error", "detail": "c.mkv is 48x24, the first video is 32x24: ..."}]}
```

`features`: what the program that records does beyond the files of contract 1. A driver that says none is a driver
of contract 1, as before.

| Feature | The program that records |
|---|---|
| `fmdt_run` | gives `FMDT_Session` the number of the run announced (**The run announced**, under [FMDT](#fmdt)) |
| `segment_lines` | writes a line of the log for each segment it opens ([the log](#the-log)) |

**The program says them itself**, and so does the session file (`driver_features`): `mldriver.py` for the drivers
it records for; `basler_acquire` in its `--help`, where `meteorlink-basler` reads them. A list written in the
manifest would say what the files of the repository do, not what the program built on this machine does: a
`basler_acquire` built before a feature existed must not be given it. For the same reason a driver of
`mldriver.py` that gives its own `acquire` (its own program records) says none until it gives its own `features`.
Nothing in Campaign asks for a feature yet; they are there for what it may only do with a driver that says more
than its files.

A check at `error` refuses the start of the night; one at `warn` is shown and the operator decides. When `check`
gives no JSON at all, Campaign shows one check `driver` at `error`, with the last line the driver wrote.

The checks of the machine (clock, GPS, disks, other programs holding the camera) stay in Campaign: they do not depend
on the camera.

### configure

Applies the settings of `applies = "camera"` to the camera and **changes nothing else**: no frame is read, no file is
written. Prints what the camera took (read back from it), in JSON. This is `--configure-only` of `basler_acquire`.

```json
{"contract": 1, "driver": "v4l2", "camera": "/dev/video0",
 "applied": {"auto_exposure": 1, "exposure_time_absolute": 400, "gain": 200}, "saved": null}
```

In Campaign this is **Apply & read back** of the panel Camera settings (Viewer), which shows `applied`. Campaign
refuses it while the camera records, and stops the preview of that camera first.

`configure --reset`, for a driver whose manifest has `reset = true`: first puts every control of the camera back to
the default the camera gives (the V4L2 driver: each control `v4l2-ctl --list-ctrls` lists with a `default`, the
automatic ones first, those they make inactive left as they are), then applies the settings; `"reset"` in the JSON
gives the controls changed, as read back. The ↺ Reset button of Campaign's camera panel empties the fields of the
settings that go into the camera (not a file of settings: the `.pfs` of a Basler camera is kept), then calls
`configure`, with `--reset` when the driver has it.

`configure --save FILE`, for a driver whose manifest has `save_file`: applies the settings in the same way, then writes
what the camera took into `FILE`, a file of the kind the setting `save_file` names (a `.pfs` for the Basler driver,
`--save-pfs` of its program); `"saved"` in the JSON gives its path. This is **Apply & save** of the camera panel:
Campaign puts the file in `~/.config/meteorlink/drivers/<driver>/` and lists it in that setting from then on.

### preview

Frames for the live view, **not a night**: `acquire` with other defaults, no
[FMDT](https://github.com/alsoc/fmdt), and only the newest segments left on the disk. Campaign gives a folder in RAM
(under `/dev/shm/meteor_preview`, or the folder of `campaign.py serve --preview-root`); the live view reads the
newest frame of the newest segment
(`meteorlink/recording/frames.latest_frame`). Campaign asks for 10 minutes by default, 30 at most, and runs one
preview per camera; it stops a preview with SIGTERM and removes its folder. A driver that ends in the first 1.5 s
is said to the operator with its last lines of error.

| Option | Default | |
|---|---|---|
| `--out DIR` | required | a folder in RAM (`/dev/shm/...`), written as the folder of a camera (below) |
| `--duration-min M` | 10 | a preview never runs for ever |
| `--segment-s S` | 2 | |
| `--keep N` | 2 | segments left on the disk: the newest N |
| `--status-s S` | 5 | |
| `--min-free-gb G` | 0.5 | |
| `--ram-mb MB` | 256 | |
| `--compress CODEC`, `--compress-level N`, `--retry-s S` | as `acquire` | Campaign passes the codec chosen in the page |

A preview has no `--fmdt-*` option.

### acquire

Records frames into `--out` until the end time, the end of the input, or SIGTERM / SIGINT.

| Option | Default | |
|---|---|---|
| `--out DIR` | required | the folder of the camera (`<night>/<camera>/`, created when missing): the driver writes in its sub-folders (below) |
| `--until YYYY-mm-ddTHH:MM:SS` | | UTC end time; or `--duration-min M`; neither: until SIGTERM, as the night runner does. Both, or an end in the past: refused |
| `--segment-s S` | 120 | seconds of frames per segment (Start: **Segment length (s)**, 10 to 3600 s) |
| `--status-s S` | 10 | seconds between two status lines. Campaign counts on 10 s (below) and never passes this option |
| `--min-free-gb G` | 20 | below this free space no segment is opened: the recording is paused (the FMDT feed goes on) and starts again, in a new segment, once the limit plus a margin is free (a tenth of it, 1 GB at least); the room is asked again every 10 s. A write the disk refuses for want of room pauses too; any other error of the disk stops the recording until the end of the launch. A driver of your own may start again or not: one that stays stopped until the end of the launch keeps the contract (Start: **Keep free on the disk (GB)**) |
| `--ram-mb MB` | the driver's (`ram_mb`) | frames waiting for the disk; when it is full a frame is lost (`overflow`). Basler: 4096 (about 50 s of Mono12p 1920 x 1200), the Python drivers 1024; a preview 256. Start: **RAM frame pool (MB)**, 64 MB to 80 % of the memory of the machine with 1.5 GB left for the rest (the driver's too) |
| `--retry-s S` | 5 | seconds between two tries to open a lost camera (the program of the Basler driver always waits 5 s) |
| `--compress CODEC` | `none` | `none`: `seg_*.bin`; `zstd` or `lz4`: `seg_*.binz`, lossless ([the format](../segment-format.md)). One of the `codecs` `check` gives: another is refused (exit status 1). Start offers the codecs of `check`, zstd first |
| `--compress-level N` | 1 | zstd level (1: fastest) or lz4 acceleration, 1 to 19. No field of Start sets it; `/api/start` takes `compress_level` |
| `--fmdt-fifo PATH` | | feed FMDT through this FIFO ([FMDT](#fmdt)); none: no feed (tests, preview) |
| `--fmdt-shift N` | from the format | right shift to 8 bits: `Mono8` 0, `Mono10` 2, `Mono12` 4 (the presets of Campaign: `auto`, 2 for `Mono12*`), `Mono16` 8 |
| `--fmdt-black V\|auto` | 0 | black level subtracted before the shift (raw units), or `auto`: the median of the frame, measured again every `--fmdt-black-period` s |
| `--fmdt-black-period S` | 1 | seconds between two measures of the automatic black level |
| `--fmdt-black-offset V` | 0 | added to the automatic black level (raw units; negative: more of the background is kept) |
| `--fmdt-black-sigma S` | 2 | the automatic black level is raised by S times the sky noise (1.4826 × the median absolute deviation, raw units)... |
| `--fmdt-black-noise-free N` | 8 | ... minus N levels of noise (in 8-bit levels) left for FMDT to see: `black = median + offset + max(0, S × noise / 2^shift − N) × 2^shift` |
| `--fmdt-backlog N` | 50 | frames waiting for FMDT; older ones are dropped (`dropped`) |

**What the night runner really passes:** `--out`, `--settings`, `--camera`; `--segment-s`, `--compress`,
`--compress-level`, `--min-free-gb` and `--ram-mb` when Start gave them; with FMDT, `--fmdt-fifo` and, from the FMDT
preset of the night, `--fmdt-shift`, `--fmdt-black`, `--fmdt-black-offset`, `--fmdt-black-sigma` and
`--fmdt-black-noise-free`. Never `--until` nor `--duration-min`: the runner stops the driver itself. Every other
option keeps the default of the driver, so these defaults are part of the contract.

## What `acquire` writes

**`--out` is the folder of one camera.** In a night of [layout 3](../users/night-layout.md) it is
`<night>/<camera name>/`: Campaign makes the night, names the folder after the camera and writes `night.json`; the
driver only fills the folder it is given (`recording/`, `acquisition/`, `config/`, `fmdt/live/`) and never looks
above it. This page calls that folder `--out`, or "the folder of the camera".

The first picture follows a night from left to right. For each moment, read the column downwards: what the night runner
does, what the driver must do then, and what is on the disk after it.

![acquire second by second: at 0 s the runner starts it and the driver opens the camera; at 8 s the night is running; every 10 s a status line; every 120 s a new segment; at the end SIGTERM, the last segment closed, the summary, exit 0](../assets/diagrams/dev-driver-seconds.svg){ width="100%" }

The second one follows one frame. Read it from the left: each frame the camera gives goes to the disk and to FMDT; the
boxes on the right are grouped by when the driver writes them.

![What a driver writes and when: once the session file and the settings; for every frame the segment, a row of its csv, the 8-bit frame for FMDT and a row of fmdt_index.csv; every 10 seconds a status line; at the end the summary](../assets/diagrams/dev-driver-data.svg){ width="100%" }

**The files**, each in its folder ([Night layout](../users/night-layout.md)), so that a night is in order from its
first second, even when everything stops in the middle:

| File, in `--out` | What |
|---|---|
| `recording/seg_<UTC>.bin` | frames as the camera gave them, back to back, `frame_bytes` each, no header ([Raw segments](../segment-format.md)); `seg_<UTC>.binz` with `--compress` |
| `recording/seg_<UTC>.csv` | one row per frame; its first line names [the columns](#the-csv-columns) |
| `acquisition/session_<UTC>.json` | one per start of `acquire`: the geometry and the settings (below) |
| `acquisition/summary_<UTC>.txt` | the summary block, also printed on stdout at the end |
| `acquisition/acquisition.log` | written by the launcher, not the driver: its stdout and stderr ([the log](#the-log)) |
| `config/camera_config.<ext>` | the settings as given, when `--settings` was (`.toml`, and the camera's own format: `.pfs`) |
| `config/camera_config_applied.<ext>` | the settings as the camera took them |
| `fmdt/live/fmdt_index.csv` | with `--fmdt-fifo`: one row per frame sent to FMDT; a header line at every start of `acquire` |
| `time/clock_sync.csv` | optional: pairs of the camera clock and the host clock (`basler_acquire` writes it) |

The driver creates the folders it writes in; the rest (`night.json` above `--out`, `time/` of the GPS and of
chrony, `config/fmdt_preset.json`, `config/camera.json`, `fmdt/live/<run>/` of FMDT, `ground_truth/`) is Campaign's.
The readers find every file through `meteorlink/recording/layout.py`.

`<UTC>` is `YYYYmmdd_HHMMSS.uuuuuu`, the time of the first frame of the segment (of the start, for the session file).
Three rules keep the files readable while they are written:

- **A segment and its `.csv` are created, never overwritten**, and grow in place, as the readers expect. A new pair
  starts with the first frame that comes `--segment-s` seconds after the first frame of the pair before.
- **Every frame reaches its file at once.** The live view of a night reads the newest frame of the segment being
  written: a driver that keeps frames in a buffer of its own shows a live image that jumps (on a disk with large
  blocks, frames that compress well reached the file 30 at a time: one image per second). `mldriver.py` writes a
  `.bin` without a buffer, and flushes a `.binz` after each frame and the `.csv` after each row. The rows of
  `fmdt_index.csv` are written the same way: the files of a program that was killed say every frame that was
  written and every frame that was sent to FMDT. Both programs do it (`basler_acquire` left the rows of the
  `.csv` and of the index in the buffer of the C library until the end of 2026). Nothing is synced row by row:
  after a power cut the last rows may be missing, as the last frames may be.
- **A state file is whole or absent.** `mldriver.py` writes the session file, the summary and
  `camera_config_applied.toml` under a hidden temporary name, then renames them. A `.binz` that was never closed (a
  crash) stays readable: its index is missing, the readers scan its frames.

### The `.csv` columns

The first line of the file is their names, in this order, separated by commas.

| Column | Holds |
|---|---|
| `Local_UT` | UTC time of the frame on the host clock (which chrony keeps right, from the GPS or from Internet), `YYYYmmdd_HHMMSS.uuuuuu`: the time every reader uses |
| `Hardware_BlockID` | the frame counter of the camera: a jump is a frame the camera lost (`gaps`). A camera without counter: the index of the frame |
| `Status` | `OK` |
| `Frame_Index` | the index of the frame since the start of `acquire`, 0, 1, 2... It counts every frame received: a hole in the `.csv` is a frame lost on the host side (`overflow`) |
| `Camera_Timestamp` | the camera's own clock, in ticks of `timestamp_tick_frequency`. A camera without clock: the host monotonic clock in ns |

### The session file

`session_<UTC>.json`: the readers need `width`, `height`, `pixel_format`, `frame_bytes`,
`resulting_frame_rate` (numbers or strings that read as numbers), and show `simulated` and `camera_model`. The
contract adds, for every driver:

| Key | Holds |
|---|---|
| `start_utc` | ISO time of the start |
| `driver`, `driver_contract` | the name of the driver, `1` |
| `driver_features` | the features of [check](#check) in effect in this session, as the program that wrote the file says them (absent: none; a preview writes no segment line) |
| `camera_id`, `camera_model`, `camera_serial` | as `probe` gives them; an id that is a path outside the night (a playlist of the demo) is written as its file name |
| `simulated` | of the camera (`Camera.simulated` in `mldriver.py`; the manifest gives the default of `probe`): a demo night says it here |
| `config` | the settings file as given, relative to the folder of the camera (`config/camera_config.toml`; `config/camera_config.pfs` for the Basler program) |
| `frame_rate`, `resulting_frame_rate` | asked, and given by the camera |
| `timestamp_tick_frequency`, `timestamp_source` | what `Camera_Timestamp` counts: `camera`, `kernel-monotonic`, `host-monotonic`, `simulated` |
| `segment_s`, `compression`, `compression_level` | |
| `fmdt_feed`, `fmdt_shift`, `fmdt_black`, `fmdt_black_offset`, `fmdt_black_sigma`, `fmdt_black_noise_free` | the FMDT feed: on or not, and its conversion to 8 bits |
| `ram_pool_frames` | the frames the pool holds |

The drivers of `mldriver.py` also write `settings` (the settings in use, as `camera_config_applied.toml`) and
`preview` (`true` for the session of a preview). A driver may add keys of its own (`basler_acquire` writes
exposure, gain, gamma).

### The log

The driver writes its log on **stderr**; whoever starts it appends stdout and stderr to
`<out>/acquisition/acquisition.log` (the night runner does, in the folder of the camera, after a line of its own
that names the launch and gives the whole command, `(II) night runner: launch <n> <name> <mode>: <command>`;
Campaign does for a preview). **Each line of the log is written whole, in one
write**: the file is appended to by the runner too, and a line cut in two is read as two lines that mean nothing.
A line that a power cut left without end is ended by the runner before the next start of the driver, with
` [cut short]`: what it says is not read as if it had been written whole.
Campaign parses two kinds of lines (`meteorlink/campaign/acqlog.py`):

```text
[2026-12-13T21:30:15Z] (II) camera HD Pro Webcam C920 SN A1B2C3D4 opened
[2026-12-13T21:30:15Z] (II) camera settings: HD Pro Webcam C920 SN A1B2C3D4 | 1280x720 Mono8 | ...
[2026-12-13T21:30:15Z] (II) segment seg_20261213_213015.412630.bin first=0
[2026-12-13T21:30:25Z] grabbed=250 gaps=0 err=0 overflow=0 | disk: written=250 (25.0 fps) free=812.4GB pool_free=1137/1137 | fmdt: on sent=250 dropped=0 queue=0 black=3(auto)
[2026-12-13T21:31:02Z] (EE) camera error: ffmpeg ended (exit 1) -> retry in 5 s
```

- A **message**: `[UTC] (II|WW|EE) text`. The line `(II) camera settings: ...` is shown in Monitor as the settings of
  the camera; the `(EE)` lines of the last 10 minutes are listed as recent errors, and the last ones are the error
  of a night that failed.
- A **status line**, every `--status-s` seconds while frames come: `grabbed` frames received, `gaps` frames the camera
  lost (from `Hardware_BlockID`), `err` frames received broken, `overflow` frames lost because the RAM queue was full,
  `written` frames written, the write rate, `DISABLED ` when segments are no longer written (an error of the disk: until the end of the launch), `PAUSED ` when
  they are not written for now (the disk is full: until there is room; a night asked to stop on a full disk ends once every line said so, with a free space under the limit, for 10 minutes), `free` GB on the disk of
  `--out`, `pool_free/pool` free places in the RAM queue; with an FMDT feed, `fmdt: on|OFF sent dropped queue
  black[(auto)] [noise]`. Counters count from the start of `acquire`. Campaign expects one every 10 s: with none for
  35 s it raises the error *no status line for N s (camera lost? acquisition stuck?)*. A frame that got no place
  in the RAM queue, or that came broken, still counts for the period: when every frame overflows, the status line
  is what says so.
- A **segment line** (feature `segment_lines`), a message of its own: `(II) segment <file> first=<Frame_Index>`, once
  for each segment `acquire` opens. `<file>` is the name of the segment with its extension (`.bin` or `.binz`),
  `first` the `Frame_Index` of its first frame. It is written once the pair before is closed and the two new files
  exist, before the second frame of the segment. It is the word of the program on which segments are its own, and
  in which order: a file of the folder that no line names holds no frame of this launch of the driver (a pair
  whose creation failed, which stops the recording, is left without a line), and a segment that a line names may
  hold none (the write of its first frame failed). A preview, which keeps its newest segments only, writes none
  (`basler_acquire --no-segment-lines`), and its session file does not list the feature. Monitor leaves these
  lines out of its messages; the Logs tab shows them.
- Anything else (the summary block, messages of a library) is shown as it is.

### Signals

| Signal | The driver |
|---|---|
| SIGTERM, SIGINT | stops reading frames, writes what waits in RAM, closes the segment and its `.csv`, closes the FIFO (FMDT sees the end of its input and writes its tracks), writes the summary, exits 0, within a few seconds |
| SIGUSR1 | closes the FIFO only: FMDT ends cleanly; the driver waits for the next run to be announced (**The run announced**, under [FMDT](#fmdt)); 1.5 s when nothing announces one, then for a new reader. The recording goes on. Nothing to do when no reader is connected. The runner sends it again while the run it wants ended is still there (every 3 s for half a minute, then every 10 s): a repeat that finds the FIFO closed must change nothing, neither the wait nor the session; a driver that opened the FIFO again for an FMDT slow to end closes it once more, and counts one more session. Not needed when `fmdt = false` |

The night runner sends SIGTERM once and waits. A driver still there 240 s later, or **Force the stop** in Campaign,
gets SIGKILL with everything it started (its process group). SIGUSR1 comes only once the driver has lived 5 s.

### Time

`Local_UT` is the host clock when the frame reached the driver: the latency of the camera and of its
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
  the Python drivers does it, and so does `basler_acquire`. A driver being written may say `fmdt = false`, so that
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
- **Never waits for a reader that stopped reading.** An FMDT that is stuck still holds the FIFO: it is neither slow
  nor gone. The FIFO stays non-blocking for the whole night, and a full FIFO is waited for in slices of 0.2 s,
  between which the driver goes on dropping the frames beyond `--fmdt-backlog` and sees SIGUSR1 and the end of the
  acquisition. In `basler_acquire` the frames that wait for FMDT hold places of the RAM pool of the disk: a
  write that blocked there emptied the pool (in under a minute with the 4 GB of a night), the recording stopped for
  a detection that was not running, and the program never ended (until the end of 2026). After 30 s without a byte
  taken the driver says it once, `(WW) FMDT has taken no frame for 30 s (stuck?): its frames are dropped, the
  recording goes on`, then `(II) FMDT takes frames again` if it does. On SIGUSR1 a reader that still takes bytes
  gets the frame being written to its end, as always (FMDT ends on a whole frame); one that took nothing for 2 s
  is left at once. When the acquisition ends, FMDT gets the frames that wait for it, but a reader that takes
  nothing for 2 s is left, and so is a slow one after 10 s: `(WW) FMDT does not take its last frames while the
  acquisition stops: FIFO closed`. A row of `fmdt_index.csv` is written only for a frame that went whole into the
  FIFO.
- **The mapping.** Each frame sent is a row of `fmdt/live/fmdt_index.csv`:
  `FMDT_Session,FMDT_Frame,Frame_Index,Hardware_BlockID,Local_UT,Camera_Timestamp,FMDT_Black`. `FMDT_Session` is the
  run of FMDT that reads (the run announced, below; else the readers are counted). A restart is a new session, its
  frames start at 0 again; the Viewer places the tracks of FMDT on the frames of the night with it. The header line
  is written at every start of `acquire` once the camera is open, also when FMDT never connects: what follows it is
  the block of this launch. The Viewer gives each block to the launch that began last before `Local_UT` of its
  first row.
- **The run announced.** Just before it starts a run of FMDT, the night runner writes its number (a whole number,
  from 1, one line) in `<fifo>.run`, the path of the FIFO with `.run` added. The run before has ended by then. The
  file is not there before the first run, and it is removed if it cannot be written. A driver should use it twice.
  After SIGUSR1, when the file holds a number, it leaves the FIFO closed until that number is greater than the
  session it closed, however long that takes: an FMDT that is slow to end still holds the FIFO, and a driver that
  opens it again too early gives the new stream to a reader that will never read it. And it takes the number as
  `FMDT_Session` of the reader that connects, when it is greater than its last session (else the last session plus
  one): the Viewer places the tracks of run *N* with the frames of session *N*, so the two must stay equal, also
  when a run ended before it ever read. The two drivers of MeteorLink do both. An FMDT that is still there ten
  minutes after its end was asked, and takes no processor time, is ended by the runner. Without the file (a driver
  started by hand), or in a driver that does not read it, the sessions count the readers and the wait is a fixed
  time, as before.
- **Restart with new settings**: SIGUSR1 (above). Campaign writes the new values for the night runner
  (`fmdt_live.json`), then signals it; the runner signals the driver.

Only the conversion to 8 bits depends on the format; the black level `auto` (median of the frame, smoothed) and the
noise margin (`--fmdt-black-offset`, `--fmdt-black-sigma`, `--fmdt-black-noise-free`) depend on nothing else. Both
`basler_acquire` and the Python library implement them; the values come from the FMDT preset of the night.
The library of the Python drivers takes `Mono8` frames only, and for them a fixed black level of 0 to 255.

## A core for the camera

A camera cannot wait: a frame that nobody takes is lost. On Linux the operator may give each camera a physical core
of its own (Machine, **Processor**, *Cores of the cameras*: **None**, **Automatic** or **Chosen**; off by default,
for the nights started after the choice). The driver has a part in it, and says so with `dedicated_core = true` in
its manifest.

![Machine, Processor: under Cores of the cameras, the row Dedicated cores with the buttons None, Automatic and Chosen, here on a machine of 4 cores, of which up to 2 can be given](../assets/screens/campaign-processor.webp){ width="100%" }

Follow the upper row of the picture from left to right, then look at what runs where.

![A core dedicated to a camera: the night runner takes a free core, starts the driver with METEORLINK_DEDICATED_CPUS, the driver moves its thread that takes the frames there, and everything else of MeteorLink stays on the other cores](../assets/diagrams/dev-driver-core.svg){ width="100%" }

1. The night runner takes a free core for its camera when the plan of the night asks for it and the manifest has
   `dedicated_core = true`. Automatic never gives the core of processor 0 and takes the fast cores first; two
   physical cores are never given.
2. It starts the driver with `METEORLINK_DEDICATED_CPUS`, the processors of that core: `3`, or `3,7` when the
   core shows as two processors.
3. **The driver moves there by itself**: the thread that takes the frames, before its library creates threads, so
   that they are there too. Every other thread (the disk, the FMDT feed) stays on the processors the program was
   started on. Without the variable there is nothing to do.
4. Every 5 s the runner keeps everything else of the night off the cores of the cameras: itself, FMDT, the GPS
   log, the packing of the FMDT logs and the other threads of the driver. Campaign moves its own threads too.
5. Once the driver has lived 8 s, the runner checks that one of its threads is on the core. When none is (a program
   built before this was added), it says so in its log and gives the core back.

Nothing here can stop a night: whatever fails, the night is recorded without a core of its own. Of the three
drivers only `basler` declares it (its program must have been built since the option exists); `mldriver.py` does
not read the variable.

## The drivers of this repository

| Driver | Written in | Built | Needs |
|---|---|---|---|
| `demo` | Python (ffmpeg decodes the videos) | nothing to build | ffmpeg and ffprobe; a playlist |
| `v4l2` | Python (ffmpeg, or the kernel through `ioctl` and `mmap`) | nothing to build | Linux; ffmpeg 5.1 or newer and ffprobe for the reader `ffmpeg`; `v4l2-ctl` to set a control |
| `basler` | Python (`meteorlink-basler`) around a C++ program (`basler_acquire`: pylon is a C++ SDK, and 25 frames/s of 1920 x 1200 in 12 bits is 86 MB/s to write without a loss) | on the machine, by the installer (step `basler-build`: `make -C drivers/basler basler_acquire`), again after a change of its sources; never copied from another machine | the pylon SDK (step `pylon`: looked for, never downloaded) |

A driver is one executable, the `binary` of its manifest: Campaign starts each one the same way
(`<binary> acquire --out NIGHT ...`), whatever its language. The three write `none`, `zstd` and `lz4` segments
(`check` says which ones on this machine) and feed FMDT.

### The demo driver

`drivers/demo/meteorlink-demo`: **cameras that play videos**. Its cameras are in playlists, TOML files; one file may
hold several cameras, each a `[[camera]]` with its `name` and its videos (of one size); each frame is decoded by
ffmpeg to 8-bit gray, paced at the frame rate, and written exactly as a real camera's. A whole demo night runs
without any camera, on Linux or macOS.

**To set up a demo camera:**

1. Have videos, in any format ffmpeg reads. Without a meteor video, make a test pattern of one minute:

    ```bash
    ffmpeg -f lavfi -i testsrc2=size=1280x720:rate=25 -t 60 -pix_fmt gray -c:v ffv1 pattern.mkv
    ```

2. Write a playlist, a `.toml` file, in `~/.config/meteorlink/drivers/demo/` (it stays there whatever is deployed):

    ```toml
    [[camera]]
    name = "Pattern"
    [[camera.video]]
    path = "/data/videos/pattern.mkv"
    ```

3. Check it by hand; the id of the camera is `FILE#NAME`, the whole path of the playlist then the name:

    ```bash
    D=drivers/demo/meteorlink-demo
    $D probe --search ~/.config/meteorlink/drivers/demo
    $D check --camera ~/.config/meteorlink/drivers/demo/pattern.toml#Pattern
    ```

4. Open Start: the camera is in the list **Camera**, marked simulated (press **Look again** when it is not there
   yet).

Everything a playlist may hold:

```toml
# the defaults of the cameras of this file
model = "Demo camera"   # written in session_*.json
fps = 25                # 0 or absent: the rate of the first video
loop = true             # after the last video, start again; false: the acquisition ends with the playlist
realtime = true         # paced at fps; false: as fast as ffmpeg decodes (tests)

[[camera]]
name = "Geminids east"         # letters, digits, space _ . -; 40 at most; one per file
# serial = "east"              # default: the name
[[camera.video]]
path = "videos/meteor_1.avi"   # relative to the playlist, absolute or ~/...: the videos may be anywhere
[[camera.video]]
path = "~/videos/meteor_2.avi"
repeat = 2                     # played twice in a row

[[camera]]
name = "Samples"
loop = false                   # a key of the camera wins over the one of the file
# every video of the folder, sorted by name (after its [[camera.video]], if any)
folder = "~/videos/samples"
pattern = "*.avi"              # optional: the names to take (default: the usual video files)
```

A `folder` is read each time the playlist is (when the cameras are listed, when a night starts): a video added to it
is in the next start. Hidden files are left out (the `._NAME` files a Mac leaves on a disk are not videos). Without
`pattern`, the files that end in `.avi`, `.mkv`, `.mp4`, `.mov`, `.m4v`, `.webm`, `.mpg`, `.mpeg`, `.ts` or `.y4m`
are taken.

A file of one camera may list its `[[video]]` at its top, without `[[camera]]` (the form of before; its id: the file,
its name: an optional `name` key).

**Where Campaign looks.** It passes two `--search` folders to the driver: first the folder of
`campaign.py serve --demo-playlists`, else the one of `$METEORLINK_DEMO_DIR`, else `drivers/demo/playlists/` (a
folder you create: none ships); then `~/.config/meteorlink/drivers/demo/`. A playlist with an error (two cameras of
one name, a video missing, videos of two sizes) is listed with its `problem`, never hidden; a `.toml` file that is
not a playlist is left out.

`drivers/demo/example-playlist.toml` is a commented example.

| Setting | Holds |
|---|---|
| `pixel_format` | `Mono8` |
| `fps` | 0: the `fps` of the playlist, else the rate of its first video, else 25 |
| `gain_db` | a digital gain, 0 to 24 dB, values clipped at 255 |

The frame size is the size of the videos. Its checks: `ffmpeg` and `ffprobe` are on the `PATH` (or named by the
variables `FFMPEG` and `FFPROBE`), and `playlist`: the playlist of `--camera` can be read, its videos exist and all
have one size.

The videos are paced so that their frames come as those of a camera, not as fast as ffmpeg can decode. Follow one frame
from left to right, then look at the lower band: what happens at the end of a video.

![How the demo driver paces a playlist: frame k is given at t0 + k / fps; early, the driver waits; late by 1 s or less, it catches up; later than that, the clock starts again; after the last video, loop decides whether the playlist starts again or the night is finished](../assets/diagrams/dev-driver-demo.svg){ width="100%" }

- `Camera_Timestamp` is a simulated clock (frame k at k / fps, in ns), `Hardware_BlockID` the index of the frame:
  never a gap.
- Each video that starts is a line of the log: `(II) demo: frame 1250 is frame 0 of video 2/3 meteor_2.avi`, so that a
  frame of the night can be traced to its video.
- `simulated = true`: a night of the demo driver says it in `session_*.json` and in `probe`.
- `serial` is the `serial` key of the camera, else its name (the name of the file, for a file of one camera); the
  name of a camera is unique in its file, and Campaign compares names without case.
- `probe` gives the size of the videos and the rate of the frames (`width`, `height`, `fps`): the disk plan of Start
  uses them.
- When ffmpeg falls more than 1 s behind the frame rate, the driver says it in the log (`(WW) demo: decoding slower
  than ...`) and the clock of the frames starts again.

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
  with its name and the serial of its USB device. A device the user may not read and write has a `problem` (*is the
  user in the group video?*).
- **limits** of each webcam (probe): `v4l2-ctl --list-ctrls`, which opens the device without taking it:
  `exposure_us` from the range of `exposure_time_absolute` or `exposure_absolute` (units of 100 us), `gain` from the
  control `gain`, `controls` the names of its other controls. A webcam without one of them, or v4l2-ctl missing, has
  it off, with why. `fps`, `width` and `height` from `v4l2-ctl --list-formats-ext` (discrete modes, those of a UVC
  camera): from the lowest to the highest the camera offers, its modes in `note`. A UVC camera takes only the rates
  of its list: asked another one, it gives the nearest (a camera of 15 or 30 fps gives 15 when asked 1).
- **Disk plan**: `probe` does not say the size and rate the device gives by itself, so while `width`, `height` or
  `fps` are left at 0 the disk plan of Start counts the first `[[rates]]` line of the manifest. Set them to get the
  rate of the mode asked.
- **Settings**: `reader`, `input_format` (what the device sends: `auto`, `yuyv422`, `mjpeg`, `gray`, `nv12`,
  `uyvy422`), `width`, `height`, `fps` (0: what the device gives by itself), `exposure_us` (0: left as the camera
  has it, often automatic; else manual exposure), `gain` (-1: left), `controls` (any other V4L2 control,
  `name=value,...`).
- **Checks**: `ffmpeg` and `ffprobe` (not needed with `reader = "direct"`), `v4l2-ctl` (a warning, and only when
  the settings ask for a control), `device` (it exists and the user may read it).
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
own, *basleracq*, and moved here with its history (`git subtree`). `basler_acquire` (called `basler_meteor_night` until
December 2026) does the acquisition;
`meteorlink-basler` turns the commands of the contract into its options and stays its parent (it passes on SIGTERM,
SIGINT, SIGUSR1, prunes the segments of a preview, and writes `config/camera_config.toml` once the camera is open).

| Contract | `basler_acquire` |
|---|---|
| `probe` | `--list`: the cameras pylon sees, none opened ([below](#how-the-basler-cameras-are-found)) |
| `limits` (probe) | `--limits --serial SN`: opens the camera to read its ranges ([below](#how-the-basler-cameras-are-found)) |
| `configure --settings F` | `--configure-only --serial SN --config <pfs> --gain --gamma --fps --pixel-format [--exposure-us]`; prints its line `(II) camera settings:` |
| `preview --out DIR` | `--night-dir DIR --segment-s 2 --duration-min M ...` |
| `acquire --out NIGHT ...` | `--night-dir NIGHT`, and the options of `acquire` under the same names (there is no `--retry-s`) |
| `--camera ID` | `--serial ID`; `emulator`: the pylon camera emulator (`PYLON_CAMEMU=1`, serial `0815-0000`, Mono8, no `.pfs`), for trying the driver without a camera |
| `codecs` | `none`, and `zstd`, `lz4` when built in (`--help` says `Codecs built in:`): zstd needs `libzstd-dev` when the program is built |
| `features` | the line `Contract features:` of `--help`; a program built before that line says none: build it again (`make -C drivers/basler`) |
| `preview` (segment lines) | `--no-segment-lines`, given only to a program that says `segment_lines` |
| `dedicated_core` | `true`: the program reads `METEORLINK_DEDICATED_CPUS` ([a core for the camera](#a-core-for-the-camera)) |

**Its settings:**

- `pfs`: the camera file of pylon, relative to `drivers/basler/`. The shipped ones are in `configs/`, for the
  acA1920-40um and the acA2040-55um (a bare name of a shipped one, as written before they moved, is found there).
  `auto`, the default: `configs/<model>_meteor.pfs` of the model of the camera when it is shipped, else none and an
  exposure of a whole frame.
- `pixel_format` (`Mono12p`, `Mono8`, `Mono12`, `Mono16`), `fps`, `exposure_us` (0: from the `.pfs`), `gain` (dB or
  `max`), `gamma`.
- `black_level` (-1: from the `.pfs`): the driver writes it in a copy of the `.pfs` (`with_black_level`), so it needs
  a `.pfs`.

**Its checks:** `program` (it is built), `camera` (the camera is seen, as `probe` lists it), `usb3` (it is on USB 3),
`usbfs` (`usbfs_memory_mb` is 1000 MB or more, or 0: no limit), `pfs` (the `.pfs` file of the settings exists).

`--night-dir` is what makes the program write the folders of the camera, and the keys of the contract in
`session_*.json` (`driver`, `simulated` for the emulator, `timestamp_source = "camera"`, `fmdt_feed`). Without it, the
program writes in `--out-dir`, as in the nights of layout 1.

The installer builds the program on the machine, for x86-64 or for ARM: pylon exists for both. On the ARM test
machine (Ubuntu 26.04) it is built against pylon 12.5. A real camera and a USB disk together may ask more current than the
ports of a small board give: use a powered USB hub. The program also builds on
macOS, where it has not been tried with a camera.

#### How the Basler cameras are found

`probe` must not disturb a camera that records: the answers of pylon are kept, and asked again only when it is safe.

- **The list** comes from `basler_acquire --list` (with `PYLON_CAMEMU=1`), which opens no camera. The id of a
  camera is its serial number in pylon, the one `--serial` opens. The emulator is last in the list.
- **The USB port and its speed** come from the USB devices of vendor `2676` in `/sys/bus/usb/devices`, matched by
  serial, or one on each side. Below 5000 Mb/s (USB 2) the camera has a `problem` and `alert = "error"`.
- **The list is kept** in `basler_cameras.json`, in `~/.cache/meteorlink/`. It is made again only when the Basler USB
  devices change, or after 10 min (30 s after a failure, or a list with fewer cameras than on USB).
- **Never while `basler_acquire` runs with a camera** (Campaign probes during a night): then the answer is the
  cameras of the cache still on USB.
- **Without the program**, or when pylon fails: the USB devices, by their USB serial.
- **The limits** are read once per camera, when the list is made, and kept with it: the camera is opened to read the
  ranges of `ExposureTime` and `Gain` (dB), its pixel formats, and the range of `BlackLevel` in each of them (the
  pixel format is set to read it, then put back; nothing else is written). A camera another program holds (pylon
  Viewer) has none until the next list. The frame rate and the gamma keep the bounds of the manifest.

## What Campaign asks of a driver

Each line is a moment of the life of a camera in Campaign, with the command behind it.

| Campaign does | With | Where |
|---|---|---|
| List the cameras (Start, Viewer) | `<driver> probe` of every driver of `drivers/` (at most 20 s, its answer kept 10 s); a camera is `driver:id` | `campaign/drivers.py` |
| Check the camera before a night | `<driver> check --camera ID --settings F` (at most 60 s): its checks become lines of the pre-flight checks, named `Camera: <check>` | `campaign/drivers.py`, `campaign/checks.py` |
| Apply the camera settings, without recording | `<driver> configure --camera ID --settings F [--reset] [--save FILE]` (at most 120 s) | `campaign/camera.py` |
| Show the camera before a night (live view) | `<driver> preview --camera ID --settings F --out <RAM folder> --duration-min M --compress C`; Campaign reads the newest frame | `campaign/camera.py`, `campaign/live.py` |
| Record a night | the night runner runs `<driver> acquire --out <night>/<camera> --settings F --camera ID --fmdt-fifo ...`, without an end: it stops the driver (SIGTERM) at the end of the night, which Monitor may move | `campaign/nightrun.py` |
| Follow the night | the pids of `run.json` (the night runner); the status lines of `acquisition.log`; `session_*.json`; `summary_*.txt` | `campaign/procs.py`, `campaign/night.py`, `campaign/acqlog.py`, `campaign/status.py` |
| Stop the night | `stop.json` and SIGTERM to the night runner, which passes SIGTERM to the driver | `campaign/nightctl.py`, `campaign/nightrun.py` |
| Restart FMDT with new settings | SIGUSR1 to the night runner, which sends SIGUSR1 to the driver: it closes the FIFO, FMDT ends, the runner starts it again | `campaign/fmdt.py`, `campaign/nightrun.py` |
| Know the settings, codecs, rates | the manifest (`driver.toml`), read by `drivers/common/mldriver.py` | `campaign/drivers.py` |
| Know that the camera stays there | `probe` again during the night, in the background (every 10 s, or ten times what the probe takes when that is longer: the status never waits for it): an error when a real camera is no longer seen | `campaign/checks.py`, `campaign/status.py` |

What the folder of a camera holds is generic: [raw segments](../segment-format.md), their `.csv`, `session_*.json`,
`acquisition.log`. The readers of MeteorLink (Viewer, Catalog, `meteorlink.recording.formats`) never ask which camera
wrote them.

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
`night.json` at the root of the night is written by the first one (an atomic rename, a temporary file each). With
the processor mode *Performance during nights*, Campaign sets the processor just before it starts the runner.

**Each start of the driver is a launch, and has its record.** Before it starts the driver, the runner writes
`acquisition/launch_<n>.json` (whole under another name, given to the disk, then put in place): the number of the
launch, its name, its mode (`full`: everything recorded is kept, the only one for now), the id of the boot of the
machine, and the sizes of `acquisition.log` and of `fmdt/live/fmdt_index.csv` at that moment (a last line of the log
that has no end is ended first). Then it writes the
start line of the launch in the log, starts the driver in a process session of its own, and completes the record:
the session of the driver, the runs of FMDT (the first 500 of a launch: when the runner started each one and saw
it ended, by the clock that never steps, and how: `ended`, `killed` by the runner, `not started`), whether FMDT is
asked to look (`on`, `off`, `paused`, `given_up`), and the end of the launch (`closed`) once nothing of that session
is left. The record of a launch before is closed then too. A driver that still lives, or of which nothing says it
ended, is named in the new record (`alive_before`); so is, with `unrecorded_before`, a driver that was started in
this folder without a record (a launch whose record could not be written, a night started by a version before
these records) and that no restart of the machine is known to have ended. Nothing written during such a launch is
taken as proven. Nothing that is wrong with these records keeps a night from recording.
`meteorlink/recording/launches.py` reads them: the segments of a launch are those its driver announced in its part
of the log ([the log](#the-log)), when that part holds its start and no other, and no driver started before may
still have been writing. What cannot be told is never taken as proven. A driver has nothing to do for it.

The picture shows a night from the click on Start to its end, with the states of the runner:

![The cycle of a night: Start, the pre-flight checks, the plan, the states of the night runner, and the resume in the same folder after a crash, or after a restart of the machine when that was asked at Start](../assets/diagrams/night-cycle.svg){ width="100%" }

Everything goes through files of `<state>/nights/<runner>/` (`~/.local/state/meteorlink/nights/east/`), written
atomically (`<state>/night/`: the one runner of before, still read):

| File | Written by | What |
|---|---|---|
| `plan.json` | Campaign, at the start | the night to record ([its keys](#the-keys-of-the-plan)) |
| `run.json` | the runner | its state: `plan_id`, `status` (`starting`, `running`, `stopping`, `finished`, `refused`, `failed`, `interrupted`), `boot_id`, `launch` and `launches`, the `pids` (runner, driver, FMDT, GPS), `waiting`, `end`, `ended_by`, `disk_full_at` (when a paused recording would stop the night), `error` and `error_id` (of a failure, or of a night `finished` for its full disk), `events` (resumed after a crash or a reboot), `fmdt` (`state`, `run`, `params`, `quick_failures`) |
| `stop.json` | Campaign (Stop) | the night is to end; with SIGTERM to the runner |
| `fmdt_live.json`, `fmdt_paused` | Campaign (Monitor) | new FMDT values, FMDT stopped; with SIGUSR1 to the runner |
| `end_override.json` | Campaign (Monitor) | another end of the night, earlier or later: the runner reads it all along |
| `camera_settings.toml` | the runner | the settings file given to the driver |

The failures the operator has seen (the bell) are in one file for every runner, `<state>/nights/acknowledged.json`.

The runner, in order: checks (the driver and FMDT are there, the disk of `--out` is mounted: an internal or an
external disk may hold a night, a folder whose disk is not mounted is refused); `night.json` of the night and the
folders of the camera; `config/fmdt_preset.json` (a copy of the
preset) and `config/camera.json` (which camera, by its name); the settings file; the clock (chrony synchronized,
unless forced or simulated; on a resume it waits up to 10 min; `time/chrony_start_<launch>.txt`); the FIFO; the core
of the camera, when one is asked ([a core for the camera](#a-core-for-the-camera)); the
time log when the plan asks for it (`gpspipe -w` into `time/gps_<launch>.json`, and the clock as chrony sees it
every minute in `time/chrony_<launch>.csv`: [the time log](../users/night-layout.md#the-time-log)); the driver
(`acquire`, its stdout and stderr appended to `acquisition/acquisition.log`, in a process group of its own, in the
folder of the driver); then FMDT, on its first turn (`fmdt-detect --vid-in-dec RAW-STREAM --vid-in-path <fifo>`, its
run in `fmdt/live/<launch>_run_<N>/`, its per-frame logs on the internal disk). The night is `starting` until the
driver has lived 8 s, then `running`: a driver that refuses at once makes the start fail in the page. Its own log is
`acquisition/night_runner.log`.

- **FMDT** is started again each time it ends while the driver runs. An end after less than 60 s, not asked for, is a
  quick failure: after the k-th in a row the next start waits 2^k s; at the 5th FMDT is **given up** (`fmdt.state =
  "given_up"`, an error in Campaign until acknowledged); SIGUSR2 to the runner (Monitor, **↻ Try FMDT again**) tries
  again. Its options: the 4 settings (of the live values, else the preset), the live options, the numeric `more` of
  the preset, then its options; FMDT keeps the first occurrence of an option. `fmdt_shift = "auto"` is 2 for the
  `Mono12*` formats, else the driver's. FMDT is never asked for a clip of the meteors
  ([Campaign: how it works](campaign-internals.md#fmdt-writes-no-clip-of-the-meteors)).
- **The driver** ends with status 0 at its end time: the night is `finished`. Status 1 within its first 8 s of the first
  launch: `refused`. Any other end that nobody asked for (status 1 or 2 later, a crash, a signal): `failed`, with the last `(EE)` lines of
  its log as the error. After a Stop, at the end time or when the runner stops it for a full disk, the night is `finished` whatever the status; but for a Stop
  the outcome gives the exit code. A driver that ends by itself with status 0 before the end time (the end of its
  input: a file played to its end) gives a night `finished` too, `ended_by: driver` in `run.json`; under a schedule
  (*Multiple nights*) that night is started again while the night lasts, as one that failed (`driver_ended` in `run.json` is when the driver ended: FMDT ends after it). The runner never starts a failed driver again; Campaign raises **THE NIGHT STOPPED** as an
  error (`refused` too), repeated by sound until acknowledged. What decides is how the driver ended: a stop or a
  shutdown that comes while FMDT finishes changes nothing.
- **Stop**: SIGTERM to the driver (it closes its segments and the FIFO), FMDT is given up to 180 s to write its
  tracks, chrony is recorded at the end. A second SIGTERM (Campaign sends
  it only for **Force the stop**: a second plain Stop, from another page, signals nothing), or the driver still there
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
  restarts it; a runner started by hand on the same state stops first the driver, FMDT and `gpspipe` of the last
  launch, when they still run (checked by their command line). **Reboot**: another `boot_id`; with
  `restart_after_reboot` the runner resumes until the end of the night (the one set in Monitor, else the planned
  one; if it is not past), else the night is `failed` (an error: it was not restarted). A shutdown (SIGTERM from
  systemd, no `stop.json`) is `interrupted`.
- **On a resume** the runner waits, saying so in `run.json` (`waiting`, shown in Monitor): for the folder of the night
  on its disk (up to 15 min: after a reboot, Campaign mounts the disk when it starts), then for the camera in
  `<driver> probe` (up to 5 min: USB after a reboot), then for the clock (up to 10 min, then records anyway). The
  disk or the camera not there in time, or the end of the night first: `failed`, with why. A stop meanwhile ends it.
- **The per-frame logs of FMDT** of a run that has ended are packed into `fmdt/live/<run>/frame_logs.logz`
  (`tools/logz.py pack-night --run --remove-logs`: verified, then the frame files removed from the internal disk), one run at a time at a low
  priority. At the end of the night the runs left go to a process of their own (a transient systemd unit
  `meteorlink-pack-<runner>-<launch>`), so that the runner ends at once; at the next launch in the same folder (a resume or
  a new Start), the runs of the launches before that are not packed yet are packed first.
- **A driver with `fmdt = false`**: the night records without FMDT (`fmdt.why_off`), a warning in Campaign.

The restarts of FMDT and the end of a night (what is waited for, how the status is chosen) are drawn in
[Inside Campaign](campaign-internals.md).

`dev/test_nightrun.py` runs the runner with fake drivers and a fake FMDT: end of the night, stop, failure, refusal,
the FMDT crash loop, live values and pause, a crash of the runner, a reboot (with a disk and a camera that come late,
or a disk that never comes), a stop while waiting, a shutdown, the end moved from Monitor, two cameras at once, the
packing of the per-frame logs, the time log.

### The keys of the plan

| Keys | Hold |
|---|---|
| `plan_id`, `runner`, `created`, `boot_id` | which plan, for which runner, written when |
| `out`, `layout`, `night` | the folder of the camera; 3, or none for a custom output folder; the night |
| `camera`, `camera_name`, `camera_key`, `camera_label`, `camera_model`, `camera_serial` | the camera |
| `driver` | `name`, `binary`, `probe_args`, `dedicated_core` |
| `until` / `duration_min` | the planned end |
| `settings`, `compress` | the settings of the camera, the codec |
| `segment_s`, `min_free_gb`, `ram_mb`, `compress_level` | when the start gave them |
| `disk_full` | `stop` when the night is to stop on a full disk; absent: the recording waits for room |
| `cores` | the choice of Machine, Processor, at the start |
| `mount` | the mount point of the disk of the night: the runner waits for it after a reboot |
| `force`, `restart_after_reboot` | two choices of the start: record even when the clock is not synchronized; resume after a reboot |
| `simulated`, `rate_gb_h` | whether the camera is simulated; its raw data per hour |
| `time_log` | whether to keep the time log (`gps_log` in the plans of before); `clock_log_s`, its period, 60 s, is read but written by nothing yet |
| `fmdt` | `enabled`, `bin`, `logs_dir`, the whole `preset`, `why_off` |

## Generic or camera-specific

| Generic: in Campaign or in the shared library | Camera-specific: in the driver |
|---|---|
| The night folder, its layout, its manifest (`night.json`) | Finding the cameras (`probe`): USB ids, pylon, `/dev/video*` |
| Clock, GPS, disks, pre-flight of the machine | The pre-flight of the camera: its program, its device, its access rights |
| Start, stop, end time: the night runner and its systemd unit | Opening the camera, applying settings, reading back what it took |
| FMDT: the FIFO, starting and restarting it, presets | Converting a frame to 8 bits (only the format matters) |
| The format of the segments, `.csv`, `session_*.json`, status lines, summary | The frame counter and the clock of the camera |
| The fields of the camera, built from the manifest | The camera's own files (`.pfs`) |
| The live view, black level, compression estimate (from the segments) | Reconnection after the camera was lost |
| Viewer, Catalog, readers | Moving its thread that takes the frames to the core it is given |

## Event cameras

An event camera (Prophesee, for instance) gives no frames: it gives a stream of events (x, y, time, polarity), each
pixel on its own, at rates that change with the scene. Nothing of `seg_*.bin`, `frame_bytes` or the RAW-STREAM of FMDT
fits it. Contract 1 is for **frames** (`kind = "frames"`); an event camera will need another kind, another recording
format and its own detection. It will be a contract 2 when samples or a specification are at hand.

## Where the contract comes from

MeteorLink Campaign was first written around one camera: a Basler acquired by
`basler_meteor_night` (now `basler_acquire`) and started by a shell script, `run_night.sh`. The contract was written from what Campaign
expected of that program, so that the Basler acquisition became a driver without changing a byte of what a night
holds.

A demo night first went through the Pylon camera emulator: Campaign extracted every frame of the demo
videos to PNG, wrote a `.pfs` for the emulator, and `run_night.sh` ran `basler_meteor_night` with `PYLON_CAMEMU=1
--serial 0815-0000`. The demo driver replaced all of this: no pylon, no PNG folder, no `.pfs`, the videos read as they
are. The **demo mode of Campaign is gone**: the demo is one camera of the list, and Campaign drives it exactly as a
real one (configure, preview, acquire, FMDT, Viewer). What the demo mode did besides acquiring, the offline FMDT
markers of the demo videos and their own ground truth (`demo_videos.json`), went with it, on purpose: nothing is kept
that only a demo does. A demo night is recorded, then replayed and labelled as any night (marked *simulated*).

## Open questions

- **A driver in another language** must re-implement the generic part (segments, status lines, FMDT feed). If there
  are many, a small C library next to `drivers/basler/segz.hpp` would be the shared part.
- **Controls without v4l2-ctl.** The direct reader could set the V4L2 controls itself (`VIDIOC_QUERYCTRL`,
  `VIDIOC_S_CTRL`), so that a webcam needs nothing installed at all.
