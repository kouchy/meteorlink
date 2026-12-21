"""What a video may show over the frames (video.py), as the viewer draws it: the labels of the ground truth (G1, G2...
in the colour of their class), the tracks FMDT found (T12, in its colour), and the UTC time of each frame. Shared by
MeteorLink Campaign and MeteorLink Catalog. Needs numpy (without it, no overlay is offered).

An object is a box around where it is in this frame (its first and last positions, the line between them followed
in time, as the viewer does), its name beside it, and a thin line from where it started. The text is a small bitmap
font of this module (no font file, no library): digits, capitals and a few signs.
"""

import importlib

WHAT = ("gt", "fmdt", "time")   # what may be drawn: the labels, the detections, the time

# the colours of the dark theme of the viewer (static/ui/tokens.css): the sky is dark
CLASS_RGB = {"meteor": (61, 220, 132), "false positive": (255, 107, 99), "plane": (176, 140, 255), "satellite": (63, 213, 232),
             "star": (255, 224, 102), "other": (255, 127, 198)}
FMDT_RGB = (255, 154, 61)
TEXT_RGB = (235, 238, 245)

# 5x7 glyphs: 7 rows of 5 dots ("#": lit)
_FONT = """
0 .###. #...# #..## #.#.# ##..# #...# .###.
1 ..#.. .##.. ..#.. ..#.. ..#.. ..#.. .###.
2 .###. #...# ....# ...#. ..#.. .#... #####
3 ####. ....# ....# .###. ....# ....# ####.
4 ...#. ..##. .#.#. #..#. ##### ...#. ...#.
5 ##### #.... ####. ....# ....# #...# .###.
6 ..##. .#... #.... ####. #...# #...# .###.
7 ##### ....# ...#. ..#.. .#... .#... .#...
8 .###. #...# #...# .###. #...# #...# .###.
9 .###. #...# #...# .#### ....# ...#. .##..
: ..... .##.. .##.. ..... .##.. .##.. .....
. ..... ..... ..... ..... ..... .##.. .##..
- ..... ..... ..... .###. ..... ..... .....
( ...#. ..#.. .#... .#... .#... ..#.. ...#.
) .#... ..#.. ...#. ...#. ...#. ..#.. .#...
/ ....# ...#. ...#. ..#.. .#... .#... #....
? .###. #...# ....# ...#. ..#.. ..... ..#..
# .#.#. .#.#. ##### .#.#. ##### .#.#. .#.#.
A .###. #...# #...# ##### #...# #...# #...#
B ####. #...# #...# ####. #...# #...# ####.
C .###. #...# #.... #.... #.... #...# .###.
D ####. #...# #...# #...# #...# #...# ####.
E ##### #.... #.... ####. #.... #.... #####
F ##### #.... #.... ####. #.... #.... #....
G .###. #...# #.... #.### #...# #...# .####
H #...# #...# #...# ##### #...# #...# #...#
I .###. ..#.. ..#.. ..#.. ..#.. ..#.. .###.
J ..### ...#. ...#. ...#. ...#. #..#. .##..
K #...# #..#. #.#.. ##... #.#.. #..#. #...#
L #.... #.... #.... #.... #.... #.... #####
M #...# ##.## #.#.# #.#.# #...# #...# #...#
N #...# ##..# #.#.# #..## #...# #...# #...#
O .###. #...# #...# #...# #...# #...# .###.
P ####. #...# #...# ####. #.... #.... #....
Q .###. #...# #...# #...# #.#.# #..#. .##.#
R ####. #...# #...# ####. #.#.. #..#. #...#
S .#### #.... #.... .###. ....# ....# ####.
T ##### ..#.. ..#.. ..#.. ..#.. ..#.. ..#..
U #...# #...# #...# #...# #...# #...# .###.
V #...# #...# #...# #...# #...# .#.#. ..#..
W #...# #...# #...# #.#.# #.#.# #.#.# .#.#.
X #...# #...# .#.#. ..#.. .#.#. #...# #...#
Y #...# #...# .#.#. ..#.. ..#.. ..#.. ..#..
Z ##### ....# ...#. ..#.. .#... #.... #####
"""
GLYPHS = {ln[0]: [[ch == "#" for ch in row] for row in ln[2:].split()] for ln in _FONT.strip().splitlines()}
GLYPHS[" "] = [[False] * 5 for _ in range(7)]


def available():
    try:
        importlib.import_module("numpy")
        return True
    except ImportError:
        return False


def parse(v):
    """The overlays asked ("gt,fmdt,time": any of WHAT, in any order) as a set; ValueError for anything else."""
    out = {x for x in (v or "").split(",") if x}
    if not out <= set(WHAT):
        raise ValueError("overlays: some of %s" % ", ".join(WHAT))
    return out


