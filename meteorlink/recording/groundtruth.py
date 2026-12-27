"""Ground truth of the meteor dashboard: objects labelled by a person on the replay timeline.

One JSON file per store, written atomically (temporary file + rename), with a copy on the internal disk and an
append-only history (<name>.history.jsonl) that makes every change undoable:
  - a night:          <camera folder>/ground_truth/ground_truth.json (layout.Paths.gt_file; at the root of a night of
                      layout 1)                               (frames located by raw segment + frame in segment + UTC)
  - the demo videos:  <state dir>/ground_truth/demo_videos.json   (frames located by video name + frame in video)

An entry is a time window (first and last frame) and two points (where the object is on the first and on the last
frame), with a class. Nothing written by FMDT is ever modified. Standard library only.

Who did it: when the name of the person is known (the operator logged in on the dashboard), a label carries `author`
(who saved it last) and `created_by` (who made it), and every line of the history carries `author` (who made that
change, an undo included). Labels and history lines written before the names existed have none: they stay valid.
"""

import json
import os
import shutil
import threading
import time
import uuid

CLASSES = ["meteor", "false positive", "plane", "satellite", "star", "other"]  # keys 1-6 in this order
FORMAT = "meteor-dashboard-ground-truth"


def now_utc():
    """The current time as ISO 8601 UTC to the second, as written in the files and their history."""
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


class ReadOnly(Exception):
    """The labels are in a folder that is not to be written: nothing was changed, on the disk or in memory."""


