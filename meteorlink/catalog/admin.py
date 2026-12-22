"""What the team of the catalog (validators and admins, accounts.CAN) does from the site, written in the catalog
folder, never in the data (docs/users/catalog/administration.md):

- the **audit log**: who did what and when, one JSON line per action, appended only (logs/audit.jsonl in the catalog
  folder). The admin pages read it; nothing rewrites it;
- the **description of a dataset**: the fields a person writes (title, summary, licence, DOI, citation, owners),
  changed in its datasets/<id>.toml without touching the rest of the file (its comments, its tables, the order of
  its keys). The file read back must be the old one with that field only changed, else nothing is written. The
  index is changed the same way at once (`catalog.py index` would give the same). The free tables (sensor,
  optics, settings, position) are changed key by key the same way, and a version of the recordings is declared
  (an admin only) by adding its [[versions]] block;
- the **requests of computation**: a dataset, a session and the four settings of FMDT, checked against their
  bounds, put in a queue (requests/ in the catalog folder) for a separate runner (runner.py, `catalog.py
  run-requests`). The site itself never runs a command.
"""

import calendar
import contextlib
import copy
import datetime as dt
import fcntl
import json
import os
import re
import secrets
import stat
import tempfile
import threading
import time
import tomllib

from meteorlink.catalog import index as cindex
from meteorlink.catalog import model, tomledit
from meteorlink.recording.fmdtparams import FMDT_MORE, FMDT_PARAMS, check_fmdt_extra, check_fmdt_more, check_fmdt_params, field_options

LOCK = threading.Lock()
# field -> (longest, what it is): a string written by a person; empty removes an optional field
FIELDS = {"title": (200, "the title, on the cards and the page"), "summary": (2000, "a paragraph that says what these recordings are"),
          "license": (100, "the licence, e.g. CC-BY-4.0"), "doi": (250, "the DOI, once one is given (10.xxxx/...)"),
          "cite": (1000, "how to cite, as its owners write it (else one is made from the description)"),
          "owners": (1000, "who answers for these recordings: a name a line")}
OWNERS_MAX = 50
REQUIRED = ("title",)
LONG = ("summary", "cite", "owners")   # over several lines
# field -> the table of the index whose id it names ("" removes it): the event and the campaign of a dataset
CHOICES = {"event": "events", "campaign": "campaigns"}
# the free tables of a dataset (sensor, optics, settings, position): one key at a time, a text, a number or yes/no
TABLES = ("sensor", "optics", "settings", "position")
# The keys the page offers first in each table (its own keys may be added too): key -> (kind, unit, what, example).
# The position: degrees WGS84, latitude and longitude put the dataset on the map of the places.
TABLE_KEYS = {
    "sensor": [("model", "text", "", "the camera", "Basler acA1920-40um"), ("manufacturer", "text", "", "who makes it", "Basler"),
               ("serial", "text", "", "its serial number", "24123456"), ("chip", "text", "", "the image sensor", "Sony IMX249"),
               ("pixel_um", "number", "µm", "size of a pixel", "5.86"), ("width_px", "number", "px", "width of the sensor", "1920"),
               ("height_px", "number", "px", "height of the sensor", "1200"), ("bit_depth", "number", "bits", "bits of the converter", "12"),
               ("shutter", "text", "", "global or rolling", "global"), ("cooling", "text", "", "how it is cooled", "none")],
    "optics": [("lens", "text", "", "the lens", "Computar M1214-MP2"), ("focal_mm", "number", "mm", "focal length", "12"),
               ("f_number", "number", "", "aperture (f/…)", "1.4"), ("fov_h_deg", "number", "°", "horizontal field of view", "50.4"),
               ("fov_v_deg", "number", "°", "vertical field of view", "32.6"), ("filter", "text", "", "a filter, if any", "none")],
    "settings": [("exposure_ms", "number", "ms", "exposure of a frame", "30"), ("gain_db", "number", "dB", "gain", "12"),
                 ("fps", "number", "frames/s", "frame rate", "25"), ("pixel_format", "text", "", "as recorded", "Mono12p"),
                 ("gamma", "number", "", "gamma of the camera", "1"), ("black_level", "number", "", "black level", "0")],
    "position": [("latitude", "number", "°", "north (negative: south), WGS84: on the map", "44.6366"),
                 ("longitude", "number", "°", "east (negative: west), WGS84: on the map", "5.9036"),
                 ("altitude_m", "number", "m", "above the sea", "1270"), ("azimuth_deg", "number", "°", "where it looks, from north to east", "45"),
                 ("elevation_deg", "number", "°", "how high it looks, above the horizon", "60"), ("site", "text", "", "the place", "Observatoire de Haute-Provence")],
}
TKEY_RE = re.compile(r"[a-z][a-z0-9_]{0,39}")
TVALUE_MAX = 200
DOI_RE = re.compile(r"10\.\d{4,9}/[^\s\"<>]{1,200}")
QUEUE_MAX = 50          # requests waiting at most
AUDIT_READ = 500        # lines shown


