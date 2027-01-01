# The HTTP API of the Catalog

Every address `catalog.py serve` answers, as `meteorlink/catalog/web.py` serves them (`Handler.GET`, `do_GET`,
`do_POST`, `POST_NEEDS`), and the two of the first installation (`meteorlink/catalog/setup.py`). The routes of
MeteorLink Campaign are in [its own page](api.md).

## The rules common to every route

| Rule | What the server does |
|---|---|
| Methods | `GET` and `HEAD` everywhere. `POST` only on the routes marked `POST` below. Anything else: 405, `Allow: GET, HEAD` |
| Names | a dataset, a session, a campaign and an event are named by their **ids** (`d=`, `s=`, `id=`), never by a path |
| Not visible | a dataset that is not public for who asks is in no answer; its addresses answer 404 `{"error": "not found"}` |
| A role too low | a `POST`: 403 `{"error": "for a validator only"}`. A `GET` for the team: 404, as if the route did not exist |
| Errors | JSON `{"error": "..."}`. 400 a bad parameter, 404 nothing of that name, 429 and 503 try later (`Retry-After`), 500 `internal error` (never a traceback nor a path) |
| Limits of an address | longer than 2000 characters: 414. More than 20 parameters: 400 |
| A `POST` | JSON only (`Content-Type: application/json`, else 415); an `Origin` that is not the site: 403; a size limit (400); 30 s to arrive (408) |
| Headers | a page or JSON: `X-Content-Type-Options: nosniff`, a `Content-Security-Policy`, `Referrer-Policy: same-origin`. A file, an extract or a video: the first two. A redirection, 304, 405, 416: none of them |

**Who** may call a route is one of the five roles, lowest first: visitor, reader, annotator, validator, admin
(`accounts.CAN`; [Roles](../users/catalog/roles.md)). The routes "with roles" exist only where roles exist: the
`[accounts]` of `catalog.toml`, or `--dev-roles` in development. On a site without roles they answer 404 (`GET`) or 405
(`POST`), except `POST /api/me/name`, which answers 403: nobody is signed in.

## Pages

All of them answer the same page, `static/catalog.html`, which then asks the API. The status says whether the address
names something.

| Address | What | Status |
|---|---|---|
| `/` | the home page: timeline, map, list | 200 |
| `/d/<dataset>` | the page of a dataset: the address to cite | 200, 404; a former id: 301 to the present one |
| `/d/<dataset>/<session>` | the viewer of a session; `?g=<frame>`, and `?proposal=<id>` for the team | 200, 404 |
| `/d/<dataset>/v<n>` | one version: date, note, fingerprints, what changed since | 200, 404 |
| `/c/<campaign>`, `/e/<event>` | the page of a campaign, of an event | 200; 404 when it has no public dataset |
| `/h/<hex>` | 302 to what has this fingerprint (a session, a dataset, a version); 12 hex characters at least | 302, 404 |
| `/objects` | the search of the labelled objects | 200 |
| `/admin`, `/admin/<tab>` | the administration; tabs `datasets`, `manage`, `proposals`, `computations`, `downloads`, `settings`, `roles`, `audit` | 200; 404 without roles |
| `/catalog/*`, `/ui/*`, `/app/*` | the files of the page: a fixed list (`STATIC_FILES`), anything else is 404 | 200, 404 |

## Reading the catalog

Open to every visitor.

