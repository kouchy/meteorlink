"""Frames of a night in one file to take away: a ZIP of a range of frames, their times and their labels (docs/users/viewer.md).

Made for the Viewer of MeteorLink Campaign (recording/review.py) and for the downloads of MeteorLink Catalog
(catalog/download.py, which adds its own format for RMS). Three formats:

    bin     a session folder that formats.open_session reads like the night: the frames one after the other (.bin),
            their times (.csv), a session_*.json with the image size and the pixel format only
    binz    the same, compressed without loss
    fits    the frames as one FITS cube, and their times

and in each what is known of the passage (metadata.json: metadata.py), a README and the SHA-256 of every file. Nothing of the machine is in it: no path, no
serial number, and the place of the camera only in metadata.json, when it was asked for.

Frames that were encoded (docs/video-format.md) are given DECODED, on the bits their video holds: the ZIP is then the one of a
camera of 8, 10 or 12 bits, and its README says what they are. One extract holds frames of one form: raw ones and decoded
ones, or two videos of a different number of bits, are taken apart. The frames that were not kept are refused.
"""

import collections
import hashlib
import json
import math
import os
import re
import shutil
import tempfile
import time
import zipfile

from meteorlink.recording import encode
from meteorlink.recording import events
from meteorlink.recording import layout
from meteorlink.recording import replay
from meteorlink.recording import segz
from meteorlink.recording import vidseg
from meteorlink.recording.frames import frame_to_hi_lo

CHUNK = 1 << 20

SESSION_KEYS = ("width", "height", "pixel_format", "frame_bytes", "resulting_frame_rate", "exposure_us")   # what an extract tells of the camera

LABEL_KEYS = ("id", "num", "class", "note", "gbeg", "gend", "xbeg", "ybeg", "xend", "yend", "utc")

CSV_HEAD = "Local_UT,Hardware_BlockID,Status,Frame_Index,Camera_Timestamp"   # as the acquisition writes it: its rows are copied as they are


class DownloadError(ValueError):
    """What the visitor asked cannot be made (a range out of the session, too heavy...): its message is for them. Any
    other error of the readers may name a path of the server: it is never sent."""


def _split_us(t):
    """(whole seconds, microseconds) of a time, rounded to the microsecond first: 59.9999997 is 60.000000."""
    us = round(t * 1e6)
    return us // 1000000, us % 1000000


def utc_name(t):
    """Seconds since 1970 -> 20261213_200000.250000, as the acquisition names its files."""
    s, us = _split_us(t)
    return time.strftime("%Y%m%d_%H%M%S", time.gmtime(s)) + ".%06d" % us


def _csv_rows(seg):
    """The lines of the times of a segment, one per frame (as replay.Night reads them), or None without the file."""
    try:
        with open(segz.csv_path(seg.path), errors="replace") as f:
            text = f.read()
    except OSError:
        return None
    rows = []
    for line in text.split("\n")[1:-1]:   # the lines replay.Night reads, and only those: one per frame
        p = line.split(",")
        if len(p) < 5 or not p[4].strip():
            continue
        try:
            replay.ut_to_ts(p[0]), int(p[3])
        except (ValueError, IndexError):
            continue
        rows.append(line)
    return rows

NUM_RE = re.compile(r"[0-9]{1,9}(\.[0-9]{1,6})?")

FORMAT_RE = re.compile(r"[A-Za-z0-9]{1,16}")


def session_files(folder):
    """The session_*.json of a session, in time order: one per start of the acquisition (each describes the segments
    written after it, until the next one). Only their names: /f/ serves what session_json() keeps of them. They are
    in acquisition/ of a night of layout 2 (session_path finds them again)."""
    return [os.path.basename(p) for p in layout.Paths(folder).sessions()
            if replay.SESSION_RE.fullmatch(os.path.basename(p))]


def session_path(folder, name):
    """The path of the session file called name (one of session_files: compared, never joined from outside)."""
    return os.path.join(layout.Paths(folder).acquisition, name) if name in session_files(folder) else None


