"""The folder of a night: its layout 3 (docs/users/night-layout.md), its name, and the migrations of a night recorded
in layout 1 (every file at the root) or 2 (the folders of one camera at the root) to layout 3. tools/night.py of
MeteorLink is its command line:

    tools/night.py migrate --dry-run NIGHT    what would be done: moves, files rewritten, the new name, what is left
    tools/night.py migrate NIGHT              does it
    tools/night.py migrate --undo NIGHT       puts the night back as it was, from its journal

Layout 3: a night (the folder named after the date of its evening) holds night.json and one folder per camera, named
after the camera (its name in Campaign); the folder of a camera holds recording/, acquisition/, config/, time/, fmdt/,
ground_truth/: what layout 2 had at the root of the night. Every reader of a recording works on the folder of a camera
(layout.Paths), as it did on a night of layout 2, which is still read as it is.

Layout 2 to layout 3: every entry of the night moves into <night>/<camera>/ (renames, on the same disk), night.json is
written; the journal layout3_migration.json at the root of the night lets --undo put it back. A night of layout 1 goes
first to layout 2 (below), then to layout 3.

A migration only renames, on the same disk: no file is copied, the segments are never read. Before the first change it
writes the whole plan into the journal layout_migration.json at the root of the night, with the former content of
every file it rewrites or removes (small files: the session_*.json, the log_path.txt), so that --undo gives back the
night byte for byte. Interrupted (power cut, error), it can be run again: it finishes what the journal says, or
--undo goes back.

What changes, from layout 1:
    seg_*.binz, seg_*.bin, seg_*.csv                      -> recording/
    session_*.json, summary_*.txt, acquisition.log       -> acquisition/
    *.pfs                                                 -> config/
    gps_*.json, gps.log, gps.csv, chrony_*.txt, chrony_*.csv, clock_sync.csv  -> time/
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
import copy
import datetime as dt
import fnmatch
import json
import os
import re
import time

from meteorlink.recording import host
from meteorlink.recording import removed

LAYOUT = 2                 # the folder of a camera (and a night of layout 2: the folder of its only camera)
NIGHT_LAYOUT = 3           # a night: night.json and a folder per camera
JOURNAL = "layout_migration.json"
MANIFEST = "night.json"
CAMPAIGN_MAX = 80        # characters of the name of a campaign (night.json)
JOURNAL3 = "layout3_migration.json"
CAMERA_NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9 _.-]{0,39}")   # as meteorlink/campaign/camnames.py
RESERVED = {MANIFEST, JOURNAL, JOURNAL3, "readme.md"}               # names that are not a camera (case ignored)
RECORDING, ACQUISITION, CONFIG, TIME, CALIBRATION = "recording", "acquisition", "config", "time", "calibration"
FMDT_LIVE, METEOR_CLIPS, GROUND_TRUTH = "fmdt/live", "fmdt/meteor_clips", "ground_truth"
FMDT_CATCHUP = "fmdt/catchup"   # the second looks of FMDT at what it did not see (recording/catchup.py): <launch>_c<k>/
NIGHT_STARTS_HOUR = 8      # local time: before 08:00 a night still belongs to the evening before (night_name)
RECENT_S = 120             # a file changed less than this ago: the night may still be written (refused without --force)
PROC = "/proc"             # Linux: the processes that hold a file of the night (the tests give another folder)

ROOT_FILES = (   # (pattern of a file at the root of a layout 1 night, its folder in layout 2)
    (r"seg_.+\.(binz|bin|mkv|csv)", RECORDING),
    (r"session_.+\.json|summary_.+\.txt|acquisition\.log", ACQUISITION),
    (r".+\.pfs", CONFIG),
    (r"gps_.+\.json|gps\.log|gps\.csv|chrony_.+\.(txt|csv)|clock_sync\.csv", TIME),
    (r"fmdt_index\.csv", FMDT_LIVE),
    (r"ground_truth(\.history)?\.jsonl?", GROUND_TRUTH),
)
RUN_RE = re.compile(r".+_run_\d+")
SESSION_RE = re.compile(r"session_(\d{8}_\d{6})")
SEGMENT_RE = re.compile(r"seg_(\d{8}_\d{6})")
ABS_PATH_RE = re.compile(r"(?<![\w.~])/(?:home|run|media|mnt|Users|tmp|Volumes|var|opt|srv|data|dev/shm)/[^\s\"',;)]*")
TEXT_EXT = (".json", ".jsonl", ".txt", ".csv", ".log", ".md")
LOOKED_S = 1.0             # Paths.looked(): how long a folder that was listed is not listed again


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
        p.fmdt_index, p.gt_file, p.removed                                               (files)
        p.catchup         the folder of the second looks of FMDT (catchup.py; made by the keeper that asks for one)
        p.events          the folder of the events (events.py) and of the register of the segments removed
        p.sessions(), p.run_dirs(), p.clip_files()                                       (what is in them now)
        p.looked()        the same folders for one request: each is listed once, however many times it is asked
    """
    _seen = None   # folder -> (when it was listed, its entries), for the paths looked() gives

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
        self.catchup = os.path.join(night, *FMDT_CATCHUP.split("/"))
        self.gt_file = os.path.join(self.ground_truth, "ground_truth.json")
        self.events = os.path.join(night, removed.FOLDER)
        self.removed = os.path.join(self.events, removed.FILE)   # (the register of the segments removed)

    def sessions(self, names=None):
        """The session_*.json of the night, sorted by name (time). names: what the acquisition folder holds, for who
        listed it already."""
        try:
            return sorted(os.path.join(self.acquisition, n) for n in (os.listdir(self.acquisition) if names is None else names)
                          if n.startswith("session_") and n.endswith(".json"))
        except OSError:
            return []

    def looked(self):
        """These folders for one request, which asks several times for the runs and for the clips: each folder is
        listed once, and again when the listing is more than LOOKED_S old (the request waited for another one).
        A listing takes 0.2 to 0.5 ms on the disk of a Raspberry Pi 5 that records, now and then a hundred times
        more, and a request of the page that follows a night made 9 of them. Not to be kept from one request to the
        next: what comes later is not seen."""
        p = copy.copy(self)
        p._seen = {}
        return p

    def entries(self, folder, pattern="*"):
        """The entries of a folder whose name matches, as os.scandir gives them (name, path, is_dir()), in no order;
        none when it cannot be listed. As glob does, a pattern that does not start with a dot matches no hidden name."""
        had = self._seen.get(folder) if self._seen is not None else None
        if had is None or time.monotonic() - had[0] > LOOKED_S:
            try:
                with os.scandir(folder) as it:
                    had = (time.monotonic(), {e.name: e for e in it})
            except OSError:
                had = (time.monotonic(), {})
            if self._seen is not None:
                self._seen[folder] = had
        hidden = pattern.startswith(".")
        return [had[1][n] for n in fnmatch.filter(had[1], pattern) if hidden or not n.startswith(".")]

    def run_dirs(self, launch="*"):
        """The folders of the FMDT runs of the night (<launch>_run_<n>), sorted by name."""
        return sorted(e.path for e in self.entries(self.runs, launch + "_run_*") if is_dir(e))

    def tracks_files(self):
        """[(tracks.txt of a run, its size)] of the runs of the night that have one, sorted: a run that has ended."""
        out = []
        for e in self.entries(self.runs):
            if is_dir(e):
                p = os.path.join(e.path, "tracks.txt")
                try:
                    out.append((p, os.path.getsize(p)))
                except OSError:
                    pass
        return sorted(out)

    def clip_files(self, pattern="*.mp4"):
        return sorted(e.path for e in self.entries(self.clips, pattern))


