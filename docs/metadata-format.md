# Metadata of a passage (.json)

What is known of the frames you take away from the Viewer: when each one was taken, by what camera, how it was kept, and the
objects that are in it. It is `metadata.json` in the ZIP of the [frames](users/viewer.md#take-the-frames), and a file by itself:
**Metadata** in the [Download](users/viewer.md#download) block of Campaign, **Metadata (.json)** beside the video in the Catalog. When a video can be made
of the passage, its `file` is that video, which has the same name, and `video` says how it shows the frames. All have the same form,
written by `meteorlink/recording/metadata.py`, in Campaign and in the Catalog.

```python
import json
m = json.load(open("night_2026-12-13_51-101.json"))
for o in m["labels"]:
    print(o["name"], o["class"], m["utc"][max(0, o["first"])], o["start"], o["end"])
```

## Two rules

- **A frame is counted from the first one of the passage, which is 0**, as in the file beside. An object that started before the
  passage has a negative `first`, and one that goes on after it a `last` beyond the last frame. The number of a frame in the night
  is `frames.night_first` plus its number here; the Viewer shows that number plus one (it counts from 1).
- **A position is in pixels of the whole image of the camera**, x to the right and y down from the top left corner, even when a video
  shows a part of it, or a smaller one. In the video, a point is at `((x - crop.x) / scale, (y - crop.y) / scale)`.

## What it holds

| Key | What it is |
|---|---|
| `format`, `version` | `"meteorlink-passage"`, and 1. The version changes when a key changes its meaning; new keys may come without it |
| `made_utc`, `file` | when it was made, and the file it goes with |
| `source` | what the frames come from: `night`, or in the Catalog `dataset`, `session`, `title`, `url`, `license`, `citation` |
| `frames` | `count`, `night_first`, `night_last`, `night_total` (frames of the night when the file was made) |
| `utc` | the UTC time of each frame, to the microsecond: `utc[k]` is frame k |
| `holes` | where the frames are not one after the other in time: `before` (the first frame after it), `seconds`, `recording_started_again`. Empty most of the time |
| `camera` | `model`, `width`, `height`, `pixel_format`, `fps` (that the camera gave), `fps_asked`, `exposure_us`, `gain`, `gamma`: those the night wrote down, at the first frame. Its serial number is not copied from there, but the name of the camera, in `source` and in the name of the file, may hold it: the name Campaign proposes does. The Catalog leaves `model`, `gain` and `gamma` out |
| `segments` | the files of the night the frames come from: `first`, `last`, `name`, `pixel_format` (of the frames as they are read), `video`, and `camera` when the recording started again with other settings: those that differ |
| `labels` | the labels of the ground truth: `name` (G1...), `class`, `note`, `first`, `last`, `start` and `end` (`{"x", "y"}`), `tracks`: the `id` of the detections it was made from or tied to by hand. `last` is null when the night does not hold its last frame |
| `detections` | what was found by FMDT, stars and noise included, or by RMS for its recordings: `name` (T12...), `id`, `type`, `first`, `last`, `start`, `end`, and `approximate`: true for one of a detection still running, known by its clip only (its frames are a guess) |
| `video` | for a video: see below |
| `position` | only when asked: see below |

An object is in the file as soon as one of its frames is in the passage. Who labelled is not told,
but a note is given as it was written (in the Catalog, as its page shows it).

`segments[].video` is null for frames as the camera gave them. For frames [kept in a video](video-format.md): `codec`, `bits`,
`quality` (`lossless` or `high`), `camera_bits`, and `multiply_by`, what to multiply a value by to come back to the scale of the
camera.

## Of a video

`video` says how the frames are shown: `width`, `height`, `fps` and `speed`; `crop` (`x`, `y`, `width`, `height`, in the image of the
camera) and `scale` (2: half the size); `display` (`gain`, `curve`, and `black` and `white`, or `auto`); `drawn`, what is drawn over
the frames (empty: nothing). Frame k of the video is frame k here: at a slowed speed, trust `utc`, not the clock of the player.

## The position of the camera

It is private, so it is written only when you tick **with the position of the camera**, which is never ticked beforehand. It helps
to triangulate a meteor seen from two places. Campaign takes it from the GPS log of the night, and the box cannot be ticked for a
night without one. The Catalog never gives it.

`position` holds `lat` and `lon` (degrees), `alt_m` (metres above the sea, or null), `source`, and `fixes`: how many positions of the
receiver it is the middle of.

## The labels alone

**Labels** in the Download block of Campaign gives the labels of a passage, or of the whole night, without the rest: `format` is
`"meteorlink-labels"`, with `version`, `made_utc`, `file`, `source` and `frames` as above, and `labels`. Each label has the keys above but
`tracks`, and `first_utc` and `last_utc`, the times of its first and last frames (null for one that is not in the night). Of the whole night, a
frame is counted from the first one of the night.
