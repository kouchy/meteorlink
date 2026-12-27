#!/usr/bin/env python3
"""Tests of the .logz files (per-frame logs of FMDT): python3 dev/test_logz.py"""
import atexit
import hashlib
import os
import random
import shutil
import subprocess
import sys
import tempfile
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from meteorlink.recording import logz  # noqa: E402

CHECKS = [0, 0]


def check(what, ok, detail=""):
    CHECKS[0] += 1
    CHECKS[1] += not ok
    print("  %s  %s%s" % ("ok  " if ok else "FAIL", what, (" -- " + str(detail)[:300]) if not ok and detail else ""))


def refused(what, fn, word):
    try:
        fn()
        check(what, False, "accepted")
    except logz.LogzError as e:
        check(what, word in str(e), e)


def make_logs(folder, frames, seed=1):
    """A folder of frame logs as FMDT writes them (text that repeats from a frame to the next)."""
    rnd = random.Random(seed)
    os.makedirs(folder)
    head = "# Frame n°%05d (t-1) -- Regions of interest (RoI) [%d]:\n# ------||----------------||---------\n"
    for n in frames:
        rois = rnd.randrange(0, 12)
        body = "".join("%7d ||    - |       - || %4d | %4d |\n" % (i + 1, rnd.randrange(1920), rnd.randrange(1200)) for i in range(rois))
        with open(os.path.join(folder, logz.file_name(n)), "wb") as f:
            f.write((head % (max(0, n - 1), rois) + body).encode())


def fingerprint(folder):
    out = {}
    for n in sorted(os.listdir(folder)):
        p = os.path.join(folder, n)
        with open(p, "rb") as f:
            out[n] = (hashlib.sha256(f.read()).hexdigest(), os.stat(p).st_mtime_ns)
    return out


HOME = tempfile.mkdtemp(prefix="logz_home_")   # (the tool asks the folders of the nights of its account: none here)
atexit.register(shutil.rmtree, HOME, ignore_errors=True)
ENV = {k: v for k, v in os.environ.items() if k not in ("XDG_CONFIG_HOME", "METEORLINK_CAMPAIGN_CONFIG", "METEORLINK_CAMPAIGN_BASE")}
ENV["HOME"] = HOME


def cli(*args):
    return subprocess.run([sys.executable, "-B", os.path.join(ROOT, "tools/logz.py")] + list(args), capture_output=True, text=True, env=ENV)


