#!/usr/bin/env python3
"""Tests of the small parts that read the machine: the state of the systemd units (campaign/units.py), the disk of a
night that is not mounted (campaign/nightrun.py), a last night deleted since (campaign/night.py) and the GPS receiver found by the installer (install/gps_detect.py,
on pseudo terminals). Nothing of the machine is used.

    python3 -B dev/test_units.py
"""

import contextlib
import importlib.util
import io
import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [HERE, os.path.join(HERE, "install")]

import gps_detect  # noqa: E402
from meteorlink.campaign import night, nightrun, units  # noqa: E402
from meteorlink.recording import layout  # noqa: E402

SHOW = """Id=meteorlink-campaign.service
LoadState=loaded
ActiveState=active
SubState=running
Result=success
NRestarts=2
UnitFileState=enabled
ActiveEnterTimestamp=@1797952455
InactiveEnterTimestamp=

Id=meteorlink-night@a.service
LoadState=loaded
ActiveState=failed
SubState=failed
Result=exit-code
NRestarts=0
ActiveEnterTimestamp=@1797950000
InactiveEnterTimestamp=@1797951000

Id=other.service
LoadState=not-found
ActiveState=inactive
SubState=dead
"""


class LastNight(unittest.TestCase):
    """What Monitor shows of the last night when its folder is not there any more."""

    def shown(self, status, exists=False, missing=None, alive=False):
        with tempfile.TemporaryDirectory() as d:
            out = d if exists else os.path.join(d, "2026-12-22", "east")
            with mock.patch.object(night.nightctl, "runner_ids", return_value=["east"]), \
                    mock.patch.object(night.nightctl, "plan", return_value={"night": "2026-12-22", "out": out, "created": 1, "mount": d}), \
                    mock.patch.object(night.nightctl, "state", return_value={"status": status}), \
                    mock.patch.object(night.nightctl, "runner_alive", return_value=alive), \
                    mock.patch.object(night.nightrun, "disk_missing", return_value=missing):
                return [x[0] for x in night.nights_shown()]

    def test_deleted(self):
        self.assertEqual(self.shown("finished"), [])

    def test_kept(self):
        self.assertEqual(self.shown("finished", exists=True), ["east"])
        self.assertEqual(self.shown("finished", missing="its disk is not mounted"), ["east"])   # unplugged, not deleted
        self.assertEqual(self.shown("failed"), ["east"])       # its error is still to be seen
        self.assertEqual(self.shown("refused"), ["east"])
        self.assertEqual(self.shown("running", alive=True), ["east"])


class RecordingOuts(unittest.TestCase):
    """The folders being recorded, as the Viewer asks them at each request: what current_nights() says, without
    looking at any process."""

    def outs(self, runners):
        """runners: {id: (created, out, status, alive)} -> (recording_outs(), the same from current_nights())."""
        plans = {r: {"night": "n", "created": c, **({"out": o} if o else {})} for r, (c, o, _, _) in runners.items()}
        states = {r: {"status": st, "pids": {"runner": 100 + i if al else None}} for i, (r, (_, _, st, al)) in enumerate(runners.items())}
        with mock.patch.object(night.nightctl, "runner_ids", return_value=list(runners)), \
                mock.patch.object(night.nightctl, "plan", side_effect=lambda rid=None: plans[rid]), \
                mock.patch.object(night.nightctl, "state", side_effect=lambda rid=None, p=None: states[rid]), \
                mock.patch.object(night.nightrun, "alive", side_effect=lambda pid: bool(pid)), \
                mock.patch.object(night.nightrun, "night_end", return_value=(None, False)), \
                mock.patch.object(night.nightrun, "disk_missing", return_value=None), \
                mock.patch.object(night, "read_json", return_value={}):
            with mock.patch.object(night, "scan_procs", side_effect=AssertionError("the processes were looked at")):
                light = night.recording_outs()
            with mock.patch.object(night, "scan_procs", return_value={}):
                full = [n["out"] for n, _, _ in night.current_nights() if n.get("running") and n.get("out")]
        return light, full

    def test_same_as_monitor(self):
        cases = [
            {},
            {"east": (5, "/n/East", "recording", True)},
            {"east": (5, "/n/East", "finished", True)},                      # its night is over, the runner not gone yet
            {"east": (5, "/n/East", "recording", False)},                    # the runner died
            {"east": (5, "/n/East", "interrupted", True)},
            {"east": (5, None, "recording", True)},                          # a plan without a folder
            {"a": (5, "/n/A", "recording", True), "b": (9, "/n/B", "recording", True), "c": (7, "/n/C", "starting", True)},
            {"a": (5, "/n/A", "recording", True), "b": (5, "/n/B", "recording", True), "c": (None, "/n/C", "recording", True)},
            {"a": (9, "/n/A", "finished", False), "b": (2, "/n/B", "recording", True), None: (1, "/n/old", "recording", True)},
        ]
        for runners in cases:
            light, full = self.outs(runners)
            self.assertEqual(light, full, runners)
        self.assertEqual(self.outs(cases[6])[0], ["/n/B", "/n/C", "/n/A"])   # the newest night first
        self.assertEqual(self.outs(cases[7])[0], ["/n/A", "/n/B", "/n/C"])   # the same date: the order of the runners
        self.assertEqual(self.outs(cases[8])[0], ["/n/B", "/n/old"])


