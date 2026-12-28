// basler_meteor_night: whole-night acquisition for meteor observation.
//
// One process, three threads:
//   - grab thread (main):  Pylon grab loop, copies each frame into a pre-allocated RAM pool (never blocks on disk
//                          or on FMDT). Reconnects automatically if the camera is lost.
//   - disk thread:         writes the raw frames (camera pixel format, untouched) into time segments:
//                          seg_<UTC>.bin + seg_<UTC>.csv (docs/segment-format.md of MeteorLink).
//   - FMDT thread:         converts frames to 8-bit gray and writes them into a named pipe (FIFO) read by
//                          `fmdt-detect-* --vid-in-dec RAW-STREAM --vid-in-path <fifo>`. If FMDT is too slow, or
//                          stops reading without ending, its frames are dropped (the raw recording is never slowed
//                          down, and the RAM pool stays the disk's). If FMDT dies, the thread waits for a new reader
//                          on the FIFO (FMDT can be restarted during the night).
//
// Raw stream format sent to FMDT: 16-byte header ("FMDTRAW1", width u32 LE, height u32 LE) then width*height bytes
// per frame. The mapping between FMDT frame numbers and acquired frames is written in fmdt_index.csv.
//
// Timing: every frame gets the host UTC time (system clock, disciplined by GPS through gpsd + chrony) and the camera
// hardware timestamp. clock_sync.csv periodically pairs the camera clock with the host clock (TimestampLatch), so a
// precise UTC time can be recomputed for every frame in post-processing.

#include <pylon/PylonIncludes.h>

#include <algorithm>
#include <atomic>
#include <cerrno>
#include <cmath>
#include <chrono>
#include <condition_variable>
#include <csignal>
#include <cstdio>
#include <cstring>
#include <ctime>
#include <deque>
#include <fstream>
#include <iomanip>
#include <iostream>
#include <mutex>
#include <sstream>
#include <string>
#include <thread>
#include <vector>

#include <fcntl.h>
#include <poll.h>
#ifdef __linux__
#include <sched.h>
#endif
#include <sys/stat.h>
#include <sys/statvfs.h>
#include <unistd.h>

#include "segz.hpp"

using namespace Pylon;
using namespace std;
using sys_clock = chrono::system_clock;
using steady = chrono::steady_clock;

// ---------------------------------------------------------------------------------------------------------------- //
// Options
// ---------------------------------------------------------------------------------------------------------------- //

struct Options {
    string config;             // camera .pfs file
    string out_dir;            // output directory (on the external disk)
    string night_dir;          // the folder of a night, layout 2: the files go into its sub-folders (out_file)
    string serial;             // camera serial number (empty = first camera found)
    bool list = false;         // --list: the cameras pylon sees, as JSON, then exit (no camera opened)
    bool limits = false;       // --limits: the ranges of the camera (exposure, gain, black level), as JSON, then exit
    double duration_s = 0;     // 0 = no limit
    time_t until = 0;          // UTC stop time (0 = no limit)
    int segment_s = 60;        // duration of one raw segment
    string fifo;               // FIFO for FMDT (empty = no FMDT feed)
    int fmdt_shift = -1;       // right shift to convert to 8 bits (-1 = auto from pixel format)
    int fmdt_black = 0;        // black level subtracted before the shift
    bool fmdt_black_auto = false;    // measure the black level (median of the frame) instead of a fixed value
    double fmdt_black_period = 1;    // auto black level: seconds between two measurements
    int fmdt_black_offset = 0;       // auto black level: added to the measured median (raw units)
    // auto black level, adaptive noise margin (in gray8 levels): margin = max(0, sigma_gain * noise - noise_free)
    double fmdt_black_sigma = 2;     // noise multiplier
    double fmdt_black_noise_free = 8; // gray8 levels of margin "free" of charge (no margin while 2*noise <= 8)
    int fmdt_backlog = 50;     // max number of frames waiting for FMDT before dropping
    size_t ram_mb = 4096;      // size of the RAM frame pool
    double min_free_gb = 20;   // stop raw recording when the disk has less free space
    bool no_raw = false;       // do not record raw frames (FMDT only, for tests)
    string compress = "none";  // raw segments: none (seg_*.bin), zstd or lz4 (seg_*.binz, lossless)
    int compress_level = 1;    // zstd level or lz4 acceleration
    int status_s = 10;         // status line period
    bool segment_lines = true; // one log line per segment opened (--no-segment-lines: a preview, 2 s segments)
    // camera settings applied on top of the .pfs file (negative / empty = keep the .pfs or camera value)
    double exposure_us = -1;   // fixed exposure time (auto exposure is disabled)
    string gain;               // "max" or a value in dB (auto gain is disabled)
    double gamma = -1;         // gamma (1.0 = linear response, mandatory for photometry)
    double fps = -1;           // acquisition frame rate
    string pixel_format;       // e.g. Mono8, Mono12, Mono12p
    bool configure_only = false; // apply the settings, print them, save --save-pfs and exit
    string save_pfs;           // save the resulting camera configuration into this .pfs file
};

// What this program does beyond the files of contract 1 (docs/dev/camera-drivers.md, "check"), as drivers/common/
// mldriver.py names them: said by --help, where meteorlink-basler reads them, and written in session_*.json
static const char* const FEATURES[] = {"fmdt_run", "segment_lines"};

static void usage(const char* prog) {
    cerr << "Usage: " << prog << " [--config <cam.pfs>] --out-dir <dir> [options]\n"
         << "       " << prog << " --configure-only [--config <cam.pfs>] [camera settings] [--save-pfs <out.pfs>]\n"
         << "       " << prog << " --list    the cameras pylon sees (JSON on stdout; none is opened)\n"
         << "       " << prog << " --limits [--serial <SN>]   the ranges of the camera (JSON on stdout): it is opened,\n"
         << "                 nothing is written into it (the pixel format, changed to read the black level of each,\n"
         << "                 is put back)\n"
         << "Camera settings (applied after the .pfs file, auto exposure/gain are always disabled):\n"
         << "  --exposure-us <us>     Fixed exposure time in microseconds (e.g. 40000)\n"
         << "  --gain <dB|max>        Gain in dB, or 'max' for the maximum gain of the camera\n"
         << "  --gamma <g>            Gamma (1 = linear). Acquisition aborts if it cannot be applied\n"
         << "  --fps <f>              Acquisition frame rate\n"
         << "  --pixel-format <fmt>   Mono8, Mono12, Mono12p, ...\n"
         << "  --save-pfs <path>      Save the resulting camera configuration (.pfs)\n"
         << "Acquisition:\n"
         << "  --duration-min <m>     Stop after m minutes (default: until Ctrl+C / SIGTERM)\n"
         << "  --night-dir <dir>      Instead of --out-dir: the folder of a night, files in its sub-folders (layout 2\n"
         << "                         of MeteorLink): recording/ (segments), acquisition/ (session, summary), config/\n"
         << "                         (.pfs), time/ (clock_sync.csv), fmdt/live/ (fmdt_index.csv)\n"
         << "  --until <UTC>          Stop at this UTC time, format YYYY-mm-ddTHH:MM:SS\n"
         << "  --segment-s <s>        Raw segment duration in seconds [60]\n"
         << "  --fmdt-fifo <path>     Named pipe to feed FMDT (RAW-STREAM). Disabled if not set\n"
         << "  --fmdt-shift <n>       Right shift to get 8 bits (default: 0 Mono8, 2 Mono10, 4 Mono12, 8 Mono16)\n"
         << "  --fmdt-black <v|auto>  Black level subtracted before the shift, in raw units, or 'auto': median of\n"
         << "                         the frame (sky background), measured periodically and smoothed [0]\n"
         << "  --fmdt-black-period <s> Auto black level: seconds between two measurements [1]\n"
         << "  --fmdt-black-offset <v> Auto black level: raw units added to the measured median [0]\n"
         << "  --fmdt-black-sigma <a> Auto black level, adaptive noise margin above the median, in gray8 levels:\n"
         << "                         max(0, a * noise - b), noise = robust std of the background (1.4826 MAD).\n"
         << "                         No margin for a low noise, a margin growing with a high noise [2]\n"
         << "  --fmdt-black-noise-free <b> Auto black level: b of the adaptive margin formula, gray8 levels [8]\n"
         << "  --fmdt-backlog <n>     Max frames queued for FMDT before dropping [50]\n"
         << "  --ram-mb <MB>          RAM frame pool size [4096]\n"
         << "  --min-free-gb <GB>     Stop raw recording below this free space [20]\n"
         << "  --serial <sn>          Camera serial number (default: first camera)\n"
         << "  --no-raw               Do not record raw frames (FMDT feed only)\n"
         << "  --compress <codec>     Raw segments: none = seg_*.bin as always, zstd or lz4 = seg_*.binz, lossless,\n"
         << "                         one record per frame (format: docs/segment-format.md of the dashboard) [none]\n"
         << "  --compress-level <n>   zstd level (1 = fastest) or lz4 acceleration [1]\n"
         << "                         Codecs built in: none" << (segz::codec_available(segz::CODEC_ZSTD) ? " zstd" : "")
         << (segz::codec_available(segz::CODEC_LZ4) ? " lz4" : "") << "\n"
         << "  --status-s <s>         Status line period [10]\n"
         << "  --no-segment-lines     No log line \"(II) segment <file> first=<Frame_Index>\" per segment opened\n"
         << "Contract features:";
    for (const char* f : FEATURES) cerr << " " << f;
    cerr << "\n";
}

