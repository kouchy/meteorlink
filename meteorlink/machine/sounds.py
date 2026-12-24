"""Sounds of the dashboard: one bank of sounds, played by the acquisition machine itself (its audio output: Bluetooth
speaker, jack...) and/or by the browsers, as set in the sound mixer (Machine tab).

- Bank: every sound is rendered once to a WAV file (48 kHz mono) in STATE_DIR/sounds; the browsers load the same
  files (/api/sounds/<id>.wav), so the machine and the page play exactly the same sound.
- Player (the machine): an on-demand PipeWire stream (pw-cat reading stdin). It opens with 450 ms of silence (an
  A2DP link that went idle needs ~0.1-0.25 s to wake up, and the speaker then loses the start of the sound, as
  measured with a Bluetooth speaker), mixes the sounds asked for, and closes after 25 s without sound (the speaker
  battery: no permanent stream).
- Events (the machine): a thread reads the dashboard status every 5 s (alerts: new error / warning / reminder before the
  end, error repeated while active and not acknowledged) and the clips folder (fmdt/meteor_clips) of the running night
  every 0.25 s: FMDT creates a clip file as soon as it classifies a track as a meteor, so the sound comes a few tenths of a second
  after FMDT's decision (the page used to see it at its next status poll, 1 to 6 s).

Nothing here touches the acquisition or FMDT; every failure is logged and swallowed.
"""
import base64
import json
import os
import re
import subprocess
import threading
import time
import wave

try:
    import numpy as np
except ImportError:   # no sound without it; everything else of Campaign runs
    np = None

from meteorlink.recording import layout
from meteorlink.core import STATE_DIR

SR = 48000
BANK_DIR = os.path.join(STATE_DIR, "sounds")
SETTINGS_FILE = os.path.join(STATE_DIR, "sounds.json")
HERE = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))   # the folder of the dashboard
BANK_VERSION = "2"   # bump to re-render the WAV files after a change of the synthesis

ROWS = ["meteor", "error", "warning", "reminder"]
DEFAULTS = {
    "master": {"on": True, "volume": 0.8, "night_only": True, "repeat_min": 5},
    "rows": {"meteor": {"on": True, "sound": "chime", "volume": 0.8},
             "error": {"on": True, "sound": "alarm", "volume": 1.0},
             "warning": {"on": True, "sound": "warning", "volume": 0.6},
             "reminder": {"on": True, "sound": "bell", "volume": 0.6}},
}


# ------------------------------------------------------------------------------------------------------------------ #
# Bank of sounds
# ------------------------------------------------------------------------------------------------------------------ #

def _t(d):
    return np.arange(int(SR * d)) / SR


def _place(out, sig, at):
    i = int(at * SR)
    n = min(len(sig), len(out) - i)
    if n > 0:
        out[i:i + n] += sig[:n]


def _chime():   # two rising notes, soft attack and decay (the meteor sound of the page since 12 Dec)
    out = np.zeros(int(SR * 0.5))
    for f, at in ((660, 0), (880, 0.15)):
        t = _t(0.32)
        env = np.where(t < 0.02, t / 0.02, np.exp(np.log(0.001) * (t - 0.02) / 0.28))
        _place(out, env * np.sin(2 * np.pi * f * t), at)
    return out


def _lowpass(x, fc):
    X = np.fft.rfft(x)
    f = np.fft.rfftfreq(len(x), 1 / SR)
    return np.fft.irfft(X / np.sqrt(1 + (f / fc) ** 4), len(x))   # 2nd-order Butterworth magnitude


def _cucaracha_horn():   # the car horn: G G G C E, twice, two detuned brassy voices
    G4, C5, E5 = 392, 523.25, 659.25
    phrase = [(G4, .13), (G4, .13), (G4, .13), (C5, .32), (E5, .36)]
    notes = phrase + [(0, .18)] + phrase
    out = np.zeros(int(SR * (sum(d + .02 for _, d in notes) + .1)))
    at = 0.0
    for f, d in notes:
        if f:
            t = _t(d)
            env = np.clip(np.minimum(t / 0.01, (d - t) / 0.03), 0, 1)
            for det in (1, 1.006):
                _place(out, env * np.sign(np.sin(2 * np.pi * f * det * t)), at)
        at += d + .02
    return _lowpass(out, 2400)


