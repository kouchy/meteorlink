#!/usr/bin/env python3
"""What "Meteors only" would keep of a night that was recorded in full: a simulation, read only.

    python3 dev/keep_sim.py CAMERA_FOLDER [--margin 2] [--hole 30] [--out REPORT.json]

Plays the decisions of meteorlink/recording/keep.py on a recorded night, from what is in its folder: the segments
and their .csv, the index of FMDT, the logs of each run (the frame files, or frame_logs.logz) and the labels made
by people. NOTHING is written in the night: the report goes to the standard output, and to --out when given, which
is refused inside the folder of the night.

What it tells: the events that would be kept and their size, the labels of class meteor they hold (each one that
is not held whole is listed), the long meteors one by one, the frames FMDT did not examine (short holes, kept;
long ones, which keep their segments until they are analysed again), and where the index of FMDT and the logs do
not agree.

A night that has the records of its launches (acquisition/launch_<n>.json) is read launch by launch from them. A
night of before has none: its launches are then made again from the names of its run folders and the times, as the
Viewer does, and the report says so ("reconstructed"): it tries the choice of the frames, not the proof of which
launch wrote a segment.
"""

import argparse
import bisect
import collections
import datetime as dt
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from meteorlink.recording import fmdtlog, keep, launches, logz, replay  # noqa: E402


def say(text):
    sys.stderr.write(text + "\n")
    sys.stderr.flush()


def iso(t):
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S.%f")[:-3] + "Z" if t is not None else None


class Stored:
    """The frames the segments of one launch hold, by Frame_Index."""

    def __init__(self, night, segs):
        self.notes, self.segs = [], []
        for s in segs:
            night._load_csv(s)
            if not s.fis:
                self.notes.append("%s: no .csv that can be read, its frames are not counted" % s.stem)
                continue
            if len(s.fis) != s.n:
                self.notes.append("%s: %d frames and %d rows in its .csv" % (s.stem, s.n, len(s.fis)))
            try:
                size = 0 if s.gone else os.path.getsize(s.path)
            except OSError:
                size = 0
            self.segs.append((s.fis[0], s.fis[-1], s, size / max(1, s.n)))
        self.segs.sort(key=lambda x: x[0])
        for a, b in zip(self.segs, self.segs[1:]):
            if b[0] <= a[1]:
                self.notes.append("%s and %s hold the same Frame_Index" % (a[2].stem, b[2].stem))
        iv = []
        for _, _, s, _ in self.segs:
            iv.extend(keep.ranges(s.fis))
        self.iv = keep.merge(iv)
        self.firsts = [x[0] for x in self.segs]
        self.fps = next((s.fps for _, _, s, _ in self.segs if s.fps), None) or 25.0

    def where(self, fi):
        """(segment, place in it) of a Frame_Index, None when it is not stored."""
        j = bisect.bisect_right(self.firsts, fi) - 1
        if j < 0:
            return None
        s = self.segs[j][2]
        k = bisect.bisect_left(s.fis, fi)
        return (s, k) if k < len(s.fis) and s.fis[k] == fi else None

    def utc(self, fi):
        w = self.where(fi)
        return w[0].uts[w[1]] if w and w[0].uts is not None and w[1] < len(w[0].uts) else None

    def bytes(self, iv):
        total = 0.0
        for a, b, s, per in self.segs:
            total += per * keep.count(keep.both(iv, [[a, b]]))
        return total


def run_options(d):
    """The options of a run that count, and where they were read."""
    try:
        with open(os.path.join(d, "command.txt"), errors="replace") as f:
            o = fmdtlog.options_of_command(f.read())
        if o:
            return o, "command.txt"
    except OSError:
        pass
    try:
        with open(os.path.join(d, "tracks.txt"), errors="replace") as f:
            o = fmdtlog.options_of_header(f.read(16384))
        if o:
            return o, "what FMDT printed (tracks.txt)"
    except OSError:
        pass
    return None, None