static time_t parse_utc(const string& s) {
    tm t = {};
    istringstream ss(s);
    ss >> get_time(&t, "%Y-%m-%dT%H:%M:%S");
    if (ss.fail()) return 0;
    return timegm(&t);
}

static bool parse_args(int argc, char** argv, Options& o) {
    for (int i = 1; i < argc; i++) {
        string a = argv[i];
        auto next = [&](void) -> string {
            if (i + 1 >= argc) throw runtime_error("missing value for " + a);
            return argv[++i];
        };
        if (a == "--config") o.config = next();
        else if (a == "--out-dir") o.out_dir = next();
        else if (a == "--night-dir") o.night_dir = next();
        else if (a == "--serial") o.serial = next();
        else if (a == "--duration-min") o.duration_s = stod(next()) * 60.0;
        else if (a == "--until") {
            string v = next();
            o.until = parse_utc(v);
            if (!o.until) throw runtime_error("invalid --until value: " + v);
        }
        else if (a == "--segment-s") o.segment_s = stoi(next());
        else if (a == "--fmdt-fifo") o.fifo = next();
        else if (a == "--fmdt-shift") o.fmdt_shift = stoi(next());
        else if (a == "--fmdt-black") {
            string v = next();
            if (v == "auto") o.fmdt_black_auto = true;
            else o.fmdt_black = stoi(v);
        }
        else if (a == "--fmdt-black-period") o.fmdt_black_period = stod(next());
        else if (a == "--fmdt-black-offset") o.fmdt_black_offset = stoi(next());
        else if (a == "--fmdt-black-sigma") o.fmdt_black_sigma = stod(next());
        else if (a == "--fmdt-black-noise-free") o.fmdt_black_noise_free = stod(next());
        else if (a == "--fmdt-backlog") o.fmdt_backlog = stoi(next());
        else if (a == "--ram-mb") o.ram_mb = stoul(next());
        else if (a == "--min-free-gb") o.min_free_gb = stod(next());
        else if (a == "--no-raw") o.no_raw = true;
        else if (a == "--compress") o.compress = next();
        else if (a == "--compress-level") o.compress_level = stoi(next());
        else if (a == "--status-s") o.status_s = stoi(next());
        else if (a == "--no-segment-lines") o.segment_lines = false;
        else if (a == "--exposure-us") o.exposure_us = stod(next());
        else if (a == "--gain") o.gain = next();
        else if (a == "--gamma") o.gamma = stod(next());
        else if (a == "--fps") o.fps = stod(next());
        else if (a == "--pixel-format") o.pixel_format = next();
        else if (a == "--configure-only") o.configure_only = true;
        else if (a == "--list") o.list = true;
        else if (a == "--limits") o.limits = true;
        else if (a == "--save-pfs") o.save_pfs = next();
        else if (a == "--help" || a == "-h") return false;
        else throw runtime_error("unknown option " + a);
    }
    if (!o.night_dir.empty()) {
        if (!o.out_dir.empty()) throw runtime_error("give --out-dir or --night-dir, not both");
        o.out_dir = o.night_dir + "/recording";
    }
    if (!o.configure_only && !o.list && !o.limits && o.out_dir.empty()) return false;
    if (!o.gain.empty() && o.gain != "max") stod(o.gain); // throws if not a number
    if (o.segment_s < 1 || o.fmdt_backlog < 1 || o.status_s < 1) throw runtime_error("invalid option value");
    return true;
}

// ---------------------------------------------------------------------------------------------------------------- //
// Helpers
// ---------------------------------------------------------------------------------------------------------------- //

static atomic<bool> g_stop(false);
static void on_signal(int) { g_stop = true; }
// SIGUSR1: close the FIFO so that FMDT gets EOF, ends cleanly (tracks written) and can be restarted with other
// settings; the acquisition goes on and the FMDT thread waits for the next reader
static atomic<bool> g_fmdt_restart(false);
static void on_sigusr1(int) { g_fmdt_restart = true; }

// "YYYYmmdd_HHMMSS.uuuuuu" (same format as the other basleracq tools)
static string fmt_ut(sys_clock::time_point tp) {
    auto us = chrono::duration_cast<chrono::microseconds>(tp.time_since_epoch()).count();
    time_t s = (time_t)(us / 1000000);
    tm bt;
    gmtime_r(&s, &bt);
    char buf[64];
    strftime(buf, sizeof(buf), "%Y%m%d_%H%M%S", &bt);
    char out[80];
    snprintf(out, sizeof(out), "%s.%06lld", buf, (long long)(us % 1000000));
    return out;
}

static string fmt_iso_now() {
    time_t s = time(nullptr);
    tm bt;
    gmtime_r(&s, &bt);
    char buf[32];
    strftime(buf, sizeof(buf), "%Y-%m-%dT%H:%M:%SZ", &bt);
    return buf;
}

static long long ns_since_epoch(sys_clock::time_point tp) {
    return chrono::duration_cast<chrono::nanoseconds>(tp.time_since_epoch()).count();
}

// mkdir -p: every missing folder of the path
static void mkdirs(const string& path) {
    for (size_t i = 1; i <= path.size(); i++)
        if (i == path.size() || path[i] == '/') mkdir(path.substr(0, i).c_str(), 0755);
}

// Where a file of the acquisition goes: with --night-dir, its folder of layout 2 of a night (docs/users/night-layout.md
// of MeteorLink), created when missing; else --out-dir, as before
static string out_file(const Options& o, const char* sub, const string& name) {
    if (o.night_dir.empty()) return o.out_dir + "/" + name;
    const string d = o.night_dir + "/" + sub;
    mkdirs(d);
    return d + "/" + name;
}

static double free_gb(const string& path) {
    struct statvfs st;
    if (statvfs(path.c_str(), &st) != 0) return -1;
    return (double)st.f_bavail * st.f_frsize / 1e9;
}

static bool write_all(int fd, const uint8_t* p, size_t n) {
    while (n) {
        ssize_t w = ::write(fd, p, n);
        if (w < 0) {
            if (errno == EINTR) continue;
            return false;
        }
        p += w;
        n -= (size_t)w;
    }
    return true;
}

// One line of the log, in one write: the log is a file opened for appending that the night runner writes too, and
// its readers count on whole lines (a status line, a segment announced)
static mutex g_log_mtx;
static void logline(const string& line) {
    lock_guard<mutex> lk(g_log_mtx);
    const char* p = line.data();
    size_t n = line.size();
    while (n) {
        ssize_t w = ::write(STDERR_FILENO, p, n);
        if (w < 0) {
            if (errno == EINTR) continue;
            return;
        }
        p += w;
        n -= (size_t)w;
    }
}
static void logmsg(const string& m) { logline("[" + fmt_iso_now() + "] " + m + "\n"); }
// a refusal of the options, before anything starts: no time, as always
static void refuse(const string& m) { logline("(EE) " + m + "\n"); }

// Try several GenICam node names (USB3 and GigE cameras do not use the same names)
static string node_value(GenApi::INodeMap& nm, initializer_list<const char*> names) {
    for (auto n : names) {
        GenApi::CValuePtr v(nm.GetNode(n));
        if (v.IsValid() && GenApi::IsReadable(v)) return string(v->ToString().c_str());
    }
    return "";
}

// The range of the first readable number node among `names`, as JSON {"min": a, "max": b[, "step": s]}; "" when none
static string node_range(GenApi::INodeMap& nm, initializer_list<const char*> names) {
    ostringstream js;
    js << setprecision(12);
    for (auto n : names) {
        GenApi::INode* node = nm.GetNode(n);
        if (!node || !GenApi::IsReadable(node)) continue;
        GenApi::CFloatPtr f(node);
        if (f.IsValid()) {
            js << "{\"min\": " << f->GetMin() << ", \"max\": " << f->GetMax();
            if (f->HasInc()) js << ", \"step\": " << f->GetInc();
            js << "}";
            return js.str();
        }
        GenApi::CIntegerPtr i(node);
        if (i.IsValid()) {
            js << "{\"min\": " << i->GetMin() << ", \"max\": " << i->GetMax() << ", \"step\": " << i->GetInc() << "}";
            return js.str();
        }
    }
    return "";
}

static string json_str(const string& s) {
    string r = "\"";
    for (char c : s) {
        if (c == '"' || c == '\\') r += '\\';
        if (static_cast<unsigned char>(c) < 0x20) {   // a control character: \u00XX
            char u[8];
            snprintf(u, sizeof u, "\\u%04x", static_cast<unsigned char>(c));
            r += u;
            continue;
        }
        r += c;
    }
    return r + "\"";
}

// ---------------------------------------------------------------------------------------------------------------- //
// Frame pool and queues
// ---------------------------------------------------------------------------------------------------------------- //

struct Slot {
    vector<uint8_t> data;
    size_t size = 0;
    long long index = 0;          // global frame index for the night (all camera sessions)
    long long block_id = 0;       // camera BlockID (frame counter, reset when the camera is reopened)
    unsigned long long cam_ts = 0; // camera timestamp (ticks, 1 tick = 1 ns on ace USB3)
    sys_clock::time_point ut;     // host UTC time when the frame was retrieved
    steady::time_point mono;
    EPixelType pixel_type = PixelType_Undefined;
    uint32_t width = 0, height = 0, padding_x = 0;
    atomic<int> refs{0};
};