class Units(unittest.TestCase):
    def test_read(self):
        with mock.patch.object(units, "run", side_effect=[(0, ""), (0, SHOW), (0, "")]), \
                mock.patch.object(units.shutil, "which", return_value="/usr/bin/systemctl"), \
                mock.patch.object(units.nightctl, "runner_ids", return_value=["a"]), \
                mock.patch.object(units.nightctl, "plan", return_value={"camera_name": "south"}):
            r = units._read()
        self.assertTrue(r["systemd"])
        a, b = r["units"]                                    # the one that is not installed is left out
        self.assertEqual((a["what"], a["level"], a["since"], a["restarts"]), ("dashboard", "ok", 1797952455, 2))
        self.assertEqual((b["what"], b["level"], b["since"]), ("night of south", "error", 1797951000))

    def test_no_systemd(self):
        with mock.patch.object(units.shutil, "which", return_value=None):
            self.assertEqual(units._read(), {"systemd": False, "units": []})

    def test_usage(self):
        """Processor and memory of a service: read in its control group, else what systemd says, else nothing."""
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(units, "CGROUP", tmp):
            os.makedirs(os.path.join(tmp, "user.slice", "a.service"))
            with open(os.path.join(tmp, "user.slice", "a.service", "cpu.stat"), "w") as f:
                f.write("usage_usec 2500000\nuser_usec 2000000\n")
            with open(os.path.join(tmp, "user.slice", "a.service", "memory.stat"), "w") as f:
                f.write("anon 1048576\nfile 99999999\n")
            self.assertEqual(units.usage({"ControlGroup": "/user.slice/a.service"}), (2.5, 1048576))
            both = {"CPUUsageNSec": "4000000000", "MemoryCurrent": "2097152"}
            self.assertEqual(units.usage(dict(both, ControlGroup="/user.slice/gone.service")), (4.0, 2097152))
            self.assertEqual(units.usage(dict(both, ControlGroup="/../etc")), (4.0, 2097152))   # never out of the tree
            self.assertEqual(units.usage(dict(both, ControlGroup="/")), (4.0, 2097152))
            self.assertEqual(units.usage({"CPUUsageNSec": "[not set]", "MemoryCurrent": str(2 ** 64 - 1)}), (None, None))

    def test_rate(self):
        """Percent of one core between two readings; nothing for the first one, nor when the counter went back."""
        units.SAMPLES.clear()
        self.assertIsNone(units.rate("u", 10.0, 100.0))
        self.assertEqual(units.rate("u", 11.0, 102.0), 50.0)
        self.assertEqual(units.rate("u", 11.3, 102.1), 50.0)      # too close to the reading before: the rate told before
        self.assertEqual(units.rate("u", 17.0, 104.0), 300.0)     # three cores busy, counted from the reading kept
        self.assertIsNone(units.rate("u", 0.2, 106.0))            # started again: its counter is back to zero
        self.assertEqual(units.rate("u", 0.4, 108.0), 10.0)
        self.assertIsNone(units.rate("u", None, 110.0))
        self.assertNotIn("u", units.SAMPLES)

    def test_read_usage(self):
        """Only a unit that runs has a use; the readings of the units that are no longer listed are forgotten."""
        units.SAMPLES.clear()
        units.SAMPLES["meteorlink-night@old.service"] = (0.0, 1.0, None)
        show = SHOW.replace("NRestarts=2", "NRestarts=2\nCPUUsageNSec=3000000000\nMemoryCurrent=5242880") \
                   .replace("NRestarts=0", "NRestarts=0\nCPUUsageNSec=9000000000\nMemoryCurrent=7")
        with mock.patch.object(units, "run", side_effect=[(0, ""), (0, show), (0, "")]), \
                mock.patch.object(units.shutil, "which", return_value="/usr/bin/systemctl"), \
                mock.patch.object(units.nightctl, "runner_ids", return_value=["a"]), \
                mock.patch.object(units.nightctl, "plan", return_value={"camera_name": "south"}):
            a, b = units._read()["units"]
        self.assertEqual((a["cpu"], a["mem"]), (None, 5242880))   # a first reading: no rate yet
        self.assertEqual((b["cpu"], b["mem"]), (None, None))      # failed: it takes nothing
        self.assertEqual(set(units.SAMPLES), {"meteorlink-campaign.service"})

    def fake_proc(self, tmp, procs):
        """A /proc and a control group of a night made of `procs`: {pid: (ticks of processor, start in ticks, kB, argv)}."""
        cg = os.path.join(tmp, "cg", "user.slice", "meteorlink-night@a.service")
        os.makedirs(cg)
        with open(os.path.join(cg, "cgroup.procs"), "w") as f:
            f.write("".join("%d\n" % p for p in procs) + "999\n")   # 999: gone since
        os.makedirs(os.path.join(tmp, "proc"))
        with open(os.path.join(tmp, "proc", "stat"), "w") as f:
            f.write("cpu 1 2 3\nbtime 1000000\n")
        for pid, (ticks, start, kb, argv) in procs.items():
            d = os.path.join(tmp, "proc", str(pid))
            os.makedirs(d)
            with open(os.path.join(d, "stat"), "w") as f:   # a name with a space and a bracket, as a program may have
                f.write("%d (a b) c) S " % pid + " ".join(["0"] * 10 + [str(ticks), "0"] + ["0"] * 6 + [str(start)] + ["0"] * 20))
            with open(os.path.join(d, "status"), "w") as f:
                f.write("Name:\tx\nRssAnon:\t%8d kB\nRssFile:\t  999999 kB\n" % kb)
            with open(os.path.join(d, "cmdline"), "wb") as f:
                f.write(b"\0".join(a.encode() for a in argv) + b"\0")

    def test_members(self):
        """The programs of a night that runs: named by what the runner says, else by their command line; each with
        its processor and its memory; the runner first."""
        units.SAMPLES.clear()
        procs = {40: (300, 5000, 2048, ["/usr/bin/fmdt-detect", "--log-path", "/logs/20261229_111755_run_3"]),
                 10: (100, 1000, 1024, ["python3", "/x/nightrun.py"]), 30: (200, 3000, 512, ["/drv/acquire", "--out", "/n"]),
                 50: (0, 6000, 100, ["python3", "-B", "/x/tools/keeper.py", "--out", "/n"]), 60: (0, 7000, 10, ["gpspipe", "-w"]),
                 70: (0, 8000, 10, ["ffmpeg", "-i", "x"]), 80: (0, 9000, 10, ["python3", "/x/nightrun.py"])}   # 80: a child not yet another program
        state = {"pids": {"runner": 10, "driver": 30, "fmdt": 40, "gps": None}, "keeper": {"pid": 50}}
        d = {"Id": "meteorlink-night@a.service", "ControlGroup": "/user.slice/meteorlink-night@a.service"}
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(units, "CGROUP", os.path.join(tmp, "cg")), \
                mock.patch.object(units, "PROC", os.path.join(tmp, "proc")), mock.patch.object(units, "CLK_TCK", 100):
            self.fake_proc(tmp, procs)
            m = units.members(d, state, 100.0)
            self.assertEqual([(x["pid"], x["what"]) for x in m], [(10, "night runner"), (30, "camera driver"), (40, "FMDT (run 3)"),
                                                                  (60, "GPS log"), (50, "keeper"), (70, "ffmpeg")])
            self.assertEqual([(x["cpu"], x["mem"], x["since"]) for x in m][:2], [(None, 1048576, 1000010), (None, 524288, 1000030)])
            with open(os.path.join(tmp, "proc", "40", "stat"), "w") as f:
                f.write("40 (fmdt) S " + " ".join(["0"] * 10 + ["500", "100"] + ["0"] * 6 + ["5000"] + ["0"] * 20))
            self.assertEqual(units.members(d, state, 102.0)[2]["cpu"], 150.0)   # 3 s of processor in 2 s
            stale = dict(state, pids=dict(state["pids"], runner=11))                # the runner was started again since
            self.assertEqual([x["pid"] for x in units.members(d, stale, 102.5) if x["what"] == "night runner"], [10, 80])
            self.assertEqual(units.members(dict(d, ControlGroup="/../x"), state, 103.0), [])
            self.assertEqual(units.members(dict(d, ControlGroup="/user.slice/gone.service"), state, 103.0), [])
            self.assertEqual([x["pid"] for x in units.members(d, None, 104.0)][:2], [10, 80])   # nothing said: by their script
            with open(os.path.join(tmp, "proc", "stat"), "w") as f:
                f.write("btime 2000000\n")                                                       # the clock was set since
            self.assertEqual(units.members(d, state, 105.0)[0]["since"], 2000010)
            os.remove(os.path.join(tmp, "proc", "stat"))
            self.assertIsNone(units.members(d, state, 106.0)[0]["since"])

    def test_works_of_the_end(self):
        """The works a night leaves behind are listed while they run, named after the camera of their night; a night
        that runs says its programs, and their readings are forgotten with them."""
        units.SAMPLES.clear()
        units.SAMPLES["meteorlink-night@a.service#77"] = (0.0, 1.0, None)
        listed = ("meteorlink-keep-a-20261229_111755.service loaded active running x\n"
                  "meteorlink-pack-a-20261229_111755.service loaded inactive dead x\n"
                  "meteorlink-keepleft-20261229_120000-12-1.service loaded activating start x\n")
        unit = lambda name, active, sub: "Id=%s\nLoadState=loaded\nActiveState=%s\nSubState=%s\nResult=success\nNRestarts=0\n" % (name, active, sub)
        show = "\n".join([unit("meteorlink-night@a.service", "active", "running"), unit("meteorlink-keep-a-20261229_111755.service", "active", "running"),
                          unit("meteorlink-pack-a-20261229_111755.service", "inactive", "dead"),
                          unit("meteorlink-keepleft-20261229_120000-12-1.service", "activating", "start")])
        with mock.patch.object(units, "run", side_effect=[(0, listed), (0, show), (0, "")]) as run, \
                mock.patch.object(units.shutil, "which", return_value="/usr/bin/systemctl"), \
                mock.patch.object(units.nightctl, "runner_ids", return_value=["a", None]), \
                mock.patch.object(units.nightctl, "unit_of", side_effect=lambda r: "meteorlink-night@%s.service" % r if r else "meteorlink-night.service"), \
                mock.patch.object(units.nightctl, "plan", return_value={"camera_name": "south"}), \
                mock.patch.object(units.nightctl, "state", return_value={"pids": {}}), \
                mock.patch.object(units, "members", return_value=[{"pid": 5, "what": "night runner"}]) as members:
            r = units._read()["units"]
        self.assertEqual([(u["what"], u["journal"]) for u in r], [("night of south", True), ("keeper, last pass (south)", False),
                                                                  ("buffer left, removal", False)])
        self.assertEqual(r[0]["procs"], [{"pid": 5, "what": "night runner"}])
        self.assertNotIn("procs", r[1])
        self.assertEqual(members.call_count, 1)
        self.assertIn("meteorlink-keep-*", run.call_args_list[0][0][0])
        self.assertNotIn("meteorlink-night@a.service#77", units.SAMPLES)


    def test_logs(self):
        """Each line says the log it opens; a night those of its programs that are on the disk, after its end too; what
        systemd does not know has a line as well."""
        d = tempfile.mkdtemp()
        try:
            out = os.path.join(d, "night", "East")
            p = units.layout.Paths(out, layout=2)
            for x in (p.acquisition, p.recording, p.events, os.path.join(p.runs, "20270101_200000_run_1")):
                os.makedirs(x)
            for x in (os.path.join(p.acquisition, "acquisition.log"), os.path.join(p.acquisition, "night_runner.log")):
                open(x, "w").close()
            plan = {"camera_name": "East", "out": out, "night": "2027-01-01", "created": 5}
            state = {"console_log": os.path.join(p.acquisition, "night_runner.log"), "status": "finished"}
            both = [{"log": "acq", "what": "camera driver"}, {"log": "fmdt", "what": "FMDT"}]
            self.assertEqual(units.night_logs(plan, state), ("console", both))
            open(os.path.join(p.events, units.encoder.JOURNAL), "w").close()
            self.assertEqual(units.night_logs(plan, state)[1], both + [{"log": "encoder", "what": "encoder"}])
            self.assertEqual(units.night_logs(plan, dict(state, console_log=os.path.join(d, "gone"))), (None, both + [{"log": "encoder", "what": "encoder"}]))
            self.assertEqual(units.night_logs({}, {}), (None, []))
            from meteorlink.campaign import camera, schedule
            unit = lambda name, active, sub: "Id=%s\nLoadState=loaded\nActiveState=%s\nSubState=%s\nResult=success\nNRestarts=0\n" % (name, active, sub)

            def read(systemctl, answers, rids, views=(), pv=(), st=state, run=False):
                with mock.patch.object(units, "run", side_effect=answers), mock.patch.object(units.shutil, "which", return_value=systemctl), \
                        mock.patch.object(units.nightctl, "runner_ids", return_value=rids), mock.patch.object(units.nightctl, "plan", return_value=plan), \
                        mock.patch.object(units.nightctl, "state", return_value=st), mock.patch.object(units.nightctl, "running", return_value=run), \
                        mock.patch.object(camera, "previews", return_value=list(pv)), mock.patch.object(schedule, "views", return_value={"schedules": list(views)}):
                    return units._read()
            # with systemd: a night that is over keeps its logs; its last works open the log that tells them; the previews are of the dashboard
            listed = "".join("meteorlink-%s-east-20270101_200000.service loaded active running x\n" % x for x in ("encode", "pack"))
            show = "\n".join([unit("meteorlink-campaign.service", "active", "running"), unit("meteorlink-night@east.service", "inactive", "dead"),
                              unit("meteorlink-encode-east-20270101_200000.service", "active", "running"), unit("meteorlink-pack-east-20270101_200000.service", "active", "running")])
            r = read("/usr/bin/systemctl", [(0, listed), (0, show), (0, "")], ["east"], pv=[{"camera": "demo:a", "camera_name": "A"}])["units"]
            self.assertEqual([(u["what"], u.get("log"), u.get("runner")) for u in r], [
                ("dashboard", None, None), ("night of East", "console", "east"), ("encoder, last pass (East)", "encoder", "east"), ("logs of FMDT, packing (East)", "console", "east")])
            self.assertEqual(r[0]["logs"], [{"log": "preview", "camera": "demo:a", "what": "preview of A"}])
            self.assertEqual(([x["log"] for x in r[1]["logs"]], r[1]["last"], "procs" in r[1]), (["acq", "fmdt", "encoder"], True, False))
            # without: the nights, the schedules and the previews still have a line, without a journal
            r = read(None, [], ["east", None], views=[{"unit": "s.service", "runner": "east", "camera_name": "East", "systemd": False, "scheduler_alive": True}], pv=[{"camera": "demo:a"}])
            self.assertFalse(r["systemd"])
            self.assertEqual([(u["what"], u["active"], u["journal"], u.get("log"), u.get("runner")) for u in r["units"]], [
                ("dashboard", "active", False, None, None), ("night of East", "inactive", False, "console", "east"), ("night of East", "inactive", False, "console", units.OLD_RUNNER),
                ("schedule of East", "active", False, "schedule", "east")])
            self.assertEqual(read(None, [], ["east"], st={}, run=False)["units"][0]["log"], None)   # planned again, not started yet: no log of the runner
            with mock.patch.object(units, "programs", return_value=[{"pid": 5, "what": "FMDT", "log": "fmdt"}]) as programs:
                u = read(None, [], ["east"], st=dict(state, launch="20270101_200000", pids={"runner": 4, "fmdt": 5, "gps": None}), run=True)["units"][0]
            self.assertEqual((u["active"], u["since"], u["procs"][0]["pid"], programs.call_args[0][1]), ("active", 1798833600.0, 5, [4, 5]))
            # the one runner of before has no id: the page names it, and it is that one that is read
            from meteorlink.campaign import logs
            with mock.patch.object(logs.nightctl, "runner_ids", return_value=["east", None]), \
                    mock.patch.object(logs, "current_night", return_value=({"console_log": state["console_log"]}, {}, {})) as night:
                self.assertEqual(logs.log_view("console", 5, runner=units.OLD_RUNNER)["path"], state["console_log"])
                self.assertEqual(night.call_args[0], (None,))
                logs.log_view("console", 5, runner="east")
                self.assertEqual(night.call_args[0], ("east",))
                self.assertIn("no night of the runner", logs.log_view("console", 5, runner="west")["error"])
        finally:
            shutil.rmtree(d)


