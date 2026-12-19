# Recording formats

MeteorLink reads a session through a **reader**, one per format, all with the same interface
([the Python package](python.md)). The format of a folder is recognised from its files.

| Format | Name | Written by | Reader |
|---|---|---|---|
| Raw segments (`seg_*.bin`, `seg_*.binz` + `.csv`) | `meteorlink-segments` | MeteorLink Campaign | [specification](../segment-format.md) |
| FF files of the RMS network | `rms-ff` | RMS stations | `meteorlink.review.formats.rms` |
| Videos (mp4, mkv, avi, ts, ...) | `video` | any camera; ffmpeg reads it | `meteorlink.review.formats.video` |
| FMDT per-frame logs (`frame_logs.logz`) | | MeteorLink Campaign | [specification](../fmdt-log-format.md) |

!!! todo "To be written"
    One page per format (what the files are, how time is given, what is lost or not), and the formats planned:
    MALBEC, Watec, Prophesee event cameras (samples or specifications needed).
