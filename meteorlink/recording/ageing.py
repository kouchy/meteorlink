"""Ageing: what is to become of the events of the nights that keep their meteors only, once they are old or the disk is short of room.

    the raw file of an event   ->   a checked video (the encoder of a night does it: encoder.convert)

THIS MODULE ONLY DECIDES, AND WRITES NOTHING: it says which events would be encoded, in which order, and why. What does it
is not written yet; until then the nights that ask for it stay as they are, and what would be done is shown.

A night ages only when it asked for it: the record of its launch (launches.py, written by the night runner) holds

    "ageing": {"quality": one of encode.QUALITIES, "speed": one of encode.speeds(quality), "days": 30 or null, "free_gb": 500 or null,
               "clock": true, "place": {"disk": UUID of its file system, "path": the folder in it}}

and its mode is "meteors". days: an event is encoded once it is that old. free_gb: the oldest events are, as long as the disk
has less than that free. Both may hold. A night of before, one recorded in full, one that is written in videos already, one
whose record cannot be read: never touched. A copy of a night is not that night: what is not where it was recorded (place) is left
alone, so that a backup keeps its raw files. Nor is a folder that is read only, or where anything still works: a driver that lives
or may, a keeper, an encoder (look()).

An event is named after the clock of its night: when that one could not be trusted ("clock" not true), its date says nothing and it
never goes by age; by room, it goes after all the others. Age comes from the clock of today too, and a clock that leaps makes every event old at once: nothing ages by its date unless the clock is
said good, and has gone on at the pace of the machine for an hour (Clock). The room on the disk needs no clock.

Standard library only.
"""

import argparse
import collections
import math
import os
import shutil
import stat
import time

from meteorlink.recording import encode, encoder, events, host, keep, keeper, launches, layout, segz

DAYS = (1.0, 3650.0)          # least, most
FREE_GB = (1.0, 1e5)
DAY = 86400.0
STEADY_S = 3600.0             # the clock must have gone on without a leap for that long
LEAP_S = 120.0                # ... a leap: that far from the pace of the machine
SHOWN = 50                    # events named in summary()

Event = collections.namedtuple("Event", "folder name utc size held rule dated")   # held: the room its raw file takes on the disk (blocks); dated: its date can be trusted
Act = collections.namedtuple("Act", "event why gain")                       # why: "age" or "room"; gain: bytes, estimated


def checked(rule):
    """The rule itself when it is one that can be followed, else None: every value is looked at again wherever it comes from."""
    if not isinstance(rule, dict) or not isinstance(rule.get("quality"), str) or not isinstance(rule.get("speed"), str):
        return None
    q = rule["quality"]
    if q not in encode.QUALITIES or rule["speed"] not in encode.speeds(q) or encoder.first_share(q) >= 1:   # (a video as large as the raw file: no room made)
        return None
    for k, (lo, hi) in (("days", DAYS), ("free_gb", FREE_GB)):
        v = rule.get(k)
        if v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not lo <= v <= hi):
            return None
    if rule.get("days") is None and rule.get("free_gb") is None:
        return None
    return {k: rule.get(k) for k in ("quality", "speed", "days", "free_gb")}


def asked(rec):
    """The rule of the record of a launch, None when its events are not to age."""
    if not isinstance(rec, dict) or rec.get("unreadable") or rec.get("mode") != launches.METEORS or rec.get("codec") is not None:
        return None
    return checked(rec.get("ageing"))


def place(folder):
    """Where a folder is, whatever its disk is mounted on: {"disk": the UUID of its file system, "path": the folder in it}. None when nothing
    names the disk (elsewhere than on Linux, a network disk)."""
    try:
        real = top = os.path.realpath(folder)
        dev = os.stat(real).st_dev
        while not os.path.ismount(top):
            top = os.path.dirname(top)
        names = sorted(os.listdir("/dev/disk/by-uuid"))
    except OSError:
        return None
    for name in names:
        try:
            if os.stat(os.path.join("/dev/disk/by-uuid", name)).st_rdev == dev:
                return {"disk": name, "path": os.path.relpath(real, top)}
        except OSError:   # (a disk just unplugged)
            continue
    return None


def rule_here(rule, folder, clock):
    """The "ageing" of the record of a launch in this folder: the rule of the plan, whether the clock can be trusted, the place."""
    return dict(rule, clock=clock is True, place=place(folder))