def _trumpet(f, d, amp=1.0):
    """One trumpet-like note: harmonics of a brass tone, soft attack, a vibrato that comes in on the long notes."""
    t = _t(d)
    vib = 1 + 0.006 * np.clip((t - 0.14) / 0.15, 0, 1) * np.sin(2 * np.pi * 5.6 * t)
    ph = 2 * np.pi * np.cumsum(f * vib) / SR
    harm = (1, .85, .7, .5, .36, .25, .17, .11, .07, .04)
    x = sum(a * np.sin((n + 1) * ph) for n, a in enumerate(harm) if f * (n + 1) < 9000)
    env = np.clip(np.minimum(t / 0.022, (d - t) / 0.045), 0, 1) * (0.82 + 0.18 * np.exp(-t / 0.09))
    return amp * env * x


def _pluck(f, d=0.5):   # a soft plucked bass note (guitarron)
    t = _t(d)
    return np.exp(-t / 0.16) * np.clip(t / 0.004, 0, 1) * (np.sin(2 * np.pi * f * t) + 0.4 * np.sin(4 * np.pi * f * t))


def _cucaracha():
    """The whole chorus of La Cucaracha (traditional), about 7 s: two trumpets in harmony (the second one lower and
    softer), a plucked bass on the beats, a little room. e: one eighth note."""
    e = 0.125
    N = {"E4": 329.63, "F4": 349.23, "G4": 392.0, "A4": 440.0, "B4": 493.88, "C5": 523.25, "D5": 587.33,
         "E5": 659.25, "F5": 698.46, "G5": 783.99, "A5": 880.0}
    p1 = [("G4", "E4", 1), ("G4", "E4", 1), ("G4", "E4", 1), ("C5", "G4", 3), ("E5", "C5", 2)]        # la cu-ca-ra-cha
    p3 = [("C5", "A4", 1), ("C5", "A4", 1), ("B4", "G4", 1), ("B4", "G4", 1), ("A4", "F4", 1), ("A4", "F4", 1), ("G4", "E4", 4)]
    p4 = [("G4", "D5", 1), ("G4", "D5", 1), ("G4", "D5", 1), ("B4", "G4", 3), ("D5", "B4", 2)]        # por-que no tie-ne
    p5 = [("G5", "E5", 1), ("A5", "F5", 1), ("G5", "E5", 1), ("F5", "D5", 1), ("E5", "C5", 1), ("D5", "B4", 1), ("C5", "E4", 5)]
    notes = p1 + p1 + p3 + p4 + p4 + p5
    total = sum(n for _, _, n in notes)
    out = np.zeros(int(SR * (total * e + 0.7)))
    at = 0
    for lead, second, n in notes:
        d = n * e - (0.02 if n == 1 else 0.035)   # repeated notes are tongued: a short gap between them
        _place(out, _trumpet(N[lead], d), at * e)
        f2 = N[second] / (2 if N[second] > N[lead] else 1)   # the second trumpet always under the lead
        _place(out, _trumpet(f2, d, 0.5), at * e)
        at += n
    # bass: root and fifth, alternately, every two beats; C major, then G for "porque no tiene...", back to C at the end
    C3, G3, D3 = 130.81, 196.0, 146.83
    for k, b in enumerate(range(3, total, 4)):   # the first beat is on the 4th eighth (three pickup notes)
        chord_g = 29 <= b < 51
        f = (G3, D3)[k % 2] if chord_g else (C3, G3)[k % 2]
        _place(out, 2.2 * _pluck(f), b * e)
    _place(out, 2.2 * _pluck(C3, 0.8), (total - 5) * e)
    out = _lowpass(out, 5200)
    wet = np.zeros(len(out))
    for delay, g in ((0.043, 0.22), (0.079, 0.16), (0.127, 0.11), (0.211, 0.07)):   # a little room
        _place(wet, g * out, delay)
    return out + _lowpass(wet, 3000)