def session_json(path):
    """What an extract or /f/ gives of a session_*.json: the image and the camera, each value checked, nothing of
    the machine. DownloadError when it does not describe the frames."""
    j = replay.read_json(path)
    if not isinstance(j, dict):
        raise DownloadError("this session has no description of its frames")
    j = dict({"pixel_format": "Mono8"}, **j)   # as replay.Night reads it
    out = {k: str(j.get(k)).strip() for k in SESSION_KEYS if j.get(k) is not None}
    out = {k: v for k, v in out.items() if (FORMAT_RE if k == "pixel_format" else NUM_RE).fullmatch(v)}
    if not {"width", "height", "pixel_format", "frame_bytes"} <= set(out):
        raise DownloadError("this session has no description of its frames")
    return out


def session_for(folder, utc0):
    """The path of the session_*.json that describes a segment starting at utc0 (the last one written before it, as
    replay.Night reads them), None when there is none."""
    best = None
    for n in session_files(folder):
        try:   # a file the reader does not take (damaged, of something else) describes nothing, as for the reader
            session_json(session_path(folder, n))
        except (DownloadError, OSError):
            continue
        m = replay.SESSION_RE.fullmatch(n)
        if replay.ut_to_ts("%s_%s.%s" % m.groups()) <= utc0 + 5:
            best = n
        elif best is None:
            best = n   # the reader falls back on the first one
    return session_path(folder, best) if best else None


def plan(night, a, b):
    """The pieces of the frames a..b (included): [(segment, first frame in it, number of frames)], and the bytes."""
    night.refresh()
    if not night.total:
        raise DownloadError("no frame in this session")
    a, b = max(0, int(a)), min(night.total - 1, int(b))
    if b < a:
        raise DownloadError("the range is empty")
    out, g, size = [], a, 0
    while g <= b:
        i, s, k = night.locate(g)
        n = min(s.n - k, b - g + 1)
        out.append((s, k, n))
        size += n * s.fb
        g += n
    return a, b, out, size



def packed_size(pieces):
    """About the bytes of these frames once compressed, as their own files are; all of them when nothing says it (raw files, a video)."""
    n = 0
    for s, _, k in pieces:
        try:
            done = not s.video and s.path.endswith(".binz") and s.n
            n += k * (min(s.fb, os.path.getsize(s.path) / s.n) if done else s.fb)
        except OSError:
            n += k * s.fb
    return int(n)


FITS_BLOCK = 2880


def fits_card(key, value=None, comment=""):
    """One card of a FITS header, 80 ASCII characters."""
    ascii_ = lambda t: "".join(c if 32 <= ord(c) < 127 else "?" for c in str(t))
    comment = ascii_(comment)
    if value is None:   # COMMENT: its text in columns 9 to 80
        return ((key.ljust(8) + comment[:72]) if key in ("COMMENT", "HISTORY") else key).ljust(80)
    if isinstance(value, bool):
        v = ("T" if value else "F").rjust(20)
    elif isinstance(value, int):
        v = str(value).rjust(20)
    elif isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("a FITS value must be finite")
        r = repr(value)
        v = (r if value == 0 or (1e-4 <= abs(value) < 1e15 and "e" not in r) else "%.9E" % value).rjust(20)   # always a point, E upper case
    else:
        txt = ascii_(value)[:68]
        while len(txt.replace("'", "''")) > 68:   # the quotes are doubled: never cut a pair
            txt = txt[:-1]
        v = ("'" + txt.replace("'", "''").ljust(8) + "'").ljust(20)
    return (key.ljust(8) + "= " + v + (" / " + comment if comment else ""))[:80].ljust(80)


