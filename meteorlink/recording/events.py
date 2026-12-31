"""An event: the frames kept around a meteor, copied out of the segments of a night into events/ in the folder of a camera.

The keeper (keeper.py) writes them while a night records: this module is how one is written, read and checked.

    events/evt_<UTC of its first frame>_L<launch>_F<its first Frame_Index>.binz   the frames (.bin when the night is not compressed)
    events/evt_....csv                                                           one row per frame
    events/evt_....json                                                          its sheet

An event belongs to one launch of the night runner (launches.py), and a frame is named by its Frame_Index in that
launch: the name of an event cannot be the one of another, whatever the clock said. Its name does not start as the
one of a segment does: an event is never taken for a segment.

The frames are the records of the segments, copied as they are: nothing is decoded and compressed again. In a .binz
only the rank of each record changes (its number in the file); in a .bin the bytes of each frame follow each other.
The rows of the .csv are the rows of the segments, byte for byte: NO TIME IS EVER COMPUTED AGAIN. The sheet says why
the event is kept (what the caller gives: tracks, margin, position, state of the clock) and where it comes from:

    {"version": 1, "event": "evt_...", "launch": 2, "frames": 120, "first": 5230, "last": 5349,
     "first_ut": "20261213_213015.412630", "last_ut": "...",          (the Local_UT of the rows, as written)
     "sources": [{"segment": "seg_....binz", "first": 2230, "frames": 120}],
     "images": {"file": "evt_....binz", "bytes": 4183220, "sha256": "..."},
     "frame_bytes": 3456000, "csv": {"bytes": 9812, "sha256": "..."}, "written": "2026-12-13T21:31:02Z",
     ... what the caller gave ...}

Which row goes with which frame is never guessed. Row k of the .csv of a segment is frame k only when the whole
.csv is as a driver writes it: its header, then rows of five columns whose Frame_Index grows, as many as the
segment has frames. One less is allowed in a segment that was not closed (the frame is written before its row):
the rows are then trusted up to the first Frame_Index left out, where a row may have been lost, and only when the
first row has the time the segment is named after. A .csv that is not so (two rows in one, a line that is not a
row, a row lost in a closed segment, also one closed or compressed afterwards by `segz.py`) gives no event at all,
and neither does a .bin that ends in the middle of a frame.

write() does it in this order, so that a stop at any moment (the program killed, the power cut) leaves either
nothing that counts or a whole event:

    1. every record copied is checked (a .binz: the very bytes that are written are decoded and compared with the
       CRC-32 of the frame; a .bin has none);
    2. the frames are written under a temporary name (.part) and synced;
    3. they are read again FROM THE DISK (the cache of the system dropped for that file where the system can) and
       compared byte for byte with the sources, read a second time;
    4. the .csv and the sheet (with the size and the SHA-256 of what was read again) are written under temporary
       names, synced and read again the same way;
    5. the .csv and the sheet are given their names, each refused when its name is taken, and the folder is synced;
    6. the frames are given their name, LAST, and the folder is synced again. A folder that cannot be synced is an
       error: the event is not said written.

An event exists when its file of frames has its name. A .part, and a .csv or a sheet without the frames, is what a
stop left (leftovers(), clean()). An event that is written is never written again nor replaced, and verify() is
what says that one is whole.

Once written, the frames of an event may be replaced by a video of their 8 high bits (encoder.py), when its launch
asked for it. Its sheet and its .csv are never touched: the video has a sheet of its own, next to it,

    events/evt_....mkv         the frames, one for each row of the same .csv
    events/evt_....mkv.json    {"version", "event", "raw": what "images" says above, "video": the sheet encode.py gives}

and the raw file goes last. As long as the raw file is there it is the event, and a video next to it counts for
nothing (it is being made, or a stop came before the raw file went).

One program at a time writes in events/ (the caller holds the lock of the folder of the camera): the names are
looked at, then given. Nothing is written, named or removed where the application says the folder is read only
(host.read_only, asked again under host.writing before the names are given and before anything is removed).
Standard library only.
"""

import datetime as dt
import errno
import hashlib
import json
import os
import re

from meteorlink.recording import host, segz, vidseg