def is_dir(entry):
    """An entry of os.scandir is a folder (or a link to one), as os.path.isdir says it: no error. From what the listing
    gave when the file system says the kind of each entry, so without looking at the entry itself."""
    try:
        return entry.is_dir()
    except OSError:
        return False


def is_layout2(path):
    """True for the folder of a camera (a night of layout 2): its recording/ folder, or the journal of its migration."""
    return os.path.isdir(os.path.join(path, RECORDING)) or os.path.isfile(os.path.join(path, JOURNAL))


def is_night3(path):
    """True for a night of layout 3: its night.json, or the journal of its migration to layout 3 (a folder that only
    holds nights of layout 2, the folder of the nights, is not one)."""
    return os.path.isfile(os.path.join(path, MANIFEST)) or os.path.isfile(os.path.join(path, JOURNAL3))


def cameras_of(night):
    """The folders of the cameras of a night of layout 3, sorted by name ([] for any other folder)."""
    if not is_night3(night):
        return []
    try:
        names = sorted(os.listdir(night))
    except OSError:
        return []
    return [os.path.join(night, n) for n in names if os.path.isdir(os.path.join(night, n)) and is_layout2(os.path.join(night, n))]


def recordings_of(folder):
    """The folders of recordings in a folder: the cameras of a night of layout 3, else the folder itself."""
    return cameras_of(folder) or [folder]


