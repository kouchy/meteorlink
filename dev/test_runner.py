#!/usr/bin/env python3
"""Tests of the runner of the requests of computation of MeteorLink Catalog (meteorlink/catalog/runner.py), with the
stand-in for FMDT (dev/fake_fmdt.py). Plain python3, no pytest; everything in a temporary folder:

    python3 dev/test_runner.py

A session of 12 frames (Mono12p, 64 x 48): a dark sky, and a bright point that moves from frame 3 to frame 8. Its
fmdt_index.csv says the black level the acquisition used; frames 0 and 1 were not sent to FMDT during the night.
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, HERE)
from meteorlink.catalog import admin    # noqa: E402
from meteorlink.catalog import index    # noqa: E402
from meteorlink.catalog import runner   # noqa: E402
from meteorlink.review import replay    # noqa: E402
from meteorlink.review import segz      # noqa: E402
import test_segz                        # noqa: E402

W, H, N = 64, 48, 12
FAKE = os.path.join(HERE, "fake_fmdt.py")
FAILS, COUNT = [], [0]


def check(what, ok, detail=""):
    COUNT[0] += 1
    if not ok:
        FAILS.append(what)
        print("FAIL", what, detail)


def tree_sum(root):
    h = hashlib.sha256()
    for d, dirs, files in sorted(os.walk(root)):
        dirs.sort()
        for n in sorted(files):
            p = os.path.join(d, n)
            h.update(p.encode() + b"\0")
            with open(p, "rb") as f:
                h.update(f.read())
    return h.hexdigest()


def frames():
    out = []
    for k in range(N):
        px = [100 + (i * 7 + k) % 5 for i in range(W * H)]   # dark sky, a little noise (12 bits)
        if 3 <= k <= 8:
            x, y = 10 + 3 * (k - 3), 20 + (k - 3)
            px[y * W + x] = 4000
        out.append(segz.pack_mono12p(px))
    return out


def make(tmp):
    data, cat = os.path.join(tmp, "data"), os.path.join(tmp, "catalog")
    night = os.path.join(data, "ds", "n1")
    os.makedirs(night)
    test_segz.session_json(night, "session_20261213_200000.000000.json", "Mono12p", W * H * 3 // 2)
    name = "seg_20261213_200000.250000"
    with open(os.path.join(night, name + ".bin"), "wb") as f:
        f.write(b"".join(frames()))
    test_segz.seg_csv(night, name, 20 * 3600 + 0.25, N, 500)
    with open(os.path.join(night, "fmdt_index.csv"), "w") as f:
        f.write("FMDT_Session,FMDT_Frame,Frame_Index,Hardware_BlockID,Local_UT,Camera_Timestamp\n")   # an old process: no level
        f.write("0,0,1,1,20261213_195000.000000,0\n")
        f.write("FMDT_Session,FMDT_Frame,Frame_Index,Hardware_BlockID,Local_UT,Camera_Timestamp,FMDT_Black\n")
        for k in range(2, N):
            t = 20 * 3600 + 0.25 + k / 25.0
            f.write("0,%d,%d,%d,20261213_%02d%02d%02d.%06d,%d,%d\n" % (k - 2, 500 + k, 500 + k, t // 3600, t % 3600 // 60, int(t % 60),
                                                                     round(t % 1 * 1e6) % 1000000, k * 40000, 96 if k < 6 else 99))
    for d in ("datasets", "events", "campaigns"):
        os.makedirs(os.path.join(cat, d))
    with open(os.path.join(cat, "catalog.toml"), "w") as f:
        f.write('title = "Runner test"\ndata_root = "../data"\n')
    with open(os.path.join(cat, "datasets", "ds.toml"), "w") as f:
        f.write('title = "A camera"\nformat = "meteorlink-segments"\npath = "ds"\n[[sessions]]\nid = "n1"\npath = "n1"\n')
    index.write(index.build(cat))
    return data, cat, night


def test_levels(night):
    lv = runner.black_levels(night)
    check("black levels: only the lines that carry one, by time", len(lv[0]) == N - 2 and lv[1][0] == 96 and lv[1][-1] == 99, lv[1])
    t0 = 20 * 3600 + 0.25 + replay.ts("20261213", "000000")
    check("black level of a frame before the first one sent: the first one", runner.black_at(lv, t0) == (96, "first"))
    check("black level of a frame sent: its own (to the microsecond of the csv)", runner.black_at(lv, t0 + 6 / 25.0) == (99, "exact") and runner.black_at(lv, t0 + 5 / 25.0) == (96, "exact"))
    check("black level of a frame FMDT did not get: the one before", runner.black_at(lv, t0 + 6.5 / 25.0) == (99, "before"))
    check("no index: no level", runner.black_levels(os.path.dirname(night)) == ([], []))
    f = frames()[4]
    b8, used = runner.gray8(f, W, H, "Mono12p", 96)
    check("8 bits as the acquisition, its table when no shift is written: (value - black) >> 4, within 0..255", used == 96 and len(b8) == W * H and b8[21 * W + 13] == (4000 - 96) >> 4
          and max(b8[:21 * W]) == (104 - 96) >> 4, (b8[21 * W + 13], max(b8[:21 * W])))
    b8, used = runner.gray8(f, W, H, "Mono12p", 96, 2)
    check("8 bits with the shift of run_night.sh (2): clipped at 255", b8[21 * W + 13] == 255 and max(b8[:21 * W]) == (104 - 96) >> 2)
    from meteorlink.review.frames import frame_to_hi_lo
    hi, lo = frame_to_hi_lo(f, W, H, "Mono12p")
    check("Mono12p unpacked as the reader of the night", list(runner.values(f, W, H, "Mono12p")) == [(a << 4) | b for a, b in zip(hi, lo)])
    m12 = bytes(x for v in range(W * H) for x in ((v * 37) & 0xFF, ((v * 37) >> 8) & 0x0F | 0xF0))   # Mono12: 4 high bits of each word not used
    check("Mono12: the 12 bits of each word", list(runner.values(m12, W, H, "Mono12"))[:3] == [0, 37, 74] and max(runner.values(m12, W, H, "Mono12")) <= 4095)
    S = [(10.0, {"fmdt_shift": 2, "fmdt_black": "auto"}), (20.0, {"fmdt_shift": -1, "fmdt_black": 50}), (30.0, {"fmdt_shift": True})]
    so = lambda *a: (lambda p: (p["shift"], p["black"], p["written"]))(runner.settings_of(*a))
    check("the shift of each segment: from the session file in force (-1: the table of the acquisition), else the table (said)",
          so(S, 12.0, "Mono12p") == (2, None, True) and so(S, 22.0, "Mono12p") == (4, 50, True) and so(S, 31.0, "Mono12") == (4, None, False)
          and so([], 1.0, "Mono8") == (0, None, False))
    p = runner.settings_of(S, 22.0, "Mono12p")
    check("the run of the acquisition of a segment: from its session file to the next one", (p["since"], p["until"]) == (20.0, 30.0))
    lv2 = ([5.0, 15.0, 25.0], [70, 80, 90])
    check("a black level is taken within the run of the acquisition only", runner.black_at(lv2, 22.0, 20.0, 30.0) == (90, "first")
          and runner.black_at(lv2, 26.0, 20.0, 30.0) == (90, "before") and runner.black_at(lv2, 12.0, 10.0, 20.0) == (80, "first")
          and runner.black_at(lv2, 32.0, 31.0, 40.0) == (None, None))
    import array as _a
    mid = runner.gray8(bytes([10, 20, 30, 40]) * (W * H // 4), W, H, "Mono8", None, 0)[1]
    check("the median black level is the upper middle value, as the acquisition takes it", mid == 30, mid)
    b8, used = runner.gray8(f, W, H, "Mono12p", 200)
    check("8 bits: below the black level is 0", min(b8) == 0)
    b8, used = runner.gray8(f, W, H, "Mono12p", None)
    check("8 bits without a level: the median of the frame", 100 <= used <= 104)
    b8, used = runner.gray8(bytes(range(256)) * 12, W, H, "Mono8", 10)
    check("Mono8: no shift", b8[:12] == bytes([0] * 11 + [1]) and b8[255] == 245)


def test_queue(cat):
    d = {"id": "ds", "sessions": [{"id": "n1"}]}
    fm = {"hyst_lo": "55", "hyst_hi": "80", "knn_d": "10", "trk_ddev": "4"}
    a = admin.add_request(cat, d, "n1", fm, "first", "admin")
    b = admin.add_request(cat, d, "n1", dict(fm, hyst_hi="90"), "second", "admin")
    mode = oct(os.stat(os.path.join(cat, "requests", a["id"] + ".json")).st_mode & 0o777)
    check("a request is readable by the other program (another account of the group of the catalog), not by the others", mode == "0o640", mode)
    r = runner.claim(cat)
    check("the oldest request first, now running", r["id"] == a["id"] and r["state"] == "running" and r["progress"] == 0)
    try:
        admin.cancel_request(cat, a["id"], "admin")
        check("a running request cannot be cancelled from the site", False)
    except ValueError:
        check("a running request cannot be cancelled from the site", True)
    check("a request left running by a runner that stopped: failed, never run again by itself", runner.interrupted(cat) == [a["id"]]
          and next(x for x in admin.requests(cat) if x["id"] == a["id"])["state"] == "failed")
    admin.cancel_request(cat, b["id"], "admin")
    check("nothing waits once the other is cancelled", runner.claim(cat) is None)
    q = os.path.join(cat, "requests")
    bad = {"r20261219T000001Z-00000001": {"id": "../../x", "state": "waiting", "dataset": "ds", "session": "n1", "fmdt": fm},
           "r20261219T000002Z-00000002": {"id": "r20261219T000009Z-00000009", "state": "waiting", "dataset": 3, "session": "n1", "fmdt": fm},
           "r20261219T000003Z-00000003": {"state": "waiting", "session": "n1", "fmdt": [1]}}
    for rid, r in bad.items():
        json.dump(r, open(os.path.join(q, rid + ".json"), "w"))
    check("malformed entries of the queue: failed one by one, never run, nothing else written", runner.claim(cat) is None
          and all(json.load(open(os.path.join(q, rid + ".json")))["state"] == "failed" for rid in bad)
          and json.load(open(os.path.join(q, "r20261219T000001Z-00000001.json")))["id"] == "r20261219T000001Z-00000001"
          and not os.path.exists(os.path.join(q, "r20261219T000009Z-00000009.json")))
    for rid in bad:
        os.remove(os.path.join(q, rid + ".json"))
    import signal as _sig
    os.mkfifo(os.path.join(q, "r20261219T000004Z-00000004.json"))                         # would block an open()
    with open(os.path.join(q, "r20261219T000005Z-00000005.json"), "w") as f:
        f.write("[" * 200000)                                                               # too deep to read
    os.symlink("/dev/zero", os.path.join(q, "r20261219T000006Z-00000006.json"))            # a link to an endless file
    _sig.signal(_sig.SIGALRM, lambda *a: (_ for _ in ()).throw(TimeoutError("blocked")))
    _sig.alarm(10)
    try:
        got = (runner.claim(cat), runner.interrupted(cat), len(admin.requests(cat)) >= 0)
        check("a pipe, a file too deep, a link in the queue: left aside, never blocking", got[0] is None and got[1] == [], got)
    except (TimeoutError, RecursionError) as e:
        check("a pipe, a file too deep, a link in the queue: left aside, never blocking", False, e)
    finally:
        _sig.alarm(0)
    for n in ("r20261219T000004Z-00000004", "r20261219T000005Z-00000005", "r20261219T000006Z-00000006"):
        os.remove(os.path.join(q, n + ".json"))
    return fm


def test_runs(cat, data, fm):
    before = tree_sum(data)
    d = {"id": "ds", "sessions": [{"id": "n1"}]}
    ok = admin.add_request(cat, d, "n1", fm, "with the fake FMDT", "admin")
    said = []
    n = runner.serve(cat, FAKE, None, once=True, say=said.append)
    r = next(x for x in admin.requests(cat) if x["id"] == ok["id"])
    check("a run: done, its tracks counted", n == 1 and r["state"] == "done" and r["tracks"] == 1 and r["meteors"] == 1, (r, said))
    out = os.path.join(cat, "runs", ok["id"])
    tr = replay.parse_tracks(os.path.join(out, "tracks.txt"))
    check("FMDT's frames are the frames of the session: the point from frame 3 to 8", [(t["fbeg"], t["fend"], t["type"]) for t in tr] == [(3, 8, "meteor")]
          and (tr[0]["xbeg"], tr[0]["ybeg"], tr[0]["xend"], tr[0]["yend"]) == (10.0, 20.0, 25.0, 25.0), tr)
    j = json.load(open(os.path.join(out, "run.json")))
    check("run.json: the request, the frames, the black levels of the night, the hash of the tracks",
          j["frames"] == N and j["black_levels"] == [96, 99] and "fmdt_index.csv" in j["black"] and j["exit"] == 0
          and j["tracks_sha256"] == hashlib.sha256(open(os.path.join(out, "tracks.txt"), "rb").read()).hexdigest(), j)
    check("the command: a list of numbers checked, the fixed options of the night", "--ccl-hyst-hi 80" in j["command"] and "--trk-angle 10" in j["command"], j["command"])
    with open(os.path.join(out, "fmdt_params.txt")) as f:
        p = f.read()
    check("fmdt_params.txt as run_night.sh writes it", p.startswith("hyst=55/80 knn=10 ddev=4 opts=--mtn-no-reg"), p)
    check("no pipe left, no log of the frames nor live.json, every file readable", ".frames" not in os.listdir(out) and runner.LIVE_DIR not in os.listdir(out)
          and runner.LIVE_FILE not in os.listdir(out) and runner.results(cat, ok["id"]).keys() == {"tracks.txt", "stderr.log", "fmdt_params.txt", "run.json"}
          and all(os.stat(os.path.join(out, x)).st_mode & 0o004 for x in os.listdir(out)))
    # FMDT that fails
    bad = admin.add_request(cat, d, "n1", fm, "fails", "admin")
    os.environ["FAKE_FMDT_EXIT"] = "3"
    try:
        runner.serve(cat, FAKE, None, once=True, say=said.append)
    finally:
        del os.environ["FAKE_FMDT_EXIT"]
    r = next(x for x in admin.requests(cat) if x["id"] == bad["id"])
    check("FMDT that fails: the request failed, with the reason", r["state"] == "failed" and ("exit code 3" in r["error"] or "stopped reading" in r["error"]), r)
    check("its run keeps what FMDT said, and no tracks.txt", os.path.exists(os.path.join(cat, "runs", bad["id"], "stderr.log"))
          and not os.path.exists(os.path.join(cat, "runs", bad["id"], "tracks.txt")))
    # a run folder that exists already is never overwritten
    again = admin.add_request(cat, d, "n1", fm, "again", "admin")
    os.makedirs(os.path.join(cat, "runs", again["id"]))
    open(os.path.join(cat, "runs", again["id"], "tracks.txt"), "w").write("mine")
    runner.serve(cat, FAKE, None, once=True, say=said.append)
    r = next(x for x in admin.requests(cat) if x["id"] == again["id"])
    check("a run folder that exists: failed, nothing overwritten", r["state"] == "failed" and open(os.path.join(cat, "runs", again["id"], "tracks.txt")).read() == "mine", r)
    # settings changed by hand in the file of the queue: checked again
    hand = admin.add_request(cat, d, "n1", fm, "edited", "admin")
    with admin.queue_lock(cat):
        hand["fmdt"]["knn_d"] = "1; rm -rf /"
        admin.write_request(cat, hand)
    runner.serve(cat, FAKE, None, once=True, say=said.append)
    r = next(x for x in admin.requests(cat) if x["id"] == hand["id"])
    check("settings that are not numbers in the queue: failed before any command", r["state"] == "failed" and r["error"].startswith("settings:")
          and not os.path.exists(os.path.join(cat, "runs", hand["id"])), r)
    # a session the index does not know
    with admin.queue_lock(cat):
        ghost = dict(hand, id="r20261219T000000Z-0000beef", session="n9", state="waiting", fmdt=fm, utc="2026-12-19T00:00:00Z")
        admin.write_request(cat, ghost)
    runner.serve(cat, FAKE, None, once=True, say=said.append)
    r = next(x for x in admin.requests(cat) if x["id"] == ghost["id"])
    check("a session the index does not know: failed", r["state"] == "failed" and "n9" in r["error"], r)
    try:
        runner.serve(cat, os.path.join(cat, "nothing"), None, once=True)
        check("no FMDT program: refused before anything", False)
    except runner.RunError:
        check("no FMDT program: refused before anything", True)
    # FMDT that stops reading: the bound holds
    hang = admin.add_request(cat, d, "n1", fm, "hangs", "admin")
    os.environ["FAKE_FMDT_SLEEP"] = "60"
    t = __import__("time").time()
    try:
        runner.serve(cat, FAKE, None, once=True, max_hours=2 / 3600, say=said.append)
    finally:
        del os.environ["FAKE_FMDT_SLEEP"]
    r = next(x for x in admin.requests(cat) if x["id"] == hang["id"])
    check("an FMDT that stops reading is stopped at the bound", r["state"] == "failed" and "longer than" in r["error"]
          and __import__("time").time() - t < 30, (r, __import__("time").time() - t))
    # one runner at a time
    with runner.only_runner(cat):
        try:
            runner.serve(cat, FAKE, None, once=True, say=said.append)
            check("a second runner on the same catalog is refused", False)
        except runner.RunError:
            check("a second runner on the same catalog is refused", True)
    # a session outside the data root of the runner
    out_req = admin.add_request(cat, d, "n1", fm, "elsewhere", "admin")
    other = os.path.join(os.path.dirname(data), "other_root")
    os.makedirs(other, exist_ok=True)
    runner.serve(cat, FAKE, None, once=True, say=said.append, data_root=other)
    r = next(x for x in admin.requests(cat) if x["id"] == out_req["id"])
    check("a session outside the data root of the runner is not read", r["state"] == "failed" and "data root" in r["error"], r)
    check("the data are never written", tree_sum(data) == before)
    # the command line
    w = admin.add_request(cat, d, "n1", fm, "command line", "admin")
    p = subprocess.run([sys.executable, "-B", os.path.join(HERE, "..", "catalog.py"), "run-requests", cat, "--fmdt", FAKE, "--once"],
                       capture_output=True, text=True, timeout=120)
    r = next(x for x in admin.requests(cat) if x["id"] == w["id"])
    check("catalog.py run-requests --once", p.returncode == 0 and r["state"] == "done" and "1 request(s) run" in p.stdout, (p.stdout, p.stderr))


LOG = """# Frame n°00007 (cur)
# Regions of interest [0]:
#
# Tracks [2]:
# -------|----------||---------|------------|------------||---------|------------|------------||---------||-------------------
#     Id |    State || Frame # |          x |          y || Frame # |          x |          y ||    Type ||    object only)
# -------|----------||---------|------------|------------||---------|------------|------------||---------||-------------------
       1 |  updated ||       3 |     10.000 |     20.000 ||       7 |     22.500 |     24.000 ||  meteor ||               --
       2 | finished ||       0 |      5.000 |      5.000 ||       1 |      5.000 |      5.000 ||   noise ||    too short
   junk | line