def _now():
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


# ---- the audit log ----
def audit(folder, who, action, **what):
    """Append one action, once done. Raises OSError when it cannot be written: the admin sees an error."""
    from meteorlink.catalog.download import log_file
    line = json.dumps(dict(utc=_now(), who=who, action=action, **what), ensure_ascii=False, separators=(",", ":"))
    with LOCK, log_file(os.path.join(folder, "logs", "audit.jsonl")) as f:
        f.write(line + "\n")


def read_log(folder, name, n=AUDIT_READ, ext=".jsonl"):
    """The last n lines of logs/<name>.jsonl, newest first (a damaged line is skipped)."""
    try:   # only the end of the file is read, however long the log grew (downloads.jsonl and its .1 are bounded, the audit is not)
        with open(os.path.join(folder, "logs", name + ext), "rb") as f:
            f.seek(0, os.SEEK_END)
            at = f.tell()
            f.seek(max(0, at - n * 4096))   # lines of up to 4 KB on average (a summary before and after: more)
            lines = f.read().decode("utf-8", "replace").split("\n")
            if at > n * 4096:
                lines = lines[1:]   # the first one is cut
            lines = [x for x in lines if x.strip()][-n:]
    except OSError:
        return []
    out = []
    for x in reversed(lines):
        try:
            j = json.loads(x)
        except ValueError:
            continue
        if isinstance(j, dict):   # a damaged line is skipped
            out.append(j)
    return out


# ---- a field of a description file, changed in place ----
def check_field(key, value):
    """The value to write (None: remove), or ValueError."""
    if key in CHOICES:
        if value in (None, ""):
            return None
        if not isinstance(value, str) or not model.ID_RE.match(value):
            raise ValueError("%s: the id of one" % key)
        return value
    if key not in FIELDS:
        raise ValueError("this field cannot be changed here: %s" % key)
    if key == "owners" and isinstance(value, list) and all(isinstance(x, str) and "\n" not in x for x in value):
        value = "\n".join(value)
    if not isinstance(value, str):
        raise ValueError("%s: text expected" % key)
    value = value.strip().replace("\r\n", "\n")
    if len(value) > FIELDS[key][0]:
        raise ValueError("%s: %d characters at most" % (key, FIELDS[key][0]))
    if key not in LONG and "\n" in value:
        raise ValueError("%s: one line only" % key)
    if any(ord(c) < 32 and c != "\n" for c in value):
        raise ValueError("%s: no control character" % key)
    if not value:
        if key in REQUIRED:
            raise ValueError("%s cannot be empty" % key)
        return None
    if key == "doi" and not DOI_RE.fullmatch(value):
        raise ValueError("doi: a DOI looks like 10.1234/abc (without https://doi.org/)")
    if key == "owners":   # a name a line: "Dupont, Jean" is one name
        names = list(dict.fromkeys(x for x in (" ".join(ln.split()) for ln in value.split("\n")) if x))
        if len(names) > OWNERS_MAX:
            raise ValueError("owners: %d names at most" % OWNERS_MAX)
        return names
    return value


# what an admin changes of catalog.toml from the site; data_roots and [accounts] on the machine only
SITE = {"title": (200, "the name of the site, above the list"), "summary": (500, "one line under it"),
        "url": (300, "the public address of the site, https://...")}
