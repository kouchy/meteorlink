#!/usr/bin/env python3
"""Tests of the small parts that read the machine: the state of the systemd units (campaign/units.py), the disk of a
night that is not mounted (campaign/nightrun.py), a last night deleted since (campaign/night.py) and the GPS receiver found by the installer (install/gps_detect.py,
on pseudo terminals). Nothing of the machine is used.

    python3 -B dev/test_units.py
"""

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


class Units(unittest.TestCase):
    def test_read(self):
        with mock.patch.object(units, "run", side_effect=[(0, SHOW), (0, "")]), \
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
        stop = threading.Event()

        def talk():
            while not stop.wait(0.05):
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
        import contextlib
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


if __name__ == "__main__":
    unittest.main()