VERSION = 1
PART = ".part"
VIDEO_EXT = ".mkv"                          # the frames of an event once encoded (encode.py, vidseg.py)
VIDEO_SHEET = VIDEO_EXT + ".json"           # ... and what says which video it is (encoder.py)
IMAGES_EXT = (segz.EXT, ".bin", VIDEO_EXT)   # what holds the frames of an event: one of them
NAME_RE = re.compile(r"evt_(\d{8}_\d{6}(?:\.\d{1,9})?)_L(\d{1,9})_F(\d{1,18})")
UT_RE = re.compile(r"\d{8}_\d{6}(\.\d{1,9})?")
CSV_HEADER = b"Local_UT,Hardware_BlockID,Status,Frame_Index,Camera_Timestamp\n"   # as every driver writes it
CSV_COLUMNS = 5
SEG_UT_RE = re.compile(r"seg_(\d{8}_\d{6}(?:\.\d{1,9})?)\.csv$")   # (a segment is named after the time of its first frame)
FRAMES_MAX = 10 ** 6   # frames of one event (more is a caller that lost its way)
CHUNK = 1 << 22
RESERVED = ("version", "event", "launch", "frames", "first", "last", "first_ut", "last_ut", "sources", "images", "csv", "written", "frame_bytes")


class EventError(ValueError):
    """An event that is not written (nothing of it counts), or one that does not read back as its sheet says."""


class Unreadable(EventError):
    """A file could not be read now (the disk said so): nothing is told of what it holds."""


class Closed(EventError):
    """The folder is read only: nothing is written, named nor removed there."""


def _at(step):
    """Called before each step of write() (the tests stop it there)."""


def name_of(launch, first_fi, first_ut):
    return "evt_%s_L%d_F%d" % (first_ut, launch, first_fi)


def _refuse_read_only(folder):
    """Closed when the folder of the events is read only. Always asked of the folder, never of a file in it: a
    host keeps what is announced for as long as the program lives, one entry per path. (So write() and clean() are
    for a program that ends, the runner of a night or a tool: a server that announced a folder could never have
    it marked read only again.)"""
    host.announce(folder)   # (said first, asked second: who marks the folder read only meanwhile sees it and waits)
    closed = host.refusal(folder)
    if closed:
        raise Closed(closed)


# ------------------------------------------------------------------------------------------------------------------ #
# The sources
# ------------------------------------------------------------------------------------------------------------------ #

def _row(line, path, k):
    """(Local_UT as written, Frame_Index) of row k."""
    parts = line.split(b",")
    try:
        ut, fi = parts[0].decode("ascii").strip(), int(parts[3])
    except (ValueError, IndexError):
        ut, fi = "", -1
    if len(parts) != CSV_COLUMNS or not parts[CSV_COLUMNS - 1].strip() or not UT_RE.fullmatch(ut) or fi < 0:
        raise EventError("%s: row %d is not a row: %r" % (path, k, line[:80]))
    return ut, fi


def _rows(path, frames=None, closed=True):
    """(rows, [(Local_UT, Frame_Index) of each]) of the .csv of a segment, the rows as bytes with their line end,
    when the WHOLE file is as a driver writes it (see the top of this module); EventError otherwise. frames: how
    many frames the segment holds (None: not compared); closed: the segment was closed (as many rows as frames;
    else one row may be missing, and a last line that is not ended is one being written: it is not a row).
    Third value: how many of the first rows are surely the rows of their frames (all, unless one is missing)."""
    try:
        with open(path, "rb") as f:
            lines = f.read().split(b"\n")
    except OSError as e:
        raise Unreadable("%s cannot be read: %s" % (path, e))
    last = lines.pop()
    if last and (closed or frames is None):
        raise EventError("%s: its last line is not ended" % path)
    if not lines or lines[0] + b"\n" != CSV_HEADER:
        raise EventError("%s does not start with the columns of a segment" % path)
    rows = [line + b"\n" for line in lines[1:]]
    marks = [_row(r, path, k) for k, r in enumerate(rows)]
    for k in range(1, len(marks)):
        if marks[k][1] <= marks[k - 1][1]:
            raise EventError("%s: row %d: Frame_Index %d after %d" % (path, k, marks[k][1], marks[k - 1][1]))
    if frames is not None and not (frames - (0 if closed else 1) <= len(rows) <= frames):
        raise EventError("%s: %d rows for %d frames%s: which row goes with which frame cannot be told" % (
            path, len(rows), frames, "" if closed else " (not closed)"))
    sure = len(rows)
    if frames is not None and not closed:
        # A segment that was not closed: none of its rows is trusted when the first one is not the one of the frame
        # the segment is named after. And when a row is missing: the last one, as a stop leaves it; but a row lost
        # before would look the same, but for the Frame_Index it leaves out: only the rows before the first
        # Frame_Index left out are surely the rows of their frames. (A row lost AND the last frame lost, in a
        # segment that was not closed, is not seen: the counts are equal, and a Frame_Index left out is also what a
        # frame the camera dropped leaves.)
        m = SEG_UT_RE.match(os.path.basename(path))
        if not (m and rows and marks[0][0] == m.group(1)):
            sure = 0
        elif len(rows) < frames:
            sure = next((k for k in range(1, len(marks)) if marks[k][1] != marks[k - 1][1] + 1), len(marks))
    return rows, marks, sure