class DiskMissing(unittest.TestCase):
    def missing(self, path, at, mount=None, fstab="/"):
        with mock.patch.object(nightrun, "mount_of", return_value=at), \
                mock.patch.object(nightrun.os.path, "realpath", side_effect=lambda p: p), \
                mock.patch.object(nightrun, "fstab_mount", return_value=fstab):
            return nightrun.disk_missing(path, mount)

    def test_folders(self):
        self.assertIsNone(self.missing("/home/o/nights", "/"))                       # internal: accepted
        self.assertIsNone(self.missing("/run/media/o/SSD/nights", "/run/media/o/SSD"))
        self.assertIn("not mounted", self.missing("/run/media/o/SSD/nights", "/run"))
        self.assertIn("not mounted", self.missing("/media/o/SSD/nights", "/"))
        self.assertIn("fstab", self.missing("/mnt/data/nights", "/", fstab="/mnt/data"))
        self.assertIsNone(self.missing("/mnt/data/nights", "/mnt/data", fstab="/mnt/data"))
        self.assertIsNone(self.missing("/anything", None))                           # no findmnt: not checked

    def test_disk_of_the_start(self):
        self.assertIsNone(self.missing("/mnt/d/n", "/mnt/d", mount="/mnt/d"))
        self.assertIn("started on /mnt/d", self.missing("/mnt/d/n", "/", mount="/mnt/d"))

    def test_fstab(self):
        with tempfile.NamedTemporaryFile("w", suffix="fstab") as f:
            f.write("# comment\nUUID=1 / ext4 defaults 0 1\nUUID=2 /mnt/my\\040data ext4 defaults 0 2\n/swap none swap sw 0 0\n")
            f.flush()
            self.assertEqual(nightrun.fstab_mount("/mnt/my data/nights", f.name), "/mnt/my data")
            self.assertEqual(nightrun.fstab_mount("/mnt/my database", f.name), "/")


