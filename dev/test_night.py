#!/usr/bin/env python3
"""Tests of tools/night.py migrate (meteorlink/recording/layout.py): a night of layout 1 moved into layout 2 then 3, and back. Plain
python3, no pytest:

    python3 dev/test_night.py

The night is a skeleton of the night of 2026-12-13 as recorded on the field machine (the listing of its folder): four
sessions, 154 FMDT runs of which three have no frame_logs.logz, clips, ground truth, the chrony and GPS files. The
segments are a few small files. Everything happens in a temporary folder.
"""

import contextlib
import datetime as dt
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from meteorlink.recording import layout    # noqa: E402

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
LAUNCHES = ("20261213_174951", "20261214_054903", "20261214_055046", "20261214_061011")
SESSIONS = ("20261213_174953.414614", "20261214_054905.607441", "20261214_055048.072261", "20261214_061013.405134")
SUMMARIES = ("20261214_054504.226933", "20261214_055035.145123", "20261214_060918.988054", "20261214_062912.962310")
PFS = "/home/observer/workspace/basleracq/acA1920-40um_meteor.pfs"
FIFO = "/run/user/1000/fmdt_meteor.fifo"
LOGS = "/home/observer/workspace/mission/output/13"


def write(path, text=""):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)


def make_night(parent, name="13"):
    """A layout 1 night as the field machine has it, with old modification times (not 'being written')."""
    n = os.path.join(parent, name)
    for i, (s, launch) in enumerate(zip(SESSIONS, LAUNCHES)):
        write(os.path.join(n, "session_%s.json" % s), json.dumps({
            "start_utc": "2026-12-%sT%s:%s:%sZ" % (s[6:8], s[9:11], s[11:13], s[13:15]), "camera_model": "acA1920-40um",
            "camera_serial": "40123456", "config": PFS, "width": "1920", "height": "1200", "pixel_format": "Mono12p",
            "compression": "zstd", "fmdt_fifo": FIFO, "fmdt_shift": 4}, indent=2) + "\n")
        write(os.path.join(n, "summary_%s.txt" % SUMMARIES[i]), "ACQUISITION SUMMARY\n")
        write(os.path.join(n, "chrony_start_%s.txt" % launch), "Leap status     : Normal\n")
        write(os.path.join(n, "chrony_end_%s.txt" % launch), "Leap status     : Normal\n")
        write(os.path.join(n, "gps_%s.json" % launch), '{"class":"TPV","mode":3}\n')
        for k in range(3):
            seg = "seg_%s_%s%02d.000000" % (s[:8], s[9:13], k)
            write(os.path.join(n, seg + ".binz"), "MLSEGZ\0" * 10)
            write(os.path.join(n, seg + ".csv"), "Local_UT,Hardware_BlockID,Status,Frame_Index,Camera_Timestamp\n")
    write(os.path.join(n, "acquisition.log"), "[2026-12-13T17:49:53Z] (II) FMDT connected on %s (session 1)\n" % FIFO)
    for f in ("camera_config.pfs", "camera_config_applied.pfs"):
        write(os.path.join(n, f), "# {05D8C294-F295-4dfb-9D01-096BD04049F4}\nWidth\t1920\n")
    write(os.path.join(n, "clock_sync.csv"), "host_ns,camera_ticks\n")
    write(os.path.join(n, "fmdt_index.csv"), "FMDT_Session,FMDT_Frame,Frame_Index,Hardware_BlockID,Local_UT,Camera_Timestamp,FMDT_Black\n")
    write(os.path.join(n, "gps.log"), "")
    write(os.path.join(n, "ground_truth.json"), '{"version": 1, "meteors": [{"segment": "seg_20261213_190000.000000.binz"}]}\n')
    write(os.path.join(n, "ground_truth.history.jsonl"), '{"t": "2026-12-15T10:00:00Z"}\n')
    runs = ["%s_run_%d" % (LAUNCHES[0], r) for r in (1, 2)] + ["%s_run_%d" % (LAUNCHES[1], r) for r in (1, 2)] + \
           ["%s_run_1" % LAUNCHES[2]] + ["%s_run_%d" % (LAUNCHES[3], r) for r in range(1, 150)]
    no_logz = {runs[1], runs[3], runs[-1]}
    for r in runs:
        d = os.path.join(n, "fmdt", r)
        for f in ("fmdt_params.txt", "stderr.log", "tracks.txt"):
            write(os.path.join(d, f), "x\n")
        write(os.path.join(d, "log_path.txt"), "%s/%s/log\n" % (LOGS, r))
        if r not in no_logz:
            write(os.path.join(d, "frame_logs.logz"), "LOGZ")
            write(os.path.join(d, "trajectories.json"), "[]\n")
    for k in range(5):
        write(os.path.join(n, "meteors", "%s_run1_meteor_%d_track_%04d.mp4" % (LAUNCHES[0], k, 100 + k)), "mp4")
    old = time.time() - 5 * 86400
    for d, dirs, files in os.walk(n):
        for f in files + dirs:
            os.utime(os.path.join(d, f), (old, old))
    return n, len(runs), no_logz


