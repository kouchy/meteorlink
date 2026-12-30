# Encoded videos (.mkv)

The frames of a segment or of an event, reduced to 8 bits and encoded in H.264: ten to a hundred times smaller
than the raw frames. This page says what such a file holds, so that it can be read without MeteorLink.

!!! note "Not made by Campaign yet"
    `meteorlink/recording/encode.py` makes and checks these files. Nothing in MeteorLink Campaign calls it yet: a
    night is still recorded in [raw segments](segment-format.md) only.

## 1. What goes where

```text
seg_<UTC>.mkv     the frames, 8 bits, H.264 in a Matroska file
seg_<UTC>.csv     one row per frame, as the driver wrote it: not touched
```

The video takes the place of the `.bin` or `.binz` of the same name. The `.csv` stays as it is, byte for byte:
**frame k of the video is row k of the `.csv`** (the first frame is frame 0, the first row after the header). The
times of the frames are the ones of the `.csv`, and only those: the times written in the video (25 frames per
second from 0) mean nothing, and no creation time is written in it.

## 2. The pixels

Each pixel of the video is the **8 high bits** of the pixel the camera gave:

| Pixel format of the camera | Bits | In the video |
|---|---|---|
| `Mono8` | 8 | the value |
| `Mono10` | 10 | the value >> 2 |
| `Mono12`, `Mono12p` | 12 | the value >> 4 |
| `Mono16` | 16 | the value >> 8 |

Nothing is stretched, rounded nor scaled, and no display setting is applied. **The low bits are not in the video:
going to 8 bits cannot be undone.** A colour format is not encoded.

## 3. The file

| | |
|---|---|
| Container | Matroska (`.mkv`), one video stream, no sound |
| Codec | H.264, encoded by libx264 with `-pix_fmt gray` (no chroma), full range (0 to 255, `-color_range pc`) |
| Frames | one for each frame of the source, in order, none repeated nor dropped (`-fps_mode passthrough`); the size of the source |
| Key frames | one every 25 frames at least: any frame is reached by decoding 25 frames at most |
| Frame rate | nominal (25 by default), constant; it says nothing of the real times |

Two qualities:

| Quality | libx264 | What comes back |
|---|---|---|
| `lossless` | `-crf 0` | the 8 high bits of every pixel, bit for bit |
| `high` | `-crf 8` | a few gray levels of difference at most (2 of 255 measured on a night sky) |

The speed (`-preset`) is one of `ultrafast`, `superfast`, `veryfast`, `fast`: it changes the size of the file and
the time it takes, never what `lossless` gives back.

Some decoders say that the frames are `gray`, others that they are 4:2:0 with an even chroma (`yuvj420p`): the
luminance is the same. To read the frames as bytes, one byte per pixel:

```bash
ffmpeg -i seg_20261213_213015.mkv -fps_mode passthrough -f rawvideo -pix_fmt gray frames.gray
```

## 4. The checks

A video is checked before it gets its name; until then it is `seg_<UTC>.mkv.part`, which is never a video to read.
Three levels, each one doing what the ones before do:

| Level | What is checked |
|---|---|
| `count` | `ffprobe` finds H.264 frames of the right size, as many as the source holds |
| `read` | the whole file is decoded without an error, and gives that many frames (it says that the file reads whole, not that its pixels are the ones of the source) |
| `compare` | the decoded frames are compared with the source. `lossless`: the same SHA-256 as the 8 high bits that were encoded. `high`: no pixel further than 16 gray levels from its source, and no more than 1 on average over a frame |

`ffmpeg` 5.1 or later and `ffprobe`, with libx264, are needed to make these files.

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

`sha256` is of the file as the disk gave it back. `pixels_sha256` is of the 8 high bits of every frame of the
source, one after the other, as they were given to the encoder: what a `lossless` video decodes to. `max_diff` and
`mean_diff` are there when the level is `compare`.
