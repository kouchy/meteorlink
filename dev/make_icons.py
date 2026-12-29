"""The icons of the page installed as an application (static/ui/install): the drawing of the icon of the page
(<link rel=icon> of static/index.html), made into PNG files without any library.

    python3 dev/make_icons.py static/ui/install
"""
import math, struct, sys, zlib

BG, FG = (0x0b, 0x15, 0x30), (0xff, 0x9a, 0x3d)
LINES = [((35.6, 35.6), (14, 14)), ((47, 33), (34, 20)), ((33, 47), (20, 34))]
C, R, W = (42, 42), 9, 4.4

def seg(px, py, a, b):
    ax, ay = a; bx, by = b; dx, dy = bx - ax, by - ay
    t = max(0, min(1, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy)))
    return math.hypot(px - ax - t * dx, py - ay - t * dy)

def rrect(px, py, r):   # signed distance to the rounded square 0..64
    qx, qy = abs(px - 32) - (32 - r), abs(py - 32) - (32 - r)
    return math.hypot(max(qx, 0), max(qy, 0)) + min(max(qx, qy), 0) - r

def make(size, maskable):
    k = 64 / size; rows = []
    s, o = (0.72, 32 * (1 - 0.72)) if maskable else (1, 0)   # maskable: the drawing inside the safe zone, the ground to the edges
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            px, py = (x + .5) * k, (y + .5) * k
            ux, uy = (px - o) / s, (py - o) / s
            d = min(abs(math.hypot(ux - C[0], uy - C[1]) - R), *(seg(ux, uy, a, b) for a, b in LINES)) - W / 2
            f = max(0, min(1, .5 - d * s / k))                       # the stroke, one pixel of soft edge
            a = 1 if maskable else max(0, min(1, .5 - rrect(px, py, 14) / k))
            row += bytes(round(BG[i] + (FG[i] - BG[i]) * f) for i in range(3)) + bytes([round(255 * a)])
        rows.append(bytes(row))
    raw = zlib.compress(b"".join(rows), 9)
    ch = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
    return b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0)) + ch(b"IDAT", raw) + ch(b"IEND", b"")

out = sys.argv[1]
for name, size, m in [("icon-192.png", 192, False), ("icon-512.png", 512, False), ("icon-maskable-512.png", 512, True), ("icon-touch-180.png", 180, True)]:
    open(f"{out}/{name}", "wb").write(make(size, m))