URL_RE = re.compile(r"https?://[A-Za-z0-9.-]+(:\d{1,5})?")


def set_site(folder, key, value, who):
    """Change the title, the summary or the address of the site in catalog.toml and in the index, the rest of the file
    as it was. Returns (before, after)."""
    if key not in SITE:
        raise ValueError("this is changed on the machine only, in catalog.toml")
    if not isinstance(value, str) or len(value.strip()) > SITE[key][0] or any(ord(c) < 32 for c in value.strip()):
        raise ValueError("%s: one line of %d characters at most" % (key, SITE[key][0]))
    value = (value.strip().rstrip("/") if key == "url" else value.strip()) or None
    if key == "title" and value is None:
        raise ValueError("title cannot be empty")
    if key == "url" and value is not None and not URL_RE.fullmatch(value):
        raise ValueError("url: the address of the site alone, https://meteors.example.org")
    path = os.path.join(folder, "catalog.toml")
    with LOCK:
        with open(path, encoding="utf-8") as f:
            text = f.read()
        want = tomllib.loads(text)
        before = want.pop(key, None)
        if value is not None:
            want[key] = value
        try:
            new_text = tomledit.set_key(text, key, value)
            same = tomllib.loads(new_text) == want
        except ValueError:   # TOMLDecodeError too
            same = False
        if not same:   # anything else changed: nothing is written
            raise ValueError("the file could not be changed safely: edit catalog.toml by hand")
        if before == value:
            return before, value
        idx, _ = cindex.read(folder)   # cannot be read: nothing is written
        tomledit.write(path, new_text)
        idx["catalog"].pop(key, None)
        if value is not None:
            idx["catalog"][key] = value
        cindex.write(idx)
    audit(folder, who, "site.%s" % key, before=before, after=value)
    return before, value


def set_field(folder, did, key, value, who):
    """Change one field of datasets/<did>.toml and of the index. Returns (before, after)."""
    if not model.ID_RE.match(did or ""):
        raise ValueError("bad dataset id")
    value = check_field(key, value)
    if key in CHOICES and value is not None:   # an event or a campaign of the catalog, nothing else
        try:
            known = cindex.read(folder)[0][CHOICES[key]]
        except (model.DescriptionError, OSError, ValueError):
            raise ValueError("the index of the catalog cannot be read: run catalog.py index, then try again")
        if value not in known:
            raise ValueError("%s: no %s %r in this catalog" % (key, key, value))
    path = os.path.join(folder, "datasets", did + ".toml")
    with LOCK:
        with open(path, encoding="utf-8") as f:
            text = f.read()
        old = tomllib.loads(text)
        new_text = tomledit.set_key(text, key, value)
        try:
            new = tomllib.loads(new_text)
        except tomllib.TOMLDecodeError as e:
            raise ValueError("the file would not be valid: %s" % e)
        want = dict(old)
        if value is None:
            want.pop(key, None)
        else:
            want[key] = value
        if new != want:   # anything else changed: nothing is written
            raise ValueError("the file could not be changed safely: edit datasets/%s.toml by hand" % did)
        before = old.get(key)
        if before == value:
            return before, value
        try:   # the index first: when it cannot be read (not made yet, of another version), nothing is written
            idx, _ = cindex.read(folder)
        except (model.DescriptionError, OSError, ValueError):
            raise ValueError("the index of the catalog cannot be read: run catalog.py index, then try again")
        tomledit.write(path, new_text)
        stale = False
        try:   # the index again, as it is now (a catalog.py index may have written it since), changed the same way
            idx, _ = cindex.read(folder)
            d = idx["datasets"].get(did)
            if d is not None:
                if value is None:
                    d.pop(key, None)
                else:
                    d[key] = value
                cindex.write(idx)
        except (model.DescriptionError, OSError, ValueError):
            stale = True
    audit(folder, who, "dataset.%s" % key, dataset=did, before=before, after=value, **({"index": "not updated"} if stale else {}))
    if stale:
        raise ValueError("the description is changed, not the index: run catalog.py index to show it")
    return before, value


