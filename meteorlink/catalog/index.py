"""The index of a catalogue: the descriptions, plus what the readers find in the files (frames, times, sizes).

Built by a command (catalog.py index), written in the cache folder, read by the site. The site never walks the data
folders while it answers a visitor. Building the index opens every file for reading only.
"""

import json
import os
import time

from meteorlink.catalog import model
from meteorlink.review import formats

INDEX_FILE = "index.json"
VERSION = 1


def measure(folder, fmt):
    """What the reader of the format says of one session folder; {'error': ...} when it cannot be read."""
    try:
        links = model.strangers(folder)
        if links:
            return {"error": "link(s) leading out of the session folder: %s" % ", ".join(links[:5])}
        s = formats.reader(fmt).open(folder)
        files = s.files()
        return {"frames": s.frames, "width": s.width, "height": s.height, "pixel_format": s.pixel_format,
                "bit_depth": s.bit_depth, "fps": round(s.fps, 5), "start_utc": round(s.start_utc, 3),
                "end_utc": round(s.end_utc, 3), "files": len(files), "bytes": sum(n for _, n in files),
                "labels": len(s.ground_truth()), "kind": s.kind}
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError) as e:   # FormatError is a ValueError
        return {"error": "%s: %s" % (type(e).__name__, e)}


def build(catalog, say=lambda msg: None):
    """Read the descriptions, open every session, return the index (not written). Raises model.DescriptionError."""
    m = model.load(catalog)
    for oid, d in m["datasets"].items():
        if d["format"] not in formats.NAMES:
            raise model.DescriptionError("datasets/%s.toml: no reader for the format %r (readers: %s)"
                                         % (oid, d["format"], ", ".join(formats.NAMES)))
        for s in d["sessions"]:
            t = time.time()
            s.update(measure(s["folder"], d["format"]))
            say("%s/%s: %s (%.1f s)" % (oid, s["id"], s.get("error") or "%d frames" % s["frames"], time.time() - t))
    m.update(version=VERSION, built_utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    return m


def write(index):
    cache = index["catalog"]["cache"]
    os.makedirs(cache, exist_ok=True)
    path = os.path.join(cache, INDEX_FILE)
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        json.dump(index, f, indent=1, sort_keys=True, allow_nan=False)
    os.replace(tmp, path)
    return path


def cache_of(catalog, cat):
    """The cache folder of the catalogue as catalog.toml says it now; refused inside the data."""
    cache = os.path.realpath(os.path.join(catalog, os.path.expanduser(cat.get("cache", "cache"))))
    root = os.path.realpath(os.path.join(catalog, os.path.expanduser(str(cat.get("data_root", "")))))
    if cache == root or cache.startswith(root + os.sep):
        raise model.DescriptionError("the cache %s is inside the data: nothing is ever written there" % cache)
    return cache


def read(catalog):
    """The index written by the last `catalog.py index`. Raises DescriptionError when there is none or it is too old."""
    cpath = os.path.join(catalog, "catalog.toml")
    cat = model._load(cpath)
    cache = cache_of(catalog, cat)
    path = os.path.join(cache, INDEX_FILE)
    try:
        with open(path) as f:
            index = json.load(f)
    except (OSError, ValueError):
        raise model.DescriptionError("no index in %s: run `catalog.py index %s` first" % (cache, catalog))
    if index.get("version") != VERSION:
        raise model.DescriptionError("the index of %s was made by another version: run `catalog.py index %s` again" % (cache, catalog))
    index["catalog"]["cache"] = cache   # where it is now, not where it was when the index was written
    return index, os.path.getmtime(path)