def _duck():   # "single quack from a duck" by Mikes-MultiMedia (freesound 418509, CC0), played twice: "coin coin"
    with open(os.path.join(HERE, "static", "app", "sounds.js")) as f:
        m = re.search(r"DUCK_MP3 = 'data:audio/mpeg;base64,([A-Za-z0-9+/=]+)'", f.read())
    p = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", "pipe:0", "-f", "f32le", "-ac", "1", "-ar", str(SR), "pipe:1"],
                       input=base64.b64decode(m.group(1)), stdout=subprocess.PIPE, timeout=20, check=True)
    q = np.frombuffer(p.stdout, dtype="<f4").astype(float)
    out = np.zeros(len(q) + int(SR * 0.45))
    _place(out, q, 0)
    _place(out, q, 0.45)
    return out


def _beeps():   # three short low beeps (the "alarm on new errors" of the page until 15 Dec)
    out = np.zeros(int(SR * 0.65))
    for at in (0, 0.22, 0.44):
        t = _t(0.16)
        env = np.minimum(t / 0.02, (0.16 - t) / 0.14).clip(0, 1)
        tri = 2 / np.pi * np.arcsin(np.sin(2 * np.pi * 440 * t))
        _place(out, env * tri, at)
    return out


def _alarm():   # error: a two-tone alarm on a tritone (880 / 622 Hz), three times: urgent, never mistaken for a meteor
    out = np.zeros(int(SR * 1.35))
    for k in range(6):
        f, d = (880, 622)[k % 2], 0.19
        t = _t(d)
        env = np.minimum(np.minimum(t / 0.008, (d - t) / 0.02), 1).clip(0, 1)
        tone = np.sin(2 * np.pi * f * t) + 0.35 * np.sin(2 * np.pi * 3 * f * t) + 0.15 * np.sin(2 * np.pi * 5 * f * t)
        _place(out, env * tone, k * 0.22)
    return out


def _warning():   # warning: two soft falling notes
    out = np.zeros(int(SR * 0.8))
    for f, at in ((784, 0), (587, 0.28)):
        t = _t(0.45)
        env = np.where(t < 0.015, t / 0.015, np.exp(-(t - 0.015) / 0.12))
        _place(out, env * (np.sin(2 * np.pi * f * t) + 0.2 * np.sin(4 * np.pi * f * t)), at)
    return out


def _bell():   # reminder: one soft bell strike
    t = _t(1.6)
    env = np.where(t < 0.004, t / 0.004, 1.0)
    s = sum(a * np.exp(-t / tau) * np.sin(2 * np.pi * 1046.5 * r * t)
            for r, a, tau in ((1, 1, 0.7), (2.76, 0.45, 0.3), (5.4, 0.25, 0.12)))
    return env * s


CATALOG = [  # id, label, player (rendered to WAV), peak (relative loudness before the mixer volumes)
    ("chime", "chime", _chime, 0.6),
    ("duck", "duck (coin coin)", _duck, 0.8),
    ("cucaracha", "La Cucaracha (trumpets, 7 s)", _cucaracha, 0.6),
    ("cucaracha_horn", "La Cucaracha car horn (short)", _cucaracha_horn, 0.55),
    ("alarm", "alarm (two tones, urgent)", _alarm, 0.9),
    ("beeps", "three low beeps", _beeps, 0.6),
    ("warning", "two soft falling notes", _warning, 0.5),
    ("bell", "soft bell", _bell, 0.5),
]
BANK = {}   # id -> float32 numpy array
BANK_LOCK = threading.Lock()


def wav_path(sid):
    return os.path.join(BANK_DIR, sid + ".wav")


def build_bank():
    """Render the sounds that are missing (or of an older version) and load them all."""
    if np is None:
        print("no sound: numpy is not installed (package python3-numpy)", flush=True)
        return
    os.makedirs(BANK_DIR, exist_ok=True)
    vfile = os.path.join(BANK_DIR, "version")
    try:
        with open(vfile) as f:
            old = f.read().strip() != BANK_VERSION
    except OSError:
        old = True
    for sid, _, fn, peak in CATALOG:
        p = wav_path(sid)
        if old or not os.path.exists(p):
            try:
                x = fn()
                x = x / (np.max(np.abs(x)) or 1) * peak
                with wave.open(p + ".tmp", "wb") as w:
                    w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
                    w.writeframes((x * 32767).astype("<i2").tobytes())
                os.replace(p + ".tmp", p)
            except Exception as e:
                print("sound %s not rendered: %s" % (sid, e), flush=True)
                continue
        try:
            with wave.open(p) as w:
                a = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2").astype(np.float32) / 32767
            with BANK_LOCK:
                BANK[sid] = a
        except (OSError, wave.Error, EOFError) as e:
            print("sound %s not loaded: %s" % (sid, e), flush=True)
    with open(vfile, "w") as f:
        f.write(BANK_VERSION)


