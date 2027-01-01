# Encoded videos (.mkv)

The frames of a segment or of an event, in gray on 8, 10 or 12 bits, encoded in H.264, H.265 or FFV1. On 8 bits they are ten to
a hundred times smaller than the raw frames. This page says what such a file holds, so that it can be read without MeteorLink.

Campaign makes these files when the [Codec](users/campaign/start.md#codec-raw-files-or-videos) chosen in Start is not
*Raw*: `meteorlink/recording/encode.py` makes and checks each one, and `meteorlink/recording/encoder.py` puts it in the
place of the raw file of an event or of a segment. The Viewer and the readers of a night read them
([section 6](#6-how-meteorlink-reads-them)).

## 1. What goes where

```text
seg_<UTC>.mkv     the frames, in a Matroska file
seg_<UTC>.csv     one row per frame, as the driver wrote it: not touched
```

The video takes the place of the `.bin` or `.binz` of the same name. The `.csv` stays as it is, byte for byte:
**frame k of the video is row k of the `.csv`** (the first frame is frame 0, the first row after the header). The
times of the frames are the ones of the `.csv`, and only those: the times written in the video (25 frames per
second from 0) mean nothing, and no creation time is written in it.

## 2. The pixels

Each pixel of the video is the **high bits** of the pixel the camera gave, 8, 10 or 12 of them as the quality asks:

| Pixel format of the camera | Bits | On 8 bits | On 10 bits | On 12 bits |
|---|---|---|---|---|
| `Mono8` | 8 | the value | | |
| `Mono10` | 10 | the value >> 2 | the value | |
| `Mono12`, `Mono12p` | 12 | the value >> 4 | the value >> 2 | the value |
| `Mono16` | 16 | the value >> 8 | the value >> 6 | the value >> 4 |

Nothing is stretched, rounded nor scaled, and no display setting is applied. **Low bits that were dropped are not in
the video: that cannot be undone.** A colour format is not encoded.

## 3. The file

| | |
|---|---|
| Container | Matroska (`.mkv`), one video stream, no sound |
| Codec | H.264 (libx264), H.265 (libx265) or FFV1, with `-pix_fmt gray`, `gray10le` or `gray12le` (no chroma), full range (`-color_range pc`) |
| Frames | one for each frame of the source, in order, none repeated nor dropped (`-fps_mode passthrough`); the size of the source |
| Key frames | one every 25 frames at least: any frame is reached by decoding 25 frames at most. FFV1: every frame. H.265: closed groups (`open-gop=0`) |
| Frame rate | nominal (25 by default), constant; it says nothing of the real times |

The qualities (`encode.QUALITIES`), the name the sheet of a video gives:

| Quality | Codec | Bits | Setting | What comes back |
|---|---|---|---|---|
| `lossless` | H.264 | 8 | `-crf 0` | the high bits, bit for bit |
| `high` | H.264 | 8 | `-crf 8` | a few gray levels of difference at most (2 of 255 measured on a night sky, 8 on the demo videos) |
| `h264_10_lossless` | H.264 | 10 | `-qp 0` | the high bits, bit for bit (`-crf 0` is not without loss on 10 bits) |
| `h264_10_high` | H.264 | 10 | `-preset ultrafast -crf 8` | a few gray levels of difference at most (9 of 1023 measured on a night sky) |
| `h265_8_lossless`, `h265_10_lossless`, `h265_12_lossless` | H.265 | 8, 10, 12 | `lossless=1` | the high bits, bit for bit |
| `h265_8_high`, `h265_10_high`, `h265_12_high` | H.265 | 8, 10, 12 | `-preset superfast -crf 4`, `early-skip=0:rskip=0` | a few gray levels of difference at most (9 of 255, 12 of 1023, 70 of 4095 measured on a night sky) |
| `ffv1_8`, `ffv1_10`, `ffv1_12` | FFV1 version 3 | 8, 10, 12 | 4 slices, a CRC each | the high bits, bit for bit |

Videos of 10 and 12 bits are made with numpy only; all are read without it.

The speed (`-preset`) is one of `ultrafast`, `superfast`, `veryfast`, `fast`: it changes the size of the file and
the time it takes, never what `lossless` gives back. `-x264-params mbtree=0` is given at every speed: without
it, `veryfast` and `fast` would give fewer bits to what does not last, a meteor for one (`cutree=0` is the same of libx265). FFV1 has one
speed, `standard`, and the high qualities of H.264 on 10 bits and of H.265 are offered at one speed each.

Some decoders say that the frames are `gray`, others that they are 4:2:0 with an even chroma (`yuvj420p`): the
luminance is the same. To read the frames as bytes, one byte per pixel (`-pix_fmt gray10le` or `gray12le`: a little endian 16-bit word):

```bash
ffmpeg -i seg_20261213_213015.mkv -fps_mode passthrough -f rawvideo -pix_fmt gray frames.gray
```

## 4. The checks

A video is checked before it gets its name; until then it is `seg_<UTC>.mkv.part`, which is never a video to read.
Three levels, each one doing what the ones before do:

| Level | What is checked |
|---|---|
| `count` | `ffprobe` finds frames of the codec asked, of the right size, as many as the source holds |
| `read` | the whole file is decoded without an error, and gives that many frames (it says that the file reads whole, not that its pixels are the ones of the source) |
| `compare` | the decoded frames are compared with the source. `lossless`: the same SHA-256 as the high bits that were encoded. High quality: no pixel further than 16 gray levels from its source, and no more than 1 on average over a frame (64 and 4 on 10 bits, 256 and 16 on 12) |

`ffmpeg` 5.1 or later and `ffprobe`, with libx264, are needed to make these files; libx265 for H.265.

The file is synced and read again before it is checked, from the disk itself where the system can drop its cache
(Linux). A video that does not pass is removed, and the raw file is left as it was. In a folder that was marked
read only meanwhile nothing is removed either: the `.part` stays.

## 5. The sheet of a video

What `encode.encode_file` returns, for whoever keeps the record of what was encoded:

```json
{"version": 1, "file": "seg_20261213_213015.mkv", "bytes": 41833220, "sha256": "…",
 "container": "matroska", "codec": "h264", "quality": "high", "crf": 8, "speed": "superfast", "keyint": 25,
 "frames": 3000, "width": 1920, "height": 1200, "fps": 25.0, "bits": 8,
 "pixels_sha256": "…",
 "source": {"file": "seg_20261213_213015.binz", "bytes": 2761034112, "pixel_format": "Mono12p", "bits": 12,
            "shift": 4, "frame_bytes": 3456000},
 "check": {"level": "compare", "max_diff": 2, "mean_diff": 0.41},
 "seconds": {"encode": 88.2, "check": 41.7}, "encoder": "ffmpeg version 8.0.1"}
```

`sha256` is of the file as the disk gave it back. `pixels_sha256` is of the high bits of every frame of the
source, one after the other, as they were given to the encoder: what a video without loss decodes to. `codec` is `h264`, `hevc` or
`ffv1`; `crf` is null where the quality has none; `bits` is what the video holds, `shift` what was dropped. A raw `.bin` has no
checksum of its own: `source` then also has the `sha256` of the bytes that were read to encode it. `max_diff` and
`mean_diff` are there when the level is `compare`.

For an event the sheet is the file `evt_….mkv.json`, next to the video: `{"version": 1, "event", "raw", "video",
"written"}`, where `video` is the sheet above and `raw` is what the sheet of the event (`evt_….json`, which never changes)
says of the raw file the video replaced: its name, its size, its SHA-256.

For a segment it is in a line of `recording/encoded.jsonl`, one JSON object per line: `{"segment": the raw file it
replaced, "launch", "written", "csv": the size and the SHA-256 of its .csv, "video": the sheet above}`. The line is on the disk before the raw file is removed; of two
lines for one segment the last one counts.

## 6. How MeteorLink reads them

A night may hold raw segments and videos side by side. For each segment the reader of a night takes **the rawest
file that is there**: `seg_<UTC>.bin`, else `seg_<UTC>.binz`, else `seg_<UTC>.mkv`. A `.mkv.part` is never read.

- **The numbers, the times and the labels do not change** when a segment becomes a video: a frame keeps its
  segment, its rank in it and its row of the `.csv`, and the labels of the ground truth, which are written by
  segment name, rank and time, stay on the same frames.
- **A frame of a video is given on its own bits**: one byte per pixel (`Mono8`), or a 16-bit word (`Mono10`, `Mono12`), whatever the camera recorded. The Viewer
  says `8 bits (H.264)`, `10 bits (FFV1)`... for such a frame, and `Mono12p + 8 bits (H.264)` for a night that holds both.
- **A frame is never another one.** Before a frame is decoded, `ffprobe` lists the frames of the file with the
  time written for each: there must be as many as the `.csv` has rows, the first one at the time 0 and all at the same distance from
  each other (within a millisecond; 3 ms apart at least), as the encoder writes them. `ffmpeg` is then sent just before the frame
  asked, at a place read in the file itself, gives the frames as they are, none made up, stops at the first
  thing that does not decode, and writes the time of each frame it gave, which must be the time of the frame
  asked; anything else is an error, and no frame is shown. Pixels whose bytes changed and still decode without
  an error are not seen by this: the SHA-256 of the file is what tells.
- **`ffmpeg` and `ffprobe` are needed to see these frames.** Without them the night is still listed whole, with its
  times and its labels, its raw segments are shown, and a frame of a video says what is missing.
- The same holds for an event whose file of frames is a video (`evt_….mkv`).

- **The Viewer gives a passage of a video as frames** ([Take the frames](users/viewer.md#take-the-frames)): decoded, in a `.bin`, a
  `.binz` or a FITS cube of their own pixel format (`Mono8`, `Mono10`, `Mono12`), with a README that says what they were.

MeteorLink Catalog lists the videos with the other files of a session, to be downloaded as they are, and gives the same
extracts but the one for RMS. It runs no detection on frames kept as a video, and says so: what FMDT was given is made from
the frames of the camera.
