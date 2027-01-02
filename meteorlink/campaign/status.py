"""Status of the night for the Monitor tab: machine load, paths, alerts, everything /api/status returns."""

import collections
import glob
import os
import threading
import time

from meteorlink.recording import layout
from meteorlink.recording import segz
from meteorlink.recording import vidseg

from meteorlink.campaign import camnames, campresets, codec, diskspeed, drivers, keepmode, nightctl, presets
from meteorlink.campaign.acqlog import LogParser
from meteorlink.campaign.camera import preview_state
from meteorlink.campaign.checks import CLOCK, EVENTS_SHARE, GPS, camera_seen, gps_set_up
from meteorlink.core import CFG, SHARE_DIR, STATE_DIR, STATUS_PERIOD_S, disk_free_gb, iso, read_json, tail_lines
from meteorlink.campaign.disks import config_path, default_folder, disk_id, disk_of, folders, fs_root, night_dir, on_internal, unclean_disks
from meteorlink.campaign.fmdt import fmdt_info
from meteorlink.recording.fmdtparams import FMDT_PARAMS
from meteorlink.campaign.live import black_clip
from meteorlink.recording.frames import recent_ratio, session_info
from meteorlink.campaign.night import current_night, current_nights, delta_since, history, meteors_info, final_summary
from meteorlink.campaign.procs import CLK_TCK, scan_procs
from meteorlink.machine import cores, cpu, netconf, power, timesource
from meteorlink.recording.review import gt_count
from meteorlink.campaign.nightname import default_night


def gps_expected():
    """A GPS is a time source of this machine (its refclock is in the files of chrony): its log is expected. On a
    machine without one, the time log is the clock alone and gpspipe not running is no news."""
    return gps_set_up()


def dir_summary(pattern):
    n, size = 0, 0
    for p in glob.glob(pattern):
        try:
            size += os.path.getsize(p)
            n += 1
        except OSError:
            pass
    return n, size


ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # this copy of MeteorLink


def machine_paths(fl):
    """Files & folders, first table: what MeteorLink reads and writes on this machine whatever the acquisition.
    fl: the folders of the nights (disks.folders())."""
    rows = []
    for f in fl:
        info = [f.get("label") or f.get("disk") or "", "written by Start" if f.get("write") else "read only"]
        info += ["the default"] if f.get("default") else []
        info += [f["state"]] if f.get("state") not in (None, "ok") else []
        rows.append(("Folder of the nights", f.get("path") or f.get("name") or "-", ", ".join(x for x in info if x)))
    if not fl:
        rows.append(("Folder of the nights", "-", "none yet: Machine, Disks and folders"))
    rows += [
        ("Configuration: disks, folders, time zone", config_path(), "written by the Machine tab"),
        ("Names given to the cameras", camnames.path(), "the folder of each camera in a night"),
        ("Camera presets", campresets.user_dir(), "made in Start, one folder per driver"),
        ("FMDT presets", "%s, %s" % (presets.shipped_dir(), presets.user_dir()), "shipped with MeteorLink, made in Start"),
        ("Camera drivers", drivers.drivers_dir(), ""),
        ("FMDT program", CFG.get("fmdt_bin") or "-", ""),
        ("Night runners: one folder per camera", os.path.join(nightctl.nights_dir(), "<runner>"),
         "plan.json, run.json, camera_settings.toml, fmdt_live.json"),
        ("FMDT per-frame logs (internal disk)", os.path.join(SHARE_DIR, "fmdt_logs", "<night>", "<camera>"),
         "packed into the night once a run has ended"),
        ("State of Campaign", STATE_DIR, "preferences, camera previews, sounds, operator password"),
        ("Units of the night runners (systemd, user)", os.path.join(nightctl.UNIT_DIR, nightctl.UNIT), "one instance per camera that records"),
        ("MeteorLink (this copy)", ROOT, ""),
    ]
    return [{"what": a, "path": b, "info": c} for a, b, c in rows]


def night_rows(out, planned=False, plan=None, fmdt=None, nightn=None, live=False):
    """What an acquisition writes in its folder: the rows of Files & folders. planned: a night to come (its folders
    do not exist yet); plan: the plan of its night runner, when it is still the one of this acquisition; fmdt: the
    FMDT of the status, while it runs; live: it records now. An acquisition of before has neither: its rows are what
    its folder holds, and what it holds none of is not listed (so for a night that has ended)."""
    plan = plan or {}
    fm = plan.get("fmdt") or {}
    w = []
    p = layout.Paths(out, None if os.path.isdir(out) else layout.LAYOUT)   # a night to come: layout 2
    n, size = dir_summary(os.path.join(p.recording, "seg_*.bin"))
    nz, zsize = dir_summary(os.path.join(p.recording, "seg_*" + segz.EXT))   # compressed segments (docs/segment-format.md)
    nv, vsize = dir_summary(os.path.join(p.recording, "seg_*" + vidseg.EXT))   # encoded segments (docs/video-format.md)
    if planned or plan.get("layout") == layout.NIGHT_LAYOUT or layout.cameras_of(os.path.dirname(out)):   # layout 3: <night>/<camera>
        w.append(("Night folder (%s)" % os.path.basename(disk_of(out) or "disk"), os.path.dirname(out),
                  "%s and a folder per camera" % layout.MANIFEST))
        w.append(("Folder of the camera%s" % (" %s" % plan["camera_name"] if plan.get("camera_name") else ""), out, ""))
    else:   # a folder of its own, a night of before
        w.append(("Night folder (%s)" % os.path.basename(disk_of(out) or "disk"), out, ""))
    past = not planned and not live   # it has ended: what it holds none of is not listed
    if n or not (nz or nv or past):   # (none, with compressed segments: a night recorded compressed, or compressed since)
        w.append(("Raw video segments", os.path.join(p.recording, "seg_<UTC>.bin + .csv"), "%d files, %.1f GB" % (n, size / 1e9)))
    if nz:
        w.append(("Compressed video segments", os.path.join(p.recording, "seg_<UTC>%s + .csv" % segz.EXT), "%d files, %.1f GB" % (nz, zsize / 1e9)))
    if nv:
        w.append(("Encoded video segments", os.path.join(p.recording, "seg_<UTC>%s + .csv" % vidseg.EXT), "%d files, %.1f GB" % (nv, vsize / 1e9)))
    n, size = dir_summary(os.path.join(p.clips, "*.mp4"))
    if n or not past:
        w.append(("Meteor clips (mp4)", p.clips, "%d clips, %.1f MB" % (n, size / 1e6)))
    if fmdt and fmdt.get("current_dir"):
        w.append(("FMDT tracks (current run)", os.path.join(fmdt["current_dir"], "tracks.txt"), ""))
        try:
            with open(os.path.join(fmdt["current_dir"], "log_path.txt")) as f:
                w.append(("FMDT per-frame logs (internal disk)", f.read().strip(), ""))
        except OSError:
            pass
    else:
        nr = len(p.run_dirs()) if not planned else 0
        if nr or not past:
            w.append(("FMDT tracks", os.path.join(p.runs, "<launch>_run_<N>", "tracks.txt"), "" if planned else "%d run%s" % (nr, "" if nr == 1 else "s")))
        if planned or plan:   # (an acquisition of before: where its logs were is not known any more, they are packed in the night)
            w.append(("FMDT per-frame logs (internal disk)", os.path.join(fm.get("logs_dir") or os.path.join(SHARE_DIR, "fmdt_logs", nightn or "<night>", "<camera>"),
                                                                          "<launch>_run_<N>", "log"), ""))
    npk = len(glob.glob(os.path.join(glob.escape(p.runs), "*_run_*", "frame_logs.logz")))
    if npk or not past:
        w.append(("FMDT per-frame logs, packed", os.path.join(p.runs, "<launch>_run_<N>", "frame_logs.logz"),
                  "%d run%s packed" % (npk, "" if npk == 1 else "s") if not planned else "once a run has ended"))
    w.append(("FMDT frame -> UTC index", p.fmdt_index, ""))
    gtf = p.gt_file
    ngt = "%d labels" % gt_count(gtf)
    w.append(("Ground truth (labels made by hand in the Viewer)", gtf,
              ngt if os.path.exists(gtf) else "created with the first label"))
    w.append(("Acquisition log", os.path.join(p.acquisition, "acquisition.log"), ""))
    w.append(("Final summaries", os.path.join(p.acquisition, "summary_<UTC>.txt"), ""))
    w.append(("Camera settings applied", os.path.join(p.acquisition, "session_<UTC>.json") + ", "
              + os.path.join(p.config, "camera_config*"), ""))
    w.append(("FMDT preset of the night", os.path.join(p.config, "fmdt_preset.json"), ""))
    w.append(("The camera of the night, by its name", os.path.join(p.config, "camera.json"), ""))
    w.append(("Time: clock of the frames, clock of the machine, GPS",
              os.path.join(p.time, "clock_sync.csv, chrony_start_<launch>.txt, chrony_end_<launch>.txt, chrony_<launch>.csv, gps_<launch>.json"),
              "the last two with the option Time log"))
    log = os.path.join(p.acquisition, "night_runner.log")
    if planned or os.path.exists(log):
        w.append(("Night runner log", log, ""))
    return w


