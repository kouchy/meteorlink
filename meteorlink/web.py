"""HTTP side of the dashboard: who sends a request, the routes, the answers."""

import contextlib
import glob
import ipaddress
import json
import os
import re
import shutil
import socket
import tempfile
import threading
import time
import zlib
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlparse

from meteorlink.machine import machine
from meteorlink.machine import netconf
from meteorlink.machine import sounds
from meteorlink.machine import cores, cpu, timesource
from meteorlink.recording import replay
from meteorlink import roles

from meteorlink.campaign.camera import configure_camera, set_camera_name, start_preview, stop_preview
from meteorlink.campaign.checks import check_clock, preflight
from meteorlink.core import CFG, HERE, STATE_DIR
from meteorlink.campaign import ageing, campresets, checks, codec, disks, diskspeed, drivers, keepleft, making, nightctl, presets, schedule, site
from meteorlink.campaign.fmdt import apply_fmdt_live, fmdt_pause, fmdt_retry
from meteorlink.campaign.live import black_measure, compress_estimate, live_frame
from meteorlink.campaign.launch import defaults, set_night_end, start_night, stop_night
from meteorlink.campaign.logs import log_view
from meteorlink.campaign.options import check_options_api
from meteorlink.recording.review import (
    EXTRACT_MAX_BYTES, clip_allowed, clip_plan, get_night, gt_delete, gt_export, gt_list, gt_proposal, gt_redo, gt_save, gt_undo, replay_frame, replay_info,
    replay_extract, replay_labels, replay_latest, replay_metadata, replay_passage, replay_ready, replay_sources, replay_video, web_clip,
)
from meteorlink.recording import clips, extract, metadata, video
from meteorlink.campaign.status import SYSMON, build_status, past_paths
from meteorlink.campaign.units import UNITS

def acknowledge(p):
    """POST /api/sounds/ack: the operator has seen the errors (bell opened, or the mixer button): no repeat of their
    sound; a failure of the night (or FMDT given up) is no longer shown as an error, also after a restart of Campaign."""
    nightctl.acknowledge([a["key"].split("|", 1)[1] for a in build_status().get("alerts", [])
                          if a.get("key", "").startswith("night-failed|")])
    return sounds.acknowledge(p)


GATE = cores.Gate(lambda: machine.night_running())   # images decoded for the page: the night comes first (cores.py)
LONG_ZIP_LOCK, LONG_ZIP_S = threading.Lock(), 600   # ... and one that takes longer than that beside it (frames encoded): the others do not wait for it
EXTRACT_LOCK = threading.Lock()   # one extract of frames made at a time: as much as the disk gives
VIDEO_WAIT = threading.BoundedSemaphore(4)   # the requests that wait for VIDEO_LOCK: a few, each holds a thread
META_LOCK = threading.Lock()
LONG_LOCK = threading.Lock()    # ... and one long one beside it (more than video.MAX_FRAMES): it may take hours, the others do not wait for it
VIDEO_LOCK = threading.Lock()   # one video made at a time: ffmpeg and the decoding take a core each, the night comes first
VIDEO_WAIT_S = 20            # ... waited for that long before the page is told to come back
NO_ROOM = "not enough room on the disks of the machine to make it: about %.1f GB are needed, %.1f GB are free. Take fewer frames, or a part of the image"
EXTRACT_ROOM = "not enough room on the disk of the machine to make it: take fewer frames"


def video_turn(wait):
    """VIDEO_LOCK taken, once the video being made is: False when it is not in that time, or when too many wait already."""
    if not VIDEO_WAIT.acquire(blocking=False):
        return False
    try:
        return VIDEO_LOCK.acquire(timeout=wait)
    finally:
        VIDEO_WAIT.release()


def extract_room(size):
    """Whether an extract of these bytes can be made in the state folder: the ZIP, a segment being compressed, and 1 GB left."""
    return shutil.disk_usage(STATE_DIR).free >= 2.2 * size + 1e9


def zip_need(i, fmt):
    """The room a ZIP of frames (what replay_extract says of it) takes while it is made: itself, and a segment being compressed or encoded beside it."""
    if fmt == "mkv":
        return int(1.2 * i["packed"] + 2.2 * i["piece"])   # (a segment as recorded, and its video, copied in the ZIP, then both go)
    size = 1.1 * i["packed"] if i.get("packed") else i["bytes"]
    return int(1.02 * size + (1.2 * min(size, 6e9) if fmt == "binz" else 0))


def coded_about(q, i):
    """Of frames asked in videos (what replay_extract says of them): about how large, how long to make."""
    if i.get("quality"):
        size, seconds = making.estimate(q.get("folder", [""])[0], i["frames"], i["width"], i["height"], (i["quality"], i["speed"]))
        i.update(packed=size, seconds=round(seconds, 1))
    return i


def sweep_extracts():
    """What a server killed while it made or sent an extract left (gigabytes): removed when the server starts."""
    for old in glob.glob(os.path.join(STATE_DIR, ".extract-*")):
        shutil.rmtree(old, ignore_errors=True)


ROLES = roles.Roles(os.path.join(STATE_DIR, "operator_password.json"))   # operator / observer, people connected (roles.py)


