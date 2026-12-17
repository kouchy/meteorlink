#!/usr/bin/env python3
"""MeteorLink · night control and review: web dashboard of the whole-night meteor acquisition on `meteor`.

Standard library only (Python >= 3.8). Serves a single page (static/index.html) and a small JSON API:
  - pre-flight checks (disks, clock/chrony, GPS, camera, Pylon Viewer, binaries, usbfs)
  - start a night: run_night.sh is launched inside a dedicated tmux server (`tmux -L geminids`), so closing the
    dashboard, the browser, the RDP or SSH link never stops the acquisition; the dashboard is stateless and
    re-attaches to a running night by scanning /proc
  - monitor: parses acquisition.log status lines, FMDT runs, meteor clips, disk autonomy, clock and GPS
  - stop: SIGTERM to run_night.sh (clean shutdown), then shows the final summary
  - camera: `basler_meteor_night --configure-only`, and a live view (latest frame of the raw segment being written,
    or a short RAM preview acquisition when no night is running)

Usage: python3 server.py [--port 8765] [--bind 0.0.0.0]
"""

import argparse
import glob
import json
import os
import re
import threading
import time
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import demo
import machine
import sounds
import replay
import roles
import segz

from acqlog import ACQ_LOG
from camera import configure_camera, preview_state, start_preview, stop_preview
from checks import CAM_USB, CLOCK, GPS, check_clock, preflight
from core import (
    CFG, DEMO, GB_PER_HOUR, HERE, STATE_DIR, STATE_FILE, STATUS_PERIOD_S, disk_free_gb, is_mountpoint, iso,
    read_json, tail_lines,
)
from demomode import demo_analyze, demo_cleanup, demo_info, demo_prepare
from disks import DISK_LABELS, disk_of, mount_ssd, mounted_disks, night_dir
from fmdt import (
    DEMO_PRESET, FMDT_PARAMS, FMDT_PAUSE, MISSION_PRESET, PRESETS_FILE, apply_fmdt_live, fmdt_info, fmdt_pause,
    live_files, load_presets, preset_values, rn_fmdt_params, save_preset,
)
from frames import black_clip, black_measure, compress_estimate, live_frame, recent_ratio
from launch import START_GRACE_S, defaults, end_watch, set_night_end, start_night, stop_night
from logs import log_view
from night import current_night, delta_since, history, meteors_info, newest, session_info
from options import check_options_api
from procs import CLK_TCK, scan_procs
from review import (
    clip_allowed, demo_frame, gt_count, gt_delete, gt_export, gt_file, gt_list, gt_redo, gt_save, gt_undo,
    replay_frame, replay_info, replay_sources, web_clip,
)
from runnight import default_night, expand_rn, run_night_defaults

ROLES = roles.Roles(os.path.join(STATE_DIR, "operator_password.json"))   # operator / observer, people connected (roles.py)


def dir_summary(pattern):
    n, size = 0, 0
    for p in glob.glob(pattern):
        try:
            size += os.path.getsize(p)
            n += 1
        except OSError:
            pass
    return n, size


