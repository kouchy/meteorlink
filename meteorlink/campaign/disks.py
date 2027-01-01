"""Disks and folders of the nights: the external disks Campaign may mount, and the folders that hold the nights.

Both are chosen in the Machine tab (Disks and folders) and kept in a TOML file, campaign.toml, so that they stay
the same from one start of `campaign.py serve` to the next (`--config`; default `~/.config/meteorlink/`):

    site_time_zone = "Europe/Paris"   # names the nights (YYYY-MM-DD of the evening, local time); empty: the machine's

    [[folders]]                 # a folder that holds night folders: <folder>/<night>
    disk = "5E2C-91A0"          # on this external disk (UUID of its file system): path is inside it, so that the
    path = "meteors/2026/cam1"  #   folder is found again wherever the disk is mounted next time; no disk: absolute
    write = true                # Start may record a night in it; false: the folder is read only (see below)
    default = true              # the one Start offers first

    [[disks]]
    uuid = "5E2C-91A0"
    label = "ExtremePro"        # as it was when it was added (the page shows the current one)
    automount = true            # mounted when Campaign starts and whenever it is plugged in

A disk is designated by the UUID of its file system, not by its label: two disks can have the same label (a copy),
and a label can change. Campaign mounts only external disks (removable or hot-plugged: USB, Thunderbolt...), never
an internal one, through udisks, at the usual /run/media/<user>/<label>. Without a desktop session udisks needs the
polkit rule of the install step polkit-disks.

A disk that was cut while it was written (exFAT, FAT: no journal) is mounted read-only, and stays so until someone
chooses in the page to write on it: writing on damaged tables can lose the files that are still there.

`campaign.py serve --base FOLDER` adds a folder for this run only (written first by Start, never saved).

A folder that is read only (write = false, or one that cannot be written now) is never written by MeteorLink: nothing
is written, made or removed in it. Every program asks read_only(path) before it does any of them, each time, and
never keeps the answer: the Viewer (the labels of a night, the trajectories of a run: recording/, through MarksHost),
this module (a new folder), the runner of a night at each of its starts, the tools of tools/. "write" is not unticked
while a program writes in the folder: a night that goes on, or a program that said it writes (recording/writers.py).
The mark is a rule the programs of MeteorLink follow; the disk itself stays mounted for writing.
"""

import glob
import json
import os
import re
import threading
import time

from meteorlink.core import CFG, STATE_DIR, Cached, disk_free_gb, read_json, run, write_json
from meteorlink.campaign.nightname import default_night
from meteorlink.recording import host, layout, writers

try:
    import tomllib
except ImportError:   # Python < 3.11: Campaign needs 3.11, this only keeps the module importable
    tomllib = None

MAX_FOLDERS = 32
UUID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9-]{0,63}$")
NAME_RE = re.compile(r"^[^/\x00-\x1f\x7f]{1,128}$")   # a new folder: one name, no slash, no control character
NO_FS = ("", "swap", "crypto_LUKS", "LVM2_member", "linux_raid_member", "zfs_member")
EXT_TRAN = ("usb", "ieee1394")   # transports of lsblk (TRAN) that make a disk external, whatever RM and HOTPLUG say
HELD = set()        # UUIDs unmounted from the page: not mounted again automatically until they are unplugged
LAST = {}           # UUID -> {"t", "ok", "msg"}: the last mount or unmount, shown in the page
UNCLEAN = set()     # UUIDs found not properly unmounted: mounted read-only by Campaign, or already mounted
LOOKED = set()      # UUIDs whose state is known: mounted by Campaign, or found mounted and looked up in the kernel log
NO_JOURNAL = ("exfat", "vfat", "msdos")   # file systems a cut can damage, and that say it only in the kernel log
LOCK = threading.Lock()


def config_path():
    """The TOML file of the folders and disks: --config, else $XDG_CONFIG_HOME/meteorlink/campaign.toml."""
    if CFG.get("config"):
        return CFG["config"]
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, "meteorlink", "campaign.toml")


# ---------------------------------------------- the configuration file ---------------------------------------------- #

_CONF = {"sig": None, "conf": None, "error": None}


def _clean(raw):
    """The configuration as Campaign uses it, from what the file holds. A disk or a time zone that is not understood
    is left out. A folder that is not understood is an error (ValueError): left out, it would lose its mark, and a
    file that cannot be read closes every folder instead (read_only). The same folder twice: one line, read only if
    one of the two is."""
    folders, disks, seen = [], [], {}
    listed = raw.get("folders", [])
    if not isinstance(listed, list):
        raise ValueError("folders: a list is expected ([[folders]])")
    if len(listed) > MAX_FOLDERS:
        raise ValueError("%d folders, %d at most" % (len(listed), MAX_FOLDERS))
    for n, f in enumerate(listed, 1):
        if not isinstance(f, dict) or not isinstance(f.get("path"), str):
            raise ValueError("folder %d: its path is expected" % n)
        disk = f.get("disk", "")
        if not isinstance(disk, str) or (disk and not UUID_RE.match(disk)):
            raise ValueError("folder %d: its disk is not a UUID" % n)
        # on a disk: a path inside it ("" for its root), never above it; else an absolute path
        path = os.path.normpath("/" + f["path"]).lstrip("/") if disk else os.path.normpath(f["path"]) if f["path"] else ""
        if not disk and not os.path.isabs(path):
            raise ValueError("folder %d: an absolute path is expected" % n)
        key = folder_key(disk, path)
        if key in seen:
            seen[key]["write"] = seen[key]["write"] and f.get("write") is True
            seen[key]["default"] = seen[key]["write"] and (seen[key]["default"] or f.get("default") is True)
            continue
        seen[key] = {"disk": disk, "path": path, "write": f.get("write") is True, "default": f.get("default") is True}
        folders.append(seen[key])
    for d in raw.get("disks", []) if isinstance(raw.get("disks"), list) else []:
        if isinstance(d, dict) and isinstance(d.get("uuid"), str) and UUID_RE.match(d["uuid"]) \
                and d["uuid"] not in {x["uuid"] for x in disks}:
            disks.append({"uuid": d["uuid"], "label": str(d.get("label") or ""), "automount": d.get("automount") is True})
    tz = raw.get("site_time_zone")
    return {"folders": folders, "disks": disks, "site_time_zone": tz if isinstance(tz, str) and valid_zone(tz) else ""}


def valid_zone(name):
    """True for a name of the tz database this machine knows (Europe/Paris, America/Santiago, UTC...)."""
    try:
        layout.zone(name)
        return bool(name)
    except layout.LayoutError:
        return False


