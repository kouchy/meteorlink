# Security of the Catalog: the code

How the protections listed in [Security of a public site](../users/security.md) are made, and how a new route gets them.
Every protection is named with the function that makes it, in `meteorlink/catalog/`.

## The way of a request

Read the picture from left to right: a request passes each check before it reaches the data, and each check is one
function.

![A request passes the front server, then the checks of who asks, of the role, of what is visible and of the files, before the data are read](../assets/diagrams/dev-catalog-request.svg){ width="100%" }

| The site promises | Made by | Tested in |
|---|---|---|
| The recordings are never written | `model.check_catalog`, `index.cache_of`, readers that only read | `dev/test_catalog.py` (the data byte-identical at the end) |
| A request names ids, never a path | `Catalog.session`, `download.file_path`, `web.STATIC_FILES` | `test_addresses`, `test_downloads` |
| What is not public does not exist | `web._visible`, `Catalog.view`, `Handler.cat`, `Handler.hidden` | `test_site`, `dev/test_accounts.py` |
| Who asks is known from the front server only | `Accounts.login`, `accounts.from_catalog` | `dev/test_accounts.py` |
| Every write is checked | `Handler.POST_NEEDS`, `Handler.admin_body`, `Handler.json_body` | `test_admin`, `test_roles_settings` |
| A file is changed safely | `admin.set_field`, `admin.declare_version`, `tomledit.write` | `test_admin` |
| The first visitor is not the admin | `setup.new_code`, `setup.same_code` | `dev/test_manage.py` |
| Datasets stay inside the data folders | `manage.browse`, `manage.add`, `model.in_roots` | `dev/test_manage.py` |
| The site never runs FMDT | `admin.add_request`; `runner.claim`, `runner.session_folder` | `dev/test_runner.py` |
| No text of a visitor is a command | `video.settings`, `video.make`, `formats/video.py` ([below](#the-programs-the-site-starts)) | `dev/test_video.py` (the settings refused) |
| One visitor cannot take it all | `quota.Daily`, `download.Limits`, the semaphores of `web.py` | `test_downloads`, `test_proposals`, in part ([Bounded work](#bounded-work)) |
| No address is kept | `proposals.place_of`, `quota.Daily.place` | `test_proposals` |

The tests named without a file are functions of `dev/test_catalog.py`.

## The principles

### Nothing is written in the data

The readers open the recordings for reading only, and compute nothing into the nights: the tracks shown are those
the recording left. The site writes in two places only:

- the **catalog folder**: the descriptions edited by the validators (`datasets/`), three keys of `catalog.toml` (`title`,
  `summary`, `url`: `admin.set_site`), the descriptions of the datasets removed (`removed/`), the thumbnails chosen, the
  requests of computation (`requests/`), the proposals (`proposals/`), the settings, the roles, the names the accounts
  chose (`people.json`), the logs;
- the **cache**: the index, the extracts and videos waiting to be sent, the daily counts.

The server refuses to start when the catalog folder or the cache is inside one of the `data_roots`
(`model.check_catalog`; `index.cache_of` checks the cache again each time the index is read). The recording library is
told that no night is being written and that nothing is computed (`web.prepare`: `replay.set_traj_dir(None)`,
`replay.set_follow(False)`).

**Why.** A recorded night cannot be made again. Whatever happens to the site (a bug, a site taken over), the
recordings stay as the camera wrote them, and their fingerprints stay true.

### The first visitor does not become the admin

While there is no `catalog.toml`, `catalog.py serve` shows the page of the first installation (`setup.py`), a server apart
that knows nothing else. It accepts nothing, and says nothing of the machine, without a code of 60 bits made at each start
(`setup.new_code`: 12 characters of an alphabet of 31, from `secrets`) and printed on the machine only. The code is
compared in constant time (`setup.same_code`); a wrong one answers 403 before anything else is read. `setup.write` checks
everything before it writes (`model.check_catalog` on the text it is about to write), never replaces a file
(`tomledit.create`), removes what it made if a later step fails, and answers 409 to a second call. The server is never
started again once `catalog.toml` exists (`setup.needed`), and never with `--dev-roles`.

### Datasets added from the site stay inside the data folders

Only an admin adds or removes a dataset (`manage.py`, the right `datasets` of `accounts.CAN`). The page lists the
sub-folders of `data_roots`, no link followed, nothing above (`manage.browse`: 500 folders at most in one answer);
this is the only answer that names folders of the machine. A new description goes through the same checks as one
written by hand, with the whole catalog (a recording that belongs to another dataset, perhaps under embargo, is
refused), and who sees it must be said: nothing becomes public by omission. Removing asks the id twice
(`manage.remove`) and moves the description to `removed/`: no route deletes a description, and none touches a
recording. The id of a removed dataset is not given to another one (`manage.add` refuses it). With `--dev-roles`,
where anyone may say admin, these routes answer the machine itself only.

### A request names ids, never a path

A dataset and a session are asked by their **ids** (`model.ID_RE`: lower-case letters, digits and `-`), looked up in
the index (`Catalog.session`). Every path of the index was checked by `catalog.py index`: it stays under one of the
`data_roots` (`model.inside`, `model.in_roots`: no `..`, no link that leads out, no whole path elsewhere), one folder
belongs to one session, and a session folder that holds a link leading out of it is not indexed (`model.strangers`). A
relative path that exists under several of them is refused, so that the recordings published are never a matter of
order. `data_roots` can be changed on the machine only: no route writes it. A session whose folder was replaced by a
link since the index was built is not served (`Catalog.session` compares its real path with the one of the index).

The files follow the same rule:

- `/f/<dataset>/<session>/<file>` (`web.FILE_PATH_RE`): the name is **compared** with the files of that session
  (`download.file_path`: segments and their times), never joined to a folder. The file is opened without following a
  link and must be a plain file (`download.open_plain`): a link put in the folder since the index is not served.
- A file a run left (`/api/admin/run`) is one of four names (`runner.RESULT_FILES`), opened from the folder of the run
  without following a link, the folder included, and 64 MB at most.
- `session_<time>.json` is made by the server from what it keeps of the camera (image size and format), not copied.
- The files of the page are a **fixed list** (`web.STATIC_FILES`): an address is never turned into a path. The
  modules of MeteorLink Campaign that drive a night are not in it.

**Why.** No crafted address can reach a file the catalog did not choose to publish: no `../`, no encoded slash, no
link.

### What is not public does not exist

A dataset whose `visibility` is a list of groups exists only for the accounts of these groups and for the admins.
For everybody else it is in no list, no timeline, no search, and its pages, files, frames and fingerprint (`/h/`)
answer `404`, as an address that never existed. The rule is one function (`web._visible`), and every request goes
through the catalog it may see (`Handler.cat()`, which asks `Handler.seen()` for the groups of the account and
`Catalog.view` for the catalog of these groups). The requests, runs and proposals of such a dataset are hidden in
the same way (`Handler.unseen()`, `Handler.hidden()`). The `GET` routes of administration (`/api/admin...`) answer `404`,
not `403`, to whoever may not use them.

**Why.** An embargoed dataset must not leak by its title, its size, or a different error.

### Every write is checked by the server

The page shows or hides buttons for comfort; the **server** decides.

- **Who asks.** The Catalog never sees a password. The front server signs people in (LDAP) and passes the login in
  a header it sets itself. The Catalog takes that header only from a connection of this machine (`127.0.0.1`, `::1`),
  and only with the secret of the front server (`proxy_secret_file`, sent in `X-Catalog-Proxy`), compared in constant
  time (`Accounts.login`). Without that secret, the server refuses to start with `[accounts]`
  (`accounts.from_catalog`), unless `catalog.toml` says in words that any process of the machine may say any login (a
  test machine). `accounts.startup_notes` prints what is weak: no `ldap3`, a directory read without encryption, a
  server that listens on another address than the machine.
- **What they may do.** Each route for authenticated users names what it needs: in `Handler.POST_NEEDS`, a key of the
  one table `accounts.CAN` (`/api/thumbnail` asks a validator through `Handler.admin_body`) (see [who may do
  what](../users/catalog/roles.md)). The role comes from `roles.toml` and the LDAP groups; a `roles.toml` that cannot
  be read is never taken (the last good one stays).
- **From this site only.** A `POST` that carries the `Origin` of another site is refused (`Handler.same_site` compares
  it with the `Host`, or with `url` of `catalog.toml`). A `POST` must carry JSON (`Content-Type: application/json`)
  and stay under a size fixed per route (`Handler.json_body`: 4 kB by default, 64 kB for the roles and a new dataset,
  512 kB for the decisions of a proposal, 6 MB at most for a proposal). Only `GET`, `HEAD` and `POST` exist; any other
  method answers `405`.
- **What is kept is checked.** A description is written only if the file read back is the old one with that one
  change (`admin.set_field`, `admin.set_table_key`, `admin.set_site`, `admin.declare_version`; the same in
  `Settings.set` and `accounts.set_role`), and the new file takes the place of the old one in one step
  (`tomledit.write`). A proposal keeps only checked fields (`proposals.clean_entry`, `clean_name`, `clean_email`,
  `clean_comment`), and must be plausible for its session (`proposals.plausible`). A visitor cannot propose under the
  name of someone of the team (`Handler.taken_names`). A request of computation is checked against the bounds of
  [FMDT](https://github.com/alsoc/fmdt) (`fmdtparams.check_fmdt_params`, `check_fmdt_more`, `check_fmdt_extra`), and
  checked again by the runner, which reads the queue as "only a file" (`admin.read_request`: a plain file, no link,
  64 kB at most; `runner.run` checks the settings again).
- **Every change is said.** A write ends with a line of the audit log (`admin.audit`); when the line cannot be written,
  the action answers an error.
- **The site never runs FMDT.** The runner does (`catalog.py run-requests`), a program apart, which
  may run under its own account: a site taken over gets no more than the right to put valid requests in a queue of
  fifty ([The runner of the requests](../users/catalog/runner.md)). The runner takes the folder of a session from
  the index and refuses it outside its own data roots (`runner.session_folder`), builds the command from numbers and
  from options the `--help` of its FMDT lists (`runner.command`), and never overwrites a run.
- **Development roles stay local.** With `serve --dev-roles` the page says its role, so anybody may say admin. Then
  only the public datasets exist (`Handler.seen`), the site uses `settings.dev.toml` and `roles.dev.toml`, a request
  whose `Host` is not this machine is refused with 421 (`Handler.foreign_host`: a page of another site pointed at
  `127.0.0.1` cannot use it), the folders of the data are shown and datasets added to this machine only
  (`Handler.not_local`), and `--dev-roles` never runs together with `[accounts]` (`web.prepare`).

**Why.** Anything the page does, a script can do without the page. The only proof of a role is what the front server
says, on a connection it alone can make.

### The programs the site starts

The server starts `ffmpeg` and `ffprobe` itself, and nothing else. The picture shows the three ways that lead to
a program; only the last one, FMDT, leaves the site for another process, the runner.

![A video asked goes through the queue of the videos to ffmpeg; a dataset of format video is read by ffprobe and ffmpeg; a run of FMDT goes through the requests folder to the runner, a separate program](../assets/diagrams/dev-catalog-programs.svg){ width="100%" }

| What it starts | When | Limits |
|---|---|---|
| `ffmpeg -encoders` (`video.encoder`) | once, the first time a page asks whether videos can be made | 20 s |
| `ffmpeg … -i pipe:0 … -f mp4 <file>`, through `nice -n 10` when there is one (`video.make`) | a video of the queue. The frames are written on its standard input, the file is in `cache/videos/` | `videos.workers` at a time (1 by default, 4 at most), `videos.max_frames` frames (1500 at most), 1920 × 1200 pixels, `-threads 2`, killed after 300 s |
| `ffprobe … <file>` (`formats/video.py`, `probe_file`) | a session of a dataset of format `video` is opened. What it says is kept while the file does not change | 60 s; 300 s when the frames must be counted |
| `ffmpeg … -i <file> … -` (`formats/video.py`, `File`) | a frame of such a session is shown, or drawn in a thumbnail or a video | 32 frames and 64 MB at a time; given up after 60 s, looked at between two frames. A file without index (`.ts`, `.h264`…: `NO_INDEX_RE`) keeps its `ffmpeg` open between two requests: one process per file read, **their number not bounded**, until its session is let go (`review.get_night` keeps seven at most) |

What is in the arguments:

- they are a **list**, given to `subprocess` without a shell: a space, a quote or a `;` in a name is only a character;
- from the visitor: the numbers `video.settings` and `video.plan` checked (they become a size and a rate; the gain, the
  levels and the crop are applied in Python, before ffmpeg), and the host name of the address written in the metadata when
  `url` is not set in `catalog.toml` (`Handler.base_url` takes a host name only);
- from the descriptions: the title, the licence and the owners, each in one `-metadata key=value`, on one line and cut at
  300 characters;
- the files: the video files of the session folder, by their whole path or with `./` before the name (`_arg`), so that a
  name starting with `-` is never an option; the file written has a name made by the server.

What ffmpeg says on its errors is never sent: the visitor reads *this video could not be made*.

**Why in the site, when FMDT is not?** A video is short, bounded, and a visitor waits for it; a run of FMDT lasts for
hours and its options are chosen by a person. **What it costs:** ffmpeg decodes the files of a dataset of format
`video` under the account of the site. Publish only files you trust, and keep ffmpeg up to date.

`catalog.py fingerprint` and `index`, in a terminal, read such a dataset with the same two programs.

### Bounded work

A public site must not be stopped by one visitor, nor fill its disks.

| What | Bound | Where |
|---|---|---|
| frames decoded at the same time | 4 | `web.DECODERS` |
| sessions read at the same time | 2; the answer of a session made once and kept | `web.SESSIONS`, `web.READ`, `web.BODIES` |
| extracts | 2 made at a time, 4 made or being sent, one per address at a time, 20 per address in ten minutes | `download.py`, `downloads.extracts_per_10min` |
| one extract | 2 GB of frames by default (10 GB at most), its weight checked before it is made | `downloads.extract_max_gb` |
| the disk of the cache | an extract is refused (503) when less than four times its size and 2 GB are free | `Handler.get_extract` |
| files of a session | 16 sent at a time, 600 per address in ten minutes | `download.FILES`, `downloads.files_per_10min` |
| bytes a day | 20 GB per place without an account (default), no limit for an account (default) | `quota.py`, `downloads.*_daily_gb` |
| a slow download | cut when still under 32 KB/s on average after 5 minutes | `download.SLOW_AFTER`, `SLOW_RATE` |
| videos | a queue: `videos.workers` made at a time, `videos.queue_max` waiting, limits per place and per day | `videojobs.py`, `videos.*` |
| proposals | per place and per day, 30 tries per address and hour, 2 read at a time, 6 MB a request, 300 waiting, 600 files | `proposals.py`, `proposals.*` |
| the body of a `POST` | sent within 30 seconds in all | `web.BODY_DEADLINE` |
| a connection that sends nothing | closed after 30 seconds | `Handler.timeout` |
| an address | 2000 characters, 20 parameters | `Handler.do_GET` |

The tests cover the daily limit of the downloads, the extracts per ten minutes and their largest size, the videos per
visitor, per day and their length, the proposals per day, the full queue of the proposals and the time given to a
body. **No test covers** the semaphores (`DECODERS`, `SESSIONS`, `EXTRACTS`, `SENDING`, `FILES`), the files per ten
minutes, the slow downloads that are cut, nor the free space of the disk of the cache: check these by hand when you
change them.

A **place** is an IPv4 address, or the `/56` of an IPv6 address (what a provider gives one home), or the IPv4 address
within an IPv6 one (mapped, 6to4, Teredo). What a download needs is held when it starts and given back at its end,
so that downloads at the same time cannot pass the daily limit together. A refusal says when to try again
(`429` or `503` with `Retry-After`, `Handler.send_busy`). The limits are changed by an admin on
**Administration → Settings**; a value that is not valid takes its default, so a typo never opens a limit
([Settings](../users/catalog/administration.md#settings)).

### Privacy

- **No address is kept.** The daily counts (`cache/quota.json`, `quota.Daily`) and the proposals keep a **keyed hash**
  of the place (`proposals.place_of`; HMAC-SHA256 with `proposals/.key`, made once, mode `0600`), never the address.
  The counts are forgotten at 00:00 UTC.
- **The download log says what, not who**: no address, no name ([Logs of the Catalog](../users/catalog-logs.md)).
- **The logs and the proposals are closed** to the other accounts of the machine: folders `0750`, files `0640`
  (`download.log_file` for the logs; `proposals._lock` and `proposals._write` for the proposals).
- **The e-mail and the comment of a proposal** are seen by the validators and the admins only: never published, never
  in the audit log, never in the file for MeteorLink Campaign.
- **Names.** The names of the annotators are published only when `names.publish_annotators` says so; a name may be
  withdrawn on its owner's request (`names.withdrawn`). Every label that leaves the site goes through one function
  (`Handler.read_session`), which applies these settings; the credit of a visitor in a note is masked by
  `Handler.public_note`.
- **No cache between.** With accounts, the JSON answers are `Cache-Control: private, no-store`: what one account sees
  is never kept by a cache for another.

!!! note
    The front server keeps its own access log, with the addresses of the visitors. Its retention is the business of
    the front server, not of the Catalog.

### The answers themselves

A page or a JSON answer carries these headers; a file, an extract or a video, the first two; a redirection, a 304, a 405
or a 416, none:

| Header | Value | Why |
|---|---|---|
| `Content-Security-Policy` | `default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'` (plus the origin of the map tiles, when `[map]` gives one) | only the scripts of this site run (`wasm-unsafe-eval` lets the page compile its own zstd decoder of the frames, a file of this site): a name or a note written by a visitor cannot run code; the site cannot be framed by another |
| `X-Content-Type-Options` | `nosniff` | a downloaded file is never read by the browser as a page or a script |
| `Referrer-Policy` | `same-origin` | the address of a page is not sent to other sites |

An error never sends a traceback nor a path: the visitor gets `{"error": "internal error"}` (`Handler.do_GET`,
`Handler.do_POST`). A message of the readers, which may name a path, is not passed on. The address of the tiles of the
map, the only other origin the policy allows for images, is checked when `catalog.toml` is read (`model.check_map`:
`https` only).

## How a new route is protected by default

A developer who adds a route gets these protections without asking for them:

- **A `GET` route that is not in the table `Handler.GET`** falls to the fixed list of static files, and answers `404`.
- **A `POST` route that is not dispatched by `Handler.do_POST`** answers `405`; `PUT`, `DELETE`, `PATCH` and
  `OPTIONS` always do.
- **A route for authenticated users** added to `Handler.POST_NEEDS` with a key of `accounts.CAN` gets, through
  `Handler.admin_body`: `405` on a site without roles, `403` for a role too low, the check of the `Origin`, JSON only,
  a size limit and a time limit for the body.
- **Any route** that reads the catalog through `Handler.cat()` sees only what the asker may see: a hidden dataset is
  `404` without any extra code.
- **Any error** answers `500 {"error": "internal error"}`, without traceback nor path; the answers carry the
  headers above.

What is **not** automatic: a new `POST` route added directly to `Handler.do_POST` (as `/api/video/job` or
`/api/me/name`) must read its body with `Handler.json_body` (`Origin`, JSON, size, time) and check the role itself.
Prefer `POST_NEEDS` for anything an authenticated user does. The tests of the routes and the roles are in
`dev/test_catalog.py`, `dev/test_accounts.py` and `dev/test_manage.py` ([Tests and local demos](testing.md)).

MeteorLink Campaign has a stricter default, for a different setting (a closed Wi-Fi, no public): every `POST` is for
operators unless listed in `roles.OPEN_POST` ([Several people at once](campaign-internals.md#what-the-server-enforces)).
