"""The settings of a catalog that its admins change from the site (Administration > Settings): the limits of the
downloads and of the proposals of labels. Kept in settings.yaml in the catalog folder:

- written by the site, one value at a time, its comments kept (ruamel.yaml), atomically, the change in the audit log;
- a key that is missing or not valid takes its default (said on the Settings page): a typo never opens a limit;
- read again when the file changes (an admin may also edit it by hand).

catalog.toml stays what is written at the installation (title, folders, address of the site, accounts): the site
never writes it. Without ruamel.yaml the defaults hold and the page says why they cannot be changed.
"""

import io
import os
import tempfile
import threading
import time

FILE = "settings.yaml"
FILE_MAX = 64 * 1024
NAMES_MAX = 200   # names withdrawn at most
NAME_MAX = 80     # characters of one

# key: (default, type, least, most, unit, what it is). Grouped by the first part of the key (one table in the file).
SPEC = {
    "downloads.visitor_daily_gb": (20.0, float, 0, 1e5, "GB",
                                   "what one address may download in a day without an account: extracts, videos, files of the sessions (0: no limit)"),
    "downloads.account_daily_gb": (0.0, float, 0, 1e5, "GB",
                                   "the same for someone signed in, any role (0: no limit)"),
    "downloads.extract_max_gb": (2.0, float, 0.01, 10, "GB",
                                 "frames in one extract, as the camera gave them"),
    "downloads.extracts_per_10min": (20, int, 1, 1000, "",
                                     "extracts and videos one address may ask in ten minutes"),
    "downloads.files_per_10min": (600, int, 10, 100000, "",
                                  "files of sessions one address may ask in ten minutes (a download tool asks one per segment)"),
    "proposals.visitor_daily": (10, int, 0, 1000, "",
                                "proposals of labels one address may send in a day without an account (0: none)"),
    "proposals.account_daily": (50, int, 0, 10000, "",
                                "the same for an annotator, a validator or an admin"),
    "proposals.max_objects": (2000, int, 1, 10000, "",
                                "objects in one proposal, stars included (10000 at most: what the queue reads)"),
    "proposals.max_per_minute": (6.0, float, 0.1, 600, "per minute",
                                 "objects in one proposal per minute of its session, on average: more is not a real night (a fake one, to fill the disk)"),
    "proposals.max_in_10s": (12, int, 1, 1000, "",
                             "objects that start within any 10 seconds of a proposal: a burst no shower gives"),
    "proposals.waiting_max": (300, int, 1, 300, "",
                              "proposals waiting for the team, all senders together (300 at most)"),
    "videos.workers": (1, int, 1, 4, "",
                       "videos made at the same time on the server (each one: ffmpeg on two cores, and the frames read)"),
    "videos.queue_max": (20, int, 1, 200, "",
                         "videos waiting to be made, all visitors together"),
    "videos.per_visitor": (1, int, 1, 10, "",
                           "videos one address may have asked and not downloaded yet, without an account"),
    "videos.per_account": (3, int, 1, 20, "",
                           "the same for someone signed in"),
    "videos.visitor_daily": (10, int, 0, 1000, "",
                             "videos one address may ask in a day without an account (0: none)"),
    "videos.account_daily": (50, int, 0, 10000, "",
                             "the same for someone signed in"),
    "videos.max_frames": (1500, int, 25, 1500, "frames",
                          "frames in one video (1500: a minute at 25 frames a second)"),
    "names.publish_annotators": (False, bool, 0, 1, "",
                                 "show who made and who last changed each label of the ground truth (the logins of the team); "
                                 "default: publish_annotators of catalog.toml"),
    "names.publish_proposers": (True, bool, 0, 1, "",
                                "show the name or pseudonym of a visitor whose proposal was accepted, \"(proposed by ...)\" in the note "
                                "of the label; off: \"(proposed by a visitor)\""),
    "names.withdrawn": ([], list, 0, NAMES_MAX, "",
                        "names or pseudonyms withdrawn on their owner's request: shown as \"a visitor\" everywhere the site "
                        "shows a label (the data are not changed: the site hides them when it serves them)"),
}
GROUPS = {"downloads": "Downloads", "videos": "Videos", "proposals": "Proposals of labels", "names": "Names of the people"}