class _Source:
    """Frames first .. first + count - 1 of one segment."""

    def __init__(self, path, first, count, frame_bytes):
        if type(first) is not int or type(count) is not int or first < 0 or count < 1:
            raise EventError("%s: frames %r, %r asked" % (path, first, count))
        self.path, self.first, self.count = path, first, count
        self.packed = segz.is_compressed(path)
        try:
            if self.packed:
                self.reader = segz.Reader(path)
                n = self.reader.refresh()
                closed = self.reader.complete
                self.head = (self.reader.codec, self.reader.transform, self.reader.w, self.reader.h, self.reader.fb, self.reader.fmt)
                self.fb = self.reader.fb
                with open(path, "rb") as f:
                    self.header = f.read(self.reader.header_size)
                if len(self.header) != self.reader.header_size:
                    raise EventError("%s: its header is cut short" % path)
            else:
                if type(frame_bytes) is not int or frame_bytes < 1:
                    raise EventError("%s is not compressed: the size of a frame must be given" % path)
                self.fb = frame_bytes
                size = os.path.getsize(path)
                if size % frame_bytes:
                    raise EventError("%s: %d bytes is not a number of frames of %d bytes" % (path, size, frame_bytes))
                n, closed = size // frame_bytes, False   # (nothing says that a .bin was closed)
        except (OSError, segz.SegzError) as e:
            raise EventError("%s cannot be read: %s" % (path, e))
        if first + count > n:
            raise EventError("%s: frames %d to %d asked, it holds %d" % (path, first, first + count - 1, n))
        rows, marks, sure = _rows(segz.csv_path(path), n, closed)
        if first + count > len(rows):
            raise EventError("%s: frame %d has no row yet" % (path, first + count - 1))
        if first + count > sure:
            raise EventError("%s: a row is missing, and from frame %d on which row goes with which frame cannot be told" % (path, sure))
        self.rows, self.marks = rows[first:first + count], marks[first:first + count]

    def records(self, check):
        """The bytes of each frame as the event holds them, but for the rank of a record (payload, CRC-32); a .bin:
        (the frame, None). check: each record of a .binz given is decoded and compared with its CRC-32."""
        if self.packed:
            for k in range(self.first, self.first + self.count):
                try:
                    payload, crc = self.reader.read_record(k)
                    if check:
                        self.reader.decode(k, payload, crc)
                except (OSError, segz.SegzError) as e:
                    raise EventError("%s: frame %d: %s" % (self.path, k, e))
                yield payload, crc
        else:
            try:
                with open(self.path, "rb") as f:
                    f.seek(self.first * self.fb)
                    for k in range(self.count):
                        data = f.read(self.fb)
                        if len(data) != self.fb:
                            raise EventError("%s: frame %d is cut short" % (self.path, self.first + k))
                        yield data, None
            except OSError as e:
                raise EventError("%s cannot be read: %s" % (self.path, e))


def _stream(sources, check=False):
    """The bytes of the file of frames of the event, piece by piece, read from the sources."""
    if not sources[0].packed:
        for s in sources:
            for data, _ in s.records(check):
                yield data
        return
    yield sources[0].header
    pos, offsets = len(sources[0].header), []
    for s in sources:
        for payload, crc in s.records(check):
            offsets.append(pos)
            pos += segz.RECORD.size + len(payload)
            yield segz.RECORD.pack(segz.REC_MAGIC, len(payload), crc, len(offsets) - 1) + payload
    yield segz.pack_tail(offsets, pos)