class GpsDetect(unittest.TestCase):
    def listen(self, message):
        """detect() on a pseudo terminal where message is written several times."""
        master, slave = os.openpty()
        os.set_blocking(master, False)   # (nobody reads any more once detect() is done: a write would wait for ever)
        stop = threading.Event()

        def talk():
            while not stop.wait(0.05):
                with contextlib.suppress(BlockingIOError):
                    os.write(master, message)
        t = threading.Thread(target=talk)
        t.start()
        try:
            return gps_detect.detect(os.ttyname(slave), speeds=(4800, 9600), seconds=0.6)
        finally:
            stop.set()
            t.join()
            os.close(slave)
            os.close(master)

    def test_receivers(self):
        self.assertEqual(self.listen(b"$GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,*47\r\n"), (4800, "NMEA"))
        self.assertEqual(self.listen(b"\xb5\x62\x05\x01\x02\x00\x06\x01\x0f\x38"), (4800, "UBX"))
        self.assertEqual(self.listen(b"\xa0\xa2\x00\x03\x02\x81\xff\x01\x82\xb0\xb3"), (4800, "SiRF"))

    def test_not_a_receiver(self):
        t = time.monotonic()
        self.assertIsNone(self.listen(b"$GPGGA,wrong checksum,*00\r\nhello\r\n"))
        self.assertLess(time.monotonic() - t, 5)
        self.assertIsNone(self.listen(b"\xa0\xa2\x00\x03\x02\x81\xff\x01\x83\xb0\xb3"))   # SiRF, wrong checksum
        self.assertIsNone(gps_detect.detect("/nonexistent"))


