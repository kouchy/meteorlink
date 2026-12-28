"""A file of labels proposed by somebody else, compared with the ground truth of a night: what it adds, what it
changes. Nothing is written here: an operator reads the differences and accepts them one by one (or all at once)
through the usual save of the ground truth, so that every accepted object is signed, in the history and undoable.

Two kinds of files are read:
  - the labels of a visitor of MeteorLink Catalog (format "meteorlink-catalog-labels"): each object has the times of
    its first and last frame (utc_beg, utc_end), as the viewer computes them from the start of its segment;
  - a ground truth of MeteorLink ("meteor-dashboard-ground-truth"), from another machine or a copy: segment, frame in
    the segment and time.
The frame numbers of a file (gbeg, gend) are never trusted: they count from the first frame of somebody else's
timeline. An object is placed on this night by its segment and frame, else by its time, which must fall on a frame
of this night (UTC_TOL): the times of another recording do not, and a file most of whose objects are not in this night
is refused. An object whose first or last frame is not in this night is left out (and counted), as is the second of
two identical objects of the file.

Pairing, one to one, the surest pairs first (as the statistics of the viewer pair a detection with a label):
  1. both have their two points: their windows overlap (FRAME_TOL frames of margin) and they are less than SAME_PX
     apart at the same frames; the closest first;
  2. then, either one without its points: at least half of the frames of either window must be in both; the most in
     common first.
A label is never paired twice. Standard library only.
"""

import bisect
import json
import math
import re

from meteorlink.recording import groundtruth

CATALOG_FORMAT = "meteorlink-catalog-labels"
MAX_ENTRIES = 10000         # a file of more objects is refused (a night has a few hundred meteors; its stars may be thousands)
FRAME_TOL = 1               # frames: a time rounded to the millisecond can land one frame away
UTC_TOL = 0.0015            # seconds: how far from a frame of this night a time of the viewer can be (rounded to the ms)
SAME_PX = 100               # pixels: further apart at the same frame, two objects are not the same one
POS_TOL = 2.0               # pixels: a point that moved less than this has not changed
SHARE = 0.5                 # without points: the part of both windows (frames in common / frames of either) to share
CANDIDATES = 50             # labels looked at per proposed object (the nearest in time): a crafted file stays cheap
WALK = 20 * CANDIDATES      # labels stepped over at most to find them (long labels: a star of the whole night)
FIELDS = ("class", "note", "gbeg", "gend", "xbeg", "ybeg", "xend", "yend")
PTS = ("xbeg", "ybeg", "xend", "yend")


# what MeteorLink Campaign adds to the note of a new object it accepts from a proposal of MeteorLink Catalog
CREDIT_RE = re.compile(r"\s*\(proposed by (?:[^()\n]|\([^()\n]*\)){1,80}\)$")   # a name may hold "(FR)"
ANONYMOUS = "a visitor"   # the credit of a name that is not shown


CREDIT_OPEN = "(proposed by "


def _credit_span(note):
    """(start, name) of the credit at the end of a note, None when there is none. The usual form (CREDIT_RE); else,
    whatever follows the last "(proposed by " when the note ends with ")": a name with unbalanced parentheses written
    before they were refused is still found, so that it can be masked (never shown for want of being recognised)."""
    if not isinstance(note, str):
        return None
    m = CREDIT_RE.search(note)
    if m:
        return m.start(), m.group(0).strip()[len(CREDIT_OPEN):-1]
    body = note.rstrip()
    i = body.rfind(CREDIT_OPEN)
    if i < 0 or not body.endswith(")") or "\n" in body[i:]:
        return None
    j = i
    while j and note[j - 1] in " \t":
        j -= 1
    return j, body[i + len(CREDIT_OPEN):-1]


def credit(note):
    """The name credited at the end of a note ("... (proposed by NAME)"), None when there is none."""
    c = _credit_span(note)
    return c[1] if c else None


def mask_credit(note, publish=True, withdrawn=()):
    """The note as the site shows it: the credit kept, or "(proposed by a visitor)" when names are not shown or when
    this one was withdrawn on its owner's request (withdrawn: names, compared without case nor extra spaces). The
    data are never changed: only what is served."""
    c = _credit_span(note)
    if c is None:
        return note
    start, name = c
    norm = lambda x: " ".join(x.split()).casefold()
    if publish and norm(name) not in {norm(w) for w in withdrawn}:
        return note
    return note[:start] + (" " if start else "") + "(proposed by %s)" % ANONYMOUS


# what the team of MeteorLink Catalog decided of an object it proposes ("decision" of an entry of its file): Campaign
# starts from it (a refused object is shown refused; the others are to accept there, where the ground truth is written)
DECISIONS = ("accepted", "refused")


class ProposalError(ValueError):
    """The file cannot be read as a proposal (the message says why, for the operator)."""


def _num(v):
    """A finite number, else None (missing, text, NaN, infinite, a boolean, an integer too large for a float)."""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return None
    try:
        v = float(v)
    except OverflowError:
        return None
    return v if math.isfinite(v) else None


