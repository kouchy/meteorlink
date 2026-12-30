#!/usr/bin/env python3
"""The disks and the folders of the nights of MeteorLink Campaign (meteorlink/campaign/disks.py), without a disk:
lsblk and udisksctl are simulated, the "disks" are folders of a temporary folder.

    python3 dev/test_disks.py
"""

import json
import os
import re
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from meteorlink.core import CFG  # noqa: E402
from meteorlink.campaign import disks  # noqa: E402

FAIL = 0


def check(what, ok):
    global FAIL
    print(("ok   " if ok else "FAIL ") + what)
    FAIL += not ok


TMP = tempfile.mkdtemp()
MEDIA = os.path.join(TMP, "media")
CFG.update(config=os.path.join(TMP, "conf", "campaign.toml"), base=None)
disks.CLEAN = os.path.join(TMP, "state", "disks_clean.json")   # (not the one of the user of this machine)
os.makedirs(os.path.dirname(disks.CLEAN))
BOOT = ["boot-1"]
disks._boot = lambda: BOOT[0]

# the machine: an internal disk (never offered), a USB SSD with one partition, a USB stick with a file system on
# the whole device, a swap; MOUNTS: uuid -> mount point (None: not mounted); PLUGGED: the uuids plugged in
MOUNTS = {"AAAA-1111": os.path.join(MEDIA, "SSD"), "BBBB-2222": None}
PLUGGED = {"AAAA-1111", "BBBB-2222"}
CALLS = []


def lsblk():
    def part(uuid, label, name):
        return {"name": name, "path": "/dev/" + name, "uuid": uuid, "label": label, "fstype": "exfat", "size": "2000000000000",
                "mountpoint": MOUNTS.get(uuid), "rm": False, "hotplug": False, "type": "part", "ro": False}
    devs = [{"name": "nvme0n1", "path": "/dev/nvme0n1", "uuid": None, "fstype": None, "rm": False, "hotplug": False, "type": "disk",
             "children": [dict(part("INT-0001", "", "nvme0n1p2"), fstype="ext4", mountpoint="/")]}]
    if "AAAA-1111" in PLUGGED:
        devs.append({"name": "sda", "path": "/dev/sda", "uuid": None, "fstype": None, "rm": False, "hotplug": True, "type": "disk",
                     "children": [part("AAAA-1111", "SSD", "sda1"), dict(part("SWAP-1", "", "sda2"), fstype="swap")]})
    if "BBBB-2222" in PLUGGED:
        devs.append(dict(part("BBBB-2222", "My Stick", "sdb"), rm="1", type="disk"))
    if "CCCC-3333" in PLUGGED:   # a USB SSD through UAS: neither removable nor hotplug for lsblk, only its transport
        devs.append({"name": "sdc", "path": "/dev/sdc", "uuid": None, "fstype": None, "rm": False, "hotplug": False,
                     "tran": "usb", "type": "disk", "children": [part("CCCC-3333", "ExtremePro", "sdc1")]})
    if "CARD-0001" in PLUGGED:   # a Raspberry Pi: the system on an SD card, hot-plugged for lsblk; another card for the nights
        card = {"uuid": None, "fstype": None, "rm": False, "hotplug": True, "tran": "mmc", "type": "disk"}
        devs.append(dict(card, name="mmcblk0", path="/dev/mmcblk0", children=[
            dict(part("CARD-0001", "system-boot", "mmcblk0p1"), mountpoint="/boot/firmware"),
            dict(part("CARD-0002", "writable", "mmcblk0p2"), fstype="ext4", mountpoint=CARD_ROOT)]))
        devs.append(dict(card, name="mmcblk1", path="/dev/mmcblk1", children=[part("CARD-0003", "NIGHTS", "mmcblk1p1")]))
    return json.dumps({"blockdevices": devs})


CARD_ROOT = "/"