def test_roundtrip(tmp):
    print("pack, read, unpack")
    frames = list(range(0, 1300)) + list(range(1400, 1437)) + [99998, 99999, 100000, 1000001]   # a gap, names of 5, 6 and 7 digits
    src = os.path.join(tmp, "log")
    make_logs(src, frames)
    open(os.path.join(src, logz.file_name(700)), "wb").close()   # an empty file is a file
    before = fingerprint(src)
    dst = os.path.join(tmp, "frame_logs.logz")
    n, raw, size = logz.pack(src, dst)
    check("every file packed", n == len(frames) and raw == sum(os.path.getsize(os.path.join(src, f)) for f in os.listdir(src)))
    check("smaller than the texts (ratio %.1f)" % (raw / size), size * 5 < raw)
    check("no temporary file left", os.listdir(tmp) == sorted(["log", "frame_logs.logz"]) or sorted(os.listdir(tmp)) == ["frame_logs.logz", "log"])
    r = logz.Reader(dst)
    check("closed file: index and footer read", r.complete and r.frames == len(frames) and len(r.blocks) == -(-len(frames) // 250))
    ok = all(r.read(n) == open(os.path.join(src, logz.file_name(n)), "rb").read() for n in random.Random(2).sample(frames, 200) + [0, 700, 1000001])
    check("any frame read alone gives the bytes of its file", ok)
    check("a frame without log: None (in a gap, before, after)", r.read(1350) is None and r.read(5000000) is None and r.read(1299) is not None)
    check("frames come back in order", [n for n, _ in r] == frames)
    check("verify agrees", logz.verify(dst, src) == len(frames))
    out = os.path.join(tmp, "back")
    logz.unpack(dst, out)
    check("unpack gives the same names and the same bytes", {k: v[0] for k, v in fingerprint(out).items()} == {k: v[0] for k, v in before.items()})
    check("the log folder is untouched (names, bytes, dates)", fingerprint(src) == before)
    refused("packing over an existing file", lambda: logz.pack(src, dst), "exists")
    try:
        logz.unpack(dst, out)
        check("unpacking into an existing folder is refused", False)
    except OSError:
        check("unpacking into an existing folder is refused", True)


def test_differences(tmp):
    print("verify sees every difference")
    src = os.path.join(tmp, "log")
    make_logs(src, range(600))
    dst = os.path.join(tmp, "a.logz")
    logz.pack(src, dst)
    p = os.path.join(src, logz.file_name(300))
    data = open(p, "rb").read()
    open(p, "wb").write(data[:-2] + b"X\n")
    refused("one byte changed in one file", lambda: logz.verify(dst, src), "frame 300 differs")
    open(p, "wb").write(data)
    aside = os.path.join(tmp, "aside")
    os.rename(p, aside)
    refused("one file missing in the folder", lambda: logz.verify(dst, src), "frame 300")
    os.rename(aside, p)
    make_logs(os.path.join(tmp, "more"), [600])
    os.rename(os.path.join(tmp, "more", logz.file_name(600)), os.path.join(src, logz.file_name(600)))
    refused("one file more in the folder", lambda: logz.verify(dst, src), "601 files")
    os.remove(os.path.join(src, logz.file_name(600)))
    check("back to identical", logz.verify(dst, src) == 600)
    for name in ("notes.md", "0001.txt", "000001.txt", "00001.txt.bak"):
        open(os.path.join(src, name), "w").close()
        refused("a folder holding %s is refused (it could not be given back)" % name, lambda: logz.pack(src, os.path.join(tmp, "b.logz")), "not a frame log")
        os.remove(os.path.join(src, name))
    check("nothing written by the refusals", not os.path.exists(os.path.join(tmp, "b.logz")) and not os.path.exists(os.path.join(tmp, "b.logz.part")))


def test_damage(tmp):
    print("cut and damaged files")
    src = os.path.join(tmp, "log")
    make_logs(src, range(1000))
    full = os.path.join(tmp, "full.logz")
    logz.pack(src, full, block_frames=100)
    data = open(full, "rb").read()
    r = logz.Reader(full)
    # no footer, as after a crash: whole blocks are read
    cut = os.path.join(tmp, "cut.logz")
    open(cut, "wb").write(data[:r.blocks[7][0] + 40])
    c = logz.Reader(cut)
    check("a file cut in block 7: the 7 blocks before are read", not c.complete and c.frames == 700 and c.read(699) == r.read(699) and c.read(700) is None)
    refused("verify refuses a file without footer", lambda: logz.verify(cut, src), "no footer")
    # a growing file: refresh sees the new blocks
    grow = os.path.join(tmp, "grow.logz")
    w = logz.Writer(grow, block_frames=100)
    for n in range(250):
        w.write(n, r.read(n))
    g = logz.Reader(grow)
    check("a file being written: the full blocks are read", g.frames == 200 and not g.complete)
    for n in range(250, 420):
        w.write(n, r.read(n))
    g.refresh()
    check("refresh sees the blocks written since", g.frames == 400 and g.read(399) == r.read(399))
    w.close()
    g.refresh()
    check("once closed: complete", g.complete and g.frames == 420)
    refused("frames out of order are refused by the writer", lambda: logz.Writer(os.path.join(tmp, "o.logz")).write(5, b"") or logz.Writer(os.path.join(tmp, "o2.logz")).write(-1, b""), "out of range")
    w2 = logz.Writer(os.path.join(tmp, "o3.logz"))
    w2.write(5, b"a")
    refused("the same frame twice is refused", lambda: w2.write(5, b"b"), "increasing order")
    w2.close()
    # one byte changed in a payload
    bad = os.path.join(tmp, "bad.logz")
    at = r.blocks[3][0] + logz.BLOCK.size + 20
    open(bad, "wb").write(data[:at] + bytes([data[at] ^ 0x55]) + data[at + 1:])
    b = logz.Reader(bad)
    try:
        b.read(350)
        check("a damaged block is refused, not returned", False)
    except logz.LogzError:
        check("a damaged block is refused, not returned", True)
    check("the other blocks are still read", b.read(250) == r.read(250) and b.read(450) == r.read(450))
    for name, blob in (("empty", b""), ("text", b"hello\n" * 20), ("version", data[:8] + b"\x09\x00" + data[10:])):
        p = os.path.join(tmp, name)
        open(p, "wb").write(blob)
        refused("not a .logz (%s)" % name, lambda: logz.Reader(p), "")
    check("crc is the one of zlib", zlib.crc32(b"123456789") == 0xCBF43926)


def test_cli(tmp):
    print("command line")
    src = os.path.join(tmp, "log")
    make_logs(src, range(520))
    dst = os.path.join(tmp, "x.logz")
    r = cli("pack", src, "--out", dst)
    check("pack", r.returncode == 0 and "520 frames" in r.stdout, r.stderr)
    r = cli("pack", src, "--out", dst)
    check("pack again: refused, exit 1", r.returncode == 1 and "exists" in r.stderr)
    r = cli("verify", dst, "--against", src)
    check("verify", r.returncode == 0 and "identical" in r.stdout, r.stderr)
    r = cli("info", dst)
    check("info", r.returncode == 0 and "520 frames in 3 blocks" in r.stdout and "closed" in r.stdout, r.stdout + r.stderr)
    r = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "tools/logz.py"), "cat", dst, "77"], capture_output=True, env=ENV)
    check("cat prints the file of the frame", r.stdout == open(os.path.join(src, "00077.txt"), "rb").read())
    check("cat of a frame without log: exit 1", cli("cat", dst, "9999").returncode == 1)
    out = os.path.join(tmp, "out")
    r = cli("unpack", dst, "--out", out)
    check("unpack", r.returncode == 0 and len(os.listdir(out)) == 520, r.stderr)


