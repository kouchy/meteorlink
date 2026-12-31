# Recording formats

MeteorLink reads a session through a **reader**, one per format, all with the same interface
([the Python package](python.md)). A session is one folder; its format is recognised from its files. For a night
recorded by Campaign, the session is **the folder of a camera** (`<night>/<camera>/`), not the night itself
([The folder of a night](night-layout.md)).

| Format | Written by | Name of the reader |
|---|---|---|
| Raw segments (`seg_*.bin`, `seg_*.binz` + `.csv`) | MeteorLink Campaign | `meteorlink-segments` ([specification](../segment-format.md)) |
| FF files of the RMS network | RMS stations; the extract for RMS of the Catalog | `rms-ff` |
| Videos (mp4, mkv, avi, ts, ...) | any camera; ffmpeg reads it | `video` |

The three readers are the modules `segments`, `rms` and `video` of `meteorlink.recording.formats`. A file of any of
these formats is read the same on every machine MeteorLink runs on, x86-64 or ARM64, whichever recorded it.

The [FMDT](https://github.com/alsoc/fmdt) per-frame logs (`frame_logs.logz`) are not a session: they sit next to one,
in the folder of an FMDT run. The night runner packs them once a run has ended; they are read with
`meteorlink.recording.logz` ([the Python package](python.md#fmdt-per-frame-logs),
[specification](../fmdt-log-format.md)).

## How a folder is recognised

`formats.probe(folder)` asks each reader in turn, in this order, and keeps the first that says yes:

| Order | Reader | Says yes when the folder holds |
|---|---|---|
| 1 | `meteorlink-segments` | a `seg_*.bin` or `seg_*.binz` **and** a `session_*.json`: in `recording/` and `acquisition/` when the folder has a `recording/` (the folder of a camera), else at its root |
| 2 | `rms-ff` | a file named as an FF file: `FF_<station>_<YYYYMMDD>_<HHMMSS>_<fraction>_<counter>.fits` (or `.bin`) |
| 3 | `video` | a file with a video extension (`.mp4 .m4v .mov .mkv .avi .mpg .mpeg .mts .m2ts .ts .webm .h264 .264 .h265 .265 .hevc .mjpeg .mjpg .wmv .flv`, any case; hidden files are left out) |

A reader can also be named: `formats.open_session(folder, "rms-ff")`. Opening a folder that no reader recognises
raises `FormatError`.

What every reader gives:

| | Segments | RMS | Video |
|---|---|---|---|
| Frames | every frame, as the camera gave it | rebuilt from a summary of each block | decoded by ffmpeg |
| `pixel_format`, `bit_depth` | from `session_*.json` (8, 12 or 16) | `Mono8`, 8 | `Mono8`, 8 |
| Time of a frame | its own, from the `.csv` | start of its block + k / fps | start of its file + k / fps |
| `tracks()` | FMDT detections of the folder | meteors of `FTPdetectinfo` | none |
| `ground_truth()` | `ground_truth.json` of the folder | none | none |
| Fingerprint pieces (`chunks()`) | one per segment: every frame and its time | one per FF file: its four images | one per file: every decoded frame and its time |
| Lossless | yes | no: a summary | no: 8-bit gray of what the video holds |

A reader never writes: every file is opened for reading only.

## Raw segments (`meteorlink-segments`)

The format MeteorLink Campaign records. The full specification of the compressed files is
[Compressed raw segments](../segment-format.md); this section says what the reader takes from a folder.

### Files of a session

In the folder of a camera ([The folder of a night](night-layout.md)) the segments are in `recording/`, the session files
in `acquisition/`, the FMDT runs and their index in `fmdt/live/`, the labels in `ground_truth/`; in a flat folder (an
extract of the Catalog) they are all at its root.

| File | What |
|---|---|
| `seg_<UTC>.bin` | the frames as the camera gave them, back to back, `frame_bytes` each, no header |
| `seg_<UTC>.binz` | the same frames, compressed without loss: decoding gives the `.bin` back byte for byte |
| `seg_<UTC>.csv` | a header line, then one row per frame (`Local_UT`, `Hardware_BlockID`, `Status`, `Frame_Index`, `Camera_Timestamp`); the reader uses the first column, `Local_UT` (UTC, `YYYYMMDD_HHMMSS.ffffff`), and the fourth, `Frame_Index` |
| `session_<UTC>.json` | one per start of the acquisition: `width`, `height`, `pixel_format`, `frame_bytes`, `resulting_frame_rate` |
| `fmdt/live/<launch>_run_<N>/tracks.txt`, `fmdt/live/fmdt_index.csv` | what FMDT detected, and the frames it got: read by `tracks()` |
| `ground_truth/ground_truth.json` | the labels made by hand: read by `ground_truth()` |

When `seg_X.bin` and `seg_X.binz` both exist, the `.bin` is read and the frames are counted once. A
`seg_X.binz.part` (a compression in progress) is not a segment. Each segment takes the geometry of the last
`session_*.json` that started before it (5 s of margin).

!!! info "A night with several cameras"
    `formats.open_session` on the folder of a night (the one that holds `night.json`) finds no session: open the
    folder of one camera. `meteorlink.recording.layout.cameras_of(night)` lists them.

### What each camera driver writes

The pixel format and the compression are chosen in Start, among what the driver of the camera can do:

| Driver | `pixel_format` | Segments |
|---|---|---|
| Basler (`basler`) | `Mono12p` (12 bits, packed), `Mono8`, `Mono12`, `Mono16` | `.bin`, or `.binz` with zstd or lz4 when the driver was built with them |
| USB cameras and webcams (`v4l2`) | `Mono8` | `.bin`, or `.binz` with zstd or lz4 |
| demo camera (`demo`) | `Mono8` | `.bin`, or `.binz` with zstd or lz4 |

- **Compression** in Start is `lossless zstd (.binz)` by default when the driver has it; `none (.bin)` writes plain
  `.bin` files. Both hold the same frames, bit for bit.
- The drivers written in Python (`v4l2`, `demo`) need Python 3.14 or the `zstandard` package for zstd, and the `lz4`
  package for lz4. A choice the machine cannot write is not offered.
- A compressed segment is written frame by frame: each frame is in the file as soon as it is recorded. The live image
  of the Viewer does not wait for the end of a segment, compressed or not.

### Frames

The segments of the folder are put end to end in time order: frame `i` of the session is frame `k` of one segment.
In the diagram, follow frame 3120 of a session down to its segment, its bytes and its time.

![A session of three segments: frame 3120 of the session is frame 120 of the second segment; its bytes are record 120 of the .binz and its time is row 120 of the .csv. A stop of the recording between two segments is a jump of time, not of frame number](../assets/diagrams/data-session-frames.svg){ width="100%" }

`segments()` lists them as `(first frame, frames, UTC of the first frame, file name)`: a stop of the recording shows
as a jump of time between two segments. The same holds for a new acquisition
[added to a folder](night-layout.md#adding-to-a-folder-that-exists-already): its frames come after those already
there.

`frame(i)` gives the bytes of the frame in its `pixel_format`. `pixels(i)` gives one value per pixel:

| `pixel_format` | `bit_depth` | `pixels(i)` |
|---|---|---|
| `Mono8` | 8 | the 8-bit values |
| `Mono12p` (packed), `Mono12` | 12 | the 12-bit values |
| `Mono16` | 16 | the 12 high bits of each value |
| other (`Mono10`, `Mono10p`) | 8 | not read: `ValueError` (`frame(i)` still gives the bytes) |

With numpy, `pixels(i)` is an array of 16-bit values of shape `(height, width)`; without numpy, a flat
`array.array('H')` of `width * height` values, row after row.

A raw `.bin` that ends in the middle of a frame counts its whole frames only. A `.binz` without footer (being
written, or cut by a crash) is read up to its last complete frame. When a `.binz` is read for the fingerprint, the
CRC of every frame is checked.

### Reading the frames faster

MeteorLink reads every format above with Python alone. For the compressed segments it also has a small module in C,
`meteorlink/recording/fastpix.c`, which the installer builds on the machine (step `decoder`, no root needed). When
it is there, it does the heavy part of the decoding:

| Frames | With the C module |
|---|---|
| `Mono12p` compressed (split12p) | the 12-bit pixels are put back in their bytes in C; for the Viewer, which shows the plane of the high bits, a frame is decompressed and its CRC checked without building the packed frame |
| `Mono8`, `Mono12`, `Mono16` compressed with zstd, stored as they are | for the Viewer, a frame is decompressed and its CRC checked straight into the array that is shown, without a copy |

Nothing changes in what is read: the same bytes, the same checks. Without the module (not built, or built for
another version or another processor), the same work is done by Python and numpy, more slowly, and nothing has to be
set.

Measured on a small ARM machine (December 2026): a frame of a demo-camera night (2048 x 1536 `Mono8`, zstd) is decompressed
and checked for the Viewer in about 5 ms with the module, 17 ms without. To build it again after an update:

```bash
install/install.sh --profile campaign --only decoder
```

### Time

The time of frame `k` of a segment is the `Local_UT` of row `k` of its `.csv`, to the microsecond. The `.csv` of the
segment being written often ends with a cut line: only complete lines are used. When the `.csv` is missing, or
shorter than the segment, the time is the start of the segment (from its name) plus `k / fps`, `fps` being
`resulting_frame_rate` of the session file (25 when not given).

`index_at(utc)` finds the segment that was being written at that time, then the frame whose `.csv` time is the
nearest.

### Tracks and ground truth

`tracks()` places on the frames of the session the tracks of every FMDT run of the folder that has ended
(`fmdt/live/<launch>_run_<N>/tracks.txt`), through `fmdt/live/fmdt_index.csv` (FMDT frame to acquisition frame). Each
track gives `tid`, `type` (`meteor`, `star`, `noise`), `fbeg`, `fend` (frames of FMDT), `gbeg`, `gend` (frames of the
session), `xbeg`, `ybeg`, `xend`, `yend`, `launch`, `run`, `approx`. `pts` is there only when the trajectories of the
run were saved (`trajectories.json` in the run folder); otherwise a track is its two ends. It holds points
`[frame, x, y]`: every frame of a meteor (thinned after its first 300 points), and 40 points at most, spread in time, for a star
or noise. The package never writes `trajectories.json` by itself: Campaign does, from the per-frame logs or from
`frame_logs.logz`. For a run without tracks (still running, or crashed), the meteors of its clips are added with
`approx: True`, placed from the time of the clip file: they have `tid`, `type`, `gbeg`, `gend`, `launch`, `run`,
`clip`, but no positions nor FMDT frames.

`ground_truth()` gives the entries of `ground_truth.json` as written; `objects()` gives them placed on the session,
numbered G1, G2... by their first frame (see [the Python package](python.md#ground-truth)).

## RMS FF files (`rms-ff`)

RMS is the software of the Global Meteor Network. The reader follows the layout of RMS's own files (`FFfits.py`,
`FFbin.py`, `FTPdetectinfo.py`, GPL-3.0) and shares no code with them. Standard library only.

### Files of a session

| File | What |
|---|---|
| `FF_<station>_<YYYYMMDD>_<HHMMSS>_<fraction>_<counter>.fits` | a block of frames (256 by default) summarised in four 8-bit images |
| `FF*.bin` | the same in the older binary layouts of RMS (with or without the frame rate in its header) |
| `FTPdetectinfo_*.txt` | the meteors RMS detected, their points frame by frame |

An FF file holds four images:

| Image | Value of each pixel over the block |
|---|---|
| `maxpixel` | its largest value |
| `maxframe` | the frame of the block (0 to 255) where that largest value came |
| `avepixel` | its mean, without the largest value |
| `stdpixel` | the standard deviation of the same values |

FITS images of 8 or 16 bits per value are read (16 bits: kept within 0 to 255), without compression.

### What "frames rebuilt" means

The frames themselves are **not** in an FF file. Frame `k` of a block is rebuilt as RMS rebuilds it
(`FFfile.reconstructFrame`): the `maxpixel` value where `maxframe` is `k`, and the `avepixel` value elsewhere (RMS
leaves it black, or the mean when asked; the mean shows the sky). So a meteor is where it was, at the frames where it
was the brightest; the rest of each frame is the mean of the block. The rest is lost: the noise of each frame, and
what a pixel showed at any other frame than its brightest one.

This format is one to read and to exchange, never to keep recordings in.

### Time

The start of a block is in the name of its FF file, in UTC: the fraction is milliseconds (3 digits) or
microseconds (6). The frame rate is `FPS` of the header (FITS), or the rate of the newer `.bin` header; 25 when not
given (the older `.bin`). Frame `k` of a block is at `start + k / fps`. The blocks are put end to end in time order.

The number of frames of a block is `NFRAMES` of its header (the older `.bin`: 2 to the power `nbits`); 256 when
missing or above 256, since `maxframe` is 8 bits.

### Tracks

`tracks()` gives the meteors of `FTPdetectinfo`, placed on the frames of the session, in the form of the detections
of MeteorLink (`tid`, `type`, `gbeg`, `gend`, `pts`, `xbeg`, `ybeg`, `xend`, `yend`, `source`). The frames of
`FTPdetectinfo` are counted within the FF file named above them; they are rounded to whole frames. When the folder
holds the final file of RMS (`FTPdetectinfo_<station>_<date>_<time>[_<fraction>].txt`), only its meteors are taken,
not again those of its copies (`_uncalibrated`, `_unfiltered`...); otherwise those of every file, each meteor once.
A point with a value that is not a number is left out. RMS keeps no ground truth: `ground_truth()` is empty.

### Files that cannot be read

| Case | What the reader does |
|---|---|
| An FF file that cannot be read and changed less than 5 minutes ago | it is being written: the session is refused (`ValueError`), try again later |
| An FF file cut short, damaged, or of another size than most | set aside, named in `skipped` with the reason |
| No FF file can be read | the session is refused |

Opening a session reads the headers only (a night is thousands of FF files). The images of a file are read when
one of its frames is asked; those of the last file read are kept.

### Fingerprint

`chunks()` gives one piece per FF file; its record is the four images as written. The names of the files set aside
are part of the fingerprint of the session.

### Writing the RMS format

`meteorlink/recording/formats/rms_write.py` writes this format, so that the tools of RMS open frames and labels of
MeteorLink without a conversion. The Catalog uses it for the *extract for RMS* ([Downloads](catalog/downloads.md)).

| Function | Writes |
|---|---|
| `FFBlock(w, h)`: `add(frame)`, then `planes()` | the four images of up to 256 frames of 8 bits, summed as they come (needs numpy) |
| `ff_fits_bytes`, `write_ff_fits` | an FF file in the FITS layout of RMS: a primary header (`NROWS NCOLS NBITS NFRAMES FIRST CAMNO FPS DATE-OBS`), then the four images |
| `write_ff_bin` | an FF file in the newer `.bin` layout |
| `ff_name(station, t, counter)` | the name RMS gives a block that starts at `t` (UTC) |
| `ftpdetectinfo_text`, `write_ftpdetectinfo` | an `FTPdetectinfo` with the format strings of RMS's writer, uncalibrated (no RA, Dec, azimuth, elevation nor magnitude) |

The images follow RMS's definitions, but not bit for bit: a tie gives the first frame (RMS picks one at random), the
mean is rounded (RMS truncates), a constant pixel has a deviation of 0 (RMS may write 1).

## Videos (`video`)

Video files of any codec ffmpeg reads (H.264, H.265, MPEG-1/4, MJPEG, FFV1, AVI Y800...). `ffmpeg` and `ffprobe`
must be installed (on the `PATH`); without them a folder of videos is not read.

### Files of a session

Every file of the folder with a video extension is one piece of the session (a segment of the timeline of the
viewer). `ffprobe` says its size, frame rate, number of frames, pixel format and the time written in it; what it says
is kept while the file does not change. The files are put end to end by their start time. A file of another size
than most is set aside, as one that `ffprobe` cannot read: both are named in `skipped`.

### Frames

Frames are decoded by ffmpeg as **8-bit gray** (`Mono8`): a colour video is read as its gray. They are decoded up to
32 frames at a time (64 MB at most), and the last blocks are kept in memory (256 MB at most per session).

The number of frames of a file is the one written in it; else its packets are counted; else it is its duration
times its frame rate. When fewer frames can be decoded than counted (a count from the duration), a frame asked just
past the last one decoded gives that last one (within the same block of 32 frames); further on, it is an error
(`IndexError`).

### Time

The start of a file is, in this order:

1. `creation_time` written in the file (a date before 1990 is not taken: a camera that did not know the date);
2. a date and time in its name: `20251213_213015`, `2025-12-13T21-30-15`, `2025-12-13_21-30-15`...;
3. the date of the file minus its duration: **approximate**.

`time_from` says which ones the session used. Frame `k` of a file is at `start + k / fps`, `fps` being the average
frame rate `ffprobe` gives: a video with a variable frame rate gets approximate times.

### Limits

| Case | What happens |
|---|---|
| A container with an index (MP4, MKV, MOV, AVI, MPG, WebM...) | ffmpeg seeks before decoding: fast, exact to the frame |
| A file without index (`.ts`, `.mts`, `.m2ts`, `.h264`, `.264`, `.h265`, `.265`, `.hevc`, `.mjpeg`, `.mjpg`) | ffmpeg's seek lands on the wrong frame there, so the file is **decoded from its start** and the frames before the one asked are dropped. The ffmpeg process is kept and reads on while the viewer goes forward, up to 5000 frames ahead (`FORWARD_MAX`); going back, or further, starts again from the start. Exact, slow on long files |
| A decoding that lasts more than 60 s | an error, never another frame |

There are no tracks and no ground truth in a folder of videos.

### Fingerprint

`chunks()` gives one piece per file: every frame decoded in order, with its time.

## FMDT per-frame logs (`.logz`)

FMDT, when asked (`--log-path`), writes one text file per frame (`00000.txt`, `00001.txt`...): about a million files a
night. A `.logz` file holds the same texts, without any loss, in one file per run of FMDT:
`fmdt/live/<run>/frame_logs.logz`. The layout is in [the specification](../fmdt-log-format.md); reading and writing it
from Python is in [the Python package](python.md#fmdt-per-frame-logs).

## Adding a reader

A reader is a module of `meteorlink/recording/formats/` with a `Reader` class (`name`, `description`, `probe(path)`,
`open(path)`) and the `Session` it opens. The interface is in the docstring of
`meteorlink/recording/formats/__init__.py`; the reader is then added to `NAMES` (the order in which a folder is tried)
and to `_MODULES`. What a reader does not have (tracks, ground truth) is an empty list. The three readers of this
page are the examples to follow.

Two methods are optional, used by the Catalog when they exist: `chunks()` and `chunk_frames(name)` cut the recording
in pieces for the fingerprint (without them, the session is one piece read frame by frame), and `summary_image()`
gives the thumbnail of a format the viewer does not read.

## Formats planned

| Format | Status |
|---|---|
| MALBEC | planned: samples or a specification are needed |
| Watec | planned: samples or a specification are needed |
| Prophesee event cameras | planned: the interface already has `kind = "events"` for a session that is a stream of events, not frames; samples or a specification are needed |

If you have recordings in one of these formats, or their specification, please open an issue.