# ------------------------------------------------------------------------------------------------------------------ #
# Writing
# ------------------------------------------------------------------------------------------------------------------ #

def _sync_dir(folder):
    """The names of a folder on the disk. On a file system where a folder cannot be synced, everything is.
    EventError when neither can be done: the names are then not known to be on the disk."""
    try:
        fd = os.open(folder, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
    except OSError as e:
        if e.errno not in (errno.EINVAL, errno.ENOTSUP, errno.EOPNOTSUPP):
            raise EventError("%s cannot be synced: %s" % (folder, e))
        os.sync()


def _uncache(f):
    """What is read of this file afterwards is what the disk holds, not what was just written (where the system can)."""
    if hasattr(os, "posix_fadvise"):
        try:
            os.posix_fadvise(f.fileno(), 0, 0, os.POSIX_FADV_DONTNEED)
        except OSError:
            pass


def _write_new(path, pieces):
    """A new file with these pieces of bytes, on the disk. Never an existing one, and none where the folder is
    read only (asked before each file: the mark may come while an event is written). Returns its size."""
    n, folder = 0, os.path.dirname(path)
    with host.writing(folder):
        _refuse_read_only(folder)
        f = open(path, "xb")
    with f:
        for b in pieces:
            f.write(b)
            n += len(b)
        f.flush()
        os.fsync(f.fileno())
    return n


def _same_on_disk(path, pieces):
    """(size, SHA-256) of the file as the disk gives it, after it was compared byte for byte with these pieces.
    EventError when it differs."""
    h, n = hashlib.sha256(), 0
    with open(path, "rb", buffering=0) as f:
        _uncache(f)
        for b in pieces:
            view = memoryview(b)
            while len(view):
                got = f.read(min(len(view), CHUNK))
                if not got or got != view[:len(got)]:
                    raise EventError("%s: what the disk holds is not what was written, at byte %d" % (path, n))
                h.update(got)
                n += len(got)
                view = view[len(got):]
        if f.read(1):
            raise EventError("%s: longer on the disk than what was written" % path)
    return n, h.hexdigest()


def _name(src, dst):
    """Gives its name to a file, refused when the name is taken. (One program at a time writes here.)"""
    if os.path.lexists(dst):
        raise EventError("%s exists: nothing is replaced" % dst)
    os.rename(src, dst)


def _drop(folder, paths):
    """Removes what a call of write() that failed made, unless the folder became read only meanwhile (what is
    there is then left as it is: leftovers)."""
    with host.writing(folder):
        if host.read_only(folder):
            return
        for p in paths:
            try:
                os.remove(p)
            except FileNotFoundError:
                pass
            except OSError:
                return   # (frames that cannot be removed keep their .csv and their sheet)


def write(folder, launch, sources, about=None, frame_bytes=None):
    """Writes one event in `folder` (the events/ of a camera, made when it is not there) and returns its sheet.

    launch       the number of the launch that wrote the frames
    sources      [(path of a segment, the rank in it of the first frame taken, how many)], in the order of the
                 frames: closed segments of that launch, all .binz of the same form or all .bin
    about        what the sheet says besides what is computed here (why, tracks, margin, position, clock)
    frame_bytes  the size of a frame, for segments that are not compressed

    EventError: nothing was written that counts (what this call made is removed). The Frame_Index of the rows must
    grow from one frame to the next: that, and the launch, is what names each frame."""
    try:
        about = json.loads(json.dumps(about or {}, allow_nan=False))
    except (TypeError, ValueError, RecursionError) as e:
        raise EventError("what the sheet is to say cannot be written: %s" % e)
    bad = [k for k in about if k in RESERVED] if isinstance(about, dict) else ["a sheet (not a table of names)"]
    if bad:
        raise EventError("the sheet computes %s itself" % ", ".join(sorted(bad)))
    if type(launch) is not int or launch < 0:
        raise EventError("launch %r" % (launch,))
    if not sources:
        raise EventError("no frame asked")
    srcs = [_Source(p, a, n, frame_bytes) for p, a, n in sources]
    frames = sum(s.count for s in srcs)
    if frames > FRAMES_MAX:
        raise EventError("%d frames asked, %d at most" % (frames, FRAMES_MAX))
    if len({s.packed for s in srcs}) > 1:
        raise EventError("compressed and raw segments in one event")
    if srcs[0].packed and len({s.head for s in srcs}) > 1:
        raise EventError("segments of different forms in one event: %s" % sorted({str(s.head) for s in srcs}))
    rows = [r for s in srcs for r in s.rows]
    marks = [m for s in srcs for m in s.marks]
    for (_, a), (_, b) in zip(marks, marks[1:]):
        if b <= a:
            raise EventError("Frame_Index %d after %d: not the frames of one launch in their order" % (b, a))
    name = name_of(launch, marks[0][1], marks[0][0])
    if not NAME_RE.fullmatch(name):
        raise EventError("%r would not be the name of an event" % name)
    ext = segz.EXT if srcs[0].packed else ".bin"
    final = {k: os.path.join(folder, name + k) for k in (ext, ".csv", ".json")}
    part = {k: p + PART for k, p in final.items()}
    _refuse_read_only(folder)
    for p in [os.path.join(folder, name + e) for e in IMAGES_EXT] + [final[".csv"], final[".json"]]:
        if os.path.lexists(p):
            raise EventError("%s exists: an event is never written twice" % p)
    made = []
    try:
        with host.writing(folder):
            _refuse_read_only(folder)
            if not os.path.isdir(folder):
                os.makedirs(folder)
                _sync_dir(os.path.dirname(os.path.abspath(folder)))
            for p in part.values():   # (what a stop left of this very event)
                if os.path.lexists(p):
                    os.remove(p)
        _at("frames")
        made.append(part[ext])
        _write_new(part[ext], _stream(srcs, check=True))
        _at("read again")
        size, digest = _same_on_disk(part[ext], _stream(srcs))
        table = [CSV_HEADER] + rows
        sheet = dict(about)
        sheet.update(version=VERSION, event=name, launch=launch, frames=frames, first=marks[0][1], last=marks[-1][1],
                     first_ut=marks[0][0], last_ut=marks[-1][0], frame_bytes=srcs[0].fb,
                     sources=[{"segment": os.path.basename(s.path), "first": s.first, "frames": s.count} for s in srcs],
                     images={"file": name + ext, "bytes": size, "sha256": digest},
                     csv={"bytes": sum(map(len, table)), "sha256": hashlib.sha256(b"".join(table)).hexdigest()},
                     written=dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))
        text = (json.dumps(sheet, indent=1) + "\n").encode()
        _at("csv")
        made.append(part[".csv"])
        _write_new(part[".csv"], table)
        _same_on_disk(part[".csv"], table)
        _at("sheet")
        made.append(part[".json"])
        _write_new(part[".json"], [text])
        _same_on_disk(part[".json"], [text])
        _at("names")
        with host.writing(folder):
            _refuse_read_only(folder)   # (asked again, and the mark cannot come before the names are given)
            for k in (".csv", ".json"):
                _at("name " + k)
                _name(part[k], final[k])
                made.append(final[k])
            _sync_dir(folder)   # (their names are on the disk before the frames have theirs)
            _at("name " + ext)
            _name(part[ext], final[ext])
            made.append(final[ext])
            _at("folder")
            _sync_dir(folder)
        return sheet
    except Exception as e:
        _drop(folder, made[::-1])   # (all of them are of this call: the names were free. The frames first)
        if isinstance(e, EventError):
            raise
        raise EventError("%s: not written: %s" % (name, e))


