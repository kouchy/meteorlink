"""Proposals of labels by the visitors of the catalog: the only thing the public writes (docs/catalog.md).

A visitor makes their own labels in the viewer (kept in their browser, static/catalog/layer.js) and proposes them to
the team, under a name or pseudonym they choose. A proposal waits in a queue of the catalog folder (proposals/), seen
by the admins only: nothing of it is shown on the site. An admin looks at the differences with the published ground
truth (the comparison of MeteorLink Campaign, review/proposal.py), downloads the file, and accepts it where the ground
truth is written (Proposal... of the Replay of MeteorLink Campaign: the catalog never writes the data; a new object
accepted there keeps the name of who proposed it in its note), then marks it accepted or refused here, or removes it.

What is kept is checked and small: the dataset and the session (ids of the index), a name of NAME_MAX characters, and
at most ENTRIES_MAX objects, each a class of the list, its first and last frames (in the session), its two points,
the times of its frames and a note of NOTE_MAX characters; nothing else of the file. The queue is bounded (QUEUE_MAX
waiting, PER_NAME of one name); the address of the visitor is not kept, only a keyed hash of it (to see that several
proposals come from one place). The limits per address are kept by the site (web.py, PROPOSAL_LIMIT).
"""

import hashlib
import hmac
import math
import os
import re
import secrets
import time

from meteorlink.catalog import admin
from meteorlink.review import groundtruth
from meteorlink.review import proposal as compare

PID_RE = re.compile(r"p\d{8}T\d{6}Z-[0-9a-f]{8}")
QUEUE_MAX = 300         # proposals waiting at most, all visitors together
PER_NAME = 20           # waiting at most under one name
ENTRIES_MAX = 500       # objects in one proposal (a night has a few hundred labels at most)
NAME_MAX = 40
NOTE_MAX = 300
BODY_MAX = 256 * 1024   # bytes of the request that sends one (web.py)
FILE_MAX = 200 * 1024   # bytes of one proposal as kept (read back with admin.read_request)
STATES = ("waiting", "accepted", "refused")


def _dir(folder):
    return os.path.join(folder, "proposals")


def _lock(folder):
    """The queue is changed by the site only: one change at a time, between its threads and two sites on one folder."""
    d = _dir(folder)
    if not os.path.isdir(d):
        os.makedirs(d, exist_ok=True)
    return admin.locked(os.path.join(d, ".lock"))


def _secret(folder):
    """A key of this catalog folder, made once, for the hash of the addresses (never the addresses themselves)."""
    path = os.path.join(_dir(folder), ".key")
    try:
        with open(path, "rb") as f:
            k = f.read(64)
        if len(k) >= 32:
            return k
    except OSError:
        pass
    k = secrets.token_bytes(32)
    admin.write_bytes(_dir(folder), ".key", k, 0o600)
    return k


def clean_name(v):
    v = v.strip() if isinstance(v, str) else ""
    v = " ".join(v.split())   # one line, one space between words
    if not 1 <= len(v) <= NAME_MAX or any(ord(c) < 32 or 0x7f <= ord(c) < 0xa0 for c in v):
        raise ValueError("a name or pseudonym of 1 to %d characters, one line" % NAME_MAX)
    return v


def _num(v, lo, hi):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        return None
    return round(min(hi, max(lo, float(v))), 1)


def clean_entry(e, frames, w, h):
    """One object of a proposal as kept, None when it is not one (left out, counted)."""
    if not isinstance(e, dict) or e.get("class") not in groundtruth.CLASSES:
        return None
    gb, ge = e.get("gbeg"), e.get("gend")
    if any(isinstance(g, bool) or not isinstance(g, int) for g in (gb, ge)) or not 0 <= gb <= ge < frames:
        return None
    o = {"class": e["class"], "gbeg": gb, "gend": ge}
    for k, lim in (("xbeg", w), ("ybeg", h), ("xend", w), ("yend", h)):
        o[k] = _num(e.get(k), 0, lim)
    for k in ("utc_beg", "utc_end"):
        u = e.get(k)
        o[k] = round(float(u), 3) if isinstance(u, (int, float)) and not isinstance(u, bool) and math.isfinite(u) and 0 < u < 1e10 else None
    note = e.get("note") if isinstance(e.get("note"), str) else ""
    o["note"] = " ".join(note.split())[:NOTE_MAX]
    if isinstance(e.get("id"), str) and re.fullmatch(r"[\w.-]{1,40}", e["id"]):
        o["id"] = e["id"]   # its id in the browser: the same object proposed again is known
    return o


