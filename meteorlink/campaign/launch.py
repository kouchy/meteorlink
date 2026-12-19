"""Start and stop of a night, its end time, and the default values of the Start form."""

import datetime as dt
import os
import re
import shlex
import shutil
import signal
import threading
import time

from meteorlink.campaign.camera import list_pfs, pfs_black, stop_preview, with_black_level
from meteorlink.core import CFG, DEMO, DEMO_MAX_MIN, PFS_DIR, RAW_FORMATS, STATE_DIR, STATE_FILE, iso, run, utc_now, write_json
from meteorlink.campaign.disks import DEMO_DIRNAME, campaign_nights, default_folder, disk_of, folders, fs_root, night_dir, write_folder
from meteorlink.campaign.fmdt import (
    DEMO_PRESET, FMDT_PARAMS, FMDT_PAUSE, CAMPAIGN_PRESET, check_fmdt_params, fmdt_live_wrapper, live_files,
    preset_values, rn_fmdt_params,
)
from meteorlink.campaign.night import current_night
from meteorlink.campaign.options import check_options
from meteorlink.campaign.procs import TMUX, TMUX_SESSION, scan_procs, tmux_attach, tmux_server
from meteorlink.campaign.runnight import (
    DEFAULT_CAM_OPTS, DEFAULT_FMDT_OPTS, SAFE_OPTS_RE, acq_codecs, default_day, emulator_args, emulator_params,
    expand_rn, run_night_defaults,
)

START_LOCK = threading.Lock()
START_GRACE_S = 30  # a night started less than this ago may not be visible in /proc yet


def start_night(p):
    night0, _, _ = current_night()
    if not night0["running"]:
        try:
            os.remove(FMDT_PAUSE)   # a new night starts with FMDT
        except FileNotFoundError:
            pass
    if not START_LOCK.acquire(blocking=False):
        return 409, {"error": "a start is already in progress"}
    try:
        return _start_night(emulator_params(p))
    finally:
        START_LOCK.release()


