"""The folder of a night: its layout 2 (docs/users/night-layout.md), its name, and the migration of a night recorded in
layout 1 (every file at the root) to layout 2. night.py at the root of MeteorLink is its command line:

    night.py migrate --dry-run NIGHT    what would be done: moves, files rewritten, the new name, what is left
    night.py migrate NIGHT              does it
    night.py migrate --undo NIGHT       puts the night back as it was, from its journal

A migration only renames, on the same disk: no file is copied, the segments are never read. Before the first change it
writes the whole plan into the journal layout_migration.json at the root of the night, with the former content of
every file it rewrites or removes (small files: the session_*.json, the log_path.txt), so that --undo gives back the
night byte for byte. Interrupted (power cut, error), it can be run again: it finishes what the journal says, or
--undo goes back.

What changes, from layout 1:
    seg_*.binz, seg_*.bin, seg_*.csv                      -> recording/
    session_*.json, summary_*.txt, acquisition.log       -> acquisition/
    *.pfs                                                 -> config/
    gps_*.json, gps.log, gps.csv, chrony_*_*.txt, clock_sync.csv  -> time/
    fmdt_index.csv                                        -> fmdt/live/
    fmdt/<launch>_run_<n>/                                -> fmdt/live/<launch>_run_<n>/
    meteors/                                              -> fmdt/meteor_clips/
    ground_truth.json, ground_truth.history.jsonl         -> ground_truth/
    session_*.json: "config" (a path of the machine) -> "config/camera_config.pfs", "fmdt_fifo" -> ""
    fmdt/live/<run>/log_path.txt (a folder of the internal disk of the machine): removed, its frame logs being packed
        in frame_logs.logz next to it (a run without that file is reported)
    the folder itself: renamed after the date of its evening (night_name), unless --keep-name
Anything else is left where it is and reported.

Standard library only, Python 3.11: it runs on the field machine as it is.
"""

import argparse
import datetime as dt
import json
import os
import re
import sys
import time

LAYOUT = 2
JOURNAL = "layout_migration.json"
RECORDING, ACQUISITION, CONFIG, TIME, CALIBRATION = "recording", "acquisition", "config", "time", "calibration"
FMDT_LIVE, METEOR_CLIPS, GROUND_TRUTH = "fmdt/live", "fmdt/meteor_clips", "ground_truth"
NIGHT_STARTS_HOUR = 8      # local time: before 08:00 a night still belongs to the evening before (night_name)
RECENT_S = 120             # a file changed less than this ago: the night may still be written (refused without --force)
PROC = "/proc"             # Linux: the processes that hold a file of the night (the tests give another folder)

ROOT_FILES = (   # (pattern of a file at the root of a layout 1 night, its folder in layout 2)
    (r"seg_.+\.(binz|bin|csv)", RECORDING),
    (r"session_.+\.json|summary_.+\.txt|acquisition\.log", ACQUISITION),
    (r".+\.pfs", CONFIG),
    (r"gps_.+\.json|gps\.log|gps\.csv|chrony_(start|end)_.+\.txt|clock_sync\.csv", TIME),
    (r"fmdt_index\.csv", FMDT_LIVE),
    (r"ground_truth(\.history)?\.jsonl?", GROUND_TRUTH),
)
RUN_RE = re.compile(r".+_run_\d+")
SESSION_RE = re.compile(r"session_(\d{8}_\d{6})")
SEGMENT_RE = re.compile(r"seg_(\d{8}_\d{6})")
ABS_PATH_RE = re.compile(r"(?<![\w.~])/(?:home|run|media|mnt|Users|tmp|Volumes|var|opt|srv|data|dev/shm)/[^\s\"',;)]*")
TEXT_EXT = (".json", ".jsonl", ".txt", ".csv", ".log", ".md")


class LayoutError(Exception):
    """The migration is refused (nothing was changed) or cannot go on (the journal says where it stopped)."""


# ---------------------------------------------------------------------------------------------------------------- #
# Where each file of a night is: the one place that knows the folders (every reader and writer asks here)
# ---------------------------------------------------------------------------------------------------------------- #