class Pool {
public:
    void alloc(size_t n, size_t frame_bytes) {
        slots_ = vector<Slot>(n);
        for (size_t i = 0; i < n; i++) {
            slots_[i].data.assign(frame_bytes, 0); // touch the memory now, not during the night
            free_.push_back(i);
        }
    }
    Slot& operator[](size_t i) { return slots_[i]; }
    size_t size() const { return slots_.size(); }
    bool acquire(size_t& i) {
        lock_guard<mutex> lk(m_);
        if (free_.empty()) return false;
        i = free_.front();
        free_.pop_front();
        return true;
    }
    void release(size_t i) {
        if (slots_[i].refs.fetch_sub(1) == 1) {
            lock_guard<mutex> lk(m_);
            free_.push_back(i);
        }
    }
    size_t n_free() {
        lock_guard<mutex> lk(m_);
        return free_.size();
    }

private:
    vector<Slot> slots_;
    deque<size_t> free_;
    mutex m_;
};

class Queue {
public:
    void push(size_t i) {
        {
            lock_guard<mutex> lk(m_);
            q_.push_back(i);
        }
        cv_.notify_one();
    }
    // returns false when closed and empty
    bool pop(size_t& i, int timeout_ms = 200) {
        unique_lock<mutex> lk(m_);
        cv_.wait_for(lk, chrono::milliseconds(timeout_ms), [&] { return !q_.empty() || closed_; });
        if (q_.empty()) return !closed_ ? (i = SIZE_MAX, true) : false;
        i = q_.front();
        q_.pop_front();
        return true;
    }
    // pop the oldest element if the queue is longer than `max` (used to drop frames for FMDT)
    bool pop_if_longer(size_t max, size_t& i) {
        lock_guard<mutex> lk(m_);
        if (q_.size() <= max) return false;
        i = q_.front();
        q_.pop_front();
        return true;
    }
    size_t size() {
        lock_guard<mutex> lk(m_);
        return q_.size();
    }
    void close() {
        {
            lock_guard<mutex> lk(m_);
            closed_ = true;
        }
        cv_.notify_all();
    }
    bool closed() {
        lock_guard<mutex> lk(m_);
        return closed_;
    }

private:
    deque<size_t> q_;
    mutex m_;
    condition_variable cv_;
    bool closed_ = false;
};

// ---------------------------------------------------------------------------------------------------------------- //
// Statistics
// ---------------------------------------------------------------------------------------------------------------- //

struct Stats {
    atomic<long long> grabbed{0};         // frames successfully retrieved from the camera
    atomic<long long> grab_errors{0};     // incomplete / failed grab results
    atomic<long long> block_gaps{0};      // frames missing according to BlockID gaps
    atomic<long long> pool_overflow{0};   // frames lost because the RAM pool was full (disk too slow)
    atomic<long long> written{0};         // frames written to disk
    atomic<long long> bytes_written{0};   // bytes on the disk (after compression)
    atomic<long long> bytes_raw{0};       // the same frames before compression
    atomic<long long> raw_skipped{0};     // frames not written (raw disabled: disk full or write error)
    atomic<long long> fmdt_sent{0};
    atomic<long long> fmdt_dropped{0};    // dropped because FMDT is too slow
    atomic<long long> fmdt_offline{0};    // not sent because no FMDT process was reading the FIFO
    atomic<int> reconnects{0};
    atomic<bool> raw_enabled{true};
    atomic<bool> raw_paused{false}; // no segment is written for now: the disk is full; it starts again when it has room
    atomic<bool> fmdt_connected{false};
};

static Stats g_stats;

// ---------------------------------------------------------------------------------------------------------------- //
// Disk thread
// ---------------------------------------------------------------------------------------------------------------- //

// PFNC name of the pixel type, as the camera and session_*.json spell it. Written in the header of a compressed
// segment, where it also picks the transform (the split of Mono12p): never left to a library that may answer "".
static string pixel_name(EPixelType pt) {
    switch (pt) {
        case PixelType_Mono8: return "Mono8";
        case PixelType_Mono10: return "Mono10";
        case PixelType_Mono10p: return "Mono10p";
        case PixelType_Mono12: return "Mono12";
        case PixelType_Mono12p: return "Mono12p";
        case PixelType_Mono12packed: return "Mono12Packed";
        case PixelType_Mono16: return "Mono16";
        default: break;
    }
    const string n = string(CPixelTypeMapper::GetNameByPixelType(pt));
    return n.empty() ? "Unknown" : n;
}

// A core for the camera: METEORLINK_DEDICATED_CPUS ("2", or "2,6" for the two processors of one core), given by the
// night runner. The thread that takes the frames goes there before pylon starts, so that the threads of pylon, which it
// creates, are there too; the disk and FMDT threads go back to the processors this program was started on.
#ifdef __linux__
static cpu_set_t g_start_cpus;
static bool g_dedicated = false;

static void take_dedicated_core() {
    const char* list = getenv("METEORLINK_DEDICATED_CPUS");
    if (!list || !*list) return;
    cpu_set_t set;
    CPU_ZERO(&set);
    istringstream in(list);
    for (string s; getline(in, s, ',');) {
        const int c = atoi(s.c_str());
        if (c >= 0 && c < CPU_SETSIZE) CPU_SET(c, &set);
    }
    if (sched_getaffinity(0, sizeof(g_start_cpus), &g_start_cpus) == 0 && sched_setaffinity(0, sizeof(set), &set) == 0) {
        g_dedicated = true;
        logmsg(string("(II) frames taken on the processor ") + list + ", dedicated to this camera");
    } else
        logmsg(string("(WW) processor ") + list + " not taken: " + strerror(errno));
}

static void leave_dedicated_core() {
    if (g_dedicated && sched_setaffinity(0, sizeof(g_start_cpus), &g_start_cpus) != 0)
        logmsg(string("(WW) a thread stays on the processor of the camera: ") + strerror(errno));
}
#else
static void take_dedicated_core() {}
static void leave_dedicated_core() {}
#endif

static void disk_thread(const Options& o, Pool& pool, Queue& q) {
    leave_dedicated_core();
    int fd = -1;
    FILE* csv = nullptr;
    steady::time_point seg_start;
    string seg_name;
    // --compress: the frames go through this writer instead of fd (same segments, same .csv, extension .binz)
    segz::Codec codec = segz::CODEC_NONE;
    segz::codec_from_name(o.compress, codec); // checked in main()
    const bool packed = codec != segz::CODEC_NONE;
    const string ext = packed ? ".binz" : ".bin";
    segz::Writer zw;
    zw.keep_context(true);

    auto close_segment = [&]() {
        if (zw.is_open()) {
#ifdef __linux__
            const int zfd = dup(zw.fd()); // kept to flush and drop the pages once the index is written
#else
            const int zfd = -1;
#endif
            if (!zw.close()) logmsg("(WW) index of " + seg_name + ".binz not written: " + zw.error() +
                                    " (the frames are readable, 'tools/segz.py recover' rebuilds it)");
            if (zfd >= 0) {
#ifdef __linux__
                fdatasync(zfd);
                posix_fadvise(zfd, 0, 0, POSIX_FADV_DONTNEED);
#endif
                ::close(zfd);
            }
        }
        if (fd >= 0) {
#ifdef __linux__
            fdatasync(fd);
            posix_fadvise(fd, 0, 0, POSIX_FADV_DONTNEED); // do not fill the page cache with the whole night
#else
            fsync(fd);
#endif
            ::close(fd);
            fd = -1;
        }
        if (csv) {
            fclose(csv);
            csv = nullptr;
        }
    };

    // The guard of the disk: no segment is opened with less than min_free_gb free, and a write the disk refuses for
    // want of room closes the segment. The recording is then PAUSED, not stopped: the free space is asked again every
    // 10 s, and a new segment is opened once there is min_free_gb plus a margin, so that it does not start and pause
    // in turns. Any other error of the disk stops the recording until the end of the launch.
    const double resume_gb = o.min_free_gb + max(1.0, 0.1 * o.min_free_gb);
    auto next_check = chrono::steady_clock::now();
    long long seg_frames = 0; // the frames written in the segment that is open
    auto pause = [&](double fg, chrono::steady_clock::time_point mono) {
        ostringstream ss;
        ss << fixed << setprecision(1) << "(EE) only " << (fg < 0 ? 0.0 : fg) << " GB free on the output disk: RAW RECORDING "
           << "PAUSED (FMDT feed continues); it starts again once " << resume_gb << " GB are free";
        logmsg(ss.str());
        g_stats.raw_paused = true;
        next_check = mono + chrono::seconds(10);
    };

    size_t i;
    while (q.pop(i)) {
        if (i == SIZE_MAX) continue; // timeout
        Slot& s = pool[i];
        if (g_stats.raw_enabled && g_stats.raw_paused && s.mono >= next_check) {
            const double fg = free_gb(o.out_dir);
            if (fg < 0 || fg >= resume_gb) { // (a disk that cannot tell its room is tried: the write will say)
                ostringstream ss;
                if (fg >= 0) ss << fixed << setprecision(1) << "(II) " << fg << " GB free on the output disk: raw recording starts again";
                else ss << "(II) free space not told on the output disk: raw recording starts again";
                logmsg(ss.str());
                g_stats.raw_paused = false;
            } else {
                next_check = s.mono + chrono::seconds(10);
            }
        }
        if (g_stats.raw_enabled && !g_stats.raw_paused) {
            if ((fd < 0 && !zw.is_open()) || s.mono - seg_start >= chrono::seconds(o.segment_s)) {
                close_segment();
                double fg = free_gb(o.out_dir);
                if (fg >= 0 && fg < o.min_free_gb) {
                    pause(fg, s.mono);
                } else {
                    seg_name = o.out_dir + "/seg_" + fmt_ut(s.ut);
                    seg_frames = 0;
                    bool created;
                    errno = 0;
                    if (packed) {
                        // the whole slot (always frame_bytes): every record of a file has the same size once decoded
                        created = zw.open(seg_name + ext, s.width, s.height, pixel_name(s.pixel_type),
                                          s.data.size(), codec, o.compress_level);
                    } else {
                        fd = ::open((seg_name + ".bin").c_str(), O_WRONLY | O_CREAT | O_EXCL, 0644);
                        created = fd >= 0;
                    }
                    int cerr = created ? 0 : errno;
                    const string why = created ? "" : packed ? zw.error() : strerror(cerr);
                    csv = created ? fopen((seg_name + ".csv").c_str(), "w") : nullptr;
                    if (created && !csv) cerr = errno;
                    if (!created || !csv) {
                        if (cerr == ENOSPC || cerr == EDQUOT) {
                            // no room to create it: paused; nothing is left of a segment that was not announced
                            zw.abandon();
                            close_segment();
                            ::unlink((seg_name + ext).c_str());
                            ::unlink((seg_name + ".csv").c_str());
                            pause(free_gb(o.out_dir), s.mono);
                        } else {
                            logmsg("(EE) cannot create segment " + seg_name + ": " + (created ? strerror(cerr) : why));
                            close_segment();
                            g_stats.raw_enabled = false;
                        }
                    } else {
                        // a row is given to the system when it is written (no buffer kept here): the readers of a
                        // night being recorded, and the files left by a program that was killed, have every frame
                        // written so far (a power cut may still lose the last rows: nothing is synced row by row)
                        setvbuf(csv, nullptr, _IOLBF, BUFSIZ);
                        fprintf(csv, "Local_UT,Hardware_BlockID,Status,Frame_Index,Camera_Timestamp\n");
                        seg_start = s.mono;
                        // the segment opened, said once the pair before is closed: one line of the log, the word
                        // of this program on which segments are its own
                        if (o.segment_lines)
                            logmsg("(II) segment " + seg_name.substr(seg_name.rfind('/') + 1) + ext + " first=" +
                                   to_string(s.index));
                    }
                }
            }
            if (fd >= 0 || zw.is_open()) {
                errno = 0; // (a failure that sets none is never taken for a full disk)
                const bool ok = packed ? zw.write(s.data.data(), s.data.size()) : write_all(fd, s.data.data(), s.size);
                const int werr = ok ? 0 : errno;
                if (ok) {
                    seg_frames++;
                    fprintf(csv, "%s,%lld,OK,%lld,%llu\n", fmt_ut(s.ut).c_str(), s.block_id, s.index, s.cam_ts);
                    g_stats.written++;
                    g_stats.bytes_written += (long long)(packed ? zw.last_record_bytes() : s.size);
                    g_stats.bytes_raw += (long long)s.size;
                } else if (werr == ENOSPC || werr == EDQUOT) {
                    // the disk filled up under this segment (another program writes on it too)
                    logmsg("(EE) no room left for " + seg_name + ext + ": its last frame is not written");
                    zw.abandon();
                    // (not compressed: cut back to its whole frames, or its size would say nothing of them)
                    if (!packed && fd >= 0 && ftruncate(fd, (off_t)(seg_frames * (long long)s.size)) != 0) { /* left as it is */ }
                    close_segment();
                    pause(free_gb(o.out_dir), s.mono);
                    g_stats.raw_skipped++;
                } else {
                    logmsg("(EE) write error on " + seg_name + ext + ": " + (packed ? zw.error() : string(strerror(werr))) +
                           " -> RAW RECORDING STOPPED (FMDT feed continues)");
                    zw.abandon(); // no index after a failed write: the file says by itself that it is not complete
                    close_segment();
                    g_stats.raw_enabled = false;
                    g_stats.raw_skipped++;
                }
            } else {
                g_stats.raw_skipped++;
            }
        } else {
            g_stats.raw_skipped++;
        }
        pool.release(i);
    }
    close_segment();
}