def label(folder):
    """The name of a recording as people read it: <night>/<camera> for the folder of a camera of a night of layout 3,
    else the name of the folder."""
    folder = os.path.normpath(os.path.abspath(folder))
    parent = os.path.dirname(folder)
    if is_layout2(folder) and is_night3(parent):
        return "%s/%s" % (os.path.basename(parent), os.path.basename(folder))
    return os.path.basename(folder)


def camera_name_error(name):
    """Why a name cannot be the folder of a camera ('' when it can)."""
    if not isinstance(name, str) or not CAMERA_NAME_RE.fullmatch(name):
        return "a name of 1 to 40 letters, digits, space _ . -, beginning with a letter or a digit"
    if name.strip() != name or name.endswith("."):
        return "no space at its end, no dot at its end"
    if name.lower() in RESERVED or name.lower() in (RECORDING, ACQUISITION, CONFIG, TIME, CALIBRATION, "fmdt", GROUND_TRUTH):
        return "%s is a name of the layout of a night" % name
    return ""


def campaign_name(v):
    """(the name of a campaign as it is kept, why not): a line of 80 characters at most, None for none."""
    if v is None:
        return None, ""
    if not isinstance(v, str):
        return None, "the name of the campaign is a text"
    v = " ".join(v.split())
    if len(v) > CAMPAIGN_MAX:
        return None, "the name of the campaign is %d characters at most" % CAMPAIGN_MAX
    if any(ord(c) < 32 or ord(c) == 127 for c in v):
        return None, "the name of the campaign holds a character that cannot be shown"
    return v or None, ""


def manifest(night):
    """night.json of a night as a dict, {} when it is not there or cannot be read."""
    try:
        with open(os.path.join(night, MANIFEST)) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def write_manifest(night, campaign=None):
    """Writes night.json in the folder of a night of layout 3 when it is not there (the folder is made). campaign: the
    name of the campaign the night is part of, given at the start; the file that is there is written again only to
    hold a name it does not hold (the last one given stays: a name typed wrong is put right by the next start), its
    other keys kept. No name given changes nothing."""
    p = os.path.join(night, MANIFEST)
    campaign = campaign_name(campaign)[0]
    doc = {"layout": NIGHT_LAYOUT, "night": os.path.basename(os.path.normpath(night)),
           "about": "a night of MeteorLink: a folder per camera (docs/users/night-layout.md)"}
    if os.path.isfile(p):
        old = manifest(night)
        if not campaign or not old or old.get("campaign") == campaign:
            return   # (a file that cannot be read is left as it is)
        doc = old
    os.makedirs(night, exist_ok=True)
    if campaign:
        doc["campaign"] = campaign
    text = json.dumps(doc, indent=1, ensure_ascii=False) + "\n"
    tmp = "%s.%d.tmp" % (p, os.getpid())   # the runners of two cameras may write it at the same moment: a file each
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, p)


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
    """3, 2, 1, or None when the folder is not a night."""
    if is_night3(night):
        return 3
    names = set(os.listdir(night))
    if JOURNAL in names or os.path.isdir(os.path.join(night, RECORDING)):
        return 2
    if any(SEGMENT_RE.match(n) or SESSION_RE.match(n) for n in names):
        return 1
    return None


def first_start(night):
    """UTC datetime of the first session of the night (its session_*.json, else its first segment), None if none."""
    best = None
    subs = [os.path.join(os.path.basename(c), s) for c in cameras_of(night) for s in (ACQUISITION, RECORDING)]
    for sub in ["", ACQUISITION, RECORDING] + subs:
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
    now, out, ours = time.time(), [], set(ours) | {JOURNAL, JOURNAL + ".tmp", JOURNAL3, JOURNAL3 + ".tmp", MANIFEST}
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


def ours_of(journal, prefix=""):
    """The files a migration to layout 2 wrote itself, relative to the night (prefix: the folder of its camera)."""
    j = journal or {}
    return [prefix + k for k in list(j.get("rewritten", {})) + list(j.get("removed", {}))] + \
        ([prefix + JOURNAL, prefix + JOURNAL + ".tmp"] if prefix else [])