def look(folder, boot):
    """(the events of the folder of a camera that may age, raw and whole as far as their names tell; None, or why it is left alone)
    The folder is not asked about when no launch of it has a rule: ([], None)."""
    paths = layout.Paths(folder)
    recs = launches.read(paths.acquisition)
    rules = {r["n"]: asked(r) for r in recs}
    if not any(rules.values()):
        return [], None
    if os.path.islink(paths.events):
        return [], "its events are in another folder"
    closed = host.refusal(paths.events) or host.refusal(os.path.realpath(paths.events))
    if closed:
        return [], closed
    here = place(folder)
    for r in recs:
        said = r["ageing"].get("place") if rules[r["n"]] else here
        if here is None or not said:
            return [], "nothing names its disk" if here is None else "its launch could not tell where it was recorded"
        if said != here:
            return [], "it is not where it was recorded (a copy, or a folder that was moved or renamed)"
    for r in recs:   # (a launch of which nothing can be told may still record here)
        if launches.driver_over(r, boot) is not True:
            return [], "launch %d records, or nothing says that it is over" % r["n"]
    for lock, who in ((keeper.LOCK, "keeper"), (encoder.LOCK, "encoder")):
        if encoder.works(paths.events, lock) is not False:
            return [], "its %s works, or nothing says that it does not" % who
    try:
        names = set(os.listdir(paths.events))
    except FileNotFoundError:
        return [], None
    except OSError as e:
        return [], "its events cannot be listed (%s)" % e
    out = []
    for f in names:
        name, ext = os.path.splitext(f)
        m = events.NAME_RE.fullmatch(name) if ext in (segz.EXT, ".bin") else None
        rule = rules.get(int(m.group(2))) if m else None
        if rule is None or not {name + ".csv", name + ".json"} <= names:
            continue
        utc = keep._utc(m.group(1))
        try:
            st = os.lstat(os.path.join(paths.events, f))
        except OSError:
            continue
        if utc is None or not stat.S_ISREG(st.st_mode):
            continue
        out.append(Event(folder, name, utc, st.st_size, max(st.st_size, getattr(st, "st_blocks", 0) * 512), rule,
                         next(r for r in recs if r["n"] == int(m.group(2)))["ageing"].get("clock") is True))
    return sorted(out, key=lambda e: (e.utc, e.name)), None


class Clock:
    """Whether the dates can be trusted to say how old an event is: good(synced) gives None, or why not. Asked now and then; the
    clock must have been good, and have kept the pace of the machine, for STEADY_S."""

    def __init__(self):
        self.since = None   # (monotonic, wall clock) when it began to be good
        self.last = None

    def good(self, synced, now=None, mono=None):
        now, mono = time.time() if now is None else now, time.monotonic() if mono is None else mono
        if synced is not True:
            self.since = None
            return "the clock is not synchronized" if synced is False else "nothing says whether the clock is right"
        if self.since is None or mono < self.since[0] or abs((now - self.since[1]) - (mono - self.since[0])) > LEAP_S:
            self.since = (mono, now)
        left = STEADY_S - (mono - self.since[0])
        return None if left <= 0 else "the clock has to go on without a leap for %d min more" % math.ceil(left / 60)


def decide(evs, free, now, clock=None):
    """What would be done of these events, in order: [Act]. The oldest first, whatever their night. free: {folder: (the disk
    that holds it, its free bytes)}; clock: None, or why the dates cannot be trusted (nothing is then old)."""
    room, out = {}, []
    evs = sorted(evs, key=lambda e: (not e.dated, e.utc, e.name, e.folder))
    gain = lambda e: max(0, e.held - int(e.size * encoder.first_share(e.rule["quality"])))

    def do(e, why):
        out.append(Act(e, why, gain(e)))
        if e.folder in free:
            d, f = free[e.folder]
            room[d] = room.get(d, f) + gain(e)
    old = lambda e: clock is None and e.dated and e.rule["days"] is not None and now - e.utc >= e.rule["days"] * DAY
    for e in evs:
        if old(e):
            do(e, "age")
    for e in evs:   # (what the old ones give is counted first)
        if old(e) or e.rule["free_gb"] is None or e.folder not in free:
            continue
        d, f = free[e.folder]
        if room.get(d, f) < e.rule["free_gb"] * 1e9:
            do(e, "room")
    return out


def free_of(folders):
    """{folder: (its disk, the free bytes of it)}, without those whose disk does not answer."""
    out = {}
    for d in folders:
        try:
            out[d] = (os.stat(d).st_dev, shutil.disk_usage(d).free)
        except OSError:
            pass
    return out