// ---------------------------------------------------------------------------------------------------------------- //
// FMDT thread
// ---------------------------------------------------------------------------------------------------------------- //

static int auto_shift(EPixelType pt) {
    switch (pt) {
        case PixelType_Mono8: return 0;
        case PixelType_Mono10: return 2;
        case PixelType_Mono12:
        case PixelType_Mono12p:
        case PixelType_Mono12packed: return 4;
        case PixelType_Mono16: return 8;
        default: return -1;
    }
}

// Convert one frame to 8-bit gray: out = clamp((v - black) >> shift, 0, 255)
static bool to_gray8(const Slot& s, int shift, int black, vector<uint8_t>& out) {
    const uint32_t w = s.width, h = s.height;
    out.resize((size_t)w * h);
    const uint8_t* in = s.data.data();
    auto cv = [&](int v) -> uint8_t {
        v = (v - black) >> shift;
        return (uint8_t)(v < 0 ? 0 : (v > 255 ? 255 : v));
    };
    switch (s.pixel_type) {
        case PixelType_Mono8: {
            const size_t stride = w + s.padding_x;
            for (uint32_t y = 0; y < h; y++)
                for (uint32_t x = 0; x < w; x++) out[(size_t)y * w + x] = cv(in[y * stride + x]);
            return true;
        }
        case PixelType_Mono10:
        case PixelType_Mono12:
        case PixelType_Mono16: {
            const size_t stride = (size_t)w * 2 + s.padding_x;
            for (uint32_t y = 0; y < h; y++) {
                const uint8_t* r = in + y * stride;
                for (uint32_t x = 0; x < w; x++) out[(size_t)y * w + x] = cv(r[2 * x] | (r[2 * x + 1] << 8));
            }
            return true;
        }
        case PixelType_Mono12p:      // PFNC: p0 = b0 | (b1 & 0x0F) << 8, p1 = b1 >> 4 | b2 << 4
        case PixelType_Mono12packed: // GigE legacy: p0 = b0 << 4 | (b1 & 0x0F), p1 = b2 << 4 | b1 >> 4
        {
            const bool pfnc = s.pixel_type == PixelType_Mono12p;
            const size_t n = (size_t)w * h;
            if (s.padding_x) return false;
            for (size_t k = 0; k + 1 < n; k += 2) {
                const uint8_t* b = in + (k / 2) * 3;
                int p0 = pfnc ? (b[0] | ((b[1] & 0x0F) << 8)) : ((b[0] << 4) | (b[1] & 0x0F));
                int p1 = pfnc ? ((b[1] >> 4) | (b[2] << 4)) : ((b[2] << 4) | (b[1] >> 4));
                out[k] = cv(p0);
                out[k + 1] = cv(p1);
            }
            return (n % 2) == 0;
        }
        default: return false;
    }
}

// Raw value of pixel (x, y) in the camera pixel format (-1 if the format is not supported)
static int raw_pixel(const Slot& s, uint32_t x, uint32_t y) {
    const uint8_t* in = s.data.data();
    switch (s.pixel_type) {
        case PixelType_Mono8: return in[(size_t)y * (s.width + s.padding_x) + x];
        case PixelType_Mono10:
        case PixelType_Mono12:
        case PixelType_Mono16: {
            const uint8_t* r = in + (size_t)y * ((size_t)s.width * 2 + s.padding_x) + 2 * (size_t)x;
            return r[0] | (r[1] << 8);
        }
        case PixelType_Mono12p:
        case PixelType_Mono12packed: {
            if (s.padding_x) return -1;
            const size_t k = (size_t)y * s.width + x;
            const uint8_t* b = in + (k / 2) * 3;
            const bool pfnc = s.pixel_type == PixelType_Mono12p;
            if (k % 2 == 0) return pfnc ? (b[0] | ((b[1] & 0x0F) << 8)) : ((b[0] << 4) | (b[1] & 0x0F));
            return pfnc ? ((b[1] >> 4) | (b[2] << 4)) : ((b[2] << 4) | (b[1] >> 4));
        }
        default: return -1;
    }
}

// Sky background level: median of ~10000 pixels spread over the frame (stars, meteors and planes are too small to
// move it). Background noise: robust standard deviation 1.4826 * MAD (median absolute deviation) of the differences
// between horizontally adjacent pixels, divided by sqrt(2): the large-scale variations of the sky (horizon glow,
// Moon, vignetting) cancel out and do not inflate the noise estimate. Returns false if the format is not supported.
static bool measure_background(const Slot& s, int& median, double& sigma) {
    const size_t n = (size_t)s.width * s.height;
    const uint32_t step = max<uint32_t>(1, (uint32_t)sqrt((double)n / 10000.0));
    vector<int> v, d;
    v.reserve((s.width / step + 1) * (s.height / step + 1));
    d.reserve(v.capacity());
    for (uint32_t y = step / 2; y < s.height; y += step)
        for (uint32_t x = step / 2; x + 1 < s.width; x += step) {
            int p = raw_pixel(s, x, y), q = raw_pixel(s, x + 1, y);
            if (p < 0 || q < 0) return false;
            v.push_back(p);
            d.push_back(abs(q - p));
        }
    if (v.empty()) return false;
    nth_element(v.begin(), v.begin() + v.size() / 2, v.end());
    median = v[v.size() / 2];
    // the median of |q - p| is the MAD of the differences (their median is ~0)
    nth_element(d.begin(), d.begin() + d.size() / 2, d.end());
    sigma = 1.4826 * d[d.size() / 2] / sqrt(2.0);
    return true;
}

static atomic<int> g_fmdt_black(0);         // black level currently used for FMDT (status line)
static atomic<double> g_fmdt_bg_sigma(0.0); // measured background noise (status line)

// The run of FMDT the night runner announces in <fifo>.run just before it starts it (a whole number, from 1); 0 when
// nothing announces one: a driver started by hand, a runner of before
static int announced_run(const string& fifo) {
    ifstream f(fifo + ".run");
    long v = 0;
    if (!(f >> v) || v < 1 || v > 1000000000L) return 0;
    return (int)v;
}