class Store:
    """The labels of one file (a night, or the demo videos) and their history: every change is written at once,
    under a lock, and can be undone. backup: a second copy of the file and of its history (the internal disk);
    header: keys written at the top of the file. Get one with store(), which gives the same object for the same path.
    may_write: a function asked before each change (None: always yes); when it says no the change is refused
    (ReadOnly) and nothing is written, the backup neither.

    The lock holds within one process only (hence one MeteorLink Campaign per user: core.hold_lock). Two processes
    that write the same file may lose a change: load() reads again what the other wrote, but a change made between
    that read and this write is overwritten."""

    def __init__(self, path, backup=None, header=None, may_write=None):
        self.path, self.backup, self.header, self.may_write = path, backup, header or {}, may_write
        self.lock = threading.RLock()
        self.entries, self.sig = [], None
        self.next_num = 1  # stored number of a label: never given twice, even after a delete (the Viewer shows the rank in time: review.py)

    # --- files ---------------------------------------------------------------------------------------------------- #
    @property
    def history(self):
        """The path of the history: <name>.history.jsonl next to the file."""
        return os.path.splitext(self.path)[0] + ".history.jsonl"

    def _sig(self):
        try:
            st = os.stat(self.path)
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return None

    def load(self):
        """Read the file again when it changed on disk (another dashboard, a copy, an edit by hand)."""
        with self.lock:
            sig = self._sig()
            if sig == self.sig:
                return self.entries
            entries = []
            if sig is not None:
                with open(self.path) as f:
                    j = json.load(f)  # a damaged file raises: it is never silently replaced by an empty one
                entries = [e for e in j.get("entries", []) if isinstance(e, dict) and e.get("id")]
                self.next_num = max(self.next_num, int(j.get("next_num") or 1))
            self.entries, self.sig = entries, sig
            self._number()
            return self.entries

    def _number(self):
        """Every entry has a number; files written before the numbers existed get them in creation order."""
        nums = [e["num"] for e in self.entries if isinstance(e.get("num"), int)]
        self.next_num = max([self.next_num] + [n + 1 for n in nums])
        seen = set()
        for e in self.entries:
            if not isinstance(e.get("num"), int) or e["num"] in seen:
                e["num"] = self.next_num
                self.next_num += 1
            seen.add(e["num"])

    def _open(self):
        """Refuses the change that starts (ReadOnly) when the file is not to be written."""
        if self.may_write is not None and not self.may_write():
            raise ReadOnly("the labels of %s are read only" % self.path)

    def _write(self):
        self._open()   # (asked by each change before it touches anything, and here once more: never a file by mistake)
        self._number()
        doc = {"format": FORMAT, "version": 1, "classes": CLASSES}
        doc.update(self.header)
        doc.update(modified_utc=now_utc(), next_num=self.next_num, entries=self.entries)
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(doc, f, indent=1)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.path)
        self.sig = self._sig()
        if self.backup:
            try:
                os.makedirs(os.path.dirname(self.backup), exist_ok=True)
                shutil.copyfile(self.path, self.backup + ".tmp")
                os.replace(self.backup + ".tmp", self.backup)
            except OSError:
                pass

    def _records(self):
        out = []
        try:
            with open(self.history) as f:
                for line in f:
                    try:
                        out.append(json.loads(line))
                    except ValueError:
                        pass
        except OSError:
            pass
        return out

    def _journal(self, rec):
        rec = dict(rec, seq=(max([r.get("seq", 0) for r in self._records()] or [0]) + 1), time_utc=now_utc())
        line = json.dumps(rec) + "\n"
        targets = [self.history]
        if self.backup:
            targets.append(os.path.splitext(self.backup)[0] + ".history.jsonl")
        for i, p in enumerate(targets):
            try:
                os.makedirs(os.path.dirname(p), exist_ok=True)
                with open(p, "a") as f:
                    f.write(line)
            except OSError:
                if i == 0:
                    raise
        self.last_seq = rec["seq"]

    def _commit(self, rec, author=None):
        """Write the file, then the history line. If the file cannot be written, the change is forgotten."""
        if author:
            rec = dict(rec, author=author)
        try:
            self._write()
        except Exception:
            self.sig = ()  # never equal to a real signature: the next load reads the file again
            raise
        self._journal(rec)

    # --- changes -------------------------------------------------------------------------------------------------- #
    def get(self, eid):
        for e in self.load():
            if e["id"] == eid:
                return e
        return None

    def put(self, entry, author=None):
        """Add (no id) or replace (known id) an entry. author: who does it (None: not known, the entry has no author)."""
        with self.lock:
            self._open()
            self.load()
            entry = dict(entry, modified_utc=now_utc())
            for k in ("author", "created_by"):   # only what this store knows: never a name that came with the entry
                entry.pop(k, None)
            if author:
                entry["author"] = author
            before = None
            if entry.get("id"):
                for i, e in enumerate(self.entries):
                    if e["id"] == entry["id"]:
                        before = e
                        entry.setdefault("created_utc", e.get("created_utc"))
                        if e.get("created_by"):
                            entry["created_by"] = e["created_by"]
                        entry["num"] = e.get("num")
                        self.entries[i] = entry
                        break
                else:
                    raise KeyError("no ground truth entry %s" % entry["id"])
            else:
                entry["id"] = uuid.uuid4().hex[:8]
                entry["num"] = self.next_num
                self.next_num += 1
                entry["created_utc"] = entry["modified_utc"]
                if author:
                    entry["created_by"] = author
                self.entries.append(entry)
            self._commit({"action": "update" if before else "add", "before": before, "after": entry}, author)
            return entry

    def delete(self, eid, author=None):
        with self.lock:
            self._open()
            e = self.get(eid)
            if not e:
                raise KeyError("no ground truth entry %s" % eid)
            self.entries = [x for x in self.entries if x["id"] != eid]
            self._commit({"action": "delete", "before": e, "after": None}, author)
            return e

    def _stacks(self):
        """The history replayed: the changes that can be undone (last = next one) and those that can be redone.
        A new change empties the redo stack; an undo moves a change to it; a redo brings it back."""
        done, redo = [], []
        for r in self._records():
            a = r.get("action")
            if a == "undo":
                for i in range(len(done) - 1, -1, -1):
                    if done[i].get("seq") == r.get("of"):
                        redo.append(done.pop(i))
                        break
            elif a == "redo":
                for i in range(len(redo) - 1, -1, -1):
                    if redo[i].get("seq") == r.get("of"):
                        done.append(redo.pop(i))
                        break
            else:
                done.append(r)
                redo = []
        return done, redo

    def _undoable(self):
        done, _ = self._stacks()
        return done[-1] if done else None

    def _redoable(self):
        _, redo = self._stacks()
        return redo[-1] if redo else None

    def can_undo(self):
        return self._undoable() is not None

    def can_redo(self):
        return self._redoable() is not None

    @staticmethod
    def _expected(r, seq, what):
        """seq: the change the caller means (None: whatever is next). Refused when the history moved meanwhile
        (another page changed the ground truth): never undo / redo something else than what was meant."""
        if not r:
            raise KeyError("nothing to %s" % what)
        if seq is not None and r.get("seq") != seq:
            raise KeyError("the ground truth was changed elsewhere meanwhile: nothing was %s" % ("undone" if what == "undo" else "redone"))

    def _put_back(self, gone, back):
        if gone:
            self.entries = [x for x in self.entries if x["id"] != gone["id"]]
        if back:
            self.entries = [x for x in self.entries if x["id"] != back["id"]] + [back]

    def undo(self, seq=None, author=None):
        """Reverse the most recent change that was not undone yet (the label comes back as it was, with the author it
        had; the history line of the undo carries the one who undid)."""
        with self.lock:
            self._open()
            self.load()
            r = self._undoable()
            self._expected(r, seq, "undo")
            self._put_back(r.get("after"), r.get("before"))
            self._commit({"action": "undo", "of": r["seq"], "undone": r["action"]}, author)
            return r

    def redo(self, seq=None, author=None):
        """Apply again the most recent change that was undone (none left once a new change is made)."""
        with self.lock:
            self._open()
            self.load()
            r = self._redoable()
            self._expected(r, seq, "redo")
            self._put_back(r.get("before"), r.get("after"))
            self._commit({"action": "redo", "of": r["seq"], "redone": r["action"]}, author)
            return r


STORES = {}
STORES_LOCK = threading.Lock()


def store(path, backup=None, header=None, may_write=None):
    """The one Store of path in this process (made at the first call), so that every request shares its lock.
    may_write, when given, replaces the one the store has."""
    with STORES_LOCK:
        s = STORES.get(path)
        if not s:
            s = STORES[path] = Store(path, backup, header, may_write)
        elif may_write is not None:
            s.may_write = may_write
        return s


def fmdt_lines(objs):
    """fmdt-check / fmdt-visu ground truth text: '{otype} {fbeg} {xbeg} {ybeg} {fend} {xend} {yend}' (integers).
    FMDT only knows meteor, star and noise: meteor and star are kept, every other class is written as noise."""
    out = []
    for o in sorted(objs, key=lambda o: o["fbeg"]):
        if any(o.get(k) is None for k in ("xbeg", "ybeg", "xend", "yend")):
            continue  # no position yet
        out.append("%s %d %d %d %d %d %d" % (o["class"] if o["class"] in ("meteor", "star") else "noise", o["fbeg"],
                                             round(o["xbeg"]), round(o["ybeg"]), o["fend"], round(o["xend"]),
                                             round(o["yend"])))
    return "\n".join(out) + ("\n" if out else "")