def run_logs(d):
    """The logs of a run, in order: yields (frame, lines). Then .last, .source, .bad are set on the function."""
    run_logs.last, run_logs.source, run_logs.bad = -1, None, None
    log_dir = None
    try:
        with open(os.path.join(d, "log_path.txt")) as f:
            log_dir = f.read().strip()
    except OSError:
        pass
    if log_dir and os.path.isdir(log_dir) and os.path.exists(os.path.join(log_dir, logz.file_name(0))):
        run_logs.source = "frame files"
        frames = sorted(int(m.group(1)) for m in map(logz.FILE_RE.fullmatch, os.listdir(log_dir)) if m)
        run_logs.last = frames[-1] if frames else -1
        for n in frames:
            try:
                with open(os.path.join(log_dir, logz.file_name(n)), errors="replace") as f:
                    yield n, f.read().split("\n")
            except OSError as e:
                run_logs.bad = str(e)
                return
        return
    path = os.path.join(d, logz.NAME)
    if not os.path.isfile(path):
        return
    run_logs.source = "frame_logs.logz"
    try:
        z = logz.Reader(path)
        if not z.complete:
            run_logs.bad = "the packed logs are not closed"
            return
        run_logs.last = max([b[1] + b[2] - 1 for b in z.blocks] or [-1])
        for k in range(len(z.blocks)):
            for n, text in z.block(k):
                yield n, fmdtlog.split_text(text)
    except (logz.LogzError, OSError) as e:
        run_logs.bad = str(e)


def one_run(d, session, stored, fps, out):
    """Reads one run: what keep.states() takes for it, and the tracks kept (in frames of FMDT)."""
    run = int(d.rsplit("_", 1)[1])
    info = {"run": run, "folder": os.path.basename(d), "rows": len(session.fis) if session else 0}
    opts, src = run_options(d)
    info["options"] = dict(opts or {}, read_from=src)
    clean = False
    try:
        with open(os.path.join(d, "tracks.txt"), "rb") as f:
            f.seek(0, os.SEEK_END)
            f.seek(max(0, f.tell() - 4096))
            tail = f.read()
        clean = b"End of the program" in tail or b"Tracks statistics" in tail
    except OSError:
        pass
    info["ended_by_itself"] = clean
    span = session.span() if session else None
    blank = {"fis": [], "blind": [], "problem": None, "span": span, "tail": 0, "pending_from": None}
    why = None
    if opts is None:
        why = "its options cannot be read (no command.txt, nothing printed by FMDT)"
    elif not opts["trk_all"]:
        why = "it was started without --trk-all: a track turned to noise leaves its logs without a word"
    if why:
        info["not_examined"] = why
        return info, blank, [], None
    tracks = keep.RunTracks(opts["trk_ext_o"], opts["trk_meteor_max"])
    n, t0 = 0, time.time()
    for frame, lines in run_logs(d):
        if frame != n:
            break
        tracks.feed(frame, lines)
        n += 1
        if n % 50000 == 0:
            say("    run %d: %d logs read (%.0f s)" % (run, n, time.time() - t0))
    info.update(logs=n, last_log=run_logs.last, logs_from=run_logs.source)
    if run_logs.bad:
        info["not_examined"] = "its logs cannot be read: " + run_logs.bad
        return info, blank, [], None
    tracks.close()
    m, problem = keep.check_run(session, n, run_logs.last, True)
    info.update(frames=m, problem=problem, blind=keep.count(tracks.blind), blind_ranges=len(tracks.blind),
                kept=dict(tracks.kept), let_go=tracks.let_go, seen_again=tracks.again,
                turned={"%s after %d+ frames" % k: v for k, v in sorted(tracks.turned.items())})
    if session and n != len(session.fis):
        info["end"] = ("%d logs after the last row of the index" % (n - len(session.fis)) if n > len(session.fis)
                       else "%d rows of the index after the last log" % (len(session.fis) - n))
    tail = 0 if clean else min(m, int(round(keep.CRASH_TAIL_S * fps)))
    st = {"fis": session.fis[:m] if session else [], "blind": tracks.blind, "problem": problem, "span": span, "tail": tail,
          "pending_from": None}
    info["turned_tracks"] = tracks.turned_tracks
    return info, st, tracks.take(), tracks


