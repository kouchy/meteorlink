# meteorlink.recording: reading a night

Everything that reads a recorded night, shared by Campaign and the Catalog: the readers of the formats, the frames, the
replay, the tracks of [FMDT](https://github.com/alsoc/fmdt), the ground truth and the proposals of labels. It imports
only itself and `meteorlink.core`. It never writes in a night, with three exceptions: the ground truth store, in its own
files; when the application asks for it (Campaign), `trajectories.json` next to an FMDT run; and the events and the
journal of the keeper (`keeper.py`, a program of its own), in `events/`. None is written where the application
says the night is read only (`host.read_only`).

| Module | Role |
|---|---|
| [`meteorlink.recording`](#meteorlink.recording) | What reads a recorded night: segments, frames, replay, detections, ground truth. |
| [`meteorlink.recording.events`](#meteorlink.recording.events) | An event: the frames kept around a meteor, copied out of the segments of a night as they are, with their rows and a sheet; written, read and checked. |
| [`meteorlink.recording.fmdtlog`](#meteorlink.recording.fmdtlog) | The log FMDT writes for each frame, and the options of a run that change what it means. |
| [`meteorlink.recording.fmdtparams`](#meteorlink.recording.fmdtparams) | The four detection settings of FMDT that an operator may change, their bounds and their check, one copy for Campaign (presets, start of a night, demo) and the Catalog (requests of computation: numbers checked against known bounds, never free text on a command line); also the other options a request of the Catalog may give (FMDT_MORE, FMDT_EXTRA). |
| [`meteorlink.recording.ageing`](#meteorlink.recording.ageing) | What is to become of the events of the nights that keep their meteors only, once they are old or the disk is short of room. |
| [`meteorlink.recording.clips`](#meteorlink.recording.clips) | The clip of an object of a night: its frames with a second before and after, in a small MP4 that is played in the page. |
| [`meteorlink.recording.extract`](#meteorlink.recording.extract) | Frames of a night in one file to take away: a ZIP of a range of frames, their times and their metadata. |
| [`meteorlink.recording.frames`](#meteorlink.recording.frames) | Frames: unpacking of the pixel formats, display image, PNG, latest frame of a folder, pixels at 0. |
| [`meteorlink.recording.groundtruth`](#meteorlink.recording.groundtruth) | Ground truth of the meteor dashboard: objects labelled by a person on the replay timeline. |
| [`meteorlink.recording.host`](#meteorlink.recording.host) | What recording/ asks of the application that embeds it. |
| [`meteorlink.recording.keep`](#meteorlink.recording.keep) | Which frames are kept when only the meteors are: the decisions, from the logs and the index of FMDT. Nothing read nor written in a night. |
| [`meteorlink.recording.launches`](#meteorlink.recording.launches) | The launches of the folder of a camera: what the night runner writes of each one, and what can be told from it. |
| [`meteorlink.recording.layout`](#meteorlink.recording.layout) | The folder of a night: layout 3 (`night.json`, a folder per camera), the paths inside the folder of a camera, the name of a night, and the migration of the nights of layout 1 and 2 (`tools/night.py migrate`). |
| [`meteorlink.recording.logz`](#meteorlink.recording.logz) | Per-frame logs of FMDT in one compressed file (frame_logs.logz): reference reader / writer and command line tool. |
| [`meteorlink.recording.metadata`](#meteorlink.recording.metadata) | What goes with a passage of a night that is taken away, its frames (extract.py) or a video of it (video.py): metadata.json. |
| [`meteorlink.recording.native`](#meteorlink.recording.native) | The optional C module of the decoding (fastpix.c), built on the machine by the installer (step decoder). |
| [`meteorlink.recording.overlay`](#meteorlink.recording.overlay) | What a video may show over the frames (video.py), as the viewer draws it: the labels of the ground truth, the tracks FMDT found, the UTC time of each frame. Needs numpy (without it, no overlay is offered). |
| [`meteorlink.recording.proposal`](#meteorlink.recording.proposal) | A file of labels proposed by somebody else, compared with the ground truth of a night: what it adds, what it changes. Nothing is written here: an operator accepts the differences through the usual save of the ground truth (signed, in the history, undoable). |
| [`meteorlink.recording.removed`](#meteorlink.recording.removed) | The register of the segments of a night whose images were removed: what keeps the numbers of the other frames (this module only reads; the keeper writes it, in the mode that removes). |
| [`meteorlink.recording.replay`](#meteorlink.recording.replay) | Replay of recorded nights for the meteor dashboard: index the raw segments of a night folder, read any frame, and place FMDT detections on the night timeline. |
| [`meteorlink.recording.review`](#meteorlink.recording.review) | Replay of a night and ground truth: sources, frames, detections, labels made by hand, clips. |
| [`meteorlink.recording.rmsnight`](#meteorlink.recording.rmsnight) | A night of RMS (FF files and FTPdetectinfo), or a folder of videos, seen as a night of MeteorLink, so that the viewer of a recorded night shows it as it shows ours: its frames, its times, and the meteors RMS detected as its tracks. |
| [`meteorlink.recording.segz`](#meteorlink.recording.segz) | Lossless compressed raw segments (seg_<UTC>.binz): reference reader / writer and command line tool. |
| [`meteorlink.recording.video`](#meteorlink.recording.video) | A video of frames a..b of a night, as the viewer shows them (display settings of the page, crop, reduction), encoded by ffmpeg in an MP4 file. |
| [`meteorlink.recording.writers`](#meteorlink.recording.writers) | Who writes in a night apart from its runner, for who must not mark its folder read only under it. |
| [`meteorlink.recording.formats`](#meteorlink.recording.formats) | Readers of the recording formats: one module per format, all with the same small interface. |
| [`formats.rms`](#meteorlink.recording.formats.rms) | Reader of the recordings of RMS, the software of the Global Meteor Network: a folder of FF files (FF_*.fits, or the older FF*.bin), each the summary of a block of frames (256 by default) in four images of 8 bits, and FTPdetectinfo_*.txt, the meteors RMS detected. |
| [`formats.rms_write`](#meteorlink.recording.formats.rms_write) | Writing in the formats of RMS (the software of the Global Meteor Network), so that its tools open our frames and our labels without a conversion: FF files (a block of frames summarised in four 8-bit images, MAXPIXEL MAXFRAME AVEPIXEL STDPIXEL) and an FTPdetectinfo file (the meteors, their points frame by frame). |
| [`formats.segments`](#meteorlink.recording.formats.segments) | Reader of the MeteorLink segments: a folder of seg_*.bin (raw frames, one after the other) or seg_*.binz (the same, compressed without loss: docs/segment-format.md), with the session_*.json written by the acquisition (image size, pixel format, frame rate) and, next to each segment, a .csv giving the UTC time of every frame. |
| [`formats.video`](#meteorlink.recording.formats.video) | Videos: a folder of video files (H.264, H.265, MPEG-1/4, MJPEG, FFV1, AVI Y800, ...), read through ffmpeg (ffprobe for what each file holds). |

## How it fits together

Two ways into a recording. The **viewer** (`recording.review`, behind the routes `/api/replay/*` and `/api/gt*` of both
applications) opens the folder of a camera (`<night>/<camera>/`, or a night of layout 2) as a *night*, a timeline of
frames numbered `g` with its detections and labels. The
**readers** (`formats`) open a folder as a *session* with a small fixed interface: the Catalog indexes and
fingerprints through them, and users read their data with them ([The Python package](../../users/python.md)).

![The two ways into a recording: review, the routes of the viewer, and formats, the readers in Python; both end in replay, segz and the C module](../../assets/diagrams/dev-recording-modules.svg){ width="100%" }

`fmdtparams` and `formats.rms_write` stand apart: the first is the one copy of the bounds of the FMDT settings
(used by `campaign.presets`, `options`, `fmdt`, `nightrun` and `status`, and by `catalog.admin`, `runner` and
`web`), the second writes RMS files for the downloads of the Catalog.

**What the package must never do.** Import anything but itself and `meteorlink.core` (`dev/check_names.py` refuses
it): what it needs from an application comes through `host`. Read a folder the host did not give
(`review.night_allowed`, `clip_allowed`). Write in a recording (apart from the command line tools `tools/segz.py` /
`tools/logz.py`, run by a user), with two exceptions decided by the application: the ground truth store
(`ground_truth/ground_truth.json` and its `.history.jsonl` in the folder of the camera, saved by Campaign only), and
`trajectories.json` next to an FMDT run when the application calls `replay.set_traj_dir(replay.TRAJ_IN_RUN)` (Campaign
does, the Catalog never). A reader of `formats` writes nothing, ever. Write, make or remove anything where the host
says the path is read only: `host.read_only(path)` is asked before each of them, by the store of the labels
(`groundtruth.Store`, every change refused with `ReadOnly`), by the trajectories (kept in a folder of the application
instead, `replay.set_traj_dir(replay.TRAJ_IN_RUN, closed)`) and by the tools (`segz`, `logz`, `layout`).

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

`replay.Night` indexes the segments of a night folder (`refresh()` follows a night being recorded, `refresh_tail()`
does it at the price of one `stat` for the live image), locates frame `g` (`locate(g)` → index of the segment, the
segment, frame in it) and reads it: `frame(g)` gives its original bytes, `view(g)` what is fastest to display
([below](#a-frame-from-the-disk-to-the-bytes-sent)). `replay.detections(night)` places the
tracks of FMDT on that timeline ([below](#a-detection-from-fmdt-to-the-timeline)). `rmsnight.night_of(folder)` returns a `Night` for
our segments, an `RmsNight` or a `VideoNight` for the others, so the page shows them all the same way.

`recording.review` holds what the routes call: `replay_sources`, `replay_info`, `replay_frame`, `replay_video` and the
ground truth (`gt_list`, `gt_save`, `gt_delete`, `gt_undo`, `gt_redo`, `gt_proposal`, `gt_export`). Each takes the
query or the JSON body of the request and returns the answer (or `(code, answer)` for a POST). Nights and detections
are cached in memory (`NIGHTS`, `DET_CACHE`): a night of a million frames is indexed once.

The detections of a running night are asked every 5 s by each page that follows it, and the list grows with the
night (870 kB after one hour on the ARM test machine). `review.Followed`, kept with the list in `DET_CACHE`, gives
each track a number (`uid`) and remembers at which revision of the list it came or last changed. The list is
asked with `replay.detections(night, shared=True)`: the tracks as they are kept with the night
([below](#a-detection-from-fmdt-to-the-timeline)), where a track that did not change is the object given the time
before. `update` (under `DET_LOCK`) then looks only at the objects that are new, a few at each request of a night;
a list made of new objects only is compared track by track (`_whole`), with the same result. A request that says
which list it holds (`since`) is answered with the tracks of a later revision and the uids that left (`answer`,
from the last lines of a log of what changed), 0.5 to 5 kB instead of the whole list; any other request gets the
whole list, as does a page whose stamp is not of this list. What the requests read (`Followed.now`) is replaced as
a whole, never changed. The nights read once (`PiecesNight`) have no `Followed`.

### layout: where the files of a night are

Nothing else in the package builds a path inside a night: `layout.Paths(folder)` gives the folders of a camera
(`p.recording`, `p.acquisition`, `p.config`, `p.time`, `p.runs` for `fmdt/live`, `p.clips` for `fmdt/meteor_clips`,
`p.ground_truth`) and two files (`p.fmdt_index`, `p.gt_file`); a flat folder (a night of layout 1, an extract of the
Catalog) is read as it is: everything at its root, the FMDT runs in `fmdt/`, the clips in `meteors/`.
`layout.cameras_of(night)` lists the folders of the cameras of a night of layout 3, `layout.night_name(start_utc, tz)`
names a night after the date of its evening. The module is also the code of `tools/night.py migrate` ([Night
layout](../../users/night-layout.md#moving-an-older-night-into-layout-3)).

```python
from meteorlink.recording import layout

for cam in layout.cameras_of("/data/nights/2026-12-13"):     # [] for a night of layout 1 or 2
    print(cam, layout.Paths(cam).recording)
```

`Paths` also lists what is in these folders now: `sessions()`, `run_dirs()`, `clip_files()`, `tracks_files()` (the
`tracks.txt` of the runs with their size). Each call lists the folder: 0.2 to 0.5 ms on the disk of the ARM test machine
while it records, now and then a hundred times more. **A request that asks several times takes
`Paths(folder).looked()`**: the same folders, each listed once, and again when the listing is more than 1 s old
(`LOOKED_S`: the request waited for another one). The page that follows a night asks its list every 5 s: that
request (`review.replay_info`) listed the folders of the night 9 times, 11 for a night of three launches; it lists
the runs and the clips once each, and the sessions and the segments only when one came
([below](#the-night-looked-at-again-whole-or-its-last-two-segments)). It reads the
list that is kept before it lists, and lists again when another request made the list meanwhile: the list is never
made from files listed before the ones it already holds. What `looked()` gives is not kept from one request to the
next: what comes later is not seen.

### segz and logz: the reference implementations of the formats

`segz` reads and writes the compressed segments (`.binz`), `logz` the packed FMDT per-frame logs (`.logz`); both are
also command line tools (`tools/segz.py`, `tools/logz.py`:
[tools/README.md](https://github.com/kouchy/meteorlink/blob/main/tools/README.md)). The specifications, not the code,
are the reference: [raw segments](../../segment-format.md), [per-frame logs](../../fmdt-log-format.md). A file without
its footer (being written, or cut by a crash) stays readable: its records are scanned.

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
e["num"]                    # 1: its number in the file, never given twice
st.delete(e["id"], author="Bob")
st.undo(author="Ada")       # the label is back as it was; the history says who undid
```

**The undo.** The history is a file that only grows: an undo is one more line, never a line removed. Nothing else is
kept about the undo: `Store._stacks` reads the lines again from the first and rebuilds two stacks. Read the picture
line by line; each line changes the stacks on its right:

![Seven lines of a history and the two stacks after each: add, update and delete go to the changes that can be undone; an undo moves the last one to the changes that can be redone; a redo brings it back; a new change empties the second stack](../../assets/diagrams/dev-recording-undo.svg){ width="100%" }

- Everything survives a restart of the server, and two people see the same undo.
- `undo(seq)` refuses when `seq` is not the next change to undo: somebody else labelled meanwhile, and their change
  must not be undone by mistake. Without `seq`, the last change is undone, whoever made it.
- The labels are written first, the history line after. When the labels cannot be written, no line is added and the
  file is read again.

What the page keeps of the undo is in [Front end](front.md#undo-in-the-page).

The number the Viewer shows (G1, G2…) is not `num`: it is the rank of the label in time (`review.GtContext.markers`), so
it changes when an earlier object is labelled. The history, the undo and the links use `id`, which never changes.

**The frame of a label.** `g` counts the frames of the folder: it moves when a segment is added before. So `g` is
computed at each reading (`Night.label_g`) from what does not move. Follow the two questions, then see the same label
found twice:

![A label holds the name of its segment, the index of the frame in it and the UTC time. A segment of this name, .bin or .binz, that holds the index gives the exact frame; else a segment that holds the time gives the frame at that time; else the label is not shown but stays in the file. Example: the same label at g 3412, then at g 6412 after a segment was added before and its own was compressed](../../assets/diagrams/dev-recording-label-frame.svg){ width="100%" }

- **`.bin` or `.binz`**: names are compared without their extension (`segz.stem`), and compression keeps every frame at
  its index.
- **Never the nearest frame**: a label whose frames are not here would land on another object.

`proposal.proposal(doc, night, current, size)` compares a file of labels (a visitor's of the Catalog, or another
ground truth) with the labels of a night and returns what is new, changed or the same. It writes nothing: Campaign
accepts the differences through `gt_save`, so every accepted object is signed and undoable.

### fmdtparams: the settings of FMDT, checked once

The four settings an operator may change (`FMDT_PARAMS`: key, a variable name nothing reads any more, option of FMDT, bounds,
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

The other modules: `frames` unpacks the pixel formats (Mono8, Mono12p, Mono12, Mono16) and makes the image a page
shows, as a PNG or in a compact form (next section); `native` loads the optional C module that does the slow steps
of it; `video` and `overlay` make the MP4 extracts of the viewer (ffmpeg, never through a shell); `rms_write` writes
FF and FTPdetectinfo files.

### fmdtlog and keep: what FMDT said, and which frames are kept

`fmdtlog.py` reads the log FMDT writes for each frame (`parse_frame`: the objects of the frame, the track each one
belongs to and the type of that track at this frame, what each object follows) and the options of a run that change
what its logs mean (`options_of_command` from its `command.txt`, `options_of_header` from what FMDT printed when it
started). The reader of a night (`replay.FrameLogReader`) and `keep.py` both read a log through it: the same text
gives the same tracks to both.

`keep.py` decides which frames of a launch would be kept by a night that keeps only its meteors. It reads no file of
a night by itself and writes nothing; it is given the logs frame by frame, the index of FMDT and the frames a launch
stored. Frames are named by the `Frame_Index` of their launch, never by a file name nor by the clock.

| Piece | What it tells |
|---|---|
| `RunTracks` | the tracks of one run that are finished (in none of the last `--trk-ext-o` + 1 logs that have their table) and kept: a track that was a meteor the last time FMDT saw it, and a *long meteor*, turned to noise only because it lasted `--trk-meteor-max` frames. Bounded: only the tracks still followed are held |
| `read_index`, `launch_block` | the blocks of `fmdt_index.csv` and their sessions, with what is wrong in them; the block of a launch, the only header between the sizes its record and the next one noted (`launches.py`) |
| `check_run` | whether the logs of a run and its session tell the same frames: while the run goes on, and once it is over (what one side has more at the end is then no fault) |
| `states` | the state of every frame stored: `examined` (a row in the index and a log with its table), `unexamined` (for sure not), `pending` (not decided yet), `unknown` (a run whose logs and session do not agree) |
| `events` | the frames to keep, as intervals: each need with its margin, those that touch made one |

Two rules hold everywhere: a frame FMDT is not proven to have looked at is never taken for examined, and what cannot
be told is `unknown`. Nothing uses these decisions to remove anything yet. `dev/keep_sim.py` plays them on a night
recorded in full, read only, and reports what would be kept (see [Tests and local demos](../testing.md)).
`keep.Follow` reads the block of one launch as the index grows, only what is new each time, and keeps for each
frame what its row says of it (`row_sig`), for the keeper.

### events: the frames of an event, copied as they are

`events.py` writes one event in `events/` of the folder of a camera (`layout.Paths.events`): the frames of one launch
between two `Frame_Index`, taken from closed segments. The keeper calls it (below). Three files named
`evt_<UTC of the first frame>_L<launch>_F<first Frame_Index>`:

| File | What it holds |
|---|---|
| `.binz` (`.bin` when the night is not compressed) | the records of the segments, copied without decoding: only the rank of each record changes. It is a compressed segment like any other ([the format](../../segment-format.md)) |
| `.csv` | the rows of the segments, byte for byte, under their header: no time is computed again |
| `.json` | the sheet: launch, frames, first and last `Frame_Index` and their times as written, the segments they come from, size and SHA-256 of the two other files, and what the caller says (why it is kept, the tracks, the margin) |

Which row goes with which frame is never guessed: the whole `.csv` of a segment must be as a driver writes it (its
header, rows of five columns whose `Frame_Index` grows, as many as the segment has frames, one less allowed in a
segment that was not closed). A `.csv` with a row lost, two rows in one line or a line that is not a row gives no
event at all.

`write` does it in an order meant to leave, after a stop at any moment, either nothing that counts or a whole event:
each record of a `.binz` is decoded and checked against its CRC-32 (a `.bin` has none), the frames are written under
a `.part` name and synced, read again from the disk and compared byte for byte with the sources, then the `.csv` and
the sheet are written the same way; they are given their names and the folder is synced, then the frames are given
theirs, last, and the folder is synced again. A folder that cannot be synced is an error. An event exists when its
file of frames has its name; `leftovers` lists what a stop left and `clean` removes it. A name that is taken is
never written again: an event is not replaced. `verify` reads an event back against its sheet (`deep`: every frame
decoded), and is what says that an event is whole. One program at a time writes in `events/`: the caller holds the
lock of the camera. Nothing is written, named or removed in a folder that is read only, also when the mark comes
while an event is written.

## A frame, from the disk to the bytes sent

The Viewer asks for one frame at a time (`/api/replay/frame.png`, answered by `review.replay_frame`). On a small
machine this path decides how many images per second the Viewer shows, so every step of it is timed and sent with
the image (`srv` in the `X-Frame-Meta` header): the Viewer shows them when you click its images per second. What the
page does with the answer is in [Front end](front.md#a-frame-from-the-answer-to-the-canvas).

Read the picture from top to bottom: one record is read, one of three ways gives its pixels, one function makes the
image, and the image leaves in one of two forms.

![A frame on the machine: its record is read, then fastpix_planes, fastpix_frame or Python give its pixels, display_image makes the image, and it is sent as a compact form or as a PNG](../../assets/diagrams/dev-recording-frame-machine.svg){ width="100%" }

| Step | Code | What it does, and why that way |
|---|---|---|
| 1. Find the frame | `Night.locate(g)`; for the live image (`g < 0`) `Night.refresh_tail()` first | a search in the list of the first frame of each segment gives the segment and the frame `k` in it |
| 2. Read its record | `segz.Reader.read_record(k)` | one seek to the offset the index gives, 16 bytes of record header, then the payload. A raw `.bin` segment has no record: `frame_bytes` are read at `k × frame_bytes`, and steps 2 and 3 end there |
| 3. Decompress and check | `segz.Reader.view(k)` | the three ways of the table below; the CRC-32 of the frame is always checked |
| 4. Make the image | `frames.display_image` | the 8 high bits of each pixel, the digital gain (it brings the low bits in), the levels as a table of 256 values, one pixel kept in `f` (Resolution 1/`f`) |
| 5. Pack it | `frames.planes_of`, or a PNG | the compact form when the page asks `pack=zstd` or `pack=deflate` and numpy is there, else a PNG |
| 6. Answer | `get_replay_frame` of `meteorlink/web.py` | the body, and the facts of the frame in `X-Frame-Meta`. During a night this work runs at a low priority, one image at a time for four processors (`machine/cores.py`, `Gate`): the camera comes first |

### vidseg: a segment that is a video

`vidseg.py` reads the videos `encode.py` makes, for `replay.Night` and the reader of the formats. A segment is then
one of three files of the same name, and `vidseg.list_segments` gives the rawest one that is there (`.bin`, else
`.binz`, else `.mkv`); `segz.list_segments` still lists the first two only, for who looks at what a driver is
writing.

| Name | What it does |
|---|---|
| `list_segments(folder, both=False)` | one file per segment in time order; `both=True`: every file, for the sizes on disk |
| `frame_count(path)` | the rows of the `.csv` next to the video (the encoder checked that they are as many as its frames); `ffprobe` counts them when there is no `.csv` |
| `read_frame(path, k, w, h)` | frame k, in the format `pixel_format(path)` says (`Mono8`, `Mono10`, `Mono12`): `ffmpeg` decodes the block that holds it (from a key frame to a later one, 25 frames at most; the key frames are read in the file), and the last blocks are kept in memory (400 MiB for the whole process); several requests for one block share its decoding |
| `read_ahead(places)` | the blocks of these places (path, k, w, h) are decoded meanwhile, two that follow each other with one `ffmpeg` (`RUN`), by one thread for the whole process that ends when nothing is wanted any more; no decoding is awaited, no error is said; nothing is made ahead when it would push out a block in use (a second playback at the same time). While the layout of a file is not known, it is read first: its blocks are to be asked again |
| `prepare(places)` | the same for a page that stands on a frame: what another place wanted so is dropped, and the answer is how far all is, 0 to 1 |
| `played(path, k, w, h)` | a playback has gone past the block of frame k: the first one to leave the memory |
| `frames(path, w, h)` | every frame in order, with one `ffmpeg`; the error of a video that did not decode whole comes at the end: what was given is then not to be kept |
| `VideoError` | no `ffmpeg`, a size that is not the one of the night, a video that does not hold as many frames as its `.csv` has rows or whose times are not regular from 0, anything `ffmpeg` says, a decoding that does not end by itself after exactly the frames asked: never another frame |

A block of 1920 x 1200 frames takes 0.7 to 0.9 s to decode on the ARM test machine, for 1 s of night. A page that plays a
night says so (`play=1` in `/api/replay/frame.png`, when it shows at least one frame out of 25), and `Night.read_ahead(g)` has the three blocks that follow the
frame served made ready, in the next segment too; it asks again when one is left, so that two are decoded together
(on a Raspberry Pi 5, 2048 x 1536: 24 frames in 0.47 s, 48 in 0.74 s). `Night.ready(g)` does it before the playback, for
`/api/replay/ready`: the block of the frame shown and the two after it. Not while a night is recorded: Campaign drops `play` then, so that
no decoding nobody waits for starts next to an acquisition, and a playback of a video may skip frames. The folders of
videos of other tools (`rmsnight.py`) are read by their own reader, and nothing is made ahead for them.

Where `ffmpeg` starts is read in the file: one pass of `ffprobe` lists the time written for each frame (kept while
the file does not change), and `-ss` is put between the time of the frame before and the one of the first frame
wanted. No frame rate is trusted. `ffmpeg` writes the frames twice, their bytes on its output and the time of each
in a small temporary file of the system (`-f framecrc`), and those times must be the ones of the frames asked: as
many frames from another place are refused. `Night.video_frames(s, k, n)` and `Night.has_video()` tell who must know that a
frame is not as its session file describes it (the runs of the Catalog and its extract for RMS refuse those; the other extracts give them decoded).

In `replay.Night` a segment that is a video has `video` true, `codec`, and the `fmt` (`"Mono8"`, `"Mono10"`, `"Mono12"`) and `fb` of its
video, whatever its session file says: read in the register of the encoder, else in the file. The `meta` of each of its frames has that
`"fmt"`, `"encoded": "H.264"` and `"bits"`, so that all that turns a frame into an image treats it as such a one. Its numbers, its times (`_load_csv`) and its place in
the night are those of the segment: nothing is read in the video for them. `events.images_path` gives the video of
an event when it is all that is left of its frames, and `Night._frame` reads it the same way for a segment that
is gone. `events.verify` refuses such an event for now: its sheet describes the file it was made from.

### encode: a file of raw frames in a checked video

`encode.py` turns one closed file of raw frames (a segment or an event, `.bin` or `.binz`) into a video
of the same name next to it ([the format](../../video-format.md)). It makes one video and returns its sheet: it
**removes nothing** and keeps no register, and the raw file is only read. The encoder calls it.

```python
sheet = encode.encode_file(src, "high", speed="superfast", check="read")   # EncodeError: no video is left
```

| Name | What it is |
|---|---|
| `QUALITIES` | name → `Format(codec, bits, lossless, crf)`: [the list](../../video-format.md#3-the-file). `lossless` and `high` are H.264 on 8 bits |
| `speeds(quality)` | `SPEEDS`, the presets of libx264 and libx265 that are offered (`ultrafast`, `superfast`, `veryfast`, `fast`); FFV1: `standard` alone; `h264_10_high`: `ultrafast` alone, the high qualities of H.265: `superfast` alone (`ONLY`) |
| `limits(quality)`, `title(quality)` | how far a pixel may be from its source; its name in words |
| `lacks(quality)` | `None`, or why this machine cannot make it (the encoder or its bits missing from ffmpeg, no numpy for 10 and 12 bits) |
| `CHECKS` | `count`, `read`, `compare`: each does what the ones before do |
| `BITS` | the pixel formats that can be encoded, and their bits; `refusal(fmt, quality)` says why another one cannot, or has fewer bits than the quality |
| `available()` | `None`, or why no video can be encoded here (no ffmpeg, no ffprobe, no libx264) |
| `high8(data, w, h, fmt)`, `high_bits(..., bits)` | the 8 high bits of every pixel of a raw frame; the 8, 10 or 12 ones |
| `Stopped` | the `EncodeError` raised when `stop()` of the caller said to end |

The source must be closed and whole: a `.binz` with its footer, a `.bin` of a whole number of frames (its size and
pixel format are given by the caller), and a `.csv` as a driver writes it with exactly one row per frame
(`events._rows`). The order is meant to leave, after a stop at any moment, the raw file as it was and no video that
was not checked: ffmpeg writes `<name>.mkv.part` from the frames given on its standard input; the file is synced and
read again (from the disk where the system can drop its cache); it is checked at the level asked; the source and its
`.csv` are looked at again (a size or a date that changed gives no video); the file is given its name, never in the
place of a file that has it, and the folder is synced (a folder that cannot be synced is an error, and the video is
removed). A
`.part` of the same name found at the start is what a stop left, and is removed: one program at a time encodes in a
folder. The folder is asked read only (`host`) before the `.part` is made, every 25 frames while ffmpeg works (it
is then stopped, and its `.part` left as it is) and before the name is given. As `events.write`, it is for a
program that ends, not for the server. `read` says that the file decodes whole, not that its pixels are right:
who removes a raw file for good asks for `compare`.

ffmpeg is stopped when it takes longer than `TIMEOUT_S` plus `TIMEOUT_FRAME_S` per frame. With numpy the 8 high
bits and the comparison are several times faster; without it the same is done in plain Python. A Mono12p frame of a
`.binz` stored split already starts with its 8 high bits: they are taken there, after the CRC-32 of the frame was
checked. The source is read by a thread a few frames ahead of ffmpeg (`_ahead`). Measured on a Raspberry Pi 5, a segment of
119 s (1920 x 1200, `high`, `superfast`, `compare`): 161 s without these, 122 s with them. On that machine, with
nothing else running, `compare` included: `high` 24 frames per second with `superfast` and 30 to 32 with `ultrafast`, `lossless`
30 and 47 to 50 (two measures).

### keeper: the events of a launch, and what could go

`keeper.py` is a program of its own, started as `python3 tools/keeper.py CAMERA_FOLDER --launch N` (the tool first
learns which folders of this machine are read only). It follows one launch while it records, or after it. In witness mode, the default, **it removes nothing**: the night stays whole. Each turn (`Keeper.step`):

1. the segments the driver announced and closed are read once. A segment is taken only when its first `Frame_Index`
   is the one announced, its `.csv` is as a driver writes it with one row for each frame, and for every frame FMDT
   was given (the rows of the index that come later are compared as they come), the `.csv` and the
   index of FMDT say the same time, counter and timestamp. Any other segment is left alone for good, and said;
2. the index of the launch (`keep.Follow`) and the logs of each run (`Logs`: frame files, then `frame_logs.logz`
   once they are packed) are read on from where the turn before stopped;
3. what is to be kept and can no longer change is written with `events.write`, then checked with `events.verify`:
   the meteors with their margin, the short holes FMDT did not look at, the passages people labelled. An event still
   growing is written by pieces of 60 s. Frames already in an event are never written again;
4. each closed segment is judged, and the answer goes to `events/keeper.jsonl` when it changes: `would_remove`, or
   why not (`why_not`: frames not decided or unknown, a long hole, frames to keep that are in no event yet, labels
   that cannot be read or that go on in a segment still open, a short hole that may still grow, still in the buffer
   of the driver). A segment is never said to go while a frame of it may still be needed: what a track still
   followed, a log still to come or a run that gets killed (its last 2 s count as not examined) can reach is not
   settled.

The night runner starts it for a launch in two cases. **Start asked for the meteors only** (**Keep**,
`campaign/keepmode.py`): the keeper that removes, [below](#the-mode-that-removes). Or a **trial key** names the night
(`campaign/keepkey.py`: a file `keeper_trial.json` next to the configuration of Campaign, written by hand, naming one
camera and one folder of nights; refused where the folder is read only, without detection, or when the driver does
not say it announces its segments and follows the runs of FMDT): a witness, in a night recorded in full. The key is
asked when the plan of the night is made and again each time the keeper is started. The runner never waits for the keeper while the driver records, and nothing of it can stop the night: a
keeper that ends is started again after 30 s, 1, 2, 5 and 10 minutes, then left. While the driver records the runner
reads the key and asks no disk anything (a disk that hangs must not hang the night). At the end of the launch the
runner does not wait either: it stops the keeper and hands its last turn, which writes the events the end settled, to
a process that outlives it (a transient systemd unit, or a session of its own), as it does for the packing of the
logs. That last turn gives up after 30 minutes if the launch is still not over. A keeper that finds
another one at work in the folder (exit code 4) is asked again every minute, without counting as a failure.

A keeper that is asked to end (`SIGTERM`) starts no further event: its turn ends, it writes its `ended` line with
`why: stopped`, and ends with code 1. The last turn handed over (`--give-up`) waits up to two minutes for the lock of
the keeper it follows, which may still be ending a write. Once its own launch is over, the program also finishes the **launches before
it** that are over and that no keeper ended well (a runner started again after a crash: the keeper of the launch
before died with it, and no keeper is started for a launch that is over): one turn or two each, a `started` line with
`after`, an `ended` line, and no new one once `--give-up` is past. A launch is ended well when its last `ended` line says `ok`, `over`, nothing `missing`,
nothing `unread` and no `why`.

After each turn the keeper rewrites `events/keeper_state.json` (when it changed, and every 30 s): what the turn found,
for who shows it. Nothing reads it back to decide anything. The status of Campaign (`status.keeper_info`) gives Monitor
what Start asked or the trial key as long as its file is there, what the runner says of its keeper, that state and the last events (`events`: their names; `events_info`: `{name, utc, seconds, frames, bytes, video}` of each, as far as its sheet and its file tell): a
**Keeper** tile (events written, segments it would remove, how far behind it is) and the list of the events.

<a id="the-mode-that-removes"></a>
**The mode that removes** (`--mode meteors`) is what **Keep: Meteors only** of Start asks (`campaign/keepmode.py`;
the trial key never asks for it). The plan of the night then holds `"keep": {"mode": "meteors", "margin_s", "hole_s",
"buffer_s", "by": "start"}`. The conditions of the mode (detection on, a preset with `--trk-all`, a driver that says
`fmdt_run` and `segment_lines`, segments of 300 s at most, a buffer of 5 min and 3 segments at least) are asked three times, and what the folder holds (no full recording: once, when the plan is made): by Start, which refuses the night (a scheduled evening, where nobody
can choose again, is recorded in full with its reason, `keep.why`, and Monitor raises an alert); by the night runner
(when it opens the launch and in `Runner.keep_removes`), which writes `meteors` as the mode of the launch only when they hold, else `full` and a
warning in capitals; and run by run by the keeper. The runner starts the keeper with `--mode meteors --with-parent
<its pid>`: once the runner that started it is gone (killed, outside systemd), it removes nothing more. The end of
the driver stops that keeper at once. The last turn handed over at the end of the launch is given `--mode meteors
--drain` only when **the night reached its end**: it then removes what is left of the buffer, and does the
same for the launches before it in that folder (also those a witness ended well: a driver that failed kept its
buffer, and the night tried again reached its end), each only when its own record says `meteors`, it is over, and
with the margin, the hole and the buffer its own keepers were started with (the `started` lines of the journal; of several, the
widest margin and the shortest hole; none: a witness). After any other end (a stop by hand, a driver that failed, a shutdown) the last turn is a witness: the
buffer stays, and the log gives the command that empties it, with the margin of the night; the runner notes the night as soon as it records, so a power cut loses nothing of it (`campaign/keepleft.py`, `keep_left.json` in the state folder, the last 20), and Monitor lists the nights noted and shown that still hold a buffer (`keep_left` of `/api/status`), each with a button that runs that command (`POST /api/keeper/drain`: only a night listed, never one that records nor one in a folder that is read only; the margin, the hole and the buffer are read from the journal of the keepers, `keeper.journal_facts`). The log of the runner says the mode in capitals, and
the Keeper tile of Monitor shows **REMOVES**. The bench of the keeper and the bench of nights (`--keeper-removes`, which asks it as Start does)
play it. In that mode a segment that could go has its file of images removed, and only that file: its `.csv`
stays, and the register (`removed.py`, `events/removed.jsonl`) is given its line first, so that the reader of a
night keeps the segment at its place and every frame at its number. Three locks: the option, the record of the
launch that must say `meteors`, and `--drain` once the launch is over (without it, what is left of the buffer when a
launch ends is kept). Just before a file goes (`Keeper._take_away`), in this order: nothing is to be written in the
folder of the camera, in `recording/` or in `events/` (a folder that is read only loses nothing either); each event
that holds a frame of the segment reads back from the disk as its sheet says, and those events hold every frame of
the segment that is to be kept; the labels of the night, read again, ask for what they asked; the file is the plain
file of `recording/` that was read, of the same size, with its `.csv`; the line of the register and the folders are
on the disk and the line reads back; the labels did not change meanwhile. The first thing that is not as it must be
leaves the file, the journal says why, and it is tried again 30 s later. A segment next to a long hole or to frames
of which nothing can be told, within the margin, does not go either: a meteor found there later keeps its margin
(until the frames of that hole are given up without analysis, see the second look below).
The launches before it that a keeper without `--drain` finishes are followed as a witness does: nothing of them goes. A stop between the line and the removal leaves both: the file wins over
its line, and a later turn does it all again. A keeper that starts again finds what went in the register, reads the
`.csv` that stayed, and counts those segments as `removed`, not as left alone. A journal line `segment` with
`removed` says each file that went.

Nothing that counts is in memory only: a keeper that starts again reads the folder again and finds the events already
written. One keeper per camera (`flock` on `events/keeper.lock`). The lines of the journal: `keeper` (`started`,
`ended`), `event`, `event_failed`, `event_wrong`, `leftover_removed`, `segment` with `left_alone`, `would_remove` or `removed`,
`run` with `not_examined` or `problem`, `turn_failed`; and for the second looks `catchup` (`started`, `read`,
`failed`, with its hole), `unanalysed` (the frames given up without any look) and `spared` (the frames recorded
while FMDT was stopped on purpose). The lines of a turn are given to the disk at once, and the
line of an event as soon as the event is written (a turn that writes large events lasts minutes; the state file is
written again then too). The launch
is over when its record is closed, or when its driver is gone (nothing left of its session, or the machine
restarted) and either another launch followed or 200 s passed. A segment or a `.csv` that cannot be read at a turn is
asked again at the next one, and the segments next to it are held back meanwhile.

**Reading what went.** `replay.Night` keeps a segment that went at its place (the register), and gives a frame of it
from the event of its launch that holds its `Frame_Index` (`_in_event`: the sheets of `events/` are listed again
when the folder changes, a sheet is read once, the rows of 16 events are kept); the facts of the frame then name the
event (`event`). A frame no event holds is `NotKept`, as before. `Night.kept()` gives the page, in `kept` of
`/api/replay/info`, the frames of the segments that went which an event holds: the timeline hatches the rest, and a
step goes over the rest only (`rGone`, `source.js`). `Night.absent(a, b)` gives the first frames of a range that are
in no file: a video is refused only for those (`review.replay_video`), and the page cuts the range it asks at the
nearest of them on each side (`rGoneIn`).

Known limits: a label that names no segment (placed by its time in the Viewer) is only said, not kept; the edges of
a long hole and of a run of which nothing can be told keep their margin only as segments that do not go (no event
is made of them); no lock is shared with who saves the labels (they are read again twice just before a file goes);
a keeper asked to drain that is refused a file ends without trying again (its journal says why); an event damaged
after its segment went is counted (`events_wrong`), and what it held is lost.

### catchup: a second look of FMDT

`catchup.py` is a program of its own too, `python3 tools/catchup.py RUN_FOLDER [--with-parent PID]`. FMDT is sometimes away while a
night records; the frames it did not look at are still in the segments. One passage gives a list of them to a run of
FMDT of its own, beside the run that follows the camera and out of its way: nice 19, the idle class of the scheduler
(next to nothing of a processor something else wants) and one processor only, the second the program may use. On the
ARM test machine a passage at nice 19 alone made the FMDT that follows the camera miss frames; this way it misses none,
and the passage reads about 13 frames per second there (half the rate of the camera). **It removes nothing** and writes
only its own folder and the logs of its FMDT. The keeper starts it for the long holes (below). With `--with-parent`
it stops by itself once it is no more the child of that process.

| In `RUN_FOLDER` | Who writes it | What |
|---|---|---|
| `job.json` | who asks | the frames (`[segment, place, how many]`, in order), the size, format and rate of the frames, the conversion to 8 bits the driver of the launch had (`shift` and `black`, always told, and the options of the automatic black level), FMDT and its options, the folder of its logs |
| `command.txt`, `tracks.txt`, `stderr.log`, `log_path.txt` | the program | as the night runner writes them for a run that follows the camera |
| `index.csv` | the program | one row per frame FMDT took whole, in the columns of `fmdt_index.csv`: session 1, the frame of FMDT, its `Frame_Index`, what the `.csv` of its segment says of it, the black level subtracted |
| `state.json` | the program | `running`, then `ended` (every frame given, FMDT ended by itself with code 0) or `failed` with `why`; `frames` given of `of` |

- **The same readers.** `keep.read_index`, `keeper.Logs` and `fmdtlog.options_of_command` read this folder as they
  read a run of the night.
- **The conversion** is the one of the drivers, `max(0, raw − black) >> shift`. The automatic black level is
  measured as `drivers/common/mldriver.py` does, and anew after a gap in the frames. A driver of its own may measure
  it differently (the Basler one takes the noise from neighbouring pixels): the second look is not, pixel for pixel,
  what the first one would have been. Frames of more than 8 bits need numpy.
- **Checked before anything is written:** the job, and each segment: its size, its format, its frames, a `.csv` as
  a driver writes it whose rows are surely those of the frames asked (`events._rows`, asked as the keeper asks it), a `Frame_Index` that grows over the whole passage. The options of
  FMDT that name its input or anything it writes are refused under each of their names (`--vid-in-path` and
  `--in-video`, `--log-path` and `--out-stats`, `--log-hexa`, any name that holds `path` or starts with `--out-`).
  A passage is never done twice in one folder, and nothing is done where the folder of the run or the one of the
  logs is read only. A passage refused there writes nothing, no `state.json` either: the program says why and ends
  with code 2 (0: `ended`, 1: `failed`).
- **FMDT is never waited for without end.** The frames go through a FIFO made in the temporary folder of the
  system (not every disk of a night can hold one), opened without blocking. An FMDT that does not open it within
  10 minutes, or takes nothing for 10 minutes, is killed, and the passage is `failed`; so is any error in the middle (a disk
  that is full). Once its input is closed FMDT has 10 minutes to write its tracks. On SIGTERM the program ends
  FMDT first.

#### encoder: the events and the segments in videos

`encoder.py` (the program `tools/encoder.py`) replaces the raw file of each event by a [checked video](../../video-format.md)
of its high bits, or, in a full recording, the one of each segment. It is a program apart from the keeper, which never knows of it: `events.verify` answers for an event
whether its frames are in the raw file or in the video. Only a launch whose record holds `"codec": {"quality", "speed"}`
is touched: its events when its mode is `meteors`, its segments when it is `full`. The night runner writes `codec` from the plan of the night, where Start puts it (`campaign/codec.py`).

`convert()` does it in this order for an event, and the raw file goes last:

1. the event is verified: its raw file, read again from the disk, is the one its sheet describes;
2. the video is made and compared with it, frame by frame (`encode_file(check="compare")`);
3. the video is read as the Viewer will (`vidseg.frames`);
4. its own sheet is written, `evt_….mkv.json`. The sheet of the event and its `.csv` are never written again: a power
   cut cannot cost them;
5. the video is read again from the disk against that sheet;
6. the raw file, which must not have changed since 1, is removed, unless the folder was marked read only or the
   program was asked to stop.

As long as the raw file is there it is the event. What a stop leaves next to it is made again, or, when the video and
its sheet are whole, only 5 and 6 are done.

**The segments of a full recording** (`convert_segment()`) go the same way, always compared frame by frame before the
raw file is removed:

| Step | What differs |
|---|---|
| which | a segment its launch is proven to have written (`launches.Launches`), closed for good: its driver announced a later one, or is over. The oldest first. One that a power cut left without its end (a `.binz` without its footer, a `.csv` that has not one row per frame), or that has two raw files, stays raw. Not in a night that has a witness keeper |
| 1 | there is no sheet: each frame of a `.binz` is checked against its CRC-32 while it is read. A `.bin` has none: it is trusted as it reads |
| 3 | the first, the middle and the last frame, read as the Viewer does, are compared once more with the raw file |
| 4 | the sheet of the video goes to a line of `recording/encoded.jsonl` (`encoded.py`), on the disk before the raw file goes, with the size and the SHA-256 of the `.csv`: no frame of a video is read without it, and a driver does not sync it, so it is synced here |
| 5 | the video and the `.csv` are read again from the disk against that line, also by a program that starts again and finds them next to the raw file |

One segment is encoded at a time: with `compare` one takes three of the four cores of a Raspberry Pi 5 (two with `--check-threads 1`, as while the night
records: at the usual priority and with two threads the check slowed a camera of 25 frames per second down to 18), and two at the same
time each took twice as long. An encoder that does not hold the rate of the
camera loses nothing: the raw files wait and take room. It says so (`LATE`) when the oldest has waited for `LATE_S` (10 minutes), or twice as long as it lasted when that is more, and each time
that doubles; `since` and `rate` in the state file say it at any moment. The room asked on the disk is the size of the
raw file, then twice the share the last video took, and the size of one more raw file for the segment being written. When none is
written (a driver that waits for room, a night that is over) little is asked: only the encoder can then make room. The driver must announce its segments (`segment_lines`).

The night runner starts it with the driver (for events `nice 19`, disk class idle, one thread; for segments `nice 10` and two threads, one
when it checks a video: it has a rate to hold, and the recording comes first) and starts it again when it ends, as it does for
the keeper. At the end of the launch what is left goes to a unit `meteorlink-encode-…`, which ends by itself once the
launch is over, no keeper holds its lock and nothing is left. A file that fails three times stays raw. Exit codes: 0
done, 1 stopped or a file failed, 2 a later launch that asked for a codec has its own encoder, 3 nothing is written there, 4 another encoder works there.
`events/encoder.jsonl` has a line for each event or segment (`encoded`, or `failed` and why), `events/encoder_state.json` says what
waits (`waiting`, `waiting_bytes`), when that is late (`late_after`), what was done by this program (`done`) and since the
beginning of the night (`total`), and that it is over (`ended`).

#### ageing: what becomes of the events later

`ageing.py` encodes the raw events of a night once they are old, or the disk short of room. **The raw file of each is removed**, last, once
its video was compared with it, as the [encoder](#encoder-the-events-and-the-segments-in-videos) of a night does. A launch asks for it in its
record, and nowhere else:

```json
"ageing": {"quality": "h264_10_high", "speed": "ultrafast", "days": 30.0, "free_gb": null,
           "clock": true, "place": {"disk": "5E2C-91A0", "path": "meteors/2026-12-13/East"}}
```

`clock`: the clock could be trusted when the launch started; else its events, named by it, never go by age, and go last by room. `place`:
where it was recorded; a copy, or a folder moved or renamed since (by `tools/night.py migrate` too), is left alone.

| Function | What |
|---|---|
| `checked(rule)`, `asked(rec)` | the rule of a launch, `None` for a night of before, one recorded in full, one that has a codec already, a record that cannot be read, a value out of its bounds, a codec whose videos are larger than the raw files |
| `look(folder, boot)` | the raw events of the folder of a camera, but those that failed within the last day, or on three days (`put_off`, read in `events/encoder.jsonl`), or why it is left alone: it is read only, one of its launches is not proven over, its keeper or its encoder works, it is not where it was recorded |
| `decide(events, free, now, clock)` | what is to be done, the oldest first: `age` (older than `days`), then `room`, as many as it takes for the disk to have `free_gb`, what the old ones give counted first, the cameras of one disk together |
| `Clock.good(synced)` | `None`, or why nothing may be said old: a clock that leaps would make every event old at once, so it must be synchronized and have kept the pace of the machine for an hour |
| `survey`, `summary` | one look at every night, and its counts for a page: nothing is written |
| `Worker.run(todo)` | does it, one event at a time; it ends when ffmpeg lacks, or when three events in a row fail. Before each one, the lock of the encoder of its folder is taken and `look` asked again: a folder marked read only, a launch that may record, a keeper, a rule that changed since leave it as it is. By room, it stops as soon as there is enough; by age, as soon as the clock leaps. Stopped or killed at any moment, it leaves events that read back, and the next turn goes on |

`python3 tools/ageing.py` prints what is to be done for every night of the machine, or for the folders given, and does nothing; `--in-days 60` as if
it were 60 days later. Campaign runs it with `--do --clock-good`. By hand, `--do` alone does what goes by room, never by age.

#### The keeper asks for the second looks

With `--catchup` (the night runner gives it to every keeper it starts, a witness too, and so does the removal of
what is left of a buffer), a keeper gives each **long hole** to a second look, and reads it as a run of the launch.

| Step | What |
|---|---|
| when | the hole is whole (the stored frame after it is decided), or the launch is over; while FMDT is away for good and the driver goes on, once the hole at the end holds `CATCHUP_MAX_S` (10 minutes) of frames, or half the buffer when that is less |
| what | the first `CATCHUP_MAX_S` of the hole, with the margin before and after, `CATCHUP_LAP_S` (2 s) at least, so that an object across an edge of the hole is whole in one of the two looks; the segments of those frames cannot go once the hole is a long one. (With a margin under 2 s two cases are not covered yet: a segment just before the hole that went before the hole was 30 s long, and what is left of a hole after its last part when it is 30 s or less.) A longer hole takes several passages, one after the other |
| how | `job.json` in `fmdt/catchup/<launch>_c<k>/`: the frames from `_sources`, the conversion to 8 bits from the session file of the driver (`fmdt_shift`, `fmdt_black` and its options; a shift left to the driver is not guessed, except for Mono8), FMDT and its options from `args.json` of the last run of the launch (the night runner writes it beside `command.txt`), the logs beside those of that run. Then `tools/catchup.py`, a child of the keeper, **one at a time** |
| read | only a passage that `ended`: its `index.csv` must name exactly the frames asked, in order; then `_run` reads its options, its logs and its tracks as those of a run. Its frames are examined, its tracks are kept. A passage with a problem counts for nothing (it never turns examined frames into unknown ones) |
| again | a passage that failed is asked again `CATCHUP_AGAIN_S` (60 s) later; frames `CATCHUP_TRIES` (2) passages were asked for, with the FMDT a passage would be started with now, without making them examined (those of earlier keepers count) get no other, then that part of the hole is given up (below). A passage stopped with its keeper is no try. One that ended and cannot be read (its index, its logs, a segment) is asked at `CATCHUP_WAITS` (20) turns, then counts for nothing; meanwhile it holds back nothing but its own hole |
| after | the logs of a passage read or failed are packed beside it (`frame_logs.logz`), verified, and the frame files removed |

- **While its frames are a long hole a segment does not go**; they stop being one when a passage that reads back
  made them examined, or when they are **given up** (`_unlooked`, only where the images of the launch are removed):
  the frames no passage can read (`CATCHUP_TRIES` passages asked for them failed, or none can ever be asked), once it
  left the buffer or the launch is over; and, while the launch goes on, any frame of a long hole that left the buffer.
  Each gets a line `unanalysed` in the journal, `keeper_state.json` counts them (`unanalysed`), and Monitor raises
  an alert while the night records with its keeper (the last turn and a keeper asked later only write the journal). Never the frames of a passage that runs or is to be read.
- **FMDT stopped on purpose** (`detection.state` is `paused` in the record of the launch): nothing is given up
  during those turns, and every frame from the first one FMDT did not get to its next row is `spared`: while the launch goes
  on such a frame is never given up, whatever the passages did (an FMDT that fails now says nothing of it). The
  other frames are asked first (a hole is cut where the spared frames begin and end): they are the ones that leave
  the buffer. What left the buffer is told by whole segments. While the launch goes on a passage
  at spared frames takes a quarter of the buffer at most (`CATCHUP_SHORT_S`, 60 s, at least), so that the slot is
  soon free. The hole of the stop is spared whole once it grows no more. They are written to the journal (`spared`, every `SPARED_S` and when the stop ends); a
  keeper that starts reads `unanalysed` and `spared` back from it (`journal_frames`).
- Once the launch is over nothing is given up for being old: what is left gets its second look.
- **A keeper that starts again** lists `fmdt/catchup/` once and reads the passages that are there. One left
  `running` by a keeper that is gone is left alone, and counts for nothing.
- **The end of a launch.** The keeper of the launch is stopped with the driver, and its passage with it. The last
  turn asks again, and does not end while passages are to come: a turn tells `catching` (how many) and `caught`
  (passages read), both in `keeper_state.json`. Each passage read of its own launch, and each frame the passage
  that runs gives, gives it its `--give-up` time again. Once a launch started after this one in the folder and its driver may still live (the night was tried again), it ends at once and leaves
  them for later: the keeper of the new launch waits for its lock. A program
  that ends before them (`--once`, `--give-up`) says `the second looks of FMDT are not finished` as its `why`: the
  launch is not told as done, and what is left of its buffer can be asked again.
- **Without what a second look needs** (no `args.json`, a session file that does not tell the conversion), none is
  asked, it is said once, and, once the launch is over, nothing is waited for. A cause that may pass (a file that cannot be read now, a
  folder that cannot be made) is asked again `CATCHUP_AGAIN_S` later.

### Three ways to the pixels

`Reader.view(k)` picks the fastest way the segment and the machine allow. All three check the CRC-32 of the original
frame; a frame the C module refuses goes through `Reader.read`, which says what is wrong.

| The segment | Way | What comes out |
|---|---|---|
| zstd, `Mono12p` stored split (transform 1) | `fastpix_planes`, in C | a `segz.View`: the two planes as they are stored. The frame itself is never kept |
| zstd, stored as it is (transform 0: `Mono8`, `Mono12`, `Mono16`) | `fastpix_frame`, in C | a `segz.Pixels`: the bytes of the frame in the numpy array they were decompressed into, no copy |
| anything else (lz4, bit planes, no codec), or no C module | `Reader.read`, in Python | a `segz.Frame`: the original bytes, with `planes` beside them when the segment is stored split |

Why a C module (`fastpix.c`, loaded by `native.py` through ctypes):

- **No copy.** On a small machine the memory, not the processor, limits the images per second.
  `fastpix_frame` decompresses straight into the array the image is made from (`np.empty`: not filled with zeros
  first), then computes the CRC over that array: no copy of the frame is made. `fastpix_planes` decompresses into
  the planes; the CRC is the one of the original frame, so the frame is rebuilt by pieces of 8192 pairs of pixels in
  a small buffer, only to be checked, and thrown away.
- **The other threads run meanwhile.** A call through ctypes releases the lock of the interpreter: several images
  are made at once, and the status of the page is answered during it.
- **The CRC by the processor.** On ARM64 Linux (built with GCC) the CRC-32 instruction is used when the processor
  has it (asked when the function runs); elsewhere zlib computes it.
- **Plain C, no intrinsics.** At `-O3` the compiler makes vector code of the loops, as fast as intrinsics written by
  hand (measured with NEON on the ARM test machine). No `-march=native`: the library must run on another machine of the
  same kind. On x86-64 Linux with GCC, each loop exists in two versions (AVX2 and plain) and the right one is chosen
  when the library is loaded.

Measured on the ARM test machine, before and after the module:

| What | With the C module | Without |
|---|---|---|
| a compressed `Mono8` frame, during a night | 5 ms | 17 ms |
| a full 1920 × 1200 image ready | 15 ms | 24 ms |
| the same when the page asks four at once, each | 10 ms | 35 ms |

These times grow with what else the machine does. In the
[picture of the front end page](front.md#where-the-time-of-an-image-goes), also taken on the ARM test machine, while it
recorded and FMDT detected, *decompress it, check it (CRC)* takes 11.9 ms on average: compare two versions of the code
under the same load only.

The module is optional. `native.py` loads `fastpix.so` when the installer built it (step `decoder`), refuses a
library built from another version of the file (`fastpix_abi()` must be `native.ABI`, 2 today) and tries each
function once on a few bytes; what cannot be used is `None`, and Python does the same work (the two ways in C
also need numpy).
`dev/test_display.py` builds the module with the compiler it finds and checks that both ways give the same bytes.

### split12p: the image is already in the file

A `Mono12p` frame packs two pixels of 12 bits in three bytes. Before zstd, the writer applies the `split12p`
transform ([segment format](../../segment-format.md), section 2.1): first the 8 high bits of every pixel,
then the 4 low bits, two pixels a byte. Follow the four pixels of the picture through the two forms:

![Four pixels of 12 bits, 0A3 0A7 0A1 1F4: Mono12p stores them as A3 70 0A A1 40 1F; split12p stores the high plane 0A 0A 0A 1F, then the low plane 73 41](../../assets/diagrams/dev-recording-split12p.svg){ width="100%" }

```python
from meteorlink.recording import segz

raw = segz.pack_mono12p([0x0A3, 0x0A7, 0x0A1, 0x1F4])   # a3 70 0a a1 40 1f
planes = segz.split12p(raw)                             # 0a 0a 0a 1f | 73 41
assert segz.unsplit12p(planes) == raw
```

Two gains from one choice. The high plane of a dark sky is almost constant and the noise stays in the low plane, so
zstd compresses better. And the high plane *is* the image a page shows at gain ×1: `display_image` takes the first
`width × height` bytes of `View.planes` as they are, and reads the low plane only when a gain is asked.

### The compact form: bit planes

A PNG of a noisy sky is large, and making it is slow. With `pack=zstd` or `pack=deflate`, `frames.planes_of` sends
the image as **bit planes** instead: for each of the 8 bits, that bit of every pixel, 8 pixels a byte. The pixels
are the values *before* the levels; the table of levels travels with them and the page applies it. A dark sky uses
few values, so few planes, and each plane is mostly one value. Eight pixels of a dark sky with one bright pixel:

![Eight pixels 10 10 11 10 12 10 10 138 as bit planes: bits 6, 5 and 4 are set in no pixel and are not sent; the five planes sent are the bytes 01 FF 08 F7 20, after the byte 8F that says which planes follow](../../assets/diagrams/dev-recording-bitplanes.svg){ width="100%" }

What is compressed (zstd level 1, or zlib level 1 for deflate), in this order:

```text
bytes 0 to 255   the table of levels: value of a pixel -> grey shown
byte 256         which planes follow: bit 7 set = the plane of the top bit is there
then             each plane, (width × height + 7) // 8 bytes: rows after rows, the first pixel in the top bit
```

The planes are made in one pass: 8 pixels are read as one 64-bit word, and one multiplication gathers the same bit
of each into one byte (`fastpix_bitplanes` in C, `frames.bit_planes` with numpy):

```c
out[j * len + g] = (uint8_t)((((x >> shift[j]) & 0x0101010101010101ULL) * 0x8040201008040201ULL) >> 56);
```

| Choice | Why |
|---|---|
| bit planes rather than a PNG | the same image in fewer bytes (about 1.5 times with deflate), which matters on the Wi-Fi of a field machine |
| zstd level 1 rather than deflate | measured on the frames of the Geminids 2026: 10 to 25 % smaller than deflate, 4 to 10 times faster to make |
| the levels sent as a table | the planes do not depend on the levels: a dark sky keeps its few planes whatever the display settings |

zstd is offered when Python has it (`compression.zstd`, Python 3.14 or newer); the compact form needs numpy. When
`pack=zstd` is asked and cannot be made, the answer is a PNG, not deflate: the same pixels (`dev/test_display.py` compares them).

### Following a segment that grows

During a night the last segment is being written while the Viewer reads it. A `segz.Reader` holds no open file and
follows the file by its size:

![A segment being written: header, whole records, a record not whole yet, and the place where the last scan stopped; a closed segment: header, records, index, footer](../../assets/diagrams/dev-recording-growing-segment.svg){ width="100%" }

1. **The file has a footer** (it was closed): the last 32 bytes give the number of frames and where the index is.
   The index, 8 bytes per frame, is read once, at the first frame asked. If it is damaged, the records are walked.
2. **No footer** (being written, or cut by a crash): the records are walked from the header, 16 bytes at a time,
   jumping over each payload. A record counts only when all its payload is in the file.
3. **The file grew**: the walk goes on from where it stopped (`_scan_pos`), not from the start.
4. **The file is shorter than before, or is another file under the same name** (a night started again in the same
   folder, a segment compressed again): `segz.reader(path)` compares the inode and the size and makes a new `Reader`.

For this to follow the camera, a frame must reach the file as soon as it is written. `segz.Writer.write` sends the
record header and the payload in one `write` (a reader never sees a header without knowing where the record ends),
then **flushes after every frame**. Without the flush, Python kept the frames in a buffer of the size of a block of
the file system: 1 MB on an exFAT disk. Frames that compress well (35 kB) reached the disk 30 at a time, and the
live image of a camera at 25 images per second moved about once a second.

The live image is asked up to the frame rate of the camera, so the night itself is followed cheaply too.
`Night.refresh_tail()` looks at the last segment only, one `stat`, and falls back on `Night.refresh()` (at most
every 0.1 s) when that segment did not grow: a new segment may have started. `dev/test_live_tail.py` checks that
every frame written is seen at once.

### The night looked at again: whole, or its last two segments

A whole look of `Night.refresh()` lists the folder of the sessions and the one of the segments, reads every session
file and asks the size of every segment: 29 ms for a night of 335 segments on the ARM test machine, up to 150 ms. The
live image fell back on it each time the last segment had not grown since the image before, one to four times a
second at 25 images per second, and each request of the page that follows the night asked it too.

`refresh()` now makes it only when something came into these two folders. A file added, removed or renamed
changes the date of its folder (`st_mtime`): while the two dates are those of the last whole look, `refresh()` asks
the size of the last two segments and nothing else (two `stat` of folders, two of files). The last two, because the
segment before the one being written may have got its last frames since. These rules keep the answer the one of a
whole look:

| What the dates do not tell | The rule |
|---|---|
| A file made in the same tick of the clock of the disk as the one before leaves the date as it is (10 ms on exFAT, 2 s on FAT; a segment and its `.csv` are made together) | the dates are trusted only once `RACY_S` (3 s) old: until then every look is whole, as before |
| The first frame of a segment that was listed empty changes no date | the segments without a frame are watched: the short look asks their size too, and a change makes the look whole |
| A segment before the last two that grows: a night being copied, a segment written under an older name after the clock stepped back | those whose size changed at the whole look are watched the same way, so the look stays whole as long as they grow; more than `WATCH_MAX` (8) segments to watch: every look is whole |
| A segment that starts to grow again later, a session file written again in place | a whole look every `WHOLE_S` (30 s) at least |
| Who needs the night as it is now, not as it should be | `refresh(max_age=0)` is always whole: a night just opened by a tool, a run of the Catalog, the tests |

One of the last two segments gone or shorter, a segment that is watched gone, a folder that cannot be read, a
clock that stepped back: the whole look (and as long as a folder is dated after now, every look is whole). The requests of the pages ask `refresh(max_age=review.LOOK_S)` (0.2 s),
and the other readers the default (1 s): both may be the short look. What that costs a reader: a segment that
was still for a whole look and then grows without being one of the last two is seen up to 30 s later (it was 1 s).

## A detection, from FMDT to the timeline

FMDT numbers the frames it received, run by run; the page needs `g`, the number of a frame since the start of the
night. `replay.detections` makes the translation through two files the acquisition writes. Follow the example of the
first line of the picture, then see where the tracks are read from:

![FMDT frame 340 of run 2 is Frame_Index 7118 in fmdt_index.csv, row 1115 of the csv of its segment, frame 7115 of the timeline; tracks come from tracks.txt for a run that ended, from the per-frame logs for a run in progress or crashed, else from the time of the clip](../../assets/diagrams/dev-recording-placing.svg){ width="100%" }

- **Why two files and not the time.** A frame that was not stored leaves a hole in `Frame_Index`, not in `g`: a
  computation from the time and the frame rate would shift every object after the hole.
- **The csv of the segment being written grows**: `Night._load_csv` looks at it once a second at most and reads only
  its new lines (`Segment.csv_pos`); a last line cut in the middle waits for its end, and a file that got
  shorter is read from its start. The arrays are replaced, not changed, so a request that
  holds the ones of before reads them whole.
- **A run that ended does not change**: its tracks are computed once and kept in memory (`EXACT_CACHE`, 2000 runs,
  the oldest goes first: a night has about 150), with their
  points read from `trajectories.json`, or from the per-frame logs the first time
  ([below](#the-points-of-a-track)).
- **A run still going on is asked again every 5 s** by the page that follows the night, and a night is often one
  long run. What the list is made of is kept with the night (`replay.Listing`): the clips already seen and the
  tracks of each run as they were given. A request looks at the clips that came, at the tracks the per-frame logs
  saw in the last 3 s (`FrameLogReader.changed`: a track not seen for `SETTLED_AFTER` frames is given the same from
  then on) and at those whose end is not stored yet (`_place`); the others are the objects given before, and the
  list itself is the same object when nothing changed. Without it the cost of each request grew with the night, and
  the images of the live view waited for it (one interpreter, one lock). A request that fails in the middle keeps
  nothing: the next one makes the list from nothing.
- **A track given is never changed**: when it changes, another object replaces it. `review.Followed` relies on it
  to find what changed, and the requests encode these objects while the next list is made. A caller that wants to
  change a track asks for copies (`replay.detections(night)`, the default).
- **A track with frames missing is placed again for 5 s, then no more** (`SETTLE_S`). Once its end is stored, or
  a later frame of the launch is, a frame that is not found was never stored: the frames are stored in order. But
  the csv of a segment is looked at once a second at most, so the last frames of a segment that has just ended can
  be missing for a moment. A track whose end is not stored yet is placed again at each request until it is.
- **The approximate marker** ends 5.5 s before the last write of the clip (`CLIP_LAG_S`) and is 10 frames long; the
  page draws it hollow. It goes as soon as an exact track of the same number is known.

### The points of a track

`tracks.txt` gives two points per track. The others are in the per-frame logs of FMDT, up to a million small files for
a night: they are read once, then kept. Read the three places from left to right, then how the third one fills the two
others:

![Three places in order: the memory, trajectories.json of a run that ended, the per-frame logs read in the background from the files NNNNN.txt or from frame_logs.logz. Once every frame is read, the tracks are saved in trajectories.json and kept in memory; until then a track is a straight line. A run has ended when tracks.txt has the closing lines of FMDT, or when the folder of the next run exists](../../assets/diagrams/dev-recording-trajectories.svg){ width="100%" }

- **Only a whole reading is saved.** `frame_logs.logz` is read only when it is closed (its footer is there): a file cut
  short would give tracks that stop early, for good. One case escapes: in a run that ended, a frame file missing in
  the middle ends the reading there, and what was read is saved. Delete `trajectories.json` once the logs are complete
  again.
- **A long track is thinned**: every frame for its first 300 points, then one in 25, and one in 50, 100… each time it
  reaches 1500 points. A meteor lasts a few dozen frames and keeps them all; a star or noise is
  saved and sent with 40 at most.

The logs also hold what FMDT did not say in time: the start of a track. Look at where the number T3 appears, then follow
the dashed arrows back:

![Six frames of one object: FMDT gives it the number T3 at frame 123 only; the associations between regions lead back to frame 120, where the track really starts](../../assets/diagrams/dev-recording-walkback.svg){ width="100%" }

## How detections and labels are paired

Which track is which label? The colours of the timeline and of the list, the statistics (true and false positives,
missed) and **Next to review** all rest on the answer. The page computes it (`gtPairs` of
`static/app/replay/groundtruth.js`); nothing of it is stored. Follow the three steps, then the example with two objects
in the sky at once:

![Three steps: links made by hand, a distance for each pair left, the closest pair first. Example: T3-G2 at 8 px and T4-G3 at 12 px are paired, T4-G2 and T3-G3 are skipped because both are taken](../../assets/diagrams/dev-recording-pairing.svg){ width="100%" }

1. **Links made by hand** (**Link tracks**, the field `links` of a label) always win. A label may hold several tracks:
   a meteor FMDT cut in pieces counts as one true positive. Such a label may still get one more track in step 3: unlink
   that track when it is wrong. A track taken away by hand (`unlinks`) is never paired with that label again.
2. **A distance for each pair left** (`gtDist`). Both must be there at the same time, with 5 frames of margin. The
   distance is the mean of the two measured at the first and at the last frame they share, each object moving on the
   straight line between its two points; more than 100 px apart (`GT_PX`), they are no pair. A label made from this very
   track (`origin`) gets -1: always first. When a point is missing, 1 000 000: paired by time alone, after all the
   others.
3. **The closest pair first**: one track for one label. That order is what keeps two meteors, or a meteor and a plane,
   apart when they are seen together.

A night may hold 20 000 tracks with the stars and the noise: the labels are put in buckets of 3000 frames, so that a
track is compared with the labels of its own moment only.

`fmdt-check` pairs on its own: the file **fmdt-check file** gives it (`groundtruth.fmdt_lines`) holds each label that
has its two points: its type (meteor, star, else noise), its frames and its points; not the links. `proposal.py` pairs
the labels of two files in the same spirit (its docstring says the rules).

## Where to change what

| Change | Files to touch | Tests and docs |
|---|---|---|
| A new format reader | `formats/<name>.py` (`Reader` with `name`, `description`, `probe`, `open`; a `Session`); `NAMES` and `_MODULES` in `formats/__init__.py`; for the viewer, a `PiecesNight` in `rmsnight.py` and `night_of`; in the Catalog, `VIEWER_FORMATS` / `EXTRACT_FORMATS` of `catalog/web.py` | a `dev/test_<name>.py` with a fixture made on the fly (as `dev/rms_fixture.py`); [Formats](../../users/formats.md), [The Python package](../../users/python.md) |
| A change of the segment or log format | the specification first, then `recording/segz.py` / `recording/logz.py` (the files of `tools/` only call them), and for the segments the C++ writer `drivers/basler/segz.hpp` | `dev/test_segz.py`, `dev/test_logz.py` (damaged files too); `docs/segment-format.md`, `docs/fmdt-log-format.md` |
| Something the viewer needs from the application | a method of `host.Host` with an answer for "nothing", then `campaign/recordinghost.py` and `CatalogHost` in `catalog/web.py` | `python3 dev/check_names.py` (the layers) |
| A new field of a label | `review.gt_save` (checked and copied field by field), `groundtruth.Store`; `proposal.FIELDS` if a proposal may carry it | `dev/test_proposal.py`; the page `static/app/replay/groundtruth.js` |
| A new class of label | `groundtruth.CLASSES` (keys 1-6 follow its order), the colours of `overlay.CLASS_RGB` and of the page | [Keyboard shortcuts](../../users/shortcuts.md) |
| Where a file of a night is | `layout.py` (`Paths`; the migration if recorded nights must follow) | `dev/test_night.py`; [Night layout](../../users/night-layout.md) |
| A new FMDT setting an operator may change | `fmdtparams.FMDT_PARAMS` (bounds), then `campaign/presets.py` (the presets), `campaign/nightrun.py` (the command line), the forms of Campaign and of the Catalog | `dev/test_runner.py`, `dev/test_catalog.py`; `dev/mock_server.py` |
| What the viewer shows of a night | `review.replay_info` / `replay.detections` | `dev/test_segz.py`, `dev/test_rms.py`, `dev/test_formats_video.py`; the same answer from `dev/mock_server.py` |
| What a page that follows a night is sent | `review.Followed`; `static/app/replay/merge.js` on the page | `dev/test_follow.py` (the page side run by node on the answers of the machine side) |
| How the list of a night going on is kept up to date | `replay.Listing`, `FrameLogReader.changed`, `review.Followed.update` | `dev/test_listing.py` (at each step of a made-up run, the list kept is the one made from nothing) |
| What a request reads in the folders of a night | `layout.Paths` (`looked()` for a request that asks several times); the segments: `segz.list_segments` | `dev/test_listing.py` (a request of a running night lists the runs and the clips once each; the sessions and the segments when one came) |
| When a night is looked at whole again | `replay.Night.refresh` (`WHOLE_S`, `RACY_S`), `Night._look_tail` | `dev/test_live_tail.py` (what comes into the folders, what the dates do not tell, what goes) |
| A new video option | `video.settings` (checked), `video.make` | `dev/test_video.py` |
| How a frame is decoded for display | `segz.Reader.view`, `native.py`, `fastpix.c`; a change of a C function changes `fastpix_abi()` and `native.ABI` together | `dev/test_display.py`; the measures of [Technical choices](../choices.md) |
| The compact form of an image | `frames.planes_of`; the two decoders of the page, `planesImage` of `static/app/replay/overlays.js` and `zd_image` of `dev/zstd_wasm/zstd_wasm.c` (then `dev/zstd_wasm/build.sh`) | `dev/test_display.py`, `dev/test_wasm.py` |

## Reference

::: meteorlink.recording
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.recording.events
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.recording.fmdtlog
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.recording.fmdtparams
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.recording.ageing
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.recording.clips
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.recording.extract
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

::: meteorlink.recording.keep
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.recording.keeper
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.recording.launches
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.recording.removed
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

::: meteorlink.recording.metadata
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

::: meteorlink.recording.writers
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
