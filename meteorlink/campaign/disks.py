"""Disks and folders of the nights: the external disks Campaign may mount, and the folders that hold the nights.

Both are chosen in the Machine tab (Disks and folders) and kept in a TOML file, campaign.toml, so that they stay
the same from one start of `campaign.py serve` to the next (`--config`; default `~/.config/meteorlink/`):

    site_time_zone = "Europe/Paris"   # names the nights (YYYY-MM-DD of the evening, local time); empty: the machine's

    [[folders]]                 # a folder that holds night folders: <folder>/<night>
    disk = "5E2C-91A0"          # on this external disk (UUID of its file system): path is inside it, so that the
    path = "meteors/2026/cam1"  #   folder is found again wherever the disk is mounted next time; no disk: absolute
    write = true                # Start may record a night in it (else the Viewer only reads it)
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
"""

import glob
import json
import os
import re
import threading
import time

from meteorlink.core import CFG, Cached, disk_free_gb, run
from meteorlink.campaign.nightname import default_night
from meteorlink.recording import layout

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
    """The configuration as Campaign uses it, from what the file holds: what is not understood is left out."""
    folders, disks, seen = [], [], set()
    for f in raw.get("folders", []) if isinstance(raw.get("folders"), list) else []:
        if not isinstance(f, dict) or not isinstance(f.get("path"), str):
            continue
        disk = f.get("disk") if isinstance(f.get("disk"), str) and UUID_RE.match(f.get("disk") or "") else ""
        # on a disk: a path inside it ("" for its root), never above it; else an absolute path
        path = os.path.normpath("/" + f["path"]).lstrip("/") if disk else os.path.normpath(f["path"]) if f["path"] else ""
        if not disk and not os.path.isabs(path):
            continue
        key = folder_key(disk, path)
        if key in seen:
            continue
        seen.add(key)
        folders.append({"disk": disk, "path": path, "write": f.get("write") is True, "default": f.get("default") is True})
    for d in raw.get("disks", []) if isinstance(raw.get("disks"), list) else []:
        if isinstance(d, dict) and isinstance(d.get("uuid"), str) and UUID_RE.match(d["uuid"]) \
                and d["uuid"] not in {x["uuid"] for x in disks}:
            disks.append({"uuid": d["uuid"], "label": str(d.get("label") or ""), "automount": d.get("automount") is True})
    tz = raw.get("site_time_zone")
    return {"folders": folders[:MAX_FOLDERS], "disks": disks, "site_time_zone": tz if isinstance(tz, str) and valid_zone(tz) else ""}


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
    except OSError:
        sig = (path, None)
    with LOCK:
        if sig != _CONF["sig"]:
            conf, err = {"folders": [], "disks": [], "site_time_zone": ""}, None
            if sig[1] is not None:
                try:
                    if tomllib is None:
                        raise ValueError("Python 3.11 or newer is needed to read it")
                    with open(path, "rb") as f:
                        conf = _clean(tomllib.load(f))
                except (OSError, ValueError) as e:
                    err = "%s cannot be read: %s" % (path, e)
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
    os.replace(tmp, path)
    with LOCK:
        _CONF["sig"] = None   # read again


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
        return []
    try:
        top = json.loads(out).get("blockdevices") or []
    except ValueError:
        return []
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


_EXT = {"t": 0.0, "v": []}