def simulate(folder, margin_s=2.0, hole_s=30.0, only=None):
    night = replay.Night(folder)
    night.refresh(max_age=0)
    idx = night.look()
    paths = night._paths().looked()
    rep = {"only": sorted(only) if only else None, "folder": folder, "made": iso(time.time()), "margin_s": margin_s, "hole_s": hole_s, "launches": [], "notes": []}
    told = launches.Launches(paths.acquisition).refresh()
    by_stem = idx.by_stem()
    plan = []   # (name, segments, block, problem of the block)
    if any(e["proven"] for e in told.list):
        rep["launches_from"] = "records"
        recs = [e for e in told.list]
        for i, e in enumerate(recs):
            nxt = recs[i + 1]["record"] if i + 1 < len(recs) else None
            if not e["proven"]:
                rep["notes"].append("launch %d is not proven (%s): nothing of it would be removed" % (e["n"], e["why"]))
                continue
            segs = [idx.segs[j] for name, _ in e["segments"] for j in by_stem.get(name, [])]
            block, problem = keep.launch_block(paths.fmdt_index, e["record"], nxt)
            plan.append((e["record"]["launch"], segs, block, problem))
    else:
        rep["launches_from"] = "reconstructed"
        ls = night.launches(paths)
        try:
            blocks = [b for b in keep.read_index(paths.fmdt_index) if b["rows"]]
        except OSError as e:
            blocks = []
            rep["notes"].append("the index of FMDT cannot be read (%s)" % e)
        utcs = [u for _, u in ls]
        given, by_rank = [None] * len(ls), False
        for b in blocks:   # (as replay.FmdtIndex.blocks_of: the last launch that began before its first row)
            i = bisect.bisect_right(utcs, b["t0"] + 1) - 1 if b["t0"] is not None else -1
            if i < 0 or given[i] is not None:
                by_rank = True
                break
            given[i] = b
        if by_rank:
            rep["notes"].append("the blocks of the index cannot be given to the launches by their times: by rank")
            given = [blocks[i] if i < len(blocks) else None for i in range(len(ls))]
        for i, (name, utc) in enumerate(ls):
            nxt = ls[i + 1][1] if i + 1 < len(ls) else None
            segs = [s for s in idx.segs if s.utc0 >= utc - 1 and (nxt is None or s.utc0 < nxt - 1)]
            plan.append((name, segs, given[i], None))
        owned = {id(s) for _, segs, _, _ in plan for s in segs}
        left = [s.stem for s in idx.segs if id(s) not in owned]
        if left:
            rep["notes"].append("%d segments belong to no launch: %s" % (len(left), ", ".join(left[:5])))
    labels = read_labels(paths.gt_file, rep)
    total = collections.Counter()
    for name, segs, block, bproblem in plan:
        if only and name not in only:
            continue
        say("launch %s: %d segments" % (name, len(segs)))
        st = Stored(night, segs)
        L = {"launch": name, "segments": len(st.segs), "frames": keep.count(st.iv), "notes": list(st.notes), "runs": []}
        rep["launches"].append(L)
        if bproblem:
            L["blocked"] = bproblem
        if block is not None:
            L["index"] = {"rows": block["rows"], "bad_lines": block["bad"], "sessions": len(block["sessions"])}
            for n, s in sorted(block["sessions"].items()):
                if s.broken:
                    L["notes"].append("session %d of the index: %s" % (n, s.broken))
        dirs = sorted((d for d in paths.run_dirs(name) if d.rsplit("_", 1)[1].isdigit()), key=lambda d: int(d.rsplit("_", 1)[1]))
        runs, needs, seen = [], [], set()
        for d in dirs:
            run = int(d.rsplit("_", 1)[1])
            seen.add(run)
            session = block["sessions"].get(run) if block else None
            say("  run %d (%d rows in the index)" % (run, len(session.fis) if session else 0))
            info, state, kept, _ = one_run(d, session, st, st.fps, rep)
            if bproblem:
                state = dict(state, problem=bproblem, span=None)
            runs.append(state)
            L["runs"].append(info)
            m = len(state["fis"])
            for t in info.pop("turned_tracks", []):
                if t["f0"] < m:
                    a = state["fis"][t["f0"]]
                    L.setdefault("turned", []).append({"run": run, "tid": t["tid"], "utc": iso(st.utc(a)), "first": a,
                                                       "meteor_frames": t["meteor_to"] - t["f0"] + 1, "frames": t["f1"] - t["f0"] + 1, "then": t["then"]})
            for t in kept:
                if t["f0"] >= m:
                    info.setdefault("not_placed", []).append(t["tid"])
                    continue
                a, b = state["fis"][t["f0"]], state["fis"][min(t["f1"], m - 1)]
                ref = {"launch": name, "run": run, "tid": t["tid"], "why": t["why"], "first": a, "last": b,
                       "utc": iso(st.utc(a)), "frames": t["seen_to"] - t["f0"] + 1}
                if t["open"]:
                    ref["open_at_end"] = True
                needs.append((a, b, t["why"], ref))
        for n in sorted(set(block["sessions"]) - seen) if block else []:
            L["notes"].append("session %d of the index has no run folder: %d rows, not examined" % (n, len(block["sessions"][n].fis)))
        states = keep.states(st.iv, runs, True)
        short, long_ = keep.split_holes(states[keep.UNEXAMINED], int(round(hole_s * st.fps)))
        for a, b in short:
            needs.append((a, b, keep.HOLE, {"why": keep.HOLE, "first": a, "last": b, "utc": iso(st.utc(a))}))
        ev = keep.events(needs, int(round(margin_s * st.fps)), st.iv)
        kept_iv = keep.merge([[e["first"], e["last"]] for e in ev])
        blocked = keep.merge(long_ + states[keep.UNKNOWN])
        held = [x for x in st.segs if keep.both([[x[0], x[1]]], blocked)]
        L.update(
            states={k: keep.count(v) for k, v in states.items()},
            holes_short={"count": len(short), "frames": keep.count(short)},
            holes_long=[{"first": a, "last": b, "frames": b - a + 1, "seconds": round((b - a + 1) / st.fps, 1), "utc": iso(st.utc(a))}
                        for a, b in long_],
            events={"count": len(ev), "frames": keep.count(keep.both(kept_iv, st.iv)), "bytes": int(st.bytes(kept_iv)),
                    "by_why": dict(collections.Counter(w for e in ev for w in e["why"]))},
            long_meteors=[n[3] for n in needs if n[2] == keep.LONG],
            segments_held={"count": len(held), "bytes": int(sum(x[3] * x[2].n for x in held)),
                           "why": "a long hole or frames of which nothing can be told: kept until analysed again"},
            bytes=int(sum(x[3] * x[2].n for x in st.segs)))
        L["labels"] = cover(labels, name, st, kept_iv, states)
        for k in ("frames", "bytes"):
            total[k] += L[k]
            total["kept_" + k] += L["events"][k]
        total["events"] += len(ev)
        total["held_bytes"] += L["segments_held"]["bytes"]
        for k, v in L["states"].items():
            total[k] += v
    rep["total"] = dict(total)
    rep["labels"] = {"count": len(labels), "skipped": rep.pop("_skipped", 0),
                     "placed_in_no_launch": [{"id": l["id"], "class": l["class"], "time": l["time"]} for l in labels if not l.get("launch")]}
    return rep