# ------------------------------------------------------------------------------------------------------------------ #
# Reading
# ------------------------------------------------------------------------------------------------------------------ #

def _split(n):
    """(name of the event, extension, temporary) of a file name of events/, None when it is not of an event."""
    part = n.endswith(PART)
    stem, ext = os.path.splitext(n[:-len(PART)] if part else n)
    if ext == VIDEO_EXT and part:   # (the video an encoder is writing: its own, not a leftover of write())
        return None
    return (stem, ext, part) if NAME_RE.fullmatch(stem) and ext in IMAGES_EXT + (".csv", ".json") else None


def _look(folder):
    """(names of the events, names of the files left over) of a folder, from ONE listing of it. An event is a name
    whose file of frames is there. Left over: every .part, and the .csv and sheets without their frames; but not
    the .part of a .csv or of a sheet that an event with its frames still lacks (it may be the only copy).
    EventError when the folder is there and cannot be listed: nothing is to be concluded from it."""
    try:
        files = [(n, _split(n)) for n in sorted(os.listdir(folder))]
    except FileNotFoundError:
        return [], []
    except OSError as e:
        raise EventError("%s cannot be listed: %s" % (folder, e))
    files = [(n, s) for n, s in files if s]
    have = {(s[0], s[1]) for n, s in files if not s[2]}
    there = {stem for stem, ext in have if ext in IMAGES_EXT}
    left = []
    for n, (stem, ext, part) in files:
        if part:
            if not (ext in (".csv", ".json") and stem in there and (stem, ext) not in have):
                left.append(n)
        elif ext in (".csv", ".json") and stem not in there:
            left.append(n)
    return sorted(there), left