def fake_run(cmd, timeout=10, env=None):
    CALLS.append(cmd)
    if cmd[0] == "lsblk":
        return 0, lsblk() if "-J" in cmd else "lsblk 2.41"
    if cmd[:2] == ["udisksctl", "mount"]:
        uuid = cmd[-1].rsplit("/", 1)[1]
        (RO.add if "ro" in cmd else RO.discard)(uuid)
        if uuid == "BBBB-2222" and FAIL_MOUNT:
            return 1, "Error mounting: GDBus.Error:org.freedesktop.UDisks2.Error.NotAuthorized: Not authorized"
        MOUNTS[uuid] = os.path.join(MEDIA, uuid)
        os.makedirs(MOUNTS[uuid], exist_ok=True)
        return 0, "Mounted /dev/x at %s" % MOUNTS[uuid]
    if cmd[:2] == ["udisksctl", "unmount"]:
        for u, d in (("AAAA-1111", "/dev/sda1"), ("BBBB-2222", "/dev/sdb")):
            if cmd[-1] in (d, "/dev/disk/by-uuid/" + u):
                MOUNTS[u] = None
        return 0, "Unmounted"
    if cmd[0] == "journalctl" and "-n" in cmd and cmd[cmd.index("-n") + 1] == "1":
        # where the log ends before a mount: the lines stamped 9e9 and more are those the kernel writes AT the mount
        return 0, BOOTED + "".join(line + "\n" for line in KERNEL.splitlines() if float(re.match(r"\[\s*([\d.]+)\]", line).group(1)) < 9e9)
    if cmd[0] == "journalctl":
        return 0, BOOTED + KERNEL
    return 127, "not found"


BOOTED = "[    0.000001] host kernel: Booting Linux\n"
FAIL_MOUNT, KERNEL, RO = False, "", set()   # what the kernel log says; the uuids mounted read-only
disks.mounted_ro = lambda mount: any(MOUNTS[u] == mount for u in RO)
RUNNING = [None]
disks.run = fake_run
disks._running_outs = lambda: [RUNNING[0]] if RUNNING[0] else []
os.makedirs(os.path.join(MOUNTS["AAAA-1111"], "meteors", "cam1", "2026-12-12"))
os.makedirs(os.path.join(TMP, "internal", "nights"))
ext = lambda: disks.external_disks(fresh=True)   # lsblk is read at most every 2 s: again now, the test changed the disks

# ---- what is plugged in
e = ext()
check("only the external file systems: the partition of the SSD and the stick (not the internal disk, not the swap)",
      sorted(d["uuid"] for d in e) == ["AAAA-1111", "BBBB-2222"])
check("an external disk says where it is mounted, or that it is not", {d["uuid"]: d["mount"] for d in e} == MOUNTS)
PLUGGED.add("CCCC-3333")
check("a USB SSD that lsblk calls neither removable nor hotplug (UAS) is external by its transport",
      "CCCC-3333" in [d["uuid"] for d in ext()])
PLUGGED.discard("CCCC-3333")
PLUGGED.add("CARD-0001")
cards = lambda: [d["uuid"] for d in ext() if d["uuid"].startswith("CARD")]
check("the SD card that holds the system is not external, another card is", cards() == ["CARD-0003"])
CARD_ROOT = "/somewhere/else"   # lsblk may name another mount point of the same device
table = os.path.join(TMP, "mounts")
with open(table, "w") as f:
    f.write("/dev/mmcblk0p2 / ext4 rw 0 0\n/dev/sda1 /media/SSD exfat rw 0 0\n/dev/sdb /variable vfat rw 0 0\n")
check("the devices of the system, from the table of the mounts", disks._system_devs(table) == {"/dev/mmcblk0p2"})
PLUGGED.discard("CARD-0001")
ext()

# ---- no configuration yet
check("no file: no folder, no default, no night folder, no error", disks.folders() == [] and disks.default_folder() is None
      and disks.night_dir("2026-12-12") is None and disks.load()[1] is None)

# ---- folders added from the browser
ssd_f = os.path.join(MOUNTS["AAAA-1111"], "meteors", "cam1")
c, r = disks.set_folder({"action": "add", "path": ssd_f})
check("a folder on an external disk is added", c == 200 and r["key"] == "AAAA-1111:meteors/cam1")
conf = disks.load()[0]
check("... kept as (UUID, path inside the disk), writable, the default, and its disk becomes known (automount)",
      conf["folders"] == [{"disk": "AAAA-1111", "path": "meteors/cam1", "write": True, "default": True}]
      and conf["disks"] == [{"uuid": "AAAA-1111", "label": "SSD", "automount": True}])
c, r = disks.set_folder({"action": "add", "path": os.path.join(TMP, "internal", "nights")})
check("a folder on no external disk: kept as an absolute path, not the default", c == 200
      and disks.load()[0]["folders"][1] == {"disk": "", "path": os.path.realpath(os.path.join(TMP, "internal", "nights")), "write": True, "default": False})
check("the same folder twice is refused", disks.set_folder({"action": "add", "path": ssd_f})[0] == 409)
check("a relative path or a missing folder is refused", disks.set_folder({"action": "add", "path": "meteors"})[0] == 400
      and disks.set_folder({"action": "add", "path": os.path.join(TMP, "nope")})[0] == 404)