def catalog():
    with BANK_LOCK:
        return [{"id": sid, "label": lbl, "dur": round(len(BANK[sid]) / SR, 2)} for sid, lbl, _, _ in CATALOG if sid in BANK]


def wav_bytes(sid):
    if sid not in dict((c[0], 1) for c in CATALOG):
        return None
    try:
        with open(wav_path(sid), "rb") as f:
            return f.read()
    except OSError:
        return None


# ------------------------------------------------------------------------------------------------------------------ #
# Player: on-demand PipeWire stream with a wake-up pre-roll
# ------------------------------------------------------------------------------------------------------------------ #

class Player:
    PREROLL = 0.45     # s of silence first: wakes an idle A2DP link without losing the start of the sound
    KEEP_OPEN = 25.0   # s without sound before the stream closes (bursts of meteors stay instant)
    LEAD = 0.10        # s written ahead of the real time
    CHUNK = 960        # 20 ms

    def __init__(self):
        self.lock = threading.Lock()
        self.cv = threading.Condition(self.lock)
        self.queue = []       # [samples, start time (monotonic)] waiting for the stream
        self.active = []      # [samples, start sample in the stream]
        self.proc = None
        self.t0 = self.written = self.last_sound = 0
        self.last_request = time.monotonic()   # last sound or keep-awake signal sent to the output
        self.error = self.said = None          # said: the last error printed, not printed again until a sound is played
        threading.Thread(target=self._loop, daemon=True).start()

    def play(self, sid, gain=1.0, delay=0.0):
        with BANK_LOCK:
            x = BANK.get(sid)
        if x is None or gain <= 0:
            return False
        self.play_samples(x * float(min(gain, 1.5)), delay)
        return True

    def play_samples(self, x, delay=0.0):
        with self.cv:
            self.queue.append([x, time.monotonic() + delay])
            self.last_request = time.monotonic()
            self.cv.notify()

    def state(self):
        with self.lock:
            return {"open": self.proc is not None, "playing": len(self.active) + len(self.queue), "error": self.error}

    def _open(self):
        self.proc = subprocess.Popen(
            ["pw-cat", "--playback", "--raw", "--rate", str(SR), "--channels", "1", "--format", "f32",
             "--media-category", "Playback", "--media-role", "Notification", "-"],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, start_new_session=True)
        self.t0, self.written = time.monotonic(), 0
        self.last_sound = self.t0

    def _close(self):
        p, self.proc = self.proc, None
        try:
            p.stdin.close()
            p.wait(timeout=3)
        except Exception:
            try:
                p.kill()
            except Exception:
                pass

    def _loop(self):
        while True:
            try:
                with self.cv:
                    while not self.queue and not self.active and self.proc is None:
                        self.cv.wait()
                    if self.proc is None:
                        self._open()
                    now = time.monotonic()
                    for x, at in self.queue:   # place each new sound in the stream: never before the pre-roll
                        pos = max(self.written, int(self.PREROLL * SR), int((at - self.t0) * SR))
                        self.active.append([x, pos])
                    self.queue = []
                    target = int((now - self.t0 + self.LEAD) * SR)
                    bufs = []
                    while self.written < target:
                        buf = np.zeros(self.CHUNK, dtype=np.float32)
                        a, b = self.written, self.written + self.CHUNK
                        keep = []
                        for x, pos in self.active:
                            lo, hi = max(a, pos), min(b, pos + len(x))
                            if lo < hi:
                                buf[lo - a:hi - a] += x[lo - pos:hi - pos]
                            if pos + len(x) > b:
                                keep.append([x, pos])
                        if len(keep) < len(self.active) or keep:
                            self.last_sound = now
                        self.active = keep
                        bufs.append(np.clip(buf, -1, 1))
                        self.written = b
                    idle = not self.active and not self.queue and now - self.last_sound > self.KEEP_OPEN
                    proc = self.proc
                if bufs:
                    proc.stdin.write(np.concatenate(bufs).astype("<f4").tobytes())
                    proc.stdin.flush()
                if idle:
                    with self.lock:
                        self._close()
                    continue
                if proc.poll() is not None:
                    raise BrokenPipeError((proc.stderr.read() or b"").decode(errors="replace").strip()[:200] or "pw-cat ended")
                self.error = None
                if self.written > SR:   # a second went through: the output works
                    self.said = None
                time.sleep(0.02)
            except Exception as e:
                self.error = "pw-cat not found (Ubuntu, Debian: package pipewire-bin): this machine plays no sound" \
                    if isinstance(e, FileNotFoundError) else "%s: %s" % (type(e).__name__, e)
                if self.error != self.said:
                    print("sound player:", self.error, flush=True)
                    self.said = self.error
                with self.lock:
                    if self.proc is not None:
                        self._close()
                    self.queue, self.active = [], []   # these sounds are lost: tried again with the next one only
                time.sleep(1)