def test_night(tmp):
    print("a whole night")
    logs, night, copy = os.path.join(tmp, "internal"), os.path.join(tmp, "night"), os.path.join(tmp, "night_zstd")
    for i, run in enumerate(("20261213_174951_run_1", "20261213_174951_run_2", "20261214_054903_run_1")):
        make_logs(os.path.join(logs, run, "log"), range(300 + 40 * i), seed=i)
        for n in (night, copy):
            os.makedirs(os.path.join(n, "fmdt", run))
            with open(os.path.join(n, "fmdt", run, "log_path.txt"), "w") as f:
                f.write(os.path.join(logs, run, "log") + "\n")
    os.makedirs(os.path.join(night, "fmdt", "20261214_060000_run_1"))   # a run without logs
    with open(os.path.join(night, "fmdt", "20261214_060000_run_1", "log_path.txt"), "w") as f:
        f.write(os.path.join(logs, "gone", "log") + "\n")
    before = {r: fingerprint(os.path.join(logs, r, "log")) for r in os.listdir(logs)}
    r = cli("pack-night", night, "--quiet-s", "0", "--dry-run")
    check("dry run: says what it would do, writes nothing", r.returncode == 0 and r.stdout.count("would pack") == 3
          and not any(f.endswith(".logz") for _, _, fs in os.walk(night) for f in fs), r.stdout + r.stderr)
    r = cli("pack-night", night, "--quiet-s", "0", "--jobs", "2")
    made = sorted(os.path.relpath(os.path.join(d, f), night) for d, _, fs in os.walk(night) for f in fs if not f.endswith("log_path.txt"))
    check("one frame_logs.logz per run, in its folder, verified", r.returncode == 0 and r.stdout.count("verified") == 3 and len(made) == 3
          and all(m.endswith(os.path.join("", "frame_logs.logz")) for m in made), r.stdout + r.stderr)
    check("a run whose log folder is gone is skipped, not an error", "skip 20261214_060000_run_1" in r.stdout)
    r = cli("pack-night", night, "--quiet-s", "0")
    check("run again: nothing rewritten, verified again", r.returncode == 0 and r.stdout.count("already there, verified again") == 3, r.stdout)
    r = cli("pack-night", night, "--quiet-s", "0", "--out", copy)
    check("--out writes in another copy of the night", r.returncode == 0 and os.path.isfile(os.path.join(copy, "fmdt", "20261213_174951_run_2", "frame_logs.logz")), r.stdout + r.stderr)
    check("the log folders are untouched", before == {r: fingerprint(os.path.join(logs, r, "log")) for r in os.listdir(logs)})
    # --remove-logs: what the night runner asks. Only the frame logs a .logz was just verified against are removed.
    r = cli("pack-night", night, "--quiet-s", "0", "--remove-logs", "--dry-run")
    r2 = cli("pack-night", night, "--quiet-s", "0", "--remove-logs", "--out", copy)
    check("--remove-logs is refused with --dry-run and with --out: nothing removed", r.returncode != 0 and r2.returncode != 0
          and before == {x: fingerprint(os.path.join(logs, x, "log")) for x in os.listdir(logs)}, r.stdout + r.stderr + r2.stderr)
    bad = os.path.join(logs, "20261213_174951_run_2", "log")
    with open(os.path.join(bad, logz.file_name(5)), "ab") as f:   # a frame log that is not what was packed
        f.write(b"changed since\n")
    stray = os.path.join(logs, "20261214_054903_run_1", "notes.txt")   # beside a log folder: not a frame log, not ours
    open(stray, "w").close()
    r = cli("pack-night", night, "--quiet-s", "0", "--remove-logs")
    left = sorted(os.listdir(logs))
    check("the runs verified lose their frame logs and their empty folders; a run that differs keeps everything, and fails",
          r.returncode == 1 and r.stdout.count("frame logs removed") == 2 and "FAIL 20261213_174951_run_2" in r.stdout
          and left == ["20261213_174951_run_2", "20261214_054903_run_1"] and len(os.listdir(bad)) == 340
          and os.listdir(os.path.join(logs, "20261214_054903_run_1")) == ["notes.txt"], (left, r.stdout + r.stderr))
    check("the folder of the logs itself, shared by the runs, is kept", os.path.isdir(logs))
    z = logz.Reader(os.path.join(night, "fmdt", "20261213_174951_run_1", "frame_logs.logz"))
    check("the packed logs are whole after the removal", z.complete and z.frames == 300 and z.read(299) is not None)
    r = cli("pack-night", night, "--quiet-s", "0", "--remove-logs")
    check("run again: the runs whose logs are gone are skipped, the one that differs still fails and still keeps its logs",
          r.returncode == 1 and r.stdout.count("skip") == 3 and len(os.listdir(bad)) == 340, r.stdout + r.stderr)
    extra = os.path.join(logs, "x_run_1", "log")
    make_logs(extra, range(20), seed=9)
    open(os.path.join(extra, "core"), "w").close()   # a file that is not a frame log, in the log folder
    os.makedirs(os.path.join(night, "fmdt", "x_run_1"))
    with open(os.path.join(night, "fmdt", "x_run_1", "log_path.txt"), "w") as f:
        f.write(extra + "\n")
    r = cli("pack-night", night, "--quiet-s", "0", "--remove-logs", "--run", "x_run_1")
    check("a log folder that holds another file: not packed, nothing removed", r.returncode == 1 and len(os.listdir(extra)) == 21, r.stdout + r.stderr)