def names(folder):
    """The events of a folder: the names whose file of frames is there, in the order of their names (time)."""
    return _look(folder)[0]


def leftovers(folder):
    """The files a stop in the middle of write() left."""
    return [os.path.join(folder, n) for n in _look(folder)[1]]


def clean(folder):
    """Removes the leftovers. For who holds the lock of the camera and writes no event at that moment. Returns
    their names. Nothing is removed where the folder is read only (Closed)."""
    out = _look(folder)[1]
    if out:
        with host.writing(folder):
            _refuse_read_only(folder)
            try:
                for n in out:
                    os.remove(os.path.join(folder, n))
            except OSError as e:
                raise EventError("%s: not cleaned: %s" % (folder, e))
            finally:
                _sync_dir(folder)
    return out


def images_path(folder, name):
    """The file of frames of an event, None when it has none: as write() made it, or the video that took its
    place once it was encoded (vidseg.py: its 8 high bits, a frame per row of the same .csv)."""
    for ext in IMAGES_EXT:
        p = os.path.join(folder, name + ext)
        if os.path.isfile(p):
            return p
    return None


def read(folder, name):
    """The sheet of an event. EventError when it is not there or not a sheet of that event."""
    p = os.path.join(folder, name + ".json")
    try:
        with open(p, "rb") as f:
            sheet = json.loads(f.read())
    except (OSError, ValueError, RecursionError) as e:
        raise EventError("%s: no sheet: %s" % (p, e))
    if not isinstance(sheet, dict) or sheet.get("version") != VERSION or sheet.get("event") != name:
        raise EventError("%s is not the sheet of %s (version %s)" % (p, name, sheet.get("version") if isinstance(sheet, dict) else "?"))
    return sheet


def read_video(folder, name):
    """What the sheet of the video of an event says: {"raw", "video", ...}. EventError when it is not there or not
    one; Unreadable when the disk could not tell."""
    p = os.path.join(folder, name + VIDEO_SHEET)
    try:
        with open(p, "rb") as f:
            raw = f.read()
    except FileNotFoundError:
        raise EventError("%s: its video has no sheet" % name)
    except OSError as e:
        raise Unreadable("%s cannot be read: %s" % (p, e))
    try:
        s = json.loads(raw)
        ok = s["version"] == VERSION and s["event"] == name and isinstance(s["raw"], dict) and s["video"]["file"] == name + VIDEO_EXT \
            and all(type(s["video"][k]) is int for k in ("bytes", "frames", "width", "height")) and isinstance(s["video"]["sha256"], str)
    except (ValueError, KeyError, TypeError, RecursionError):
        ok = False
    if not ok:
        raise EventError("%s is not the sheet of the video of %s" % (p, name))
    return s


