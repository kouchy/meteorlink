# Per-frame logs of FMDT in one file: the `.logz` format (version 1)

[FMDT](https://github.com/alsoc/fmdt), when asked (`--log-path`), writes one small text file per frame: `00000.txt`,
`00001.txt`, ... (the frame number on five digits at least), each about 12 kB: the regions of interest of the frame,
their matches with the previous frame, the tracks. A night is about **a million files and 11 to 13 GB**
(the sizes and times of this page were measured on nights of December 2026).

Such a folder cannot live with the night on a removable disk: on exFAT every file takes a whole cluster (1 MiB on a
4 TB disk) and a folder has no index. A `.logz` file holds the same texts, **without any loss**, in one file per run
of FMDT: about 0.5 GB a night, and any frame is read in about a millisecond.

It sits in the folder of its run, in the night:

```
<night>/<camera>/fmdt/live/<run>/frame_logs.logz
```

You do not have to make it: during a night recorded by Campaign, each run is packed by itself once it has ended
([section 4](#4-the-command-line)). This page is for who wants to read the file, or to pack an older night.

| To | Use |
|---|---|
| read the log of one frame, or all of them, in Python | `meteorlink.recording.logz` ([section 5](#5-from-python)) |
| print one frame, get the text files back, pack a night | `tools/logz.py` ([section 4](#4-the-command-line)) |
| write a reader in another language | sections 1 and 2, and the file of [section 6](#6-a-test-vector) |

This document is the reference. `tools/logz.py` (reader, writer, command line; the code is in
`meteorlink/recording/logz.py`) is one implementation of it. The compressed segments of frames (`.binz`) are described
the same way in [segment-format.md](segment-format.md).

**The design in one paragraph.** Consecutive frames are put together in **blocks** (250 frames by default) and every
block is compressed **on its own**: the texts of neighbouring frames are much alike, so a block compresses about 20
times where a single file compresses 5 times, and reading a frame costs one block. Blocks are appended one after the
other, which is all a writer does (no seek, no rewrite). When the file is closed an **index** of the blocks and a
**footer** are appended. A file without footer (run in progress, or stopped by a crash) is still readable: its
blocks are walked from the start, and only the block being written is lost.

**Conventions.** All integers are **little endian**, unsigned, fixed width (`u8`, `u16`, `u32`, `u64`: 8, 16, 32 and
64 bits). The bytes are the same whatever machine wrote the file, x86-64 or ARM64. Offsets are absolute, from the
start of the file, on 64 bits. `CRC-32` is the CRC of zlib / PNG / IEEE 802.3 (`crc32("123456789") = 0xCBF43926`).

## 1. Layout of a file

Read the diagram from top to bottom on its left: it is the file from its first byte to its last. On its right, one
block is enlarged, then decoded.

![A .logz file: a header of 32 bytes, blocks of consecutive frames, then an index and a footer written when the file is closed. A block is a header of 24 bytes and one zstd frame; decoded, it is a table of 8 bytes per frame followed by the texts.](assets/diagrams/data-logz-layout.svg){ width="100%" }

| Part | Size in bytes | Offset in the file |
|---|---|---|
| file header | 32 | 0 |
| block b, for b = 0 to B-1 | 24 + its `payload_size` | right after the part before it |
| index | 8 + 16 × B | `index_offset` (given by the footer) |
| footer | 32 | file size - 32 |

The index and the footer are written when the file is closed. They are absent while the file is being written, and
for ever after a crash.

### 1.1 File header (32 bytes)

| Offset | Size, type | Field | Value / meaning |
|-------:|------------|-------|-----------------|
| 0  | 8, bytes | `magic` | `4D 4C 4C 4F 47 5A 1A 0A` (`"MLLOGZ"`, `0x1A`, `0x0A`) |
| 8  | 2, u16 | `version` | 1 |
| 10 | 1, u8 | `codec` | 0 = none (the payload is the block as it is), 1 = zstd |
| 11 | 1, u8 | `level` | compression level used by the writer (information only) |
| 12 | 4, u32 | `block_frames` | frames per block the writer aimed at (information only: a block says how many it holds) |
| 16 | 16, bytes | reserved | zero |

A reader refuses a version or a codec it does not know.

### 1.2 Block (24 bytes + payload)

| Offset | Size, type | Field | Value / meaning |
|-------:|------------|-------|-----------------|
| 0  | 4, bytes | `magic` | `4D 4C 4C 42` (`"MLLB"`) |
| 4  | 4, u32 | `payload_size` | bytes that follow this header |
| 8  | 4, u32 | `first_frame` | number of the first frame of the block |
| 12 | 4, u32 | `frames` | frames in the block, at least 1 |
| 16 | 4, u32 | `raw_size` | size of the block once decoded |
| 20 | 4, u32 | `crc` | CRC-32 of the block once decoded |
| 24 | `payload_size`, bytes | payload | the block, compressed with `codec` as one zstd frame |

Once decoded, a block is a table, then the texts:

| Part of the decoded block | Size in bytes | What |
|---|---|---|
| the table | 8 × `frames` | for each frame: u32 frame number, u32 size of its text |
| the texts | the sum of the sizes of the table | one after the other, in the order of the table: byte for byte what FMDT wrote |

- The frame numbers grow strictly, inside a block and from a block to the next. They need not be consecutive: a
  frame that has no log is simply absent.
- The first number of the table is `first_frame`; the sizes of the table add up to `raw_size - 8 * frames`.
- A text may be empty. Texts are bytes: nothing is decoded, converted nor normalised.
- A decoded block is at most 2^30 bytes.

### 1.3 Index and footer

Index: the 8 bytes `4D 4C 4C 4F 47 49 44 58` (`"MLLOGIDX"`), then one entry of 16 bytes per block, in order:

| Offset | Size, type | Field |
|-------:|------------|-------|
| 0  | 8, u64 | `offset` of the block header |
| 8  | 4, u32 | `first_frame` |
| 12 | 4, u32 | `frames` |

Footer, the last 32 bytes of a closed file:

| Offset | Size, type | Field | Value / meaning |
|-------:|------------|-------|-----------------|
| 0  | 8, u64 | `index_offset` | offset of `"MLLOGIDX"` |
| 8  | 4, u32 | `blocks` | number of blocks |
| 12 | 8, u64 | `frames` | number of frames of the file |
| 20 | 4, u32 | `index_crc` | CRC-32 of the index entries (without the 8 bytes of the magic) |
| 24 | 8, bytes | `magic` | `4D 4C 4C 4F 47 45 4E 44` (`"MLLOGEND"`) |

## 2. Reading

**A closed file.** Read the last 32 bytes. The footer is good when its magic is right,
`index_offset + 8 + 16 * blocks + 32` is the size of the file, the index starts with its magic, its CRC is right and
its `frames` add up to the footer's. Then, to read frame `n`:

1. find by bisection the last block whose `first_frame` is not above `n`;
2. decode it and check its CRC;
3. look for `n` in its table. A frame that is not there has no log.

**A file without a good footer.** Walk the blocks from offset 32: a block is taken when its magic is right, its
`frames` is not zero, its decoded size is at most 2^30 bytes and its payload is whole in the file; the walk stops at
the first one that is not. A reader that follows a file being written starts again from where it stopped.

A block whose CRC is wrong is refused; the others are still read.

## 3. Writing

Append the header, then a block every `block_frames` frames (and one last, shorter, at the end), then the index and
the footer. A writer that follows FMDT while it runs may also close a shorter block after some time, so that readers
see the last frames; the format allows it.

Chosen values, measured on a recorded night of December 2026 (24 000 files, zstd, one core of the field
machine):

| Frames per block | Ratio (level 9) | One block decoded in |
|-----------------:|----------------:|---------------------:|
| 1                | 5.5             | 0.01 ms              |
| 25               | 15 to 17        | 0.08 ms              |
| 100              | 17 to 21        | 0.3 ms               |
| **250**          | **19 to 22**    | **0.8 ms**           |
| 1000             | 20 to 23        | 4.5 ms               |

Level 9 compresses about 19 000 frames a second, for 25 to write; level 19 would gain a third more at 600 frames a
second.

## 4. The command line

`tools/logz.py` needs Python 3.14 (module `compression.zstd`), or an older Python with the `zstandard` package. It
never deletes nor overwrites anything: an existing destination is refused, the result is written as `<name>.part` and
renamed at the end. The folders of logs are only read.

| Command | What it does |
|---|---|
| `info FILE...` | what a `.logz` file holds |
| `cat FILE FRAME` | prints the log of one frame |
| `unpack FILE --out NEW_FOLDER` | writes the `NNNNN.txt` files back |
| `pack LOG_FOLDER --out FILE` | a folder of `NNNNN.txt` into one `.logz` |
| `verify FILE --against LOG_FOLDER` | proves that the file holds exactly the files of the folder |
| `pack-night NIGHT` | `pack` then `verify` for every run of a night |

**Looking into a file, getting the text files back, or one frame:**

```bash
python3 tools/logz.py info frame_logs.logz
python3 tools/logz.py cat frame_logs.logz 1998
python3 tools/logz.py unpack frame_logs.logz --out <new folder>
```

`unpack` creates the folder (refused when it exists) and writes `NNNNN.txt` exactly as FMDT did.

**During a night recorded by Campaign, nothing to do.** The night runner packs each run once it has ended (one at a
time, at a low priority), and hands the runs left at the end of the night to a process of its own. A run left unpacked
by a shutdown is packed when the night resumes by itself (**Restart acquisition automatically after reboot**) or is
started again in its folder; otherwise use `pack-night` ([who packs a run](users/night-layout.md#one-run-of-fmdt)). The commands below are for
that case, and for the nights recorded before.

**One folder of logs into one file, and the proof that nothing was lost:**

```bash
python3 tools/logz.py pack <log folder> --out <run>/frame_logs.logz
python3 tools/logz.py verify <run>/frame_logs.logz --against <log folder>
```

`<run>` is the folder of the run in the night (`fmdt/live/<run>/`); its file `log_path.txt` names the log folder.
`pack` refuses a folder that holds anything but `NNNNN.txt` files (it could not give it back). `verify` reads every
file of the folder and compares it, byte for byte, with the frame of the same number; it fails at the first
difference, on a file that is missing on either side, and on a file without footer. `--frames N` (250) and
`--level N` (9) of `pack` and `pack-night` change the frames per block and the zstd level.

`pack-night --remove-logs` removes the frame files of a run once its `frame_logs.logz` is written and verified
against them (or was there already, and is verified again): this is what the night runner asks, since a night
leaves about a million of these files on the internal disk. Without this option the log folders are untouched.
What it takes care of:

- **Only a run that has ended.** The next run of the same launch exists, or `tracks.txt` ends with the closing lines
  of FMDT, or (a run that was killed writes none) its newest frame file is older than `--quiet-s` seconds (120). A
  run still written is waited for that long, then fails: nothing packed, nothing removed. Without `--remove-logs`,
  `pack-night` skips such a run at once (`packed later`): a closed `frame_logs.logz` always holds a whole run, and
  the Viewer takes a run whose packed logs are closed as ended.
- **One packing at a time per run**: the log folder is locked from the first look to the last removal; a run another
  packing is at is skipped.
- **Only the files that were compared.** Each `NNNNN.txt` removed was read and found byte for byte in the packed
  file, and has the same size and date as when it was read. A file that changed since, or that came since, is kept,
  and the run fails.
- **Only once the packed file is on the disk** (`fsync` of the file and of its folder), not just in the memory of
  the machine.
- **A removal that was cut short is ended by the next one**: the frame files that are left are compared with the
  packed file, then removed. The night runner asks for it at the next start in the same folder.
- Then the log folder when it is empty, and the folder of the run above it; nothing higher.

Refused with `--dry-run` and with `--out`.

**A whole night** whose runs name their log folder in `fmdt/live/<run>/log_path.txt`:

```bash
python3 tools/logz.py pack-night <night> --dry-run
python3 tools/logz.py pack-night <night> --jobs 8
```

1. `--dry-run` says what would be packed and writes nothing: read it first.
2. Without it, every run gets its `fmdt/live/<run>/frame_logs.logz`, verified against its folder right after it is
   written. `--jobs` is the number of runs packed at the same time (4 by default).
3. The exit status is 1 when a run failed. Remove the folders of logs by hand, and only after a status 0.

`<night>` is the folder of a camera, or a night: every camera of it is packed. A run whose file is already there is
verified again and not rewritten, so the command can be run again after an interruption. A run whose log folder is
gone, or holds no frame log, is skipped. `--out OTHER_NIGHT` writes in another copy of the night (same
`fmdt/live/<run>/` folders). `--run NAME` (repeated) packs only these runs.

**What Campaign reads it for.** The Viewer draws the tracks of a finished run from
`fmdt/live/<run>/trajectories.json`, which it wrote once from the frame logs. When that file is missing and the frame
files are not there any more (the night is on another disk or machine), Campaign reads `frame_logs.logz` in their
place, in the background, and writes `trajectories.json` again: the same file, byte for byte. Only a closed `.logz` of
an ended run is read this way; a file that is cut or damaged is left alone and nothing is written. Catalog computes
nothing: it reads the `trajectories.json` the recording left.

## 5. From Python

```python
from meteorlink.recording import logz

r = logz.Reader("frame_logs.logz")
# frames held; complete is False while there is no footer
print(r.frames, r.complete)
# the bytes of 01998.txt, or None: this frame has no log
text = r.read(1998)
for frame, text in r:         # every frame, in order
    ...

with logz.Writer("new.logz") as w:   # refused when the file exists
    w.write(0, b"...")               # frame numbers in increasing order
```

More in [From Python](users/python.md#fmdt-per-frame-logs).

## 6. A test vector

A whole file of 181 bytes, to check a reader or a writer: codec 0 (none, so that the texts can be seen), 2 frames per
block, three frames. Frame 0 is `"A\n"`, frame 1 is `"BC\n"`, frame 5 has an empty text; frames 2 to 4 have no log.

```
0000  4d 4c 4c 4f 47 5a 1a 0a 01 00 00 09 02 00 00 00
0010  00 00 00 00 00 00 00 00 00 00 00 00 00 00 00 00
0020  4d 4c 4c 42 15 00 00 00 00 00 00 00 02 00 00 00
0030  15 00 00 00 e7 8d 92 33 00 00 00 00 02 00 00 00
0040  01 00 00 00 03 00 00 00 41 0a 42 43 0a 4d 4c 4c
0050  42 08 00 00 00 05 00 00 00 01 00 00 00 08 00 00
0060  00 0d d1 c2 2d 05 00 00 00 00 00 00 00 4d 4c 4c
0070  4f 47 49 44 58 20 00 00 00 00 00 00 00 00 00 00
0080  00 02 00 00 00 4d 00 00 00 00 00 00 00 05 00 00
0090  00 01 00 00 00 6d 00 00 00 00 00 00 00 02 00 00
00a0  00 03 00 00 00 00 00 00 00 51 23 1e 3e 4d 4c 4c
00b0  4f 47 45 4e 44
```

| Bytes | Part | What to read in it |
|---|---|---|
| `0000`-`001f` | file header | version 1, codec 0, level 9, `block_frames` 2 |
| `0020`-`004c` | block 0 | `payload_size` 21, `first_frame` 0, `frames` 2, `raw_size` 21, `crc` 0x33928DE7; table (0, 2) (1, 3); texts `41 0A` and `42 43 0A` |
| `004d`-`006c` | block 1 | `payload_size` 8, `first_frame` 5, `frames` 1, `raw_size` 8, `crc` 0x2DC2D10D; table (5, 0); no text byte |
| `006d`-`0094` | index | `"MLLOGIDX"`, entries (0x20, 0, 2) and (0x4D, 5, 1) |
| `0095`-`00b4` | footer | `index_offset` 0x6D, `blocks` 2, `frames` 3, `index_crc` 0x3E1E2351, `"MLLOGEND"` |

A reader gives `"BC\n"` for frame 1, an empty text for frame 5, and nothing for frame 2 (it has no log).