def external_disks(fresh=False):
    """The file systems of the external disks plugged in now: [{uuid, label, dev, fs, size_gb, mount, ro}]
    (lsblk, at most every 2 s)."""
    with LOCK:
        if fresh or time.time() - _EXT["t"] > 2:
            _EXT.update(t=time.time(), v=_lsblk())
        return [dict(d) for d in _EXT["v"]]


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
    write, default, state, free_gb, total_gb, nights, source}]. state: ok, read-only (cannot be written), missing,
    not mounted, not plugged in. The folder of --base comes first, for this run only (source: command line).
    count=False: `nights` is not counted (None), which lists each folder: for who only asks where the folders are."""
    conf, _ = load()
    ext = {d["uuid"]: d for d in external_disks()}
    out = []
    cli = CFG.get("base")
    if cli:
        out.append({"disk": "", "path": os.path.normpath(cli), "write": True, "default": True, "source": "command line"})
    for f in conf["folders"]:
        out.append(dict(f, source="file"))
    res, seen = [], set()
    for f in out:
        d = ext.get(f["disk"]) if f["disk"] else None
        if f["disk"]:
            label = d["label"] if d else next((k["label"] for k in conf["disks"] if k["uuid"] == f["disk"]), "")
            path = (os.path.join(d["mount"], f["path"]) if f["path"] else d["mount"]) if d and d["mount"] else None
            state = "not plugged in" if not d else "not mounted" if not d["mount"] else None
            name = "%s/%s" % (label or f["disk"][:8], f["path"]) if f["path"] else (label or f["disk"][:8])
        else:
            label, path, state, name = "", f["path"], None, f["path"]
        if path and path in seen:
            continue
        if path:
            seen.add(path)
        if state is None:
            state = "missing" if not os.path.isdir(path) else "ok" if os.access(path, os.W_OK) else "read-only"
        free, total = disk_free_gb(path) if state in ("ok", "read-only") else (None, None)
        nights = None if not count else 0 if state not in ("ok", "read-only") else len(
            [x for x in glob.glob(os.path.join(glob.escape(path), "*")) if os.path.isdir(x)])
        res.append({"key": folder_key(f["disk"], f["path"]) if f["source"] == "file" else "cli:" + path,
                    "path": path, "name": name, "disk": f["disk"], "label": label, "write": f["write"],
                    "default": f["default"], "state": state, "free_gb": free, "total_gb": total, "nights": nights,
                    "source": f["source"]})
    if cli and res:   # --base is the default of this run
        for f in res[1:]:
            f["default"] = False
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
    """The writable folder of the nights whose path is `path` (as Start sends it), else None."""
    return next((f for f in folders() if f["write"] and f["state"] == "ok" and f["path"] == path), None)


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
    """The folders being recorded now (one per camera that records)."""
    from meteorlink.campaign.night import current_nights   # night.py imports what imports this module
    return [os.path.realpath(n["out"]) for n, _, _ in current_nights() if n.get("running") and n.get("out")]


def _inside(path, folder):
    path, folder = os.path.realpath(path), os.path.realpath(folder)
    return path == folder or path.startswith(folder.rstrip("/") + "/")


def mounted_ro(mount):
    """Whether what is mounted there is read-only (lsblk says it of the device, not of the mount)."""
    try:
        return bool(mount) and bool(os.statvfs(mount).f_flag & os.ST_RDONLY)
    except OSError:
        return False


def _said_unclean(dev, since):
    """Whether the kernel said, since `since` (seconds since the boot), that the file system of dev was not properly
    unmounted. Its log is read by the members of the groups adm and systemd-journal; False when it cannot be."""
    time.sleep(0.5)   # the journal gets the message a little after the mount
    rc, out = run(["journalctl", "-k", "-b", "-n", "400", "-o", "short-monotonic", "--no-pager"], timeout=10)
    name = "(%s)" % os.path.basename(dev)
    for line in out.splitlines() if rc == 0 else []:
        m = re.match(r"\[\s*(\d+\.\d+)\]", line)
        if m and float(m.group(1)) >= since - 0.5 and name in line and "not properly unmounted" in line:
            return True
    return False


def _cut_since_plugged(dev):
    """Whether the kernel said, since the disk of dev was plugged in, that its file system was not properly unmounted.
    For a disk mounted by something else (the desktop, or Campaign before it was restarted). Linux keeps that mark on
    the disk until it is checked, however often it is mounted."""
    rc, out = run(["journalctl", "-k", "-b", "-o", "short-monotonic", "--no-pager"], timeout=20)
    name, said = os.path.basename(dev or ""), False
    for line in out.splitlines() if rc == 0 and name else []:
        plugged = re.search(r"\[(\w+)\] Attached ", line)
        if plugged and re.fullmatch(re.escape(plugged.group(1)) + r"(p?\d+)?", name):
            said = False
        elif "(%s)" % name in line and "not properly unmounted" in line:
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
    since = time.monotonic()
    LOOKED.add(uuid)
    ok, out = _udisks("mount", uuid, *(("-o", "ro") if look else ()))
    UNCLEAN.discard(uuid)
    if ok and look:
        if _said_unclean(d["dev"], since):
            UNCLEAN.add(uuid)
            out += " (READ-ONLY: this disk was not properly unmounted, its files may be damaged)"
        else:
            ok, out = _udisks("unmount", uuid)
            if ok:
                ok, out = _udisks("mount", uuid)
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
        w = os.access(path, os.W_OK)
        F.append({"disk": disk, "path": sub, "write": w, "default": w and not any(f["default"] and f["write"] for f in F)})
        if d and not any(k["uuid"] == disk for k in conf["disks"]):   # its disk is known from now on
            conf["disks"].append({"uuid": disk, "label": d["label"], "automount": True})
        save(conf)
        return 200, {"ok": True, "key": folder_key(disk, sub)}
    key = str(p.get("key") or "")
    f = next((x for x in F if folder_key(x["disk"], x["path"]) == key), None)
    if not f:
        return 404, {"error": "no such folder in the list" + (" (it comes from --base, for this run only)" if key.startswith("cli:") else "")}
    now = next((x for x in folders() if x["key"] == key), {})
    if act == "remove":
        if now.get("path") and any(_inside(o, now["path"]) for o in _running_outs()):
            return 409, {"error": "a night running records in this folder: stop it first"}
        F.remove(f)
    elif act == "write":
        v = p.get("value") is True
        if v and now.get("state") == "read-only":
            return 409, {"error": "this folder cannot be written (rights of the folder, or a disk mounted read-only)"}
        f["write"] = v
        if not v:
            f["default"] = False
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
            LOOKED.add(d["uuid"])
            if _cut_since_plugged(d["dev"]):
                UNCLEAN.add(d["uuid"])
                print("disk %s: it was not properly unmounted" % (d["label"] or d["uuid"]), flush=True)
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
