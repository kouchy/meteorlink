#!/usr/bin/env python3
"""Per-frame logs of FMDT in one compressed file (frame_logs.logz): reference reader / writer and command line tool.

FMDT writes one small text file per frame (00000.txt, 00001.txt, ...): about a million files a night, which a
file system such as exFAT cannot hold. A .logz file holds the same texts, without any loss, in ONE file per run.

The format is specified in docs/fmdt-log-format.md (that document, not this file, is the reference). In short:
a 32-byte header, then blocks of consecutive frames (24-byte block header + payload, every block compressed on its
own so that any frame is read by decoding one block), then an index (offset and first frame of every block) and a
32-byte footer written when the file is closed. A file without footer (run in progress, or crashed) is read by
walking its blocks.

    python3 tools/logz.py info FILE.logz
    python3 tools/logz.py pack LOG_FOLDER --out FILE.logz
    python3 tools/logz.py verify FILE.logz --against LOG_FOLDER
    python3 tools/logz.py unpack FILE.logz --out NEW_FOLDER
    python3 tools/logz.py cat FILE.logz FRAME
    python3 tools/logz.py pack-night NIGHT_FOLDER --jobs 8

Nothing is ever deleted or overwritten by this tool: an existing destination is refused, the result is written under
a temporary name and renamed at the end. Standard library only (zstd: compression.zstd of Python >= 3.14, else the
zstandard package).
"""

import argparse
import bisect
import os
import re
import signal
import struct
import sys
import time
import zlib

from meteorlink.recording import layout

from meteorlink.recording import segz

EXT = ".logz"
NAME = "frame_logs" + EXT          # in the folder of a run: fmdt/live/<run>/frame_logs.logz
MAGIC = b"MLLOGZ\x1a\n"            # start of file
BLOCK_MAGIC = b"MLLB"              # start of every block
IDX_MAGIC = b"MLLOGIDX"            # start of the index
END_MAGIC = b"MLLOGEND"            # last 8 bytes of a closed file
VERSION = 1
CODEC_NONE, CODEC_ZSTD = 0, 1
HEADER = struct.Struct("<8sHBBI16s")   # magic, version, codec, level, nominal frames per block, reserved
BLOCK = struct.Struct("<4sIIIII")      # magic, payload size, first frame, frames, size once decoded, CRC-32 once decoded
ENTRY = struct.Struct("<II")           # in a decoded block, per frame: frame number, size of its text
INDEX = struct.Struct("<QII")          # per block: offset, first frame, frames
FOOTER = struct.Struct("<QIQI8s")      # index offset, blocks, frames, CRC-32 of the index entries, magic
assert HEADER.size == 32 and BLOCK.size == 24 and INDEX.size == 16 and FOOTER.size == 32

BLOCK_FRAMES = 250    # 10 s at 25 frames/s: ratio ~20 on the logs of FMDT, one block decoded in less than 1 ms
LEVEL = 9
MAX_BLOCK = 1 << 30   # a block announcing more than this once decoded is not a block
FILE_RE = re.compile(r"(\d{5,})\.txt")


class LogzError(ValueError):
    """Anything wrong with a .logz file or with the folder it is made from."""


def file_name(frame):
    """Name of the file FMDT writes for a frame: its number on 5 digits at least."""
    return "%05d.txt" % frame


def _pack(codec, data, level):
    return data if codec == CODEC_NONE else segz.compress(segz.CODEC_ZSTD, data, level)


def _unpack(codec, payload, size):
    if codec == CODEC_NONE:
        return payload
    if codec != CODEC_ZSTD:
        raise LogzError("unknown codec id %r" % (codec,))
    try:
        return segz.decompress(segz.CODEC_ZSTD, payload, size)
    except segz.SegzError as e:
        raise LogzError(str(e))


