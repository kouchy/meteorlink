"""Ageing: what becomes of the events of the nights that keep their meteors only, once they are old or the disk is short of room.

    the raw file of an event   ->   a checked video (the encoder of a night does it: encoder.convert)

survey() decides, and writes nothing: which events are to be encoded, in which order, and why. work() does it, one event at a
time, as the encoder of a night does: THE RAW FILE IS REMOVED LAST, once its video was compared with it, written to the disk and read
again (encoder.py). Everything the decision rests on is looked at again just before each event, with the lock of the encoder of that
folder held. A stop at any moment leaves an event that reads back; the next turn goes on from there. What was done is in
events/encoder.jsonl, as for a night that asked for videos from the start. An event that could not be encoded is tried
again the next day, encoder.TRIES days in all, then left as it is. An event whose video would not be much smaller than its raw file
(encoder.LEAST) keeps its raw file, for good: no room would be made.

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
import json
import math
import os
import shutil
import signal
import stat
import sys
import threading
import time

from meteorlink.recording import encode, encoder, events, host, keep, keeper, launches, layout, segz

DAYS = (1.0, 3650.0)          # least, most
FREE_GB = (1.0, 1e5)
TRIAL_DAY = "METEORLINK_AGEING_DAY_S"   # a trial only: how long a day of the rules lasts, in seconds (docs/dev/testing.md)


def trial_day(env=None):
    """The length of a day asked for a trial (TRIAL_DAY in the environment), None when there is none or when it is no number
    from a minute to less than a day: the ageing then counts real days. The clock of the machine is not concerned."""
    try:
        s = float((os.environ if env is None else env).get(TRIAL_DAY))
    except (TypeError, ValueError):
        return None
    return s if 60.0 <= s < 86400.0 else None


DAY = trial_day() or 86400.0   # (read once: Campaign and the program it starts have the same environment)
STEADY_S = 3600.0             # the clock must have gone on without a leap for that long
LEAP_S = 120.0                # ... a leap: that far from the pace of the machine
ROW = 3                       # events that fail one after the other end a turn
SHOWN = 50                    # events named in summary(), and folders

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


def put_off(ev, now):
    """The events that are not to be tried now, as the journal of this folder says: those that failed within the last day, and those that
    did on encoder.TRIES days or more, or whose video makes no room (one bad hour of the disk or of ffmpeg gives up nothing). OSError when it cannot be read."""
    days, out = collections.defaultdict(set), set()
    try:
        with open(os.path.join(ev, encoder.JOURNAL), "rb") as f:
            for line in f:
                try:
                    x = json.loads(line)
                    if x.get("not_smaller") is True and isinstance(x.get("event"), str):
                        out.add(x["event"])
                    if x.get("failed") and isinstance(x.get("event"), str):
                        t = keeper._epoch(x.get("t"))
                        days[x["event"]].add(int(t // DAY))
                        if abs(now - t) < DAY:
                            out.add(x["event"])
                except (ValueError, TypeError, AttributeError, RecursionError):
                    continue
    except FileNotFoundError:
        pass
    return out | {k for k, v in days.items() if len(v) >= encoder.TRIES}


def look(folder, boot, ours=False, now=None):
    """(the events of the folder of a camera that may age, raw and whole as far as their names tell; None, or why it is left alone)
    The folder is not asked about when no launch of it has a rule: ([], None). ours: the lock of its encoder is held by who asks."""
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
    for lock, who in ((keeper.LOCK, "keeper"),) + (() if ours else ((encoder.LOCK, "encoder"),)):
        if encoder.works(paths.events, lock) is not False:
            return [], "its %s works, or nothing says that it does not" % who
    try:
        names, failed = set(os.listdir(paths.events)), put_off(paths.events, time.time() if now is None else now)
    except FileNotFoundError:
        return [], None
    except OSError as e:
        return [], "its events cannot be listed (%s)" % e
    out = []
    for f in names:
        name, ext = os.path.splitext(f)
        m = events.NAME_RE.fullmatch(name) if ext in (segz.EXT, ".bin") else None
        rule = rules.get(int(m.group(2))) if m else None
        if rule is None or name in failed or not {name + ".csv", name + ".json"} <= names:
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


def ruled(folder):
    """What the launches of the folder of a camera ask of its events, for who shows it: {"rules": [{"days", "free_gb", "quality"}], each
    once, "videos": the events of these launches that are videos, "raw": those that are raw, whatever may be done of them}. None when no launch of it has a rule. Nothing is decided from it."""
    paths = layout.Paths(folder)
    rules = {r["n"]: asked(r) for r in launches.read(paths.acquisition)}
    if not any(rules.values()):
        return None
    try:
        names = os.listdir(paths.events)
    except OSError:
        names = []
    videos = raw = 0
    for f in names:
        name, ext = os.path.splitext(f)
        m = events.NAME_RE.fullmatch(name) if ext in (events.VIDEO_EXT, segz.EXT, ".bin") else None
        if m and rules.get(int(m.group(2))):
            videos, raw = videos + (ext == events.VIDEO_EXT), raw + (ext != events.VIDEO_EXT)
    out = []
    for r in rules.values():
        r = r and {k: r[k] for k in ("days", "free_gb", "quality")}
        if r and r not in out:
            out.append(r)
    return {"rules": out, "videos": videos, "raw": raw}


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
    evs, left, seen, nights = [], [], 0, {}
    for d in folders:
        if stop and stop():
            return None
        try:
            got, why = look(d, boot, now=now)
            asks = ruled(d)
        except (OSError, ValueError) as e:
            got, why, asks = [], "it cannot be read (%s)" % e, None
        if why:
            left.append((d, why))
        if asks:
            # raw: every raw event of its launches; may: those that may be encoded (not those given up, that failed today, cut...)
            nights[d] = dict(asks, folder=d, may=len(got), raw_bytes=sum(e.held for e in got), left=why,
                             undated=sum(1 for e in got if not e.dated))
        seen += bool(got)
        evs += got
    todo = decide(evs, free_of({e.folder for e in evs}), now, clock)
    for a in todo:
        n = nights.get(a.event.folder)
        if n is not None:
            n["now"], n["gain"] = n.get("now", 0) + 1, n.get("gain", 0) + a.gain
    doing = {(a.event.folder, a.event.name) for a in todo}
    for e in evs:   # when the first of those that wait for their age is old enough (a date that can be trusted)
        n = nights.get(e.folder)
        if n is not None and clock is None and e.dated and e.rule["days"] is not None and (e.folder, e.name) not in doing:
            n["next_t"] = min(n.get("next_t", math.inf), e.utc + e.rule["days"] * DAY)
    return {"t": now, "clock": clock, "folders": seen, "raw": len(evs), "raw_bytes": sum(e.held for e in evs),
            "todo": todo, "left": left, "took_s": round(time.monotonic() - t0, 2), "nights": list(nights.values())}


def summary(s):
    """A survey in plain values, for a page or a file: counts, and the first SHOWN events."""
    todo = s["todo"]
    return dict({k: s[k] for k in ("t", "clock", "folders", "raw", "raw_bytes", "took_s")},
                # the folders whose launches asked for it, those with something to do first: "now" events would be encoded, "next_t"
                # is when the first of the others is old enough (none: they wait for want of room only, or their dates say nothing)
                nights=sorted(s.get("nights") or [], key=lambda n: (-n.get("now", 0), n.get("next_t", math.inf), n["folder"]))[:SHOWN],
                ruled=len(s.get("nights") or []),
                todo={"events": len(todo), "age": sum(1 for a in todo if a.why == "age"), "room": sum(1 for a in todo if a.why == "room"),
                      "bytes": sum(a.event.held for a in todo), "gain": sum(a.gain for a in todo)},
                first=[{"folder": a.event.folder, "event": a.event.name, "why": a.why, "days": round((s["t"] - a.event.utc) / DAY, 1),
                        "bytes": a.event.held, "gain": a.gain, "quality": a.event.rule["quality"]} for a in todo[:SHOWN]],
                left=[{"folder": d, "why": w} for d, w in s["left"][:SHOWN]], left_count=len(s["left"]))


class Worker:
    """Encodes what a survey says, one event at a time. tell(dict): {"busy": event, "folder"}, then {"done": event, "raw_bytes", "bytes"} or
    {"failed": event, "why"}, or {"kept": event, "raw_bytes", "bytes"}: its video makes no room. stop(): asked often; what is going on is then left as it was."""

    def __init__(self, boot, stop=None, tell=None, say=None, threads=1):
        self.boot, self.stop, self.threads = boot, stop or (lambda: False), threads
        self.tell, self.say = tell or (lambda x: None), say or (lambda text: None)
        self.done = self.failed = self.kept = self.raw_bytes = self.bytes = 0
        self.why = None   # of the last failure
        self.t0 = (time.time(), time.monotonic())

    def leapt(self):
        return abs((time.time() - self.t0[0]) - (time.monotonic() - self.t0[1])) > LEAP_S

    def run(self, todo):
        """Goes through [Act]. Returns None, or why it ended before the last one."""
        row = 0   # failures that follow each other: what is wrong is then not the events
        for act in todo:
            if self.stop():
                return "stopped"
            if row >= ROW:
                return "%d events in a row could not be encoded: the last one: %s" % (row, self.why)
            lack = encode.available()
            if lack:
                return "video: %s" % lack
            lack = encode.lacks(act.event.rule["quality"])
            if lack:   # (the events of another rule may go)
                self.say("%s: %s" % (act.event.name, lack))
                continue
            if act.why == "age" and self.leapt():
                return "the clock leapt"
            try:
                was = self.failed
                row = 0 if self.one(act) else row + self.failed - was
            except encoder.NoRoom as e:   # (a smaller one may have the room, and make some)
                self.say(str(e))
            except encoder.NotNow as e:
                return str(e)
            except (OSError, events.EventError) as e:   # (the disk, the lock: nothing was begun)
                self.say("%s: %s" % (act.event.name, e))
        return None

    def one(self, act):
        """One event, looked at again under the lock of the encoder of its folder. True when it was encoded."""
        import fcntl
        folder, name = act.event.folder, act.event.name
        paths = layout.Paths(folder)
        with host.writing(paths.events):
            events._refuse_read_only(paths.events)
            fd = os.open(os.path.join(paths.events, encoder.LOCK), os.O_RDWR | os.O_CREAT, 0o644)
        try:
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                self.say("%s: its encoder works" % layout.label(folder))
                return False
            now = next((e for e in look(folder, self.boot, ours=True)[0] if e.name == name), None)
            if now is None or now.rule != act.event.rule or (act.why == "age" and not now.dated):
                self.say("%s: no longer one to encode" % name)
                return False
            if act.why == "room" and shutil.disk_usage(paths.events).free >= now.rule["free_gb"] * 1e9:
                return False   # (the videos took less than was counted: enough room was made)
            recs = {r["n"]: r for r in launches.read(paths.acquisition)}
            n = int(events.NAME_RE.fullmatch(name).group(2))
            after = next((recs[k] for k in sorted(recs) if k > n and not recs[k].get("unreadable")), None)
            e = encoder.Encoder(folder, self.say, self.stop, self.threads, boot=self.boot)
            e.smaller = True   # (to make room, and for nothing else)
            e.publish = lambda *a, **k: None   # (events/encoder_state.json says what the encoder of a launch did: it is not this one)
            self.tell({"busy": name, "folder": folder, "why": act.why})
            got = e.one(name, dict(recs[n], codec={k: now.rule[k] for k in ("quality", "speed")}), after, 1)
            if got:
                self.done, self.raw_bytes, self.bytes = self.done + 1, self.raw_bytes + e.raw_bytes, self.bytes + e.bytes
                self.tell({"done": name, "folder": folder, "raw_bytes": e.raw_bytes, "bytes": e.bytes})
            elif e.kept:
                self.kept += 1
                self.tell({"kept": name, "folder": folder, "raw_bytes": e.kept[0], "bytes": e.kept[1]})
            else:
                self.failed, self.why = self.failed + 1, (e.failed.get(name) or (0, 0, "it went meanwhile"))[2]
                self.tell({"failed": name, "folder": folder, "why": self.why})
            return got
        finally:
            os.close(fd)


def boot_id():
    try:
        with open("/proc/sys/kernel/random/boot_id") as f:
            return f.read().strip()
    except OSError:
        return None


def _do(a, folders):
    end = threading.Event()
    stop = lambda: end.is_set() or (a.with_parent is not None and os.getppid() != a.with_parent)
    try:
        signal.signal(signal.SIGTERM, lambda *_: end.set())
        signal.signal(signal.SIGINT, lambda *_: end.set())
    except ValueError:   # (not the main thread: the tests)
        pass

    def tell(x):
        if a.json:
            line = json.dumps(x)
        elif "busy" in x:
            return
        elif "done" in x:
            line = "%s: %.1f MB -> %.1f MB" % (x["done"], x["raw_bytes"] / 1e6, x["bytes"] / 1e6)
        elif "kept" in x:
            line = "%s: its raw file stays (%.1f MB): its video takes %.1f MB" % (x["kept"], x["raw_bytes"] / 1e6, x["bytes"] / 1e6)
        else:
            line = "%s: not encoded, its raw file stays: %s" % (x["failed"], x["why"])
        try:
            print(line, flush=True)
        except OSError:   # (nobody listens any more)
            end.set()
    w = Worker(boot_id(), stop, tell, lambda text: print("ageing: " + text, file=sys.stderr, flush=True), a.threads)
    s = survey(folders, w.boot, clock=None if a.clock_good else "--clock-good was not given", stop=stop)
    why = "stopped" if s is None else w.run(s["todo"])
    if not a.json:
        print("%d event(s) encoded, %.2f GB -> %.2f GB; %d left raw, their videos being as large; %d could not be%s" % (w.done, w.raw_bytes / 1e9, w.bytes / 1e9, w.kept, w.failed, "; ended early: " + why if why else ""))
    elif why:
        tell({"ended": why})
    return 1 if why or w.failed else 0


def main(argv=None, roots=()):
    """The program (tools/ageing.py): says what would be done now; with --do (Campaign gives it), does it. Exit code: 0; with --do, 1 when
    it was stopped or something could not be encoded."""
    ap = argparse.ArgumentParser(description="What the ageing of the nights would do now: which events would be encoded, in which order, and why. "
                                             "Nothing is written nor removed, unless --do is given.")
    ap.add_argument("folder", nargs="*", help="folders of cameras or nights (default: every night of the folders of the nights)")
    ap.add_argument("--in-days", type=float, default=0.0, metavar="N", help="as if it were that many days later")
    ap.add_argument("--do", action="store_true", help="encode them: each raw file is REMOVED once its video was compared with it. Campaign does it by itself between the nights")
    ap.add_argument("--clock-good", action="store_true", help="with --do: the clock is right; without it, nothing goes by its age")
    ap.add_argument("--threads", type=int, default=1, help="with --do: threads of ffmpeg (default 1)")
    ap.add_argument("--json", action="store_true", help="with --do: a line of JSON for each thing done")
    ap.add_argument("--with-parent", type=int, metavar="PID", help="with --do: end once this program is no more the child of that process")
    a = ap.parse_args(argv)
    if not 0 <= a.in_days < 1e5 or not 1 <= a.threads <= 64:
        ap.error("--in-days: 0 or more; --threads: 1 to 64")
    if a.do and a.in_days:
        ap.error("--in-days only shows")
    folders = [d for x in a.folder for d in layout.recordings_of(os.path.abspath(x))] if a.folder else recordings(roots)
    if a.do:
        return _do(a, folders)
    s = survey(folders, boot_id(), time.time() + a.in_days * DAY)
    for d, why in s["left"]:
        print("left alone   %s: %s" % (layout.label(d), why))
    for x in s["todo"]:
        e = x.event
        print("%-5s %6.1f days  %8.1f MB -> about %.1f MB (%s)  %s  %s" % (x.why, (s["t"] - e.utc) / DAY, e.held / 1e6, (e.held - x.gain) / 1e6, e.rule["quality"], layout.label(e.folder), e.name))
    print("%d folder(s) looked at, %d with events that may age: %d raw event(s), %.2f GB; %d would be encoded, about %.2f GB saved. Nothing was done."
          % (len(folders), s["folders"], s["raw"], s["raw_bytes"] / 1e9, len(s["todo"]), sum(x.gain for x in s["todo"]) / 1e9))
    return 0