def _start_night(p):
    night, procs, state = current_night()
    if state.get("started") and time.time() - state["started"] < START_GRACE_S and not state.get("stop_requested"):
        return 409, {"error": "a night was started %d s ago: wait for it to appear (or stop it) before starting another"
                              % (time.time() - state["started"])}
    if night["running"]:
        return 409, {"error": "a night is already running (pid %s)" % night.get("run_night_pid", night.get("acq_pid"))}
    if procs["configure"]:
        return 409, {"error": "camera configuration in progress"}
    if procs["preview"]:
        stop_preview(wait=True)
    if p.get("demo"):  # demo night: the emulator replays the demo videos through the whole chain
        if not DEMO["prep"].ready():
            return 409, {"error": "the demo night is not prepared: Start tab -> tick Demo night -> Prepare demo night"}
        try:
            dur = min(DEMO_MAX_MIN, float(p.get("duration_min") or 5))
        except ValueError:
            return 400, {"error": "duration must be a number of minutes"}
        dfold = _chosen_folder(p)
        if not (p.get("out") or "").strip() and not dfold:
            return 400, {"error": NO_FOLDER if not (p.get("folder") or "").strip() else "the chosen folder of the nights cannot be written now"}
        p = dict(p, out=(p.get("out") or "").strip() or os.path.join(dfold["demo_root"], utc_now().strftime("%Y%m%d_%H%M%S")),
                 until="", duration_min="%g" % dur, cam_pfs=DEMO["prep"].pfs, cam_opts="--fps 25", fmdt_shift="", fmdt_black="",
                 pixel_format="Mono8",
                 emulator=True, force=True)
    nightn = str(p.get("night", "")).strip()
    out = (p.get("out") or "").strip()
    if not out:
        try:
            dt.datetime.strptime(nightn, "%Y-%m-%d")
        except ValueError:
            return 400, {"error": "night must be the date of its evening, YYYY-MM-DD (e.g. 2026-12-13)"}
        fold = _chosen_folder(p)
        if not fold:
            return 400, {"error": NO_FOLDER if not (p.get("folder") or "").strip() and not folders() else
                         "the chosen folder of the nights cannot be written now (Machine > Disks and folders)"}
        out = night_dir(nightn, fold["path"])
    out = os.path.abspath(os.path.expanduser(out))
    disk = disk_of(out) or fs_root(out)   # DISK of run_night.sh: the disk of the night (it only checks it)
    args = []
    until = (p.get("until") or "").strip()
    dur = str(p.get("duration_min") or "").strip()
    end = None
    if until:
        try:
            end = dt.datetime.strptime(until, "%Y-%m-%dT%H:%M:%S").replace(tzinfo=dt.timezone.utc).timestamp()
        except ValueError:
            return 400, {"error": "--until must be YYYY-mm-ddTHH:MM:SS (UTC)"}
        if end <= time.time():
            return 400, {"error": "--until is in the past"}
        args += ["--until", until]
    elif dur:
        try:
            if float(dur) <= 0:
                raise ValueError
        except ValueError:
            return 400, {"error": "duration must be a positive number of minutes"}
        args += ["--duration-min", dur]
    extra = (p.get("extra_args") or "").strip()
    for name, val in (("camera options", p.get("cam_opts", "")), ("FMDT options", p.get("fmdt_opts", "")),
                      ("extra arguments", extra)):
        if not SAFE_OPTS_RE.match(val or ""):
            return 400, {"error": "forbidden character in %s" % name}
    args = emulator_args(args + shlex.split(extra), p.get("emulator"))
    env = {
        "OUT": out,
        "NIGHT": nightn or os.path.basename(out),
        "DISK": disk,
        "GPS_LOG": "1" if p.get("gps_log", True) else "0",
        "DASHBOARD_LAUNCH": utc_now().strftime("%Y%m%d_%H%M%S"),
    }
    blk = str(p.get("fmdt_black") if p.get("fmdt_black") is not None else "").strip().lower()
    if blk and blk != "auto" and not (blk.isdigit() and int(blk) <= 65535):
        return 400, {"error": "FMDT_BLACK must be 'auto' (sky background measured every second) or an integer "
                              "(raw units, e.g. 0..4095 in 12 bits)"}
    p = dict(p, fmdt_black=blk)
    sh = str(p.get("fmdt_shift") if p.get("fmdt_shift") is not None else "").strip().lower()
    if sh and sh != "auto" and not (sh.isdigit() and int(sh) <= 16):
        return 400, {"error": "FMDT_SHIFT must be 'auto' (from the pixel format) or an integer 0..16"}
    pix = str(p.get("pixel_format") or "").strip()
    if pix and pix not in RAW_FORMATS:
        return 400, {"error": "raw format must be one of %s" % ", ".join(RAW_FORMATS)}
    if p.get("emulator") or p.get("demo"):
        pix = "Mono8"  # the Pylon camera emulator has no Mono12p
    p = dict(p, fmdt_shift=sh, pixel_format=pix)
    comp = str(p.get("compress") or "none").strip()
    if comp not in ("none", "zstd", "lz4"):
        return 400, {"error": "compression must be none, zstd or lz4"}
    if comp != "none":
        if comp not in acq_codecs():
            return 400, {"error": "the acquisition program of this machine cannot write %s segments (it knows: %s): rebuild it "
                                  "(make basler_meteor_night)" % (comp, ", ".join(acq_codecs()))}
        args += ["--compress", comp]   # run_night.sh hands its extra arguments to basler_meteor_night
    bad = [i for i in check_options(p) if i["level"] == "error"]
    if bad:
        return 400, {"error": "; ".join("%s: %s" % (i["label"], i["msg"]) for i in bad[:4])}
    # run_night.sh settings: passed only when they differ from the script's own defaults
    rnd = run_night_defaults()
    for var, key in (("CAM_OPTS", "cam_opts"), ("FMDT_OPTS", "fmdt_opts"), ("FMDT_EXTRA", "fmdt_extra"),
                     ("FMDT_SHIFT", "fmdt_shift"), ("FMDT_BLACK", "fmdt_black"), ("PIXEL_FORMAT", "pixel_format")):
        val = str(p.get(key) if p.get(key) is not None else "").strip()
        if not SAFE_OPTS_RE.match(val):
            return 400, {"error": "forbidden character in %s" % var}
        if val and val != rnd.get(var, "Mono12p" if var == "PIXEL_FORMAT" else ""):
            env[var] = val
    # FMDT detection settings: from the form, else from the camera preset
    preset = p.get("fmdt_preset") or (DEMO_PRESET if p.get("demo") else CAMPAIGN_PRESET)
    fp, err = check_fmdt_params(p.get("fmdt_params") or preset_values(preset))
    if err:
        return 400, {"error": err}
    rnp = rn_fmdt_params()
    for k, var, _, _, _ in FMDT_PARAMS:
        if fp[k] != rnp.get(k):
            env[var] = fp[k]
    p, err = with_black_level(p)
    if err:
        return 400, {"error": err}
    pfs = (p.get("cam_pfs") or "").strip()
    if pfs:
        if not os.path.isfile(pfs):
            return 400, {"error": "camera .pfs file not found: %s" % pfs}
        if pfs != expand_rn(rnd.get("CAM_PFS", "")):
            env["CAM_PFS"] = pfs
    if p.get("force"):
        env["FORCE"] = "1"
    # the live settings of FMDT live in the state folder of MeteorLink (run_night.sh's own default is the folder of the
    # first versions, which a machine installed since does not have)
    live = os.path.join(STATE_DIR, "fmdt_live.env")
    if live != expand_rn(rnd.get("FMDT_LIVE", "")):
        env["FMDT_LIVE"] = live
    wrapper = fmdt_live_wrapper(expand_rn(rnd.get("FMDT_BIN", "")) or CFG["fmdt_bin"])
    if wrapper:
        env["FMDT_BIN"] = wrapper
    if p.get("emulator"):
        env["PYLON_CAMEMU"] = "1"
    if p.get("demo"):
        env["DASHBOARD_DEMO"] = "1"
        env["LOGS"] = os.path.join(DEMO["logs_root"], env["DASHBOARD_LAUNCH"])  # FMDT per-frame logs, kept apart
    fifo = (p.get("fifo") or "").strip()  # optional: a separate FIFO lets a test run beside another acquisition
    if fifo:
        if not re.fullmatch(r"/[A-Za-z0-9_\-./]+", fifo):
            return 400, {"error": "bad FIFO path"}
        env["FIFO"] = fifo
    tag = env["DASHBOARD_LAUNCH"]
    os.makedirs(STATE_DIR, exist_ok=True)
    console = os.path.join(STATE_DIR, "run_night_%s.log" % tag)
    # values applied live during a previous night must not leak into this one
    live, _ = live_files(env)
    try:
        os.remove(live)
    except OSError:
        pass
    # kill the previous (finished) tmux session, if any -- never while a night process exists
    again = scan_procs()
    if again["run_night"] or again["acq"]:
        return 409, {"error": "a night is already running"}
    old = tmux_server()
    if old:
        run(old + ["kill-session", "-t", TMUX_SESSION], timeout=5)
    envs = " ".join("%s=%s" % (k, shlex.quote(v)) for k, v in env.items())
    script = ("cd %s && env %s ./run_night.sh %s 2>&1 | tee -i -a %s; "
              "echo; echo '=== run_night.sh finished (this tmux window can be closed) ==='; exec bash"
              % (shlex.quote(CFG["acq_dir"]), envs, " ".join(shlex.quote(a) for a in args), shlex.quote(console)))
    with open(console, "a") as f:
        f.write("# %s started from the dashboard: %s\n" % (iso(time.time()), script))
    tmux_cmd = TMUX + ["new-session", "-d", "-s", TMUX_SESSION, "-x", "200", "-y", "50", "bash", "-c", script]
    # own systemd scope: the night does not live in the dashboard service's cgroup (stop/restart can't touch it)
    rc, outp = 1, ""
    if shutil.which("systemd-run"):
        rc, outp = run(["systemd-run", "--user", "--scope", "--quiet", "--collect", "--unit", "meteorlink-night-" + tag,
                        "--description", "MeteorLink night %s -> %s" % (tag, out)] + tmux_cmd, timeout=10)
    if rc != 0:
        rc, outp = run(tmux_cmd, timeout=10)
    if rc != 0:
        return 500, {"error": "tmux failed: " + outp}
    state = {"tag": tag, "started": time.time(), "out": out, "night": env["NIGHT"], "until": until or None,
             "duration_min": dur or None, "env": env, "args": args, "console_log": console,
             "emulator": bool(p.get("emulator")), "end": end, "fmdt_preset": preset, "fmdt_params": fp}
    write_json(STATE_FILE, state)
    return 200, {"ok": True, "out": out, "console_log": console,
                 "tmux": tmux_attach()}


