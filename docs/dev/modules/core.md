# The shared core

Configuration, the state folder, JSON files written atomically, commands: what every part of MeteorLink uses.

| Module | Role |
|---|---|
| [`meteorlink.core`](#meteorlink.core) | Shared state and small helpers of the dashboard: configuration, state folder, JSON files, commands. |
| [`meteorlink.roles`](#meteorlink.roles) | Roles of the dashboard: who may change things, who is connected, who signs the annotations. |
| [`meteorlink.web`](#meteorlink.web) | HTTP side of the dashboard: who sends a request, the routes, the answers. |

`core` is the bottom layer: every package may import it, it imports nothing of MeteorLink. `roles` and `web` are
the HTTP side of **MeteorLink Campaign**: they sit at the top, above `campaign`, `machine` and `recording`. Of the
application, only `campaign.py` imports `web` and `roles` (and `web` imports `roles`); `dev/mock_server.py` and a
few test suites use them too. The Catalog has its own HTTP side (`meteorlink.catalog.web`) and takes only `HERE`
from `core`.

All of it is Python of the standard library, the same on x86-64 and on ARM64: nothing here knows which processor it
runs on.

## How it fits together

```mermaid
flowchart LR
  cli["campaign.py serve"] -- "fills CFG, installs the recording host" --> core[meteorlink.core]
  cli -- "ThreadingHTTPServer, one thread per connection" --> web[meteorlink.web Handler]
  web -- "identify, may, post, author" --> roles[meteorlink.roles]
  web -- "GET: read, POST: fn of p" --> campaign[meteorlink.campaign]
  web --> machine[meteorlink.machine]
  web -- "replay, frames, ground truth" --> recording[meteorlink.recording]
  campaign --> core
  recording --> core
  roles -.->|"password file, 0600"| state[("STATE_DIR")]
  core -.->|"write_json, read_json"| state
```

A request goes: `web.Handler` (who asks, is it allowed, is the body valid) → a function of `campaign`, `machine`
or `recording` that does the work and returns `(code, answer)` → `send_json`. The handler holds no logic of the
night. The threads `campaign.py serve` starts beside the HTTP server, and the processes of a night, are drawn in
[Inside Campaign](../campaign-internals.md#the-processes-and-who-talks-to-whom).

## The modules

### core: shared state and helpers

- **State filled at start.** `CFG` holds the command line of `campaign.py serve` (`config`, `base`, `drivers_dir`,
  `fmdt_bin`, `preview_root`, `demo_playlists`, `verbose`). It is a dict updated in place by `campaign.py`
  (`CFG.update(...)`): a module that imported it sees the values. **Never re-bind it** (`CFG = {...}` would leave
  every other module with the old dict).
- **`STATE_DIR`** (`~/.local/state/meteorlink`) holds what the dashboard keeps between two starts: the nights
  started from the page, one runner per camera (`nights/<runner>/plan.json`, `nights/<runner>/run.json`), the
  previews (`previews/<id>.json`, one per camera), the operator password, the copies of the ground truth, the cache
  of the clips, the cores claimed by the cameras (`cores.json`), the choice *Performance during nights*
  (`cpu_nights.json`), and `campaign.lock`.
- **`SHARE_DIR`** (`~/.local/share/meteorlink`) holds the per-frame logs [FMDT](https://github.com/alsoc/fmdt) writes
  during a night (`fmdt_logs/`), before they are packed into the night. The FMDT presets of the user are in the
  configuration folder (`~/.config/meteorlink/fmdt_presets/`).
- **One Campaign per user**: `hold_lock(path)` takes `campaign.lock` for the life of the process (`flock`), or ends
  the program with a message that names the other one. A crash or a kill never leaves a stale lock.
- **Helpers that never raise for an ordinary failure**: `run(cmd, timeout)` returns `(rc, output)` (127 when the
  program is missing, 124 on timeout); `read_json(path, default)` returns the default for a missing or damaged
  file; `tail_lines(path, n)` gives the last lines of a log, `[]` when it cannot be read; `disk_free_gb(path)`
  gives `(free, total)` of the disk of a folder, even one not made yet, `(None, None)` when it cannot be read.
- **`write_json`** writes a temporary file then renames it: a reader sees the old file or the new one, never half
  of one. It raises `OSError` if it cannot write.
- **`Cached(ttl, fn)`** recomputes a value at most every `ttl` seconds, whatever the number of pages that poll (an
  exception of `fn` goes through). `get()` waits for a fresh value; `recent()` answers at once with the last one
  and computes the next in the background, for a slow `fn`.
- **Two constants**: `GB_PER_HOUR`, the raw data of an hour at 1920 x 1200 and 24.8 images per second, by pixel
  format (what the disk plan assumes when the driver gives no rate); `STATUS_PERIOD_S`, the 10 s between two status
  lines of a driver (after 35 s without one, an alert says so).

What it must never do: import another module of MeteorLink, or name a disk, a night or a user (see
[Generic code](../structure.md#conventions)).

```python
import os
from meteorlink.core import STATE_DIR, Cached, read_json, run, write_json

# (127, "chronyc: not found") on a laptop: no exception
rc, out = run(["chronyc", "tracking"], timeout=5)
# {} when this runner never started
plan = read_json(os.path.join(STATE_DIR, "nights", "east", "plan.json"), {}) or {}
# a temporary file, then os.replace
write_json(os.path.join(STATE_DIR, "example.json"), {"night": plan.get("night")})

CLOCK = Cached(10, lambda: run(["chronyc", "tracking"], timeout=5))
CLOCK.get()   # chronyc runs at most once every 10 s (thread safe)
```

### roles: operator and observer

Two roles. Everybody arrives as **observer** (reads everything); one becomes **operator** with the operator
password and a name, unique among the connected operators, which signs the ground truth labels. Several operators
may work at once (see [Multi-user](../../users/multi-user.md)). No password defined is the *open mode*: everybody
can do everything. How a browser goes from one role to the other is drawn in
[Inside Campaign](../campaign-internals.md#operators-and-sessions).

- **Default-deny**: `Roles.may()` lets a POST through only for an operator, or when its path is in `OPEN_POST`
  (log in, log out, the check of the Start form, which changes nothing). A new POST route is protected without
  anything to remember.
- **The password** is kept only as a salted hash (scrypt, else PBKDF2) in a file of mode 0600 written atomically;
  wrong passwords are slowed down and counted per address. The *first* password is set only on the machine
  (`campaign.py set-operator-password`), never from the page: someone on the Wi-Fi could otherwise lock everybody out.
- **Sessions** live in memory, keyed by a random token in an `HttpOnly`, `SameSite=Strict` cookie; a restart of the
  dashboard means the operators log in again. A session not seen for 24 hours ends (`SESSION_IDLE_S`); somebody is
  counted as connected when the page asked the status in the last 25 s (`PRESENCE_S`). These durations are counted
  on the monotonic clock: the clock of the machine may be set by hand, by months, while people are connected.
- **Who signs a label**: `Roles.author(who, claimed)` gives the operator's name; the name a page sends is used only
  in open mode.

What it must never do: log or return a password, take a signature from the request body when a password exists,
let the page define the first password.

```python
from meteorlink import roles

R = roles.Roles(password="night-2026")        # no file: kept in memory, as dev/mock_server.py does
who = R.identify(None)                         # a browser without cookie: an observer with a new token
R.may(who, "POST", "/api/stop")                # False: every POST is for operators...
R.may(who, "POST", "/api/start/check")         # True: ...except roles.OPEN_POST
code, answer, sid = R.login(who, "10.42.0.12", {"password": "night-2026", "name": "Ada"})
who = R.identify("%s=%s" % (roles.COOKIE, sid))
who["operator"], who["name"]                   # True, 'Ada'
R.author(who, "somebody else")                 # 'Ada': the session signs, not what the page sends
```

The same `Roles` class serves `dev/mock_server.py`, so the local demo behaves as the machine
(`dev/run.sh --operator-password secret`).

### web: the routes of Campaign

`Handler` is a `BaseHTTPRequestHandler` served by `core.Server`, a `ThreadingHTTPServer`: one thread per connection,
which ends with the program, and 128 connections may wait to be taken (`request_queue_size`). The 5 of the standard
library are too few: a page opens 6 connections at once, and several pages do. When the thread that takes them was
late (a machine busy with a night), the system dropped the next ones and the browser asked again one second later
(`nstat TcpExtListenOverflows` counts them). Catalog and its setup page use the same class.

- **A connection serves several requests** (HTTP/1.1, `protocol_version`): a new connection for each image of the
  Viewer cost a handshake every time. So every answer says its length, or closes the connection. A connection silent
  for 60 s is closed (`timeout`), and so is one whose request went wrong: `end_headers` then sends
  `Connection: close`.
- **GET** routes are the methods `get_*(self, q)` listed in the table `Handler.GET` (`q` is the query string parsed
  by `parse_qs`: every value is a list). They only read, so they are open to observers. Besides, only files of
  `static/ui` and `static/app` with a known type are served (`send_static`), and the sounds of the bank.
- **The GET that decode images go through `GATE`** (`cores.Gate`): during a night their work is handed to threads
  of a low priority, a few at a time, while the thread of the request waits and keeps its connection; one whose
  work was not taken within 15 s is answered 503 (`cores.Busy`). The picture is in
  [cores](machine.md#cores-the-acquisition-out-of-the-way-of-the-rest).
- **POST** goes through fixed checks before any route, in the order of the picture below. `/api/auth/*` is answered
  by `roles.py`; on `/api/gt/*` the author is replaced by `ROLES.author()`. Then the table `routes` of `do_POST` maps
  the path to a function `fn(p)` that returns `(code, answer)`; an exception becomes a 500 `{"error": "..."}`.
- **Videos** (`/api/replay/video.mp4`) are made one at a time (`VIDEO_LOCK`), refused from another site, and their
  file is removed once sent.
- **Large JSON answers** (over 64 kB: the timeline of a night) are compressed with gzip for a browser that takes it.

Each row of the picture is one check of `do_POST`, with the status a request that fails it gets. The first three
protect a dashboard served in plain HTTP on a Wi-Fi: a page of another site opened in a browser of the same network
can send neither this content type nor this `Origin`, and `own_host` refuses a name of another site that points
here (DNS rebinding). In open mode they are the only protection of the POSTs.

![The checks of a POST, in order: the content type (415), the Origin and the Host (403), the size and the JSON of the body (413, 400), the role (403), the table of the routes (404, 500), then the function of the route](../../assets/diagrams/dev-campaign-post.svg){ width="100%" }

What it must never do: hold the logic of a feature (it lives in `campaign`, `machine` or `recording`), open a POST
route to observers by any other way than `OPEN_POST`, serve a path it has not checked (frames and clips go through
`recording.review.night_allowed` and `clip_allowed`). `night_allowed` keeps a yes for 2 s (`ALLOWED_S`), never a no:
the live view asks it for each image, and the answer walks through the folders of the nights and their disks
(30 ms of waiting on the ARM test machine when `lsblk` is asked again: one image in fifty waited for it). A page that
keeps asking does not wait: in the second half of the 2 s the check is made again in the background, and its
answer replaces the yes that was about to end. A yes is never used more than 2 s after its check started, a no
of the check in the background takes it away at once, and the yes of a slower check that started before that no
is not kept (`REFUSED`).

Adding a route takes one line in a table; the work is a function of the package that owns it. The routes that
exist, with their parameters: [the HTTP API](../api.md). Two real routes:

```python
# GET: a method that only reads, and its line in Handler.GET
    def get_clock(self, q):
        return self.send_json(200, check_clock())          # campaign/checks.py

    GET = {..., "/api/clock": get_clock, ...}

# POST: a function fn(p) -> (code, answer), and its line in the table `routes` of do_POST.
# It is for operators at once (default-deny); an error is an answer, never an exception.
def set_night_end(p):                                       # campaign/launch.py
    rid, err = runner_of(p)                                 # the night runner the request names
    if err:
        return 400, {"error": err}
    night, procs, state = current_night(rid)
    if not night["running"]:
        return 409, {"error": "no night running"}
    ...
    return 200, {"ok": True, "end": iso(t)}

        routes = {..., "/api/night/end": set_night_end, ...}
```

## Where to change what

| Change | Files to touch | Tests and docs |
|---|---|---|
| A new GET route of Campaign | the function in `campaign/`, `machine/` or `recording/`; `get_*` and its line in `Handler.GET` (`web.py`); the module of `static/app/` that asks it | the same route in `dev/mock_server.py` (same JSON shape); `dev/snapshot_api.py` (`FIXED`) when it needs no parameter |
| A new POST route | `fn(p) -> (code, answer)` in its package; its line in `routes` (`web.py`, `do_POST`) | `POST_ROUTES` of `dev/mock_server.py`; the page shows the `error` it may answer |
| A POST that observers may call | only if it changes nothing: add it to `roles.OPEN_POST` | try it in the demo with `--operator-password` |
| A rule of the roles (names, sessions, password) | `roles.py` (used by `web.py` and `dev/mock_server.py`) | `dev/test_roles.py`; [Multi-user](../../users/multi-user.md), [Security](../../users/security.md) |
| How a connection is kept or closed | `Handler` in `web.py` (`end_headers`, `do_GET`, `do_POST`) | `dev/test_connection.py` |
| A new option of `campaign.py serve` | `campaign.py` (argparse, then `CFG.update`), read as `CFG["..."]` | `system/meteorlink-campaign.service` if the service must pass it; [Installation](../../users/install.md) |
| A new file kept between two starts | under `STATE_DIR`, with `write_json` / `read_json` | say it in [Campaign](../campaign-internals.md) if a user may need to find it |
| A new helper used by several packages | `core.py`, standard library only | `python3 dev/check_names.py` |

## Reference

::: meteorlink.core
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.roles
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.web
    options:
      show_root_heading: true
      heading_level: 3