def check_free(night, force, journal=None, ours=()):
    users = users_of(night)
    if users:
        raise LayoutError("in use by %s: stop them first (an acquisition, FMDT, a replay, a shell in the folder...)"
                          % ", ".join("%s (pid %d)" % (c, p) for p, c in users))
    recent = recent_changes(night, ours=ours_of(journal) + list(ours))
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
    closed = host.refusal(new)   # (a new name changes the folder above, which may be read only when the night is not)
    if closed:
        raise LayoutError("%s: the folder keeps its name %s" % (closed, os.path.basename(night)))
    os.rename(night, new)
    say("  folder renamed: %s -> %s" % (os.path.basename(night), name))
    return new


def undo(night, say=print):
    """Puts back the night as it was before the migration, from its journal; the journal is removed last."""
    j = load_journal(night)
    if j is None:
        raise LayoutError("no %s: this night was not migrated by tools/night.py (nothing to undo)" % JOURNAL)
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
# Layout 2 to layout 3: the night becomes the folder of its camera, in a night
# ---------------------------------------------------------------------------------------------------------------- #

def camera_of_night(night):
    """The name of the camera of a night of layout 2, as Campaign wrote it (config/camera.json), else None."""
    try:
        with open(os.path.join(night, CONFIG, "camera.json")) as f:
            name = (json.load(f) or {}).get("name")
    except (OSError, ValueError, AttributeError):
        return None
    return name if isinstance(name, str) and not camera_name_error(name) else None


def plan3(night, camera):
    """What the migration of a night of layout 2 to layout 3 does, as its journal holds it. Nothing is changed."""
    if layout_of(night) != 2:
        raise LayoutError("not a night in layout 2")
    camera = camera or camera_of_night(night)
    if not camera:
        raise LayoutError("which camera recorded it? --camera NAME (its name in Campaign, the name of its folder)")
    why = camera_name_error(camera)
    if why:
        raise LayoutError("camera name %r: %s" % (camera, why))
    names = sorted(n for n in os.listdir(night) if n not in (JOURNAL3, JOURNAL3 + ".tmp"))
    if any(n.lower() == camera.lower() for n in names):
        raise LayoutError("%s already exists in the night: another name (--camera)" % camera)
    if MANIFEST in names:
        raise LayoutError("%s already exists in a night of layout 2: look at it first" % MANIFEST)
    return {"migration": "layout 2 to layout 3 (docs/users/night-layout.md)", "layout_from": 2, "layout_to": NIGHT_LAYOUT,
            "state": "planned", "started": None, "finished": None, "camera": camera,
            "moves": [[n, camera + "/" + n] for n in names]}


def save_journal3(night, j):
    write_atomic(os.path.join(night, JOURNAL3), json.dumps(j, indent=1, ensure_ascii=False) + "\n")


def load_journal3(night):
    try:
        with open(os.path.join(night, JOURNAL3), encoding="utf-8", errors="surrogateescape") as f:
            return json.load(f)
    except FileNotFoundError:
        return None
    except ValueError as e:
        raise LayoutError("%s is not readable (%s): nothing done" % (JOURNAL3, e)) from None


def apply3(night, j, say=print):
    """Does what the journal of a migration to layout 3 says, from where it stopped."""
    if j["state"] == "planned":
        j["state"], j["started"] = "started", now_iso()
        save_journal3(night, j)
    os.makedirs(os.path.join(night, j["camera"]), exist_ok=True)
    done = 0
    for a, b in j["moves"]:
        pa, pb = os.path.join(night, a), os.path.join(night, b)
        if os.path.lexists(pb) and not os.path.lexists(pa):
            continue
        if os.path.lexists(pb):
            raise LayoutError("%s and %s both exist: stopped (the journal %s says what was done)" % (a, b, JOURNAL3))
        os.rename(pa, pb)
        done += 1
    write_manifest(night)
    j["state"], j["finished"] = "done", now_iso()
    save_journal3(night, j)
    os.sync()
    say("  %d moved into %s/; %s written: layout 3" % (done, j["camera"], MANIFEST))
    return night