def snapshot(n):
    """{relative path: sha256 or 'dir'} of everything in the folder."""
    out = {}
    for d, dirs, files in os.walk(n):
        for x in dirs:
            out[os.path.relpath(os.path.join(d, x), n)] = "dir"
        for x in files:
            with open(os.path.join(d, x), "rb") as f:
                out[os.path.relpath(os.path.join(d, x), n)] = hashlib.sha256(f.read()).hexdigest()
    return out


def run(*argv):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = layout.main(list(argv))
    return rc, out.getvalue()


def test_dry_run(tmp):
    n, runs, no_logz = make_night(tmp)
    before = snapshot(n)
    rc, out = run("migrate", "--dry-run", "--tz", "Europe/Paris", n)
    assert rc == 0, out
    assert snapshot(n) == before and os.path.isdir(n)
    for want in ("folder: 13 -> 2026-12-13", "recording/", "<-    24", "acquisition/", "fmdt/live/", "<-   %d" % (runs + 1),
                 "fmdt/meteor_clips/", "rewritten acquisition/session_20261213_174953.414614.json: config: %r -> "
                 "'config/camera_config.pfs'; fmdt_fifo: %r -> ''" % (PFS, FIFO), "removed: %d log_path.txt" % runs,
                 "3 run(s) without frame_logs.logz", "dry run: nothing changed", "acquisition/acquisition.log: " + FIFO):
        assert want in out, (want, out)
    assert "session_" not in out.split("paths of a machine")[1], out    # the session files are clean once rewritten
    return "%d runs" % runs