F = disks.folders()
check("the folders as they are now: path, name with the label, state, nights", [(f["path"], f["name"], f["state"], f["nights"]) for f in F] ==
      [(ssd_f, "SSD/meteors/cam1", "ok", 1), (os.path.realpath(os.path.join(TMP, "internal", "nights")), os.path.realpath(os.path.join(TMP, "internal", "nights")), "ok", 0)])
check("default folder and night folder", disks.default_folder()["path"] == ssd_f and disks.night_dir("2026-12-13") == os.path.join(ssd_f, "2026-12-13"))
check("Replay reads both, the default first", disks.night_bases() == [f["path"] for f in F])
check("nights offered by Start: those found and today's", "2026-12-12" in disks.campaign_nights()
      and disks.default_night() in disks.campaign_nights())

# ---- the file
txt = open(CFG["config"]).read()
check("the file is TOML read back the same", disks._clean(__import__("tomllib").loads(txt)) == disks.load()[0])
check("a path with quotes, backslash and accents is written and read back",
      disks._clean(__import__("tomllib").loads(disks.dumps({"folders": [{"disk": "", "path": '/a "b"\\c/é\x7f', "write": False, "default": False}], "disks": []})))["folders"][0]["path"] == '/a "b"\\c/é\x7f')
check("a path inside a disk never goes above it", disks._clean({"folders": [{"disk": "AAAA-1111", "path": "../../etc"}]})["folders"][0]["path"] == "etc")

# ---- write / default / remove
k_int = F[1]["key"]
check("default: only a folder Start may write", disks.set_folder({"action": "write", "key": k_int, "value": False})[0] == 200
      and disks.set_folder({"action": "default", "key": k_int})[0] == 409)
disks.set_folder({"action": "write", "key": k_int, "value": True})
check("default moves", disks.set_folder({"action": "default", "key": k_int})[0] == 200 and disks.default_folder()["key"] == k_int)
check("not writable any more: the default goes to another one", disks.set_folder({"action": "write", "key": k_int, "value": False})[0] == 200
      and disks.default_folder()["key"] == "AAAA-1111:meteors/cam1")
RUNNING[0] = os.path.join(ssd_f, "13")
check("a folder the night records in cannot be removed", disks.set_folder({"action": "remove", "key": "AAAA-1111:meteors/cam1"})[0] == 409)
RUNNING[0] = None
check("an unknown folder or action is refused", disks.set_folder({"action": "remove", "key": "x"})[0] == 404
      and disks.set_folder({"action": "shred", "key": k_int})[0] == 400)

# ---- the disk goes away, comes back elsewhere
MOUNTS["AAAA-1111"] = None
ext()
f0 = disks.folders()[0]
check("its disk not mounted: no path, said so, not the default any more", f0["path"] is None and f0["state"] == "not mounted"
      and disks.default_folder() is None)
check("Start: no folder to write in", disks.night_dir("2026-12-13") is None)
PLUGGED.discard("AAAA-1111")
ext()
check("unplugged: said so, the label kept in the file", disks.folders()[0]["state"] == "not plugged in" and disks.folders()[0]["name"] == "SSD/meteors/cam1")
check("a known disk not plugged in is still listed", any(d["uuid"] == "AAAA-1111" and not d["present"] for d in disks.disks_view()))
PLUGGED.add("AAAA-1111")
MOUNTS["AAAA-1111"] = os.path.join(MEDIA, "SSD1")   # mounted elsewhere (two disks with the same label, say)
os.makedirs(os.path.join(MOUNTS["AAAA-1111"], "meteors", "cam1"), exist_ok=True)
ext()
check("found again where the disk is mounted now", disks.folders()[0]["path"] == os.path.join(MEDIA, "SSD1", "meteors", "cam1"))

# ---- --base: for this run only
CFG["base"] = os.path.join(TMP, "internal", "nights")   # a folder of the file, which marks it read only at this point
once = lambda L: len([f for f in L if f["path"] and os.path.realpath(f["path"]) == os.path.realpath(CFG["base"])]) == 1
F = disks.folders()
k_int = F[0]["key"]
check("--base on a folder the file marks read only: the line of the file, read only, not the default; never twice",
      F[0]["source"] == "file" and not F[0]["write"] and not F[0]["default"] and any(f["default"] for f in F[1:]) and once(F))
check("(ticked)", disks.set_folder({"action": "write", "key": k_int, "value": True})[0] == 200)
F = disks.folders()
check("--base comes first, is the default of this run, never twice", F[0]["source"] == "command line" and F[0]["default"]
      and not any(f["default"] for f in F[1:]) and once(F))