class Paths:
    """The folders of one night. A night of layout 2 has them; any other folder of segments (an extract of the
    Catalog, a night of layout 1 not migrated yet) is read as one flat folder: everything at its root, the FMDT runs
    in fmdt/, the clips in meteors/, as layout 1 had them.

        p = layout.Paths(night)
        p.recording, p.acquisition, p.config, p.time, p.runs, p.clips, p.ground_truth   (folders)
        p.fmdt_index, p.gt_file                                                          (files)
    """

    def __init__(self, night, layout=None):
        """layout: 2 for a night that is being written or will be (Campaign: its folders before they exist); default:
        what the folder is."""
        self.night = night
        self.layout = layout or (LAYOUT if is_layout2(night) else 1)
        if self.layout == LAYOUT:
            j = lambda *a: os.path.join(night, *a)
            self.recording, self.acquisition, self.config, self.time = j(RECORDING), j(ACQUISITION), j(CONFIG), j(TIME)
            self.runs, self.clips, self.ground_truth = j(*FMDT_LIVE.split("/")), j(*METEOR_CLIPS.split("/")), j(GROUND_TRUTH)
        else:
            self.recording = self.acquisition = self.config = self.time = self.ground_truth = night
            self.runs, self.clips = os.path.join(night, "fmdt"), os.path.join(night, "meteors")
        self.fmdt_index = os.path.join(self.runs if self.layout == LAYOUT else night, "fmdt_index.csv")
        self.gt_file = os.path.join(self.ground_truth, "ground_truth.json")

    def sessions(self):
        """The session_*.json of the night, sorted by name (time)."""
        try:
            return sorted(os.path.join(self.acquisition, n) for n in os.listdir(self.acquisition)
                          if n.startswith("session_") and n.endswith(".json"))
        except OSError:
            return []

    def run_dirs(self, launch="*"):
        """The folders of the FMDT runs of the night (<launch>_run_<n>), sorted by name."""
        import glob
        return sorted(p for p in glob.glob(os.path.join(self.runs, launch + "_run_*")) if os.path.isdir(p))

    def clip_files(self, pattern="*.mp4"):
        import glob
        return sorted(glob.glob(os.path.join(self.clips, pattern)))


def is_layout2(path):
    """True for the folder of a night in layout 2 (its recording/ folder, or the journal of its migration)."""
    return os.path.isdir(os.path.join(path, RECORDING)) or os.path.isfile(os.path.join(path, JOURNAL))


def acquisition_of(segment):
    """The folder of the session_*.json that describe a segment: acquisition/ of its night in layout 2, else the
    folder of the segment (a flat folder: an extract, layout 1)."""
    d = os.path.dirname(os.path.abspath(segment))
    if os.path.basename(d) == RECORDING and is_layout2(os.path.dirname(d)):
        return os.path.join(os.path.dirname(d), ACQUISITION)
    return d


# ---------------------------------------------------------------------------------------------------------------- #
# What a night is
# ---------------------------------------------------------------------------------------------------------------- #

def layout_of(night):
    """2, 1, or None when the folder is not a night."""
    names = set(os.listdir(night))
    if JOURNAL in names or os.path.isdir(os.path.join(night, RECORDING)):
        return 2
    if any(SEGMENT_RE.match(n) or SESSION_RE.match(n) for n in names):
        return 1
    return None


def first_start(night):
    """UTC datetime of the first session of the night (its session_*.json, else its first segment), None if none."""
    best = None
    for sub in ("", ACQUISITION, RECORDING):
        d = os.path.join(night, sub)
        if not os.path.isdir(d):
            continue
        for n in os.listdir(d):
            m = SESSION_RE.match(n) or SEGMENT_RE.match(n)
            if m:
                t = dt.datetime.strptime(m.group(1), "%Y%m%d_%H%M%S").replace(tzinfo=dt.timezone.utc)
                best = t if best is None or t < best else best
    return best


def zone(name=None):
    """The time zone of the site: a name of the tz database, or the one of this machine (TZ, else /etc/localtime)."""
    from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
    if not name:
        name = os.environ.get("TZ", "").lstrip(":")
        if not name:
            real = os.path.realpath("/etc/localtime")
            name = real.split("zoneinfo/", 1)[1] if "zoneinfo/" in real else ""
        if not name:
            return dt.datetime.now().astimezone().tzinfo     # a fixed offset: right unless the date is across a change
    try:
        return ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError):
        raise LayoutError("unknown time zone: %s" % name) from None


