#!/usr/bin/env python3
"""A folder of the nights that is read only (Machine > Disks and folders, "write" not ticked): NOTHING of MeteorLink
writes there. The labels of the Viewer, the trajectories of a run, a new folder, the tools, the runner of a night:

    python3 dev/test_readonly.py

Folders of a temporary folder, no disk, no camera. The proof asked of each part is the same one: the tree of the
folder that is read only (names, sizes, dates, contents) is the same before and after.
"""

import contextlib
import hashlib
import io
import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(1, os.path.dirname(os.path.abspath(__file__)))
from meteorlink.core import CFG  # noqa: E402
from meteorlink.campaign import camera, disks, nightrun, procs, recordinghost  # noqa: E402
from meteorlink.recording import groundtruth, host, logz, replay, review, segz, writers  # noqa: E402
import test_trajectories as tt  # noqa: E402  (a made-up run of FMDT and its frame logs)

FAILS = []
N = [0]


def check(what, ok, detail=""):
    N[0] += 1
    print(("  ok    " if ok else "  FAIL  ") + what + ((" -- " + str(detail)[:400]) if not ok and detail != "" else ""))
    if not ok:
        FAILS.append(what)


class Site(recordinghost.CampaignHost):
    """The host of Campaign, without the state of this machine: no night records."""

    def running_night(self):
        return {"running": False}


TMP = os.path.realpath(tempfile.mkdtemp())
STATE = os.path.join(TMP, "state")
CONF = os.path.join(TMP, "conf", "campaign.toml")
OPEN, CLOSED = os.path.join(TMP, "nights_open"), os.path.join(TMP, "nights_closed")
RUNNING = []   # the folders "being recorded", for disks._running_outs


REAL_OUTS = disks._running_outs


def setup():
    CFG.update(config=CONF, base=None)
    disks.run = lambda cmd, timeout=10, env=None: (0, '{"blockdevices": []}')   # no external disk: folders only
    disks._running_outs = lambda: [os.path.realpath(x) for x in RUNNING]
    review.GT_DIR = os.path.join(STATE, "ground_truth")
    writers.DIR = os.path.join(STATE, "writers")
    procs.PREVIEWS_DIR, procs.LEGACY_PREVIEW = os.path.join(STATE, "previews"), os.path.join(STATE, "preview.json")   # (not those of this machine)
    replay.set_traj_dir(replay.TRAJ_IN_RUN, os.path.join(STATE, "traj_cache"))
    host.set_host(Site())
    for d in (OPEN, CLOSED):
        os.makedirs(d)


def add(path):
    code, r = disks.set_folder({"action": "add", "path": path})
    assert code == 200, r
    return r["key"]


def mark(key, write):
    return disks.set_folder({"action": "write", "key": key, "value": write})


def tree(folder):
    """What a folder holds: every name under it with its kind, size, date and contents."""
    out = {}
    for d, dirs, files in os.walk(folder):
        for n in dirs + files:
            p = os.path.join(d, n)
            st = os.lstat(p)
            if stat.S_ISREG(st.st_mode):
                with open(p, "rb") as f:
                    out[os.path.relpath(p, folder)] = ("file", st.st_size, st.st_mtime_ns, hashlib.sha1(f.read()).hexdigest())
            else:
                out[os.path.relpath(p, folder)] = ("dir" if stat.S_ISDIR(st.st_mode) else "other", st.st_mtime_ns)
    return out


def end_all():
    """As when the programs that said they write (in this process) end: their locks go with them."""
    for fd in list(writers.HELD):
        os.close(fd)
    writers.HELD.clear()


def same(before, folder):
    now = tree(folder)
    diff = sorted(k for k in set(before) | set(now) if before.get(k) != now.get(k))
    return not diff, diff[:8]


W, H, FB, FRAMES = 4, 2, 8, 50


def make_night(folder, t0=1.7976e9):
    """A small night the Viewer opens: one session, one raw segment of FRAMES frames, its csv."""
    import datetime as dt
    stamp = lambda t: dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y%m%d_%H%M%S.%f")
    os.makedirs(folder)
    with open(os.path.join(folder, "session_%s.json" % stamp(t0)), "w") as f:
        json.dump({"width": W, "height": H, "frame_bytes": FB, "pixel_format": "Mono8", "resulting_frame_rate": 25}, f)
    seg = os.path.join(folder, "seg_" + stamp(t0))
    with open(seg + ".bin", "wb") as f:
        f.write(bytes(range(FB)) * FRAMES)
    with open(seg + ".csv", "w") as f:
        f.write("Local_UT,Hardware_BlockID,Status,Frame_Index,Camera_Timestamp\n")
        f.write("".join("%s,1,OK,%d,1\n" % (stamp(t0 + g / 25), g) for g in range(FRAMES)))
    return seg + ".bin"


def make_packable(parent, name):
    """A night whose run of FMDT has its frame logs kept elsewhere, as Campaign keeps them: (night, run, logs)."""
    night, logs = os.path.join(parent, name), os.path.join(TMP, "share", name, tt.RUN, "log")
    run = os.path.join(night, "fmdt", tt.RUN)
    os.makedirs(run)
    tt.make_logs(logs)
    with open(os.path.join(run, "log_path.txt"), "w") as f:
        f.write(logs + "\n")
    with open(os.path.join(run, "tracks.txt"), "w") as f:
        f.write("# Tracks [0]:\n" + tt.ENDED)
    return night, run, logs


def entry(gb, ge, **kw):
    return dict({"class": "meteor", "gbeg": gb, "gend": ge, "xbeg": 1, "ybeg": 1, "xend": 2, "yend": 1}, **kw)