class Writer:
    """Appends frames (number, text) in increasing order; a block is written every block_frames frames."""

    def __init__(self, path, block_frames=BLOCK_FRAMES, level=LEVEL, codec=CODEC_ZSTD):
        if not 1 <= block_frames <= 1 << 20:
            raise LogzError("frames per block: 1 to %d" % (1 << 20))
        if codec == CODEC_ZSTD:
            segz._zstd()   # fails now, with the way to install it, rather than at the first block
        self.path, self.block_frames, self.level, self.codec = path, block_frames, level, codec
        self.f = open(path, "xb")   # never over an existing file
        self.f.write(HEADER.pack(MAGIC, VERSION, codec, level, block_frames, b""))
        self.pending, self.index, self.frames, self.last, self.raw, self.closed = [], [], 0, -1, 0, False

    def write(self, frame, text):
        if not 0 <= frame < 1 << 32:
            raise LogzError("frame number %r out of range" % (frame,))
        if frame <= self.last:
            raise LogzError("frame %d after frame %d: frames are written in increasing order" % (frame, self.last))
        self.last = frame
        self.pending.append((frame, bytes(text)))
        if len(self.pending) >= self.block_frames:
            self.flush()

    def flush(self):
        """Write the frames received so far as a block (a shorter one when called before the block is full)."""
        if not self.pending:
            return
        raw = b"".join(ENTRY.pack(n, len(t)) for n, t in self.pending) + b"".join(t for _, t in self.pending)
        if len(raw) > MAX_BLOCK:
            raise LogzError("a block of %d bytes: fewer frames per block are needed" % len(raw))
        payload = _pack(self.codec, raw, self.level)
        self.index.append((self.f.tell(), self.pending[0][0], len(self.pending)))
        self.f.write(BLOCK.pack(BLOCK_MAGIC, len(payload), self.pending[0][0], len(self.pending), len(raw), zlib.crc32(raw)))
        self.f.write(payload)
        self.f.flush()
        self.frames += len(self.pending)
        self.raw += sum(len(t) for _, t in self.pending)
        self.pending = []

    def close(self, finish=True):
        """finish=False leaves the file without index nor footer, as a crash would."""
        if self.closed:
            return
        self.closed = True
        try:
            if finish:
                self.flush()
                entries = b"".join(INDEX.pack(*e) for e in self.index)
                at = self.f.tell()
                self.f.write(IDX_MAGIC + entries + FOOTER.pack(at, len(self.index), self.frames, zlib.crc32(entries), END_MAGIC))
                self.f.flush()
                os.fsync(self.f.fileno())
        finally:
            self.f.close()

    def __enter__(self):
        return self

    def __exit__(self, etype, *a):
        self.close(finish=etype is None)


