"""The optional C module of the decoding (fastpix.c), built on the machine by the installer (step decoder).

unsplit12p() is None when there is no usable library: not built, built from another version of fastpix.c or for another
processor, or wrong on the small frame it is tried on. segz.py then does the same work with numpy."""

import ctypes
import os

ABI = 1                       # fastpix_abi() of fastpix.c
LIBRARY = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fastpix.so")


def load(path=LIBRARY):
    """The function unsplit12p(bytes) -> bytearray of the library at path, None when it cannot be used."""
    try:
        lib = ctypes.CDLL(path)
        lib.fastpix_abi.argtypes, lib.fastpix_abi.restype = [], ctypes.c_int
        if lib.fastpix_abi() != ABI:
            return None
        fn = lib.fastpix_unsplit12p
    except (OSError, AttributeError):
        return None
    fn.argtypes, fn.restype = [ctypes.c_char_p, ctypes.c_void_p, ctypes.c_size_t], None

    def unsplit12p(data):
        out = bytearray(len(data))
        if data:
            fn(data, ctypes.addressof(ctypes.c_char.from_buffer(out)), len(data) // 3)
        return out

    # tried once, on more triples than a vector holds: p0 = 0x123, p1 = 0xABC -> the planes 12 AB, C3
    n = 67
    return unsplit12p if unsplit12p(b"\x12\xab" * n + b"\xc3" * n) == b"\x23\xc1\xab" * n else None


unsplit12p = load()