def paths_info(night, procs, fmdt):
    """Where the night reads and writes (for the Files & folders panel)."""
    out = night.get("out")
    rnd = run_night_defaults()
    rn = procs["run_night"][0] if procs["run_night"] else None
    env = rn["env"] if rn else (read_json(STATE_FILE, {}) or {}).get("env", {})
    planned = not out
    if planned:  # nothing started yet: show where the next night would go
        env = {}
        out = night_dir(default_night())
    nightn = env.get("NIGHT") or os.path.basename(out)
    get = lambda var: env.get(var) or expand_rn(rnd.get(var, ""), nightn)
    w, r = [], []
    if out:
        n, size = dir_summary(os.path.join(out, "seg_*.bin"))
        nz, zsize = dir_summary(os.path.join(out, "seg_*" + segz.EXT))   # compressed segments (docs/segment-format.md)
        w.append(("Night folder (%s)" % os.path.basename(disk_of(out) or "disk"), out, ""))
        w.append(("Raw video segments", os.path.join(out, "seg_<UTC>.bin + .csv"), "%d files, %.1f GB" % (n, size / 1e9)))
        if nz:
            w.append(("Compressed video segments", os.path.join(out, "seg_<UTC>%s + .csv" % segz.EXT), "%d files, %.1f GB" % (nz, zsize / 1e9)))
        n, size = dir_summary(os.path.join(out, "meteors", "*.mp4"))
        w.append(("Meteor clips (mp4)", os.path.join(out, "meteors"), "%d clips, %.1f MB" % (n, size / 1e6)))
        if fmdt and fmdt.get("current_dir"):
            w.append(("FMDT tracks (current run)", os.path.join(fmdt["current_dir"], "tracks.txt"), ""))
            try:
                with open(os.path.join(fmdt["current_dir"], "log_path.txt")) as f:
                    w.append(("FMDT per-frame logs (internal disk)", f.read().strip(), ""))
            except OSError:
                pass
        else:
            w.append(("FMDT tracks", os.path.join(out, "fmdt", "<launch>_run_<N>", "tracks.txt"), ""))
            w.append(("FMDT per-frame logs (internal disk)", os.path.join(get("LOGS"), "<launch>_run_<N>", "log"), ""))
        w.append(("FMDT frame -> UTC index", os.path.join(out, "fmdt_index.csv"), ""))
        gtf = gt_file(out)
        ngt = "%d labels" % gt_count(gtf)
        w.append(("Ground truth (labels made by hand in Camera / Replay)", gtf,
                  ngt if os.path.exists(gtf) else "created with the first label"))
        w.append(("Acquisition log", os.path.join(out, "acquisition.log"), ""))
        w.append(("Final summaries", os.path.join(out, "summary_<UTC>.txt"), ""))
        w.append(("Camera settings applied", os.path.join(out, "session_<UTC>.json, camera_config*.pfs"), ""))
        w.append(("Clock / GPS", os.path.join(out, "clock_sync.csv, gps_<launch>.json, chrony_*.txt"), ""))
    if night.get("console_log"):
        w.append(("run_night.sh console (internal disk)", night["console_log"], ""))
    if planned:
        fpv, src = preset_values(MISSION_PRESET), "mission preset (next start)"
    else:
        rnp = rn_fmdt_params()
        fpv = {k: env.get(var) or rnp.get(k) for k, var, _, _, _ in FMDT_PARAMS}
        if fmdt and fmdt.get("params"):  # values really used by the current FMDT run (fmdt_params.txt)
            fpv = fmdt["params"]
        st = read_json(STATE_FILE, {}) or {}
        mine = env.get("DASHBOARD_LAUNCH") == st.get("tag")
        src = "preset %s" % st["fmdt_preset"] if st.get("fmdt_preset") and mine else "run_night.sh"
        if mine and st.get("fmdt_applied"):
            src = "applied live at %s" % st["fmdt_applied"][-1]["t"][11:19]
    r.append(("FMDT detection settings", " ".join("%s %s" % (o, fpv.get(k)) for k, _, o, _, _ in FMDT_PARAMS), src))
    r.append(("FMDT presets (dashboard)", PRESETS_FILE,
              "saved presets: " + (", ".join(sorted((read_json(PRESETS_FILE, {}) or {}).keys())) or "none")
              if os.path.exists(PRESETS_FILE) else "not created yet: built-in values"))
    live, _ = live_files(env)
    r.append(("FMDT values applied live", live, "present (read at each FMDT start)" if os.path.exists(live)
              else "none"))
    r.append(("Camera .pfs loaded first", get("CAM_PFS"), ""))
    r.append(("Acquisition script", os.path.join(CFG["acq_dir"], "run_night.sh"), ""))
    r.append(("Acquisition program", get("ACQ_BIN"), ""))
    r.append(("FMDT program", get("FMDT_BIN"), ""))
    r.append(("Camera -> FMDT pipe (FIFO)", get("FIFO"), ""))
    fmt = lambda rows: [{"what": a, "path": b, "info": c} for a, b, c in rows]
    return {"write": fmt(w), "read": fmt(r), "base": CFG["base"], "planned": planned, "night": nightn}


