# Cameras and dependencies

## Camera drivers

A camera is driven through a **camera driver**: a separate program that follows one contract (probe the cameras,
apply settings, preview, acquire a night into raw segments, feed FMDT), described in
[Camera drivers](../dev/camera-drivers.md). Each driver is a folder of `drivers/` with a manifest (`driver.toml`).
Campaign lists the cameras every driver sees; several can record the same night, each in its own folder, named
after the camera (the name you give it in Camera / Replay). Another kind of camera is added by
[writing a driver](../dev/camera-drivers.md#writing-a-driver), without changing Campaign.

| Driver | Cameras | Pixel formats | Platforms | Status |
|---|---|---|---|---|
| `basler` (`drivers/basler/`, formerly *basleracq*) | Basler monochrome cameras, through pylon | `Mono12p`, `Mono8`, `Mono12`, `Mono16` | Linux (macOS: builds, not tried with a camera) | **used for the Geminids 2026**; built by the installer (step `basler-build`); the pylon camera emulator is listed as a simulated camera |
| `v4l2` (`drivers/v4l2/`) | any camera Linux sees as `/dev/videoN`: UVC webcams and others, read by ffmpeg or directly (V4L2 system calls: frames lost by the device counted, kernel time stamps) | `Mono8` (the gray of the frames) | Linux; macOS through AVFoundation, for a trial only | written and tested without a real webcam |
| `demo` (`drivers/demo/`) | **simulated**: videos played as if a camera gave them, listed in a playlist | `Mono8` | Linux, macOS | written and tested: the demo of Campaign |

The drivers `v4l2` and `demo` need Python 3.11 or newer and ffmpeg (5.1 or newer for `v4l2`; its direct reader needs
no ffmpeg); `v4l2` needs `v4l2-ctl` (package `v4l-utils`) to set exposure, gain or other controls. Every driver feeds
FMDT in real time, and writes raw segments (`.bin`) or compressed ones (`.binz`, zstd or lz4) as chosen in Start,
where lossless zstd is the default when the driver can write it on this machine. A night
recorded by the demo driver is marked `simulated` in its `session_*.json`.

The hours a disk holds, shown in Start and in the pre-flight checks, come from the data rate of the camera: the
rates of the manifest, scaled to the size and frame rate asked in the settings, or to those the camera says it has
(the videos of a demo camera). For a webcam whose size and rate are left to the device, the estimate is that of
the first rate of the manifest: set the size and the rate to get the real one.

The cameras of the demo driver are **playlists**: TOML files that list videos, or a folder of videos
(`folder`, `pattern`), in `~/.config/meteorlink/drivers/demo/` or the folder given to
`campaign.py serve --demo-playlists`. `drivers/demo/example-playlist.toml` is a commented example; see
[Without a camera](campaign/night.md#without-a-camera).

## Basler cameras

Campaign records **Basler monochrome cameras** through the Basler **pylon** SDK, with the acquisition program
`basler_meteor_night` (`drivers/basler/`, formerly the repository *basleracq*). Each frame is written as it came from the camera, without any loss,
in [raw segments](../segment-format.md), with its hardware time stamp.

| Camera | Status | Settings file |
|---|---|---|
| Basler ace acA1920-40um (USB 3, 1920 × 1200, IMX249) | **used for the Geminids 2026** | `configs/acA1920-40um_meteor.pfs` |
| Basler ace acA2040-55um (USB 3, 2048 × 1536) | settings written, not tried at night | `configs/acA2040-55um_meteor.pfs` |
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

!!! info "Other kinds of sensors"
    The **Catalog** and the replay also read recordings made by other systems: the FF files of the **RMS** network
    and **videos** (any format ffmpeg reads). MALBEC, Watec and event cameras (Prophesee) are planned: see
    [Formats](formats.md). An event camera does not fit the frame contract of the drivers: it will need its own.

## Programs

| Program | Needed by | What for |
|---|---|---|
| Python 3.11 or newer | both | the servers and every tool (3.14 or newer: zstd built in) |
| Basler pylon SDK | Campaign | the camera (under the Basler licence: never downloaded by the scripts) |
| `basler_meteor_night` (`drivers/basler/` of this repository, built by the installer) | Campaign | `basler_meteor_night`: the acquisition |
| ffmpeg (5.1+), v4l-utils | drivers `demo`, `v4l2` | decode the videos, read the webcam; set its controls (`v4l2-ctl`) |
| FMDT | Campaign, Catalog (runner) | meteor detection in real time, and again later on request |
| chrony, gpsd (`gpspipe`) | Campaign | the clock, following a GPS receiver or Internet servers: the time of every frame, and the time log of a night |
| systemd (user units) | Campaign | the night runner of each camera, apart from the page; without it the runner still starts, but is not restarted after a crash or a reboot |
| ffmpeg, ffprobe | optional | the videos of the Catalog (mp4 of an extract) and the video reader |
| nginx (or Apache) | Catalog in production | HTTPS, login (LDAP), limits per address: [Security](security.md) |

## Python packages

Beyond the standard library, from `requirements.txt`:

| Package | Needed for |
|---|---|
| `numpy` | sounds of the dashboard, composite thumbnails of the Catalog, fast frame reading |
| `zstandard` | compressed segments (`.binz`) before Python 3.14 |
| `lz4` | optional: write lz4 segments (they are read without it, slowly) |
| `ldap3` | Catalog with accounts: the groups of a login |
| `ruamel.yaml` | Catalog with accounts: `roles.yaml`, comments kept |
