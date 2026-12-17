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
import json
import os
import re
import threading
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import demo
import machine
import sounds
import replay
import roles

from camera import configure_camera, start_preview, stop_preview
from checks import check_clock, preflight
from core import CFG, DEMO, HERE, STATE_DIR
from demomode import demo_analyze, demo_cleanup, demo_info, demo_prepare
from disks import DISK_LABELS, mount_ssd, mounted_disks
from fmdt import (
    DEMO_PRESET, FMDT_PARAMS, MISSION_PRESET, PRESETS_FILE, apply_fmdt_live, fmdt_pause, load_presets,
    rn_fmdt_params, save_preset,
)
from frames import black_measure, compress_estimate, live_frame
from launch import defaults, end_watch, set_night_end, start_night, stop_night
from logs import log_view
from options import check_options_api
from procs import scan_procs
from review import (
    clip_allowed, demo_frame, gt_delete, gt_export, gt_list, gt_redo, gt_save, gt_undo, replay_frame, replay_info,
    replay_sources, web_clip,
)
from status import SYSMON, build_status

ROLES = roles.Roles(os.path.join(STATE_DIR, "operator_password.json"))   # operator / observer, people connected (roles.py)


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
