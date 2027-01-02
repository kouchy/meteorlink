#!/usr/bin/env python3
"""A night whose segments were encoded in videos reads as before (meteorlink/recording/vidseg.py, replay.py):

    python3 dev/test_vidseg.py

A small night made up in a temporary folder (Mono12p frames of 64 x 48, no disk, no camera), read, then read again
once half of its segments were encoded (encode.py) and their raw files taken away. What is asked: every frame keeps
its number, its segment, its rank and its time; the labels of the ground truth stay on the same frames; a frame of
an encoded segment is the 8 high bits of the frame of before, bit for bit, whatever the order they are asked in; the
raw file is the one read as long as it is there; an event encoded gives the frames of a segment that is gone; and a
video that cannot be decoded is an error, never another frame. Without ffmpeg (with libx264) only the checks that
need none run.
"""

import array
import datetime as dt
import glob
import hashlib
import io
import json
import os
import random
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from meteorlink.recording import encode, encoded as encoded_reg, events, extract, host, launches, layout, replay, review, segz, vidseg  # noqa: E402
from meteorlink.recording.formats import segments, video  # noqa: E402
from meteorlink.catalog import download  # noqa: E402

FAILS = []
N = [0]
W, H, FMT = 64, 48, "Mono12p"
FB = W * H * 3 // 2
T0 = 1.7976e9   # 2026-12-18 13:20:00 UTC
HEAD = "Local_UT,Hardware_BlockID,Status,Frame_Index,Camera_Timestamp\n"
stamp = lambda t: dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y%m%d_%H%M%S.%f")


def check(what, ok, detail=""):
    N[0] += 1
    print(("  ok    " if ok else "  FAIL  ") + what + ((" -- " + str(detail)[:500]) if not ok and detail != "" else ""))
    if not ok:
        FAILS.append(what)