# ------------------------------------------------------------------------------------------------------------------ #
# Settings (the column of the mixer played by the machine; the browser columns are stored in each browser)
# ------------------------------------------------------------------------------------------------------------------ #

SET_LOCK = threading.Lock()


def load_settings():
    s = json.loads(json.dumps(DEFAULTS))
    try:
        with open(SETTINGS_FILE) as f:
            d = json.load(f)
        s["master"].update({k: v for k, v in (d.get("master") or {}).items() if k in s["master"]})
        for r in ROWS:
            s["rows"][r].update({k: v for k, v in ((d.get("rows") or {}).get(r) or {}).items() if k in s["rows"][r]})
    except (OSError, ValueError):
        pass
    return s


def save_settings(p):
    """Partial update: {"master": {...}, "rows": {"meteor": {...}}}; values checked."""
    ids = {c[0] for c in CATALOG}
    with SET_LOCK:
        s = load_settings()
        for k, v in (p.get("master") or {}).items():
            if k in ("on", "night_only"):
                s["master"][k] = bool(v)
            elif k == "volume":
                s["master"][k] = max(0.0, min(1.0, float(v)))
            elif k == "repeat_min":
                s["master"][k] = max(0, min(120, int(v)))
        for r, d in (p.get("rows") or {}).items():
            if r not in ROWS:
                continue
            for k, v in d.items():
                if k == "on":
                    s["rows"][r][k] = bool(v)
                elif k == "volume":
                    s["rows"][r][k] = max(0.0, min(1.0, float(v)))
                elif k == "sound" and v in ids:
                    s["rows"][r][k] = v
        os.makedirs(STATE_DIR, exist_ok=True)
        with open(SETTINGS_FILE + ".tmp", "w") as f:
            json.dump(s, f, indent=1)
        os.replace(SETTINGS_FILE + ".tmp", SETTINGS_FILE)
    return s


# ------------------------------------------------------------------------------------------------------------------ #
# Events played by the machine
# ------------------------------------------------------------------------------------------------------------------ #

PLAYER = None
status_fn = None   # set by campaign.py: build_status
EV = {"lock": threading.Lock(), "keys": None, "err_last": {}, "acked": set(), "running": False, "out": None,
      "clips": None, "log": []}


def _log(msg):
    with EV["lock"]:
        EV["log"] = (EV["log"] + [{"t": time.time(), "msg": msg}])[-30:]


def row_of(a):
    if (a.get("key") or "").startswith("end-soon"):
        return "reminder"
    return {"error": "error", "warn": "warning"}.get(a.get("level"))


FIRE_UNTIL = {}   # row -> monotonic time when its sounds already sent to the player end
FIRE_LOCK = threading.Lock()


