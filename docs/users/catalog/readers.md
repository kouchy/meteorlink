# Formats it reads

The readers of the site are a Python package of their own (`meteorlink/review/formats`), with no other need than
Python 3.11 (numpy is used when it is installed):

```python
from meteorlink.review import formats

s = formats.open_session("/data/nights/2026-12-13")
print(s.frames, s.width, s.height, s.pixel_format, s.fps)
pixels = s.pixels(0)                 # first frame: one value per pixel
utc = s.time_of(0)                   # its UTC time, seconds since 1970
i = s.index_at(utc + 60)             # the frame recorded one minute later
```

A new format is a module of that folder with the same `Reader` and `Session` (see its `__init__.py`), added to
`NAMES`. The format of the compressed segments is described in [Raw segments](../../segment-format.md); every format a night can hold: [Recording formats](../formats.md).

The readers:

| `format` | what | in the site |
|---|---|---|
| `meteorlink-segments` | the frames of MeteorLink: `seg_*.bin` or `.binz`, their `.csv` times, `session_*.json` | everything: viewer, extracts, videos, files |
| `rms-ff` | RMS, the software of the Global Meteor Network: `FF_*.fits` (or the `.bin` of RMS) and `FTPdetectinfo_*.txt` | listed, fingerprinted, its files served one by one, its thumbnail the maxpixel image of the block with the most meteors; the viewer and its videos (one FF file a segment of the timeline, the meteors of RMS its tracks: `review/rmsnight.py`); no extract (its files are the data), no run of FMDT. Written too: the extract for RMS of a MeteorLink session |
| `video` | video files (H.264, H.265, MPEG, MJPEG, FFV1, AVI...: `.mp4 .mkv .avi .mov .mts .ts .webm`...), read through ffmpeg | listed, fingerprinted (the decoded frames, one piece per file), its files served one by one, its thumbnail its middle frame; the viewer and its videos (one file a segment of the timeline, 8-bit gray, no tracks); no extract, no run of FMDT |

The viewer reads a night of RMS through `review/rmsnight.py`: `RmsNight` is the night of the viewer of MeteorLink
(`replay.Night`: its segments, its times, `locate`, `frame`...) on the FF files of the folder, read with `rms.py`; the
page says "RMS" where it says "[FMDT](https://github.com/alsoc/fmdt)" for the nights of MeteorLink (`detector` of the replay info). A folder is read as RMS when it
has FF files and no session file of MeteorLink. A file being written leaves the night as it was read (tried again
every 20 s); the tracks are read again when an FTPdetectinfo changes. In MeteorLink Campaign, `review.get_night` reads
such a folder the same way, but its list of nights shows only those of MeteorLink. The extract for RMS reads at most 8 GB of frames
(about 2 minutes at 1920×1200), and never more than the setting `downloads.extract_max_gb` (2 GB by default): its FF files weigh 1/64 of what is read.

A folder of videos is read the same way (`VideoNight`, on `formats/video.py`): ffprobe says the size, the rate, the
number of frames of each file and the time written in it (`creation_time`), else a date and time in its name
(`cam_20251213_213015.mp4`, `2025-12-13T21-30-15`), else the date of the file (approximate: `time_from` says which).
Its files follow each other in time order; ffmpeg decodes up to 32 frames at a time (64 MB at most) as 8-bit gray,
the last blocks kept (256 MB at most a session). In a container with an index (MP4, MKV, MOV, AVI, MPG, WebM) it
seeks first; a transport stream (`.ts`, `.mts`, `.m2ts`) or a bare stream (`.h264`, `.h265`, `.mjpeg`) has none and
ffmpeg's seek lands on the wrong frame there: such a file is decoded from its start, its process kept to read on
(going back starts again), exact but slower on long files. What ffprobe says of a file is kept while it does not
change. ffmpeg and ffprobe must be installed (`apt install ffmpeg`); they get their arguments as a list, never
through a shell, and a name starting with `-` is given with its folder. Colour videos are read as their gray.

An FF file of RMS is the summary of a block of frames (256 by default) in four 8-bit images: the largest value of
each pixel, the frame where it came, the mean without it, the standard deviation. `rms.py` reads the layout of
RMS's own files (FFfits, FFbin, FTPdetectinfo; it shares no code with RMS, GPL-3.0). A frame is rebuilt as RMS
rebuilds it: the largest value where it came at that frame, the mean elsewhere; the rest of each frame is not in the
file, so this format is one to read and to exchange, never to keep recordings in. Its times come from the names of
the FF files (UTC) and the frame rate of their header; the meteors of FTPdetectinfo are its `tracks()`, their frames
counted within their FF file. Its fingerprint reads one record per FF file, its four images as written.
Opening a night reads the headers only (a night is thousands of FF files): the images of a file are read when a frame
of it is asked, and only those of the last file read are kept. An FF file that cannot be read and changed less than
5 minutes ago is being written: the session waits for it (refused, no fingerprint without it). One that cannot be read
for good (cut short, empty) or of another size than the others is set aside and named in `skipped` (the index, the
output of `catalog.py index`), and its name is part of the fingerprint of the session: the fingerprint of an RMS
session with such files differs from one computed before these files were set aside. The session is refused only
when none can be read. The meteors are those of the final FTPdetectinfo of RMS
(`FTPdetectinfo_<station>_<date>_<time>[_<fraction>].txt`) when the folder has it, not again those of its copies
(`_uncalibrated`, `_unfiltered`...); without it, those of every one, each meteor once (FF file and number). A value
that is not finite leaves its point out. An FMDT request is refused for a dataset of another format than MeteorLink's,
and such a session has no extract of raw segments: its files are the data. `/f/` opens the file it serves without following a link (one put there since the index is not served) and
never waits on a named pipe.
`dev/rms_fixture.py FOLDER` makes up a small RMS night (for the tests and the demonstration).