def test_migrate_and_undo(tmp):
    n, runs, no_logz = make_night(tmp)
    before = snapshot(n)
    rc, out = run("migrate", "--tz", "Europe/Paris", n)
    assert rc == 1 and "which camera recorded it" in out and snapshot(n) == before, out
    rc, out = run("migrate", "--tz", "Europe/Paris", "--camera", "East", n)
    assert rc == 0, out
    night = os.path.join(tmp, "2026-12-13")
    assert not os.path.exists(n) and os.path.isdir(night), os.listdir(tmp)
    assert sorted(os.listdir(night)) == ["East", "layout3_migration.json", "night.json"], os.listdir(night)
    assert json.load(open(os.path.join(night, "night.json")))["layout"] == 3
    m = os.path.join(night, "East")
    assert layout.layout_of(night) == 3 and layout.cameras_of(night) == [m] and layout.label(m) == "2026-12-13/East"
    root = sorted(os.listdir(m))
    assert root == ["acquisition", "config", "fmdt", "ground_truth", "layout_migration.json", "recording", "time"], root
    assert len(os.listdir(os.path.join(m, "recording"))) == 24
    assert sorted(os.listdir(os.path.join(m, "fmdt"))) == ["live", "meteor_clips"]
    live = os.listdir(os.path.join(m, "fmdt", "live"))
    assert len(live) == runs + 1 and "fmdt_index.csv" in live
    assert not any(os.path.exists(os.path.join(m, "fmdt", "live", r, "log_path.txt")) for r in live)
    assert len(os.listdir(os.path.join(m, "fmdt", "meteor_clips"))) == 5
    assert sorted(os.listdir(os.path.join(m, "time"))) == sorted(
        ["clock_sync.csv", "gps.log"] + ["%s_%s.%s" % (k, l, e) for l in LAUNCHES
                                         for k, e in (("chrony_start", "txt"), ("chrony_end", "txt"), ("gps", "json"))])
    assert sorted(os.listdir(os.path.join(m, "config"))) == ["camera_config.pfs", "camera_config_applied.pfs"]
    s = json.load(open(os.path.join(m, "acquisition", "session_%s.json" % SESSIONS[0])))
    assert s["config"] == "config/camera_config.pfs" and s["fmdt_fifo"] == "" and s["fmdt_shift"] == 4, s
    j = json.load(open(os.path.join(m, "layout_migration.json")))
    assert j["state"] == "done" and j["folder_before"] == "13" and j["folder_after"] == "2026-12-13"
    assert layout.layout_of(m) == 2
    assert layout.first_start(night) == layout.first_start(m) is not None
    # once more: nothing to do
    rc, out = run("migrate", night)
    assert rc == 0 and "nothing to do" in out, out
    # undo: layout 2, then layout 1: the night of the field machine again, byte for byte
    rc, out = run("migrate", "--undo", night)
    assert rc == 0 and layout.layout_of(night) == 2 and "night.json" not in os.listdir(night), out
    rc, out = run("migrate", "--undo", night)
    assert rc == 0, out
    assert not os.path.exists(night) and snapshot(n) == before
    return "undo: byte-identical"


def test_interrupted(tmp):
    """A power cut in the middle of the moves: the journal is on the disk, run again finishes, --undo goes back."""
    n, _runs, _ = make_night(tmp)
    before = snapshot(n)
    real, calls = os.rename, [0]

    def flaky(a, b):
        calls[0] += 1
        if calls[0] == 40:
            raise OSError(5, "Input/output error (simulated)")
        real(a, b)
    os.rename = flaky
    try:
        rc, out = run("migrate", "--tz", "UTC", "--camera", "East", n)
    finally:
        os.rename = real
    assert rc == 1 and "simulated" in out and "run again to finish, or --undo" in out, out
    j = json.load(open(os.path.join(n, "layout_migration.json")))
    assert j["state"] == "started"
    with tempfile.TemporaryDirectory(dir=tmp) as other:     # the same interruption, then undone
        n2 = os.path.join(other, "13")
        subprocess.run(["cp", "-Rp", n, n2], check=True)
        rc, out = run("migrate", "--undo", n2)
        assert rc == 0 and snapshot(n2) == before, out
    rc, out = run("migrate", "--camera", "East", n)
    assert rc == 0 and "interrupted" in out, out
    night = os.path.join(tmp, "2026-12-13")
    m = os.path.join(night, "East")
    assert layout.layout_of(m) == 2 and not [x for x in os.listdir(m) if x.startswith(("seg_", "session_"))]
    rc, out = run("migrate", "--undo", night)
    assert rc == 0, out
    rc, out = run("migrate", "--undo", night)
    assert rc == 0 and snapshot(n) == before, out