def fits_header(w, h, n, cards):
    """The primary header of a cube of n frames of w x h pixels on 16 bits, then the cards given, padded."""
    text = [fits_card("SIMPLE", True, "conforms to FITS standard"), fits_card("BITPIX", 16, "16-bit signed integers"),
            fits_card("NAXIS", 3), fits_card("NAXIS1", w, "width"), fits_card("NAXIS2", h, "height"), fits_card("NAXIS3", n, "frames")]
    text += cards + [fits_card("END")]
    raw = "".join(text).encode("ascii")
    return raw + b" " * (-len(raw) % FITS_BLOCK)


def fits_frame(data, w, h, fmt):
    """One frame as FITS wants it: one big-endian 16-bit value per pixel, rows from the bottom (FITS counts rows
    upwards), each value as MeteorLink reads it (12 bits: top 8 then next 4; 8 and 10 bits as they are)."""
    hi, lo = frame_to_hi_lo(data, w, h, fmt)
    low = 2 if fmt == "Mono10" else 0   # (frame_to_hi_lo gives 12 bits)
    try:
        import numpy as np
    except ImportError:
        np = None
    if np is not None:
        v = np.frombuffer(hi, np.uint8).astype(np.int16)
        if lo is not None:
            v = ((v << 4) | np.frombuffer(lo, np.uint8)) >> low
        return v.reshape(h, w)[::-1].astype(">i2").tobytes()   # big-endian at the end: an operation gives the native order
    import array
    import sys
    v = array.array("h", list(hi)) if lo is None else array.array("h", (((x << 4) | y) >> low for x, y in zip(hi, lo)))
    if sys.byteorder == "little":
        v.byteswap()
    rows = [v[r * w:(r + 1) * w].tobytes() for r in range(h)]
    return b"".join(reversed(rows))

FITS_FORMATS = ("Mono8", "Mono10", "Mono12p", "Mono12", "Mono16")   # what frame_to_hi_lo reads (Mono16: its top 12 bits)

FITS_HEAD = FITS_BLOCK   # the header written by extract: 6 + 15 cards at most, one block


def fits_bytes(w, h, n):
    """The size of the FITS cube of n frames."""
    data = 2 * w * h * n
    return FITS_HEAD + data + (-data % FITS_BLOCK)


# ---- what an extract would be, and the extract ---- #
Form = collections.namedtuple("Form", "w h fmt fb codec bits cam quality")   # codec: None for a frame as the camera gave it; cam: the
# pixel format of the camera


class TooHeavy(DownloadError):
    """More bytes than one extract may hold."""


def _quality(q):
    return q if q in encode.QUALITIES else None


def _form(night, s, k):
    """(file, Form) of frame k of a segment now: as the camera gave it, or decoded from a video. Nothing is decoded, and no
    program is run for what the night knows already."""
    path, fb = s.path, s.fb
    if s.gone:   # (its segment was removed: the event that holds it)
        hit = night._in_event(s, k)
        if hit is None:
            raise DownloadError("some of these frames were not kept: only the frames around the meteors of this night were")
        _, path, _, fb = hit
    if not vidseg.is_video(path):
        return path, Form(s.w, s.h, s.fmt, fb, None, None, s.cam, None)
    codec = bits = quality = None
    if not s.gone:
        codec, bits, quality = night._kind(path)
    if not codec:
        try:
            codec, bits = vidseg.kind(path)
            if s.gone:
                quality = events.read_video(*os.path.split(os.path.splitext(path)[0]))["video"].get("quality")
        except events.EventError:
            pass
        except (OSError, vidseg.VideoError) as e:
            raise DownloadError("frames kept in a video cannot be read here: %s" % (e if isinstance(e, vidseg.VideoError) else "it is not there"))
    return path, Form(s.w, s.h, "Mono%d" % bits, vidseg.frame_size(s.w, s.h, bits), vidseg.CODECS.get(codec, "video"), bits, s.cam, _quality(quality))


