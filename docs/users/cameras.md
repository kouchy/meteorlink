# Cameras and dependencies

## Camera drivers

A camera is driven through a **camera driver**: a separate program that follows one contract (probe the cameras,
apply settings, preview, acquire a night into raw segments, feed FMDT), described in
[Camera drivers](../dev/camera-drivers.md). Each driver is a folder of `drivers/` with a manifest (`driver.toml`).

| Driver | Cameras | Pixel formats | Platforms | Status |
|---|---|---|---|---|
| `basler` (`drivers/basler/`, formerly *basleracq*) | Basler monochrome cameras, through pylon | `Mono12p`, `Mono8`, `Mono12`, `Mono16` | Linux (macOS: builds, not tried with a camera) | **used for the Geminids 2026**; built by the installer (step `basler-build`); Campaign runs its `run_night.sh`, not yet the driver itself |
| `v4l2` (`drivers/v4l2/`) | any camera Linux sees as `/dev/videoN`: UVC webcams and others, read by ffmpeg or directly (V4L2 system calls: frames lost by the device counted, kernel time stamps) | `Mono8` (the gray of the frames) | Linux; macOS through AVFoundation, for a trial only | written and tested without a real webcam; not used by Campaign yet |
| `demo` (`drivers/demo/`) | **simulated**: videos played as if a camera gave them, listed in a playlist | `Mono8` | Linux, macOS | written and tested; to replace the demo mode of Campaign; not used by Campaign yet |

The drivers `v4l2` and `demo` need Python 3.11 or newer and ffmpeg (5.1 or newer for `v4l2`; its direct reader needs
no ffmpeg); `v4l2` needs `v4l2-ctl` (package `v4l-utils`) to set exposure, gain or other controls. Every driver feeds
FMDT in real time, and writes raw segments (`.bin`) or compressed ones (`.binz`, zstd or lz4) as chosen. A night
recorded by the demo driver is marked `simulated` in its `session_*.json`.

## Basler cameras

Campaign records **Basler monochrome cameras** through the Basler **pylon** SDK, with the acquisition program
`basler_meteor_night` (`drivers/basler/`, formerly the repository *basleracq*). Each frame is written as it came from the camera, without any loss,
in [raw segments](../segment-format.md), with its hardware time stamp.

| Camera | Status | Settings file |
|---|---|---|
| Basler ace acA1920-40um (USB 3, 1920 × 1200, IMX249) | **used for the Geminids 2026** | `acA1920-40um_meteor.pfs` |
| Basler ace acA2040-55um (USB 3, 2048 × 1536) | settings written, not tried at night | `acA2040-55um_meteor.pfs` |
| Other Basler monochrome cameras (pylon) | should work: to be tried | a `.pfs` of your own |

Pixel formats offered by the Start tab:

| Format | Bits | Raw data rate (acA1920-40um, 1920 × 1200 at 25 frames/s) |
|---|---|---|
| `Mono12p` | 12, packed | about 311 GB per hour |
| `Mono8` | 8 | about 207 GB per hour |

The acquisition program also accepts `Mono10`, `Mono10p`, `Mono12` and `Mono16` on its command line; FMDT always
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
| chrony, gpsd | Campaign | the GPS clock: the time of every frame |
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
