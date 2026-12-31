"""The launches of the folder of a camera: what the night runner writes of each one, and what can be told from it.

A launch is one start of the camera driver in the folder of a camera (a night has several after a crash of its
runner, a restart of the machine, or a Start in a folder that exists already). Nothing in the name of a segment nor
in its time proves which launch wrote it, and a clock that steps back misleads both. So each launch is written:

    acquisition/launch_<n>.json   its record, written by the night runner before it starts the driver: its number,
                                  its name, its mode, the boot of the machine, and the sizes of acquisition.log and of
                                  fmdt_index.csv at that moment; then completed: the process session of the driver,
                                  each run of FMDT, and its end (closed) once nothing of that session lives
    acquisition/acquisition.log   "[t] (II) night runner: launch <n> <name> <mode>: <command>", written by the runner
                                  just before the driver starts; then, by the driver, one line for each segment it
                                  opens, "[t] (II) segment <file> first=<Frame_Index>" (docs/dev/camera-drivers.md)

The part of the log of a launch goes from the size its record noted to the size the next record noted (the end of
the file for the last one). The segments of a launch are those its driver announced in that part, and only when the
part proves it (Launches): it holds exactly one start of a driver, the one of the record, and no driver started
before in this folder lived, or may have, when the launch started: neither the one of a launch that has a record
(alive_before, noted by the runner) nor one that has none (a start in the log that is the one of no record). A
segment no launch is proven to have written belongs to none: a file copied by hand, a driver started outside
Campaign or that does not announce its segments, a night of before these records.

What cannot be told is never taken for proven, and a driver of which nothing says it ended is taken for alive.

Standard library only. Written by the night runner (campaign/nightrun.py); read by it and by the reader of a night
(replay.Night: the order of the segments).
"""

import errno
import json
import os
import re

VERSION = 1
FULL = "full"            # the mode of a launch: everything it records is kept (what the night runner gives, unless Start asked for the meteors only)
METEORS = "meteors"      # ... or only its meteors: a keeper may remove the images of its segments (recording/keeper.py)
RECORD_RE = re.compile(r"launch_([1-9]\d{0,8})\.json$")   # (no leading zero: one file per number)
LOG = "acquisition.log"
FMDT_ARGS = "args.json"   # in the folder of a run of FMDT: {"version": 1, "fmdt": [program, option, ...]}, without its input nor what it writes
# What a runner writes in the log before it starts a driver; what follows it, to the end of the line, is the start.
# Looked for anywhere in a line, not only at its head: a line a power cut left without end may come before it, and a
# start that is not seen would give what its driver writes to the launch before
START = b"(II) night runner: "
# What ends a line that a power cut left without end (end_last_line): it is not a line that counts. Without it, the
# line end alone would make a whole line of a part of one ("first=6" of "first=600")
CUT = b" [cut short]"
WORD_RE = re.compile(r"[A-Za-z0-9_.-]{1,100}")   # the name of a launch, a mode: one word of the start line
STARTS_KEPT = 16         # the starts of one part of the log whose text is kept (they are all counted)
# A segment a driver announces: a whole line (a line cut short has no end and is not one)
SEGMENT_RE = re.compile(rb"^\[[^\]\n]*\] \(II\) segment (\S+) first=(\d{1,18})$", re.M)
SEGMENT_NAME_RE = re.compile(r"seg_[0-9_.]+\.binz?$")


def stem(name):
    """What names a segment whatever the file: seg_X for seg_X.bin, seg_X.binz (the same frames, compressed later),
    seg_X.mkv (their 8 high bits, encoded later) and seg_X.csv, with or without a folder."""
    name = os.path.basename(name)
    for ext in (".binz", ".bin", ".mkv", ".csv"):
        if name.endswith(ext):
            return name[:-len(ext)]
    return name


def record_path(acq, n):
    return os.path.join(acq, "launch_%d.json" % n)