def check_table_value(value):
    """A value of a free table as kept: a text of one line, a finite number, yes/no; None removes the key."""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        if isinstance(value, float) and value != value or value in (float("inf"), float("-inf")) or abs(value) > 1e15:
            raise ValueError("a finite number")
        return value
    if not isinstance(value, str):
        raise ValueError("a text, a number or yes/no")
    value = value.strip()
    if len(value) > TVALUE_MAX or "\n" in value or any(ord(c) < 32 for c in value):
        raise ValueError("one line of %d characters at most" % TVALUE_MAX)
    return value or None


def set_table_key(folder, did, table, key, value, who):
    """Change one key of a free table of datasets/<did>.toml (sensor, optics, settings, position) and of the index,
    as set_field does for a field. Returns (before, after)."""
    if not model.ID_RE.match(did or ""):
        raise ValueError("bad dataset id")
    if table not in TABLES:
        raise ValueError("table: one of %s" % ", ".join(TABLES))
    if not isinstance(key, str) or not TKEY_RE.fullmatch(key):
        raise ValueError("a name of lower-case letters, digits and _ (40 at most)")
    value = check_table_value(value)
    path = os.path.join(folder, "datasets", did + ".toml")
    with LOCK:
        with open(path, encoding="utf-8") as f:
            text = f.read()
        old = tomllib.loads(text)
        new_text = tomledit.set_table_key(text, table, key, value)
        try:
            new = tomllib.loads(new_text)
        except tomllib.TOMLDecodeError as e:
            raise ValueError("the file would not be valid: %s" % e)
        want = copy.deepcopy(old)
        t = want.setdefault(table, {})
        if value is None:
            t.pop(key, None)
            if not t and table not in old:
                want.pop(table)
        else:
            t[key] = value
        if not isinstance(old.get(table, {}), dict) or new != want:
            raise ValueError("the file could not be changed safely: edit datasets/%s.toml by hand" % did)
        before = (old.get(table) or {}).get(key)
        if before == value:
            return before, value
        try:
            cindex.read(folder)
        except (model.DescriptionError, OSError, ValueError):
            raise ValueError("the index of the catalog cannot be read: run catalog.py index, then try again")
        tomledit.write(path, new_text)
        stale = False
        try:
            idx, _ = cindex.read(folder)
            d = idx["datasets"].get(did)
            if d is not None:
                t = d.setdefault(table, {})
                if value is None:
                    t.pop(key, None)
                else:
                    t[key] = value
                cindex.write(idx)
        except (model.DescriptionError, OSError, ValueError):
            stale = True
    audit(folder, who, "dataset.%s.%s" % (table, key), dataset=did, before=before, after=value, **({"index": "not updated"} if stale else {}))
    if stale:
        raise ValueError("the description is changed, not the index: run catalog.py index to show it")
    return before, value


NOTE_MAX = 500