def undo3(night, say=print):
    """Puts a night migrated to layout 3 back in layout 2, from its journal; the journal is removed last."""
    j = load_journal3(night)
    if j is None:
        raise LayoutError("no %s: this night was not migrated to layout 3 by tools/night.py (nothing to undo)" % JOURNAL3)
    others = [n for n in os.listdir(night) if n not in (j["camera"], MANIFEST, JOURNAL3)]
    if others:
        raise LayoutError("the night holds more than its camera %s now (%s): put them elsewhere first"
                          % (j["camera"], ", ".join(sorted(others)[:5])))
    moved = {b.split("/", 1)[1] for _a, b in j["moves"]}
    try:
        new = sorted(n for n in os.listdir(os.path.join(night, j["camera"])) if n not in moved)
    except OSError:
        new = []
    if new:   # written in the folder of the camera since the migration (ground_truth/ from Replay): nothing moved
        raise LayoutError("%s/ holds what was written since the migration (%s): it would be left behind; move it out "
                          "first, or keep layout 3 (nothing done)" % (j["camera"], ", ".join(new[:5])))
    back = 0
    for a, b in reversed(j["moves"]):
        pa, pb = os.path.join(night, a), os.path.join(night, b)
        if os.path.lexists(pb) and not os.path.lexists(pa):
            os.rename(pb, pa)
            back += 1
    try:
        os.rmdir(os.path.join(night, j["camera"]))
    except OSError:
        raise LayoutError("%s/ is not empty: files written in it since the migration stay there" % j["camera"]) from None
    if os.path.exists(os.path.join(night, MANIFEST)):
        os.remove(os.path.join(night, MANIFEST))
    os.remove(os.path.join(night, JOURNAL3))
    os.sync()
    say("  %d moved back from %s/; layout 2" % (back, j["camera"]))
    return night


# ---------------------------------------------------------------------------------------------------------------- #
# tools/night.py migrate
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
    """Layout 1 or 2 to layout 3 (a night of layout 1 goes through layout 2); --undo goes back one layout."""
    night = os.path.abspath(night.rstrip("/"))
    if not os.path.isdir(night):
        raise LayoutError("not a folder")
    if not a.dry_run:
        host.announce(night)       # said first, asked second: the night is not marked read only while it is moved
        closed = host.refusal(night, tree=True)   # (the night, and every folder inside it: all of it is moved)
        if closed:   # (whatever --force: the mark is the operator's)
            raise LayoutError(closed)
    j3 = load_journal3(night)
    if a.undo and j3 is not None:
        if a.dry_run:
            say("  would put back in layout 2 (%d entries out of %s/)" % (len(j3["moves"]), j3["camera"]))
            return night
        check_free(night, a.force, ours=ours_of(load_journal(os.path.join(night, j3["camera"])), j3["camera"] + "/"))
        return undo3(night, say)
    if not a.undo and j3 is not None:
        if j3["state"] == "done":
            say("  already in layout 3 (migrated %s): nothing to do" % j3["finished"])
            return night
        say("  migration to layout 3 interrupted (started %s): it goes on from where it stopped" % j3["started"])
        if a.dry_run:
            return night
        check_free(night, a.force, load_journal(night),
                   ours_of(load_journal(os.path.join(night, j3["camera"])), j3["camera"] + "/"))
        return apply3(night, j3, say)
    if not a.undo and is_night3(night):
        say("  already in layout 3: nothing to do")
        return night
    j2 = load_journal(night)
    if not a.undo and layout_of(night) == 2 and (j2 is None or (j2["state"] == "done" and os.path.basename(night) == j2["folder_after"])):
        p = plan3(night, a.camera)
        say("  layout 2 -> 3: %d entries into %s/, %s written" % (len(p["moves"]), p["camera"], MANIFEST))
        if a.dry_run:
            say("  dry run: nothing changed")
            return night
        check_free(night, a.force, j2)
        return apply3(night, p, say)
    if not a.undo and not a.dry_run and not a.camera and layout_of(night) == 1 and camera_of_night(night) is None:
        raise LayoutError("which camera recorded it? --camera NAME (its name in Campaign, the name of its folder in "
                          "layout 3); nothing done")
    night = migrate_one2(night, a, say)
    if a.undo or a.dry_run or layout_of(night) != 2:
        if a.dry_run and not a.undo:
            cam = a.camera or "?"
            say("  then layout 2 -> 3: everything into %s/ (--camera NAME)%s" % (cam, "" if a.camera else ": which camera?"))
        return night
    p = plan3(night, a.camera)
    say("  layout 2 -> 3: %d entries into %s/, %s written" % (len(p["moves"]), p["camera"], MANIFEST))
    return apply3(night, p, say)