def values(fi):
    """The pixels of the frame the driver numbered fi: a noisy sky, a spot that moves, its number in two pixels."""
    rnd = random.Random(fi)
    px = [200 + rnd.randrange(128) + 8 * x for y in range(H) for x in range(W)]
    for d in range(3):
        px[20 * W + (3 * fi + d) % W] = 4095 - d
    px[0], px[1] = (fi % 256) << 4, (fi // 256 % 256) << 4
    return px


def pack(px):
    out = bytearray()
    for a, b in zip(px[0::2], px[1::2]):
        out += bytes((a & 0xFF, (a >> 8) | ((b & 0x0F) << 4), b >> 4))
    return bytes(out)


def high8(fi):
    return bytes(v >> 4 for v in values(fi))


class Cam:
    """The folder of a camera (layout 2) and the segments a driver would have written in it."""

    def __init__(self, base, night="2026-12-18"):
        self.folder = os.path.join(base, night, "East")
        self.p = layout.Paths(self.folder, layout=2)
        for d in (self.p.recording, self.p.acquisition, self.p.runs, self.p.clips):
            os.makedirs(d)
        self.put(os.path.join(base, night, "night.json"), "{}")
        self.put(os.path.join(self.p.acquisition, "session_%s.json" % stamp(T0 - 60)), json.dumps(
            {"width": W, "height": H, "frame_bytes": FB, "pixel_format": FMT, "resulting_frame_rate": 25}))
        self.log = os.path.join(self.p.acquisition, launches.LOG)
        self.segs = []   # (path of the raw file, first Frame_Index, frames)

    @staticmethod
    def put(path, text="", mode="w"):
        with open(path, mode) as f:
            f.write(text)

    def seg(self, t, n, fi0, packed=False):
        path = os.path.join(self.p.recording, "seg_" + stamp(t) + (segz.EXT if packed else ".bin"))
        if packed:
            w = segz.Writer(path, W, H, FMT, FB, codec="zstd" if packed == "zstd" else "none")
            for k in range(n):
                w.write(pack(values(fi0 + k)))
            w.close()
        else:
            with open(path, "wb") as f:
                for k in range(n):
                    f.write(pack(values(fi0 + k)))
        # (times that are not the ones a frame rate would give: a frame late now and then, as a camera has them)
        self.put(os.path.splitext(path)[0] + ".csv", HEAD + "".join(
            "%s,%d,0,%d,%d\n" % (stamp(t + k / 25 + (0.013 if k % 11 == 5 else 0)), 1000 + fi0 + k, fi0 + k, 77 * (fi0 + k)) for k in range(n)))
        self.segs.append((path, fi0, n))
        return path

    def launch(self, n=1):
        launches.write(self.p.acquisition, {"version": 1, "n": n, "launch": "L%d" % n, "mode": "full", "boot_id": "boot-1", "t": 0.0,
                                            "mono": 0.0, "log_size": 0, "index_size": 0, "fmdt": [], "features": []}, new=True)
        self.put(self.log, "[2026-12-18T13:20:00Z] (II) night runner: " + launches.start_line(n, "L%d" % n, "full") + "driver acquire\n", "a")
        for path, fi0, _ in self.segs:
            self.put(self.log, "[2026-12-18T13:20:00Z] (II) segment %s first=%d\n" % (os.path.basename(path), fi0), "a")

    def night(self):
        """The night read anew, and the one of the server looked at again now (a request looks at most every LOOK_S)."""
        review.get_night(self.folder).refresh(max_age=0)
        n = replay.Night(self.folder)
        n.refresh(max_age=0)
        return n


class Nights(host.Host):
    def __init__(self, root):
        self.root = root

    def night_roots(self):
        return [(self.root, "night")]

    def running_night(self):
        return {"running": False}


def encoded(path, quality="lossless", fps=25.0):
    """The segment is encoded and its raw file taken away, as the encoder of a night will do. The path of its video."""
    encode.encode_file(path, quality, geometry=(W, H, FMT), check="compare", fps=fps)
    os.remove(path)
    return encode.video_path(path)


def steady(path):
    """encoded(), with a key frame every 25 frames and nowhere else (x264 adds some where the image changes much,
    everywhere in the noise of these frames)."""
    real = encode.command
    with mock.patch.object(encode, "command", lambda *a: [x.replace("mbtree=0", "mbtree=0:scenecut=0") for x in real(*a)]):
        return encoded(path)


def state(n):
    """What names and dates each frame of a night: [(stem of its segment, rank in it, UTC time)]."""
    out = []
    for g in range(n.idx.total):
        _, s, k = n.locate(g)
        out.append((s.stem, k, round(n.frame_utc(s, k), 6)))
    return out


def refused(what, call, word=""):
    try:
        call()
    except vidseg.VideoError as e:
        check(what, word in str(e), e)
        return
    check(what, False, "no error")


def test_listing(base):
    d = os.path.join(base, "listing")
    os.makedirs(d)
    for name in ("seg_a.bin", "seg_a.binz", "seg_a.mkv", "seg_b.binz", "seg_b.mkv", "seg_c.mkv", "seg_c.csv", "seg_d.mkv.part",
                 "seg_e.bin", "other.mkv"):
        Cam.put(os.path.join(d, name))
    names = lambda both=False: [os.path.basename(p) for p in vidseg.list_segments(d, both)]
    check("one file per segment: the raw one, else the .binz, else the video", names() == ["seg_a.bin", "seg_b.binz", "seg_c.mkv", "seg_e.bin"], names())
    check("... every file of frames when the sizes on disk are asked, and no video being written",
          names(True) == ["seg_a.bin", "seg_a.binz", "seg_a.mkv", "seg_b.binz", "seg_b.mkv", "seg_c.mkv", "seg_e.bin"], names(True))
    check("... as before for who lists the raw and compressed segments only",
          [os.path.basename(p) for p in segz.list_segments(d)] == ["seg_a.bin", "seg_b.binz", "seg_e.bin"])
    check("a folder that is not there holds no segment", vidseg.list_segments(os.path.join(d, "nowhere")) == [])
    check("one name for the segment whatever its file", {launches.stem("x/seg_a" + e) for e in (".bin", ".binz", ".mkv", ".csv")} == {"seg_a"}
          and segz.stem("seg_a.mkv") == "seg_a" and segz.csv_path("x/seg_a.mkv") == "x/seg_a.csv")
    check("a video is a segment for the reader of a night", bool(replay.SEG_RE.search("seg_20261218_132000.000000.mkv"))
          and not replay.SEG_RE.search("seg_20261218_132000.000000.mkv.part"))
    with mock.patch.object(vidseg, "tools", lambda: (None, None)):
        Cam.put(os.path.join(d, "seg_c.csv"), HEAD + "a,1,0,1,1\nb,2,0,2,2\n")
        vidseg.forget()
        check("without ffmpeg: the frames of a video are still counted (its .csv)", vidseg.frame_count(os.path.join(d, "seg_c.mkv")) == 2)
        refused("... and a frame asked is an error that says why", lambda: vidseg.read_frame(os.path.join(d, "seg_c.mkv"), 0, W, H), "ffmpeg is not installed")
        check("... a video without .csv holds no frame", vidseg.frame_count(os.path.join(d, "seg_b.mkv")) == 0)
    ev = os.path.join(base, "evfiles")
    os.makedirs(ev)
    name = "evt_20261218_132000.400000_L1_F10"
    for e in (".mkv", ".csv", ".json", ".mkv.part"):
        Cam.put(os.path.join(ev, name + e))
    check("an event whose frames are in a video is an event, and the video an encoder is writing is not a leftover of it",
          events.names(ev) == [name] and events.leftovers(ev) == [] and events.images_path(ev, name).endswith(".mkv"), events.leftovers(ev))
    Cam.put(os.path.join(ev, name + ".bin"))
    check("... its raw file is the one read as long as it is there", events.images_path(ev, name).endswith(".bin"))


def test_night(base):
    cam = Cam(os.path.join(base, "night"))
    sizes = (60, 60, 37, 60, 25, 60)
    fi = 0
    for i, n in enumerate(sizes):
        cam.seg(T0 + 60 * i, n, fi, packed=(i == 3))
        fi += n + (7 if i == 1 else 0)   # (frames lost by the camera between two segments: the numbers of the driver jump)
    total = sum(sizes)
    fis = [f0 + k for _, f0, n in cam.segs for k in range(n)]
    n0 = cam.night()
    before = state(n0)
    info0 = review.replay_info({"folder": [cam.folder]})
    q = {"folder": cam.folder, "author": "tester"}
    gen0 = info0["gen"]

    def label(a, b, gen, cls="meteor"):
        return review.gt_save(dict(q, gen=gen, entry={"class": cls, "gbeg": a, "gend": b, "xbeg": 3, "ybeg": 20, "xend": 40, "yend": 21}))

    saved = [label(55, 70, gen0), label(125, 150, gen0), label(160, 170, gen0, "plane"), label(230, 250, gen0)]
    check("the night before: %d frames, labels placed on it" % total, n0.idx.total == total and all(r[0] == 200 for r in saved), saved)
    marks0 = review.gt_list(dict(q, gen=gen0))["entries"]
    spots0 = [(e.get("class"), e.get("gbeg"), e.get("gend")) for e in marks0]
    check("... four labels listed", len(marks0) == 4, spots0)
    with open(cam.p.gt_file, "rb") as f:
        gt0 = f.read()
    sm0 = replay.night_summary(cam.folder)

    # half of the segments encoded, their raw files taken away (one of them a .binz)
    # (two of them at a nominal frame rate that is not 25: the times written in a video are not those of its frames)
    vids = [encoded(cam.segs[i][0], fps=fps) for i, fps in ((1, 25.0), (3, 30000 / 1001), (4, 7.0))]
    vidseg.forget()
    n1 = cam.night()
    check("half of the segments encoded: as many frames, each with its segment, its rank and its time", state(n1) == before,
          [(i, a, b) for i, (a, b) in enumerate(zip(state(n1), before)) if a != b][:3])
    check("... the segments that are videos are told apart", [s.video for s in n1.idx.segs] == [False, True, False, True, True, False]
          and [s.fmt for s in n1.idx.segs] == [FMT, "Mono8", FMT, "Mono8", "Mono8", FMT] and all(s.fb == (W * H if s.video else FB) for s in n1.idx.segs))
    check("... the state the page read still stands: no number moved", n1.idx.holds(gen0), (gen0, n1.idx.gen()))
    order = list(range(total))
    random.Random(7).shuffle(order)
    bad, kinds = [], set()
    for g in order:
        data, meta = n1.frame(g)
        vid = meta["segment"].endswith(".mkv")
        kinds.add((vid, meta["fmt"], meta.get("encoded")))
        if data != (high8(fis[g]) if vid else pack(values(fis[g]))) or meta["g"] != g or (meta["frame"], round(meta["utc"], 6)) != before[g][1:]:
            bad.append(g)
    check("... every frame asked in any order is the frame of before: its 8 high bits bit for bit in a video, its bytes otherwise", not bad, bad[:10])
    check("... a frame of a video says it is on 8 bits and encoded, the others say what they said",
          kinds == {(True, "Mono8", "H.264"), (False, FMT, None)}, kinds)
    with mock.patch.object(vidseg, "BLOCK_BYTES", W * H * 7):   # (blocks of 7 frames: none starts on a key frame but the first)
        vidseg.forget()
        bad = [g for g in order[::3] if n1.frame(g)[0] != (high8(fis[g]) if n1.locate(g)[1].video else pack(values(fis[g])))]
    vidseg.forget()
    check("... the same with blocks that do not start on a key frame", not bad, bad[:10])
    check("... the night says which frames are read in a video", n1.has_video() and not n0.has_video()
          and n1.video_frames(n1.idx.segs[1], 0, 60) and not n1.video_frames(n1.idx.segs[0], 0, 60))
    for fmt, word in (("bin", "several ways"), ("binz", "several ways"), ("fits", "several ways"), ("rms", "several ways")):
        try:
            download.prepare(n1, 50, 70, fmt)
            check("no %s extract of raw frames and frames kept in a video together" % fmt, False, "no error")
        except download.DownloadError as e:
            check("no %s extract of raw frames and frames kept in a video together: said" % fmt, word in str(e), e)
    try:
        download.prepare(n1, 65, 70, "rms")
        check("the Catalog makes no extract for RMS of frames kept in a video", False, "no error")
    except download.DownloadError as e:
        check("the Catalog makes no extract for RMS of frames kept in a video", "kept as a video" in str(e), e)
    try:
        ok = download.prepare(n1, 0, 40, "bin")[2][0][0].stem == before[0][0]
    except download.DownloadError as e:
        ok = str(e)
    check("... and still makes one of the frames of the night that are raw", ok is True, ok)
    listed = dict(download.files(cam.folder, "meteorlink-segments")) if hasattr(download, "files") else None
    check("... its list of the files of the night holds the videos and their .csv",
          listed is not None and all(os.path.basename(q) in listed for v in vids for q in (v, segz.csv_path(v)))
          and all(download.file_path(cam.folder, os.path.basename(v), "meteorlink-segments") == v for v in vids), listed)
    check("... and recording/ is not taken for a folder of videos to publish", not video.Reader.probe(cam.p.recording))
    marks1 = review.gt_list(dict(q, gen=n1.idx.gen()))
    with open(cam.p.gt_file, "rb") as f:
        gt1 = f.read()
    check("... the labels are on the same frames, none absent, and their file was not written", gt1 == gt0 and not marks1.get("absent")
          and [(e.get("class"), e.get("gbeg"), e.get("gend")) for e in marks1["entries"]] == spots0 and marks1["entries"] == marks0, marks1.get("absent"))
    r = label(100, 110, marks1["gen"])
    with open(cam.p.gt_file) as f:
        e = [x for x in json.load(f)["entries"] if x["id"] == r[1].get("id")]
    check("... a label placed now on frames of a video is written by segment, frame and time, under the name of the segment",
          r[0] == 200 and len(e) == 1 and (replay.records.stem(e[0]["seg_beg"]), e[0]["k_beg"], e[0]["k_end"]) == (before[100][0], 40, 50)
          and abs(e[0]["utc_beg"] - before[100][2]) < 1e-5 and len(review.gt_list(dict(q, gen=marks1["gen"]))["entries"]) == 5, (r, e))
    sm1 = replay.night_summary(cam.folder)
    check("... the summary of the night counts the same frames and says how many segments are videos",
          (sm1["frames"], sm1["segments"], sm1["start"], sm1["end"], sm1["fmt"]) == (sm0["frames"], sm0["segments"], sm0["start"], sm0["end"], sm0["fmt"])
          and sm1["encoded"] == 3 and sm0["encoded"] == 0 and sm1["frames"] == total, (sm0, sm1))
    if True:
        info1 = review.replay_info({"folder": [cam.folder]})
        check("... the page is told the two kinds of frames of the night", info1["total"] == info0["total"] and info0.get("fmt_shown") is None
              and info1["fmt_shown"] == "Mono12p + 8 bits (H.264)" and info1["fmt"] == FMT, (info0.get("fmt_shown"), info1.get("fmt_shown")))
    body, meta = review.display_png(*n1.frame(70), {})
    check("... the image shown of a frame of a video is made as for a Mono8 frame", bool(body) and meta["w"] == W and meta["encoded"] == "H.264")

    # the reader of formats (Catalog, tools)
    ses = segments.Reader.open(cam.folder)
    if True:
        g = 60 + 12
        flat = lambda v: [int(x) for x in (v.ravel() if hasattr(v, "ravel") else v)]
        name = os.path.basename(vids[0])
        chunk = list(ses.chunk_frames(name))
        check("the reader of the formats: the pixels of an encoded frame are its 8 high bits, the others keep their 12 bits",
              ses.frames == total and ses.frame_format(g) == "Mono8" and flat(ses.pixels(g)) == list(high8(fis[g]))
              and ses.frame_format(0) == FMT and flat(ses.pixels(0)) == values(fis[0]) and ses.frame(g) == high8(fis[g]))
        check("... a whole encoded segment in order, with the times of its .csv",
              [d for _, d in chunk] == [high8(fis[60 + k]) for k in range(60)] and [round(t, 6) for t, _ in chunk] == [b[2] for b in before[60:120]])
        check("... its video is among the files of the night", {"recording/" + os.path.basename(q): os.path.getsize(q) for q in (vids[0], segz.csv_path(vids[0]))}.items() <= dict(ses.files()).items(), ses.files())

    # raw and video together: the raw one is read
    path, fi0, n = cam.segs[4]
    with open(path, "wb") as f:
        for k in range(n):
            f.write(pack(values(fi0 + k)))
    n2 = cam.night()
    g4 = sum(sizes[:4]) + 3
    data, meta = n2.frame(g4)
    check("the raw file back next to its video: it is the one read, as the camera gave it",
          state(n2) == before and meta["segment"].endswith(".bin") and meta["fmt"] == FMT and data == pack(values(fis[g4])) and "encoded" not in meta)
    real_list = vidseg.list_segments

    def list_then_remove(folder, both=False):   # (the raw file goes just after its folder was listed)
        got = real_list(folder, both)
        if os.path.exists(path):
            os.remove(path)
        return got
    with mock.patch.object(vidseg, "list_segments", list_then_remove):
        n2.refresh(max_age=0)
    data, meta = n2.frame(g4)
    check("... taken away just after the folder was listed: its video is the segment, at once",
          not os.path.exists(path) and state(n2) == before and meta["segment"].endswith(".mkv") and data == high8(fis[g4]))

    # a video whose .csv is not whole yet (a night being copied)
    csv = segz.csv_path(vids[2])
    with open(csv, "rb") as f:
        rows = f.read()
    with open(csv, "wb") as f:
        f.write(b"".join(rows.splitlines(True)[:11]))
    vidseg.forget()
    n6 = cam.night()
    check("a video whose .csv has 10 rows yet: 10 frames in the night", n6.idx.total == total - 15 and n6.idx.segs[4].n == 10)
    refused("... and none of them is given: which frame goes with which row cannot be told", lambda: n6.frame(sum(sizes[:4]) + 2), "rows in its .csv")
    with open(csv, "wb") as f:
        f.write(rows)
    n6.refresh(max_age=0)
    check("... the .csv whole: the night has its frames again, at the next look, and gives them",
          state(n6) == before and n6.frame(g4)[0] == high8(fis[g4]))

    # a video that does not decode
    v = vids[0]
    with open(v, "rb") as f:
        whole = f.read()
    with open(v, "wb") as f:
        f.write(whole[:len(whole) // 2])
    vidseg.forget()
    n3 = cam.night()
    check("a video cut short: the night keeps its frames and their numbers (its .csv counts them)", state(n3) == before)
    refused("... a frame of its end is an error, not another frame", lambda: n3.frame(60 + 59), "")
    refused("... and a frame of its start too: the video does not hold the frames of its .csv", lambda: n3.frame(60), "")
    # damaged in its middle, in ways that could make ffmpeg give the frames that follow in the place of those lost
    half = len(whole) // 2
    for what, data in (("bytes wiped in its middle", whole[:half] + bytes(3000) + whole[half + 3000:]),
                       ("bytes lost in its middle", whole[:half] + whole[half + 3000:]),
                       ("one byte changed in its middle", whole[:half] + bytes([whole[half] ^ 0x55]) + whole[half + 1:]),
                       ("noise in its middle", whole[:half] + bytes(random.Random(3).randrange(256) for _ in range(900)) + whole[half + 900:])):
        with open(v, "wb") as f:
            f.write(data)
        vidseg.forget()
        n3 = cam.night()
        wrong, errors = [], 0
        for k in range(60):
            try:
                if n3.frame(60 + k)[0] != high8(fis[60 + k]):
                    wrong.append(k)
            except vidseg.VideoError:
                errors += 1
        try:
            whole_ok = [d for _, d in segments.Reader.open(cam.folder).chunk_frames(os.path.basename(v))] == [high8(fis[60 + k]) for k in range(60)]
        except vidseg.VideoError:
            whole_ok = None
        check("a video with %s: each frame is itself or an error, never another one (%d errors)" % (what, errors),
              not wrong and errors > 0 and state(n3) == before and whole_ok is None, (wrong[:10], errors, whole_ok))
    # its index damaged (where ffmpeg goes when a frame is asked), every other byte as it was
    cues = whole.rfind(b"\x1c\x53\xbb\x6b")
    rnd, wrong, errors = random.Random(11), [], 0
    for trial in range(25 if cues > 0 else 0):
        data = bytearray(whole)
        for _ in range(rnd.choice((1, 1, 2, 4))):
            data[rnd.randrange(cues + 5, len(whole))] = rnd.randrange(256)
        with open(v, "wb") as f:
            f.write(data)
        vidseg.forget()
        for k in (0, 26, 51, 59):
            try:
                if vidseg.read_frame(v, k, W, H) != high8(fis[60 + k]):
                    wrong.append((trial, k))
            except vidseg.VideoError:
                errors += 1
    check("a video whose index is damaged: each frame is itself or an error (%d errors in 100 frames asked)" % errors, cues > 0 and not wrong, (cues, wrong[:5]))
    # a video that does not start at the time 0 (cut or made by another tool): ffmpeg would count from its start
    ff, late = vidseg.tools()[0], os.path.join(os.path.dirname(os.path.dirname(v)), "late.mkv")
    with open(v, "wb") as f:
        f.write(whole)
    made = subprocess.run([ff, "-v", "error", "-nostdin", "-i", v, "-c", "copy", "-output_ts_offset", "0.08", "-f", "matroska", late], capture_output=True)
    if made.returncode == 0:
        os.replace(late, v)
        vidseg.forget()
        refused("a video whose first frame is not at the time 0 is not read", lambda: cam.night().frame(60 + 30), "not at 0")
    else:
        print("  SKIPPED: a video whose first frame is not at the time 0 (this ffmpeg did not make one)")
    with open(v, "wb") as f:
        f.write(b"not a video at all" * 50)
    vidseg.forget()
    refused("a file that is no video: an error", lambda: cam.night().frame(60), "")
    with open(v, "wb") as f:
        f.write(whole)
    vidseg.forget()
    check("... the video back: its frames again", cam.night().frame(60 + 59)[0] == high8(fis[60 + 59]))
    with mock.patch.object(vidseg, "tools", lambda: (None, None)):
        vidseg.forget()
        n4 = cam.night()
        check("without ffmpeg: the night is listed whole and its raw frames are read", state(n4) == before and n4.frame(0)[0] == pack(values(fis[0])))
        refused("... a frame of a video says what is missing", lambda: n4.frame(60), "ffmpeg is not installed")
    vidseg.forget()

    # every segment encoded
    for i in (0, 2, 5):
        encoded(cam.segs[i][0], "high" if i == 5 else "lossless")
    n5 = cam.night()
    worst = max(max(abs(a - b) for a, b in zip(n5.frame(g)[0], high8(fis[g]))) for g in range(total - 60, total, 7))
    check("every segment encoded: the same frames and times, and a video that is not lossless stays close to its frames",
          state(n5) == before and all(s.video for s in n5.idx.segs) and n5.frame(5)[0] == high8(fis[5]) and worst <= 16, worst)
    if True:
        check("... the page is told the night is on 8 bits", review.replay_info({"folder": [cam.folder]})["fmt_shown"] == "8 bits (H.264)")
    check("... still a night for the reader of the formats", segments.Reader.probe(cam.folder))


def test_place(base):
    """The frames ffmpeg gives are checked against the times of the frames asked, not only counted."""
    cam = Cam(os.path.join(base, "place"))
    v = encoded(cam.seg(T0, 130, 0))
    vidseg.forget()
    check("a video of 130 frames: a frame of its middle", vidseg.read_frame(v, 30, W, H) == high8(30) and vidseg.read_frame(v, 129, W, H) == high8(129))
    real = vidseg._seek
    for what, far in (("one frame", 1), ("a block", 25), ("three blocks", 75)):
        vidseg.forget()
        with mock.patch.object(vidseg, "_seek", lambda pts, k0, far=far: real(pts, min(k0 + far, len(pts) - 1))):
            refused("ffmpeg sent %s too far (as a damaged index would): as many frames come, and they are refused" % what,
                    lambda: vidseg.read_frame(v, 30, W, H), "other times")
    # the time written for one frame changed in the file (two bytes of its block), its pixels as they were: in the
    # list of the times it would stand at the rank of another frame, and the frames between be taken for their neighbours
    with open(v, "rb") as f:
        whole = f.read()
    spots = [i for i in range(len(whole) // 3, 2 * len(whole) // 3) if whole[i] == 0xA3
             and any(whole[i + 1] >> (8 - n) == 1 and whole[i + 1 + n] == 0x81 for n in (1, 2, 3))][:60]
    moved, wrong = 0, []
    for i in spots:
        n = next(n for n in (1, 2, 3) if whole[i + 1] >> (8 - n) == 1 and whole[i + 1 + n] == 0x81)
        at = i + 2 + n
        with open(v, "wb") as f:
            f.write(whole[:at] + b"\x13\x88" + whole[at + 2:])   # (5 s after the start of its cluster)
        vidseg.forget()
        try:
            vidseg.probe(v)
        except vidseg.VideoError as e:
            moved += "not regular" in str(e)
        for k in (5, 30, 55, 80, 105, 129):
            try:
                if vidseg.read_frame(v, k, W, H) != high8(k):
                    wrong.append((i, k))
            except vidseg.VideoError:
                pass
    with open(v, "wb") as f:
        f.write(whole)
    check("the time of one frame changed in the file (%d places tried, %d seen as times that are not regular): no frame is given for another" % (len(spots), moved),
          moved >= 3 and not wrong, (len(spots), moved, wrong[:5]))
    vidseg.forget()
    own = os.path.join(base, "place-tmp")   # (the temporary folder of this test alone: another one may run beside it)
    os.makedirs(own)
    with mock.patch.object(tempfile, "tempdir", own):
        ok = vidseg.read_frame(v, 30, W, H) == high8(30)
        vidseg.forget()
        with mock.patch.object(vidseg, "_seek", lambda pts, k0: real(pts, k0 + 25)):
            refused("... refused again", lambda: vidseg.read_frame(v, 30, W, H), "other times")
    check("... and the frame again once it is sent to the right place; no temporary file is left in either case", ok and os.listdir(own) == [], os.listdir(own))
    vidseg.forget()


def test_bits(base):
    """A night of 12 bits whose segments became videos of 10 and 12: read on these bits everywhere."""
    why = [w for w in map(encode.lacks, ("ffv1_10", "ffv1_12", "h264_10_high")) if w]
    if why:
        print("  (10 and 12 bits: %s)" % why[0])
        return
    cam = Cam(os.path.join(base, "bits"))
    for i in range(4):
        cam.seg(T0 + 60 * i, 60, 60 * i)
    for i, q in ((1, "ffv1_10"), (2, "ffv1_12"), (3, "h264_10_high")):
        encode.encode_file(cam.segs[i][0], q, encode.speeds(q)[0], geometry=(W, H, FMT), check="compare")
        os.remove(cam.segs[i][0])
    vidseg.forget()
    n = cam.night()
    got = {g: n.frame(g) for g in (5, 65, 130, 200)}
    word = lambda data: [data[i] | data[i + 1] << 8 for i in range(0, len(data), 2)]
    check("each segment says its own bits", [(s.fmt, s.codec) for s in n.idx.segs] == [(FMT, None), ("Mono10", "ffv1"), ("Mono12", "ffv1"), ("Mono10", "h264")], [(s.fmt, s.codec) for s in n.idx.segs])
    check("its frames: the 10 high bits, or all 12", word(got[65][0]) == [v >> 2 for v in values(65)] and word(got[130][0]) == values(130)
          and max(abs(a - (b >> 2)) for a, b in zip(word(got[200][0]), values(200))) <= encode.limits("h264_10_high")[0])
    check("... and what the page is told", [(m["fmt"], m.get("encoded"), m.get("bits")) for _, m in got.values()] == [
        (FMT, None, None), ("Mono10", "FFV1", 10), ("Mono12", "FFV1", 12), ("Mono10", "H.264", 10)], [m for _, m in got.values()])
    raw, same = [review.display_png(n.frame(g)[0], dict(n.frame(g)[1]), {"auto": ["0"], "scale": ["1"], "gain": ["4"]})[0] for g in (130,)], pack(values(130))
    check("the image of a frame on 12 bits is the one of its raw frame, low bits (gain) included", raw[0] == review.display_png(same, {"w": W, "h": H, "fmt": FMT}, {"auto": ["0"], "scale": ["1"], "gain": ["4"]})[0])
    s = segments.Reader.open(cam.folder)
    check("the reader of the formats: the values on their own bits", s.frame_format(65) == "Mono10" and list(int(v) for v in (s.pixels(65).reshape(-1) if hasattr(s.pixels(65), "reshape") else s.pixels(65))) == [v >> 2 for v in values(65)]
          and [len(d) for _, d in s.chunk_frames(os.path.basename(n.idx.segs[1].path))] == [2 * W * H] * 60)
    said = replay.night_summary(cam.folder)
    check("the list of the nights says how", said["encoded"] == 3 and said["encoded_as"] == "10 bits (FFV1)", said.get("encoded_as"))   # (no register here: the first video speaks)
    check("... and the night, all of them", review.replay_info({"folder": [cam.folder]})["fmt_shown"] == "%s + 10 bits (FFV1) + 12 bits (FFV1) + 10 bits (H.264)" % FMT)
    vidseg.forget()


def unzipped(data, folder):
    """The folder inside a ZIP, its sums checked."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        z.extractall(folder)
        tops = {x.split("/")[0] for x in z.namelist()}
    top = os.path.join(folder, tops.pop())
    sums = [x.split("  ", 1) for x in open(os.path.join(top, "SHA256SUMS")).read().splitlines()]
    check("... its files and their sums", not tops and all(hashlib.sha256(open(os.path.join(top, n), "rb").read()).hexdigest() == h for h, n in sums)
          and {n for _, n in sums} | {"SHA256SUMS"} == set(os.listdir(top)), sorted(os.listdir(top)))
    return top


def test_extract(base):
    """The frames of a passage in a ZIP, for the Viewer of Campaign: raw ones, those of videos, those of an event."""
    cam = Cam(os.path.join(base, "extract"))
    made = [q for q in ("lossless", "h264_10_high", "ffv1_12") if not encode.lacks(q)]
    for i in range(1 + len(made)):
        cam.seg(T0 + 60 * i, 60, 60 * i)
    for i, q in enumerate(made, 1):
        sheet = encode.encode_file(cam.segs[i][0], q, encode.speeds(q)[0], geometry=(W, H, FMT), check="compare")
        os.remove(cam.segs[i][0])
        if q != "ffv1_12":   # (one the register says nothing of)
            encoded_reg.add(cam.p.recording, {"segment": os.path.basename(cam.segs[i][0]), "launch": 1, "video": sheet})
    vidseg.forget()
    n = cam.night()
    ask = lambda a, b, fmt="bin", out=None, **q: review.replay_extract(dict({"folder": [cam.folder], "a": [str(a)], "b": [str(b)], "fmt": [fmt]}, **q), out, base)

    def take(a, b, fmt):
        out = io.BytesIO()
        info = ask(a, b, fmt, out)
        return info, unzipped(out.getvalue(), tempfile.mkdtemp(dir=base))
    flat = lambda px: [int(v) for v in (px.reshape(-1) if hasattr(px, "reshape") else px)]
    for i, q in enumerate([None] + made):
        f, a, b = encode.QUALITIES[q] if q else None, 60 * i + 20, 60 * i + 49   # (across two blocks of the video)
        said = ask(a, b)
        bits = f.bits if f else 12
        what = encode.title(q) if q else "raw frames"
        fb = vidseg.frame_size(W, H, bits) if f else FB
        kept = {None: None, "ffv1_12": "FFV1, 12 bits"}.get(q, what)
        check("%s: what it would be" % what, said == {"first": a, "last": b, "frames": 30, "bytes": 30 * fb, "max_bytes": review.EXTRACT_MAX_BYTES, "kept": kept}, said)
        for fmt in ("bin", "binz"):
            info, top = take(a, b, fmt)
            s = segments.Reader.open(top)
            good = s.frames == 30 and s.pixel_format == ("Mono%d" % bits if f else FMT) and all(s.frame(k) == n.frame(a + k)[0] for k in range(30)) \
                and all(abs(s.time_of(k) - n.frame_utc(*n.locate(a + k)[1:])) < 1e-6 for k in (0, 17, 29))
            check("%s, %s: read as a night of its own, the same frames and times" % (what, fmt), good, (s.frames, s.pixel_format))
            if f and (f.lossless or q == "ffv1_12"):
                check("... the high bits of the camera", flat(s.pixels(9)) == [v >> (12 - bits) for v in values(a + 9)])
            note = open(os.path.join(top, "README.txt")).read()
            check("... the README says what they are", ("KEPT IN A VIDEO (%s)" % kept in note and ("multiply it by %d " % (1 << (12 - bits)) in note) == (bits < 12)
                  and ("exactly those" in note, "a few levels" in note, "not known" in note) == ((q == "lossless"), q == "h264_10_high", q == "ffv1_12")) if f else
                  "as the camera gave them" in note and "VIDEO" not in note, note[-500:])
            check("... nothing of the machine is in it", base not in note and base not in open(glob.glob(os.path.join(top, "session_*.json"))[0]).read())
        info, top = take(a, b, "fits")
        raw = open(os.path.join(top, "frames.fits"), "rb").read()
        px = array.array("h", raw[2880 + 2 * W * H * 4:2880 + 2 * W * H * 5])
        px.byteswap() if sys.byteorder == "little" else None
        rows = [px[r * W:(r + 1) * W].tolist() for r in range(H)][::-1]
        s = segments.Reader.open(cam.folder)
        check("%s, fits: the values of a frame, its rows from the bottom" % what, [v for r in rows for v in r] == flat(s.pixels(a + 4)) and info["name"].endswith("_%d-%d.zip" % (a + 1, b + 1)), info)
        check("... its times, and how it was kept", open(os.path.join(top, "frames.csv")).read().count("\n") == 31 and (b"KEPTAS" in raw[:2880]) == bool(f))

    # the same frames encoded in the ZIP, as the codec of a night does it
    for q in [q for q in ("lossless", "h264_10_high", "h265_10_lossless", "ffv1_12") if not encode.lacks(q)]:
        f, out, told = encode.QUALITIES[q], io.BytesIO(), []
        said = ask(20, 49, "mkv", quality=[q])
        check("in videos, %s: what it would be" % encode.title(q), (said["quality"], said["frames"], said["piece"], said["width"]) == (q, 30, 30 * FB, W), said)
        review.replay_extract({"folder": [cam.folder], "a": ["20"], "b": ["49"], "fmt": ["mkv"], "quality": [q]}, out, base, lambda d, t: told.append((d, t)))
        top = unzipped(out.getvalue(), tempfile.mkdtemp(dir=base))
        s, files = segments.Reader.open(top), sorted(x.split(".")[-1] for x in os.listdir(top))
        check("... a night of its own, in a video", s.frames == 30 and s.pixel_format == "Mono%d" % f.bits and files.count("mkv") == 1 and not {"bin", "binz", "part"} & set(files)
              and all(abs(s.time_of(k) - n.frame_utc(*n.locate(20 + k)[1:])) < 1e-6 for k in (0, 17, 29)), (s.frames, s.pixel_format, files))
        worst = max(abs(x - (v >> (12 - f.bits))) for x, v in zip(flat(s.pixels(9)), values(29)))
        check("... the high bits of the camera", worst == 0 if f.lossless else worst <= encode.limits(q)[0], worst)
        note, sheets = open(os.path.join(top, "README.txt")).read(), json.load(open(os.path.join(top, "videos.json")))
        check("... what it is, compared, nothing of the machine", encode.title(q) in note and sheets[0]["check"]["level"] == "compare" and base not in note + json.dumps(sheets), sheets)
        check("... how far it is, to its last frame, never back", told[-1] == (30, 30) and told == sorted(told), told[-3:])
        check("... nothing is left beside", not glob.glob(os.path.join(base, "catalog_extract_*")))

    def refused(**q):
        try:
            ask(q.pop("a", 20), q.pop("b", 49), "mkv", **q)
        except review.extract.DownloadError as e:
            return str(e)
    check("refused, with why: no such quality, no such speed, more bits than these frames have", "quality" in refused() and "speed" in refused(quality=["lossless"], speed=["warp"])
          and "not on 10 bits" in refused(a=80, b=109, quality=["h264_10_lossless"]), refused(a=80, b=109, quality=["h264_10_lossless"]))

    class Enough(Exception):
        pass

    def enough(d, t):
        if d >= 10:
            raise Enough()
    try:
        review.replay_extract({"folder": [cam.folder], "a": ["20"], "b": ["49"], "fmt": ["mkv"], "quality": ["lossless"]}, io.BytesIO(), base, enough)
        ended = False
    except Enough:
        ended = True
    check("stopped while it encodes: nothing is left", ended and not glob.glob(os.path.join(base, "catalog_extract_*")))

    told = []
    review.replay_extract({"folder": [cam.folder], "a": ["72"], "b": ["80"], "fmt": ["fits"]}, io.BytesIO(), None, lambda d, t: told.append((d, t)))
    check("how far an extract is: frame by frame", told == [(k, 9) for k in range(1, 10)], told)
    # metadata.json: what is known of the passage
    from meteorlink.recording import metadata
    from meteorlink.recording import video as video_out
    gt_dir = cam.p.ground_truth
    os.makedirs(gt_dir, exist_ok=True)
    gen = [n.idx.gen()]
    one = lambda x, y, cls: review.gt_save({"folder": cam.folder, "gen": gen[0], "entry": {"class": cls, "gbeg": x, "gend": y, "xbeg": 5, "ybeg": 6, "xend": 20, "yend": 9, "note": "né"}})
    done = [one(70, 75, "meteor"), one(85, 130, "plane"), one(5, 8, "star")]
    check("(three labels)", all(d[0] == 200 for d in done), [d[:2] for d in done])
    os.makedirs(cam.p.time, exist_ok=True)
    cam.put(os.path.join(cam.p.time, "gps_20261218_131900.json"), "\n".join(['{"class":"SKY"}', '{"class":"TPV","mode":1}', "cut"] + [
        json.dumps({"class": "TPV", "mode": 3, "lat": 48.5 + d, "lon": 2.25 - d, "altMSL": 100 + d}) for d in (0, 0.001, -0.001)]) + "\n")
    _, top = take(72, 101, "bin")
    md = json.load(open(os.path.join(top, "metadata.json"), encoding="utf-8"))
    check("metadata.json: the frames, each with its time", md["format"] == metadata.FORMAT and md["frames"] == {"count": 30, "night_first": 72, "night_last": 101, "night_total": n.idx.total}
          and len(md["utc"]) == 30 and md["utc"][3] == metadata.iso(n.frame_utc(*n.locate(75)[1:])), md["frames"])
    check("... the labels that are in it even in part, counted from its first frame", [(x["class"], x["first"], x["last"], x["start"], x["note"]) for x in md["labels"]] == [
        ("meteor", -2, 3, {"x": 5, "y": 6}, "né"), ("plane", 13, 58, {"x": 5, "y": 6}, "né")], md["labels"])
    check("... each numbered here and in the night", [(x["index"], x["name"], x["night_first"], x["night_last"]) for x in md["labels"]] == [(0, "G2", 70, 75), (1, "G3", 85, 130)]
          and [x["id"] for x in md["labels"]] == [done[0][1]["id"], done[1][1]["id"]] and all(x["first"] + md["frames"]["night_first"] == x["night_first"] for x in md["labels"]), md["labels"])
    check("... how its frames were kept", md["segments"][0]["video"]["bits"] == encode.QUALITIES[made[0]].bits and md["segments"][0]["video"]["multiply_by"] == 16
          and md["segments"][0]["video"]["quality"] == "lossless" and md["camera"]["width"] == W, md["segments"])
    odd = [{"num": 7, "class": float("nan"), "note": "a\ud800b", "gbeg": 80, "gend": 80, "xbeg": 10 ** 400, "links": 5, "unlinks": {}, "end_absent": True}]
    pieces = extract.plan(n, 72, 101)[2]
    md = json.loads(metadata.dump(metadata.build(n, 72, 101, pieces, odd, [{"tid": 9, "gbeg": 90, "gend": 95}, {"tid": 3, "gbeg": 75, "gend": 76, "approx": True}, {"tid": 1, "gbeg": 5, "gend": 9}], {}, "f")))
    check("... a label of any form does not prevent it; one without its last frame says so", md["labels"][0]["class"] is None and md["labels"][0]["note"] == "a?b"
          and (md["labels"][0]["first"], md["labels"][0]["last"], md["labels"][0]["start"]) == (8, None, None) and (md["labels"][0]["night_first"], md["labels"][0]["night_last"]) == (80, None), md["labels"])
    check("... the detections in the order they begin, those of the passage only", [(x["index"], x["name"], x["first"], x["night_first"], x["night_last"]) for x in md["detections"]] == [(0, "T3", 3, 75, 76), (1, "T9", 18, 90, 95)], md["detections"])
    both = [{"num": 2, "id": "b", "gbeg": 80, "gend": 82}, {"num": 1, "id": "a", "gbeg": 80, "gend": 95}]
    check("... two labels that begin together: in the order of their numbers", [x["id"] for x in metadata.labels_of(n, 72, 101, both, {}, "f")["labels"]] == ["a", "b"])
    check("... a track without a launch, and a guessed one", md["detections"][0]["id"] == "3" and md["detections"][0]["approximate"] is True, md["detections"])
    md = json.load(open(os.path.join(top, "metadata.json"), encoding="utf-8"))
    check("... no place unless it is asked", "position" not in md and "48." not in json.dumps(md))
    out = io.BytesIO()
    ask(72, 80, "bin", out, place=["1"])
    md = json.load(open(os.path.join(unzipped(out.getvalue(), tempfile.mkdtemp(dir=base)), "metadata.json")))
    check("... asked: the middle of what the GPS of the night said", md["position"] == {"lat": 48.5, "lon": 2.25, "alt_m": 100.0, "source": "the GPS of the night", "fixes": 3}, md.get("position"))
    if video_out.available():
        name, body = review.replay_metadata({"folder": [cam.folder], "a": ["62"], "b": ["82"], "scale": ["1"], "speed": ["0.5"], "gain": ["2"], "x": ["4"], "y": ["2"], "w": ["32"], "h": ["20"]})
        md = json.loads(body)
        check("the metadata of a video: its name, the part of the image, its speed, what is drawn", name.endswith("_63-83.json") and md["file"] == name[:-5] + ".mp4"
              and md["video"]["crop"] == {"x": 4, "y": 2, "width": 32, "height": 20} and md["video"]["speed"] == 0.5 and md["video"]["drawn"] == [] and md["video"]["display"]["gain"] == 4
              and [(x["first"], x["last"], bool(x["video"])) for x in md["segments"]] == [(0, 20, True)], md)
        try:
            review.replay_metadata({"folder": [cam.folder], "a": ["5"], "b": ["2"]})
            check("... refused when the video is", False)
        except video_out.VideoError:
            check("... refused when the video is", True)
    name, body = review.replay_passage({"folder": [cam.folder], "a": ["50"], "b": ["70"], "place": ["1"]}, None)
    md = json.loads(body)
    check("the metadata of a passage through a stop of the recording, of which no video is made: without what a video shows", "video" not in md and md["holes"] and len(md["utc"]) == 21
          and md["file"] == name and md["position"]["lat"] == 48.5 and [(x["first"], x["last"], bool(x["video"])) for x in md["segments"]] == [(0, 9, False), (10, 20, True)], md["segments"])
    if video_out.available():
        md = json.loads(review.replay_passage({"folder": [cam.folder], "a": ["62"], "b": ["82"], "scale": ["2"]}, None)[1])
        check("... and with it when one can be", md["video"]["scale"] == 2 and md["file"].endswith("_63-83.mp4"), md.get("video"))
    for q, most, what in (({"a": ["62"], "b": ["82"]}, 20, "more than one may ask"), ({"a": ["82"], "b": ["62"]}, None, "the end before the start"), ({"a": ["1"], "b": ["5"], "gen": ["0-0"]}, None, "numbered again")):
        try:
            review.replay_passage(dict({"folder": [cam.folder]}, **q), most)
            check("... refused: " + what, False)
        except video_out.VideoError:
            check("... refused: " + what, True)
    check("... asked whether it can be given: nothing is made", review.replay_passage({"folder": [cam.folder], "a": ["50"], "b": ["70"], "check": ["1"]}, None)[1] is None)
    name, body = review.replay_labels({"folder": [cam.folder], "a": ["72"], "b": ["101"]})
    md = json.loads(body)
    check("the labels of a passage, with their times", md["format"] == "meteorlink-labels" and [(x["class"], x["first"], x["last"]) for x in md["labels"]] == [("meteor", -2, 3), ("plane", 13, 58)]
          and md["labels"][0]["first_utc"] == metadata.iso(n.frame_utc(*n.locate(70)[1:])) and name.endswith("_73-102_labels.json") and "author" not in body.decode(), (name, md["labels"]))
    name, body = review.replay_labels({"folder": [cam.folder]})
    check("... and of the whole night", [(x["index"], x["first"], x["night_first"]) for x in json.loads(body)["labels"]] == [(0, 5, 5), (1, 70, 70), (2, 85, 85)] and re.search(r"[^0-9]_labels\.json$|[a-zA-Z]_labels\.json$", name) is not None and "_1-" not in name, name)
    os.remove(os.path.join(cam.p.time, "gps_20261218_131900.json"))
    check("a night without a GPS has no place to tell", metadata.position(n, n.idx.segs[0].utc0) is None)

    def refused_x(what, call, word):
        try:
            call()
            check(what, False, "no error")
        except extract.DownloadError as e:
            check(what, word in str(e), e)
    refused_x("raw frames and those of a video together: refused, said", lambda: ask(50, 70), "several ways")
    refused_x("an empty range", lambda: ask(20, 10), "empty")
    refused_x("a format that is not one", lambda: ask(1, 2, "tar"), "bad parameter")
    refused_x("no number", lambda: ask("x", 2), "bad parameter")
    limited = lambda a, b, most: review.replay_extract({"folder": [cam.folder], "a": [str(a)], "b": [str(b)], "fmt": ["bin"]}, most=most)
    refused_x("too heavy: refused, with its weight", lambda: limited(0, 20, 10 * FB), "at most")
    check("... and not for who has no limit", limited(0, 20, None)["frames"] == 21 and limited(0, 20, None)["max_bytes"] is None)
    with mock.patch.object(extract, "_form", side_effect=AssertionError("a file was looked at")):
        refused_x("a whole night asked: refused before its files are looked at", lambda: limited(0, 10 ** 8, 10 * W * H), "at least")
    refused_x("asked on a timeline of before: refused", lambda: ask(0, 5, gen=["1:2"]), "no extract was made")
    with mock.patch.object(extract, "_form_of", lambda *a, real=extract._form_of: real(*a)._replace(fmt="Mono12")):
        refused_x("a segment encoded while the extract is made: refused, never frames of two forms", lambda: take(0, 5, "bin"), "ask for it again")
    # the route
    from meteorlink import web
    sent = []

    class Page:
        headers = {}
        identify = lambda self: {"operator": False}
        send_json = lambda self, code, obj: sent.append((code, obj))

        def send_file(self, path, ctype, extra=None):
            sent.append((ctype, extra, open(path, "rb").read(2), os.path.dirname(path)))
    with mock.patch.object(web, "STATE_DIR", base):
        get = lambda **q: web.Handler.get_replay_extract(Page(), {k: [str(v)] for k, v in dict({"folder": cam.folder, "a": 65, "b": 70}, **q).items()})
        get(check=1), get(), get(a=50), get(folder="/nowhere")
    check("the server: what it would be, the ZIP, what cannot be made, a folder that is not one of the nights", sent[0][0] == 200 and sent[0][1]["frames"] == 6
          and sent[1][0] == "application/zip" and sent[1][2] == b"PK" and "night_" in sent[1][1]["Content-Disposition"] and sent[2][0] == 400 and sent[3][0] == 404, sent)
    del sent[:]
    with mock.patch.object(web, "STATE_DIR", base), mock.patch.object(web.shutil, "disk_usage", lambda p: mock.Mock(free=10)):
        get(check=1), get()
    check("... no room on the machine: said before it is asked, and when it is", [x[0] for x in sent] == [507, 507] and not glob.glob(os.path.join(base, ".extract-*")), sent)
    del sent[:]
    os.makedirs(os.path.join(base, ".extract-old"))
    with mock.patch.object(web, "STATE_DIR", base), web.EXTRACT_LOCK:
        get(check=1), get()
        web.sweep_extracts()
    check("... while another one is made: said too; what a server killed left goes when it starts", sent[0][1].get("busy") is True and sent[1][0] == 503 and not glob.glob(os.path.join(base, ".extract-*")), sent)
    check("... nothing of it stays on the disk", not glob.glob(os.path.join(base, ".extract-*")) and not web.EXTRACT_LOCK.locked())
    vidseg.forget()


def test_ahead(base):
    """One decoding for all who ask for a block, and the blocks a playback will ask decoded before it does."""
    cam = Cam(os.path.join(base, "ahead"))
    for i in range(3):
        cam.seg(T0 + 60 * i, 60, 60 * i)
    v1, v2 = steady(cam.segs[1][0]), steady(cam.segs[2][0])   # (a raw segment, then two videos)
    check("the blocks start on key frames, with the whole groups that fit",
          list(vidseg._layout(v1)[3]) == [0, 25, 50] and list(vidseg._cuts([0, 24, 48], 60, 25)) == [0, 24, 48]
          and list(vidseg._cuts([0, 7, 15, 20, 26], 30, 25)) == [0, 20] and list(vidseg._cuts([0, 25], 60, 10)) == [0, 10, 20, 25, 35, 45, 55]
          and list(vidseg._cuts([0], 60, 25)) == [0, 25, 50])
    _, _, pts, keys = vidseg._layout(v1)[:4]
    at = [vidseg._jump(pts, keys, k) for k in (0, 7, 25, 50)]
    check("a block that starts on a key frame is decoded from it: a place inside its group, the step back of ffmpeg taken or not", at[:2] == [None, None]
          and all(pts[k] < a - vidseg.SEEK_BACK and a < pts[min(k + 24, 59)] for k, a in ((25, at[2]), (50, at[3])))
          and vidseg._jump(pts, [0, 25, 29, 50], 25) is None, at)
    runs, init = [], vidseg._Run.__init__
    with mock.patch.object(vidseg._Run, "__init__", lambda self, *a: (runs.append(a[3:]), init(self, *a))[1]):
        check("... its frames, in one run", vidseg._decode(v1, W, H, 25, 35) == [high8(60 + k) for k in range(25, 60)] and len(runs) == 1, runs)
        del runs[:]
        with mock.patch.object(vidseg, "_jump", lambda pts, keys, k0: pts[3]):
            check("... an ffmpeg that goes elsewhere: refused, then the sure way", vidseg._decode(v1, W, H, 25, 25) == [high8(60 + k) for k in range(25, 50)] and len(runs) == 2, runs)
            check("... and it is not sent so again", vidseg._decode(v1, W, H, 25, 25) == [high8(60 + k) for k in range(25, 50)] and len(runs) == 3, runs)
    with mock.patch.object(vidseg, "BLOCK_BYTES", 1):
        check("... an image larger than the memory of a block: one at a time", vidseg._place(v1, 7, W, H)[1:] == (7, 1))
    real, calls, gate = vidseg._decode, [], threading.Event()

    def decode(path, w, h, k0, count, made=None):
        calls.append((os.path.basename(path), k0, threading.current_thread().name, count))
        gate.wait(20)
        return real(path, w, h, k0, count, made)

    def wait(cond, seconds=20):
        end = time.monotonic() + seconds
        while not cond() and time.monotonic() < end:
            time.sleep(0.005)
        return cond()

    def together(ks, path=v1):   # these frames asked at once, each by its thread; decoding starts once all have asked
        out = {}

        def one(k):
            try:
                out[k] = vidseg.read_frame(path, k, W, H)
            except Exception as e:
                out[k] = e
        ts = [threading.Thread(target=one, args=(k,), daemon=True) for k in ks]
        for t in ts:
            t.start()
        wait(lambda: calls)
        time.sleep(0.5)   # (the others are waiting by now)
        gate.set()
        for t in ts:
            t.join(30)
        return out

    idle = lambda: not vidseg._AHEAD[0] and not vidseg._WANTED and not vidseg._RUNNING
    with mock.patch.object(vidseg, "_decode", decode):
        vidseg.forget()
        out = together((25, 26, 30, 49))
        check("four frames of a block asked at once: decoded once, each is its own frame",
              len(calls) == 1 and out == {k: high8(60 + k) for k in (25, 26, 30, 49)} and idle(), calls)
        calls.clear(), gate.clear(), vidseg.forget()
        with mock.patch.multiple(vidseg, _seek=lambda pts, k0: pts[-1], _jump=lambda *a: None):
            out = together((25, 26, 30))
        check("... a block that cannot be decoded: the error for each of them, from one decoding",
              len(calls) == 1 and all(isinstance(e, vidseg.VideoError) for e in out.values()) and len({str(e) for e in out.values()}) == 1 and idle(), (calls, out.values()))
        calls.clear(), gate.clear(), vidseg.forget()

        def broken(path, w, h, k0, count, made=None):
            calls.append(1)
            gate.wait(20)
            if len(calls) == 1:
                raise MemoryError()
            return real(path, w, h, k0, count, made)
        with mock.patch.object(vidseg, "_decode", broken):
            out = together((25, 26, 30))
        check("... the thread that decodes stopped by something else: the others have their frames all the same",
              sorted(type(x).__name__ for x in out.values()) == ["MemoryError", "bytes", "bytes"] and len(calls) == 2 and idle(), (calls, [type(x) for x in out.values()]))

        gate.set()
        ask = lambda g, **q: review.replay_frame(dict({"folder": [cam.folder], "g": [str(g)], "scale": ["1"]}, **q))[1]
        cam.night()
        calls.clear(), vidseg.forget()
        ask(35)
        check("a raw frame asked by hand: nothing is decoded ahead", not calls and idle(), calls)
        ask(5, play=["1"])
        check("a raw frame played far from the video: nothing either", not calls and idle(), calls)
        ask(35, play=["1"])
        check("a raw frame played before a segment that is a video: the layout of that file is read first, aside",
              wait(idle) and not calls and vidseg._known(v1), calls)
        ask(36, play=["1"])
        check("... then its first blocks are decoded, together, by a thread of their own",
              wait(lambda: calls and idle()) and calls == [(os.path.basename(v1), 0, "vidseg-ahead", 50)], calls)
        check("... and each holds its frames", all(vidseg.read_frame(v1, k, W, H) == high8(60 + k) for k in (0, 24, 25, 49)) and len(calls) == 1, calls)
        calls.clear(), vidseg.forget()
        for g in range(30, 180):   # played to the end of the night, the blocks made ready each time
            meta = ask(g, play=["1"])
            wait(idle)
            if meta["g"] != g:
                break
        mine = [c for c in calls if c[2] != "vidseg-ahead"]
        check("a playback over the raw segment and both videos: each block decoded once, ahead, none by a request",
              not mine and sorted((c[0], k) for c in calls for k in range(c[1], c[1] + c[3])) == [(os.path.basename(v), k) for v in (v1, v2) for k in range(60)], calls)
        check("... and the frames it made ready are the right ones", all(vidseg.read_frame(v, k, W, H) == high8(f0 + k)
              for v, f0 in ((v1, 60), (v2, 120)) for k in (0, 24, 25, 59)))
        check("... no thread is left", wait(lambda: not [t for t in threading.enumerate() if t.name == "vidseg-ahead"]))

        # a video that does not decode: tried once ahead, and the error is the one of the frame asked
        calls.clear(), vidseg.forget()
        with mock.patch.multiple(vidseg, _seek=lambda pts, k0: pts[-1], _jump=lambda *a: None):
            for _ in range(5):   # (the first one reads the layout of the file)
                vidseg.read_ahead([(v1, 30, W, H)])
                wait(idle)
            check("a block that cannot be decoded is tried ahead once, without an error", len(calls) == 1 and idle(), calls)
            refused("... and the frame asked says why", lambda: vidseg.read_frame(v1, 30, W, H), "")
        vidseg.read_ahead([(v1, 60, W, H)]), vidseg.read_ahead([(v1 + "x", 0, W, H)])
        check("a frame that does not exist, a video that is not there: nothing happens", idle())
        calls.clear(), gate.clear(), vidseg.forget()
        with mock.patch.object(vidseg, "BLOCK_BYTES", W * H * 5):   # (blocks of 5 frames: many of them)
            vidseg.probe(v1)
            for k in range(0, 60, 5):
                vidseg.read_ahead([(v1, k, W, H)])
            wait(lambda: calls)
            few = len(vidseg._WANTED) <= vidseg.WANTED_KEPT
            gate.set()
            wait(idle)
        check("many blocks wanted at once: the oldest wishes are dropped, one thread", few and len(calls) <= vidseg.WANTED_KEPT + 1
              and {c[2] for c in calls} == {"vidseg-ahead"}, calls)
        calls.clear(), vidseg.forget()
        bad = []
        with mock.patch.object(vidseg, "BLOCK_BYTES", W * H * 5), mock.patch.object(vidseg, "KEPT_BYTES", W * H * 5 * 5):   # (room for 5 blocks)
            for k in range(50):   # two playbacks at once, in two places (not to the end: the first would go on in the second video)
                for v, g0 in ((v1, 60), (v2, 120)):
                    n = review.get_night(cam.folder)
                    if n.view(g0 + k)[0] != high8(g0 + k):
                        bad.append(g0 + k)
                    n.read_ahead(g0 + k)
                    wait(idle)
            kept = vidseg._KEPT[0] == sum(sum(map(len, b[0])) for b in vidseg._BLOCKS.values()) <= W * H * 5 * 5
        check("two playbacks at once in a memory too small for both: no block is decoded twice, the frames are right",
              not bad and sum(c[3] for c in calls) == len({(c[0], k) for c in calls for k in range(c[1], c[1] + c[3])}) >= 100 and kept, (bad[:5], len(calls), kept))
        calls.clear(), vidseg.forget()
        late = [0]
        with mock.patch.object(vidseg, "BLOCK_BYTES", W * H * 5), mock.patch.object(vidseg, "KEPT_BYTES", W * H * 5 * 5), \
                mock.patch.object(vidseg.time, "monotonic", lambda t=time.monotonic: t() + late[0]):
            for g in range(60, 180):   # one playback, eight times faster than the time a block stays in use would let
                review.get_night(cam.folder).view(g)
                review.get_night(cam.folder).read_ahead(g)
                until = time.time() + 20
                while not idle() and time.time() < until:
                    time.sleep(0.002)
                late[0] += 0.04
        check("... one playback in it: every block but the first is ready before it is asked",
              sum(c[3] for c in calls) == 120 and [c[:2] for c in calls if c[2] != "vidseg-ahead"] == [(os.path.basename(v1), 0)], calls)

        # a page that stands on a frame: what a playback from there needs first, and how far it is
        ready = lambda g: review.replay_ready({"folder": [cam.folder], "g": [str(g)]})["ready"]
        calls.clear(), vidseg.forget()
        check("raw frames: ready at once, nothing decoded", ready(5) == 1 and idle() and not calls, calls)
        vidseg.probe(v1), vidseg.probe(v2), gate.clear()
        first = ready(61)
        wait(lambda: calls)
        again = [ready(61) for _ in range(3)]
        check("a frame of a video: its block and the two that follow are made ready, asked again or not", first == 0 and again == [0, 0, 0]
              and calls == [(os.path.basename(v1), 0, "vidseg-ahead", 50)] and len(vidseg._WANTED) == 1, (first, again, calls, len(vidseg._WANTED)))
        ready(125)
        check("... the page goes elsewhere: what was not begun is dropped", [k[0] for k in vidseg._WANTED] == [v2, v2, v2], list(vidseg._WANTED))
        vidseg.read_ahead([(v2, 5, W, H)])
        ready(61)
        check("... but not what a playback waits for", [(k[0], k[5]) for k in vidseg._WANTED][0] == (v2, 0), list(vidseg._WANTED))
        gate.set()
        check("... ready once all is decoded", wait(idle) and ready(61) == 1 and ready(125) < 1 and wait(idle) and ready(125) == 1, calls)
        n = len(calls)
        check("... then nothing more is decoded for its frames", vidseg.read_frame(v1, 1, W, H) == high8(61) and vidseg.read_frame(v1, 59, W, H) == high8(119) and len(calls) == n)
        vidseg.forget(), vidseg.probe(v2)
        check("... the end of the night: what is left of it", ready(179) < 1 and wait(idle) and ready(179) == 1)
        made = vidseg._Decoding([30], 25)
        vidseg.forget()
        vidseg.probe(v1)
        with mock.patch.dict(vidseg._RUNNING, {vidseg._place(v1, 25, W, H)[0]: made}):
            part = vidseg.prepare([(v1, 30, W, H)])
            made.made[0] = 50
            check("... how far a block is while it is decoded, never whole before it was checked", part == 5 / 25 and vidseg.prepare([(v1, 30, W, H)]) == 24 / 25, part)
        calls.clear(), vidseg.forget()
        vidseg.probe(v1)
        with mock.patch.multiple(vidseg, _seek=lambda pts, k0: pts[-1], _jump=lambda *a: None), mock.patch.object(vidseg._Run, "_times", lambda self: []):
            ready(61)
            wait(idle)
            check("a video that does not decode: said ready, the frame asked says why", ready(61) == 1 and idle() and not vidseg._BLOCKS, calls)

        def second(path, w, h, k0, count, made=None):   # (its second block is the wrong one)
            calls.append((k0, count))
            gate.wait(20)
            if k0 + count > 25:
                raise vidseg.VideoError("broken")
            return real(path, w, h, k0, count, made)
        calls.clear(), gate.clear(), vidseg.forget()
        vidseg.probe(v1)
        with mock.patch.object(vidseg, "_decode", second):
            vidseg.prepare([(v1, 0, W, H), (v1, 25, W, H)])
            wait(lambda: calls)
            out = together((3, 30))
        check("two blocks decoded together, the second one wrong: who waits for the first has its frame", out[3] == high8(63)
              and isinstance(out[30], vidseg.VideoError) and sorted(calls) == [(0, 25), (0, 50), (25, 25)], (calls, type(out[30])))
        other = os.path.join(base, "others", "2026-12-18")   # a folder of videos that are not segments
        os.makedirs(other)
        shutil.copy(v1, os.path.join(other, "sky_20261218_132000.mkv"))
        n = review.get_night(other)
        n.refresh(max_age=0)
        with mock.patch.object(vidseg, "_place", lambda *a: calls.append("asked")):
            calls.clear()
            n.read_ahead(0)
        check("a folder of videos of another tool is not read ahead here", type(n) is not replay.Night and n.idx.total > 0 and not calls, (type(n), n.idx.total, calls))
        with mock.patch.object(threading.Thread, "start", side_effect=RuntimeError("no more threads")):
            vidseg.forget()
            vidseg.read_ahead([(v1, 0, W, H)])
        check("no thread left on the machine: nothing is wanted, the frames still come", idle() and vidseg.read_frame(v1, 0, W, H) == high8(60))

    # during a night the page asks the same, and nothing is decoded ahead
    from meteorlink import web
    from meteorlink.machine import cores
    asked = []

    class Page:
        send_json = send_bytes = lambda self, *a, **k: None
    for running in (True, False):
        with mock.patch.object(web, "GATE", cores.Gate(lambda running=running: running)), \
                mock.patch.object(web, "replay_frame", lambda q: (asked.append(q), (b"", {}))[1]):
            web.Handler.get_replay_frame(Page(), {"g": ["1"], "play": ["1"]})
        with mock.patch.object(web, "GATE", cores.Gate(lambda running=running: running)), \
                mock.patch.object(web, "replay_ready", lambda q: (asked.append("ready"), {"ready": 0.5})[1]):
            sent = []
            page = Page()
            page.send_json = lambda *a: sent.append(a)
            web.Handler.get_replay_ready(page, {"g": ["1"]})
            check("... and a page that asks what is ready %s" % ("is told that all is" if running else "is answered"), sent == [(200, {"ready": 1.0 if running else 0.5})], sent)
    check("one look at the videos, without a night only", asked.count("ready") == 1)
    asked = [a for a in asked if a != "ready"]
    check("while a night runs the server does not decode ahead, it does otherwise", asked == [{"g": ["1"]}, {"g": ["1"], "play": ["1"]}], asked)
    vidseg.forget()


def test_event(base):
    """The frames of a segment that is gone, read in an event whose file of frames was encoded."""
    cam = Cam(os.path.join(base, "event"))
    for i in range(3):
        cam.seg(T0 + 60 * i, 40, 40 * i)
    cam.launch(1)
    n0 = cam.night()
    before = state(n0)
    sheet = events.write(cam.p.events, 1, [(cam.segs[1][0], 10, 20)], about={"why": ["meteor"]}, frame_bytes=FB)
    name = sheet["event"]
    path = cam.segs[1][0]
    os.makedirs(os.path.dirname(cam.p.removed), exist_ok=True)
    cam.put(cam.p.removed, json.dumps({"segment": os.path.basename(path), "frames": 40, "launch": 1, "first": 40, "last": 79}) + "\n", "a")
    os.remove(path)
    n1 = cam.night()
    data, meta = n1.frame(40 + 15)
    check("an event as it was written gives the frames of its segment that is gone", state(n1) == before and data == pack(values(55)) and not n1.has_video()
          and meta.get("event") == name and meta["fmt"] == FMT, meta)
    encoded(events.images_path(cam.p.events, name))
    vidseg.forget()
    n2 = cam.night()
    got = [n2.frame(40 + k) for k in (29, 10, 17)]
    check("... its file of frames encoded: the same frames on 8 bits, under the same numbers and times",
          state(n2) == before and [d for d, _ in got] == [high8(40 + k) for k in (29, 10, 17)]
          and all(m.get("event") == name and m["fmt"] == "Mono8" and m.get("encoded") == "H.264" for _, m in got), [m for _, m in got])
    out = io.BytesIO()
    extract.extract(n2, 50, 59, "bin", lambda *_: b"{}", {"dataset": "d", "session": "s", "title": "t"}, out)
    top = unzipped(out.getvalue(), tempfile.mkdtemp(dir=base))
    ses = segments.Reader.open(top)
    check("... an extract gives the frames of an event that was encoded", ses.frames == 10 and all(ses.frame(k) == high8(50 + k) for k in range(10)))
    for a, b, what in ((45, 55, "before the event"), (65, 75, "after it")):
        try:
            download.prepare(n2, a, b, "bin")
            check("... refused when some were not kept (%s)" % what, False, "no error")
        except download.DownloadError as e:
            check("... refused when some were not kept (%s)" % what, "were not kept" in str(e), e)
    ses = segments.Reader.open(cam.folder)
    check("... the reader of the formats says they are on 8 bits", ses.frame_format(40 + 15) == "Mono8" and ses.frame_format(5) == FMT
          and n2.has_video() and n2.video_frames(n2.idx.segs[1], 10, 20) and not n2.video_frames(n2.idx.segs[1], 0, 10))
    check("... the frames around it, which no event holds, are still said gone", n2.idx.segs[1].gone and n2._in_event(n2.idx.segs[1], 9) is None
          and n2._in_event(n2.idx.segs[1], 30) is None)
    try:
        events.verify(cam.p.events, name)
        check("... a video that has no sheet of its own does not verify (encoder.py writes one)", False)
    except events.EventError as e:
        check("... a video that has no sheet of its own does not verify (encoder.py writes one)", "no sheet" in str(e), e)


def main():
    tmp = os.path.realpath(tempfile.mkdtemp(prefix="ml-vidseg-"))
    kept, gt_dir = host.host(), review.GT_DIR
    try:
        host.set_host(Nights(tmp))   # (nothing of this machine is read nor written: its nights, its labels)
        review.GT_DIR = os.path.join(tmp, "state", "ground_truth")
        replay.set_traj_dir(replay.TRAJ_IN_RUN, os.path.join(tmp, "state", "traj_cache"))
        test_listing(tmp)
        why = encode.available()
        if why:
            print("SKIPPED: the videos (%s)" % why)
        else:
            test_night(tmp)
            test_place(tmp)
            test_bits(tmp)
            test_extract(tmp)
            test_ahead(tmp)
            test_event(tmp)
    finally:
        host.set_host(kept)
        review.GT_DIR = gt_dir
        shutil.rmtree(tmp, ignore_errors=True)
    print("\n%d checks, %d failed" % (N[0], len(FAILS)))
    for f in FAILS:
        print("  FAILED: " + f)
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
