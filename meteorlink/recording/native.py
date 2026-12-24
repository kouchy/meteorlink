"""The optional C module of the decoding (fastpix.c), built on the machine by the installer (step decoder).

unsplit12p(), planes(), frame() and bitplanes() are None when they cannot be used: library not built, built from another version of fastpix.c
or for another processor, wrong on the small frame it is tried on. planes() and frame() are None too when it was built without
libzstd; planes(), frame() and bitplanes() without numpy.
segz.py then does the same work with Python and numpy."""

import ctypes
import os
import zlib

try:
    import numpy as np
except ImportError:   # planes() is for the display, which needs it
    np = None

ABI = 2                       # fastpix_abi() of fastpix.c
LIBRARY = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fastpix.so")


def load(path=LIBRARY):
    """(unsplit12p, planes) of the library at path, None for what cannot be used:
    unsplit12p(bytes) -> bytearray, the frame of these planes;
    planes(payload, size, crc) -> memoryview, the planes of the frame of size bytes a zstd payload holds, None when the
    payload is damaged or the CRC-32 of the frame is not crc (None too without numpy, or when the library was built
    without zstd)."""
    try:
        lib = ctypes.CDLL(path)
        lib.fastpix_abi.argtypes, lib.fastpix_abi.restype = [], ctypes.c_int
        if lib.fastpix_abi() != ABI:
            return None, None
        fn = lib.fastpix_unsplit12p
    except (OSError, AttributeError):
        return None, None
    fn.argtypes, fn.restype = [ctypes.c_char_p, ctypes.c_void_p, ctypes.c_size_t], None

    def unsplit12p(data):
        out = bytearray(len(data))
        if data:
            fn(data, ctypes.addressof(ctypes.c_char.from_buffer(out)), len(data) // 3)
        return out

    # tried once, on more triples than a vector holds: p0 = 0x123, p1 = 0xABC -> the planes 12 AB, C3
    n = 67
    small, frame = b"\x12\xab" * n + b"\xc3" * n, b"\x23\xc1\xab" * n
    if unsplit12p(small) != frame:
        return None, None
    fp = getattr(lib, "fastpix_planes", None)
    if fp is None or np is None:
        return unsplit12p, None
    fp.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint32]
    fp.restype = ctypes.c_int

    def planes(payload, size, crc):
        if not size or size % 3:
            return None
        out = np.empty(size, np.uint8)   # not filled with zeros first, as a bytearray would be
        return memoryview(out) if fp(payload, len(payload), out.ctypes.data, size // 3, crc) == 0 else None

    # the same small frame, as a zstd frame that holds it uncompressed (one raw block, the last one; size on 1 byte)
    stored = b"\x28\xb5\x2f\xfd\x20" + bytes([len(small)]) + (len(small) << 3 | 1).to_bytes(3, "little") + small
    good = planes(stored, len(small), zlib.crc32(frame)) == small and planes(stored, len(small), zlib.crc32(frame) ^ 1) is None
    return unsplit12p, planes if good else None


def load_bitplanes(path=LIBRARY):
    """bitplanes(pixels, head) of the library at path, None when it cannot be used (as load()): for a contiguous numpy
    array of 8-bit pixels, head, one byte saying which bits at least one pixel has set, then the plane of each of those
    bits, the top one first (frames.planes_of says the form, frames.bit_planes does the same with numpy). A memoryview,
    written once: on a small machine the memory is what limits the images per second, not the processor."""
    if np is None:
        return None
    try:
        lib = ctypes.CDLL(path)
        lib.fastpix_abi.argtypes, lib.fastpix_abi.restype = [], ctypes.c_int
        if lib.fastpix_abi() != ABI:
            return None
        fn, fu = lib.fastpix_bitplanes, lib.fastpix_used
    except (OSError, AttributeError):   # (a library built before these functions: the rest of it is still used)
        return None
    fn.argtypes, fn.restype = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint, ctypes.c_void_p], None
    fu.argtypes, fu.restype = [ctypes.c_void_p, ctypes.c_size_t], ctypes.c_uint

    def bitplanes(pixels, head=b""):
        n, h = pixels.size, len(head)
        used = fu(pixels.ctypes.data, n) & 0xFF if n else 0
        out = np.empty(h + 1 + bin(used).count("1") * ((n + 7) // 8), np.uint8)
        out[:h] = np.frombuffer(head, np.uint8)
        out[h] = used
        if out.size > h + 1:
            fn(pixels.ctypes.data, n, used, out.ctypes.data + h + 1)
        return memoryview(out)

    # tried once: 19 pixels (two whole bytes and a rest) that use the bits 7, 2 and 0, and no pixel at all
    px = np.frombuffer(bytes(((37 * i + 5) & 0x85) | (0x80 if i == 3 else 0) for i in range(19)), np.uint8)
    want = b"hd\x85" + b"".join(np.packbits((px & m) != 0).tobytes() for m in (0x80, 0x04, 0x01))
    return bitplanes if bytes(bitplanes(px, b"hd")) == want and bytes(bitplanes(px[:0])) == b"\x00" else None


def load_frame(path=LIBRARY):
    """frame(payload, size, crc) of the library at path, None when it cannot be used (as load()): the frame of size bytes
    a zstd payload holds, for a frame stored as it is (Mono8, Mono12, Mono16), in a numpy array the library writes once:
    no copy of the frame is made. None when the payload is damaged or the CRC-32 of the frame is not crc."""
    if np is None:
        return None
    try:
        lib = ctypes.CDLL(path)
        lib.fastpix_abi.argtypes, lib.fastpix_abi.restype = [], ctypes.c_int
        if lib.fastpix_abi() != ABI:
            return None
        fn = lib.fastpix_frame
    except (OSError, AttributeError):   # (built before this function, or without libzstd: the rest of it is still used)
        return None
    fn.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint32]
    fn.restype = ctypes.c_int

    def frame(payload, size, crc):
        out = np.empty(size, np.uint8)   # not filled with zeros first, as a bytearray would be
        return out if fn(payload, len(payload), out.ctypes.data, size, crc) == 0 else None

    # tried once: 200 bytes as a zstd frame that holds them uncompressed (one raw block, the last one; size on 1 byte)
    small = bytes((7 * i + 3) & 0xFF for i in range(200))
    stored = b"\x28\xb5\x2f\xfd\x20" + bytes([len(small)]) + (len(small) << 3 | 1).to_bytes(3, "little") + small
    got = frame(stored, len(small), zlib.crc32(small))
    good = got is not None and got.tobytes() == small and frame(stored, len(small), zlib.crc32(small) ^ 1) is None \
        and frame(stored, len(small) + 1, zlib.crc32(small)) is None
    return frame if good else None


unsplit12p, planes = load()
frame = load_frame()
bitplanes = load_bitplanes()
