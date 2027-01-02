"""The night runner: what records a night, apart from the dashboard.

Campaign writes the plan of the night of a camera (plan.json in the state folder of its runner, STATE_DIR/nights/<id>)
and starts this program in its own systemd user unit, meteorlink-night@<id>.service (without systemd: in a session of
its own); one runner per camera that records. From then on the night does not
depend on Campaign: a crash, a stop or an update of the dashboard leaves the camera, FMDT and the GPS log running.
Campaign only reads run.json, which this program keeps up to date, and asks for things by files and signals:

    stop.json + SIGTERM   stop the night (the driver closes its segments, FMDT writes its tracks)
    end_override.json     another end, earlier or later than the one of the plan (read all along: no signal)
    SIGUSR1               restart FMDT (new values in fmdt_live.json, or fmdt_paused created / removed)
    SIGUSR2               FMDT given up after a crash loop: try it again

What it runs, all in the folder of the night (docs/users/night-layout.md):
    the camera driver      <driver> acquire --out NIGHT ... >> acquisition/acquisition.log   (docs/dev/camera-drivers.md)
    FMDT                   fmdt/live/<launch>_run_<n>/, started again when it ends while the driver runs; given up
                           after FMDT_GIVE_UP quick failures in a row (a crash loop), the recording going on
    the clock              chronyc tracking > time/chrony_start_<launch>.txt, chrony_end_<launch>.txt (always). A night
                           records by a clock that can be trusted (timesource.trust): one chrony synchronizes, or,
                           in manual mode, one set by hand that was not lost since (run.json: clock_by, clock_set)
    the time log (option)  the clock every minute, whatever the time source (GPS, Internet, manual): one line of
                           chronyc -c tracking in time/chrony_<launch>.csv, with the source chosen in Campaign and
                           what the best source that is only watched says of the clock;
                           and the GPS: gpspipe -w > time/gps_<launch>.json (gpsd), started again if it ends

Outcome of a night (run.json "status"): finished (its end, the end of the input, stopped, or the disk full for
DISK_FULL_S when Start asked for it: plan["disk_full"] = "stop"), refused (the driver or a
check refused to start: nothing recorded), failed (the driver stopped while recording, or the machine restarted and the
night was not to be restarted): Campaign shows a failure as an error of its notification centre until it is
acknowledged. A driver that fails is never started again by itself.

Restarts: when this program itself ends without its night being over (a crash: systemd starts it again), it resumes
the night in the same folder (a new launch); after a restart of the machine, only when the plan says so
("Restart acquisition automatically after reboot", plan["restart_after_reboot"]) and the end is still to come.

Each start of the driver is a launch, and has its record, acquisition/launch_<n>.json, written before the driver
starts (meteorlink/recording/launches.py): what tells, later, which launch wrote a segment.

Standard library only; meteorlink.recording.layout for the folders, meteorlink.recording.launches for the records of
the launches, meteorlink.machine.timesource for the time source chosen (the files of chrony, read),
meteorlink.campaign.disks for the folders of the nights that are read only (asked at each start).
"""

import datetime as dt
import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import time

from meteorlink.machine import cores, timesource
from meteorlink.recording import launches, layout

STATUS_FINAL = ("finished", "refused", "failed")
FMDT_RUNS_NOTED = 500      # runs of FMDT the record of a launch holds; the ones after are counted only (fmdt_dropped)
FMDT_QUICK_S = 60          # an FMDT run shorter than this, not asked for, is a quick failure
FMDT_GIVE_UP = 5           # quick failures in a row: FMDT is given up for the night (the recording goes on)
FMDT_END_WAIT_S = 180      # after the driver: time left to FMDT to finish its frames and write its tracks
FMDT_PERIOD_MIN_S = 900    # the shortest period of the restart of FMDT a preset can ask for (restart_h)
FMDT_PERIOD_LEFT_S = 300   # no periodic restart of FMDT this close to the end of the night
FMDT_END_AGAIN_S = 3       # the end of a run is asked again to the driver while its FMDT is there (a driver not connected
FMDT_END_AGAIN_N = 10      # to FMDT when it was asked did nothing of it): every FMDT_END_AGAIN_S seconds, FMDT_END_AGAIN_N
FMDT_END_AGAIN_SLOW_S = 10   # times, then every FMDT_END_AGAIN_SLOW_S
FMDT_END_MAX_S = 600       # an FMDT still there this long after its end was asked, and idle: the runner ends it
FMDT_PERIOD_DEAF_S = 120   # a run still there this long after its periodic restart was asked: said, and asked again later
GPS_RETRY_S = 30
CLOCK_LOG_S = 60           # time log: the clock of the machine is noted this often (plan "clock_log_s": another period, for the tests; no field of Start sets it)
# time/chrony_<launch>.csv: when (UTC of the machine), the source chosen in Campaign (gps | internet | manual | both | none),
# the 14 values of `chronyc -c tracking` (system_offset_s > 0: the clock of the machine is slow of the source), then the
# best source chrony only watches (timesource.watched), its offset and its error as `chronyc -c sources` gives them
# (watched_offset_s > 0: the clock of the machine is AHEAD of that source, the other way round): in manual mode chrony
# follows nothing, and this offset is what tells how far the clock set by hand is from a real source
CLOCK_COLS = ("utc,source_chosen,ref_id,ref_name,stratum,ref_time,system_offset_s,last_offset_s,rms_offset_s,freq_ppm,"
              "residual_freq_ppm,skew_ppm,root_delay_s,root_dispersion_s,update_interval_s,leap_status,"
              "watched_source,watched_offset_s,watched_error_s")
CLOCK_WAIT_S = 600         # after a restart of the machine: time left to chrony to synchronize before recording anyway
CLOCK_BACK_S = 120         # ... never when the clock says a time this long before the last one the night wrote
CLOCK_BACK_FREE_S = 21600  # ... or this long, when the night ran by a clock that was not synchronized: such a clock and
                           # the one the machine keeps while it is off drift apart (minutes in a month); a clock that
                           # was lost starts again from an old date, months back as a rule
LAUNCH_STEP_S = 5          # a launch that waited is named again when the clock was set by more than this meanwhile
EARLY_LINES = 40           # messages of the runner kept for night_runner.log while the folder of the night is not there
DISK_WAIT_S = 900          # on a resume: time left to the disk of the night to be mounted (Campaign mounts it at its start)
CAMERA_WAIT_S = 300        # on a resume: time left to the camera to be seen by its driver (USB after a restart)
WAIT_STEP_S = 5
LEFT_TRIES, LEFT_AGAIN_S = 6, 300   # the buffers earlier nights of the camera left: asked that many times, that far apart
CORES_S = 5                # how often the cores taken by the cameras are looked at (cores.py)
DRIVER_UP_S = 8            # the driver has lived this long: the night is "running" (a refusal comes before)
SIGNAL_AFTER_S = 5         # SIGUSR1 to a driver only once it has lived this long (its handlers installed)
DISK_LOOK_S = 5            # how often the status lines of the driver are read, for a night that is to stop on a full disk
DISK_FULL_S = 600          # such a night stops once its recording was paused that long without a break (plan "disk_full_s": another
                           # time, for the tests; no field of Start sets it), and the buffer more when it keeps the meteors only:
                           # its keeper makes room by itself as the buffer gets old
DISK_SILENT_S = 35         # no status line for that long (one every 10 s as a rule): the count starts again
STOP_KILL_S = 240          # a driver still there this long after SIGTERM is killed (a camera stuck on USB)
PACK_SAID_S = 120           # at its end the runner waits this long for the packing it hands over to say that it writes
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # the copy of MeteorLink
KEEPER = os.path.join(ROOT, "tools/keeper.py")   # the keeper of a launch (recording/keeper.py)
KEEP_MODES = ("witness", "meteors")              # the plans that have a keeper: the night of a trial key (campaign/keepkey.py), Meteors only (campaign/keepmode.py)
KEEPER_LAST_S = 1800       # the last turn of a keeper, handed over at the end of a launch, gives up after that long
ENCODER = os.path.join(ROOT, "tools/encoder.py")   # the encoder of what a launch recorded (recording/encoder.py)
KEEPER_RETRY_S = (30, 60, 120, 300, 600)   # a keeper that ended is started again after these delays, then no more
LOGZ = os.path.join(ROOT, "tools/logz.py")   # packs the per-frame logs of a run of FMDT (docs/fmdt-log-format.md)
TICK_S = 0.5
EXIT_OK, EXIT_REFUSED, EXIT_FAILED = 0, 1, 2   # of a driver (contract 1)


# ------------------------------------------------------------------------------------------------------------------ #
# Files of the state folder of a runner (STATE_DIR/nights/<runner>): what Campaign and this program share. One runner
# per camera recording at the same time; STATE_DIR/night: the one runner of before (a plan written then).
# ------------------------------------------------------------------------------------------------------------------ #
RUNNER_RE = r"[a-z0-9][a-z0-9-]{0,47}"   # the id of a runner: the name of its folder, the instance of its systemd unit


def night_state_dir(state_dir, rid=None):
    return os.path.join(state_dir, "nights", rid) if rid else os.path.join(state_dir, "night")


def files(state_dir, rid=None):
    d = night_state_dir(state_dir, rid)
    return {"dir": d, "plan": os.path.join(d, "plan.json"), "run": os.path.join(d, "run.json"),
            "stop": os.path.join(d, "stop.json"), "live": os.path.join(d, "fmdt_live.json"),
            "paused": os.path.join(d, "fmdt_paused"), "settings": os.path.join(d, "camera_settings.toml"),
            "ack": os.path.join(d, "acknowledged.json"), "end": os.path.join(d, "end_override.json")}


def read_json(path, default=None):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = os.path.join(os.path.dirname(path), ".%s.tmp" % os.path.basename(path))
    with open(tmp, "w") as f:
        json.dump(obj, f, indent=2)
        f.write("\n")
    os.replace(tmp, path)


def announce_run(fifo, n):
    """Tells the camera driver which run of FMDT is about to read the FIFO: <fifo>.run holds its number, written just
    before FMDT starts, so after the run before has ended. A driver that reads it (camera-drivers.md, "The run
    announced") waits for it after a restart instead of a fixed time, and numbers its session after it: the Viewer
    places the tracks of run N with the frames of session N. A driver that does not read it works as before."""
    if not fifo:
        return
    tmp = "%s.run.tmp" % fifo
    try:
        with open(tmp, "w") as f:
            f.write("%d\n" % n)
        os.replace(tmp, fifo + ".run")
    except OSError:
        for f in (tmp, fifo + ".run"):   # no announce rather than the number of the run before, which a driver
            try:                         # would wait to see change: without the file it waits a fixed time, as before
                os.remove(f)
            except OSError:
                pass


def cpu_ticks(pid):
    """Processor time a process took so far, in clock ticks (/proc/<pid>/stat); None where it cannot be read."""
    try:
        with open("/proc/%d/stat" % pid) as f:
            rest = f.read().rsplit(")", 1)[1].split()
        return int(rest[11]) + int(rest[12])
    except (OSError, ValueError, IndexError):
        return None


def toml_text(values, comment=None):
    """A flat TOML table of str / int / float / bool values: the settings file given to the driver."""
    lines = ["# %s" % comment] if comment else []
    for k, v in values.items():
        if isinstance(v, bool):
            v = "true" if v else "false"
        elif isinstance(v, (int, float)):
            v = repr(v)
        else:
            v = json.dumps(str(v), ensure_ascii=False)
        lines.append("%s = %s" % (k, v))
    return "\n".join(lines) + "\n"


def boot_id():
    """The id of this boot of the machine (Linux), to tell a restart of the machine from a crash of this program."""
    try:
        with open("/proc/sys/kernel/random/boot_id") as f:
            return f.read().strip()
    except OSError:   # macOS: the id of the boot session (the time of the boot moves when the clock is set), else that time
        for key in ("kern.bootsessionuuid", "kern.boottime"):
            try:
                out = subprocess.run(["sysctl", "-n", key], capture_output=True, text=True, timeout=5).stdout
            except (OSError, subprocess.SubprocessError):
                return "?"
            if out.strip():
                return out.split("}")[0].strip()
        return "?"


def utc_tag(t=None):
    return dt.datetime.fromtimestamp(time.time() if t is None else t, dt.timezone.utc).strftime("%Y%m%d_%H%M%S")


def iso(t):
    return None if t is None else dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def when(text):
    """The time a text of iso() tells, None when it is not one."""
    try:
        return dt.datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=dt.timezone.utc).timestamp()
    except (TypeError, ValueError):
        return None


def command_of(pid):
    """The command line of a process ('' when it is gone): /proc on Linux, ps elsewhere."""
    try:
        with open("/proc/%d/cmdline" % pid, "rb") as f:
            return f.read().replace(b"\0", b" ").decode(errors="replace")
    except OSError:
        pass
    try:
        return subprocess.run(["ps", "-o", "command=", "-p", str(pid)], capture_output=True, text=True, timeout=5).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def left_running(prev, plan):
    """[(what, pid)]: the programs a runner started that still run after it (its driver, FMDT, gpspipe), each one only
    if it is still the program the plan names (a pid may have been given to another program since)."""
    progs = {"driver": os.path.basename(((plan.get("driver") or {}).get("binary")) or "") or None,
             "fmdt": os.path.basename((plan.get("fmdt") or {}).get("bin") or "") or None, "gps": "gpspipe"}
    out = []
    for k, prog in progs.items():
        pid = (prev.get("pids") or {}).get(k)
        if prog and pid and pid != os.getpid() and alive(pid) and prog in command_of(pid):
            out.append((k, pid))
    return out


def reap(prev, plan, say):
    """After a crash of the runner (same boot), what the last one started may still run: its driver, FMDT, gpspipe
    (systemd stops them with the unit; without systemd nothing does). Each one is stopped, if it is still the program
    the plan names (left_running)."""
    left = []
    for k, pid in left_running(prev, plan):
        say("(WW) the %s of the previous launch still runs (pid %d): stopped" % (k, pid))
        try:
            if k == "driver":   # its process group: the driver and what it started
                try:
                    os.killpg(pid, signal.SIGTERM)
                except OSError:
                    os.kill(pid, signal.SIGTERM)
            else:
                os.kill(pid, signal.SIGTERM)
            left.append(pid)
        except OSError:
            pass
    t0 = time.time()
    while left and time.time() - t0 < 15:
        left = [p for p in left if alive(p)]
        time.sleep(0.2)
    for pid in left:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass


def drop_fifo(prev):
    """The FIFO of a launch whose runner ended without removing it (a crash, a kill): nobody opens it any more, and each
    launch makes its own, so those of a night that resumes again and again would add up in the runtime folder."""
    fifo = prev.get("fifo")
    if not fifo or not os.path.basename(fifo).startswith("meteorlink_fmdt_"):
        return
    for f in (fifo, fifo + ".run", fifo + ".run.tmp"):
        try:
            if f != fifo or stat.S_ISFIFO(os.lstat(f).st_mode):
                os.remove(f)
        except OSError:
            pass


def alive(pid):
    if not pid:
        return False
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def same_camera(a, b):
    """Two ids name one camera: the same, or two paths of one device (/dev/video0 in a plan of before, its link of
    /dev/v4l/by-id/ in probe now). As drivers.same_camera (this file runs alone)."""
    a, b = str(a), str(b)
    return a == b or (a.startswith("/dev/") and b.startswith("/dev/") and os.path.realpath(a) == os.path.realpath(b))


def public_id(cam_id):
    """The id of a camera as a night may keep it: a path of the machine that is not a device (a playlist of the demo
    driver) gives its file name, as the drivers write it in session_*.json."""
    if isinstance(cam_id, str) and os.path.isabs(cam_id) and not cam_id.startswith("/dev/"):
        return os.path.basename(cam_id)
    return cam_id