def set_night_end(p):
    """Monitor: new end of the running night (UTC). Earlier than the --until of the acquisition: the dashboard stops
    the night itself at that time (END_WATCH). Later: impossible, the acquisition stops itself at its --until."""
    night, procs, state = current_night()
    if not night["running"] or not procs["acq"]:
        return 409, {"error": "no night running"}
    acq_pid = procs["acq"][0]["pid"]
    if p.get("reset"):
        state.pop("end_override", None)
        write_json(STATE_FILE, state)
        return 200, {"ok": True, "end": iso(night.get("end_planned"))}
    try:
        t = dt.datetime.strptime(str(p.get("until") or "").strip(), "%Y-%m-%dT%H:%M:%S").replace(
            tzinfo=dt.timezone.utc).timestamp()
    except ValueError:
        return 400, {"error": "the end time must be YYYY-mm-ddTHH:MM:SS (UTC)"}
    if t < time.time() + 30:
        return 400, {"error": "the end time is in the past (or less than 30 s away): use Stop night to stop now"}
    planned = night.get("end_planned")
    if planned and t > planned:
        return 400, {"error": "the acquisition was started with --until %s UTC and stops itself then: a later end "
                              "cannot be set while it runs (it would need a restart)" % iso(planned)[:19].replace("T", " ")}
    state["end_override"] = {"t": t, "acq_pid": acq_pid, "set": time.time()}
    write_json(STATE_FILE, state)
    return 200, {"ok": True, "end": iso(t)}


