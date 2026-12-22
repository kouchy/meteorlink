/* The steps of the decoding of a frame that Python does slowly, in C: called by native.py through ctypes, which also
 * lets the other threads of the server run meanwhile. Optional: without it Python and numpy do the same work.
 *
 *     cc -O3 -shared -fPIC -DFASTPIX_ZSTD -o fastpix.so fastpix.c -lzstd -lz      (install/install.sh, step decoder)
 *     cc -O3 -shared -fPIC -o fastpix.so fastpix.c                                (no libzstd: fastpix_unsplit12p only)
 *
 * Plain C on purpose: at -O3 the compiler makes vector code of the loop, as fast as intrinsics written by hand
 * (measured with NEON on a Raspberry Pi 5). No -march=native: the file must also run on another machine of the same
 * kind. */
#include <stddef.h>
#include <stdint.h>
#ifdef FASTPIX_ZSTD
#include <string.h>
#include <zlib.h>
#include <zstd.h>
#if defined(__aarch64__) && defined(__linux__) && defined(__GNUC__) && !defined(__clang__)
#define ARM_CRC 1 /* the processor computes the CRC-32 of zlib itself; asked at run time, some have not that instruction */
#include <arm_acle.h>
#include <asm/hwcap.h>
#include <sys/auxv.h>
#endif
#endif

#if defined(__x86_64__) && defined(__linux__) && defined(__GNUC__) && !defined(__clang__)
#define CLONES __attribute__((target_clones("avx2", "default"))) /* chosen when the library is loaded */
#else
#define CLONES
#endif

/* Changes with the functions below: native.py refuses a library built from another version of this file. */
int fastpix_abi(void) { return 2; }

/* Inverse of transform 1 of the segments (docs/segment-format.md, segz.unsplit12p): t triples of Mono12p out of the
 * plane of the 8 high bits (2 t bytes) followed by the plane of the 4 low bits (t bytes). in and out: 3 t bytes. */
CLONES static void unsplit(const uint8_t *restrict high, const uint8_t *restrict low, uint8_t *restrict out, size_t t) {
    for (size_t i = 0; i < t; i++) {
        const uint8_t h = high[2 * i], l = low[i];
        out[3 * i] = (uint8_t)((h << 4) | (l & 0x0F));
        out[3 * i + 1] = (uint8_t)((l & 0xF0) | (h >> 4));
        out[3 * i + 2] = high[2 * i + 1];
    }
}

void fastpix_unsplit12p(const uint8_t *in, uint8_t *out, size_t t) { unsplit(in, in + 2 * t, out, t); }

#ifdef FASTPIX_ZSTD
#ifdef ARM_CRC
__attribute__((target("+crc"))) static uint32_t crc_arm(uint32_t crc, const uint8_t *p, size_t n) {
    crc = ~crc;
    for (; n >= 8; n -= 8, p += 8) {
        uint64_t v;
        memcpy(&v, p, 8);
        crc = __crc32d(crc, v);
    }
    while (n--) crc = __crc32b(crc, *p++);
    return ~crc;
}
#endif

static uint32_t crc_of(uint32_t crc, const uint8_t *p, size_t n) {
#ifdef ARM_CRC
    if (getauxval(AT_HWCAP) & HWCAP_CRC32) return crc_arm(crc, p, n);
#endif
    return (uint32_t)crc32(crc, p, (uInt)n);
}

/* The planes of a frame for display, checked: the zstd payload of a record (transform 1) is decompressed into planes
 * (3 t bytes), and the CRC-32 of the frame it stands for is compared with crc. The frame itself is only made by pieces
 * that stay in the cache, for the CRC: a page needs the plane of the high bits.
 * 0: right; 1: zstd refuses the payload, or its size is another one; 2: the CRC differs. */
int fastpix_planes(const uint8_t *payload, size_t n, uint8_t *planes, size_t t, uint32_t crc) {
    enum { PIECE = 8192 };
    uint8_t piece[3 * PIECE];
    uint32_t c = 0;
    const size_t got = ZSTD_decompress(planes, 3 * t, payload, n);
    if (ZSTD_isError(got) || got != 3 * t) return 1;
    for (size_t i = 0; i < t; i += PIECE) {
        const size_t m = t - i < PIECE ? t - i : PIECE;
        unsplit(planes + 2 * i, planes + 2 * t + i, piece, m);
        c = crc_of(c, piece, 3 * m);
    }
    return c == crc ? 0 : 2;
}
#endif