def g_of_utc(night, utc, idx=None):
    """The frame of the timeline whose time is utc, as a viewer gives it: start of its segment (rounded to the
    millisecond, as the timeline sends it) + frame / rate of the night, to the millisecond. None when no frame of the
    night has that time (UTC_TOL); of two segments that overlap, the one where it falls best."""
    utc = _num(utc)
    if utc is None:
        return None
    if idx is None:   # (idx: one state of the night for a whole comparison, replay.Index)
        night.refresh()
    segs, starts = (idx.segs, idx.starts) if idx is not None else (night.segs, night.starts)
    if not segs:
        return None
    fps = segs[0].fps or 25.0
    best = None
    for i, s in enumerate(segs):
        u0 = round(s.utc0, 3)
        if utc < u0 - UTC_TOL or utc > u0 + s.n / fps:
            continue
        k = round((utc - u0) * fps)
        off = abs(utc - (u0 + k / fps))
        if 0 <= k < s.n and off <= UTC_TOL + 1e-9 and (best is None or off < best[0]):
            best = (off, starts[i] + k)
    return best[1] if best else None


def place(e, night, idx=None):
    """(gbeg, gend) of a proposed object on this night, or None: by segment and frame (a ground truth of MeteorLink),
    else by time. An end that is given but is not in this night leaves the object out (never cut to its first frame)."""
    if isinstance(e.get("seg_beg"), str):
        more = () if idx is None else (idx,)
        gb = night.label_g(e.get("seg_beg"), e.get("k_beg", -1), e.get("utc_beg"), *more)
        has_end = isinstance(e.get("seg_end"), str) or _num(e.get("utc_end")) is not None
        ge = night.label_g(e.get("seg_end"), e.get("k_end", -1), e.get("utc_end"), *more) if has_end else None
    else:
        gb = g_of_utc(night, e.get("utc_beg"), idx)
        has_end = _num(e.get("utc_end")) is not None
        ge = g_of_utc(night, e.get("utc_end"), idx) if has_end else None
    if gb is None or (has_end and ge is None):
        return None
    if ge is None or ge < gb:
        ge = gb
    return gb, ge


def entries_of(doc):
    """The objects of a file, after a first check of its form; and how many entries it has."""
    if not isinstance(doc, dict) or not isinstance(doc.get("entries"), list):
        raise ProposalError("not a file of labels: no \"entries\"")
    fmt = doc.get("format")
    if fmt not in (CATALOG_FORMAT, groundtruth.FORMAT):
        raise ProposalError("not a file of labels of MeteorLink (format %s)" % json.dumps(fmt)[:80])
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
    return all(o.get(k) is not None for k in PTS)


def _pos(o, f):
    """Where the object is at frame f, on the straight line between its two points (as the viewer draws it)."""
    a = max(0.0, min(1.0, (f - o["gbeg"]) / (o["gend"] - o["gbeg"]))) if o["gend"] > o["gbeg"] else 0.0
    return o["xbeg"] + (o["xend"] - o["xbeg"]) * a, o["ybeg"] + (o["yend"] - o["ybeg"]) * a


def _score(p, c):
    """How sure it is that the proposed object p and the label c are the same object (larger: surer), None when
    they cannot be."""
    lo, hi = max(p["gbeg"], c["gbeg"]), min(p["gend"], c["gend"])
    common = max(0, hi - lo + 1)
    union = max(p["gend"], c["gend"]) - min(p["gbeg"], c["gbeg"]) + 1
    same = p["class"] == c.get("class")
    if _has_pts(p) and _has_pts(c):
        if hi < lo - FRAME_TOL:
            return None
        f = (lo + hi) / 2.0   # the middle of the frames in common (of the gap, when they only touch)
        (x1, y1), (x2, y2) = _pos(p, f), _pos(c, f)
        dist = math.hypot(x1 - x2, y1 - y2)
        if dist > SAME_PX:
            return None
        return (1, -dist, common / union, same)
    if common < SHARE * union:   # most of both windows: a short object inside a long label is another object
        return None
    return (0, 0.0, common / union, same)


def changes(p, c):
    """The fields of the label c that the proposed object p changes (frames within FRAME_TOL, points within POS_TOL
    are the same; a note or a point the file does not give is not a change)."""
    out = []
    if p["class"] != c.get("class"):
        out.append("class")
    cn = (c.get("note") or "").strip()
    if p["note"] and p["note"].strip() not in (cn, CREDIT_RE.sub("", cn).strip()):   # the credit Campaign added is not a change
        out.append("note")
    for k in ("gbeg", "gend"):
        if abs(p[k] - c[k]) > FRAME_TOL:
            out.append(k)
    for k in PTS:
        a, b = p.get(k), c.get(k)
        if a is None:
            continue
        if b is None or abs(a - b) > POS_TOL:
            out.append(k)
    return out