def night_name(start_utc, tz):
    """YYYY-MM-DD: the date of the evening of the night, local time of the site; before 08:00 it is the day before."""
    local = start_utc.astimezone(tz)
    if local.hour < NIGHT_STARTS_HOUR:
        local -= dt.timedelta(days=1)
    return local.strftime("%Y-%m-%d")


# ---------------------------------------------------------------------------------------------------------------- #
# Safety: who uses the night, is it still written
# ---------------------------------------------------------------------------------------------------------------- #

def users_of(night):
    """[(pid, command)] of the processes that have a file of the night open, or their working folder in it (Linux)."""
    root = os.path.realpath(night) + os.sep
    out = []
    try:
        pids = [p for p in os.listdir(PROC) if p.isdigit()]
    except OSError:
        return out
    for pid in pids:
        base = os.path.join(PROC, pid)
        links = []
        try:
            links = [os.path.join(base, "fd", f) for f in os.listdir(os.path.join(base, "fd"))]
        except OSError:
            pass
        hit = False
        for link in links + [os.path.join(base, "cwd")]:
            try:
                target = os.readlink(link)
            except OSError:
                continue
            if (target + os.sep).startswith(root):
                hit = True
                break
        if not hit:                                  # a file mapped in memory (a replay reading a segment)
            try:
                with open(os.path.join(base, "maps"), errors="replace") as f:
                    hit = any(root in line for line in f)
            except OSError:
                pass
        if hit:
            try:
                with open(os.path.join(base, "comm")) as f:
                    comm = f.read().strip()
            except OSError:
                comm = "?"
            out.append((int(pid), comm))
    return out


def recent_changes(night, seconds=RECENT_S, ours=()):
    """Files of the night changed in the last seconds: [(path relative to the night, seconds ago)]. The journal and
    the files a migration wrote itself (ours: paths relative to the night) do not count."""
    now, out, ours = time.time(), [], set(ours) | {JOURNAL, JOURNAL + ".tmp"}
    for d, _dirs, files in os.walk(night):
        for f in files:
            p = os.path.join(d, f)
            if os.path.relpath(p, night).replace(os.sep, "/") in ours:
                continue
            try:
                age = now - os.stat(p).st_mtime
            except OSError:
                continue
            if age < seconds:
                out.append((os.path.relpath(p, night), age))
    return out


def check_free(night, force, journal=None):
    users = users_of(night)
    if users:
        raise LayoutError("in use by %s: stop them first (an acquisition, FMDT, a replay, a shell in the folder...)"
                          % ", ".join("%s (pid %d)" % (c, p) for p, c in users))
    recent = recent_changes(night, ours=list((journal or {}).get("rewritten", {})) + list((journal or {}).get("removed", {})))
    if recent and not force:
        rel, age = min(recent, key=lambda x: x[1])
        raise LayoutError("%d file(s) changed in the last %d s (%s, %.0f s ago): is the night still being written? "
                          "(--force if not)" % (len(recent), RECENT_S, rel, age))


# ---------------------------------------------------------------------------------------------------------------- #
# The plan
# ---------------------------------------------------------------------------------------------------------------- #

def read_text(path):
    with open(path, "rb") as f:
        return f.read().decode("utf-8", "surrogateescape")


def session_fixed(text):
    """The text of a session_*.json without its paths of the machine; None when it needs no change."""
    try:
        d = json.loads(text)
    except ValueError:
        return None
    if not isinstance(d, dict):
        return None
    changed = False
    if isinstance(d.get("config"), str) and d["config"].startswith("/"):
        d["config"] = CONFIG + "/camera_config.pfs"
        changed = True
    if d.get("fmdt_fifo"):
        d["fmdt_fifo"] = ""
        changed = True
    return json.dumps(d, indent=2, ensure_ascii=False) + "\n" if changed else None