check("--base is not in the file", "command line" not in open(CFG["config"]).read() and disks.set_folder({"action": "remove", "key": F[0]["key"]})[0] == 404)
check("(read only again)", disks.set_folder({"action": "write", "key": k_int, "value": False})[0] == 200)
CFG["base"] = None

# ---- mounting
CALLS.clear()
c, r = disks.mount_disk({"uuid": "BBBB-2222"})
check("mount: udisks by UUID, without a question", c == 200 and ["udisksctl", "mount", "--no-user-interaction", "-b", "/dev/disk/by-uuid/BBBB-2222"] in CALLS)
check("mount: a disk not plugged in, or internal, is refused", disks.mount_disk({"uuid": "INT-0001"})[0] == 404 and disks.mount_disk({"uuid": "ZZZ"})[0] == 404)
RUNNING[0] = os.path.join(MOUNTS["BBBB-2222"], "x", "13")
check("unmount: refused while the night records on it", disks.unmount_disk({"uuid": "BBBB-2222"})[0] == 409)
RUNNING[0] = None
c, r = disks.unmount_disk({"uuid": "BBBB-2222"})
check("unmount: done, and held (not mounted again automatically)", c == 200 and MOUNTS["BBBB-2222"] is None and "BBBB-2222" in disks.HELD)
check("set_disk: a disk plugged in becomes known, automount", disks.set_disk({"uuid": "BBBB-2222", "automount": True})[0] == 200
      and {"uuid": "BBBB-2222", "label": "My Stick", "automount": True} in disks.load()[0]["disks"])
check("automount: a disk unmounted from the page is left alone", disks.automount_once() == [])
PLUGGED.discard("BBBB-2222"); disks.automount_once(); PLUGGED.add("BBBB-2222")
check("automount: unplugged and plugged again, it is mounted", disks.automount_once() == ["BBBB-2222"] and MOUNTS["BBBB-2222"])
disks.unmount_disk({"uuid": "BBBB-2222"}); disks.HELD.clear()
FAIL_MOUNT = True
c, r = disks.mount_disk({"uuid": "BBBB-2222"})
check("mount refused by polkit: says which install step is missing", c == 500 and "polkit-disks" in r["error"])
check("automount: a failure is not tried again before a minute", disks.automount_once() == [])
FAIL_MOUNT = False
check("forget: refused while folders are on it", disks.set_disk({"uuid": "AAAA-1111", "forget": True})[0] == 409)
check("forget: done", disks.set_disk({"uuid": "BBBB-2222", "forget": True})[0] == 200
      and all(d["uuid"] != "BBBB-2222" for d in disks.load()[0]["disks"]))
check("a bad UUID is refused", disks.set_disk({"uuid": "../x"})[0] == 400)
check("Mount disks: every known disk plugged in", disks.mount_known()[0] == 200)

# ---- a disk cut while it was written: read-only until someone chooses to write on it
def state(uuid):
    v = next(d for d in disks.disks_view() if d["uuid"] == uuid)
    return bool(v["mount"]), v["mount_ro"], v["unclean"]


def says(at, dev, what="Volume was not properly unmounted. Some data may be corrupt. Please run fsck."):
    return "[%12.6f] host kernel: exFAT-fs (%s): %s\n" % (at, dev, what)


disks.set_disk({"uuid": "BBBB-2222", "automount": True})
if MOUNTS["BBBB-2222"]:
    disks.unmount_disk({"uuid": "BBBB-2222"})
disks.HELD.clear(); disks.LAST.clear()
KERNEL = says(1.0, "sdb") + says(9e9, "sdz1") + says(9e9, "sdb", "something else")
CALLS.clear()
check("a clean disk: read-only first, then for writing (an old message, or one of another disk, does not count)",
      disks.automount_once() == ["BBBB-2222"] and state("BBBB-2222") == (True, False, False)
      and [("ro" in c) for c in CALLS if c[:2] == ["udisksctl", "mount"]] == [True, False] and disks.unclean_disks() == [])
disks.unmount_disk({"uuid": "BBBB-2222"}); disks.HELD.clear()
KERNEL = says(9e9, "sdb")
CALLS.clear()
check("not properly unmounted: mounted by itself, but read-only", disks.automount_once() == ["BBBB-2222"]
      and state("BBBB-2222") == (True, True, True) and [d["uuid"] for d in disks.unclean_disks()] == ["BBBB-2222"]
      and all("ro" in c for c in CALLS if c[:2] == ["udisksctl", "mount"]))
