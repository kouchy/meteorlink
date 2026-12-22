"""Proposals of labels by the visitors of the catalog: the only thing the public writes (docs/dev/catalog-internals.md).

A visitor makes their own labels in the viewer (kept in their browser, static/catalog/layer.js) and proposes them to
the team, under a name or pseudonym they choose. A proposal waits in a queue of the catalog folder (proposals/), seen
by the team only (validators and admins): nothing of it is shown on the site. The team looks at the differences
with the published ground truth (the comparison of MeteorLink Campaign, recording/proposal.py), downloads the file, and
accepts it where the ground truth is written (Proposal... of the Viewer of MeteorLink Campaign: the catalog never
writes the data; a new object accepted there keeps the name of who proposed it in its note), then marks it accepted
or refused here, or removes it.

What is kept is checked and small: the dataset and the session (ids of the index), a name of NAME_MAX characters, and
at most ENTRIES_MAX objects, each a class of the list, its first and last frames (in the session), its two points,
the times of its frames and a note of NOTE_MAX characters; nothing else of the file. The queue is bounded (QUEUE_MAX
waiting, FILES_MAX files decided ones included, PER_NAME of one name, PER_PLACE of one place); the address of the
visitor is not kept, only a keyed hash of what place_of makes of it (an IPv6 address counts by its /56). The limits per
address and day are the settings of the catalog (settings.py, counted by quota.py); a proposal whose objects are not
those of a real night (too many per minute, or in a burst) is refused (plausible). A visitor may give an e-mail address
to be thanked and a comment: both are seen by the team only, never published, never in the file for the ground truth
nor in the audit log, and go with the proposal. Names and notes are NFKC, without control, invisible or
direction characters; the folder is 0750, its files 0640. A file the queue cannot read is listed "unreadable": it
counts as waiting, and an admin can only remove it.
"""

import hashlib
import hmac
import ipaddress
import json
import math
import os
import re
import secrets
import threading
import time
import unicodedata

from meteorlink.catalog import admin
from meteorlink.recording import groundtruth
from meteorlink.recording import proposal as compare

PID_RE = re.compile(r"p\d{8}T\d{6}Z-[0-9a-f]{8}")
QUEUE_MAX = 300         # proposals waiting at most, all visitors together
FILES_MAX = 600         # proposals kept at most, decided ones included (an admin removes them): the disk stays small
PER_NAME = 20           # waiting at most under one name
PER_PLACE = 20          # waiting at most from one place (the keyed hash of the address, a /56 for IPv6: place_of)
ENTRIES_MAX = 10000     # objects in one proposal (a night has a few hundred meteors, planes, satellites; its stars may be thousands)
NAME_MAX = 40
NOTE_MAX = 300
BODY_MAX = 6 * 2 ** 20  # bytes of the request that sends one (web.py): ENTRIES_MAX objects as the page writes them
FILE_MAX = 4 * 2 ** 20  # bytes of one proposal as kept (UTF-8, compact): a larger one is refused, never written
FILE_ROOM = 1024        # what an admin's decision adds to it: a new proposal leaves that much room under FILE_MAX
STATES = ("waiting", "accepted", "refused")


def _dir(folder):
    return os.path.join(folder, "proposals")


def _lock(folder):
    """The queue is changed by the site only: one change at a time, between its threads and two sites on one folder.
    The folder is not for the other accounts of the machine (names and notes of visitors): 0750, its files 0640."""
    d = _dir(folder)
    if not os.path.isdir(d):
        os.makedirs(d, mode=0o750, exist_ok=True)
    try:
        if os.stat(d).st_mode & 0o007:   # a folder made before (or by hand) open to the others: closed
            os.chmod(d, 0o750)
    except OSError:
        pass
    return admin.locked(os.path.join(d, ".lock"))


def _files(folder):
    """The ids of every proposal file of the queue, readable or not, newest first."""
    try:
        return sorted((n[:-5] for n in os.listdir(_dir(folder)) if n.endswith(".json") and PID_RE.fullmatch(n[:-5])), reverse=True)
    except OSError:
        return []


def secret(folder):
    """The key of the hashes of the addresses (the counts of quota.py use it too)."""
    return _secret(folder)