def plan(night, tz, name=None, keep_name=False):
    """What the migration of a layout 1 night does, as the journal holds it. Nothing is changed."""
    if layout_of(night) != 1:
        raise LayoutError("not a night in layout 1")
    moves, left, notes = [], [], []
    for n in sorted(os.listdir(night)):
        p = os.path.join(night, n)
        if os.path.isfile(p) and not os.path.islink(p):
            dest = next((d for pat, d in ROOT_FILES if re.fullmatch(pat, n)), None)
            if dest:
                moves.append([n, dest + "/" + n])
            else:
                left.append(n)
        elif n == "meteors" and os.path.isdir(p):
            moves.append([n, METEOR_CLIPS])
        elif n == "fmdt" and os.path.isdir(p):
            for r in sorted(os.listdir(p)):
                if RUN_RE.fullmatch(r) and os.path.isdir(os.path.join(p, r)):
                    moves.append(["fmdt/" + r, FMDT_LIVE + "/" + r])
                else:
                    left.append("fmdt/" + r)
        else:
            left.append(n + ("/" if os.path.isdir(p) else ""))
    src = {a: b for a, b in moves}
    for a, b in moves:
        if os.path.lexists(os.path.join(night, b)):
            raise LayoutError("%s already exists: it would be overwritten by %s" % (b, a))
    rewritten, removed, no_logz = {}, {}, []
    for a, b in moves:
        if b.startswith(ACQUISITION + "/session_"):
            old = read_text(os.path.join(night, a))
            new = session_fixed(old)
            if new is not None:
                rewritten[b] = {"before": old, "after": new}
        elif b.startswith(FMDT_LIVE + "/") and RUN_RE.fullmatch(os.path.basename(b)):
            run = os.path.join(night, a)
            if os.path.isfile(os.path.join(run, "log_path.txt")):
                removed[b + "/log_path.txt"] = read_text(os.path.join(run, "log_path.txt"))
            if not os.path.exists(os.path.join(run, "frame_logs.logz")):
                no_logz.append(os.path.basename(b))
    if no_logz:
        notes.append("%d run(s) without frame_logs.logz (their frame logs are not in the night): %s"
                     % (len(no_logz), ", ".join(no_logz)))
    dirs = sorted({os.path.dirname(b) for _a, b in moves if os.path.dirname(b)}, key=lambda d: (d.count("/"), d))
    mkdirs = []
    for d in dirs:
        parts = d.split("/")
        for i in range(1, len(parts) + 1):
            sub = "/".join(parts[:i])
            if sub not in mkdirs and sub not in src and not os.path.isdir(os.path.join(night, sub)):
                if os.path.lexists(os.path.join(night, sub)):
                    raise LayoutError("%s exists and is not a folder: layout 2 needs that name" % sub)
                mkdirs.append(sub)
    before = os.path.basename(os.path.normpath(night))
    after = before
    if not keep_name:
        if name:
            after = name
        else:
            start = first_start(night)
            if start is None:
                raise LayoutError("no session_*.json nor segment: the date of the night is unknown (--name or --keep-name)")
            after = night_name(start, tz)
    if after != before and os.path.lexists(os.path.join(os.path.dirname(os.path.abspath(night)), after)):
        raise LayoutError("%s already exists next to %s: --name gives another name" % (after, before))
    return {"migration": "layout 1 to layout 2 (docs/users/night-layout.md)", "layout_from": 1, "layout_to": LAYOUT,
            "state": "planned", "started": None, "finished": None, "time_zone": str(tz),
            "folder_before": before, "folder_after": after, "mkdirs": mkdirs, "moves": moves,
            "rewritten": rewritten, "removed": removed, "left": left, "notes": notes}


def absolute_paths(night, p):
    """{file: [paths]} of the paths of a machine still written in the text files of the night once migrated (the
    files the plan rewrites or removes are read as they will be). The segment .csv files are not read."""
    rewritten = {k: v["after"] for k, v in p["rewritten"].items()}
    out = {}
    for d, _dirs, files in os.walk(night):
        for f in files:
            rel = os.path.relpath(os.path.join(d, f), night).replace(os.sep, "/")
            if not f.endswith(TEXT_EXT) or SEGMENT_RE.match(f) or f == JOURNAL:
                continue
            new = rel
            for a, b in p["moves"]:
                if rel == a or rel.startswith(a + "/"):
                    new = b + rel[len(a):]
                    break
            if new in p["removed"]:
                continue
            text = rewritten.get(new)
            if text is None:
                try:
                    if os.path.getsize(os.path.join(d, f)) > 64 << 20:
                        continue
                    text = read_text(os.path.join(d, f))
                except OSError:
                    continue
            found = sorted(set(ABS_PATH_RE.findall(text)))
            if found:
                out[new] = found
    return out


# ---------------------------------------------------------------------------------------------------------------- #
# Doing it, undoing it
# ---------------------------------------------------------------------------------------------------------------- #