class SysMonitor:
    PERIOD = 5.0

    def __init__(self):
        self.lock = threading.Lock()
        self.last, self.history = {}, []
        self._cpu0, self._proc0, self._sw0, self._swin0, self._swin_since = None, {}, None, None, None
        self._temps = []   # (t, °C) every second over the last 30 s: the CPU package jumps to ~90 °C for < 0.5 s
                           # on turbo bursts, so a single reading every 5 s raised false "temperature high" alerts

    @staticmethod
    def _cpu_times():
        with open("/proc/stat") as f:
            v = [int(x) for x in f.readline().split()[1:]]
        idle = v[3] + (v[4] if len(v) > 4 else 0)  # idle + iowait
        return sum(v[:8]), idle, v[4] if len(v) > 4 else 0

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

    def sample(self):
        now = time.time()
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
                "temp_c": self._temp(), **self._temp_stats(), "ram_total_gb": mem.get("MemTotal", 0) / 1e9,
                "ram_avail_gb": mem.get("MemAvailable", 0) / 1e9,
                "swap_used_gb": (mem.get("SwapTotal", 0) - mem.get("SwapFree", 0)) / 1e9,
                "shm_gb": mem.get("Shmem", 0) / 1e9}
        snap["ram_used_gb"] = snap["ram_total_gb"] - snap["ram_avail_gb"]
        try:  # swap activity (pages/s): a big swap *usage* with no activity is just old pages, not memory pressure
            with open("/proc/vmstat") as f:
                vm = dict(l.split() for l in f if l.startswith(("pswpin ", "pswpout ")))
            sw = int(vm.get("pswpin", 0)) + int(vm.get("pswpout", 0))
            swin = int(vm.get("pswpin", 0))
        except (OSError, ValueError):
            sw = swin = None
        try:  # kernel memory pressure (PSI): % of the last 10 s some task waited for memory
            with open("/proc/pressure/memory") as f:
                snap["mem_psi_some10"] = float(f.readline().split()[1].split("=")[1])
        except (OSError, ValueError, IndexError):
            pass
        if self._cpu0:
            dt_tot = tot - self._cpu0[0]
            if dt_tot > 0:
                snap["cpu_pct"] = 100.0 * (1 - (idle - self._cpu0[1]) / dt_tot)
                snap["iowait_pct"] = 100.0 * (iow - self._cpu0[2]) / dt_tot
            dt = now - self._cpu0[3]
            for g in groups:
                cpu, rss, n = 0.0, 0, 0
                for (gg, pid), (ct, r) in cur.items():
                    if gg != g:
                        continue
                    n += 1
                    rss += r
                    if (gg, pid) in self._proc0:
                        cpu += 100.0 * (ct - self._proc0[(gg, pid)][0]) / dt  # % of ONE core
                snap[g] = {"cpu_pct_core": cpu if n else None, "rss_gb": rss / 1e9 if n else None}
            if sw is not None and self._sw0 is not None:
                snap["swap_pages_s"] = (sw - self._sw0) / dt
                snap["swap_in_s"] = (swin - self._swin0) / dt
        # Real memory pressure, not the kernel's routine swap-out of idle pages (swappiness 60 swaps cold pages out
        # in bursts to keep the page cache even with GBs available): sustained swap-IN (active programs waiting for
        # their pages back) for >= 30 s, or a kernel memory pressure (PSI some avg10) above 10 %.
        if (snap.get("swap_in_s") or 0) > 100:
            self._swin_since = self._swin_since or now
        else:
            self._swin_since = None
        snap["swap_in_sustained_s"] = now - self._swin_since if self._swin_since else 0
        snap["mem_pressure"] = snap["swap_in_sustained_s"] >= 30 or (snap.get("mem_psi_some10") or 0) > 10
        self._cpu0, self._proc0, self._sw0, self._swin0 = (tot, idle, iow, now), cur, sw, swin
        with self.lock:
            self.last = snap
            if "cpu_pct" in snap:
                self.history.append({"t": now, "cpu": round(snap["cpu_pct"], 1), "ram": round(snap["ram_used_gb"], 2),
                                     "fmdt_cpu": round((snap.get("fmdt") or {}).get("cpu_pct_core") or 0, 1),
                                     "iowait": round(snap.get("iowait_pct", 0), 1)})
                del self.history[:-4320]  # 6 h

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
        n = 0
        while True:
            try:
                self._temp_tick()
                if n % int(self.PERIOD) == 0:
                    self.sample()
            except Exception as e:  # keep sampling whatever happens
                print("sysmon:", e, flush=True)
            n += 1
            time.sleep(1.0)

    def status(self, max_points=360):
        with self.lock:
            h = self.history
            if len(h) > max_points:
                step = len(h) / max_points
                h = [h[int(i * step)] for i in range(max_points)]
            return dict(self.last, history=list(h))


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
        with os.scandir(out) as it:
            for e in it:
                if e.name.startswith("seg_") and e.name.endswith((".bin", segz.EXT)) and (best is None or e.name > best.name):
                    best = e
        return (best.path, best.stat().st_mtime) if best else (None, None)
    except OSError:
        return None, None