def entries_of(file, frames, w, h):
    """(objects kept, objects left out) of the file of labels a visitor sends (layer.toFile)."""
    if not isinstance(file, dict) or file.get("format") != compare.CATALOG_FORMAT:
        raise ValueError("not a file of labels of MeteorLink Catalog")
    ents = file.get("entries")
    if not isinstance(ents, list) or not ents:
        raise ValueError("no label to propose")
    if len(ents) > ENTRIES_MAX:
        raise ValueError("%d labels: %d at most in one proposal" % (len(ents), ENTRIES_MAX))
    kept = [o for o in (clean_entry(e, frames, w, h) for e in ents) if o]
    if not kept:
        raise ValueError("none of these labels can be read for this session")
    return kept, len(ents) - len(kept)


def read(folder, pid):
    if not PID_RE.fullmatch(pid if isinstance(pid, str) else ""):
        return None
    r = admin.read_request(os.path.join(_dir(folder), pid + ".json"), FILE_MAX)
    return r if r and r.get("id") == pid else None


def listing(folder, entries=False):
    """The proposals of the queue, newest first; without their objects unless entries."""
    out = []
    try:
        names = sorted(os.listdir(_dir(folder)), reverse=True)
    except OSError:
        return out
    for n in names:
        if n.endswith(".json") and PID_RE.fullmatch(n[:-5]):
            r = read(folder, n[:-5])
            if r is not None:
                out.append(r if entries else {k: v for k, v in r.items() if k != "entries"})
    return out


def submit(folder, d, s, file, name, address):
    """Put the proposal of a visitor in the queue: d, s: the dataset and the session (of the index, with frames,
    width, height); file: the parsed file of labels; name: as they typed it. ValueError: what is refused, said."""
    name = clean_name(name)
    kept, left = entries_of(file, s["frames"], s["width"], s["height"])
    with _lock(folder):
        waiting = [r for r in listing(folder) if r.get("state") == "waiting"]
        if len(waiting) >= QUEUE_MAX:
            raise ValueError("the queue of proposals is full: try again in a few days")
        if sum(str(r.get("name", "")).casefold() == name.casefold() for r in waiting) >= PER_NAME:
            raise ValueError("%d proposals of this name wait already: wait until the team has looked at them" % PER_NAME)
        pid = "p%s-%s" % (time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()), secrets.token_hex(4))
        if os.path.exists(os.path.join(_dir(folder), pid + ".json")):
            raise ValueError("try again")
        place = hmac.new(_secret(folder), str(address).encode(), hashlib.sha256).hexdigest()[:12]
        r = {"id": pid, "utc": admin._now(), "dataset": d["id"], "session": s["id"], "name": name, "place": place,
             "count": len(kept), "left_out": left, "state": "waiting", "entries": kept}
        admin.write_json(_dir(folder), pid + ".json", r, indent=None)
    admin.audit(folder, "visitor", "proposal.add", proposal=pid, dataset=d["id"], session=s["id"], name=name, count=len(kept), place=place)
    return {k: v for k, v in r.items() if k not in ("entries", "place")}


def set_state(folder, pid, state, who):
    if state not in STATES:
        raise ValueError("state: one of %s" % ", ".join(STATES))
    with _lock(folder):
        r = read(folder, pid)
        if r is None:
            raise KeyError("no such proposal")
        before = r.get("state")
        r.update(state=state, decided_utc=admin._now(), decided_by=who)
        admin.write_json(_dir(folder), pid + ".json", r, indent=None)
    admin.audit(folder, who, "proposal.state", proposal=pid, before=before, after=state)
    return {k: v for k, v in r.items() if k != "entries"}


def remove(folder, pids, who):
    """Remove proposals from the queue (their file goes: a proposal is not kept once dealt with)."""
    if not isinstance(pids, list) or not pids or len(pids) > QUEUE_MAX * 2:
        raise ValueError("ids: a list of proposals")
    gone = []
    with _lock(folder):
        for pid in pids:
            if read(folder, pid) is None:
                continue
            os.remove(os.path.join(_dir(folder), pid + ".json"))
            gone.append(pid)
    if gone:
        admin.audit(folder, who, "proposal.remove", proposals=gone)
    return gone


def as_file(r, title=None, url=None):
    """The proposal as a file of labels of MeteorLink Catalog: what Proposal... of MeteorLink Campaign reads."""
    return {"format": compare.CATALOG_FORMAT, "version": 1, "dataset": r["dataset"], "session": r["session"],
            "title": title, "url": url, "proposed_by": r.get("name"), "proposed_utc": r.get("utc"), "proposal": r["id"],
            "note": "labels proposed by a visitor of MeteorLink Catalog, not the published ground truth. gbeg and gend: "
                    "frames of the session (0 = its first frame); utc_beg and utc_end: their times",
            "entries": r.get("entries", [])}   # as proposed: Campaign names who proposed a new object when it accepts it