def write_atomic(path, text):
    tmp = path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(text.encode("utf-8", "surrogateescape"))
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def save_journal(night, j):
    write_atomic(os.path.join(night, JOURNAL), json.dumps(j, indent=1, ensure_ascii=False) + "\n")


def load_journal(night):
    try:
        with open(os.path.join(night, JOURNAL), encoding="utf-8", errors="surrogateescape") as f:
            return json.load(f)
    except FileNotFoundError:
        return None
    except ValueError as e:
        raise LayoutError("%s is not readable (%s): nothing done" % (JOURNAL, e)) from None


def now_iso():
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def apply(night, j, say=print):
    """Does what the journal says, from where it stopped: the moves not done yet, the rewrites, the removals, then the
    name of the folder. Returns the path of the night (renamed or not)."""
    if j["state"] == "planned":
        j["state"], j["started"] = "started", now_iso()
        save_journal(night, j)                       # the whole plan is on the disk before the first change
    for d in j["mkdirs"]:
        os.makedirs(os.path.join(night, d), exist_ok=True)
    done = 0
    for a, b in j["moves"]:
        pa, pb = os.path.join(night, a), os.path.join(night, b)
        if os.path.lexists(pb) and not os.path.lexists(pa):
            continue                                 # done before an interruption
        if os.path.lexists(pb):
            raise LayoutError("%s and %s both exist: stopped (the journal %s says what was done)" % (a, b, JOURNAL))
        os.rename(pa, pb)
        done += 1
    for rel, t in j["rewritten"].items():
        p = os.path.join(night, rel)
        if read_text(p) != t["after"]:
            write_atomic(p, t["after"])
    for rel in j["removed"]:
        p = os.path.join(night, rel)
        if os.path.exists(p):
            os.remove(p)
    j["state"], j["finished"] = "done", now_iso()
    save_journal(night, j)
    os.sync()
    say("  %d moved, %d rewritten, %d removed" % (done, len(j["rewritten"]), len(j["removed"])))
    return rename_folder(night, j["folder_after"], say)


def rename_folder(night, name, say=print):
    night = os.path.abspath(night)
    if os.path.basename(night) == name:
        return night
    new = os.path.join(os.path.dirname(night), name)
    if os.path.lexists(new):
        raise LayoutError("%s already exists: the folder keeps its name %s" % (new, os.path.basename(night)))
    os.rename(night, new)
    say("  folder renamed: %s -> %s" % (os.path.basename(night), name))
    return new


def undo(night, say=print):
    """Puts back the night as it was before the migration, from its journal; the journal is removed last."""
    j = load_journal(night)
    if j is None:
        raise LayoutError("no %s: this night was not migrated by night.py (nothing to undo)" % JOURNAL)
    night = rename_folder(night, j["folder_before"], say)
    for rel, text in j["removed"].items():
        p = os.path.join(night, rel)
        if not os.path.exists(p) and os.path.isdir(os.path.dirname(p)):
            write_atomic(p, text)
    for rel, t in j["rewritten"].items():
        p = os.path.join(night, rel)
        if os.path.exists(p) and read_text(p) != t["before"]:
            write_atomic(p, t["before"])
    back = 0
    for a, b in reversed(j["moves"]):
        pa, pb = os.path.join(night, a), os.path.join(night, b)
        if os.path.lexists(pb) and not os.path.lexists(pa):
            os.rename(pb, pa)
            back += 1
    for d in sorted(j["mkdirs"], key=lambda x: -x.count("/")):
        try:
            os.rmdir(os.path.join(night, d))
        except OSError:
            pass
    os.remove(os.path.join(night, JOURNAL))
    os.sync()
    say("  %d moved back, %d restored, %d written again; layout 1" % (back, len(j["rewritten"]), len(j["removed"])))
    return night


# ---------------------------------------------------------------------------------------------------------------- #
# night.py migrate
# ---------------------------------------------------------------------------------------------------------------- #

