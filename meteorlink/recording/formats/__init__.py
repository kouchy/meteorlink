"""Readers of the recording formats: one module per format, all with the same small interface.

    from meteorlink.recording import formats
    s = formats.open_session("/data/nights/2026-12-13/East")     # a camera of a night; the format is recognised from the files
    s = formats.open_session(path, "meteorlink-segments")  # or named
    s.frames, s.width, s.height, s.fps, s.start_utc
    raw = s.frame(0)             # the bytes of one frame, as the camera gave them
    pix = s.pixels(0)            # the same frame, one uint16 per pixel holding 8 or 12 bits (numpy array if installed)
    s.time_of(0), s.index_at(s.start_utc + 60)

A reader never writes: every file is opened for reading only. What a reader does not have (tracks, ground truth) is an
empty list. The interface, for a new format:

    class Reader:   name; description; probe(path) -> bool; open(path) -> Session
    class Session:  kind ("frames" | "events"), frames, width, height, bit_depth, pixel_format, fps, start_utc, end_utc,
                    frame(i), pixels(i), time_of(i), index_at(utc), tracks(), ground_truth(), files()
"""

import importlib

NAMES = ("meteorlink-segments", "rms-ff", "video")   # the readers, in the order in which a folder is tried
_MODULES = {"meteorlink-segments": "meteorlink.recording.formats.segments", "rms-ff": "meteorlink.recording.formats.rms",
            "video": "meteorlink.recording.formats.video"}


class FormatError(ValueError):
    """The folder is not of this format, or no reader of that name exists."""


def reader(name):
    if name not in _MODULES:
        raise FormatError("no reader named %r (readers: %s)" % (name, ", ".join(NAMES)))
    return importlib.import_module(_MODULES[name]).Reader


def probe(path):
    """Name of the reader that recognises the folder, None when none does."""
    for n in NAMES:
        if reader(n).probe(path):
            return n
    return None


def open_session(path, name=None):
    name = name or probe(path)
    if not name:
        raise FormatError("no reader recognises %s" % path)
    return reader(name).open(path)