def _form_of(night, pieces):
    """The one form of the frames of these pieces (plan()). DownloadError when there are several."""
    seen = {}
    for s, k, n in pieces:
        for j in range(k, k + n) if s.gone else (k,):
            if s.gone:   # (an event holds frames that follow each other: its file is looked at once)
                hit = night._in_event(s, j)
                if hit is not None and hit[1] in seen:
                    continue
            path, f = _form(night, s, j)
            seen[path] = f
    forms = list(dict.fromkeys(f._replace(quality=None) for f in seen.values()))
    if len({f.codec and (f.codec, f.bits) for f in forms}) > 1:
        raise DownloadError("these frames are kept in several ways (%s): extract them apart"
                            % ", ".join(dict.fromkeys("%d bits, %s" % (f.bits, f.codec) if f.codec else "as the camera gave them" for f in forms)))
    if len(forms) > 1:   # one extract, one description of its frames
        raise DownloadError("these frames were recorded with two settings of the camera: extract them apart")
    qualities = {f.quality for f in seen.values()}
    return forms[0]._replace(quality=qualities.pop() if len(qualities) == 1 else None)


def kept_as(f):
    """"H.264, 10 bits, high quality"."""
    return encode.title(f.quality) if f.quality else "%s, %d bits" % (f.codec, f.bits)


def _as_planned(night, g, f):
    """The bytes of frame g when they are what the extract says; DownloadError for a frame that is given otherwise
    (encoded since the extract was prepared) or has another size."""
    data, meta = night.frame(g)
    if bool(meta.get("encoded")) != bool(f.codec) or meta["fmt"] != f.fmt or len(data) != f.fb:
        raise DownloadError("frame %d is not as it was when this extract was prepared (its segment was encoded meanwhile?): ask for it again" % g)
    return data


def prepare(night, a, b, fmt, max_bytes=None):
    """What an extract of the frames a..b would be, refused (DownloadError; TooHeavy past max_bytes) before anything is made when
    it cannot: (first, last, pieces, bytes of frames, the description of its frames, their Form)."""
    a, b, pieces, _ = plan(night, a, b)
    if max_bytes is not None:   # (before the files are looked at, one after the other: a whole night asked costs nothing)
        too_heavy(a, b, sum(n * s.w * s.h for s, _, n in pieces), max_bytes, "at least ")
    f = _form_of(night, pieces)
    desc = session_for(night.folder, pieces[0][0].utc0)
    if not desc:
        raise DownloadError("this session has no description of its frames")
    desc = session_json(desc)
    if f.codec:   # decoded: the description of what is given
        desc.update(pixel_format=f.fmt, frame_bytes=str(f.fb))
    size = (b - a + 1) * f.fb
    if fmt == "fits":
        if f.fmt not in FITS_FORMATS:
            raise DownloadError("frames in %s cannot be written as FITS yet: take the .bin or .binz extract" % f.fmt)
        size = fits_bytes(f.w, f.h, b - a + 1)
    if max_bytes is not None:
        too_heavy(a, b, size, max_bytes)
    return a, b, pieces, size, desc, f


class Zip:
    """The ZIP being written, everything in one folder `top`, with the SHA-256 of each file."""

    def __init__(self, z, top):
        self.z, self.top, self.sums = z, top, []
        self.say = None   # say(n): n more frames were read

    def frame(self, night, g, f):
        """_as_planned(), counted."""
        data = _as_planned(night, g, f)
        if self.say:
            self.say(1)
        return data

    def put(self, name, data):
        self.z.writestr(self.top + "/" + name, data)
        self.sums.append((hashlib.sha256(data).hexdigest(), name))

    def stream(self, name, blocks):
        h = hashlib.sha256()
        with self.z.open(self.top + "/" + name, "w", force_zip64=True) as w:
            for blk in blocks:
                h.update(blk)
                w.write(blk)
        self.sums.append((h.hexdigest(), name))

    def file(self, name, path):
        with open(path, "rb") as f:
            def read():
                if self.say:
                    self.say(0)   # (no frame more: who follows may stop it)
                return f.read(CHUNK)
            self.stream(name, iter(read, b""))