def build_status():
    now = time.time()
    night, procs, state = current_night()
    out = night.get("out")
    alerts = []
    if not night["running"] and not procs["run_night"]:
        # live FMDT values only make sense during a night: never let them leak into a later (manual) run_night.sh
        live, _ = live_files()
        if os.path.exists(live) and not (state.get("started") and now - state["started"] < START_GRACE_S):
            try:
                os.remove(live)
            except OSError:
                pass

    def alert(level, msg, key=None):   # key: stable id of the condition (the page flashes when a new one appears)
        alerts.append({"level": level, "msg": msg, "key": key or msg})

    r = {"now": iso(now), "now_epoch": now, "night": night, "preview": preview_state(procs),
         "procs": {k: [{"pid": p["pid"], "argv": " ".join(p["argv"])[:400], "start": iso(p["start"])} for p in v]
                   for k, v in procs.items()}}
    started = night.get("acq_started") or night.get("started")
    r["night"]["started_iso"] = iso(night.get("started"))
    r["night"]["end_iso"] = iso(night.get("end"))
    r["night"]["end_planned_iso"] = iso(night.get("end_planned"))
    r["night"]["elapsed_s"] = now - night["started"] if night.get("started") and night["running"] else None
    r["night"]["remaining_s"] = night["end"] - now if night.get("end") else None

    acq = {}
    if out:
        log = os.path.join(out, "acquisition.log")
        ACQ_LOG.update(log)
        status, msgs = ACQ_LOG.since(night.get("started"))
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
        acq["messages"] = [{"t": iso(m["t"]), "msg": m["msg"]} for m in msgs if not m["msg"].startswith("grabbed=")][-40:]
        settings = [m for m in msgs if m["msg"].startswith("(II) camera settings")]
        acq["camera_settings"] = settings[-1]["msg"] if settings else None
        recent_err = [m for m in msgs if m["msg"].startswith("(EE)") and m["t"] and now - m["t"] < 600]
        acq["recent_errors"] = [m["msg"] for m in recent_err[-5:]]
        sess = session_info(out)
        acq["session"] = sess
        r["fmdt"] = fmdt_info(out, night.get("started"), procs)
        r["meteors"] = meteors_info(out, r["fmdt"]["launch"])
        summ = newest(os.path.join(out, "summary_*.txt"))
        if summ and (not night.get("started") or os.path.getmtime(summ) >= night["started"]):
            with open(summ, errors="replace") as f:
                r["summary"] = {"path": summ, "text": f.read()}
    r["acq"] = acq
    r["paths"] = paths_info(night, procs, r.get("fmdt"))
    if night.get("console_log"):
        r["console_tail"] = tail_lines(night["console_log"], 40)

    # disk
    dmount = (disk_of(out) if out else None) or CFG["disk"]
    disk = {"mount": dmount, "name": os.path.basename(dmount), "label": os.path.basename(dmount.rstrip("/")) or dmount,
            "mounted": is_mountpoint(dmount)}
    free, total = disk_free_gb(out or CFG["base"])
    disk.update(free_gb=free, total_gb=total)
    ifree, itotal = disk_free_gb(os.path.expanduser("~"))  # internal disk: FMDT per-frame logs, dashboard state, console logs
    disk.update(int_free_gb=ifree, int_total_gb=itotal)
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
    disks = mounted_disks()
    for d in disks:   # hours of recording each disk can still hold (at the current rate, else Mono12p)
        d["current"] = d["mount"] == dmount
        r_ = rate or GB_PER_HOUR["Mono12p"]
        d["hours_left"] = max(0.0, d["free_gb"] - 20.0) / r_ if d["free_gb"] is not None else None
    disk["disks"] = disks
    if rate and free is not None:
        usable = max(0.0, free - 20.0)  # --min-free-gb default
        disk["hours_left"] = usable / rate
        if night.get("end"):
            disk["enough_until_end"] = now + disk["hours_left"] * 3600 >= night["end"]
    r["disk"] = disk

    clock = CLOCK.get()
    r["clock"] = {k: v for k, v in clock.items() if k not in ("tracking", "sources")}
    sysm = SYSMON.status()
    r["sys"] = sysm
    r["camera_usb"] = CAM_USB.get()["ok"]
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
    gps = GPS.get()
    r["gps"] = gps

    # --- alerts -------------------------------------------------------------------------------------------------
    running = night["running"]
    paused_fmdt = running and os.path.exists(FMDT_PAUSE)
    if "fmdt" in r:
        r["fmdt"]["paused"] = paused_fmdt
    if paused_fmdt:
        alert("warn", "FMDT stopped from the dashboard since %s: no detection (the raw recording goes on); Start FMDT in Monitor"
              % (open(FMDT_PAUSE).read().strip()[11:16] + " UTC"), key="fmdt-paused")
    if running:
        if procs["run_night"] and not procs["acq"]:
            alert("error" if night.get("elapsed_s", 0) and night["elapsed_s"] > 30 else "warn",
                  "run_night.sh is running but basler_meteor_night is not")
        if procs["acq"] and not procs["run_night"]:
            alert("warn", "basler_meteor_night runs without run_night.sh (FMDT will not be restarted)")
        if last is None:
            if night.get("elapsed_s") and night["elapsed_s"] > 40:
                alert("error", "no status line in acquisition.log yet")
        else:
            if acq.get("age_s") is not None and acq["age_s"] > 3 * STATUS_PERIOD_S + 5:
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
            if last["raw_disabled"]:
                alert("error", "RAW RECORDING DISABLED (disk full or write error), FMDT only")
            if last["pool_free"] < 0.5 * last["pool"]:
                alert("warn", "RAM pool half full (%d/%d free): disk too slow?" % (last["pool_free"], last["pool"]), key="pool")
            if last["fmdt"] == "OFF":
                if paused_fmdt:
                    pass
                else:
                    alert("error" if not procs["fmdt"] else "warn", "FMDT not connected to the FIFO")
            if acq["dropped_5min"] > 0:
                tot = acq["dropped_5min"] + acq["sent_5min"]
                alert("warn", "FMDT too slow: %d frames dropped in the last 5 min (%.1f%%)"
                      % (acq["dropped_5min"], 100.0 * acq["dropped_5min"] / max(1, tot)), key="fmdtdrop")
            gf = acq.get("grab_fps")
            if gf is not None and gf < 20:
                alert("warn", "low frame rate: %.1f fps" % gf, key="lowfps")
        for m in acq.get("recent_errors", [])[-2:]:
            alert("error", m)
        applied = len(state.get("fmdt_applied", [])) if state and night.get("from_dashboard") else 0
        unplanned = r.get("fmdt", {}).get("restarts", 0) - applied  # "Apply now" restarts FMDT on purpose
        if unplanned > 0:
            alert("warn", "FMDT restarted %d time(s) (crash?)" % unplanned, key="fmdtrestart|%d" % unplanned)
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
                         "moved earlier from the dashboard" if night.get("end_override") else "--until given at the start"),
                      key="end-soon|%d" % step)
        if not night.get("emulator") and not CAM_USB.get()["ok"]:
            alert("error", "camera 2676:ba02 not seen on USB")
    if not disk["mounted"] and (running or not any(d["mounted"] for d in disk["disks"])):
        alert("error" if running else "warn", ("DISK LOST: %s is no longer mounted (%s): nothing is recorded" if running
                                                else "disk %s not mounted (%s)") % (disk["label"], dmount), key="disk-unmounted")
    if running and out:
        cur = next((d for d in disk["disks"] if d["mount"] == dmount), None)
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
            if not lr.get("raw_disabled") and not ending and el > 60 and (mt is None or now - mt > 30):
                alert("error", "raw segments not written for %s on %s (disk lost? write error?)"
                      % ("ever" if mt is None else "%d s" % (now - mt), disk["label"]), key="seg-stale")
    if clock.get("available"):
        if clock["leap"] != "Normal":
            alert("error" if running else "warn", "clock NOT synchronized (chrony leap status: %s)" % clock["leap"], key="clock|leap")
        elif not clock["gps_selected"]:
            alert("warn", "chrony is not locked on GPS (selected: %s)" % clock["selected_source"], key="clock|src")
        elif clock.get("offset_s") is not None and abs(clock["offset_s"]) > 0.1:
            alert("warn", "clock offset %.0f ms" % (clock["offset_s"] * 1000), key="clock|off")
    else:
        alert("warn", "chronyc not available")
    if gps.get("ok"):
        GPS_TRACK.update(last_ok=now, lost_since=None)
    elif GPS_TRACK["lost_since"] is None:
        GPS_TRACK["lost_since"] = now
    if not gps.get("ok"):
        why = "gpsd not answering" if not gps.get("available") else gps.get("fix")
        if GPS_TRACK["last_ok"]:
            ls = GPS_TRACK["lost_since"]
            alert("warn", "GPS LOST since %s UTC (%s): %s; chrony keeps the clock on its last fix (it drifts slowly)"
                  % (time.strftime("%H:%M", time.gmtime(ls)), fmt_left((now - ls) / 3600), why), key="gps-lost")
        else:
            alert("warn", "GPS: %s" % why, key="gps-none")
    if running and procs["run_night"] and not procs["gps"] and (night.get("elapsed_s") or 0) > 60 \
            and os.path.exists(os.path.join(out or "", "gps.log")):
        alert("warn", "GPS log stopped: gpspipe no longer runs (positions not recorded in gps_*.json)", key="gps-log")
    r["black"] = black = black_clip(night, procs)
    if black and black["real"] and black["clipped"]:
        alert("warn", "black level clipped: %.0f %% of the pixels are at 0 (the camera cuts the dark half of the sky noise: "
              "raise BlackLevel in its configuration)" % black["zero_pct"], key="blackclip")
    if ifree is not None:
        if ifree < 5:
            alert("error", "internal disk almost full: %.1f GB free (FMDT logs, dashboard state)" % ifree, key="int-5")
        elif ifree < 20:
            alert("warn", "internal disk low: %.0f GB free (FMDT logs, dashboard state)" % ifree, key="int-20")
    r["alerts"] = alerts
    r["phase"] = "stopping" if night.get("stopping") else ("running" if running else
                                                           ("finished" if out and r.get("summary") else "idle"))
    return r


