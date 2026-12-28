"""What FMDT writes for each frame and for each run, read the same way by everyone.

FMDT writes one text per frame when it is given --log-path (00000.txt, ...; packed in frame_logs.logz once the run
has ended, logz.py): the objects of the frame before and of this frame (RoIs: the track each one belongs to, the type
of that track AT THIS FRAME, its centre, its surface), then which object of the frame before each one follows
(associations). During a run this is the only source: the final tables (tracks.txt) come when the run ends, and
never when FMDT is killed.

Who reads them: the reader of a night (replay.FrameLogReader: the tracks of the Viewer) and what decides which
frames of a night are kept (keep.py). Both must read the same thing from the same text, so the reading is here.

Standard library only.
"""

import re
import shlex

# The options of FMDT that change what the logs of a run mean, with the other names FMDT takes for them and what
# it uses when they are not given (fmdt/src/mains: detect_opt_no_fail.c, the program the nights run). When a command
# gives several names of one option, FMDT takes the LAST name of its list that is given, and of one name given
# twice the first (fmdt/src/common/args.c).
OPTIONS = {
    "trk_ext_o": (("--trk-ext-o", "--extrapol-order"), 3),          # frames a lost track is still followed
    "trk_meteor_max": (("--trk-meteor-max", "--fra-meteor-max"), 100),   # a meteor of that many frames becomes noise
    "cca_roi_max2": (("--cca-roi-max2",), 400),                     # objects in a frame beyond which FMDT lets go
}
FLAGS = {"trk_all": ("--trk-all", "--track-all")}   # every track is written, not only the meteors
COUNT_RE = re.compile(r"\[(\d+)\]")   # "# Frame n°00300 (t) -- Regions of interest (RoI) [3]:"
HEADER_NAMES = {"trk_ext_o": "trk-ext-o", "trk_meteor_max": "trk-meteor-max", "cca_roi_max2": "cca-roi-max2",
                "trk_all": "trk-all"}


def parse_frame(lines):
    """The log of one frame t: (rois, assoc, table).
    rois: {id of the RoI: (track id or 0, type of the track, x, y, surface, magnitude or None)} of frame t;
    assoc: {id of the RoI at t: id of the RoI at t-1 it follows}; table: the text holds the WHOLE table of the objects
    of frame t, as many as its title announces. A log without it says nothing of what FMDT saw in that frame: FMDT
    writes an empty log when it finds too many objects, and a log cut short (FMDT killed, a full disk: it does not
    check its writes) has a title and not all its lines. (A log cut just after its last object has its table and
    not its associations: a track named at that frame is then followed back less far, a few frames at most.)"""
    section, rois, assoc, said = None, {}, {}, None
    for line in lines:
        if line.startswith("# Frame n"):
            section = "t" if ("(t)" in line and "(t-1)" not in line) else None
            if section == "t":
                m = COUNT_RE.search(line, line.find("(t)"))
                said = int(m.group(1)) if m and len(m.group(1)) < 10 else -1
            continue
        if line.startswith("# Associations"):
            section = "assoc"
            continue
        if line.startswith("# Motion") or line.startswith("# Tracks"):
            section = None
            continue
        if not section or line.startswith("#") or not line.strip():
            continue
        parts = line.split("||")
        try:
            if section == "t" and len(parts) >= 5:
                rid = int(parts[0])
                tid_s, typ = [x.strip() for x in parts[1].split("|")[:2]]
                cx, cy = [float(x) for x in parts[4].split("|")[:2]]
                surf = int(parts[3].split("|")[0])
                try:   # "-" when FMDT does not compute it
                    mag = float(parts[5]) if len(parts) > 5 else None
                except ValueError:
                    mag = None
                rois[rid] = (int(tid_s) if tid_s.isdigit() else 0, typ, cx, cy, surf, mag)
            elif section == "assoc" and len(parts) >= 2:
                prev, cur = [int(x) for x in parts[0].split("|")[:2]]
                assoc[cur] = prev
        except (ValueError, IndexError):
            continue
    return rois, assoc, said is not None and said == len(rois)


def split_text(text):
    """The lines of the log of a frame from its bytes, as they are when the file is read as text."""
    return text.decode("utf-8", "replace").replace("\r\n", "\n").replace("\r", "\n").split("\n")


def options_of_command(text):
    """The options that count, from the command line of a run (its command.txt, written by the night runner before
    it starts FMDT): {"trk_ext_o", "trk_meteor_max", "cca_roi_max2", "trk_all"}. None when the text is not a
    command of FMDT that can be read (then nothing is known of the run: never the defaults)."""
    try:
        words = shlex.split(text)
    except ValueError:
        return None
    if not words:
        return None
    out = {}
    for key, (names, default) in OPTIONS.items():
        out[key] = default
        for name in names:   # (each name in its turn, the last one given wins; of a name given twice, the first)
            if name in words:
                try:
                    out[key] = int(words[words.index(name) + 1])
                except (IndexError, ValueError):
                    return None
    for key, names in FLAGS.items():
        out[key] = any(w in names for w in words)
    return out


def options_of_header(text):
    """The same, from what FMDT prints when it starts (the head of tracks.txt: "#  * trk-ext-o        = 3"): what
    the run really used. For the runs that have no command.txt (the nights of before it was written). None when a
    value is missing: nothing is guessed."""
    seen = {}
    for line in text.split("\n"):
        if not line.startswith("#  * "):
            if seen and not line.startswith("#"):
                break
            continue
        name, _, value = line[5:].partition("=")
        seen[name.strip()] = value.strip()
    out = {}
    for key, name in HEADER_NAMES.items():
        try:
            out[key] = int(seen[name])
        except (KeyError, ValueError):
            return None
    out["trk_all"] = bool(out["trk_all"])
    return out