# ---------------------------------------------------------------------------------------------------------------- #
def test_question(K):
    print("which paths are read only")
    ro = disks.read_only
    check("a path in a folder marked for writing: not read only", ro(os.path.join(OPEN, "2026-12-27", "cam", "x")) is None)
    check("a path in a folder not marked for writing: read only, and why",
          ro(os.path.join(CLOSED, "2026-12-12", "cam", "x")) == disks.NOT_MARKED and ro(CLOSED) == disks.NOT_MARKED)
    check("a path that no folder of the nights holds: not read only", ro(os.path.join(TMP, "elsewhere", "x")) is None and ro("/") is None)
    check("a name that only begins like a folder that is read only is not in it", ro(CLOSED + "_other/x") is None)
    check("the most precise folder decides: one marked for writing inside one that is read only",
          ro(os.path.join(CLOSED, "sub_open", "n")) is None and ro(os.path.join(CLOSED, "sub_openx")) == disks.NOT_MARKED)
    check("the most precise folder decides: one that is read only inside one marked for writing",
          ro(os.path.join(OPEN, "sub_closed", "n")) == disks.NOT_MARKED)
    os.symlink(os.path.join(CLOSED, "2026-12-12"), os.path.join(OPEN, "link"))
    check("a link in a folder marked for writing that leads into one that is read only: read only",
          ro(os.path.join(OPEN, "link", "cam")) == disks.NOT_MARKED)
    os.remove(os.path.join(OPEN, "link"))
    check("the sentence of a refusal names the path and the reason",
          disks.refusal(os.path.join(CLOSED, "x")) == host.refusal(os.path.join(CLOSED, "x")) and
          host.refusal(os.path.join(CLOSED, "x")).startswith(os.path.join(CLOSED, "x") + " is read only") and
          disks.NOT_MARKED in host.refusal(os.path.join(CLOSED, "x")) and host.refusal(OPEN) is None)
    check("the host of Campaign answers with the folders of the nights",
          issubclass(recordinghost.CampaignHost, disks.MarksHost) and
          recordinghost.CampaignHost.read_only is disks.MarksHost.read_only and host.Host().read_only(CLOSED) is None)
    # the same place named twice (a link, a file written by hand): the one that is read only decides
    conf, _ = disks.load()
    os.symlink(OPEN, os.path.join(TMP, "alias"))
    disks.save(dict(conf, folders=conf["folders"] + [{"disk": "", "path": os.path.join(TMP, "alias"), "write": False, "default": False}]))
    check("the same place named twice, once read only: read only", ro(os.path.join(OPEN, "n")) == disks.NOT_MARKED)
    disks.save(conf)
    os.remove(os.path.join(TMP, "alias"))
    check("(back as it was)", ro(os.path.join(OPEN, "n")) is None)
    # one folder under two names that no link explains: a disk mounted at two places, a file system that ignores case
    real, twin = disks._place, os.path.join(TMP, "twin")
    os.makedirs(os.path.join(twin, "2026-12-12"))
    disks._place = lambda p: real(CLOSED) if p == twin else real(p)   # (twin IS the folder that is read only)
    check("a path under another name of a folder that is read only: read only, whatever the name says",
          ro(os.path.join(twin, "2026-12-12", "cam", "x")) == disks.NOT_MARKED and ro(twin) == disks.NOT_MARKED and
          ro(os.path.join(TMP, "elsewhere", "x")) is None and ro(os.path.join(OPEN, "n")) is None)
    code, r = disks.set_folder({"action": "add", "path": twin})
    f = next((x for x in disks.folders() if x["path"] == twin), {})
    check("that other name, added as a folder of the nights, is read only until it is ticked", code == 200 and f.get("write") is False, (code, r))
    check("and a path in a folder that does not exist yet is still found by its name",
          ro(os.path.join(CLOSED, "not", "there", "yet")) == disks.NOT_MARKED and ro(os.path.join(OPEN, "not", "there")) is None)
    disks.set_folder({"action": "remove", "key": r.get("key")})
    disks._place = real
    shutil.rmtree(twin)
    other = os.path.join(TMP, os.path.basename(CLOSED).upper())   # the same folder in capitals, where the case is ignored
    if os.path.isdir(other) and os.path.samefile(other, CLOSED):
        check("a folder that is read only, named in another case on a file system that ignores it: read only",
              ro(os.path.join(other, "2026-12-12", "cam", "x")) == disks.NOT_MARKED and ro(other) == disks.NOT_MARKED)
    else:
        print("  --    (this file system keeps the case of the names: a folder has one name here)")
    code, r = disks.set_folder({"action": "add", "path": os.path.join(CLOSED, "inside")})
    f = next(x for x in disks.folders() if x["path"] == os.path.join(CLOSED, "inside"))
    check("a folder added inside one that is read only is read only until it is ticked", code == 200 and f["write"] is False)
    disks.set_folder({"action": "remove", "key": r["key"]})
    if os.geteuid() != 0:   # (root writes everywhere: nothing to see)
        locked = os.path.join(TMP, "nights_locked")
        os.makedirs(os.path.join(locked, "n"))
        k = add(locked)
        os.chmod(locked, 0o555)
        check("a folder marked for writing that cannot be written now: read only, and why",
              ro(os.path.join(locked, "n", "x")) == disks.NOT_WRITABLE)
        os.chmod(locked, 0o755)
        disks.set_folder({"action": "remove", "key": k})
    with open(CONF, "rb") as f:
        good = f.read()
    with open(CONF, "wb") as f:
        f.write(b"folders = [ this is not TOML\n")
    why = ro(os.path.join(OPEN, "x"))
    check("the file of the folders cannot be read: every path is read only, which folder is closed is not known",
          bool(why) and why.startswith(disks.NOT_KNOWN.split("(")[0]) and bool(ro(os.path.join(TMP, "elsewhere"))), why)
    # ... and Campaign does not write over it: the folders and their marks are in it
    refused = [disks.set_time_zone({"tz": "UTC"}), disks.set_folder({"action": "add", "path": os.path.join(TMP, "elsewhere")}),
               disks.set_folder({"action": "write", "key": K["closed"], "value": True}),
               disks.set_disk({"uuid": "ABCD-1234", "forget": True})]
    with open(CONF, "rb") as f:
        kept = f.read()
    check("no change of the page is taken while it cannot be read: the file is left as it is",
          all(c == 409 and "nothing is changed" in r["error"] for c, r in refused) and kept == b"folders = [ this is not TOML\n"
          and not os.path.exists(CONF + ".bak"), refused)
    for bad, what in ((b'[folders]\npath = "%s"\nwrite = false\n' % CLOSED.encode(), "a table where a list is expected"),
                      (good + b'\n[[folders]]\nwrite = false\n', "a folder without a path"),
                      (good + b'\n[[folders]]\npath = "not/absolute"\nwrite = false\n', "a folder whose path is not absolute"),
                      (good + b'\n[[folders]]\ndisk = "not a uuid"\npath = "/n"\nwrite = false\n', "a folder on a disk that is not one")):
        with open(CONF, "wb") as f:
            f.write(bad)
        why = ro(os.path.join(OPEN, "x"))
        check("a folder of the file that is not understood (%s): its mark is not dropped, every path is read only" % what,
              bool(why) and why.startswith(disks.NOT_KNOWN.split("(")[0]), why)
    with open(CONF, "wb") as f:   # the same folder twice in the file: read only if one of the two says so
        f.write(b'[[folders]]\npath = "%s"\nwrite = true\n\n[[folders]]\npath = "%s"\nwrite = false\n' % (OPEN.encode(), OPEN.encode()))
    check("the same folder twice in the file, once read only: read only, on one line",
          ro(os.path.join(OPEN, "x")) == disks.NOT_MARKED and len(disks.folders()) == 1 and disks.load()[1] is None)
    with open(CONF, "wb") as f:
        f.write(good)
    check("(read again: back as it was)", ro(os.path.join(OPEN, "x")) is None and ro(CLOSED) == disks.NOT_MARKED)
    if os.geteuid() != 0:   # a file that is there and cannot be looked at is not "no file"
        os.chmod(os.path.dirname(CONF), 0)
        why = ro(os.path.join(OPEN, "x"))
        os.chmod(os.path.dirname(CONF), 0o755)
        check("the file of the folders cannot even be looked at (rights): every path is read only",
              bool(why) and why.startswith(disks.NOT_KNOWN.split("(")[0]), why)
        check("(looked at again: back as it was)", ro(os.path.join(OPEN, "x")) is None and ro(CLOSED) == disks.NOT_MARKED)
        st = os.stat(CONF)
        os.utime(CONF, ns=(st.st_atime_ns, st.st_mtime_ns + 10 ** 9))   # (written again, so read again)
        os.chmod(CONF, 0)
        why = ro(os.path.join(OPEN, "x"))
        os.chmod(CONF, 0o644)   # (neither its date nor its size change)
        check("the file cannot be opened (rights): every path is read only; it can again, unchanged: it is read again",
              bool(why) and why.startswith(disks.NOT_KNOWN.split("(")[0]) and ro(os.path.join(OPEN, "x")) is None
              and ro(CLOSED) == disks.NOT_MARKED, (why, ro(os.path.join(OPEN, "x"))))
    # --base names a folder the file marks read only: the mark of the file stays, on the line of the file
    CFG["base"] = CLOSED
    f0 = disks.folders()[0]
    check("--base on a folder the file marks read only: read only, and it is the line of the file, which has the box",
          ro(os.path.join(CLOSED, "x")) == disks.NOT_MARKED and f0["path"] == CLOSED and f0["write"] is False and f0["key"] == K["closed"]
          and f0["source"] == "file" and not f0["default"] and len([f for f in disks.folders() if f["path"] == CLOSED]) == 1, f0)
    CFG["base"] = OPEN
    L = disks.folders()
    check("--base on a folder the file marks for writing: one line, the one of this run, its default",
          L[0]["source"] == "command line" and L[0]["write"] and L[0]["default"] and L[0]["same"] == [K["open"]]
          and len([f for f in L if os.path.realpath(f["path"]) == OPEN]) == 1 and not any(f["default"] for f in L[1:]), L[0])
    RUNNING.append(os.path.join(OPEN, "2026-12-27", "cam"))
    code, r = mark(K["open"], False)
    RUNNING.clear()
    check("its line of the file, which is not shown then, is not marked read only under a night either",
          code == 409 and "records in this folder" in r["error"] and disks.read_only(os.path.join(OPEN, "x")) is None, (code, r))
    link = os.path.join(TMP, "link_to_closed")
    os.symlink(CLOSED, link)
    CFG["base"] = link
    L = disks.folders()
    check("--base through a link to that folder: the same line, read only, and Start takes a folder it may write",
          L[0]["source"] == "file" and L[0]["key"] == K["closed"] and L[0]["path"] == CLOSED and L[0]["write"] is False and not L[0]["default"]
          and len([f for f in L if os.path.realpath(f["path"]) == CLOSED]) == 1 and (disks.default_folder() or {}).get("path") == OPEN,
          (L[0], disks.default_folder()))
    link_o = os.path.join(TMP, "link_to_open")
    os.symlink(OPEN, link_o)
    CFG["base"] = None
    check("Start finds a folder by another of its names (a schedule keeps the path it was made with), not one that is read only",
          (disks.write_folder(link_o) or {}).get("path") == OPEN and (disks.write_folder(OPEN) or {}).get("path") == OPEN
          and disks.write_folder(link) is None and disks.write_folder(CLOSED) is None and disks.write_folder("nights_open") is None)
    os.remove(link)
    os.remove(link_o)
    CFG["base"] = os.path.join(TMP, "base_elsewhere")
    f0 = disks.folders()[0]
    check("--base on a folder that is not in the file: written, the default of this run",
          ro(os.path.join(TMP, "base_elsewhere", "x")) is None and f0["write"] and f0["default"] and f0["source"] == "command line")
    CFG["base"] = None