class SettingsError(ValueError):
    """What cannot be changed, said to the admin."""


def _yaml(typ="rt"):
    try:
        from ruamel.yaml import YAML
    except ImportError:
        return None
    y = YAML(typ=typ, pure=True)
    if typ == "rt":
        y.preserve_quotes = True
        y.indent(mapping=2, sequence=4, offset=2)
    return y


def check(key, value):
    """The value of key as kept, or SettingsError. Numbers only: a bool or a text is refused."""
    if key not in SPEC:
        raise SettingsError("no such setting: %s" % key)
    default, typ, lo, hi, unit, _ = SPEC[key]
    if typ is bool:   # yes / no: a bool (true / false of YAML), or the text of the page
        if isinstance(value, str) and value.strip().lower() in ("true", "false"):
            value = value.strip().lower() == "true"
        if not isinstance(value, bool):
            raise SettingsError("%s: true or false" % key)
        return value
    if typ is list:   # names: a list of texts (or one text, a name a line or after a comma), kept without repeats
        if isinstance(value, str):
            value = [x for ln in value.splitlines() for x in ln.split(",")]
        if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
            raise SettingsError("%s: a list of names" % key)
        out = []
        for x in value:
            x = " ".join(x.split())
            if not x:
                continue
            if len(x) > NAME_MAX or any(ord(ch) < 32 or ord(ch) == 127 for ch in x):
                raise SettingsError("%s: a name of %d characters at most, on one line" % (key, NAME_MAX))
            if x.lower() not in (o.lower() for o in out):
                out.append(x)
        if len(out) > hi:
            raise SettingsError("%s: %d names at most" % (key, hi))
        return out
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        if isinstance(value, str):
            try:
                value = float(value.strip())
            except ValueError:
                raise SettingsError("%s: a number expected" % key)
        else:
            raise SettingsError("%s: a number expected" % key)
    if value != value or value in (float("inf"), float("-inf")):
        raise SettingsError("%s: a number expected" % key)
    if typ is int:
        if value != int(value):
            raise SettingsError("%s: a whole number expected" % key)
        value = int(value)
    else:
        value = float(value)
    if not lo <= value <= hi:
        raise SettingsError("%s: from %g to %g%s" % (key, lo, hi, " " + unit if unit else ""))
    return value