def site_zone():
    """(tzinfo, name) of the site: the time zone of campaign.toml, else the one of this machine. It names the nights."""
    conf, _ = load()
    name = conf.get("site_time_zone") or ""
    try:
        tz = layout.zone(name or None)
    except layout.LayoutError:
        tz = layout.zone(None)
    return tz, name or "%s (this machine)" % tz


def load():
    """(configuration, error): read again when the file changes. A file that cannot be read gives an empty
    configuration and the error, shown in the page; it is never written over before a backup (save)."""
    path = config_path()
    try:
        st = os.stat(path)
        sig = (path, st.st_mtime_ns, st.st_size)
    except (FileNotFoundError, NotADirectoryError):
        sig = (path, None)   # no file: nothing was chosen yet
    except OSError as e:     # there may be one, that cannot be looked at (rights, a disk that fails): not "no folder"
        sig = (path, "?", str(e))
    with LOCK:
        if sig != _CONF["sig"]:
            conf, err = {"folders": [], "disks": [], "site_time_zone": ""}, None
            if sig[1] == "?":
                err = "%s cannot be read: %s" % (path, sig[2])
            elif sig[1] is not None:
                try:
                    if tomllib is None:
                        raise ValueError("Python 3.11 or newer is needed to read it")
                    with open(path, "rb") as f:
                        conf = _clean(tomllib.load(f))
                except ValueError as e:   # what it holds: the same until the file changes
                    err = "%s cannot be read: %s" % (path, e)
                except OSError as e:      # its rights, the disk, too many files open: may pass without the file changing
                    err, sig = "%s cannot be read: %s" % (path, e), None   # (asked again at the next call)
            _CONF.update(sig=sig, conf=conf, error=err)
        return json.loads(json.dumps(_CONF["conf"])), _CONF["error"]


def _q(s):
    """A TOML basic string (json.dumps escapes what TOML escapes, DEL aside)."""
    return json.dumps(str(s), ensure_ascii=False).replace("\x7f", "\\u007f")


def dumps(conf):
    out = ["# MeteorLink Campaign: the folders of the nights and the disks it mounts (Machine tab, Disks and folders).",
           "# Written by Campaign; edit it by hand only while Campaign is stopped. Documented in docs/users/campaign/prepare.md.", ""]
    if conf.get("site_time_zone"):
        out += ["site_time_zone = %s" % _q(conf["site_time_zone"]), ""]
    for f in conf["folders"]:
        out += ["[[folders]]"] + (["disk = %s" % _q(f["disk"])] if f["disk"] else []) + \
               ["path = %s" % _q(f["path"]), "write = %s" % ("true" if f["write"] else "false"),
                "default = %s" % ("true" if f["default"] else "false"), ""]
    for d in conf["disks"]:
        out += ["[[disks]]", "uuid = %s" % _q(d["uuid"]), "label = %s" % _q(d["label"]),
                "automount = %s" % ("true" if d["automount"] else "false"), ""]
    return "\n".join(out)


def save(conf):
    """Write the configuration (atomically); a file that could not be read is kept as .bak first."""
    path = config_path()
    _, err = load()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    if err and os.path.exists(path):
        os.replace(path, path + ".bak")
    tmp = path + ".tmp"
    with open(tmp, "w") as f:
        f.write(dumps(conf))
        f.flush()
        os.fsync(f.fileno())   # (a power cut right after must not leave an empty file: the marks are in it)
    os.replace(tmp, path)
    with LOCK:
        _CONF["sig"] = None   # read again


CHANGE = threading.RLock()   # held by each change of the configuration (read, change, write), and by the server
#                              around "is it read only? then write" in a night (MarksHost.writing): never in between
NOT_CHANGED = "%s: nothing is changed until this file is corrected or removed (the folders, and which are read only, are in it)"


def _change(fn):
    """A route that changes the configuration: one at a time, each on what the one before wrote; refused (409) while
    the file cannot be read, which would be written over without its folders and their marks."""
    def route(p):
        with CHANGE:
            err = load()[1]
            if err:
                return 409, {"error": NOT_CHANGED % err}
            return fn(p)
    route.__name__, route.__doc__ = fn.__name__, fn.__doc__
    return route


def folder_key(disk, path):
    """How a folder is designated in the page and the requests: "<uuid>:<path inside>", or its absolute path."""
    return "%s:%s" % (disk, path) if disk else path


# ------------------------------------------------- the external disks ----------------------------------------------- #

def _yes(v):
    return v is True or v in ("1", 1, "true")


SYSTEM = re.compile(r"/|/usr|/var|/boot(/.*)?")   # where the system of the machine is mounted


def _system_devs(mounts="/proc/self/mounts"):
    """The devices that hold the system. lsblk gives one mount point per device, which may be another one of them."""
    try:
        with open(mounts) as f:
            return {x[0] for x in (line.split() for line in f) if len(x) > 1 and SYSTEM.fullmatch(x[1])}
    except OSError:
        return set()


def _lsblk():
    rc, out = run(["lsblk", "-J", "-b", "-o", "NAME,PATH,UUID,LABEL,FSTYPE,SIZE,MOUNTPOINT,RM,HOTPLUG,TRAN,TYPE,RO"], timeout=10)
    if rc != 0:
        return None   # (not asked: no disk is known, which is not "no disk")
    try:
        top = json.loads(out).get("blockdevices") or []
    except (ValueError, AttributeError):
        return None
    found = []

    def walk(dev, ext):
        # a USB SSD seen through UAS is often neither removable nor hotplug for lsblk: its transport says it
        ext = ext or _yes(dev.get("rm")) or _yes(dev.get("hotplug")) or dev.get("tran") in EXT_TRAN
        if ext and dev.get("uuid") and (dev.get("fstype") or "") not in NO_FS and UUID_RE.match(dev["uuid"]):
            size = dev.get("size")
            found.append({"uuid": dev["uuid"], "label": dev.get("label") or "", "dev": dev.get("path") or "",
                          "fs": dev.get("fstype") or "", "size_gb": int(size) / 1e9 if str(size or "").isdigit() else None,
                          "mount": dev.get("mountpoint") or None, "ro": _yes(dev.get("ro"))})
        for c in dev.get("children") or []:
            walk(c, ext)

    system = _system_devs()

    def holds_system(dev):
        return SYSTEM.fullmatch(dev.get("mountpoint") or "") or dev.get("path") in system or any(map(holds_system, dev.get("children") or []))

    for d in top:
        if not holds_system(d):   # the SD card of a Raspberry Pi is hot-plugged like a USB stick: never the one it runs on
            walk(d, False)
    return found


_EXT = {"t": 0.0, "v": [], "failed": False}