def test_disk(K):
    print("a folder that is read only on an external disk")
    uuid, mount = "ABCD-1234", os.path.join(TMP, "media", "my disk")
    os.makedirs(os.path.join(mount, "kept", "2026-12-12"))
    dev, by_uuid, mounts = os.path.join(TMP, "dev_sdz1"), os.path.join(TMP, "by-uuid"), os.path.join(TMP, "mounts")
    open(dev, "w").close()
    os.makedirs(by_uuid)
    os.symlink(dev, os.path.join(by_uuid, uuid))
    kept = (disks.run, disks.MOUNTS, disks.BY_UUID)
    conf, _ = disks.load()
    disks.save(dict(conf, folders=conf["folders"] + [{"disk": uuid, "path": "kept", "write": False, "default": False}]))
    ro, inside = disks.read_only, os.path.join(mount, "kept", "2026-12-12", "x")

    def lsblk(answer):
        disks.run = lambda cmd, timeout=10, env=None: answer
        disks._EXT.update(t=0, failed=False)   # (asked again at once, as by a program that never asked)
    listed = json.dumps({"blockdevices": [{"name": "sdz1", "path": dev, "uuid": uuid, "label": "Kept", "fstype": "exfat", "size": 10 ** 9,
                                           "mountpoint": mount, "rm": True, "hotplug": True, "tran": "usb", "type": "part", "ro": False}]})
    try:
        disks.MOUNTS, disks.BY_UUID = mounts, by_uuid
        with open(mounts, "w") as f:
            f.write("/dev/root / ext4 rw 0 0\nproc /proc proc rw 0 0\n")
        lsblk((0, listed))
        check("its disk is mounted: read only, and why", ro(inside) == disks.NOT_MARKED and ro(os.path.join(mount, "other")) is None)
        lsblk((0, '{"blockdevices": []}'))
        check("its disk is not mounted: nothing to keep from being written, the other folders are as they are",
              ro(inside) is None and ro(os.path.join(OPEN, "x")) is None and ro(CLOSED) == disks.NOT_MARKED)
        with open(mounts, "w") as f:   # as the kernel writes it: a space is \040
            f.write("/dev/root / ext4 rw 0 0\n%s %s exfat rw 0 0\n" % (dev, mount.replace(" ", "\\040")))
        check("the kernel says where a disk is mounted, spaces and all", disks.kernel_mounts(uuid) == [mount] and disks.kernel_mounts("0000-0000") == [])
        check("lsblk does not show the disk mounted (asked too early) and the kernel does: read only", ro(inside) == disks.NOT_MARKED)
        bound = os.path.join(TMP, "media", "bound")   # the disk mounted at a second place, where the folder is not
        os.makedirs(bound)
        with open(mounts, "w") as f:
            f.write("%s %s exfat rw 0 0\n%s %s exfat rw 0 0\n" % (dev, bound, dev, mount.replace(" ", "\\040")))
        lsblk((0, listed.replace(json.dumps(mount), json.dumps(bound))))
        f = next(x for x in disks.folders() if x["disk"] == uuid)
        check("lsblk names a mount point where the folder is not (it gives one per device): the kernel has the one where it is",
              json.dumps(bound) in listed.replace(json.dumps(mount), json.dumps(bound)) and f["path"] == os.path.join(mount, "kept")
              and f["state"] == "ok" and ro(inside) == disks.NOT_MARKED, f)
        with open(mounts, "w") as f:
            f.write("/dev/root / ext4 rw 0 0\n%s %s exfat rw 0 0\n" % (dev, mount.replace(" ", "\\040")))
        lsblk((1, ""))
        f = next(x for x in disks.folders() if x["disk"] == uuid)
        check("lsblk fails while the disk is mounted: still read only, by what the kernel says",
              ro(inside) == disks.NOT_MARKED and f["path"] == os.path.join(mount, "kept") and f["state"] == "ok" and ro(os.path.join(OPEN, "x")) is None, f)
        k = disks.folder_key(uuid, "kept")
        check("(ticked for a moment)", mark(k, True)[0] == 200 and ro(inside) is None)
        RUNNING.append(os.path.join(mount, "kept", "2026-12-27", "cam"))
        code, r = mark(k, False)
        check("lsblk fails and a night records on the disk: its folder cannot be marked read only", code == 409 and "records in this folder" in r["error"], (code, r))
        RUNNING.clear()
        check("(read only again)", mark(k, False)[0] == 200 and ro(inside) == disks.NOT_MARKED)
        disks.MOUNTS = os.path.join(TMP, "no_such_list")
        lsblk((1, ""))   # (the first question of a program: a tool, the runner of a night)
        why = ro(os.path.join(OPEN, "x"))
        check("lsblk fails and the kernel gives no list: where that folder is cannot be known, every path is read only",
              bool(why) and "cannot be asked" in why and bool(ro(inside)), why)
        disks.MOUNTS, disks.BY_UUID = mounts, os.path.join(TMP, "no_such_links")
        lsblk((1, ""))
        why = ro(os.path.join(OPEN, "x"))
        check("lsblk fails and the kernel has no list of the disks by their UUID: the same",
              bool(why) and "cannot be asked" in why and disks.kernel_mounts(uuid) is None, why)
        disks.BY_UUID = by_uuid
        os.remove(os.path.join(by_uuid, uuid))
        check("lsblk fails and the kernel does not know the disk (it is not plugged in): nothing is closed for that",
              disks.kernel_mounts(uuid) == [] and ro(os.path.join(OPEN, "x")) is None and ro(CLOSED) == disks.NOT_MARKED)
        os.symlink(dev, os.path.join(by_uuid, uuid))
        lsblk((0, '{"blockdevices": []}'))
        check("lsblk answers again: as before", ro(os.path.join(OPEN, "x")) is None and ro(CLOSED) == disks.NOT_MARKED)
    finally:
        disks.run, disks.MOUNTS, disks.BY_UUID = kept
        disks._EXT["t"] = 0
        check("(the folder of the disk is taken out of the list)", disks.set_folder({"action": "remove", "key": disks.folder_key(uuid, "kept")})[0] == 200)