check("... the button Mount changes nothing", disks.mount_disk({"uuid": "BBBB-2222"})[0] == 200 and state("BBBB-2222")[1])
check("... written on only when it is chosen", disks.mount_disk({"uuid": "BBBB-2222", "write": True})[0] == 200
      and state("BBBB-2222") == (True, False, False) and disks.unclean_disks() == [])
disks.unmount_disk({"uuid": "BBBB-2222"}); disks.HELD.clear()
check("... Mount disks: read-only again the next time", disks.mount_known()[0] == 200 and state("BBBB-2222") == (True, True, True))
PLUGGED.discard("BBBB-2222"); disks.automount_once()
check("... forgotten when it is unplugged", disks.unclean_disks() == [] and not disks.UNCLEAN)
ATTACHED = "[%12.6f] host kernel: sd 0:0:0:0: [%s] Attached SCSI disk\n"


def found_mounted(log):   # mounted for writing by something else than this process, with this kernel log
    global KERNEL
    disks.UNCLEAN.clear(); disks.LOOKED.clear(); RO.clear()
    if os.path.exists(disks.CLEAN):
        os.remove(disks.CLEAN)   # (never seen clean by this program)
    MOUNTS["BBBB-2222"], KERNEL = os.path.join(MEDIA, "BBBB-2222"), log
    PLUGGED.add("BBBB-2222"); CALLS.clear()
    disks.automount_once()
    return [(d["uuid"], d["ro"]) for d in disks.unclean_disks()], [c for c in CALLS if c[0] == "udisksctl"]


check("already mounted and not properly unmounted: said, and the disk is left as it is",
      found_mounted(ATTACHED % (5, "sdb") + says(6, "sdb")) == ([("BBBB-2222", False)], []))
CALLS.clear(); disks.automount_once()
check("... the log is read once", not [c for c in CALLS if c[0] == "journalctl"])
disks.unmount_disk({"uuid": "BBBB-2222"})
KERNEL += says(9e9, "sdb")   # Linux says it again at every mount
check("... unmounted, then mounted from the page: read-only", disks.mount_disk({"uuid": "BBBB-2222"})[0] == 200
      and state("BBBB-2222") == (True, True, True))
check("... a message from before it was plugged in, or of another disk, does not count",
      found_mounted(says(1, "sdb") + ATTACHED % (5, "sdb") + says(6, "sdbc1") + ATTACHED % (7, "sdc")) == ([], []))
check("... another disk plugged in after does not hide it",
      found_mounted(ATTACHED % (5, "sdb") + says(6, "sdb") + ATTACHED % (7, "sdbc"))[0] == [("BBBB-2222", False)])
SEEN_WHILE, real_cut = [], disks._cut_since_plugged


def slow_cut(dev, uuid=None):   # the kernel log takes time to read: what the others see meanwhile
    SEEN_WHILE.append(sorted(disks.LOOKED))   # (the two disks are looked up, one after the other)
    return real_cut(dev, uuid)


disks._cut_since_plugged = slow_cut
found_mounted(ATTACHED % (5, "sdb") + says(6, "sdb"))
disks._cut_since_plugged = real_cut
check("... its state is not said to be known while the kernel log is read (nothing writes on it meanwhile: diskspeed.py)",
      SEEN_WHILE == [[], ["AAAA-1111"]] and "BBBB-2222" in disks.LOOKED and "BBBB-2222" in disks.UNCLEAN)
PLUGGED.discard("BBBB-2222"); disks.automount_once(); disks.HELD.clear(); disks.LAST.clear()
MOUNTS["BBBB-2222"] = None; PLUGGED.add("BBBB-2222"); KERNEL = ""; ext()

# ---- checked since: what the kernel said before this program saw the disk clean does not count


def restarted(log):   # Campaign starts again and finds the disk mounted for writing, with this kernel log
    global KERNEL
    disks.UNCLEAN.clear(); disks.LOOKED.clear(); RO.clear()
    MOUNTS["BBBB-2222"], KERNEL = os.path.join(MEDIA, "BBBB-2222"), log
    disks.automount_once()
    return [d["uuid"] for d in disks.unclean_disks()]


OLD = ATTACHED % (5, "sdb") + says(6, "sdb") + says(7, "sdb")
check("not seen clean yet: the old messages count", found_mounted(OLD)[0] == [("BBBB-2222", False)])
disks.unmount_disk({"uuid": "BBBB-2222"}); disks.HELD.clear()
KERNEL = OLD   # checked (fsck) meanwhile: the kernel says nothing at this mount
check("mounted from the page after it was checked: clean, for writing, and noted", disks.mount_disk({"uuid": "BBBB-2222"})[0] == 200
      and state("BBBB-2222") == (True, False, False) and json.load(open(disks.CLEAN))["BBBB-2222"]["boot"] == "boot-1")