def paths_info(night, procs, fmdt):
    """Files & folders, second table: where ONE acquisition reads and writes (the night of one camera, of its night
    runner); before any start, where the next one would. What does not depend on the acquisition is in machine_paths."""
    out = night.get("out")
    rid = night.get("runner")
    plan, run = nightctl.plan(rid), nightctl.state(rid)
    planned = not out
    if planned:  # nothing started yet: show where the next night would go
        plan, run = {}, {}
        root = night_dir(default_night())
        out = os.path.join(root, "<camera>") if root else None   # layout 3: the folder of each camera in the night
    nightn = plan.get("night") or (os.path.basename(out) if out else None)
    fm = plan.get("fmdt") or {}
    w = night_rows(out, planned, plan, fmdt, nightn, live=bool(night.get("running") or night.get("stopping"))) if out else []
    r = []
    if night.get("console_log") and not any(x[1] == night["console_log"] for x in w):
        w.append(("Night runner log", night["console_log"], ""))
    pre = fm.get("preset") or {}
    fpv = (fmdt or {}).get("params") or pre.get("params") or {}
    live = nightctl.files(rid)["live"]
    if planned:
        src = "the preset chosen at the next start"
    elif not fm.get("enabled"):
        src = "no detection: %s" % (fm.get("why_off") or "FMDT off")
    else:
        lj = read_json(live, {}) or {}
        src = "applied live at %s" % lj["t"][11:19] if lj.get("t") else "preset %s" % pre.get("name")
    r.append(("FMDT detection settings", " ".join("%s %s" % (o, fpv.get(k)) for k, _, o, _, _ in FMDT_PARAMS) if fpv else "-", src))
    r.append(("FMDT values applied live", live, "present (read at each FMDT start)" if os.path.exists(live) else "none"))
    r.append(("Plan of the night (night runner)", nightctl.files(rid)["plan"],
              "%s, %s" % (run.get("status") or "-", nightctl.unit_of(rid) if rid or plan else nightctl.UNIT)))
    if plan:
        r.append(("Camera driver", (plan.get("driver") or {}).get("binary"), "camera %s" % plan.get("camera_label")))
        r.append(("Camera settings", nightctl.files(rid)["settings"], ""))
        if fm.get("enabled"):
            r.append(("FMDT program", fm.get("bin") or CFG.get("fmdt_bin"), ""))
        if run.get("fifo") and os.path.exists(run["fifo"]):   # there only while the driver runs
            r.append(("Camera -> FMDT pipe (FIFO)", run["fifo"], ""))
    fmt = lambda rows: [{"what": a, "path": b, "info": c} for a, b, c in rows]
    return {"write": fmt(w), "read": fmt(r), "base": (default_folder() or {}).get("path"), "planned": planned, "night": nightn,
            "camera": plan.get("camera_name") or plan.get("camera_label"), "status": run.get("status"), "folder": out}


def past_paths(folder):
    """/api/paths?folder=: the rows of Files & folders for an acquisition of before (a folder of the nights that can
    be replayed). What it read then (its plan, its settings) was the state of its night runner, used again since:
    what is kept of it is in config/ of its folder."""
    from meteorlink.recording.review import night_allowed   # (review.py is heavy: only here)
    if not folder or not night_allowed(folder):
        return 400, {"error": "folder not allowed: %s" % folder}
    fmt = lambda rows: [{"what": a, "path": b, "info": c} for a, b, c in rows]
    return 200, {"write": fmt(night_rows(folder)), "read": [], "past": True, "planned": False, "folder": folder,
                 "night": os.path.basename(os.path.dirname(folder) if layout.cameras_of(os.path.dirname(folder)) else folder)}