def read_labels(path, rep):
    """The labels of the night (read only): each with the segments and places of its first and last frame."""
    try:
        with open(path) as f:
            data = json.load(f)
    except (OSError, ValueError):
        rep["notes"].append("no file of labels that can be read")
        return []
    out = []
    for e in (data.get("entries") if isinstance(data, dict) else None) or []:
        if not isinstance(e, dict) or not e.get("seg_beg"):
            rep["_skipped"] = rep.get("_skipped", 0) + 1   # (a label that names no segment: it cannot be looked for)
            continue
        out.append({"id": e.get("id"), "class": e.get("class"), "seg_beg": launches.stem(e["seg_beg"]), "k_beg": e.get("k_beg"),
                    "seg_end": launches.stem(e.get("seg_end") or e["seg_beg"]), "k_end": e.get("k_end", e.get("k_beg")),
                    "time": e.get("time_beg"), "origin": e.get("origin")})
    return out


def cover(labels, name, st, kept_iv, states):
    """How the labels whose frames are in this launch are held by its events, by class; those of class meteor that
    are not held whole are listed, with the state of their frames."""
    by = {s.stem: s for _, _, s, _ in st.segs}
    out = {"by_class": {}, "meteors_not_whole": []}
    for l in labels:
        a, b = by.get(l["seg_beg"]), by.get(l["seg_end"])
        if a is None or b is None or l.get("launch"):
            continue
        try:
            ka, kb = int(l["k_beg"]), int(l["k_end"])
            if ka < 0 or kb < 0:
                continue
            fa, fb = a.fis[ka], b.fis[kb]
        except (IndexError, TypeError, ValueError):
            continue
        l["launch"] = name
        want = keep.both([[min(fa, fb), max(fa, fb)]], st.iv)
        got = keep.count(keep.both(want, kept_iv))
        c = out["by_class"].setdefault(l["class"], {"labels": 0, "whole": 0, "part": 0, "none": 0})
        c["labels"] += 1
        c["whole" if got == keep.count(want) else "part" if got else "none"] += 1
        if l["class"] == "meteor" and got != keep.count(want):
            out["meteors_not_whole"].append({
                "id": l["id"], "time": l["time"], "frames": keep.count(want), "kept": got, "origin": l["origin"],
                "states": {k: keep.count(keep.both(want, v)) for k, v in states.items() if keep.both(want, v)}})
    return out


