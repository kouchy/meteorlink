"""A file of labels proposed by somebody else, compared with the ground truth of a night: what it adds, what it
changes. Nothing is written here: an operator reads the differences and accepts them one by one (or all at once)
through the usual save of the ground truth, so that every accepted object is signed, in the history and undoable.

Two kinds of files are read:
  - the labels of a visitor of MeteorLink Catalog (format "meteorlink-catalog-labels"): each object has the times of
    its first and last frame (utc_beg, utc_end), as the viewer computes them from the start of its segment;
  - a ground truth of MeteorLink ("meteor-dashboard-ground-truth"), from another machine or a copy: segment, frame in
    the segment and time.
The frame numbers of a file (gbeg, gend) are never trusted: they count from the first frame of somebody else's
timeline. An object is placed on this night by its segment and frame, else by its time; an object whose frames are
not in this night is left out (and counted).

Pairing: a proposed object and a label of the ground truth are the same object when their time windows overlap
(FRAME_TOL frames of margin) and, when both have their two points, they are at the same place at the same frames
(SAME_PX). Pairs are made one to one, the best first: most frames in common, then the same class, then the closest.
Standard library only.
"""

import math

from meteorlink.review import groundtruth

CATALOG_FORMAT = "meteorlink-catalog-labels"
MAX_ENTRIES = 5000          # a file of more objects is refused (a night has a few hundred at most)
FRAME_TOL = 1               # frames: a time rounded to the millisecond can land one frame away
SAME_PX = 100               # pixels: further apart at the same frame, two objects are not the same one
POS_TOL = 2.0               # pixels: a point that moved less than this has not changed
FIELDS = ("class", "note", "gbeg", "gend", "xbeg", "ybeg", "xend", "yend")


class ProposalError(ValueError):
    """The file cannot be read as a proposal (the message says why, for the operator)."""