class Reader:
    """Reads a .logz file, closed or still growing (refresh() looks for the blocks written since)."""

    def __init__(self, path):
        self.path = path
        with open(path, "rb") as f:
            head = f.read(HEADER.size)
        if len(head) < HEADER.size or head[:8] != MAGIC:
            raise LogzError("%s: not a .logz file" % path)
        _, self.version, self.codec, self.level, self.block_frames, _ = HEADER.unpack(head)
        if self.version != VERSION:
            raise LogzError("%s: version %d, this reader knows version %d" % (path, self.version, VERSION))
        if self.codec not in (CODEC_NONE, CODEC_ZSTD):
            raise LogzError("%s: unknown codec id %d" % (path, self.codec))
        self.blocks, self.complete, self.end = [], False, HEADER.size   # blocks: (offset, first frame, frames)
        self._cache = (None, None)
        self.refresh()

    def refresh(self):
        if self.complete:
            return
        with open(self.path, "rb") as f:
            size = f.seek(0, 2)
            if not self._footer(f, size):
                self._scan(f, size)
        self._firsts = [b[1] for b in self.blocks]

    def _footer(self, f, size):
        if size < HEADER.size + len(IDX_MAGIC) + FOOTER.size:
            return False
        f.seek(size - FOOTER.size)
        at, blocks, frames, crc, magic = FOOTER.unpack(f.read(FOOTER.size))
        if magic != END_MAGIC or at + len(IDX_MAGIC) + blocks * INDEX.size + FOOTER.size != size:
            return False
        f.seek(at)
        if f.read(len(IDX_MAGIC)) != IDX_MAGIC:
            return False
        entries = f.read(blocks * INDEX.size)
        if zlib.crc32(entries) != crc:
            return False
        got = [INDEX.unpack_from(entries, i * INDEX.size) for i in range(blocks)]
        if sum(b[2] for b in got) != frames:
            return False
        self.blocks, self.complete, self.end = got, True, at
        return True

    def _scan(self, f, size):
        """No footer: walk the blocks from the last one known; stops at the first one that is not whole."""
        pos = self.end
        while pos + BLOCK.size <= size:
            f.seek(pos)
            magic, psize, first, count, raw, _ = BLOCK.unpack(f.read(BLOCK.size))
            if magic != BLOCK_MAGIC or not count or raw > MAX_BLOCK or pos + BLOCK.size + psize > size:
                break
            self.blocks.append((pos, first, count))
            pos += BLOCK.size + psize
        self.end = pos

    @property
    def frames(self):
        return sum(b[2] for b in self.blocks)

    def block(self, k):
        """The frames of block k: list of (frame number, text). Checked against its CRC."""
        if self._cache[0] == k:
            return self._cache[1]
        offset, first, count = self.blocks[k]
        with open(self.path, "rb") as f:
            f.seek(offset)
            head = f.read(BLOCK.size)
            if len(head) < BLOCK.size:
                raise LogzError("%s: block %d is cut" % (self.path, k))
            magic, psize, hfirst, hcount, raw_size, crc = BLOCK.unpack(head)
            if magic != BLOCK_MAGIC or (hfirst, hcount) != (first, count) or raw_size > MAX_BLOCK:
                raise LogzError("%s: block %d is not where the index says" % (self.path, k))
            payload = f.read(psize)
        if len(payload) != psize:
            raise LogzError("%s: block %d is cut" % (self.path, k))
        raw = _unpack(self.codec, payload, raw_size)
        if len(raw) != raw_size or zlib.crc32(raw) != crc:
            raise LogzError("%s: block %d is damaged (CRC)" % (self.path, k))
        table = count * ENTRY.size
        if table > len(raw):
            raise LogzError("%s: block %d is damaged (table)" % (self.path, k))
        out, pos = [], table
        for i in range(count):
            n, size = ENTRY.unpack_from(raw, i * ENTRY.size)
            out.append((n, raw[pos:pos + size]))
            pos += size
        if pos != len(raw) or out[0][0] != first:
            raise LogzError("%s: block %d is damaged (sizes)" % (self.path, k))
        self._cache = (k, out)
        return out

    def read(self, frame):
        """Text of a frame (bytes), or None when this frame has no log."""
        k = bisect.bisect_right(self._firsts, frame) - 1
        if k < 0:
            return None
        for n, text in self.block(k):
            if n == frame:
                return text
        return None

    def __iter__(self):
        for k in range(len(self.blocks)):
            yield from self.block(k)


# ------------------------------------------------------------------------------------------------------------------ #
# Command line
# ------------------------------------------------------------------------------------------------------------------ #
def log_files(folder):
    """Frame numbers of a folder of FMDT logs, sorted. Anything that is not a frame file is refused: a .logz gives
    back the folder it was made from, exactly, and cannot hold another kind of file."""
    frames = []
    for n in os.listdir(folder):
        m = FILE_RE.fullmatch(n)
        if not m or file_name(int(m.group(1))) != n or not os.path.isfile(os.path.join(folder, n)):
            raise LogzError("%s: %r is not a frame log of FMDT (NNNNN.txt): nothing done" % (folder, n))
        frames.append(int(m.group(1)))
    frames.sort()
    return frames


def pack(folder, dst, block_frames=BLOCK_FRAMES, level=LEVEL):
    """folder -> dst (through dst.part). Returns (frames, bytes of text, bytes of the file)."""
    if os.path.exists(dst):
        raise LogzError("%s exists: nothing written" % dst)
    frames = log_files(folder)
    if not frames:
        raise LogzError("%s: no frame log" % folder)
    tmp = dst + ".part"
    if os.path.exists(tmp):
        raise LogzError("%s exists (another run, or one that was killed): nothing written" % tmp)
    try:
        with Writer(tmp, block_frames, level) as w:
            for n in frames:
                with open(os.path.join(folder, file_name(n)), "rb") as f:
                    w.write(n, f.read())
        segz._final_name(tmp, dst)
    except BaseException:
        segz._drop(tmp)   # our own temporary file, created by this run (open 'x')
        raise
    return w.frames, w.raw, os.path.getsize(dst)