def _secret(folder):
    """A key of this catalog folder, made once, for the hash of the addresses (never the addresses themselves)."""
    path = os.path.join(_dir(folder), ".key")
    try:
        with open(path, "rb") as f:
            k = f.read(64)
        if len(k) >= 32:
            return k
    except FileNotFoundError:
        pass   # any other error is said (a key made again would change every place)
    k = secrets.token_bytes(32)
    os.makedirs(_dir(folder), mode=0o750, exist_ok=True)
    try:   # made once: when two requests make it at the same time, the second reads the first's
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except FileExistsError:
        for _ in range(50):
            with open(path, "rb") as f:
                got = f.read(64)
            if len(got) >= 32:
                return got
            time.sleep(0.02)
        raise OSError("%s: an empty key" % path)
    with os.fdopen(fd, "wb") as f:
        f.write(k)
    return k


BAD_CATEGORIES = {"Cc", "Cf", "Co", "Cs", "Cn", "Zl", "Zp"}   # controls, invisible and direction marks, unassigned
JOINERS = "\u200c\u200d"   # ZWNJ (Persian, Indic scripts) and ZWJ (emoji sequences): kept between two letters or signs
DROPPED = "\u00ad"          # the soft hyphen: taken out


def _keep(v, i):
    c = v[i]
    if c in JOINERS:
        return 0 < i < len(v) - 1 and not v[i - 1].isspace() and not v[i + 1].isspace() \
            and unicodedata.category(v[i - 1]) not in BAD_CATEGORIES and unicodedata.category(v[i + 1]) not in BAD_CATEGORIES
    return unicodedata.category(c) not in BAD_CATEGORIES


def _text(v):
    """A line of text as kept: NFKC, without control, format (bidi, zero width) or unassigned characters, one space
    between words (the joiners of JOINERS stay between two signs)."""
    v = unicodedata.normalize("NFKC", v if isinstance(v, str) else "")
    v = "".join(c for c in v if c not in DROPPED)
    return " ".join("".join(c if _keep(v, i) else " " for i, c in enumerate(v)).split())


def clean_name(v):
    raw = "".join(c for c in (v if isinstance(v, str) else "") if c not in DROPPED)
    if any(not _keep(raw, i) and c not in " \t" for i, c in enumerate(raw)):
        raise ValueError("a name or pseudonym without control or invisible characters")
    v = _text(raw)
    if not 1 <= len(v) <= NAME_MAX or not any(c.isalnum() for c in v):
        raise ValueError("a name or pseudonym of 1 to %d characters, one line, with a letter or a digit" % NAME_MAX)
    if not re.fullmatch(r"(?:[^()]|\([^()]*\))*", v):   # written as "(proposed by NAME)": its parentheses close, one level
        raise ValueError("parentheses in a name must close, one level only: e.g. Jane D. (FR)")
    return v


EMAIL_MAX = 254
EMAIL_RE = re.compile(r"[A-Za-z0-9._+'-]{1,64}@[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*\.[A-Za-z]{2,24}")
COMMENT_MAX = 1000
COMMENT_LINES = 20


def clean_email(v):
    """The address a visitor may give to be thanked (never published, never in a file for the ground truth): None
    when none is given, ValueError when it does not look like one."""
    v = (v if isinstance(v, str) else "").strip()
    if not v:
        return None
    if len(v) > EMAIL_MAX or not EMAIL_RE.fullmatch(v):
        raise ValueError("this e-mail address does not look like one (or leave it empty)")
    return v


def clean_comment(v):
    """What the visitor says of what they added or changed, and why: lines of text cleaned like a name (at most
    COMMENT_LINES, COMMENT_MAX characters)."""
    lines = [_text(x) for x in (v if isinstance(v, str) else "").replace("\r\n", "\n").split("\n")]
    out = "\n".join(x for x in lines if x)[:COMMENT_MAX]
    if out.count("\n") >= COMMENT_LINES:
        out = "\n".join(out.split("\n")[:COMMENT_LINES])
    return out.rstrip()


