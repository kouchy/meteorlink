#!/usr/bin/env python3
"""Tests of the reader of RMS (meteorlink/recording/formats/rms.py), on a night made up by dev/rms_fixture.py in the
layout of RMS. Plain python3, no pytest; the files are written in a temporary folder.

    python3 dev/test_rms.py
"""

import hashlib
import os
import shutil
import sys
import tempfile
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rms_fixture                                   # noqa: E402
from meteorlink.recording import formats                # noqa: E402
from meteorlink.recording.formats import rms            # noqa: E402

FAILS = []
N = [0]


def check(what, ok, detail=""):
    N[0] += 1
    if not ok:
        FAILS.append(what)
        print("FAIL", what, detail)


def tree(folder):
    h = hashlib.sha256()
    for n in sorted(os.listdir(folder)):
        p = os.path.join(folder, n)
        h.update(n.encode() + open(p, "rb").read() + str(os.stat(p).st_mtime_ns).encode())
    return h.hexdigest()


def get(base, path):
    import urllib.error
    import urllib.request
    try:
        r = urllib.request.urlopen(base + path, timeout=20)
    except urllib.error.HTTPError as e:
        r = e
    return r.code if hasattr(r, "code") else r.status, dict(r.headers), r.read()


def site(tmp, folder, made, before):
    """An RMS dataset in a catalog: listed, its files served, its thumbnail its summary; the viewer shows its frames
    and the meteors of RMS (recording/rmsnight.py); no extract (its files are the data)."""
    import json
    import threading
    from http.server import ThreadingHTTPServer
    from meteorlink.catalog import web
    cat = os.path.join(tmp, "catalog")
    os.makedirs(os.path.join(cat, "datasets"))
    with open(os.path.join(cat, "catalog.toml"), "w") as f:
        f.write('title = "RMS test"\ndata_roots = ["%s"]\nsummary = "x"\n' % os.path.join(tmp, "data"))
    with open(os.path.join(cat, "datasets", "rms-a.toml"), "w") as f:
        f.write('title = "An RMS station"\nformat = "rms-ff"\npath = "."\nplatform = "ground"\nlicense = "CC-BY-4.0"\nowners = ["tests"]\n'
                '[[sessions]]\nid = "n13"\npath = "%s"\n' % os.path.basename(folder))
    import subprocess
    root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
    r0 = subprocess.run([sys.executable, os.path.join(root, "catalog.py"), "fingerprint", cat], capture_output=True, text=True)
    check("site: catalog.py fingerprint reads the RMS dataset", r0.returncode == 0, r0.stdout + r0.stderr)
    r = subprocess.run([sys.executable, os.path.join(root, "catalog.py"), "index", cat], capture_output=True, text=True)
    check("site: catalog.py index reads the RMS dataset", r.returncode == 0 and "rms-a/n13: 1280 frames" in r.stdout, r.stdout + r.stderr)
    web.prepare(cat)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), web.Handler)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = "http://127.0.0.1:%d" % srv.server_address[1]
    try:
        d = json.loads(get(base, "/api/dataset?id=rms-a")[2])
        check("site: the RMS dataset, its sessions, a viewer, no extract", d["viewer"] is True and d["extract"] is False and d["reader"]["name"] == "rms-ff"
              and d["sessions"][0]["frames"] == 1280 and d["sessions"][0]["pixel_format"] == "Mono8", d)
        m = json.loads(get(base, "/api/manifest?d=rms-a&fmt=json")[2])
        check("site: the manifest lists its FF and FTPdetectinfo files", len(m["files"]) == 6 and all(x["bytes"] for x in m["files"]), m)
        ff = made[0][0]
        code, hdr, body = get(base, "/f/rms-a/n13/" + ff)
        check("site: an FF file is served as it is", code == 200 and body == open(os.path.join(folder, ff), "rb").read())
        check("site: a name that is not one of its files is not served", get(base, "/f/rms-a/n13/..%2F" + ff)[0] == 404
              and get(base, "/f/rms-a/n13/README.txt")[0] == 404)
        code, hdr, body = get(base, "/api/thumb.png?d=rms-a")
        check("site: its thumbnail is the summary image of the reader", code == 200 and body[:8] == b"\x89PNG\r\n\x1a\n", (code, body[:60]))
        code, _, body = get(base, "/api/session?d=rms-a&s=n13")
        ses = json.loads(body) if code == 200 else {}
        n_met = sum(1 for x in made if x[1])   # a meteor in every other FF file
        check("viewer: the session of RMS, its frames, its FF files as segments, the meteors of RMS as its tracks",
              code == 200 and ses["total"] == 1280 and ses["fmt"] == "Mono8" and len(ses["bands"]) == 5
              and len(ses["detected"]) == n_met and all(t["type"] == "meteor" for t in ses["detected"]) and ses["ground_truth"] == [], (code, body[:300]))
        info = json.loads(get(base, "/api/replay/info?d=rms-a&s=n13")[2])
        check("viewer: the replay info of the page", info["total"] == 1280 and info["fmt"] == "Mono8" and len(info["detected"]) == n_met, info.get("total"))
        code, hdr, body = get(base, "/api/replay/frame.png?d=rms-a&s=n13&g=300")
        check("viewer: a frame rebuilt from its FF file, as a PNG", code == 200 and body[:8] == b"\x89PNG\r\n\x1a\n", (code, body[:80]))
        from meteorlink.recording.formats import rms as rmsf
        sess = rmsf.Session(folder)
        from meteorlink.recording import review as rv
        n = rv.get_night(folder)
        check("viewer: the frame the page gets is the one of the reader of RMS", n.frame(300)[0] == sess.frame(300)
              and abs(n.frame(300)[1]["utc"] - sess.time_of(300)) < 1e-6)
        import urllib.request
        rq = urllib.request.Request(base + "/api/admin/runs?d=rms-a&s=n13", headers={"X-Catalog-Role": "admin"})
        web.Handler.dev_roles = True
        try:
            runs = json.loads(urllib.request.urlopen(rq, timeout=10).read())
        except Exception as e:   # noqa: BLE001 (said by the check)
            runs = str(e)
        finally:
            web.Handler.dev_roles = False
        check("viewer: an admin sees no run of the runner for it (none can be made), not an error", runs == {"runs": []}, runs)
        check("viewer: the exact time of a frame is that frame", n.g_from_utc(sess.time_of(300)) == 300 and n.label_g("", -1, sess.time_of(301)) == 301)
        stray = os.path.join(folder, "seg_20261213_210000.000000.bin")
        try:
            with open(stray, "wb") as fo:
                fo.write(b"\0" * 100)
            from meteorlink.recording import rmsnight
            check("viewer: a stray seg_*.bin among the FF files does not make it a night of ours", rmsnight.is_rms(folder))
        finally:
            os.remove(stray)
        n2 = rmsnight.RmsNight(folder)
        n2.refresh()
        old = n2.session
        n2.session = None   # as when another thread finds the folder gone meanwhile
        try:
            n2.frame(10)
            check("viewer: a frame of a night that cannot be read is a ValueError (a 503), never an AttributeError", False)
        except ValueError:
            check("viewer: a frame of a night that cannot be read is a ValueError (a 503), never an AttributeError", True)
        n2.session = old
        code, _, body = get(base, "/api/extract?d=rms-a&s=n13&a=0&b=3&check=1")
        check("site: no extract of its frames (400, said): its files are the data", code == 400 and b"its files" in body, (code, body))
        from meteorlink.recording import video as vd
        if vd.available():
            code, _, body = get(base, "/api/video.mp4?d=rms-a&s=n13&a=0&b=30&check=1")
            check("viewer: a video of its frames can be made", code == 200 and json.loads(body)["frames"] == 31, (code, body))
        # files put in the folder since the index: a link is not followed, a named pipe does not block, a "-" is served
        extra = [os.path.join(folder, n) for n in ("FTPdetectinfo_link.txt", "FTPdetectinfo_pipe.txt", "FTPdetectinfo_FR0001_a-b.txt")]
        try:
            os.symlink(os.path.join(folder, ff), extra[0])
            os.mkfifo(extra[1])
            with open(extra[2], "w") as fo:
                fo.write("x\n")
            check("site: a link put there since is not followed", get(base, "/f/rms-a/n13/FTPdetectinfo_link.txt")[0] == 404)
            t = time.time()
            check("site: a named pipe is not served, and does not block", get(base, "/f/rms-a/n13/FTPdetectinfo_pipe.txt")[0] == 404 and time.time() - t < 5)
            check("site: a name with a dash is served", get(base, "/f/rms-a/n13/FTPdetectinfo_FR0001_a-b.txt")[:3:2] == (200, b"x\n"))
        finally:
            for x in extra:
                if os.path.lexists(x):
                    os.remove(x)
        import http.client
        with open(os.path.join(cat, "cache", "index.json")) as fo:   # the fingerprint the index computed
            fp = json.load(fo)["datasets"]["rms-a"]["sessions"][0].get("fingerprint")
        hc = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=10)
        hc.request("GET", "/h/" + (fp or "0" * 16).split(":")[-1])
        r = hc.getresponse()
        check("site: the fingerprint of an RMS session leads to its page in the viewer",
              fp and r.status == 302 and r.getheader("Location", "").endswith("/d/rms-a/n13"), (fp, r.status, r.getheader("Location")))
        hc.close()
        s0 = json.loads(get(base, "/api/catalog")[2])
        check("site: the list says it has a viewer, no extract", [(x["viewer"], x["extract"]) for x in s0["datasets"]] == [(True, False)], s0["datasets"])
        from meteorlink.catalog import admin
        try:
            admin.add_request(cat, {"id": "rms-a", "format": "rms-ff", "sessions": [{"id": "n13"}]}, "n13", {}, "", "tests")
            check("an FMDT request on an RMS dataset is refused", False)
        except ValueError as e:
            check("an FMDT request on an RMS dataset is refused", "not on those of rms-ff" in str(e), e)
        check("site: the files of RMS are never written", tree(folder) == before)
    finally:
        srv.shutdown()