class Settings:
    """The settings of one catalog folder: get(key), the file read again when it changes (looked at every 5 s)."""

    def __init__(self, folder, name=None, defaults=None):
        """name: the file in the folder (settings.yaml; settings.dev.yaml for serve --dev-roles, where anyone may say
        admin: a demonstration never changes the limits of the real site). defaults: {key: value} that replace those
        of SPEC (names.publish_annotators: the one of catalog.toml)."""
        self.folder, self.path = folder, os.path.join(folder, name or FILE)
        self.defaults = {k: check(k, v) for k, v in (defaults or {}).items()}
        self.lock = threading.Lock()
        self.values, self.errors, self.mtime, self.checked = {}, {}, None, 0.0
        self.reload(force=True)

    def reload(self, force=False):
        now = time.monotonic()
        if not force and now - self.checked < 5:
            return
        self.checked = now
        try:
            st = os.stat(self.path)
            mtime = (st.st_mtime_ns, st.st_size)
        except OSError:
            mtime = None
        if not force and mtime == self.mtime:
            return
        values, errors = {}, {}
        if mtime is not None:
            doc = None
            y = _yaml("safe")
            if y is None:
                errors["*"] = "ruamel.yaml is not installed (python3-ruamel.yaml): the defaults hold"
            elif mtime[1] > FILE_MAX:
                errors["*"] = "%s is larger than %d kB: not read, the defaults hold" % (FILE, FILE_MAX // 1024)
            else:
                try:
                    with open(self.path, encoding="utf-8") as f:
                        doc = y.load(f.read())
                except Exception as e:   # ruamel raises its own errors: any of them means "not this file"
                    errors["*"] = "%s is not valid YAML, the defaults hold: %s" % (FILE, str(e).splitlines()[0][:200])
            if doc is not None and not isinstance(doc, dict):
                errors["*"], doc = "%s is not a table of settings: the defaults hold" % FILE, None
            for g, table in (doc or {}).items():
                if g not in GROUPS or not isinstance(table, dict):
                    errors[str(g)] = "not a group of settings: ignored"
                    continue
                for k, v in table.items():
                    key = "%s.%s" % (g, k)
                    try:
                        values[key] = check(key, v)
                    except SettingsError as e:
                        errors[key] = "%s (the default holds)" % e
        with self.lock:
            self.values, self.errors, self.mtime = values, errors, mtime

    def get(self, key):
        self.reload()
        with self.lock:
            v = self.values.get(key, self.defaults.get(key, SPEC[key][0]))
        return list(v) if isinstance(v, list) else v

    def default(self, key):
        v = self.defaults.get(key, SPEC[key][0])
        return list(v) if isinstance(v, list) else v

    def listing(self):
        """Every setting for the Settings page: its value, default, bounds, unit, help; and what is wrong in the file."""
        self.reload()
        with self.lock:
            values, errors = dict(self.values), dict(self.errors)
        return {"file": FILE, "writable": _yaml() is not None, "errors": errors, "groups": GROUPS,
                "settings": [{"key": k, "value": values.get(k, self.default(k)), "default": self.default(k), "set": k in values,
                              "type": "bool" if t is bool else "names" if t is list else "number", "integer": t is int,
                              "min": lo, "max": hi, "unit": u, "help": h} for k, (d, t, lo, hi, u, h) in SPEC.items()]}

    def set(self, key, value):
        """Write one setting (None: back to its default, the key removed), the rest of the file as it was. Returns
        (before, after)."""
        y = _yaml()
        if y is None:
            raise SettingsError("ruamel.yaml is not installed (python3-ruamel.yaml): settings cannot be changed from the site")
        if key not in SPEC:
            raise SettingsError("no such setting: %s" % key)
        value = None if value is None else check(key, value)
        g, k = key.split(".", 1)
        with self.lock:
            try:
                with open(self.path, encoding="utf-8") as f:
                    text = f.read(FILE_MAX + 1)
            except FileNotFoundError:
                text = ("# Settings of this catalog, changed from its Administration page (Settings) or by hand.\n"
                        "# A key that is missing or not valid takes its default.\n")
            if len(text) > FILE_MAX:
                raise SettingsError("%s is too large to be changed from the site" % FILE)
            try:
                doc = y.load(text)
            except Exception:
                raise SettingsError("%s is not valid YAML: correct it by hand first" % FILE)
            head = ""
            if doc is None:   # nothing but comments (or nothing): they stay at the top
                from ruamel.yaml.comments import CommentedMap
                doc, head = CommentedMap(), "".join(ln + "\n" for ln in text.splitlines() if ln.strip())
            if not isinstance(doc, dict):
                raise SettingsError("%s is not a table of settings: correct it by hand first" % FILE)
            table = doc.get(g)
            if table is not None and not isinstance(table, dict):
                raise SettingsError("%s: %s is not a table: correct it by hand first" % (FILE, g))
            before = table.get(k) if table else None
            if value is None:
                if table and k in table:
                    del table[k]
                    if not table:
                        del doc[g]
            else:
                if table is None:
                    from ruamel.yaml.comments import CommentedMap
                    doc[g] = table = CommentedMap()
                table[k] = value
            out = io.StringIO()
            if doc:
                y.dump(doc, out)
                data = head + out.getvalue()
            else:   # nothing set any more: the comments of the file stay, no "{}"
                data = "".join(ln + "\n" for ln in text.splitlines() if ln.lstrip().startswith("#"))
            check_doc = _yaml("safe").load(data) or {}
            got = (check_doc.get(g) or {}).get(k)
            if got != value:   # read back: what was meant, else nothing is written
                raise SettingsError("%s could not be written safely: edit it by hand" % FILE)
            fd, tmp = tempfile.mkstemp(dir=self.folder, prefix=".settings.", suffix=".yaml")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    f.write(data)
                try:
                    os.chmod(tmp, os.stat(self.path).st_mode & 0o777)
                except OSError:
                    os.chmod(tmp, 0o644)
                os.replace(tmp, self.path)
            except BaseException:
                try:
                    os.remove(tmp)
                except OSError:
                    pass
                raise
        self.reload(force=True)
        return before, value