static const int FMDT_HOLD_S = 300;   // after a restart of FMDT, the run announced by the runner is waited for: said once after this long
static const int FIFO_SLICE_MS = 200; // a full FIFO is waited for in slices of this long
static const int FIFO_STUCK_S = 30;   // a reader that took nothing for this long is said stuck, once
static const int FIFO_STOP_S = 2;     // when FMDT restarts or the acquisition stops, a reader that took nothing for this long is left
static const int FIFO_STOP_MAX_S = 10; // ...and a slow one gets what waits for it this long at most (as mldriver.py)

static void fmdt_thread(const Options& o, Pool& pool, Queue& q) {
    leave_dedicated_core();
    int fd = -1;
    int session = 0;
    int held = 0;                     // after a restart: the session that was closed, while its successor is waited for
    auto hold_said = steady::now();
    bool hold_tell = false;
    long long fmdt_frame = 0;
    uint32_t hdr_w = 0, hdr_h = 0;
    vector<uint8_t> gray;
    bool warned_fmt = false;
    auto last_try = steady::now() - chrono::seconds(10);

    FILE* idx = fopen(out_file(o, "fmdt/live", "fmdt_index.csv").c_str(), "a");
    if (idx) {
        setvbuf(idx, nullptr, _IOLBF, BUFSIZ); // a row is given to the system when it is written, as those of a segment
        fprintf(idx, "FMDT_Session,FMDT_Frame,Frame_Index,Hardware_BlockID,Local_UT,Camera_Timestamp,FMDT_Black\n");
    }

    // black level: fixed, or measured on the frames and smoothed (exponential moving average)
    int black = o.fmdt_black;
    double black_smooth = -1;
    auto last_black = steady::now() - chrono::hours(1);
    g_fmdt_black = black;

    // drop the oldest frames if FMDT does not keep up
    auto drop_late = [&]() {
        size_t d;
        while (q.pop_if_longer((size_t)o.fmdt_backlog, d)) {
            g_stats.fmdt_dropped++;
            pool.release(d);
        }
    };
    // the FIFO was just closed for a restart of FMDT: when it may be opened again. The runner announces the next run
    // once the old one has ended: waited for, whatever the time FMDT takes to end. Without a runner that announces, a
    // fixed wait as before
    auto restart_asked = [&]() {
        logmsg("(II) FMDT restart requested (SIGUSR1): FIFO closed, waiting for a new reader");
        if (announced_run(o.fifo) > 0) {
            held = session;
            hold_said = steady::now() + chrono::seconds(FMDT_HOLD_S);
            hold_tell = true;
            last_try = steady::now() - chrono::seconds(10);
        } else {
            last_try = steady::now() + chrono::milliseconds(1500);
        }
    };
    // Bytes into the FIFO, which stays non-blocking: a reader that stops reading without ending (FMDT stuck) must hold
    // neither this thread nor the frames waiting behind it, each of which has a place of the RAM pool the disk needs.
    // While the FIFO is full the wait is cut in slices: the frames FMDT does not take are dropped as always, and a
    // restart or a stop asked meanwhile is seen. 1: written; 0: given up on a reader that takes nothing (a restart is
    // asked, or the acquisition stops), part of a frame may be in the FIFO, which must be closed; -1: error, the
    // reader is gone (errno)
    auto last_taken = steady::now(); // when the reader last took bytes
    bool stuck_said = false;
    bool stopping = false;           // the acquisition stops (the queue is closed), since stop_seen
    auto stop_seen = steady::now();
    auto write_fifo = [&](const uint8_t* p, size_t n) -> int {
        while (n) {
            const ssize_t w = ::write(fd, p, n);
            if (w > 0) {
                p += w;
                n -= (size_t)w;
                last_taken = steady::now();
                if (stuck_said) {
                    stuck_said = false;
                    logmsg("(II) FMDT takes frames again");
                }
                continue;
            }
            if (w < 0 && errno == EINTR) continue;
            if (w < 0 && errno != EAGAIN && errno != EWOULDBLOCK) return -1;
            struct pollfd pf = {fd, POLLOUT, 0};
            poll(&pf, 1, FIFO_SLICE_MS);
            drop_late();
            const auto waited = steady::now() - last_taken;
            // a restart of FMDT is asked: a reader that still takes bytes gets this frame to its end, as always (FMDT
            // ends on a whole frame, and no frame is counted as dropped); one that takes nothing is not waited for
            if (g_fmdt_restart && waited >= chrono::seconds(FIFO_STOP_S)) return 0;
            if (q.closed()) {   // the acquisition stops: FMDT gets the frames that wait, not for long
                if (!stopping) {
                    stopping = true;
                    stop_seen = steady::now();
                }
                if (waited >= chrono::seconds(FIFO_STOP_S) ||
                    steady::now() - stop_seen >= chrono::seconds(FIFO_STOP_MAX_S))
                    return 0;
            }
            if (!stuck_said && waited >= chrono::seconds(FIFO_STUCK_S)) {
                stuck_said = true;
                logmsg("(WW) FMDT has taken no frame for " + to_string(FIFO_STUCK_S) +
                       " s (stuck?): its frames are dropped, the recording goes on");
            }
        }
        return 1;
    };

    size_t i;
    while (q.pop(i)) {
        if (i == SIZE_MAX) continue;
        drop_late();
        Slot& s = pool[i];

        // FMDT restart requested (SIGUSR1): close our end so that FMDT sees EOF. Do not reconnect for a while: the
        // old FMDT process still has the FIFO open until it exits, and reopening too early would make it read the
        // new stream (header included) instead of EOF
        if (g_fmdt_restart.exchange(false) && fd >= 0) {
            ::close(fd);
            fd = -1;
            g_stats.fmdt_connected = false;
            restart_asked();
        }

        // (re)connect to the FIFO without blocking: open() fails with ENXIO while no reader is there. Not while the
        // acquisition stops: what is left of the queue is for nobody
        if (fd < 0 && !q.closed() && steady::now() - last_try > chrono::milliseconds(held ? 100 : 500)) {
            last_try = steady::now();
            int run = announced_run(o.fifo);
            // never the FIFO again while the run that ends is the one announced, however long: its reader may still
            // hold it, and a session given to it would shift every session after it. The runner ends an FMDT that
            // does not end; without the file any more (the runner could not write it), as before
            const bool wait = held > 0 && run > 0 && run <= held;
            if (wait && hold_tell && steady::now() >= hold_said) {
                hold_tell = false;
                logmsg("(II) no new FMDT run announced " + to_string(FMDT_HOLD_S) +
                       " s after the restart (FMDT stopped, or slow to end): still waited for");
            }
            if (!wait) {
                held = 0;
                fd = ::open(o.fifo.c_str(), O_WRONLY | O_NONBLOCK);
            }
            if (fd >= 0) {
#ifdef F_SETPIPE_SZ
                fcntl(fd, F_SETPIPE_SZ, 1 << 20);
#endif
                last_taken = steady::now();
                stuck_said = false;
                hdr_w = s.width;
                hdr_h = s.height;
                uint8_t hdr[16] = {'F', 'M', 'D', 'T', 'R', 'A', 'W', '1'};
                for (int b = 0; b < 4; b++) {
                    hdr[8 + b] = (uint8_t)(hdr_w >> (8 * b));
                    hdr[12 + b] = (uint8_t)(hdr_h >> (8 * b));
                }
                const int hdr_sent = write_fifo(hdr, sizeof(hdr));
                if (hdr_sent == 1) {
                    // the session is the run of FMDT when the runner tells it: the Viewer places the tracks of run N
                    // with the frames of session N, also after a run that ended before it read anything. Read again
                    // now: the reader that just took the FIFO was announced before it started
                    run = announced_run(o.fifo);
                    session = run > session ? run : session + 1;
                    fmdt_frame = 0;
                    g_stats.fmdt_connected = true;
                    logmsg("(II) FMDT connected on " + o.fifo + " (session " + to_string(session) + ")");
                } else {
                    ::close(fd);
                    fd = -1;
                    // 16 bytes only wait in a FIFO that is full: the reader of before still holds it, stuck. A
                    // restart, or the end, was asked meanwhile
                    if (hdr_sent == 0 && g_fmdt_restart.exchange(false)) restart_asked();
                }
            }
        }

        if (o.fmdt_black_auto && steady::now() - last_black >= chrono::duration<double>(o.fmdt_black_period)) {
            last_black = steady::now();
            int m;
            double sig;
            if (measure_background(s, m, sig)) {
                // adaptive margin computed in gray8 levels, converted back to raw units with the 12 -> 8 bits shift
                const int sh = max(0, o.fmdt_shift >= 0 ? o.fmdt_shift : auto_shift(s.pixel_type));
                const double unit = (double)(1 << sh);
                const double margin = max(0.0, o.fmdt_black_sigma * sig / unit - o.fmdt_black_noise_free) * unit;
                const double target = (double)m + o.fmdt_black_offset + margin;
                g_fmdt_bg_sigma = sig;
                const bool first = black_smooth < 0;
                black_smooth = first ? target : 0.5 * black_smooth + 0.5 * target;
                black = max(0, (int)lround(black_smooth));
                g_fmdt_black = black;
                if (first)
                    logmsg("(II) FMDT auto black level: median=" + to_string(m) + " noise=" + to_string(sig) +
                           " -> black=" + to_string(black));
            }
        }

        if (fd >= 0) {
            int shift = o.fmdt_shift >= 0 ? o.fmdt_shift : auto_shift(s.pixel_type);
            if (shift < 0 || s.width != hdr_w || s.height != hdr_h || !to_gray8(s, shift, black, gray)) {
                if (!warned_fmt) logmsg("(EE) frame format not supported for FMDT conversion (pixel type or size)");
                warned_fmt = true;
                g_stats.fmdt_offline++;
            } else {
                const int sent = write_fifo(gray.data(), gray.size());
                if (sent == 1) {
                    if (idx)
                        fprintf(idx, "%d,%lld,%lld,%lld,%s,%llu,%d\n", session, fmdt_frame, s.index, s.block_id,
                                fmt_ut(s.ut).c_str(), s.cam_ts, black);
                    fmdt_frame++;
                    g_stats.fmdt_sent++;
                } else {
                    if (sent < 0)
                        logmsg(string("(WW) FMDT pipe closed (") + strerror(errno) + "), waiting for a new reader");
                    ::close(fd);
                    fd = -1;
                    g_stats.fmdt_connected = false;
                    if (sent < 0) {
                        g_stats.fmdt_offline++;
                    } else {   // given up on a reader that takes nothing: this frame is one more it did not get
                        g_stats.fmdt_dropped++;
                        if (g_fmdt_restart.exchange(false)) restart_asked();
                        else logmsg("(WW) FMDT does not take its last frames while the acquisition stops: FIFO closed");
                    }
                }
            }
        } else {
            g_stats.fmdt_offline++;
        }
        pool.release(i);
    }
    if (fd >= 0) ::close(fd); // FMDT sees EOF, finishes and writes its tracks
    if (idx) fclose(idx);
}

