"""Status of the night for the Monitor tab: machine load, paths, alerts, everything /api/status returns."""

import glob
import os
import threading
import time

from meteorlink.review import layout
from meteorlink.review import segz

from meteorlink.campaign import drivers, nightctl, presets
from meteorlink.campaign.acqlog import ACQ_LOG
from meteorlink.campaign.camera import preview_state
from meteorlink.campaign.checks import CLOCK, GPS, camera_seen
from meteorlink.core import CFG, GB_PER_HOUR, SHARE_DIR, STATUS_PERIOD_S, disk_free_gb, iso, read_json, tail_lines
from meteorlink.campaign.disks import default_folder, disk_of, folders, fs_root, night_dir
from meteorlink.campaign.fmdt import fmdt_info
from meteorlink.review.fmdtparams import FMDT_PARAMS
from meteorlink.campaign.live import black_clip
from meteorlink.review.frames import recent_ratio, session_info
from meteorlink.campaign.night import current_night, delta_since, history, meteors_info, newest
from meteorlink.campaign.procs import CLK_TCK, scan_procs
from meteorlink.review.review import gt_count
from meteorlink.campaign.nightname import default_night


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
    plan, run = nightctl.plan(), nightctl.state()
    planned = not out
    if planned:  # nothing started yet: show where the next night would go
        plan, run = {}, {}
        out = night_dir(default_night())
    nightn = plan.get("night") or (os.path.basename(out) if out else None)
    fm = plan.get("fmdt") or {}
    w, r = [], []
    if out:
        p = layout.Paths(out, None if os.path.isdir(out) else layout.LAYOUT)   # a night to come: layout 2
        n, size = dir_summary(os.path.join(p.recording, "seg_*.bin"))
        nz, zsize = dir_summary(os.path.join(p.recording, "seg_*" + segz.EXT))   # compressed segments (docs/segment-format.md)
        w.append(("Night folder (%s)" % os.path.basename(disk_of(out) or "disk"), out, ""))
        w.append(("Raw video segments", os.path.join(p.recording, "seg_<UTC>.bin + .csv"), "%d files, %.1f GB" % (n, size / 1e9)))
        if nz:
            w.append(("Compressed video segments", os.path.join(p.recording, "seg_<UTC>%s + .csv" % segz.EXT), "%d files, %.1f GB" % (nz, zsize / 1e9)))
        n, size = dir_summary(os.path.join(p.clips, "*.mp4"))
        w.append(("Meteor clips (mp4)", p.clips, "%d clips, %.1f MB" % (n, size / 1e6)))
        if fmdt and fmdt.get("current_dir"):
            w.append(("FMDT tracks (current run)", os.path.join(fmdt["current_dir"], "tracks.txt"), ""))
            try:
                with open(os.path.join(fmdt["current_dir"], "log_path.txt")) as f:
                    w.append(("FMDT per-frame logs (internal disk)", f.read().strip(), ""))
            except OSError:
                pass
        else:
            w.append(("FMDT tracks", os.path.join(p.runs, "<launch>_run_<N>", "tracks.txt"), ""))
            w.append(("FMDT per-frame logs (internal disk)", os.path.join(fm.get("logs_dir") or os.path.join(SHARE_DIR, "fmdt_logs", nightn or "<night>"),
                                                                          "<launch>_run_<N>", "log"), ""))
        w.append(("FMDT frame -> UTC index", p.fmdt_index, ""))
        gtf = p.gt_file
        ngt = "%d labels" % gt_count(gtf)
        w.append(("Ground truth (labels made by hand in Camera / Replay)", gtf,
                  ngt if os.path.exists(gtf) else "created with the first label"))
        w.append(("Acquisition log", os.path.join(p.acquisition, "acquisition.log"), ""))
        w.append(("Final summaries", os.path.join(p.acquisition, "summary_<UTC>.txt"), ""))
        w.append(("Camera settings applied", os.path.join(p.acquisition, "session_<UTC>.json") + ", "
                  + os.path.join(p.config, "camera_config*"), ""))
        w.append(("FMDT preset of the night", os.path.join(p.config, "fmdt_preset.json"), ""))
        w.append(("The camera of the night, by its name", os.path.join(p.config, "camera.json"), ""))
        w.append(("Clock / GPS", os.path.join(p.time, "clock_sync.csv, gps_<launch>.json, chrony_*.txt"), ""))
    if night.get("console_log"):
        w.append(("Night runner log", night["console_log"], ""))
    pre = fm.get("preset") or {}
    fpv = (fmdt or {}).get("params") or pre.get("params") or {}
    live = nightctl.files()["live"]
    if planned:
        src = "the preset chosen at the next start"
    elif not fm.get("enabled"):
        src = "no detection: %s" % (fm.get("why_off") or "FMDT off")
    else:
        lj = read_json(live, {}) or {}
        src = "applied live at %s" % lj["t"][11:19] if lj.get("t") else "preset %s" % pre.get("name")
    r.append(("FMDT detection settings", " ".join("%s %s" % (o, fpv.get(k)) for k, _, o, _, _ in FMDT_PARAMS) if fpv else "-", src))
    r.append(("FMDT presets", "%s, %s" % (presets.shipped_dir(), presets.user_dir()), "shipped with MeteorLink, made in Start"))
    r.append(("FMDT values applied live", live, "present (read at each FMDT start)" if os.path.exists(live) else "none"))
    r.append(("Plan of the night (night runner)", nightctl.files()["plan"], "%s, %s" % (run.get("status") or "-", nightctl.UNIT)))
    if plan:
        r.append(("Camera driver", (plan.get("driver") or {}).get("binary"), "camera %s" % plan.get("camera_label")))
        r.append(("Camera settings", nightctl.files()["settings"], ""))
        r.append(("FMDT program", fm.get("bin") or CFG.get("fmdt_bin"), ""))
        if run.get("fifo"):
            r.append(("Camera -> FMDT pipe (FIFO)", run["fifo"], ""))
    else:
        r.append(("FMDT program", CFG.get("fmdt_bin"), ""))
    fmt = lambda rows: [{"what": a, "path": b, "info": c} for a, b, c in rows]
    return {"write": fmt(w), "read": fmt(r), "base": (default_folder() or {}).get("path"), "planned": planned, "night": nightn}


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
        with os.scandir(layout.Paths(out).recording) as it:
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

    def alert(level, msg, key=None):   # key: stable id of the condition (the page flashes when a new one appears)
        alerts.append({"level": level, "msg": msg, "key": key or msg})

    r = {"now": iso(now), "now_epoch": now, "night": night, "preview": preview_state(procs),
         "procs": {k: [{"pid": p["pid"], "argv": " ".join(p["argv"])[:400], "start": iso(p["start"])} for p in v]
                   for k, v in procs.items()}}
    r["night"]["started_iso"] = iso(night.get("started"))
    r["night"]["end_iso"] = iso(night.get("end"))
    r["night"]["end_planned_iso"] = iso(night.get("end_planned"))
    r["night"]["elapsed_s"] = now - night["started"] if night.get("started") and night["running"] else None
    r["night"]["remaining_s"] = night["end"] - now if night.get("end") else None

    acq = {}
    if out:
        log = os.path.join(layout.Paths(out).acquisition, "acquisition.log")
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
        summ = newest(os.path.join(layout.Paths(out).acquisition, "summary_*.txt"))
        if summ and (not night.get("started") or os.path.getmtime(summ) >= night["started"]):
            with open(summ, errors="replace") as f:
                r["summary"] = {"path": summ, "text": f.read()}
    r["acq"] = acq
    r["paths"] = paths_info(night, procs, r.get("fmdt"))
    if night.get("console_log"):
        r["console_tail"] = tail_lines(night["console_log"], 40)

    # disk
    fl = folders()
    df = next((f for f in fl if f["write"] and f["state"] == "ok" and f["default"]), None) or \
        next((f for f in fl if f["write"] and f["state"] == "ok"), None)
    where = out or (df or {}).get("path")
    dmount = (disk_of(where) or fs_root(where)) if where else None
    disk = {"mount": dmount, "name": os.path.basename(dmount.rstrip("/")) or dmount if dmount else "",
            "label": os.path.basename(dmount.rstrip("/")) or dmount if dmount else "", "mounted": bool(dmount)}
    free, total = disk_free_gb(where) if where else (None, None)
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
    disks, seen = [], set()
    for f in fl:   # one line per disk that holds a writable folder of the nights (its free space is shared)
        if not f["write"]:
            continue
        if f["state"] in ("ok", "read-only"):
            m = disk_of(f["path"]) or fs_root(f["path"])
            if m in seen:
                continue
            seen.add(m)
            disks.append({"mount": m, "name": f["label"] or os.path.basename(m.rstrip("/")) or m, "mounted": True,
                          "free_gb": f["free_gb"], "total_gb": f["total_gb"], "current": m == dmount})
        elif f["key"] not in seen:
            seen.add(f["key"])
            disks.append({"mount": f["name"], "name": f["label"] or f["name"], "mounted": False, "free_gb": None,
                          "current": False, "state": f["state"]})
    keep = (state["plan"] or {}).get("min_free_gb") if night["running"] else None
    keep = 20.0 if keep is None else float(keep)   # --min-free-gb: the driver stops writing segments below it
    for d in disks:   # hours of recording each disk can still hold (at the current rate, else Mono12p)
        r_ = rate or GB_PER_HOUR["Mono12p"]
        d["hours_left"] = max(0.0, d["free_gb"] - keep) / r_ if d["free_gb"] is not None else None
    disk["disks"] = disks
    disk["folders"] = fl   # Start: the folders it may record in, refreshed with the status
    if rate and free is not None:
        usable = max(0.0, free - keep)
        disk["hours_left"] = usable / rate
        if night.get("end"):
            disk["enough_until_end"] = now + disk["hours_left"] * 3600 >= night["end"]
    r["disk"] = disk

    clock = CLOCK.get()
    r["clock"] = {k: v for k, v in clock.items() if k not in ("tracking", "sources")}
    sysm = SYSMON.status()
    r["sys"] = sysm
    seen = camera_seen((state["plan"] or {}).get("driver", {}).get("name", "") + ":" + str((state["plan"] or {}).get("camera"))) \
        if night["running"] else None
    r["camera_usb"] = seen is not False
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
    fstate = night.get("fmdt_state")
    paused_fmdt = running and fstate == "paused"
    acked = nightctl.acknowledged()
    if "fmdt" in r:
        r["fmdt"].update(paused=paused_fmdt, state=fstate, enabled=night.get("fmdt_enabled"), why_off=night.get("fmdt_why_off"),
                         error=night.get("fmdt_error"), preset=night.get("fmdt_preset"))
    if paused_fmdt:
        alert("warn", "FMDT stopped from the dashboard: no detection (the raw recording goes on); Start FMDT in Monitor",
              key="fmdt-paused")
    if running and fstate == "given_up":
        eid = night.get("fmdt_error_id") or "fmdt-given-up"
        alert("warn" if eid in acked else "error", night.get("fmdt_error") or "FMDT given up", key="night-failed|" + eid)
    elif running and fstate == "waiting" and (state["run"].get("fmdt") or {}).get("quick_failures"):
        q = state["run"]["fmdt"]["quick_failures"]
        alert("warn", "FMDT ended after less than a minute, %d time(s) in a row (crash?): started again; given up at 5" % q,
              key="fmdtrestart|%d" % q)
    if running and not night.get("fmdt_enabled"):
        alert("warn", "no detection during this night: %s" % (night.get("fmdt_why_off") or "FMDT off"), key="fmdt-off")
    if night.get("status") in ("failed", "refused") and night.get("error_id"):   # an error until acknowledged, then a reminder
        alert("warn" if night["error_id"] in acked else "error", "THE NIGHT STOPPED: %s" % night.get("error"),
              key="night-failed|" + night["error_id"])
    if night.get("runner_lost"):
        eid = "runner-lost-%s" % night.get("launch")
        alert("warn" if eid in acked else "error", "THE NIGHT STOPPED: its night runner is gone (status %s, nothing written "
              "for two minutes): see systemctl --user status meteorlink-night" % night.get("status"), key="night-failed|" + eid)
    if night.get("status") == "interrupted" and not running and night.get("end") and now < night["end"]:
        alert("error" if not night.get("restart_after_reboot") else "warn",
              "the night was interrupted by the system (shutdown, or its unit stopped)%s" %
              (": it resumes when the machine starts again" if night.get("restart_after_reboot") else
               ": it is not restarted (start it again from Start)"), key="night-interrupted|%s" % night.get("launch"))
    if running:
        if night.get("waiting"):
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
            if last["fmdt"] == "OFF" and fstate == "running":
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
                         "moved earlier from the dashboard" if night.get("end_override") else "end set at the start"),
                      key="end-soon|%d" % step)
        if not night.get("simulated") and seen is False and not night.get("waiting"):   # waiting: said above
            alert("error", "camera %s no longer seen by its driver (unplugged?)" % night.get("camera"), key="camera-gone")
    plan_drv = ((state["plan"] or {}).get("driver") or {}).get("name")
    for c in drivers.camera_problems(night_driver=plan_drv if running else None,
                                     look=not procs["preview"] and not procs["configure"]):
        ours = running and c["key"] == "%s:%s" % (plan_drv, (state["plan"] or {}).get("camera"))
        if running and not ours:
            continue
        alert(c["level"], "camera %s: %s%s" % (c["label"], c["problem"], ": frames of the night may be lost" if ours else
                                            ": a night cannot start on it (Start refuses it, even forced)"),
              key="camera-problem|%s" % c["key"])
    if not disk["mounted"] and (running or not any(d["mounted"] for d in disk["disks"])):
        alert("error" if running and not night.get("waiting") else "warn", ("DISK LOST: %s is no longer mounted (%s): nothing is recorded" if running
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
            if (not lr.get("raw_disabled") and not ending and el > 60 and (mt is None or now - mt > 30)
                    and night.get("status") == "running" and not night.get("waiting")):   # the driver up for 8 s at least
                alert("error", "raw segments not written for %s on %s (disk lost? write error?)"
                      % ("ever" if mt is None else "%d s" % (now - mt), disk["label"]), key="seg-stale")
    if clock.get("available"):
        if clock["leap"] != "Normal":
            alert("error" if running else "warn", "clock NOT synchronized (chrony leap status: %s)" % clock["leap"], key="clock|leap")
        elif clock.get("chosen") in ("both", "none"):
            alert("warn", "no single time source is chosen for chrony: choose GPS or Internet (Machine tab, Chrony)", key="clock|choice")
        elif clock.get("follows_choice") is False:
            alert("warn", "chrony does not follow the chosen time source, %s (selected: %s)"
                  % ("the GPS" if clock["chosen"] == "gps" else "Internet", clock["selected_source"]), key="clock|src")
        elif running and clock.get("chosen") == "internet":
            alert("warn", "the clock follows Internet time servers during this night, not the GPS", key="clock|internet")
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
    if running and (state["plan"] or {}).get("gps_log") and not procs["gps"] and (night.get("elapsed_s") or 0) > 60 \
            and not state["run"].get("gps_missing"):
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
                                                           ("failed" if night.get("status") == "failed" else
                                                            "finished" if out and (r.get("summary") or night.get("status") == "finished")
                                                            else "idle"))
    return r
