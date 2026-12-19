"""A night of RMS (the Global Meteor Network: FF files and FTPdetectinfo) seen as a night of MeteorLink, so that the
viewer of a recorded night (replay.py, review.py, the page of app/replay/) shows it as it shows ours: its frames
rebuilt from the four images of each FF file (formats/rms.py), its times, and the meteors RMS detected as its tracks.

One FF file is one segment of the timeline (256 frames, 8 bits). Nothing is written in the folder.
"""

import os

from meteorlink.review import replay
from meteorlink.review.formats import rms


def is_rms(folder):
    """True when the folder is a night of RMS (FF files), not one of MeteorLink (its segments come first)."""
    try:
        return not replay.segz.list_segments(folder) and rms.Reader.probe(folder)
    except OSError:
        return False


class RmsNight(replay.Night):
    """replay.Night on the FF files of a folder: the same interface (segs, starts, total, locate, frame, frame_utc,
    bands, g_from_utc, label_g...), no FMDT (launches, frame indexes) but the meteors of RMS (tracks())."""

    def __init__(self, folder):
        super().__init__(folder)
        self.session, self.sig = None, None

    def refresh(self, max_age=1.0):
        import time
        with self.lock:
            if time.time() - self.t < max_age and self.segs:
                return
            try:
                sig = tuple(sorted((n, os.path.getsize(os.path.join(self.folder, n))) for n in os.listdir(self.folder)
                                   if rms.FF_RE.match(n) or rms.FTP_RE.match(n)))
            except OSError:
                sig = None
            if sig != self.sig or self.session is None:   # read again only when a file came, went or changed
                try:
                    self.session = rms.Session(self.folder)
                except (OSError, ValueError):
                    self.session = None
                self.sig = sig
            segs, starts = [], []
            if self.session:
                for b, x in enumerate(self.session.ffs):
                    s = replay.Segment(x.path, x.start)
                    s.size, s.fb, s.w, s.h, s.fmt, s.fps, s.n = os.path.getsize(x.path), x.w * x.h, x.w, x.h, "Mono8", x.fps, x.frames
                    segs.append(s)
                    starts.append(self.session.starts[b])
            self.segs, self.starts, self.total, self.t = segs, starts, self.session.frames if self.session else 0, time.time()

    def frame(self, g):
        i, s, k = self.locate(g)
        g = self.starts[i] + k
        data = self.session.frame(g)
        return data, {"g": g, "w": s.w, "h": s.h, "fmt": s.fmt, "segment": os.path.basename(s.path), "frame": k,
                      "frames": s.n, "utc": self.frame_utc(s, k)}

    def _load_csv(self, s):
        return   # no per-frame times: an FF file starts at the time of its name, its frames follow at its rate

    def frame_utc(self, s, k):
        return s.utc0 + k / (s.fps or 25.0)

    def first_fi(self, s):
        return None

    def launches(self):
        return []

    def fi_range(self, launch_utc, next_launch_utc):
        return None

    def tracks(self):
        """The meteors RMS detected, as the detections of the viewer (each with its source)."""
        self.refresh()
        return self.session.tracks() if self.session else []
