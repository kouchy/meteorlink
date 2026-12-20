/* The Zstandard decoder of the frames of the replay (Image > Transfer: zstd (wasm)), for WebAssembly, without a C
 * library: the decompression of zstd 1.5.7 (lib/common, lib/decompress), and these few functions. Built by
 * dev/zstd_wasm/build.sh into static/app/vendor/zstd.wasm; used by static/app/replay/overlays.js.
 *
 *   zd_in(n)   a buffer of n bytes for the compressed frame (its address); the page writes it there
 *   zd_run(n)  decompress the n bytes of zd_in: the size of the result, or a negative number (-1: no content size
 *              in the frame, -2: no memory, -3: invalid data)
 *   zd_out()   the address of the result
 *
 * The heap only grows: the decoder context is made once, the two buffers are made again only when a larger frame
 * comes (the old one is lost; the largest frame of a page bounds it all). */
#define ZSTD_STATIC_LINKING_ONLY
#include <stddef.h>
#include <string.h>
#include "zstd.h"

extern unsigned char __heap_base;
static size_t heap_top = 0;

void *malloc(size_t n) {
    if (!heap_top) heap_top = (size_t)&__heap_base;
    size_t p = (heap_top + 15) & ~(size_t)15, end = p + n;
    size_t have = __builtin_wasm_memory_size(0) * 65536;
    if (end > have && __builtin_wasm_memory_grow(0, (end - have + 65535) / 65536) == (size_t)-1) return NULL;
    heap_top = end;
    return (void *)p;
}
void *calloc(size_t n, size_t s) { void *p = malloc(n * s); if (p) memset(p, 0, n * s); return p; }
void free(void *p) { (void)p; }

/* bulk memory: memory.copy and memory.fill, the size known at run time (the builtins would call these functions) */
void *memcpy(void *d, const void *s, size_t n) { __asm__ volatile("local.get %0\nlocal.get %1\nlocal.get %2\nmemory.copy 0, 0" :: "r"(d), "r"(s), "r"(n)); return d; }
void *memmove(void *d, const void *s, size_t n) { return memcpy(d, s, n); }   /* memory.copy handles an overlap */
void *memset(void *d, int c, size_t n) { __asm__ volatile("local.get %0\nlocal.get %1\nlocal.get %2\nmemory.fill 0" :: "r"(d), "r"(c), "r"(n)); return d; }
int memcmp(const void *a, const void *b, size_t n) {
    const unsigned char *x = a, *y = b;
    for (size_t i = 0; i < n; i++) if (x[i] != y[i]) return x[i] - y[i];
    return 0;
}

static ZSTD_DCtx *dctx;
static unsigned char *inb, *outb;
static size_t in_cap, out_cap;

__attribute__((export_name("zd_in"))) unsigned char *zd_in(size_t n) {
    if (n > in_cap) { inb = malloc(n); in_cap = inb ? n : 0; }
    return inb;
}
__attribute__((export_name("zd_out"))) unsigned char *zd_out(void) { return outb; }
__attribute__((export_name("zd_run"))) long zd_run(size_t n) {
    unsigned long long size = ZSTD_getFrameContentSize(inb, n);
    if (size == ZSTD_CONTENTSIZE_UNKNOWN || size == ZSTD_CONTENTSIZE_ERROR) return -1;
    if (size > out_cap) { outb = malloc(size); out_cap = outb ? size : 0; if (!outb) return -2; }
    if (!dctx && !(dctx = ZSTD_createDCtx())) return -2;
    size_t r = ZSTD_decompressDCtx(dctx, outb, out_cap, inb, n);
    return ZSTD_isError(r) ? -3 : (long)r;
}