check("Campaign restarted finds it mounted: the old messages do not mark it again", restarted(OLD) == [])
check("... noted on the clock of the kernel log, where it ended before the mount (not on the clock of this program, which drifts)",
      json.load(open(disks.CLEAN))["BBBB-2222"]["t"] == 7.0)
disks.unmount_disk({"uuid": "BBBB-2222"}); disks.HELD.clear()
KERNEL = OLD + says(9e9, "sdb")
real_monotonic = disks.time.monotonic
disks.time.monotonic = lambda: real_monotonic() + 1e12   # the clock of this program, far from the one of the kernel log
disks.mount_disk({"uuid": "BBBB-2222"})
disks.time.monotonic = real_monotonic
check("the clock of this program far from the one of the kernel log: what the kernel says at the mount still counts (read-only)",
      state("BBBB-2222") == (True, True, True))
disks.unmount_disk({"uuid": "BBBB-2222"}); disks.HELD.clear(); disks.UNCLEAN.clear()
KERNEL = OLD
disks.mount_disk({"uuid": "BBBB-2222"})
check("... a message that comes after does, however close", restarted(OLD + says(7.001, "sdb")) == ["BBBB-2222"])
check("... unplugged, plugged again and found not properly unmounted: marked",
      restarted(OLD + ATTACHED % (9e9, "sdb") + says(9e9 + 1, "sdb")) == ["BBBB-2222"])
BOOT[0] = "boot-2"
check("... after the machine restarted, what was noted is of another boot: the log of this one decides", restarted(OLD) == ["BBBB-2222"])
disks._seen_clean("CCCC-3333", 1.0)
check("... and only the disks of this boot are kept", sorted(json.load(open(disks.CLEAN))) == ["CCCC-3333"])
BOOT[0] = "boot-1"
with open(disks.CLEAN, "w") as f:
    f.write("not json")
check("a note that cannot be read: as if never seen clean", restarted(OLD) == ["BBBB-2222"])
disks.unmount_disk({"uuid": "BBBB-2222"}); disks.HELD.clear(); os.remove(disks.CLEAN)
LOG_FAILS, real_run = [True], disks.run
disks.run = lambda cmd, timeout=10, env=None: (1, "") if cmd[0] == "journalctl" and "-n" in cmd and cmd[cmd.index("-n") + 1] == "1" and LOG_FAILS[0] else real_run(cmd, timeout, env)
KERNEL = OLD
disks.mount_disk({"uuid": "BBBB-2222"})
disks.run = real_run
check("where the kernel log ends cannot be read before the mount: nothing is noted", not os.path.exists(disks.CLEAN))
with open(disks.CLEAN, "w") as f:
    f.write("not json")
BOOT[0] = ""
disks._seen_clean("BBBB-2222", 9e9)
check("the boot not known: nothing is noted, the whole log counts", restarted(OLD) == ["BBBB-2222"] and open(disks.CLEAN).read() == "not json")
BOOT[0] = "boot-1"
os.remove(disks.CLEAN)
PLUGGED.discard("BBBB-2222"); disks.automount_once(); disks.HELD.clear(); disks.LAST.clear()
MOUNTS["BBBB-2222"] = None; PLUGGED.add("BBBB-2222"); KERNEL = ""; ext()
FAIL_MOUNT = True
disks.mount_disk({"uuid": "BBBB-2222"})
FAIL_MOUNT = False
check("a mount that failed leaves the state of the disk to be looked up", "BBBB-2222" not in disks.LOOKED)
disks.HELD.clear(); disks.LAST.clear(); ext()

# ---- browse and make a folder
c, r = disks.browse({})
check("browse: the places to start from", c == 200 and r["roots"][0]["name"] == "Home folder" and r["roots"][-1]["path"] == "/")
os.makedirs(os.path.join(TMP, "internal", ".hidden"))
c, r = disks.browse({"path": os.path.join(TMP, "internal")})
check("browse: the sub-folders, without the hidden ones, the parent, writable", c == 200 and r["dirs"] == ["nights"]
      and r["parent"] == os.path.realpath(TMP) and r["writable"])
check("browse: not a folder", disks.browse({"path": os.path.join(TMP, "nope")})[0] == 404 and disks.browse({"path": "x"})[0] == 400)
c, r = disks.make_dir({"path": os.path.join(TMP, "internal"), "name": "campaign 2027"})
check("mkdir: a new folder", c == 200 and os.path.isdir(r["path"]))
check("mkdir: a slash, '..' or an existing name is refused", disks.make_dir({"path": TMP, "name": "a/b"})[0] == 400
      and disks.make_dir({"path": TMP, "name": ".."})[0] == 400 and disks.make_dir({"path": os.path.join(TMP, "internal"), "name": "nights"})[0] == 409)