def external_disks(fresh=False):
    """The file systems of the external disks plugged in now: [{uuid, label, dev, fs, size_gb, mount, ro}]
    (lsblk, at most every 2 s; [] also when lsblk fails: _EXT["failed"] says so)."""
    with LOCK:
        if fresh or time.time() - _EXT["t"] > 2:
            v = _lsblk()
            _EXT.update(t=time.time(), v=v or [], failed=v is None)
        return [dict(d) for d in _EXT["v"]]


MOUNTS = "/proc/self/mounts"
BY_UUID = "/dev/disk/by-uuid"


def kernel_mounts(uuid):
    """Where the kernel says the file system `uuid` is mounted now; []: nowhere (no such disk here, or not mounted);
    None: this system does not say (no list of the disks by their UUID, no list of what is mounted).
    Without lsblk, which may fail or answer late, gives one mount point per device and is asked every 2 s at most:
    a folder that is read only must be known for what it is before each write."""
    try:
        if not os.path.isdir(BY_UUID):
            return None
        dev = os.path.realpath(os.path.join(BY_UUID, uuid))
        if not os.path.exists(dev):
            return []
        with open(MOUNTS) as f:
            rows = [x for x in (line.split() for line in f) if len(x) > 1 and x[0].startswith("/")]
    except OSError:
        return None

    def name(s):   # a space in a path is written \040 there
        return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), s)
    return [name(x[1]) for x in rows if os.path.realpath(name(x[0])) == dev]


def disks_view():
    """The disks of the page: those plugged in (known or not) and the known ones that are not, with what Campaign
    does with them."""
    conf, _ = load()
    known = {d["uuid"]: d for d in conf["disks"]}
    used = {}
    for f in conf["folders"]:
        if f["disk"]:
            used[f["disk"]] = used.get(f["disk"], 0) + 1
    out = []
    plugged = external_disks()
    for d in plugged:
        k = known.get(d["uuid"])
        free, total = disk_free_gb(d["mount"]) if d["mount"] else (None, None)
        out.append(dict(d, mount_ro=mounted_ro(d["mount"]), unclean=d["uuid"] in UNCLEAN and bool(d["mount"]), present=True, known=bool(k), automount=bool(k and k["automount"]), held=d["uuid"] in HELD,
                        folders=used.get(d["uuid"], 0), free_gb=free, total_gb=total, last=LAST.get(d["uuid"])))
    here = {d["uuid"] for d in plugged}
    for k in conf["disks"]:
        if k["uuid"] not in here:
            out.append({"uuid": k["uuid"], "label": k["label"], "present": False, "known": True, "automount": k["automount"],
                        "mount": None, "folders": used.get(k["uuid"], 0), "last": LAST.get(k["uuid"])})
    return out


def unclean_disks():
    """The disks mounted now that were not properly unmounted; ro: whether they are protected (read-only)."""
    return [dict(d, ro=mounted_ro(d["mount"])) for d in external_disks() if d["uuid"] in UNCLEAN and d["mount"]]


def disk_of(path):
    """Mount point of the mounted external disk holding `path`, else None."""
    rp = os.path.realpath(path or "/")
    best = None
    for d in external_disks():
        m = d["mount"] and os.path.realpath(d["mount"])
        if m and (rp == m or rp.startswith(m.rstrip("/") + "/")) and (best is None or len(m) > len(best)):
            best = m
    return best


def on_internal(path):
    """True when `path` (or its nearest existing parent: a folder not made yet) is on the file system of the home
    folder: what Monitor calls the internal disk, where the per-frame logs of FMDT, the console logs and the files of
    the dashboard go. A folder of the nights kept there shares its free space with them.
    (By the number of the file system: with btrfs, a folder in another subvolume than the home folder is not seen as
    on the internal disk, and keeps a line of its own in Monitor.)"""
    def dev(p):
        p = os.path.realpath(p)
        while not os.path.exists(p) and p != os.path.dirname(p):
            p = os.path.dirname(p)
        return os.stat(p).st_dev
    try:
        return bool(path) and dev(path) == dev(os.path.expanduser("~"))
    except OSError:
        return False


def fs_root(path):
    """Mount point of the file system holding `path` (or its nearest existing parent)."""
    p = os.path.realpath(path or "/")
    while not os.path.exists(p):
        p = os.path.dirname(p)
    while p != "/" and not os.path.ismount(p):
        p = os.path.dirname(p)
    return p


# ------------------------------------------------- the night folders ------------------------------------------------ #

def folders(count=True):
    """The folders of the nights, as they are now: [{key, path (None when its disk is not there), name, disk, label,
    write, default, state, free_gb, total_gb, nights, source, same}]. state: ok, read-only (cannot be written),
    missing, not mounted, not plugged in. The folder of --base comes first, for this run only (source: command line).
    One line per place: a place the file names twice, by hand (same: the keys of its other lines), is read only if
    one of its lines says so.
    count=False: `nights` is not counted (None), which lists each folder: for who only asks where the folders are."""
    conf, _ = load()
    ext = {d["uuid"]: d for d in external_disks()}
    out = []
    cli = CFG.get("base")
    if cli:
        out.append({"disk": "", "path": os.path.normpath(cli), "write": True, "default": True, "source": "command line"})
    for f in conf["folders"]:
        out.append(dict(f, source="file"))
    res, seen = [], {}
    for f in out:
        d = ext.get(f["disk"]) if f["disk"] else None
        if f["disk"]:
            label = d["label"] if d else next((k["label"] for k in conf["disks"] if k["uuid"] == f["disk"]), "")
            mounts = [d["mount"]] if d and d["mount"] else []
            if not mounts or not os.path.isdir(os.path.join(mounts[0], f["path"])):
                # lsblk does not show it mounted (it failed, answered before the disk was mounted, or is right), or
                # shows a place where the folder is not (it gives one mount point per device): the kernel has them all
                mounts += [m for m in kernel_mounts(f["disk"]) or [] if m not in mounts]
            mount = next((m for m in mounts if os.path.isdir(os.path.join(m, f["path"]))), mounts[0] if mounts else None)
            path = (os.path.join(mount, f["path"]) if f["path"] else mount) if mount else None
            state = None if mount else "not plugged in" if not d else "not mounted"
            name = "%s/%s" % (label or f["disk"][:8], f["path"]) if f["path"] else (label or f["disk"][:8])
        else:
            label, path, state, name = "", f["path"], None, f["path"]
        place = os.path.realpath(path) if path else None
        if place and place in seen:   # the same place twice (links resolved): one line, read only if one of the two says so
            k = seen[place]
            if k["source"] == "command line" and not f["write"]:
                # --base names a folder the file marks read only: the line of the file, which has the box to open it
                k.update(key=folder_key(f["disk"], f["path"]), path=path, name=name, disk=f["disk"], label=label, source="file")
            else:   # (the other lines of the file for this place; under --base, a line of the file that is not shown)
                k["same"].append(folder_key(f["disk"], f["path"]))
            k["write"] = k["write"] and f["write"]
            k["default"] = bool(k["write"] and (k["default"] or f["default"]))   # (the default of the place, whatever its line)
            continue
        if state is None:
            state = "missing" if not os.path.isdir(path) else "ok" if os.access(path, os.W_OK) else "read-only"
        free, total = disk_free_gb(path) if state in ("ok", "read-only") else (None, None)
        nights = None if not count else 0 if state not in ("ok", "read-only") else len(
            [x for x in glob.glob(os.path.join(glob.escape(path), "*")) if os.path.isdir(x)])
        res.append({"key": folder_key(f["disk"], f["path"]) if f["source"] == "file" else "cli:" + path,
                    "path": path, "name": name, "disk": f["disk"], "label": label, "write": f["write"],
                    "default": f["default"], "state": state, "free_gb": free, "total_gb": total, "nights": nights,
                    "source": f["source"], "same": []})
        if place:
            seen[place] = res[-1]
    if cli and res and res[0]["write"]:   # --base is the default of this run...
        for f in res[1:]:
            f["default"] = False
    elif cli and res:                     # ... unless the file says it is read only: the default of the file stays
        res[0]["default"] = False
    return res


