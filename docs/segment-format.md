# Compressed raw segments: the `.binz` format (version 1)

A raw segment `seg_<UTC>.bin` is the frames of the camera back to back, no header, `frame_bytes` each (see
`session_<UTC>.json`: `width`, `height`, `pixel_format`, `frame_bytes`). A compressed segment `seg_<UTC>.binz` holds
the same frames, **without any loss**: decoding it gives the `.bin` back byte for byte. It sits next to the same
`seg_<UTC>.csv` (one row per frame, unchanged). In a night recorded by Campaign the segments are in `recording/` of
the folder of their camera, and the `session_*.json` in its `acquisition/`
([The folder of a night](users/night-layout.md)).

This page is the reference of the format: it says enough to write a reader in another language. To **use** the files,
you do not need it:

| To | Use |
|---|---|
| read the frames of a night in Python | `meteorlink.recording.formats.open_session` ([From Python](users/python.md)) |
| read one `.binz` file, or write one | `meteorlink.recording.segz` ([From Python](users/python.md#a-segment-file-directly)) |
| check, compress, decompress, repair files | `tools/segz.py` ([section 9](#9-command-line)) |

`tools/segz.py` and `meteorlink/recording/segz.py` (reader, writer, command line) are one implementation of this
page; the Basler driver has another, in C++ (`drivers/basler/segz.hpp`).

**The design in one paragraph.** Every frame is compressed **on its own** (any frame is read in O(1), a damaged frame
costs that frame only), in a self-describing **record**. Records are appended one after the other, which is all a
writer does while it acquires (no seek, no rewrite, constant memory). When the file is closed, an **index** of the
record offsets and a **footer** are appended. A file without footer (acquisition running, or stopped by a crash) is
still readable: its records are walked from the start.

**Conventions.** All integers are **little endian**, unsigned unless said otherwise, fixed width: `u8`, `u16`, `u32`,
`u64` are unsigned integers of 8, 16, 32 and 64 bits, `i8` a signed one of 8 bits. The bytes are the same whatever
machine wrote the file: a segment recorded on an ARM64 machine (a Raspberry Pi 5) is read on an x86-64 PC, and the
reverse. Offsets are absolute, from the start of the file, on 64 bits. `CRC-32` is the CRC of zlib / PNG / IEEE 802.3
(polynomial `0xEDB88320` reflected, initial value and final XOR `0xFFFFFFFF`; `crc32("123456789") = 0xCBF43926`).

## 1. Layout of a file

Read the diagram from top to bottom on its left: it is the file from its first byte to its last. On its right, one
record is enlarged.

![A .binz file: a header of 64 bytes, one record per frame, then an index and a footer written when the file is closed. A record is a head of 16 bytes followed by the compressed frame.](assets/diagrams/data-binz-layout.svg){ width="100%" }

| Part | Size in bytes | Offset in the file |
|---|---|---|
| file header | `header_size` (64 in version 1) | 0 |
| record of frame k, for k = 0 to N-1 | 16 + its `payload_size` | right after the part before it |
| index block | 8 + 8 × N | `index_offset` (given by the footer) |
| footer | 32 | file size - 32 |

The index block and the footer are written when the file is closed. They are absent while the file is being written,
and for ever after a crash ([section 5](#5-reading-a-file-that-is-not-closed-recovery)).

### 1.1 File header (64 bytes)

| Offset | Size, type | Field | Value / meaning |
|-------:|------------|-------|-----------------|
| 0  | 8, bytes | `magic` | `4D 4C 53 45 47 5A 1A 0A` (`"MLSEGZ"`, `0x1A`, `0x0A`) |
| 8  | 2, u16 | `version` | `1`. A reader refuses any other value (section 7) |
| 10 | 2, u16 | `header_size` | `64`. Offset of the first record. A reader must use this field, not the constant |
| 12 | 1, u8 | `codec` | `0` none, `1` zstd, `2` lz4 (section 3). Unknown value: the reader must stop with a clear error |
| 13 | 1, u8 | `transform` | `0` identity, `1` split12p, `2` bitshuffle, `3` split12p then bitshuffle (section 2). Unknown value: error |
| 14 | 1, i8 | `level` | Compression level used by the writer (zstd level, lz4 acceleration). Information only: not needed to decode |
| 15 | 1, u8 | reserved | `0` |
| 16 | 4, u32 | `width` | Pixels per row |
| 20 | 4, u32 | `height` | Rows |
| 24 | 4, u32 | `frame_bytes` | Size of one original frame in bytes, > 0 (3 456 000 for 1920 x 1200 Mono12p) |
| 28 | 4, u32 | reserved | `0` |
| 32 | 24, char[24] | `pixel_format` | PFNC name in ASCII, padded with `0x00` (`"Mono12p"`, `"Mono8"`...), at most 23 characters |
| 56 | 4, u32 | reserved | `0` |
| 60 | 4, u32 | `header_crc` | CRC-32 of bytes 0 to 59 of the header |

`width`, `height` and `pixel_format` describe the image; they are not needed to decode: a decoder only needs
`codec`, `transform` and `frame_bytes`.

A header whose `header_size` is below 64, whose `frame_bytes` is 0, or that asks for split12p (bit 0 of `transform`)
with a `frame_bytes` that is not a multiple of 3 is inconsistent: a reader refuses the file.

### 1.2 Frame record (16 bytes + payload)

| Offset | Size, type | Field | Value / meaning |
|-------:|------------|-------|-----------------|
| 0  | 4, bytes | `magic` | `4D 4C 46 52` (`"MLFR"`) |
| 4  | 4, u32 | `payload_size` | Size of the payload that follows, in bytes |
| 8  | 4, u32 | `frame_crc` | CRC-32 of the **original** frame (the `frame_bytes` bytes as they are in a `.bin`), not of the payload |
| 12 | 4, u32 | `frame_number` | 0 for the first record of the file, then 1, 2... (the row of the frame in the `.csv`) |
| 16 | `payload_size`, bytes | payload | `codec(transform(frame))`, sections 2 and 3 |

The next record starts at `offset + 16 + payload_size`. There is no padding and no alignment.

A writer compresses the frame in memory first (it must know `payload_size`), then appends the 16 bytes and the
payload. A reader takes a record into account only when the file holds all of it (`offset + 16 + payload_size <=
file size`): a record being written is simply not there yet.

### 1.3 Index block (8 + 8 N bytes)

| Offset | Size, type | Field | Value / meaning |
|-------:|------------|-------|-----------------|
| 0 | 8, bytes | `magic` | `4D 4C 53 45 47 49 44 58` (`"MLSEGIDX"`) |
| 8 | 8 × N, u64[N] | `offsets` | `offsets[k]` = offset in the file of the record of frame k (of its `"MLFR"`) |

It starts right after the last record. Its first 4 bytes differ from the record magic: this is how a reader that
walks the records knows it has reached the end.

### 1.4 Footer (the last 32 bytes of a closed file)

| Offset | Size, type | Field | Value / meaning |
|-------:|------------|-------|-----------------|
| 0  | 8, u64 | `index_offset` | Offset in the file of the index block |
| 8  | 8, u64 | `frame_count` | N, the number of records |
| 16 | 4, u32 | `index_crc` | CRC-32 of the 8 × N bytes of `offsets` (the magic of the index block is not included) |
| 20 | 4, u32 | reserved | `0` |
| 24 | 8, bytes | `magic` | `4D 4C 53 45 47 45 4E 44` (`"MLSEGEND"`) |

A file is **closed** when its last 8 bytes are the footer magic **and**
`index_offset + 8 + 8 * frame_count + 32 == file size` **and** `index_offset >= header_size`. Otherwise it is treated
as not closed (section 5). The frame count of a closed file is known from its last 32 bytes alone.

## 2. Transforms

A transform is a reversible rearrangement of the bytes of one frame, applied before the codec: it does not change
the size (`frame_bytes` in, `frame_bytes` out) and makes the data easier to compress. The decoder applies the inverse
after decompression. The transforms are defined on bytes, whatever `pixel_format` says.

| Id | Name | Encoder | Constraint |
|---:|------|---------|------------|
| 0 | identity | output = input | none |
| 1 | split12p | section 2.1 | `frame_bytes` multiple of 3 |
| 2 | bitshuffle | section 2.2 | none |
| 3 | split12p+bitshuffle | bitshuffle(split12p(input)) | `frame_bytes` multiple of 3 |

(Bit 0 of the id says "split12p first", bit 1 says "bitshuffle last". Ids 4 to 255 are not defined.)

What `tools/segz.py compress` and the Basler driver pick by default:

| `pixel_format` | zstd (`codec` 1) | lz4 (`codec` 2) |
|---|---|---|
| `Mono12p`, `frame_bytes` multiple of 3 | 1 split12p | 3 split12p+bitshuffle |
| anything else (`Mono8`, `Mono12`, `Mono16`, colour...) | 0 identity | 2 bitshuffle |

With codec `none`, the default is transform 0. The drivers written in Python (`demo`, `v4l2`) write `Mono8` with
transform 0 (identity) whatever the codec. A reader does not rely on this table: it applies the inverse of whatever
`transform` the header says.

### 2.1 split12p (transform 1)

Mono12p (PFNC) packs 2 pixels of 12 bits in 3 bytes `b0 b1 b2`:

```
p0 = b0 | (b1 & 0x0F) << 8
p1 = (b1 >> 4) | b2 << 4
```

The middle byte holds a piece of each pixel, which a codec that works on bytes handles badly. split12p puts the same
bits in another order: first the 8 high bits of every pixel, then the 4 low bits. In the diagram, follow the hex
digits of the two pixels `0x123` and `0xABC` (left), then the two planes of a whole frame (right).

![The pixels 0x123 and 0xABC are the bytes 23 C1 AB in Mono12p. split12p gives the high plane 12 AB and the low plane
C3. On a whole frame of 3 T bytes: a high plane of 2 T bytes, then a low plane of T
bytes.](assets/diagrams/data-split12p.svg){ width="100%" }

Let `T = frame_bytes / 3` (the number of such triples; triple `t` is input bytes `3t, 3t+1, 3t+2`). The output is two
planes, one after the other.

High plane, `2 T` bytes: the 8 high bits of every pixel, in pixel order.

```
out[2t]     = p0 >> 4 = (b0 >> 4) | (b1 & 0x0F) << 4
out[2t + 1] = p1 >> 4 = b2
```

Low plane, `T` bytes: the 4 low bits of the two pixels of the triple, `p0` in the low nibble.

```
out[2T + t] = (p0 & 0x0F) | (p1 & 0x0F) << 4
            = (b0 & 0x0F) | (b1 & 0xF0)
```

Inverse, with `h0 = in[2t]`, `h1 = in[2t + 1]`, `l = in[2T + t]`:

```
b0 = (h0 & 0x0F) << 4 | (l & 0x0F)
b1 = (l & 0xF0) | (h0 >> 4)
b2 = h1
```

Rows are not treated apart: the frame is one sequence of triples. On a dark sky the high plane is almost constant
(it compresses to nearly nothing) and the noise stays in the low plane.

**Worked example**, 4 pixels `0x123, 0xABC, 0x000, 0xFFF` (so `frame_bytes` = 6, T = 2):

```
Mono12p bytes (the frame):  23 C1 AB   00 F0 FF
  triple 0: b0=23 b1=C1 b2=AB
            p0 = 0x23 | 0x1 << 8  = 0x123
            p1 = 0xC  | 0xAB << 4 = 0xABC
  triple 1: b0=00 b1=F0 b2=FF
            p0 = 0x000
            p1 = 0xF  | 0xFF << 4 = 0xFFF
high plane:  12 AB 00 FF    (each pixel >> 4)
low plane:   C3 F0          (0x3 | 0xC << 4,  0x0 | 0xF << 4)
split12p output:            12 AB 00 FF C3 F0
```

### 2.2 bitshuffle (transform 2)

The bit planes of the bytes. Let `M` be the number of input bytes, `Q = floor(M / 8)`. The output is 8 planes of `Q`
bytes, plane 0 (the least significant bits) first, then the last `M mod 8` input bytes unchanged:

```
for b in 0..7, q in 0..Q-1:
    out[b * Q + q] = sum over k in 0..7 of
                     ((in[8q + k] >> b) & 1) << k
out[8Q + i] = in[8Q + i]     for i in 0 .. (M mod 8) - 1
```

In words: byte `q` of plane `b` gathers bit `b` of the 8 input bytes `8q .. 8q+7`, the first of them in its least
significant bit. Per group of 8 bytes this is an 8 x 8 bit matrix transpose (SSE2 `_mm_movemask_epi8`, NEON, or three
masked swaps on a 64-bit word); it is the layout of the Bitshuffle library for 1-byte elements. Inverse:

```
in[8q + k] = sum over b in 0..7 of
             ((out[b * Q + q] >> k) & 1) << b
```

**Worked example**, 8 bytes:

```
input:    01 03 00 00 80 00 00 FF
plane 0:  bytes 0, 1 and 7 have bit 0 set
          -> 0b10000011 = 83
plane 1:  bytes 1 and 7  -> 0b10000010 = 82
planes 2 to 6:  byte 7 only  -> 80 80 80 80 80
plane 7:  bytes 4 and 7  -> 0b10010000 = 90
output:   83 82 80 80 80 80 80 90
```

Transform 3 applies 2.1 then 2.2. On the 6 bytes of the first example `Q` = 0, so the 6 bytes are a tail and stay as
they are; on a real frame `frame_bytes` is a multiple of 8 and everything goes to the planes. Bits that never change
from one pixel to the next (the high bits of a dark sky) become long runs of `00`, which LZ4, having no entropy coder,
needs in order to gain anything.

## 3. Codecs

The payload of a record is the transformed frame (`frame_bytes` bytes) passed through the codec of the header.
No dictionary, no state shared between frames.

| Id | Name | Payload | Decoding |
|---:|------|---------|----------|
| 0  | none | The transformed frame itself; `payload_size == frame_bytes` | copy |
| 1  | zstd | Exactly one Zstandard frame (RFC 8878), as `ZSTD_compress()` writes it. Any level | `ZSTD_decompress()` into `frame_bytes` bytes |
| 2  | lz4  | Exactly one **LZ4 block** (raw block format: no LZ4 frame header, no size prefix), as `LZ4_compress_default()` / `LZ4_compress_fast()` write it | `LZ4_decompress_safe(payload, dst, payload_size, frame_bytes)` |

In every case the decoded size must be exactly `frame_bytes`; anything else is an error for that frame.
Ids 3 to 255 are not defined: a reader that meets one must say so ("unknown codec id N") and read nothing.

In the Start tab of Campaign, the list **Compression** of a camera offers what its driver can write:

| Choice in Start | What is written |
|---|---|
| `none (.bin)` | a plain `.bin`: no `.binz` at all |
| `lossless zstd (.binz)` | codec 1, level 1 |
| `lossless lz4, fast (.binz)` | codec 2, acceleration 1 |

The transform is the one of the table of section 2 for a Basler camera, and always 0 (identity) for the `Mono8` of the
`demo` and `v4l2` drivers.

zstd is the choice by default when the driver has it. Another zstd level (1 to 19) can be asked with `compress_level`
of `/api/start`; the Start tab has no field for it.

## 4. Writing (streaming)

```
open the file, write the 64-byte header, flush it
offsets = []; pos = 64
for each frame:
    payload = codec(transform(frame))
    append  "MLFR", u32 len(payload), u32 crc32(frame),
            u32 len(offsets), payload
    flush                 (the record leaves for the file now)
    offsets.append(pos); pos += 16 + len(payload)
at close:
    append  "MLSEGIDX", offsets as u64
    append  u64 pos, u64 len(offsets), u32 crc32(offsets bytes),
            u32 0, "MLSEGEND"
```

Nothing already written is ever modified. Three rules make the file readable while it grows:

- **The header follows the creation at once.** A writer must not create the file under its final name and leave it
  empty for long: readers accept a file shorter than its header (they see no frame yet), but they look for it.
- **The head of a record and its payload are written together**, so that a reader never sees a record whose end it
  cannot find.
- **Every record is handed to the file as soon as it is ready**, not kept in a buffer of the program. Such a buffer can
  have the size of a block of the file system (1 MB on an exFAT disk): small frames then reach the file 30 at a time,
  and a live view that reads the latest frame shows about one image per second (seen in December 2026, with a camera
  at 25 frames/s). The reference writer flushes after each frame.

A flush gives the record to the system, not yet to the disk. After a crash of the program, every flushed record is in
the file. After a power cut, the last ones may be missing: the drivers force a segment to the disk only when they close
it.

## 5. Reading a file that is not closed, recovery

A file has no footer while the acquisition writes it, and for ever if the acquisition was killed. Both cases are read
the same way, by walking the records. The diagram shows both ways to find a frame: with the footer (top), without
(bottom).

![A closed file: read the footer, then the offset of the frame in the index, then the record. A file without footer:
walk the records from the header, each one giving the place of the next, and stop at the first that is not
whole.](assets/diagrams/data-binz-read.svg){ width="100%" }

```
pos = header_size; k = 0; offsets = []
loop:
    if pos + 16 > file size: stop
    read 16 bytes at pos
        -> magic, payload_size, frame_crc, frame_number
    if magic != "MLFR": stop          (index block, or garbage)
    if frame_number != k: stop        (damaged)
    if pos + 16 + payload_size > file size: stop
                                      (record cut: being written, or crash)
    offsets.append(pos); pos += 16 + payload_size; k += 1
```

The frames `0 .. k-1` are valid records; whatever follows `pos` is ignored. A reader that follows a growing file keeps
`pos` and `offsets` and resumes the walk from there when the size has changed; when the walk stops on `"MLSE"` and
the footer test of section 1.4 passes, the file is closed. The **latest complete frame** of a file being written is
frame `k-1`; a careful reader decodes it and checks its CRC, and falls back on the frames before it if that fails
(the reference reader tries `k-1`, `k-2`, then `k-3`).

The same walk is the recovery when the index or the footer of a closed file is damaged (`index_crc` wrong, index
magic wrong). To repair a file that was not closed, copy its bytes `0 .. pos-1` to a new file and append the index
block and the footer (`tools/segz.py recover`); the damaged file is never modified in place.

Integrity, from the cheapest to the strongest: structure (magics, `frame_number`, sizes), `header_crc`, `index_crc`,
then `frame_crc` after decoding, which proves that the frame is bit for bit what the camera delivered.

## 6. A reader in 30 lines (pseudo-code)

`u16(h, 8)` is the u16 at offset 8 of `h`; `require X else "message"` stops with that message when X is false.

```
function open(path):
    h = read(path, 0, 64)
    require h[0:8] == "MLSEGZ\x1A\n"       else "not a .binz"
    require u16(h, 8) == 1                 else "unsupported version"
    require crc32(h[0:60]) == u32(h, 60)   else "header damaged"
    S.header_size = u16(h, 10); S.codec = h[12]
    S.transform = h[13]; S.frame_bytes = u32(h, 24)
    require S.codec in {0, 1, 2}           else "unknown codec id"
    require S.transform in {0, 1, 2, 3}    else "unknown transform id"
    require S.header_size >= 64 and S.frame_bytes > 0
            and not (S.transform & 1 and S.frame_bytes % 3)
                                           else "inconsistent header"
    size = file_size(path)
    if size >= S.header_size + 40:
        f = read(path, size - 32, 32)
        io = u64(f, 0); n = u64(f, 8)
        if f[24:32] == "MLSEGEND" and io >= S.header_size
           and io + 8 + 8 * n + 32 == size:
            t = read(path, io, 8 + 8 * n)
            if t[0:8] == "MLSEGIDX" and crc32(t[8:]) == u32(f, 16):
                S.offsets = t[8:] as u64[]; return S
    S.offsets = walk_records(path, S.header_size, size)   (section 5)
    return S

function frame_count(S): return length(S.offsets)

function read_frame(S, k):
    r = read(path, S.offsets[k], 16)
    require r[0:4] == "MLFR" and u32(r, 12) == k
                                           else "file damaged"
    payload = read(path, S.offsets[k] + 16, u32(r, 4))
    if S.codec == 0: x = payload
    if S.codec == 1: x = zstd_decompress(payload)
    if S.codec == 2: x = lz4_block_decompress(payload, S.frame_bytes)
    require length(x) == S.frame_bytes     else "frame damaged"
    if S.transform & 2: x = unbitshuffle(x)       (2.2 inverse)
    if S.transform & 1: x = unsplit12p(x)         (2.1 inverse)
    require crc32(x) == u32(r, 8)          else "frame damaged"
    return x              (the frame_bytes bytes of the .bin)
```

The original `.bin` is `read_frame(S, 0) + read_frame(S, 1) + ... + read_frame(S, N-1)`.

The reader of MeteorLink is this pseudo-code in Python. For the frames it shows, it also has a small module in C
(`meteorlink/recording/fastpix.c`, built by the step `decoder` of the installer) that undoes split12p, and that
decompresses a frame and checks its CRC in one pass. The module is optional and changes nothing to the format: without
it the same frames are read by the Python code, more slowly ([Reading the frames
faster](users/formats.md#reading-the-frames-faster)).

## 7. Versioning rules

- `version` changes only when a version-1 reader would misread the file. A reader refuses a version it does not
  know, with a message that says so.
- New codecs and transforms get new ids **without** a new version: this is why a reader must refuse an unknown id
  explicitly instead of guessing.
- Fields may be added to the header after byte 64, `header_size` growing accordingly, without a new version: a
  reader skips to `header_size`. `header_crc` keeps covering bytes 0 to 59 only.
- Reserved fields are written as 0 and ignored when read.
- The record header, the index block and the footer do not change within a version.

## 8. Files in a night folder

- `seg_<UTC>.binz` and `seg_<UTC>.bin` of the same name are the same segment. When both exist (a night being
  converted, before the raw files are removed by hand), readers use the `.bin` and count the frames once.
- `seg_<UTC>.binz.part` is a conversion in progress (`tools/segz.py` writes under that name and renames at the end):
  readers ignore it. A driver writes a `.binz` under its final name from its first frame: the file is valid at
  every moment, without its footer (section 5).
- Limits: `frame_bytes` and `payload_size` below 4 GiB; frame count and offsets on 64 bits.

## 9. Command line

Run the tool from the folder of MeteorLink. It never deletes and never overwrites a file.

| Command | What it does |
|---|---|
| `info FILE...` | header, frame count, closed or not, ratio |
| `compress SRC...` | `seg_*.bin` → `seg_*.binz`, next to the source or in `--out` |
| `verify SRC...` | decodes every frame and checks its CRC |
| `decompress SRC...` | gives the original `.bin` back, byte for byte |
| `recover SRC... --out DIR` | closed copy of a file cut by a crash |
| `bench` | speed of the Python implementation on this machine |

```
python3 tools/segz.py info FILE.binz...
python3 tools/segz.py compress SRC... [--codec zstd|lz4|none]
        [--level N] [--transform T] [--out DIR] [--jobs N]
        [--verify] [--allow-partial-tail]
python3 tools/segz.py verify SRC... [--against FILE.bin|DIR]
        [--jobs N] [--allow-unclosed]
python3 tools/segz.py decompress SRC... [--out DIR] [--jobs N]
python3 tools/segz.py recover SRC... --out DIR
python3 tools/segz.py bench [--frames N] [--width W] [--height H]
```

`SRC` is a list of segment files, of folders of a camera, or of nights (every camera of the night). `--against DIR`
and `--out DIR` are flat: the folder that holds, or will hold, the files themselves; `--out` must exist. A destination
that exists is refused, results are written as `<name>.part` then renamed, and removing the raw files after a
successful `verify --against` is left to you.

- **`compress`** takes zstd at level 1 by default (`--level`: the zstd level, or the lz4 acceleration) and the
  transform of section 2 (`--transform identity|split12p|bitshuffle|split12p+bitshuffle` for another). `--verify`
  reads the result back and compares it with the source before naming it. When `SRC` is a folder, the segments that
  already have their `.binz` are left alone: a conversion that was stopped is resumed by the same command. The
  geometry is read in the `session_*.json` of the folder (`--width --height --pixel-format --frame-bytes` otherwise).
  A raw file that ends in the middle of a frame is refused unless `--allow-partial-tail` is given (those last bytes
  cannot be stored, so the round trip would not be exact).
- **`verify`** fails on a file without footer; `--allow-unclosed` checks it up to its last complete frame.
  `--against` also compares every byte with the raw segment: give a `.bin` for one segment, a folder for several.
- **`recover`** writes a new file of the same name: `--out` is another folder than the one of the damaged file. Give it
  the damaged files, not a whole folder: a file that is already closed is reported as an error (*nothing to recover*),
  and the exit status is then 1. `info` says which files are `NOT CLOSED`.

The usual sequence to compress a night recorded as `.bin`, then free the space:

1. Compress every camera of the night:

    ```
    python3 tools/segz.py compress <night> --jobs 4
    ```

2. Compare with the raw files, **one camera at a time**: `--against` is one folder, and each camera has its own.

    ```
    python3 tools/segz.py verify <night>/<camera> \
            --against <night>/<camera>/recording
    ```

3. Remove the `.bin` files of that camera by hand, only when `verify` ends with *every byte compared with the raw
   file*. Keep the `.csv` files: they hold the times.

## 10. A test vector

A whole file of 164 bytes, to check a reader or a writer: 2 x 2 pixels `Mono12p` (`frame_bytes` 6), codec 0 (none),
transform 1 (split12p), level 0, two frames. Frame 0 is the 6 bytes of the example of section 2.1
(`23 C1 AB 00 F0 FF`), frame 1 is six bytes `00`.

```
0000  4d 4c 53 45 47 5a 1a 0a 01 00 40 00 00 01 00 00
0010  02 00 00 00 02 00 00 00 06 00 00 00 00 00 00 00
0020  4d 6f 6e 6f 31 32 70 00 00 00 00 00 00 00 00 00
0030  00 00 00 00 00 00 00 00 00 00 00 00 06 21 e4 46
0040  4d 4c 46 52 06 00 00 00 64 87 5b 47 00 00 00 00
0050  12 ab 00 ff c3 f0 4d 4c 46 52 06 00 00 00 a3 a1
0060  c2 b1 01 00 00 00 00 00 00 00 00 00 4d 4c 53 45
0070  47 49 44 58 40 00 00 00 00 00 00 00 56 00 00 00
0080  00 00 00 00 6c 00 00 00 00 00 00 00 02 00 00 00
0090  00 00 00 00 ee 47 8c 51 00 00 00 00 4d 4c 53 45
00a0  47 45 4e 44
```

| Bytes | Part | What to read in it |
|---|---|---|
| `0000`-`003f` | file header | version 1, `header_size` 0x40, codec 0, transform 1, 2 x 2, `frame_bytes` 6, `"Mono12p"`, `header_crc` 0x46E42106 |
| `0040`-`0055` | record of frame 0 | `payload_size` 6, `frame_crc` 0x475B8764, `frame_number` 0, payload `12 AB 00 FF C3 F0` (section 2.1) |
| `0056`-`006b` | record of frame 1 | `payload_size` 6, `frame_crc` 0xB1C2A1A3, `frame_number` 1, six bytes `00` |
| `006c`-`0083` | index block | `"MLSEGIDX"`, offsets 0x40 and 0x56 |
| `0084`-`00a3` | footer | `index_offset` 0x6C, `frame_count` 2, `index_crc` 0x518C47EE, `"MLSEGEND"` |

The file is closed: 0x6C + 8 + 8 × 2 + 32 = 164, its size. Cut it after byte `0x6b`, or anywhere after it: a reader
still finds the two frames by walking the records (section 5).