// ---------------------------------------------------------------------------------------------------------------- //
// Camera helpers
// ---------------------------------------------------------------------------------------------------------------- //

// Pair the camera clock with the host clock (UTC). Works on ace USB3 and GigE cameras.
static void clock_sync(CInstantCamera& cam, FILE* f) {
    if (!f) return;
    GenApi::INodeMap& nm = cam.GetNodeMap();
    GenApi::CCommandPtr latch(nm.GetNode("TimestampLatch"));
    GenApi::CIntegerPtr value(nm.GetNode("TimestampLatchValue"));
    if (!latch.IsValid() || !value.IsValid()) {
        latch = nm.GetNode("GevTimestampControlLatch");
        value = nm.GetNode("GevTimestampValue");
    }
    if (!latch.IsValid() || !value.IsValid() || !GenApi::IsWritable(latch)) return;
    try {
        auto t0 = sys_clock::now();
        latch->Execute();
        auto t1 = sys_clock::now();
        long long v = (long long)value->GetValue();
        fprintf(f, "%lld,%lld,%lld\n", ns_since_epoch(t0), ns_since_epoch(t1), v);
        fflush(f);
    } catch (const GenericException& e) {
        logmsg(string("(WW) timestamp latch failed: ") + e.GetDescription());
    }
}

// Write the first writable node among `names` (float or integer node). Returns the name used, or "".
static string set_number(GenApi::INodeMap& nm, initializer_list<const char*> names, double v, bool use_max = false) {
    for (auto n : names) {
        GenApi::INode* node = nm.GetNode(n);
        if (!node || !GenApi::IsWritable(node)) continue;
        GenApi::CFloatPtr f(node);
        if (f.IsValid()) {
            double x = use_max ? f->GetMax() : min(max(v, f->GetMin()), f->GetMax());
            if (!use_max && x != v) logmsg("(WW) " + string(n) + " clamped to " + to_string(x));
            f->SetValue(x);
            return n;
        }
        GenApi::CIntegerPtr i(node);
        if (i.IsValid()) {
            int64_t x = use_max ? i->GetMax() : min<int64_t>(max<int64_t>((int64_t)v, i->GetMin()), i->GetMax());
            i->SetValue(x - (x - i->GetMin()) % max<int64_t>(1, i->GetInc()));
            return n;
        }
    }
    return "";
}

static bool set_enum(GenApi::INodeMap& nm, const char* name, const char* value) {
    GenApi::CEnumerationPtr e(nm.GetNode(name));
    if (!e.IsValid() || !GenApi::IsWritable(e)) return false;
    GenApi::CEnumEntryPtr entry(e->GetEntryByName(value));
    if (!entry.IsValid() || !GenApi::IsAvailable(entry)) return false;
    e->FromString(value);
    return true;
}

static bool set_bool(GenApi::INodeMap& nm, const char* name, bool value) {
    GenApi::CBooleanPtr b(nm.GetNode(name));
    if (!b.IsValid() || !GenApi::IsWritable(b)) return false;
    b->SetValue(value);
    return true;
}

// Apply the command line camera settings (works on ace USB3 and ace GigE node names). Throws on a fatal problem.
static void apply_settings(CInstantCamera& cam, const Options& o) {
    GenApi::INodeMap& nm = cam.GetNodeMap();
    set_enum(nm, "ExposureAuto", "Off");
    set_enum(nm, "GainAuto", "Off");
    set_enum(nm, "ExposureMode", "Timed");
    if (!o.pixel_format.empty() && !set_enum(nm, "PixelFormat", o.pixel_format.c_str()))
        throw runtime_error("cannot set PixelFormat=" + o.pixel_format);
    if (o.exposure_us > 0) {
        set_enum(nm, "ExposureTimeMode", "Standard");
        if (set_number(nm, {"ExposureTime", "ExposureTimeAbs"}, o.exposure_us).empty())
            throw runtime_error("cannot set the exposure time");
    }
    if (!o.gain.empty()) {
        set_enum(nm, "GainSelector", "All");
        bool use_max = o.gain == "max";
        string used = set_number(nm, {"Gain", "GainAbs", "GainRaw"}, use_max ? 0 : stod(o.gain), use_max);
        if (used.empty()) throw runtime_error("cannot set the gain");
        if (used == "GainRaw" && !use_max) logmsg("(WW) this camera only has GainRaw: --gain is in raw units");
    }
    if (o.gamma > 0) {
        bool done = false;
        if (set_bool(nm, "GammaEnable", true)) set_enum(nm, "GammaSelector", "User"); // ace GigE
        GenApi::CFloatPtr g(nm.GetNode("Gamma"));
        if (g.IsValid() && GenApi::IsWritable(g)) {
            g->SetValue(o.gamma);
            done = fabs(g->GetValue() - o.gamma) < 1e-3;
        }
        if (!done && o.gamma == 1.0) { // no writable Gamma node: linear if gamma correction is off
            GenApi::CBooleanPtr ge(nm.GetNode("GammaEnable"));
            done = !g.IsValid() && (!ge.IsValid() || (set_bool(nm, "GammaEnable", false) && !ge->GetValue()));
        }
        if (done && !g.IsValid()) logmsg("(WW) this camera has no Gamma node: its response is assumed to be linear");
        if (!done) throw runtime_error("cannot set Gamma=" + to_string(o.gamma));
    }
    if (o.fps > 0) {
        set_bool(nm, "AcquisitionFrameRateEnable", true);
        if (set_number(nm, {"AcquisitionFrameRate", "AcquisitionFrameRateAbs"}, o.fps).empty())
            throw runtime_error("cannot set the frame rate");
    }
}

static void print_settings(CInstantCamera& cam) {
    GenApi::INodeMap& nm = cam.GetNodeMap();
    ostringstream ss;
    ss << "(II) camera settings: " << cam.GetDeviceInfo().GetModelName() << " SN "
       << cam.GetDeviceInfo().GetSerialNumber() << " | " << node_value(nm, {"Width"}) << "x"
       << node_value(nm, {"Height"}) << " " << node_value(nm, {"PixelFormat"})
       << " | exposure=" << node_value(nm, {"ExposureTime", "ExposureTimeAbs"}) << " us (auto "
       << node_value(nm, {"ExposureAuto"}) << ") | gain=" << node_value(nm, {"Gain", "GainAbs", "GainRaw"})
       << " (auto " << node_value(nm, {"GainAuto"}) << ") | gamma=" << node_value(nm, {"Gamma"})
       << " (enable=" << node_value(nm, {"GammaEnable"}) << ") | fps=" << node_value(nm, {"AcquisitionFrameRate", "AcquisitionFrameRateAbs"})
       << " (resulting " << node_value(nm, {"ResultingFrameRate", "ResultingFrameRateAbs"}) << ")";
    logmsg(ss.str());
}

static void configure_camera(CInstantCamera& cam, const Options& o) {
    if (!o.config.empty()) CFeaturePersistence::Load(o.config.c_str(), &cam.GetNodeMap(), true);
    apply_settings(cam, o);
    print_settings(cam);
}

static IPylonDevice* create_device(const Options& o) {
    CTlFactory& tl = CTlFactory::GetInstance();
    if (o.serial.empty()) return tl.CreateFirstDevice();
    CDeviceInfo di;
    di.SetSerialNumber(o.serial.c_str());
    return tl.CreateFirstDevice(di);
}