def test_labels(K):
    print("the labels of a night (the Viewer)")
    mark(K["closed"], True)
    night = os.path.join(CLOSED, "2026-12-12", "cam")
    make_night(night)
    gen = review.gt_list({"folder": night})["gen"]   # (the state of the night the frames are numbered in: asked with a label)
    p = lambda **kw: dict({"folder": night, "author": "tester", "gen": gen}, **kw)
    r1 = review.gt_save(p(entry=entry(3, 9)))
    r2 = review.gt_save(p(entry=entry(20, 24, **{"class": "plane"})))
    r3 = review.gt_save(p(entry=dict(entry(3, 11), id=r1[1]["id"])))
    check("while its folder is marked for writing, labels are saved", [r[0] for r in (r1, r2, r3)] == [200, 200, 200], (r1, r2, r3))
    check("the labels are in the night", os.path.isfile(r1[1]["gt"]["file"]) and r1[1]["gt"]["file"].startswith(night + os.sep))
    open_ctx = review.GtContext(p())   # (a request that began before the folder was closed)
    check("the folder is marked read only", mark(K["closed"], False)[0] == 200)
    before, backup = tree(CLOSED), tree(review.GT_DIR)
    r = review.gt_list(p())
    check("the labels are still listed, and said read only with the reason",
          len(r["entries"]) == 2 and r.get("readonly") is True and disks.NOT_MARKED in r.get("note", "") and
          r["can_undo"] is False and r["can_redo"] is False, {k: r.get(k) for k in ("readonly", "note", "can_undo")})
    refused = lambda x: isinstance(x, tuple) and x[0] == 403 and x[1].get("readonly") is True and disks.NOT_MARKED in x[1]["error"]
    check("a new label: refused (403)", refused(review.gt_save(p(entry=entry(30, 31)))))
    check("a change of a label: refused", refused(review.gt_save(p(entry=dict(entry(4, 9), id=r1[1]["id"])))))
    check("a label deleted: refused", refused(review.gt_delete(p(id=r2[1]["id"]))))
    check("undo, redo: refused", refused(review.gt_undo(p())) and refused(review.gt_redo(p())) and
          refused(review.gt_undo(p(seq=r3[1]["seq"]))))
    check("a request that asks nothing valid is refused the same way, before anything is looked at",
          refused(review.gt_save(p(entry={"class": "nothing"}))))
    s, raised = open_ctx.store, []
    mem = json.dumps(s.entries, sort_keys=True)
    for name, call in (("put", lambda: s.put({"class": "meteor", "frame_beg": 1, "frame_end": 2}, "tester")),
                       ("delete", lambda: s.delete(r2[1]["id"], "tester")), ("undo", lambda: s.undo(None, "tester")),
                       ("redo", lambda: s.redo(None, "tester")), ("the file itself", s._write)):
        try:
            call()
            raised.append(name + " went through")
        except groundtruth.ReadOnly:
            pass
    check("the store itself refuses each change (a request that began before the mark)", not raised, raised)
    check("and what it holds in memory is as it was", mem == json.dumps(s.entries, sort_keys=True) and len(s.entries) == 2)

    class Flip(Site):   # the folder is closed between the look of the route and the write of the store
        calls = 0

        def read_only(self, path):
            Flip.calls += 1
            return None if Flip.calls == 1 else disks.read_only(path)

    host.set_host(Flip())
    r = review.gt_save(p(entry=entry(40, 41)))
    host.set_host(Site())
    check("closed between the look and the write: refused by the store, 403", refused(r) and Flip.calls >= 2, r)
    ok, diff = same(before, CLOSED)
    check("NOTHING changed in the folder that is read only", ok, diff)
    ok, diff = same(backup, review.GT_DIR)
    check("nor in the copy of the labels the application keeps", ok, diff)
    check("the folder is marked for writing again", mark(K["closed"], True)[0] == 200)
    r = review.gt_save(p(entry=entry(30, 31)))
    check("the mark is asked at each change: a label is saved again", r[0] == 200 and len(r[1]["gt"]["entries"]) == 3 and
          "readonly" not in r[1]["gt"], r)
    mark(K["closed"], False)


def test_trajectories(K):
    print("the trajectories of a run of FMDT")
    mark(K["closed"], True)
    run, _ = tt.make_run(CLOSED, "2026-12-13")
    mark(K["closed"], False)
    cache = replay.TRAJ_CLOSED[0]
    before = tree(CLOSED)
    r = tt.read_all(run)
    check("the frame logs of a run in a folder that is read only are read", r.complete and len(r.tracks) > 10)
    replay._save_trajectories(run, r)
    kept = sorted(os.listdir(cache)) if os.path.isdir(cache) else []
    ok, diff = same(before, CLOSED)
    check("they are saved in the folder of the application, NOTHING in the run", ok and len(kept) == 1 and
          replay.TRAJ_CLOSED_RE.fullmatch(kept[0]) is not None, (diff, kept))
    saved = replay._load_trajectories(run)
    check("and read from there the next time", saved is not None and len(saved.tracks) == len(r.tracks) and
          replay._traj_saved(run) == os.path.join(cache, kept[0]))
    ok, diff = same(before, CLOSED)
    check("reading them changes nothing either", ok, diff)
    # at most TRAJ_CLOSED_MAX files there, the newest; what is not one of them is never removed
    old_max, replay.TRAJ_CLOSED_MAX = replay.TRAJ_CLOSED_MAX, 3
    for i in range(6):
        path = os.path.join(cache, "%024x.json" % i)
        with open(path, "w") as f:
            f.write("{}")
        os.utime(path, (1000 + i, 1000 + i))
    with open(os.path.join(cache, "notes.txt"), "w") as f:
        f.write("not a file of the cache")
    os.utime(os.path.join(cache, "notes.txt"), (1, 1))
    os.remove(os.path.join(cache, kept[0]))
    replay._save_trajectories(run, tt.read_all(run))
    left = sorted(os.listdir(cache))
    check("the folder of the application keeps the newest files only, and removes nothing else",
          len(left) == 4 and "notes.txt" in left and kept[0] in left and "%024x.json" % 5 in left and "%024x.json" % 0 not in left, left)
    replay.TRAJ_CLOSED_MAX = old_max
    mark(K["closed"], True)
    replay._save_trajectories(run, tt.read_all(run))
    check("marked for writing again: they are saved in the run, as before, and read from it",
          os.path.isfile(os.path.join(run, replay.TRAJ_FILE)) and replay._traj_saved(run) == os.path.join(run, replay.TRAJ_FILE) and
          replay._load_trajectories(run) is not None)
    mark(K["closed"], False)
    replay.set_traj_dir(None)
    before = tree(CLOSED)
    replay._save_trajectories(run, tt.read_all(run))
    check("an application that saves no trajectories (the Catalog) still writes nowhere", same(before, CLOSED)[0])
    replay.set_traj_dir(replay.TRAJ_IN_RUN, cache)


