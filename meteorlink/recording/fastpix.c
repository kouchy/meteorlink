/* The step of the decoding of a frame that Python does slowly, in C: called by native.py through ctypes, which also
 * lets the other threads of the server run meanwhile. Optional: without it numpy does the same work.
 *
 *     cc -O3 -shared -fPIC -o fastpix.so fastpix.c        (install/install.sh, step decoder)
 *
 * Plain C on purpose: at -O3 the compiler makes vector code of the loop, as fast as intrinsics written by hand
 * (measured with NEON on a Raspberry Pi 5). No -march=native: the file must also run on another machine of the same
 * kind. */
#include <stddef.h>
#include <stdint.h>

#if defined(__x86_64__) && defined(__linux__) && defined(__GNUC__) && !defined(__clang__)
#define CLONES __attribute__((target_clones("avx2", "default"))) /* chosen when the library is loaded */
#else
#define CLONES
#endif

/* Changes with the functions below: native.py refuses a library built from another version of this file. */
int fastpix_abi(void) { return 1; }

/* Inverse of transform 1 of the segments (docs/segment-format.md, segz.unsplit12p): t triples of Mono12p out of the
 * plane of the 8 high bits (2 t bytes) followed by the plane of the 4 low bits (t bytes). in and out: 3 t bytes. */
CLONES void fastpix_unsplit12p(const uint8_t *restrict in, uint8_t *restrict out, size_t t) {
    const uint8_t *restrict low = in + 2 * t;
    for (size_t i = 0; i < t; i++) {
        const uint8_t h = in[2 * i], l = low[i];
        out[3 * i] = (uint8_t)((h << 4) | (l & 0x0F));
        out[3 * i + 1] = (uint8_t)((l & 0xF0) | (h >> 4));
        out[3 * i + 2] = in[2 * i + 1];
    }
}
