"""The thumbnail of a dataset, shown on its card and its page.

  - chosen by an admin from the viewer: a stretch of frames of one session, a crop, a mode of composite image
    (composite.py), kept in CATALOG/thumbnails/<dataset>.json (the catalog folder, never the data);
  - else, by default, the first meteor labelled in the ground truth of the dataset, with its whole trail;
  - else the middle frame of its first session (also when numpy is missing: no composite image then).

A choice is {"session": id, "first": frame, "last": frame, "crop": [x, y, width, height] or null, "mode": "trail"},
plus who chose it and when."""

import json
import os
import tempfile
import threading
import time

from meteorlink.catalog import composite
from meteorlink.catalog import model
from meteorlink.recording import formats
from meteorlink.recording import review
from meteorlink.recording.frames import downscale, png_gray8, to_display

FOLDER = "thumbnails"
MARGIN = 3   # frames before and after a labelled meteor in the default thumbnail
KEYS = ("session", "first", "last", "crop", "mode")
WRITING = threading.Lock()   # one choice written at a time (two admins, a double click)


def _file(catalog_dir, did):
    if not model.ID_RE.fullmatch(did):
        raise ValueError("bad dataset id")
    return os.path.join(catalog_dir, FOLDER, did + ".json")


def _int(v, what, lo, hi):
    if isinstance(v, bool) or not isinstance(v, int) or not lo <= v <= hi:
        raise ValueError("%s: a whole number from %d to %d" % (what, lo, hi))
    return v


def check(choice, d):
    """The choice as kept, after checking it against the dataset; ValueError says what is wrong."""
    if not isinstance(choice, dict):
        raise ValueError("a choice is an object")
    s = next((s for s in d["sessions"] if s["id"] == choice.get("session")), None)
    if not s:
        raise ValueError("no such session in this dataset")
    n = s["frames"]
    first, last = _int(choice.get("first"), "first", 0, n - 1), _int(choice.get("last"), "last", 0, n - 1)
    if last < first:
        raise ValueError("the last frame comes before the first")
    if last - first + 1 > composite.MAX_FRAMES:
        raise ValueError("%d frames at most" % composite.MAX_FRAMES)
    crop = choice.get("crop")
    if crop is not None:
        if not isinstance(crop, list) or len(crop) != 4:
            raise ValueError("crop: [x, y, width, height] or null")
        w, h = s.get("width") or 0, s.get("height") or 0
        x, y = _int(crop[0], "crop x", 0, max(0, w - 1)), _int(crop[1], "crop y", 0, max(0, h - 1))
        cw, ch = _int(crop[2], "crop width", composite.MIN_CROP, w), _int(crop[3], "crop height", composite.MIN_CROP, h)
        crop = list(composite.fit_crop((x, y, cw, ch), w, h))   # moved inside the frame: what is kept is what is made
    if choice.get("mode") not in composite.MODES:
        raise ValueError("mode: one of %s" % ", ".join(composite.MODES))
    return {"session": s["id"], "first": first, "last": last, "crop": crop, "mode": choice["mode"]}


def read(catalog_dir, d):
    """The choice of an admin for this dataset, None when there is none (or it no longer fits the dataset)."""
    try:
        with open(_file(catalog_dir, d["id"])) as f:
            raw = json.load(f)
        return dict(check(raw, d), by=str(raw.get("by", ""))[:80], utc=raw.get("utc"))
    except (OSError, ValueError):
        return None


def _folder(catalog_dir, data_root):
    folder = os.path.realpath(os.path.join(catalog_dir, FOLDER))
    if folder == data_root or folder.startswith(data_root + os.sep):
        raise ValueError("the thumbnails folder is inside the data: nothing is written there")
    return folder


def write(catalog_dir, data_root, d, choice, by):
    """Keep a choice (checked) for good: a file of the catalog folder, written whole or not at all."""
    c = dict(check(choice, d), by=by, utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    with WRITING:
        folder = _folder(catalog_dir, data_root)
        os.makedirs(folder, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=folder, prefix="." + d["id"] + ".", suffix=".tmp")
        try:
            with os.fdopen(fd, "w") as f:
                json.dump(c, f, indent=1)
                f.write("\n")
            os.replace(tmp, os.path.join(folder, d["id"] + ".json"))
        except BaseException:
            try:
                os.remove(tmp)
            except OSError:
                pass
            raise
    return c


def forget(catalog_dir, data_root, d):
    """Back to the default thumbnail."""
    with WRITING:
        try:
            os.remove(os.path.join(_folder(catalog_dir, data_root), os.path.basename(_file(catalog_dir, d["id"]))))
        except FileNotFoundError:
            pass


def default(d):
    """The first meteor labelled in the sessions of the dataset, with its trail and a margin; None when none is."""
    for s in d["sessions"]:
        if not s.get("labels") or not s.get("width"):
            continue
        try:
            marks = review.GtContext({"folder": s["folder"]}).markers()
        except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError):
            continue
        meteors = sorted((m for m in marks if m.get("class") == "meteor" and m.get("gbeg") is not None
                          and m.get("xbeg") is not None and m.get("ybeg") is not None), key=lambda m: m["gbeg"])
        if meteors:
            m = meteors[0]   # a label without its end point: a box around its start
            xe, ye = m.get("xend"), m.get("yend")
            box = (m["xbeg"], m["ybeg"], m["xbeg"] if xe is None else xe, m["ybeg"] if ye is None else ye)
            m["gend"] = m["gbeg"] if m.get("gend") is None else m["gend"]
            x, y, w, h = composite.around(box, s["width"], s["height"])
            return {"session": s["id"], "first": max(0, m["gbeg"] - MARGIN), "last": min(s["frames"] - 1, m["gend"] + MARGIN),
                    "crop": [x, y, w, h], "mode": "trail"}
    return None


def make(d, choice):
    """(PNG, info) of a choice."""
    s = next(s for s in d["sessions"] if s["id"] == choice["session"])
    return composite.compose(review.get_night(s["folder"]), choice["first"], choice["last"], choice["crop"], choice["mode"])


def summary(s, fmt, width):
    """The image a reader gives as the summary of a session (RMS: the maxpixel of a block, the whole trail of a meteor
    in one image), small, with automatic levels: the thumbnail of a format the viewer does not read."""
    w, h, img = formats.open_session(s["folder"], fmt).summary_image()
    img, _ = to_display(img, None, 0, 0, 255, True, "linear")
    img, w, h = downscale(img, w, h, max(1, min(8, -(-w // width))))
    return png_gray8(w, h, img)


def middle(s, width):
    """The middle frame of a session, small: the thumbnail when no composite can be made."""
    scale = max(1, min(8, -(-int(s.get("width") or width) // width)))
    png, _ = review.replay_frame({"folder": [s["folder"]], "g": [str(s["frames"] // 2)], "scale": [str(scale)], "auto": ["1"]})
    return png