def default_folder():
    """The folder Start records in when none is chosen: the default one if it can be written now, else the first
    one that can; None when there is none."""
    ok = [f for f in folders() if f["write"] and f["state"] == "ok"]
    return next((f for f in ok if f["default"]), ok[0] if ok else None)


DEFAULT = Cached(2, default_folder)   # for what asks it many times in a row


def custom_out(out, folder=None):
    """The folder a custom output folder of Start names: (path, None) or (None, why not). It is a name inside the
    folder of the nights chosen for the camera (`folder`: its path as Start sends it, else the default one), which it
    never leaves, not even through a link. A path (it begins with / or ~) is refused: Campaign writes only in the
    folders chosen in Machine > Disks and folders, and only in those open for writing. The name of a night (a date)
    is refused there: a camera would write its files at the root of a night."""
    out = (out or "").strip()
    if out.startswith("/") or out == "~" or out.startswith("~/"):
        return None, ("the custom output folder %s is a path: it is a name inside the folder of the nights of the camera. "
                      "To record somewhere else, add that folder in Machine > Disks and folders" % out)
    fold = write_folder(folder) if folder else default_folder()
    if not fold:
        return None, ("the custom output folder %s is a name inside the folder of the nights, and %s cannot be written now "
                      "(Machine > Disks and folders): choose another folder of the nights" % (out, folder or "none"))
    base = os.path.abspath(fold["path"])
    path = os.path.normpath(os.path.join(base, out))
    leaves = "the custom output folder %s leaves the folder of the nights %s%s: give a name inside it"
    if path == base or not path.startswith(base.rstrip(os.sep) + os.sep):
        return None, leaves % (out, base, "")
    real, rbase = os.path.realpath(path), os.path.realpath(base)   # a link inside the folder that points outside it
    if not real.startswith(rbase.rstrip(os.sep) + os.sep):
        return None, leaves % (out, base, " (through a link)")
    if NIGHT_NAME_RE.fullmatch(os.path.relpath(path, base).split(os.sep)[0]):
        return None, ("the custom output folder %s is the folder of a night in %s: choose that night instead, or another name"
                      % (out, base))
    return path, None


def write_folder(path):
    """The writable folder of the nights whose path is `path` (as Start sends it), else None. By any name of the
    folder: a schedule keeps the path it was made with, and the line of a place may since be shown under another
    (a link, --base, a place the file names twice)."""
    real = os.path.realpath(path) if path and os.path.isabs(path) else None
    return next((f for f in folders() if f["write"] and f["state"] == "ok" and
                 (f["path"] == path or (real is not None and os.path.realpath(f["path"]) == real))), None)


def _place(path):
    """What a folder IS, whatever it is named: (device, inode). None: it cannot be asked (not there)."""
    try:
        st = os.stat(path)
        return st.st_dev, st.st_ino
    except OSError:
        return None


def folder_of(path, listed=None):
    """The folder of the nights that holds `path` (links resolved), as folders() gives it (`listed`, when the caller
    has it: one list per question, lsblk is not asked twice with two answers): the most precise one when
    a folder is declared inside another, and the one that is read only when two are the same place. None: no folder
    of the nights holds it.
    A folder holds the path when it is one of the folders above it, by its name or because it is the same folder
    (_place): one folder has several names on a file system that ignores the case of the names (exFAT, FAT, APFS)
    and on a disk mounted at two places, and a name written another way must not escape the mark."""
    decl = [(f, fp, _place(fp)) for f, fp in ((f, os.path.realpath(f["path"]))
                                              for f in (folders(count=False) if listed is None else listed)
                                              if f["path"])]   # (no path: its disk is not mounted)
    p = os.path.realpath(path)
    while decl:
        here = _place(p)
        held = [f for f, fp, place in decl if fp == p or (here is not None and place == here)]
        if held:   # the first folder found going up is the most precise one
            return next((f for f in held if not f["write"]), held[0])
        up = os.path.dirname(p)
        if up == p:
            break
        p = up
    return None


NOT_MARKED = "its folder of the nights is not marked for writing (Machine > Disks and folders)"
NOT_WRITABLE = "its folder of the nights cannot be written now (the rights of the folder, or a disk mounted read-only)"
NOT_KNOWN = "the folders of the nights are not known (%s)"


def read_only(path, tree=False):
    """None, or why `path` is read only: it is in a folder of the nights that is not marked for writing in Machine >
    Disks and folders, or that cannot be written now. NOTHING of MeteorLink writes there, creates there or removes from
    there: the nights it holds are kept as they are. Asked before each write, never kept: the mark may change at any
    time. A path that no folder of the nights holds is not read only; when the file of the folders cannot be read,
    every path is: which folder is closed is not known then. tree: for what changes everything under `path` (a night
    moved to another layout): also read only when a folder that is read only is inside it."""
    err = load()[1]
    if err:
        return NOT_KNOWN % err
    listed = folders(count=False)   # (asks lsblk: before _EXT["failed"] is looked at, which is its answer)
    if _EXT["failed"] and any(f["disk"] and not f["write"] and not f["path"] and kernel_mounts(f["disk"]) is None
                              for f in listed):
        # a folder that is read only is on a disk, lsblk fails and the kernel does not say what is mounted: the disk
        # may be mounted anywhere. (A disk the kernel does not know is not plugged in: nothing is closed for that.)
        return NOT_KNOWN % "where the disks of this machine are mounted cannot be asked"
    f = folder_of(path, listed)
    why = None if not f else NOT_MARKED if not f["write"] else NOT_WRITABLE if f["state"] == "read-only" else None
    if why is None and tree:
        inside = next((x for x in listed if x["path"] and not x["write"] and _holds(path, x["path"])), None)
        if inside:
            return "the folder of the nights %s, inside it, is not marked for writing (Machine > Disks and folders)" % inside["path"]
    return why