| `GET` | Parameters | Answer |
|---|---|---|
| `/api/catalog` | none | the title of the site, `datasets` (a summary of each public one), `events`, `campaigns`, `account` (who is signed in), `roles`, `can` (the role each right needs), `composites`, `video`, `proposals` |
| `/api/dataset` | `id` (a former id works) | its description, `sessions`, `versions` (with `current` and, per session, `still`), `event_info`, `campaign_info`, `reader`, `viewer`, `extract`. For a validator also `thumbnail`, `choices`, `tables`, `table_keys` |
| `/api/campaign`, `/api/event` | `id` | its description, its public `datasets` with their `nights`, and the events (or campaigns) of these datasets |
| `/api/objects` | `class`, `min`, `max` (seconds), `event`, `campaign`, `text` (8 words at most), `sort` = `duration` or `time` | `{total, objects, max, classes}`: 500 objects at most ([the search](catalog-internals.md#the-search-of-the-labelled-objects)) |
| `/api/session` | `d`, `s` | the session: frames, recording bands, FMDT detections, `ground_truth` |
| `/api/thumb.png` | `d` | the thumbnail of a dataset, a PNG with an `ETag` ([Thumbnails](catalog-internals.md#thumbnails)) |
| `/api/quota` | `p=1`: also whether the queue of the proposals is full | what this visitor used and may still use today: `downloads`, `proposals`, `extract_max`, `resets_utc` |

## The viewer

The page of a session is the viewer of MeteorLink Campaign: it asks the same routes as on Campaign, with ids in the
place of a folder. The picture shows the way of the two requests it makes most.

![The browser asks the information once and each frame; the server turns the ids into a folder when the dataset is visible to who asks, limits the decoders to four, and answers JSON or the pixels](../assets/diagrams/dev-catalog-viewer-frames.svg){ width="100%" }

| `GET` | Parameters | Answer |
|---|---|---|
| `/api/replay/info` | `d`, `s`; `all=1`: every track, else the meteors only. `run=<request>`: the tracks of that run (validator; 404 otherwise) | what Campaign's `/api/replay/info` gives for a night, without any folder; `live` is always `false` |
| `/api/replay/frame.png`, `/api/frame.png` | `d`, `s`, `g` (frame); `gain`, `scale`, `auto`, `black`, `white`, `stretch` = `linear`, `sqrt` or `log`; `pack` = `deflate` or `zstd`; `play` = `1` (a playback: the frames that follow are made ready when they are in a video) | a PNG; with `pack`, the same pixels packed (`application/octet-stream`). `X-Frame-Meta`: frame, time, size, levels. 400 a bad parameter, 404 no such frame, 503 busy |
| `/api/replay/ready` | `d`, `s`, `g` | `{ready}`, 0 to 1: how far the frames a playback from `g` needs first are; those of a video are decoded meanwhile |
| `/api/replay/progress` | `d`, `s` | `{frac, what}`: how far the first opening of a session is |
| `/api/gt` | `d`, `s` | the published ground truth as the viewer reads it: `entries`, `classes`, no file, no history |
| `/api/run/live` | `d`, `s` | `{running, waiting}`: the run of a request on this session while it runs (frame, meteors, tracks), and how many wait |

`pack=zstd` exists only where Python has `compression.zstd` (3.14 and later): elsewhere it is a bad parameter, and the
page asks `deflate`.

## Downloads

Open to every visitor, within the limits of the day ([Downloads](catalog-internals.md#downloads)).

| Route | Parameters | Answer |
|---|---|---|
| `GET /api/extract` | `d`, `s`, `a`, `b` (first and last frame), `fmt` = `bin`, `binz`, `fits` or `rms`; `check=1` | a ZIP. With `check=1`: `{first, last, frames, bytes, max_bytes, daily_left, over_daily}`. 413 too heavy, 429 too many, 400 a format without extract |
| `GET /api/video.mp4`, `GET /api/replay/video.mp4` | `d`, `s`, `a`, `b`, the display settings (`gain`, `black`, `white`, `auto`, `stretch`, `scale`, `x y w h`, `speed`), `ov`, and `check=1` | what the video would be: `{first, last, frames, width, height, codec, max_frames, daily_left, over_daily, queue}`. Without `check=1`: 400 |
| `GET /api/replay/video.json` | the query of a video | its [metadata](../metadata-format.md), as an attachment of the same name. Never the position of the camera |
| `POST /api/video/job` | the same, as JSON | `{job, queue}`: the video waits its turn |
| `GET /api/video/job` | `id` | `{job, queue}`: waiting, making, done or failed. For the one who asked |
| `POST /api/video/job/cancel` | `{"id"}` | `{"ok": true}`. For the one who asked |
| `GET /api/video/file` | `id` | the MP4, kept one hour. For the one who asked |
| `GET /api/video/queue` | none | the state of the queue of the videos |
| `GET /api/manifest` | `d`, optional `s`, `fmt` = `txt`, `json` or `curl` | the addresses of the files of a session, or of every session of a dataset |
| `GET /f/<dataset>/<session>/<file>` | byte ranges (`Range`, `If-Range`) | one file of a session: a segment, its times, `session_<time>.json` (made, not copied). 206, 416, 429 |
| `GET /api/detections.csv` | `d`, `s` | the detections of the night as CSV |
| `GET /api/ground_truth.json` | `d`, `s` | the published labels as JSON |
| `GET /api/gt/export` | `d`, `s` | the published labels as an fmdt-check / fmdt-visu `--gt-path` file |

The two `POST` of the videos are the only ones that do something on a site without roles.

## With roles: for everyone

| Route | Who | Body | Answer |
|---|---|---|---|
| `POST /api/proposal` | visitor | `{"d", "s", "name", "file"}`, and `email`, `comment` | `{ok, proposal, left}`: the labels of a visitor (`layer.toFile`) in the queue of the team. 429 beyond 30 tries an hour per address, or the limit of the day |
| `POST /api/me/name` | any account | `{"name"}` | the name the account shows with its labels. 403 without an account |

An annotator, a validator or an admin proposes under the account: `name` is then ignored.

## With roles: for a validator

Each of these needs the role named by `accounts.CAN` for its right: `review`, `describe` and `fmdt` are for a
validator.

| Route | Body or parameters | What |
|---|---|---|
| `GET /api/admin` | `fresh=1`: ask the directory again | what the administration shows: `requests`, `proposals`, `datasets`, `fields`, `fmdt`, `can`. For an admin also `site`, `settings`, `roles`, `members`, `audit`, `downloads`, `removed` |
| `GET /api/composite.png` | `d`, `s`, `a`, `b`, `m` = `max`, `trail` or `time`, crop `x y w h` | the preview of a composite image; 503 without numpy |
| `POST /api/thumbnail` | `{"d", "session", "first", "last", "crop", "mode"}`, or `{"d", "reset": true}` | keeps the choice of a thumbnail, or forgets it |
| `POST /api/admin/dataset` | `{"d", "field", "value"}` | one field of a description: `title`, `summary`, `license`, `doi`, `cite`, `owners`, `event`, `campaign`. An empty value removes an optional one |
| `POST /api/admin/dataset/table` | `{"d", "table", "key", "value"}` | one key of `sensor`, `optics`, `settings` or `position` |
| `GET /api/admin/proposal` | `id` | one proposal and its differences with the published labels (`diff`, or `diff_error`) |
| `GET /api/admin/proposal/file` | `id` | the proposal as a file of labels, with the decisions, for *Proposal…* of MeteorLink Campaign |
| `POST /api/admin/proposal/state` | `{"id", "state"}` | `waiting`, `accepted` or `refused`, for the whole proposal |
| `POST /api/admin/proposal/decide` | `{"id", "decisions", "skip"}` | objects accepted or refused one by one |
| `POST /api/admin/proposal/remove` | `{"ids": [...]}` | proposals taken out of the queue |
| `GET /api/admin/fmdt` | `d`, `s` | the settings of FMDT and their bounds, the requests of the session, what the runner said of its FMDT |
| `POST /api/admin/fmdt/preview` | as a request, below | `{command}`: the exact command a request would run, or the error |
| `POST /api/admin/request` | `{"d", "session", "fmdt": {"hyst_lo", "hyst_hi", "knn_d", "trk_ddev"}}`, and `note`, `more`, `extra`, `live_tracks` | a request of computation in the queue |
| `POST /api/admin/request/cancel` | `{"id"}` | a waiting request cancelled |
| `GET /api/admin/runs` | `d`, `s` | the runs of a session that ended well, the newest first |
| `GET /api/admin/run` | `id`, `f` = `tracks.txt`, `stderr.log`, `fmdt_params.txt` or `run.json` | one file a run left, as an attachment |

A request, a run or a proposal of a dataset this account may not see answers 404, as if it were absent.

## With roles: for an admin

The rights `version`, `datasets` and `admin` of `accounts.CAN`.

| Route | Body or parameters | What |
|---|---|---|
| `POST /api/admin/version` | `{"d", "note", "fingerprint"}` | the next version of a dataset ([Versions](../users/catalog/versions.md)); `fingerprint` is the one the page showed |
| `GET /api/admin/folders` | `root`, `path`; without `root`: the data folders | the sub-folders of a data folder and the recordings they hold |
| `POST /api/admin/dataset/add` | `{"id", "title", "root", "visibility", "sessions": [{"path", "id", "title"}]}`, and `summary`, `license` | a new dataset; `visibility`: `"public"` or a list of groups |
| `POST /api/admin/dataset/remove` | `{"d", "confirm"}`: twice the id | the dataset leaves the site; `{kept}`: where its description went, in `removed/` |
| `POST /api/admin/dataset/restore` | `{"name"}`: one of `removed` of `/api/admin` | the dataset is put back |
| `POST /api/admin/site` | `{"key", "value"}` | `title`, `summary` or `url` of `catalog.toml`; no other key is changed from the site |
| `POST /api/admin/settings` | `{"key", "value"}` | one setting of `settings.toml` |
| `POST /api/admin/roles` | `{"role", "users", "groups"}` | the members of a role, in `roles.toml` |

## The first installation

While the catalog folder has no `catalog.toml`, `catalog.py serve` runs another, smaller server
(`meteorlink/catalog/setup.py`). It stops once the catalog is set up, and the site starts.

| Route | Body | Answer |
|---|---|---|
| `GET /` | | the page of the first installation (`static/catalog/setup.html`) |
| `GET` of its own files | | `setup.js` and the shared style sheets |
| any other `GET` | | 404 `{"error": "this catalog is not set up yet"}` |
| `POST /api/setup/check` | `{"code"}` | `{folder, user}`; a wrong code: 403 |
| `POST /api/setup` | `{"code", "title", "summary", "url", "data_roots", "accounts"}` | writes `catalog.toml` (and `proxy.secret` with accounts), makes the index: `{ok, accounts, secret_file, header, datasets}`. 409 once set up |

It is not started with `--dev-roles`.

## With `--dev-roles`

For development only: the page says its role in a header, so anyone may be admin. Three things differ:

- a request whose `Host` is not this machine (`localhost`, `127.0.0.1`, `::1`, a name ending in `.localhost`) answers 421;
- `/api/admin/folders`, `/api/admin/site` and the three `/api/admin/dataset/add`, `remove`, `restore` answer 403 to
  another machine;
- the roles and the settings go to `roles.dev.toml` and `settings.dev.toml`, never to those of a real site.

The names of the annotators are sent only when the setting `names.publish_annotators` says so (its default is
`publish_annotators` of `catalog.toml`; see [Administration](../users/catalog/administration.md)).