def frame_times(night, a, b):
    """frames.csv: the UTC time of each frame."""
    rows = []
    for g in range(a, b + 1):
        t = night.frame_utc(*night.locate(g)[1:])
        rows.append("%d,%s,%.6f" % (g - a, utc_name(t), t))
    return ("frame,utc,utc_s\n" + "\n".join(rows) + "\n").encode()


def _write_fits(z, night, a, b, pieces, f, desc, about):
    s0, k0, _ = pieces[0]
    sec, us = _split_us(night.frame_utc(s0, k0))
    cards = [fits_card("BUNIT", "ADU", "on %d bits" % min(12, encode.BITS.get(f.fmt, 12))),
             fits_card("DATE-OBS", time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(sec)) + ".%06d" % us, "UTC of the first frame"),
             fits_card("PIXFMT", f.fmt, "pixel format"),
             fits_card("FPS", float(s0.fps or 25.0), "frames per second"),
             fits_card("FRAME0", a, "first frame, in the session"),
             fits_card("DATASET", about["dataset"])] + ([fits_card("SESSION", about["session"])] if about.get("session") else []) + [
             fits_card("ORIGIN", about.get("origin") or "MeteorLink")] + ([fits_card("LICENSE", about["license"])] if about.get("license") else [])
    if f.codec:
        cards.append(fits_card("KEPTAS", kept_as(f), "decoded from a video"))
    if desc.get("exposure_us"):
        cards.append(fits_card("EXPTIME", float(desc["exposure_us"]) / 1e6, "seconds"))
    cards += [fits_card("COMMENT", comment=c) for c in (
        "The UTC time of every frame is in frames.csv (the frames are not evenly spaced",
        "when the camera lost some). Rows count upwards, as FITS does: row 1 is the bottom",
        "of the image the camera gave. Values on 12 bits (or 8, or 10) as MeteorLink reads them.")]
    if about.get("url"):
        cards.append(fits_card("COMMENT", comment="From " + about["url"]))

    def cube():
        head = fits_header(f.w, f.h, b - a + 1, cards)
        assert len(head) == FITS_HEAD, "the header must weigh what fits_bytes says"
        yield head
        total = 0
        for g in range(a, b + 1):
            blk = fits_frame(z.frame(night, g, f), f.w, f.h, f.fmt)
            total += len(blk)
            yield blk
        yield b"\0" * (-total % FITS_BLOCK)
    z.stream("frames.fits", cube())
    z.put("frames.csv", frame_times(night, a, b))


def _watched(z, frames):
    """The frames, whoever follows being asked at each whether to go on."""
    for data in frames:
        if z.say:
            z.say(0)
        yield data


def _encode(z, tmp, stem, frames, n, f, fps, rows, coded):
    """A segment encoded as the codec of a night does it, compared with its frames (encode.py). Returns its sheet."""
    raw, csv = (os.path.join(tmp, stem + x) for x in (".bin", ".csv"))
    try:
        with open(csv, "wb") as w:
            w.write(rows)
        with open(raw, "wb") as w:
            for data in frames:
                w.write(data)
        last = [0.0]

        def say(step, k, total):   # (encoding it, then comparing it: the frames are counted here, in parts)
            at = n * (0.7 * k / total if step == "encode" else 0.7 + 0.3 * k / total)
            if z.say and at > last[0]:
                z.say(at - last[0])
                last[0] = at
        try:
            sheet = encode.encode_file(raw, coded["quality"], coded["speed"], "compare", (f.w, f.h, f.fmt), fps, say=say, stop=lambda: z.say and z.say(0))
        except encode.EncodeError as e:
            raise DownloadError("these frames cannot be encoded so: %s" % re.sub(r"(?<!\S)/\S+/", "", str(e)))   # (no path of the machine)
        if z.say:
            z.say(n - last[0])
        p = encode.video_path(raw)
        z.file(stem + encode.EXT, p)
        os.remove(p)
        return sheet
    finally:
        for p in (raw, csv):
            if os.path.exists(p):
                os.remove(p)