def plan_end(plan):
    """The end of the night as a Unix time, None when it has none (until stopped)."""
    if plan.get("until"):
        return dt.datetime.strptime(plan["until"], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=dt.timezone.utc).timestamp()
    if plan.get("duration_min"):
        return plan["created"] + float(plan["duration_min"]) * 60
    return None


def night_end(plan, path):
    """(the end of the night now, whether it was moved from Monitor): the one of end_override.json (path) when it is
    about this plan, else the planned one."""
    ov = read_json(path, {})
    t = ov.get("t") if isinstance(ov, dict) and ov.get("plan_id") == plan.get("plan_id") else None
    return (float(t), True) if isinstance(t, (int, float)) else (plan_end(plan), False)


def fmdt_args(preset, live):
    """The options of FMDT from the preset of the night, the values applied live first (FMDT keeps the first
    occurrence of an option): the 4 detection settings, the live options, then the other settings and options of the
    preset."""
    from meteorlink.recording.fmdtparams import FMDT_MORE, FMDT_PARAMS
    live = live or {}
    vals = dict(preset.get("params") or {}, **(live.get("values") or {}))
    args = []
    for k, _, opt, _, _ in FMDT_PARAMS:
        if str(vals.get(k, "")).strip():
            args += [opt, str(vals[k])]
    args += (live.get("opts") or "").split()
    more = preset.get("more") or {}
    for k, opt, *_ in FMDT_MORE:
        if str(more.get(k, "")).strip():
            args += [opt, str(more[k])]
    args += (preset.get("options") or "").split()
    return args, vals