def objects(labels, tracks, what):
    """The objects to draw, from the labels of a session (markers: num, class, gbeg, gend, xbeg...) and its tracks
    (detected: tid, type, gbeg, gend, xbeg...): only those with their two points; FMDT's meteors only."""
    out = []
    pts = ("xbeg", "ybeg", "xend", "yend")
    if "gt" in what:
        for e in labels or []:
            if all(isinstance(e.get(k), (int, float)) for k in pts + ("gbeg", "gend")):
                out.append(dict({k: float(e[k]) for k in pts}, gbeg=int(e["gbeg"]), gend=int(e["gend"]),
                                name="G%s" % (e.get("num") or "?"), rgb=CLASS_RGB.get(e.get("class"), CLASS_RGB["other"])))
    if "fmdt" in what:
        for t in tracks or []:
            if t.get("type") == "meteor" and all(isinstance(t.get(k), (int, float)) for k in pts + ("gbeg", "gend")):
                out.append(dict({k: float(t[k]) for k in pts}, gbeg=int(t["gbeg"]), gend=int(t["gend"]),
                                name="T%s" % t.get("tid", "?"), rgb=FMDT_RGB))
    return out


def text(img, s, x, y, rgb, k=1, back=None):
    """Write s at (x, y) (top left), k pixels per dot; back: a dark box under it first (the time)."""
    s = s.upper()
    w, h = len(s) * 6 * k, 7 * k
    H, W = img.shape[:2]
    if back is not None:
        x0, y0, x1, y1 = max(0, x - 2 * k), max(0, y - 2 * k), min(W, x + w + k), min(H, y + h + 2 * k)
        if x1 > x0 and y1 > y0:
            img[y0:y1, x0:x1] = (img[y0:y1, x0:x1] * 0.35).astype(img.dtype)
    for n, ch in enumerate(s):
        g = GLYPHS.get(ch, GLYPHS["?"])
        for i in range(7):
            for j in range(5):
                if g[i][j]:
                    yy, xx = y + i * k, x + (n * 6 + j) * k
                    if 0 <= yy and yy + k <= H and 0 <= xx and xx + k <= W:
                        img[yy:yy + k, xx:xx + k] = rgb


def _line(img, x0, y0, x1, y1, rgb, t=1):
    import numpy as np
    H, W = img.shape[:2]
    n = int(max(abs(x1 - x0), abs(y1 - y0))) + 1
    xs, ys = np.linspace(x0, x1, n).round().astype(int), np.linspace(y0, y1, n).round().astype(int)
    for d in range(t):
        ok = (xs + d >= 0) & (xs + d < W) & (ys >= 0) & (ys < H)
        img[ys[ok], xs[ok] + d] = rgb


def _box(img, cx, cy, r, rgb, t):
    H, W = img.shape[:2]
    x0, x1, y0, y1 = int(round(cx - r)), int(round(cx + r)), int(round(cy - r)), int(round(cy + r))
    for (a, b, c, d) in ((x0, y0, x1, y0), (x0, y1, x1, y1), (x0, y0, x0, y1), (x1, y0, x1, y1)):
        ya, yb, xa, xb = max(0, min(b, d)), min(H, max(b, d) + t), max(0, min(a, c)), min(W, max(a, c) + t)
        if ya < yb and xa < xb:
            img[ya:yb, xa:xb] = rgb


def draw(img, g, objs, crop, f, utc=None):
    """Draw on img (rows x columns x 3, uint8: frame g as it goes in the video, cropped at crop = (x, y) of the camera
    and reduced f times) the objects seen in frame g, and the time when utc is a text."""
    W = img.shape[1]
    k = 2 if W >= 900 else 1
    t = 2 if W >= 900 else 1
    r = 7 * k + 2
    X = lambda v: (v - crop[0]) / f
    Y = lambda v: (v - crop[1]) / f
    for o in objs:
        if not o["gbeg"] <= g <= o["gend"]:
            continue
        a = (g - o["gbeg"]) / max(1, o["gend"] - o["gbeg"])
        cx, cy = X(o["xbeg"] + a * (o["xend"] - o["xbeg"])), Y(o["ybeg"] + a * (o["yend"] - o["ybeg"]))
        dim = tuple(int(c * 0.55) for c in o["rgb"])
        _line(img, X(o["xbeg"]), Y(o["ybeg"]), cx, cy, dim, 1)   # where it went since its first frame
        _box(img, cx, cy, r, o["rgb"], t)
        text(img, o["name"], int(cx + r + 3 * k), int(cy - r), o["rgb"], k)
    if utc:
        text(img, utc, 6 * k, img.shape[0] - 7 * k - 6 * k, TEXT_RGB, k, back=True)
