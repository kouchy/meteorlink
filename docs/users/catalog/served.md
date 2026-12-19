# Addresses and protections

Every address the server answers, and what keeps the data and the site safe. Why it is safe to open, in plain words: [Security](../security.md).

## What is served

| address | what |
|---|---|
| `/` | the page (`static/catalog.html`, `static/catalog/`): the timeline and the list of the datasets |
| `/c/<campaign>` | the page of a campaign: its description, its nights dataset by dataset, its datasets |
| `/e/<event>` | the page of an event (a shower, a fireball): the same, for the datasets that recorded it, and their campaigns |
| `/d/<dataset>` | the page of a dataset: the address to cite. A former id leads to the present one (301) |
| `/d/<dataset>/v<n>` | one of its versions: date, note, fingerprints, what changed since |
| `/d/<dataset>/<session>?g=<frame>` | the viewer of a session |
| `/h/<fingerprint>` | leads (302) to what has this fingerprint: a session, a dataset, a version; 12 hex characters at least |
| `/api/catalog` | the public datasets, their events and campaigns |
| `/api/dataset?id=` | one dataset: description, sessions, how to read its files |
| `/api/campaign?id=` | one campaign: description, its public datasets and the times of their sessions, their events |
| `/objects` | the search of the labelled objects ([search](site.md#the-search-of-the-labelled-objects)) |
| `/api/objects?class=&min=&max=&event=&campaign=&text=&sort=duration\|time` | the labelled objects of the public sessions, 500 at most and how many in all |
| `/api/event?id=` | one event: description, its public datasets and the times of their sessions, their campaigns |
| `/api/session?d=&s=` | one session: frames, recording bands, ground truth, FMDT detections |
| `/api/thumb.png?d=` | the thumbnail of a dataset ([Thumbnails](site.md#thumbnails)), made once, checked again by the browser (`ETag`) |
| `/api/frame.png?d=&s=&g=` | one frame as a PNG (`gain`, `scale`, `black`, `white`, `auto`, `stretch`) |
| `/api/replay/info?d=&s=&all=` | the viewer: what MeteorLink Campaign's `/api/replay/info` gives for a night, without folder |
| `/api/replay/frame.png?d=&s=&g=` | the viewer: the same as `/api/frame.png` |
| `/api/replay/progress?d=&s=` | the viewer: how far the first opening of a session is |
| `/api/gt?d=&s=` | the viewer: the published ground truth, read only (no file, no history) |
| `/api/gt/export?d=&s=` | the published ground truth as an fmdt-check / fmdt-visu `--gt-path` file |
| `/api/ground_truth.json?d=&s=` | the published ground truth as JSON |
| `/api/detections.csv?d=&s=` | the FMDT detections of a session as CSV |
| `/api/extract?d=&s=&a=&b=&fmt=` | an extract: frames `a` to `b`, `fmt` `bin` or `binz`, as a ZIP; `&check=1`: its weight only |
| `/api/video.mp4?d=&s=&a=&b=` (or `/api/replay/video.mp4`, the address of the page shared with Campaign) | a video of frames `a` to `b`, with `gain`, `stretch`, `auto`, `black`, `white`, `scale`, `x y w h`, `speed`; `&check=1`: its size only; 404 without ffmpeg |
| `/api/manifest?d=[&s=][&fmt=json]` | the addresses of the files of a session, or of every session of a dataset |
| `/f/<dataset>/<session>/<file>` | one file of a session: a segment, its times, `session_<time>.json` (made, not copied). Byte ranges |

Only `GET` and `HEAD`. A dataset that is not public is in none of these answers and its address answers 404.

With roles (the `[accounts]` of `catalog.toml`, or `--dev-roles` in development), each for the role it needs (`accounts.CAN`, see [Accounts](accounts.md)); without roles none of them exists:

| address | what |
|---|---|
| `/api/composite.png?d=&s=&a=&b=&m=` | the preview of a composite: frames `a` to `b`, mode `max`, `trail` or `time`, crop `x y w h` |
| `POST /api/thumbnail` | JSON `{"d", "session", "first", "last", "crop", "mode"}` keeps a choice; `{"d", "reset": true}` forgets it. JSON only, from the site itself |
| `/admin` | the page of the admins ([Administration](administration.md)); 404 without roles |
| `/api/admin` | what that page shows: the fields of the datasets, the queue of requests, the downloads, the audit log |
| `POST /api/admin/dataset` | `{"d", "field", "value"}`: one field of the description of a dataset (an empty value removes an optional field) |
| `POST /api/admin/request` | `{"d", "session", "fmdt": {"hyst_lo", "hyst_hi", "knn_d", "trk_ddev"}, "note"}`: a request of computation |
| `POST /api/admin/request/cancel` | `{"id"}`: a waiting request cancelled |
| `POST /api/admin/version` | `{"d", "note", "fingerprint"}`: the next version of a dataset declared (admin; see [Fingerprints and versions](describe.md#fingerprints-and-versions)) |
| `POST /api/proposal` | `{"d", "s", "name", "file"}`: the labels of a visitor (`layer.toFile`) in the queue of the admins; 405 without roles, 429 beyond 30 an hour per address |
| `/api/admin/proposal?id=` | one proposal and its differences with the published ground truth (`diff`, or `diff_error`) |
| `/api/admin/proposal/file?id=` | the proposal as a file of labels with `proposed_by`, for *Proposal…* of MeteorLink Campaign |
| `POST /api/admin/proposal/state` | `{"id", "state"}`: `waiting`, `accepted` or `refused` |
| `POST /api/admin/proposal/remove` | `{"ids": [...]}`: proposals taken out of the queue (their files removed) |
| `/api/admin/run?id=&f=` | one file a run left (`tracks.txt`, `stderr.log`, `fmdt_params.txt`, `run.json`), as an attachment |
| `/api/admin/runs?d=&s=` | the runs of a session that ended well, the newest first (the viewer of an admin offers them) |
| `/api/replay/info?d=&s=&run=` | an admin's: the tracks of that run instead of the night's (404 for a visitor, another session, or tracks changed since the run) |
| `/api/dataset?id=` | also gives the choice kept, as `thumbnail` |
The names of the annotators are sent only with `publish_annotators = true`.

## What protects the data and the site

- **Nothing is written in the data.** The readers open files for reading only and compute nothing into the nights;
  the tracks shown are those the recording left (`tracks.txt`, saved trajectories). The only folder written is the
  cache of the catalog (`index.json`, the extracts being sent in `tmp/`) and the folder of the catalog: thumbnails
  chosen (`thumbnails/`), descriptions edited by an admin (`datasets/`), requests (`requests/`), logs (`logs/`). Both
  are refused inside the data.
- **A request names ids, never a path.** The ids are looked up in the index. A session whose folder was replaced by
  a link since the index was built is not served; a session holding a link that leads out of its folder is refused
  by `index`. One folder belongs to one session.
- **What is not public does not exist** for a visitor: no list, no address, no error tells it apart from nothing.
- **A file is asked by its name, never by a path**: `/f/` compares the name with the files of the session (segments
  and their times only) and never joins it to a folder. The name of a segment is its start time: it is public, as
  in the manifest; the folders are not.
- **Bounded work**: four frames decoded and two sessions read at a time, the answer of a session is made once and
  kept, the caches are bounded. An image is kept by the browser only (ten minutes).

What the Python server does not do, and **the front server must**: HTTPS, a limit of connections and of requests
per address, a time limit to receive a request (a slow client otherwise keeps a thread), buffering of the
requests. Without a front server, listen on this machine only (the default).

The limits per address (extracts, files) use the address of the connection. Behind a front server on the same
machine (a connection from 127.0.0.1 or ::1) they use `X-Real-IP`, which the front server must **set itself**, never
pass on: with nginx, `proxy_set_header X-Real-IP $remote_addr;`. An extract may take minutes to make before its
first byte: `proxy_read_timeout 600s;` on `/api/extract`, `/api/video.mp4` and `/api/replay/video.mp4`, and `proxy_max_temp_file_size 0;` so that nginx does not
copy 2 GB a second time. `system/nginx-catalog.conf` is an example of all this to adapt (not tried here: no nginx
on this machine). Set `url` in `catalog.toml`: the links of a manifest are then never made from the `Host`
a visitor sent.

Known limits, to settle before the site is opened: the free text of a label (`note`) is published as written;
`groundtruth.STORES` keeps one small object per session visited; the first visit of a session reads the `.csv` of
every segment of the night (seconds on a NAS) while the other first visits wait.
