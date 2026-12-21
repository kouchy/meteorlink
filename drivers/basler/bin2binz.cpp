// Compress a raw segment (seg_*.bin) into the .binz format with the writer of the acquisition program (segz.hpp).
// A test tool: the files are meant to be checked with `tools/segz.py verify --against` of the dashboard.
// Usage: bin2binz <in.bin> <out.binz> <width> <height> <pixel_format> <frame_bytes> <none|zstd|lz4> [level]
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <string>
#include <vector>

#include "segz.hpp"

int main(int argc, char** argv) {
    if (argc < 8) {
        fprintf(stderr, "Usage: %s <in.bin> <out.binz> <width> <height> <pixel_format> <frame_bytes> <none|zstd|lz4> [level]\n", argv[0]);
        return 2;
    }
    const size_t fb = strtoull(argv[6], nullptr, 10);
    segz::Codec codec;
    if (!segz::codec_from_name(argv[7], codec) || !segz::codec_available(codec)) {
        fprintf(stderr, "(EE) codec '%s' unknown or not built in\n", argv[7]);
        return 2;
    }
    FILE* in = fopen(argv[1], "rb");
    if (!in) {
        perror(argv[1]);
        return 1;
    }
    segz::Writer w;
    if (!w.open(argv[2], (uint32_t)atoi(argv[3]), (uint32_t)atoi(argv[4]), argv[5], fb, codec, argc > 8 ? atoi(argv[8]) : 1)) {
        fprintf(stderr, "(EE) %s: %s\n", argv[2], w.error().c_str());
        return 1;
    }
    std::vector<uint8_t> frame(fb);
    size_t raw = 0, packed = 0;
    double busy = 0;
    while (fread(frame.data(), 1, fb, in) == fb) {
        const auto t0 = std::chrono::steady_clock::now();
        if (!w.write(frame.data(), fb)) {
            fprintf(stderr, "(EE) %s\n", w.error().c_str());
            return 1;
        }
        busy += std::chrono::duration<double>(std::chrono::steady_clock::now() - t0).count();
        raw += fb;
        packed += w.last_record_bytes();
    }
    const unsigned long long n = w.frames();
    if (!w.close()) {
        fprintf(stderr, "(EE) %s\n", w.error().c_str());
        return 1;
    }
    printf("%llu frames, %.1f MB -> %.1f MB, ratio %.2f, %.0f MB/s (compression + write)\n", n, raw / 1e6, packed / 1e6,
           packed ? (double)raw / packed : 0.0, busy > 0 ? raw / 1e6 / busy : 0.0);
    return 0;
}