def test_folders(K):
    print("Machine > Disks and folders: a new folder, the mark")
    before = tree(CLOSED)
    code, r = disks.make_dir({"path": CLOSED, "name": "new"})
    check("a new folder in a folder that is read only: refused (403)", code == 403 and disks.NOT_MARKED in r["error"] and
          not os.path.exists(os.path.join(CLOSED, "new")) and same(before, CLOSED)[0], (code, r))
    code, r = disks.make_dir({"path": OPEN, "name": "new"})
    check("in a folder marked for writing: made", code == 200 and os.path.isdir(os.path.join(OPEN, "new")), (code, r))
    code, r = disks.make_dir({"path": os.path.join(OPEN, "sub_closed"), "name": "new"})
    check("in a folder that is read only inside it: refused", code == 403 and not os.path.exists(os.path.join(OPEN, "sub_closed", "new")))
    is_write = lambda: next(f["write"] for f in disks.folders() if f["key"] == K["open"])
    RUNNING.append(os.path.join(OPEN, "2026-12-27", "cam"))
    code, r = mark(K["open"], False)
    check("a night records in the folder: it cannot be marked read only", code == 409 and "records in this folder" in r["error"] and is_write(), (code, r))
    RUNNING.clear()
    night = os.path.join(OPEN, "2026-12-26", "cam")
    os.makedirs(night)
    # what Campaign itself finds: a night that goes on, and the driver a runner that crashed left running
    from meteorlink.campaign import nightctl
    saved, nightctl.STATE_DIR = nightctl.STATE_DIR, os.path.join(TMP, "campaign_state")
    try:
        f = nightctl.files("cam")
        os.makedirs(os.path.dirname(f["plan"]))
        drv = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)  # meteorlink-fakedrv"])
        plan = {"plan_id": "p", "out": night, "driver": {"binary": "/x/meteorlink-fakedrv"}, "fmdt": {"enabled": False}}
        nightrun.write_json(f["plan"], plan)
        run = {"plan_id": "p", "status": "running", "boot_id": nightrun.boot_id(), "pids": {"runner": os.getpid()}}
        nightrun.write_json(f["run"], run)
        check("Campaign sees the folder of a night that goes on", REAL_OUTS() == [os.path.realpath(night)])
        dead = subprocess.Popen([sys.executable, "-c", "pass"])
        dead.wait()
        nightrun.write_json(f["run"], dict(run, pids={"runner": dead.pid, "driver": drv.pid}))
        check("and the one of a night whose runner crashed while its driver still writes", REAL_OUTS() == [os.path.realpath(night)])
        nightrun.write_json(f["run"], dict(run, pids={"runner": dead.pid, "driver": os.getpid()}))
        check("a number given since to another program is not a driver", REAL_OUTS() == [])
        drv.kill()
        drv.wait()
        nightrun.write_json(f["run"], dict(run, status="failed", pids={"runner": dead.pid, "driver": drv.pid}))
        check("nothing of the night lives any more: nobody writes there", REAL_OUTS() == [])
    finally:
        nightctl.STATE_DIR = saved
    check("a program says that it writes in a night", writers.announce(night, "the packing of some logs") is True
          and writers.writers_in(OPEN) == [os.path.realpath(night)]
          and writers.writers_in(CLOSED) == [] and writers.writers_in(night) == [os.path.realpath(night)])
    check("said once: saying it again, or for a file of the night, holds nothing more (and does not wait for itself)",
          writers.announce(night) is True and writers.announce(os.path.join(night, "fmdt", "x.logz")) is True and len(writers.HELD) == 1
          and len(os.listdir(writers.DIR)) == 1)
    code, r = mark(K["open"], False)
    check("a program of MeteorLink writes in the folder (logs being packed): it cannot be marked read only, and which program is said",
          code == 409 and "writes in this folder (the packing of some logs)" in r["error"] and is_write(), (code, r))
    sub = add(os.path.join(OPEN, "new"))   # a folder of its own inside OPEN, marked for writing
    check("nor can a folder be taken out of the list under a program that writes in it (inside a folder that is read only, it would be)",
          disks.set_folder({"action": "remove", "key": K["open"]})[0] == 409 and is_write())
    writers.announce(os.path.join(OPEN, "new", "2026-12-27"), "a tool")
    RUNNING.append(os.path.join(OPEN, "new", "2026-12-26", "cam"))

    end_all()
    writers.announce(os.path.join(OPEN, "new", "2026-12-27"), "a tool")
    code, r = mark(K["open"], False)
    check("what writes in a folder of its own inside this one does not stop the mark of this one: that folder keeps its own mark",
          code == 200 and not is_write() and disks.read_only(os.path.join(OPEN, "new", "2026-12-27", "x")) is None, (code, r))
    check("(and for writing again)", mark(K["open"], True)[0] == 200 and is_write())
    code, r = mark(sub, False)
    check("that folder itself cannot be marked: a night records in it", code == 409 and "records in this folder" in r["error"], (code, r))
    RUNNING.clear()
    code, r = mark(sub, False)
    check("nor when only the tool writes in it", code == 409 and "(a tool)" in r["error"], (code, r))
    end_all()
    writers.announce(TMP, "a tool on everything")
    code, r = mark(K["open"], False)
    check("a program that said it writes in a folder above this one writes in this one too", code == 409 and "a tool on everything" in r["error"], (code, r))
    end_all()
    check("(that folder of its own is taken out of the list)", disks.set_folder({"action": "remove", "key": sub})[0] == 200)
    check("the program has ended: nobody writes there any more, and its file is removed",
          writers.writers_in(OPEN) == [] and os.listdir(writers.DIR) == [])
    # a program in a process of its own, killed: the lock goes with the process, whatever its end
    code_ = ("import sys, time; sys.path.insert(0, %r)\nfrom meteorlink.recording import writers\nwriters.DIR = %r\n"
             "print(writers.announce(%r), flush=True)\ntime.sleep(60)\n" % (ROOT, writers.DIR, night))
    proc = subprocess.Popen([sys.executable, "-c", code_], stdout=subprocess.PIPE, text=True)
    said = proc.stdout.readline().strip()
    check("another process says that it writes: seen from here", said == "True" and writers.writers_in(OPEN) == [os.path.realpath(night)], said)
    check("the mark is refused meanwhile", mark(K["open"], False)[0] == 409)
    proc.send_signal(signal.SIGKILL)
    proc.wait()
    check("killed: nobody writes there any more, and the file it left is removed", writers.writers_in(OPEN) == [] and os.listdir(writers.DIR) == [])
    # a program that starts to write between the look and the mark: the mark is taken back
    looks, real = [], disks._written_now
    disks._written_now = lambda folder: (looks.append(folder), None if len(looks) == 1 else "a program started meanwhile")[1]
    code, r = mark(K["open"], False)
    check("a program that begins to write while the mark is set: the mark is taken back", code == 409 and len(looks) == 2 and is_write() and
          disks.read_only(os.path.join(OPEN, "x")) is None, (code, r, looks))

    def fails(folder):
        looks.append(folder)
        if len(looks) > 3:
            raise RuntimeError("no answer")
    disks._written_now = fails
    code, r = mark(K["open"], False)
    disks._written_now = real
    check("whether a program writes cannot be asked once the mark is written: the mark is taken back too",
          code == 409 and "cannot be asked" in r["error"] and is_write(), (code, r))
    # one change at a time, and no write of the server between its look at the mark and its write
    import threading
    done, lab = [], os.path.join(OPEN, "2026-12-19", "cam")
    make_night(lab)
    with disks.CHANGE:
        t1 = threading.Thread(target=lambda: done.append(("zone", disks.set_time_zone({"tz": ""})[0])))
        t2 = threading.Thread(target=lambda: done.append(("label", review.gt_save({"folder": lab, "author": "t", "entry": entry(1, 2), "gen": review.gt_list({"folder": lab})["gen"]})[0])))
        t3 = threading.Thread(target=lambda: done.append(("folder", disks.make_dir({"path": OPEN, "name": "made_late"})[0])))
        for t in (t1, t2, t3):
            t.start()
        for t in (t1, t2, t3):
            t.join(0.4)
        waited = not done and t1.is_alive() and t2.is_alive() and t3.is_alive() and not os.path.exists(os.path.join(OPEN, "made_late"))
    for t in (t1, t2, t3):
        t.join(20)
    check("a change of the folders, a label being saved and a new folder wait for the change in progress to be over",
          waited and sorted(done) == [("folder", 200), ("label", 200), ("zone", 200)] and host.writing(OPEN) is disks.CHANGE, (waited, done))
    code, r = mark(K["open"], False)
    check("nobody writes: the folder is marked read only", code == 200 and not is_write() and disks.read_only(os.path.join(OPEN, "x")) == disks.NOT_MARKED)
    check("and for writing again", mark(K["open"], True)[0] == 200 and is_write())
    # a folder taken out of the list inside one that is read only becomes read only: looked at again once written,
    # as for the mark (a program that said it writes after the first look, and asked before the list was written)
    real_save, late = disks.save, os.path.join(CLOSED, "sub_open", "2026-12-20")

    def save_then(conf):
        real_save(conf)
        if not writers.HELD:
            writers.announce(late, "a tool started just then")
    disks.save = save_then
    code, r = disks.set_folder({"action": "remove", "key": K["sub_open"]})
    disks.save = real_save
    check("a folder is not taken out of the list, inside one that is read only, under a program that started meanwhile: put back",
          code == 409 and "a tool started just then" in r["error"] and disks.read_only(late) is None
          and any(f["key"] == K["sub_open"] and f["write"] for f in disks.folders()), (code, r))
    end_all()
    # the same under --base, where the line of the folder is the one of this run and becomes the one of the file once
    # the file marks it read only: the look made after the mark is written still finds who writes there
    CFG["base"] = OPEN
    late = os.path.join(OPEN, "2026-12-20")

    def save_then2(conf):
        real_save(conf)
        if not writers.HELD:
            writers.announce(late, "a tool started just then")
    disks.save = save_then2
    code, r = mark(K["open"], False)
    disks.save = real_save
    check("--base on a folder of the file: its box is not unticked under a program that started meanwhile, the mark is taken back",
          code == 409 and "a tool started just then" in r["error"] and disks.read_only(late) is None
          and next(f["write"] for f in disks.load()[0]["folders"] if f["path"] == OPEN) is True, (code, r))
    end_all()
    check("nobody writes: unticked by the box of the line of this run, then it is the line of the file, read only; ticked again",
          mark(K["open"], False)[0] == 200 and disks.folders()[0]["source"] == "file" and disks.read_only(late) == disks.NOT_MARKED
          and mark(K["open"], True)[0] == 200 and disks.folders()[0]["source"] == "command line" and disks.read_only(late) is None)
    CFG["base"] = None
    # the preview of a camera, when the server was told to keep the previews in a folder of the nights
    real_prev = camera.previews
    camera.previews = lambda: [{"folder": os.path.join(OPEN, "previews", "p1"), "camera": "x"}]
    code, r = mark(K["open"], False)
    camera.previews = lambda: [{"folder": os.path.join(TMP, "ram", "p1"), "camera": "x"}]
    code2 = mark(K["open"], False)[0]
    camera.previews = real_prev
    check("the preview of a camera is kept in the folder: it cannot be marked read only; kept elsewhere (in memory), it can",
          code == 409 and "preview" in r["error"] and code2 == 200 and not is_write(), (code, r, code2))
    check("(for writing again)", mark(K["open"], True)[0] == 200 and is_write() and camera.previews() == [])
    # a program that cannot say that it writes (the disk of the state folder is full) goes on, and never waits for itself
    import errno
    end_all()
    real_write, res = os.write, []

    def full(fd, data):
        raise OSError(errno.ENOSPC, "No space left on device")
    os.write = full
    t = threading.Thread(target=lambda: res.extend([writers.announce(night, "x"), writers.announce(night, "x")]), daemon=True)
    t.start()
    t.join(10)
    os.write = real_write
    check("saying it fails (the disk of the state folder is full): it is told so, twice, and does not wait for a lock of its own",
          res == [False, False] and not writers.HELD and writers.writers_in(night) == [], res)
    check("and holds nothing: it says it for good once it can", writers.announce(night, "x") is True and writers.writers_in(night) == [os.path.realpath(night)])
    end_all()
    # a place the file names on two lines (written by hand: through a link, or as a disk and as its path): what is
    # asked of the line shown is done to both
    twice, link = os.path.join(TMP, "twice"), os.path.join(TMP, "twice_link")
    os.makedirs(twice)
    os.symlink(twice, link)
    k1, k2 = add(twice), disks.folder_key("", link)
    conf, _ = disks.load()
    disks.save(dict(conf, folders=conf["folders"] + [{"disk": "", "path": link, "write": False, "default": False}]))
    lines = [f for f in disks.folders() if os.path.realpath(f["path"]) == twice]
    both = lambda: [f["write"] for f in disks.load()[0]["folders"] if f["path"] in (twice, link)]
    disks.save(dict(conf, folders=[dict(f, default=False) for f in conf["folders"]] + [{"disk": "", "path": link, "write": True, "default": True}]))
    lines = [f for f in disks.folders() if os.path.realpath(f["path"]) == twice]
    check("the default of a place is the one of any of its lines (the line that is not shown has it)",
          len(lines) == 1 and lines[0]["default"] and (disks.default_folder() or {}).get("path") == twice, lines)
    disks.save(dict(conf, folders=conf["folders"] + [{"disk": "", "path": link, "write": False, "default": False}]))
    lines = [f for f in disks.folders() if os.path.realpath(f["path"]) == twice]
    check("a place the file names on two lines, one of them read only: one line, read only",
          len(lines) == 1 and lines[0]["key"] == k1 and lines[0]["write"] is False and lines[0]["same"] == [k2]
          and disks.read_only(os.path.join(twice, "x")) == disks.NOT_MARKED, lines)
    check("ticked: both lines are, and the place can be written", mark(k1, True)[0] == 200 and both() == [True, True]
          and disks.read_only(os.path.join(twice, "x")) is None, both())
    check("unticked by the key of the line that is not shown: both lines are", mark(k2, False)[0] == 200 and both() == [False, False]
          and disks.read_only(os.path.join(twice, "x")) == disks.NOT_MARKED, both())
    check("removed: both lines go, none is left that would open the place",
          disks.set_folder({"action": "remove", "key": k1})[0] == 200 and both() == [] and len(disks.load()[0]["folders"]) == len(conf["folders"]) - 1, both())


