# meteorlink.recording: reading a night

Everything that reads a recorded night, shared by Campaign and the Catalog: the readers of the formats, the frames, the replay, the tracks of [FMDT](https://github.com/alsoc/fmdt), the ground truth and the proposals of labels. It imports only itself and `meteorlink.core`, and never writes in a night (except the ground truth store, in its own files, and, when the application asks for it (Campaign), `trajectories.json` next to an FMDT run).

| Module | Role |
|---|---|
| [`meteorlink.recording`](#meteorlink.recording) | What reads a recorded night: segments, frames, replay, detections, ground truth. |
| [`meteorlink.recording.fmdtparams`](#meteorlink.recording.fmdtparams) | The four detection settings of FMDT that an operator may change, their bounds and their check, one copy for Campaign (presets, start of a night, demo) and the Catalog (requests of computation: numbers checked against known bounds, never free text on a command line); also the other options a request of the Catalog may give (FMDT_MORE, FMDT_EXTRA). |
| [`meteorlink.recording.frames`](#meteorlink.recording.frames) | Frames: unpacking of the pixel formats, display image, PNG, latest frame of a folder, pixels at 0. |
| [`meteorlink.recording.groundtruth`](#meteorlink.recording.groundtruth) | Ground truth of the meteor dashboard: objects labelled by a person on the replay timeline. |
| [`meteorlink.recording.host`](#meteorlink.recording.host) | What recording/ asks of the application that embeds it. |
| [`meteorlink.recording.layout`](#meteorlink.recording.layout) | The folder of a night: layout 3 (`night.json`, a folder per camera), the paths inside the folder of a camera, the name of a night, and the migration of the nights of layout 1 and 2 (`tools/night.py migrate`). |
| [`meteorlink.recording.logz`](#meteorlink.recording.logz) | Per-frame logs of FMDT in one compressed file (frame_logs.logz): reference reader / writer and command line tool. |
| [`meteorlink.recording.native`](#meteorlink.recording.native) | The optional C module of the decoding (fastpix.c), built on the machine by the installer (step decoder). |
| [`meteorlink.recording.overlay`](#meteorlink.recording.overlay) | What a video may show over the frames (video.py), as the viewer draws it: the labels of the ground truth, the tracks FMDT found, the UTC time of each frame. Needs numpy (without it, no overlay is offered). |
| [`meteorlink.recording.proposal`](#meteorlink.recording.proposal) | A file of labels proposed by somebody else, compared with the ground truth of a night: what it adds, what it changes. Nothing is written here: an operator accepts the differences through the usual save of the ground truth (signed, in the history, undoable). |
| [`meteorlink.recording.replay`](#meteorlink.recording.replay) | Replay of recorded nights for the meteor dashboard: index the raw segments of a night folder, read any frame, and place FMDT detections on the night timeline. |
| [`meteorlink.recording.review`](#meteorlink.recording.review) | Replay of a night and ground truth: sources, frames, detections, labels made by hand, clips. |
| [`meteorlink.recording.rmsnight`](#meteorlink.recording.rmsnight) | A night of RMS (FF files and FTPdetectinfo), or a folder of videos, seen as a night of MeteorLink, so that the viewer of a recorded night shows it as it shows ours: its frames, its times, and the meteors RMS detected as its tracks. |
| [`meteorlink.recording.segz`](#meteorlink.recording.segz) | Lossless compressed raw segments (seg_<UTC>.binz): reference reader / writer and command line tool. |
| [`meteorlink.recording.video`](#meteorlink.recording.video) | A video of frames a..b of a night, as the viewer shows them (display settings of the page, crop, reduction), encoded by ffmpeg in an MP4 file. |
| [`meteorlink.recording.formats`](#meteorlink.recording.formats) | Readers of the recording formats: one module per format, all with the same small interface. |
| [`meteorlink.recording.formats.rms`](#meteorlink.recording.formats.rms) | Reader of the recordings of RMS, the software of the Global Meteor Network: a folder of FF files (FF_*.fits, or the older FF*.bin), each the summary of a block of frames (256 by default) in four images of 8 bits, and FTPdetectinfo_*.txt, the meteors RMS detected. |
| [`meteorlink.recording.formats.rms_write`](#meteorlink.recording.formats.rms_write) | Writing in the formats of RMS (the software of the Global Meteor Network), so that its tools open our frames and our labels without a conversion: FF files (a block of frames summarised in four 8-bit images, MAXPIXEL MAXFRAME AVEPIXEL STDPIXEL) and an FTPdetectinfo file (the meteors, their points frame by frame). |
| [`meteorlink.recording.formats.segments`](#meteorlink.recording.formats.segments) | Reader of the MeteorLink segments: a folder of seg_*.bin (raw frames, one after the other) or seg_*.binz (the same, compressed without loss: docs/segment-format.md), with the session_*.json written by the acquisition (image size, pixel format, frame rate) and, next to each segment, a .csv giving the UTC time of every frame. |
| [`meteorlink.recording.formats.video`](#meteorlink.recording.formats.video) | Videos: a folder of video files (H.264, H.265, MPEG-1/4, MJPEG, FFV1, AVI Y800, ...), read through ffmpeg (ffprobe for what each file holds). |

## How it fits together

Two ways into a recording. The **viewer** (`review.review`, behind the routes `/api/replay/*` and `/api/gt*` of both
applications) opens the folder of a camera (`<night>/<camera>/`, or a night of layout 2) as a *night*, a timeline of frames numbered `g` with its detections and labels. The
**readers** (`formats`) open a folder as a *session* with a small fixed interface: the Catalog indexes and
fingerprints through them, and users read their data with them ([The Python package](../../users/python.md)).

```mermaid
flowchart TB
  app["Campaign or Catalog"] -- "set_host" --> host[host]
  app -- "set_traj_dir, set_follow" --> replay
  app -- "routes of the viewer" --> rv[review]
  rv -- "night_of" --> rmsnight[rmsnight]
  rmsnight -- "ours" --> replay["replay: Night, detections"]
  rmsnight -- "RMS, videos" --> fr["formats.rms, formats.video"]
  replay --> segz[segz]
  replay -- "which night is running" --> host
  rv --> gt["groundtruth: Store"]
  rv --> proposal[proposal]
  proposal --> gt
  rv --> video[video] --> overlay[overlay]
  rv --> frames[frames] --> segz
  formats["formats: open_session"] --> seg["formats.segments"] --> replay
  formats --> fr
  logz[logz] -- "codecs" --> segz
  replay --> layout["layout: paths in the folder of a camera"]
  seg --> layout
  rv --> layout
```

`fmdtparams` and `formats.rms_write` stand apart: the first is the one copy of the bounds of the FMDT settings
(used by `campaign.presets`, `campaign.options`, `campaign.fmdt`, `campaign.nightrun`, `catalog.admin`,
`catalog.runner`), the second writes RMS files for the downloads of the
Catalog.

**What the package must never do.** Import anything but itself and `meteorlink.core` (`dev/check_names.py` refuses
it): what it needs from an application comes through `host`. Read a folder the host did not give
(`review.night_allowed`, `clip_allowed`). Write in a recording (apart from the command line tools `tools/segz.py` / `tools/logz.py`, run by a user), with two exceptions decided by the application: the
ground truth store (`ground_truth/ground_truth.json` and its `.history.jsonl` in the folder of the camera, saved by Campaign only), and
`trajectories.json` next to an FMDT run when the application calls `replay.set_traj_dir(replay.TRAJ_IN_RUN)`
(Campaign does, the Catalog never). A reader of `formats` writes nothing, ever.

## The main modules

### host: the hook to the application

`recording` does not know where the nights are, or whether one is being recorded. The
application says so by installing a `host.Host`: `campaign/recordinghost.py` looks at the disks and the running
acquisition; `catalog/web.py` (`CatalogHost`) answers with the sessions of its index. The default `Host` has
nothing: without a host, `recording` sees no night at all.

```python
from meteorlink.recording import host, replay, review

class FolderHost(host.Host):
    """Every folder under one root is a night; nothing is being recorded (the other answers: Host's)."""
    def __init__(self, root):
        self.root = root

    def night_roots(self):
        return [(self.root, "night")]

host.set_host(FolderHost("/data/nights"))
replay.set_traj_dir(None)   # write nothing next to the runs (the default)
replay.set_follow(False)    # tracks from tracks.txt and saved trajectories only (the default)

cam = "/data/nights/2026-12-13/East"                                   # the folder of a camera in a night
info = review.replay_info({"folder": [cam]})                           # q as parse_qs gives it
png, meta = review.replay_frame({"folder": [cam], "g": ["1000"]})
```

### formats: one reader per format

`formats.open_session(path, name=None)` recognises the format (`probe`, in the order of `NAMES`) or takes the one
named, and returns a session: `frames`, `width`, `height`, `bit_depth`, `pixel_format`, `fps`, `start_utc`,
`end_utc`, `frame(i)` (bytes as the camera gave them), `pixels(i)` (16-bit values), `time_of(i)`, `index_at(utc)`,
`tracks()`, `ground_truth()`, `files()`. Optional: `chunks()` and `chunk_frames(name)` let the fingerprint read a
long recording piece by piece; `objects()` feeds the search of the Catalog.

```python
from meteorlink.recording import formats

s = formats.open_session("/data/nights/2026-12-13/East")    # meteorlink-segments, rms-ff or video
print(s.frames, s.width, s.height, s.pixel_format, s.fps)
i = s.index_at(s.start_utc + 60)                       # the frame a minute after the start
pix = s.pixels(i)                                      # numpy uint16 (height, width) when numpy is there
```

A reader must open every file for reading only, give an empty list for what it does not have, and raise a
`ValueError` when the folder cannot be read; `formats.open_session` raises `formats.FormatError` when no reader
recognises the folder.

### replay and review: the viewer of a night

`replay.Night` indexes the segments of a night folder (`refresh()` follows a night being recorded), reads frame `g`
and locates it (`locate(g)` → index of the segment, the segment, frame in it). `replay.detections(night)` places the
FMDT runs on that timeline: exact for the runs that ended (`tracks.txt` and `fmdt_index.csv`), and for a run still
going on, exact from the per-frame logs of FMDT when the application follows them (`set_follow(True)`, Campaign),
else approximate from the time of the clip files. `rmsnight.night_of(folder)` returns a `Night` for
our segments, an `RmsNight` or a `VideoNight` for the others, so the page shows them all the same way.

`review.review` holds what the routes call: `replay_sources`, `replay_info`, `replay_frame`, `replay_video` and the
ground truth (`gt_list`, `gt_save`, `gt_delete`, `gt_undo`, `gt_redo`, `gt_proposal`, `gt_export`). Each takes the
query or the JSON body of the request and returns the answer (or `(code, answer)` for a POST). Nights and detections
are cached in memory (`NIGHTS`, `DET_CACHE`): a night of a million frames is indexed once.

### layout: where the files of a night are

Nothing else in the package builds a path inside a night: `layout.Paths(folder)` gives the folders of a camera
(`p.recording`, `p.acquisition`, `p.config`, `p.time`, `p.runs` for `fmdt/live`, `p.clips` for
`fmdt/meteor_clips`, `p.ground_truth`) and two files (`p.fmdt_index`, `p.gt_file`); a flat folder (a night of
layout 1, an extract of the Catalog) is read as it is, everything at its root. `layout.cameras_of(night)` lists the folders of the cameras of a night of layout 3,
`layout.night_name(start_utc, tz)` names a night after the date of its evening. The module is also the code of
`tools/night.py migrate` ([Night layout](../../users/night-layout.md#moving-an-older-night-into-layout-3)).

```python
from meteorlink.recording import layout

for cam in layout.cameras_of("/data/nights/2026-12-13"):     # [] for a night of layout 1 or 2
    print(cam, layout.Paths(cam).recording)
```

### segz and logz: the reference implementations of the formats

`segz` reads and writes the compressed segments (`.binz`), `logz` the packed FMDT per-frame logs (`.logz`); both are
also command line tools (`tools/segz.py`, `tools/logz.py`: [tools/README.md](https://github.com/kouchy/meteorlink/blob/main/tools/README.md)). The specifications, not the code, are the reference:
[raw segments](../../segment-format.md), [per-frame logs](../../fmdt-log-format.md). A file without its footer (being
written, or cut by a crash) stays readable: its records are scanned.

```python
from meteorlink.recording import segz

with segz.Writer(path, 1920, 1200, "Mono8", 1920 * 1200, codec="zstd") as w:   # an existing file is refused
    for frame in frames:
        w.write(frame)                       # every frame compressed on its own, with its CRC
segz.frame_count(path)                       # complete frames (0 while it cannot be read)
segz.read_frame(path, 2)                     # the original bytes of frame 2, CRC checked
```

### groundtruth and proposal: labels made by hand

`groundtruth.Store` keeps the labels of one night: one JSON file written atomically, a copy
elsewhere when the application gives one (Campaign: under `STATE_DIR`, on the internal disk), and an append-only
history (`<name>.history.jsonl`) that makes every change undoable. A label carries who made it (`created_by`) and
who changed it last (`author`): the store takes the author as an argument, never from the entry.
`groundtruth.store(path)` gives one `Store` per file, shared by the threads.

```python
import os, tempfile
from meteorlink.recording import groundtruth

st = groundtruth.store(os.path.join(tempfile.mkdtemp(), "ground_truth.json"))
e = st.put({"class": "meteor", "seg_beg": "seg_20261213_221500.000000.bin", "k_beg": 412,
            "seg_end": "seg_20261213_221500.000000.bin", "k_end": 455}, author="Ada")
e["num"]                    # 1: shown as G1, never given twice
st.delete(e["id"], author="Bob")
st.undo(author="Ada")       # the label is back as it was; the history says who undid
```

`proposal.proposal(doc, night, current, size)` compares a file of labels (a visitor's of the Catalog, or another
ground truth) with the labels of a night and returns what is new, changed or the same. It writes nothing: Campaign
accepts the differences through `gt_save`, so every accepted object is signed and undoable.

### fmdtparams: the settings of FMDT, checked once

The four settings an operator may change (`FMDT_PARAMS`: key, variable of the old `run_night.sh`, option of FMDT, bounds,
integer or not), and their check, shared by Campaign and the Catalog: a value reaches a command line only as a
number within its bounds. The other options are checked the same way: `check_fmdt_more` (`FMDT_MORE`, numbers with
bounds) and `check_fmdt_extra` (free options, at most `EXTRA_MAX` = 300 characters of a small alphabet, each one
known to `fmdt-detect --help` and not already set elsewhere).

```python
from meteorlink.recording.fmdtparams import check_fmdt_params

check_fmdt_params({"hyst_lo": 60, "hyst_hi": 110, "knn_d": 10, "trk_ddev": 4})
# ({'hyst_lo': '60', 'hyst_hi': '110', 'knn_d': '10', 'trk_ddev': '4'}, None)
check_fmdt_params({"hyst_lo": 120, "hyst_hi": 110, "knn_d": 10, "trk_ddev": 4})
# (None, '--ccl-hyst-lo must be <= --ccl-hyst-hi')
```

The other modules: `frames` unpacks the pixel formats (Mono8, Mono12p, Mono12, Mono16) and makes the display image
and its PNG; `video` and `overlay` make the MP4 extracts of the viewer (ffmpeg, never through a shell); `rms_write`
writes FF and FTPdetectinfo files.

## How detections and labels are paired

The statistics and the colours of the list rest on it. One to one, the closest pair
first, so that two objects seen at once (two meteors, a meteor and a plane) stay apart. A label made from a
detection stays tied to it; otherwise both must overlap in time (5 frames of margin) and be less than 100 px apart
at the same frames. Tracks linked by hand (**Link tracks**) always win over this pairing, and the pieces of one
meteor that FMDT cut count as one true positive. `fmdt-check` does its own matching and ignores the links.

## Where to change what

| Change | Files to touch | Tests and docs |
|---|---|---|
| A new format reader | `formats/<name>.py` (`Reader` with `name`, `description`, `probe`, `open`; a `Session`); `NAMES` and `_MODULES` in `formats/__init__.py`; for the viewer, a `PiecesNight` in `rmsnight.py` and `night_of`; in the Catalog, `VIEWER_FORMATS` / `EXTRACT_FORMATS` of `catalog/web.py` | a `dev/test_<name>.py` with a fixture made on the fly (as `dev/rms_fixture.py`); [Formats](../../users/formats.md), [The Python package](../../users/python.md) |
| A change of the segment or log format | the specification first, then `tools/segz.py` / `tools/logz.py` (and the acquisition, which writes them) | `dev/test_segz.py`, `dev/test_logz.py` (damaged files too); `docs/segment-format.md`, `docs/fmdt-log-format.md` |
| Something the viewer needs from the application | a method of `host.Host` with an answer for "nothing", then `campaign/recordinghost.py` and `CatalogHost` in `catalog/web.py` | `python3 dev/check_names.py` (the layers) |
| A new field of a label | `review.gt_save` (checked and copied field by field), `groundtruth.Store`; `proposal.FIELDS` if a proposal may carry it | `dev/test_proposal.py`; the page `static/app/replay/groundtruth.js` |
| A new class of label | `groundtruth.CLASSES` (keys 1-6 follow its order), the colours of `overlay.CLASS_RGB` and of the page | [Keyboard shortcuts](../../users/shortcuts.md) |
| Where a file of a night is | `layout.py` (`Paths`; the migration if recorded nights must follow) | `dev/test_night.py`; [Night layout](../../users/night-layout.md) |
| A new FMDT setting an operator may change | `fmdtparams.FMDT_PARAMS` (bounds), then `campaign/presets.py` (the presets), `campaign/nightrun.py` (the command line), the forms of Campaign and of the Catalog | `dev/test_runner.py`, `dev/test_catalog.py`; `dev/mock_server.py` |
| What the viewer shows of a night | `review.replay_info` / `replay.detections` | `dev/test_segz.py`, `dev/test_rms.py`, `dev/test_formats_video.py`; the same answer from `dev/mock_server.py` |
| A new video option | `video.settings` (checked), `video.make` | `dev/test_video.py` |

## Reference

::: meteorlink.recording
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.recording.fmdtparams
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.recording.frames
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.recording.groundtruth
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.recording.host
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.recording.layout
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.recording.logz
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.recording.native
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.recording.overlay
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.recording.proposal
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.recording.replay
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.recording.review
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.recording.rmsnight
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.recording.segz
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.recording.video
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.recording.formats
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.recording.formats.rms
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.recording.formats.rms_write
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.recording.formats.segments
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.recording.formats.video
    options:
      show_root_heading: true
      heading_level: 3
