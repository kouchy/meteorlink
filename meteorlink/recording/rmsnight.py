"""A night of RMS (the Global Meteor Network: FF files and FTPdetectinfo) seen as a night of MeteorLink, so that the
viewer of a recorded night (replay.py, review.py, the page of app/replay/) shows it as it shows ours: its frames
rebuilt from the four images of each FF file (formats/rms.py), its times, and the meteors RMS detected as its tracks.

One FF file is one segment of the timeline (256 frames, 8 bits). The reader writes nothing in the folder (labels saved
by MeteorLink Campaign on such a folder go into it, as for a night of ours: ground_truth.json).

PiecesNight does it for any reader whose session is cut in files (`pieces`: each with its name, path, start, w, h,
fps, frames): RmsNight for RMS, VideoNight for a folder of videos (formats/video.py, read through ffmpeg).
"""

import os
import time

from meteorlink.recording import layout
from meteorlink.recording import replay
from meteorlink.recording.formats import rms
from meteorlink.recording.formats import video


def is_rms(folder):
    """True when the folder is a night of RMS: FF files and no session file of MeteorLink (a night of ours has one; a
    stray seg_*.bin among FF files does not make it ours)."""
    try:
        return (rms.Reader.probe(folder) and not layout.is_layout2(folder) and not layout.is_night3(folder)
                and not any(n.startswith("session_") and n.endswith(".json") for n in os.listdir(folder)))
    except OSError:
        return False


def is_video(folder):
    """True when the folder is a folder of videos (formats/video.py) and no night of ours or of RMS."""
    try:
        return (video.Reader.probe(folder) and not rms.Reader.probe(folder) and not layout.is_layout2(folder)
                and not layout.is_night3(folder) and not any(n.startswith("session_") and n.endswith(".json") for n in os.listdir(folder)))
    except OSError:
        return False


def night_of(folder):
    """The night of the viewer for a folder: RMS, videos, else ours."""
    if is_rms(folder):
        return RmsNight(folder)
    if is_video(folder):
        return VideoNight(folder)
    return replay.Night(folder)


def _rms_file(n):
    return rms.FF_RE.match(n) or rms.FTP_RE.match(n)


def _files(folder, match=_rms_file):
    """((name, bytes)) of the files of the folder the reader reads; None when the folder cannot be listed (a file
    removed while it is listed is only left out)."""
    try:
        names = os.listdir(folder)
    except OSError:
        return None
    out = []
    for n in names:
        if match(n):
            try:
                out.append((n, os.path.getsize(os.path.join(folder, n))))
            except OSError:
                pass
    return tuple(sorted(out))


RETRY_S = 20.0   # a night that could not be read again (a file being written): tried again after this


class PiecesNight(replay.Night):
    """replay.Night on the files of a folder a reader reads: the same interface (segs, starts, total, locate, frame,
    frame_utc, bands, g_from_utc, label_g...), no FMDT (launches, frame indexes); tracks(): those of the reader."""
    detector = None   # what found its tracks, as the page names it
    match = staticmethod(_rms_file)

    def open_session(self):
        raise NotImplementedError

    def __init__(self, folder):
        super().__init__(folder)
        self.session, self.sig, self.failed = None, None, 0.0

    def read_ahead(self, g):
        """Nothing: its reader decodes its own files (a .mkv here is no segment of vidseg.py)."""

    def ready(self, g):
        """Nothing is made ready either: a playback starts at once."""
        return 1.0

    def refresh(self, max_age=1.0):
        with self.lock:
            if 0 <= time.time() - self.t < max_age and self.segs:   # (a clock that stepped back: looked at again)
                return
            sig = _files(self.folder, self.match)
            if (sig != self.sig or self.session is None) and not 0 <= time.time() - self.failed <= RETRY_S:   # a file came, went or changed
                try:
                    self.session = self.open_session()
                    self.sig, self.failed = sig, 0.0
                except (OSError, ValueError):   # a file being written (or the folder gone): the night as it was read
                    self.failed = time.time()   # tried again in RETRY_S, not at every request
                    if sig is None:
                        self.session, self.sig = None, None
            sizes = dict(self.sig or ())
            segs, starts = [], []
            if self.session:
                for b, x in enumerate(self.session.pieces):
                    s = replay.Segment(x.path, x.start)
                    s.size, s.fb, s.w, s.h, s.fmt, s.fps, s.n = sizes.get(x.name, -1), x.w * x.h, x.w, x.h, "Mono8", x.fps, x.frames
                    segs.append(s)
                    starts.append(self.session.starts[b])
            self._publish(segs, starts, self.session.frames if self.session else 0)
            self.t = time.time()

    def frame(self, g):
        self.refresh()
        sess = self.session   # one session for the whole frame: a refresh of another thread may replace it meanwhile
        if sess is None or not sess.frames:
            raise ValueError("no file can be read in %s" % self.folder)
        g = max(0, min(sess.frames - 1, int(g)))
        x, k = sess.piece_of(g)
        return sess.frame(g), {"g": g, "w": x.w, "h": x.h, "fmt": "Mono8", "segment": x.name, "frame": k, "frames": x.frames,
                                "utc": x.start + k / x.fps}

    def view(self, g):   # nothing faster for the display: these are not our segments
        return self.frame(g)

    def _load_csv(self, s):
        return   # no per-frame times: an FF file starts at the time of its name, its frames follow at its rate

    def frame_utc(self, s, k):
        return s.utc0 + k / (s.fps or 25.0)

    def first_fi(self, s):
        return None

    def launches(self, paths=None):
        return []

    def fi_range(self, launch_utc, next_launch_utc, idx=None):
        return None

    def tracks(self):
        """What the reader detected, as the detections of the viewer (each with its source)."""
        self.refresh()
        return self.session.tracks() if self.session else []


class RmsNight(PiecesNight):
    """The FF files of RMS; tracks(): the meteors of its FTPdetectinfo files."""
    detector = "RMS"

    def open_session(self):
        return rms.Session(self.folder)


class VideoNight(PiecesNight):
    """The video files of a folder, read through ffmpeg (8-bit gray); no tracks."""
    detector = "none"
    match = staticmethod(lambda n: video.EXT_RE.match(n))

    def open_session(self):
        return video.Session(self.folder)