def test_refused(tmp):
    n, _runs, _ = make_night(tmp)
    before = snapshot(n)
    # the name is taken
    os.mkdir(os.path.join(tmp, "2026-12-13"))
    rc, out = run("migrate", "--tz", "UTC", "--camera", "East", n)
    assert rc == 1 and "2026-12-13 already exists" in out and snapshot(n) == before, out
    os.rmdir(os.path.join(tmp, "2026-12-13"))
    # a file written a moment ago: the night may still be recorded
    write(os.path.join(n, "acquisition.log"), "new line\n")
    rc, out = run("migrate", "--camera", "East", n)
    assert rc == 1 and "still being written" in out and not os.path.exists(os.path.join(n, "recording")), out
    # a name of layout 2 already used by a file
    old = time.time() - 86400
    os.utime(os.path.join(n, "acquisition.log"), (old, old))
    write(os.path.join(n, "recording"), "")
    os.utime(os.path.join(n, "recording"), (old, old))
    rc, out = run("migrate", "--camera", "East", n)
    assert rc == 1 and "recording exists and is not a folder" in out, out
    os.remove(os.path.join(n, "recording"))
    # held by a process (a fake /proc)
    proc = os.path.join(tmp, "proc")
    os.makedirs(os.path.join(proc, "4242", "fd"))
    write(os.path.join(proc, "4242", "comm"), "fmdt-detect\n")
    os.symlink(os.path.join(os.path.realpath(n), "acquisition.log"), os.path.join(proc, "4242", "fd", "3"))
    layout.PROC, saved = proc, layout.PROC
    try:
        rc, out = run("migrate", "--camera", "East", n)
    finally:
        layout.PROC = saved
    assert rc == 1 and "in use by fmdt-detect (pid 4242)" in out, out
    assert not os.path.exists(os.path.join(n, "layout_migration.json"))
    # not a night; nothing to undo
    os.mkdir(os.path.join(tmp, "empty"))
    rc, out = run("migrate", os.path.join(tmp, "empty"))
    assert rc == 1 and "not a night in layout 1" in out, out
    rc, out = run("migrate", "--undo", n)
    assert rc == 1 and "nothing to undo" in out, out


def test_names(tmp):
    """The date of the evening, local time of the site; before 08:00 the night is still the one of the day before."""
    utc = dt.timezone.utc
    for start, tz, want in (((2026, 12, 13, 17, 49), "Europe/Paris", "2026-12-13"),
                            ((2026, 12, 14, 5, 49), "Europe/Paris", "2026-12-13"),     # 06:49 local
                            ((2026, 12, 14, 7, 30), "Europe/Paris", "2026-12-14"),     # 08:30 local: a new day
                            ((2026, 12, 14, 0, 30), "America/Santiago", "2026-12-13"),  # 21:30 local, the 13th
                            ((2026, 12, 13, 12, 0), "Australia/Sydney", "2026-12-13")):  # 23:00 local
        got = layout.night_name(dt.datetime(*start, tzinfo=utc), layout.zone(tz))
        assert got == want, (start, tz, got, want)
    n, _runs, _ = make_night(tmp, "12_zstd")
    rc, out = run("migrate", "--dry-run", "--name", "2026-12-12", n)
    assert rc == 0 and "folder: 12_zstd -> 2026-12-12" in out, out
    rc, out = run("migrate", "--dry-run", "--keep-name", n)
    assert rc == 0 and "folder: 12_zstd -> 12_zstd (unchanged)" in out, out
    rc, out = run("migrate", "--dry-run", "--tz", "Mars/Olympus", n)
    assert rc == 1 and "unknown time zone" in out, out


def test_left_alone(tmp):
    """What is not part of layout 1 stays where it is, and is said."""
    n, _runs, _ = make_night(tmp)
    write(os.path.join(n, "notes.txt"), "seeing poor after 2h\n")
    write(os.path.join(n, "fmdt", "offline_x", "tracks.txt"), "")
    old = time.time() - 86400
    for p in (os.path.join(n, "notes.txt"), os.path.join(n, "fmdt", "offline_x", "tracks.txt"),
              os.path.join(n, "fmdt", "offline_x")):
        os.utime(p, (old, old))
    rc, out = run("migrate", "--keep-name", "--camera", "East", n)
    assert rc == 0 and "left where it is (not part of layout 2): fmdt/offline_x, notes.txt" in out, out
    c = os.path.join(n, "East")   # in the folder of the camera, as the rest
    assert os.path.isfile(os.path.join(c, "notes.txt")) and os.path.isdir(os.path.join(c, "fmdt", "offline_x"))


