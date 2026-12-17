"""External disks and night folders: where the nights are recorded, on whichever disk is mounted."""

import glob
import os
import re

from meteorlink.core import CFG, disk_free_gb, run
from meteorlink.campaign.runnight import default_night

SUBDIR = "meteors/Geminids_2026/ground/basler_1920_12mm"  # folder of the night folders, on every disk


def _unescape_mount(p):
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), p)   # /proc/mounts writes a space as \040


def mounted_disks():
    """External disks: the default disk (CFG disk, listed even when not mounted) + every block device mounted under
    /run/media/<user>/ or /media/<user>/ (where the desktop / udisks mounts removable disks)."""
    user = os.environ.get("USER") or os.path.basename(os.path.expanduser("~"))
    roots = ("/run/media/%s/" % user, "/media/%s/" % user)
    found = {}
    try:
        with open("/proc/self/mounts") as f:
            for line in f:
                parts = line.split()
                if len(parts) < 3 or not parts[0].startswith("/dev/"):
                    continue
                mnt = _unescape_mount(parts[1])
                if mnt.startswith(roots) or mnt == CFG["disk"]:
                    found[mnt] = {"dev": parts[0], "fs": parts[2], "ro": "ro" in parts[3].split(",") if len(parts) > 3 else False}
    except OSError:
        pass
    out = []
    for mnt in [CFG["disk"]] + sorted(m for m in found if m != CFG["disk"]):
        free, total = disk_free_gb(mnt) if mnt in found else (None, None)
        out.append({"mount": mnt, "name": os.path.basename(mnt), "mounted": mnt in found, "default": mnt == CFG["disk"],
                    "fs": found.get(mnt, {}).get("fs"), "ro": found.get(mnt, {}).get("ro", False),
                    "free_gb": free, "total_gb": total,
                    "base": os.path.join(mnt, SUBDIR)})
    return out


def disk_of(path):
    """Mount point (in mounted_disks) holding `path`, else None."""
    rp = os.path.realpath(path or "")
    best = None
    for d in mounted_disks():
        m = os.path.realpath(d["mount"])
        if d["mounted"] and (rp == m or rp.startswith(m + os.sep)) and (best is None or len(m) > len(best)):
            best = d["mount"]
    return best


def night_bases():
    """Folders holding the night folders: one per mounted disk (the default one first)."""
    return [d["base"] for d in mounted_disks() if d["mounted"] or d["default"]]


DEMO_DIRNAME = "dashboard_demo"   # demo nights: <disk>/dashboard_demo/<UTC start>, on whichever disk was chosen


def demo_root(disk=None):
    return os.path.join(disk or CFG["disk"], DEMO_DIRNAME)


def demo_roots():
    """Folders holding the demo nights: one per mounted disk (the default one first), like night_bases()."""
    return [demo_root(d["mount"]) for d in mounted_disks() if d["mounted"] or d["default"]]


def is_demo_folder(folder):
    rp = os.path.realpath(folder)
    return any(rp.startswith(os.path.realpath(r) + os.sep) for r in demo_roots())


def campaign_nights():
    """Night numbers offered by Start: the night folders already on any mounted disk, and the night of today."""
    found = set()
    for b in night_bases():
        for d in glob.glob(os.path.join(b, "*")):
            if os.path.isdir(d) and re.fullmatch(r"\d{1,2}", os.path.basename(d)):
                found.add(os.path.basename(d).zfill(2))
    found.add(default_night())
    return sorted(found)


def night_dir(night, disk=None):
    base = os.path.join(disk, SUBDIR) if disk and disk != CFG["disk"] else CFG["base"]
    return os.path.join(base, str(night))


DISK_LABELS = ["ExtremePro", "HDD Backup"]  # file system labels of the campaign disks (system/polkit-meteor-disks.rules)


def label_dev(label):
    """/dev/disk/by-label/ path of a file system label, escaped as udev does: "HDD Backup" -> "HDD\\x20Backup"
    (a space, like any character outside [A-Za-z0-9#+-.:=@_], becomes \\xHH)."""
    safe = set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789#+-.:=@_")
    return "/dev/disk/by-label/" + "".join(c if c in safe else "\\x%02x" % ord(c) for c in label)


def mount_ssd(p=None):
    """Mount the campaign disks (SSD, HDD) through udisks (same mount points as the GNOME automount). Needs the polkit
    rule when no desktop session is open (system/polkit-meteor-disks.rules, see README)."""
    labels = [os.path.basename(CFG["disk"])] + [l for l in DISK_LABELS if l != os.path.basename(CFG["disk"])]
    lines, ok_all, any_plugged = [], True, False
    mounted = {d["name"] for d in mounted_disks() if d["mounted"]}
    for label in labels:
        if label in mounted:
            lines.append("%s already mounted" % label)
            any_plugged = True
            continue
        dev = label_dev(label)
        if not os.path.exists(dev):
            lines.append("%s not plugged in" % label)
            continue
        any_plugged = True
        rc, out = run(["udisksctl", "mount", "--no-user-interaction", "-b", dev], timeout=30)
        if rc != 0:
            ok_all = False
            if "NotAuthorized" in out:
                out += " (not authorized without a desktop session: install the polkit rule, README)"
        lines.append("%s: %s" % (label, out.strip()))
    if not any_plugged:
        return 404, {"error": "no campaign disk plugged in (%s)" % ", ".join(labels)}
    if ok_all:
        return 200, {"ok": True, "output": "\n".join(lines)}
    return 500, {"error": "\n".join(lines)}