# ---- a file that cannot be read
with open(CFG["config"], "w") as f:
    f.write("[[folders]\npath = ")
conf, err = disks.load()
check("a broken file: no folder, the error said", conf["folders"] == [] and err and "cannot be read" in err)
c, r = disks.set_folder({"action": "add", "path": os.path.join(TMP, "internal", "nights")})
check("... and no change is taken until it is corrected or removed: its folders and their marks are in it",
      c == 409 and "nothing is changed" in r["error"] and not os.path.exists(CFG["config"] + ".bak")
      and open(CFG["config"]).read() == "[[folders]\npath = " and disks.set_time_zone({"tz": "UTC"})[0] == 409)
disks.save(disks.load()[0])   # (what writes over it nevertheless keeps it first)
check("... kept as .bak by what writes over it", os.path.exists(CFG["config"] + ".bak") and disks.load()[1] is None)

check("storage(): everything the Machine tab shows", set(disks.storage()) >= {"disks", "folders", "config", "config_error", "cli",
                                                                              "time_zone", "time_zone_used", "night_today"})
c, r = disks.set_time_zone({"tz": "Mars/Olympus"})
check("time zone: an unknown name is refused", c == 400 and disks.load()[0]["site_time_zone"] == "")
c, r = disks.set_time_zone({"tz": "America/Santiago"})
check("time zone: kept in campaign.toml, names the nights", c == 200 and disks.load()[0]["site_time_zone"] == "America/Santiago"
      and 'site_time_zone = "America/Santiago"' in open(disks.config_path()).read()
      and disks.storage()["time_zone_used"] == "America/Santiago" and re.fullmatch(r"\d{4}-\d{2}-\d{2}", r["night_today"]))
c, r = disks.set_time_zone({"tz": ""})
check("time zone: empty, the one of this machine again", c == 200 and disks.load()[0]["site_time_zone"] == ""
      and disks.storage()["time_zone_used"].endswith("(this machine)"))

# a custom output folder of Start: a name inside the folder of the nights, never a path
from unittest import mock  # noqa: E402
NIGHTS = os.path.join(TMP, "nights")
os.makedirs(os.path.join(TMP, "elsewhere"))
os.makedirs(os.path.join(NIGHTS, "inside"))
os.symlink(os.path.join(TMP, "elsewhere"), os.path.join(NIGHTS, "way-out"))
os.symlink(os.path.join(NIGHTS, "inside"), os.path.join(NIGHTS, "way-in"))
with mock.patch.object(disks, "write_folder", lambda path: {"path": path} if path == NIGHTS else None), \
        mock.patch.object(disks, "default_folder", lambda: {"path": NIGHTS}):
    co = disks.custom_out
    check("custom output: a path is refused (/, ~, ~/), whatever the folder: Campaign writes in the folders of Machine only",
          all(co(x, f)[0] is None and "is a path" in co(x, f)[1] and "Machine" in co(x, f)[1]
              for x in ("/data/try", " /data/try/ ", "~", "~/try", "/", NIGHTS, NIGHTS + "/test") for f in (NIGHTS, None)))
    check("custom output: a name is inside the folder of the nights of the camera",
          co("test", NIGHTS) == (os.path.join(NIGHTS, "test"), None) and co("tries/a", NIGHTS) == (os.path.join(NIGHTS, "tries", "a"), None)
          and co("./test/", NIGHTS) == (os.path.join(NIGHTS, "test"), None))
    check("custom output: no folder sent, the default folder of the nights", co("test") == (os.path.join(NIGHTS, "test"), None))
    check("custom output: a name that begins with ~ but is no home (~tmp) is a name", co("~tmp", NIGHTS) == (os.path.join(NIGHTS, "~tmp"), None))
    check("custom output: a name never leaves the folder of the nights",
          all(co(x, NIGHTS)[0] is None and "leaves" in co(x, NIGHTS)[1] for x in ("..", "../x", "a/../..", "a/../../x", ".")))
    check("custom output: nor through a link that points outside (a link that stays inside is fine)",
          all(co(x, NIGHTS)[0] is None and "through a link" in co(x, NIGHTS)[1] for x in ("way-out", "way-out/try"))
          and co("way-in/try", NIGHTS) == (os.path.join(NIGHTS, "way-in", "try"), None))
    check("custom output: the name of a night is refused (a camera at the root of a night)",
          all(co(x, NIGHTS)[0] is None and "night" in co(x, NIGHTS)[1] for x in ("2026-12-13", "2026-12-13/cam", "x/../2026-12-13"))
          and co("try-2026-12-13", NIGHTS)[0] == os.path.join(NIGHTS, "try-2026-12-13"))
    r = co("test", os.path.join(TMP, "gone"))
    check("custom output: a name with a folder of the nights that cannot be written is refused, and says so",
          r[0] is None and "cannot be written" in r[1] and "gone" in r[1] and "/ or ~/" not in r[1])
