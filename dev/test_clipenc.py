#!/usr/bin/env python3
"""The relay that encodes the clips of FMDT aside (meteorlink/campaign/clipenc/ffmpeg), with a slow stand-in for the
real ffmpeg: FMDT is not kept waiting, the clip is the same, one encoding at a time, a video too long for the memory
goes directly, and anything else than frames on the standard input is the real ffmpeg unchanged.

    python3 dev/test_clipenc.py
"""
import os
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
RELAY = os.path.join(os.path.dirname(HERE), "meteorlink", "campaign", "clipenc", "ffmpeg")
# the "real" ffmpeg: one second of work, then its standard input (or a mark) to the file named last, and a line in a log
FAKE = r'''#!/bin/sh
for a in "$@"; do out="$a"; done
echo "start $(date +%s.%N) $out" >> "$FAKE_LOG"
sleep "${FAKE_SLEEP:-1}"
case " $* " in *" -i - "*) cat > "$out" ;; *) echo "direct $*" > "$out" ;; esac
echo "end $(date +%s.%N) $out" >> "$FAKE_LOG"
exit "${FAKE_RC:-0}"
'''
N = [0, 0]


def check(what, ok, detail=""):
    N[0 if ok else 1] += 1
    print("  %s  %s%s" % ("ok  " if ok else "FAIL", what, "" if ok else " (%s)" % detail))


def wait_for(cond, s=15):
    t0 = time.monotonic()
    while not cond() and time.monotonic() - t0 < s:
        time.sleep(0.05)
    return cond()


def main():
    with tempfile.TemporaryDirectory() as tmp:
        real, spool, log = os.path.join(tmp, "bin"), os.path.join(tmp, "spool"), os.path.join(tmp, "log")
        errs = os.path.join(tmp, "stderr")
        os.makedirs(real)
        os.makedirs(spool)
        with open(os.path.join(real, "ffmpeg"), "w") as f:
            f.write(FAKE)
        os.chmod(os.path.join(real, "ffmpeg"), 0o755)
        base = {"PATH": os.pathsep.join([os.path.dirname(RELAY), real, "/usr/bin", "/bin"]), "FAKE_LOG": log,
                "METEORLINK_CLIP_MEM_MIN": "1"}   # whatever memory this machine has left
        frames = os.urandom(3 << 20)

        def relay(out, env=None, data=frames, args=("-f", "rawvideo", "-i", "-")):
            t0 = time.monotonic()
            with open(errs, "wb") as fe:   # a file, as the error output of FMDT: a pipe would wait for the encoding
                p = subprocess.run([sys.executable, "-IS", RELAY, *args, out], input=data, env=dict(base, **(env or {})),
                                   stderr=fe, timeout=60)
            took = time.monotonic() - t0
            with open(errs) as fe:
                return p.returncode, took, fe.read()

        def content(path):
            try:
                with open(path, "rb") as f:
                    return f.read()
            except OSError:
                return None

        def idle():
            return not [n for n in os.listdir(spool) if n.endswith(".raw")]

        print("1. no spool folder: the real ffmpeg, waited for")
        a = os.path.join(tmp, "a.mp4")
        rc, took, _ = relay(a)
        check("the real ffmpeg did the work, and was waited for", rc == 0 and took >= 1 and content(a) == frames, "%s %.2f" % (rc, took))
        rc, took, _ = relay(a, {"METEORLINK_CLIP_SPOOL": os.path.join(tmp, "nowhere")})
        check("a spool folder that does not exist: the same", rc == 0 and took >= 1, "%s %.2f" % (rc, took))

        print("2. a spool folder: FMDT is not kept waiting")
        env = {"METEORLINK_CLIP_SPOOL": spool}
        b = os.path.join(tmp, "b.mp4")
        rc, took, _ = relay(b, env)
        check("back before the encoding ends", rc == 0 and took < 0.9, "%s %.2f" % (rc, took))
        check("the clip is not there yet, its frames wait", content(b) != frames and not idle())
        check("then the clip holds the very frames", wait_for(lambda: content(b) == frames))
        check("and the spool is empty", wait_for(idle), os.listdir(spool))

        print("3. several clips at once: one encoding at a time")
        open(log, "w").close()
        outs = [os.path.join(tmp, "c%d.mp4" % i) for i in range(3)]
        took = [relay(o, env, data=frames + bytes([i]))[1] for i, o in enumerate(outs)]
        check("none waited for", max(took) < 0.9, took)
        check("the three clips are written, each with its frames",
              wait_for(lambda: all(content(o) == frames + bytes([i]) for i, o in enumerate(outs))) and wait_for(idle))
        with open(log) as f:
            ev = [l.split()[0] for l in f]
        check("never two encodings at the same time", ev == ["start", "end"] * 3, ev)

        print("4. more frames than the memory may hold: encoded directly, nothing lost")
        d = os.path.join(tmp, "d.mp4")
        big = os.urandom(9 << 20)
        rc, took, _ = relay(d, dict(env, METEORLINK_CLIP_SPOOL_MAX=str(4 << 20)), data=big)
        check("waited for, whole, the spool emptied", rc == 0 and took >= 1 and content(d) == big and idle(), "%s %.2f" % (rc, took))
        rc, took, _ = relay(d, dict(env, METEORLINK_CLIP_SPOOL_MAX=str(4 << 20), FAKE_RC="3"), data=big)
        check("the exit code of the real ffmpeg comes back", rc == 3, rc)
        rc, took, _ = relay(d, dict(env, METEORLINK_CLIP_MEM_MIN=str(1 << 60)), data=big)
        if os.path.exists("/proc/meminfo"):
            check("a machine short of memory: the same, nothing kept", rc == 0 and took >= 1 and content(d) == big and idle(), "%s %.2f" % (rc, took))
        full = os.path.join(tmp, "full")
        os.makedirs(full)
        os.chmod(full, 0o500)
        rc, took, err = relay(d, {"METEORLINK_CLIP_SPOOL": full}, data=big)
        os.chmod(full, 0o700)
        if os.geteuid():
            check("a spool folder that cannot be written: said, encoded directly, whole", rc == 0 and took >= 1 and content(d) == big and "encoded directly" in err, "%s %s" % (rc, err))

        print("5. not frames on the standard input: the real ffmpeg, unchanged")
        e = os.path.join(tmp, "e.txt")
        rc, took, _ = relay(e, env, data=b"", args=("-i", "video.mp4", "-f", "rawvideo"))
        check("called with the same arguments, waited for", rc == 0 and took >= 1 and content(e) == ("direct -i video.mp4 -f rawvideo %s\n" % e).encode(), content(e))

        print("6. failures")
        g = os.path.join(tmp, "g.mp4")
        rc, took, _ = relay(g, dict(env, FAKE_RC="2"))
        said = wait_for(idle) and wait_for(lambda: b"ended with code 2" in (content(errs) or b""))
        check("an encoding that fails aside: said on the error output of FMDT, the spool emptied", rc == 0 and said, content(errs))
        rc, took, err = relay(g, dict(env, PATH=os.path.dirname(RELAY)))
        check("no real ffmpeg: said, exit code 127, no loop on itself", rc == 127 and "no ffmpeg" in err, "%s %s" % (rc, err))
    print("\n%d passed, %d failed" % tuple(N))
    return 1 if N[1] else 0


if __name__ == "__main__":
    sys.exit(main())