def describe_plan(night, p, verbose, say=print):
    groups = {}
    for a, b in p["moves"]:
        d = os.path.dirname(b) or b
        groups.setdefault(b if b == METEOR_CLIPS else d, []).append(a)
    say("  folder: %s -> %s%s" % (p["folder_before"], p["folder_after"],
                                  "" if p["folder_before"] != p["folder_after"] else " (unchanged)"))
    say("  time zone of the site: %s" % p["time_zone"])
    for d in sorted(groups):
        names = groups[d]
        kinds = sorted({re.sub(r"\d{8}_\d{6}(\.\d+)?|\d+", "*", os.path.basename(n)) for n in names})
        say("  %-22s <- %5d  %s" % (d + "/", len(names), ", ".join(kinds[:6]) + (" ..." if len(kinds) > 6 else "")))
        if verbose:
            for n in names:
                say("        %s" % n)
    for rel, t in p["rewritten"].items():
        old, new = json.loads(t["before"]), json.loads(t["after"])
        diff = ["%s: %r -> %r" % (k, old.get(k), new.get(k)) for k in new if old.get(k) != new.get(k)]
        say("  rewritten %s: %s" % (rel, "; ".join(diff)))
    if p["removed"]:
        say("  removed: %d log_path.txt (a folder of the internal disk; kept in the journal)" % len(p["removed"]))
        if verbose:
            for rel, text in p["removed"].items():
                say("        %s: %s" % (rel, text.strip()))
    for n in p["notes"]:
        say("  (WW) %s" % n)
    if p["left"]:
        say("  left where it is (not part of layout 2): %s" % ", ".join(p["left"]))
    found = absolute_paths(night, p)
    if found:
        say("  paths of a machine still written in the night (left as they are):")
        for rel, paths in sorted(found.items()):
            say("        %s: %s" % (rel, ", ".join(paths[:3]) + (" (+%d)" % (len(paths) - 3) if len(paths) > 3 else "")))


def migrate_one(night, a, say=print):
    night = os.path.abspath(night.rstrip("/"))
    if not os.path.isdir(night):
        raise LayoutError("not a folder")
    j = load_journal(night)
    if a.undo:
        if not a.dry_run:
            check_free(night, a.force, j)
        if j is None:
            raise LayoutError("no %s: this night was not migrated by night.py (nothing to undo)" % JOURNAL)
        if a.dry_run:
            say("  would undo the migration of %s (%d moves): %s -> %s" % (j.get("finished") or j.get("started"),
                len(j["moves"]), j["folder_after"], j["folder_before"]))
            return night
        return undo(night, say)
    if j is not None and j["state"] == "done":
        if os.path.basename(night) != j["folder_after"] and not a.dry_run:
            return rename_folder(night, j["folder_after"], say)
        say("  already in layout 2 (migrated %s): nothing to do" % j["finished"])
        return night
    if j is not None:                                # interrupted: finish it
        say("  migration interrupted (started %s): it goes on from where it stopped" % j["started"])
        if a.dry_run:
            return night
        check_free(night, a.force, j)
        return apply(night, j, say)
    if layout_of(night) == 2:
        say("  already in layout 2: nothing to do")
        return night
    p = plan(night, zone(a.tz), a.name, a.keep_name)
    describe_plan(night, p, a.verbose, say)
    if a.dry_run:
        say("  dry run: nothing changed")
        return night
    check_free(night, a.force)
    return apply(night, p, say)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="night.py", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("migrate", help="layout 1 to layout 2 (renames only, on the same disk); --undo goes back",
                       description="Moves the files of a night recorded in layout 1 into the folders of layout 2 and "
                                   "renames the night after its date. Renames only: no copy, the segments are not read.")
    m.add_argument("nights", nargs="+", metavar="NIGHT")
    m.add_argument("-n", "--dry-run", action="store_true", help="say what would be done, change nothing")
    m.add_argument("--undo", action="store_true", help="put the night back in layout 1, from its journal")
    m.add_argument("--tz", help="time zone of the site, for the name of the night (default: the one of this machine)")
    m.add_argument("--name", help="the new name of the folder (default: the date of its evening, YYYY-MM-DD)")
    m.add_argument("--keep-name", action="store_true", help="do not rename the folder")
    m.add_argument("--force", action="store_true", help="even if files of the night changed in the last 2 minutes")
    m.add_argument("-v", "--verbose", action="store_true", help="list every move")
    a = ap.parse_args(argv)
    if a.name and len(a.nights) > 1:
        ap.error("--name: one night at a time")
    rc = 0
    for night in a.nights:
        print("%s:" % night)
        try:
            migrate_one(night, a)
        except LayoutError as e:
            print("  (EE) %s" % e)
            rc = 1
        except OSError as e:
            print("  (EE) %s: stopped; %s in the night says what was done (run again to finish, or --undo)"
                  % (e, JOURNAL))
            rc = 1
    return rc