static void write_session_json(const Options& o, CInstantCamera& cam, size_t frame_bytes, size_t pool_slots) {
    GenApi::INodeMap& nm = cam.GetNodeMap();
    ofstream j(out_file(o, "acquisition", "session_" + fmt_ut(sys_clock::now()) + ".json"));
    // the pylon camera emulator gives test patterns or files, not observations
    const bool emulator = string(cam.GetDeviceInfo().GetDeviceClass().c_str()) == "BaslerCamEmu";
    j << "{\n"
      << "  \"start_utc\": " << json_str(fmt_iso_now()) << ",\n"
      << "  \"driver\": \"basler\",\n"
      << "  \"driver_contract\": 1,\n"
      << "  \"driver_features\": [";
    bool first_feature = true;   // (those in effect in this session: no segment line with --no-segment-lines)
    for (const char* f : FEATURES) {
        if (!o.segment_lines && string(f) == "segment_lines") continue;
        j << (first_feature ? "" : ", ") << json_str(f);
        first_feature = false;
    }
    j << "],\n"
      << "  \"camera_id\": " << json_str(cam.GetDeviceInfo().GetSerialNumber().c_str()) << ",\n"
      << "  \"camera_model\": " << json_str(cam.GetDeviceInfo().GetModelName().c_str()) << ",\n"
      << "  \"camera_serial\": " << json_str(cam.GetDeviceInfo().GetSerialNumber().c_str()) << ",\n"
      << "  \"simulated\": " << (emulator ? "true" : "false") << ",\n"
      << "  \"timestamp_source\": \"camera\",\n"
      // layout 2: a path of the night, relative to it; else the file given, as before
      << "  \"config\": " << json_str(o.night_dir.empty() || o.config.empty() ? o.config : "config/camera_config.pfs")
      << ",\n"
      << "  \"width\": " << json_str(node_value(nm, {"Width"})) << ",\n"
      << "  \"height\": " << json_str(node_value(nm, {"Height"})) << ",\n"
      << "  \"pixel_format\": " << json_str(node_value(nm, {"PixelFormat"})) << ",\n"
      << "  \"frame_bytes\": " << frame_bytes << ",\n"
      << "  \"exposure_us\": " << json_str(node_value(nm, {"ExposureTime", "ExposureTimeAbs"})) << ",\n"
      << "  \"gain\": " << json_str(node_value(nm, {"Gain", "GainAbs", "GainRaw"})) << ",\n"
      << "  \"gamma\": " << json_str(node_value(nm, {"Gamma"})) << ",\n"
      << "  \"gamma_enable\": " << json_str(node_value(nm, {"GammaEnable"})) << ",\n"
      << "  \"frame_rate\": " << json_str(node_value(nm, {"AcquisitionFrameRate", "AcquisitionFrameRateAbs"}))
      << ",\n"
      << "  \"resulting_frame_rate\": " << json_str(node_value(nm, {"ResultingFrameRate", "ResultingFrameRateAbs"}))
      << ",\n"
      << "  \"timestamp_tick_frequency\": "
      << json_str(node_value(nm, {"GevTimestampTickFrequency"}).empty() ? "1000000000 (assumed, ns ticks)"
                                                                        : node_value(nm, {"GevTimestampTickFrequency"}))
      << ",\n"
      << "  \"segment_s\": " << o.segment_s << ",\n"
      << "  \"compression\": " << json_str(o.compress) << ",\n"
      << "  \"compression_level\": " << o.compress_level << ",\n"
      << "  \"fmdt_fifo\": " << json_str(o.night_dir.empty() ? o.fifo : "") << ",\n"
      << "  \"fmdt_feed\": " << (o.fifo.empty() ? "false" : "true") << ",\n"
      << "  \"fmdt_shift\": " << o.fmdt_shift << ",\n"
      << "  \"fmdt_black\": " << (o.fmdt_black_auto ? json_str("auto") : to_string(o.fmdt_black)) << ",\n"
      << "  \"fmdt_black_offset\": " << o.fmdt_black_offset << ",\n"
      << "  \"fmdt_black_period_s\": " << o.fmdt_black_period << ",\n"
      << "  \"fmdt_black_sigma\": " << o.fmdt_black_sigma << ",\n"
      << "  \"fmdt_black_noise_free\": " << o.fmdt_black_noise_free << ",\n"
      << "  \"ram_pool_frames\": " << pool_slots << "\n"
      << "}\n";
}

// ---------------------------------------------------------------------------------------------------------------- //
// Main
// ---------------------------------------------------------------------------------------------------------------- //

