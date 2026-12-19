"""Natural Earth ne_110m_land.shp (polygons, lon/lat WGS84) -> static/catalog/world.js: rings of [lon, lat] rounded to 0.1 degree.

The land drawn under the grid of the map of MeteorLink Catalog when the site has no tiles. To make it again:
    curl -LO https://naciscdn.org/naturalearth/110m/physical/ne_110m_land.zip   (public domain, ~70 kB)
    unzip ne_110m_land.zip -d ne && python3 -I dev/world_map.py ne/ne_110m_land.shp static/catalog/world.js
The file is read as a binary format here (no library): a shapefile of polygons."""
import json, struct, sys
shp, out = sys.argv[1], sys.argv[2]
data = open(shp, "rb").read()
assert struct.unpack(">i", data[:4])[0] == 9994
rings, pos = [], 100
while pos < len(data):
    num, length = struct.unpack(">ii", data[pos:pos + 8])
    rec = data[pos + 8: pos + 8 + length * 2]
    pos += 8 + length * 2
    st = struct.unpack("<i", rec[:4])[0]
    if st == 0:
        continue
    assert st == 5, st   # polygon
    nparts, npts = struct.unpack("<ii", rec[36:44])
    parts = list(struct.unpack("<%di" % nparts, rec[44:44 + 4 * nparts])) + [npts]
    pts = struct.unpack("<%dd" % (2 * npts), rec[44 + 4 * nparts: 44 + 4 * nparts + 16 * npts])
    for a, b in zip(parts, parts[1:]):
        ring, last = [], None
        for i in range(a, b):
            p = (round(pts[2 * i], 1), round(pts[2 * i + 1], 1))
            if p != last:
                ring += [p[0], p[1]]
                last = p
        if len(ring) >= 8:
            rings.append(ring)
n = sum(len(r) // 2 for r in rings)
txt = json.dumps(rings, separators=(",", ":"))
with open(out, "w") as f:
    f.write("// The land of the world, for the map of the places when the site has no tiles: Natural Earth 1:110m land\n"
            "// (version 4.1.0, public domain, https://www.naturalearthdata.com), rings of lon, lat (degrees WGS84) rounded\n"
            "// to 0.1 degree, made by dev/world_map.py. %d rings, %d points.\n" % (len(rings), n))
    f.write("export const LAND = %s;\n" % txt)
print(len(rings), "rings", n, "points", len(txt), "bytes")