def test_paths(tmp):
    """layout.Paths, what every reader asks: the same files found in the night before (flat) and after migration."""
    n, runs, _ = make_night(tmp)

    def seen(p):
        import glob
        return (p.layout, len(p.sessions()), len(p.run_dirs()), len(p.clip_files()), os.path.isfile(p.gt_file),
                os.path.isfile(p.fmdt_index), len(glob.glob(os.path.join(p.recording, "seg_*.binz"))),
                os.path.isfile(os.path.join(p.acquisition, "acquisition.log")),
                len(glob.glob(os.path.join(p.time, "chrony_*.txt"))), os.path.isfile(os.path.join(p.config, "camera_config.pfs")))
    before = seen(layout.Paths(n))
    rc, out = run("migrate", "--keep-name", "--camera", "East", n)
    assert rc == 0, out
    after = seen(layout.Paths(os.path.join(n, "East")))
    assert before == (1, 4, runs, 5, True, True, 12, True, 8, True), before
    assert after == (2,) + before[1:], after
    c = os.path.join(n, "East")
    assert layout.acquisition_of(os.path.join(c, "recording", "seg_x.binz")) == os.path.join(c, "acquisition")
    assert layout.recordings_of(n) == [c] and layout.recordings_of(c) == [c]
    assert layout.Paths(os.path.join(tmp, "new"), layout.LAYOUT).recording == os.path.join(tmp, "new", "recording")


