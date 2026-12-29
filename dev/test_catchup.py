#!/usr/bin/env python3
"""The second look of FMDT (meteorlink/recording/catchup.py): frames of segments given again to a run of FMDT.

    python3 dev/test_catchup.py

Segments made up in a temporary folder (compressed and raw), the stand-in for FMDT of dev/fake_fmdt.py, no camera.
What is asked: FMDT gets the frames asked, in order, converted to 8 bits as a driver does; the folder of the run is
what the readers of a run expect (its index, its logs, its command); an FMDT that fails, hangs or is not there is
told, never waited for without end; nothing of the segments changes and nothing is written where the folder is
read only.
"""

import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "drivers", "common"))
from meteorlink.recording import catchup, fmdtlog, host, keep, keeper, segz  # noqa: E402
import mldriver  # noqa: E402

FAILS = []
N = [0]
W, H = 16, 8
HEAD = b"Local_UT,Hardware_BlockID,Status,Frame_Index,Camera_Timestamp\n"
FAKE = [sys.executable, os.path.join(ROOT, "dev", "fake_fmdt.py")]
OPTS = ["--ccl-hyst-lo", "55", "--ccl-hyst-hi", "80", "--knn-d", "10", "--trk-ddev", "4", "--trk-all", "--trk-ext-o", "3",
        "--trk-meteor-max", "100"]


def check(what, ok, detail=""):
    N[0] += 1
    print(("  ok    " if ok else "  FAIL  ") + what + ((" -- " + str(detail)[:400]) if not ok and detail != "" else ""))
    if not ok:
        FAILS.append(what)


def frame8(fi):
    """A dark frame with one bright pixel that moves: what the stand-in for FMDT follows."""
    b = bytearray([20 + fi % 3]) * (W * H)
    b[(fi % H) * W + 2 + fi % (W - 2)] = 200   # (never a pixel the measure of the black level samples)
    return bytes(b)


def frame12p(fi):
    """The same in Mono12p: each pixel 16 times its 8-bit value plus 5."""
    pix = [v * 16 + 5 for v in frame8(fi)]
    out = bytearray()
    for a, b in zip(pix[0::2], pix[1::2]):
        out += bytes([a & 0xFF, (a >> 8) | ((b & 0x0F) << 4), b >> 4])
    return bytes(out)