def refusal(path, tree=False):
    """None, or the sentence that says that nothing is written at `path`, and why."""
    why = read_only(path, tree)
    return "%s is read only, nothing is written there: %s" % (path, why) if why else None


class MarksHost(host.Host):
    """What every program of MeteorLink on this machine answers to recording/ about the folders that are read only."""

    def read_only(self, path, tree=False):
        return read_only(path, tree)

    def announce(self, path):
        return writers.announce(path)

    def writing(self, path):
        return CHANGE   # (in the process that changes the mark; harmless in another one)


def install_marks(config=None, base=None):
    """For a program that is not Campaign (the tools, the packing of the logs): recording/ asks the folders of the
    nights of this machine before it writes. config, base: those Campaign was started with, when it says them."""
    if config:
        CFG["config"] = config
    if base:
        CFG["base"] = base
    host.set_host(MarksHost())


def night_bases():
    """Folders holding the night folders, for the Viewer: every folder that can be read now (the default one first).
    Asked by each request of the page that follows a night: the nights of each folder are not counted for it."""
    fl = [f for f in folders(count=False) if f["state"] in ("ok", "read-only")]
    return [f["path"] for f in sorted(fl, key=lambda f: not f["default"])]


NIGHT_NAME_RE = re.compile(r"\d{4}-\d{2}-\d{2}")   # the folder of a night: the date of its evening


def campaign_nights():
    """Night names offered by Start: the night folders already in any folder of the nights, and the night of today."""
    found = set()
    for b in night_bases():
        for d in glob.glob(os.path.join(glob.escape(b), "*")):
            if os.path.isdir(d) and NIGHT_NAME_RE.fullmatch(os.path.basename(d)):
                found.add(os.path.basename(d))
    found.add(default_night())
    return sorted(found)


def night_dir(night, folder=None):
    """<folder>/<night>; folder: the default one. None when there is no folder to write in."""
    base = folder or (default_folder() or {}).get("path")
    return os.path.join(base, str(night)) if base else None


# ----------------------------------------------- what the page changes ---------------------------------------------- #

def _running_outs():
    """The folders being recorded now (one per camera that records): the night of the runner goes on, or programs of
    it (its driver, FMDT, the log of the time) still run after a runner that crashed, until it starts again."""
    from meteorlink.campaign import nightctl, nightrun   # (here: what they import imports this module)
    outs = []
    for rid in nightctl.runner_ids():
        plan = nightctl.plan(rid)
        r = nightctl.state(rid, plan)
        if plan.get("out") and (nightctl.running(r) or (
                r.get("boot_id") == nightrun.boot_id() and nightrun.left_running(r, plan))):
            outs.append(os.path.realpath(plan["out"]))
    return outs


def running_outs():
    """The folders being recorded now, for who must not take the disk from a night (diskspeed.py)."""
    return _running_outs()


MEASURED = []   # the folders in which the speed of a disk is measured now (diskspeed.py): a file is written there
MAKING = []     # the folders, in those of the nights, of the files being made for a download or that wait for it (making.py)
LEAVE = []      # called with a folder about to be marked read only, or the mount point of a disk about to be unmounted: lets go of what only waits there
BEING_MADE = "a file is being made for a download in this folder: stop it in the Viewer, or wait for its end"
BEING_MEASURED = "the speed of this disk is being measured: try again in a moment"


def lsblk_failed():
    """Whether the last look at the external disks failed: external_disks() then gave none, which says nothing."""
    with LOCK:
        return bool(_EXT.get("failed"))


def disk_id(mount, inner):
    """What names a disk in what is kept of it (its speeds): "internal" for the disk of the home folder, the UUID
    of an external disk mounted at `mount`, else the mount point itself."""
    if inner:
        return "internal"
    at = os.path.realpath(mount)
    return next((d["uuid"] for d in external_disks() if d["uuid"] and d["mount"] and os.path.realpath(d["mount"]) == at), mount)


def _inside(path, folder):
    path, folder = os.path.realpath(path), os.path.realpath(folder)
    return path == folder or path.startswith(folder.rstrip("/") + "/")


def _holds(folder, path):
    """Whether `path` is `folder` or under it: by its name, or because one of the folders above it IS `folder`
    (_place: a file system that ignores the case of the names, a disk mounted at two places)."""
    if _inside(path, folder):
        return True
    want, p = _place(folder), os.path.realpath(path)
    while want is not None:
        if _place(p) == want:
            return True
        up = os.path.dirname(p)
        if up == p:
            break
        p = up
    return False


def _leave(path):
    for f in LEAVE if path else []:
        f(path)


def _written_now(now, removed=False):
    """None, or why the folder `now` (as folders() gives it) cannot be marked read only now, nor removed: a program of
    MeteorLink writes where its mark decides, and the mark promises that nothing does (a night that records; a program
    that said it writes: the per-frame logs of a night being packed, a tool of tools/; a preview kept there).
    removed: the folder was just taken out of the list; what is written where it was and is read only from now on."""
    path = now.get("path")
    if not path:
        return None   # (its disk is not mounted: nothing writes in it)
    # the keys of the place: under --base its line is the one of this run until the file marks it read only, and the
    # one of the file after (folders()), so the line found after the mark is written has another key than `now`
    keys = [now.get("key")] + (now.get("same") or [])

    def here(p):   # p is written under the mark of this folder: the most precise one that holds p, or p holds it
        if removed:
            return _holds(path, p) and read_only(p) is not None
        f = folder_of(p)
        return (f is not None and (f["key"] in keys or any(k in keys for k in f.get("same") or []))) or _holds(p, path)
    if any(here(o) for o in _running_outs()):
        return "a night running records in this folder: stop it first"
    if any(here(m) for m in list(MEASURED)):
        return "the speed of its disk is being measured in this folder: try again in a moment"
    who = sorted({what for where, what in writers.living() if where == "?" or here(where)})
    if who:
        return "a program of MeteorLink writes in this folder (%s): try again when it has ended" % ", ".join(who)
    from meteorlink.campaign import camera   # (here: it imports this module)
    if any(here(i["folder"]) for i in camera.previews() if i.get("folder")):   # (the server was told so: --preview-root)
        return "the preview of a camera is kept in this folder: stop it first"
    if any(here(m) for m in list(MAKING)):
        return BEING_MADE
    return None