def test_layout3(tmp):
    """A night of layout 2 written by Campaign (its config/camera.json names the camera) to layout 3, refusals, undo."""
    n, _runs, _ = make_night(tmp)
    rc, out = run("migrate", "--tz", "UTC", "--keep-name", "--camera", "East", n)   # to layout 3, then back to 2
    assert rc == 0, out
    rc, out = run("migrate", "--undo", n)
    assert rc == 0 and layout.layout_of(n) == 2, out
    write(os.path.join(n, "config", "camera.json"), json.dumps({"name": "Roof cam", "driver": "basler"}))
    rc, out = run("migrate", "--dry-run", n)
    assert rc == 0 and "into Roof cam/" in out and layout.layout_of(n) == 2, out
    for bad, why in (("x/y", "a name of 1 to 40"), ("recording", "a name of the layout"), ("East.", "no dot")):
        rc, out = run("migrate", "--camera", bad, n)
        assert rc == 1 and why in out and layout.layout_of(n) == 2, (bad, out)
    old = time.time() - 86400
    os.utime(os.path.join(n, "config", "camera.json"), (old, old))
    rc, out = run("migrate", n)
    assert rc == 0 and layout.cameras_of(n) == [os.path.join(n, "Roof cam")], out
    # a second camera recorded the same night: --undo refuses (the night is not the one of one camera any more)
    os.makedirs(os.path.join(n, "West", "recording"))
    assert len(layout.cameras_of(n)) == 2
    rc, out = run("migrate", "--undo", n)
    assert rc == 1 and "more than its camera Roof cam" in out, out
    os.rmdir(os.path.join(n, "West", "recording"))
    os.rmdir(os.path.join(n, "West"))
    # labels made in Replay since the migration: --undo refuses before moving anything
    os.makedirs(os.path.join(n, "Roof cam", "new_labels"))
    rc, out = run("migrate", "--undo", n)
    assert rc == 1 and "new_labels" in out and layout.layout_of(n) == 3 and \
        os.path.isdir(os.path.join(n, "Roof cam", "recording")), out
    os.rmdir(os.path.join(n, "Roof cam", "new_labels"))
    rc, out = run("migrate", "--undo", n)
    assert rc == 0 and layout.layout_of(n) == 2, out
    assert not layout.is_night3(tmp), "the folder of the nights is not a night"
    # a night made by Campaign: night.json and the folders of its cameras; another folder is not a night of layout 3
    new = os.path.join(tmp, "2026-12-20")
    layout.write_manifest(new)
    os.makedirs(os.path.join(new, "East", "recording"))
    assert layout.layout_of(new) == 3 and layout.label(os.path.join(new, "East")) == "2026-12-20/East"
    assert not layout.is_night3(os.path.join(new, "East")) and layout.label(n) == os.path.basename(n)
    assert layout.layout_of(tmp) is None or layout.layout_of(tmp) != 3
    # the name of the campaign in night.json: written with the night, added to a night that has none, the last one
    # given stays, no name changes nothing, the other keys are kept
    assert "campaign" not in layout.manifest(new)
    layout.write_manifest(new, "  Geminids   2026 ")
    assert layout.manifest(new) == {"layout": 3, "night": "2026-12-20", "about": layout.manifest(new)["about"],
                                    "campaign": "Geminids 2026"}, layout.manifest(new)
    stamp = os.stat(os.path.join(new, "night.json")).st_mtime_ns
    layout.write_manifest(new); layout.write_manifest(new, ""); layout.write_manifest(new, "Geminids 2026")
    assert os.stat(os.path.join(new, "night.json")).st_mtime_ns == stamp, "written again for nothing"
    layout.write_manifest(new, "Géminides 2026")
    assert layout.manifest(new)["campaign"] == "Géminides 2026" and layout.manifest(new)["layout"] == 3
    assert [f for f in os.listdir(new) if f.endswith(".tmp")] == []
    fresh = os.path.join(tmp, "2026-12-21")
    layout.write_manifest(fresh, "Tests")
    assert layout.manifest(fresh)["campaign"] == "Tests" and layout.is_night3(fresh)
    with open(os.path.join(fresh, "night.json"), "w") as f:   # a file that cannot be read is left as it is
        f.write("{")
    layout.write_manifest(fresh, "Other")
    assert open(os.path.join(fresh, "night.json")).read() == "{" and layout.manifest(fresh) == {}
    assert layout.campaign_name(None) == (None, "") and layout.campaign_name(" \t ") == (None, "")
    assert layout.campaign_name("a" * 80) == ("a" * 80, "")
    for bad in ("a" * 81, 3, ["x"], "bell\x07"):
        assert layout.campaign_name(bad)[0] is None and layout.campaign_name(bad)[1], bad
    assert layout.camera_name_error("Night.JSON") and not layout.camera_name_error("Geminids east")


def test_cli(tmp):
    """tools/night.py as it is run on the field machine."""
    n, _runs, _ = make_night(tmp)
    r = subprocess.run([sys.executable, os.path.join(ROOT, "tools/night.py"), "migrate", "-n", "--tz", "UTC", n],
                       capture_output=True, text=True)
    assert r.returncode == 0 and "folder: 13 -> 2026-12-13" in r.stdout, r.stdout + r.stderr


def main():
    tests = [test_dry_run, test_migrate_and_undo, test_interrupted, test_refused, test_names, test_left_alone, test_paths,
             test_layout3, test_cli]
    print("python %s" % sys.version.split()[0])
    failed = 0
    for t in tests:
        with tempfile.TemporaryDirectory(prefix="night_test_") as tmp:
            try:
                note = t(tmp)
                print("%-5s %-24s %s" % ("ok", t.__name__, note if isinstance(note, str) else ""))
            except Exception:
                import traceback
                failed += 1
                print("FAIL  %s" % t.__name__)
                traceback.print_exc()
    print("%d tests, %d failed" % (len(tests), failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
