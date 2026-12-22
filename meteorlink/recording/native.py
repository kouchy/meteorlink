"""The optional C module of the decoding (fastpix.c), built on the machine by the installer (step decoder).

unsplit12p() and planes() are None when they cannot be used: library not built, built from another version of fastpix.c
or for another processor, wrong on the small frame it is tried on; planes() alone when it was built without libzstd, or without numpy.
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
    payload is damaged or the CRC-32 of the frame is not crc."""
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


unsplit12p, planes = load()