def test_remove(tmp):
    """What --remove-logs never removes: a file that was not compared, one that changed since, the logs of a run that
    FMDT still writes. And what it finishes: a removal that was cut short."""
    import time
    logs, night = os.path.join(tmp, "logs"), os.path.join(tmp, "night")

    def run(name, frames=40):
        folder = os.path.join(logs, name, "log")
        make_logs(folder, range(frames), seed=len(name))
        os.makedirs(os.path.join(night, "fmdt", name))
        with open(os.path.join(night, "fmdt", name, "log_path.txt"), "w") as f:
            f.write(folder + "\n")
        return folder, os.path.join(night, "fmdt", name, "frame_logs.logz")

    def remove(name, *more):
        return cli("pack-night", night, "--remove-logs", "--run", name, *more)

    # a file that comes, and one that changes, between the verification and the removal
    folder, z = run("a_run_1")
    logz.pack(folder, z)
    seen = {}
    logz.verify(z, folder, seen)
    with open(os.path.join(folder, logz.file_name(40)), "wb") as f:
        f.write(b"came after\n")
    with open(os.path.join(folder, logz.file_name(30)), "ab") as f:
        f.write(b"grew after\n")
    refused("a file that changed since it was verified", lambda: logz.remove_logs(folder, seen, "a_run_1"), "changed since")
    check("... is kept with those after it, and the one that came", sorted(os.listdir(folder)) == [logz.file_name(k) for k in range(30, 41)])
    seen.pop(30)
    for k in range(31, 40):
        seen.pop(k)
    refused("a file that came since the verification", lambda: logz.remove_logs(folder, seen, "a_run_1"), "came since")
    check("... every file that was not compared is kept, and the folder", sorted(os.listdir(folder)) == [logz.file_name(k) for k in range(30, 41)])
    # a removal cut short: the .logz is there, some frame logs too; the next packing ends it
    folder, z = run("b_run_1")
    logz.pack(folder, z)
    for k in range(15):
        os.remove(os.path.join(folder, logz.file_name(k)))
    r = cli("pack-night", night, "--quiet-s", "0", "--run", "b_run_1")
    check("some frame logs gone, without --remove-logs: said, nothing removed", r.returncode == 1 and len(os.listdir(folder)) == 25, r.stdout)
    with open(os.path.join(folder, logz.file_name(20)), "ab") as f:
        f.write(b"x")
    r = remove("b_run_1", "--quiet-s", "0")
    check("a removal cut short, and a file left that differs: fails, nothing removed", r.returncode == 1 and len(os.listdir(folder)) == 25, r.stdout)
    with open(os.path.join(folder, logz.file_name(20)), "wb") as f:
        f.write(logz.Reader(z).read(20))
    r = remove("b_run_1", "--quiet-s", "0")
    check("a removal cut short: ended by the next packing, the folder of the run removed",
          r.returncode == 0 and "25 frame logs removed" in r.stdout and not os.path.exists(os.path.dirname(folder)) and os.path.isdir(logs), r.stdout + r.stderr)
    check("... the packed logs whole", logz.Reader(z).frames == 40)
    # a run that FMDT still writes
    folder, z = run("c_run_1")
    soon = time.time() + 3600
    os.utime(os.path.join(folder, logz.file_name(39)), (soon, soon))   # (its last frame log is never old enough)
    t = time.time()
    r = remove("c_run_1", "--quiet-s", "1")
    check("a run whose frame logs are still written: not packed, nothing removed (waited for %.0f s)" % (time.time() - t),
          r.returncode == 1 and "still writes" in r.stdout and not os.path.exists(z) and len(os.listdir(folder)) == 40, r.stdout + r.stderr)
    rd = os.path.dirname(z)
    check("a run has ended: its last frame log is old", not logz.run_over(rd, folder, 60) and logz.run_over(run("d_run_1")[1][:-16], os.path.join(logs, "d_run_1", "log"), 0))
    with open(os.path.join(rd, "tracks.txt"), "w") as f:
        f.write("# header\n")
    check("... not when tracks.txt has only its header", not logz.run_over(rd, folder, 60))
    os.makedirs(os.path.join(night, "fmdt", "c_run_2"))
    check("... or the next run of the launch exists", logz.run_over(rd, folder, 60))
    os.rmdir(os.path.join(night, "fmdt", "c_run_2"))
    with open(os.path.join(rd, "tracks.txt"), "a") as f:
        f.write("# Tracks statistics:\n# End of the program, exiting.\n")
    check("... or FMDT wrote its closing lines", logz.run_over(rd, folder, 60))
    r = remove("c_run_1")
    check("then it is packed and its frame logs removed", r.returncode == 0 and "40 frame logs removed" in r.stdout and os.path.isfile(z)
          and not os.path.exists(folder), r.stdout + r.stderr)
    # one packing at a time per run
    import fcntl
    folder, z = run("f_run_1")
    fd = os.open(folder, os.O_RDONLY)
    fcntl.flock(fd, fcntl.LOCK_EX)
    r = remove("f_run_1", "--quiet-s", "0")
    check("a run another packing is at: skipped, nothing written, nothing removed",
          r.returncode == 0 and "another packing is at this run" in r.stdout and not os.path.exists(z) and len(os.listdir(folder)) == 40, r.stdout + r.stderr)
    os.close(fd)
    open(z + ".part", "wb").close()   # the temporary file of another packing
    r = remove("f_run_1", "--quiet-s", "0")
    check("the temporary file of another packing is not removed, and the run fails", r.returncode == 1 and os.path.exists(z + ".part")
          and len(os.listdir(folder)) == 40, r.stdout + r.stderr)
    os.remove(z + ".part")
    r = cli("pack-night", night, "--run", "f_run_1")
    check("by hand, without --remove-logs: a run that may still be written is skipped, not packed", r.returncode == 0 and "packed later" in r.stdout
          and not os.path.exists(z), r.stdout + r.stderr)
    # a run that was killed, the last of its launch: once packed it has ended for the Viewer, which reads the packed logs
    from meteorlink.recording import replay
    rd = os.path.dirname(z)
    check("a run without closing line nor next run has not ended", not replay.run_ended(rd) and not logz.closed(z))
    r = remove("f_run_1", "--quiet-s", "0")
    with open(z, "rb") as f:
        whole = f.read()
    with open(z + ".cut", "wb") as f:
        f.write(whole[:-9])
    check("... packed, it has: its packed logs are closed (a file that is cut is not)", r.returncode == 0 and replay.run_ended(rd) and logz.closed(z)
          and not logz.closed(z + ".cut") and not logz.closed(z + ".none"), r.stdout + r.stderr)
    os.remove(z + ".cut")
    # a log folder that is not under a folder named as the run: only the log folder goes
    odd = os.path.join(tmp, "elsewhere", "kept", "log")
    make_logs(odd, range(10), seed=3)
    os.makedirs(os.path.join(night, "fmdt", "e_run_1"))
    with open(os.path.join(night, "fmdt", "e_run_1", "log_path.txt"), "w") as f:
        f.write(odd + "\n")
    r = remove("e_run_1", "--quiet-s", "0")
    check("nothing above the log folder is removed when it is not the folder of the run", r.returncode == 0 and os.listdir(os.path.dirname(odd)) == [], r.stdout)
    # the empty folders above the run: those of the camera and of the night, inside fmdt_logs only, never fmdt_logs
    wrong = []
    for k, (parts, kept) in enumerate(((["fmdt_logs", "2031-01-01", "cam", "r_run_1", "log"], "fmdt_logs"), (["fmdt_logs", "out", "r_run_1", "log"], "fmdt_logs"),
                                       (["a", "b", "c", "r_run_1", "log"], "c"), (["x", "fmdt_logs", "n", "c", "d", "r_run_1", "log"], "d"),
                                       (["fmdt_logs", "r_run_1", "log"], "fmdt_logs"), (["fmdt_logs", "n", "cam", "other", "log"], "other"))):
        f = os.path.join(tmp, "up%d" % k, *parts)
        make_logs(f, range(3))
        seen = {}
        for n in range(3):
            st = os.stat(os.path.join(f, logz.file_name(n)))
            seen[n] = (st.st_size, st.st_mtime_ns)
        logz.remove_logs(f, seen, "r_run_1")
        while not os.path.isdir(f):
            f = os.path.dirname(f)
        if os.path.basename(f) != kept:
            wrong.append((parts, os.path.basename(f)))
    check("the empty folders of the run, of the camera and of the night go; fmdt_logs stays, and anything outside it", not wrong, wrong)
    two = os.path.join(tmp, "two", "fmdt_logs", "n", "cam")
    make_logs(os.path.join(two, "r_run_1", "log"), range(2))
    make_logs(os.path.join(two, "r_run_2", "log"), range(2))
    seen = {n: (os.stat(os.path.join(two, "r_run_1", "log", logz.file_name(n))).st_size, os.stat(os.path.join(two, "r_run_1", "log", logz.file_name(n))).st_mtime_ns) for n in range(2)}
    logz.remove_logs(os.path.join(two, "r_run_1", "log"), seen, "r_run_1")
    check("the folder of a camera that holds another run stays", os.listdir(two) == ["r_run_2"] and len(os.listdir(os.path.join(two, "r_run_2", "log"))) == 2)


def main():
    for t in (test_roundtrip, test_differences, test_damage, test_cli, test_night, test_remove):
        with tempfile.TemporaryDirectory(prefix="logz_test_") as tmp:
            t(tmp)
    print("%d checks, %d failed" % tuple(CHECKS))
    return 1 if CHECKS[1] else 0


if __name__ == "__main__":
    sys.exit(main())