def _cell(o):
    """Where the twins of the proposed object o are looked for: its class, its frames and its first point in cells at
    least as large as the tolerances (a twin is in this cell or a neighbour); no point: one cell per class and time."""
    g = FRAME_TOL + 1
    if o["xbeg"] is None or o["ybeg"] is None:
        return (o["class"], o["gbeg"] // g, o["gend"] // g, None, None)
    return (o["class"], o["gbeg"] // g, o["gend"] // g, int(o["xbeg"] // POS_TOL), int(o["ybeg"] // POS_TOL))


def _near_cells(c):
    k, a, b, x, y = c
    for da in (-1, 0, 1):
        for db in (-1, 0, 1):
            if x is None:
                yield (k, a + da, b + db, None, None)
                continue
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    yield (k, a + da, b + db, x + dx, y + dy)


def _alike(a, b):
    """Two proposed objects that would be the same proposal (the second one is left out)."""
    return a["class"] == b["class"] and not changes(a, b) and not changes(b, a)


def compare(proposed, current):
    """Pair the proposed objects with the labels of the ground truth (markers: id, num, class, gbeg, gend, points).
    Returns (rows, missing): one row per proposed object, {status: new | changed | same, entry, id, num, changes,
    was}, in the order of the time; missing: the labels no proposed object pairs with (the proposal does not say they
    are wrong: a visitor may have started from nothing)."""
    cur = sorted(range(len(current)), key=lambda j: current[j]["gbeg"])
    begs = [current[j]["gbeg"] for j in cur]
    longest = max([current[j]["gend"] - current[j]["gbeg"] for j in cur] or [0])
    cand = []
    for i, p in enumerate(proposed):
        # the labels that can overlap p, nearest first in time: from where p begins, outwards, the later ones up to its
        # end, the earlier ones up to `longest` before it; at most WALK labels stepped over (long labels of a whole
        # night would otherwise make every object look at all of them)
        near, lo, hi, steps = [], bisect.bisect_left(begs, p["gbeg"]) - 1, bisect.bisect_left(begs, p["gbeg"]), 0
        first, last = p["gbeg"] - longest - FRAME_TOL, p["gend"] + FRAME_TOL
        while len(near) < CANDIDATES and steps < WALK:
            left = lo >= 0 and begs[lo] >= first
            right = hi < len(begs) and begs[hi] <= last
            if not left and not right:
                break
            if right and (not left or begs[hi] - p["gbeg"] <= p["gbeg"] - begs[lo]):
                j, hi = cur[hi], hi + 1
            else:
                j, lo = cur[lo], lo - 1
            steps += 1
            if current[j]["gend"] >= p["gbeg"] - FRAME_TOL:
                near.append(j)
        for j in near:
            s = _score(p, current[j])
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


def proposal(doc, night, current, size, idx=None):
    """The differences between a file of labels (doc, parsed JSON) and the ground truth of a night (current: its
    markers on the timeline; size: (w, h) of its frames). Raises ProposalError when the file cannot be read, or is
    not of this night."""
    entries, n = entries_of(doc)
    w, h = size
    skipped = {"not an object": n - len(entries), "class unknown": 0, "not in this night": 0, "twice in the file": 0}
    proposed, cells = [], {}   # cells: _cell -> the objects kept there (the twins are looked up in it and its neighbours)
    src = {}                   # id of an object kept -> (its place among the objects of the file, what MeteorLink Catalog decided)
    for i, e in enumerate(entries):
        if e.get("class") not in groundtruth.CLASSES:
            skipped["class unknown"] += 1
            continue
        at = place(e, night, idx)
        if at is None:
            skipped["not in this night"] += 1
            continue
        o = clean(e, at[0], at[1], w, h)
        c = _cell(o)
        if any(_alike(o, x) for nc in _near_cells(c) for x in cells.get(nc, ())[-CANDIDATES:]):
            skipped["twice in the file"] += 1
            continue
        src[id(o)] = (i, e.get("decision") if e.get("decision") in DECISIONS else None)
        proposed.append(o)
        cells.setdefault(c, []).append(o)
    why = ", ".join("%s: %d" % kv for kv in skipped.items() if kv[1])
    if n and not proposed:
        raise ProposalError("none of the %d objects of this file can be compared with this night (%s)" % (n, why))
    if skipped["not in this night"] > len(proposed):
        raise ProposalError("most objects of this file are not in this night (%s, %d in it): the labels of another "
                            "recording?" % (why, len(proposed)))
    rows, missing = compare(proposed, current)
    for r in rows:   # index: the object of the file (as the team of the catalog decides it); decision: theirs, if any
        r["index"], r["decision"] = src[id(r["entry"])]
    count = {s: sum(1 for r in rows if r["status"] == s) for s in ("new", "changed", "same")}
    about = {k: str(doc.get(k))[:300] for k in ("dataset", "session", "title", "url", "exported_utc", "night", "modified_utc", "proposed_by")
             if doc.get(k) is not None}
    return {"format": doc.get("format"), "about": about, "rows": rows, "missing": missing, "count": count,
            "skipped": {k: v for k, v in skipped.items() if v}}
