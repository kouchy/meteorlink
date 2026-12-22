#!/usr/bin/env python3
"""Tests of the small parts that read the machine: the state of the systemd units (campaign/units.py), the disk of a
night that is not mounted (campaign/nightrun.py), a last night deleted since (campaign/night.py) and the GPS receiver found by the installer (install/gps_detect.py,
on pseudo terminals). Nothing of the machine is used.

    python3 -B dev/test_units.py
"""

import importlib.util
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


if __name__ == "__main__":
    unittest.main()
