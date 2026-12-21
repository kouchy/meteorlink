// Writer of compressed raw segments, the `.binz` format version 1 of MeteorLink (lossless, one record per frame).
// The reference of the format is docs/segment-format.md of the dashboard; tools/segz.py there reads, checks and converts
// these files. Header only, no dependency on Pylon: basler_meteor_night.cpp and bin2binz.cpp include it.
//
// A file is: header (64 bytes) | one record per frame (16 bytes + payload) | index + footer, written by close().
// A file that was not closed (crash, power cut) stays readable: its records are walked from the start.
#pragma once

#include <cerrno>
#include <cstdint>
#include <cstring>
#include <string>
#include <vector>

#include <fcntl.h>
#include <unistd.h>
#include <zlib.h> // crc32

#ifdef HAVE_ZSTD
#include <zstd.h>
#endif
#ifdef HAVE_LZ4
// Declared here: the run-time library (liblz4.so.1) is enough, its development package is not needed.
extern "C" {
int LZ4_compressBound(int inputSize);
int LZ4_compress_fast(const char* src, char* dst, int srcSize, int dstCapacity, int acceleration);
}
#endif

namespace segz {

enum Codec : uint8_t { CODEC_NONE = 0, CODEC_ZSTD = 1, CODEC_LZ4 = 2 };
enum Transform : uint8_t { T_IDENTITY = 0, T_SPLIT12P = 1, T_BITSHUFFLE = 2 };

inline bool codec_from_name(const std::string& s, Codec& c) {
    if (s == "none") c = CODEC_NONE;
    else if (s == "zstd") c = CODEC_ZSTD;
    else if (s == "lz4") c = CODEC_LZ4;
    else return false;
    return true;
}

inline bool codec_available(Codec c) {
#ifdef HAVE_ZSTD
    if (c == CODEC_ZSTD) return true;
#endif
#ifdef HAVE_LZ4
    if (c == CODEC_LZ4) return true;
#endif
    return c == CODEC_NONE;
}

inline void put16(uint8_t* p, uint16_t v) { p[0] = (uint8_t)v; p[1] = (uint8_t)(v >> 8); }
inline void put32(uint8_t* p, uint32_t v) { for (int i = 0; i < 4; i++) p[i] = (uint8_t)(v >> (8 * i)); }
inline void put64(uint8_t* p, uint64_t v) { for (int i = 0; i < 8; i++) p[i] = (uint8_t)(v >> (8 * i)); }

// Transform 1. Every 3 bytes b0 b1 b2 of Mono12p hold 2 pixels (p0 = b0 | (b1 & 0x0F) << 8, p1 = b1 >> 4 | b2 << 4).
// Output: the 8 high bits of every pixel (2 bytes per triple), then the 4 low bits (1 byte per triple, p0 in the low
// nibble). n is a multiple of 3.
inline void split12p(const uint8_t* in, size_t n, uint8_t* out) {
    const size_t t = n / 3;
    uint8_t* hi = out;
    uint8_t* lo = out + 2 * t;
    for (size_t i = 0; i < t; i++) {
        const uint8_t b0 = in[3 * i], b1 = in[3 * i + 1], b2 = in[3 * i + 2];
        hi[2 * i] = (uint8_t)((b0 >> 4) | (b1 << 4)); // p0 >> 4
        hi[2 * i + 1] = b2;                           // p1 >> 4
        lo[i] = (uint8_t)((b0 & 0x0F) | (b1 & 0xF0));
    }
}

// Transform 2. Bit planes of the bytes: plane 0, plane 1, ... plane 7 (n / 8 bytes each), then the n % 8 last bytes
// unchanged. Bit k of byte q of plane b is bit b of input byte 8q + k.
inline void bitshuffle(const uint8_t* in, size_t n, uint8_t* out) {
    const size_t q = n / 8;
    for (size_t i = 0; i < q; i++) {
        uint64_t x;
        memcpy(&x, in + 8 * i, 8);
#if defined(__BYTE_ORDER__) && __BYTE_ORDER__ == __ORDER_BIG_ENDIAN__
        x = __builtin_bswap64(x);
#endif
        // 8x8 bit matrix transpose (Hacker's Delight 7-3): bit 8k+b <-> bit 8b+k
        uint64_t t;
        t = (x ^ (x >> 7)) & 0x00AA00AA00AA00AAULL;  x ^= t ^ (t << 7);
        t = (x ^ (x >> 14)) & 0x0000CCCC0000CCCCULL; x ^= t ^ (t << 14);
        t = (x ^ (x >> 28)) & 0x00000000F0F0F0F0ULL; x ^= t ^ (t << 28);
        for (int b = 0; b < 8; b++) out[b * q + i] = (uint8_t)(x >> (8 * b));
    }
    memcpy(out + 8 * q, in + 8 * q, n - 8 * q);
}

// What a writer picks when nothing is asked (as tools/segz.py): the split of Mono12p for zstd, the bit planes on top for
// lz4, which has no entropy coder.
inline uint8_t default_transform(Codec c, const std::string& pixel_format, size_t frame_bytes) {
    const uint8_t t = (pixel_format == "Mono12p" && frame_bytes % 3 == 0) ? T_SPLIT12P : T_IDENTITY;
    if (c == CODEC_LZ4) return t | T_BITSHUFFLE;
    return c == CODEC_ZSTD ? t : (uint8_t)T_IDENTITY;
}

class Writer {
  public:
    ~Writer() { abandon(); }

