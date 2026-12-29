"""The register of the segments of a night whose images were removed: events/removed.jsonl in the folder of a camera.

Only the keeper removes the images of a segment (keeper.py, mode "meteors": for the
night a trial key written by hand names with that mode, campaign/keepkey.py). This register is what makes it possible without moving anything else: who removes the images of a segment writes here first that the segment existed, and how many frames
it held; its .csv (the time and the Frame_Index of each frame) stays in recording/. The reader of a night
(replay.Night) keeps such a segment in its list, at its place, without its images: the number of every other frame
of the night stays what it was, and a label made on a frame keeps naming that frame. A segment removed without its
line is simply gone, and the frames after it change their numbers (which the reader says: replay.Index.holds).

One line per segment, a JSON object ended by a line feed:

    {"segment": "seg_20261213_213015.412630.bin", "frames": 3000, "launch": 2, "first": 12000, "last": 14999}

    segment   the name of the file that was removed (.bin or .binz)
    frames    how many frames it held
    launch    the number of the launch that wrote it (acquisition/launch_<n>.json, launches.py), when it is known
    first     the Frame_Index of its first frame, when it is known
    last      the one of its last frame, when it is known

The line of a segment is written, whole and on the disk, before its file is removed. A line that is not ended (a
power cut) says nothing, and neither does one that is not of this form; of two lines for one segment the last one
counts. A file of that name in recording/ wins over its line: the segment is read as it is.

This module only reads. Standard library only.
"""

import json
import os
import re

FILE = "removed.jsonl"
FOLDER = "events"
NAME_RE = re.compile(r"seg_\d{8}_\d{6}\.\d+\.binz?")
FRAMES_MAX = 10 ** 8   # (more frames than a segment can hold: a number written wrong)


def stem(name):
    """The name of a segment without its extension: the same for its .bin, its .binz and its .csv."""
    return os.path.splitext(os.path.basename(name))[0]


def parse(data):
    """{stem: {"segment", "frames", "launch", "first", "last"}} of the content of a register (bytes). launch, first
    and last: None when the line does not say them as whole numbers."""
    out = {}
    for line in data[:data.rfind(b"\n") + 1].split(b"\n"):
        if not line.strip():
            continue
        try:
            r = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(r, dict):
            continue
        name, n = r.get("segment"), r.get("frames")
        if not (isinstance(name, str) and NAME_RE.fullmatch(name) and type(n) is int and 0 < n <= FRAMES_MAX):
            continue
        e = {"segment": name, "frames": n}
        for k in ("launch", "first", "last"):
            v = r.get(k)
            e[k] = v if type(v) is int and 0 <= v < 1 << 62 else None
        out[stem(name)] = e
    return out


def read(path):
    """What the register at `path` says (parse); {} when there is none. OSError: it is there and cannot be read."""
    try:
        with open(path, "rb") as f:
            return parse(f.read())
    except FileNotFoundError:
        return {}
