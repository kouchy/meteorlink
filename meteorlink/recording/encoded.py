"""The register of the segments of a night that were encoded: recording/encoded.jsonl in the folder of a camera.

Only the encoder removes the raw file of a segment it encoded (encoder.py, for a launch recorded in full that asked for
it). It writes here first which file the video replaced and what the video is. A night is read without this register
(vidseg.py: the video next to its .csv); it is what says that a video is the one that was compared with its raw file.

One line per segment, a JSON object ended by a line feed:

    {"segment": "seg_20261213_213015.412630.binz", "launch": 2, "written": "2026-12-13T21:34:10Z",
     "csv": {"bytes", "sha256"}, "video": {...}}

    segment   the raw file that was replaced (.bin or .binz)
    launch    the number of the launch that wrote it (launches.py)
    csv       what the .csv of the segment was on the disk then (it stays, and the video is not read without it)
    video     the sheet encode.encode_file gave: the name of the video, its size, its SHA-256, how it was checked, and the
              name, the size and the pixel format of the raw file

The line is written, whole and on the disk, before the raw file is removed: of a segment that has a line and its raw file,
the raw file is still what counts. A line that is not ended (a power cut) says nothing, and neither does one that is not of
this form; of two lines for one segment the last one counts.

Standard library only.
"""

import json
import os
import re

FILE = "encoded.jsonl"
NAME_RE = re.compile(r"seg_\d{8}_\d{6}\.\d+\.binz?")


def parse(data):
    """{stem of the segment: its line} of the content of a register (bytes)."""
    out = {}
    for line in data[:data.rfind(b"\n") + 1].split(b"\n"):
        if not line.strip():
            continue
        try:
            r = json.loads(line)
        except (ValueError, RecursionError):
            continue
        v = r.get("video") if isinstance(r, dict) else None
        if not (isinstance(v, dict) and isinstance(r.get("segment"), str) and NAME_RE.fullmatch(r["segment"])):
            continue
        stem = os.path.splitext(r["segment"])[0]
        src = v.get("source")
        if v.get("file") == stem + ".mkv" and type(v.get("bytes")) is int and isinstance(v.get("sha256"), str) \
                and type(v.get("frames")) is int and isinstance(src, dict) and type(src.get("bytes")) is int \
                and isinstance(v.get("check", {}), dict):
            out[stem] = r
    return out


def read(recording):
    """What the register of this folder says (parse); {} when there is none. OSError: it is there and cannot be read."""
    try:
        with open(os.path.join(recording, FILE), "rb") as f:
            return parse(f.read())
    except FileNotFoundError:
        return {}


def sync(recording):
    """Gives to the disk what the register holds."""
    with open(os.path.join(recording, FILE), "rb") as f:
        os.fsync(f.fileno())


def add(recording, line):
    """Adds a line, given to the disk before this returns (the name of the register itself: the caller syncs the
    folder). OSError when it cannot be."""
    with open(os.path.join(recording, FILE), "a+b") as f:
        size, cut = f.seek(0, os.SEEK_END), b""
        if size:   # (a line a stop cut: ended, so that this one is a line of its own)
            f.seek(size - 1)
            cut = b"" if f.read(1) == b"\n" else b"\n"
        f.write(cut + (json.dumps(line) + "\n").encode())
        f.flush()
        os.fsync(f.fileno())