with mock.patch.object(disks, "default_folder", lambda: None):
    check("custom output: without any folder of the nights, a name is refused, and a path too",
          disks.custom_out("test")[0] is None and disks.custom_out("/data/try")[0] is None)

# ---- the internal disk (the one of the home folder), and the lines of the disks of Monitor ----
from meteorlink.campaign import status  # noqa: E402
with mock.patch.dict(os.environ, {"HOME": os.path.join(TMP, "home")}):
    os.makedirs(os.path.join(TMP, "home"), exist_ok=True)
    check("internal disk: a folder on the file system of the home folder is on it, made or not yet; /dev is not; no path is not",
          disks.on_internal(os.path.join(TMP, "nights")) is True and disks.on_internal(os.path.join(TMP, "not", "made", "yet")) is True
          and disks.on_internal("/dev") is False and disks.on_internal("") is False and disks.on_internal(None) is False)
    with mock.patch.dict(os.environ, {"HOME": os.path.join(TMP, "no", "home")}):
        check("... and with a home folder that is not there, the question is put to its nearest parent",
              disks.on_internal(os.path.join(TMP, "nights")) is True and disks.on_internal("/dev") is False)


def folder(path, **kw):
    return dict({"key": path, "path": path, "name": path, "label": "", "write": True, "state": "ok", "free_gb": 24.0, "total_gb": 60.0}, **kw)


SSD = "/media/SSD"
with mock.patch.object(status, "on_internal", lambda p: not p.startswith(SSD)), \
        mock.patch.object(status, "disk_of", lambda p: SSD if p.startswith(SSD) else None), \
        mock.patch.object(status, "fs_root", lambda p: "/"):
    L = status.disk_lines([folder(SSD + "/a", label="SSD", free_gb=900.0), folder("/home/u/nights"), folder("/srv/more"),
                           folder(SSD + "/b", label="SSD"), folder("/home/u/closed", write=False),
                           folder(None, key="OFF/x", name="OFF/x", label="OFF", state="not mounted", free_gb=None)])
    check("Monitor, the disks: one line per disk; the internal disk is named Internal and marked, with its free space; an external one is not",
          [(x["mount"], x["name"], x["internal"], x["mounted"], x["free_gb"]) for x in L] ==
          [(SSD, "SSD", False, True, 900.0), ("/", "Internal", True, True, 24.0), ("OFF/x", "OFF", False, False, None)])
    check("... no line for the internal disk when no folder that can be written is on it (the page then adds its own)",
          [x["internal"] for x in status.disk_lines([folder(SSD + "/a", label="SSD"), folder("/home/u/closed", write=False)])] == [False])
    gone = status.disk_lines([folder(None, key="OFF:x", name="OFF/x", label="OFF", state="not plugged in", free_gb=None),
                              folder(None, key="OFF:y", name="OFF/y", label="OFF", state="not plugged in", free_gb=None),
                              folder(None, key="/gone", name="/gone", state="missing", free_gb=None),
                              folder(None, key="SSD:lost", name="SSD/lost", label="SSD", state="missing", free_gb=None),
                              folder(None, key="TWIN:x", name="OFF/x", label="OFF", state="not plugged in", free_gb=None)])
    check("... the alert when no folder can be used names each folder once, with what is wrong: a folder missing on a disk that is there too",
          status.nowhere_msg(gone) == "no folder of the nights can be used now: OFF/x (not plugged in), OFF/y (not plugged in), "
          "/gone (missing), SSD/lost (missing)")
with mock.patch.object(status, "on_internal", lambda p: False), mock.patch.object(status, "disk_of", lambda p: None), \
        mock.patch.object(status, "fs_root", lambda p: "/data"):
    check("... a disk that is not the one of the home folder keeps the name of its mount point",
          [(x["name"], x["internal"]) for x in status.disk_lines([folder("/data/nights")])] == [("data", False)])

import shutil  # noqa: E402
shutil.rmtree(TMP)
print("%d failure(s)" % FAIL)
sys.exit(1 if FAIL else 0)