def write_video(folder, name, video):
    """Writes the sheet of the video of an event: the one encode.encode_file gave, next to what the sheet of the
    event says of the raw file. Never over another one."""
    s = {"version": VERSION, "event": name, "raw": read(folder, name)["images"], "video": video,
         "written": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    final = os.path.join(folder, name + VIDEO_SHEET)
    text = (json.dumps(s, indent=1, allow_nan=False) + "\n").encode()
    with host.writing(folder):
        _refuse_read_only(folder)
        if os.path.lexists(final + PART):   # (what a stop left)
            os.remove(final + PART)
    _write_new(final + PART, [text])
    _same_on_disk(final + PART, [text])
    with host.writing(folder):
        _refuse_read_only(folder)
        _name(final + PART, final)
        _sync_dir(folder)
    return s


def _digest(path):
    h, n = hashlib.sha256(), 0
    with open(path, "rb", buffering=0) as f:
        _uncache(f)
        for b in iter(lambda: f.read(CHUNK), b""):
            h.update(b)
            n += len(b)
    return n, h.hexdigest()


def verify(folder, name, deep=False):
    """The sheet of an event whose files are what it says, read again from the disk where the system can: size and
    SHA-256 of the frames and of the .csv, one row per frame as a driver writes them, the first and the last
    Frame_Index and their times, the name, the size of the frames. deep: every frame of a .binz is decoded and
    compared with its CRC-32 too. The folder is synced before the answer: the names of an event that verifies are
    on the disk. EventError says what is wrong. An event whose frames are in a video: the size and the SHA-256
    are the ones of the sheet of the video, which must name the raw file this event had (deep: every frame decodes)."""
    if not NAME_RE.fullmatch(name):
        raise EventError("%r is not the name of an event" % (name,))
    img = images_path(folder, name)
    try:
        return _verify(folder, name, img, deep)
    except EventError:
        if img is None or img.endswith(VIDEO_EXT) or os.path.lexists(img):
            raise
    return _verify(folder, name, images_path(folder, name), deep)   # (the raw file went meanwhile: its video took its place)


def verify_video(folder, name):
    """As verify(), of the video of an event whose raw file may still be there."""
    return _verify(folder, name, os.path.join(folder, name + VIDEO_EXT), False)


def _verify(folder, name, img, deep):
    m, sheet = NAME_RE.fullmatch(name), read(folder, name)
    video = None
    try:
        frames, first, last, fb = sheet["frames"], sheet["first"], sheet["last"], sheet["frame_bytes"]
        want_img, want_csv = (sheet["images"]["bytes"], sheet["images"]["sha256"]), (sheet["csv"]["bytes"], sheet["csv"]["sha256"])
        if img is not None and img.endswith(VIDEO_EXT):
            said = read_video(folder, name)
            video, want_img = said["video"], (said["video"]["bytes"], said["video"]["sha256"])
            if said["raw"] != sheet["images"] or video["frames"] != frames:
                raise EventError("%s: its video was made from other frames" % name)
        elif img is None or sheet["images"]["file"] != os.path.basename(img):
            raise EventError("%s: its frames are not there" % name)
        elif all(os.path.lexists(os.path.join(folder, name + e)) for e in (segz.EXT, ".bin")):
            raise EventError("%s: two files of frames" % name)
        if type(frames) is not int or type(fb) is not int or frames < 1 or fb < 1 \
                or (int(m.group(2)), int(m.group(3)), m.group(1)) != (sheet["launch"], first, sheet["first_ut"]):
            raise EventError("%s: its sheet names another event" % name)
    except (KeyError, TypeError):
        raise EventError("%s: its sheet is not whole" % name)
    try:
        if _digest(img) != want_img:
            raise EventError("%s: its frames are not the ones its sheet describes" % name)
        csv = os.path.join(folder, name + ".csv")
        if _digest(csv) != want_csv:
            raise EventError("%s: its .csv is not the one its sheet describes" % name)
        _, marks, _ = _rows(csv, frames)
        if (marks[0][1], marks[-1][1], marks[0][0], marks[-1][0]) != (first, last, sheet["first_ut"], sheet.get("last_ut")):
            raise EventError("%s: the rows of its .csv are not the ones its sheet describes" % name)
        if video is not None:
            if deep:
                try:
                    for _ in vidseg.frames(img, video["width"], video["height"]):
                        pass
                except vidseg.VideoError as e:
                    raise EventError(str(e))
        elif segz.is_compressed(img):
            r = segz.Reader(img)
            if r.refresh() != frames or not r.complete or r.fb != fb:
                raise EventError("%s: %d frames of %d bytes in its file, %d of %d in its sheet" % (name, r.n, r.fb, frames, fb))
            for k in range(frames if deep else 0):
                r.read(k)
        elif want_img[0] != frames * fb:
            raise EventError("%s: its file is not %d frames of %d bytes" % (name, frames, fb))
    except (OSError, segz.SegzError) as e:
        raise EventError("%s: %s" % (name, e))
    _sync_dir(folder)   # (its names too are on the disk: a stop may have come just after they were given)
    _sync_dir(os.path.dirname(os.path.abspath(folder)))   # (and the name of the folder itself)
    return sheet