def fire(row, n=1, why=""):
    """Play the sound of a mixer row on the machine, if its settings say so."""
    s = load_settings()
    m, r = s["master"], s["rows"][row]
    if not (m["on"] and r["on"]) or (m["night_only"] and not EV["running"]):
        return
    dur = len(BANK.get(r["sound"], [])) / SR
    # The meteor sounds never overlap one another (the other rows are played at once: an alarm is heard over a tune and
    # is never late). A long sound (a tune) is played once, whatever the number of events, and nothing is added while it
    # plays; short sounds follow one another, 5 per call, after the end of the previous call.
    now = time.monotonic()
    with FIRE_LOCK:
        wait = max(0.0, FIRE_UNTIL.get(row, 0) - now)
        if row != "meteor":   # errors, warnings, reminders: at once, as before (never late, never dropped)
            k, skip, wait = (min(n, 5) if dur <= 3 else 1), False, 0.0
        elif dur > 3:
            k, skip = 1, wait > 0
        else:
            k, skip = min(n, 5), wait > 5 * (dur + 0.15)
        if not skip:
            if dur > 3:
                wait = 0.0
            FIRE_UNTIL[row] = now + wait + k * (dur + 0.15)
    if skip:
        _log("%s%s: not played, the previous one is still playing" % (row, " ×%d" % n if n > 1 else ""))
        return
    for i in range(k):
        PLAYER.play(r["sound"], m["volume"] * r["volume"], delay=wait + i * (dur + 0.15))
    _log("%s%s%s" % (row, " ×%d" % n if n > 1 else "", ": " + why if why else ""))


def acknowledge(p=None):
    """The operator has seen the errors (bell opened, or the mixer button): no repeat for them."""
    with EV["lock"]:
        EV["acked"] = set(EV["err_last"])
    return 200, {"ok": True, "acked": sorted(EV["acked"])}


def _status_loop():
    while True:
        try:
            st = status_fn()
            nights = [b.get("night") or {} for b in st.get("cameras") or []] or [st.get("night") or {}]
            alerts = [a for a in st.get("alerts") or [] if a.get("key")]
            cur = {a["key"]: a for a in alerts}
            EV["outs"] = [n["out"] for n in nights if n.get("running") and n.get("out")]   # every camera that records
            EV["out"] = EV["outs"][0] if EV["outs"] else None
            # "only during a night": a night that failed and is not acknowledged yet still counts (its alarm is heard)
            EV["running"] = bool(EV["outs"]) or any(
                k.startswith("night-failed|") and a.get("level") == "error" for k, a in cur.items())
            now = time.time()
            if EV["keys"] is None:   # dashboard start: what is already there is the baseline (no burst of sounds)
                EV["keys"] = set(cur)
                with EV["lock"]:
                    EV["err_last"] = {k: now for k, a in cur.items() if a.get("level") == "error"}
                # ...except a failure of the night not acknowledged yet: raised again when Campaign comes back
                failed = [a for k, a in cur.items() if k.startswith("night-failed|") and a.get("level") == "error"]
                if failed:
                    fire("error", why="not acknowledged: " + failed[0].get("msg", "")[:60])
            else:
                group = lambda k: k.split("|")[0] + (("@" + k.rsplit("@", 1)[1]) if "|" in k and "@" in k else "")   # per camera
                old_groups = {group(k) for k in EV["keys"]}
                for k in set(cur) - EV["keys"]:
                    a, row = cur[k], row_of(cur[k])
                    # a new step of a known alert (disk left 3 h -> 2 h) sounds only if it gets worse to an error
                    if row and (group(k) not in old_groups or row == "error" or row == "reminder"):
                        fire(row, why=a.get("msg", "")[:80])
                    if a.get("level") == "error":
                        with EV["lock"]:
                            EV["err_last"][k] = now
                EV["keys"] = set(cur)
                rep = load_settings()["master"]["repeat_min"]
                with EV["lock"]:
                    EV["err_last"] = {k: t for k, t in EV["err_last"].items() if k in cur}
                    EV["acked"] &= set(EV["err_last"])
                    due = [k for k, t in EV["err_last"].items() if rep and k not in EV["acked"] and now - t >= rep * 60]
                    for k in due:
                        EV["err_last"][k] = now
                if due:
                    fire("error", why="still active (not acknowledged): " + cur[due[0]].get("msg", "")[:60])
        except Exception as e:
            print("sound events:", e, flush=True)
        time.sleep(5)


