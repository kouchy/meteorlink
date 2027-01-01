#!/usr/bin/env python3
"""Tests of the endurance bench (dev/soak.py): its verdict on series made by hand, its table read back, and two real
nights of a few seconds through the real server.   python3 -B dev/test_soak.py"""

import io
import os
import re
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.dont_write_bytecode = True
import soak  # noqa: E402

CHECKS = [0, 0]


def check(what, ok, detail=""):
    CHECKS[0] += 1
    CHECKS[1] += not ok
    if not ok or "-v" in sys.argv:
        print("  %s  %s%s" % ("ok  " if ok else "FAIL", what, (" -- " + str(detail)[:900]) if not ok and detail != "" else ""))


def wave(n, level, amp):
    return [level + amp * ((i * 7) % 5 - 2) / 2.0 for i in range(n)]


def verdicts():
    check("slope of a line", abs(soak.slope([3 + 2 * i for i in range(30)]) - 2) < 1e-9)
    check("slope of one value: none", soak.slope([4]) is None and soak.slope([]) is None)
    check("slope: the holes are left out", abs(soak.slope([0, None, 2, 3, None, 5]) - 1) < 1e-9)
    check("slope of a long series: sampled, still right", abs(soak.slope([0.5 * i for i in range(3000)]) - 0.5) < 1e-3)
    check("slope: one outlier does not move it", abs(soak.slope([10.0] * 20 + [500.0] + [10.0] * 20)) < 1e-9)
    check("warm-up: a fifth of the nights, 3 at least, never all of them",
          (soak.warmup(200), soak.warmup(20), soak.warmup(10), soak.warmup(4), soak.warmup(2)) == (40, 4, 3, 1, 0),
          [soak.warmup(n) for n in (200, 20, 10, 4, 2)])
    g, s, total = soak.verdict(wave(100, 60.0, 1.0), noise=8.0)
    check("a level with noise: bounded", not g, (s, total))
    g, s, total = soak.verdict([60 + 0.5 * i for i in range(100)], noise=8.0)
    check("a memory that takes 0.5 MB per night: grows", g and abs(s - 0.5) < 1e-6, (s, total))
    g, s, total = soak.verdict([300 * (i + 1) for i in range(40)], noise=3.0)
    check("files left by each night: grows", g and abs(s - 300) < 1e-6, (s, total))
    g, s, total = soak.verdict([90.0, 80.0, 70.0] + wave(60, 60.0, 0.5), noise=8.0)
    check("a memory that settles during the first nights: bounded", not g, (s, total))
    g, s, total = soak.verdict([20.0] * 10 + [21.0] * 50, noise=3.0)
    check("a small step that came once: bounded", not g, (s, total))
    g, s, total = soak.verdict([5 + 0.02 * i for i in range(100)], noise=15.0)
    check("an answer time that takes 2 ms over the run: within the noise", not g, (s, total))
    g, s, total = soak.verdict([5 + 0.4 * i for i in range(100)], noise=15.0)
    check("an answer time that takes 0.4 ms per night: grows", g, (s, total))
    g, s, total = soak.verdict([1000 - 3 * i for i in range(50)], noise=1.0)
    check("a quantity that goes down: bounded", not g, (s, total))
    g, s, total = soak.verdict([1.0, 2.0, 3.0], noise=0.1)
    check("three nights: too few to say that it grows", not g, (s, total))
    g, s, total = soak.verdict([60 + 0.02 * i for i in range(200)], noise=3.0)
    check("a memory of 60 MB that takes 0.02 MB per night, 200 nights: grows (no rule relative to its level)", g, (s, total))
    g, s, total = soak.verdict([500 + (i // 5) for i in range(200)], noise=2.0)
    check("a folder of 500 files that takes one file every 5 nights: grows", g, (s, total))
    g, s, total = soak.verdict([6 + (i // 50) for i in range(200)], noise=2.0)
    check("one open file more every 50 nights, 200 nights: grows", g, (s, total))
    g, s, total = soak.verdict(wave(155, 60.0, 0.5) + [60 + 2.0 * i for i in range(45)], noise=3.0)
    check("a leak that starts at night 155 of 200: grows (the last third is judged alone)", g and s > 1, (s, total))
    g, s, total = soak.verdict(wave(140, 60.0, 0.5) + [75.0] + wave(59, 60.0, 0.5), noise=3.0)
    check("one high value late in the run: bounded", not g, (s, total))
    holes = [None if i % 2 else 10 + 0.1 * i for i in range(100)]
    g, s, total = soak.verdict(holes, noise=3.0)
    check("every other night without a measure: the slope is still per night", g and abs(s - 0.1) < 1e-6, (s, total))
    g, s, total = soak.verdict([None] * 30, noise=1.0)
    check("a quantity this system does not tell: bounded, no slope", not g and s is None)
    rows = [{"night": "n%d" % i, "status": "finished", "srv_rss_mb": 60.0, "share_files": 300.0 * (i + 1), "nights_files": 30.0 * (i + 1)}
            for i in range(30)]
    out = io.StringIO()
    bad = soak.report(rows, out)
    text = out.getvalue()
    check("the report: what grows and should not is named, what grows by design is not blamed",
          bad == ["share_files"] and "grows by design" in text and "GROWS" in text and text.count("GROWS") == 1, (bad, text))
    check("the report: a column never measured is left out", "threads of the server" not in text, text)
    check("the report: the growth over a year, and how slow a leak this run cannot see", "per 365" in text and "+1.095e+05" in text
          and "noise / 23 per night" in text, text)
    check("nothing went wrong: nothing said", soak.troubles([dict(r, status_ms=4.0, errors=0, unpacked_runs=0) for r in rows]) == [])
    wrong = soak.troubles([{"night": "a", "status": "finished", "status_ms": 4.0, "errors": 3.0, "unpacked_runs": 1.0},
                           {"night": "b", "status": "failed: x", "status_ms": 4.0}, {"night": "c", "status": "finished", "status_ms": None}])
    check("what went wrong is said: a night not finished, requests that failed, a run unpacked, answer times missing",
          len(wrong) == 4 and "b (failed: x)" in wrong[0] and wrong[1].startswith("3 request") and wrong[2].startswith("1 run")
          and wrong[3].startswith("1 night"), wrong)


def table(tmp):
    rows = [{"night": "2031-01-01", "t": 12.5, "status": "finished", "srv_rss_mb": 60.5, "srv_fds": 6, "errors": 0},
            {"night": "2031-01-02", "t": 30.0, "status": "failed: a, b\nc", "srv_rss_mb": None, "srv_fds": 7}]
    path = os.path.join(tmp, "t.csv")
    soak.write_csv(path, rows)
    back = soak.read_csv(path)
    check("the table read back: numbers, holes, a status with a comma and a line break kept on its row",
          len(back) == 2 and back[0]["srv_rss_mb"] == 60.5 and back[0]["srv_fds"] == 6.0 and back[1]["srv_rss_mb"] is None
          and back[1]["status"] == "failed: a; b c" and back[0]["night"] == "2031-01-01", back)
    check("the table: no temporary file left", os.listdir(tmp) == ["t.csv"], os.listdir(tmp))
    rows = [(10, 100, "python3 campaign.py serve --base %s/nights" % tmp), (11, 50, "python3 nightrun.py --state-dir /elsewhere"),
            (os.getpid(), 9, "python3 dev/test_soak.py %s" % tmp), (12, 7, "python3 dev/soak.py --dir %s" % tmp)]
    check("the processes of the bench: those that name its folder, not this program, not another bench",
          [r[0] for r in soak.of_bench(rows, tmp)] == [10], soak.of_bench(rows, tmp))
    check("the size of the frames: WxH within bounds", soak.size_of("160x120") == (160, 120))
    try:
        soak.size_of("8x8")
        check("a size too small is refused", False)
    except Exception:
        check("a size too small is refused", True)
    good = [{"night": "n%d" % i, "status": "finished", "srv_rss_mb": 60.0, "status_ms": 5.0, "errors": 0} for i in range(30)]
    leak = [dict(r, srv_rss_mb=60.0 + i) for i, r in enumerate(good)]
    codes = []
    for rows2 in (good, leak, [dict(r, errors=1) for r in good], good[:-1] + [dict(good[-1], status="failed: x")]):
        soak.write_csv(path, rows2)
        saved, sys.stdout = sys.stdout, io.StringIO()
        try:
            codes.append((soak.main(["--report", path]), soak.main(["--report", path, "--strict"])))
        finally:
            sys.stdout = saved
    check("the exit code: 0; a leak or a request that failed, 1 with --strict only; a night that did not finish, 2 always",
          codes == [(0, 0), (0, 1), (0, 1), (2, 2)], codes)
    import inspect
    check("the server of the bench does not watch the network", '"--no-net-watch"' in inspect.getsource(soak.Bench.start_server))
    check("the programs of the bench: none that starts, mounts or sets something of the machine",
          not set(soak.PROGRAMS) & {"systemctl", "pkexec", "sudo", "udisksctl", "mount", "umount", "nmcli", "bluetoothctl", "reboot"},
          soak.PROGRAMS)


def nights(tmp):
    work = os.path.join(tmp, "bench")
    csv = os.path.join(tmp, "out.csv")
    # The server answers a start once the runner says that the night runs, which it does when the driver has lived
    # DRIVER_UP_S seconds; only then is the reader of the page told of the night. A night shorter than that is over
    # when the reader hears of it, and it reads the timeline and the frame by luck or not at all: 6 s more, of which
    # the start of the runner and the end time cut to a whole second take up to 3.
    src = open(os.path.join(os.path.dirname(HERE), "meteorlink", "campaign", "nightrun.py")).read()
    up = re.search(r"^DRIVER_UP_S = (\d+)\s*(?:#|$)", src, re.M)   # (a whole number of seconds, or the check below fails)
    check("how long the runner waits before it says that a night runs is found in its source", up is not None)
    if up is None:
        return
    night_s = int(up.group(1)) + 6 - 2   # (the bench adds 2 s to what it is asked)
    rc = soak.main(["--nights", "2", "--night-s", str(night_s), "--dir", work, "--csv", csv, "--settle-s", "0.5"])
    rows = soak.read_csv(csv) if os.path.exists(csv) else []
    log = open(os.path.join(work, "campaign.log"), errors="replace").read() if os.path.exists(os.path.join(work, "campaign.log")) else ""
    check("two nights through the real server: both finished", rc == 0 and [r.get("status") for r in rows] == ["finished"] * 2,
          (rc, [r.get("status") for r in rows], log[-600:]))
    if len(rows) != 2:
        return
    r = rows[1]
    check("each night in a folder of its own, named after a date", [x["night"] for x in rows] == ["2031-01-01", "2031-01-02"]
          # (a server stopped while it measured the disk leaves its file there, removed by the next measure: diskspeed.py)
          and sorted(n for n in os.listdir(os.path.join(work, "nights")) if not n.startswith(".meteorlink-speed-")) == ["2031-01-01", "2031-01-02"], os.listdir(os.path.join(work, "nights")))
    check("the server is measured: memory, and its open files", r["srv_rss_mb"] > 5 and (r["srv_fds"] or 0) >= 3, r)
    check("after a night only the server is left", r["procs"] == 1, r)
    check("the logs of FMDT were packed before the measure", r["unpacked_runs"] == 0, r)
    check("the per-frame logs of FMDT are packed then removed: none is left; the folder of the nights is counted",
          r["share_files"] <= 3 and r["nights_files"] > rows[0]["nights_files"] > 5, r)
    check("the page was played: the status, the list of the nights, the timeline and the newest frame of the night running",
          all(r.get(k) is not None for k in ("status_ms", "sources_ms", "storage_ms", "info_ms", "frame_ms")) and r["errors"] == 0, r)
    check("the server wrote no Traceback", "Traceback" not in log, log[-900:])
    left = soak.of_bench(soak.ps_rows(), os.path.realpath(work))
    check("at the end nothing of the bench runs", left == [], left)
    check("a folder that was given is kept", os.path.isdir(work))


def keeper_night(tmp):
    """A night of the bench with a keeper (a trial key), the stand-in for FMDT writing the logs the keeper decides
    from: judged by soak.keeper_check, which reads what the night left and none of the code of the keeper."""
    work, csv = os.path.join(tmp, "bench"), os.path.join(tmp, "out.csv")
    rc = soak.main(["--nights", "1", "--night-s", "50", "--keeper", "--meteor-every-s", "23", "--dir", work, "--csv", csv, "--settle-s", "0.5"])
    rows = soak.read_csv(csv) if os.path.exists(csv) else []
    r = rows[0] if rows else {}
    check("a night with a keeper, through the real server: finished, and after it only the server is left",
          rc == 0 and r.get("status") == "finished" and r.get("procs") == 1, (rc, r))
    check("the meteors of the camera of the bench (one every 23 s, the first after 11 s) are each in an event with its margin, written while the night ran; "
          "the keeper would remove segments, and none while a frame to keep of it was in no event",
          r.get("keeper") == "ok" and r.get("meteors") == 2 and r.get("events") == 2 and (r.get("live_events") or 0) >= 1
          and (r.get("would_remove") or 0) >= 2, r)
    # the same night asked as Start asks for the meteors only: the same judge, and segments really went (a night shorter
    # than its buffer: all at its end, which it reached, by the last turn of its keeper)
    work2, csv2 = os.path.join(tmp, "bench-rm"), os.path.join(tmp, "out-rm.csv")
    rc = soak.main(["--nights", "1", "--night-s", "50", "--keeper", "--keeper-removes", "--meteor-every-s", "23", "--dir", work2, "--csv", csv2, "--settle-s", "0.5"])
    rows = soak.read_csv(csv2) if os.path.exists(csv2) else []
    r2 = rows[0] if rows else {}
    check("a night that keeps only its meteors, through the real server: finished, its meteors each in an event, and segments went once it reached its end, "
          "each said by the keeper and in the register; none went while a frame to keep of it was in no event",
          rc == 0 and r2.get("status") == "finished" and r2.get("keeper") == "ok" and r2.get("meteors") == 2 and r2.get("events") == 2
          and (r2.get("removed") or 0) >= 1 and not r.get("removed"), (rc, r2, r.get("removed")))
    night = os.path.join(work, "nights", "2031-01-01")
    out = os.path.join(night, sorted(x for x in os.listdir(night) if os.path.isdir(os.path.join(night, x)))[0]) if os.path.isdir(night) else ""
    if not os.path.isdir(os.path.join(out, "events")):
        check("the folder of the night is found", False, out)
        return
    wide = soak.keeper_check(out, 3.0, 25)
    check("the judge has teeth: asked for a margin the keeper did not keep, it tells the frames that are in no event",
          "in no event" in wide["keeper"] and "not yet in an event" in wide["keeper"], wide)
    segs = sorted(os.listdir(os.path.join(out, "recording")))
    check("nothing was removed: every segment of the night is there", len([n for n in segs if n.endswith(".csv")]) >= 4, segs)
    check("soak.csv says nothing of a keeper for a bench without one, and the report tells a keeper that failed",
          soak.troubles([dict(r, keeper="it never ended")])[-1].startswith("the keeper of 1 night(s)") and not soak.troubles([dict(r, keeper="")]), soak.troubles([r]))


def main():
    verdicts()
    with tempfile.TemporaryDirectory(prefix="mlsoakt.") as tmp:
        table(tmp)
    with tempfile.TemporaryDirectory(prefix="mlsoakn.") as tmp:
        nights(tmp)
    with tempfile.TemporaryDirectory(prefix="mlsoakk.") as tmp:
        keeper_night(tmp)
    print("%d checks, %d failed" % (CHECKS[0], CHECKS[1]))
    return 1 if CHECKS[1] else 0


if __name__ == "__main__":
    sys.exit(main())