    const std::string& error() const { return err_; }
    bool is_open() const { return fd_ >= 0; }
    uint64_t frames() const { return offsets_.size(); }

    // Creates the file (never replaces one) and writes its header. level: zstd level or lz4 acceleration (0 = 1).
    bool open(const std::string& path, uint32_t width, uint32_t height, const std::string& pixel_format,
              size_t frame_bytes, Codec codec, int level) {
        abandon();
        if (!codec_available(codec)) return fail("this program was built without the codec asked");
        if (frame_bytes == 0 || frame_bytes > 0x7E000000u) return fail("frame size not supported");
        codec_ = codec;
        level_ = level > 0 ? level : 1;
        fb_ = frame_bytes;
        transform_ = default_transform(codec, pixel_format, frame_bytes);
        tmp1_.resize(transform_ ? fb_ : 0);
        tmp2_.resize(transform_ == (T_SPLIT12P | T_BITSHUFFLE) ? fb_ : 0);
        size_t bound = fb_;
#ifdef HAVE_ZSTD
        if (codec_ == CODEC_ZSTD) {
            bound = ZSTD_compressBound(fb_);
            if (!zc_) zc_ = ZSTD_createCCtx();
            if (!zc_) return fail("cannot create the zstd context");
        }
#endif
#ifdef HAVE_LZ4
        if (codec_ == CODEC_LZ4) bound = (size_t)LZ4_compressBound((int)fb_);
#endif
        rec_.resize(16 + bound);
        fd_ = ::open(path.c_str(), O_WRONLY | O_CREAT | O_EXCL, 0644);
        if (fd_ < 0) return fail(strerror(errno));
        uint8_t h[64] = {0};
        memcpy(h, "MLSEGZ\x1a\n", 8);
        put16(h + 8, 1);
        put16(h + 10, 64);
        h[12] = codec_;
        h[13] = transform_;
        h[14] = (uint8_t)(int8_t)(level_ > 127 ? 127 : level_);
        put32(h + 16, width);
        put32(h + 20, height);
        put32(h + 24, (uint32_t)fb_);
        strncpy((char*)h + 32, pixel_format.c_str(), 23);
        put32(h + 60, (uint32_t)crc32(0L, h, 60));
        pos_ = 0;
        offsets_.clear();
        if (!put(h, 64)) return false;
        return true;
    }