"""


def test_live(cat):
    tr = runner.parse_log_tracks(LOG)
    check("the tracks table of a log of FMDT: id, type, first and last frame and place",
          [(t["id"], t["type"], t["fbeg"], t["fend"], t["xend"]) for t in tr] == [(1, "meteor", 3, 7, 22.5), (2, "noise", 0, 1, 5.0)], tr)
    check("a log without a table: no track", runner.parse_log_tracks("# Frame n°00000\n") == [])
    out = os.path.join(cat, "runs", "rlive")
    d = os.path.join(out, runner.LIVE_DIR)
    os.makedirs(d)
    j = runner.live_step(out, 10, 1)
    check("no log nor stderr yet: how far is unknown, no track", j["frame"] is None and j["tracks"] == [] and j["live_tracks"] is True, j)
    with open(os.path.join(out, "stderr.log"), "w") as f:
        f.write("(II) fake\n" + "".join("(II) Frame n°%4d -- Tracks = ['meteor': %3d, 'star': 0]\r" % (i, i // 3) for i in range(7)))
    check("how far FMDT went and its meteors, from the end of its stderr", runner.stderr_progress(out) == (6, 2), runner.stderr_progress(out))
    for i in range(6):
        with open(os.path.join(d, "%05d.txt" % i), "w") as f:
            f.write(LOG if i == 4 else "# Frame\n")
    j = runner.live_step(out, 10, 6)
    check("live.json: its meteors from the newest complete log (not the one being written), the noise left out", j and j["frame"] == 6 and j["meteors"] == 2
          and [t["id"] for t in json.load(open(os.path.join(out, runner.LIVE_FILE)))["tracks"]] == [1], j)
    with open(os.path.join(d, "00006.txt"), "w") as f:
        f.write("# Frame\n")
    with open(os.path.join(d, "00007.txt"), "w") as f:
        f.write("# Frame\n")
    j2 = runner.live_step(out, 10, 8, j)
    check("a log without its table: the meteors of the step before stay", [t["id"] for t in j2["tracks"]] == [1], j2)
    check("the older logs are removed as it goes (a night would leave a million files)", sorted(os.listdir(d)) == ["00006.txt", "00007.txt"], os.listdir(d))
    os.remove(os.path.join(out, "stderr.log"))
    runner.live_end(out)
    check("at the end: the logs and live.json removed", os.listdir(out) == [], os.listdir(out))
    cmd = runner.command("fmdt", {"hyst_lo": "1", "hyst_hi": "2", "knn_d": "3", "trk_ddev": "4"}, "P", ["--trk-angle", "10", "--trk-all"], {"trk_angle": "25"}, "L",
                         ["--trk-ext-d", "5"])
    check("the more settings and FMDT_EXTRA come before the fixed options (FMDT keeps the first), then --log-path",
          cmd.index("25") < cmd.index("10") and cmd.index("--trk-ext-d") < cmd.index("--trk-all") and cmd[cmd.index("--log-path") + 1] == "L", cmd)
    me = runner.probe(FAKE)
    check("the FMDT of the runner: its version (tag, commits since, commit) and its options from --help",
          me["tag"] == "v1.0.0" and me["since_tag"] == 0 and me["commit"] == "00000000" and me["options"]["--knn-s"] is True and me["options"]["--trk-all"] is False, me)
    runner.say_runner(cat, me, ["--trk-all"])
    info = admin.runner_info(cat)
    check("runs/runner.json read by the site: version, options, fixed options, seen just now",
          info["commit"] == "00000000" and info["options"]["--knn-s"] is True and info["opts"] == ["--trk-all"] and info["age_s"] is not None and info["age_s"] < 5, info)
    fm = {"hyst_lo": "55", "hyst_hi": "80", "knn_d": "10", "trk_ddev": "4"}
    d = {"id": "ds", "sessions": [{"id": "n1"}]}
    for what, x in [("a path", "--vid-out-path /tmp/x"), ("an option of the field", "--knn-d 3"), ("its alias", "--max-dist 3"),
                    ("an unknown option", "--bogus 1"), ("the logs once", "--log-trk-end"), ("a quote", "--knn-s '1'")]:
        try:
            admin.add_request(cat, d, "n1", fm, "", "admin", None, x)
            check("FMDT_EXTRA refused: " + what, False, "accepted")
        except ValueError as e:
            check("FMDT_EXTRA refused: " + what, "FMDT_EXTRA" in str(e), e)
    r = admin.add_request(cat, d, "n1", fm, "extra", "admin", {"trk_angle": 30}, "--knn-s 0.2 --trk-ext-d 5", True)
    check("FMDT_EXTRA kept as checked, said in the options", r["fmdt_extra"] == "--knn-s 0.2 --trk-ext-d 5" and r["options"].endswith("--trk-angle 30 --knn-s 0.2 --trk-ext-d 5")
          and r["live_tracks"] is True, r)
    runner.serve(cat, FAKE, None, once=True, say=lambda m: None)
    done = next(x for x in admin.requests(cat) if x["id"] == r["id"])
    j = json.load(open(os.path.join(cat, "runs", r["id"], "run.json")))
    check("a run with FMDT_EXTRA and live tracks: done, the options on its command, its logs gone",
          done["state"] == "done" and "--knn-s 0.2 --trk-ext-d 5" in j["command"] and "--log-path" in j["command"] and j["fmdt_extra"] == "--knn-s 0.2 --trk-ext-d 5"
          and runner.LIVE_DIR not in os.listdir(os.path.join(cat, "runs", r["id"])), (done, j.get("command")))
    r = admin.add_request(cat, d, "n1", fm, "light", "admin")
    runner.serve(cat, FAKE, None, once=True, say=lambda m: None)
    j = json.load(open(os.path.join(cat, "runs", r["id"], "run.json")))
    check("without live tracks: no --log-path (no log per frame)", "--log-path" not in j["command"], j["command"])


def main():
    tmp = tempfile.mkdtemp(prefix="runner_test_")
    try:
        data, cat, night = make(tmp)
        test_levels(night)
        fm = test_queue(cat)
        test_runs(cat, data, fm)
        test_live(cat)
    finally:
        shutil.rmtree(tmp)
    print("%d checks, %d failed" % (COUNT[0], len(FAILS)))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
