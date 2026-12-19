# Cameras and dependencies

## Cameras supported by MeteorLink Campaign

Campaign records **Basler monochrome cameras** through the Basler **pylon** SDK, with the acquisition program
`basler_meteor_night` (repository *basleracq*). Each frame is written as it came from the camera, without any loss,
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
    [Formats](formats.md).

## Programs

| Program | Needed by | What for |
|---|---|---|
| Python 3.11 or newer | both | the servers and every tool (3.14 or newer: zstd built in) |
| Basler pylon SDK | Campaign | the camera (under the Basler licence: never downloaded by the scripts) |
| basleracq | Campaign | `basler_meteor_night`: the acquisition |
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