def _not_busy(now):
    """_written_now(), once the files that only wait there for their download were let go: when nothing else is in the way."""
    busy = _written_now(now)
    if busy == BEING_MADE:
        _leave(now.get("path"))
        busy = _written_now(now)
    return busy


def mounted_ro(mount):
    """Whether what is mounted there is read-only (lsblk says it of the device, not of the mount)."""
    try:
        return bool(mount) and bool(os.statvfs(mount).f_flag & os.ST_RDONLY)
    except OSError:
        return False


def _said_unclean(dev, since, mark=None):
    """Whether the kernel said, since the mount, that the file system of dev was not properly unmounted. mark: where
    its log ended just before the mount (_kernel_mark): what comes after it counts. Without it, what is stamped
    after `since` (the clock of this program at the mount, which drifts from the one of the log by seconds over the
    days: a message can then be missed). Its log is read by the members of the groups adm and systemd-journal;
    False when it cannot be."""
    time.sleep(0.5)   # the journal gets the message a little after the mount
    rc, out = run(["journalctl", "-k", "-b", "-n", "400", "-o", "short-monotonic", "--no-pager"], timeout=10)
    name = "(%s)" % os.path.basename(dev)
    for line in out.splitlines() if rc == 0 else []:
        m = re.match(r"\[\s*(\d+\.\d+)\]", line)
        if m and (float(m.group(1)) > mark if mark is not None else float(m.group(1)) >= since - 0.5) and name in line \
                and "not properly unmounted" in line:
            return True
    return False


CLEAN = os.path.join(STATE_DIR, "disks_clean.json")   # {uuid: {boot, t}}: when this program last saw a disk clean


_CLEAN_LOCK = threading.Lock()


def _boot():
    """The id of this boot of the machine, "" when it is not known (nothing is then noted nor believed)."""
    from meteorlink.campaign import nightrun   # (here: not needed by anything else of this module)
    b = nightrun.boot_id()
    return "" if b == "?" else b


def _kernel_mark():
    """The time the kernel log gives to its last line (seconds since the boot, on its own clock: not the one of this
    program, which drifts from it over the days). None when the log cannot be read."""
    rc, out = run(["journalctl", "-k", "-b", "-n", "1", "-o", "short-monotonic", "--no-pager"], timeout=10)
    at = [m for m in (re.match(r"\[\s*(\d+\.\d+)\]", line) for line in out.splitlines()) if m] if rc == 0 else []
    return float(at[-1].group(1)) if at else None


def _seen_clean(uuid, mark=None):
    """The place in the kernel log (_kernel_mark, read just before the mount) before which nothing counts any more
    for this disk: Campaign mounted it after it and the kernel had nothing to say, so it was checked since. mark:
    note it now. None when the disk was not seen so during this boot. Kept on the disk of the machine: Campaign
    restarted still knows it. Only the disks of this boot are kept."""
    with _CLEAN_LOCK:
        boot = _boot()
        got = read_json(CLEAN, {})
        got = {k: v for k, v in got.items() if isinstance(v, dict) and v.get("boot") == boot} if isinstance(got, dict) and boot else {}
        if mark is not None and boot:
            got[uuid] = {"boot": boot, "t": float(mark)}
            try:
                write_json(CLEAN, got)
            except OSError:
                pass   # (not kept: the disk is looked up in the whole log again, as before)
        v = got.get(uuid, {}).get("t")
        return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _cut_since_plugged(dev, uuid=None):
    """Whether the kernel said, since the disk of dev was plugged in, that its file system was not properly unmounted.
    For a disk mounted by something else (the desktop, or Campaign before it was restarted). Linux keeps that mark on
    the disk until it is checked, however often it is mounted; what it said before Campaign itself saw the disk
    clean (_seen_clean: it was checked meanwhile) does not count."""
    rc, out = run(["journalctl", "-k", "-b", "-o", "short-monotonic", "--no-pager"], timeout=20)
    name, said = os.path.basename(dev or ""), False
    clean = _seen_clean(uuid) if uuid else None
    for line in out.splitlines() if rc == 0 and name else []:
        plugged = re.search(r"\[(\w+)\] Attached ", line)
        if plugged and re.fullmatch(re.escape(plugged.group(1)) + r"(p?\d+)?", name):
            said = False
        elif "(%s)" % name in line and "not properly unmounted" in line:
            at = re.match(r"\[\s*(\d+\.\d+)\]", line)
            if clean is None or not at or float(at.group(1)) > clean:   # (a line without its time counts)
                said = True
    return said


def _udisks(verb, uuid, *opts):
    rc, out = run(["udisksctl", verb, "--no-user-interaction", *opts, "-b", "/dev/disk/by-uuid/" + uuid], timeout=60)
    out = out.strip()
    if rc != 0 and "NotAuthorized" in out:
        out += " (no desktop session: the polkit rule of the install step polkit-disks is needed)"
    return rc == 0, out


def _mount(d, write=False):
    """Mount the disk d: (done, what was said). Without a journal in its file system it is first mounted read-only, and
    stays so if the kernel says that it was not properly unmounted, unless write is true (chosen in the page)."""
    uuid, look = d["uuid"], d["fs"] in NO_JOURNAL and not write
    mark = _kernel_mark() if look else None   # (where the kernel log ends before this mount)
    since = time.monotonic()
    LOOKED.add(uuid)
    ok, out = _udisks("mount", uuid, *(("-o", "ro") if look else ()))
    UNCLEAN.discard(uuid)
    if ok and look:
        if _said_unclean(d["dev"], since, mark):
            UNCLEAN.add(uuid)
            out += " (READ-ONLY: this disk was not properly unmounted, its files may be damaged)"
        else:
            if mark is not None:
                _seen_clean(uuid, mark)   # (what the log says up to there is of before the disk was checked)
            ok, out = _udisks("unmount", uuid)
            if ok:
                ok, out = _udisks("mount", uuid)
    if not ok:
        LOOKED.discard(uuid)   # not mounted by this process after all: looked up in the kernel log if it is found mounted
    LAST[uuid] = {"t": time.time(), "ok": ok, "msg": out}
    external_disks(fresh=True)
    return ok, out


def mount_disk(p):
    """POST /api/storage/mount {uuid, write}: mount an external disk plugged in (udisks). write: also when it was not
    properly unmounted; a disk mounted read-only is then mounted again for writing."""
    uuid = str(p.get("uuid") or "")
    d = next((x for x in external_disks(fresh=True) if x["uuid"] == uuid), None)
    if not d:
        return 404, {"error": "no external disk with this UUID is plugged in"}
    write = p.get("write") is True
    if d["mount"] and write and mounted_ro(d["mount"]):
        if any(_inside(m, d["mount"]) for m in list(MEASURED)):
            return 409, {"error": BEING_MEASURED}
        _leave(d["mount"])
        ok, out = _udisks("unmount", uuid)
        if not ok:
            return 500, {"error": out or "udisksctl failed (a program may still use the disk)"}
    elif d["mount"]:
        return 200, {"ok": True, "output": "%s is already mounted on %s" % (d["label"] or uuid, d["mount"])}
    HELD.discard(uuid)
    ok, out = _mount(d, write)
    return (200, {"ok": True, "output": out}) if ok else (500, {"error": out or "udisksctl failed"})