# ------------------------------------------------------------------------------------------------------------------ #
# The runner
# ------------------------------------------------------------------------------------------------------------------ #
class Runner:
    def __init__(self, state_dir, rid=None):
        self.rid, self.state_dir = rid, state_dir
        self.left_said = []        # what the thread that empties the buffers left by earlier nights has to say
        self.core = None           # the processors dedicated to the camera of this night (cores.py)
        self.cpus = None           # those of everything else, as last applied
        self.core_next = 0.0
        self.up = False            # the driver has lived DRIVER_UP_S
        self.f = files(state_dir, rid)
        self.plan = read_json(self.f["plan"])
        self.run = {}
        self.driver = self.fmdt = self.gps = None
        self.fmdt_n = 0
        self.fmdt_started = 0.0
        self.fmdt_quick = 0
        self.fmdt_next = 0.0
        self.restart_asked = -1e9
        self.periodic_t = 0.0
        self.periodic_run = 0      # the run of FMDT the periodic restart ended last (asked once per run)
        self.end_run, self.end_t, self.end_cpu, self.end_sent = 0, 0.0, None, False   # the run whose end was asked, when
        self.end_again, self.end_next = 0, 0.0   # how many times its end was asked again to the driver, when it is next
        self.gps_next = 0.0
        self.clock_next = 0.0
        self.term = False          # SIGTERM / SIGINT received
        self.ended = False         # the end of the night came: the driver was asked to stop by this runner
        self.full = False          # the disk stayed full: the driver was asked to stop by this runner (Start: stop the night)
        self.full_since = None     # since when (time.monotonic()) the driver says that its recording is paused
        self.full_seen = 0.0       # when its last status line was read
        self.log_at, self.log_next = 0, 0.0   # how far its log was read for it; when it is next
        self.born = None           # the clock and time.monotonic() when the name of this launch was taken (name_again)
        self.early = []            # what was said before night_runner.log was open (say)
        self.end_passed = False    # ... while a resume waited for the clock: nothing is started (clock(), main())
        self.usr1 = self.usr2 = False
        self.force = False         # a second SIGTERM while stopping: the driver is killed at once
        self.log_f = None
        self.pack_queue = []       # runs of FMDT ended, whose per-frame logs are to be packed (fmdt/live/<run>/frame_logs.logz)
        self.packer = None         # the packing running (one at a time, at a low priority), and its run
        self.keeper = None         # the keeper of this launch: one that removes when Start asked for the meteors only, a witness (it removes nothing) for the night of a trial key
        self.keeper_mode = "witness"   # "meteors" while a keeper that removes runs for this launch
        self.keeper_last = None        # once the launch is over, what its last turn, handed over, does: "removes" what is left of the buffer, or "keeps" it
        self.keep_why = None           # why this launch, asked for the meteors only, removes nothing (said once)
        self.keeper_tries, self.keeper_next, self.keeper_off = 0, None, None   # its restarts; when the next; why none any more
        self.encoder, self.encoder_cmd = None, None   # the encoder, when the record of this launch asks for one
        self.encoder_wait = None   # why it is asked again every minute
        self.encoder_why, self.encoder_t = None, None   # why this launch has none although a codec was asked; when it was last started
        self.encoder_tries, self.encoder_busy, self.encoder_next, self.encoder_off = 0, 0, None, None   # as those of the keeper
        self.keeper_cmd, self.keeper_busy = None, 0   # its command, once it was started; how often the folder had another keeper
        self.packing = None
        self.launch_rec = None     # the record of this launch (recording/launches.py); None: it could not be written
        self.launch_said = False   # ... that it cannot be completed was said
        self.fmdt_killed = 0       # the run of FMDT this runner ended itself (it did not end when asked)

    # --- what is written -------------------------------------------------------------------------------------------
    def say(self, msg):
        """A message of the runner: in acquisition/night_runner.log of the night, and on stdout (the journal)."""
        line = "[%s] %s" % (dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), msg)
        print(line, flush=True)
        if not self.log_f:   # the folder of the night is not there yet (a resume that waits for its disk): kept for its log
            self.early = (self.early + [line])[-EARLY_LINES:]
            return
        early, self.early = self.early, []
        try:
            self.log_f.write("".join(l + "\n" for l in early + [line]))
            self.log_f.flush()
        except OSError:
            pass

    def save(self, **kw):
        self.run.update(kw)
        self.run["updated"] = iso(time.time())
        self.run["pids"] = {"runner": os.getpid(), "driver": self.driver.pid if self.driver and self.driver.poll() is None else None,
                            "fmdt": self.fmdt.pid if self.fmdt and self.fmdt.poll() is None else None,
                            "gps": self.gps.pid if self.gps and self.gps.poll() is None else None}
        try:
            write_json(self.f["run"], self.run)
        except OSError as e:
            print("run.json not written: %s" % e, flush=True)

    def end(self):
        """The end of the night, as it is now: Monitor may move it, both ways, while the night runs."""
        return night_end(self.plan, self.f["end"])[0]

    def disk_full(self, out, now):
        """Whether the night is to stop because its disk is full: asked in Start (plan["disk_full"] = "stop"), and the
        status lines of this launch have all said PAUSED for DISK_FULL_S (disk_full_limit). A silence (a camera that
        gives no frame) starts the count again: the line after it may say a pause that is over. So may any line once
        room was made, as the driver asks for it every 10 s only: the free space the line says is looked at too. DISABLED
        (an error of the disk) is not a full disk. When it would stop is in run.json (disk_full_at), for Monitor."""
        if self.plan.get("disk_full") != "stop" or now < self.log_next:
            return False
        self.log_next = now + DISK_LOOK_S
        from meteorlink.campaign.acqlog import STATUS_RE
        try:
            with open(os.path.join(out, "acquisition", "acquisition.log"), "rb") as f:
                f.seek(self.log_at)
                data = f.read(1 << 20)
        except OSError:
            return False
        whole = data.rfind(b"\n") + 1
        self.log_at += whole if whole or len(data) < 1 << 20 else len(data)
        said = [(m.group("disabled"), float(m.group("free_gb"))) for m in map(STATUS_RE.match, data[:whole].decode(errors="replace").split("\n")) if m]
        if not said:
            return False
        keep = self.plan.get("min_free_gb")
        keep = 20.0 if keep in (None, "") else float(keep)
        back = keep + max(1.0, 0.1 * keep)   # (what the drivers start again with; a free space not told, below 0, is no full disk)
        full = [s == "PAUSED " and 0 <= free < back for s, free in said]
        if not all(full) or now - self.full_seen > DISK_SILENT_S:
            self.full_since = None
        self.full_seen = now
        limit = self.disk_full_limit()
        if not full[-1]:
            if self.run.pop("disk_full_at", None):
                self.say("(II) room was made, or the recording is no longer paused: the night goes on")
                self.save()
            return False
        if self.full_since is None:
            self.full_since = now
            self.say("(WW) the disk is full, the recording is paused: the night stops in %g min if it still is" % (limit / 60))
            self.save(disk_full_at=iso(time.time() + limit))
        return now - self.full_since >= limit

    def disk_full_limit(self):
        keep = self.plan.get("keep") if isinstance(self.plan.get("keep"), dict) else {}
        more = keep.get("buffer_s") if keep.get("mode") == launches.METEORS else 0
        return float(self.plan.get("disk_full_s") or DISK_FULL_S) + (more if isinstance(more, (int, float)) else 0)

    # --- deciding what to do -------------------------------------------------------------------------------------
    def decide(self):
        """'fresh', 'resume' or None (nothing to do), from the plan and what the last runner of this plan wrote."""
        plan = self.plan
        if not plan or not plan.get("plan_id"):
            return None
        prev = read_json(self.f["run"], {}) or {}
        if prev.get("plan_id") != plan["plan_id"]:
            if plan.get("boot_id") and plan["boot_id"] != boot_id():   # its start never happened, and the machine restarted
                self.run = {"plan_id": plan["plan_id"], "events": []}
                self.save(status="failed", ended=iso(time.time()), error="this night was planned but its night runner "
                          "never started before the machine restarted: start it again from Start", error_id="never-%s" % plan["plan_id"])
                return None
            return "fresh"
        self.run = prev
        if prev.get("status") in STATUS_FINAL:
            return None
        self.keep_floor()
        end = self.end()
        stop = read_json(self.f["stop"], {}) or {}
        why = None
        by = None
        if stop.get("plan_id") == plan["plan_id"]:
            why, by = "stopped from Campaign while its runner was down", "stop"
        elif end is not None and time.time() >= end - 60:
            why, by = "its end came while its runner was down", "time"
        if why:
            if prev.get("boot_id") == boot_id():   # what the runner that crashed left running records no more
                reap(prev, plan, self.say)
                drop_fifo(prev)
            self.tell_behind()
            self.run.setdefault("events", []).append({"t": iso(time.time()), "msg": "night over: " + why})
            self.save(status="finished", ended=iso(time.time()), outcome=why, ended_by=by)
            return None
        if prev.get("boot_id") == boot_id():
            return "resume"   # this program ended in the middle of the night (a crash): systemd started it again
        if plan.get("restart_after_reboot"):
            return "resume"
        self.tell_behind()
        self.save(status="failed", ended=iso(time.time()),
                  error="the machine restarted during the night (at %s or before) and \"Restart acquisition "
                        "automatically after reboot\" was not chosen: the night was not restarted" % prev.get("updated"),
                  error_id="reboot-%s" % prev.get("launch"))
        return None

    # --- waiting, on a resume --------------------------------------------------------------------------------------
    def wait_for(self, what, ready, limit_s, launch):
        """Waits until ready() gives None (ready) or limit_s, the end of the night or a stop: None, or why not."""
        t0, said = time.monotonic(), False   # (not the clock: chrony may step it by hours while this waits)
        while not self.term:
            end = self.end()
            why = ready()
            if why is None:
                if said:
                    self.say("(II) %s: ready after %d s" % (what, time.monotonic() - t0))
                    self.save(waiting=None)
                return None
            if not said:
                said = True
                self.say("(WW) waiting for %s (at most %d min): %s" % (what, limit_s // 60, why))
                self.save(waiting="%s: %s" % (what, why))
            self.name_again()
            if time.monotonic() - t0 >= limit_s:
                return "%s, still after %d min: %s" % (what, limit_s // 60, why)
            if end is not None and time.time() >= end - 60:
                return "%s until the end of the night: %s" % (what, why)
            for _ in range(int(WAIT_STEP_S / TICK_S)):
                if self.term:
                    break
                time.sleep(TICK_S)
        return "stopped while waiting for %s" % what

    def disk_ready(self):
        """None when the folder of the night is there, on its disk, else why not."""
        out = self.plan["out"]
        if not os.path.isdir(out):
            return "%s is not there (disk not mounted yet?)" % out
        return disk_missing(out, self.plan.get("mount"))

    def camera_ready(self):
        """None when the driver sees the camera of the night (probe), else why not."""
        p = self.plan
        cmd = [p["driver"]["binary"], "probe"] + list(p["driver"].get("probe_args") or [])
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL,
                               cwd=os.path.dirname(p["driver"]["binary"]), env=dict(os.environ, **(p["driver"].get("env") or {})))
        except (OSError, subprocess.SubprocessError) as e:
            return "probe of the driver: %s" % e
        try:
            cams = (json.loads(r.stdout) or {}).get("cameras") or []
        except ValueError:
            cams = None
        if r.returncode != 0 or cams is None:
            lines = [l for l in (r.stderr + r.stdout).splitlines() if l.strip()]
            return "probe of the driver failed (exit %s): %s" % (r.returncode, lines[-1][:200] if lines else "no output")
        if not p.get("camera") or any(same_camera(c.get("id"), p["camera"]) for c in cams):
            return None
        return "camera %s not seen by the %s driver (%d other camera(s))" % (p["camera"], p["driver"].get("name"), len(cams))

    # --- checks before the driver ----------------------------------------------------------------------------------
    def check(self, resume):
        """None, or why the night cannot start."""
        p = self.plan
        drv = p["driver"]["binary"]
        if not os.access(drv, os.X_OK):
            return "the camera driver %s is missing or not executable" % drv
        if p["fmdt"].get("enabled"):
            if not os.access(p["fmdt"].get("bin") or "", os.X_OK):
                return "the FMDT program %s is missing or not executable (build FMDT, or start without detection)" % p["fmdt"].get("bin")
        return disk_missing(p["out"], p.get("mount")) or self.read_only_out()

    def folders_env(self):
        """The environment that tells a tool where Campaign keeps the folders of the nights (plan "folders_cfg": its
        --config and --base; none: the default file), so that it asks the same folders as this runner."""
        c = self.plan.get("folders_cfg") or {}
        return {k: str(c[n]) for k, n in (("METEORLINK_CAMPAIGN_CONFIG", "config"), ("METEORLINK_CAMPAIGN_BASE", "base"))
                if c.get(n)}

    def unit_env(self):
        """What a unit started for this runner is given of its environment: a unit starts with the environment of the
        user manager, never with the one of who asks for it. folders_env(), and where the state and the configuration
        of the user are (HOME, XDG_CONFIG_HOME): the packing says that it writes where this runner looks for it
        (recording/writers.py), and asks the same folders of the nights. Without them, a runner whose own are not
        those of the user manager would wait PACK_SAID_S for a packing it cannot see. XDG_CONFIG_HOME is given even
        when this runner has none: the user manager may have one of its own."""
        e = {"XDG_CONFIG_HOME": os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")}
        if os.environ.get("HOME"):
            e["HOME"] = os.environ["HOME"]
        e.update(self.folders_env())
        return e

    def read_only_out(self):
        """None, or why nothing is to be written in the folder of the night: it is in a folder of the nights that is
        read only (Machine > Disks and folders). Asked at each start of this runner, a resume too: the mark may have
        been set since the night was started, and nothing is created there then."""
        out = self.plan["out"]
        try:
            from meteorlink.campaign import disks   # (here only: the rest of the runner does without it)
            c = self.plan.get("folders_cfg") or {}
            disks.install_marks(c.get("config"), c.get("base"))
            return disks.refusal(out)
        except Exception as e:   # not known: nothing is written, as when the file of the folders cannot be read
            return "whether %s is read only cannot be asked (%s: %s)" % (out, type(e).__name__, e)

    def clock_wait(self):
        """Seconds left to chrony on a resume (plan "clock_wait_s": another time, for the tests)."""
        try:
            return max(1.0, float(self.plan.get("clock_wait_s") or CLOCK_WAIT_S))
        except (TypeError, ValueError):
            return float(CLOCK_WAIT_S)

    def keep_floor(self):
        """A night that goes on after its runner ended: keeps in run.json the last time the night wrote, by the runner
        of before (clock_floor: "updated" is written by the clock of now from here on), and whether the clock is seen
        before it (clock_behind), until the clock is found good: see clock()."""
        r = self.run
        floor = max([t for t in (when(r.get("updated")), when(r.get("clock_floor"))) if t is not None], default=None)
        r["clock_floor"] = iso(floor)
        if floor is not None and time.time() < floor - (CLOCK_BACK_S if r.get("clock_synced") is True else CLOCK_BACK_FREE_S):
            r["clock_behind"] = True

    def clock_good(self, synced, t=None):
        """The clock is taken for good: what a resume kept of it in run.json is of no use any more. clock_synced: the
        night is recorded by a clock that can be trusted (the clock the machine keeps while it is off follows it).
        t: what timesource.trust() said. clock_by: what makes it so, "chrony" or "manual" (set by hand: clock_set says
        when and how); None for a night recorded by a clock that was not checked. clock_note_at: the setting the note
        of the clock set by hand holds now, whatever the clock goes by (None: none): what tells a resume whether the
        clock was set since (set_since_floor)."""
        for k in ("clock_floor", "clock_behind", "clock_wrong", "clock_set"):
            self.run.pop(k, None)
        self.run["clock_synced"] = bool(synced)
        self.run["clock_by"] = ((t or {}).get("by") or "chrony") if synced else None
        e = ((t or {}).get("manual") or {}).get("set")
        self.run["clock_note_at"] = self.note_at(t)
        if self.run["clock_by"] == "manual" and e:
            try:
                self.run["clock_set"] = {"at": iso(e["at"]), "by": e.get("by"), "uncertainty_s": e.get("uncertainty_s"), "source": e.get("source")}
            except (OverflowError, OSError, ValueError, TypeError):
                pass

    def chrony_etc(self):
        """The folder of the files of chrony (plan "chrony_etc": another one, for the tests, as "clock_note" is another
        note of the clock set by hand; no field of Start sets them)."""
        return self.plan.get("chrony_etc") or timesource.ETC

    def ask_chrony(self):
        """(What `chronyc tracking` prints, whether it says the clock is synchronized)."""
        try:
            r = subprocess.run(["chronyc", "tracking"], capture_output=True, text=True, timeout=10)
            txt = r.stdout + r.stderr
        except (OSError, subprocess.SubprocessError) as e:
            txt = "chronyc tracking: %s\n" % e
        return txt, "Leap status     : Normal" in txt or ("Leap status" in txt and ": Normal" in txt.split("Leap status", 1)[1].split("\n", 1)[0])

    def by_hand(self, t, resume, act=True):
        """Manual mode, chrony synchronizes nothing: the clock is the one set by hand (Machine tab, Time; t: what
        timesource.trust() said of it). None when the night may record, else why not. Nothing is waited for: no source
        will ever set this clock, and it cannot be set while a night runner lives (the root program refuses). A night
        that resumes after the clock was lost (a power cut, and no battery for the clock of the machine) ends in
        error, and the clock is then free to be set. On a resume the clock must not be before the last time this
        night wrote either (clock_behind: keep_floor), unless it was set by hand since (set_since_floor): a clock
        its note takes for good is then said lost, for everybody (timesource.say_lost). A night started with the
        clock not checked goes on so, unless
        the clock is behind in that way (by more than CLOCK_BACK_FREE_S for such a night). act=False: the answer
        only (asked before the waits of a resume)."""
        p, r = self.plan, self.run
        # (a clock set by hand after this night last wrote is behind because it was set so: it is the right one)
        behind = bool(resume) and r.get("clock_behind") is True and not (t["good"] and self.set_since_floor(t))
        if t["good"] and not behind:
            if act:
                self.clock_good(True, t)
            return None
        why = t["why"] if not t["good"] else self.say_behind()
        free = "forced" if p.get("force") else "simulated camera" if p.get("simulated") else \
            "this night was recorded so before" if resume and r.get("clock_synced") is False else None
        if free and not behind:
            if act:
                self.say("(WW) the clock is set by hand and cannot be trusted (%s): recorded all the same, its timestamps may be "
                         "wrong (%s)" % (why, free))
                self.clock_good(False, t)
            return None
        if resume:
            return "the night could not resume: %s, then start the night again (a night of a schedule is started again by its schedule)" % why
        return "%s, or start with the clock not checked" % why

    def say_behind(self):
        """The clock set by hand is before the last time this night wrote, and its note takes it for good: this night
        knows better. Said lost for everybody (timesource.say_lost: the scheduler, Start, Monitor), or the next night
        would be recorded by it without a word. Returns what this night says of it."""
        floor = self.run.get("clock_floor")
        noted = timesource.say_lost("the clock went back in time: a night that resumed found it before the last time that night "
                                    "wrote (%s). S%s" % (floor, timesource.SET_IT[1:]), self.plan.get("clock_note"))
        return "the clock, set by hand, says a time before the last one this night wrote (%s): it went back in time%s. S%s" % (
            floor, "" if noted else ", and that could not be noted for the nights to come (the state folder cannot be written?): they "
            "would be recorded by it", timesource.SET_IT[1:])

    def note_at(self, t=None):
        """The setting the note of the clock set by hand holds (its "at"; None: none), whatever the clock goes by. t:
        what timesource.trust() said, when it read the note."""
        e = ((t or {}).get("manual") or {}).get("set") or timesource.read_note(self.plan.get("clock_note")).get("set") or {}
        return e.get("at")

    def set_since_floor(self, t):
        """Manual time source: the clock was set after this night last wrote, and a clock seen before that time was
        set so: it did not go back by itself. The clock is never set while a night runner lives (the root program
        refuses): a setting that is not the one the note held when this night last took its clock (clock_note_at:
        clock_good) was made since. A night of a runner of before, that did not note it: the setting, told by the
        clock of before it (when it was made, less what it moved the clock by), is after clock_floor."""
        e = ((t or {}).get("manual") or {}).get("set") or {}
        if "clock_note_at" in self.run:
            return e.get("at") is not None and e["at"] != self.run["clock_note_at"]
        floor = when(self.run.get("clock_floor"))
        try:
            return floor is not None and e.get("by") in ("device", "typed") and float(e["at"]) - float(e.get("moved_s") or 0.0) > floor
        except (KeyError, TypeError, ValueError):
            return False

    def look(self):
        """The clock now: (what `chronyc tracking` prints, whether it says the clock is synchronized (None: no chronyc
        here), timesource.trust() of the clock, whether the clock is the one set by hand). It is in manual mode,
        unless chrony synchronizes the clock all the same (a source MeteorLink does not manage), or has selected a
        source already and will. A chrony that goes by its own clock ('local' in chrony.conf) or that is not there
        follows nothing: the clock is then the one set by hand."""
        txt, synced = self.ask_chrony() if shutil.which("chronyc") else ("chronyc: not found\n", None)
        etc = self.chrony_etc()
        try:
            mode = timesource.config(etc)["mode"]
        except (OSError, KeyError, ValueError):
            mode = ""
        followed = None
        if mode == "manual" and synced is False:   # a source chrony has selected, before it says the clock synchronized
            try:
                r = subprocess.run(["chronyc", "-n", "-c", "sources"], capture_output=True, text=True, timeout=5)
                followed = next((x["name"] for x in timesource.sources(r.stdout) if x["state"] == "*"), None) if r.returncode == 0 else None
            except (OSError, subprocess.SubprocessError):
                pass
        ref = next((line for line in txt.splitlines() if line.startswith("Reference ID")), "")
        t = timesource.trust(synced, etc, self.plan.get("clock_note"), followed=followed, mode=mode, local=timesource.LOCAL_REF in ref)
        return txt, synced, t, mode == "manual" and t["by"] != "chrony" and not followed

    def tell_behind(self):
        """A night that is not resumed (decide): a clock set by hand that is before the last time this night wrote is
        said lost all the same (say_behind), for the nights to come, and the night tells it. Before its outcome is
        saved, in one write: a night given for over is one Start may start again, while this runner still lives; cut
        here, it is decided again at the next start."""
        if self.run.get("clock_behind") is not True:
            return
        _, _, t, hand = self.look()
        if hand and t["good"] and not self.set_since_floor(t):
            why = self.say_behind()
            self.say("(EE) " + why)
            self.run.setdefault("events", []).append({"t": iso(time.time()), "msg": "clock: " + why})

    def lost_by_hand(self):
        """On a resume, before any wait: why the night cannot go on when the clock is one set by hand that was lost
        (by_hand), else None. Waiting for the disk or the camera first would keep a night runner alive, and the clock
        cannot be set meanwhile."""
        _, _, t, hand = self.look()
        return self.by_hand(t, True, act=False) if hand else None

    def clock(self, out, launch, resume, floor=None):
        """chronyc tracking in time/; refused when the clock is not synchronized (unless forced or simulated); after a
        restart of the machine, waits for it CLOCK_WAIT_S at most, then records anyway. Never when the clock was seen
        before floor, the last time this night wrote before it was interrupted (keep_floor): not synchronized and
        back in time, it is wrong for sure (a machine without a clock of its own that lost its power starts again
        from an old date), and the end of the night means nothing by it: it would record day and night. Waited for
        then, until it is synchronized, the night is stopped or its end comes, even once the clock has gone past
        floor (it is late by as long as the machine was off): "clock_behind" in run.json, kept with "clock_floor"
        through a stop of the runner. In manual mode the clock is the one set by hand, and nothing is waited for:
        see by_hand()."""
        t0, said, note = time.monotonic(), False, ""
        while True:
            txt, synced, t, hand = self.look()
            if synced is None and not hand:   # (no chronyc, and no clock set by hand to ask the note about)
                self.say("(WW) chronyc not found: the clock of the machine is not checked")
                self.clock_good(False)
                return None
            if resume:
                launch = self.name_again()   # (chrony has just set the clock, as a rule)
            if t["by"] == "chrony":
                self.clock_good(True, t)
                break
            if self.term:   # (what is known of the clock stays in run.json, for the next resume)
                break
            if hand:
                e = (t["manual"] or {}).get("set")
                note = "\nMeteorLink: manual time source, chrony follows nothing. %s\n" % (
                    "The clock was set by hand: %s." % timesource.how_set(e) if t["good"] and e else "The clock cannot be trusted: %s." % t["why"])
                why = self.by_hand(t, resume)
                if why:
                    self.run.pop("waiting", None)
                    with open(os.path.join(out, "time", "chrony_start_%s.txt" % launch), "w") as fo:
                        fo.write(txt + note)
                    return why
                if self.run.get("clock_by") == "manual":
                    self.say("(II) manual time source: the clock was set by hand, %s" % timesource.how_set(e))
                break
            if not resume:
                if self.plan.get("force") or self.plan.get("simulated"):
                    self.say("(WW) clock not synchronized: timestamps may jump if chrony steps the clock (%s)"
                             % ("forced" if self.plan.get("force") else "simulated camera"))
                    self.clock_good(False)
                    break
                with open(os.path.join(out, "time", "chrony_start_%s.txt" % launch), "w") as fo:
                    fo.write(txt)
                return "the clock is not synchronized (no GPS fix?): check chronyc sources, or start with the clock not checked"
            end = self.end()
            if end is not None and time.time() >= end:   # (a clock that is late says so: the night is over, see main())
                self.end_passed = True
                break
            behind = self.run.get("clock_behind") is True
            late = time.monotonic() - t0 > self.clock_wait()   # (before that chrony may just not be there yet)
            if late and not behind:
                self.say("(WW) clock still not synchronized after %d min: recording anyway" % (self.clock_wait() // 60))
                self.clock_good(False)
                break
            if late and not said:
                said = True
                self.say("(EE) the clock is not synchronized and said a time before the last one this night wrote (%s): it is "
                         "wrong, the night waits for it to be synchronized" % iso(floor))
            self.save(status="starting", clock_wrong=True if late else None,
                      waiting="the clock to be synchronized (chrony)" + (": it said a time before the last one this night wrote" if late else ""))
            time.sleep(5 if self.clock_wait() >= 60 else 0.5)
        self.run.pop("waiting", None)
        self.run.pop("clock_wrong", None)
        with open(os.path.join(out, "time", "chrony_start_%s.txt" % launch), "w") as fo:
            fo.write(txt + note)
        return None

    def name_again(self):
        """The name of this launch; taken again when the clock was set since it was taken (self.born), while a resume
        waits (the disk, the camera, the clock: after a restart, a machine without a clock of its own starts from an
        old date until chrony sets it). The name is read as the time of the launch (Monitor: its log since then, its
        runs of FMDT) and names its files: an old date would hide this launch behind the ones before. Nothing of the
        launch is recorded under its name before the waits are over; a clock set later (no chrony to wait for, a night
        recorded all the same after CLOCK_WAIT_S) leaves the name as it is."""
        launch, born = self.run.get("launch"), self.born
        if not launch or not born or abs((time.time() - born[0]) - (time.monotonic() - born[1])) <= LAUNCH_STEP_S:
            return launch
        new = utc_tag()
        while new in (self.run.get("launches") or []):
            time.sleep(0.2)
            new = utc_tag()
        self.born = (time.time(), time.monotonic())
        self.run["launches"] = [new if x == launch else x for x in self.run.get("launches") or []]
        self.run["launch"] = new
        for e in self.run.get("events") or []:   # "night resumed (launch ...": said by the name and the clock of before
            if isinstance(e, dict) and "(launch %s," % launch in str(e.get("msg")):
                e.update(t=iso(time.time()), msg=e["msg"].replace("(launch %s," % launch, "(launch %s," % new))
        self.say("(II) the clock was set while this launch waited: launch %s is named %s from now on" % (launch, new))
        self.save()
        out = self.plan["out"]
        try:
            os.replace(os.path.join(out, "time", "chrony_start_%s.txt" % launch), os.path.join(out, "time", "chrony_start_%s.txt" % new))
        except OSError:
            pass
        # Only where the folders of the night are there (never before main() made them, nor once its disk is gone):
        # write_json makes the folders it needs, and the folder of the night made here would end the wait for its disk.
        if self.log_f and os.path.isdir(layout.Paths(out, layout.LAYOUT).config):
            try:
                self.write_camera(out, new)
            except OSError:
                pass
        return new

    def write_camera(self, out, launch):
        """config/camera.json: which camera recorded the night, by its name."""
        p = self.plan
        write_json(os.path.join(layout.Paths(out, layout.LAYOUT).config, "camera.json"), {
            "driver": (p.get("driver") or {}).get("name"), "camera_id": public_id(p.get("camera")), "name": p.get("camera_name"),
            "model": p.get("camera_model"), "serial": p.get("camera_serial"), "label": p.get("camera_label"),
            "simulated": bool(p.get("simulated")), "launch": launch,
            "camera_key": "%s:%s" % ((p.get("driver") or {}).get("name"), public_id(p.get("camera")))})

    # --- the time log (option): the clock every minute, and the GPS ------------------------------------------------
    def time_log(self):
        p = self.plan
        return bool(p.get("time_log", p.get("gps_log")))   # gps_log: a plan written when the option was the GPS log only

    def log_clock(self, out, launch):
        """One more line in time/chrony_<launch>.csv: the clock of the machine now, as chrony sees it (the source it
        follows, how far the clock is from it; and the best source it only watches). A line is written even when
        chrony does not answer: the hole is seen."""
        if not shutil.which("chronyc"):
            return
        try:
            r = subprocess.run(["chronyc", "-c", "tracking"], capture_output=True, text=True, timeout=5)
            line = (r.stdout.strip().splitlines() or [""])[-1] if r.returncode == 0 else ""
        except (OSError, subprocess.SubprocessError):
            line = ""
        answers = line.count(",") == 13
        if not answers:
            line = "," * 13
        try:
            mode = timesource.config(self.chrony_etc())["mode"]
        except (OSError, KeyError, ValueError):
            mode = ""
        # synchronized during a night that started without: noted, for a resume (keep_floor). Not a chrony that goes by its
        # own clock while the time source is manual ('local' in chrony.conf): the clock is still the one set by hand
        if line.endswith(",Normal") and self.run.get("clock_by") != "chrony" and not (mode == "manual" and line.startswith(timesource.LOCAL_REF + ",")):
            self.run.update(clock_synced=True, clock_by="chrony")
            self.run.pop("clock_set", None)
        w = None
        if answers:   # the best source chrony only watches: in manual mode, what tells how far the clock set by hand is
            try:      # (not asked to a chrony that has just not answered: the night is not kept waiting twice)
                r = subprocess.run(["chronyc", "-n", "-c", "sources"], capture_output=True, text=True, timeout=3)
                w = timesource.watched(r.stdout) if r.returncode == 0 else None
            except (OSError, subprocess.SubprocessError):
                pass
        line += ",%s,%.9f,%.9f" % (w["name"].replace(",", " "), w["offset_s"], w["error_s"]) if w else ",,,"
        path = os.path.join(out, "time", "chrony_%s.csv" % launch)
        try:
            new = not os.path.exists(path)
            with open(path, "a") as fo:
                fo.write((CLOCK_COLS + "\n" if new else "") + "%s,%s,%s\n" % (
                    dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z", mode, line))
            if new:
                self.say("(II) time log: the clock every %g s in time/chrony_%s.csv" % (self.clock_period(), launch))
        except OSError as e:
            if not self.run.get("clock_log_error"):
                self.say("(WW) time log: time/chrony_%s.csv not written: %s" % (launch, e))
                self.run["clock_log_error"] = True

    def clock_period(self):
        try:
            return max(1.0, float(self.plan.get("clock_log_s") or CLOCK_LOG_S))
        except (TypeError, ValueError):
            return float(CLOCK_LOG_S)

    def tend_time_log(self, out, launch):
        if not self.time_log():
            return
        if time.time() >= self.clock_next:
            self.clock_next = time.time() + self.clock_period()
            self.log_clock(out, launch)
        if (self.gps is None or self.gps.poll() is not None) and time.time() >= self.gps_next:
            if self.gps is not None and not self.run.get("gps_ended"):   # said once: it is tried again every GPS_RETRY_S
                self.say("(WW) the GPS log ended (exit code %s): no GPS, or gpsd does not run; tried again every %d s"
                         % (self.gps.returncode, GPS_RETRY_S))
                self.run["gps_ended"] = True
            self.gps_next = time.time() + GPS_RETRY_S
            self.start_gps(out, launch)

    # --- the cores -------------------------------------------------------------------------------------------------
    # Never in the way of the night: whatever fails here, it is recorded without a core of its own.
    def take_core(self):
        conf = self.plan.get("cores") or {}
        if conf.get("mode") in (None, "off") or not cores.can():
            return
        name = (self.plan.get("driver") or {}).get("name")
        if not (self.plan.get("driver") or {}).get("dedicated_core"):
            self.say("(II) no core dedicated to this camera: the %s driver does not use one" % name)
            return
        try:
            self.core = cores.claim(self.state_dir, self.rid, conf, self.plan.get("camera_name") or "")
        except (OSError, ValueError) as e:
            self.say("(WW) no core dedicated to this camera: %s" % e)
            return
        self.say("(II) processor %s dedicated to the camera" % ", ".join(map(str, self.core)) if self.core else
                 "(WW) no core dedicated to this camera: none is left to give")

    def give_core_back(self):
        self.core = None
        try:
            cores.release(self.state_dir, self.rid)
        except (OSError, ValueError) as e:
            self.say("(WW) the core of the camera is not given back: %s" % e)

    def tend_cores(self, now=None):
        """Everything of this night but the thread that takes the frames stays off the cores of the cameras, those of
        the other nights too (they come and go). What is started later inherits it from this process."""
        if not cores.can() or now is not None and now < self.core_next:
            return
        self.core_next = (now or 0) + CORES_S
        try:
            if self.core and self.up and not cores.on(cores.session(self.driver.pid), self.core):
                self.say("(WW) the camera driver did not take its core (a program built before this was added? build it "
                         "again): given back")
                self.give_core_back()
            cpus = cores.others(self.state_dir)
            if cpus == self.cpus or self.cpus is None and not cores.claims(self.state_dir):
                return
            self.cpus = cpus
            pids = [p.pid for p in (self.fmdt, self.gps, self.packer, self.keeper, self.encoder) if p is not None]
            cores.move([os.getpid()] + pids, cpus)
            if self.encoder is not None:   # (then the ffmpeg it runs: the next one starts where it is)
                cores.move(cores.children(self.encoder.pid), cpus)
            if self.driver is not None:
                cores.move(cores.session(self.driver.pid), cpus, but=self.core)
        except (OSError, ValueError) as e:
            self.say("(WW) cores of the cameras: %s" % e)

    # --- the processes -------------------------------------------------------------------------------------------
    def start_gps(self, out, launch):
        if not self.time_log() or self.term:
            return
        if not shutil.which("gpspipe"):
            if not self.run.get("gps_missing"):
                try:
                    set_up = bool(timesource.config()["gps_configured"])
                except (OSError, KeyError, ValueError):
                    set_up = True
                self.say("(WW) gpspipe not found (package gpsd-clients): no GPS log for this night" if set_up else
                         "(II) no GPS on this machine (gpspipe is not installed): the time log is the clock alone")
                self.run["gps_missing"] = True
            return
        try:
            self.gps = subprocess.Popen(["gpspipe", "-w"], stdout=open(os.path.join(out, "time", "gps_%s.json" % launch), "ab"),
                                        stderr=open(os.path.join(out, "time", "gps.log"), "ab"), stdin=subprocess.DEVNULL)
            if not self.run.get("gps_ended"):
                self.say("(II) GPS log: gpspipe -w > time/gps_%s.json (pid %d)" % (launch, self.gps.pid))
        except OSError as e:
            self.say("(WW) GPS log not started: %s" % e)

    # --- the record of the launch (recording/launches.py) ----------------------------------------------------------
    def open_launch(self, out, launch):
        """Writes the record of this launch, acquisition/launch_<n>.json, before its driver is started: its number,
        the boot of the machine, and where the log of the driver and the index of FMDT stand (given to the disk
        first). The record of a launch before is closed when nothing of its driver is left; a driver that lives, or
        may, is named in the new record (alive_before), and a driver started in this folder without a record, of
        which nothing says it ended, is noted too (unrecorded_before): what is written during this launch then
        proves nothing, and the night records all the same. Returns the record; None when it could not be written:
        a night is never kept from recording by its records, whatever is wrong with them."""
        acq = os.path.join(out, "acquisition")
        try:
            log = os.path.join(acq, launches.LOG)
            if not launches.end_last_line(log):   # the part of the log of this launch starts on a line of its own
                raise OSError("the last line of the log of the driver could not be ended")
            boot = boot_id()
            told = launches.Launches(acq).refresh()
            seen = told.list
            n = max([e["n"] for e in seen] or [0]) + 1
            alive = []
            for e in seen:
                rec = e["record"]
                if rec.get("closed") and not rec.get("unreadable"):
                    continue
                over = launches.driver_over(rec, boot)
                if over is None and not rec.get("unreadable") and not rec.get("driver") and e["starts"] == 0:
                    over = True   # its driver was never started: its runner ended between the record and the start
                if not over:
                    alive.append(e["n"])
                    continue
                try:
                    launches.write(acq, dict(rec, closed={"t": iso(time.time()), "by": n,
                                                         "why": "nothing of its driver was left when launch %d started" % n}))
                except (OSError, ValueError):   # left open: the next launch looks again
                    pass
            # (a launch whose keeper may remove: only when Start asked for the meteors only, keepmode.py)
            from meteorlink.campaign import keepmode
            mode = launches.METEORS if keepmode.by_start(self.plan) and not keepmode.of_plan(self.plan) else launches.FULL
            rec = {"version": launches.VERSION, "n": n, "launch": launch, "mode": mode, "boot_id": boot,
                   "t": iso(time.time()), "mono": round(time.monotonic(), 3), "log_size": launches.synced_size(log),
                   "index_size": launches.synced_size(layout.Paths(out, layout.LAYOUT).fmdt_index), "fmdt": [],
                   # what the driver said it does when Campaign checked it (segment_lines: it announces its segments)
                   "features": [f for f in (self.plan.get("driver") or {}).get("features") or [] if isinstance(f, str)]}
            from meteorlink.recording import encoder
            self.encoder_why = None
            # (what it keeps is to be encoded, its events or its segments: recording/encoder.py. Not the segments of a night
            # that has a keeper which only looks: it reads them)
            looked = mode == launches.FULL and (self.plan.get("keep") or {}).get("mode") in KEEP_MODES
            told_of = mode != launches.FULL or "segment_lines" in rec["features"]   # (without its lines no segment is known to be its own)
            if encoder.asked({"mode": mode, "codec": self.plan.get("codec")}) and told_of and not looked:
                rec["codec"] = {k: self.plan["codec"][k] for k in ("quality", "speed")}
            elif self.plan.get("codec_why"):
                self.encoder_why = self.plan["codec_why"]
                self.say("(WW) encoder: %s: this night stays raw" % self.encoder_why)
            elif self.plan.get("codec"):
                self.encoder_why = "the driver of this launch does not announce its segments" if not told_of else \
                    "a trial keeper reads the segments of this night" if looked else "the codec of the plan is not one for this launch"
                self.say("(WW) encoder: %s: what it records stays raw" % self.encoder_why)
            if self.plan.get("ageing"):   # (what becomes of its events later: recording/ageing.py reads it in this record, and nowhere else)
                from meteorlink.recording import ageing
                rule = None if self.plan.get("codec") else ageing.asked(dict(rec, ageing=self.plan["ageing"]))   # (its videos are made from the start)
                if rule:
                    rec["ageing"] = ageing.rule_here(rule, out, self.run.get("clock_synced"))
                    if not rec["ageing"]["place"]:
                        self.say("(WW) ageing: nothing names the disk of this night: its events stay as they are")
                else:
                    self.say("(WW) ageing: the rule of the plan is not one for this launch: its events stay as they are")
            elif self.plan.get("ageing_why"):
                self.say("(WW) %s: its events stay as they are" % self.plan["ageing_why"])
            if rec["log_size"] is None or rec["index_size"] is None:
                raise OSError("the size of the log of the driver or of the index of FMDT cannot be told")
            if alive:
                rec["alive_before"] = alive
                self.say("(WW) the camera driver of launch %s of this folder lives, or may (nothing says it ended): what is "
                         "written during this launch cannot be told from what it writes" % ", ".join(map(str, alive)))
            if told.unrecorded(boot):
                rec["unrecorded_before"] = True
                self.say("(WW) a camera driver was started in this folder without a launch record (a launch whose record "
                         "could not be written, a night started by a version before these records), and nothing says it "
                         "ended: what is written during this launch cannot be told from what it writes")
            launches.write(acq, rec, new=True)
            return rec
        except Exception as e:   # noqa: BLE001 (whatever is wrong with the records, the night records)
            self.say("(WW) no record of this launch (%s): the night records all the same, and nothing says which "
                     "segments this launch wrote" % (str(e) or type(e).__name__))
            return None

    def note_launch(self, **more):
        """Completes the record of this launch (its driver, a run of FMDT, its end). Never in the way of the night."""
        rec = self.launch_rec
        if rec is None:
            return
        rec.update(more)
        try:
            launches.write(os.path.join(self.plan["out"], "acquisition"), rec)
        except Exception as e:   # noqa: BLE001
            if not self.launch_said:
                self.launch_said = True
                self.say("(WW) the record of launch %d could not be completed (%s)" % (rec["n"], str(e) or type(e).__name__))

    def note_fmdt(self, state, **more):
        """A run of FMDT in the record of the launch. "running": {"run", "pid", "t0" (time.monotonic()), "started"};
        then how it ended ("ended", "killed" by this runner, "not started"), with "t1", "ended" and what `more` says.
        t0 and t1 are when this runner started the run and when it saw it ended: FMDT looked at nothing before the
        one nor after the other, and not at everything between them (it opens the frames after it started, and the
        runner sees its end at its next turn). What it did look at is told by the index of FMDT, not by these."""
        rec = self.launch_rec
        if rec is None:
            return
        runs = rec.setdefault("fmdt", [])
        now = {"t": round(time.monotonic(), 3), "at": iso(time.time())}
        if state == "running" or state == "not started":
            if len(runs) >= FMDT_RUNS_NOTED:
                self.note_launch(fmdt_dropped=rec.get("fmdt_dropped", 0) + 1)
                return
            runs.append(dict({"run": self.fmdt_n, "state": state, "t0": now["t"], "started": now["at"]}, **more))
        else:
            for r in reversed(runs):
                if r.get("run") == self.fmdt_n and r.get("state") == "running":
                    r.update(more, state=state, t1=now["t"], ended=now["at"])
                    break
            else:
                return
        self.note_launch()

    def note_detection(self, state, why=None, write=True):
        """Whether FMDT is asked to look at the frames, in the record of the launch: "on", "off" (no detection for
        this night), "paused" (stopped from Campaign), "given_up" (it failed too many times in a row). write False:
        written with what is noted next (each writing of the record waits for the disk of the night)."""
        rec = self.launch_rec
        if rec is None or (rec.get("detection") or {}).get("state") == state:
            return
        rec["detection"] = {"state": state, "t": round(time.monotonic(), 3), "at": iso(time.time())}
        if why:
            rec["detection"]["why"] = str(why)[:200]
        if write:
            self.note_launch()

    def close_launch(self, rc):
        """The end of the launch in its record, once nothing of the session of its driver is left. Something left (the
        program of a wrapper, a driver stuck in the kernel): the record stays open, and the next launch looks again."""
        if self.launch_rec is None or self.driver is None:
            return
        left = launches.session_alive(self.driver.pid) if rc is not None else True
        if left is False:
            self.note_launch(closed={"t": iso(time.time()), "rc": rc})
        else:
            self.say("(WW) something of the camera driver of this launch still lives, or may: its record (launch %d) is "
                     "left open" % self.launch_rec["n"])

    def start_driver(self, out, fifo, launch):
        p = self.plan
        cmd = [p["driver"]["binary"], "acquire", "--out", out, "--settings", self.f["settings"]]
        if p.get("camera"):
            cmd += ["--camera", p["camera"]]
        # no --until: this runner stops the driver at the end of the night, which Monitor may move
        for opt, key in (("--segment-s", "segment_s"), ("--compress", "compress"), ("--compress-level", "compress_level"),
                         ("--min-free-gb", "min_free_gb"), ("--ram-mb", "ram_mb")):
            if p.get(key) not in (None, ""):
                cmd += [opt, str(p[key])]
        if fifo:
            fm = p["fmdt"]
            cmd += ["--fmdt-fifo", fifo]
            pre = fm.get("preset") or {}
            for opt, key in (("--fmdt-shift", "fmdt_shift"), ("--fmdt-black", "fmdt_black"),
                             ("--fmdt-black-offset", "fmdt_black_offset"), ("--fmdt-black-sigma", "fmdt_black_sigma"),
                             ("--fmdt-black-noise-free", "fmdt_black_noise_free")):
                v = pre.get(key)
                if key == "fmdt_shift" and v == "auto":
                    v = auto_shift((p.get("settings") or {}).get("pixel_format"))
                if v not in (None, "", "auto") or (key == "fmdt_black" and v == "auto"):
                    cmd += [opt, str(v)]
        rec = self.launch_rec = self.open_launch(out, launch)
        path = os.path.join(out, "acquisition", "acquisition.log")
        # The start line of the launch, as its record names it: the part of the log of each launch is told by it
        # (recording/launches.py). Without a record, the line of before: a start that proves nothing, on a line of its
        # own all the same (with a record, the last line of the log was ended before its size was noted)
        said = launches.start_line(rec["n"], launch, rec["mode"]) if rec else ""
        head = "" if rec or launches.end_last_line(path) else launches.CUT.decode() + "\n"
        log = open(path, "ab")
        log.write(("%s[%s] (II) night runner: %s%s\n" % (head, iso(time.time()), said, " ".join(cmd))).encode())
        log.flush()
        try:
            os.fsync(log.fileno())
        except OSError:
            pass
        self.log_at = log.tell()   # (disk_full(): only what this driver says)
        self.say("(II) camera driver: %s" % " ".join(cmd))
        env = dict(os.environ, **(p["driver"].get("env") or {}))
        env.pop(cores.ENV, None)
        if self.core:   # started on the other cores as everything else: it puts its thread that takes the frames there
            env[cores.ENV] = ",".join(map(str, self.core))
        try:
            self.driver = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, env=env,
                                           cwd=os.path.dirname(p["driver"]["binary"]), start_new_session=True)
        except OSError:
            self.note_launch(closed={"t": iso(time.time()), "why": "the driver could not be started"})
            raise
        self.driver_t0 = time.monotonic()   # its own process group: killed whole (a wrapper and its program)
        self.note_launch(driver={"pid": self.driver.pid, "sid": self.driver.pid})   # (a session of its own: its number)
        self.keeper_tries, self.keeper_next, self.keeper_off = 0, time.monotonic(), None   # (started by tend_keeper)
        self.encoder_tries, self.encoder_busy, self.encoder_next, self.encoder_off = 0, 0, time.monotonic(), None   # (started by tend_encoder)

    def start_fmdt(self, out, launch, fifo):
        fm = self.plan["fmdt"]
        self.fmdt_n += 1
        self.fmdt_started = time.monotonic()
        name = "%s_run_%d" % (launch, self.fmdt_n)
        d = os.path.join(out, "fmdt", "live", name)
        logs = os.path.join(fm["logs_dir"], name)
        os.makedirs(d, exist_ok=True)
        try:
            os.makedirs(logs, exist_ok=True)
        except FileNotFoundError:   # the packing of an earlier run removed an empty folder above it just now
            os.makedirs(logs, exist_ok=True)
        live = read_json(self.f["live"], {}) or {}
        opts, vals = fmdt_args(fm.get("preset") or {}, live)
        # FMDT is never asked for the clip of a meteor (--vid-ext-path), whatever the preset says: it stops reading
        # frames while each is encoded, and the frames it then misses are frames nothing is known about
        params = "hyst=%s/%s knn=%s ddev=%s clips=off" % (vals.get("hyst_lo"), vals.get("hyst_hi"), vals.get("knn_d"), vals.get("trk_ddev"))
        if live.get("opts"):
            params += " opts=%s" % live["opts"]
        with open(os.path.join(d, "fmdt_params.txt"), "w") as fo:
            fo.write(params + "\n")
        with open(os.path.join(d, "log_path.txt"), "w") as fo:
            fo.write(os.path.join(logs, "log") + "\n")
        prog = [fm["bin"]]
        if shutil.which("stdbuf"):
            prog = ["stdbuf", "-oL"] + prog   # tracks.txt line by line: the FMDT console of the Logs tab
        cmd = prog + ["--vid-in-dec", "RAW-STREAM", "--vid-in-path", fifo] + opts + [
            "--log-path", os.path.join(logs, "log"), "--log-trk-end", "--trk-roi-path", os.path.join(d, "tracks_2_rois.txt")]
        with open(os.path.join(d, "command.txt"), "w") as fo:
            fo.write(" ".join(cmd) + "\n")
        # FMDT and its options as a list, without its input nor what it writes: what a second look at the frames this
        # run does not see is started with (recording/catchup.py, asked for by the keeper of the launch)
        write_json(os.path.join(d, launches.FMDT_ARGS), {"version": 1, "fmdt": [fm["bin"]] + opts})
        self.say("(II) starting FMDT run %d (%s)" % (self.fmdt_n, params))
        announce_run(fifo, self.fmdt_n)
        self.fmdt = subprocess.Popen(cmd, stdout=open(os.path.join(d, "tracks.txt"), "wb"),
                                     stderr=open(os.path.join(d, "stderr.log"), "wb"), stdin=subprocess.DEVNULL)
        self.fmdt_started = time.monotonic()
        self.note_detection("on", write=False)
        self.note_fmdt("running", pid=self.fmdt.pid)
        self.save(fmdt={"state": "running", "run": self.fmdt_n, "started": time.time(), "dir": d, "params": vals, "opts": live.get("opts", ""),
                        "quick_failures": self.fmdt_quick, "preset": (fm.get("preset") or {}).get("name")})

    def fmdt_period(self):
        """Seconds a run of FMDT lasts before the runner starts a new one (restart_h of the preset), 0: never.
        (plan "restart_s" of fmdt: another period, for the tests; no field of the page sets it)."""
        fm = self.plan.get("fmdt") or {}
        try:
            if fm.get("restart_s") is not None:
                return max(0.0, float(fm["restart_s"]))
            h = float((fm.get("preset") or {}).get("restart_h") or 0)
        except (TypeError, ValueError):
            return 0.0
        return max(FMDT_PERIOD_MIN_S, h * 3600) if h > 0 else 0.0

    def fmdt_end_max(self):
        """Seconds left to an FMDT to end once asked, before the runner ends it when it does nothing (plan "end_max_s"
        of fmdt: another time, for the tests)."""
        try:
            return max(12.0, float((self.plan.get("fmdt") or {}).get("end_max_s") or FMDT_END_MAX_S))
        except (TypeError, ValueError):
            return float(FMDT_END_MAX_S)

    def fmdt_ended(self, rc=None):
        rc = self.fmdt.returncode if self.fmdt is not None else rc
        took = time.monotonic() - self.fmdt_started
        asked = time.monotonic() - self.restart_asked < 15 or self.periodic_run == self.fmdt_n or self.end_run == self.fmdt_n
        if self.fmdt is None:
            self.note_detection("on", write=False)   # asked for, though it could not start
            self.note_fmdt("not started", why=str(rc)[:200])
        else:
            self.note_fmdt("killed" if self.fmdt_killed == self.fmdt_n else "ended", rc=rc)
        self.fmdt = None
        self.pack_queue.append("%s_run_%d" % (self.run.get("launch"), self.fmdt_n))
        self.say("(II) FMDT run %d ended (exit code %s, %.0f s)" % (self.fmdt_n, rc, took))
        if asked or took >= FMDT_QUICK_S:
            self.fmdt_quick = 0
            self.fmdt_next = time.monotonic() + 1.5
        else:
            self.fmdt_quick += 1
            wait = min(60, 2 ** self.fmdt_quick)
            self.fmdt_next = time.monotonic() + wait
            if self.fmdt_quick >= FMDT_GIVE_UP:
                msg = ("FMDT ended %d times in a row after less than %d s (last exit code %s): it is not started again "
                       "for this night, the recording goes on (FMDT can run on the segments afterwards)"
                       % (self.fmdt_quick, FMDT_QUICK_S, rc))
                self.say("(EE) " + msg)
                self.note_detection("given_up")
                self.save(fmdt=dict(self.run.get("fmdt") or {}, state="given_up", error=msg,
                                    error_id="fmdt-given-up-%s-%d" % (self.run.get("launch"), self.fmdt_n),
                                    quick_failures=self.fmdt_quick))
                return
            self.say("(WW) FMDT ended after %.0f s (%d quick failure(s) in a row): started again in %d s"
                     % (took, self.fmdt_quick, wait))
        self.save(fmdt=dict(self.run.get("fmdt") or {}, state="waiting", quick_failures=self.fmdt_quick))

    # --- the per-frame logs of FMDT: packed after each run ---------------------------------------------------------
    # FMDT writes one file per frame on the internal disk (fmdt/live/<run>/log_path.txt says where). Once a run has
    # ended, `tools/logz.py pack-night --run` packs them into fmdt/live/<run>/frame_logs.logz and verifies it, at a low
    # priority, then removes the frame files it has just verified (--remove-logs: a night leaves a million of them on
    # the internal disk, and night after night they would fill it). What is not packed at the end of the night is handed to a unit of its
    # own (the runner ends, the packing goes on); a run left unpacked is packed later by hand: tools/logz.py pack-night.
    def pack_cmd(self, out, runs):
        cmd = [sys.executable, "-B", LOGZ, "pack-night", out, "--jobs", "1", "--remove-logs"]
        for r in runs:
            cmd += ["--run", r]
        return cmd

    def tend_pack(self, out):
        if self.packer is not None:
            if self.packer.poll() is None:
                return
            if self.packer.returncode:
                self.say("(WW) per-frame logs of FMDT run %s not packed (exit code %s): tools/logz.py pack-night later"
                         % (self.packing, self.packer.returncode))
            self.packer = self.packing = None
        if not self.pack_queue or not os.path.isfile(LOGZ):
            return
        self.packing = self.pack_queue.pop(0)
        nice = ["nice", "-n", "15"] if shutil.which("nice") else []
        try:
            self.packer = subprocess.Popen(nice + self.pack_cmd(out, [self.packing]), stdin=subprocess.DEVNULL,
                                           stdout=self.log_f or subprocess.DEVNULL, stderr=subprocess.STDOUT, cwd=ROOT,
                                           env=dict(os.environ, **self.folders_env()))
        except OSError as e:
            self.say("(WW) per-frame logs of FMDT run %s not packed: %s" % (self.packing, e))
            self.packer = self.packing = None

    # --- the keeper of the launch ------------------------------------------------------------------------------------
    # A program of its own (tools/keeper.py), at a low priority, when the plan asks for one. Start asked for the
    # meteors only (campaign/keepmode.py): it writes the events of the launch and removes the images that hold nothing
    # to keep. The night of a trial key (campaign/keepkey.py): a witness, it writes the events and removes nothing.
    # NOTHING here may stop the night:
    # every step is inside a try, a keeper that ends is started again a few times and then left, and nobody waits
    # for it while the driver records.
    def tend_keeper(self, out):
        try:
            self._tend_keeper(out)
        except Exception as e:   # noqa: BLE001 (never in the way of the night)
            if self.keeper_off is None:
                self.keeper_off = "an error of the night runner (%s: %s)" % (type(e).__name__, e)
                self.say("(WW) keeper: %s: no keeper for this launch any more; the night records all the same" % self.keeper_off)
                try:   # (Monitor says it: a night that was to keep only its meteors is recorded in full)
                    self.save(keeper=self.keeper_state())
                except Exception:   # noqa: BLE001
                    pass

    def keeper_by_hand(self, out):
        """The command that runs the keeper of this launch by hand: with the margin, the hole and the buffer of the
        night (a keeper left to its own would keep 2 s around a meteor, whatever the night asked)."""
        import shlex
        return "python3 tools/keeper.py %s --launch %s %s" % (shlex.quote(out), (self.launch_rec or {}).get("n"),
                                                              " ".join((self.keeper_cmd or [])[8:]))

    def stop_removing(self):
        """The driver has ended, or this runner crashed: a keeper that removes is stopped at once (how the night ends
        is not known yet, and the launch is not over for it until its record is closed). The last turn, handed over
        by end_keeper, removes what is left of the buffer only when the night reached its end. Never raises."""
        try:
            k = self.keeper
            if k is None or self.keeper_mode != launches.METEORS:
                return
            self.keeper_mode = "witness"
            if k.poll() is None:
                k.terminate()
                try:
                    k.wait(5)
                except subprocess.TimeoutExpired:
                    k.kill()
                self.say("(II) keeper: the keeper that removes is stopped with the driver")
            self.save(keeper=self.keeper_state())
        except Exception as e:   # noqa: BLE001
            self.say("(WW) keeper: %s: %s" % (type(e).__name__, e))

    def _tend_keeper(self, out):
        from meteorlink.campaign import keepkey, keepmode
        if self.keeper is not None:
            rc = self.keeper.poll()
            if rc is None:
                return
            self.keeper = None
            if rc == 4 and self.keeper_busy < 60:   # another keeper works in this folder (the last turn of the launch before):
                self.keeper_busy += 1               # not a failure; asked again every minute, for an hour
                self.keeper_tries -= 1
                self.keeper_next = time.monotonic() + 60
                if self.keeper_busy == 1:
                    self.say("(II) keeper: another keeper works in this folder (the last turn of a launch before): asked again every minute")
                self.save(keeper=self.keeper_state())
                return
            if rc in (0, 3):   # 0: its launch is over; 3: nothing is written here (read only, not the folder of a camera)
                self.keeper_off = "it ended (exit code %d)" % rc
                self.keeper_next = None
                if rc:
                    self.say("(WW) keeper: it refuses this folder (exit code 3): no keeper for this launch")
            elif self.keeper_tries > len(KEEPER_RETRY_S):
                self.keeper_off, self.keeper_next = "it ended %d times (last exit code %s)" % (self.keeper_tries, rc), None
                self.say("(WW) keeper: %s: not started again; the night records all the same%s. By hand, later: %s"
                         % (self.keeper_off, ", IN FULL: nothing is removed any more and the disk fills at the rate of the camera"
                            if keepmode.by_start(self.plan) else "", self.keeper_by_hand(out)))
            else:
                wait = KEEPER_RETRY_S[self.keeper_tries - 1]
                self.keeper_next = time.monotonic() + wait
                self.say("(WW) keeper: it ended (exit code %s): started again in %d s; the night records all the same" % (rc, wait))
            self.save(keeper=self.keeper_state())
        keep = self.plan.get("keep") or {}
        if keep.get("mode") not in KEEP_MODES and keep.get("why") and self.keeper_next is not None:   # a key that was refused: said once
            self.keeper_next = None
            self.say("(WW) keeper: %s" % keep["why"])
        if self.launch_rec is None and self.driver is not None and keepmode.by_start(self.plan) and not self.keeper_off:
            self.keeper_off = "the record of this launch could not be written"   # (said, and Monitor says it)
            self.say("(WW) keeper: %s: no keeper for this launch, NOTHING IS REMOVED, it is recorded in full" % self.keeper_off)
            self.save(keeper=self.keeper_state())
        if (self.keeper_next is None or self.keeper_off or keep.get("mode") not in KEEP_MODES or self.launch_rec is None
                or time.monotonic() < self.keeper_next or self.driver is None or self.driver.poll() is not None):
            return
        self.keeper_next = None
        # Start asked for the meteors only: the conditions of the mode are asked again here (a plan is a file).
        # A trial key: read again (gone, or naming another place: no keeper). No disk is asked anything here, where a
        # disk that hangs would hang the night: the keeper itself refuses a folder that is read only (exit code 3)
        asked = keepmode.by_start(self.plan)
        now, why = (asked, None) if asked else keepkey.names(self.plan)
        if now is None or not os.path.isfile(KEEPER):
            self.keeper_off = why or ("the trial key does not name this night any more" if os.path.isfile(KEEPER) else "tools/keeper.py is not there")
            self.say("(WW) keeper: %s: no keeper for this launch" % self.keeper_off)
            self.save(keeper=self.keeper_state())
            return
        nice = ["nice", "-n", "15"] if shutil.which("nice") else []
        self.keeper_cmd = [sys.executable, "-B", KEEPER, out, "--launch", str(self.launch_rec["n"]), "--boot", str(self.launch_rec.get("boot_id") or ""),
                           "--margin", "%g" % now["margin_s"], "--hole", "%g" % now["hole_s"], "--buffer", "%g" % now["buffer_s"],
                           "--catchup"]   # (a long hole FMDT did not look at is given to a second look of FMDT)
        # it removes only when Start asked for it, the conditions of the mode hold, and the record of this launch
        # says so too; else it is a witness. (never --drain here: what is left of the buffer when the launch ends is
        # for the last turn, end_keeper)
        removes = self.keep_removes()
        self.keeper_mode = launches.METEORS if removes else "witness"
        self.keeper_last = None
        # (not in keeper_cmd: the last turn handed over at the end of the launch says its own mode)
        mode = ["--mode", launches.METEORS, "--with-parent", str(os.getpid())] if removes else []   # (this runner gone: it removes nothing more)
        self.keeper_tries += 1
        self.keeper = subprocess.Popen(nice + self.keeper_cmd + mode, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=self.log_f or subprocess.DEVNULL,
                                       cwd=ROOT, env=dict(os.environ, **self.folders_env()))
        self.say("(II) keeper started (%s), pid %d" % (
            "METEORS ONLY: it writes the events of this launch and REMOVES the images of the segments that hold nothing more to keep"
            if removes else "witness mode: it writes the events of this launch and removes nothing", self.keeper.pid))
        self.save(keeper=self.keeper_state())

    def keep_removes(self):
        """Whether the keeper of this launch may remove: Start asked for the meteors only, the conditions of the
        mode hold for this plan, and the record of this launch says "meteors". When Start asked and it may not, why
        is said once: the night is then recorded in full."""
        from meteorlink.campaign import keepmode
        if not keepmode.by_start(self.plan):
            return False
        why = keepmode.of_plan(self.plan)
        if not why and (self.launch_rec or {}).get("mode") != launches.METEORS:
            why = "the record of this launch does not say it"
        if why and why != self.keep_why:
            self.keep_why = why
            self.say("(WW) keeper: %s: NOTHING IS REMOVED during this launch, it is recorded in full" % why)
        return not why

    def empty_left(self, out):
        """Once the camera records: what earlier nights of THIS camera left of their buffer (nights that kept the meteors
        only and did not reach their end) is removed, whatever the mode of this night: never more than one buffer is
        kept for a camera. A launch that keeps the meteors only is noted there too, at once: a machine that loses its
        power writes nothing at the end, and the next start of the camera must know this night. Never in the way of
        the night."""
        import threading
        p = self.plan
        key = "%s:%s" % ((p.get("driver") or {}).get("name"), public_id(p.get("camera")))
        mine = (self.launch_rec or {}).get("mode") == launches.METEORS

        def work():   # (it asks the disks of those nights, which may hang: never in the loop that watches the driver)
            try:
                from meteorlink.campaign import keepleft
                if mine:   # (nothing asked of the other nights: Monitor forgets those that have nothing left)
                    keepleft.note(out, self.state_dir, prune=False)
                done = []
                for i in range(LEFT_TRIES):   # a keeper still at work there, a disk that cannot tell now: asked again
                    more, again = keepleft.empty_for(key, out, self.state_dir, self.left_said.append, last=i == LEFT_TRIES - 1, skip=tuple(done))
                    done += more
                    if not again:
                        return
                    time.sleep(LEFT_AGAIN_S)
            except Exception as e:   # noqa: BLE001
                self.left_said.append("(WW) keeper: the buffers left by earlier nights were not looked at (%s)" % e)
        threading.Thread(target=work, name="empty-left", daemon=True).start()

    def keeper_state(self):
        k = self.keeper
        return {"mode": self.keeper_mode, "pid": k.pid if k is not None and k.poll() is None else None, "starts": self.keeper_tries,
                "off": self.keeper_off, "last": self.keeper_last, "n": (self.launch_rec or {}).get("n")}   # n: the launch it follows

    def end_keeper(self, out, quick, drain=False):
        """_end_keeper(), then the night that kept its buffer is noted for Monitor, which offers to remove it once
        this night is no more the one shown (after the last turn is handed over: the note may ask a disk)."""
        self.buffer_kept = None
        self._end_keeper(out, quick, drain)
        if self.buffer_kept:
            try:   # (never in the way of the end of the night)
                from meteorlink.campaign import keepleft
                keepleft.note(self.buffer_kept, self.state_dir, prune=False)
            except Exception:   # noqa: BLE001
                pass

    def _end_keeper(self, out, quick, drain=False):
        """At the end of the launch. The runner never waits for the keeper (the status of the night, and a night that
        is tried again, do not wait): the keeper of the launch is stopped (what it wrote is whole), and its last turn,
        which writes the events the end of the launch settled, is handed to a process that outlives this one (a
        transient systemd unit when this runs in one, else a session of its own), as the packing of the logs is. It
        ends by itself. quick: the machine shuts down, nothing is handed over. drain: the night reached its end:
        when its keeper may remove (keep_removes), the last turn also removes what is left of the buffer, and
        finishes in the same way the launches of this night left unfinished. Any other end (a stop by hand, a driver
        that failed, a shutdown): the last turn is a witness, the buffer stays."""
        try:
            k, self.keeper, self.keeper_next, self.keeper_mode = self.keeper, None, None, "witness"
            if k is not None and k.poll() is None:
                k.terminate()
                try:
                    k.wait(5)
                except subprocess.TimeoutExpired:
                    k.kill()
                    try:   # (it holds its lock until it is gone: the last turn handed over waits for it too)
                        k.wait(5)
                    except subprocess.TimeoutExpired:
                        pass
            cmd = self.keeper_cmd and self.keeper_cmd + ["--give-up", str(KEEPER_LAST_S)]   # (never there for ever, with the lock)
            if cmd is None or (self.keeper_off and k is None):   # never started, or given up: nothing to finish
                return
            by_hand = self.keeper_by_hand(out)
            self.keeper_last = None if quick else "keeps"
            if self.keep_removes():
                if drain and not quick:
                    self.keeper_last = "removes"
                    cmd += ["--mode", launches.METEORS, "--drain"]
                    self.say("(II) keeper: the night reached its end: its last turn also removes what is left of the buffer")
                else:
                    self.say("(WW) keeper: the night did not reach its end: what is left of the buffer is kept. To remove it: "
                             "Monitor, or by hand: %s --mode %s --drain" % (by_hand, launches.METEORS))
                    self.buffer_kept = out
            self.keeper_off = "the launch is over"
            self.save(keeper=self.keeper_state())
            if quick:
                self.say("(WW) keeper: stopped with the machine, its last events are not written. By hand: " + by_hand)
                return
            who, why = self.outlive(out, "keep", cmd, 15)
            if who:
                self.say("(II) keeper: its last turn is done by %s" % who)
            else:
                self.say("(WW) keeper: its last events are not written (systemd-run: %s). By hand: %s" % (why, by_hand))
        except Exception as e:   # noqa: BLE001 (never in the way of the end of the night)
            self.say("(WW) keeper: its last events may not be written (%s). By hand: %s" % (e, self.keeper_by_hand(out)))

    def outlive(self, out, kind, cmd, nice):
        """Runs cmd in a process that outlives this one, at a low priority, what it says going to night_runner.log: a
        transient systemd unit "meteorlink-<kind>-..." when this runs in one, else a session of its own. (what it is,
        None), or (None, why it could not be started); it may raise."""
        log = os.path.join(out, "acquisition", "night_runner.log")
        if os.environ.get("INVOCATION_ID") and shutil.which("systemd-run"):   # this runner is a systemd unit
            unit = "meteorlink-%s-%s%s" % (kind, self.rid + "-" if self.rid else "", self.run.get("launch") or utc_tag())
            more = [x for kk, v in self.unit_env().items() for x in ("-E", "%s=%s" % (kk, v))]
            busy = cores.claims(self.state_dir)   # another camera still records on a core of its own
            stay = ["-p", "CPUAffinity=" + " ".join(map(str, sorted(cores.others(self.state_dir))))] if busy else []
            r = subprocess.run(["systemd-run", "--user", "--collect", "--quiet", "--unit", unit, *stay, "-p", "Nice=%d" % nice,
                                "-p", "IOSchedulingClass=idle", "-E", "MLKEEP_LOG=" + log, *more, "--",
                                "/bin/sh", "-c", 'exec "$@" >> "$MLKEEP_LOG" 2>&1', "sh"] + cmd,
                               capture_output=True, text=True, timeout=10)   # (the status of the night waits for it)
            return ("the unit %s" % unit, None) if r.returncode == 0 else (None, r.stderr.strip()[-200:] or r.returncode)
        with open(log, "ab") as lf:
            subprocess.Popen((["nice", "-n", str(nice)] if shutil.which("nice") else []) + cmd, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=lf, cwd=ROOT, start_new_session=True,
                             env=dict(os.environ, **self.folders_env()))
        return "a process of its own", None

    # --- the encoder ------------------------------------------------------------------------------------------------------
    # A program of its own (tools/encoder.py), when the record of the launch asks for videos: it replaces by a checked video
    # the raw file of each event the keeper wrote, at the lowest priority, or, for a full recording, of each segment the
    # driver closed, at a low one (nice 10: it has the rate of the camera to hold, and takes what the others leave). As the keeper: nothing here may stop the
    # night, and nobody waits for it. What it does not get to stays raw, whole.
    def tend_encoder(self, out):
        try:
            self._tend_encoder(out)
        except Exception as e:   # noqa: BLE001 (never in the way of the night)
            if self.encoder_off is None:
                self.encoder_off = "an error of the night runner (%s: %s)" % (type(e).__name__, e)
                self.say("(WW) encoder: %s: what this launch records stays raw" % self.encoder_off)
        try:   # Monitor reads it in run.json: written when it changed
            now = self.encoder_state()
            if now != self.run.get("encoder"):
                self.save(encoder=now)
        except Exception as e:   # noqa: BLE001
            print("the state of the encoder was not written: %s" % e, flush=True)

    def encoder_state(self):
        """What run.json says of the encoder, None when this night asked for no codec."""
        rec, k = self.launch_rec or {}, self.encoder
        if not (self.plan.get("codec") or self.plan.get("codec_why")):
            return None
        why = self.encoder_why or (None if self.launch_rec else "the record of this launch could not be written")
        return {"pid": k.pid if k is not None and k.poll() is None else None, "t": self.encoder_t, "starts": self.encoder_tries, "off": self.encoder_off,
                "why": why, "n": rec.get("n"), "mode": rec.get("mode"), "codec": rec.get("codec"), "wait": self.encoder_wait}

    def _tend_encoder(self, out):
        if self.encoder is not None:
            rc = self.encoder.poll()
            if rc is None:
                return
            self.encoder = None
            self.encoder_wait = {3: "nothing may be written in this folder", 4: "another encoder works in this folder"}.get(rc)
            # 4: the one of the launch before still works in this folder: it goes, or takes these files too. 3: nothing is written
            # there, or the folders that are read only could not be told just now
            if rc in (3, 4) and self.encoder_busy < 60:
                self.encoder_busy += 1
                self.encoder_tries -= 1
                self.encoder_next = time.monotonic() + 60
                if self.encoder_busy == 1:
                    self.say("(II) encoder: %s: asked again every minute" % self.encoder_wait)
            elif rc in (0, 3) or self.encoder_tries > len(KEEPER_RETRY_S):
                self.encoder_wait = None
                self.encoder_off = "it ended (exit code %d)" % rc
                self.say("(WW) encoder: %s: not started again; what is not encoded stays raw" % self.encoder_off)
            else:
                wait = KEEPER_RETRY_S[self.encoder_tries - 1]
                self.encoder_next = time.monotonic() + wait
                self.say("(WW) encoder: it ended (exit code %s): started again in %d s" % (rc, wait))
        if (self.encoder_next is None or self.encoder_off or not (self.launch_rec or {}).get("codec")
                or time.monotonic() < self.encoder_next or self.driver is None or self.driver.poll() is not None):
            return
        self.encoder_next = None
        self.encoder_cmd = [sys.executable, "-B", ENCODER, out, "--launch", str(self.launch_rec["n"]), "--boot", str(self.launch_rec.get("boot_id") or "")]
        self.encoder_tries += 1
        full, night = self.launch_rec["mode"] == launches.FULL, []
        low = ["nice", "-n", "10" if full else "19"] if shutil.which("nice") else []
        if full:
            self.encoder_cmd += ["--threads", "2"]   # (more brings nothing next to the detection: measured)
            # (measured on a Raspberry Pi 5: a video checked with two threads at the usual priority slowed the camera down)
            night = ["--check-threads", "1"]   # (while it records only: what is left after the night is checked faster)
        elif shutil.which("ionice"):
            low += ["ionice", "-c", "3"]
        self.encoder = subprocess.Popen(low + self.encoder_cmd + night + ["--with-parent", str(os.getpid())], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                        stderr=self.log_f or subprocess.DEVNULL, cwd=ROOT, env=dict(os.environ, **self.folders_env()))
        self.encoder_t = time.time()
        from meteorlink.recording import encode
        want = self.launch_rec["codec"]
        self.say("(II) encoder started (%s%s): the raw file of each %s is REPLACED by a checked video, pid %d"
                 % (encode.title(want["quality"]), ", " + want["speed"] if want["speed"] in encode.SPEEDS else "", "segment" if full else "event", self.encoder.pid))

    def end_encoder(self, out, quick):
        """At the end of the launch, after the last turn of the keeper was handed over: the encoder is stopped (the file it
        was at stays raw, whole), and what is left, with the last events of the keeper or the last segment, is handed to a process that
        outlives this one and ends by itself. quick: the machine shuts down, nothing is handed over."""
        try:
            e, self.encoder, self.encoder_next = self.encoder, None, None
            if e is not None and e.poll() is None:
                e.terminate()
                try:
                    e.wait(5)
                except subprocess.TimeoutExpired:
                    e.kill()
                    try:
                        e.wait(5)
                    except subprocess.TimeoutExpired:
                        pass
            if self.encoder_cmd is None:   # (one that was given up is tried once more, on its own)
                return
            self.encoder_off = "the launch is over"
            self.save(encoder=self.encoder_state())
            if quick:
                self.say("(II) encoder: stopped with the machine: what is not encoded stays raw until the next launch in this folder")
                return
            who, why = self.outlive(out, "encode", self.encoder_cmd, 19)
            self.say("(II) encoder: what is left is done by %s" % who if who else
                     "(WW) encoder: what is not encoded stays raw (systemd-run: %s)" % why)
        except Exception as e:   # noqa: BLE001 (never in the way of the end of the night)
            self.say("(WW) encoder: what is not encoded stays raw (%s)" % e)

    def hand_over_packing(self, out):
        """At the end of the night: the packing running and the runs not packed yet, in a process that outlives this
        one (a transient systemd unit when this runs in one, else a session of its own)."""
        if self.packer is not None and self.packer.poll() is None:
            self.packer.terminate()   # SIGTERM: it removes its .part; its run is packed again below
            try:
                self.packer.wait(10)
            except subprocess.TimeoutExpired:
                self.packer.kill()
            self.pack_queue.insert(0, self.packing)
        self.packer = self.packing = None
        runs = [r for r in dict.fromkeys(self.pack_queue) if r]
        self.pack_queue = []
        if not runs or not os.path.isfile(LOGZ):
            return
        log = os.path.join(out, "acquisition", "night_runner.log")
        cmd = self.pack_cmd(out, runs)
        if os.environ.get("INVOCATION_ID") and shutil.which("systemd-run"):   # this runner is a systemd unit
            unit = "meteorlink-pack-%s%s" % (self.rid + "-" if self.rid else "", self.run.get("launch") or utc_tag())
            busy = cores.claims(self.state_dir)   # another camera still records on a core of its own
            stay = ["-p", "CPUAffinity=" + " ".join(map(str, sorted(cores.others(self.state_dir))))] if busy else []
            more = [x for k, v in self.unit_env().items() for x in ("-E", "%s=%s" % (k, v))]
            r = subprocess.run(["systemd-run", "--user", "--collect", "--quiet", "--unit", unit, *stay, "-p", "Nice=15",
                                "-p", "IOSchedulingClass=idle", "-E", "MLPACK_LOG=" + log, *more, "--",
                                "/bin/sh", "-c", 'exec "$@" >> "$MLPACK_LOG" 2>&1', "sh"] + cmd,
                               capture_output=True, text=True, timeout=30)
            if r.returncode == 0:
                self.say("(II) per-frame logs of FMDT: %d run(s) packed by the unit %s" % (len(runs), unit))
                self.packing_said(out, lambda: subprocess.run(
                    ["systemctl", "--user", "is-active", "--quiet", unit], capture_output=True, timeout=10).returncode == 0)
            else:   # a process started here would be killed with this unit when the runner ends: left to the hand
                self.say("(WW) per-frame logs of FMDT of %d run(s) not packed (systemd-run: %s): python3 tools/logz.py "
                         "pack-night '%s'" % (len(runs), r.stderr.strip()[-200:] or r.returncode, out))
            return
        try:
            with open(log, "ab") as lf:
                own = subprocess.Popen((["nice", "-n", "15"] if shutil.which("nice") else []) + cmd, stdin=subprocess.DEVNULL,
                                       stdout=lf, stderr=subprocess.STDOUT, cwd=ROOT, start_new_session=True,
                                       env=dict(os.environ, **self.folders_env()))
            self.say("(II) per-frame logs of FMDT: %d run(s) packed by a process of its own" % len(runs))
            self.packing_said(out, lambda: own.poll() is None)
        except OSError as e:
            self.say("(WW) per-frame logs of FMDT not packed (%s): tools/logz.py pack-night %s" % (e, out))

    def packing_said(self, out, alive):
        """Waits, PACK_SAID_S at most, for the packing handed over to say that it writes in the night (writers.py),
        or to have ended (alive() says no). This runner ends right after: until one of the two is seen writing, the
        folder of the night could be marked read only under the packing."""
        try:
            from meteorlink.recording import writers
            t = time.monotonic()
            while time.monotonic() - t < PACK_SAID_S and not writers.writers_in(out) and alive():
                time.sleep(0.2)
        except (OSError, subprocess.SubprocessError):
            pass

    # --- the night ---------------------------------------------------------------------------------------------------
    def main(self):
        how = self.decide()
        if not how:
            return 0
        p = self.plan
        out = p["out"]
        launch, self.born = utc_tag(), (time.time(), time.monotonic())
        while how == "resume" and launch in (self.run.get("launches") or []):   # a crash in its first second: names stay unique
            time.sleep(0.2)
            launch, self.born = utc_tag(), (time.time(), time.monotonic())
        resumed = self.run.get("resumes", 0) + (1 if how == "resume" else 0)
        prev_launch, prev_boot = self.run.get("launch"), self.run.get("boot_id")
        prev_run = dict(self.run)
        if how == "fresh":   # (clock_note_at: noted at once, for a night cut before it takes its clock: clock_good)
            self.run = {"plan_id": p["plan_id"], "started": iso(time.time()), "launches": [], "events": [], "clock_note_at": self.note_at()}
        floor = when(self.run.get("clock_floor"))   # (of a resume: decide(), keep_floor())
        self.run.update(launch=launch, boot_id=boot_id(), resumes=resumed, out=out)
        self.run.pop("waiting", None)   # of a launch that ended while it waited
        self.run.pop("clock_wrong", None)
        self.run.pop("disk_full_at", None)
        self.run["launches"] = self.run.get("launches", []) + [launch]
        self.run.pop("fmdt", None)
        self.run.pop("keeper", None)   # (of the launch before: this one has no keeper yet)
        self.run.pop("encoder", None)   # (as the keeper: the one of before is gone)
        self.save(status="starting", runner_ends=True)   # the end is applied here, not by the driver: it may be moved
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, self._on_term)
        signal.signal(signal.SIGUSR1, self._on_usr1)
        signal.signal(signal.SIGUSR2, self._on_usr2)
        signal.signal(signal.SIGHUP, signal.SIG_IGN)
        if how == "resume":   # a clock set by hand that was lost: said before any wait (the clock is not set while this lives)
            why = self.lost_by_hand()
            if why:   # (named by the plan too: a machine without a clock battery starts again from the same old date)
                self.say("(EE) " + why)
                self.save(status="failed", ended=iso(time.time()), error=why, error_id="resume-%s-%s" % (p["plan_id"], launch), waiting=None)
                return 0
        if how == "resume":   # after a restart of the machine the disk may not be mounted yet
            why = self.wait_for("the disk of the night", self.disk_ready, DISK_WAIT_S, launch)
            launch = self.name_again()
            if why and self.term:   # stopped while waiting: from Campaign (finished), or a shutdown (interrupted)
                asked = (read_json(self.f["stop"], {}) or {}).get("plan_id") == p["plan_id"]
                self.say("(II) %s" % why)
                self.save(status="finished" if asked else "interrupted", waiting=None,
                          **({"ended": iso(time.time()), "outcome": "stopped from Campaign", "ended_by": "stop"} if asked else {}))
                return 0
            if why:
                self.say("(EE) " + why)
                self.save(status="failed", ended=iso(time.time()), error="the night could not resume: " + why,
                          error_id="resume-%s" % launch, waiting=None)
                return 0
        why = self.check(how == "resume")
        if why:
            self.say("(EE) " + why)
            if how == "resume" and prev_boot == boot_id():
                # what the launch before left running (a crash of its runner) still writes in the night, which is not
                # resumed: stopped here, as a resume does. Its folder may have been marked read only since.
                reap(prev_run, p, self.say)
                drop_fifo(prev_run)
            self.save(status="refused" if how == "fresh" else "failed", ended=iso(time.time()), error=why,
                      error_id="refused-%s" % launch)
            return 0
        try:
            if p.get("layout") == layout.NIGHT_LAYOUT:   # <night>/<camera>: the night is a night of layout 3
                layout.write_manifest(os.path.dirname(out), p.get("campaign"))
            P = layout.Paths(out, layout.LAYOUT)
            for d in (P.recording, P.acquisition, P.config, P.time, P.runs, P.clips):
                os.makedirs(d, exist_ok=True)
            os.makedirs(p["fmdt"].get("logs_dir") or os.path.join(out, "fmdt", "logs"), exist_ok=True)
        except OSError as e:
            self.save(status="refused" if how == "fresh" else "failed", ended=iso(time.time()),
                      error="cannot create the folders of the night in %s: %s" % (out, e), error_id="refused-%s" % launch)
            return 0
        self.log_f = open(os.path.join(P.acquisition, "night_runner.log"), "a")
        self.run["console_log"] = self.log_f.name
        # Runs of the launches before, not packed yet: a crash or a restart of the machine (a resume), or a night ended
        # by a shutdown and started again in its folder (a new start). Packed during this night, one at a time. A run
        # whose .part is there is left: the process that got the runs of the night before is at it, or was killed.
        try:
            for r in sorted(os.listdir(P.runs)):
                z = os.path.join(P.runs, r, "frame_logs.logz")
                if not os.path.isfile(os.path.join(P.runs, r, "log_path.txt")):
                    continue
                if os.path.exists(z):   # packed; its frame logs are still there when their removal was cut short
                    try:
                        with open(os.path.join(P.runs, r, "log_path.txt")) as f:
                            if os.path.isdir(f.read().strip()):
                                self.pack_queue.append(r)
                    except OSError:
                        pass
                    continue
                if os.path.exists(z + ".part"):
                    self.say("(II) per-frame logs of FMDT run %s: a packing is at work, or was killed (%s is there): left as they are"
                             % (r, os.path.basename(z) + ".part"))
                else:
                    self.pack_queue.append(r)
        except OSError:
            pass
        if how == "resume" and prev_boot == boot_id():
            reap(prev_run, p, self.say)
        if how == "resume":
            drop_fifo(prev_run)
            msg = "night resumed (launch %s, the previous one %s): %s" % (
                launch, prev_launch, "the night runner had ended (crash)" if prev_boot == boot_id() else "the machine restarted")
            self.say("(WW) " + msg)
            self.run.setdefault("events", []).append({"t": iso(time.time()), "msg": msg})
        else:
            self.say("(II) night %s: %s" % (launch, out))
        if p["fmdt"].get("enabled") and p["fmdt"].get("preset"):
            write_json(os.path.join(P.config, "fmdt_preset.json"), p["fmdt"]["preset"])   # the preset of the night
        self.write_camera(out, launch)
        if p.get("schedule"):   # a night of a schedule: its evening, the twilight, and the position it was computed from
            write_json(os.path.join(P.config, "schedule.json"), dict(p["schedule"], site=p.get("site")))
        with open(self.f["settings"], "w") as fo:
            fo.write(toml_text(p.get("settings") or {}, "settings of the camera, written by the night runner of MeteorLink"))
        if how == "resume" and p.get("camera"):   # after a restart of the machine the camera may not be seen yet
            why = self.wait_for("the camera", self.camera_ready, CAMERA_WAIT_S, launch)
            launch = self.name_again()
            if why:
                if self.term:
                    return self.finish(out, launch, None)
                self.say("(EE) " + why)
                self.save(status="failed", ended=iso(time.time()), error="the night could not resume: " + why,
                          error_id="resume-%s" % launch, waiting=None)
                return 0
        why = self.clock(out, launch, how == "resume", floor)
        if how == "resume":
            launch = self.name_again()   # (clock() named it again, or does it here: no chrony to wait for)
        if why:
            self.say("(EE) " + why)
            self.save(status="refused" if how == "fresh" else "failed", ended=iso(time.time()), error=why,
                      error_id="refused-%s" % launch if how == "fresh" else "resume-%s-%s" % (p["plan_id"], launch), waiting=None)
            return 0
        if self.term:
            return self.finish(out, launch, None)
        end = self.end()
        if how == "resume" and (self.end_passed or (end is not None and time.time() >= end)):   # (decide() looked at it
            msg = "its end came while it waited to resume"                                      # before the waits)
            self.say("(II) night over: " + msg)
            self.run.setdefault("events", []).append({"t": iso(time.time()), "msg": "night over: " + msg})
            try:   # the runs of FMDT of the launches before, not packed yet
                self.hand_over_packing(out)
            except Exception as e:   # noqa: BLE001 (never in the way of the status of the night)
                self.say("(WW) per-frame logs of FMDT not handed over (%s): python3 tools/logz.py pack-night '%s'" % (e, out))
            self.save(status="finished", ended=iso(time.time()), outcome=msg, ended_by="time", waiting=None)
            return 0
        fifo = None
        if p["fmdt"].get("enabled"):
            fifo = os.path.join(runtime_dir(self.f["dir"]), "meteorlink_fmdt_%s%s.fifo" % (self.rid + "_" if self.rid else "", launch))
            try:
                for f in (fifo, fifo + ".run"):
                    if os.path.exists(f):
                        os.remove(f)
                os.mkfifo(fifo)
            except OSError as e:
                self.save(status="refused" if how == "fresh" else "failed", ended=iso(time.time()),
                          error="cannot create the FIFO of FMDT %s: %s" % (fifo, e), error_id="refused-%s" % launch)
                return 0
        else:
            self.say("(WW) no detection during this night: %s" % (p["fmdt"].get("why_off") or "FMDT off"))
        self.take_core()
        self.tend_cores()
        self.start_gps(out, launch)
        self.usr1 = False   # asked while the runner waited: FMDT starts with the values of now anyway
        self.start_driver(out, fifo, launch)
        if not fifo:
            self.note_detection("off", p["fmdt"].get("why_off") or "FMDT off")
        end = self.end()
        self.save(fifo=fifo, end=iso(end),   # "starting" until the driver has lived DRIVER_UP_S
                  fmdt={"state": "waiting" if fifo else "off", "why_off": p["fmdt"].get("why_off")})
        last_save = 0.0
        stop_sent = None
        up = False
        while self.driver.poll() is None:
            now = time.monotonic()
            if stop_sent is None and self.end() != end:
                end = self.end()
                self.say("(II) end of the night set from Campaign: %s" % (iso(end) or "none, until it is stopped"))
                self.save(end=iso(end))
            if not up and stop_sent is None and now - self.driver_t0 >= DRIVER_UP_S:
                up = self.up = True
                self.save(status="running")
                self.empty_left(out)
            while self.left_said:   # (what the thread of empty_left has to say: said from here)
                self.say(self.left_said.pop(0))
            if self.term and stop_sent is None and now - self.driver_t0 >= 1.0:
                stop_sent = now
                self.stopping = True
                self.driver.send_signal(signal.SIGTERM)
                self.save(status="stopping")
            if stop_sent is None and end is not None and time.time() >= end and now - self.driver_t0 >= 1.0:
                self.ended = True
                self.say("(II) end of the night: the camera driver is stopped")
                stop_sent = now
                self.stopping = True
                self.driver.send_signal(signal.SIGTERM)
                self.save(status="stopping")
            if stop_sent is None and self.disk_full(out, now):
                self.full = True
                self.say("(EE) the disk of the night is full, and stayed so: the night is stopped, as chosen in Start")
                stop_sent = now
                self.stopping = True
                self.driver.send_signal(signal.SIGTERM)
                self.save(status="stopping")
            if stop_sent is not None and (self.force or now - stop_sent >= STOP_KILL_S):
                self.say("(EE) the camera driver %s: killed" % ("did not stop %d s after SIGTERM" % STOP_KILL_S
                                                               if not self.force else "is stopped by force (asked again)"))
                self.kill_driver()
                try:
                    self.driver.wait(10)
                except subprocess.TimeoutExpired:   # stuck in the kernel (USB): its status is written anyway
                    self.say("(EE) the camera driver does not end even killed (stuck in the kernel?)")
                break
            if self.usr1 and now - self.driver_t0 >= SIGNAL_AFTER_S:
                self.usr1 = False
                self.restart_asked = now
                self.end_run, self.end_t, self.end_cpu, self.end_sent = self.fmdt_n if self.fmdt is not None else 0, now, None, False
                self.end_again, self.end_next = 0, now + FMDT_END_AGAIN_S
                self.driver.send_signal(signal.SIGUSR1)   # the driver closes the FIFO: FMDT ends cleanly
                self.fmdt_next = now + 1.5
                self.say("(II) FMDT restart asked (new values, pause or start)")
            period = self.fmdt_period()
            if (period and self.fmdt is not None and stop_sent is None and self.periodic_run != self.fmdt_n
                    and now - self.fmdt_started >= period and now - self.driver_t0 >= SIGNAL_AFTER_S
                    and (end is None or end - time.time() > FMDT_PERIOD_LEFT_S)):
                self.periodic_t = now
                self.end_run, self.end_t, self.end_cpu, self.end_sent = self.fmdt_n, now, None, False
                self.end_again, self.end_next = 0, now + FMDT_END_AGAIN_S
                self.periodic_run = self.fmdt_n   # FMDT keeps every track of its run and goes through them at each
                self.driver.send_signal(signal.SIGUSR1)   # frame: a new run starts light (a few frames go unseen)
                self.fmdt_next = now + 1.5
                self.say("(II) FMDT run %d restarted after %.1f h (the periodic restart of its preset)"
                         % (self.fmdt_n, (now - self.fmdt_started) / 3600))
            if (self.fmdt is not None and self.periodic_run == self.fmdt_n and stop_sent is None
                    and now - self.periodic_t >= FMDT_PERIOD_DEAF_S):
                self.say("(WW) FMDT run %d did not end %d s after its periodic restart was asked: asked again after "
                         "another period if it goes on" % (self.fmdt_n, FMDT_PERIOD_DEAF_S))
                self.periodic_run, self.fmdt_started = 0, now
            if self.fmdt is not None and self.end_run == self.fmdt_n and stop_sent is None:
                # A driver that waits for the next run (camera-drivers.md, "The run announced") gives nothing more to an
                # FMDT that does not end: no detection until it is gone. Still there after ten minutes, and idle (no
                # processor time in ten seconds: it reads nothing), it is ended here. One that works is left alone: a
                # driver that does not wait gave it the stream again, as before
                late, end_max = now - self.end_t, self.fmdt_end_max()
                # A driver closes the FIFO on SIGUSR1 only when FMDT reads it: asked before they were connected (a run
                # that just started, a camera that gives no frame for a while), it did nothing, and FMDT would go on
                # with the old values, or in spite of the stop. So it is asked again as long as the same run is there.
                # Nothing for a driver that waits for the next run, its FIFO closed. One that does not (camera-drivers.md)
                # may have opened it again for an FMDT slow to end: closed again, one more session it counts
                if now >= self.end_next and not self.end_sent and self.driver.poll() is None:
                    self.end_again += 1
                    self.end_next = now + (FMDT_END_AGAIN_S if self.end_again < FMDT_END_AGAIN_N else FMDT_END_AGAIN_SLOW_S)
                    self.driver.send_signal(signal.SIGUSR1)
                if late >= end_max - 10 and self.end_cpu is None and not self.end_sent:
                    self.end_cpu = cpu_ticks(self.fmdt.pid)
                    if self.end_cpu is None:
                        self.end_run = 0   # (no /proc: nothing says whether it works)
                elif late >= end_max and not self.end_sent:
                    ticks = cpu_ticks(self.fmdt.pid)
                    if ticks is not None and ticks - self.end_cpu <= 2:
                        self.end_sent = True
                        self.say("(EE) FMDT run %d is still there %d s after its end was asked, and does nothing: ended by the "
                                 "night runner (the tracks of this run it had not written are lost)" % (self.fmdt_n, end_max))
                        self.fmdt_killed = self.fmdt_n
                        self.fmdt.terminate()
                    else:
                        self.say("(WW) FMDT run %d still works %d s after its end was asked: left running, with the values "
                                 "it started with" % (self.fmdt_n, end_max))
                        self.end_run = 0
                elif late >= end_max + 20 and self.end_sent:
                    self.fmdt.kill()
                    self.end_run = 0
            if self.usr2:
                self.usr2 = False
                if (self.run.get("fmdt") or {}).get("state") == "given_up":
                    self.fmdt_quick, self.fmdt_next = 0, now
                    self.say("(II) FMDT tried again (asked from Campaign)")
                    self.note_detection("on")
                    self.save(fmdt=dict(self.run["fmdt"], state="waiting", error=None, quick_failures=0))
            if fifo:
                self.tend_fmdt(out, launch, fifo, now)
                self.tend_pack(out)
            self.tend_keeper(out)
            self.tend_encoder(out)
            self.tend_time_log(out, launch)
            self.tend_cores(now)
            if now - last_save >= 5:
                last_save = now
                self.save()
            time.sleep(TICK_S)
        self.stopped_by_us = stop_sent is not None   # the driver ended because it was asked to (not by itself)
        return self.finish(out, launch, fifo)

    def kill_driver(self):
        try:
            os.killpg(self.driver.pid, signal.SIGKILL)   # the driver and what it started (basler_acquire)
        except OSError:
            try:
                self.driver.kill()
            except OSError:
                pass

    def tend_fmdt(self, out, launch, fifo, now):
        state = (self.run.get("fmdt") or {}).get("state")
        if self.fmdt is not None and self.fmdt.poll() is not None:
            self.fmdt_ended()
            state = self.run["fmdt"]["state"]
        paused = os.path.exists(self.f["paused"])
        if self.fmdt is None and state != "given_up" and not self.term:
            if paused:
                if state != "paused":
                    self.say("(II) FMDT stopped from Campaign: the recording goes on without detection")
                    self.note_detection("paused")
                    self.save(fmdt=dict(self.run.get("fmdt") or {}, state="paused"))
            elif now >= self.fmdt_next:
                try:
                    self.start_fmdt(out, launch, fifo)
                except OSError as e:   # its folders or files (the internal disk full?): a failure of FMDT, not of the night
                    self.say("(EE) FMDT run %d could not start: %s" % (self.fmdt_n, e))
                    self.fmdt = None
                    self.fmdt_ended(rc="not started (%s)" % e)

    def finish(self, out, launch, fifo):
        rc = self.driver.returncode if self.driver else None
        t_driver = iso(time.time()) if self.driver else None   # when the driver ended (FMDT ends after it)
        self.stopping = True   # from now on a SIGTERM forces (nothing left to stop cleanly)
        self.stop_removing()
        for k in ("waiting", "clock_wrong", "disk_full_at"):   # of a resume stopped while it waited: the night waits for nothing any more
            self.run.pop(k, None)
        by_us = getattr(self, "stopped_by_us", self.term)   # decided when the driver ended: a signal later changes nothing
        try:
            self.save(status="stopping")   # FMDT ends, chrony: the driver has ended, this is not a failure yet
        except Exception:   # noqa: BLE001
            pass
        if self.driver and rc is not None:
            self.say("(II) camera driver ended (exit code %s)" % rc)
        if self.core:
            self.give_core_back()
        # FMDT: the driver closed the FIFO, FMDT reads to its end and writes its tracks. One that still waits in
        # open() (no writer ever came) gets an empty writer, so it sees the end.
        if self.fmdt is not None:
            t0 = time.monotonic()
            while self.fmdt.poll() is None and time.monotonic() - t0 < FMDT_END_WAIT_S:
                if time.monotonic() - t0 > 3 and fifo:
                    try:
                        fd = os.open(fifo, os.O_WRONLY | os.O_NONBLOCK)
                        os.close(fd)
                    except OSError:
                        pass
                time.sleep(0.5)
            if self.fmdt.poll() is None:
                self.say("(WW) FMDT did not end %d s after the camera: stopped" % FMDT_END_WAIT_S)
                self.fmdt_killed = self.fmdt_n
                self.fmdt.terminate()
                try:
                    self.fmdt.wait(10)
                except subprocess.TimeoutExpired:
                    self.fmdt.kill()
                    self.fmdt.wait()
            self.say("(II) FMDT run %d ended (exit code %s)" % (self.fmdt_n, self.fmdt.returncode))
            self.note_fmdt("killed" if self.fmdt_killed == self.fmdt_n else "ended", rc=self.fmdt.returncode)
            self.pack_queue.append("%s_run_%d" % (launch, self.fmdt_n))
        if self.gps is not None and self.gps.poll() is None:
            self.gps.terminate()
            try:
                self.gps.wait(5)
            except subprocess.TimeoutExpired:
                self.gps.kill()
        for f in (fifo, fifo + ".run", fifo + ".run.tmp") if fifo else ():
            try:
                os.remove(f)
            except OSError:
                pass
        try:
            self.close_launch(rc)
        except Exception as e:   # noqa: BLE001 (never in the way of the status of the night)
            self.say("(WW) the record of this launch could not be closed (%s)" % e)
        if self.time_log():
            self.log_clock(out, launch)   # the last line: the clock at the end
        if shutil.which("chronyc"):
            try:
                r = subprocess.run(["chronyc", "tracking"], capture_output=True, text=True, timeout=10)
                with open(os.path.join(out, "time", "chrony_end_%s.txt" % launch), "w") as fo:
                    fo.write(r.stdout + r.stderr)
            except (OSError, subprocess.SubprocessError):
                pass
        stop = read_json(self.f["stop"], {}) or {}
        stop_asked = stop.get("plan_id") == self.plan["plan_id"]
        # (a shutdown: it is not waited for; a night that reached its end, whatever was asked since: its buffer is emptied)
        self.end_keeper(out, quick=self.term and not stop_asked, drain=bool(self.ended) and not stop.get("force"))
        self.end_encoder(out, quick=self.term and not stop_asked)
        asked = stop_asked and (by_us or rc == EXIT_OK)   # a stop after a failure of the driver hides nothing
        if asked and (self.ended or self.full) and not stop.get("force"):   # asked while the night ended at its end time,
            asked = False   # or for its full disk (noted by Campaign without a signal): that is what ended it
        try:   # never in the way of the status of the night
            if not (self.term and not stop_asked):   # not during a shutdown: the runs left are packed at the resume, or by hand
                self.hand_over_packing(out)
            else:   # a shutdown: what is left is packed by hand (its .part removed before systemd kills the rest)
                if self.packer is not None and self.packer.poll() is None:
                    self.packer.terminate()
                    try:
                        self.packer.wait(5)
                    except subprocess.TimeoutExpired:
                        pass
                    self.pack_queue.insert(0, self.packing)
                left = [r for r in self.pack_queue if r]
                if left:
                    self.say("(WW) per-frame logs of FMDT of %d run(s) not packed (shutdown): python3 tools/logz.py pack-night '%s'"
                             % (len(left), out))
        except Exception as e:   # noqa: BLE001 (a timeout of systemd-run, anything)
            self.say("(WW) per-frame logs of FMDT not handed over (%s): python3 tools/logz.py pack-night '%s'" % (e, out))
        fm = dict(self.run.get("fmdt") or {}, state="ended" if self.run.get("fmdt", {}).get("state") != "off" else "off")
        ended, full = self.ended, self.full and not asked
        if by_us and not stop_asked and not ended and not full:
            # SIGTERM that Campaign did not ask for: the machine shuts down, or systemd stops the unit
            self.say("(WW) stopped by the system (shutdown?): the night may be resumed at the next start")
            self.save(status="interrupted", fmdt=fm)
            return 0
        if rc in (EXIT_OK,) or asked or ended or full:
            bad = "" if rc == EXIT_OK else " (the camera driver did not end cleanly: exit code %s)" % rc
            why = ("stopped from Campaign" if asked else "its end time" + bad if ended else "its disk was full" + bad if full else
                   "the end of the input of the camera")
            self.say("(II) night finished: %s" % why)
            # ended_by: "stop" (Campaign), "time" (its end time), "disk" (full, and Start asked to stop then), "driver" (the driver ended by itself, exit code 0: the
            # end of its input). The scheduler of the nights reads it: the last one, before the end of the night, is not
            # the night that was asked for
            self.save(status="finished", ended=iso(time.time()), outcome=why, rc=rc, fmdt=fm,
                      ended_by="stop" if asked else "time" if ended else "disk" if full else "driver", driver_ended=t_driver,
                      # (nobody asked for this end now: told by Monitor as a failure is, until it is acknowledged)
                      **({"error": "its disk was full (Start, 2 Destination: when the disk is full, stop the night)%s"
                                   % (". What was recorded is whole" if rc == EXIT_OK else bad), "error_id": "disk-%s" % launch} if full else {}))
            return 0
        tail = last_errors(os.path.join(out, "acquisition", "acquisition.log"))
        what = ("refused to start" if rc == EXIT_REFUSED else "failed while recording" if rc == EXIT_FAILED else
                "ended unexpectedly")
        msg = "the camera driver %s (exit code %s)%s: the night is stopped" % (what, rc, ": " + tail if tail else "")
        self.say("(EE) " + msg)
        first = (rc == EXIT_REFUSED and not getattr(self, "up", False) and self.run.get("resumes", 0) == 0
                 and len(self.run.get("launches", [])) == 1)
        self.save(status="refused" if first else "failed", ended=iso(time.time()), error=msg, rc=rc,
                  error_id="driver-%s" % launch, fmdt=fm)
        return 0

    def _on_term(self, signum, frame):
        stop = read_json(self.f["stop"], {}) if (self.ended or self.full) and not self.term else None
        if stop is not None and not (isinstance(stop, dict) and stop.get("force")):
            pass   # already stopping at the end of the night, or for its full disk: a Stop or a shutdown meanwhile must not cut it short
        elif self.term or getattr(self, "stopping", False):   # a stop already sent
            self.force = True   # asked again while stopping: Campaign's "Force the stop"
        self.term = True

    def _on_usr1(self, signum, frame):
        self.usr1 = True

    def _on_usr2(self, signum, frame):
        self.usr2 = True


def auto_shift(pixel_format):
    """fmdt_shift "auto" of a preset: 2 for the 12-bit formats, else the driver's own (Mono8 0, Mono10 2, Mono16 8).
    A dark sky in Mono12 (24 dB, 40 ms: background 0-20 raw, noise 3-4 raw, stars at a few tens) shifted by 4 leaves
    FMDT an almost black image; by 2 it tracks the stars with a gray8 noise of about 1 level; by 1, false meteors."""
    return 2 if str(pixel_format or "").startswith("Mono12") else None


def last_errors(path, n=2):
    """The last (EE) lines of a log, for the message of a failure."""
    try:
        with open(path, "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - 65536))
            lines = f.read().decode(errors="replace").splitlines()
    except OSError:
        return ""
    errs = [l.split("(EE)", 1)[1].strip() for l in lines if "(EE)" in l]
    return " / ".join(errs[-n:])[:400]


SYSTEM_MOUNTS = ("/", "/home", "/run", "/run/media", "/tmp", "/var", "/dev/shm", "/boot")


def mount_of(path):
    """The mount point of the file system that holds path (or would: its nearest folder that exists), None when it
    cannot be told (no findmnt: macOS)."""
    p = os.path.realpath(path)
    while p and not os.path.exists(p):
        p = os.path.dirname(p)
    try:
        return subprocess.run(["findmnt", "-n", "-o", "TARGET", "-T", p or "/"], capture_output=True, text=True,
                              timeout=5).stdout.strip().splitlines()[-1]   # (the last one: mounted over the others)
    except (OSError, IndexError, subprocess.SubprocessError):
        return None


def fstab_mount(path, fstab="/etc/fstab"):
    """The mount point /etc/fstab gives for this path ("/" when none is closer)."""
    best = "/"
    try:
        with open(fstab) as f:
            rows = [line.split() for line in f if line.strip() and not line.lstrip().startswith("#")]
    except OSError:
        return best
    for r in rows:
        at = r[1].replace("\\040", " ").rstrip("/") if len(r) > 1 else ""
        if at.startswith("/") and (path + "/").startswith(at + "/") and len(at) > len(best):
            best = at
    return best


def disk_missing(path, mount=None):
    """Why the disk of this folder is not the one expected, else None. An internal or an external disk may hold a
    night; what is refused is a folder of a disk that is not mounted (external, or declared in /etc/fstab), whose path
    would fill the disk of the system. mount: where the disk of the night was mounted at its start."""
    at = mount_of(path)
    if at is None:
        return None
    if mount and at != mount:
        return "%s: its disk is not mounted (the night was started on %s, this path is now on %s)" % (path, mount, at)
    real = os.path.realpath(path)
    want = fstab_mount(real)
    if len(want) > len(at) and want.startswith(at):
        return "%s: its disk is not mounted (%s in /etc/fstab, this path is now on %s)" % (path, want, at)
    if real.startswith(("/media/", "/run/media/")) and \
            (at in SYSTEM_MOUNTS or (at.startswith("/run/media/") and at.count("/") == 3)):
        return "%s: its disk is not mounted (this path is now on %s, the disk of the system)" % (path, at)
    return None


def runtime_dir(fallback):
    d = os.environ.get("XDG_RUNTIME_DIR")
    return d if d and os.path.isdir(d) else fallback


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("command", choices=["run"])
    ap.add_argument("--state-dir", required=True, help="the state folder of MeteorLink Campaign")
    ap.add_argument("--runner", help="the id of this runner (STATE_DIR/nights/<id>/); none: STATE_DIR/night/")
    a = ap.parse_args(argv)
    import re
    if a.runner is not None and not re.fullmatch(RUNNER_RE, a.runner):
        ap.error("--runner: %s" % RUNNER_RE)
    r = Runner(a.state_dir, a.runner)
    try:
        return r.main()
    except Exception:
        import traceback
        r.say("(EE) the night runner crashed:\n" + traceback.format_exc())
        r.stop_removing()   # (a keeper that removes does not go on under a runner that failed)
        if r.driver is not None and r.driver.poll() is None:
            r.driver.send_signal(signal.SIGTERM)   # closed cleanly; systemd starts this program again, which resumes
            try:
                r.driver.wait(60)
            except subprocess.TimeoutExpired:
                pass
        return 3


if __name__ == "__main__":
    sys.exit(main())