def _write_session(z, night, a, pieces, f, desc, packed, tmp, coded=None):
    """The segments, their times and the session file, as MeteorLink writes them. packed: compress them (zstd, or none);
    coded: {quality, speed} of encode.py, a video in the place of each."""
    first, g, sheets = None, a, []
    for s, k, n in pieces:
        rows = _csv_rows(s)
        first_ut = rows[k].split(",")[0] if rows and k < len(rows) else ""
        stem = "seg_" + (first_ut if re.fullmatch(r"\d{8}_\d{6}\.\d{1,9}", first_ut) else utc_name(night.frame_utc(s, k)))
        first = first or stem[4:]
        lines = rows[k:k + n] if rows and len(rows) >= k + n else \
            ["%s,%d,ok,%d,0" % (utc_name(night.frame_utc(s, k + j)), g + j, g + j) for j in range(n)]
        lines = (CSV_HEAD + "\n" + "\n".join(lines) + "\n").encode()
        frames = (_as_planned(night, g + j, f) if coded else z.frame(night, g + j, f) for j in range(n))
        if coded:
            sheets.append(_encode(z, tmp, stem, _watched(z, frames), n, f, float(s.fps or 25.0), lines, coded))
        elif packed:
            p = os.path.join(tmp, stem + ".binz")
            with segz.Writer(p, f.w, f.h, f.fmt, f.fb, codec=packed) as w:
                for data in frames:
                    w.write(data)
            z.file(stem + ".binz", p)
            os.remove(p)
        else:
            z.stream(stem + ".bin", frames)
        z.put(stem + ".csv", lines)
        g += n
    if first:
        z.put("session_%s.json" % first, json.dumps(desc, indent=1).encode())
    if sheets:
        z.put("videos.json", json.dumps(sheets, indent=1).encode())


def write(out, top, meta, body, text, say=None):
    """The ZIP in the file object out: what body(Zip) puts in it, then metadata.json (its bytes), the README and the sums."""
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED, allowZip64=True) as f:
        z = Zip(f, top)
        z.say = say
        body(z)
        z.put("metadata.json", meta)
        z.put("README.txt", text.encode())
        f.writestr(top + "/SHA256SUMS", "".join("%s  %s\n" % x for x in z.sums))


def too_heavy(a, b, size, most, how=""):
    if size > most:
        raise TooHeavy("%d frames weigh %s%.1f GB: at most %.1f GB in one extract" % (b - a + 1, how, size / 1e9, most / 1e9))


def extract(night, a, b, fmt, meta, about, out, tmpdir=None, max_bytes=None, say=None, coded=None):
    """Write the ZIP of the frames a..b into the file object out (seekable). fmt: 'bin', 'binz' (zstd when the machine
    has it), 'mkv' (videos, as coded says: {quality, speed} of encode.py) or 'fits'. meta(first, last, pieces, name of the ZIP): the bytes of metadata.json
    (metadata.py). about: {dataset, session, title, citation, license,
    url, origin, name}: what is known of them (readme()); name: the folder in the ZIP. tmpdir: where the compressed
    pieces are made. say(n): n more frames were read. Returns (name, frames, bytes of frames)."""
    a, b, pieces, size, desc, f = prepare(night, a, b, fmt, max_bytes)
    top = about.get("name") or "%s_%s_%d-%d" % (about["dataset"], about["session"], a, b)
    codec = None if fmt != "binz" else "zstd" if segz.codec_available("zstd")[0] else "none"
    tmp = tempfile.mkdtemp(prefix="catalog_extract_", dir=tmpdir)
    try:
        body = (lambda z: _write_fits(z, night, a, b, pieces, f, desc, about)) if fmt == "fits" else \
            (lambda z: _write_session(z, night, a, pieces, f, desc, codec, tmp, coded if fmt == "mkv" else None))
        text = FITS_README if fmt == "fits" else SESSION_README % (
            ("decoded from a video, see below" if f.codec else "as the camera gave them") + (", raw .bin files" if fmt == "bin" else ", .mkv files, see below" if fmt == "mkv" else ", .binz files, compressed without loss (%s)" % codec))
        write(out, top, meta(a, b, pieces, top + ".zip"), body, readme(about, a, b, text + (video_note(f) if f.codec else "") + (coded_note(f, coded) if fmt == "mkv" else "")), say)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return top + ".zip", b - a + 1, size