@unittest.skipUnless(importlib.util.find_spec("numpy") and shutil.which("ffmpeg"), "needs numpy and ffmpeg")
class Sounds(unittest.TestCase):
    def test_every_sound_is_rendered(self):
        """On a new machine no sound is there yet: each of them is made from the files of the repository."""
        from meteorlink.machine import sounds
        for sid, _, render, _ in sounds.CATALOG:
            with self.subTest(sid):
                self.assertGreater(abs(render()).max(), 0)

    def test_no_audio_output(self):
        """Without pw-cat a sound is lost: said once, not tried again and again."""
        import io
        import time
        import numpy as np
        from unittest import mock
        from meteorlink.machine import sounds
        out = io.StringIO()
        with mock.patch.object(sounds.subprocess, "Popen", side_effect=FileNotFoundError(2, "no", "pw-cat")) as popen, \
                mock.patch.object(sounds.time, "sleep", lambda s, real=time.sleep: real(min(s, 0.01))), contextlib.redirect_stdout(out):
            p = sounds.Player()
            for n in (1, 2):
                p.play_samples(np.zeros(10, dtype=np.float32))
                time.sleep(0.2)
                self.assertEqual(popen.call_count, n)
        self.assertEqual(out.getvalue().count("sound player"), 1)
        self.assertIn("pipewire-bin", p.state()["error"])
        self.assertEqual(p.state()["playing"], 0)

    def test_usb_power(self):
        """What the USB devices of a Raspberry Pi may ask, against what its ports give together."""
        import os
        import tempfile
        from meteorlink.machine import power
        with tempfile.TemporaryDirectory() as t:
            dev, tree = os.path.join(t, "usb"), os.path.join(t, "tree")

            def put(path, data):
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(path, "wb") as f:
                    f.write(data)

            def plug(name, ma, product, cls=b"00", attr=b"80"):
                for f, v in (("bMaxPower", b"%dmA" % ma), ("product", product), ("bDeviceClass", cls), ("bmAttributes", attr)):
                    put(os.path.join(dev, name, f), v + b"\n")
            plug("usb1", 0, b"root", b"09", b"e0")
            plug("5-1", 896, b"camera", b"ef")
            plug("2-1", 896, b"disk")
            self.assertIsNone(power.usb_power(dev, tree))   # not a Raspberry Pi
            put(os.path.join(tree, "model"), b"Raspberry Pi 5 Model B Rev 1.0\0")
            put(os.path.join(tree, "chosen/power/usb_max_current_enable"), b"\0\0\0\1")
            self.assertEqual(power.usb_power(dev, tree), (1792, 1600, [("disk", 896), ("camera", 896)]))
            put(os.path.join(tree, "chosen/power/usb_max_current_enable"), b"\0\0\0\0")
            self.assertEqual(power.usb_power(dev, tree)[1], 600)
            import shutil
            shutil.rmtree(os.path.join(dev, "2-1"))
            plug("2-1", 0, b"hub", b"09", b"e0")             # a hub with its own supply: what is behind it is not counted
            plug("2-1.3", 896, b"disk")
            self.assertEqual(power.usb_power(dev, tree)[0], 896)
            plug("2-1", 100, b"hub", b"09", b"80")           # a hub powered by the port: counted, with what is behind it
            self.assertEqual(power.usb_power(dev, tree)[0], 1892)