def cindex_measure(folder):
    from meteorlink.catalog import index as cindex
    return cindex.measure(folder, "rms-ff")


def main():
    tmp = tempfile.mkdtemp()
    try:
        folder = os.path.join(tmp, "data", "FR0001_20261213_210000")
        t0 = 1797195600.0   # 2026-12-13 21:00:00 UTC
        made = rms_fixture.night(folder, files=5, w=64, h=48, start=t0, bins=1)
        for n in os.listdir(folder):   # written an hour ago: the fingerprint reads only files that no longer change
            os.utime(os.path.join(folder, n), (time.time() - 3600,) * 2)
        before = tree(folder)
        check("an RMS folder is recognised as such", formats.probe(folder) == "rms-ff", formats.probe(folder))
        s = formats.open_session(folder)
        check("its frames: 256 per FF file, its size, 8 bits", (s.frames, s.width, s.height, s.bit_depth, s.pixel_format) == (5 * 256, 64, 48, 8, "Mono8"))
        check("its times: from the names of the FF files, at the frame rate of their header", abs(s.start_utc - t0) < 1e-6
              and abs(s.time_of(256) - (t0 + 256 / 25.0)) < 1e-6 and abs(s.time_of(300) - (t0 + 300 / 25.0)) < 1e-6
              and abs(s.end_utc - (t0 + 1279 / 25.0)) < 1e-6)
        check("the frame at a time", s.index_at(t0 + 300 / 25.0) == 300 and s.index_at(t0 - 50) == 0)
        name, pts = made[1]
        p = s.ffs[1].planes()
        k, i = next((k, int(round(y)) * 64 + int(round(x))) for k, x, y, _ in pts if p["maxframe"][int(round(y)) * 64 + int(round(x))] == k)
        f = s.frame(256 + k)
        check("a frame rebuilt as RMS does: the largest value where it came at that frame", len(f) == 64 * 48 and f[i] == p["maxpixel"][i] >= 150, (f[i], p["maxpixel"][i]))
        j = next(j for j in range(64 * 48) if p["maxframe"][j] != k)
        check("... and the mean elsewhere", f[j] == p["avepixel"][j])
        check("the .bin format of RMS (newer) is read too, as the FITS one", s.ffs[4].name.endswith(".bin") and len(s.frame(4 * 256 + 3)) == 64 * 48
              and s.ffs[4].fps == 25.0 and s.ffs[4].frames == 256)
        tr = s.tracks()
        want = [(name, pts) for name, pts in made if pts]
        check("the meteors of FTPdetectinfo, placed on the frames of the session", len(tr) == len(want)
              and [t["gbeg"] for t in tr] == [s.starts[[m for m, _ in made].index(n)] + p0[0][0] for n, p0 in want]
              and all(t["type"] == "meteor" and len(t["pts"]) == len(p0) for t, (_, p0) in zip(tr, want)), [(t["gbeg"], len(t["pts"])) for t in tr])
        t1 = tr[0]
        check("... with their positions", abs(t1["xbeg"] - want[0][1][0][1]) < 0.01 and abs(t1["yend"] - want[0][1][-1][2]) < 0.01)
        w, h, img = s.summary_image()
        check("the summary image: the maxpixel of a block with a meteor", (w, h) == (64, 48) and img in (s.ffs[1].planes()["maxpixel"], s.ffs[3].planes()["maxpixel"]))
        ch = s.chunks()
        check("the pieces of the fingerprint: one record per FF file, its four images", len(ch) == 5 and ch[1][1:3] == (256, 1)
              and list(s.chunk_frames(ch[2][0]))[0] == (s.ffs[2].start, s.ffs[2].record()) and len(s.ffs[2].record()) == 4 * 64 * 48)
        names = [n for n, _ in s.files()]
        check("its files: the FF files and FTPdetectinfo", len(names) == 6 and sum(n.startswith("FTPdetectinfo_") for n in names) == 1)
        check("no ground truth in RMS", s.ground_truth() == [])
        try:
            s.frame(5 * 256)
            check("a frame past the end is refused", False)
        except IndexError:
            check("a frame past the end is refused", True)
        # FITS read back: the header values, strings with quotes
        hd = rms.read_fits(os.path.join(folder, made[0][0]))
        check("the FITS of RMS: a header, then MAXPIXEL MAXFRAME AVEPIXEL STDPIXEL", len(hd) == 5 and hd[0][0]["NCOLS"] == 64 and hd[0][0]["FPS"] == 25.0
              and [x[0].get("EXTNAME") for x in hd[1:]] == ["MAXPIXEL", "MAXFRAME", "AVEPIXEL", "STDPIXEL"] and hd[0][0]["DATE-OBS"].startswith("2026-12-13T21:00:00"))
        check("a quote inside a string", rms._value("'it''s here'  / a comment") == "it's here" and rms._value("  42 / n") == 42 and rms._value("T") is True)
        # broken files
        bad = os.path.join(tmp, "bad")
        os.makedirs(bad)
        with open(os.path.join(bad, made[0][0]), "wb") as fo:
            fo.write(open(os.path.join(folder, made[0][0]), "rb").read()[:4000])
        try:
            formats.open_session(bad).frame(0)
            check("an FF file cut short is refused", False)
        except ValueError:
            check("an FF file cut short is refused", True)
        check("an FTPdetectinfo with lines it cannot read: those are left out", rms.parse_ftpdetectinfo(os.path.join(folder, [n for n in names if n.startswith("FTP")][0]))
              and True)
        with open(os.path.join(tmp, "FTPdetectinfo_x.txt"), "w") as fo:
            fo.write("Meteor Count = 000001\nPer segment:  Frame#\n" + "-" * 53 + "\n" + made[1][0] + "\nUncalibrated\n"
                     + "FR0001 0001 0002 0025.00 000.0 000.0  00.0   1.0 000.0 000.0\n"
                     + "0010.0000 0010.00 0020.00 nan\n0011.0000 0011.00 0021.00 000.000000 +00.000000 000.000000 +00.000000 000001000 +00.00\n")
        got = rms.parse_ftpdetectinfo(os.path.join(tmp, "FTPdetectinfo_x.txt"))
        check("... a meteor keeps its readable points", list(got) == [made[1][0]] and [p[:3] for p in got[made[1][0]][0]["points"]] == [(11.0, 11.0, 21.0)], got)
        check("the files of RMS are never written", tree(folder) == before)
        # a folder as RMS leaves it: a file being written, an empty .bin, other FTPdetectinfo files of the same meteors
        mix = os.path.join(tmp, "mix")
        shutil.copytree(folder, mix)
        late = made[0][0].replace("_210000_", "_235959_")
        with open(os.path.join(mix, late), "wb") as fo:
            fo.write(open(os.path.join(folder, made[0][0]), "rb").read()[:6000])
        open(os.path.join(mix, made[0][0].replace("_210000_", "_235958_").replace(".fits", ".bin")), "wb").close()
        ftp = [n for n in names if n.startswith("FTP")][0]
        shutil.copy(os.path.join(folder, ftp), os.path.join(mix, ftp.replace(".txt", "_uncalibrated.txt")))
        try:
            formats.open_session(mix)
            check("an FF file that cannot be read and changed a moment ago (being written): the night waits for it", False)
        except ValueError as e:
            check("an FF file that cannot be read and changed a moment ago (being written): the night waits for it", "cannot be read yet" in str(e), e)
        for n in os.listdir(mix):   # a date in the future (a clock wrong when it was copied): not being written
            os.utime(os.path.join(mix, n), (time.time() + 86400,) * 2)
        check("an FF file damaged with a date in the future is set aside, not waited for", len(formats.open_session(mix).skipped) == 2)
        for n in os.listdir(mix):   # an hour later: damaged for good
            os.utime(os.path.join(mix, n), (time.time() - 3600,) * 2)
        sm = formats.open_session(mix)
        check("an FF file cut short or empty is set aside, said, the others read", len(sm.ffs) == 5 and sm.frames == 5 * 256
              and sorted(n for n, _ in sm.skipped) == sorted([late, made[0][0].replace("_210000_", "_235958_").replace(".fits", ".bin")]), sm.skipped)
        check("the meteors of the final FTPdetectinfo only, not again those of its copies", len(sm.tracks()) == len(tr), len(sm.tracks()))
        os.remove(os.path.join(mix, ftp))
        check("... without it, those of the others, each meteor once", len(sm.tracks()) == len(tr), len(sm.tracks()))
        mm = cindex_measure(mix)
        check("the index measures it all the same, and names the files set aside", mm.get("frames") == 1280 and len(mm.get("skipped", [])) == 2
              and mm.get("files") == 8, mm)   # 5 + 2 FF files, the copy of FTPdetectinfo
        from meteorlink.catalog import fingerprint as cfp
        fpa = cfp.session_fp(sm, ["x"])
        sm.skipped = []
        check("the files set aside are part of the fingerprint", fpa != cfp.session_fp(sm, ["x"]))
        # FF files of another size: set aside, named with both sizes
        other = os.path.join(tmp, "other")
        rms_fixture.night(other, files=1, w=32, h=24, start=t0 + 7200, bins=0)
        odd = [n for n in os.listdir(other) if n.startswith("FF_")][0]
        shutil.copy(os.path.join(other, odd), os.path.join(mix, odd))
        os.utime(os.path.join(mix, odd), (time.time() - 3600,) * 2)
        so = formats.open_session(mix)
        check("an FF file of another size is set aside, its size said", (so.width, so.frames) == (64, 1280)
              and any(n == odd and "32x24, not 64x48" in w for n, w in so.skipped), so.skipped)
        check("the images of an FF file are read when asked, never kept", not any(hasattr(x, "_planes") or hasattr(x, "_hdus") for x in sm.ffs))
        empty = os.path.join(tmp, "empty")
        os.makedirs(empty)
        open(os.path.join(empty, made[0][0].replace(".fits", ".bin")), "wb").close()
        m0 = cindex_measure(empty)
        check("a folder of an empty .bin only: an error of its session, not of the whole index", "error" in m0 and "cut short" in m0["error"], m0)
        # values that are not finite
        with open(os.path.join(tmp, "FTPdetectinfo_inf.txt"), "w") as fo:
            fo.write("Meteor Count = 000001\nPer segment:  Frame#\n" + "-" * 53 + "\n" + made[1][0] + "\nUncalibrated\n"
                     + "FR0001 0001 0002 0025.00 000.0 000.0  00.0   1.0 000.0 000.0\n"
                     + "0010.0000 0010.00 0020.00 000.000000 +00.000000 000.000000 +00.000000 inf +00.00\n"
                     + "0011.0000 0011.00 0021.00 000.000000 +00.000000 000.000000 +00.000000 1e400 +00.00\n"
                     + "0012.0000 0012.00 0022.00 000.000000 +00.000000 000.000000 +00.000000 000001000 inf\n")
        got = rms.parse_ftpdetectinfo(os.path.join(tmp, "FTPdetectinfo_inf.txt"))
        check("an intensity that is not finite: its point left out; a magnitude: unknown", [p[:4] for p in got[made[1][0]][0]["points"]] == [(12.0, 12.0, 22.0, 1000)]
              and got[made[1][0]][0]["points"][0][4] is None, got)
        frac = os.path.join(tmp, made[0][0].replace("_210000_000_", "_210000_1234_"))
        shutil.copy(os.path.join(folder, made[0][0]), frac)
        check("the fraction of a second of a name, whatever its digits", "_1234_" in frac and abs(rms.FF(frac).start - (t0 + 0.1234)) < 1e-9,
              rms.FF(frac).start - t0)
        # the catalog: an RMS dataset is indexed and fingerprinted
        from meteorlink.catalog import index as cindex
        m = cindex.measure(folder, "rms-ff")
        check("the index of the catalog measures an RMS session", m.get("frames") == 1280 and m.get("kind") == "frames" and m.get("files") == 6, m)
        site(tmp, folder, made, before)
    finally:
        shutil.rmtree(tmp)


if __name__ == "__main__":
    main()
    print("%d checks, %d failed" % (N[0], len(FAILS)))
    sys.exit(1 if FAILS else 0)