def _dirs(folder):
    try:
        with os.scandir(folder) as it:
            return [x.name for x in it if not x.name.startswith(".") and x.is_dir()]
    except OSError:
        return []


def recordings(roots):
    """The folders of cameras under the folders of the nights, each once."""
    out = {}
    for root in roots:
        try:
            tops = sorted(os.listdir(root))
        except OSError:
            continue
        for top in tops:
            p = os.path.join(root, top)
            if top.startswith(".") or not os.path.isdir(p):
                continue
            inside = [p] if layout.is_night3(p) or layout.is_layout2(p) else [os.path.join(p, x) for x in sorted(_dirs(p))]   # (a custom folder: tests/first)
            for d in (d for x in inside for d in layout.recordings_of(x)):
                out.setdefault(os.path.realpath(d), d)
    return list(out.values())


def survey(folders, boot, now=None, clock=None, stop=None):
    """One look at these folders: {"t", "clock", "folders" (with a rule, looked at), "raw" (their events still raw), "todo" (Acts),
    "left" ([(folder, why)]), "took_s"}. Nothing is written. None when stop() said so meanwhile."""
    t0, now = time.monotonic(), time.time() if now is None else now
    evs, left, seen = [], [], 0
    for d in folders:
        if stop and stop():
            return None
        try:
            got, why = look(d, boot)
        except (OSError, ValueError) as e:
            got, why = [], "it cannot be read (%s)" % e
        if why:
            left.append((d, why))
        seen += bool(got)
        evs += got
    return {"t": now, "clock": clock, "folders": seen, "raw": len(evs), "raw_bytes": sum(e.held for e in evs),
            "todo": decide(evs, free_of({e.folder for e in evs}), now, clock), "left": left, "took_s": round(time.monotonic() - t0, 2)}


def summary(s):
    """A survey in plain values, for a page or a file: counts, and the first SHOWN events."""
    todo = s["todo"]
    return dict({k: s[k] for k in ("t", "clock", "folders", "raw", "raw_bytes", "took_s")}, witness=True,
                todo={"events": len(todo), "age": sum(1 for a in todo if a.why == "age"), "room": sum(1 for a in todo if a.why == "room"),
                      "bytes": sum(a.event.held for a in todo), "gain": sum(a.gain for a in todo)},
                first=[{"folder": a.event.folder, "event": a.event.name, "why": a.why, "days": round((s["t"] - a.event.utc) / DAY, 1),
                        "bytes": a.event.held, "gain": a.gain, "quality": a.event.rule["quality"]} for a in todo[:SHOWN]],
                left=[{"folder": d, "why": w} for d, w in s["left"][:SHOWN]], left_count=len(s["left"]))


def boot_id():
    try:
        with open("/proc/sys/kernel/random/boot_id") as f:
            return f.read().strip()
    except OSError:
        return None


def main(argv=None, roots=()):
    """The program (tools/ageing.py): says what would be done now, and does nothing of it."""
    ap = argparse.ArgumentParser(description="What the ageing of the nights would do now: which events would be encoded, in which order, and why. "
                                             "Nothing is written nor removed.")
    ap.add_argument("folder", nargs="*", help="folders of cameras or nights (default: every night of the folders of the nights)")
    ap.add_argument("--in-days", type=float, default=0.0, metavar="N", help="as if it were that many days later")
    a = ap.parse_args(argv)
    if not 0 <= a.in_days < 1e5:
        ap.error("--in-days: 0 or more")
    folders = [d for x in a.folder for d in layout.recordings_of(os.path.abspath(x))] if a.folder else recordings(roots)
    s = survey(folders, boot_id(), time.time() + a.in_days * DAY)
    for d, why in s["left"]:
        print("left alone   %s: %s" % (layout.label(d), why))
    for x in s["todo"]:
        e = x.event
        print("%-5s %6.1f days  %8.1f MB -> about %.1f MB (%s)  %s  %s" % (x.why, (s["t"] - e.utc) / DAY, e.held / 1e6, (e.held - x.gain) / 1e6, e.rule["quality"], layout.label(e.folder), e.name))
    print("%d folder(s) looked at, %d with events that may age: %d raw event(s), %.2f GB; %d would be encoded, about %.2f GB saved. Nothing was done."
          % (len(folders), s["folders"], s["raw"], s["raw_bytes"] / 1e9, len(s["todo"]), sum(x.gain for x in s["todo"]) / 1e9))
    return 0