def _num(v):
    """A finite number, else None (missing, text, NaN, infinite, a boolean)."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    v = float(v)
    return v if math.isfinite(v) else None


def g_of_utc(night, utc):
    """The frame of the timeline whose time is utc, as a viewer gives it: start of its segment (rounded to the
    millisecond, as the timeline sends it) + frame / rate of the night. None when no segment of the night holds it."""
    utc = _num(utc)
    if utc is None:
        return None
    night.refresh()
    if not night.segs:
        return None
    fps = night.segs[0].fps or 25.0
    for i, s in enumerate(night.segs):
        u0 = round(s.utc0, 3)
        k = round((utc - u0) * fps)
        if 0 <= k < s.n and abs(utc - (u0 + k / fps)) <= 0.5 / fps:
            return night.starts[i] + k
    return None


def place(e, night):
    """(gbeg, gend) of a proposed object on this night, or None: by segment and frame (a ground truth of MeteorLink),
    else by time."""
    if isinstance(e.get("seg_beg"), str):
        gb = night.label_g(e.get("seg_beg"), e.get("k_beg", -1), e.get("utc_beg"))
        ge = night.label_g(e.get("seg_end"), e.get("k_end", -1), e.get("utc_end"))
    else:
        gb, ge = g_of_utc(night, e.get("utc_beg")), g_of_utc(night, e.get("utc_end"))
    if gb is None:
        return None
    if ge is None or ge < gb:
        ge = gb
    return gb, ge


def entries_of(doc):
    """The objects of a file, after a first check of its form."""
    if not isinstance(doc, dict) or not isinstance(doc.get("entries"), list):
        raise ProposalError("not a file of labels: no \"entries\"")
    fmt = doc.get("format")
    if fmt not in (CATALOG_FORMAT, groundtruth.FORMAT):
        raise ProposalError("not a file of labels of MeteorLink (format %r)" % fmt)
    if len(doc["entries"]) > MAX_ENTRIES:
        raise ProposalError("too many objects in this file (%d, at most %d)" % (len(doc["entries"]), MAX_ENTRIES))
    return [e for e in doc["entries"] if isinstance(e, dict)], len(doc["entries"])


def clean(e, gb, ge, w, h):
    """What a proposed object may bring: its class, note, frames and two points. Nothing else (no id, author, link
    to a track of FMDT, origin): those belong to the ground truth that receives it."""
    def pt(k, lim):
        v = _num(e.get(k))
        return None if v is None else round(max(0.0, min(float(lim), v)), 1)
    return {"class": e.get("class"), "note": str(e.get("note") or "")[:500], "gbeg": gb, "gend": ge,
            "xbeg": pt("xbeg", w), "ybeg": pt("ybeg", h), "xend": pt("xend", w), "yend": pt("yend", h)}


def _has_pts(o):
    return all(o.get(k) is not None for k in ("xbeg", "ybeg", "xend", "yend"))


def _pos(o, f):
    """Where the object is at frame f, on the straight line between its two points (as the viewer draws it)."""
    a = max(0.0, min(1.0, (f - o["gbeg"]) / (o["gend"] - o["gbeg"]))) if o["gend"] > o["gbeg"] else 0.0
    return o["xbeg"] + (o["xend"] - o["xbeg"]) * a, o["ybeg"] + (o["yend"] - o["ybeg"]) * a


def _score(p, c):
    """How well a proposed object p and a label c fit together, None when they cannot be the same object."""
    lo, hi = max(p["gbeg"], c["gbeg"]), min(p["gend"], c["gend"])
    if hi < lo - FRAME_TOL:
        return None
    dist = 0.0
    if _has_pts(p) and _has_pts(c):
        f = (lo + hi) / 2.0   # the middle of the frames in common (of the gap, when they only touch)
        (x1, y1), (x2, y2) = _pos(p, f), _pos(c, f)
        dist = math.hypot(x1 - x2, y1 - y2)
        if dist > SAME_PX:
            return None
    union = max(p["gend"], c["gend"]) - min(p["gbeg"], c["gbeg"]) + 1
    return (max(0, hi - lo + 1) / union, p["class"] == c.get("class"), -dist)


def changes(p, c):
    """The fields of the label c that the proposed object p changes (frames within FRAME_TOL, points within POS_TOL
    are the same)."""
    out = []
    if p["class"] != c.get("class"):
        out.append("class")
    if p["note"] and p["note"] != (c.get("note") or ""):   # no note in the file: the label keeps its own
        out.append("note")
    for k in ("gbeg", "gend"):
        if abs(p[k] - c[k]) > FRAME_TOL:
            out.append(k)
    for k in ("xbeg", "ybeg", "xend", "yend"):
        a, b = p.get(k), c.get(k)
        if a is None:
            continue   # a point the proposal does not give is not a change: the label keeps its own
        if b is None or abs(a - b) > POS_TOL:
            out.append(k)
    return out


def compare(proposed, current):
    """Pair the proposed objects with the labels of the ground truth (markers: id, num, class, gbeg, gend, points).
    Returns (rows, missing): one row per proposed object, {status: new | changed | same, entry, id, num, changes},
    in the order of the time; missing: the labels no proposed object pairs with (the proposal does not say they are
    wrong: a visitor may have started from nothing)."""
    cand = []
    for i, p in enumerate(proposed):
        for j, c in enumerate(current):
            s = _score(p, c)
            if s is not None:
                cand.append((s, i, j))
    cand.sort(key=lambda t: t[0], reverse=True)
    pair, used = {}, set()
    for _, i, j in cand:
        if i not in pair and j not in used:
            pair[i] = j
            used.add(j)
    rows = []
    for i, p in enumerate(proposed):
        j = pair.get(i)
        if j is None:
            rows.append({"status": "new", "entry": p, "id": None, "num": None, "changes": []})
            continue
        c = current[j]
        ch = changes(p, c)
        rows.append({"status": "changed" if ch else "same", "entry": p, "id": c.get("id"), "num": c.get("num"),
                     "changes": ch, "was": {k: c.get(k) for k in FIELDS}})
    rows.sort(key=lambda r: (r["entry"]["gbeg"], r["entry"]["gend"]))
    missing = sorted((c for j, c in enumerate(current) if j not in used), key=lambda c: c["gbeg"])
    return rows, [{"id": c.get("id"), "num": c.get("num"), "class": c.get("class"), "gbeg": c["gbeg"], "gend": c["gend"]}
                  for c in missing]


def proposal(doc, night, current, size):
    """The differences between a file of labels (doc, parsed JSON) and the ground truth of a night (current: its
    markers on the timeline; size: (w, h) of its frames). Raises ProposalError when the file cannot be read."""
    entries, n = entries_of(doc)
    w, h = size
    skipped = {"not an object": n - len(entries), "class unknown": 0, "not in this night": 0}
    proposed = []
    for e in entries:
        if e.get("class") not in groundtruth.CLASSES:
            skipped["class unknown"] += 1
            continue
        at = place(e, night)
        if at is None:
            skipped["not in this night"] += 1
            continue
        proposed.append(clean(e, at[0], at[1], w, h))
    if entries and not proposed:
        raise ProposalError("none of the %d objects of this file is in this night (%s)"
                            % (len(entries), ", ".join("%s: %d" % kv for kv in skipped.items() if kv[1])))
    rows, missing = compare(proposed, current)
    count = {s: sum(1 for r in rows if r["status"] == s) for s in ("new", "changed", "same")}
    about = {k: str(doc.get(k))[:300] for k in ("dataset", "session", "title", "url", "exported_utc", "night", "modified_utc")
             if doc.get(k) is not None}
    return {"format": doc.get("format"), "about": about, "rows": rows, "missing": missing, "count": count,
            "skipped": {k: v for k, v in skipped.items() if v}}