def row(fi):
    return b"20261218_13%02d%02d.%06d,%d,0,%d,%d\n" % (20 + fi // 1500, fi // 25 % 60, fi % 25 * 40000, 1000 + fi, fi, 77 * fi)


def seg(folder, name, fi0, n, fmt="Mono8", packed=True):
    os.makedirs(folder, exist_ok=True)
    make = frame8 if fmt == "Mono8" else frame12p
    p = os.path.join(folder, name + (segz.EXT if packed else ".bin"))
    if packed:
        w = segz.Writer(p, W, H, fmt, len(make(0)), codec="none")
        for fi in range(fi0, fi0 + n):
            w.write(make(fi))
        w.close()
    else:
        with open(p, "wb") as f:
            for fi in range(fi0, fi0 + n):
                f.write(make(fi))
    with open(segz.csv_path(p), "wb") as f:
        f.write(HEAD + b"".join(row(fi) for fi in range(fi0, fi0 + n)))
    return p


def tree(folder):
    out = {}
    for d, _, files in os.walk(folder):
        for n in files:
            with open(os.path.join(d, n), "rb") as f:
                out[os.path.relpath(os.path.join(d, n), folder)] = hashlib.sha256(f.read()).hexdigest()
    return out


def job(base, name, sources, fmt="Mono8", fmdt=None, **more):
    run = os.path.join(base, "runs", name)
    os.makedirs(run)
    j = dict({"version": 1, "launch": 2, "sources": sources, "width": W, "height": H, "pixel_format": fmt, "fps": 25.0,
              "shift": 0, "black": 0, "fmdt": (FAKE + OPTS) if fmdt is None else fmdt, "logs": os.path.join(base, "logs", name)}, **more)
    with open(os.path.join(run, "job.json"), "w") as f:
        json.dump(j, f)
    return run


def index_of(run):
    blocks = keep.read_index(os.path.join(run, "index.csv"))
    return blocks[0] if blocks else None


def refused(what, call, word=""):
    try:
        call()
    except catchup.CatchupError as e:
        check(what, word in str(e), e)
        return
    check(what, False, "no error")


def test_passage(base):
    rec = os.path.join(base, "recording")
    a = seg(rec, "seg_20261218_132000.000000", 0, 30)
    b = seg(rec, "seg_20261218_132001.200000", 30, 30, packed=False)
    before = tree(rec)
    run = job(base, "one", [[a, 10, 20], [b, 0, 25]])
    st = catchup.Passage(run).run()
    check("a passage over two segments (one compressed, one raw) ends", st["state"] == "ended" and st["frames"] == 45 == st["of"] and st["rc"] == 0, st)
    check("... the state is in the folder of the run", json.load(open(os.path.join(run, "state.json")))["state"] == "ended")
    blk = index_of(run)
    s = blk["sessions"].get(1) if blk else None
    check("... its index: one session, a row per frame, the Frame_Index of the frames asked", s is not None and s.broken is None
          and list(s.fis) == list(range(10, 55)) and blk["bad"] == 0, blk and blk["rows"])
    with open(os.path.join(run, "index.csv"), "rb") as f:
        lines = f.read().split(b"\n")
    check("... each row says what the .csv of its segment says of the frame, and the black level",
          lines[0] + b"\n" == catchup.INDEX_HEADER and lines[1] == b"1,0,10,1010,20261218_132000.400000,770,0"
          and lines[45] == b"1,44,54,1054,20261218_132002.160000,4158,0", lines[1:3])
    logs = open(os.path.join(run, "log_path.txt")).read().strip()
    names = sorted(os.listdir(logs))
    check("... FMDT wrote one log per frame where log_path.txt says", len(names) == 45 and names[0] == "00000.txt", names[:3])
    o = fmdtlog.options_of_command(open(os.path.join(run, "command.txt")).read())
    check("... command.txt is read as the one of any run (--trk-all given)", o is not None and o["trk_all"] and o["trk_ext_o"] == 3, o)
    r = keep.RunTracks(o["trk_ext_o"], o["trk_meteor_max"])
    for k in range(45):
        with open(os.path.join(logs, "%05d.txt" % k)) as f:
            r.feed(k, f.read().split("\n"))
    r.close()
    check("... and its logs are read by the reader of the tracks", r.tables == 45 and not r.blind, (r.tables, r.blind))
    check("... the keeper reads its options and tells that FMDT ended by itself", keeper.run_options(run)[0] == o and keeper.ended_by_itself(run))
    lg, n = keeper.Logs(run), 0
    while lg.next(True) is not None:
        n += 1
    check("... and reads its logs, one after the other, to the last", n == 45 and lg.bad is None and lg.last() == 44, (n, lg.bad))
    check("... nothing of the segments changed", tree(rec) == before)
    refused("a second passage in the same folder is refused", lambda: catchup.Passage(run).run(), "already")
    return a, b


def test_gray(base):
    # what FMDT is given: read back by a reader of our own in place of FMDT
    reader = os.path.join(base, "reader.py")
    with open(reader, "w") as f:
        f.write("import sys\na = sys.argv\nsrc = a[a.index('--vid-in-path') + 1]\n"
                "open(a[a.index('--dump') + 1], 'wb').write(open(src, 'rb').read())\n")
    rec = os.path.join(base, "rec8")
    a = seg(rec, "seg_20261218_132000.000000", 0, 12)
    dump = os.path.join(base, "dump8")
    run = job(base, "gray8", [[a, 2, 6]], fmdt=[sys.executable, reader, "--dump", dump], black=10, shift=1)
    st = catchup.Passage(run).run()
    got = open(dump, "rb").read()
    want = b"FMDTRAW1" + W.to_bytes(4, "little") + H.to_bytes(4, "little") + b"".join(
        bytes(max(0, v - 10) >> 1 for v in frame8(fi)) for fi in range(2, 8))
    check("Mono8: header, then max(0, raw - black) >> shift of each frame asked, in order", st["state"] == "ended" and got == want, (st, len(got), len(want)))
    run = job(base, "auto8", [[a, 0, 12]], fmdt=[sys.executable, reader, "--dump", dump], black="auto", black_noise_free=0.0)
    st = catchup.Passage(run).run()
    got = open(dump, "rb").read()[16:]
    idx = open(os.path.join(run, "index.csv")).read().split("\n")
    blacks = [int(x.split(",")[6]) for x in idx[1:13]]
    check("automatic black level: about the background, written in each row, and subtracted", st["state"] == "ended"
          and all(19 <= b <= 24 for b in blacks) and got[:W * H] == bytes(max(0, v - blacks[0]) for v in frame8(0)), blacks)
    # the measure of the black level against the one of the library of the drivers, on frames whose background moves
    def sky(fi):
        b = bytearray(hashlib.sha256(b"sky %d" % fi).digest() * 16)[:W * H * 4]
        return bytes(30 + fi // 20 + v % 9 for v in b)

    class St:
        fmdt_black, fmdt_noise = 0, None
    feed = mldriver.FmdtFeed("/nonexistent", base, 2 * W, 2 * H, "Mono8", 1, "auto", 1.0, 8, St(), None, 3, 2.0, 1.0)
    g = catchup.Gray(catchup.check_job({"version": 1, "sources": [["/x", 0, 1]], "width": 2 * W, "height": 2 * H, "pixel_format": "Mono8",
                                        "fps": 25.0, "shift": 1, "black": "auto", "black_offset": 3, "black_sigma": 2.0, "black_noise_free": 1.0,
                                        "fmdt": ["x"], "logs": "/l"}))
    same, smooth, levels = True, -1.0, set()
    for fi in range(200):
        if fi % 25 == 0:   # (the driver measures every black_period seconds of its clock: 25 frames at 25 a second)
            smooth = feed._measure(sky(fi), smooth)
        same = same and g.of(fi, sky(fi)) == feed._gray(sky(fi)) and g.black == feed.black
        levels.add(g.black)
    check("the automatic black level over 8 s that brighten: the one of the library of the drivers, frame after frame", same and len(levels) > 3, sorted(levels))
    b0 = g.black
    g.gap()
    g.of(200, sky(0))
    check("... and after a gap in the frames it is measured anew, not smoothed with the one before", g.black != b0 and g.black == round(g.smooth), (b0, g.black))
    if catchup.np is None:
        print("  --    numpy is not installed: the frames of more than 8 bits are not tried")
        refused("Mono12p without numpy is refused, with the reason",
                lambda: catchup.Passage(job(base, "p12", [[a, 0, 1]], fmt="Mono12p", shift=4)).run(), "numpy")
        return
    rec = os.path.join(base, "rec12")
    def gray_of(fmt, shift, black, pix):
        g = catchup.Gray(catchup.check_job({"version": 1, "sources": [["/x", 0, 1]], "width": len(pix), "height": 1, "pixel_format": fmt,
                                            "fps": 25.0, "shift": shift, "black": black, "fmdt": ["x"], "logs": "/l"}))
        return list(g.of(0, b"".join(v.to_bytes(2, "little") for v in pix)))
    check("Mono16, Mono12 and Mono10 (numpy): 16-bit little endian, black subtracted, shifted, never above 255",
          gray_of("Mono16", 8, 256, [0, 255, 256, 511, 65535]) == [0, 0, 0, 0, 254]
          and gray_of("Mono12", 4, 0, [0, 15, 16, 4095]) == [0, 0, 1, 255]
          and gray_of("Mono10", 2, 3, [0, 3, 7, 1023]) == [0, 0, 1, 255]
          and gray_of("Mono12", 2, 0, [4095]) == [255], "")
    p = seg(rec, "seg_20261218_132000.000000", 0, 8, fmt="Mono12p")
    run = job(base, "gray12", [[p, 1, 5]], fmt="Mono12p", fmdt=[sys.executable, reader, "--dump", dump], black=37, shift=4)
    st = catchup.Passage(run).run()
    got = open(dump, "rb").read()
    want = b"FMDTRAW1" + W.to_bytes(4, "little") + H.to_bytes(4, "little") + b"".join(
        bytes(min(255, max(0, v * 16 + 5 - 37) >> 4) for v in frame8(fi)) for fi in range(1, 6))
    check("Mono12p (numpy): unpacked, black subtracted, shifted by 4", st["state"] == "ended" and got == want, st)


def test_failures(base, a, b):
    env = dict(os.environ)
    try:
        os.environ["FAKE_FMDT_EXIT"] = "3"
        big = seg(os.path.join(base, "recbig"), "seg_20261218_132000.000000", 0, 2000)   # (more than a FIFO holds)
        st = catchup.Passage(job(base, "fails", [[big, 0, 2000]])).run()
        check("an FMDT that ends too early: failed, with its code or why, and the rows of what it took", st["state"] == "failed"
              and st.get("why") and st["frames"] < 2000, st)
    finally:
        os.environ.clear()
        os.environ.update(env)
    st = catchup.Passage(job(base, "nofmdt", [[a, 0, 5]], fmdt=[os.path.join(base, "no-such-fmdt")])).run()
    check("an FMDT that cannot be started: failed, said", st["state"] == "failed" and "cannot be started" in st["why"], st)
    old = catchup.STUCK_S, catchup.OPEN_S, catchup.FAIL_S
    try:
        catchup.OPEN_S = 1.0
        sleeper = os.path.join(base, "sleeper.py")
        with open(sleeper, "w") as f:
            f.write("import time\ntime.sleep(30)\n")
        t0 = time.monotonic()
        st = catchup.Passage(job(base, "noopen", [[a, 0, 5]], fmdt=[sys.executable, sleeper])).run()
        check("an FMDT that never opens its input is not waited for without end, and is killed", st["state"] == "failed"
              and "did not open" in st["why"] and time.monotonic() - t0 < 15 and st["rc"] not in (0, None), st)
        catchup.OPEN_S, catchup.STUCK_S, catchup.FAIL_S = old[1], 2.0, 1.0
        hang = os.path.join(base, "hang.py")
        with open(hang, "w") as f:
            f.write("import sys, time\na = sys.argv\nf = open(a[a.index('--vid-in-path') + 1], 'rb')\nf.read(16)\ntime.sleep(30)\n")
        t0 = time.monotonic()
        st = catchup.Passage(job(base, "hangs", [[big, 0, 2000]], fmdt=[sys.executable, hang])).run()
        check("an FMDT that stops reading is told stuck and killed", st["state"] == "failed" and "stuck" in st["why"]
              and time.monotonic() - t0 < 30 and 0 < st["frames"] < 2000, st)
        rows = len(open(os.path.join(base, "runs", "hangs", "index.csv")).read().split("\n")) - 2
        check("... its index has a row for each frame that went whole into the FIFO, no more", rows == st["frames"], (rows, st["frames"]))
        catchup.STUCK_S = 60.0
        p = catchup.Passage(job(base, "stopped", [[big, 0, 2000]], fmdt=[sys.executable, hang]))
        threading.Timer(3.0, p.stop).start()
        t0 = time.monotonic()
        st = p.run()
        check("asked to end, the program ends FMDT and says the passage did not go to its end", st["state"] == "failed"
              and "stopped" in st["why"] and time.monotonic() - t0 < 30, st)
        real = catchup.Gray.of

        def breaks(self, k, data):
            if k == 7:
                raise OSError(28, "No space left on device")
            return real(self, k, data)
        catchup.Gray.of = breaks
        try:
            run = job(base, "breaks", [[big, 0, 2000]])
            st = catchup.Passage(run).run()
        finally:
            catchup.Gray.of = real
        check("an error nobody expected in the middle: FMDT is ended, and the state on the disk says failed and why",
              st["state"] == "failed" and "No space left" in st["why"] and st["frames"] == 7
              and json.load(open(os.path.join(run, "state.json")))["state"] == "failed", st)
    finally:
        catchup.STUCK_S, catchup.OPEN_S, catchup.FAIL_S = old


def test_refusals(base, a):
    def bad(name, word, **change):
        run = job(base, name, change.pop("sources", [[a, 0, 5]]), **change)
        refused("refused: %s" % name, lambda: catchup.Passage(run).run(), word)
        check("... and nothing was written in the folder of the run", sorted(os.listdir(run)) == ["job.json"], os.listdir(run))
    bad("frames the segment does not hold", "it has 30 frames", sources=[[a, 28, 5]])
    bad("sources that are not in the order of the frames", "in order", sources=[[a, 10, 5], [a, 12, 5]])
    for name in ("--in-video", "--out-stats", "--fra-start", "--vid-out-path", "--out-frames", "--log-hexa", "--rt-prb-path", "--out-bb"):
        bad("the option %s of FMDT, another name of an input or of an output" % name, name, fmdt=FAKE + [name, "x"])
    bad("no shift told", "shift", shift=None)
    bad("a shift left to the format", "shift", shift=-1)
    bad("no black level told", "black", black=None)
    lost = seg(os.path.join(base, "reclost"), "seg_20261218_132000.000000", 0, 10)
    with open(segz.csv_path(lost), "wb") as f:
        f.write(HEAD + b"".join(row(fi) for fi in range(10) if fi != 4))
    bad("a .csv that lost a row in its middle (every frame after it would get the row of its neighbour)", "9 rows for 10 frames", sources=[[lost, 0, 3]])
    raw = seg(os.path.join(base, "recraw"), "seg_20261218_132000.000000", 0, 10, packed=False)
    bad("a raw segment whose size is not the one of whole frames of the job", "whole frames", sources=[[raw, 0, 3]], width=W - 1)
    bad("a relative path of segment", "not told", sources=[["seg.binz", 0, 5]])
    bad("no frame", "frames to give", sources=[])
    bad("an input given in the command of FMDT", "--vid-in-path", fmdt=FAKE + ["--vid-in-path", "/dev/null"])
    bad("a clip asked of FMDT", "--vid-ext-path", fmdt=FAKE + ["--vid-ext-path", "x"])
    bad("another version", "version", version=2)
    bad("a pixel format that is not known", "pixel format", pixel_format="RGB8")
    bad("a pixel format that is no text", "pixel format", pixel_format=[])
    first = seg(os.path.join(base, "recfirst"), "seg_20261218_132000.000000", 0, 10, packed=False)
    with open(first, "r+b") as f:
        f.truncate(9 * W * H)   # a raw segment a stop cut: its last frame lost, and the row of its first one
    with open(segz.csv_path(first), "wb") as f:
        f.write(HEAD + b"".join(row(fi) for fi in range(1, 10)))
    bad("a raw segment whose first row is not the one of its first frame", "surely theirs", sources=[[first, 0, 3]])
    bad("a size that is not the one of the segment", "not what the job says", width=W + 1)
    run = job(base, "csv", [[a, 0, 5]])
    c = seg(os.path.join(base, "recbad"), "seg_20261218_132000.000000", 0, 6)
    with open(segz.csv_path(c), "ab") as f:
        f.write(b"not a row\n")
    with open(os.path.join(run, "job.json")) as f:
        j = json.load(f)
    j["sources"] = [[c, 0, 5]]
    with open(os.path.join(run, "job.json"), "w") as f:
        json.dump(j, f)
    refused("a .csv that is not as a driver writes it: no frame of its segment is given", lambda: catchup.Passage(run).run(), "not a row")
    check("... and nothing was written in the folder of the run", sorted(os.listdir(run)) == ["job.json"], os.listdir(run))
    run = job(base, "shrinks", [[c, 0, 5]])
    os.remove(segz.csv_path(c))
    with open(segz.csv_path(c), "wb") as f:
        f.write(HEAD + b"".join(row(fi) for fi in range(6)))
    real = catchup.sources_of

    def gone_after(j):
        out = real(j)
        os.remove(c)   # (the segment goes between the look and the reading)
        return out
    catchup.sources_of = gone_after
    try:
        st = catchup.Passage(run).run()
    finally:
        catchup.sources_of = real
    check("a segment that goes after the look: failed, said, no frame given", st["state"] == "failed" and st["frames"] == 0 and "cannot be read" in st["why"], st)

    class RO(host.Host):
        def read_only(self, path, tree=False):
            return "this folder is read only" if "closed" in path else None
    old = host.host()
    host.set_host(RO())
    try:
        run = job(base, "closed", [[a, 0, 5]])
        refused("nothing is done where the folder is read only", lambda: catchup.Passage(run).run(), "read only")
        check("... nothing written there", sorted(os.listdir(run)) == ["job.json"] and not os.path.exists(os.path.join(base, "logs", "closed")))
        run = job(base, "logs-ro", [[a, 0, 5]], logs=os.path.join(base, "closed-logs", "x"))
        refused("nor where the folder of the logs is", lambda: catchup.Passage(run).run(), "read only")
        check("... nothing written there either", sorted(os.listdir(run)) == ["job.json"] and not os.path.exists(os.path.join(base, "closed-logs")))
    finally:
        host.set_host(old)


def test_program(base, a):
    run = job(base, "program", [[a, 0, 30]])
    env = dict(os.environ, METEORLINK_CAMPAIGN_CONFIG=os.path.join(base, "config"), METEORLINK_CAMPAIGN_BASE=os.path.join(base, "nights"))
    p = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "tools", "catchup.py"), run], capture_output=True, text=True, env=env, timeout=120)
    check("tools/catchup.py RUN_FOLDER: code 0, and says what it did", p.returncode == 0 and "30 frames of 30 given" in p.stdout, (p.returncode, p.stdout, p.stderr))
    p = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "tools", "catchup.py"), run], capture_output=True, text=True, env=env, timeout=120)
    check("... a second time on the same folder: code 2, nothing done", p.returncode == 2 and "already" in p.stderr, (p.returncode, p.stderr))
    p = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "tools", "catchup.py")], capture_output=True, text=True, env=env, timeout=120)
    check("... without argument: its use, code 2", p.returncode == 2 and "RUN_FOLDER" in p.stderr, p.stderr)
    big = seg(os.path.join(base, "recprog"), "seg_20261218_132000.000000", 0, 3000)
    run = job(base, "killed", [[big, 0, 3000]])
    q = subprocess.Popen([sys.executable, "-B", os.path.join(ROOT, "tools", "catchup.py"), run], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         env=dict(env, FAKE_FMDT_SLOW="0.05"))
    t0 = time.monotonic()
    def rows():
        try:
            with open(os.path.join(run, "index.csv"), "rb") as f:
                return f.read().count(b"\n") - 1
        except OSError:
            return 0
    while rows() < 3 and time.monotonic() - t0 < 60:
        time.sleep(0.05)
    q.send_signal(signal.SIGTERM)
    rc = q.wait(30)
    st = json.load(open(os.path.join(run, "state.json")))
    check("SIGTERM: the program ends with code 1, its state says failed and how far it went", rc == 1 and st["state"] == "failed"
          and 0 < st["frames"] < 3000, (rc, st))
    time.sleep(0.5)
    left = subprocess.run(["ps", "-axww", "-o", "args"], capture_output=True, text=True).stdout
    check("... and no FMDT of it is left running (the list of the programs can tell)", "ps -axww" in left and os.path.join(base, "logs", "killed") not in left, "")


def main():
    base = tempfile.mkdtemp(prefix="ml-catchup-")
    try:
        a, b = test_passage(base)
        test_gray(base)
        test_failures(base, a, b)
        test_refusals(base, a)
        test_program(base, a)
    finally:
        shutil.rmtree(base, ignore_errors=True)
    print("\n%d checks, %d failed" % (N[0], len(FAILS)))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
