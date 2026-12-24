# meteorlink.catalog: the Catalog

MeteorLink Catalog: the model of the descriptions, the index, the fingerprints, the site, the accounts, the downloads, the proposals of labels, the administration and the runner of requests. It never imports `meteorlink.campaign` nor `meteorlink.machine`.

| Module | Role |
|---|---|
| [`meteorlink.catalog.accounts`](#meteorlink.catalog.accounts) | Who asks, and what they may do: the login given by the front server, the groups of the LDAP, the roles of roles.toml, and the table CAN of what each role may do. |
| [`meteorlink.catalog.admin`](#meteorlink.catalog.admin) | What the validators and the admins do from the site: the audit log, the descriptions of the datasets (their TOML files changed field by field), the versions, the queue of the requests of computation. |
| [`meteorlink.catalog.composite`](#meteorlink.catalog.composite) | Composite images of a session: what a stretch of frames shows at once (a meteor and its whole trail), for the thumbnail of a dataset. Reads only. Needs numpy (see requirements.txt): without it, available() is False. |
| [`meteorlink.catalog.download`](#meteorlink.catalog.download) | What a visitor of the catalog takes away (docs/dev/catalog-internals.md). |
| [`meteorlink.catalog.fingerprint`](#meteorlink.catalog.fingerprint) | The fingerprint of a recording: a SHA-256 of every frame as the camera gave it and of its UTC time, not of the files that hold it (.bin and .binz give the same). |
| [`meteorlink.catalog.index`](#meteorlink.catalog.index) | The index of a catalog: the descriptions, plus what the readers find in the files (frames, times, sizes). |
| [`meteorlink.catalog.manage`](#meteorlink.catalog.manage) | Datasets added to the site and removed from it by an admin. |
| [`meteorlink.catalog.model`](#meteorlink.catalog.model) | The description files of a catalog: what they may hold, and how they are checked. |
| [`meteorlink.catalog.people`](#meteorlink.catalog.people) | The names the accounts give themselves (first and last name, or a pseudonym), written with the labels they propose instead of their login; kept in people.json of the catalog folder. |
| [`meteorlink.catalog.proposals`](#meteorlink.catalog.proposals) | Proposals of labels by the visitors of the catalog: the only thing the public writes (docs/dev/catalog-internals.md). |
| [`meteorlink.catalog.quota`](#meteorlink.catalog.quota) | What one place has used today (a UTC day): bytes downloaded, proposals of labels sent. The limits are the settings of the catalog (settings.py); here only the counting. |
| [`meteorlink.catalog.runner`](#meteorlink.catalog.runner) | The runner of the requests of computation: FMDT again on a session with the settings a validator chose. A program apart from the site (`catalog.py run-requests`), one request at a time. |
| [`meteorlink.catalog.settings`](#meteorlink.catalog.settings) | The settings the admins change from the site (Administration > Settings): limits of the downloads, of the proposals and of the videos, the names shown. Kept in settings.toml of the catalog folder. |
| [`meteorlink.catalog.setup`](#meteorlink.catalog.setup) | First installation of a Catalog from the web: `catalog.py serve FOLDER` while FOLDER has no catalog.toml. |
| [`meteorlink.catalog.thumbnail`](#meteorlink.catalog.thumbnail) | The thumbnail of a dataset, shown on its card and its page. |
| [`meteorlink.catalog.tomledit`](#meteorlink.catalog.tomledit) | Change one value of a TOML file and leave the rest as a person wrote it: comments, order of the keys, blank lines. |
| [`meteorlink.catalog.videojobs`](#meteorlink.catalog.videojobs) | The videos of the catalog, made one after the other in a bounded queue (workers, waiting videos, per visitor and per account), counted per day. |
| [`meteorlink.catalog.web`](#meteorlink.catalog.web) | HTTP side of MeteorLink Catalog: the data read-only for everybody by construction; the routes for authenticated users exist only where roles exist, each checked for the role it needs. |

## How it fits together

Three folders, three rules. The **data** (`data_roots` of `catalog.toml`) are only read. The **catalog folder** holds
what people write: the descriptions (`catalog.toml`, `datasets/`, `events/`, `campaigns/`), and what the site keeps
(`roles.toml`, `settings.toml`, `people.json`, `proposals/`, `requests/`, `runs/`, `logs/`, the thumbnails). The
**cache** holds what is computed: `index.json`, the fingerprints of the pieces, the videos being made.

```mermaid
flowchart LR
  desc[("catalog folder: descriptions")] --> model["model: load, check"]
  data[("data_roots, read only")] --> formats["recording.formats"]
  model --> index["index: build, write, read"]
  formats --> index
  fp["fingerprint: compute"] -- "cache" --> index
  index -- "cache/index.json" --> web["web: Catalog, Handler"]
  web --> accounts["accounts: login, roles, CAN"]
  web --> download["download: extracts, files, manifest"]
  web --> proposals["proposals: queue of labels"]
  web --> videojobs["videojobs"] --> rvideo["recording.video"]
  web --> thumbnail["thumbnail"] --> composite["composite"]
  web --> admin["admin: descriptions, versions, requests, audit"]
  web --> manage["manage: datasets added, removed"]
  web --> others["settings, quota, people"]
  admin -- "requests/" --> runner["runner"]
  runner -- "runs/" --> web
  web -- "CatalogHost" --> recording["recording: the viewer"]
```

The commands of `catalog.py`: `check` builds the index without writing it and says where each dataset stands
against its versions; `fingerprint` reads every frame once (`fingerprint.compute`, kept in the cache); `index`
builds and writes the index; `serve` loads it (`web.prepare`) and serves the site; `run-requests` runs the queue of
[FMDT](https://github.com/alsoc/fmdt) requests (`runner.serve`), as a program apart (on a public site, under an account of its own).

**What the package must never do.** Import `meteorlink.campaign` or `meteorlink.machine` (the Catalog runs on a
server with no camera; `dev/check_names.py` refuses it). Write in the data: `model.load` refuses a catalog folder or a
cache inside one of `data_roots`, `recording` is told to write no trajectories (`replay.set_traj_dir(None)`), and
`dev/test_catalog.py` checks that the data are byte-identical after a walk through every address. Walk the data
while answering a visitor (the site reads the index). Send a path of the server (a visitor names a dataset and a
session by their ids; an error says no path). Show a dataset that is not public, anywhere, to an account outside
its groups. Run FMDT from the site (it runs in the runner), nor give a visitor's text to a program: the site starts only
`ffmpeg` and `ffprobe` ([The programs the site starts](../catalog-security.md#the-programs-the-site-starts)).

## The main modules

### model and index: from descriptions to the index

`model.load(catalog)` reads and checks every description: an unknown key is an error (a typo must not drop a
licence or a visibility), ids are short names used for ever (a former id still leads to its dataset), and one folder
belongs to one session. `index.build` opens every session through its reader (`recording.formats`), adds what the
reader finds (frames, times, sizes, labels, objects for the search) and the fingerprints already known, then
`index.versions` says, for each declared version, whether the recordings are still those.

```python
from meteorlink.catalog import index

# reads only; raises model.DescriptionError with the file and the key
idx = index.build(catalog, say=print)
index.write(idx)                     # <cache>/index.json, written atomically
idx, mtime = index.read(catalog)     # what the site loads (web.Catalog.load)
for oid, d in sorted(idx["datasets"].items()):
    # "<fingerprint> = version 2", or a line saying a version must be declared
    print(oid, index.status(d))
    if d["fingerprint"] and not d["version_now"]:
        # the [[versions]] block to add to datasets/<id>.toml
        print(index.suggest(d))
```

### web: the site

`Catalog` is the index in memory, with its views: `view(groups)` is the catalog as an account of these groups sees
it (made once per index and set of groups). `Handler.cat()` gives the view of the request: **the one place where
what is not visible stops existing**, so a route that uses `self.cat()` cannot leak a dataset. The index is reloaded
when `catalog.py index` rewrites it.

Every request passes the same checks, in the same order: who asks, what they may do, what they may see, which files
the ids name.

![A request passes the front server, then the checks of who asks, of the role, of what is visible and of the files, before the data are read](../../assets/diagrams/dev-catalog-request.svg){ width="100%" }

`Handler` answers GET and HEAD from the table `Handler.GET` (`get_*(self, q)`, `q` from `parse_qs`), and the pages
`/d/`, `/c/`, `/e/`, `/h/`, `/f/` apart. The routes that write for authenticated users, and the proposals of labels, exist only
where roles exist (`roles_on()`: `[accounts]` in `catalog.toml`, or `--dev-roles`); elsewhere they answer 405 as any
unknown POST. A body must be JSON, from a page of this site, within a size and a time (`json_body`). The answers
carry a Content-Security-Policy; an error is `{"error": ...}`, never a traceback nor a path.

A GET route reads through the view and copies only listed fields (`PUBLIC_DATASET`, `PUBLIC_SESSION`):

```python
    def get_dataset(self, q):
        c = self.cat()                                   # what this request may see
        d = c.dataset(q.get("id", [""])[0])              # by its id, or a former id
        if not d:
            return self.not_found()                      # absent and not visible look the same
        out = {k: d[k] for k in PUBLIC_DATASET if k in d}
        ...
        self.send_json(200, out)

    GET = {..., "/api/dataset": get_dataset, ...}
```

A route for authenticated users that writes takes one line in `POST_NEEDS`, which names a right of `accounts.CAN`; the server
checks it (`admin_body`), whatever the page shows, and the action goes to the audit log:

```python
# accounts.py: the lowest role that may, and what it is
# (shown on Administration > Accounts and roles)
CAN = {..., "version": ("admin", "declare a version of a dataset..."), ...}

# web.py, class Handler
    POST_NEEDS = {..., "/api/admin/version": "version", ...}

    def post_admin(self, path):
        # simplified: the size depends on the route
        body = self.admin_body(4096, need=accounts.CAN[self.POST_NEEDS[path]][0])
        if body is None:
            return     # refused, and already answered (405, 403, 415, 400...)
        c = self.cat()
        ...
            if path == "/api/admin/version":
                d = c.dataset(body.get("d") if isinstance(body.get("d"), str) else "")
                if not d:
                    return self.not_found()
                # writes the file, the index and the audit line
                v = admin.declare_version(c.folder, d["id"], body.get("note"),
                                          self.who(), ...)
                c.load()     # the index changed: every page shows it at once
                return self.send_json(200, {"ok": True, "version": v})
```

The other routes that write are listed in `do_POST`, and each checks its own rights and limits (`settings`, counted
by `quota`): `/api/thumbnail` for a validator, `/api/proposal` and `/api/video/job` (and its cancel) for visitors too,
`/api/me/name` for a signed-in account. Every route, with its role, its parameters and its answer:
[The HTTP API of the Catalog](../catalog-api.md).

### accounts: who asks, and what they may do

The Catalog never sees a password. The front server (nginx or Apache, with HTTPS) signs the visitor in against the
LDAP and passes the login in a header it sets itself; the Catalog takes that header only from a connection of this
machine, and only with the secret they share (`proxy_secret_file`, sent in `X-Catalog-Proxy`: `Accounts.login`).
The groups of a login come from the LDAP (`ldap3`), the roles from `roles.toml` (comments
kept): `visitor` < `reader` < `annotator` < `validator` < `admin`, an account taking the highest of its login and its
groups. `rescue_admin` in `catalog.toml` is always an admin. With `serve --dev-roles`, a simulated directory
(`directory.dev.toml`, `roles.dev.toml`) stands for the LDAP: for development only. See
[Accounts](../catalog-internals.md#accounts-and-trust) and [Security](../catalog-security.md).

```python
from meteorlink.catalog import accounts

accounts.at_least("validator", "annotator")     # True
accounts.CAN["fmdt"]
# ('validator', 'ask FMDT again on a session, with other settings')
```

### download, proposals, videojobs: what visitors take and send

`download` makes extracts (a range of frames as a ZIP that `formats.open_session` reads like the original), serves
the files of a session one by one with byte ranges and a manifest, and the small files (detections, ground truth).
`proposals` keeps the labels visitors propose in a bounded queue (`proposals/`), cleaned field by field; a validator
decides them object by object, and Campaign writes the accepted ones in the ground truth. `videojobs` makes the
videos one after the other. Each has its limits in `settings.SPEC`, counted per place and per day by `quota`.

### admin and runner: the administration

`admin` changes a description field by field (the TOML file read back must be the old one with that field only
changed, else nothing is written), declares versions, and puts FMDT requests in `requests/`. The site never runs
FMDT: `runner` (`catalog.py run-requests`), under an account that reads the data and writes only in `runs/` and
`requests/`, takes them one at a time, sends the frames of the session to FMDT as the acquisition did during the
night, and writes `tracks.txt`, `stderr.log`, `fmdt_params.txt`, `run.json` in `runs/<request id>/`. See
[The runner of the requests](../catalog-internals.md#the-runner-of-the-requests).

![The site writes a request file; the runner claims it, checks the folder of the session, converts the frames to 8 bits and sends them through a named pipe to FMDT; the results go to the folder of the run](../../assets/diagrams/dev-catalog-runner.svg){ width="100%" }

### setup and manage: without a terminal

`setup` is the first installation: while the catalog folder has no `catalog.toml`, `catalog.py serve` runs
`setup.run`, a small server that asks for a code printed on the machine, writes `catalog.toml` (`setup.write`) and
stops. `manage` lets an admin add a dataset from the recordings of the data folders (`manage.browse`, `manage.add`),
remove one (`manage.remove`: its description goes to `removed/`) and put it back (`manage.restore`). Neither touches a
recording. See [The first installation](../catalog-internals.md#the-first-installation).

### fingerprint: what a version freezes

`fingerprint.compute` hashes what was recorded, not the files: a piece (a segment), then a session, then a set of
sessions. `admin.declare_version` writes the fingerprints of the sessions in the description, and `index.versions`
says afterwards whether the recordings are still those. See [The fingerprint](../catalog-internals.md#the-fingerprint).

![Three levels: a piece hashes the time and the bytes of every frame; a session hashes a header, the hash of every piece and the names of the files set aside; a set hashes the sorted fingerprints of its sessions](../../assets/diagrams/dev-catalog-fingerprint.svg){ width="100%" }

## Where to change what

| Change | Files to touch | Tests and docs |
|---|---|---|
| A new public route (GET) | `get_*` and its line in `Handler.GET` (`web.py`), through `self.cat()`; the page in `static/catalog/` | `test_site` / `test_addresses` of `dev/test_catalog.py` (and a dataset that is not public must answer 404); [The HTTP API](../catalog-api.md#reading-the-catalog) |
| A new route for authenticated users that writes | a right in `accounts.CAN` (or an existing one), the path in `POST_NEEDS`, its branch in `post_admin` with `admin.audit` | `test_admin`, `test_roles_settings` of `dev/test_catalog.py`; `dev/test_accounts.py` for the roles; [Administration](../../users/catalog/administration.md) |
| A new setting | `settings.SPEC` (default, type, bounds, unit, what it is), read with `self.settings.get("group.key")` | `test_roles_settings` of `dev/test_catalog.py`; [Settings](../../users/catalog/administration.md#settings) |
| A new field of a dataset | `model.DATASET_KEYS`; `web.PUBLIC_DATASET` if visitors see it; `admin.FIELDS` (or `TABLE_KEYS`) if a validator edits it from the site | `test_descriptions` of `dev/test_catalog.py`; [The catalog folder](../../users/catalog/describe.md#the-catalog-folder) |
| A new kind of download | `download.py` (never a path from the request: names are looked up among the files of the session), the limits in `settings.SPEC`, counted by `quota` | `test_downloads` of `dev/test_catalog.py`; [Downloads](../../users/catalog/downloads.md) |
| A change of the index | `index.measure` / `index.build`, and `index.VERSION` + 1 (an old index is then refused: `catalog.py index` again) | `dev/test_catalog.py`, `dev/test_rms.py` |
| A change of the runner | `runner.py`, the request in `admin.add_request` | `dev/test_runner.py` (a fake FMDT, `dev/fake_fmdt.py`) |
| A change of the first installation, or of the datasets added from the site | `setup.py`, `static/catalog/setup.*`; `manage.py` | `dev/test_manage.py`; [Install a Catalog server](../../users/install-catalog.md) |
| A new log of the site | under `logs/` of the catalog folder, appended (`download.log_file`) | [Logs of the Catalog](../../users/catalog-logs.md) |

## What the tests check

`python3 dev/test_catalog.py` (in the virtual environment of the README, for the composite images) builds a small catalog, indexes and serves it, and checks the descriptions, what
the site shows, what it refuses, and that the data folder is byte-identical (names, sizes, dates, contents) after
the index and a walk through every address, with the data made read-only for the walk.
The same goes for the downloads (an extract read back by `formats.open_session`, frame by frame) and the
administration (a field changed in a description file, its comments kept), and the proposals of labels (what is
kept of a file and what is refused, the limits, nothing public, the differences, the file for Campaign, the states).

`python3 dev/test_accounts.py` (with ldap3) checks the accounts on a mock directory of the usual
structure: roles.toml, the groups by memberUid, the rescue admin, a directory down, a roles file broken then
fixed, the header taken from this machine only, and what each role may see and do on the site.

`python3 dev/test_manage.py` checks the first installation from the web (`setup.py`) and the datasets added, removed
and put back by an admin (`manage.py`).

`python3 dev/test_proposal.py` checks the comparison of a proposal with a ground truth, shared with MeteorLink
Campaign (`recording/proposal.py`).

`python3 dev/test_runner.py` checks the runner with `dev/fake_fmdt.py`: the 8-bit frames and their black levels, the
queue (order, claims, interrupted runs), a run and its files, a failing FMDT, a run folder that exists, settings
changed by hand in the queue, malformed entries of the queue, an FMDT that stops reading, a second runner, a session
outside the data roots, and that the data are never written.

`python3 dev/test_rms.py` checks the reader of RMS on a night made up by `dev/rms_fixture.py` (the FITS and the
.bin of RMS, the frames rebuilt, the times, FTPdetectinfo, the fingerprint pieces, broken files), then an RMS
dataset in a catalog: listed, its files served as they are, its thumbnail, its viewer and a video, and no extract.

`python3 dev/test_video.py` checks the videos (`meteorlink/recording/video.py`): the settings refused, the frames, the
even sizes, a crop reduced, the speed, the levels of the middle frame, the metadata, read back with ffprobe; without
ffmpeg only the settings are checked.

`node dev/test_layer.mjs` checks the visitor's own labels (`static/catalog/layer.js`): its answers must be those the
viewer expects from the server (save, delete, undo, redo), and an imported file keeps only what fits the session.
The viewer itself is checked by the regression bench of MeteorLink Campaign (`dev/regress/`), which operates every
control of Viewer, and by `dev/check_page.py`, which knows the modules the Catalog shares.

## Reference

::: meteorlink.catalog.accounts
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.catalog.admin
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.catalog.composite
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.catalog.download
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.catalog.fingerprint
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.catalog.index
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.catalog.manage
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.catalog.model
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.catalog.people
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.catalog.proposals
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.catalog.quota
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.catalog.runner
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.catalog.settings
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.catalog.setup
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.catalog.thumbnail
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.catalog.tomledit
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.catalog.videojobs
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.catalog.web
    options:
      show_root_heading: true
      heading_level: 3