def numbers(acq, names=None):
    """The numbers of the records of a folder, sorted (OSError when it cannot be listed: for who must know). names:
    what the folder holds, for who listed it already."""
    out = []
    for name in (os.listdir(acq) if names is None else names):
        m = RECORD_RE.fullmatch(name)
        if m:
            out.append(int(m.group(1)))
    return sorted(out)


def start_line(n, name, mode):
    """What the runner writes in the log of the driver before it starts it, after "(II) night runner: "."""
    return "launch %d %s %s: " % (n, name, mode)


def _sync_dir(folder):
    try:
        fd = os.open(folder, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:   # a file system that cannot (some network ones): the file itself was synchronized
        pass
    finally:
        os.close(fd)


def write(acq, rec, new=False):
    """The record of a launch, written whole under another name, given to the disk, then put in place. new: refused
    (FileExistsError) when a record has this number already: the record of another launch is never written over.
    What could not be read back is not written (ValueError)."""
    why = _wrong(rec, rec.get("n"))
    if why:
        raise ValueError("not a launch record (%s)" % why)
    path = record_path(acq, rec["n"])
    if new and os.path.lexists(path):
        raise FileExistsError(errno.EEXIST, "a launch record has this number already", path)
    tmp = os.path.join(acq, ".launch_%d.json.tmp" % rec["n"])
    with open(tmp, "w") as f:
        json.dump(rec, f, indent=1)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)
    _sync_dir(acq)


def read(acq):
    """The records of a folder, by number: [{"n": n, ...}]. One that cannot be read, or that is not the record of its
    number, is {"n": n, "unreadable": why}: it is there, and nothing can be told of its launch."""
    out = []
    try:
        ns = numbers(acq)
    except OSError:
        return out
    for n in ns:
        out.append(_read_one(record_path(acq, n), n))
    return out


def _whole(v):
    return isinstance(v, int) and not isinstance(v, bool) and v >= 0


def _wrong(rec, n):
    """Why what a file holds is not the record of launch n (None: it is). Everything a reader relies on has the type
    it expects: a record damaged, written by hand or by another version never raises further on."""
    if not isinstance(rec, dict) or not _whole(rec.get("n")) or rec["n"] != n or not RECORD_RE.fullmatch("launch_%d.json" % n):
        return "not the record of launch %s" % (n,)
    if rec.get("version") is not None and (not _whole(rec["version"]) or rec["version"] > VERSION):
        return "of a version this program does not know"   # what it holds may mean something else
    for k in ("log_size", "index_size"):
        if not _whole(rec.get(k)):
            return "no %s" % k
    for k in ("launch", "mode"):   # one word each: written between spaces in the start line
        if not isinstance(rec.get(k), str) or not WORD_RE.fullmatch(rec[k]):
            return "no name or no mode"
    if rec.get("boot_id") is not None and not isinstance(rec["boot_id"], str):
        return "a boot that is not one"
    for k in ("driver", "closed", "detection"):
        if rec.get(k) is not None and not isinstance(rec[k], dict):
            return "%s is not what a record holds" % k
    if rec.get("alive_before") is not None and not (isinstance(rec["alive_before"], list) and all(_whole(x) for x in rec["alive_before"])):
        return "alive_before is not a list of launches"
    if rec.get("fmdt") is not None and not (isinstance(rec["fmdt"], list) and all(isinstance(x, dict) for x in rec["fmdt"])):
        return "fmdt is not a list of runs"
    if rec.get("features") is not None and not isinstance(rec["features"], list):
        return "features is not a list"
    return None


def _read_one(path, n):
    try:
        with open(path) as f:
            rec = json.load(f)
    except (OSError, ValueError, RecursionError) as e:
        return {"n": n, "unreadable": str(e) or type(e).__name__}
    why = _wrong(rec, n)
    return {"n": n, "unreadable": why} if why else rec


def end_last_line(path):
    """Ends the last line of a log when a power cut left it without end: what is written next starts a line of its
    own. True when the file is known to end on a line end (or is empty, or not there). The line is ended with CUT:
    what it says is not read as if it had been written whole. Appended, never written at a place: a driver that
    still writes to this log loses nothing."""
    try:
        with open(path, "rb") as f:
            if not f.seek(0, os.SEEK_END):
                return True
            f.seek(-1, os.SEEK_END)
            if f.read(1) == b"\n":
                return True
    except FileNotFoundError:
        return True
    except OSError:
        return False
    try:
        with open(path, "ab") as f:
            f.write(CUT + b"\n")
        return True
    except OSError:
        return False