def unmount_disk(p):
    """POST /api/storage/unmount {uuid}: unmount an external disk before unplugging it. Refused while the night
    records on it; not mounted again automatically until it is unplugged."""
    uuid = str(p.get("uuid") or "")
    d = next((x for x in external_disks(fresh=True) if x["uuid"] == uuid), None)
    if not d or not d["mount"]:
        return 404, {"error": "this disk is not mounted"}
    if any(_inside(o, d["mount"]) for o in _running_outs()):
        return 409, {"error": "a night running records on this disk: stop it first"}
    if any(_inside(m, d["mount"]) for m in list(MEASURED)):
        return 409, {"error": BEING_MEASURED}
    _leave(d["mount"])
    if any(_inside(m, os.path.realpath(d["mount"])) or _inside(m, d["mount"]) for m in list(MAKING)):
        return 409, {"error": BEING_MADE.replace("in this folder", "on this disk")}
    rc, out = run(["udisksctl", "unmount", "--no-user-interaction", "-b", d["dev"] or "/dev/disk/by-uuid/" + uuid], timeout=60)
    LAST[uuid] = {"t": time.time(), "ok": rc == 0, "msg": out.strip()}
    external_disks(fresh=True)
    if rc != 0:
        return 500, {"error": out.strip() or "udisksctl failed (a program may still use the disk)"}
    HELD.add(uuid)
    return 200, {"ok": True, "output": out.strip()}


def mount_known(p=None):
    """POST /api/mount: mount every known disk plugged in and not mounted (Mount disks, and at start)."""
    conf, _ = load()
    known = {d["uuid"] for d in conf["disks"]}
    todo = [d for d in external_disks(fresh=True) if d["uuid"] in known and not d["mount"]]
    if not known:
        return 404, {"error": "no disk is known yet: add one in Machine, Disks and folders"}
    if not todo:
        return 200, {"ok": True, "output": "every known disk plugged in is already mounted"}
    lines, ok_all = [], True
    for d in todo:
        HELD.discard(d["uuid"])
        ok, out = _mount(d)
        ok_all &= ok
        lines.append("%s: %s" % (d["label"] or d["uuid"], out))
    return (200, {"ok": True, "output": "\n".join(lines)}) if ok_all else (500, {"error": "\n".join(lines)})


@_change
def set_disk(p):
    """POST /api/storage/disk {uuid, automount: bool} (known from now on) or {uuid, forget: true}."""
    uuid = str(p.get("uuid") or "")
    if not UUID_RE.match(uuid):
        return 400, {"error": "bad UUID"}
    conf, _ = load()
    k = next((d for d in conf["disks"] if d["uuid"] == uuid), None)
    if p.get("forget"):
        if any(f["disk"] == uuid for f in conf["folders"]):
            return 409, {"error": "folders of the nights are on this disk: remove them first"}
        conf["disks"] = [d for d in conf["disks"] if d["uuid"] != uuid]
    else:
        d = next((x for x in external_disks() if x["uuid"] == uuid), None)
        if not k:
            if not d:
                return 404, {"error": "no external disk with this UUID is plugged in"}
            k = {"uuid": uuid, "label": d["label"], "automount": False}
            conf["disks"].append(k)
        k["automount"] = p.get("automount") is True
        if d:
            k["label"] = d["label"]
    save(conf)
    return 200, {"ok": True}


@_change
def set_folder(p):
    """POST /api/storage/folder {action: add, path} | {action: remove|write|default, key, value}."""
    act = p.get("action")
    conf, _ = load()
    F = conf["folders"]
    if act == "add":
        path = str(p.get("path") or "")
        if not os.path.isabs(path) or re.search(r"[\x00-\x1f\x7f]", path):
            return 400, {"error": "an absolute path is expected"}
        path = os.path.realpath(path)
        if not os.path.isdir(path):
            return 404, {"error": "%s is not a folder" % path}
        if len(F) >= MAX_FOLDERS:
            return 400, {"error": "%d folders at most" % MAX_FOLDERS}
        mount = disk_of(path)
        d = next((x for x in external_disks() if x["mount"] and os.path.realpath(x["mount"]) == mount), None) if mount else None
        disk, sub = (d["uuid"], "" if path == mount else os.path.relpath(path, mount)) if d else ("", path)
        if any(folder_key(f["disk"], f["path"]) == folder_key(disk, sub) for f in F) or \
                any(f["path"] == path for f in folders() if f["source"] == "file"):
            return 409, {"error": "this folder is already in the list"}
        # (a folder inside one that is read only is read only until the operator ticks "write" for it: adding it
        # never opens by itself a part of what was closed)
        w = os.access(path, os.W_OK) and not read_only(path)
        F.append({"disk": disk, "path": sub, "write": w, "default": w and not any(f["default"] and f["write"] for f in F)})
        if d and not any(k["uuid"] == disk for k in conf["disks"]):   # its disk is known from now on
            conf["disks"].append({"uuid": disk, "label": d["label"], "automount": True})
        save(conf)
        return 200, {"ok": True, "key": folder_key(disk, sub)}
    key = str(p.get("key") or "")
    f = next((x for x in F if folder_key(x["disk"], x["path"]) == key), None)
    if not f:
        return 404, {"error": "no such folder in the list" + (" (it comes from --base, for this run only)" if key.startswith("cli:") else "")}
    now = next((x for x in folders() if key == x["key"] or key in x["same"]), {})
    before = None   # the folders as they were, when "write" is unticked or a folder removed: put back if a program
    # turns out to write
    # the other lines of the file for the same place (written by hand): what is asked of one is done to all
    same = [x for x in F if x is not f and folder_key(x["disk"], x["path"]) in [now.get("key")] + (now.get("same") or [])]
    if act == "remove":
        busy = _not_busy(now)   # (removed from inside a folder that is read only, it becomes read only)
        if busy:
            return 409, {"error": busy}
        before = [dict(x) for x in F]
        for x in [f] + same:
            F.remove(x)
    elif act == "write":
        v = p.get("value") is True
        if v and now.get("state") == "read-only":
            return 409, {"error": "this folder cannot be written (rights of the folder, or a disk mounted read-only)"}
        if not v and (f["write"] or any(x["write"] for x in same)):
            busy = _not_busy(now)
            if busy:
                return 409, {"error": busy}
            before = [dict(x) for x in F]
        for x in [f] + same:
            x["write"] = v
            if not v:
                x["default"] = False
    elif act == "default":
        if not f["write"]:
            return 409, {"error": "Start records only in a folder it may write: tick “write” first"}
        for x in F:
            x["default"] = x is f
    else:
        return 400, {"error": "action: add, remove, write or default"}
    if not any(x["default"] for x in F):   # always a default when a folder can be written
        nxt = next((x for x in F if x["write"]), None)
        if nxt:
            nxt["default"] = True
    save(conf)
    if before is not None:
        # looked at again now that the mark is written: a program that started meanwhile either said that it writes
        # before this look, and the mark is taken back, or reads the mark after it and writes nothing
        try:
            busy = _written_now(now, removed=True) if act == "remove" else _written_now(now)
        except Exception as e:   # not known: as if a program wrote there
            busy = "whether a program writes in this folder cannot be asked (%s: %s)" % (type(e).__name__, e)
        if busy:
            F[:] = before
            save(conf)
            return 409, {"error": busy}
    return 200, {"ok": True}