class NoClips(unittest.TestCase):
    """A night whose FMDT writes no clip: its meteors are counted from what FMDT says of each frame."""

    def night(self, tmp, runs):
        out = os.path.join(tmp, "2026-12-20", "cam")
        for name, (clips, said) in runs.items():
            d = os.path.join(out, "fmdt", "live", name)
            os.makedirs(d)
            with open(os.path.join(d, "command.txt"), "w") as f:
                f.write("fmdt-detect --vid-in-path x" + (" --vid-ext-path y.mp4 --vid-ext-margin 15" if clips else ""))
            with open(os.path.join(d, "stderr.log"), "w") as f:
                f.write("# parameters\n" + "".join("(II) Frame n°%4d -- Tracks = ['meteor': %3d, 'star':   4, 'noise':   0, 'total': %3d]\r" % (i, n, n + 4)
                                                   for i, n in enumerate(said)))
        os.makedirs(os.path.join(out, "fmdt", "meteor_clips"), exist_ok=True)
        os.makedirs(os.path.join(out, "recording"), exist_ok=True)
        return out

    def test_count(self):
        from meteorlink.recording import layout
        with tempfile.TemporaryDirectory() as tmp:
            out = self.night(tmp, {"20261220_200000_run_1": (False, [0, 1, 1, 2] + [3] * 400), "20261220_200000_run_2": (False, []),
                                   "20261220_210000_run_1": (True, [0, 5]), "20261220_220000_run_1": (False, [0, 2, 1])})
            live = os.path.join(out, "fmdt", "live")
            self.assertEqual(layout.run_meteor_count(os.path.join(live, "20261220_200000_run_1")), 3)   # the last line, far in the file
            self.assertIsNone(layout.run_meteor_count(os.path.join(live, "20261220_200000_run_2")))     # FMDT said nothing yet
            self.assertIsNone(layout.run_meteor_count(os.path.join(live, "nowhere")))
            self.assertTrue(layout.run_writes_clips(os.path.join(live, "nowhere")))                     # a night of before: clips
            self.assertEqual(layout.meteors_without_clips(out), {"20261220_200000_run_1": 3, "20261220_200000_run_2": 0, "20261220_220000_run_1": 1})
            self.assertEqual(layout.meteors_without_clips(os.path.join(tmp, "nowhere")), {})
        with tempfile.TemporaryDirectory() as tmp:   # more than nine runs (FMDT restarted every hour): the last one is run 12
            out = self.night(tmp, {"20261220_200000_run_%d" % i: (False, [0, i]) for i in range(1, 13)})
            live = os.path.join(out, "fmdt", "live")
            self.assertEqual(layout.meteors_without_clips(out)["20261220_200000_run_12"], 12)
            kept = [os.path.basename(d) for d in layout._ENDED_COUNT if d.startswith(live)]
            self.assertEqual(len(kept), 11)
            self.assertNotIn("20261220_200000_run_12", kept)   # still going on: read again each time
            self.assertEqual(sorted(["a_run_10", "a_run_9", "a_run_2", "b_run_1"], key=layout.run_order), ["a_run_2", "a_run_9", "a_run_10", "b_run_1"])

    def test_monitor(self):
        from meteorlink.campaign import night
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(night.time, "time") as now:
            out = self.night(tmp, {"20261220_200000_run_1": (False, [0, 2]), "20261220_190000_run_1": (True, [0, 7])})
            for n in ("20261220_190000_run1_meteor_1_track_0001.mp4", "20261220_190000_run1_meteor_2_track_0005.mp4"):
                with open(os.path.join(out, "fmdt", "meteor_clips", n), "w"):
                    pass
                os.utime(os.path.join(out, "fmdt", "meteor_clips", n), (1000, 1000))
            now.return_value = 100000.0
            m = night.meteors_info(out, "20261220_200000")
            self.assertEqual((m["total"], m["this_launch"], m["clips"], len(m["latest"])), (4, 2, False, 2))   # 2 clips of before + 2 counted
            self.assertEqual((m["last_hour"], m["last_10min"]), (0, 0))        # counted before this server looked: no pace yet
            with open(os.path.join(out, "fmdt", "live", "20261220_200000_run_1", "stderr.log"), "a") as f:
                f.write("(II) Frame n°   9 -- Tracks = ['meteor':   5, 'star':   4, 'noise':   0, 'total':   9]\r")
            now.return_value += 60
            m = night.meteors_info(out, "20261220_200000")
            self.assertEqual((m["total"], m["this_launch"], m["last_hour"], m["last_10min"]), (7, 5, 3, 3))
            now.return_value += 1200
            m = night.meteors_info(out, "20261220_200000")
            self.assertEqual((m["last_hour"], m["last_10min"]), (3, 0))
            self.assertTrue(night.meteors_info(out, "20261220_190000")["clips"])   # that launch wrote clips

    def test_preset(self):
        from meteorlink.campaign import presets
        base = {"name": "fmdt_t", "params": {"hyst_lo": "12", "hyst_hi": "22", "knn_d": "40", "trk_ddev": "7"}}
        self.assertIs(presets.check(dict(base), known=None)[0]["clips"], False)   # FMDT writes no clip any more,
        for v in (False, "false", 0, "off", True, "true", 1):                      # whatever a preset made before says
            self.assertIs(presets.check(dict(base, clips=v), known=None)[0]["clips"], False, v)
        self.assertEqual(presets.check(dict(base), known=None)[0]["restart_h"], 0)   # a preset of before: FMDT never restarted
        for v, want in ((0, 0), ("", 0), (None, 0), ("2", 2), (0.25, 0.25), (168, 168)):
            self.assertEqual(presets.check(dict(base, restart_h=v), known=None)[0]["restart_h"], want, v)
        for v in (0.1, -1, 169, "x"):
            self.assertIn("restart of FMDT", presets.check(dict(base, restart_h=v), known=None)[1], v)


