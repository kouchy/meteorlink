#!/usr/bin/env python3
"""Tests of the .logz files (per-frame logs of FMDT): python3 dev/test_logz.py"""
import hashlib
import os
import random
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


def cli(*args):
    return subprocess.run([sys.executable, "-B", os.path.join(ROOT, "tools/logz.py")] + list(args), capture_output=True, text=True)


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
    r = subprocess.run([sys.executable, "-B", os.path.join(ROOT, "tools/logz.py"), "cat", dst, "77"], capture_output=True)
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
    r = cli("pack-night", night, "--dry-run")
    check("dry run: says what it would do, writes nothing", r.returncode == 0 and r.stdout.count("would pack") == 3
          and not any(f.endswith(".logz") for _, _, fs in os.walk(night) for f in fs), r.stdout + r.stderr)
    r = cli("pack-night", night, "--jobs", "2")
    made = sorted(os.path.relpath(os.path.join(d, f), night) for d, _, fs in os.walk(night) for f in fs if not f.endswith("log_path.txt"))
    check("one frame_logs.logz per run, in its folder, verified", r.returncode == 0 and r.stdout.count("verified") == 3 and len(made) == 3
          and all(m.endswith(os.path.join("", "frame_logs.logz")) for m in made), r.stdout + r.stderr)
    check("a run whose log folder is gone is skipped, not an error", "skip 20261214_060000_run_1" in r.stdout)
    r = cli("pack-night", night)
    check("run again: nothing rewritten, verified again", r.returncode == 0 and r.stdout.count("already there, verified again") == 3, r.stdout)
    r = cli("pack-night", night, "--out", copy)
    check("--out writes in another copy of the night", r.returncode == 0 and os.path.isfile(os.path.join(copy, "fmdt", "20261213_174951_run_2", "frame_logs.logz")), r.stdout + r.stderr)
    check("the log folders are untouched", before == {r: fingerprint(os.path.join(logs, r, "log")) for r in os.listdir(logs)})


def main():
    for t in (test_roundtrip, test_differences, test_damage, test_cli, test_night):
        with tempfile.TemporaryDirectory(prefix="logz_test_") as tmp:
            t(tmp)
    print("%d checks, %d failed" % tuple(CHECKS))
    return 1 if CHECKS[1] else 0


if __name__ == "__main__":
    sys.exit(main())