def verify(path, folder):
    """Every file of folder is in the .logz with the same bytes, and the .logz holds nothing else. Returns frames."""
    r = Reader(path)
    if not r.complete:
        raise LogzError("%s: no footer (file being written, or cut)" % path)
    want = log_files(folder)
    i = 0
    for n, text in r:
        if i >= len(want) or want[i] != n:
            raise LogzError("%s: holds frame %d, which %s has not (or not in this place)" % (path, n, folder))
        with open(os.path.join(folder, file_name(n)), "rb") as f:
            if f.read() != text:
                raise LogzError("%s: frame %d differs from %s" % (path, n, os.path.join(folder, file_name(n))))
        i += 1
    if i != len(want):
        raise LogzError("%s: %d frames, %s has %d files" % (path, i, folder, len(want)))
    return i


def unpack(path, out):
    """Write the files back, in a folder that does not exist yet. Returns frames."""
    r = Reader(path)
    os.mkdir(out)   # fails when it exists: nothing is ever written among other files
    k = 0
    for n, text in r:
        with open(os.path.join(out, file_name(n)), "xb") as f:
            f.write(text)
        k += 1
    return k


def night_jobs(night, out=None):
    """(log folder, destination) for every run of a night whose logs are kept elsewhere (fmdt/live/<run>/log_path.txt;
    fmdt/<run>/ in a night of layout 1). With out, the destinations are under out, at the same place as in the night."""
    cams = layout.cameras_of(night)
    if cams:   # a night of layout 3: the runs of each camera, under out/<camera>/
        return [j for c in cams for j in night_jobs(c, os.path.join(out, os.path.basename(c)) if out else None)]
    jobs, base = [], layout.Paths(night).runs
    for run in sorted(os.listdir(base)) if os.path.isdir(base) else []:
        ref = os.path.join(base, run, "log_path.txt")
        if not os.path.isfile(ref):
            continue
        with open(ref) as f:
            folder = f.read().strip()
        jobs.append((run, folder, os.path.join(out or night, os.path.relpath(os.path.join(base, run), night), NAME)))
    return jobs


def _night_one(job):
    run, folder, dst, block_frames, level, dry = job
    t = time.time()
    try:
        if not os.path.isdir(folder):
            return run, "skip", "its log folder %s is not there" % folder
        if not os.path.exists(dst) and not log_files(folder):
            return run, "skip", "no frame log in %s (FMDT ended before its first frame)" % folder
        if os.path.exists(dst):
            return run, "ok", "already there, verified again: %d frames" % verify(dst, folder)
        if not os.path.isdir(os.path.dirname(dst)):
            return run, "FAIL", "no folder %s to write in" % os.path.dirname(dst)
        if dry:
            return run, "ok", "would pack %d files" % len(log_files(folder))
        frames, raw, size = pack(folder, dst, block_frames, level)
        if verify(dst, folder) != frames:
            return run, "FAIL", "verification: not the same number of frames"
        return run, "ok", "%7d frames %9.1f MB -> %7.1f MB  ratio %5.1f  verified  %.0f s" % (
            frames, raw / 1e6, size / 1e6, raw / max(1, size), time.time() - t)
    except (LogzError, OSError) as e:
        return run, "FAIL", str(e)


def cmd_info(a):
    for path in a.files:
        r = Reader(path)
        size = os.path.getsize(path)
        print("%s: version %d, %s level %d, %d frames per block" % (path, r.version, "zstd" if r.codec else "none", r.level, r.block_frames))
        print("  %d frames in %d blocks%s, %.1f MB, %s" % (
            r.frames, len(r.blocks), (", frames %d to %d" % (r.blocks[0][1], r.blocks[-1][1] + r.blocks[-1][2] - 1)) if r.blocks else "",
            size / 1e6, "closed (index and footer)" if r.complete else "NO FOOTER: being written, or cut; read by walking its blocks"))
    return 0


def cmd_pack(a):
    t = time.time()
    frames, raw, size = pack(a.folder, a.out, a.frames, a.level)
    print("%s: %d frames, %.1f MB -> %.1f MB, ratio %.1f, %.0f s" % (a.out, frames, raw / 1e6, size / 1e6, raw / max(1, size), time.time() - t))
    print("The log folder is untouched. Check with: python3 tools/logz.py verify %s --against %s" % (a.out, a.folder))
    return 0