class Handler(BaseHTTPRequestHandler):
    server_version = "MeteorDashboard/1.0"
    auth_cookie = None

    def log_message(self, fmt, *args):
        if CFG.get("verbose"):
            super().log_message(fmt, *args)

    def send_json(self, code, obj):
        body = json.dumps(obj, default=str, separators=(",", ":")).encode()
        gz = len(body) > 65536 and "gzip" in (self.headers.get("Accept-Encoding") or "")
        if gz:  # big lists (stars & noise of a whole night: ~6 MB): ~6x smaller on the Wi-Fi, ~50 ms of CPU
            c = zlib.compressobj(1, zlib.DEFLATED, 31)
            body = c.compress(body) + c.flush()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        if gz:
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Vary", "Accept-Encoding")
        self.send_header("Content-Length", str(len(body)))
        if self.auth_cookie:   # the token of this browser: first visit, login, logout (roles.py)
            self.send_header("Set-Cookie", self.auth_cookie)
        self.end_headers()
        self.wfile.write(body)

    def identify(self):
        """Who sends this request (roles.py): operator or observer, its name. A browser seen for the first time gets
        its cookie with the answer."""
        who = ROLES.identify(self.headers.get("Cookie"))
        if who["new"]:
            self.auth_cookie = ROLES.cookie(who["sid"])
        return who

    def send_file(self, path, ctype, extra=None):
        """Static file with HTTP Range support (Safari needs it to play a video)."""
        size = os.path.getsize(path)
        start, end = 0, size - 1
        m = re.match(r"bytes=(\d*)-(\d*)$", self.headers.get("Range", "").strip())
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                start = int(m.group(1))
                end = min(size - 1, int(m.group(2))) if m.group(2) else size - 1
            else:  # suffix range: the last N bytes
                start = max(0, size - int(m.group(2)))
            if start > end:
                self.send_response(416)
                self.send_header("Content-Range", "bytes */%d" % size)
                self.end_headers()
                return
            self.send_response(206)
            self.send_header("Content-Range", "bytes %d-%d/%d" % (start, end, size))
        else:
            self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        with open(path, "rb") as f:
            f.seek(start)
            left = end - start + 1
            while left > 0:
                chunk = f.read(min(1 << 20, left))
                if not chunk:
                    break
                self.wfile.write(chunk)
                left -= len(chunk)

    def send_bytes(self, body, ctype, extra=None):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    STATIC_TYPES = {".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                    ".svg": "image/svg+xml", ".json": "application/json", ".png": "image/png"}

    def send_static(self, path):
        """A file of static/ui (nothing else: no '..', no other folder, known types only)."""
        root = os.path.realpath(os.path.join(HERE, "static", "ui"))
        p = os.path.realpath(os.path.join(HERE, "static", path.lstrip("/")))
        ctype = self.STATIC_TYPES.get(os.path.splitext(p)[1])
        if not ctype or not p.startswith(root + os.sep) or not os.path.isfile(p):
            return self.send_json(404, {"error": "not found"})
        with open(p, "rb") as f:
            return self.send_bytes(f.read(), ctype)

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        try:
            if u.path in ("/", "/index.html"):
                with open(os.path.join(HERE, "static", "index.html"), "rb") as f:
                    return self.send_bytes(f.read(), "text/html; charset=utf-8")
            if u.path.startswith("/ui/"):   # the components of the page: style sheets and JavaScript modules
                return self.send_static(u.path)
            if u.path == "/api/status":   # also the heartbeat of the page: who is connected is counted from it
                return self.send_json(200, dict(build_status(), presence=ROLES.presence(self.identify())))
            if u.path == "/api/defaults":
                return self.send_json(200, defaults())
            if u.path == "/api/preflight":
                hours = q.get("hours", [None])[0]
                try:
                    float(hours or 0)
                except ValueError:
                    hours = None
                return self.send_json(200, {"checks": preflight(q.get("pixfmt", ["Mono12p"])[0],
                                                                float(hours) if hours else None,
                                                                q.get("disk", [None])[0] or None,
                                                                q.get("night", [None])[0] or None)})
            if u.path == "/api/machine":
                return self.send_json(200, machine.status())
            if u.path == "/api/sounds":
                return self.send_json(200, sounds.api_get())
            m = re.match(r"^/api/sounds/([a-z_]+)\.wav$", u.path)
            if m:
                b = sounds.wav_bytes(m.group(1))
                if b is None:
                    return self.send_json(404, {"error": "no such sound"})
                return self.send_bytes(b, "audio/wav")
            if u.path == "/api/machine/checks":
                return self.send_json(200, {"checks": machine.checks()})
            if u.path == "/api/black/measure":   # dark end of the frames being acquired (black level calibration)
                return self.send_json(*black_measure())
            if u.path == "/api/compress/estimate":   # ratio and speed of the lossless codecs on the frames being acquired
                return self.send_json(*compress_estimate())
            if u.path == "/api/machine/net":   # Wi-Fi access point and RDP server, read-only
                return self.send_json(200, machine.net_status(self.client_address[0], self.headers.get("Host")))
            if u.path == "/api/clock":
                return self.send_json(200, check_clock())
            if u.path == "/api/log":
                return self.send_json(200, log_view(q.get("which", ["acq"])[0], min(5000, int(q.get("n", ["200"])[0])),
                                                    q.get("run", [""])[0]))
            if u.path == "/api/fmdt/presets":
                return self.send_json(200, {"presets": load_presets(), "run_night": rn_fmdt_params(),
                                            "mission": MISSION_PRESET, "demo": DEMO_PRESET, "file": PRESETS_FILE,
                                            "params": [{"key": k, "var": v, "opt": o, "min": r[0], "max": r[1]}
                                                       for k, v, o, r, _ in FMDT_PARAMS]})
            if u.path == "/api/demo/info":
                return self.send_json(200, demo_info(q))
            if u.path == "/api/replay/sources":
                return self.send_json(200, replay_sources(q))
            if u.path == "/api/replay/progress":   # how far the opening of a night is (asked while info is awaited)
                return self.send_json(200, replay.progress(q.get("folder", [""])[0]) or {"frac": None})
            if u.path == "/api/replay/info":
                try:
                    return self.send_json(200, replay_info(q))
                except ValueError as e:
                    return self.send_json(404, {"error": str(e)})
            if u.path == "/api/gt":
                try:
                    return self.send_json(200, gt_list(q))
                except ValueError as e:
                    return self.send_json(404, {"error": str(e)})
            if u.path == "/api/gt/export":
                try:
                    text, name = gt_export(q)
                except ValueError as e:
                    return self.send_json(404, {"error": str(e)})
                return self.send_bytes(text.encode(), "text/plain; charset=utf-8",
                                       {"Content-Disposition": 'attachment; filename="%s"' % name})
            if u.path == "/api/replay/frame.png":
                try:
                    png, meta = replay_frame(q)
                except (ValueError, OSError) as e:
                    return self.send_json(404, {"error": str(e)})
                return self.send_bytes(png, "image/png", {"X-Frame-Meta": json.dumps(meta)})
            if u.path == "/api/demo/frame.png":
                try:
                    png, meta = demo_frame(q)
                except (ValueError, OSError) as e:
                    return self.send_json(404, {"error": str(e)})
                return self.send_bytes(png, "image/png", {"X-Frame-Meta": json.dumps(meta)})
            if u.path == "/api/frame.png":
                try:
                    png, meta = live_frame(q)
                except (ValueError, KeyError, OSError) as e:
                    return self.send_json(404, {"error": str(e)})
                return self.send_bytes(png, "image/png", {"X-Frame-Meta": json.dumps(meta)})
            if u.path == "/api/clip":
                path = q.get("path", [""])[0]
                if not clip_allowed(path):
                    return self.send_json(403, {"error": "not allowed"})
                name = os.path.basename(path)
                if q.get("fmt", ["web"])[0] == "orig":  # the file written by FMDT, as is
                    return self.send_file(path, "video/mp4", {"Content-Disposition": 'attachment; filename="%s"' % name})
                try:
                    web = web_clip(path)
                except (OSError, RuntimeError) as e:
                    return self.send_json(500, {"error": str(e)})
                return self.send_file(web, "video/mp4", {"Content-Disposition": 'inline; filename="%s"' % name})
            return self.send_json(404, {"error": "not found"})
        except BrokenPipeError:
            pass
        except Exception as e:  # keep serving whatever happens
            return self.send_json(500, {"error": "%s: %s" % (type(e).__name__, e)})

    def do_POST(self):
        u = urlparse(self.path)
        try:
            n = int(self.headers.get("Content-Length", "0"))
            p = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return self.send_json(400, {"error": "bad JSON"})
        if not isinstance(p, dict):
            return self.send_json(400, {"error": "bad JSON: an object is expected"})
        # Roles. Default-deny: every POST is for operators, unless its path is in roles.OPEN_POST (login, logout, a
        # check that changes nothing): a route added to the table below is protected without anything to remember.
        # The GET routes only read (frames, clips, logs, downloads): they stay open to the observers.
        who = self.identify()
        if not ROLES.may(who, "POST", u.path):
            return self.send_json(403, roles.DENIED)
        try:
            auth = ROLES.post(u.path, who, self.client_address[0], p)
        except (OSError, ValueError) as e:   # the password file cannot be written (disk full, rights)
            return self.send_json(500, {"error": "the operator password was not changed: %s" % e})
        if auth:
            if auth[2]:
                self.auth_cookie = ROLES.cookie(auth[2])
            return self.send_json(auth[0], auth[1])
        if u.path.startswith("/api/gt/"):
            p["author"] = ROLES.author(who, p.get("author"))   # who signs a ground truth change: never the name as sent
        routes = {"/api/start": start_night, "/api/start/check": check_options_api, "/api/stop": stop_night, "/api/configure": configure_camera,
                  "/api/preview/start": start_preview, "/api/mount": mount_ssd,
                  "/api/fmdt/preset": save_preset, "/api/fmdt/apply": apply_fmdt_live, "/api/fmdt/pause": fmdt_pause, "/api/night/end": set_night_end, "/api/demo/analyze": demo_analyze, "/api/demo/prepare": demo_prepare, "/api/demo/cleanup": demo_cleanup,
                  "/api/gt/save": gt_save, "/api/gt/delete": gt_delete, "/api/gt/undo": gt_undo, "/api/gt/redo": gt_redo, "/api/preview/stop": lambda p: stop_preview(),
                  "/api/machine/indexer": machine.indexer_set, "/api/machine/indexer/flush": machine.indexer_flush,
                  "/api/machine/bt/scan": machine.bt_scan, "/api/machine/bt": machine.bt_action,
                  "/api/machine/audio": machine.audio_set,
                  "/api/sounds": sounds.api_set, "/api/sounds/test": sounds.api_test, "/api/sounds/ack": sounds.acknowledge}
        fn = routes.get(u.path)
        if not fn:
            return self.send_json(404, {"error": "not found"})
        try:
            code, obj = fn(p)
        except Exception as e:
            code, obj = 500, {"error": "%s: %s" % (type(e).__name__, e)}
        return self.send_json(code, obj)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--bind", default="0.0.0.0")
    ap.add_argument("--disk", default=os.environ.get("DISK", "/run/media/%s/ExtremePro" % os.environ.get("USER", "")))
    ap.add_argument("--base", default=None, help="folder holding the night folders (default: <disk>/meteors/...)")
    ap.add_argument("--acq-dir", default=os.path.join(os.path.dirname(HERE), "basleracq"),
                    help="basleracq folder holding run_night.sh (default: ../basleracq)")
    ap.add_argument("--fmdt-bin", default=None)
    ap.add_argument("--preview-root", default="/dev/shm/meteor_preview")
    ap.add_argument("--demo-videos", default=os.path.expanduser("~/Videos/meteors/basler_acA2040-55um"),
                    help="folder of the demo videos (uncompressed gray8 AVI)")
    ap.add_argument("-v", "--verbose", action="store_true")
    ap.add_argument("--set-operator-password", action="store_true",
                    help="define the operator password (asked on the terminal, or read from the standard input; empty: remove it) "
                         "and exit. Without a password everybody who opens the page can do everything")
    a = ap.parse_args()
    if a.set_operator_password:
        raise SystemExit(roles.set_password_cli(ROLES.path))
    CFG.update(disk=a.disk, base=a.base or os.path.join(a.disk, "meteors/Geminids_2026/ground/basler_1920_12mm"),
               acq_dir=os.path.abspath(a.acq_dir), preview_root=a.preview_root, verbose=a.verbose,
               fmdt_bin=a.fmdt_bin or os.path.normpath(os.path.join(os.path.abspath(a.acq_dir), "..", "fmdt", "build", "bin",
                                                                    "fmdt-detect-opt-no-fail")))
    os.makedirs(STATE_DIR, exist_ok=True)
    lib = demo.Library(a.demo_videos)
    DEMO.update(lib=lib, analyzer=demo.Analyzer(lib, os.path.join(STATE_DIR, "demo", "fmdt")),
                prep=demo.FramePrep(lib, os.path.expanduser("~/.local/share/meteor_dashboard/demo_frames"),
                                    os.path.join(STATE_DIR, "demo", "demo_emulator.pfs")),
                fp=replay.DemoFingerprints(lib, os.path.join(STATE_DIR, "demo", "fingerprints.json")),
                logs_root=os.path.join(STATE_DIR, "demo", "demo_night_logs"))
    os.makedirs(os.path.join(STATE_DIR, "demo"), exist_ok=True)
    threading.Thread(target=SYSMON.loop, daemon=True).start()
    threading.Thread(target=end_watch, daemon=True).start()
    machine.night_running = lambda: bool(scan_procs()["acq"])
    machine.start()
    sounds.status_fn = build_status
    sounds.keep_awake_period, sounds.keep_awake_wanted = machine.keep_awake_period, machine.battery_output
    machine.keep_awake_state = lambda: dict(sounds.KEEP_AWAKE)
    sounds.start()
    if not all(d["mounted"] for d in mounted_disks()) or len(mounted_disks()) < len(DISK_LABELS):
        code, r = mount_ssd()  # at boot no desktop session has automounted the disks yet
        print("disk mount attempt: %s" % (r.get("output") or r.get("error")), flush=True)
    srv = ThreadingHTTPServer((a.bind, a.port), Handler)
    srv.daemon_threads = True
    print("Meteor dashboard on http://%s:%d/  (acq dir %s, nights in %s)" % (a.bind, a.port, CFG["acq_dir"],
                                                                         CFG["base"]), flush=True)
    print("roles: %s" % ("operator password defined, the others only read" if ROLES.enabled() else
                         "OPEN MODE, no operator password: everybody can do everything (page: header, or --set-operator-password)"), flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