def declare_version(folder, did, note, who, expect=None):
    """Declare the next version of a dataset: the [[versions]] block that `catalog.py check` suggests, added at the end
    of datasets/<did>.toml (the rest of the file as written), dated today (UTC), with the fingerprint of each of its
    sessions as the index has them now. Refused when a fingerprint is not known yet, when the recordings already are
    a declared version, or when they are no longer those the admin saw (expect: the fingerprint of the dataset shown).
    The file read back must be the old one with this version only, else nothing is written. Returns the version."""
    if not model.ID_RE.match(did or ""):
        raise ValueError("bad dataset id")
    note = note if isinstance(note, str) else ""
    note = " ".join(note.split())
    if len(note) > NOTE_MAX or any(ord(ch) < 32 or ord(ch) == 127 for ch in note):
        raise ValueError("a note of %d characters at most, on one line" % NOTE_MAX)
    path = os.path.join(folder, "datasets", did + ".toml")
    with LOCK:
        try:
            idx, _ = cindex.read(folder)
        except (model.DescriptionError, OSError, ValueError):
            raise ValueError("the index of the catalog cannot be read: run catalog.py index, then try again")
        d = idx["datasets"].get(did)
        if d is None:
            raise KeyError("no such dataset")
        cindex.versions(d)
        if not d.get("fingerprint"):
            raise ValueError("the fingerprints of its sessions are not all known yet (catalog.py fingerprint, then index)")
        if expect is not None and expect != d["fingerprint"]:
            raise ValueError("its recordings changed since this page was shown: load it again")
        if d.get("version_now"):
            raise ValueError("its recordings already are version %d" % d["version_now"])
        with open(path, encoding="utf-8") as f:
            text = f.read()
        old = tomllib.loads(text)
        vs = old.get("versions", [])
        if not isinstance(vs, list) or len(vs) != len(d.get("versions", [])):
            raise ValueError("the versions of datasets/%s.toml are not those of the index: run catalog.py index" % did)
        n = len(vs) + 1
        today = time.strftime("%Y-%m-%d", time.gmtime())
        if vs and str(vs[-1].get("date")) > today:
            raise ValueError("the last version is dated after today")
        sessions = {s["id"]: s["fingerprint"] for s in d["sessions"]}
        block = ("\n[[versions]]   # declared from the site by %s\nversion = %d\ndate = %s\nnote = %s\nsessions = { %s }\n"
                 % (re.sub(r"[^A-Za-z0-9_.@-]", "?", str(who))[:64], n, today, tomledit.string(note),
                    ", ".join("%s = %s" % (tomledit.string(k), tomledit.string(v)) for k, v in sessions.items())))
        new_text = text + ("" if text.endswith("\n") else "\n") + block
        try:
            new = tomllib.loads(new_text)
        except tomllib.TOMLDecodeError as e:
            raise ValueError("the file would not be valid (%s): add the version by hand (catalog.py check gives it)" % e)
        want = dict(old)
        want["versions"] = list(vs) + [{"version": n, "date": dt.date.fromisoformat(today), "note": note, "sessions": sessions}]
        if new != want:
            raise ValueError("the file could not be changed safely: add the version by hand in datasets/%s.toml" % did)
        tomledit.write(path, new_text)
        stale = False
        try:   # the index, as it is now, with this version
            idx, _ = cindex.read(folder)
            di = idx["datasets"].get(did)
            if di is not None:
                di.setdefault("versions", []).append({"version": n, "date": today, "note": note, "sessions": sessions})
                cindex.versions(di)
                cindex.write(idx)
        except (model.DescriptionError, OSError, ValueError):
            stale = True
    audit(folder, who, "dataset.version", dataset=did, version=n, fingerprint=d["fingerprint"], note=note,
          **({"index": "not updated"} if stale else {}))
    if stale:
        raise ValueError("version %d is declared in the description, not in the index: run catalog.py index to show it" % n)
    return {"version": n, "date": today, "note": note, "fingerprint": d["fingerprint"]}


# ---- the requests of computation ----
RID_RE = re.compile(r"r\d{8}T\d{6}Z-[0-9a-f]{8}")


def _qdir(folder):
    return os.path.join(folder, "requests")


@contextlib.contextmanager
def queue_lock(folder):
    """The queue is changed by the site (add, cancel) and by the runner (claim, progress, end), two programs: one
    change at a time, through a lock file, and between the threads of the site."""
    q = _qdir(folder)
    if not os.path.isdir(q):   # shared by two accounts on a public site: writable by their group (docs/dev/catalog-internals.md, "The two accounts")
        os.makedirs(q, exist_ok=True)
        with contextlib.suppress(OSError):
            os.chmod(q, 0o2775)
    with LOCK:
        fd = lock_file(os.path.join(q, ".lock"), 0o664)   # read only: either account may lock it
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)   # releases the lock


_LOCKS = {}   # path of a lock file -> the lock of the threads of this program


@contextlib.contextmanager
def locked(path):
    """One change at a time, between the threads of this program (a lock per file) and between programs (flock)."""
    with LOCK:
        tl = _LOCKS.setdefault(path, threading.Lock())
    with tl:
        fd = lock_file(path, 0o664)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)


def lock_file(path, mode):
    """A file to lock, opened read only (flock needs no more), never through a link; given its mode whatever the
    umask, so that the other account can open it too."""
    fd = os.open(path, os.O_RDONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, mode)
    if not stat.S_ISREG(os.fstat(fd).st_mode):   # a named pipe put there would block every lock
        os.close(fd)
        raise OSError("%s: not a plain file" % path)
    with contextlib.suppress(OSError):
        if stat.S_IMODE(os.fstat(fd).st_mode) != mode:
            os.fchmod(fd, mode)
    return fd