class SysMonitor:
    """The load of the machine, measured by a thread: every PERIOD seconds, or as often as the pages open now ask (ask(),
    their setting Refresh every). The curves and the alerts stay on means over PERIOD, whatever is asked.

    What is shown of the processor (its use, the wait for the disks, its busiest core, the use of the acquisition and of
    FMDT) is the mean over the last WINDOW seconds, not the last measure alone: one measure of half a second jumps
    from 1 % to 30 % on a machine that does the same work all along. The counters of Linux only grow, so the
    difference between now and WINDOW ago is exactly the mean of every measure in between, however many there were."""
    PERIOD = 5.0
    WINDOW = 10.0
    POWER_S, POWER_STEP = 3600, 15   # the curve of the power: the last hour, one point (a mean) every 15 s

    def __init__(self):
        self.lock = threading.Lock()
        self.last, self.history = {}, []
        self._watts = []                      # the watts measured since the last point of the curves
        self._power = collections.deque()     # (t, W) at each point of the curves, over the last POWER_S seconds
        self.power_hour = None                # what the curve of the power is drawn from, None while nothing is measured
        self.cores = cores.Follower(STATE_DIR)   # Campaign stays off the cores of the cameras
        self._asked = {}                      # period asked by a page -> when it was last asked
        self._mean = None                     # the counters at the last point of the curves
        self._win = collections.deque()       # the counters of the measures of the last WINDOW seconds, oldest first
        self._swin_since = None
        self._temps = []   # (t, °C) every second over the last 30 s: the CPU package jumps to ~90 °C for < 0.5 s
                           # on turbo bursts, so a single reading every 5 s raised false "temperature high" alerts

    @staticmethod
    def _cpu_times():
        with open("/proc/stat") as f:
            v = [int(x) for x in f.readline().split()[1:]]
        idle = v[3] + (v[4] if len(v) > 4 else 0)  # idle + iowait
        return sum(v[:8]), idle, v[4] if len(v) > 4 else 0

    @staticmethod
    def _core_times():
        """[(all, idle + iowait)] of each core, in the order of the system; [] where it cannot be read."""
        out = []
        try:
            with open("/proc/stat") as f:
                for line in f:
                    p = line.split()
                    if p and p[0].startswith("cpu") and p[0][3:].isdigit():
                        v = [int(x) for x in p[1:9]]
                        out.append((sum(v), v[3] + (v[4] if len(v) > 4 else 0)))
        except (OSError, ValueError, IndexError):
            return []
        return out

    @staticmethod
    def _meminfo():
        m = {}
        with open("/proc/meminfo") as f:
            for line in f:
                k, _, rest = line.partition(":")
                m[k] = int(rest.split()[0]) * 1024
        return m

    @staticmethod
    def _proc(pid):
        try:
            with open("/proc/%d/stat" % pid) as f:
                fields = f.read().rsplit(")", 1)[1].split()
            with open("/proc/%d/statm" % pid) as f:
                rss = int(f.read().split()[1]) * os.sysconf("SC_PAGE_SIZE")
            return (int(fields[11]) + int(fields[12])) / CLK_TCK, rss
        except (OSError, ValueError, IndexError):
            return None

    @staticmethod
    def _temp():
        """CPU package temperature (x86_pkg_temp), else the hottest thermal zone."""
        temps = {}
        for z in glob.glob("/sys/class/thermal/thermal_zone*"):
            try:
                with open(z + "/type") as f:
                    typ = f.read().strip()
                with open(z + "/temp") as f:
                    temps[typ] = max(temps.get(typ, -1e9), int(f.read()) / 1000.0)
            except (OSError, ValueError):
                continue
        if not temps:
            return None
        return temps.get("x86_pkg_temp", max(temps.values()))

    def ask(self, every):
        """A page asks for news every `every` seconds: measured that often as long as it goes on."""
        try:
            every = float(every)
        except (TypeError, ValueError):
            return
        if 0.5 <= every < self.PERIOD:
            with self.lock:
                self._asked[every] = time.monotonic()

    def period(self):
        """Seconds between two measures now: the shortest one asked, forgotten when nobody asks any more."""
        now = time.monotonic()
        with self.lock:
            self._asked = {p: t for p, t in self._asked.items() if now - t < 3 * p + 3}
            return min([self.PERIOD, *self._asked])

    @staticmethod
    def _rates(new, old, groups):
        """What was used between two readings of the counters."""
        r, dt, dt_tot = {}, new["t"] - old["t"], new["cpu"][0] - old["cpu"][0]
        if dt_tot > 0:
            r["cpu_pct"] = 100.0 * (1 - (new["cpu"][1] - old["cpu"][1]) / dt_tot)
            r["iowait_pct"] = 100.0 * (new["cpu"][2] - old["cpu"][2]) / dt_tot
        a, b = old.get("cores") or [], new.get("cores") or []
        if b and len(a) == len(b):   # the busiest core: one core at 100 % is 6 % of 16 cores, and it is what a camera needs
            use = [100.0 * (1 - (n[1] - o[1]) / (n[0] - o[0])) if n[0] > o[0] else 0.0 for o, n in zip(a, b)]
            r["cpu_max_pct"], r["cpu_max_core"] = max(use), use.index(max(use))
        if dt <= 0:
            return r
        for g in groups:
            mine = {k: v for k, v in new["procs"].items() if k[0] == g}
            used = sum(100.0 * (ct - old["procs"][k][0]) / dt for k, (ct, _) in mine.items() if k in old["procs"])  # % of ONE core
            r[g] = {"cpu_pct_core": used if mine else None, "rss_gb": sum(rss for _, rss in mine.values()) / 1e9 if mine else None}
        if new["swap"] and old["swap"]:
            r["swap_pages_s"] = (new["swap"][0] - old["swap"][0]) / dt
            r["swap_in_s"] = (new["swap"][1] - old["swap"][1]) / dt
        return r

    def sample(self):
        """One measure. The one that comes PERIOD after the last point of the curves also makes the next point."""
        now, mono = time.time(), time.monotonic()
        tot, idle, iow = self._cpu_times()
        mem = self._meminfo()
        procs = scan_procs()
        groups = {"acq": procs["acq"] + procs["preview"], "fmdt": procs["fmdt"], "dashboard": [{"pid": os.getpid()}]}
        cur = {}
        for g, lst in groups.items():
            for p in lst:
                v = self._proc(p["pid"])
                if v:
                    cur[(g, p["pid"])] = v
        snap = {"t": now, "cores": os.cpu_count(), "load": os.getloadavg()[0] if hasattr(os, "getloadavg") else None,
                "temp_c": self._temp(), **self._temp_stats(), "power": power.state(), "speed": cpu.speed(), "ram_total_gb": mem.get("MemTotal", 0) / 1e9,
                "ram_avail_gb": mem.get("MemAvailable", 0) / 1e9,
                "swap_used_gb": (mem.get("SwapTotal", 0) - mem.get("SwapFree", 0)) / 1e9,
                "shm_gb": mem.get("Shmem", 0) / 1e9}
        snap["ram_used_gb"] = snap["ram_total_gb"] - snap["ram_avail_gb"]
        if snap["power"].get("watts") is not None:
            self._watts.append(snap["power"]["watts"])
        try:  # swap activity (pages/s): a big swap *usage* with no activity is just old pages, not memory pressure
            with open("/proc/vmstat") as f:
                vm = dict(l.split() for l in f if l.startswith(("pswpin ", "pswpout ")))
            swap = int(vm.get("pswpin", 0)) + int(vm.get("pswpout", 0)), int(vm.get("pswpin", 0))
        except (OSError, ValueError):
            swap = None
        try:  # kernel memory pressure (PSI): % of the last 10 s some task waited for memory
            with open("/proc/pressure/memory") as f:
                snap["mem_psi_some10"] = float(f.readline().split()[1].split("=")[1])
        except (OSError, ValueError, IndexError):
            pass
        new = {"t": mono, "cpu": (tot, idle, iow), "cores": self._core_times(), "procs": cur, "swap": swap}
        win = self._win
        while len(win) > 1 and win[1]["t"] <= mono - self.WINDOW + 0.3:   # the oldest kept: WINDOW ago, or the one before
            win.popleft()
        if win:
            snap.update(self._rates(new, win[0], groups))
            snap["cpu_window_s"] = mono - win[0]["t"]
        win.append(new)
        point = self._mean is None or mono - self._mean["t"] >= self.PERIOD - 0.3
        mean = self._rates(new, self._mean, groups) if point and self._mean else {}
        # Real memory pressure, not the kernel's routine swap-out of idle pages (swappiness 60 swaps cold pages out
        # in bursts to keep the page cache even with GBs available): sustained swap-IN (active programs waiting for
        # their pages back) for >= 30 s, or a kernel memory pressure (PSI some avg10) above 10 %.
        if point:
            self._mean = new
            self._swin_since = (self._swin_since or now) if (mean.get("swap_in_s") or 0) > 100 else None
        for k in ("swap_pages_s", "swap_in_s"):   # over PERIOD: a second without swap does not end a pressure
            v = mean.get(k) if point else self.last.get(k)
            if v is None:
                snap.pop(k, None)
            else:
                snap[k] = v
        snap["swap_in_sustained_s"] = now - self._swin_since if self._swin_since else 0
        snap["mem_pressure"] = snap["swap_in_sustained_s"] >= 30 or (snap.get("mem_psi_some10") or 0) > 10
        with self.lock:
            self.last = snap
            if "cpu_pct" in mean:
                self.history.append({"t": now, "cpu": round(mean["cpu_pct"], 1), "ram": round(snap["ram_used_gb"], 2),
                                     "fmdt_cpu": round((mean.get("fmdt") or {}).get("cpu_pct_core") or 0, 1),
                                     "iowait": round(mean.get("iowait_pct", 0), 1)})
                del self.history[:-4320]  # 6 h
            if point:
                self._power_point(now)

    def _power_point(self, now):
        """One more point of the curve of the power: the mean of the watts measured since the point before. Kept apart
        from the other curves, which cover 6 h with as many points: the last hour here, by steps of POWER_STEP seconds
        ({t0, step, watts: one mean per step up to now, None for a step without a measure}; None: no measure in the hour)."""
        watts, self._watts = self._watts, []
        # (not older than an hour, and not after now: the points of before a clock stepped back)
        self._power = collections.deque(p for p in self._power if 0 <= now - p[0] <= self.POWER_S)
        if watts:
            self._power.append((now, sum(watts) / len(watts)))
        steps = {}
        for t, w in self._power:
            steps.setdefault(int(t // self.POWER_STEP), []).append(w)
        self.power_hour = steps and {
            "t0": float(min(steps) * self.POWER_STEP), "step": self.POWER_STEP,
            "watts": [round(sum(v) / len(v), 2) if v else None
                      for v in (steps.get(k) for k in range(min(steps), int(now // self.POWER_STEP) + 1))]} or None

    def _temp_tick(self):
        tc, now = self._temp(), time.time()
        with self.lock:
            if tc is not None:
                self._temps.append((now, tc))
            self._temps = [x for x in self._temps if x[0] > now - 30]

    def _temp_stats(self):
        with self.lock:
            v = [c for _, c in self._temps]
        return {"temp_avg30_c": sum(v) / len(v), "temp_max30_c": max(v)} if v else {}

    def loop(self):
        last, tick = None, 1.0
        while True:
            try:
                self._temp_tick()
                self.cores.tick()
                every = self.period()
                tick = min(1.0, every)
                power.ask(every if every < self.PERIOD else None)
                if last is None or time.monotonic() - last >= every - tick / 2:
                    last = time.monotonic()
                    self.sample()
            except Exception as e:  # keep sampling whatever happens
                print("sysmon:", e, flush=True)
            time.sleep(tick)

    def status(self, max_points=360):
        with self.lock:
            h = self.history
            if len(h) > max_points:
                step = len(h) / max_points
                h = [h[int(i * step)] for i in range(max_points)]
            return dict(self.last, history=list(h), power_hour=self.power_hour)


SYSMON = SysMonitor()
GPS_TRACK = {"last_ok": None, "lost_since": None}
TEMP_HOT = {"on": False, "max": None}   # CPU temperature alert state (hysteresis)   # GPS fix history while the dashboard runs (alerts "lost since")


def fmt_left(h):
    """Hours -> '2 h 05 min' / '25 min'."""
    m = int(round(h * 60))
    return "%d h %02d min" % (m // 60, m % 60) if m >= 60 else "%d min" % m


def newest_segment(out):
    """(path, mtime) of the newest seg_*.bin / .binz in the night folder, else (None, None). Names sort by time."""
    best = None
    try:
        with os.scandir(layout.Paths(out).recording) as it:
            for e in it:
                if e.name.startswith("seg_") and e.name.endswith((".bin", segz.EXT)) and (best is None or e.name > best.name):
                    best = e
        return (best.path, best.stat().st_mtime) if best else (None, None)
    except OSError:
        return None, None


ACQ_LOGS = {}   # path of an acquisition.log -> its LogParser (one per camera that records)
BLOCK_KEYS = ("night", "acq", "fmdt", "meteors", "summary", "paths", "console_tail", "disk", "black", "phase", "camera_usb", "keeper", "encoder")


def acq_parser(path):
    p = ACQ_LOGS.get(path)
    if p is None:
        if len(ACQ_LOGS) > 16:
            ACQ_LOGS.clear()
        p = ACQ_LOGS[path] = LogParser()
    return p


def clock_rtc_alert(clock):
    """[(level, message, key)]: chrony does not set the clock the machine keeps while it is off (timesource.rtc_kept).
    The night runner counts on it after a restart of the machine (nightrun.Runner.keep_floor)."""
    if clock.get("rtc_kept") is not False:
        return []
    return [("warn", "chrony does not set the clock the machine keeps while it is off (no 'rtcsync' in %s): after a restart "
             "the machine may start from a wrong time, and a night may then not resume until the clock is synchronized. Add "
             "a line 'rtcsync' to that file, then restart chrony (not during a night)" % clock.get("chrony_conf"), "clock|rtc")]


def clock_manual_alert(clock):
    """[(level, message, key)]: Manual is chosen, yet chrony says the clock is synchronized: it goes by a source (one
    MeteorLink does not manage, or the last one it had before Manual) and would undo a clock set by hand."""
    if not clock.get("available") or clock.get("leap") != "Normal" or clock.get("chosen") != "manual" \
            or str(clock.get("reference")).startswith("7F7F0101"):   # ('local' in chrony.conf: its own clock, no source)
        return []
    return [("warn", "manual time source chosen, yet chrony says the clock is synchronized (selected: %s): it has a source "
             "MeteorLink does not manage, or was not restarted. Choose Manual again (Machine tab, Time)" % clock.get("selected_source"),
             "clock|manual-sync")]


def clock_hand_alerts(clock, running=False):
    """[(level, message, key)]: the manual time source, while the clock is the one set by hand (chrony follows nothing,
    and is not asked whether the clock is synchronized): timesource.hand_alerts(). None when a source is followed,
    and when chrony synchronizes the clock although Manual is chosen (clock_manual_alert says that)."""
    m = clock.get("manual")
    return timesource.hand_alerts(m, running) if m and clock.get("by") != "chrony" else None


def clock_alerts(clock, running=False, gps_here=False):
    """[(level, message, key)]: everything Monitor says of the clock of the machine (clock: checks.check_clock()).
    running: a night is running; gps_here: this machine has a GPS. With the manual time source the clock is the one
    set by hand: chrony says nothing of it, and need not even run."""
    by_hand = clock_hand_alerts(clock, running)
    if by_hand is not None:
        return by_hand   # (Campaign sets the hardware clock itself then: nothing said of 'rtcsync')
    out = []
    if clock.get("available"):
        if clock["leap"] != "Normal":
            out.append(("error" if running else "warn", "clock NOT synchronized (chrony leap status: %s)" % clock["leap"], "clock|leap"))
        elif clock.get("chosen") == "manual":   # (chrony says the clock is synchronized: it should follow nothing)
            out += clock_manual_alert(clock)
        elif clock.get("chosen") in ("both", "none"):
            out.append(("warn", "no single time source is chosen for chrony: choose GPS or Internet (Machine tab, Time)", "clock|choice"))
        elif clock.get("follows_choice") is False:
            out.append(("warn", "chrony does not follow the chosen time source, %s (selected: %s)"
                        % ("the GPS" if clock["chosen"] == "gps" else "Internet", clock["selected_source"]), "clock|src"))
        elif running and clock.get("chosen") == "internet" and gps_here:
            out.append(("warn", "the clock follows Internet time servers during this night, not the GPS", "clock|internet"))
        elif clock.get("offset_s") is not None and abs(clock["offset_s"]) > 0.1:
            out.append(("warn", "clock offset %.0f ms" % (clock["offset_s"] * 1000), "clock|off"))
    elif clock.get("installed"):
        out.append(("warn", "chronyc does not answer: the clock of the machine is not checked (is the service chrony running?)", "clock|down"))
    elif running:   # said during a night only: a machine without chrony is not a problem to repeat all day
        out.append(("warn", "chrony is not installed: the clock of the machine is not checked during this night", "clock|none"))
    return out + clock_rtc_alert(clock)


INTERNAL = "Internal"   # the name of the internal disk in Monitor (Disk free) and in the alerts


def nowhere_msg(lines):
    """The alert when no folder of the nights can be written: each of them (the lines of disk_lines that are not
    mounted, whose mount is the name of the folder as Machine shows it) once, with what is wrong: a folder missing on
    a disk that is there is not a disk that is missing.
    (Not the disk of the last night: that one may be another disk, or the internal one.)"""
    return "no folder of the nights can be used now: " + ", ".join(dict.fromkeys(
        "%s (%s)" % (d["mount"], d.get("state") or "not mounted") for d in lines if not d["mounted"]))


def disk_lines(fl, speeds=None):
    """The lines of Disk free in Monitor: one per disk that holds a writable folder of the nights (its free space is
    shared by its folders). internal: the disk is the internal one (the one of the home folder), which Monitor then
    shows on this line only, under its name, and not a second time below the others."""
    lines, seen, speeds = [], set(), speeds or {}   # speeds: what was measured of each disk (diskspeed.known)
    for f in fl:
        if not f["write"]:
            continue
        if f["state"] in ("ok", "read-only"):
            m = disk_of(f["path"]) or fs_root(f["path"])
            if m in seen:
                continue
            seen.add(m)
            inner = on_internal(f["path"])
            lines.append({"mount": m, "name": INTERNAL if inner else f["label"] or os.path.basename(m.rstrip("/")) or m,
                          "mounted": True, "free_gb": f["free_gb"], "total_gb": f["total_gb"], "current": False,
                          "internal": inner, "speed": speeds.get(disk_id(m, inner))})
        elif f["key"] not in seen:
            seen.add(f["key"])
            lines.append({"mount": f["name"], "name": f["label"] or f["name"], "mounted": False, "free_gb": None,
                          "current": False, "state": f["state"], "internal": False})
    return lines


def build_status():
    """What Monitor, Start and the header show: the machine (clock, GPS, system, disks) and, in cameras, a block per
    camera Monitor shows (the night of its runner: night, acq, fmdt, meteors, disk...). The keys of the first block
    (the one that records, else the newest) are also at the top, as when one camera recorded."""
    now = time.time()
    shown = current_nights() or [current_night()]
    allprocs = scan_procs()
    alerts = []

    def alert(level, msg, key=None):   # key: stable id of the condition (the page flashes when a new one appears)
        alerts.append({"level": level, "msg": msg, "key": key or msg})

    r = {"now": iso(now), "now_epoch": now, "preview": preview_state(allprocs),
         "procs": {k: [{"pid": p["pid"], "argv": " ".join(p["argv"])[:400], "start": iso(p["start"]),
                        "runner": p.get("runner")} for p in v] for k, v in allprocs.items()}}

    # the disks of the folders of the nights, the internal disk
    fl = folders()
    r["paths_machine"] = machine_paths(fl)
    ifree, itotal = disk_free_gb(os.path.expanduser("~"))  # internal disk: FMDT per-frame logs, dashboard state, console logs
    speeds = diskspeed.known()
    disks = disk_lines(fl, speeds)

    many = len(shown) > 1
    blocks = [camera_status(now, night, procs, state, fl, disks, (ifree, itotal, speeds.get("internal")), many, alert)
              for night, procs, state in shown]

    # hours of recording each disk can still hold: the rates of the cameras recording on it added up (none: no hours)
    rec = [b for b in blocks if b["night"]["running"]]
    keep = max([b["_keep"] for b in rec] or [20.0])

    for d in disks:
        on = [b for b in rec if b["disk"]["mount"] == d["mount"]]
        rate, room = disk_rate(on)
        d["current"] = bool(on) or (not rec and d["mount"] == blocks[0]["disk"]["mount"])
        d["cameras"] = [b["night"].get("camera_name") for b in on]
        # only at a rate that is measured: without a camera recording on it, nothing says how fast the disk would fill
        d["hours_left"] = max(0.0, d["free_gb"] - keep - room) / rate if rate and d["free_gb"] is not None else None
    for b in blocks:
        disk, night = b["disk"], b["night"]
        on = [x for x in rec if x["disk"]["mount"] == disk["mount"]]
        rate, room = disk_rate(on)
        if disk["rate_gb_h"] and rate and disk.get("free_gb") is not None:
            disk["hours_left"] = max(0.0, disk["free_gb"] - b["_keep"] - room) / rate
            disk["meteors_only"] = any(x.get("_removes") for x in on)   # (an estimate: the events are counted, not measured)
            disk["encoded"] = any(codec.stays(1.0, x.get("encoder")) for x in on)
            disk["rate_disk_gb_h"] = rate   # every camera that writes on this disk
            if night.get("end"):
                disk["enough_until_end"] = now + disk["hours_left"] * 3600 >= night["end"]
        camera_alerts(now, b, many, alert)

    clock = CLOCK.get(min(CLOCK.ttl, 2 * SYSMON.period()))
    r["clock"] = {k: v for k, v in clock.items() if k not in ("tracking", "sources")}
    sysm = SYSMON.status()
    r["sys"] = sysm
    running = bool(rec)
    if sysm.get("ram_avail_gb") is not None and sysm.get("ram_total_gb"):
        if sysm["ram_avail_gb"] < 1.0:
            alert("error", "RAM almost exhausted: %.1f GB available" % sysm["ram_avail_gb"], key="ram|1")
        elif sysm["ram_avail_gb"] < 2.0:
            alert("warn", "RAM low: %.1f GB available" % sysm["ram_avail_gb"], key="ram|2")
    if sysm.get("mem_pressure"):
        alert("warn", "memory pressure: swapping in %.0f pages/s for %.0f s, kernel memory stall %.0f %%"
              % (sysm.get("swap_in_s") or 0, sysm.get("swap_in_sustained_s") or 0, sysm.get("mem_psi_some10") or 0),
              key="swap")
    hist = sysm.get("history") or []
    recent = [x["cpu"] for x in hist if x["t"] > now - 60]
    if recent and min(recent) > 90:
        alert("warn", "CPU above 90 %% for a minute (%.0f %%)" % recent[-1], key="cpu")
    # 30 s average (sampled every second), not one reading: turbo bursts give < 0.5 s peaks at ~90 °C.
    # Hysteresis: on above 90 °C, off below 85 °C; error at an average >= 100 °C or any peak >= 105 °C (Tjmax 110).
    tc, pk = sysm.get("temp_avg30_c"), sysm.get("temp_max30_c")
    if tc:
        TEMP_HOT["on"] = tc > 90 or (TEMP_HOT["on"] and tc >= 85) or pk >= 105
        if TEMP_HOT["on"]:
            TEMP_HOT["max"] = max(TEMP_HOT.get("max") or 0, pk)
            err = tc >= 100 or pk >= 105
            alert("error" if err else "warn", "CPU temperature high: %.0f °C over 30 s (peak %.0f °C; warning above 90 °C, "
                  "until below 85 °C)" % (tc, TEMP_HOT["max"]), key="temp|%s" % ("100" if err else "90"))
        else:
            TEMP_HOT["max"] = None
    gps = GPS.recent()   # gpspipe listens for some seconds: the page does not wait for it
    gps_here = gps_expected() or bool(gps.get("available"))   # a machine without a GPS: no tile, no alert about it
    r["gps"] = dict(gps, here=gps_here)

    # the problems the drivers report of their cameras (USB 2...): of the cameras that record during a night
    rec_keys = {b["night"].get("camera_key") or "%s:%s" % (b["night"].get("driver"), b["_plan"].get("camera")) for b in rec}
    for c in drivers.camera_problems(night_driver={k.partition(":")[0] for k in rec_keys} if running else None,
                                     look=not allprocs["preview"] and not allprocs["configure"]):
        ours = c["key"] in rec_keys
        if running and not ours:
            continue
        alert(c["level"], "camera %s: %s%s" % (c["label"], c["problem"], ": frames of the night may be lost" if ours else
                                            ": a night cannot start on it (Start refuses it, even forced)"),
              key="camera-problem|%s" % c["key"])
    if not running and disks and not any(d["mounted"] for d in disks):
        alert("warn", nowhere_msg(disks), key="disk-unmounted")
    for d in unclean_disks():
        alert("error", "disk %s was not properly unmounted: its files may be damaged; it is mounted %s (Machine, Disks and folders)"
              % (d["label"] or d["uuid"], "READ-ONLY" if d["ro"] else "FOR WRITING: unmount it, then mount it again to protect it"), key="disk-unclean|%s" % d["uuid"])
    for a in clock_alerts(clock, running, gps_here):
        alert(*a[:2], key=a[2])
    if gps.get("ok"):
        GPS_TRACK.update(last_ok=now, lost_since=None)
    elif GPS_TRACK["lost_since"] is None:
        GPS_TRACK["lost_since"] = now
    if not gps.get("ok") and gps_here and clock.get("chosen") not in ("internet", "manual"):   # Internet chosen, or the clock
        # set by hand: the clock does not need the GPS
        why = "gpsd not answering" if not gps.get("available") else gps.get("fix")
        if GPS_TRACK["last_ok"]:
            ls = GPS_TRACK["lost_since"]
            alert("warn", "GPS LOST since %s UTC (%s): %s; chrony keeps the clock on its last fix (it drifts slowly)"
                  % (time.strftime("%H:%M", time.gmtime(ls)), fmt_left((now - ls) / 3600), why), key="gps-lost")
        else:
            alert("warn", "GPS: %s" % why, key="gps-none")
    try:
        for level, msg, key in netconf.inet_alerts(now):   # Internet lost, or from a source further in the order
            alert(level, msg, key=key)
    except Exception as e:   # never the status for it
        print("inet alerts:", e, flush=True)
    if ifree is not None:
        if ifree < 5:
            alert("error", "internal disk almost full: %.1f GB free (FMDT logs, dashboard state)" % ifree, key="int-5")
        elif ifree < 20:
            alert("warn", "internal disk low: %.0f GB free (FMDT logs, dashboard state)" % ifree, key="int-20")
    for b in blocks:
        for k in ("_keep", "_plan", "_run", "_procs", "_removes"):
            b.pop(k, None)
    r["cameras"] = blocks
    r.update({k: blocks[0][k] for k in BLOCK_KEYS if k in blocks[0]})
    r["recording"] = len(rec)
    try:   # the scheduled nights: what Monitor lists, and what is wrong with them
        from meteorlink.campaign import schedule
        r["schedules"] = schedule.views()["schedules"]
        for v in r["schedules"]:
            for level, msg, key in schedule.problems(v, now):
                alert(level, msg, key=key)
            v["history"] = v["history"][-14:]
    except Exception as e:
        print("schedules: %s: %s" % (type(e).__name__, e), flush=True)
        r["schedules"] = []
    try:   # the nights that kept the meteors only, did not reach their end and still hold their buffer
        from meteorlink.campaign import keepleft
        r["keep_left"] = keepleft.listing([b["night"].get("out") for b in blocks], [b["night"].get("out") for b in rec])
    except Exception as e:   # noqa: BLE001
        print("keep_left: %s: %s" % (type(e).__name__, e), flush=True)
        r["keep_left"] = []
    try:   # the old events of the nights that asked for it, encoded between the nights
        from meteorlink.campaign import ageing
        r["ageing"] = ageing.shown()
    except Exception as e:   # noqa: BLE001
        print("ageing: %s: %s" % (type(e).__name__, e), flush=True)
        r["ageing"] = None
    r["alerts"] = alerts
    return r


KEEP_NAMES = {}   # folder of events -> (its mtime, how many events, the last ones, what is known of them): of the last folder asked
KEEP_SHEETS = {}  # (folder, event) -> what its sheet says, read once: a sheet never changes (the last ones of the last folders asked)
KEEP_LAST = 30


def _event_line(folder, name):
    """An event for Monitor: {"name", "utc" (of its first frame), "frames", "seconds", "bytes" (of its file of frames), "video": it was
    encoded since}. What cannot be read is left out: the name is always there."""
    from meteorlink.recording import events
    from meteorlink.recording.keep import _utc
    out = {"name": name}
    try:
        p = events.images_path(folder, name)   # (its file may have become a video since: looked at each time)
        if p:
            out.update(bytes=os.path.getsize(p), video=p.endswith(events.VIDEO_EXT))
        said = KEEP_SHEETS.get((folder, name))
        if said is None:
            s, said = events.read(folder, name), {}
            a, b = _utc(str(s.get("first_ut") or "")), _utc(str(s.get("last_ut") or ""))
            if isinstance(s.get("frames"), int) and not isinstance(s["frames"], bool):
                said["frames"] = s["frames"]
            if a is not None:
                said["utc"] = a
                if b is not None and b >= a:
                    said["seconds"] = round(b - a, 3)
            if len(KEEP_SHEETS) > 20 * KEEP_LAST:
                KEEP_SHEETS.clear()
            KEEP_SHEETS[(folder, name)] = said
        out.update(said)
    except Exception:   # noqa: BLE001 (a disk that does not answer, a sheet that is none: the line says less)
        pass
    return out


def keeper_info(out, plan, run, now):
    """The keeper of the night, for Monitor: None when no trial key is there and the night has none. Else what
    Start asked (by: "start", the meteors only) or the key (as long as its file is there), what the runner says of its keeper, what the last turn of the keeper found
    (its state file) and the last events written. Never raises."""
    try:
        from meteorlink.campaign import keepkey
        from meteorlink.recording import events, keeper
        key, why = keepkey.read()
        keep, mine = plan.get("keep") or {}, run.get("keeper")
        if key is None and why is None and not keep and not mine:
            return None
        folder = layout.Paths(out).events
        state = read_json(os.path.join(folder, keeper.STATE), None)
        state = state if isinstance(state, dict) else None
        if state and isinstance(state.get("t"), (int, float)):
            state["age_s"] = now - state["t"]
        try:   # (the folder is listed again only when it changed, which the state file of a keeper at work does often; the sheets are read once)
            at = os.stat(folder).st_mtime_ns
            if KEEP_NAMES.get(folder, (None,))[0] != at:
                names = events.names(folder)
                last = names[-KEEP_LAST:][::-1]
                got = (at, len(names), last, [_event_line(folder, n) for n in last])
                KEEP_NAMES.clear()
                KEEP_NAMES[folder] = got
            n_events, last, lines = KEEP_NAMES[folder][1:]
        except Exception:   # noqa: BLE001
            n_events, last, lines = None, [], []
        asked = keepmode.by_start(plan)
        return {"key": None if asked else key and {"camera": key["camera"], "folder": key["folder"], "mode": key["mode"]},
                "key_problem": None if asked else why, "mode": keep.get("mode"), "by": keep.get("by"), "asked": keep.get("asked"),
                "margin_s": keep.get("margin_s"), "buffer_s": keep.get("buffer_s"),
                "why": keep.get("why"), "runner": mine, "state": state, "n_events": n_events, "events": last, "events_info": lines}
    except Exception as e:   # noqa: BLE001
        return {"error": "%s: %s" % (type(e).__name__, e)}


def camera_status(now, night, procs, state, fl, disks, internal, many, alert):
    """The block of one camera (one runner): its night and what it records. Alerts of the machine read from it (the
    disk) are added by camera_alerts once the rates of every camera are known."""
    out = night.get("out")
    b = {"night": night, "runner": night.get("runner"), "name": night.get("camera_name"),
         "_plan": state["plan"] or {}, "_run": state["run"] or {}, "_procs": procs}
    night["started_iso"] = iso(night.get("started"))
    night["end_iso"] = iso(night.get("end"))
    night["end_planned_iso"] = iso(night.get("end_planned"))
    night["elapsed_s"] = now - night["started"] if night.get("started") and night["running"] else None
    night["remaining_s"] = night["end"] - now if night.get("end") else None

    acq = {}
    if out:
        log = os.path.join(layout.Paths(out).acquisition, "acquisition.log")
        parser = acq_parser(log)
        parser.update(log)
        status, msgs = parser.since(night.get("started"))
        acq["log"] = log
        if status:
            last = status[-1]
            acq["last"] = last
            acq["age_s"] = now - last["t"] if last["t"] else None
            if len(status) >= 2 and status[-1]["t"] and status[-2]["t"] and status[-1]["t"] > status[-2]["t"] \
                    and status[-1]["grabbed"] >= status[-2]["grabbed"]:
                acq["grab_fps"] = (status[-1]["grabbed"] - status[-2]["grabbed"]) / (status[-1]["t"] - status[-2]["t"])
            acq["gaps_5min"] = delta_since(status, "gaps", 300)
            acq["err_5min"] = delta_since(status, "err", 300)
            acq["overflow_5min"] = delta_since(status, "overflow", 300)
            acq["dropped_5min"] = delta_since(status, "dropped", 300)
            acq["sent_5min"] = delta_since(status, "sent", 300)
        acq["history"] = history(status)
        # (not the line a driver writes for each segment it opens: one every two minutes, they would be all there is)
        acq["messages"] = [{"t": iso(m["t"]), "msg": m["msg"]} for m in msgs
                           if not m["msg"].startswith(("grabbed=", "(II) segment "))][-40:]
        settings = [m for m in msgs if m["msg"].startswith("(II) camera settings")]
        acq["camera_settings"] = settings[-1]["msg"] if settings else None
        recent_err = [m for m in msgs if m["msg"].startswith("(EE)") and m["t"] and now - m["t"] < 600]
        acq["recent_errors"] = [m["msg"] for m in recent_err[-5:]]
        acq["session"] = session_info(out)
        b["fmdt"] = fmdt_info(out, night.get("started"), procs)
        b["meteors"] = meteors_info(out, b["fmdt"]["launch"])
        b["keeper"] = keeper_info(out, b["_plan"], b["_run"], now)
        b["encoder"] = codec.info(out, b["_plan"], b["_run"], now, night["running"])
        k = b["_run"].get("keeper") or {}   # the buffer (s) of a night whose keeper removes now, else None
        b["_removes"] = (keepmode.by_start(b["_plan"]) or {}).get("buffer_s") if night["running"] and k.get("mode") == "meteors" and k.get("pid") else None
        summ = final_summary(out, night.get("started"))
        if summ:
            b["summary"] = summ
    b["acq"] = acq
    b["paths"] = paths_info(night, procs, b.get("fmdt"))
    if night.get("console_log"):
        b["console_tail"] = tail_lines(night["console_log"], 40)

    # its disk
    df = next((f for f in fl if f["write"] and f["state"] == "ok" and f["default"]), None) or \
        next((f for f in fl if f["write"] and f["state"] == "ok"), None)
    where = out or (df or {}).get("path")
    dmount = (disk_of(where) or fs_root(where)) if where else None
    inner = bool(dmount) and on_internal(where)   # the night is on the internal disk: named as its line of Monitor
    dname = "" if not dmount else INTERNAL if inner else os.path.basename(dmount.rstrip("/")) or dmount
    disk = {"mount": dmount, "name": dname, "label": dname, "mounted": bool(dmount), "internal": inner}
    free, total = disk_free_gb(where) if where else (None, None)
    disk.update(free_gb=free, total_gb=total, int_free_gb=internal[0], int_total_gb=internal[1], int_speed=internal[2] if len(internal) > 2 else None)
    rate = None
    last = acq.get("last")
    try:
        fb = int(acq.get("session", {}).get("frame_bytes", 0))
    except (TypeError, ValueError):
        fb = 0
    if night["running"] and last and fb and last["disk_fps"] > 0:
        rate = last["disk_fps"] * fb * 3600 / 1e9
        if str(acq.get("session", {}).get("compression") or "none") != "none":   # compressed segments: what is really written
            ratio = recent_ratio(out, fb)
            if ratio:
                disk.update(rate_raw_gb_h=rate, compress_ratio=round(ratio, 2), compression=acq["session"]["compression"])
                rate /= ratio
    disk["rate_gb_h"] = rate
    disk["disks"] = disks
    disk["folders"] = fl   # Start: the folders it may record in, refreshed with the status
    keep = b["_plan"].get("min_free_gb") if night["running"] else None
    b["_keep"] = 20.0 if keep is None else float(keep)   # --min-free-gb: the driver stops writing segments below it
    b["disk"] = disk
    seen = camera_seen(night.get("camera_key") or "%s:%s" % ((b["_plan"].get("driver") or {}).get("name", ""),
                                                             b["_plan"].get("camera"))) if night["running"] else None
    b["camera_usb"] = seen is not False
    b["_seen"] = seen
    b["black"] = black_clip(night, procs) if night["running"] or not many else None
    b["phase"] = "stopping" if night.get("stopping") else ("running" if night["running"] else
                                                           ("failed" if night.get("status") == "failed" else
                                                            "finished" if out and (b.get("summary") or night.get("status") == "finished")
                                                            else "idle"))
    return b


def disk_rate(on):
    """(GB/h that stay on a disk, GB still to come before anything goes) for the cameras (their blocks) that record on it. A night
    that keeps only its meteors fills its buffer, then only its events stay (counted as a share of the raw data); one recorded in
    full in videos keeps the videos, and the raw files its encoder does not get to (once a first one was encoded)."""
    rate = room = 0.0
    for x in on:
        r = x["disk"]["rate_gb_h"] or 0
        if x.get("_removes"):
            room += r * max(0.0, x["_removes"] - (x["night"].get("elapsed_s") or 0)) / 3600.0
            r *= EVENTS_SHARE
        else:
            r = codec.stays(r, x.get("encoder")) or r
        rate += r
    return rate, room


def keeper_alerts(b, running, paused_fmdt, alert):
    """The alerts of FMDT stopped on purpose and of what a night that keeps the meteors only removed without analysis.
    b: the block of the camera (its "_plan", "_run", "disk", "_keep", "keeper"); alert(level, text, key=)."""
    kr0 = b["_run"].get("keeper") if isinstance(b["_run"].get("keeper"), dict) else {}
    removes = bool(running and keepmode.by_start(b["_plan"]) and kr0.get("pid") and kr0.get("mode") == "meteors")
    if paused_fmdt and removes:
        # Meteors only: what FMDT has not looked at is never removed while it is stopped on purpose, so the disk fills
        # at the rate of the camera (the hours left shown for the disk count on the images being removed)
        rate, free = b["disk"].get("rate_gb_h"), b["disk"].get("free_gb")
        left = " (about %s left at this rate)" % fmt_left(max(0.0, free - b["_keep"]) / rate) if rate and free is not None else ""
        alert("warn", "FMDT stopped from the dashboard: no detection, and in Meteors only NOTHING recorded meanwhile is removed: the disk "
              "fills at the rate of the camera%s; Start FMDT in Monitor (those images then get a second look of FMDT)" % left, key="fmdt-paused")
    elif paused_fmdt:
        alert("warn", "FMDT stopped from the dashboard: no detection (the raw recording goes on); Start FMDT in Monitor",
              key="fmdt-paused")
    ks = (b.get("keeper") or {}).get("state") if isinstance(b.get("keeper"), dict) else None
    if removes and isinstance(ks, dict) and ks.get("pid") == kr0.get("pid") and type(ks.get("unanalysed")) is int and ks["unanalysed"] > 0:
        fps = ks.get("fps") if type(ks.get("fps")) in (int, float) and ks["fps"] > 0 else None
        alert("error", "Meteors only: %s REMOVED WITHOUT ANALYSIS: FMDT did not look at them, and no second look of FMDT read "
              "them before they left the buffer" % (("%d s of images" % round(ks["unanalysed"] / fps) if ks["unanalysed"] < 60 * fps else "%s of images" % fmt_left(ks["unanalysed"] / fps / 3600.0))
                 if fps else "%d images" % ks["unanalysed"]),
              key="keep-unanalysed")


def camera_alerts(now, b, many, alert0):
    """The alerts of the night of one camera; with several cameras shown, each says its camera, and its key the runner
    (a failure of a night keeps its key: its id names the runner already)."""
    night, acq, disk, procs = b["night"], b["acq"], b["disk"], b["_procs"]
    out, rid, name = night.get("out"), night.get("runner"), night.get("camera_name") or night.get("camera")
    seen = b.pop("_seen", None)

    def alert(level, msg, key=None):
        key = key or msg
        if rid and not key.startswith("night-failed|"):
            key = "%s@%s" % (key, rid)
        alert0(level, "camera %s: %s" % (name, msg) if many and name else msg, key)

    running = night["running"]
    fstate = night.get("fmdt_state")
    paused_fmdt = running and fstate == "paused"
    acked = nightctl.acknowledged()
    last = acq.get("last")
    if "fmdt" in b:
        b["fmdt"].update(paused=paused_fmdt, state=fstate, enabled=night.get("fmdt_enabled"), why_off=night.get("fmdt_why_off"),
                         error=night.get("fmdt_error"), preset=night.get("fmdt_preset"))
    keeper_alerts(b, running, paused_fmdt, alert)
    codec.alerts(b.get("encoder"), running and not night.get("stopping"), alert)
    if running and fstate == "given_up":
        eid = night.get("fmdt_error_id") or "fmdt-given-up"
        alert("warn" if eid in acked else "error", night.get("fmdt_error") or "FMDT given up", key="night-failed|" + eid)
    elif running and fstate == "waiting" and (b["_run"].get("fmdt") or {}).get("quick_failures"):
        q = b["_run"]["fmdt"]["quick_failures"]
        alert("warn", "FMDT ended after less than a minute, %d time(s) in a row (crash?): started again; given up at 5" % q,
              key="fmdtrestart|%d" % q)
    if running and not night.get("fmdt_enabled"):
        alert("warn", "no detection during this night: %s" % (night.get("fmdt_why_off") or "FMDT off"), key="fmdt-off")
    if running and b["_plan"].get("ageing_why"):   # a scheduled night whose old events cannot be compressed as asked
        alert("warn", "%s: the events of this night stay as they are" % b["_plan"]["ageing_why"], key="ageing-off")
    keep, kr = b["_plan"].get("keep"), b["_run"].get("keeper")
    keep, kr = keep if isinstance(keep, dict) else {}, kr if isinstance(kr, dict) else {}
    if running and keep.get("asked") == "meteors":   # a scheduled night that could not keep only its meteors
        alert("warn", "Meteors only was asked: %s" % keep.get("why"), key="keep-full")
    elif (running and not night.get("stopping") and keepmode.by_start(b["_plan"]) and kr   # (a night that ends has no keeper: no alert)
          and (kr.get("off") or (kr.get("pid") and kr.get("mode") != "meteors"))):
        alert("error", "Meteors only: NOTHING IS REMOVED now (%s): the night is recorded in full and the disk fills at the rate of "
              "the camera" % (kr.get("off") and "the keeper stopped: %s" % kr["off"] or "the conditions of the mode do not hold, see the log of the night"),
              key="keep-off")
    if (night.get("status") in ("failed", "refused") or night.get("ended_by") == "disk") and night.get("error_id"):   # an error until acknowledged, then a reminder
        alert("warn" if night["error_id"] in acked else "error", "THE NIGHT STOPPED: %s" % night.get("error"),
              key="night-failed|" + night["error_id"])
    if night.get("runner_lost"):
        eid = "%srunner-lost-%s" % (rid + "/" if rid else "", night.get("launch"))
        alert("warn" if eid in acked else "error", "THE NIGHT STOPPED: its night runner is gone (status %s, nothing written "
              "for two minutes): see systemctl --user status %s" % (night.get("status"), nightctl.unit_of(rid)),
              key="night-failed|" + eid)
    if night.get("status") == "interrupted" and not running and night.get("end") and now < night["end"]:
        alert("error" if not night.get("restart_after_reboot") else "warn",
              "the night was interrupted by the system (shutdown, or its unit stopped)%s" %
              (": it resumes when the machine starts again" if night.get("restart_after_reboot") else
               ": it is not restarted (start it again from Start)"), key="night-interrupted|%s" % night.get("launch"))
    if running:
        if night.get("waiting") and night.get("clock_wrong"):   # (said here whatever became of its schedule)
            alert("error", "the night does not resume: the clock of the machine is not synchronized and said a time before the "
                  "last one this night wrote (a machine without a clock battery, after a power cut?). It waits until the clock "
                  "is synchronized (a GPS fix, Internet: Machine > Time). With no source of time: stop the night, then choose "
                  "Manual as the time source and set the time (Machine tab, Time)%s"
                  % (": its schedule starts the night of this evening again" if night.get("scheduled") else ", and start the night again"),
                  key="night-clock")
        elif night.get("waiting"):
            alert("warn", "the night waits for %s before recording" % night["waiting"], key="night-waiting")
        for ev in night.get("events") or []:
            if "resumed" in ev.get("msg", "") and ev.get("t", "") >= iso(now - 3600):
                alert("warn", "%s at %s UTC" % (ev["msg"], ev["t"][11:16]), key="night-resumed|%s" % ev["t"])
        if procs["run_night"] and not procs["acq"] and night.get("status") == "running":
            alert("error" if night.get("elapsed_s", 0) and night["elapsed_s"] > 30 else "warn",
                  "the night runner runs but the camera driver does not", key="no-driver")
        if last is None:
            if night.get("elapsed_s") and night["elapsed_s"] > 40 and night.get("status") == "running":
                alert("error", "no status line in acquisition.log yet")
        elif not night.get("waiting"):   # (a resume that waits before it records: no driver runs, the last line and
            if acq.get("age_s") is not None and acq["age_s"] > 3 * STATUS_PERIOD_S + 5:   # its counts are of a launch before)
                alert("error", "no status line for %d s (camera lost? acquisition stuck?)" % acq["age_s"], key="nostatus")
            if acq["gaps_5min"] > 0:
                alert("error", "camera frame gaps: +%d in the last 5 min (total %d)" % (acq["gaps_5min"], last["gaps"]), key="gaps|5")
            elif last["gaps"] > 0:
                alert("warn", "camera frame gaps since start: %d" % last["gaps"], key="gaps|all")
            if acq["overflow_5min"] > 0:
                alert("error", "RAM pool overflow: +%d frames lost in the last 5 min" % acq["overflow_5min"], key="ovf|5")
            elif last["overflow"] > 0:
                alert("warn", "RAM pool overflows since start: %d" % last["overflow"], key="ovf|all")
            if acq["err_5min"] > 0:
                alert("warn", "grab errors: +%d in the last 5 min" % acq["err_5min"], key="graberr")
            if last.get("raw_paused"):
                alert("error", "RAW RECORDING PAUSED: the disk is full; FMDT only. It starts again when there is room%s"
                      % ("; if there is none by %s UTC, the night stops" % night["disk_full_at"][11:16] if night.get("disk_full_at") else ""), key="rawpaused")
            elif last["raw_disabled"]:
                alert("error", "RAW RECORDING DISABLED (disk full or write error), FMDT only")
            if last["pool_free"] < 0.5 * last["pool"]:
                alert("warn", "RAM pool half full (%d/%d free): disk too slow?" % (last["pool_free"], last["pool"]), key="pool")
            # (a run that has just started: the last line of the driver may be from before it, the FIFO closed)
            if last["fmdt"] == "OFF" and fstate == "running" and time.time() - (night.get("fmdt_run_started") or 0) > 25:
                alert("error" if not procs["fmdt"] else "warn", "FMDT not connected to the FIFO", key="fmdt-fifo")
            if acq["dropped_5min"] > 0:
                tot = acq["dropped_5min"] + acq["sent_5min"]
                alert("warn", "FMDT too slow: %d frames dropped in the last 5 min (%.1f%%)"
                      % (acq["dropped_5min"], 100.0 * acq["dropped_5min"] / max(1, tot)), key="fmdtdrop")
            gf = acq.get("grab_fps")
            if gf is not None and gf < 20:
                alert("warn", "low frame rate: %.1f fps" % gf, key="lowfps")
        for m in acq.get("recent_errors", [])[-2:]:
            alert("error", m)
        hl = disk.get("hours_left")
        if hl is not None:   # one alert per threshold crossed: each new step is a new key, so the page flashes again
            full_at = time.strftime("%H:%M", time.gmtime(now + hl * 3600))
            step = next((x for x in (1 / 6, 0.5, 1, 2, 3) if hl < x), None)
            late = disk.get("enough_until_end") is False
            if step is not None or late:
                lvl = "error" if hl < 1 else "warn"
                alert(lvl, "disk %s: about %s of recording left (full at %s UTC%s)"
                      % (disk["label"], fmt_left(hl), full_at, ", BEFORE the planned end" if late else ""),
                      key="disk-left|%s-%s" % (step, late))
        rem = night["end"] - now if night.get("end") else None
        if rem is not None and rem > 0 and not night.get("stopping"):   # reminders before the planned stop
            step = next((x for x in (1, 5, 10, 30, 60) if rem < x * 60), None)
            if step is not None:
                alert("warn", "the night stops in %s, at %s UTC (%s)"
                      % (fmt_left(rem / 3600) if rem >= 60 else "%d s" % rem, time.strftime("%H:%M", time.gmtime(night["end"])),
                         "moved %s from the dashboard" % night["end_override"] if night.get("end_override") else "end set at the start"),
                      key="end-soon|%d" % step)
        if not night.get("simulated") and seen is False and not night.get("waiting"):   # waiting: said above
            alert("error", "camera %s no longer seen by its driver (unplugged?)" % night.get("camera"), key="camera-gone")
        if not disk["mounted"]:
            alert("error" if not night.get("waiting") else "warn",
                  "DISK LOST: %s is no longer mounted (%s): nothing is recorded" % (disk["label"], disk["mount"]),
                  key="disk-unmounted")
    if running and out:
        cur = next((d for d in disk["disks"] if d["mount"] == disk["mount"]), None)
        if disk["mounted"] and cur and cur.get("ro"):
            alert("error", "DISK READ-ONLY: %s was remounted read-only (write error?): nothing is recorded" % disk["label"],
                  key="disk-ro")
        if disk["mounted"] and not os.path.isdir(out):
            alert("error", "night folder gone: %s" % out, key="out-gone")
        elif disk["mounted"]:
            seg, mt = newest_segment(out)
            el = night.get("elapsed_s") or 0
            lr = acq.get("last") or {}
            ending = night.get("stopping") or (night.get("end") and now > night["end"] - 10)
            if (not lr.get("raw_disabled") and not ending and el > 60 and (mt is None or now - mt > 30)
                    and night.get("status") == "running" and not night.get("waiting")):   # the driver up for 8 s at least
                alert("error", "raw segments not written for %s on %s (disk lost? write error?)"
                      % ("ever" if mt is None else "%d s" % (now - mt), disk["label"]), key="seg-stale")
    if running and b["_plan"].get("time_log", b["_plan"].get("gps_log")) and not procs["gps"] \
            and (night.get("elapsed_s") or 0) > 60 and not b["_run"].get("gps_missing") and gps_expected():
        alert("warn", "GPS log stopped: gpspipe no longer runs (positions not recorded in gps_*.json)", key="gps-log")
    black = b.get("black")
    if black and black["real"] and black["clipped"]:
        alert("warn", "black level clipped: %.0f %% of the pixels are at 0 (the camera cuts the dark half of the sky noise: "
              "raise BlackLevel in its configuration)" % black["zero_pct"], key="blackclip")
