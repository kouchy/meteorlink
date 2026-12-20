/* malloc and the like for the zstd decoder: a heap that only grows, see zstd_wasm.c. */
#pragma once
#include <stddef.h>
void *malloc(size_t n);
void *calloc(size_t n, size_t s);
void free(void *p);