REQUEST_MAX = 65536   # bytes: a request is a few hundred


def read_request(path, most=None):
    """One request of the queue as a dict, None when it is not one: never through a link, never a file that is not a
    plain file (a named pipe would block), never more than REQUEST_MAX bytes, never JSON too deep to read."""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None
    try:
        st = os.fstat(fd)
        most = most or REQUEST_MAX
        if not stat.S_ISREG(st.st_mode) or st.st_size > most:
            return None
        data = os.read(fd, most + 1)
    except OSError:
        return None
    finally:
        os.close(fd)
    try:
        r = json.loads(data.decode("utf-8"))
    except (ValueError, RecursionError):   # UnicodeDecodeError is a ValueError
        return None
    return r if isinstance(r, dict) else None


def write_json(dirpath, name, obj, indent=1):
    """Write a small JSON file at once (a reader never sees half of it), readable by another program of the group of
    the catalog (the runner may be another account of it), not by the other accounts of the machine: the requests of
    computation (who asked, their note), the proposals of labels."""
    fd, tmp = tempfile.mkstemp(dir=dirpath, prefix=".", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(obj, f, indent=indent)
        os.chmod(tmp, 0o640)
        os.replace(tmp, os.path.join(dirpath, name))
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(tmp)
        raise


def write_bytes(dirpath, name, data, mode=0o644):
    """Write a small file at once, with this mode (a key: 0o600)."""
    fd, tmp = tempfile.mkstemp(dir=dirpath, prefix=".")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.chmod(tmp, mode)
        os.replace(tmp, os.path.join(dirpath, name))
    except BaseException:
        with contextlib.suppress(OSError):
            os.remove(tmp)
        raise


def write_request(folder, r):
    """Write one request at once (a reader never sees half of it), readable by the other program (another account)."""
    if not RID_RE.fullmatch(str(r.get("id", ""))):
        raise ValueError("bad request id")
    write_json(_qdir(folder), r["id"] + ".json", r)


def requests(folder):
    out = []
    try:
        names = sorted(os.listdir(_qdir(folder)), reverse=True)
    except OSError:
        return out
    for n in names:
        if not n.endswith(".json") or not RID_RE.fullmatch(n[:-5]):
            continue
        r = read_request(os.path.join(_qdir(folder), n))
        if r is not None:
            out.append(r)
    return out


RUNNER_ALIVE_S = 180   # a runner that looked at the queue less than this ago is waiting for requests


def runner_info(folder):
    """What the runner said of itself in runs/runner.json (runner.say_runner): its FMDT (program, version line, tag,
    commits since, commit, sha256, its options from --help), its fixed options, when it last looked at the queue
    (age_s). None when no runner ever started on this catalog. Only a file: every value is checked here."""
    j = read_request(os.path.join(folder, "runs", "runner.json"), 256 * 1024)
    if not isinstance(j, dict):
        return None
    txt = lambda v, n=300: str(v)[:n] if isinstance(v, (str, int)) and not isinstance(v, bool) else None
    out = {k: txt(j.get(k)) for k in ("program", "version_line", "tag", "commit", "sha256", "seen_utc")}
    out["since_tag"] = j["since_tag"] if isinstance(j.get("since_tag"), int) and not isinstance(j.get("since_tag"), bool) else None
    out["opts"] = [x[:100] for x in j.get("opts") or [] if isinstance(x, str)][:100] if isinstance(j.get("opts"), list) else []
    o = j.get("options")
    out["options"] = {k: bool(v) for k, v in o.items() if isinstance(k, str) and re.fullmatch(r"--?[a-z0-9-]{1,40}", k)} if isinstance(o, dict) else None
    try:
        out["age_s"] = max(0, int(time.time() - calendar.timegm(time.strptime(out["seen_utc"][:19], "%Y-%m-%dT%H:%M:%S"))))
    except (TypeError, ValueError, OverflowError):
        out["age_s"] = None
    return out


def add_request(folder, d, sid, params, note, who, more=None, fmdt_extra=None, live_tracks=False):
    """Put a request in the queue: the dataset and the session (ids from the index), the four settings checked, the
    optional ones of FMDT_MORE (more), FMDT_EXTRA (fmdt_extra: options checked against the --help of the FMDT of the
    runner, runner_info), and whether its tracks are drawn live (FMDT then writes a log per frame)."""
    if not any(s["id"] == sid for s in d["sessions"]):
        raise ValueError("no such session")
    if d.get("format", "meteorlink-segments") != "meteorlink-segments":   # FMDT runs on the frames of the segments
        raise ValueError("FMDT runs on the sessions of MeteorLink, not on those of %s" % d.get("format"))
    vals, err = check_fmdt_params(params if isinstance(params, dict) else {})
    if err:
        raise ValueError(err)
    extra, err = check_fmdt_more(more)
    if err:
        raise ValueError(err)
    toks, err = check_fmdt_extra(fmdt_extra if fmdt_extra is not None else "", (runner_info(folder) or {}).get("options"), field_options(extra))
    if err:
        raise ValueError(err)
    if not isinstance(live_tracks, bool):
        raise ValueError("live_tracks: yes or no")
    note = (note or "").strip() if isinstance(note, str) else ""
    if len(note) > 300 or any(ord(c) < 32 for c in note):
        raise ValueError("note: one line of 300 characters at most")
    with queue_lock(folder):
        if sum(r.get("state") == "waiting" for r in requests(folder)) >= QUEUE_MAX:
            raise ValueError("%d requests are waiting already: cancel some first" % QUEUE_MAX)
        rid = "r%s-%s" % (time.strftime("%Y%m%dT%H%M%SZ", time.gmtime()), secrets.token_hex(4))
        if os.path.exists(os.path.join(_qdir(folder), rid + ".json")):
            raise ValueError("try again")   # the same second and the same 32 random bits: never overwritten
        r = {"id": rid, "utc": _now(), "created_ns": time.time_ns(), "who": who, "dataset": d["id"], "session": sid, "fmdt": vals, "note": note,
             "state": "waiting", "options": " ".join(["%s %s" % (opt, vals[k]) for k, _, opt, _, _ in FMDT_PARAMS]
                                                     + ["%s %s" % (opt, extra[k]) for k, opt, *_ in FMDT_MORE if k in extra] + toks),
             "live_tracks": live_tracks}
        if extra:
            r["fmdt_more"] = extra
        if toks:
            r["fmdt_extra"] = " ".join(toks)
        write_request(folder, r)
    audit(folder, who, "request.add", request=rid, dataset=d["id"], session=sid, fmdt=vals, **({"fmdt_more": extra} if extra else {}),
          **({"fmdt_extra": " ".join(toks)} if toks else {}))
    return r


def cancel_request(folder, rid, who):
    if not RID_RE.fullmatch(rid if isinstance(rid, str) else ""):
        raise ValueError("bad request id")
    path = os.path.join(_qdir(folder), rid + ".json")
    with queue_lock(folder):
        try:
            with open(path, encoding="utf-8") as f:
                r = json.load(f)
        except (OSError, ValueError):
            raise KeyError("no such request")
        if r.get("state") != "waiting":
            raise ValueError("only a waiting request can be cancelled (this one is %s)" % r.get("state"))
        r.update(state="cancelled", cancelled_utc=_now(), cancelled_by=who)
        write_request(folder, r)
    audit(folder, who, "request.cancel", request=rid)
    return r


def downloads(folder):
    """What was taken away, summed per dataset: extracts (frames or videos), files, bytes (logs/downloads.jsonl and the one before it,
    downloads.jsonl.1: about the last 20 MB of downloads)."""
    out = {}
    for x in read_log(folder, "downloads", 100000, ".jsonl.1") + read_log(folder, "downloads", 100000):
        o = out.setdefault(x.get("dataset", "?"), {"dataset": x.get("dataset"), "extracts": 0, "files": 0, "bytes": 0, "last": None})
        o["extracts" if x.get("what") in ("extract", "video") else "files"] += 1   # a video is an extract too
        o["bytes"] += int(x.get("bytes") or 0)
        o["last"] = max(o["last"] or "", x.get("utc") or "")
    return sorted(out.values(), key=lambda o: -o["bytes"])