def synced_size(path):
    """The size of a file once what was written to it is given to the disk: 0 when it is not there, None when it
    cannot be told. (The sizes a record notes are compared after a power cut: a file must not come back shorter than
    what was noted of it.)"""
    try:
        fd = os.open(path, os.O_RDONLY)
    except FileNotFoundError:
        return 0
    except OSError:
        return None
    try:
        try:
            os.fsync(fd)
        except OSError:
            pass
        return os.fstat(fd).st_size
    except OSError:
        return None
    finally:
        os.close(fd)


def session_alive(sid):
    """Whether a process of the session `sid` still lives: True, False, or None when it cannot be told. The runner
    starts a driver in a session of its own, whose number is the pid of the driver: what the driver starts (the
    program of a wrapper) stays in it, and may outlive it.
    Linux: the session of every process is read in /proc. Elsewhere: whether a process is left in the process group
    of the same number (what a program started by the driver is in, unless it left it)."""
    if not isinstance(sid, int) or isinstance(sid, bool) or not 1 < sid < 2 ** 31:
        return None
    try:
        pids = [p for p in os.listdir("/proc") if p.isdigit()]
    except OSError:
        pids = None
    if pids:
        unsure = False
        for p in pids:
            try:
                with open("/proc/%s/stat" % p, "rb") as f:
                    rest = f.read().rpartition(b")")[2].split()   # (after the name, which may hold spaces and brackets)
                if int(rest[3]) != sid:                           # state, ppid, pgrp, session
                    continue
                if rest[0] not in (b"Z", b"X"):
                    return True
                # It has ended and waits to be collected: it writes nothing, unless another of its threads is still
                # in the kernel (a write to a disk that does not answer)
                if len(os.listdir("/proc/%s/task" % p)) > 1:
                    return True
            except (FileNotFoundError, ProcessLookupError):
                continue   # (gone meanwhile)
            except PermissionError:   # a /proc that hides what the processes of the others do: its session is asked
                try:
                    if os.getsid(int(p)) == sid:
                        return True
                except ProcessLookupError:
                    continue
                except OSError:
                    unsure = True
            except (OSError, ValueError, IndexError):
                unsure = True   # a process that could not be read may be of this session
        return None if unsure else False
    try:
        os.killpg(sid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True   # (there, and not ours)
    except OSError:
        return None


def driver_over(rec, boot):
    """Whether the driver of a launch is over: True (its record is closed, the machine restarted since, or nothing is
    left of its process session), False (something of it lives), None (it cannot be told: no session noted, a record
    that cannot be read). Who must be sure takes None for alive."""
    if rec.get("unreadable"):
        return None
    if rec.get("closed"):
        return True
    if not rec.get("boot_id") or not boot or boot == "?":
        return None
    if rec["boot_id"] != boot:
        return True
    alive = session_alive((rec.get("driver") or {}).get("sid"))
    return None if alive is None else not alive


class Launches:
    """The launches of one folder, and the segments each one is proven to have written, read again cheaply: the
    records are read when they change, the log only where it grew. Not for two threads at once (the reader of a night
    holds its lock).

        L = Launches(acquisition_folder); L.refresh()
        L.list      [{"n", "record", "start", "end", "starts", "proven", "why", "segments": [(stem, first Frame_Index)]}],
                    by number (starts: the starts of a driver in its part of the log, None when it was not read)
        L.problem   None, or why nothing is proven in this folder (records and log that do not agree)
        L.stray     the starts of a driver that are the one of no record: [{"before": the number of the first record
                    that can be read after them (None: they come after the last one), "boot_id": its boot, "starts"}]
        L.of(file)  (number of the launch, first Frame_Index) of a segment (its file, with any extension, or its
                    stem), None when no launch is proven to have written it
        L.unrecorded(boot)   whether a launch started now would come after a driver that has no record and may live

    refresh(names): what the folder holds, for who listed it already (the reader of a night lists it once).
    """

    def __init__(self, acquisition):
        self.acq = acquisition
        self.log = os.path.join(acquisition, LOG)
        self.list, self.problem, self.by_name, self.stray = [], None, {}, []
        self._recs = {}    # n -> ((mtime_ns, size), record)
        self._parts = {}   # n (0: before the first record) -> {"start", "end", "pos", "count", "starts": [...], "segments": {...}}

    def of(self, name):
        return self.by_name.get(stem(name))

    def unrecorded(self, boot):
        """Whether a launch that starts now, in the boot `boot` of the machine, comes after a driver that was started
        in this folder without a record and of which nothing says it ended (as of the last refresh()). Also when
        the records and the log do not agree: nothing can be told then."""
        return bool(self.problem) or _unrecorded(self.stray, boot, None)

    def _records(self, names=None):
        try:
            ns = numbers(self.acq, names)
        except OSError:
            ns = []
        out, kept = [], {}
        for n in ns:
            p = record_path(self.acq, n)
            try:
                st = os.stat(p)
                sig = (st.st_mtime_ns, st.st_size)
            except OSError:
                sig = None
            had = self._recs.get(n)
            rec = had[1] if had and sig is not None and had[0] == sig else _read_one(p, n)
            kept[n] = (sig, rec)
            out.append(rec)
        self._recs = kept
        return out

    def _part(self, n, start, end, size):
        """The lines that count in the part [start, end) of the log (end None: to the end of the file, its last whole
        line), read from where the last reading stopped."""
        c = self._parts.get(n)
        if c is None or c["start"] != start or c["end"] not in (None, end) or c["pos"] > (size if end is None else end):
            c = {"start": start, "end": end, "pos": start, "count": 0, "starts": [], "segments": {}}
        c["end"] = end
        to = size if end is None else min(end, size)
        if to > c["pos"]:
            with open(self.log, "rb") as f:
                f.seek(c["pos"])
                buf = f.read(to - c["pos"])
            cut = buf.rfind(b"\n") + 1   # a last line that is not ended is read again with what follows
            for m in SEGMENT_RE.finditer(buf, 0, cut):
                c["segments"][m.group(1).decode(errors="replace")] = int(m.group(2))
            p = buf.find(START, 0, cut)
            while p >= 0:   # (each one before the end of a line: buf[cut - 1] ends the last whole line)
                c["count"] += 1
                if len(c["starts"]) < STARTS_KEPT:
                    c["starts"].append(buf[p + len(START):buf.index(b"\n", p)])
                p = buf.find(START, p + len(START), cut)
            c["pos"] += cut if end is None else len(buf)
        self._parts[n] = c
        return c

    def refresh(self, names=None):
        for again in (True, False):   # (a record written while the log was read: read once more, the folder listed again)
            recs = self._records(names if again else None)
            problem = None
            try:
                size = os.path.getsize(self.log)
            except FileNotFoundError:
                size = 0
            except OSError as ex:   # it is there, and what it holds cannot be told
                size, problem = 0, "acquisition.log cannot be read (%s)" % ex
            good = [r for r in recs if not r.get("unreadable")]
            sizes = [r["log_size"] for r in good]
            if problem:
                pass
            elif any(b < a for a, b in zip(sizes, sizes[1:])):
                problem = "the launch records do not follow each other in acquisition.log"
            elif sizes and size < sizes[-1]:
                problem = "acquisition.log is shorter than when launch %d started (%d < %d bytes)" % (good[-1]["n"], size, sizes[-1])
            # The log by parts: what comes before the first record that can be read, then from each one to the next.
            # A start that is not the one of the record of its part is the one of no record
            parts, stray = {}, []
            if not problem:
                try:
                    for own, start, end, nxt in zip([None] + good, [0] + sizes, sizes + [None], good + [None]):
                        c = parts[own["n"] if own else 0] = self._part(own["n"] if own else 0, start, end, size)
                        k = c["count"] - (1 if own and _own(own, c["starts"]) is not None else 0)   # (its own: one at most)
                        if k > 0:
                            stray.append({"before": nxt["n"] if nxt else None, "boot_id": nxt.get("boot_id") if nxt else None,
                                          "starts": k})
                except OSError as ex:
                    problem, parts, stray = "acquisition.log cannot be read (%s)" % ex, {}, []
            out, by, twice = [], {}, set()
            for i, r in enumerate(recs):
                e = {"n": r["n"], "record": r, "start": None, "end": None, "starts": None, "proven": False, "why": None,
                     "segments": []}
                out.append(e)
                if r.get("unreadable"):
                    e["why"] = "its record cannot be read (%s)" % r["unreadable"]
                    continue
                e["start"] = r["log_size"]
                nxt = recs[i + 1] if i + 1 < len(recs) else None
                if nxt is not None and nxt.get("unreadable"):
                    e["why"] = "the record of the launch after it cannot be read"   # (where its part ends is not known)
                    continue
                e["end"] = nxt["log_size"] if nxt is not None else None
                if problem:
                    e["why"] = problem
                    continue
                c = parts[r["n"]]
                e["starts"] = c["count"]
                own = _own(r, c["starts"])
                if c["count"] != 1:
                    e["why"] = ("its driver was never started" if not c["count"] else
                                "%d starts of a driver in its part of the log (a launch without a record?)" % c["count"])
                elif own is None:
                    e["why"] = "the start written in the log is not the one of its record"
                elif not own:
                    e["why"] = "its start line was cut short"
                elif r.get("alive_before"):
                    e["why"] = "the driver of launch %s lived, or may have, when it started" % ", ".join(map(str, r["alive_before"]))
                elif r.get("unrecorded_before") or _unrecorded(stray, r.get("boot_id"), r["n"]):
                    e["why"] = "a driver that has no record was started in this folder before it, and nothing says it ended"
                else:
                    e["proven"] = True
                    said = {}
                    for k, v in c["segments"].items():
                        if SEGMENT_NAME_RE.fullmatch(k):
                            said.setdefault(stem(k), v)
                    e["segments"] = sorted(said.items(), key=lambda x: (x[1], x[0]))
                    for name, first in e["segments"]:
                        if name in by:
                            twice.add(name)
                        by[name] = (r["n"], first)
            if again and good and any(s["before"] is None for s in stray):   # a start after the last record: its own?
                continue
            break
        for name in twice:   # announced by two launches (a clock put back on the very same time): whose it is cannot be told
            by.pop(name, None)
            for e in out:
                e["segments"] = [s for s in e["segments"] if s[0] != name]
        self._parts = parts
        self.list, self.problem, self.by_name, self.stray = out, problem, by, stray
        return self


def _own(rec, starts):
    """Whether the part of the log of a record holds its own start, the line the runner wrote for it: True (whole),
    False (cut short, and ended as such by end_last_line: the runner writes that line before it starts the driver,
    so one that is cut started none), None (it holds none)."""
    want = start_line(rec["n"], rec["launch"], rec["mode"]).encode()
    for t in starts:
        cut = t.endswith(CUT)
        if cut:
            t = t[:-len(CUT)]
        if t.startswith(want) or cut and want.startswith(t):
            return not cut
    return None


def _known(boot):
    return isinstance(boot, str) and boot not in ("", "?")


def _unrecorded(stray, boot, n):
    """Whether launch n (None: a launch to come), of the boot `boot` of the machine, comes after a driver that has no
    record and may still live. Nothing is known of the driver of a start that is the one of no record: neither its
    process nor its boot. It is over for sure only when a record written after it is of another boot than the
    launch: the machine restarted between the two."""
    for s in stray:
        b = s["before"]
        if b is None:
            if n is None:
                return True
        elif n is None or b <= n:   # (b is n: the record after it is the one of the launch itself, never of another boot)
            if not _known(boot) or not _known(s["boot_id"]) or s["boot_id"] == boot:
                return True
    return False