def end_watch():
    """Stops the running night at the end set from Monitor (earlier than its --until)."""
    while True:
        try:
            night, procs, state = current_night()
            if (night["running"] and night.get("end_override") and night.get("end")
                    and time.time() >= night["end"] and not night.get("stopping")):
                print("end of the night set from the dashboard reached: stopping", flush=True)
                stop_night({})
        except Exception as e:  # keep watching whatever happens
            print("end_watch:", e, flush=True)
        time.sleep(2)


def stop_night(p):
    night, procs, state = current_night()
    if not night["running"]:
        return 409, {"error": "no acquisition running"}
    targets = [x["pid"] for x in procs["run_night"]]
    if p.get("escalate") or not targets:
        targets += [x["pid"] for x in procs["acq"]]
    for pid in targets:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass
    if state:
        state["stop_requested"] = time.time()
        write_json(STATE_FILE, state)
    return 200, {"ok": True, "signalled": targets}


NO_FOLDER = "no folder of the nights yet: choose one in Machine > Disks and folders"


def _chosen_folder(p):
    """The folder of the nights a start records in: the one sent (folder), else the default one; None when it
    cannot be written now."""
    want = (p.get("folder") or "").strip()
    return write_folder(want) if want else default_folder()


def defaults():
    day = default_day()
    nightn = day.strftime("%Y-%m-%d")
    end = (day.date() + dt.timedelta(days=1)).strftime("%Y-%m-%dT05:45:00")
    rnd = run_night_defaults()
    df = default_folder()
    return {"night": nightn, "nights": campaign_nights(), "base": df["path"] if df else None, "until": end,
            "cam_opts": rnd.get("CAM_OPTS", DEFAULT_CAM_OPTS), "fmdt_opts": rnd.get("FMDT_OPTS", DEFAULT_FMDT_OPTS),
            "fmdt_extra": rnd.get("FMDT_EXTRA", ""), "fmdt_shift": rnd.get("FMDT_SHIFT", "auto"),
            "pixel_format": rnd.get("PIXEL_FORMAT", "Mono12p"), "raw_formats": RAW_FORMATS,
            "fmdt_black": rnd.get("FMDT_BLACK", "auto"),
            "demo_dirname": DEMO_DIRNAME,
            "demo_format": ("%dx%d Mono8" % (DEMO["lib"].videos[0]["w"], DEMO["lib"].videos[0]["h"])
                            if DEMO and DEMO["lib"].summary() else None),
            "cam_pfs": expand_rn(rnd.get("CAM_PFS", "$HERE/acA1920-40um_meteor.pfs")), "pfs_files": list_pfs(),
            "pfs_black": {f: pfs_black(f) for f in list_pfs()},
            "compress_codecs": acq_codecs(),
            "run_night_vars": [{"name": k, "default": v, "value": expand_rn(v)} for k, v in rnd.items()],
            "logs_base": expand_rn(rnd.get("LOGS", "$HOME/workspace/mission/output/$NIGHT")),
            "state_dir": STATE_DIR, "acq_dir": CFG["acq_dir"],
            "pfs_dir": PFS_DIR, "folders": folders(), "tmux": tmux_attach()}