def test_runner(K):
    print("the runner of a night")
    state = os.path.join(TMP, "runner_state")

    def runner(out, cfg):
        rid = "r%d" % len(os.listdir(os.path.join(state, "nights"))) if os.path.isdir(os.path.join(state, "nights")) else "r0"
        f = nightrun.files(state, rid)
        os.makedirs(os.path.dirname(f["plan"]), exist_ok=True)
        plan = {"out": out, "driver": {"binary": sys.executable}, "fmdt": {"enabled": False}, "mount": None}
        if cfg is not None:
            plan["folders_cfg"] = cfg
        nightrun.write_json(f["plan"], plan)
        return nightrun.Runner(state, rid)

    cfg = {"config": CONF, "base": None}
    out = os.path.join(CLOSED, "2026-12-28", "cam")
    before = tree(CLOSED)
    r = runner(out, cfg)
    why = r.check(False)
    check("a night whose folder is read only does not start, and why is said", bool(why) and out in why and disks.NOT_MARKED in why, why)
    check("nor is it resumed (the mark was set since it was started)", r.check(True) == why)
    check("nothing was created there", same(before, CLOSED)[0] and not os.path.exists(os.path.join(CLOSED, "2026-12-28")))
    check("a night in a folder marked for writing starts", runner(os.path.join(OPEN, "2026-12-28", "cam"), cfg).check(False) is None)
    check("a night in no folder of the nights (a runner started by hand) starts", runner(os.path.join(TMP, "byhand", "n"), cfg).check(False) is None)
    r = runner(os.path.join(OPEN, "2026-12-28", "cam"), cfg)
    check("the tools the runner starts are told where the folders are kept", r.folders_env() == {"METEORLINK_CAMPAIGN_CONFIG": CONF} and
          runner(out, None).folders_env() == {})
    with open(CONF, "rb") as f:
        good = f.read()
    with open(CONF, "wb") as f:
        f.write(b"folders = [ this is not TOML\n")
    why = runner(os.path.join(OPEN, "2026-12-28", "cam"), cfg).check(False)
    with open(CONF, "wb") as f:
        f.write(good)
    check("the file of the folders cannot be read: no night starts until it can", bool(why) and "not known" in why, why)
    real = disks.refusal

    def broken(path):
        raise RuntimeError("no answer")
    disks.refusal = broken
    why = runner(os.path.join(OPEN, "2026-12-28", "cam"), cfg).check(False)
    disks.refusal = real
    check("the question itself fails: no night starts (nothing is written where it is not known)",
          bool(why) and "cannot be asked" in why and "RuntimeError" in why, why)
    host.set_host(Site())
    CFG.update(config=CONF, base=None)