    // One frame of frame_bytes -> one record, in a single write (a reader never sees half a record header).
    bool write(const uint8_t* frame, size_t n) {
        if (fd_ < 0) return fail("no file open");
        if (n != fb_) return fail("frame of another size than the one of the file");
        const uint8_t* src = frame;
        if (transform_ & T_SPLIT12P) {
            split12p(src, fb_, tmp1_.data());
            src = tmp1_.data();
        }
        if (transform_ & T_BITSHUFFLE) {
            uint8_t* dst = (src == tmp1_.data()) ? tmp2_.data() : tmp1_.data();
            bitshuffle(src, fb_, dst);
            src = dst;
        }
        uint8_t* payload = rec_.data() + 16;
        size_t psize = 0;
        if (codec_ == CODEC_NONE) {
            memcpy(payload, src, fb_);
            psize = fb_;
        }
#ifdef HAVE_ZSTD
        if (codec_ == CODEC_ZSTD) {
            psize = ZSTD_compressCCtx(zc_, payload, rec_.size() - 16, src, fb_, level_);
            if (ZSTD_isError(psize)) return fail(std::string("zstd: ") + ZSTD_getErrorName(psize));
        }
#endif
#ifdef HAVE_LZ4
        if (codec_ == CODEC_LZ4) {
            const int r = LZ4_compress_fast((const char*)src, (char*)payload, (int)fb_, (int)(rec_.size() - 16), level_);
            if (r <= 0) return fail("lz4: compression failed");
            psize = (size_t)r;
        }
#endif
        memcpy(rec_.data(), "MLFR", 4);
        put32(rec_.data() + 4, (uint32_t)psize);
        put32(rec_.data() + 8, (uint32_t)crc32(0L, frame, (uInt)fb_)); // CRC of the ORIGINAL frame
        put32(rec_.data() + 12, (uint32_t)offsets_.size());
        const uint64_t at = pos_;
        if (!put(rec_.data(), 16 + psize)) return false;
        offsets_.push_back(at);
        last_ = 16 + psize;
        return true;
    }

    size_t last_record_bytes() const { return last_; }
    int fd() const { return fd_; }

    // Index + footer, then the file is closed. Returns false when they could not be written (the records stay valid).
    bool close() {
        if (fd_ < 0) return true;
        const size_t n = offsets_.size();
        std::vector<uint8_t> tail(8 + 8 * n + 32);
        memcpy(tail.data(), "MLSEGIDX", 8);
        for (size_t i = 0; i < n; i++) put64(tail.data() + 8 + 8 * i, offsets_[i]);
        uint8_t* f = tail.data() + 8 + 8 * n;
        put64(f, pos_);
        put64(f + 8, n);
        put32(f + 16, (uint32_t)crc32(0L, tail.data() + 8, (uInt)(8 * n)));
        put32(f + 20, 0);
        memcpy(f + 24, "MLSEGEND", 8);
        const bool ok = put(tail.data(), tail.size());
        if (fd_ >= 0) {
            ::close(fd_);
            fd_ = -1;
        }
        return ok;
    }

    // Closes the file as it is, without index: what a reader finds is a file "not closed", every record readable.
    void abandon() {
        if (fd_ >= 0) ::close(fd_);
        fd_ = -1;
#ifdef HAVE_ZSTD
        if (zc_ && !keep_ctx_) {
            ZSTD_freeCCtx(zc_);
            zc_ = nullptr;
        }
#endif
    }

    void keep_context(bool k) { keep_ctx_ = k; } // the same writer object serves every segment of a night

  private:
    bool fail(const std::string& m) {
        err_ = m;
        return false;
    }
    bool put(const uint8_t* p, size_t n) {
        while (n > 0) {
            const ssize_t w = ::write(fd_, p, n);
            if (w < 0) {
                if (errno == EINTR) continue;
                return fail(strerror(errno));
            }
            p += w;
            n -= (size_t)w;
            pos_ += (uint64_t)w;
        }
        return true;
    }

    int fd_ = -1;
    Codec codec_ = CODEC_NONE;
    uint8_t transform_ = 0;
    int level_ = 1;
    size_t fb_ = 0, last_ = 0;
    uint64_t pos_ = 0;
    bool keep_ctx_ = false;
    std::vector<uint64_t> offsets_;
    std::vector<uint8_t> tmp1_, tmp2_, rec_;
    std::string err_;
#ifdef HAVE_ZSTD
    ZSTD_CCtx* zc_ = nullptr;
#endif
};

} // namespace segz