COUNTS = {}   # night folder -> {run: meteors FMDT counted}, for the nights without clips


def _clip_loop():
    while True:
        try:
            outs = list(EV.get("outs") or [])
            seen = EV["clips"] if isinstance(EV["clips"], dict) else {}
            seen = {o: v for o, v in seen.items() if o in outs}
            for out in outs:   # the clips of every camera that records
                d = layout.Paths(out).clips
                try:
                    names = {e.name for e in os.scandir(d) if e.name.endswith(".mp4")}
                except OSError:
                    names = set()
                if out not in seen:
                    seen[out] = names   # night start / dashboard start: baseline
                else:
                    new = names - seen[out]
                    if new:
                        seen[out] = names
                        fire("meteor", n=len(new), why=", ".join(sorted(new))[:100])
                # a night that writes no clip: the meteors FMDT counts in each run. The count goes down when FMDT
                # takes a meteor back, and the next one sounds all the same
                counts = layout.meteors_without_clips(out)
                was = COUNTS.get(out)
                COUNTS[out] = counts
                if was is not None:
                    more = sum(max(0, c - was.get(run, 0)) for run, c in counts.items())
                    if more:
                        fire("meteor", n=more, why="%d meteor(s) counted by FMDT" % more)
            for o in [o for o in COUNTS if o not in outs]:
                del COUNTS[o]
            EV["clips"] = seen or None
        except Exception as e:
            print("sound clips:", e, flush=True)
        time.sleep(0.25)


def api_get():
    with EV["lock"]:
        log = list(EV["log"])
        acked = sorted(EV["acked"])
        errs = sorted(EV["err_last"])
    return {"settings": load_settings(), "catalog": catalog(), "player": PLAYER.state() if PLAYER else None,
            "why_none": "numpy is not installed on this machine (package python3-numpy): no sound, here or in the browsers" if np is None else "",
            "events": log, "errors_active": errs, "acked": acked, "night_running": EV["running"]}


def api_set(p):
    return 200, dict(api_get(), settings=save_settings(p))


def api_test(p):
    """Play a sound on the machine now, whatever the settings (the ▶ buttons of the mixer)."""
    sid = p.get("sound")
    vol = max(0.0, min(1.0, float(p.get("volume", 1.0))))
    m = load_settings()["master"]
    ok = PLAYER.play(sid, vol * m["volume"])
    return (200, {"ok": True}) if ok else (404, {"error": "no such sound: %s" % sid})


# Keep-awake: a Bluetooth speaker on battery switches itself off after a while without audio, and nothing can
# switch it on again remotely. A signal nobody hears is sent when no sound was played for the chosen period.
keep_awake_period = lambda: 0      # s between two signals, 0 = off (set by campaign.py from the Machine tab)
keep_awake_wanted = lambda: False  # True when the current output is a speaker that needs it
KEEP_AWAKE = {"last": None, "count": 0}


def _keep_awake_signal():
    """2 s of a 20 Hz tone at -40 dBFS: real audio for the speaker (digital silence may not count as activity),
    far below what a small speaker can reproduce or an ear can hear at that level."""
    t = _t(2.0)
    env = np.minimum(1.0, np.minimum(t, t[-1] - t) / 0.25)
    return (0.01 * np.sin(2 * np.pi * 20 * t) * env).astype(np.float32)


def _keep_awake_loop():
    sig = _keep_awake_signal()
    while True:
        time.sleep(5)
        try:
            period = keep_awake_period()
            if period > 0 and time.monotonic() - PLAYER.last_request >= period and keep_awake_wanted():
                PLAYER.play_samples(sig)
                KEEP_AWAKE["last"], KEEP_AWAKE["count"] = time.time(), KEEP_AWAKE["count"] + 1
        except Exception as e:
            print("keep-awake:", e, flush=True)


def start():
    global PLAYER
    PLAYER = Player()
    if np is not None:
        threading.Thread(target=_keep_awake_loop, daemon=True).start()

    def init():
        build_bank()
        threading.Thread(target=_status_loop, daemon=True).start()
        threading.Thread(target=_clip_loop, daemon=True).start()
    threading.Thread(target=init, daemon=True).start()