int main(int argc, char** argv) {
    Options o;
    try {
        if (!parse_args(argc, argv, o)) {
            usage(argv[0]);
            return 1;
        }
    } catch (const exception& e) {
        refuse(e.what());
        usage(argv[0]);
        return 1;
    }

    {   // refused before the camera is opened: a night must not start with a codec it cannot write
        segz::Codec c;
        if (!segz::codec_from_name(o.compress, c)) {
            refuse("--compress " + o.compress + ": unknown codec (none, zstd, lz4)");
            return 1;
        }
        if (!segz::codec_available(c)) {
            refuse("--compress " + o.compress + ": this program was built without it (libzstd-dev / liblz4 "
                   "missing when 'make' ran)");
            return 1;
        }
        if (o.compress_level < 1 || o.compress_level > 19) {
            refuse("--compress-level " + to_string(o.compress_level) + ": 1 to 19");
            return 1;
        }
    }

    if (o.list) {   // enumeration only: no camera is opened (a camera recording in another process is not disturbed)
        PylonInitialize();
        int r = 0;
        try {
            DeviceInfoList_t devices;
            CTlFactory::GetInstance().EnumerateDevices(devices);
            cout << "{\"cameras\": [";
            for (size_t i = 0; i < devices.size(); i++) {
                const CDeviceInfo& d = devices[i];
                cout << (i ? ",\n  " : "\n  ") << "{\"serial\": " << json_str(d.GetSerialNumber().c_str())
                     << ", \"model\": " << json_str(d.GetModelName().c_str())
                     << ", \"vendor\": " << json_str(d.GetVendorName().c_str())
                     << ", \"device_class\": " << json_str(d.GetDeviceClass().c_str())
                     << ", \"user_name\": " << json_str(d.GetUserDefinedName().c_str())
                     << ", \"full_name\": " << json_str(d.GetFullName().c_str()) << "}";
            }
            cout << "\n]}" << endl;
        } catch (const GenericException& e) {
            logmsg(string("(EE) ") + e.GetDescription());
            r = 1;
        }
        PylonTerminate();
        return r;
    }

    if (o.limits) {   // the camera is opened to read its ranges; nothing is written into it but the pixel format, put back
        PylonInitialize();
        int r = 0;
        try {
            CInstantCamera cam(create_device(o));
            cam.Open();
            GenApi::INodeMap& nm = cam.GetNodeMap();
            ostringstream js;
            js << "{\"serial\": " << json_str(cam.GetDeviceInfo().GetSerialNumber().c_str())
               << ", \"model\": " << json_str(cam.GetDeviceInfo().GetModelName().c_str())
               << ", \"pixel_format\": " << json_str(node_value(nm, {"PixelFormat"}));
            auto add = [&js](const char* key, const string& v) { if (!v.empty()) js << ", " << json_str(key) << ": " << v; };
            add("exposure_us", node_range(nm, {"ExposureTime", "ExposureTimeAbs"}));
            add("gain_db", node_range(nm, {"Gain", "GainAbs"}));
            add("gamma", node_range(nm, {"Gamma"}));
            add("fps", node_range(nm, {"AcquisitionFrameRate", "AcquisitionFrameRateAbs"}));
            // the black level of each pixel format (its range follows the bit depth): the format is set to read it
            GenApi::CEnumerationPtr pf(nm.GetNode("PixelFormat"));
            string orig = node_value(nm, {"PixelFormat"});
            js << ", \"pixel_formats\": [";   // those of the driver the camera has
            bool first = true;
            for (const char* f : {"Mono8", "Mono12p", "Mono12", "Mono16"}) {
                GenApi::CEnumEntryPtr e(pf.IsValid() ? pf->GetEntryByName(f) : nullptr);
                if (e.IsValid() && GenApi::IsAvailable(e)) { js << (first ? "" : ", ") << json_str(f); first = false; }
            }
            js << "], \"black_level\": {";
            first = true;
            for (const char* f : {"Mono8", "Mono12p", "Mono12", "Mono16"}) {
                if (!pf.IsValid()) break;
                GenApi::CEnumEntryPtr e(pf->GetEntryByName(f));
                if (!e.IsValid() || !GenApi::IsAvailable(e)) continue;
                try {
                    if (node_value(nm, {"PixelFormat"}) != f) {   // the one in place now (orig, or the last one set)
                        if (!GenApi::IsWritable(pf)) continue;
                        pf->FromString(f);
                    }
                    string v = node_range(nm, {"BlackLevel", "BlackLevelAbs"});
                    if (!v.empty()) { js << (first ? "" : ", ") << json_str(f) << ": " << v; first = false; }
                } catch (const GenericException& ex) {
                    logmsg(string("(WW) ") + f + ": " + ex.GetDescription());
                }
            }
            js << "}";
            if (!orig.empty() && pf.IsValid() && node_value(nm, {"PixelFormat"}) != orig) pf->FromString(orig.c_str());
            cam.Close();
            cout << js.str() << "}" << endl;
        } catch (const GenericException& e) {
            logmsg(string("(EE) ") + e.GetDescription());
            r = 1;
        } catch (const exception& e) {
            logmsg(string("(EE) ") + e.what());
            r = 1;
        }
        PylonTerminate();
        return r;
    }

    struct sigaction sa = {};
    sa.sa_handler = on_signal;
    sigaction(SIGINT, &sa, nullptr);
    sigaction(SIGTERM, &sa, nullptr);
    struct sigaction sa_usr1 = {};
    sa_usr1.sa_handler = on_sigusr1;
    sigaction(SIGUSR1, &sa_usr1, nullptr);
    signal(SIGPIPE, SIG_IGN); // FMDT may die: write() returns EPIPE instead of killing us

    if (o.configure_only) {
        PylonInitialize();
        int r = 0;
        try {
            CInstantCamera cam(create_device(o));
            cam.Open();
            configure_camera(cam, o);
            if (!o.save_pfs.empty()) {
                CFeaturePersistence::Save(o.save_pfs.c_str(), &cam.GetNodeMap());
                logmsg("(II) configuration saved in " + o.save_pfs);
            }
            cam.Close();
        } catch (const GenericException& e) {
            logmsg(string("(EE) ") + e.GetDescription());
            r = 1;
        } catch (const exception& e) {
            logmsg(string("(EE) ") + e.what());
            r = 1;
        }
        PylonTerminate();
        return r;
    }

    mkdirs(o.out_dir);
    if (!o.config.empty()) {
        ifstream src(o.config, ios::binary);
        if (!src) {
            refuse("cannot read " + o.config);
            return 1;
        }
        ofstream dst(out_file(o, "config", "camera_config.pfs"), ios::binary);
        dst << src.rdbuf();
    }
    if (o.no_raw) g_stats.raw_enabled = false;

    FILE* fsync_csv = fopen(out_file(o, "time", "clock_sync.csv").c_str(), "a");
    if (fsync_csv) fprintf(fsync_csv, "Host_UTC_Before_ns,Host_UTC_After_ns,Camera_Timestamp\n");

    const auto t_start = steady::now();
    auto time_is_up = [&]() {
        if (g_stop) return true;
        if (o.duration_s > 0 && steady::now() - t_start >= chrono::duration<double>(o.duration_s)) return true;
        if (o.until && time(nullptr) >= o.until) return true;
        return false;
    };

    take_dedicated_core();
    PylonInitialize();
    Pool pool;
    Queue q_disk, q_fmdt;
    thread th_disk, th_fmdt;
    size_t frame_bytes = 0;
    long long index = 0;
    int ret = 0;

    while (!time_is_up()) {
        try {
            CInstantCamera cam(create_device(o));
            cam.MaxNumBuffer = 64;
            cam.Open();
            logmsg("(II) camera " + string(cam.GetDeviceInfo().GetModelName().c_str()) + " SN " +
                   string(cam.GetDeviceInfo().GetSerialNumber().c_str()) + " opened");
            try {
                configure_camera(cam, o);
            } catch (const exception& e) { // a wrong configuration is fatal: do not record a whole night with it
                logmsg(string("(EE) camera configuration failed: ") + e.what());
                ret = frame_bytes ? 2 : 1;   // contract of the drivers: 1 refused before recording, 2 failed after
                break;
            }
            if (!o.save_pfs.empty()) CFeaturePersistence::Save(o.save_pfs.c_str(), &cam.GetNodeMap());
            CFeaturePersistence::Save(out_file(o, "config", "camera_config_applied.pfs").c_str(), &cam.GetNodeMap());

            GenApi::CIntegerPtr payload(cam.GetNodeMap().GetNode("PayloadSize"));
            size_t fb = (size_t)payload->GetValue();
            if (!frame_bytes) {
                frame_bytes = fb;
                size_t n = max<size_t>(16, o.ram_mb * 1024 * 1024 / frame_bytes);
                logmsg("(II) allocating RAM pool: " + to_string(n) + " frames of " + to_string(frame_bytes) +
                       " bytes");
                pool.alloc(n, frame_bytes);
                write_session_json(o, cam, frame_bytes, n);
                th_disk = thread(disk_thread, cref(o), ref(pool), ref(q_disk));
                if (!o.fifo.empty()) th_fmdt = thread(fmdt_thread, cref(o), ref(pool), ref(q_fmdt));
            } else if (fb != frame_bytes) {
                logmsg("(EE) payload size changed after reconnection, abort");
                ret = 2;
                break;
            }

            clock_sync(cam, fsync_csv);
            auto last_sync = steady::now();
            auto last_status = steady::now();
            long long last_written = 0, last_block = -1;

            // The camera clock <-> UTC pairing (at least every minute, whatever the segment duration) and the status
            // line, at every frame the camera gave: also at those that got no place in the RAM pool, when the status
            // line is what says that nothing is written any more
            auto periodic = [&](steady::time_point mono) {
                if (mono - last_sync >= chrono::seconds(min(o.segment_s, 60))) {
                    clock_sync(cam, fsync_csv);
                    last_sync = mono;
                }
                if (mono - last_status >= chrono::seconds(o.status_s)) {
                    double dt = chrono::duration<double>(mono - last_status).count();
                    long long w = g_stats.written;
                    ostringstream ss;
                    ss << fixed << setprecision(1) << "grabbed=" << g_stats.grabbed << " gaps=" << g_stats.block_gaps
                       << " err=" << g_stats.grab_errors << " overflow=" << g_stats.pool_overflow
                       << " | disk: written=" << w << " (" << (w - last_written) / dt << " fps) "
                       << (!g_stats.raw_enabled ? "DISABLED " : g_stats.raw_paused ? "PAUSED " : "") << "free=" << free_gb(o.out_dir) << "GB"
                       << " pool_free=" << pool.n_free() << "/" << pool.size();
                    if (th_fmdt.joinable())
                        ss << " | fmdt: " << (g_stats.fmdt_connected ? "on" : "OFF") << " sent=" << g_stats.fmdt_sent
                           << " dropped=" << g_stats.fmdt_dropped << " queue=" << q_fmdt.size()
                           << " black=" << g_fmdt_black << (o.fmdt_black_auto ? "(auto)" : "");
                    if (th_fmdt.joinable() && o.fmdt_black_auto) ss << " noise=" << g_fmdt_bg_sigma.load();
                    logmsg(ss.str());
                    last_written = w;
                    last_status = mono;
                }
            };

            cam.StartGrabbing(GrabStrategy_OneByOne);
            CGrabResultPtr r;
            while (cam.IsGrabbing() && !time_is_up()) {
                if (!cam.RetrieveResult(2000, r, TimeoutHandling_Return)) {
                    if (cam.IsCameraDeviceRemoved()) throw RUNTIME_EXCEPTION("camera device removed");
                    logmsg("(WW) no frame for 2 s");
                    continue;
                }
                auto ut = sys_clock::now();
                auto mono = steady::now();
                if (!r->GrabSucceeded()) {
                    g_stats.grab_errors++;
                    periodic(mono);
                    continue;
                }
                long long bid = (long long)r->GetBlockID();
                if (last_block >= 0 && bid > last_block + 1) g_stats.block_gaps += bid - last_block - 1;
                last_block = bid;
                g_stats.grabbed++;

                size_t si;
                if (!pool.acquire(si)) {
                    g_stats.pool_overflow++;
                    index++;
                    periodic(mono);
                    continue;
                }
                Slot& s = pool[si];
                s.size = min(frame_bytes, (size_t)r->GetPayloadSize());
                memcpy(s.data.data(), r->GetBuffer(), s.size);
                s.index = index++;
                s.block_id = bid;
                s.cam_ts = r->GetTimeStamp();
                s.ut = ut;
                s.mono = mono;
                s.pixel_type = r->GetPixelType();
                s.width = r->GetWidth();
                s.height = r->GetHeight();
                s.padding_x = r->GetPaddingX();
                r.Release(); // give the buffer back to Pylon as soon as possible

                const bool to_fmdt = th_fmdt.joinable();
                s.refs = to_fmdt ? 2 : 1;
                q_disk.push(si);
                if (to_fmdt) q_fmdt.push(si);

                periodic(mono);
            }
            cam.StopGrabbing();
            cam.Close();
        } catch (const GenericException& e) {
            if (time_is_up()) break;
            g_stats.reconnects++;
            logmsg(string("(EE) camera error: ") + e.GetDescription() + " -> retry in 5 s");
            for (int k = 0; k < 50 && !time_is_up(); k++) this_thread::sleep_for(chrono::milliseconds(100));
        }
    }

    logmsg("(II) stopping, flushing queues...");
    q_disk.close();
    q_fmdt.close();
    if (th_disk.joinable()) th_disk.join();
    if (th_fmdt.joinable()) th_fmdt.join();
    if (fsync_csv) fclose(fsync_csv);
    PylonTerminate();

    double el = chrono::duration<double>(steady::now() - t_start).count();
    ostringstream ss;
    ss << fixed << setprecision(2) << "\n========================================\n"
       << "ACQUISITION SUMMARY\n"
       << "----------------------------------------\n"
       << "Duration:             " << el << " s\n"
       << "Frames grabbed:       " << g_stats.grabbed << " (" << g_stats.grabbed / max(el, 1e-9) << " fps)\n"
       << "Camera gaps (BlockID):" << g_stats.block_gaps << "\n"
       << "Grab errors:          " << g_stats.grab_errors << "\n"
       << "RAM pool overflows:   " << g_stats.pool_overflow << "\n"
       << "Frames written:       " << g_stats.written << " (" << g_stats.bytes_written / 1e9 << " GB)\n"
       << "Compression:          " << o.compress
       << (o.compress != "none" && g_stats.bytes_written > 0
               ? " (ratio " + to_string((double)g_stats.bytes_raw / (double)g_stats.bytes_written) + ")" : string()) << "\n"
       << "Frames not written:   " << g_stats.raw_skipped << "\n"
       << "Camera reconnections: " << g_stats.reconnects << "\n";
    if (!o.fifo.empty())
        ss << "FMDT frames sent:     " << g_stats.fmdt_sent << "\n"
           << "FMDT frames dropped:  " << g_stats.fmdt_dropped << " (FMDT too slow)\n"
           << "FMDT frames offline:  " << g_stats.fmdt_offline << " (no FMDT reader)\n";
    ss << "========================================\n";
    cout << ss.str();
    ofstream(out_file(o, "acquisition", "summary_" + fmt_ut(sys_clock::now()) + ".txt")) << ss.str();
    return ret;
}
