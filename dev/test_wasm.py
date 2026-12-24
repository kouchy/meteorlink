#!/usr/bin/env python3
"""Tests of static/app/vendor/zstd.wasm (dev/zstd_wasm), the module that unpacks the frames of the Viewer in the browser:
the grey image it makes of a compact form (frames.planes_of, zstd) is the one the levels give, for every shape of
frame; what is not a compact form is refused. Run in Node.js, which reads the module as a browser does.
python3 dev/test_wasm.py"""
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.dont_write_bytecode = True
import numpy as np  # noqa: E402
from meteorlink.recording import frames  # noqa: E402

CHECKS = [0, 0]
WASM = os.path.join(ROOT, "static", "app", "vendor", "zstd.wasm")

# argv: the module, then for each case its file, its pixels (0: only decompress) and where the result goes. One line
# per case: the size decompressed (or the error), then "image" / "refused". The cases run in order in ONE instance,
# small and large frames mixed: its buffers are made again when a larger frame comes.
NODE = r"""
const fs = require('fs'), a = process.argv.slice(1);   // (node -e: no script name)
WebAssembly.instantiate(fs.readFileSync(a[0])).then(({instance}) => {
  const x = instance.exports;
  for (let i = 1; i < a.length; i += 3) {
    const src = fs.readFileSync(a[i]), n = +a[i + 1], p = x.zd_in(src.length);
    new Uint8Array(x.memory.buffer, p, src.length).set(src);
    const size = x.zd_run(src.length);
    let said = String(size);
    if (size >= 0) {
      const q = x.zd_image(n);
      said += q ? ' image' : ' refused';
      if (q) fs.writeFileSync(a[i + 2], new Uint8Array(x.memory.buffer, q, 4 * n));
    }
    console.log(said);
  }
});
"""


def check(what, ok, detail=""):
    CHECKS[0] += 1
    CHECKS[1] += not ok
    print("  %s  %s%s" % ("ok  " if ok else "FAIL", what, (" -- " + str(detail)[:300]) if not ok and detail else ""))


def test_images(tmp, node):
    rng = np.random.default_rng(7)
    lut = bytes((v * 37 + 11) & 255 for v in range(256))
    sky = np.minimum(rng.poisson(1.5, (1200, 1920)), 255).astype(np.uint8)   # a dark sky: few values, few planes
    sky[600, 900:960] = 250
    shapes = [("a dark sky of 1920 x 1200", sky),
              ("13 x 7 pixels (not a whole number of bytes), every value", rng.integers(0, 256, (7, 13), dtype=np.uint8)),
              ("one pixel", np.array([[200]], np.uint8)),
              ("7 pixels, one bit plane", np.array([[0, 4, 4, 0, 4, 0, 4]], np.uint8)),
              ("an image all at 0: no plane at all", np.zeros((5, 9), np.uint8)),
              ("an image all at 255: the eight planes full", np.full((3, 8), 255, np.uint8)),
              ("only the top and the bottom bit", rng.choice(np.array([0, 1, 128, 129], np.uint8), (11, 17))),
              ("every value, 640 x 480", rng.integers(0, 256, (480, 640), dtype=np.uint8)),
              ("a dark sky again, after smaller and larger frames", sky[::2, ::2])]
    args, want = [], []
    for i, (what, img) in enumerate(shapes):
        p = os.path.join(tmp, "f%d" % i)
        with open(p, "wb") as f:
            f.write(frames.planes_of(img, lut, "zstd"))
        args += [p, str(img.size), p + ".out"]
        grey = np.frombuffer(lut, np.uint8)[img.ravel()]
        want.append(np.stack([grey, grey, grey, np.full(grey.size, 255, np.uint8)], 1).tobytes())
    # what is not the compact form of that many pixels
    good = os.path.join(tmp, "f1")
    raw = open(good, "rb").read()
    bad = {"the pixels of another size (one byte of each plane more)": (good, 13 * 7 + 6), "the pixels of another size (8 times fewer)": (good, 11),
           "no pixel": (good, 0), "more pixels than any image": (good, 0x7FFFFFFF)}
    other = {"a zstd frame that is not a compact form": frames.zstd.compress(b"x" * 300, 1), "a zstd frame too short for the levels": frames.zstd.compress(b"abc", 1),
             "a frame cut in the middle": raw[:len(raw) // 2], "bytes that are not zstd": b"not a frame at all, sorry"}
    for i, (what, data) in enumerate(other.items()):
        p = os.path.join(tmp, "o%d" % i)
        with open(p, "wb") as f:
            f.write(data)
        bad[what] = (p, 91)
    for j, (what, (p, n)) in enumerate(bad.items()):
        args += [p, str(n), os.path.join(tmp, "never%d" % j)]
    args += [os.path.join(tmp, "f1"), str(91), os.path.join(tmp, "f1.again")]   # after the refusals: still right
    r = subprocess.run([node, "-e", NODE, WASM] + args, capture_output=True, text=True, timeout=120)
    lines = r.stdout.split("\n")
    check("the module is read and run by Node.js", r.returncode == 0 and len(lines) >= len(shapes) + len(bad) + 1, r.stderr or r.stdout)
    if r.returncode:
        return
    for i, (what, img) in enumerate(shapes):
        got = open(os.path.join(tmp, "f%d.out" % i), "rb").read() if lines[i].endswith(" image") else None
        check("image: %s" % what, got == want[i], lines[i])
    for j, (what, (p, n)) in enumerate(bad.items()):
        line = lines[len(shapes) + j]
        ok = line.startswith("-") if "cut" in what or "not zstd" in what else line.endswith(" refused")
        check("refused: %s" % what, ok and not os.path.exists(os.path.join(tmp, "never%d" % j)), line)
    check("an image again after what was refused", open(os.path.join(tmp, "f1.again"), "rb").read() == want[1], lines[-2:])


node = shutil.which("node")
if not node or frames.zstd is None:
    print("  (not run: %s)" % ("Node.js is not installed" if not node else "no zstd module in this Python"))
else:
    with tempfile.TemporaryDirectory() as d:
        test_images(d, node)
print("%d checks, %d failed" % tuple(CHECKS))
sys.exit(1 if CHECKS[1] else 0)
