"""The index of a catalog: the descriptions, plus what the readers find in the files (frames, times, sizes).

Built by a command (catalog.py index), written in the cache folder, read by the site. The site never walks the data
folders while it answers a visitor. Building the index opens every file for reading only.
"""

import json
import os
import struct
import time

import datetime as dt

from meteorlink.catalog import fingerprint
from meteorlink.catalog import model
from meteorlink.recording import formats

INDEX_FILE = "index.json"
VERSION = 5   # 3: the labelled objects of every session (search); 4: owners, a list; 5: data_roots, a list


def measure(folder, fmt, fcache=None):
    """What the reader of the format says of one session folder; {'error': ...} when it cannot be read."""
    try:
        links = model.strangers(folder)
        if links:
            return {"error": "link(s) leading out of the session folder: %s" % ", ".join(links[:5])}
        s = formats.reader(fmt).open(folder)
        files = s.files()
        fp, todo = fingerprint.known(s, folder, fcache) if fcache is not None else (None, [])
        return {"fingerprint": fp, "fingerprint_todo": len(todo), "frames": s.frames, "width": s.width, "height": s.height, "pixel_format": s.pixel_format,
                "bit_depth": s.bit_depth, "fps": round(s.fps, 5), "start_utc": round(s.start_utc, 3),
                "end_utc": round(s.end_utc, 3), "files": len(files), "bytes": sum(n for _, n in files),
                "labels": len(s.ground_truth()), "kind": s.kind,
                "objects": s.objects() if hasattr(s, "objects") else [],
                "skipped": [{"file": n, "why": w} for n, w in getattr(s, "skipped", None) or []]}   # files its reader set aside   # the search of the catalog (web.py, /api/objects)
    except (OSError, ValueError, KeyError, IndexError, TypeError, AttributeError, struct.error, OverflowError) as e:   # FormatError is a ValueError
        return {"error": "%s: %s" % (type(e).__name__, e)}


def versions(d):
    """What the declared versions say against the recordings now: d['fingerprint'] (None when a session has no
    fingerprint yet), and for each version its fingerprint, whether it is what is served now, and per session whether
    it still is. d['version_now']: the version that is what is served, None when the recordings changed since."""
    ss = d["sessions"]
    fps = [s.get("fingerprint") for s in ss]
    d["fingerprint"] = fingerprint.combine(fps) if fps and all(fps) and not any(s.get("error") for s in ss) else None
    now = {s["id"]: s.get("fingerprint") for s in ss}
    d["version_now"] = None
    for v in d.get("versions", []):
        v["fingerprint"] = fingerprint.combine(v["sessions"].values())
        v["current"] = bool(d["fingerprint"]) and v["fingerprint"] == d["fingerprint"]
        v["still"] = {sid: now.get(sid) == fp for sid, fp in v["sessions"].items()}
        if v["current"]:
            d["version_now"] = v["version"]
    return d


def suggest(d):
    """The [[versions]] block to add to the description when the recordings are not those of the last version."""
    n = len(d.get("versions", [])) + 1
    ss = ", ".join('"%s" = "%s"' % (s["id"], s["fingerprint"]) for s in d["sessions"])
    return ('[[versions]]\nversion = %d\ndate = %s\nnote = "What changed."\nsessions = { %s }'
            % (n, dt.date.today().isoformat(), ss))


def status(d):
    """One line on the fingerprint and the versions of a dataset (after versions())."""
    vs = d.get("versions", [])
    if not d["fingerprint"]:
        todo = sum(s.get("fingerprint_todo", 0) for s in d["sessions"])
        return "fingerprint not known yet (%d piece(s) to read: catalog.py fingerprint)" % todo if todo else "fingerprint unknown"
    fp = fingerprint.short(d["fingerprint"])
    if d["version_now"]:
        return "%s = version %d%s" % (fp, d["version_now"], "" if d["version_now"] == len(vs) else
                                       " (an older version: the recordings went back to it)")
    if not vs:
        return "%s; no version declared yet: add the block below to declare version 1" % fp
    return "%s: the recordings changed since version %d: add the block below to declare version %d" % (fp, len(vs), len(vs) + 1)


def open_sessions(oid, d, fcache, say=lambda msg: None):
    """Open every session of one dataset of model.load and write in it what the readers find."""
    if d["format"] not in formats.NAMES:
        raise model.DescriptionError("datasets/%s.toml: no reader for the format %r (readers: %s)"
                                     % (oid, d["format"], ", ".join(formats.NAMES)))
    for s in d["sessions"]:
        t = time.time()
        s.update(measure(s["folder"], d["format"], fcache))
        say("%s/%s: %s (%.1f s)" % (oid, s["id"], s.get("error") or "%d frames" % s["frames"], time.time() - t))
        for x in s.get("skipped") or []:
            say("    %s set aside: %s" % (x["file"], x["why"]))
    versions(d)
    say("%s: %s" % (oid, status(d)))


def build(catalog, say=lambda msg: None):
    """Read the descriptions, open every session, return the index (not written). Raises model.DescriptionError."""
    m = model.load(catalog)
    fcache = fingerprint.load_cache(m["catalog"]["cache"])
    for oid, d in m["datasets"].items():
        open_sessions(oid, d, fcache, say)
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
    """The cache folder of the catalog as catalog.toml says it now; refused inside the data."""
    cache = os.path.realpath(os.path.join(catalog, os.path.expanduser(cat.get("cache", "cache"))))
    if model.under(cache, model.named_roots(catalog, cat, os.path.join(catalog, "catalog.toml"))):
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