def migrate_one2(night, a, say=print):
    """Layout 1 to layout 2 (and its --undo)."""
    j = load_journal(night)
    if a.undo:
        if not a.dry_run:
            check_free(night, a.force, j)
        if j is None:
            raise LayoutError("no %s: this night was not migrated by tools/night.py (nothing to undo)" % JOURNAL)
        if a.dry_run:
            say("  would undo the migration of %s (%d moves): %s -> %s" % (j.get("finished") or j.get("started"),
                len(j["moves"]), j["folder_after"], j["folder_before"]))
            return night
        return undo(night, say)
    if j is not None and j["state"] == "done":
        if os.path.basename(night) != j["folder_after"] and not a.dry_run:
            return rename_folder(night, j["folder_after"], say)
        say("  in layout 2 (migrated %s)" % j["finished"])
        return night
    if j is not None:                                # interrupted: finish it
        say("  migration interrupted (started %s): it goes on from where it stopped" % j["started"])
        if a.dry_run:
            return night
        check_free(night, a.force, j)
        return apply(night, j, say)
    if layout_of(night) == 2:
        return night
    p = plan(night, zone(a.tz), a.name, a.keep_name)
    describe_plan(night, p, a.verbose, say)
    if a.dry_run:
        say("  dry run: nothing changed")
        return night
    if p["folder_after"] != p["folder_before"]:   # asked before the first move: refused at the end, the night would
        closed = host.refusal(os.path.join(os.path.dirname(night), p["folder_after"]))   # stay between two layouts
        if closed:
            raise LayoutError("the night cannot be named %s (%s); --keep-name leaves its folder its name; nothing done"
                              % (p["folder_after"], closed))
    check_free(night, a.force)
    return apply(night, p, say)


def main(argv=None):
    ap = argparse.ArgumentParser(prog="tools/night.py", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("migrate", help="layout 1 or 2 to layout 3 (renames only, on the same disk); --undo goes back",
                       description="Moves the files of a night of layout 1 into the folders of layout 2 and renames the "
                                   "night after its date, then moves them into the folder of its camera (layout 3). "
                                   "Renames only: no copy, the segments are not read.")
    m.add_argument("nights", nargs="+", metavar="NIGHT")
    m.add_argument("-n", "--dry-run", action="store_true", help="say what would be done, change nothing")
    m.add_argument("--undo", action="store_true", help="put the night back in the layout before, from its journal "
                                                        "(3 to 2; run again: 2 to 1)")
    m.add_argument("--camera", help="the name of the camera of the night, the name of its folder (default: the one "
                                    "written in config/camera.json)")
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


# A night whose FMDT writes no clip (the preset says so: the Viewer shows the meteors anyway): the meteors found are
# counted from what FMDT says of each frame, "Tracks = ['meteor': N, ...]", the last line of stderr.log of each run.
_METEORS_RE = re.compile(rb"'meteor': *(\d+)")


_WRITES_CLIPS, _ENDED_COUNT = {}, {}   # run folder -> answer: a command never changes, nor the count of a run that ended


def run_writes_clips(run_dir):
    """This run of FMDT was started with clips (its command.txt); True when it cannot be read: the nights of before."""
    if run_dir not in _WRITES_CLIPS:
        try:
            with open(os.path.join(run_dir, "command.txt")) as f:
                _WRITES_CLIPS[run_dir] = "--vid-ext-path" in f.read()
        except OSError:
            return True
        if len(_WRITES_CLIPS) > 20000:
            _WRITES_CLIPS.clear()
    return _WRITES_CLIPS[run_dir]


def run_meteor_count(run_dir):
    """Tracks FMDT calls meteors in this run so far (those still going on included), or None when it said nothing."""
    try:
        with open(os.path.join(run_dir, "stderr.log"), "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - 65536))   # the last status line, even under the errors FMDT may end with
            found = _METEORS_RE.findall(f.read())
    except OSError:
        return None
    return int(found[-1]) if found else None


def run_order(name):
    """Sorts the runs of a night as they were made: "<launch>_run_<n>" by launch, then by n as a number (run_10 after
    run_9: a night whose FMDT is restarted every hour has more than nine)."""
    launch, _, n = name.rpartition("_run_")
    return (launch, int(n)) if n.isdigit() else (name, 0)


def meteors_without_clips(out):
    """{run folder name: meteors counted} for the runs of this night that write no clip. Only the last run may still
    be going on: the others are read once."""
    runs = Paths(out).runs
    try:
        names = sorted((n for n in os.listdir(runs) if "_run_" in n), key=run_order)
    except OSError:
        return {}
    res = {}
    for i, n in enumerate(names):
        d = os.path.join(runs, n)
        if run_writes_clips(d):
            continue
        if i < len(names) - 1:
            if d not in _ENDED_COUNT:
                _ENDED_COUNT[d] = run_meteor_count(d) or 0
            res[n] = _ENDED_COUNT[d]
        else:
            res[n] = run_meteor_count(d) or 0
    return res