def text(rep):
    t, out = rep["total"], []
    gb = lambda b: "%.1f GB" % (b / 1e9)
    out.append("%s (launches: %s; margin %g s, short hole %g s)" % (rep["folder"], rep["launches_from"], rep["margin_s"], rep["hole_s"]))
    out.append("  stored: %d frames, %s" % (t.get("frames", 0), gb(t.get("bytes", 0))))
    out.append("  kept:   %d events, %d frames, %s (%.2f %% of the night)" % (
        t.get("events", 0), t.get("kept_frames", 0), gb(t.get("kept_bytes", 0)), 100.0 * t.get("kept_bytes", 0) / max(1, t.get("bytes", 0))))
    out.append("  held until analysed again (long holes, unknown): %s" % gb(t.get("held_bytes", 0)))
    out.append("  frames: %d examined, %d not examined, %d unknown" % (t.get(keep.EXAMINED, 0), t.get(keep.UNEXAMINED, 0), t.get(keep.UNKNOWN, 0)))
    for L in rep["launches"]:
        out.append("  launch %s: %d segments, %d runs, %d events (%s), %d short holes, %d long holes" % (
            L["launch"], L["segments"], len(L["runs"]), L["events"]["count"],
            ", ".join("%s %d" % kv for kv in sorted(L["events"]["by_why"].items())) or "none", L["holes_short"]["count"], len(L["holes_long"])))
        for c, v in sorted(L["labels"]["by_class"].items(), key=lambda x: str(x[0])):
            out.append("    labels %-15s %4d: %d whole, %d in part, %d not kept" % (c, v["labels"], v["whole"], v["part"], v["none"]))
        for m in L["labels"]["meteors_not_whole"]:
            out.append("      meteor %s at %s: %d of %d frames kept; states %s; origin %s" % (
                m["id"], m["time"], m["kept"], m["frames"], m["states"], json.dumps(m["origin"])))
        short = collections.Counter()
        for r in L["runs"]:
            for k, v in (r.get("turned") or {}).items():
                short[k] += v
        if short:
            out.append("    tracks that stopped being a meteor (not kept): " + ", ".join("%d turned to %s" % (v, k) for k, v in sorted(short.items())))
        for m in L.get("turned", []):
            out.append("    a meteor for %d frames, then %s (not kept): run %d track %d at %s, %d frames in all" % (
                m["meteor_frames"], m["then"], m["run"], m["tid"], m["utc"], m["frames"]))
        for m in L["long_meteors"]:
            out.append("    long meteor: run %d track %d at %s, %d frames" % (m["run"], m["tid"], m["utc"], m["frames"]))
        for r in L["runs"]:
            for k in ("not_examined", "problem", "end"):
                if r.get(k):
                    out.append("    run %d: %s" % (r["run"], r[k]))
            if r.get("blind"):
                out.append("    run %d: %d logs without their table, in %d places" % (r["run"], r["blind"], r["blind_ranges"]))
        for n in L["notes"]:
            out.append("    note: " + n)
    lab = rep["labels"]
    if rep.get("only"):
        out.append("  only the launches asked for were played: the labels of the others are listed as not looked for")
    out.append("  labels: %d in the file, %d looked for in the launches, %d that name no segment, %d whose frames are in no launch" % (
        lab["count"] + lab["skipped"], sum(v["labels"] for L in rep["launches"] for v in L["labels"]["by_class"].values()),
        lab["skipped"], len(lab["placed_in_no_launch"])))
    for l in sorted(lab["placed_in_no_launch"], key=lambda l: l["class"] != "meteor"):
        out.append("    not looked for: %s %s at %s" % (l["class"], l["id"], l["time"]))
    for n in rep["notes"]:
        out.append("  note: " + n)
    return "\n".join(out)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("folder", help="the folder of a camera of a night")
    ap.add_argument("--margin", type=float, default=2.0, help="seconds kept before and after each need (default 2)")
    ap.add_argument("--hole", type=float, default=30.0, help="seconds of frames not examined kept as they are (default 30)")
    ap.add_argument("--launch", action="append", help="only this launch (its name), several times for several")
    ap.add_argument("--out", help="the whole report, as JSON; never inside the folder of the night")
    a = ap.parse_args(argv)
    folder = os.path.realpath(a.folder)
    if not os.path.isdir(folder):
        ap.error("%s is not a folder" % a.folder)
    if a.out:
        out = os.path.realpath(a.out)
        if os.path.commonpath([out, folder]) == folder or os.path.commonpath([out, os.path.dirname(folder)]) == os.path.dirname(folder):
            ap.error("--out is inside the night: the simulation writes nothing there")
        if os.path.exists(out):
            ap.error("%s exists already: nothing is overwritten" % a.out)
    rep = simulate(folder, a.margin, a.hole, a.launch)
    print(text(rep))
    if a.out:
        with open(out, "x") as f:
            json.dump(rep, f, indent=1)
            f.write("\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