def plausible(kept, s, limits):
    """ValueError when the objects of a proposal are not those of a real night: more than max_per_minute on average
    over the session, or more than max_in_10s starting within 10 seconds (a fake proposal, to fill the disk or the
    work of the team). The stars are not counted: they are there all night, as many as the sky holds (max_objects
    bounds them). limits: the settings of the catalog (settings.py)."""
    fps = s.get("fps") or 25.0
    minutes = s["frames"] / fps / 60.0
    events = [o for o in kept if o.get("class") != "star"]
    most = max(limits["max_in_10s"], math.ceil(limits["max_per_minute"] * minutes))
    if len(events) > most:
        raise ValueError("%d objects other than stars in %.0f minutes of recording: more than this site takes (%d at most here). "
                         "A real night has far fewer" % (len(events), minutes, most))
    starts = sorted(o["gbeg"] / fps for o in events)
    n, j = limits["max_in_10s"], 0
    for i, t in enumerate(starts):
        while starts[j] < t - 10.0:
            j += 1
        if i - j + 1 > n:
            raise ValueError("more than %d objects start within 10 seconds (at %.0f s of the session): not a real shower" % (n, t))


def _num(v, lo, hi):
    try:
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            return None
    except OverflowError:   # an integer too large for a float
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
    for k in ("utc_beg", "utc_end"):   # to the millisecond, as the viewer gives them
        u = e.get(k)
        o[k] = round(float(u), 3) if _num(u, 0, 1e10) is not None and 0 < round(float(u), 3) < 1e10 else None
    if o["utc_beg"] is None:   # an object is placed on the night by its time (recording/proposal.py): without it, left out
        return None
    o["note"] = _text(e.get("note"))[:NOTE_MAX].rstrip()   # cut on a space: none left at its end (Campaign adds the credit)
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


def place_of(address):
    """What the limits count of an address: the address for IPv4; for IPv6 its /56 (what a provider gives one home,
    often more), or the IPv4 address within it (mapped, 6to4, Teredo: one IPv4 user would have many /64)."""
    try:
        ip = ipaddress.ip_address(str(address).split("%")[0])
    except ValueError:
        return str(address)
    if ip.version == 6:
        v4 = ip.ipv4_mapped or ip.sixtofour or (ip.teredo[1] if ip.teredo else None)
        if v4:
            return str(v4)
        return str(ipaddress.ip_network("%s/56" % ip, strict=False))
    return str(ip)


def read(folder, pid):
    if not PID_RE.fullmatch(pid if isinstance(pid, str) else ""):
        return None
    r = admin.read_request(os.path.join(_dir(folder), pid + ".json"), FILE_MAX)
    return r if r and r.get("id") == pid else None


def queue_full(every, limits):
    """Why no proposal can be kept now (every: listing()), None when one can."""
    waiting = sum(r.get("state") in ("waiting", "unreadable") for r in every)
    if waiting >= min(QUEUE_MAX, limits["waiting_max"]):
        return "the team has %d proposals to look at already, the most this site keeps waiting" % waiting
    if len(every) >= FILES_MAX:
        return "the queue holds %d proposals, the most this site keeps (decided ones included, until an admin removes them)" % len(every)
    return None


_SUMMARY = {}                     # (folder, id) -> ((mtime_ns, size, inode), the proposal without its objects)
_SUMMARY_LOCK = threading.Lock()  # one reading of the queue at a time: the others then find it in _SUMMARY


def listing(folder, entries=False):
    """The proposals of the queue, newest first; without their objects unless entries. A file that cannot be read is
    listed too ({id, state: "unreadable"}): it counts in the limits and an admin can remove it. Without entries, a
    file read once is not read again while it does not change (a queue of large proposals stays cheap to list)."""
    out = []
    if entries:
        for pid in _files(folder):
            r = read(folder, pid)
            out.append({"id": pid, "state": "unreadable"} if r is None else r)
        return out
    with _SUMMARY_LOCK:
        seen = set()
        for pid in _files(folder):
            seen.add((folder, pid))
            try:
                st = os.stat(os.path.join(_dir(folder), pid + ".json"), follow_symlinks=False)
                sig = (st.st_mtime_ns, st.st_size, st.st_ino)
            except OSError:
                sig = None
            got = _SUMMARY.get((folder, pid))
            if sig is None or got is None or got[0] != sig:
                r = read(folder, pid)
                got = (sig, {"id": pid, "state": "unreadable"} if r is None else {k: v for k, v in r.items() if k != "entries"})
                if sig is not None:
                    _SUMMARY[(folder, pid)] = got
            out.append(dict(got[1]))
        for k in [k for k in _SUMMARY if k[0] == folder and k not in seen]:   # removed from the queue
            del _SUMMARY[k]
    return out


