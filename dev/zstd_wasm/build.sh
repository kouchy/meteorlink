#!/usr/bin/env bash
# Builds static/app/vendor/zstd.wasm: the zstd decoder (zstd_wasm.c) for the replay, from the sources of zstd.
#   dev/zstd_wasm/build.sh <zstd-1.5.7 folder>     (the release archive of github.com/facebook/zstd, unpacked)
# Needs a clang that targets wasm32 and wasm-ld (Homebrew: llvm and lld). Nothing of zstd is kept in this repository
# but the result and its license (static/app/vendor/zstd.LICENSE).
set -eu
HERE="$(cd "$(dirname "$0")" && pwd)"
OUT="$HERE/../../static/app/vendor"
Z="${1:?the folder of the zstd sources (zstd-1.5.7)}/lib"
CLANG="${CLANG:-$(brew --prefix llvm 2>/dev/null)/bin/clang}"
LD="${WASM_LD:-$(command -v wasm-ld || echo "$(brew --prefix lld)/bin/wasm-ld")}"
"$CLANG" --target=wasm32 -O3 -flto -nostdlib -mbulk-memory -fno-builtin-memcmp \
    -isystem "$HERE/include" -I "$Z" -I "$Z/common" \
    -DZSTD_DISABLE_ASM -DZSTD_LEGACY_SUPPORT=0 -DZSTD_TRACE=0 -DDEBUGLEVEL=0 -DZSTD_NO_INTRINSICS -DXXH_NO_STDLIB \
    -fuse-ld="$LD" -Wl,--no-entry -Wl,--strip-all -Wl,--initial-memory=1048576 -Wl,--export-memory \
    -o "$OUT/zstd.wasm" "$HERE/zstd_wasm.c" \
    "$Z/common/entropy_common.c" "$Z/common/error_private.c" "$Z/common/fse_decompress.c" "$Z/common/zstd_common.c" \
    "$Z/common/xxhash.c" "$Z/decompress/huf_decompress.c" "$Z/decompress/zstd_ddict.c" \
    "$Z/decompress/zstd_decompress.c" "$Z/decompress/zstd_decompress_block.c"
cp "$Z/../LICENSE" "$OUT/zstd.LICENSE"
ls -l "$OUT/zstd.wasm"
