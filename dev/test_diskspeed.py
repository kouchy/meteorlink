#!/usr/bin/env python3
"""The speeds of the disks of the nights, measured when a disk is mounted (meteorlink/campaign/diskspeed.py), without a disk:
the "disks" are folders of a temporary folder.

    python3 dev/test_diskspeed.py

What is asked: one file written, read again and removed, whatever happens; nothing while a night records, and a
measure that stops when one starts; nothing in a folder that is read only; a disk is measured once when it is
mounted; what was measured is kept per disk and shown by Monitor.
"""

import os
import shutil
import sys
import tempfile
import threading
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from meteorlink.campaign import disks, diskspeed, status  # noqa: E402

FAILS = []
N = [0]


def check(what, ok, detail=""):
    N[0] += 1
    print(("  ok    " if ok else "  FAIL  ") + what + ((" -- " + str(detail)[:400]) if not ok and detail != "" else ""))
    if not ok:
        FAILS.append(what)


def folder(path, **kw):
    return dict({"key": path, "path": path, "name": path, "disk": "", "label": "", "write": True, "default": False, "state": "ok",
                 "free_gb": 24.0, "total_gb": 60.0}, **kw)


def main():
    tmp = tempfile.mkdtemp(prefix="ml-diskspeed-")
    ssd, home, closed, state = (os.path.join(tmp, n) for n in ("ssd", "home", "closed", "state"))
    for d in (ssd, home, closed):
        os.makedirs(d)
    small = 3 * 2 ** 20
    try:
        with mock.patch.object(diskspeed, "SIZE", small), mock.patch.object(diskspeed, "CHUNK", 2 ** 20), mock.patch.object(diskspeed, "ROOM", 2 ** 20), \
                mock.patch.object(diskspeed, "STORE", os.path.join(state, "disk_speed.json")), mock.patch.object(diskspeed, "STATE_DIR", state):
            print("one folder")
            with open(os.path.join(ssd, "seg_keep.bin"), "wb") as f:
                f.write(b"a night")
            with open(os.path.join(ssd, ".meteorlink-speed-99999.tmp"), "wb") as f:
                f.write(b"left by a run that was killed")
            with open(os.path.join(ssd, ".meteorlink-speed-notes.txt"), "wb") as f:
                f.write(b"not ours")
            r = diskspeed.measure_folder(ssd)
            check("a file is written and timed", r["bytes"] == small and r["write_mbs"] > 0, r)
            check("the reading is timed where the system can forget the file, else not given",
                  (r["read_mbs"] is not None and r["read_mbs"] > 0) if hasattr(os, "posix_fadvise") else r["read_mbs"] is None, r)
            check("nothing is left: the file, and the one an earlier run left; the rest of the folder is as it was",
                  sorted(os.listdir(ssd)) == [".meteorlink-speed-notes.txt", "seg_keep.bin"], os.listdir(ssd))
            with mock.patch.object(diskspeed, "_forget", lambda f: True):
                r = diskspeed.measure_folder(ssd)
            check("the reading, timed", r["read_mbs"] is not None and r["read_mbs"] > 0, r)
            with mock.patch.object(diskspeed, "MAX_S", 0.0), mock.patch.object(diskspeed, "_forget", lambda f: True):
                r = diskspeed.measure_folder(ssd)
            check("a disk too slow: the writing and the reading stop, what was done is measured", r["bytes"] == 2 ** 20 and r["read_mbs"] > 0, r)
            synced = []
            real_fsync = os.fsync
            with mock.patch.object(diskspeed, "SYNC", 2 ** 20), mock.patch.object(diskspeed.os, "fsync", lambda fd: synced.append(1) or real_fsync(fd)):
                diskspeed.measure_folder(ssd)
            check("the file is synced as it is written: the time is the one of the disk", len(synced) == 4, synced)
            for at, what in ((2, "written"), (5, "read")):
                calls = []
                try:
                    with mock.patch.object(diskspeed, "_forget", lambda f: True):
                        diskspeed.measure_folder(ssd, lambda: calls.append(1) or len(calls) >= at)
                    check("a night starts while the file is %s: the measure stops" % what, False, "no stop")
                except diskspeed.Stopped:
                    check("a night starts while the file is %s: the measure stops" % what, len(calls) == at, calls)
                check("... and nothing is left", sorted(os.listdir(ssd)) == [".meteorlink-speed-notes.txt", "seg_keep.bin"], os.listdir(ssd))
            with mock.patch.object(diskspeed, "ROOM", 2 ** 60):
                try:
                    diskspeed.measure_folder(ssd)
                    check("not enough room: refused", False)
                except ValueError as e:
                    check("not enough room: refused", "free" in str(e), e)

            def broken(fd):
                raise OSError(5, "Input/output error")
            with mock.patch.object(diskspeed.os, "fsync", broken):
                try:
                    diskspeed.measure_folder(ssd)
                    check("a disk that fails: the error is told", False)
                except OSError:
                    check("a disk that fails: the error is told", True)
            check("... and nothing is left", sorted(os.listdir(ssd)) == [".meteorlink-speed-notes.txt", "seg_keep.bin"], os.listdir(ssd))

            print("the disks")
            listed = [folder(closed, write=False, disk="RO-1", label="Archive"), folder(os.path.join(ssd, "b"), disk="AAAA-1111", label="SSD"),
                      folder(ssd, disk="AAAA-1111", label="SSD", default=True), folder(home), folder(os.path.join(tmp, "gone"), state="missing")]
            os.makedirs(os.path.join(ssd, "b"))
            marks = {}
            ext = [{"uuid": "AAAA-1111", "label": "SSD", "mount": ssd, "fs": "exfat"}, {"uuid": "RO-1", "label": "Archive", "mount": closed, "fs": "exfat"}]
            conf_err, failed = [None], [False]
            with mock.patch.multiple(disks, folders=lambda count=True: listed, on_internal=lambda p: p.startswith(home) or p == state,
                                     external_disks=lambda fresh=False: ext, running_outs=lambda: [], load=lambda: ({}, conf_err[0]),
                                     lsblk_failed=lambda: failed[0], LOOKED={"AAAA-1111", "RO-1"}, UNCLEAN=set(), fs_root=lambda p: "/",
                                     disk_of=lambda p: ssd if p.startswith(ssd) else closed if p.startswith(closed) else None,
                                     refusal=lambda p: marks.get(p)), \
                    mock.patch.object(diskspeed.sys, "platform", "linux"), mock.patch.object(diskspeed, "ASK_S", 0.0):
                T = diskspeed.targets()
                check("one per disk with a folder that can be written, in its default folder; never a folder that is read only",
                      [(t["id"], t["name"], t["folder"]) for t in T] == [("AAAA-1111", "SSD", ssd), ("internal", "Internal", home)], T)
                check("a disk is named by its UUID however its folders are written in the list, the internal one by its place",
                      disks.disk_id(ssd, False) == "AAAA-1111" and disks.disk_id("/mnt/else", False) == "/mnt/else" and disks.disk_id("/", True) == "internal")
                code, r = diskspeed.measure({})
                check("every disk is measured", code == 200 and [(x["name"], "speed" in x) for x in r["disks"]] == [("SSD", True), ("Internal", True)], r)
                check("nothing was written in the folder that is read only, nothing is left anywhere",
                      os.listdir(closed) == [] and os.listdir(home) == [] and sorted(os.listdir(ssd)) == [".meteorlink-speed-notes.txt", "b", "seg_keep.bin"])
                K = diskspeed.known()
                check("what was measured is kept per disk, with its date", sorted(K) == ["AAAA-1111", "internal"] and K["internal"]["when"].endswith("Z") and K["internal"]["bytes"] == small, K)
                code, r = diskspeed.measure({"mount": ssd}, lambda: [])
                check("one disk asked: that one only", code == 200 and [x["name"] for x in r["disks"]] == ["SSD"], r)
                check("a disk that is not one of them", diskspeed.measure({"mount": closed}, lambda: [])[0] == 404 and diskspeed.measure({"mount": 3}, lambda: [])[0] == 400)
                code, r = diskspeed.measure({}, lambda: ["/a/night"])
                check("a night records: nothing is measured", code == 409 and "recording" in r["error"], r)
                asked, kept = [], diskspeed.known()
                code, r = diskspeed.measure({}, lambda: asked.append(1) or (["/a/night"] if len(asked) > 4 else []))
                check("a night starts while the first disk is measured: it stops, the next one is not started, nothing is kept of them",
                      code == 200 and all("night" in x.get("error", "") for x in r["disks"]) and os.listdir(home) == [] and diskspeed.known() == kept
                      and ".meteorlink" not in " ".join(os.listdir(ssd)).replace(".meteorlink-speed-notes.txt", ""), r)

                def boom():
                    if len(asked) > 100:
                        raise RuntimeError("the runners cannot be asked")
                    asked.extend([1] * 60)
                    return []
                try:
                    diskspeed.measure({}, boom)
                    check("whether a night records cannot be asked: the error goes up", False)
                except RuntimeError:
                    check("whether a night records cannot be asked: the error goes up", True)
                check("... nothing is left, the folder is no longer noted, the next measure can run",
                      disks.MEASURED == [] and ".meteorlink" not in " ".join(os.listdir(ssd)).replace(".meteorlink-speed-notes.txt", "") and diskspeed.measure({"mount": ssd})[0] == 200)
                disks.UNCLEAN.add("AAAA-1111")
                code, r = diskspeed.measure({"mount": ssd})
                disks.UNCLEAN.clear()
                check("a disk found not properly unmounted is not written, asked by an operator either", code == 200 and "not properly unmounted" in r["disks"][0].get("error", ""), r)
                disks.LOOKED.discard("AAAA-1111")
                code, r = diskspeed.measure({"mount": ssd})
                disks.LOOKED.add("AAAA-1111")
                check("... nor a disk whose state is not known yet", code == 200 and "not known yet" in r["disks"][0].get("error", ""), r)
                ext[0]["mount"] = ""
                code, r = diskspeed.measure({"mount": ssd})
                ext[0]["mount"] = ssd
                check("... nor a disk the list of the disks does not show mounted yet", code == 200 and "not listed" in r["disks"][0].get("error", ""), r)
                failed[0] = True
                code, r = diskspeed.measure({"mount": ssd})
                failed[0] = False
                check("... nor any external disk while they cannot be listed", code == 200 and "cannot be listed" in r["disks"][0].get("error", ""), r)
                asked = []
                with mock.patch.object(diskspeed, "ASK_S", 60.0):
                    diskspeed._measure(diskspeed.targets()[0], lambda: asked.append(1) and [])
                check("whether a night records is not asked for every block of the file", len(asked) == 2, len(asked))
                stale = dict(diskspeed.targets()[0], folder=os.path.join(ssd, "b"))
                try:
                    diskspeed._measure(stale, lambda: [])
                    check("a folder that is no longer the one of its disk when its turn comes is not written", False)
                except ValueError as e:
                    check("a folder that is no longer the one of its disk when its turn comes is not written", "changed" in str(e) and os.listdir(os.path.join(ssd, "b")) == [], e)
                disks.MEASURED.append(ssd)
                with mock.patch.object(disks, "_running_outs", lambda: []), mock.patch.object(disks, "mounted_ro", lambda m: True):
                    ext[0]["dev"] = "/dev/none"
                    un, mt = disks.unmount_disk({"uuid": "AAAA-1111"}), disks.mount_disk({"uuid": "AAAA-1111", "write": True})
                disks.MEASURED.remove(ssd)
                check("a disk that is being measured is not unmounted", un[0] == 409 and mt[0] == 409 and "measured" in un[1]["error"], (un, mt))
                held, seen_m = [], []

                def looked(f, stop=None):   # while the file is written: the lock of the marks is free, the folder is noted
                    def ask():   # (from another thread: the lock can be taken again by the one that holds it)
                        got = disks.CHANGE.acquire(blocking=False)
                        held.append(got)
                        if got:
                            disks.CHANGE.release()
                    a = threading.Thread(target=ask)
                    a.start()
                    a.join()
                    seen_m.append(list(disks.MEASURED))
                    return {"write_mbs": 1.0, "read_mbs": 1.0, "bytes": 1}
                with mock.patch.object(diskspeed, "measure_folder", looked), mock.patch.object(diskspeed.host, "writing", lambda p: disks.CHANGE):
                    box = []
                    th = threading.Thread(target=lambda: box.append(diskspeed.measure({"mount": ssd})))
                    th.start()
                    th.join()
                check("the lock of the marks is not held while a disk is measured, and its folder is noted",
                      box and box[0][0] == 200 and held == [True] and seen_m == [[ssd]] and disks.MEASURED == [], (box, held, seen_m))
                disks.MEASURED.append(ssd)
                listed_ssd = dict(listed[2])
                with mock.patch.multiple(disks, folder_of=lambda p, listed=None: listed_ssd, _running_outs=lambda: []), mock.patch.object(disks.writers, "living", lambda: []):
                    why = disks._written_now(listed_ssd)
                disks.MEASURED.remove(ssd)
                check("a folder that is being measured cannot be marked read only nor removed", "being measured" in (why or ""), why)
                marks[ssd] = "%s is read only, nothing is written there: marked meanwhile" % ssd
                calls = []
                with mock.patch.object(diskspeed, "measure_folder", lambda f, stop=None: calls.append(f) or {"write_mbs": 1.0, "read_mbs": 1.0, "bytes": 1}):
                    code, r = diskspeed.measure({}, lambda: [])
                check("a folder marked read only meanwhile is not written, the other disks are measured",
                      code == 200 and "read only" in r["disks"][0].get("error", "") and "speed" in r["disks"][1] and calls == [home], (r, calls))
                marks.clear()
                gate, hold = threading.Event(), threading.Event()

                def slow(f, stop=None):
                    gate.set()
                    hold.wait(10)
                    return {"write_mbs": 1.0, "read_mbs": 1.0, "bytes": 1}
                with mock.patch.object(diskspeed, "measure_folder", slow):
                    th = threading.Thread(target=diskspeed.measure, args=({"mount": ssd}, lambda: []))
                    th.start()
                    gate.wait(10)
                    code, r = diskspeed.measure({}, lambda: [])
                    hold.set()
                    th.join()
                check("one measure at a time", code == 409 and "already" in r["error"], r)
                with mock.patch.object(disks, "folders", lambda count=True: [listed[0]]):
                    T = diskspeed.targets()
                    check("no folder of the nights on the internal disk: it is measured in the folder of the files of the dashboard",
                          [(t["id"], t["folder"]) for t in T] == [("internal", state)], T)
                    code, r = diskspeed.measure({}, lambda: [])
                    check("... which is made when it is not there", code == 200 and "speed" in r["disks"][0] and os.listdir(state) == ["disk_speed.json"], (r, os.listdir(state)))
                print("a disk that is mounted")
                calls, says = [], []

                def fake(f, stop=None):
                    calls.append(f)
                    return {"write_mbs": 2.0, "read_mbs": 3.0, "bytes": 1}
                with mock.patch.object(diskspeed, "measure_folder", fake), mock.patch.dict(diskspeed._WATCH, {"seen": None, "pending": set(), "said": set()}):
                    say = lambda *a, **k: says.append(a[0])   # noqa: E731
                    check("Campaign starts: the disks already measured are not measured again", diskspeed.watch_once(lambda: [], say) == [] and calls == [])
                    os.remove(diskspeed.STORE)
                    diskspeed._WATCH.update(seen=None, pending=set())
                    check("... those never measured are", diskspeed.watch_once(lambda: [], say) == ["AAAA-1111", "internal"] and calls == [ssd, home], calls)
                    check("... and are not at the next look", diskspeed.watch_once(lambda: [], say) == [] and len(calls) == 2)
                    del calls[:]
                    whole = list(listed)

                    def away(mounted=False):   # the folders of the disk leave the list; the disk is unmounted, or not
                        listed[:] = [f for f in whole if f["disk"] != "AAAA-1111"]
                        ext[0]["mount"] = ssd if mounted else ""
                        got = diskspeed.watch_once(lambda: [], say)
                        listed[:] = whole
                        ext[0]["mount"] = ssd
                        return got
                    away(mounted=True)
                    check("a folder that cannot be written for a moment, its disk still mounted: not a new disk", diskspeed.watch_once(lambda: [], say) == [] and calls == [], calls)
                    failed[0], ext[0]["mount"] = True, ""
                    listed[:] = [f for f in whole if f["disk"] != "AAAA-1111"]
                    first = diskspeed.watch_once(lambda: [], say)
                    failed[0], ext[0]["mount"] = False, ssd
                    listed[:] = whole
                    check("a look that cannot tell (lsblk failed) concludes nothing", first == [] and diskspeed.watch_once(lambda: [], say) == [] and calls == [], calls)
                    was = dict(diskspeed._WATCH)
                    diskspeed._WATCH.update(seen=None, pending=set())
                    conf_err[0] = "campaign.toml: cannot be read"
                    listed[:] = []
                    first = diskspeed.watch_once(lambda: [], say)
                    conf_err[0] = None
                    listed[:] = whole
                    check("... nor one without the list of the folders, the first one either", first == [] and diskspeed._WATCH["seen"] is None and calls == [], diskspeed._WATCH)
                    diskspeed._WATCH.update(was)
                    away()
                    check("a disk unmounted then mounted again is measured again, alone", diskspeed.watch_once(lambda: [], say) == ["AAAA-1111"] and calls == [ssd], calls)
                    del calls[:]
                    away()
                    check("mounted while a night records: not measured", diskspeed.watch_once(lambda: ["/a/night"], say) == [] and calls == [])
                    nights = [[], ["/a/night"]]
                    with mock.patch.object(diskspeed, "measure_folder", lambda f, stop=None: stop() and (_ for _ in ()).throw(diskspeed.Stopped("a night started"))):
                        got = diskspeed.watch_once(lambda: nights.pop(0) if len(nights) > 1 else nights[0], say)
                    check("a night starts while the watch measures: the disk waits", got == [] and diskspeed._WATCH["pending"] == {"AAAA-1111"}, diskspeed._WATCH)
                    check("... and measured once nothing records", diskspeed.watch_once(lambda: [], say) == ["AAAA-1111"] and calls == [ssd], calls)
                    del calls[:], says[:]
                    away()
                    disks.LOOKED.discard("AAAA-1111")
                    check("mounted, whether it was properly unmounted not known yet: it waits, nothing is said", diskspeed.watch_once(lambda: [], say) == [] and calls == [] and says == [], says)
                    disks.LOOKED.add("AAAA-1111")
                    disks.UNCLEAN.add("AAAA-1111")
                    check("found not properly unmounted: never written by the watch, said once",
                          diskspeed.watch_once(lambda: [], say) == [] and diskspeed.watch_once(lambda: [], say) == [] and calls == [] and len(says) == 1 and "not properly unmounted" in says[0], says)
                    disks.UNCLEAN.clear()
                    check("... and measured by itself once it is checked (mounted again clean, within one look)", diskspeed.watch_once(lambda: [], say) == ["AAAA-1111"] and calls == [ssd], calls)
                    del calls[:]
                    with mock.patch.object(diskspeed, "_measure", lambda t, rec: {"write_mbs": 9.0, "read_mbs": 9.0}):
                        diskspeed._WATCH["pending"].add("AAAA-1111")
                        diskspeed.measure({"mount": ssd})
                    check("a disk an operator measured while it waited is not measured again by the watch", diskspeed.watch_once(lambda: [], say) == [] and calls == [], calls)
                    away()
                    marks[ssd] = "read only: marked meanwhile"
                    del calls[:], says[:]
                    check("a disk that cannot be measured is said, and not tried at every look",
                          diskspeed.watch_once(lambda: [], say) == [] and diskspeed.watch_once(lambda: [], say) == [] and calls == [] and len(says) == 1 and "not measured" in says[0], says)
                    marks.clear()
                    away()
                    listed[:] = [f for f in whole if f["disk"] != "AAAA-1111"]
                    diskspeed.watch_once(lambda: ["/a/night"], say)   # (waiting, and its folder not there for one look)
                    listed[:] = whole
                    del calls[:]
                    check("a disk that waits is not forgotten when its folder cannot be written for one look", diskspeed.watch_once(lambda: [], say) == ["AAAA-1111"], diskspeed._WATCH)
                    check("what the watch measured is kept as what an operator asks", diskspeed.known()["AAAA-1111"]["write_mbs"] == 2.0)
                with mock.patch.object(diskspeed, "KEPT", 3):
                    for k in range(6):
                        diskspeed._keep("disk-%d" % k, {"write_mbs": 1.0, "read_mbs": None, "bytes": 1, "when": "2099-01-01T10:00:0%dZ" % k})
                check("only the last disks measured are kept", sorted(diskspeed.known()) == ["disk-3", "disk-4", "disk-5"], sorted(diskspeed.known()))
                with open(diskspeed.STORE, "w") as f:
                    f.write("not json")
                check("a file that cannot be read: nothing known, no error", diskspeed.known() == {})

            print("Monitor")
            with mock.patch.object(status, "on_internal", lambda p: p.startswith(home)), mock.patch.object(status, "disk_of", lambda p: ssd if p.startswith(ssd) else None), \
                    mock.patch.object(status, "fs_root", lambda p: "/"):
                sp = {"AAAA-1111": {"write_mbs": 380.0, "read_mbs": 410.0}, "internal": {"write_mbs": 45.0, "read_mbs": None}}
                with mock.patch.object(disks, "external_disks", lambda fresh=False: [{"uuid": "AAAA-1111", "label": "SSD", "mount": ssd, "fs": "exfat"}]):
                    L = status.disk_lines([folder(ssd, label="SSD"), folder(home), folder("/srv/x", disk="")], sp)
                check("each line of Disk free carries what was measured of its disk, none when it was not",
                      [(x["name"], x["speed"]) for x in L] == [("SSD", sp["AAAA-1111"]), ("Internal", sp["internal"])], L)
                check("... and nothing without a measure", [x["speed"] for x in status.disk_lines([folder(ssd, disk="AAAA-1111", label="SSD")])] == [None])
                with mock.patch.object(disks, "external_disks", lambda fresh=False: [{"uuid": "AAAA-1111", "label": "SSD", "mount": ssd, "fs": "exfat"}]), \
                        mock.patch.object(disks, "folders", lambda count=True: [folder(ssd, label="SSD")]), mock.patch.object(disks, "disk_of", lambda p: ssd), \
                        mock.patch.object(disks, "on_internal", lambda p: False), mock.patch.object(disks, "fs_root", lambda p: "/"):
                    check("the line of a disk and its measure name the disk the same way, also for a folder the list gives by its path",
                          diskspeed.targets()[0]["id"] == "AAAA-1111" and status.disk_lines([folder(ssd, label="SSD")], {"AAAA-1111": 1})[0]["speed"] == 1)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    print("\n%d checks, %d failed" % (N[0], len(FAILS)))
    for f in FAILS:
        print("  FAILED: " + f)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
