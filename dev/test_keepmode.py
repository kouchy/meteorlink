#!/usr/bin/env python3
"""Tests of Keep = Meteors only as Start asks it (meteorlink/campaign/keepmode.py): what the form asks, when the mode
is refused, a folder that holds the other mode. python3 dev/test_keepmode.py"""
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from meteorlink.campaign import keepmode, presets  # noqa: E402
from meteorlink.recording import launches, layout  # noqa: E402

CHECKS = [0, 0]


def check(what, ok, detail=""):
    CHECKS[0] += 1
    CHECKS[1] += not ok
    print("  %s  %s%s" % ("ok  " if ok else "FAIL", what, (" -- " + str(detail)[:400]) if not ok and detail else ""))


def main():
    ask = keepmode.asked
    check("nothing asked, or the full recording: no keeper", ask({}) == (None, None) and ask({"keep": "full"}) == (None, None) and ask({"keep": ""}) == (None, None))
    k, why = ask({"keep": "meteors"})
    check("the meteors only, nothing more given: a margin of 2 s, a buffer of 60 min, holes of 30 s, asked by Start",
          why is None and k == {"mode": "meteors", "margin_s": 2.0, "hole_s": 30.0, "buffer_s": 3600.0, "by": "start"}, (k, why))
    k, why = ask({"keep": "Meteors", "keep_margin_s": "3.5", "keep_buffer_min": 10})
    check("... its own margin and buffer", why is None and (k["margin_s"], k["buffer_s"]) == (3.5, 600.0), (k, why))
    for bad in ({"keep": "auto"}, {"keep": "meteors", "keep_margin_s": -1}, {"keep": "meteors", "keep_margin_s": 61}, {"keep": "meteors", "keep_buffer_min": 4},
                {"keep": "meteors", "keep_buffer_min": 1441}, {"keep": "meteors", "keep_buffer_min": "x"}, {"keep": "meteors", "keep_margin_s": float("nan")},
                {"keep": "meteors", "keep_buffer_min": [5]}):
        k, why = ask(bad)
        check("refused, and why: %r" % (bad,), k is None and why, (k, why))
    check("only a plan Start asked the meteors only of is one: not a witness, not a plan of before without its mark",
          keepmode.by_start({"keep": ask({"keep": "meteors"})[0]}) and not keepmode.by_start({"keep": {"mode": "meteors"}})
          and not keepmode.by_start({"keep": {"mode": "witness", "by": "start"}}) and not keepmode.by_start({}) and not keepmode.by_start({"keep": "meteors"}))

    keep = ask({"keep": "meteors", "keep_buffer_min": 6})[0]
    fm = {"enabled": True, "preset": {"options": "--mtn-no-reg --trk-all"}}
    feats = list(keepmode.FEATURES)
    ref = keepmode.refusal
    check("the conditions hold: not refused", ref(keep, fm, feats, 120) is None and ref(keep, fm, feats, None) is None, ref(keep, fm, feats, 120))
    check("no detection: refused", "detection" in (ref(keep, {"enabled": False}, feats, 120) or "") and "detection" in (ref(keep, None, feats, 120) or ""))
    check("a preset without --trk-all: refused (its other name is taken)",
          "--trk-all" in (ref(keep, {"enabled": True, "preset": {"options": "--mtn-no-reg"}}, feats, 120) or "")
          and ref(keep, {"enabled": True, "preset": {"options": "--track-all"}}, feats, 120) is None
          and "--trk-all" in (ref(keep, {"enabled": True, "preset": {"options": "--trk-allx"}}, feats, 120) or ""))
    check("a driver that does not say it announces its segments, or follows the runs of FMDT: refused",
          "segment_lines" in (ref(keep, fm, ["fmdt_run"], 120) or "") and "fmdt_run" in (ref(keep, fm, None, 120) or ""))
    check("a segment of more than 300 s, a buffer of less than 3 segments: refused",
          "300 s" in (ref(keep, fm, feats, 301) or "") and "3 segments" in (ref(keep, fm, feats, 121) or "") and ref(keep, fm, feats, 120) is None)
    check("a plan written by something else than Start (a buffer too short, a margin out of range, a value that is no number): refused, never an error",
          all(ref(dict(keep, **x), fm, feats, 120) for x in ({"buffer_s": 60}, {"margin_s": 100}, {"margin_s": "x"}, {"hole_s": None}))
          and ref({"mode": "meteors"}, fm, feats, 120))
    shipped = [n for n in os.listdir(os.path.join(ROOT, "presets", "fmdt")) if n.endswith(".json")]
    check("every preset shipped can keep the meteors only (--trk-all): %s" % ", ".join(shipped),
          shipped and all(ref(keep, {"enabled": True, "preset": presets.get(n[:-5])}, feats, 120) is None for n in shipped))

    with tempfile.TemporaryDirectory() as tmp:
        def folder(name, modes=(), segs=0):
            out = os.path.join(tmp, name)
            p = layout.Paths(out, layout.LAYOUT)
            for d in (p.acquisition, p.recording):
                os.makedirs(d)
            open(os.path.join(p.acquisition, launches.LOG), "w").close()
            for n, mode in enumerate(modes, 1):
                launches.write(p.acquisition, {"version": launches.VERSION, "n": n, "launch": "20261212_18%02d00" % n, "mode": mode, "boot_id": "b", "log_size": 0, "index_size": 0}, new=True)
            for i in range(segs):
                open(os.path.join(p.recording, "seg_%04d_20261212_180000.000000.bin" % i), "w").close()
            return out
        mixed = keepmode.mixed
        check("a new folder, or one that is not there: both modes", mixed(folder("new"), "meteors") is None and mixed(folder("new2"), "full") is None
              and mixed(os.path.join(tmp, "nowhere"), "meteors") is None)
        check("a folder of full launches: no launch that keeps only its meteors; a full one more is taken",
              "full recording" in (mixed(folder("full", ["full"]), "meteors") or "") and mixed(folder("full2", ["full", "full"]), "full") is None)
        check("a folder of launches that keep only their meteors: no full launch; one more of its mode is taken",
              "only its meteors" in (mixed(folder("met", ["meteors"]), "full") or "") and mixed(folder("met2", ["meteors", "meteors"]), "meteors") is None)
        check("segments of a version before the launch records: a full recording", "full recording" in (mixed(folder("old", [], segs=2), "meteors") or "")
              and mixed(folder("old2", [], segs=2), "full") is None)
        out = folder("bad", ["meteors"])
        with open(launches.record_path(layout.Paths(out, layout.LAYOUT).acquisition, 2), "w") as f:
            f.write("{half")
        check("a launch record that cannot be read: nothing tells its mode, no launch that removes", mixed(out, "meteors") and True)
    print("%d checks, %d failed" % tuple(CHECKS))
    return 1 if CHECKS[1] else 0


if __name__ == "__main__":
    sys.exit(main())
