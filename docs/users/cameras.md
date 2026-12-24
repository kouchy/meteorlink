# Cameras and dependencies

Which cameras MeteorLink Campaign records, what each needs, and the programs and packages the two applications use.

| You have | Read |
|---|---|
| no camera yet, or you want to try everything first | [The demo camera](#the-demo-camera) |
| a USB webcam | [Camera drivers](#camera-drivers): the driver `v4l2` needs nothing more than the installer brings |
| a Basler camera | [Basler cameras](#basler-cameras) |
| another kind of camera | [Writing a driver](../dev/camera-drivers.md#writing-a-driver) |

## Camera drivers

A camera is driven through a **camera driver**: a separate program that follows one contract (probe the cameras,
apply settings, preview, acquire a night into raw segments, feed [FMDT](https://github.com/alsoc/fmdt)), described in
[Camera drivers](../dev/camera-drivers.md). Each driver is a folder of `drivers/` with a manifest (`driver.toml`).
Campaign lists the cameras every driver sees; several can record the same night, each in its own folder, named
after the camera (the name you give it in Viewer). Another kind of camera is added by
[writing a driver](../dev/camera-drivers.md#writing-a-driver), without changing Campaign.

| Driver | Cameras | Pixel formats | Where it runs, and its state |
|---|---|---|---|
| `basler` (`drivers/basler/`) | Basler monochrome cameras, through pylon | `Mono12p`, `Mono8`, `Mono12`, `Mono16` | Linux, x86-64 and ARM64 (pylon exists for both). **Used for the Geminids 2026** on an Intel mini PC. Built by the installer (step `basler-build`); the pylon camera emulator is listed as a simulated camera |
| `v4l2` (`drivers/v4l2/`) | any camera Linux sees as `/dev/videoN`: UVC webcams and others, read by ffmpeg or directly (V4L2 system calls: frames lost by the device counted, kernel time stamps) | `Mono8` (the gray of the frames) | Linux. Tried on two USB webcams with the ffmpeg reader; the direct reader is tested without a webcam so far |
| `demo` (`drivers/demo/`) | **simulated**: videos played as if a camera gave them, listed in a playlist | `Mono8` | Linux, macOS. The demo of Campaign, and the camera of the nights recorded on the Raspberry Pi 5 |

The drivers `v4l2` and `demo` need Python 3.11 or newer and ffmpeg (5.1 or newer for `v4l2`; its direct reader needs
no ffmpeg); `v4l2` needs `v4l2-ctl` (package `v4l-utils`) to set exposure, gain or other controls. Every driver feeds
FMDT in real time, and writes raw segments (`.bin`) or compressed ones (`.binz`, zstd or lz4) as chosen in Start,
where lossless zstd is the default when the driver can write it on this machine. A night
recorded by the demo driver is marked `simulated` in its `session_*.json`.

The hours a disk holds, shown in Start and in the pre-flight checks, come from the data rate of the camera: the
rates of the manifest, scaled to the size and frame rate asked in the settings, or to those the camera says it has
(the videos of a demo camera). For a webcam whose size and rate are left to the device, the estimate is that of
the first rate of the manifest: set the size and the rate to get the real one.

!!! info "x86-64 and ARM64"
    Campaign runs on a PC (x86-64) and on an ARM64 board; the programs that are compiled are built on the machine
    by the installer. On a **Raspberry Pi 5**, the nights recorded so far are those of the demo
    camera. The Basler driver is built there too, but no real camera has recorded a night on it yet:
    [what was tried](install-rpi5.md). The USB ports of a Raspberry Pi give little current: plug a
    disk and a camera into a hub that has its own power supply.

## The demo camera

The demo camera plays videos as if a camera gave them, through the whole chain: raw segments, detection, clips,
Monitor, Viewer. Use it to learn the pages, to try a machine, or to show MeteorLink without a sky. It needs ffmpeg
(installer step `more-packages`).

A camera of the demo driver is a **playlist**: a TOML file that lists videos.

1. Put the videos on the machine. Any format ffmpeg reads; the videos of one camera all have the same size.
2. Write the playlist, in `~/.config/meteorlink/drivers/demo/`. The smallest one:

    ```toml
    [[camera]]
    name = "Geminids east"          # its name in Campaign

    [[camera.video]]
    path = "videos/meteor_1.avi"    # relative to this file, absolute, or ~/...
    ```

3. In the **Start** tab, click **Look again**: the camera is in the list. A playlist with a mistake is listed too,
   with what is wrong.

| Key | Means | Default |
|---|---|---|
| `[[camera]]`, `name` | one camera; a file may hold several, each with its name (letters, digits, space `_` `.` `-`; 40 at most) | |
| `[[camera.video]]`, `path`, `repeat` | one video, played `repeat` times in a row | `repeat = 1` |
| `folder`, `pattern` | every video of a folder, sorted by name, read again at each start; `pattern` keeps the names that match (`"*.avi"`) | the usual video files |
| `fps` | frames per second given | the rate of the first video |
| `loop` | start again after the last video; `false`: the acquisition ends with the playlist | `true` |
| `realtime` | paced at `fps` as a camera; `false`: as fast as ffmpeg decodes | `true` |
| `model`, `serial` | written in the files of the night | `Demo camera`, the name |

`fps`, `loop`, `realtime` and `model` may be written at the top of the file, for all its cameras.
`drivers/demo/example-playlist.toml` is a commented example. Campaign reads the playlists (`*.toml`) of two folders:
`~/.config/meteorlink/drivers/demo/`, where they stay whatever is updated, and `drivers/demo/playlists/` of
MeteorLink, or in its place the folder given to `campaign.py serve --demo-playlists`.

In Start, the demo camera has three settings: the pixel format (`Mono8`), the **frame rate** (0: that of the
playlist) and a **digital gain**. A first night, command by command:
[step 10 of the Raspberry Pi page](install-rpi5.md#10-a-first-night-with-the-demo-camera), which is the same on any
machine. See also [Without a camera](campaign/start.md#without-a-camera).

## Basler cameras

The driver `basler` records **Basler monochrome cameras** through the Basler **pylon** SDK, with the acquisition program
`basler_meteor_night` (`drivers/basler/`). Each frame is written as it came from the camera, without any loss,
in [raw segments](../segment-format.md), with its hardware time stamp.

To use one:

1. Install the pylon SDK ([how](install-campaign.md#2-install-the-sdk-of-the-camera-if-it-needs-one)): the package
   for x86 64 bit on a PC, for ARM 64 bit on an ARM board.
2. Run the installer steps `basler-build` (it builds `basler_meteor_night`) and `usbfs` (more USB memory, which a
   USB 3 camera needs): `install/install.sh --profile campaign --only pylon,basler-build,usbfs`.
3. Plug the camera into a **USB 3** port, with a USB 3 cable: on USB 2 it cannot carry its frames.

| Camera | Status | Settings file |
|---|---|---|
| Basler ace acA1920-40um (USB 3, 1920 × 1200, IMX249) | **used for the Geminids 2026** | `configs/acA1920-40um_meteor.pfs` |
| Basler ace acA2040-55um (USB 3, 2048 × 1536) | settings written; MeteorLink has not recorded a night with it. The demo videos come from this model (Geminids 2025, recorded with other software) | `configs/acA2040-55um_meteor.pfs` |
| Other Basler monochrome cameras (pylon) | should work: to be tried | a `.pfs` of your own |

The *Camera file (.pfs)* setting of the Start tab is `auto` by default: the file of the model of the camera when
MeteorLink ships one (`configs/<model>_meteor.pfs`), else none. Without a `.pfs` nor an exposure given, the exposure
is the whole period of a frame at the rate asked (40 000 µs at 25 frames/s). Choose another file in the list, or
type the path of your own.

Pixel formats offered by the Start tab (those the camera has among them):

| Format | Bits | Raw data rate (acA1920-40um, 1920 × 1200 at 25 frames/s) |
|---|---|---|
| `Mono12p` | 12, packed (two pixels in three bytes) | about 311 GB per hour |
| `Mono8` | 8 | about 207 GB per hour |
| `Mono12`, `Mono16` | 12 or 16, in two bytes | about 415 GB per hour |

These are rates before compression; the Start tab measures what lossless compression saves on the sky of the
moment. The acquisition program also accepts `Mono10` and `Mono10p` on its command line; FMDT always
reads 8 bits, the right shift (`--fmdt-shift`) is chosen from the format.

The Basler driver is the one that knows how to keep a **dedicated core** for the frames of a camera (**Machine →
Processor**, *Cores of the cameras*; off by default). After an update that brings it, build the driver again:
`install/install.sh --profile campaign --only basler-build`, and answer `y`.

!!! info "Other kinds of sensors"
    The **Catalog** and the replay also read recordings made by other systems: the FF files of the **RMS** network
    and **videos** (any format ffmpeg reads). MALBEC, Watec and event cameras (Prophesee) are planned: see
    [Formats](formats.md). An event camera does not fit the frame contract of the drivers: it will need its own.

## Programs

| Program | Needed by | What for |
|---|---|---|
| Python 3.11 or newer | both | the servers and every tool (3.14 or newer, as on Ubuntu 26.04: zstd built in) |
| Basler pylon SDK | driver `basler` | Basler cameras only (under the Basler licence: never downloaded by the scripts) |
| `basler_meteor_night` (`drivers/basler/` of this repository, built by the installer) | driver `basler` | the acquisition of a Basler camera |
| ffmpeg (5.1+), v4l-utils | drivers `demo`, `v4l2` | decode the videos, read the webcam; set its controls (`v4l2-ctl`) |
| FMDT | Campaign, Catalog (runner) | meteor detection in real time, and again later on request |
| `fastpix.so` (`meteorlink/recording/`, built by the installer step `decoder`) | optional, both | the slow steps of the decoding of a frame for the viewer, in C. Without it Python does the same work, more slowly |
| chrony, gpsd (`gpspipe`) | Campaign | the clock, following a GPS receiver or Internet servers: the time of every frame, and the time log of a night |
| systemd (user units) | Campaign | the night runner of each camera, apart from the page; without it the runner still starts, but is not restarted after a crash or a reboot |
| ffmpeg, ffprobe | optional | the videos of the Catalog (mp4 of an extract) and the video reader |
| nginx (or Apache) | Catalog in production | HTTPS, login (LDAP), limits per address: [Security](security.md) |

On the field machine, the installer installs or builds what Campaign uses, except the pylon SDK:
[what is required, and what is not](install-campaign.md#what-is-required-and-what-is-not).

## Python packages

Beyond the standard library, from `requirements.txt`:

| Package | Needed for |
|---|---|
| `numpy` | sounds of the dashboard, composite thumbnails of the Catalog, fast frame reading |
| `zstandard` | compressed segments (`.binz`) before Python 3.14 |
| `lz4` | optional: write lz4 segments (they are read without it, slowly) |
| `ldap3` | Catalog with accounts: the groups of a login |

Next, with the camera plugged in: [focus and frame it](campaign/prepare.md#focus-and-frame-the-camera-preview).