def _write(folder, r, most=None):
    """One proposal written at once, UTF-8 and compact (refused beyond most: never a file the queue cannot read; a new
    one leaves FILE_ROOM for the decision of an admin)."""
    most = FILE_MAX - FILE_ROOM if most is None else most
    data = json.dumps(r, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(data) > most:
        if most < FILE_MAX:
            raise ValueError("this proposal is too large (%d kB): send fewer labels, or shorter notes" % (len(data) // 1024))
        raise ValueError("this proposal cannot be marked: its file would be larger than the queue reads (remove it)")
    admin.write_bytes(_dir(folder), r["id"] + ".json", data, 0o640)


LIMITS = {"max_objects": ENTRIES_MAX, "max_per_minute": 6.0, "max_in_10s": 12, "waiting_max": QUEUE_MAX}   # without settings


def submit(folder, d, s, file, name, address, email=None, comment=None, limits=None, login=None):
    """Put the proposal of a visitor in the queue: d, s: the dataset and the session (of the index, with frames,
    width, height); file: the parsed file of labels; name: as they typed it; email: to thank them (optional, seen by
    the team only); comment: what they added or changed and why; limits: the settings of the catalog (LIMITS); login:
    the account that sends it (its proposals are counted by name, not by place). ValueError: what is refused, said."""
    L = dict(LIMITS, **(limits or {}))
    name = clean_name(name)
    email, comment = clean_email(email), clean_comment(comment)
    kept, left = entries_of(file, s["frames"], s["width"], s["height"])
    if len(kept) > min(ENTRIES_MAX, L["max_objects"]):
        raise ValueError("%d labels: %d at most in one proposal on this site" % (len(kept), min(ENTRIES_MAX, L["max_objects"])))
    plausible(kept, s, L)
    with _lock(folder):
        every = listing(folder)
        waiting = [r for r in every if r.get("state") in ("waiting", "unreadable")]
        full = queue_full(every, L)
        if full:
            raise ValueError(full + ": nothing was sent. Your labels stay in this browser (Export saves them to a file): "
                             "propose them again in a few days")
        # an account by its login; a visitor by the name, among the visitors (a visitor cannot take the place of an account)
        same = (lambda r: r.get("login") == login) if login else (lambda r: not r.get("login") and str(r.get("name", "")).casefold() == name.casefold())
        if sum(same(r) for r in waiting) >= PER_NAME:
            raise ValueError("%d proposals of this name wait already: wait until the team has looked at them" % PER_NAME)
        place = hmac.new(_secret(folder), place_of(address).encode(), hashlib.sha256).hexdigest()[:12]
        if not login and sum(r.get("place") == place for r in waiting) >= PER_PLACE:
            raise ValueError("%d proposals from this place wait already: wait until the team has looked at them" % PER_PLACE)
        pid = "p%s-%s" % (time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()), secrets.token_hex(4))
        if os.path.lexists(os.path.join(_dir(folder), pid + ".json")):
            raise ValueError("try again")
        r = {"id": pid, "utc": admin._now(), "dataset": d["id"], "session": s["id"], "name": name, "place": place,
             "count": len(kept), "left_out": left, "state": "waiting", "entries": kept}
        if login:
            r["login"] = login
        if email:
            r["email"] = email
        if comment:
            r["comment"] = comment
        _write(folder, r)
    # never the e-mail address in the audit log: it is for the team, in the proposal only, and goes with it
    admin.audit(folder, login or "visitor", "proposal.add", proposal=pid, dataset=d["id"], session=s["id"], name=name, count=len(kept), place=place)
    return {k: v for k, v in r.items() if k not in ("entries", "place", "email")}


def set_state(folder, pid, state, who):
    if state not in STATES:
        raise ValueError("state: one of %s" % ", ".join(STATES))
    with _lock(folder):
        r = read(folder, pid)
        if r is None:
            raise KeyError("no such proposal")
        before = r.get("state")
        r.update(state=state, decided_utc=admin._now(), decided_by=str(who)[:80])
        # the whole proposal: every object accepted (accept all), refused (refuse all), or to decide again
        r["decisions"] = {} if state == "waiting" else {str(i): state for i in range(len(r.get("entries") or []))}
        _write(folder, r, most=FILE_MAX)
    admin.audit(folder, who, "proposal.state", proposal=pid, before=before, after=state)
    return {k: v for k, v in r.items() if k != "entries"}


def decide(folder, pid, decisions, who, skip=()):
    """The team decides objects of a proposal one by one, as a merge: decisions {index of the object in the proposal:
    "accepted" | "refused" | None (to decide again)}; skip: the objects it need not decide (the same as published).
    The proposal is then accepted when every other object is decided and one at least accepted, refused when all are
    refused, waiting while one is left. Its file for Campaign carries the decisions (as_file)."""
    if not isinstance(decisions, dict) or not decisions or len(decisions) > ENTRIES_MAX:
        raise ValueError("decisions: {index of an object: accepted | refused | null}")
    with _lock(folder):
        r = read(folder, pid)
        if r is None:
            raise KeyError("no such proposal")
        n = len(r.get("entries") or [])
        got = dict(r.get("decisions") or {})
        for k, v in decisions.items():
            if not (isinstance(k, str) and k.isdigit() and int(k) < n) or v not in (None,) + compare.DECISIONS:
                raise ValueError("decisions: {index of an object (0 to %d): accepted | refused | null}" % (n - 1))
            if v is None:
                got.pop(str(int(k)), None)
            else:
                got[str(int(k))] = v
        rest = set(range(n)) - {int(k) for k in got} - {i for i in skip if isinstance(i, int) and not isinstance(i, bool)}
        before = r.get("state")
        state = "waiting" if rest else "accepted" if "accepted" in got.values() else "refused" if got else before
        r["decisions"] = got
        r["state"] = state
        if state != "waiting":
            r.update(decided_utc=admin._now(), decided_by=str(who)[:80])
        _write(folder, r, most=FILE_MAX)
    admin.audit(folder, who, "proposal.decide", proposal=pid, objects=len(decisions), before=before, after=state,
                accepted=sum(v == "accepted" for v in got.values()), refused=sum(v == "refused" for v in got.values()))
    return {k: v for k, v in r.items() if k != "entries"}


def remove(folder, pids, who):
    """Remove proposals from the queue (their file goes: a proposal is not kept once dealt with)."""
    if not isinstance(pids, list) or not pids or len(pids) > QUEUE_MAX * 2:
        raise ValueError("ids: a list of proposals")
    gone = []
    try:
        with _lock(folder):
            there = set(_files(folder))   # readable or not: an admin can always take a file out
            for pid in dict.fromkeys(p for p in pids if isinstance(p, str)):   # once each; anything else is no id
                if pid not in there:
                    continue
                try:
                    os.remove(os.path.join(_dir(folder), pid + ".json"))
                except FileNotFoundError:
                    pass   # gone meanwhile (by hand): nothing to say
                there.discard(pid)
                gone.append(pid)
    finally:   # what went is written in the journal, even when a later file could not be removed
        if gone:
            admin.audit(folder, who, "proposal.remove", proposals=gone)
    return gone


def as_file(r, title=None, url=None):
    """The proposal as a file of labels of MeteorLink Catalog: what Proposal... of MeteorLink Campaign reads."""
    return {"format": compare.CATALOG_FORMAT, "version": 1, "dataset": r["dataset"], "session": r["session"],
            "title": title, "url": url, "proposed_by": r.get("name"), "proposed_utc": r.get("utc"), "proposal": r["id"],
            "note": "labels proposed by a visitor of MeteorLink Catalog, not the published ground truth. gbeg and gend: "
                    "frames of the session (0 = its first frame); utc_beg and utc_end: their times",
            # as proposed (Campaign names who proposed a new object when it accepts it), with what the team decided here
            "entries": [dict(e, decision=(r.get("decisions") or {}).get(str(i))) if (r.get("decisions") or {}).get(str(i)) else e
                        for i, e in enumerate(r.get("entries", []))]}