def browse(p):
    """POST /api/storage/browse {path}: the sub-folders of a folder, to choose a folder of the nights (a POST: for
    the operator only, as every POST). No path: the places to start from (home, external disks, the root)."""
    roots = [{"path": os.path.expanduser("~"), "name": "Home folder"}] + \
        [{"path": d["mount"], "name": "%s (external disk)" % (d["label"] or d["uuid"])} for d in external_disks() if d["mount"]] + \
        [{"path": "/", "name": "Whole machine"}]
    path = str(p.get("path") or "")
    if not path:
        return 200, {"path": None, "roots": roots}
    if not os.path.isabs(path):
        return 400, {"error": "an absolute path is expected"}
    path = os.path.realpath(path)
    try:
        names = sorted((e.name for e in os.scandir(path) if e.is_dir() and not e.name.startswith(".")), key=str.lower)
    except OSError as e:
        return 404, {"error": "%s cannot be read: %s" % (path, e.strerror or e)}
    mount = disk_of(path)
    d = next((x for x in external_disks() if x["mount"] and os.path.realpath(x["mount"]) == mount), None) if mount else None
    free, total = disk_free_gb(path)
    return 200, {"path": path, "parent": os.path.dirname(path) if path != "/" else None, "roots": roots,
                 "dirs": names[:1000], "more": max(0, len(names) - 1000), "writable": os.access(path, os.W_OK),
                 "disk": (d["label"] or d["uuid"]) if d else None, "free_gb": free, "total_gb": total}


def make_dir(p):
    """POST /api/storage/mkdir {path, name}: a new folder in `path` (to start a new campaign)."""
    path, name = str(p.get("path") or ""), str(p.get("name") or "").strip()
    if not os.path.isabs(path) or not NAME_RE.match(name) or name in (".", ".."):
        return 400, {"error": "a name without a slash is expected"}
    new = os.path.join(os.path.realpath(path), name)
    if os.path.lexists(new):
        return 409, {"error": "%s already exists" % new}
    with CHANGE:   # (the folder is not marked read only between the look and the making)
        closed = refusal(new)
        if closed:
            return 403, {"error": closed}
        try:
            os.mkdir(new, 0o755)
        except FileExistsError:
            return 409, {"error": "%s already exists" % new}
        except OSError as e:
            return 403, {"error": "%s cannot be made: %s" % (new, e.strerror or e)}
    return 200, {"ok": True, "path": new}


def storage(q=None):
    """GET /api/storage: the disks, the folders of the nights, and where they are kept."""
    conf, err = load()
    _, used = site_zone()
    return {"disks": disks_view(), "folders": folders(), "config": config_path(), "config_error": err,
            "cli": CFG.get("base") or None, "lsblk": bool(external_disks()) or _has_lsblk(),
            "time_zone": conf.get("site_time_zone") or "", "time_zone_used": used, "night_today": default_night()}


@_change
def set_time_zone(p):
    """POST /api/storage/timezone {tz}: the time zone of the site (a name of the tz database), "" for the one of this
    machine. Only MeteorLink uses it (the names of the nights): the clock and the time zone of the system are left."""
    tz = str(p.get("tz") or "").strip()
    if tz and not valid_zone(tz):
        return 400, {"error": "unknown time zone: %s (a name such as Europe/Paris, America/Santiago, UTC)" % tz}
    conf, _ = load()
    conf["site_time_zone"] = tz
    save(conf)
    return 200, {"ok": True, "night_today": default_night()}


def _has_lsblk():
    return run(["lsblk", "--version"], timeout=5)[0] == 0


def automount_once():
    """Mount the known disks marked automount that are plugged in and not mounted. A disk unmounted from the page
    waits until it is unplugged; a failure is tried again only after a minute. Returns the UUIDs tried."""
    conf, _ = load()
    auto = {d["uuid"] for d in conf["disks"] if d["automount"]}
    plugged = external_disks(fresh=True)
    HELD.intersection_update({d["uuid"] for d in plugged})   # unplugged: mounted again next time
    UNCLEAN.intersection_update({d["uuid"] for d in plugged})
    LOOKED.intersection_update({d["uuid"] for d in plugged})
    for d in plugged:
        if d["mount"] and d["fs"] in NO_JOURNAL and d["uuid"] not in LOOKED:   # not mounted by this process
            cut = _cut_since_plugged(d["dev"], d["uuid"])   # (the whole kernel log of this boot: it takes time)
            if d["uuid"] not in LOOKED:   # (else an operator mounted it meanwhile, and chose)
                if cut:
                    UNCLEAN.add(d["uuid"])
                    print("disk %s: it was not properly unmounted" % (d["label"] or d["uuid"]), flush=True)
                LOOKED.add(d["uuid"])   # last: "the answer is known" for who waits for it before writing (diskspeed.py)
    tried = []
    for d in plugged:
        last = LAST.get(d["uuid"])
        if d["uuid"] in auto and not d["mount"] and d["uuid"] not in HELD and \
                not (last and not last["ok"] and time.time() - last["t"] < 60):
            ok, out = _mount(d)
            tried.append(d["uuid"])
            print("automount %s: %s" % (d["label"] or d["uuid"], out), flush=True)
    return tried


def automount_loop(period=10):
    """automount_once() at start, then every `period` s (a thread of campaign.py serve)."""
    while True:
        try:
            automount_once()
        except Exception as e:   # never stop the loop
            print("automount: %s: %s" % (type(e).__name__, e), flush=True)
        time.sleep(period)
