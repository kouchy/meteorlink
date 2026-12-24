"""The videos of the catalog, made one after the other: a queue (videos.py makes each with ffmpeg, the overlays
drawn by recording/overlay.py). Transcoding costs: the server makes `videos.workers` at a time (Administration >
Settings), keeps `videos.queue_max` waiting at most, and one place (address, IPv6 /56) or account has at most
`videos.per_visitor` / `videos.per_account` asked and not taken yet; the videos of a day are counted
(quota.py, kind "videos").

A visitor asks a video, gets a job, sees where it is (its place in the queue, how far it went), then downloads it.
The file waits KEEP_S in the cache of the catalog (cache/videos/), then goes. Nothing is written in the data.
"""

import contextlib
import os
import secrets
import threading
import time

KEEP_S = 3600          # a video made waits this long to be downloaded
FAILED_KEEP_S = 600    # what is said of a video that failed or was cancelled, this long
JOB_RE_LEN = 16


class JobError(ValueError):
    """A video that cannot be asked now: (HTTP code, what to say)."""

    def __init__(self, code, msg, retry=None):
        super().__init__(msg)
        self.code, self.retry = code, retry


class Jobs:
    """The queue of one catalog. make(job, say) makes job["path"] and returns {bytes, ...}; it runs in a worker."""

    def __init__(self, cache, make):
        self.dir = os.path.join(cache, "videos")
        self.make = make
        self.lock = threading.Condition()
        self.jobs = {}       # id -> job (dict)
        self.order = []      # ids waiting, oldest first
        self.workers = 0     # threads alive
        self.want = 1        # threads wanted (videos.workers, as the last job found it)
        self.making = 0

    # ---- asking ----
    def submit(self, owner, what, limits):
        """A job for owner (a key of a place or an account), what: {d, s, a, b, ...: for make}; limits: {workers,
        queue_max, per_owner}. Returns the job as the page sees it. JobError when it cannot be asked now."""
        self.prune()
        with self.lock:
            mine = [j for j in self.jobs.values() if j["owner"] == owner and j["state"] in ("waiting", "making", "done")
                    and not (j["state"] == "done" and j.get("taken"))]
            if len(mine) >= limits["per_owner"]:
                raise JobError(429, "%d video%s asked and not downloaded yet: download %s (or cancel it) first"
                               % (len(mine), "" if len(mine) == 1 else "s", "it" if len(mine) == 1 else "them"))
            if len(self.order) >= limits["queue_max"]:
                raise JobError(503, "the queue of the videos is full (%d waiting): try again in a few minutes" % len(self.order), 120)
            jid = secrets.token_hex(JOB_RE_LEN // 2)
            os.makedirs(self.dir, mode=0o750, exist_ok=True)
            job = dict(what, id=jid, owner=owner, state="waiting", utc=time.time(), done=0, total=what["b"] - what["a"] + 1,
                       path=os.path.join(self.dir, jid + ".mp4"))
            self.jobs[jid] = job
            self.order.append(jid)
            self.want = limits["workers"]
            self._spawn(self.want)
            self.lock.notify_all()
            return self._public(job)

    def _spawn(self, n):
        while self.workers < n:
            self.workers += 1
            threading.Thread(target=self._work, daemon=True, name="video-worker").start()

    def _work(self):
        while True:
            with self.lock:
                while not self.order:
                    if not self.lock.wait(timeout=60):   # idle a minute: this worker ends (one is made again when needed)
                        if not self.order:
                            self.workers -= 1
                            return
                if self.making >= self.want:   # the setting was lowered: this one ends
                    self.workers -= 1
                    return
                jid = self.order.pop(0)
                job = self.jobs.get(jid)
                if job is None or job["state"] != "waiting":
                    continue
                job["state"], job["started"] = "making", time.time()
                self.making += 1

            def say(done, total, job=job):
                job["done"], job["total"] = done, total
                if job.get("cancel"):
                    raise JobCancelled()
            try:
                info = self.make(job, say)
                with self.lock:
                    job.update(state="done", bytes=info["bytes"], done=job["total"], ended=time.time(), info=info)
            except JobCancelled:
                with self.lock:
                    job.update(state="cancelled", ended=time.time())
                self._remove(job)
            except Exception as e:   # said to the visitor in words of its own: a message of the readers may hold a path
                with self.lock:
                    job.update(state="failed", ended=time.time(), error=str(e) if isinstance(e, JobError) or type(e).__name__ == "VideoError"
                               else "this video could not be made")
                self._remove(job)
            finally:
                with self.lock:
                    self.making -= 1

    # ---- seeing ----
    def _public(self, job):
        out = {k: job.get(k) for k in ("id", "state", "done", "total", "bytes", "error", "name")}
        if job["state"] == "waiting":
            out["position"] = self.order.index(job["id"]) + 1 if job["id"] in self.order else None
        return out

    def get(self, jid, owner):
        self.prune()
        with self.lock:
            job = self.jobs.get(jid) if isinstance(jid, str) else None
            return self._public(job) if job and job["owner"] == owner else None

    def take(self, jid, owner):
        """(path, bytes, name, what) of a video made for owner, None otherwise; what: {d, s, a, b}, the dataset, the
        session and the frames it shows (for the download log). Marked taken (it then no longer counts in the limit of
        the owner, and may still be downloaded again until it goes)."""
        self.prune()
        with self.lock:
            job = self.jobs.get(jid) if isinstance(jid, str) else None
            if not job or job["owner"] != owner or job["state"] != "done":
                return None
            job["taken"] = True
            return job["path"], job["bytes"], job.get("name") or "video.mp4", {k: job.get(k) for k in ("d", "s", "a", "b")}

    def cancel(self, jid, owner):
        with self.lock:
            job = self.jobs.get(jid) if isinstance(jid, str) else None
            if not job or job["owner"] != owner:
                return False
            if job["state"] == "waiting":
                job["state"], job["ended"] = "cancelled", time.time()
                with contextlib.suppress(ValueError):
                    self.order.remove(jid)
            elif job["state"] == "making":
                job["cancel"] = True
            elif job["state"] == "done":
                job["state"], job["ended"] = "cancelled", time.time()
                self._remove(job)
            return True

    def state(self, owner, limits):
        """What the page says before asking: busy or free, how many wait, the owner's own jobs."""
        self.prune()
        with self.lock:
            waiting, making = len(self.order), self.making
            mine = [self._public(j) for j in self.jobs.values() if j["owner"] == owner and j["state"] in ("waiting", "making", "done")]
        free = max(0, limits["workers"] - making)
        return {"making": making, "waiting": waiting, "workers": limits["workers"], "queue_max": limits["queue_max"],
                "start_now": free > waiting, "full": waiting >= limits["queue_max"], "mine": mine, "per_owner": limits["per_owner"]}

    # ---- keeping ----
    def _remove(self, job):
        with contextlib.suppress(OSError):
            os.remove(job["path"])

    def prune(self):
        now = time.time()
        with self.lock:
            for jid, j in list(self.jobs.items()):
                end = j.get("ended")
                if j["state"] == "done" and now - end > KEEP_S or j["state"] in ("failed", "cancelled") and end and now - end > FAILED_KEEP_S:
                    self._remove(j)
                    del self.jobs[jid]

    def sweep(self):
        """At start: the videos a former run left in cache/videos/ go (nobody can ask them any more)."""
        with contextlib.suppress(OSError):
            for n in os.listdir(self.dir):
                if n.endswith((".mp4", ".mp4.part")) or n.startswith("."):   # made, or cut short by a stop
                    with contextlib.suppress(OSError):
                        os.remove(os.path.join(self.dir, n))


class JobCancelled(Exception):
    pass