def coded_note(f, coded):
    """What the README says of frames given in videos."""
    q, has = encode.QUALITIES[coded["quality"]], encode.BITS[f.fmt]
    return """
These frames are IN VIDEOS, in gray: %s. Each value of a video is the %d high bits of the pixel%s. %s
Each video was compared with its frames, one by one (videos.json). MeteorLink reads this folder as any other;
ffmpeg gives the values with: ffmpeg -i seg_....mkv -f rawvideo -pix_fmt %s frames.gray
""" % (encode.title(coded["quality"]), q.bits, ": multiply it by %d to come back to %d bits" % (1 << (has - q.bits), has) if has > q.bits else "",
       "They come back exactly." if q.lossless else "They come back a few levels away at most.", encode.PIX_FMTS[q.bits])


def video_note(f):
    """What the README says of frames that were kept in a video."""
    was = encode.BITS.get(f.cam)
    lossless = encode.QUALITIES[f.quality].lossless if f.quality else None
    dropped = was - f.bits if was else 0
    return """
These frames were KEPT IN A VIDEO (%s): the files of the camera were replaced by it after the night, and what is
here was decoded from it. Each value holds the %d high bits of the pixel%s. %s
""" % (kept_as(f), f.bits, ": multiply it by %d to come back to the %d bits of the camera" % (1 << dropped, was) if dropped > 0 else "",
       "The video lost nothing else: these bits are exactly those of the camera." if lossless else
       "They may be a few levels away from those of the camera." if lossless is False else "Whether the video changed them is not known here.")


def readme(about, a, b, body):
    head = "%s\n%s\n\n" % (about["title"], "=" * len(about["title"]))
    what = "Frames %d to %d of %s (%d frames)" % (a, b, "the session %s of the dataset %s" % (about["session"], about["dataset"]) if about.get("session")
                                                 else "the night %s" % about["dataset"], b - a + 1)
    head += what + (",\ntaken from %s\n\n" % about["url"] if about.get("url") else ", counted from 0.\n\n")
    if about.get("license") or about.get("citation"):
        head += "Licence: %s\nHow to cite: %s\n\n" % (about.get("license") or "not stated", about.get("citation") or about["title"])
    return head + body


SESSION_README = """This folder is a session as MeteorLink writes them: the frames (%s), the UTC time of
every frame (.csv), the image size and format (session_*.json). metadata.json holds the same times, the camera, and
the objects of these frames, labelled and detected. SHA256SUMS lets you check every file (sha256sum -c SHA256SUMS).

To read it with the MeteorLink Python package:

    from meteorlink.recording import formats
    s = formats.open_session("<this folder>", "meteorlink-segments")
    pixels = s.pixels(0)        # first frame of the extract, one value per pixel
    utc = s.time_of(0)          # its UTC time, seconds since 1970
"""
FITS_README = """frames.fits holds the frames as one cube (width x height x frames, 16-bit integers; rows count upwards, as FITS
does). frames.csv gives the UTC time of every frame: they are not evenly spaced when the camera lost some.
metadata.json holds the camera and the objects of these frames, labelled and detected (y counted from the top of the
image the camera gave). SHA256SUMS lets you check every file (sha256sum -c SHA256SUMS).

To read it with astropy:

    from astropy.io import fits
    cube = fits.getdata("frames.fits")    # cube[i] is frame i, cube[i][::-1] as the camera gave it
"""