class Load(unittest.TestCase):
    """The load of the machine: measured as often as the pages ask, the curves and the alerts over 5 s."""

    def setUp(self):
        from meteorlink.campaign import status
        self.st, self.clock, self.mon = status, [1000.0], status.SysMonitor()
        self.cpu, self.swap = [0, 0, 0], [0]
        self.mon._cpu_times = lambda: tuple(self.cpu)
        self.core = [[0, 0], [0, 0]]
        self.mon._core_times = lambda: [tuple(c) for c in self.core]
        self.mon._meminfo = lambda: {"MemTotal": 8 * 10**9, "MemAvailable": 6 * 10**9}
        self.mon._temp = lambda: 50.0
        real = open

        def fake_open(path, *a, **k):
            if path == "/proc/vmstat":
                return io.StringIO("pswpin %d\npswpout 0\n" % self.swap[0])
            if path == "/proc/pressure/memory":
                raise OSError
            return real(path, *a, **k)
        for p in (mock.patch.object(status.time, "monotonic", lambda: self.clock[0]), mock.patch.object(status.time, "time", lambda: self.clock[0]),
                  mock.patch.object(status, "scan_procs", lambda: {"acq": [], "preview": [], "fmdt": []}),
                  mock.patch.object(status, "open", fake_open, create=True)):
            p.start()
            self.addCleanup(p.stop)

    def second(self, busy, swapped=0, lasts=1):
        self.clock[0] += lasts
        self.cpu[0] += 100
        self.cpu[1] += 100 - busy
        for c, b in zip(self.core, (2 * busy, 0)):   # all the work on the first of two cores
            c[0] += 50
            c[1] += 50 - b // 2
        self.swap[0] += swapped
        self.mon.sample()
        return self.mon.last

    def test_period(self):
        self.assertEqual(self.mon.period(), 5)
        for bad in (None, "", "x", "0", "0.1", "-3", "nan", "10"):
            self.mon.ask(bad)
        self.assertEqual(self.mon.period(), 5)
        self.mon.ask("2")
        self.mon.ask("1")
        self.assertEqual(self.mon.period(), 1)
        self.clock[0] += 7    # the page at 1 s was closed, the one at 2 s still counts
        self.assertEqual(self.mon.period(), 2)
        self.clock[0] += 3
        self.assertEqual(self.mon.period(), 5)

    def test_asked_by_a_page(self):
        """Through a real request: the address the page asks reaches the measures."""
        import urllib.request
        from http.server import ThreadingHTTPServer
        from meteorlink import web
        with mock.patch.object(web, "SYSMON", self.mon), mock.patch.object(web, "build_status", dict):
            srv = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            try:
                for query, period in (("", 5), ("?every=", 5), ("?every=x", 5), ("?every=0.5", 0.5)):
                    with urllib.request.urlopen("http://127.0.0.1:%d/api/status%s" % (srv.server_port, query), timeout=5) as r:
                        self.assertEqual(r.status, 200)
                    self.assertEqual(self.mon.period(), period)
            finally:
                srv.shutdown()
                srv.server_close()

    def test_means(self):
        self.mon.sample()
        shown = [round(self.second(b)["cpu_pct"]) for b in (10, 20, 30, 40, 50)]
        self.assertEqual(shown, [10, 15, 20, 25, 30])                       # the mean of the seconds so far (a window of 10 s)
        self.assertEqual([h["cpu"] for h in self.mon.history], [30.0])      # one point of the curve, the mean of the 5 s

    def test_window(self):
        """What is shown: the mean of the last 10 s, whatever the number of measures in them; and the busiest core."""
        self.mon.sample()
        for b in [40] * 10:
            last = self.second(b)
        self.assertEqual((round(last["cpu_pct"]), round(last["cpu_window_s"])), (40, 10))
        self.assertEqual((round(last["cpu_max_pct"]), last["cpu_max_core"]), (80, 0))   # one core does it all: twice the mean
        shown = [round(self.second(0)["cpu_pct"]) for _ in range(10)]
        self.assertEqual(shown, [36, 32, 28, 24, 20, 16, 12, 8, 4, 0])      # the 40 % leave the window second by second
        self.mon.ask("0.5")
        seen = [round(self.second(100 * (i % 2), lasts=0.5)["cpu_pct"]) for i in range(40)]
        self.assertTrue(all(47 <= v <= 53 for v in seen[20:]), seen)          # half seconds at 0 and 100 %: 50 %, steady
        last = self.second(50, lasts=5)                                      # back to a measure every 5 s: two of them
        last = self.second(50, lasts=5)
        self.assertEqual((round(last["cpu_pct"]), round(last["cpu_window_s"])), (50, 10))

    def test_half_seconds(self):
        self.mon.ask("0.5")
        self.assertEqual(self.mon.period(), 0.5)
        self.mon.sample()
        for i in range(20):
            self.second(10 * (i % 2), lasts=0.5)
        self.assertEqual([h["cpu"] for h in self.mon.history], [5.0, 5.0])  # still a point every 5 s

    def test_power_curve(self):
        """The curve of the power: the mean of what was measured since the point before, by steps of 15 s, the last hour."""
        watts = [None]
        p = mock.patch.object(self.st.power, "state", lambda: {"watts": watts[0], "source": None})
        p.start()
        self.addCleanup(p.stop)
        self.mon.sample()
        for _ in range(5):
            self.second(10)
        self.assertIsNone(self.mon.status()["power_hour"])   # nothing measures the power: no curve
        for w in (4, 6, 4, 6, 5,  8, 8, 8, 8, 8,  10, 10, 10, 10, 10,  2, 2, 2, 2, 2):   # the seconds 1006 to 1025
            watts[0] = w
            self.second(10)
        # points at 1010 (5 W, the mean of five measures), 1015, 1020 and 1025; the steps start at 1005 and 1020
        self.assertEqual(self.mon.status()["power_hour"], {"t0": 1005.0, "step": 15, "watts": [6.5, 6.0]})
        watts[0] = None
        for _ in range(30):   # no measure for 30 s: a step without a value
            self.second(10)
        watts[0] = 3
        for _ in range(5):
            self.second(10)
        self.assertEqual(self.mon.status()["power_hour"], {"t0": 1005.0, "step": 15, "watts": [6.5, 6.0, None, 3.0]})
        watts[0] = None
        for _ in range(30):   # the measure stops (a laptop plugged in again): the curve goes on without a value, up to now
            self.second(10)
        self.assertEqual(self.mon.status()["power_hour"], {"t0": 1005.0, "step": 15, "watts": [6.5, 6.0, None, 3.0, None, None]})
        watts[0] = 3
        self.second(10, lasts=3601)   # an hour later: what is older than an hour is gone
        self.assertEqual(self.mon.status()["power_hour"], {"t0": 4680.0, "step": 15, "watts": [3.0]})
        self.assertEqual(len(self.mon._power), 1)
        for t, w in ((4700.0, 5), (4760.0, 5), (4820.0, 5)):
            self.mon._watts = [w]
            self.mon._power_point(t)
        self.mon._watts = [50]
        self.mon._power_point(4750.0)   # the clock stepped back by 70 s: the points left after now are not kept
        self.assertEqual(self.mon.power_hour, {"t0": 4680.0, "step": 15, "watts": [3.0, 5.0, None, None, 50.0]})
        self.mon._power_point(4750.0 + 3601)   # nothing measured for an hour: no curve again
        self.assertIsNone(self.mon.power_hour)
        self.assertEqual((len(self.mon._power), self.mon._watts), (0, []))

    def test_pressure(self):
        """Swapped in one second out of two: still a pressure after 30 s, as with one measure every 5 s."""
        self.mon.sample()
        for i in range(45):
            last = self.second(10, 1000 if i % 2 else 0)
        self.assertTrue(last["mem_pressure"])
        for i in range(6):
            last = self.second(10)
        self.assertFalse(last["mem_pressure"])

    def test_slow_value(self):
        """Cached.recent(): the old value at once, the new one made in the background."""
        from meteorlink import core
        go, n = threading.Event(), [0]

        def slow():
            n[0] += 1
            if n[0] > 1:
                go.wait(5)
            return n[0]
        c = core.Cached(20, slow)
        self.assertEqual(c.recent(), 1)
        self.clock[0] += 21
        self.assertEqual((c.recent(), c.recent()), (1, 1))
        go.set()
        for _ in range(200):
            if c.v == 2:
                break
            threading.Event().wait(0.01)
        self.assertEqual((c.recent(), n[0]), (2, 2))
        self.clock[0] += 1000                                               # nobody asked for long: not an old value
        self.assertEqual(c.recent(), 3)