def own_host(host):
    """The Host header names this machine: an IP address, localhost, or the name of the machine (with .local)."""
    if not host:
        return False
    name = urlparse("//" + host).hostname or ""
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        pass
    me = socket.gethostname().lower().split(".")[0]
    return name.lower() in ("localhost", me, me + ".local")


MAX_BODY = 25 * 1000 * 1000   # bytes of a POST: a file of labels proposed (/api/gt/proposal) is the largest one


class Handler(BaseHTTPRequestHandler):
    server_version = "MeteorDashboard/1.0"
    auth_cookie = None
    # A connection serves the requests of a browser one after the other (HTTP/1.1): a new one for each image of the
    # Viewer cost a handshake and the slow start of TCP every time, 10 ms of the 38 of an image on a Wi-Fi link.
    # Every answer therefore says its length, or closes the connection (end_headers). The answer leaves when written.
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True
    timeout = 60   # seconds a connection may stay silent (a browser gone without closing it): its thread ends then
    SEND_S = 600   # seconds a block of a file may take to leave (a download paused, a phone asleep): not cut at `timeout`
    answered = False

    def handle_one_request(self):
        self.auth_cookie, self.answered = None, False   # of one request, not of the connection
        super().handle_one_request()

    def end_headers(self):
        """The connection is closed after this answer when the request asked for it, when something went wrong with it
        (close_connection), or if its thread was lowered (cores.lowered: it cannot be raised back, and the next
        request of the connection may be the status of the page; the heavy work of a night is handed to other
        threads, cores.Gate, so that this does not happen)."""
        if self.close_connection or cores.lowered():
            if not any(h.lower().startswith(b"connection:") for h in getattr(self, "_headers_buffer", ())):
                self.send_header("Connection", "close")
            self.close_connection = True
        else:   # said to the browser, so that it does not send a request on a connection being closed
            self.send_header("Keep-Alive", "timeout=%d" % max(1, self.timeout - 5))
        self.answered = True
        super().end_headers()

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
                self.send_header("Content-Length", "0")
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
        self.connection.settimeout(self.SEND_S)
        try:
            with open(path, "rb") as f:
                f.seek(start)
                left = end - start + 1
                while left > 0:
                    chunk = f.read(min(1 << 20, left))
                    if not chunk:
                        self.close_connection = True   # a file that got shorter: fewer bytes than announced, nothing can follow
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        finally:
            self.connection.settimeout(self.timeout)

    def send_bytes(self, body, ctype, extra=None):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    STATIC_DIRS = ("ui", "app")   # the folders of static/ that are served: styles and modules of the page
    STATIC_TYPES = {".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                    ".svg": "image/svg+xml", ".json": "application/json", ".png": "image/png",
                    ".wasm": "application/wasm"}   # app/vendor/zstd.wasm: the zstd decoder of the replay

    def send_static(self, path):
        """A file of static/ui or static/app (nothing else: no '..', no other folder, known types only)."""
        p = os.path.realpath(os.path.join(HERE, "static", path.lstrip("/")))
        roots = [os.path.realpath(os.path.join(HERE, "static", d)) + os.sep for d in self.STATIC_DIRS]
        ctype = self.STATIC_TYPES.get(os.path.splitext(p)[1])
        if not ctype or not any(p.startswith(r) for r in roots) or not os.path.isfile(p):
            return self.send_json(404, {"error": "not found"})
        with open(p, "rb") as f:
            return self.send_bytes(f.read(), ctype)

    # ---- GET routes: one method per path, listed in GET below. They only read: open to the observers. ---- #

    def get_page(self, q):
        """/ and /index.html: the page of the dashboard (static/index.html; its modules come from /ui/ and /app/)."""
        with open(os.path.join(HERE, "static", "index.html"), "rb") as f:
            return self.send_bytes(f.read(), "text/html; charset=utf-8")

    def get_status(self, q):
        """/api/status: the state of the night, the processes and the disks (status.build_status), with who is
        connected. Also the heartbeat of the page: the people connected are counted from it. every: how often the page
        asks, in seconds; the machine is measured as often (SysMonitor)."""
        SYSMON.ask(q.get("every", [None])[0])
        return self.send_json(200, dict(build_status(), presence=ROLES.presence(self.identify())))

    def get_defaults(self, q):
        """/api/defaults: what the form of a new night starts with (launch.defaults: night, end time, folders, the
        cameras and their drivers, the FMDT presets)."""
        return self.send_json(200, defaults())

    def get_cameras(self, q):
        """/api/cameras?fresh=1: the cameras every driver sees now (drivers.cameras), and the drivers."""
        fresh = q.get("fresh", ["0"])[0] == "1"
        return self.send_json(200, {"cameras": drivers.cameras(fresh),
                                    "drivers": {n: drivers.view(d) for n, d in drivers.manifests().items() if d["manifest"]},
                                    "broken": {n: d["error"] for n, d in drivers.manifests().items() if not d["manifest"]}})

    def get_preflight(self, q):
        """/api/preflight?camera=&settings=<JSON>&hours=&folder=&night=&keep_gb=&out=&keep=...: the checks before a night (checks.preflight:
        folders of the nights and free space at the rate of that camera, the checks of its driver, clock and GPS,
        night folder). A bad hours or settings is ignored, not refused."""
        hours = q.get("hours", [None])[0]
        try:
            float(hours or 0)
        except ValueError:
            hours = None
        try:
            keep = float(q.get("keep_gb", [""])[0])
            keep = keep if 0 <= keep <= 100000 else None
        except ValueError:
            keep = None
        try:
            settings = json.loads(q.get("settings", ["{}"])[0] or "{}")
        except ValueError:
            settings = {}
        return self.send_json(200, {"checks": preflight(q.get("camera", [None])[0] or None,
                                                        settings if isinstance(settings, dict) else {},
                                                        float(hours) if hours else None,
                                                        q.get("folder", [None])[0] or None,
                                                        q.get("night", [None])[0] or None, keep,
                                                        q.get("out", [None])[0] or None,
                                                        schedule=q.get("schedule", [""])[0] == "1",
                                                        keep_mode={k: q.get(k, [""])[0] for k in ("keep", "keep_margin_s", "keep_buffer_min", "segment_s", "fmdt_preset", "codec", "codec_speed", "age_days", "age_free_gb", "age_codec", "age_speed")}
                                                        | {"fmdt_off": q.get("fmdt_off", [""])[0] == "1"})})

    def get_storage(self, q):
        """/api/storage: the external disks and the folders of the nights (disks.storage), for Machine."""
        return self.send_json(200, disks.storage())

    def get_machine(self, q):
        """/api/machine: the Machine tab (machine.status: file indexer, audio outputs, Bluetooth, preferences)."""
        return self.send_json(200, machine.status())

    def get_cpu(self, q):
        """/api/machine/cpu: the mode and the frequency of the processor (cpu.state)."""
        return self.send_json(200, cpu.state())

    def get_cores(self, q):
        """/api/machine/cores: the cores kept for the cameras, the choice and those in use (cores.state)."""
        return self.send_json(200, cores.state(STATE_DIR))

    def get_site(self, q):
        """/api/machine/site: the position typed, what the GPS says, the one the schedules use (site.state)."""
        return self.send_json(200, site.state(checks.GPS.get()))

    def get_ageing(self, q):
        """/api/ageing: what the ageing of the nights has to do, as last looked at, and what it does (campaign/ageing.py)."""
        return self.send_json(200, ageing.state())

    def get_schedule(self, q):
        """/api/schedule: the schedules of the cameras, and what their schedulers noted (schedule.views)."""
        return self.send_json(200, schedule.views())

    def get_schedule_preview(self, q):
        """/api/schedule/preview?first=&last=&twilight=&margin_min=: the next nights such a schedule would record, and
        the position they are computed from (schedule.preview)."""
        return self.send_json(200, schedule.preview(q))

    def get_timesource(self, q):
        """/api/machine/timesource: the time source chosen (GPS, Internet or manual) and what chrony uses (timesource.state)."""
        return self.send_json(200, timesource.state())

    def get_machine_clock(self, q):
        """/api/machine/clock: the clock of the machine now, for a page to measure how far it is from the clock of
        its device before the clock is set by hand (timesource.clock_now)."""
        return self.send_json(200, timesource.clock_now())

    def get_sounds(self, q):
        """/api/sounds: the settings of the sound mixer, the bank of sounds, the player and the recent events
        (sounds.api_get)."""
        return self.send_json(200, sounds.api_get())

    def get_sound_wav(self, name):
        """/api/sounds/<name>.wav: one sound of the bank, the same file the machine plays (404 for an unknown name)."""
        b = sounds.wav_bytes(name)
        if b is None:
            return self.send_json(404, {"error": "no such sound"})
        return self.send_bytes(b, "audio/wav")

    def get_machine_checks(self, q):
        """/api/machine/checks: the configuration checklist of the machine, read-only (machine.checks)."""
        return self.send_json(200, {"checks": machine.checks()})

    def get_black_measure(self, q):
        """/api/black/measure: the dark end of the frames being acquired, to choose the black level of FMDT."""
        res = GATE.run(black_measure, (q.get("camera") or [None])[0] or None)
        return self.send_json(*res)

    def get_compress_estimate(self, q):
        """/api/compress/estimate: ratio and speed of the lossless codecs on the frames being acquired."""
        res = GATE.run(compress_estimate, (q.get("camera") or [None])[0] or None)
        return self.send_json(*res)

    def get_codec_measure(self, q):
        """/api/codec/measure: how fast this machine encodes the frames of its cameras, and the measure that runs (codec.state)."""
        return self.send_json(200, codec.state())

    def get_machine_net(self, q):
        """/api/machine/net: the interfaces, the Wi-Fi access point and the RDP server as seen from this browser's
        address, and the change of the network that waits for its confirmation (netconf.status)."""
        v = machine.net_status(self.client_address[0], self.headers.get("Host"))
        try:   # also when the interfaces could not be read: a change that waits keeps its Keep and Undo
            v["change"] = netconf.status()
        except Exception as e:
            v.setdefault("error", "%s: %s" % (type(e).__name__, e))
        return self.send_json(200, v)

    def get_machine_net_scan(self, q):
        """/api/machine/net/scan?iface=&rescan=1: the Wi-Fi networks this interface sees (netconf.scan)."""
        return self.send_json(*netconf.scan_api(q))

    def get_clock(self, q):
        """/api/clock: the state of the clock as chrony tells it (checks.check_clock: source, offset)."""
        return self.send_json(200, check_clock())

    def get_log(self, q):
        """/api/log?which=acq|console|preview|fmdt...&n=&run=&runner=&camera=&unit=: the last n lines (5000 at most) of a log of the
        running night, or of the journal of a systemd service of the campaign (which=unit; logs.log_view)."""
        return self.send_json(200, log_view(q.get("which", ["acq"])[0], min(5000, int(q.get("n", ["200"])[0])),
                                            q.get("run", [""])[0], (q.get("runner") or [None])[0],
                                            (q.get("camera") or [None])[0] or None, (q.get("unit") or [None])[0]))

    def get_units(self, q):
        """/api/units: the systemd units of the campaign and their state (units.UNITS)."""
        return self.send_json(200, UNITS.get())

    def get_camera_presets(self, q):
        """/api/camera/presets: the presets of settings of every camera driver (campresets.listing)."""
        return self.send_json(200, campresets.listing())

    def get_fmdt_presets(self, q):
        """/api/fmdt/presets: every FMDT preset (shipped, and made in Start), their folders, the bounds of the fields
        (presets.listing)."""
        return self.send_json(200, presets.listing())

    def get_replay_sources(self, q):
        """/api/replay/sources: the nights that can be replayed, recorded or running (review.replay_sources)."""
        return self.send_json(200, replay_sources(q))

    def get_paths(self, q):
        """/api/paths?folder=: the files of an acquisition of before (Monitor, Files & folders: status.past_paths)."""
        return self.send_json(*past_paths(q.get("folder", [""])[0]))

    def get_replay_progress(self, q):
        """/api/replay/progress?folder=: how far the opening of a night is (asked while /api/replay/info is awaited)."""
        return self.send_json(200, replay.progress(q.get("folder", [""])[0]) or {"frac": None})

    def get_replay_info(self, q):
        """/api/replay/info?folder=: the timeline of a night, its frames and what FMDT detected (review.replay_info);
        404 for a folder that is not a night."""
        try:
            return self.send_json(200, GATE.run(replay_info, q, slot=False))
        except ValueError as e:
            return self.send_json(404, {"error": str(e)})

    def get_gt(self, q):
        """/api/gt: the labels of a night, their history and whether undo / redo is possible (review.gt_list)."""
        try:
            return self.send_json(200, gt_list(q))
        except ValueError as e:
            return self.send_json(404, {"error": str(e)})

    def get_gt_export(self, q):
        """/api/gt/export: the labels as a ground-truth file of fmdt-check / fmdt-visu (--gt-path), as an attachment."""
        try:
            text, name = gt_export(q)
        except ValueError as e:
            return self.send_json(404, {"error": str(e)})
        return self.send_bytes(text.encode(), "text/plain; charset=utf-8",
                               {"Content-Disposition": 'attachment; filename="%s"' % name})

    def get_replay_frame(self, q):
        """/api/replay/frame.png?folder=&g=: one frame of a night as the page shows it (g < 0: the newest one), its
        facts in the X-Frame-Meta header; with pack=deflate or pack=zstd its compact form (frames.planes_of, meta "pack").
        play=1: asked by a playback, the frames after it are made ready when they are in a video (vidseg.py)."""
        if "play" in q and GATE.busy():
            q = {k: v for k, v in q.items() if k != "play"}   # (nothing is decoded ahead next to an acquisition)
        try:
            png, meta = GATE.run(replay_frame, q)
        except replay.NotKept as e:   # a frame of the night whose image was removed: said as such ("not_kept")
            return self.send_json(404, {"error": str(e), "not_kept": True})
        except (ValueError, OSError) as e:
            return self.send_json(404, {"error": str(e)})
        return self.send_bytes(png, "application/octet-stream" if meta.get("pack") else "image/png",
                               {"X-Frame-Meta": json.dumps(meta)})

    def get_replay_ready(self, q):
        """/api/replay/ready?folder=&g=: {ready: 0 to 1}, how far the frames a playback from frame g needs first are
        (those of a video are decoded meanwhile). Nothing is decoded ahead next to an acquisition: 1 then, a playback
        starts at once and may skip frames."""
        if GATE.busy():
            return self.send_json(200, {"ready": 1.0})
        try:
            return self.send_json(200, replay_ready(q))
        except (ValueError, OSError) as e:
            return self.send_json(404, {"error": str(e)})

    def get_live_frame(self, q):
        """/api/frame.png: the newest frame of the acquisition running (night or preview), its facts in X-Frame-Meta;
        with pack=deflate or pack=zstd its compact form (meta "pack"); 404 when nothing runs."""
        try:
            png, meta = GATE.run(live_frame, q)
        except (ValueError, KeyError, OSError) as e:
            return self.send_json(404, {"error": str(e)})
        return self.send_bytes(png, "application/octet-stream" if meta.get("pack") else "image/png",
                               {"X-Frame-Meta": json.dumps(meta)})

    def most_frames(self):
        """Frames of one video at most: no limit for an operator (everybody in open mode), one minute for an observer."""
        return None if self.identify()["operator"] else video.MAX_FRAMES

    def get_replay_make(self, q):
        """/api/replay/make?kind=video|zip& and the query of /api/replay/video.mp4 or extract.zip: begins to make it (campaign/making.py) and
        gives its {id}: making?id= says how far it is, made?id= gives the file, unmake?id= stops it."""
        if (self.headers.get("Sec-Fetch-Site") or "") == "cross-site":   # a page of another site cannot make the machine work
            return self.send_json(403, {"error": "from another site"})
        if not self.headers.get("X-MeteorLink"):   # (over plain HTTP a browser does not say where a request comes from; a page of another site cannot add this)
            return self.send_json(403, {"error": "a request of a page or a program of MeteorLink has the header X-MeteorLink"})
        kind, operator = q.get("kind", [""])[0], self.identify()["operator"]
        try:
            if kind == "video":
                most, night = self.most_frames(), q.get("folder", [""])[0]
                i = replay_video(q, most=most)
                how = q.get("codec", ["h264"])[0]
                size, _ = making.estimate(night, i["frames"], i["width"], i["height"], how)
                if making.room() < size:
                    return self.send_json(507, {"error": NO_ROOM % (size / 1e9, max(0, making.room()) / 1e9)})
                return self.send_json(200, {"id": making.start(
                    "video", i["frames"], LONG_LOCK if i["frames"] > video.MAX_FRAMES else VIDEO_LOCK,
                    lambda path, _d, say: replay_video(q, path, say, most), "video/mp4",
                    lambda s, n: making.learn(night, i["frames"], i["width"], i["height"], n, s, how), size, operator)})
            if kind == "zip":
                most = None if operator else EXTRACT_MAX_BYTES
                i = coded_about(q, replay_extract(q, most=most))
                done = (lambda s, n: making.learn(q["folder"][0], i["frames"], i["width"], i["height"], n, s, (i["quality"], i["speed"]))) if i.get("quality") else None
                need = zip_need(i, q.get("fmt", [""])[0])
                if making.room() < need:
                    return self.send_json(507, {"error": NO_ROOM % (need / 1e9, max(0, making.room()) / 1e9)})

                def make(path, folder, say):
                    with open(path, "wb") as f:
                        return replay_extract(q, f, folder, say, most)
                return self.send_json(200, {"id": making.start("zip", i["frames"], LONG_ZIP_LOCK if i.get("seconds", 0) > LONG_ZIP_S else EXTRACT_LOCK, make, "application/zip", done, need, operator)})
        except making.Refused as e:
            return self.send_json(e.code, {"error": str(e)})
        except (ValueError, OSError) as e:   # VideoError and DownloadError are ValueErrors
            return self.send_json(400 if isinstance(e, (video.VideoError, extract.DownloadError)) else 404 if isinstance(e, ValueError) else 503, {"error": str(e)})
        return self.send_json(400, {"error": "kind: video or zip"})

    def get_replay_making(self, q):
        """/api/replay/making?id=: how far it is: {state: waiting, making, made, failed, stopped or unknown, done, total (frames), left_s, error}."""
        return self.send_json(200, making.state(q.get("id", [""])[0]))

    def get_replay_unmake(self, q):
        """/api/replay/unmake?id=: stops it, or lets go of the file. Its id is known by who asked it only."""
        making.stop(q.get("id", [""])[0])
        return self.send_json(200, {"ok": True})

    def get_replay_made(self, q):
        """/api/replay/made?id=: the file, once it is made. Kept for a while after it was sent."""
        i = q.get("id", [""])[0]
        got = making.path_of(i)
        if got is None:
            return self.send_json(404, {"error": "this file is not there any more: ask it again"})
        self.send_file(got[0], got[2], {"Content-Disposition": 'attachment; filename="%s"' % got[1]})
        if re.fullmatch(r"(bytes=\d+-)?", self.headers.get("Range", "").strip()):   # (to its end: not a part of it)
            making.sent(i)

    def get_replay_video(self, q):
        """/api/replay/video.mp4?folder=&a=&b= and the display settings (video.py): the frames as the page shows them,
        in MP4; &check=1: what it would be, about how large and how long to make. One made at a time, a short one (video.MAX_FRAMES: a
        long one is asked with make); the file is removed once sent."""
        try:
            if q.get("check") == ["1"]:
                i = replay_video(q, most=self.most_frames())
                size, s = making.estimate(q.get("folder", [""])[0], i["frames"], i["width"], i["height"], q.get("codec", ["h264"])[0])
                return self.send_json(200, dict(i, bytes=size, seconds=round(s, 1), room=making.room() >= size))
        except (ValueError, OSError) as e:   # VideoError is a ValueError
            return self.send_json(400 if isinstance(e, video.VideoError) else 404, {"error": str(e)})
        if (self.headers.get("Sec-Fetch-Site") or "") == "cross-site":   # a page of another site cannot make the machine work
            return self.send_json(403, {"error": "from another site"})
        if not video_turn(VIDEO_WAIT_S):   # (a clip takes a few seconds)
            return self.send_json(503, {"error": "another video is being made: try again in a moment"})
        path = None
        try:
            try:   # made under the lock; sent without it (a phone asleep in the middle of the download keeps no lock)
                for old in glob.glob(os.path.join(STATE_DIR, ".video-*.mp4")):   # left by a server killed while sending
                    with contextlib.suppress(OSError):
                        if time.time() - os.path.getmtime(old) > 3600:
                            os.remove(old)
                fd, path = tempfile.mkstemp(dir=STATE_DIR, prefix=".video-", suffix=".mp4")
                os.close(fd)
                info = GATE.run(replay_video, q, path, slot=False)
            except (ValueError, OSError, RuntimeError) as e:
                bad = isinstance(e, video.VideoError) or str(e).startswith("folder not allowed")
                return self.send_json(400 if isinstance(e, video.VideoError) else 404 if bad else 503, {"error": str(e)})
            finally:
                VIDEO_LOCK.release()
            self.send_file(path, "video/mp4", {"Content-Disposition": 'attachment; filename="%s"' % info["name"]})
        finally:
            if path:
                with contextlib.suppress(OSError):
                    os.remove(path)

    def get_replay_video_json(self, q):
        """/api/replay/video.json?(the query of a video)[&place=1]: what is known of the frames of that video (metadata.py), as
        a file with its name; place=1: with the position of the camera, when the night has it."""
        return self.send_made(replay_metadata, q, self.most_frames())

    def get_replay_passage(self, q):
        """/api/replay/passage.json?(the query of a video)[&place=1]: what is known of a passage (metadata.py), a video of it made or not; check=1: whether it
        can be given."""
        return self.send_made(replay_passage, q, self.most_frames())

    def get_replay_labels(self, q):
        """/api/replay/labels.json?folder=[&a=&b=&gen=]: the labels of a passage, or of the whole night, in JSON (metadata.labels_of)."""
        return self.send_made(replay_labels, q)

    def send_made(self, make, *args):
        try:
            with contextlib.nullcontext() if (args[0].get("check") or ["0"])[0] == "1" else META_LOCK:   # (one large answer at a time; a question does not wait)
                name, body = GATE.run(make, *args, slot=False)
        except (ValueError, OSError, RuntimeError) as e:   # VideoError is a ValueError
            return self.send_json(400 if isinstance(e, video.VideoError) else 503 if isinstance(e, RuntimeError) else 404, {"error": str(e)})
        if body is None:
            return self.send_json(200, {"name": name})
        return self.send_bytes(body, "application/json; charset=utf-8", {"Content-Disposition": 'attachment; filename="%s"' % name})

    def get_replay_place(self, q):
        """/api/replay/place?folder=: {known}: whether the night holds the position of its camera (the position itself goes only in a
        file that is asked with it)."""
        try:
            n = get_night(q.get("folder", [""])[0])
            idx = n.look()
            return self.send_json(200, {"known": bool(idx.segs) and metadata.position(n, idx.segs[0].utc0) is not None})
        except (ValueError, OSError) as e:
            return self.send_json(404, {"error": str(e)})

    def get_replay_extract(self, q):
        """/api/replay/extract.zip?folder=&a=&b=&fmt=bin|binz|fits: the frames a..b of a night, their times and labels
        (extract.py); &check=1: what it would be. One made at a time, at the low priority of the videos while a night runs."""
        try:
            if q.get("check") == ["1"]:   # (what would stop it once asked is said now: a download that fails says nothing)
                r = coded_about(q, replay_extract(q, most=None if self.identify()["operator"] else EXTRACT_MAX_BYTES))
                need = zip_need(r, q.get("fmt", [""])[0])
                if making.room() < need:
                    return self.send_json(507, {"error": NO_ROOM % (need / 1e9, max(0, making.room()) / 1e9)})
                return self.send_json(200, dict(r, busy=EXTRACT_LOCK.locked()))
        except (ValueError, OSError) as e:   # DownloadError is a ValueError
            return self.send_json(400 if isinstance(e, extract.DownloadError) else 404, {"error": str(e)})
        if (self.headers.get("Sec-Fetch-Site") or "") == "cross-site":   # a page of another site cannot make the machine work
            return self.send_json(403, {"error": "from another site"})
        if q.get("fmt") == ["mkv"]:   # (longer than a browser waits)
            return self.send_json(400, {"error": "videos of the frames: ask them with /api/replay/make"})
        if not EXTRACT_LOCK.acquire(blocking=False):
            return self.send_json(503, {"error": "another extract is being made: try again in a moment"})
        folder = None
        try:
            try:   # made under the lock; sent without it
                size = replay_extract(q)["bytes"]
                if not extract_room(size):
                    return self.send_json(507, {"error": EXTRACT_ROOM})
                folder = tempfile.mkdtemp(dir=STATE_DIR, prefix=".extract-")
                path = os.path.join(folder, "extract.zip")
                with open(path, "wb") as f:
                    info = GATE.run(replay_extract, q, f, folder, slot=False)
            except (ValueError, OSError, RuntimeError) as e:
                return self.send_json(400 if isinstance(e, extract.DownloadError) else 404 if str(e).startswith("folder not allowed") else 503, {"error": str(e)})
            finally:
                EXTRACT_LOCK.release()
            self.send_file(path, "application/zip", {"Content-Disposition": 'attachment; filename="%s"' % info["name"]})
        finally:
            if folder:
                shutil.rmtree(folder, ignore_errors=True)

    def get_replay_clip(self, q):
        """/api/replay/clip.mp4?folder=&g0=&g1=[&gen=][&part=object&box=x0,y0,x1,y1[&margin=]][&ov=gt,fmdt,time][&dl=1]: the clip of an object
        (review.clip_plan, clips.py), made once then kept. Waits for the one being made; dl=1: as a file to save."""
        if (self.headers.get("Sec-Fetch-Site") or "") == "cross-site":
            return self.send_json(403, {"error": "from another site"})
        try:
            path, name, make = GATE.run(clip_plan, q, slot=False)
            if not clips.played(path):
                if not video_turn(3 * VIDEO_WAIT_S):
                    return self.send_json(503, {"error": "several videos are being made: try again in a moment", "busy": True})
                try:
                    if not clips.played(path):   # (the same one, asked twice)
                        GATE.run(make, slot=False)
                finally:
                    VIDEO_LOCK.release()
        except (ValueError, OSError, RuntimeError) as e:
            return self.send_json(400 if isinstance(e, video.VideoError) else 404 if str(e).startswith("folder not allowed") else 503, {"error": str(e)})
        return self.send_file(path, "video/mp4", {"Content-Disposition": '%s; filename="%s"' % ("attachment" if q.get("dl") == ["1"] else "inline", name)})

    def get_replay_latest(self, q):
        """/api/replay/latest?folder=[&n=12]: the last meteors of a night (review.replay_latest), for Monitor."""
        try:
            return self.send_json(200, GATE.run(replay_latest, q, slot=False))
        except (ValueError, OSError, RuntimeError) as e:
            return self.send_json(404, {"error": str(e)})

    def get_clip(self, q):
        """/api/clip?path=&fmt=web|orig: a meteor clip written by FMDT, only under the folders of the nights
        (review.clip_allowed). web: a copy the browsers can play (review.web_clip); orig: the file as FMDT wrote it."""
        path = q.get("path", [""])[0]
        if not clip_allowed(path):
            return self.send_json(403, {"error": "not allowed"})
        name = os.path.basename(path)
        if q.get("fmt", ["web"])[0] == "orig":  # the file written by FMDT, as is
            return self.send_file(path, "video/mp4", {"Content-Disposition": 'attachment; filename="%s"' % name})
        try:
            web = GATE.run(web_clip, path)
        except (OSError, RuntimeError) as e:
            return self.send_json(500, {"error": str(e)})
        return self.send_file(web, "video/mp4", {"Content-Disposition": 'inline; filename="%s"' % name})

    GET = {
        "/": get_page, "/index.html": get_page,
        "/api/status": get_status, "/api/defaults": get_defaults, "/api/cameras": get_cameras, "/api/preflight": get_preflight,
        "/api/clock": get_clock,
        "/api/machine": get_machine, "/api/storage": get_storage, "/api/machine/checks": get_machine_checks, "/api/machine/net": get_machine_net, "/api/machine/net/scan": get_machine_net_scan,
        "/api/machine/cpu": get_cpu, "/api/machine/cores": get_cores, "/api/machine/timesource": get_timesource, "/api/machine/clock": get_machine_clock,
        "/api/machine/site": get_site, "/api/ageing": get_ageing, "/api/schedule": get_schedule, "/api/schedule/preview": get_schedule_preview,
        "/api/sounds": get_sounds, "/api/log": get_log, "/api/units": get_units, "/api/fmdt/presets": get_fmdt_presets,
        "/api/camera/presets": get_camera_presets,
        "/api/black/measure": get_black_measure, "/api/compress/estimate": get_compress_estimate, "/api/codec/measure": get_codec_measure,
        "/api/frame.png": get_live_frame, "/api/clip": get_clip,
        "/api/replay/sources": get_replay_sources, "/api/replay/progress": get_replay_progress, "/api/paths": get_paths,
        "/api/replay/info": get_replay_info, "/api/replay/frame.png": get_replay_frame, "/api/replay/ready": get_replay_ready, "/api/replay/video.mp4": get_replay_video, "/api/replay/extract.zip": get_replay_extract,
        "/api/replay/video.json": get_replay_video_json, "/api/replay/place": get_replay_place, "/api/replay/passage.json": get_replay_passage, "/api/replay/labels.json": get_replay_labels, "/api/replay/make": get_replay_make, "/api/replay/making": get_replay_making,
        "/api/replay/made": get_replay_made, "/api/replay/unmake": get_replay_unmake,
        "/api/replay/clip.mp4": get_replay_clip, "/api/replay/latest": get_replay_latest,
        "/api/gt": get_gt, "/api/gt/export": get_gt_export,
    }

    def do_GET(self):
        u = urlparse(self.path)
        q = parse_qs(u.query)
        if self.headers.get("Content-Length", "0").strip() != "0" or self.headers.get("Transfer-Encoding"):
            self.close_connection = True   # a body nobody reads here must not be taken for the next request
        try:
            fn = self.GET.get(u.path)
            if fn:
                return fn(self, q)
            if u.path.startswith(("/ui/", "/app/")):   # the components of the page: style sheets and JavaScript modules
                return self.send_static(u.path)
            m = re.match(r"^/api/sounds/([a-z_]+)\.wav$", u.path)
            if m:
                return self.get_sound_wav(m.group(1))
            return self.send_json(404, {"error": "not found"})
        except (ConnectionError, TimeoutError):   # the reader went away, or took nothing for too long
            self.close_connection = True
        except cores.Busy as e:
            return self.send_json(503, {"error": str(e)})
        except Exception as e:  # keep serving whatever happens
            self.close_connection = True
            if self.answered:   # an answer already on its way: an error written after it would be taken for its end
                return None
            return self.send_json(500, {"error": "%s: %s" % (type(e).__name__, e)})

    def do_POST(self):
        u = urlparse(self.path)
        # Another site opened in a browser on the same network must not act here (cross-site request): a form or a
        # simple fetch() of another page cannot send Content-Type application/json, and a browser always says where
        # a POST comes from (Origin). In open mode (no operator password) this is the only protection of the POSTs.
        # (a request refused before its body is read leaves that body on the connection: it is closed with the answer)
        keep, self.close_connection = not self.close_connection and not self.headers.get("Transfer-Encoding"), True
        ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
        origin = self.headers.get("Origin")
        if ctype != "application/json":
            return self.send_json(415, {"error": "a request to the dashboard is sent as application/json"})
        if origin is not None and urlparse(origin).netloc != (self.headers.get("Host") or ""):
            return self.send_json(403, {"error": "this request comes from another site: refused"})
        if not own_host(self.headers.get("Host")):   # a name of another site that points here (DNS rebinding)
            return self.send_json(403, {"error": "this request names another host: refused"})
        try:
            n = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            return self.send_json(400, {"error": "bad Content-Length"})
        if not 0 <= n <= MAX_BODY:   # never read more than this into memory (the largest: a proposal of labels)
            self.close_connection = True
            return self.send_json(413, {"error": "request too large (%d MB at most)" % (MAX_BODY // 1000000)})
        try:
            raw = self.rfile.read(n)
            self.close_connection = not keep or len(raw) < n
            p = json.loads(raw or b"{}")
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
        routes = {"/api/start": start_night, "/api/start/check": check_options_api, "/api/stop": stop_night, "/api/configure": configure_camera, "/api/camera/name": set_camera_name,
                  "/api/preview/start": start_preview, "/api/mount": disks.mount_known,
                  "/api/storage/mount": disks.mount_disk, "/api/storage/unmount": disks.unmount_disk,
                  "/api/storage/disk": disks.set_disk, "/api/storage/folder": disks.set_folder,
                  "/api/disks/speed": diskspeed.measure, "/api/codec/measure": codec.measure,
                  "/api/storage/browse": disks.browse, "/api/storage/timezone": disks.set_time_zone, "/api/storage/mkdir": disks.make_dir,
                  "/api/fmdt/preset": presets.save, "/api/fmdt/preset/delete": presets.delete,
                  "/api/camera/preset": campresets.save, "/api/camera/preset/delete": campresets.delete, "/api/fmdt/apply": apply_fmdt_live,
                  "/api/fmdt/pause": fmdt_pause, "/api/fmdt/retry": fmdt_retry, "/api/keeper/drain": keepleft.drain, "/api/night/end": set_night_end,
                  "/api/gt/save": gt_save, "/api/gt/delete": gt_delete, "/api/gt/undo": gt_undo, "/api/gt/redo": gt_redo, "/api/gt/proposal": gt_proposal, "/api/preview/stop": lambda p: stop_preview(camera=p.get("camera") or None),
                  "/api/machine/indexer": machine.indexer_set, "/api/machine/indexer/flush": machine.indexer_flush,
                  "/api/machine/bt/scan": machine.bt_scan, "/api/machine/bt": machine.bt_action,
                  "/api/machine/audio": machine.audio_set, "/api/machine/timesource": timesource.change, "/api/machine/clock": timesource.set_clock, "/api/machine/cpu": cpu.change,
                  "/api/machine/cores": lambda p: cores.change(p, STATE_DIR),
                  "/api/machine/site": lambda p: site.change(p, checks.GPS.get()), "/api/ageing": ageing.change, "/api/schedule": schedule.create, "/api/schedule/stop": schedule.stop, "/api/schedule/remove": schedule.remove,
                  "/api/machine/net/apply": lambda p: netconf.api_apply(p, self.client_address[0]),
                  "/api/machine/net/confirm": netconf.api_confirm, "/api/machine/net/undo": netconf.api_undo,
                  "/api/machine/net/known": netconf.api_known,
                  "/api/machine/net/order": netconf.api_order,
                  "/api/sounds": sounds.api_set, "/api/sounds/test": sounds.api_test, "/api/sounds/ack": acknowledge}
        fn = routes.get(u.path)
        if not fn:
            return self.send_json(404, {"error": "not found"})
        try:
            code, obj = fn(p)
        except Exception as e:
            code, obj = 500, {"error": "%s: %s" % (type(e).__name__, e)}
        return self.send_json(code, obj)