def tool(name, *args):
    env = dict(os.environ, METEORLINK_CAMPAIGN_CONFIG=CONF, HOME=os.path.join(TMP, "home"), PYTHONDONTWRITEBYTECODE="1")
    env.pop("XDG_CONFIG_HOME", None)
    env.pop("METEORLINK_CAMPAIGN_BASE", None)
    r = subprocess.run([sys.executable, os.path.join(ROOT, "tools", name)] + list(args), capture_output=True, text=True, env=env, timeout=120)
    return r.returncode, r.stdout + r.stderr


def test_tools(K):
    print("the tools (tools/segz.py, tools/logz.py, tools/night.py)")
    geo = ["--width", str(W), "--height", str(H), "--pixel-format", "Mono8", "--frame-bytes", str(FB)]
    seg_closed = os.path.join(CLOSED, "2026-12-12", "cam", [n for n in os.listdir(os.path.join(CLOSED, "2026-12-12", "cam")) if n.endswith(".bin")][0])
    seg_open = make_night(os.path.join(OPEN, "2026-12-20", "cam"))
    refused = lambda rc, out: rc != 0 and "is read only, nothing is written there" in out and disks.NOT_MARKED in out
    mark(K["closed"], True)
    night_closed, _, logs = make_packable(CLOSED, "2026-12-14")
    mark(K["closed"], False)
    before = tree(CLOSED)
    rc, out = tool("segz.py", "compress", "--codec", "none", seg_closed, *geo)
    check("segz compress of a segment in a folder that is read only: refused", refused(rc, out), (rc, out))
    rc, out = tool("segz.py", "compress", "--codec", "none", os.path.join(CLOSED, "2026-12-12", "cam"))
    check("segz compress of a night there: refused", refused(rc, out), (rc, out))
    rc, out = tool("segz.py", "compress", "--codec", "none", seg_open, "--out", os.path.join(CLOSED, "2026-12-12", "cam"), *geo)
    check("segz compress into a folder that is read only (--out): refused", refused(rc, out), (rc, out))
    rc, out = tool("segz.py", "compress", "--codec", "none", seg_open, *geo)
    packed = seg_open + "z"
    check("segz compress in a folder marked for writing: done", rc == 0 and os.path.isfile(packed), (rc, out))
    rc, out = tool("segz.py", "decompress", packed, "--out", os.path.join(CLOSED, "2026-12-12"))
    check("segz decompress into a folder that is read only: refused", refused(rc, out), (rc, out))
    cut = os.path.join(OPEN, "cut")
    os.makedirs(cut)
    with open(packed, "rb") as f, open(os.path.join(cut, os.path.basename(packed)), "wb") as g:
        g.write(f.read()[:-40])   # (no footer any more: a segment cut by a crash)
    rc, out = tool("segz.py", "recover", os.path.join(cut, os.path.basename(packed)), "--out", os.path.join(CLOSED, "2026-12-12"))
    check("segz recover into a folder that is read only: refused", refused(rc, out), (rc, out))
    rc, out = tool("segz.py", "verify", packed, "--against", seg_open)
    check("reading is never refused (segz verify, info)", rc == 0 and tool("segz.py", "info", packed)[0] == 0, (rc, out))
    rc, out = tool("night.py", "migrate", os.path.join(CLOSED, "2026-12-12", "cam"))
    check("night migrate of a night in a folder that is read only: refused", refused(rc, out), (rc, out))
    rc, out = tool("night.py", "migrate", "--force", "--undo", os.path.join(CLOSED, "2026-12-12", "cam"))
    check("even with --force and --undo", refused(rc, out), (rc, out))
    rc, out = tool("night.py", "migrate", "--dry-run", os.path.join(CLOSED, "2026-12-12", "cam"))
    check("night migrate --dry-run changes nothing: allowed", "is read only" not in out, (rc, out))
    if segz.codec_available(segz.CODEC_ZSTD)[0]:
        rc, out = tool("logz.py", "pack-night", night_closed, "--jobs", "1")
        check("logz pack-night of a night in a folder that is read only: refused", refused(rc, out), (rc, out))
        rc, out = tool("logz.py", "pack-night", night_closed, "--jobs", "1", "--remove-logs", "--run", tt.RUN)
        check("as the runner asks it (--remove-logs --run): refused, the frame logs are kept", refused(rc, out) and len(os.listdir(logs)) == 400, (rc, out))
        rc, out = tool("logz.py", "pack", logs, "--out", os.path.join(CLOSED, "x.logz"))
        check("logz pack into a folder that is read only: refused", refused(rc, out), (rc, out))
        rc, out = tool("logz.py", "pack", logs, "--out", os.path.join(OPEN, "x.logz"))
        check("logz pack into a folder marked for writing: done", rc == 0 and os.path.isfile(os.path.join(OPEN, "x.logz")), (rc, out))
        rc, out = tool("logz.py", "unpack", os.path.join(OPEN, "x.logz"), "--out", os.path.join(CLOSED, "unpacked"))
        check("logz unpack into a folder that is read only: refused", refused(rc, out), (rc, out))
        rc, out = tool("logz.py", "pack-night", night_closed, "--jobs", "1", "--dry-run")
        check("logz pack-night --dry-run writes nothing: allowed", rc == 0 and "is read only" not in out, (rc, out))
        # in this process, with the host of a tool, to see the packing say that it writes before it asks the mark
        host.set_host(disks.MarksHost())
        night_o, run_o, logs_o = make_packable(OPEN, "2026-12-21")
        seen = []
        real = logz._not_read_only
        logz._not_read_only = lambda path: (seen.append(list(writers.writers_in(OPEN))), real(path))[1]
        with contextlib.redirect_stdout(io.StringIO()):
            rc = logz.main(["pack-night", night_o, "--jobs", "1", "--remove-logs"])
        logz._not_read_only = real
        check("a packing says that it writes in the night BEFORE it asks whether it may",
              rc == 0 and bool(seen) and all(night_o in s for s in seen) and os.path.isfile(os.path.join(run_o, logz.NAME)), (rc, seen[:2]))
        check("in a folder marked for writing the logs are packed, then removed, as before", not os.path.exists(logs_o))
        end_all()
    else:
        print("  (no zstd here: the packing of the logs is not tried)")
    # every tool says where it writes before it asks: the folder is not marked read only while it works
    host.set_host(disks.MarksHost())
    said = lambda: sorted(writers.HELD.values())
    is_write = lambda: next(f["write"] for f in disks.folders() if f["key"] == K["open"])
    d_open = os.path.realpath(os.path.dirname(seg_open))
    asked, real_ro = [], disks.read_only   # what was said at the time of each question

    def asking(path, tree=False):
        asked.append(said())
        return real_ro(path, tree)
    disks.read_only = asking
    check("segz says where it will write, then asks (compress, decompress, recover)",
          segz._read_only_dest([(seg_open, True)], None, ".x") is None and said() == [d_open] and bool(asked) and all(a == [d_open] for a in asked), (said(), asked))
    code, r = mark(K["open"], False)
    check("the folder cannot be marked read only while the tool works, and the tool is named", code == 409 and "writes in this folder" in r["error"] and is_write(), (code, r))
    end_all()
    del asked[:]
    try:
        dst = segz._dest(seg_open, None, ".new")[0]
    except segz.SegzError as e:
        dst = e
    check("segz says it again for each file it makes, before it asks",
          dst == seg_open[:-len(".bin")] + ".new" and said() == [d_open] and bool(asked) and all(a == [d_open] for a in asked), (dst, said(), asked))
    end_all()
    refused_in = []
    for what, call in (("segz, a file", lambda: segz._dest(seg_closed, None, ".new")),
                       ("logz", lambda: logz._not_read_only(os.path.join(CLOSED, "x.logz")))):
        try:
            call()
        except (segz.SegzError, logz.LogzError) as e:
            refused_in.append((what, disks.NOT_MARKED in str(e)))
    check("each tool refuses by itself what it would write in a folder that is read only (not only its command)",
          refused_in == [("segz, a file", True), ("logz", True)], refused_in)
    end_all()
    del asked[:]
    logz._not_read_only(os.path.join(OPEN, "x2.logz"))
    x2 = [os.path.join(os.path.realpath(OPEN), "x2.logz")]
    check("logz says where it writes before it asks", said() == x2 and asked == [x2], (said(), asked))
    end_all()
    del asked[:]
    from meteorlink.recording import layout
    import argparse
    night_m = os.path.join(OPEN, "2026-12-22")
    os.makedirs(os.path.join(night_m, "recording"))
    ns = argparse.Namespace(dry_run=False, undo=False, force=False, camera=None, tz=None)
    try:
        layout.migrate_one(night_m, ns)
    except Exception:
        pass   # (not a night to move: only whether it said so matters here)
    check("night.py says which night it moves before it asks",
          said() == [os.path.realpath(night_m)] and bool(asked) and all(a == [os.path.realpath(night_m)] for a in asked), (said(), asked))
    end_all()
    disks.read_only = real_ro
    # a night that gets a new name changes the folder above it: not when that one is read only
    try:
        new = layout.rename_folder(os.path.join(CLOSED, "sub_open"), "sub_renamed", say=lambda s: None)
    except layout.LayoutError as e:
        new = str(e)
    os.makedirs(os.path.join(OPEN, "night_a"))
    check("night.py does not rename a night whose folder above is read only (the night itself may be written); elsewhere it does",
          disks.NOT_MARKED in new and os.path.isdir(os.path.join(CLOSED, "sub_open")) and not os.path.exists(os.path.join(CLOSED, "sub_renamed"))
          and layout.rename_folder(os.path.join(OPEN, "night_a"), "night_b", say=lambda s: None) == os.path.join(OPEN, "night_b"), new)
    # a night of layout 1 gets the name of its date: not begun when the folder above is read only (the night itself,
    # declared on its own, may be written), and --keep-name moves it where it is
    import test_night as tn
    closed2 = os.path.join(TMP, "nights_closed2")
    os.makedirs(closed2)
    k_c2 = add(closed2)
    n13 = tn.make_night(closed2, "13")[0]
    k_n13 = add(n13)
    mark(k_c2, False)
    before2 = tree(closed2)
    ns1 = argparse.Namespace(dry_run=False, undo=False, force=False, camera="cam", tz="UTC", name=None, keep_name=False, verbose=False)
    try:
        layout.migrate_one(n13, ns1, say=lambda s: None)
        err = ""
    except Exception as e:
        err = "%s: %s" % (type(e).__name__, e)
    check("night.py does not begin to move a night that would get a new name in a folder that is read only, and names --keep-name",
          disks.read_only(n13) is None and err.startswith("LayoutError") and disks.NOT_MARKED in err and "--keep-name" in err
          and same(before2, closed2)[0], err)
    end_all()
    ns1.keep_name = True
    try:
        moved = layout.migrate_one(n13, ns1, say=lambda s: None)
    except Exception as e:
        moved = "%s: %s" % (type(e).__name__, e)
    check("with --keep-name the night, which may be written, is moved where it is",
          moved == n13 and layout.is_night3(n13) and os.listdir(closed2) == ["13"], moved)
    end_all()
    check("(taken out of the list)", disks.set_folder({"action": "remove", "key": k_n13})[0] == 200 and disks.set_folder({"action": "remove", "key": k_c2})[0] == 200)
    # a night is moved whole: not when a folder that is read only is inside it
    night_t = os.path.join(OPEN, "2026-12-23")
    os.makedirs(os.path.join(night_t, "cam_kept"))
    kk = add(os.path.join(night_t, "cam_kept"))
    mark(kk, False)
    kept_before = tree(night_t)
    try:
        layout.migrate_one(night_t, ns)
        err = ""
    except Exception as e:   # (LayoutError when refused; anything else: it went on)
        err = "%s: %s" % (type(e).__name__, e)
    check("night.py does not move a night that holds a folder that is read only",
          err.startswith("LayoutError") and "inside it" in err and "cam_kept" in err and same(kept_before, night_t)[0], err)
    real_place, twin_n = disks._place, os.path.join(TMP, "night_under_another_name")
    os.makedirs(twin_n)
    disks._place = lambda p: real_place(night_t) if p == twin_n else real_place(p)   # (twin_n IS that night)
    check("nor under another name of the night (a file system that ignores the case of the names)",
          bool(disks.read_only(twin_n, tree=True)) and disks._holds(twin_n, os.path.join(night_t, "cam_kept"))
          and not disks._holds(night_m, os.path.join(night_t, "cam_kept")))
    disks._place = real_place
    check("(asked of what moves a whole night only: the night itself can be written)",
          disks.read_only(night_t) is None and bool(disks.read_only(night_t, tree=True)) and disks.read_only(night_m, tree=True) is None)
    end_all()
    check("(taken out of the list)", disks.set_folder({"action": "remove", "key": kk})[0] == 200)
    check("the host of Campaign itself says nothing: its writes are short, under the lock of the changes",
          Site().announce(OPEN) is False and host.Host().announce(OPEN) is False)
    host.set_host(Site())
    ok, diff = same(before, CLOSED)
    check("after all the tools: NOTHING changed in the folder that is read only", ok, diff)
    check("the tools left nothing behind that says they write", not os.path.isdir(os.path.join(TMP, "home", ".local", "state", "meteorlink", "writers"))
          or os.listdir(os.path.join(TMP, "home", ".local", "state", "meteorlink", "writers")) == [])


def main():
    setup()
    try:
        K = {"open": add(OPEN), "closed": add(CLOSED)}
        for sub, parent, write in (("sub_open", CLOSED, True), ("sub_closed", OPEN, False)):
            os.makedirs(os.path.join(parent, sub))
            K[sub] = add(os.path.join(parent, sub))
        os.makedirs(os.path.join(CLOSED, "inside"))
        mark(K["closed"], False)
        mark(K["sub_closed"], False)
        mark(K["sub_open"], True)
        for t in (test_question, test_disk, test_labels, test_trajectories, test_folders, test_runner, test_tools):
            t(K)
    finally:
        shutil.rmtree(TMP, ignore_errors=True)
    print("%d checks, %d failed" % (N[0], len(FAILS)))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
