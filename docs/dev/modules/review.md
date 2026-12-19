# meteorlink.review: reading a night

Everything that reads a recorded night, shared by Campaign and the Catalog: the readers of the formats, the frames, the replay, the tracks of FMDT, the ground truth and the proposals of labels. It imports only itself and `meteorlink.core`, and never writes in a night (except the ground truth store, in its own files).

| Module | Role |
|---|---|
| [`meteorlink.review`](#meteorlink.review) | What reads a recorded night: segments, frames, replay, detections, ground truth. |
| [`meteorlink.review.fmdtparams`](#meteorlink.review.fmdtparams) | The four detection settings of FMDT that an operator may change, their bounds, and their check: one copy for MeteorLink Campaign (presets, launch of a night, demo) and MeteorLink Catalog (requests of computation, section 14.4 of the design: numbers checked against known bounds, never free text on a command line). The other options a request of the Catalog may give (FMDT_MORE, FMDT_EXTRA) are checked here too, FMDT_EXTRA against the --help of the FMDT that will run. |
| [`meteorlink.review.frames`](#meteorlink.review.frames) | Frames: unpacking of the pixel formats, display image, PNG, latest frame of a folder, pixels at 0. |
| [`meteorlink.review.groundtruth`](#meteorlink.review.groundtruth) | Ground truth of the meteor dashboard: objects labelled by a person on the replay timeline. |
| [`meteorlink.review.host`](#meteorlink.review.host) | What review/ asks of the application that embeds it. |
| [`meteorlink.review.logz`](#meteorlink.review.logz) | Per-frame logs of FMDT in one compressed file (frame_logs.logz): reference reader / writer and command line tool. |
| [`meteorlink.review.overlay`](#meteorlink.review.overlay) | What a video may show over the frames (video.py), as the viewer draws it: the labels of the ground truth (G1, G2... in the colour of their class), the tracks FMDT found (T12, in its colour), and the UTC time of each frame. Shared by MeteorLink Campaign and MeteorLink Catalog. Needs numpy (without it, no overlay is offered). |
| [`meteorlink.review.proposal`](#meteorlink.review.proposal) | A file of labels proposed by somebody else, compared with the ground truth of a night: what it adds, what it changes. Nothing is written here: an operator reads the differences and accepts them one by one (or all at once) through the usual save of the ground truth, so that every accepted object is signed, in the history and undoable. |
| [`meteorlink.review.replay`](#meteorlink.review.replay) | Replay of recorded nights for the meteor dashboard: index the raw segments of a night folder, read any frame, and place FMDT detections on the night timeline. |
| [`meteorlink.review.review`](#meteorlink.review.review) | Replay of a night and ground truth: sources, frames, detections, labels made by hand, clips. |
| [`meteorlink.review.rmsnight`](#meteorlink.review.rmsnight) | A night of RMS (the Global Meteor Network: FF files and FTPdetectinfo) seen as a night of MeteorLink, so that the viewer of a recorded night (replay.py, review.py, the page of app/replay/) shows it as it shows ours: its frames rebuilt from the four images of each FF file (formats/rms.py), its times, and the meteors RMS detected as its tracks. |
| [`meteorlink.review.segz`](#meteorlink.review.segz) | Lossless compressed raw segments (seg_<UTC>.binz): reference reader / writer and command line tool. |
| [`meteorlink.review.video`](#meteorlink.review.video) | A video of frames a..b of a night, as the viewer shows them: 8 bits with the display settings of the page (gain, black and white levels, curve), cropped and reduced if asked, encoded by ffmpeg in H.264 in an MP4 file (played by every browser, phone and presentation program). Shared by MeteorLink Campaign and MeteorLink Catalog. |
| [`meteorlink.review.formats`](#meteorlink.review.formats) | Readers of the recording formats: one module per format, all with the same small interface. |
| [`meteorlink.review.formats.rms`](#meteorlink.review.formats.rms) | Reader of the recordings of RMS, the software of the Global Meteor Network: a folder of FF files (FF_*.fits, or the older FF*.bin), each the summary of a block of frames (256 by default) in four images of 8 bits: |
| [`meteorlink.review.formats.rms_write`](#meteorlink.review.formats.rms_write) | Writing in the formats of RMS (the software of the Global Meteor Network), so that its tools open our frames and our labels without a conversion: FF files (a block of frames summarised in four 8-bit images, MAXPIXEL MAXFRAME AVEPIXEL STDPIXEL) and an FTPdetectinfo file (the meteors, their points frame by frame). |
| [`meteorlink.review.formats.segments`](#meteorlink.review.formats.segments) | Reader of the MeteorLink segments: a folder of seg_*.bin (raw frames, one after the other) or seg_*.binz (the same, compressed without loss: docs/segment-format.md), with the session_*.json written by the acquisition (image size, pixel format, frame rate) and, next to each segment, a .csv giving the UTC time of every frame. |
| [`meteorlink.review.formats.video`](#meteorlink.review.formats.video) | Videos: a folder of video files (H.264, H.265, MPEG-1/4, MJPEG, FFV1, AVI Y800, ...), read through ffmpeg. Most of the datasets of the inventory of the laboratory are in such files (design, section 15.1). |

!!! todo "To be written"
    For each module: its role in a few lines, a diagram where it helps, and an example of use; then the
    reference below, read from the docstrings.

## Reference

::: meteorlink.review
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.review.fmdtparams
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.review.frames
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.review.groundtruth
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.review.host
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.review.logz
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.review.overlay
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.review.proposal
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.review.replay
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.review.review
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.review.rmsnight
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.review.segz
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.review.video
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.review.formats
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.review.formats.rms
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.review.formats.rms_write
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.review.formats.segments
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.review.formats.video
    options:
      show_root_heading: true
      heading_level: 3
