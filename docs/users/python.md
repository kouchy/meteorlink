# The Python package

The code that reads the recordings is a plain Python package,
[`meteorlink.recording`](../dev/modules/recording.md), usable without the servers: in a notebook, a script, or a
pipeline of your own. Its readers never write in a night. `segz.Writer` and `logz.Writer` write only the file they are
given; a ground truth `Store` writes its file, its history (`.history.jsonl`) and its backup copy when given one.

| You want to | Read |
|---|---|
| read the frames and the times of a night | [Read a session](#read-a-session-whatever-its-format) |
| get an image as a numpy array, a PNG, a FITS file | [Frames as numpy, PNG, FITS](#frames-as-numpy-png-fits) |
| read what FMDT detected, and the labels | [Tracks of FMDT](#tracks-of-fmdt), [Ground truth](#ground-truth) |
| read or write one `.binz` or `.logz` file | [A segment file directly](#a-segment-file-directly), [FMDT per-frame logs](#fmdt-per-frame-logs) |
| check or convert files from a terminal | [Command line tools](#command-line-tools) |

!!! info "Installation"
    Until the package is published on PyPI, use it from a clone of the repository:

    ```bash
    git clone https://github.com/kouchy/meteorlink
    export PYTHONPATH=$PWD/meteorlink
    python3 -m venv ~/.venvs/meteorlink
    . ~/.venvs/meteorlink/bin/activate
    # zstandard: before Python 3.14 only
    pip install numpy zstandard
    ```

    In a new terminal, type the `export` line (from the same folder) and the line that ends with `activate` again.

    Python 3.11 or newer, on any machine: the package is plain Python, the same on x86-64 and on ARM64 (a Raspberry
    Pi 5). numpy is optional for reading (without it, `pixels()` gives an `array.array`); the `.binz` and `.logz`
    files compressed with zstd need `compression.zstd` (Python 3.14 or newer) or the `zstandard` package. The videos
    need `ffmpeg` and `ffprobe` on the `PATH`.

| Module | What |
|---|---|
| `meteorlink.recording.formats` | open a session, whatever its format ([Recording formats](formats.md)) |
| `meteorlink.recording.segz` | the raw segments compressed without loss (`.binz`), file by file |
| `meteorlink.recording.logz` | the FMDT per-frame logs (`.logz`) |
| `meteorlink.recording.replay` | the night as the viewer reads it; `parse_tracks` reads a `tracks.txt` of FMDT |
| `meteorlink.recording.groundtruth` | the labels made by hand (`ground_truth.json`) |
| `meteorlink.recording.layout` | the folders of a night: its cameras, its layout |

The examples below read a night in `/data/nights/2026-12-13`, recorded by a camera named `East`: put your own folder
in their place.

## Read a session, whatever its format

A session is one folder: for a night recorded by Campaign, the folder of a camera. The format is recognised from its
files.

```python
from meteorlink.recording import formats

s = formats.open_session("/data/nights/2026-12-13/East")
print(s.frames, s.width, s.height, s.fps)
print(s.start_utc, s.end_utc)        # seconds since 1970, UTC
print(s.pixel_format, s.bit_depth)   # e.g. Mono12p 12

raw = s.frame(0)       # the bytes of one frame, as the camera gave them
pix = s.pixels(0)      # the same frame, one 16-bit value per pixel
t = s.time_of(1000)    # UTC time of frame 1000, in seconds since 1970
i = s.index_at(s.start_utc + 60)   # the frame one minute after the start
print(s.files())       # [(path inside the session, bytes)]
```

| Call | Gives |
|---|---|
| `s.frames` | the number of frames; a frame is named by its number, `0` to `s.frames - 1` |
| `s.frame(i)` | the bytes of frame `i` in its `pixel_format`, as recorded |
| `s.pixels(i)` | one value per pixel: a numpy `uint16` array `(height, width)`, or a flat `array.array` without numpy |
| `s.time_of(i)` | the UTC time of frame `i`, in seconds since 1970 ([Time](time.md#the-time-of-a-frame)) |
| `s.index_at(utc)` | the frame nearest to a UTC time |
| `s.segments()` | the files the frames come from, in time order |

The frames of a session are numbered across its segments ([Frames](formats.md#frames)). To see where the recording
stopped and started again, list them:

```python
import time

for first, n, utc, name in s.segments():
    print(first, n, time.strftime("%H:%M:%S", time.gmtime(utc)), name)
```

A night recorded by Campaign holds one folder per camera ([The folder of a night](night-layout.md)): a session is
the folder of one camera, and the night itself is not one.

```python
from meteorlink.recording import layout

# [] for a folder that is not such a night
for folder in layout.cameras_of("/data/nights/2026-12-13"):
    print(folder, formats.open_session(folder).frames)
```

`formats.probe(folder)` gives the name of the reader that recognises a folder (`None` when none does);
`formats.open_session(folder, "video")` names it. A frame number out of `0 .. frames - 1` raises `IndexError`.

## Frames as numpy, PNG, FITS

With numpy installed, `pixels(i)` is a numpy `uint16` array of shape `(height, width)`. Its values are 8 or 12 bits
([Recording formats](formats.md#frames)). `meteorlink.recording.frames.png_gray8` writes an 8-bit PNG:

```python
import numpy as np
from meteorlink.recording import formats
from meteorlink.recording.frames import png_gray8

s = formats.open_session("/data/nights/2026-12-13/East")
pix = s.pixels(1000)
# 12 bits at most: keep the 8 high bits
img = (pix >> 4 if s.bit_depth > 8 else pix).astype(np.uint8)
with open("frame_1000.png", "wb") as f:
    f.write(png_gray8(s.width, s.height, img.tobytes()))
```

The brightest value of each pixel over a few frames shows a meteor as one line:

```python
stack = np.max([s.pixels(i) for i in range(1000, 1050)], axis=0)
```

A FITS cube of several frames, with the code the Catalog uses for its FITS extracts (`meteorlink.catalog.download`:
16-bit values, rows counted upwards as FITS does):

```python
from meteorlink.catalog import download

frames = [s.frame(i) for i in range(1000, 1050)]
cards = [download.fits_card("PIXFMT", s.pixel_format)]
head = download.fits_header(s.width, s.height, len(frames), cards)
data = b"".join(download.fits_frame(f, s.width, s.height, s.pixel_format)
                for f in frames)
with open("frames.fits", "wb") as f:
    f.write(head + data + bytes(-len(data) % download.FITS_BLOCK))
```

`fits_frame` reads `Mono8`, `Mono12p`, `Mono12` and `Mono16` (its 12 high bits).

## Tracks of FMDT

`Session.tracks()` gives the tracks of the session placed on its frames (for MeteorLink segments: every
[FMDT](https://github.com/alsoc/fmdt) run of the folder that has ended; for RMS: the meteors of `FTPdetectinfo`; for
videos: none):

```python
for t in s.tracks():
    if t.get("approx"):   # placed from its clip only: no positions
        continue
    print(t["type"], t["gbeg"], t["gend"],
          (t["xbeg"], t["ybeg"]), (t["xend"], t["yend"]))
```

`gbeg` and `gend` are frames of the session. For MeteorLink segments, `fbeg` and `fend` are the frames of FMDT, and
`pts` (points `[frame, x, y]`, 40 at most for a star or noise) is there only when the trajectories of the run were saved
([Recording formats](formats.md#tracks-and-ground-truth)).

A `tracks.txt` of FMDT read on its own, frames of FMDT:

```python
from meteorlink.recording import replay

run = "/data/nights/2026-12-13/East/fmdt/live/20261213_174951_run_1"
for t in replay.parse_tracks(run + "/tracks.txt"):
    print(t["tid"], t["type"], t["fbeg"], t["xbeg"], t["ybeg"],
          t["fend"], t["xend"], t["yend"])
```

## Ground truth

`Session.ground_truth()` gives the entries of `ground_truth.json` as written (an empty list for RMS and videos).
For MeteorLink segments, `objects()` places them on the session and numbers them as the viewer does (G1, G2... by
their first frame):

```python
for o in s.objects():
    print("G%d" % o["num"], o["class"], o["g"], o["frames"],
          o["utc"], o["s"], o["note"])
```

`g` is the first frame, `frames` how many, `utc` the time of the first, `s` the duration in seconds. A label whose
frames are not in the folder is left out.

An entry of `ground_truth.json` holds its class (`groundtruth.CLASSES`: `meteor`, `false positive`, `plane`,
`satellite`, `star`, `other`), its first and last frames (`seg_beg`, `k_beg`, `utc_beg`, `seg_end`, `k_end`,
`utc_end`: segment, frame in the segment, UTC), the position on the first and on the last frame (`xbeg`, `ybeg`,
`xend`, `yend`), a `note`, and who made it when known (`created_by`, `author`). The file can also be read with the
store of the applications; `load()` only reads:

```python
from meteorlink.recording import groundtruth

cam = "/data/nights/2026-12-13/East"
store = groundtruth.Store(cam + "/ground_truth/ground_truth.json")
entries = store.load()
```

`put`, `delete`, `undo` and `redo` of a `Store` **write** the file and its history (`ground_truth.history.jsonl`):
leave them to the applications.

## A segment file directly

`segz` reads one `.binz` file, closed or still being written ([specification](../segment-format.md)):

```python
from meteorlink.recording import segz

rec = "/data/nights/2026-12-13/East/recording"
r = segz.Reader(rec + "/seg_20261213_200000.000000.binz")
n = r.refresh()     # complete frames now
print(n, r.complete, r.w, r.h, r.fmt, r.fb)
# the original bytes of frame 0, checked against its CRC
data = r.read(0)
```

`r.complete` is `False` while the file has no footer: it is being written, or was cut by a crash. To follow a file
that grows, call `refresh()` again, or ask for the newest frame that reads back right:

```python
k, data = r.latest()    # the number of the frame, and its bytes
```

For the folder that holds the segments (`recording/` of a camera), raw or compressed:

```python
# one file per segment, in time order
for p in segz.list_segments(rec):
    n = segz.frame_count(p) if segz.is_compressed(p) else "raw"
    print(p, n, segz.csv_path(p))
# {w, h, fmt, fb} of a segment, from the session_*.json of its camera
print(segz.session_for(p))
```

`segz.read_frame(path, k)` reads frame `k` of a `.binz` through a cached `Reader`. Writing a new file (refused when
it exists; a file left without `close()` is still read, up to its last complete frame):

```python
with segz.Writer("out.binz", r.w, r.h, r.fmt, r.fb, codec="zstd") as w:
    w.write(data)
```

`segz.codec_available("zstd")` says what this Python can do with a codec: `(can compress, can decompress, the
library used)`. `codec` is `"zstd"`, `"lz4"` (the `lz4` package to compress; a slow decoder is built in) or `"none"`.

!!! tip "Faster with the C module"
    When the installer has built `meteorlink/recording/fastpix.so` (step `decoder`), the 12-bit packed frames
    (`Mono12p`) of a `.binz` are unpacked in C: `read()`, `frame()` and `pixels()` are faster, and give the same
    bytes. Nothing to import nor to set; without the module, Python does the same work
    ([Reading the frames faster](formats.md#reading-the-frames-faster)).

## FMDT per-frame logs

`logz` reads a `frame_logs.logz`, the texts FMDT wrote for each frame ([specification](../fmdt-log-format.md)):

```python
from meteorlink.recording import logz

run = "/data/nights/2026-12-13/East/fmdt/live/20261213_174951_run_1"
r = logz.Reader(run + "/frame_logs.logz")
print(r.frames, r.complete)   # frames held; False while there is no footer
text = r.read(1998)           # bytes of 01998.txt, or None: no log
for frame, text in r:         # every frame, in order
    ...
```

A folder of `NNNNN.txt` packed into one file, then checked byte for byte (the folder is not touched):

```python
logs = "/path/to/log_folder"
frames, text_bytes, file_bytes = logz.pack(logs, "frame_logs.logz")
logz.verify("frame_logs.logz", logs)
```

`logz.Writer` writes frames one by one, in increasing order; `logz.unpack` writes the files back in a new folder.

## Command line tools

Three scripts of the folder `tools/` of the repository
([tools/README.md](https://github.com/kouchy/meteorlink/blob/main/tools/README.md)); `segz.py` and
`logz.py` never delete nor overwrite a file, and take the folder of a camera or a whole night (every camera of it).
`night.py` moves the files of a night, and keeps a journal to undo it. Each prints its options with `--help`.

`python3 tools/segz.py`, the compressed segments ([every option](../segment-format.md#9-command-line)):

| Command | What |
|---|---|
| `info FILE...` | header, frame count, closed or not, ratio |
| `compress SRC...` | `seg_*.bin` to `seg_*.binz` (`--codec zstd` by default, `lz4` or `none`), next to the source or in `--out DIR`; `--jobs N`, `--verify` |
| `decompress SRC...` | `seg_*.binz` to `seg_*.bin`, byte for byte the original; `--out DIR`, `--jobs N` |
| `verify SRC...` | decode every frame and check its CRC. `--against RAW` also compares with the raw segment, or with the folder that holds the raw segments of the same names (the `recording/` folder itself); `--allow-unclosed`, `--jobs N` |
| `recover FILE... --out DIR` | a closed copy of a segment that was not closed (crash); a closed one is an error |
| `bench` | speed of this Python implementation on synthetic dark frames |

`python3 tools/logz.py`, the FMDT per-frame logs ([every option](../fmdt-log-format.md#4-the-command-line)):

| Command | What |
|---|---|
| `info FILE...` | what a `.logz` holds |
| `cat FILE FRAME` | print the log of one frame |
| `pack LOG_FOLDER --out FILE` | a folder of `NNNNN.txt` to one `.logz`; `--frames N`, `--level N` |
| `pack-night NIGHT` | every run of a night (`fmdt/live/<run>/log_path.txt`) to `fmdt/live/<run>/frame_logs.logz`, then verified; `--jobs N`, `--dry-run`, `--run NAME`, `--out OTHER_NIGHT`, `--frames N`, `--level N`; `--remove-logs` removes the frame files of each run that has ended, once packed and verified ([what it takes care of](../fmdt-log-format.md#4-the-command-line)); `--quiet-s S`. A run FMDT may still write is skipped |
| `verify FILE --against LOG_FOLDER` | a `.logz` holds exactly the files of a folder, byte for byte |
| `unpack FILE --out NEW_FOLDER` | write the `NNNNN.txt` files back, in a new folder |

`python3 tools/night.py migrate` moves a night of an older layout into the current one:
[The folder of a night](night-layout.md#moving-an-older-night-into-layout-3).

A few uses:

```bash
# what a segment holds
python3 tools/segz.py info seg_20261213_200000.000000.binz
# the .binz hold the frames of the .bin of that folder
python3 tools/segz.py verify NIGHT/East --against RAW/East/recording
# the log of FMDT for frame 1200
python3 tools/logz.py cat frame_logs.logz 1200
python3 tools/logz.py info frame_logs.logz
```

See also: [Recording formats](formats.md), what each reader gives; [Time](time.md), how far a time can be trusted.

## Reference

::: meteorlink.recording.formats
    options:
      show_source: false
      heading_level: 3
      members: [open_session, probe, reader, FormatError]

::: meteorlink.recording.segz
    options:
      show_source: false
      heading_level: 3
      members: [SegzError, Reader, Writer, reader, read_frame, latest_frame, frame_count, raw_size, list_segments, csv_path, stem, is_compressed, session_for, codec_available, pack_mono12p]

::: meteorlink.recording.logz
    options:
      show_source: false
      heading_level: 3
      members: [LogzError, Reader, Writer, pack, verify, unpack, log_files, file_name]

::: meteorlink.recording.groundtruth
    options:
      show_source: false
      heading_level: 3
      members: [CLASSES, FORMAT, Store, store, fmdt_lines]