class Processes(unittest.TestCase):
    """campaign/procs.py: the status, the logs and the images of the live view all ask which programs run; the
    command line of every process of the machine is read at most every 2 s, and at once before the camera is used."""

    def test_viewer_looked_for_every_2_s(self):
        from meteorlink.campaign import procs
        walks, here = [], [{"pid": 7, "argv": ["/opt/pylon/bin/pylonviewer"], "start": 1.0}]
        with mock.patch.object(procs, "VIEWERS", procs.Cached(2, lambda: (walks.append(1), [dict(v) for v in here])[1])), \
                mock.patch.object(procs.nightctl, "runner_ids", lambda: []), mock.patch.object(procs, "preview_infos", lambda: []):
            first = procs.scan_procs()
            self.assertEqual((first["viewer"], len(walks)), (here, 1))
            here.clear()                                       # the program closes
            for _ in range(30):
                self.assertEqual(procs.scan_procs({"pids": {}})["viewer"], first["viewer"])
            self.assertEqual(len(walks), 1)                    # 31 requests, one walk through the processes
            first["viewer"][0]["pid"] = 0                      # what a caller changes stays its own
            self.assertEqual(procs.scan_procs()["viewer"][0]["pid"], 7)
            self.assertEqual((procs.scan_procs(fresh=True)["viewer"], len(walks)), ([], 2))   # before the camera is used: now
            self.assertEqual((procs.scan_procs()["viewer"], len(walks)), ([], 2))
            procs.VIEWERS.t -= 2.1                             # 2 s later: looked at again
            procs.scan_procs()
            self.assertEqual(len(walks), 3)
            procs.VIEWERS.t += 3600                            # the clock of the machine stepped back one hour (GPS, chrony)
            procs.scan_procs(fresh=True)
            self.assertEqual(len(walks), 4)                    # a fresh look is one whatever the clock says
            procs.VIEWERS.t += 3600
            procs.scan_procs()
            self.assertEqual(len(walks), 5)                    # and what is kept does not last an hour

    def test_those_that_use_the_camera_look_now(self):
        import inspect
        from meteorlink.campaign import camera, checks, launch
        for mod in (camera, checks, launch):
            src = inspect.getsource(mod)
            self.assertIn("scan_procs(fresh=True)", src, mod.__name__)
            self.assertNotIn("scan_procs()", src, mod.__name__)


class ConsoleOfTheRunners(unittest.TestCase):
    """runner_console.log (nights started without systemd) is one file every start adds to: it is kept short."""

    def test_cut_to_its_last_half_from_a_whole_line(self):
        import tempfile
        from meteorlink.campaign import nightctl
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "runner_console.log")
            with open(p, "wb") as f:
                f.write(b"".join(b"line %06d\n" % i for i in range(1000)))
            nightctl.cut_console(p, 2000)
            with open(p, "rb") as f:
                b = f.read()
            self.assertLessEqual(len(b), 1000)
            self.assertTrue(b.startswith(b"line ") and b.endswith(b"line 000999\n"), b[:40])
            nightctl.cut_console(p, 2000)   # (under the limit: left as it is)
            self.assertEqual(os.path.getsize(p), len(b))
            nightctl.cut_console(os.path.join(d, "none"), 10)   # (no file: nothing, and no failure)
            self.assertEqual(os.listdir(d), ["runner_console.log"])


class FinalSummary(unittest.TestCase):
    """The final summary of a night, as Monitor and the log of the camera (Logs) show it: night.final_summary."""

    def test_summary(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(night.final_summary(d))   # (an empty folder)
            os.mkdir(os.path.join(d, layout.RECORDING))   # (the folder of a camera, as Campaign makes it)
            acq = layout.Paths(d).acquisition
            os.mkdir(acq)
            self.assertIsNone(night.final_summary(d))
            old, new = os.path.join(acq, "summary_20261219_200100.txt"), os.path.join(acq, "summary_20261219_210100.txt")
            for p, text, t in ((old, "\nOLD\n", 1000), (new, "\nACQUISITION SUMMARY\nFrames grabbed: 3\n", 2000)):
                with open(p, "w") as f:
                    f.write(text)
                os.utime(p, (t, t))
            self.assertEqual(night.final_summary(d), {"path": new, "text": "ACQUISITION SUMMARY\nFrames grabbed: 3"})   # the newest, without its empty lines
            self.assertEqual(night.final_summary(d, 1500)["path"], new)   # written after the launch began: its summary
            self.assertIsNone(night.final_summary(d, 2500))   # of a launch before: this one has none yet

    def test_log_of_the_camera(self):
        from meteorlink.campaign import logs
        with tempfile.TemporaryDirectory() as d:
            os.mkdir(os.path.join(d, layout.RECORDING))   # (the folder of a camera, as Campaign makes it)
            acq = layout.Paths(d).acquisition
            os.mkdir(acq)
            with open(os.path.join(acq, "acquisition.log"), "w") as f:
                f.write("[2026-12-19T20:00:00Z] (II) one line\n")
            with mock.patch.object(logs, "current_night", lambda *a: ({"out": d, "started": 1000}, {}, None)):
                r = logs.log_view("acq", 10)
                self.assertEqual((r["lines"], "summary" in r), (["[2026-12-19T20:00:00Z] (II) one line"], False))   # it runs: no summary
                with open(os.path.join(acq, "summary_20261219_210100.txt"), "w") as f:
                    f.write("\nACQUISITION SUMMARY\n")
                r = logs.log_view("acq", 10)
                self.assertEqual(r["summary"]["text"], "ACQUISITION SUMMARY")
                self.assertNotIn("summary", logs.log_view("console", 10))   # the log of the camera only
            with mock.patch.object(logs, "current_night", lambda *a: ({"out": d, "started": time.time() + 3600}, {}, None)):
                self.assertNotIn("summary", logs.log_view("acq", 10))   # a launch begun since: the summary is of the one before


if __name__ == "__main__":
    unittest.main()