def cmd_verify(a):
    print("%s: %d frames, identical to the files of %s" % (a.file, verify(a.file, a.against), a.against))
    return 0


def cmd_unpack(a):
    print("%s: %d files written in %s" % (a.file, unpack(a.file, a.out), a.out))
    return 0


def cmd_cat(a):
    text = Reader(a.file).read(a.frame)
    if text is None:
        raise LogzError("%s: no log for frame %d" % (a.file, a.frame))
    sys.stdout.buffer.write(text)
    return 0


def cmd_pack_night(a):
    import multiprocessing
    jobs = [j + (a.frames, a.level, a.dry_run) for j in night_jobs(a.night, a.out) if not a.run or j[0] in a.run]
    if not jobs:
        raise LogzError("%s: no run with a log_path.txt under fmdt/live/%s" % (a.night, " named %s" % ", ".join(a.run) if a.run else ""))
    print("%d run(s)%s" % (len(jobs), ", dry run: nothing is written" if a.dry_run else ""), flush=True)
    bad = 0
    jobs.sort(key=lambda j: j[0])
    pool = None
    if a.jobs <= 1:   # one at a time, in this process: a SIGTERM ends it cleanly (its .part removed)
        def _term(signum, frame):
            raise SystemExit(143)
        signal.signal(signal.SIGTERM, _term)
        results = map(_night_one, jobs)
    else:
        pool = multiprocessing.Pool(max(1, a.jobs))
        results = pool.imap_unordered(_night_one, jobs)
    try:
        for run, state, note in results:
            bad += state == "FAIL"
            print("%-4s %-28s %s" % (state, run, note), flush=True)
    except BaseException:
        if pool:
            pool.terminate()
        raise
    finally:
        if pool:
            pool.close()
            pool.join()
    print("%d run(s), %d failed. The log folders are untouched." % (len(jobs), bad))
    return 1 if bad else 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="Per-frame logs of FMDT in one compressed file (.logz), without loss. Format: docs/fmdt-log-format.md")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("info", help="what a .logz file holds")
    p.add_argument("files", nargs="+")
    p.set_defaults(fn=cmd_info)
    for name in ("pack", "pack-night"):
        p = sub.add_parser(name, help="a folder of NNNNN.txt -> one .logz" if name == "pack" else
                           "every run of a night: the folder named by fmdt/live/<run>/log_path.txt -> fmdt/live/<run>/%s, then verified" % NAME)
        p.add_argument("folder" if name == "pack" else "night")
        p.add_argument("--out", required=name == "pack", help="the .logz to write (refused when it exists)" if name == "pack" else
                       "another copy of the night to write in (its fmdt/live/<run>/ folders must exist); default: the night itself")
        p.add_argument("--frames", type=int, default=BLOCK_FRAMES, help="frames per block (default %d)" % BLOCK_FRAMES)
        p.add_argument("--level", type=int, default=LEVEL, help="zstd level (default %d)" % LEVEL)
        if name == "pack-night":
            p.add_argument("--jobs", type=int, default=4, help="runs packed at the same time (default 4)")
            p.add_argument("--dry-run", action="store_true", help="say what would be packed; write nothing")
            p.add_argument("--run", action="append", default=[], help="only this run (fmdt/live/<run>), may be repeated")
        p.set_defaults(fn=cmd_pack if name == "pack" else cmd_pack_night)
    p = sub.add_parser("verify", help="a .logz holds exactly the files of a folder, byte for byte")
    p.add_argument("file")
    p.add_argument("--against", required=True, metavar="LOG_FOLDER")
    p.set_defaults(fn=cmd_verify)
    p = sub.add_parser("unpack", help="write the NNNNN.txt files back, in a new folder")
    p.add_argument("file")
    p.add_argument("--out", required=True, help="folder to create (refused when it exists)")
    p.set_defaults(fn=cmd_unpack)
    p = sub.add_parser("cat", help="print the log of one frame")
    p.add_argument("file")
    p.add_argument("frame", type=int)
    p.set_defaults(fn=cmd_cat)
    a = ap.parse_args(argv)
    try:
        return a.fn(a)
    except (LogzError, segz.SegzError, OSError) as e:
        print("error: %s" % e, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
