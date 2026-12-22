# Security of the Catalog

MeteorLink Catalog is meant to be opened to the public: anybody may browse the datasets, look at the frames and
download them. This page says what protects the recordings and the server, and why. The details are in the
[Catalog reference](catalog/served.md#what-protects-the-data-and-the-site); the code is in `meteorlink/catalog/`, mainly
`web.py` (the routes), `accounts.py`, `download.py`, `quota.py`, `settings.py` and `proposals.py`.

The rules below are few and checked in one place each. The code is reviewed regularly against them.

## The principles

### Nothing is written in the data

The readers open the recordings for reading only, and compute nothing into the nights: the tracks shown are those
the recording left. The site writes in two places only:

- the **catalog folder**: descriptions edited by the validators (`datasets/`), chosen thumbnails, requests of computation
  (`requests/`), proposals (`proposals/`), settings, roles, logs;
- the **cache**: the index, the extracts and videos waiting to be sent, the daily counts.

The server refuses to start when the catalog folder or the cache is inside `data_root`.

**Why.** A recorded night cannot be made again. Whatever happens to the site (a bug, a site taken over), the
recordings stay as the camera wrote them, and their fingerprints stay true.

### A request names ids, never a path

A dataset and a session are asked by their **ids**, looked up in the index. Every path of the index was checked by
`catalog.py index`: it stays under `data_root` (no `..`, no absolute path, no link that leads out), and one folder
belongs to one session. A session whose folder was replaced by a link since the index was built is not served.

The files follow the same rule:

- `/f/<dataset>/<session>/<file>` (`web.FILE_PATH_RE`): the name is **compared** with the files of that session
  (segments and their times), never joined to a folder. A link put in the folder since the index is not served.
- `session_<time>.json` is made by the server from what it keeps of the camera (image size and format), not copied.
- The files of the page are a **fixed list** (`web.STATIC_FILES`): an address is never turned into a path. The
  modules of MeteorLink Campaign that drive a night are not in it.

**Why.** No crafted address can reach a file the catalog did not choose to publish: no `../`, no encoded slash, no
link.

### What is not public does not exist

A dataset whose `visibility` is a list of groups exists only for the accounts of these groups and for the admins.
For everybody else it is in no list, no timeline, no search, and its pages, files, frames and fingerprint (`/h/`)
answer `404`, as an address that never existed. The rule is one function (`web._visible`), and every request goes
through the catalog it may see (`Handler.cat()`). The requests, runs and proposals of such a dataset are hidden in
the same way (`Handler.unseen()`, `Handler.hidden()`). The `GET` routes of administration (`/api/admin...`) answer `404`,
not `403`, to whoever may not use them.

**Why.** An embargoed dataset must not leak by its title, its size, or a different error.

### Every write is checked by the server

The page shows or hides buttons for comfort; the **server** decides.

- **Who asks.** The Catalog never sees a password. The front server signs people in (LDAP) and passes the login in
  a header it sets itself. The Catalog takes that header only from a connection of this machine (`127.0.0.1`, `::1`),
  and only with the secret of the front server (`proxy_secret_file`, sent in `X-Catalog-Proxy`). Without that
  secret, the server refuses to start with `[accounts]`, unless `catalog.toml` says in words that any process of
  the machine may say any login (a test machine).
- **What they may do.** Each route for authenticated users names what it needs: in `Handler.POST_NEEDS`, a key of the one table
  `accounts.CAN` (`/api/thumbnail` asks a validator through `Handler.admin_body`) (see [who may do what](catalog/roles.md#who-may-do-what)). The role comes from `roles.yaml` and the
  LDAP groups; a `roles.yaml` that cannot be read is never taken (the last good one stays).
- **From this site only.** A `POST` that carries the `Origin` of another site is refused (it is compared with the
  `Host`, or with `url` of `catalog.toml`). A `POST` must carry JSON (`Content-Type: application/json`) and stay
  under a size fixed per route. Only `GET`, `HEAD` and `POST` exist; any other method answers `405`.
- **What is kept is checked.** A description is written only if the file read back is the old one with that one
  change. A proposal keeps only checked fields. A request of computation is checked against the bounds of [FMDT](https://github.com/alsoc/fmdt), and
  checked again by the runner, which reads the queue as "only a file".
- **The site never runs a command.** FMDT is run by the runner (`catalog.py run-requests`), a program apart, which
  may run under its own account: a site taken over gets no more than the right to put valid requests in a queue of
  fifty ([The runner of the requests](catalog/runner.md)).
- **Development roles stay local.** With `serve --dev-roles` the page says its role, so anybody may say admin. Then
  only the public datasets exist, the site uses `settings.dev.yaml` and `roles.dev.yaml`, a request whose `Host` is
  not this machine is refused (a page of another site pointed at `127.0.0.1` cannot use it), and `--dev-roles`
  never runs together with `[accounts]`.

**Why.** Anything the page does, a script can do without the page. The only proof of a role is what the front server
says, on a connection it alone can make.

### Bounded work

A public site must not be stopped by one visitor, nor fill its disks.

| What | Bound | Where |
|---|---|---|
| frames decoded at the same time | 4 | `web.DECODERS` |
| sessions read at the same time | 2; the answer of a session made once and kept | `web.SESSIONS`, `web.BODIES` |
| extracts | 2 made at a time, 4 made or being sent, one per address at a time, 20 per address in ten minutes | `download.py`, `downloads.extracts_per_10min` |
| one extract | 2 GB of frames by default (10 GB at most), its weight checked before it is made | `downloads.extract_max_gb` |
| files of a session | 16 sent at a time, 600 per address in ten minutes | `download.FILES`, `downloads.files_per_10min` |
| bytes a day | 20 GB per place without an account (default), no limit for an account (default) | `quota.py`, `downloads.*_daily_gb` |
| a slow download | cut when still under 32 KB/s on average after 5 minutes | `download.SLOW_AFTER`, `SLOW_RATE` |
| videos | a queue: `videos.workers` made at a time, `videos.queue_max` waiting, limits per place and per day | `videojobs.py`, `videos.*` |
| proposals | per place and per day, 30 tries per address and hour, 2 read at a time, 6 MB a request, 300 waiting, 600 files | `proposals.py`, `proposals.*` |
| the body of a `POST` | sent within 30 seconds in all | `web.BODY_DEADLINE` |
| a connection that sends nothing | closed after 30 seconds | `Handler.timeout` |
| an address | 2000 characters, 20 parameters | `Handler.do_GET` |

A **place** is an IPv4 address, or the `/56` of an IPv6 address (what a provider gives one home), or the IPv4 address
within an IPv6 one (mapped, 6to4, Teredo). What a download needs is held when it starts and given back at its end,
so that downloads at the same time cannot pass the daily limit together. A refusal says when to try again
(`429` or `503` with `Retry-After`). The limits are changed by an admin on *Administration > Settings*; a value that
is not valid takes its default, so a typo never opens a limit ([Settings](catalog/administration.md#settings)).

### Privacy

- **No address is kept.** The daily counts (`cache/quota.json`) and the proposals keep a **keyed hash** of the place
  (HMAC-SHA256 with `proposals/.key`, made once, mode `0600`), never the address. The counts are forgotten at 00:00
  UTC.
- **The download log says what, not who**: no address, no name ([Logs of the Catalog](catalog-logs.md)).
- **The logs and the proposals are closed** to the other accounts of the machine: folders `0750`, files `0640`.
- **The e-mail and the comment of a proposal** are seen by the validators and the admins only: never published, never in the audit log,
  never in the file for MeteorLink Campaign.
- **Names.** The names of the annotators are published only when `names.publish_annotators` says so; a name may be
  withdrawn on its owner's request (`names.withdrawn`). Every label that leaves the site goes through one function
  (`Handler.read_session`), which applies these settings.
- **No cache between.** With accounts, the JSON answers are `Cache-Control: private, no-store`: what one account sees
  is never kept by a cache for another.

!!! note
    The front server keeps its own access log, with the addresses of the visitors. Its retention is the business of
    the front server, not of the Catalog.

### The answers themselves

The answers with a body carry these headers (a file sent as a download: the first two); a redirection or a 304, 405 or 416 carries none:

| Header | Value | Why |
|---|---|---|
| `Content-Security-Policy` | `default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'` (plus the origin of the map tiles, when `[map]` gives one) | only the scripts of this site run (`wasm-unsafe-eval` lets the page compile its own zstd decoder of the frames, a file of this site): a name or a note written by a visitor cannot run code; the site cannot be framed by another |
| `X-Content-Type-Options` | `nosniff` | a downloaded file is never read by the browser as a page or a script |
| `Referrer-Policy` | `same-origin` | the address of a page is not sent to other sites |

An error never sends a traceback nor a path: the visitor gets `{"error": "internal error"}`. A message of the readers,
which may name a path, is not passed on.

## What the front server must do

The Python server listens on this machine only (`--bind 127.0.0.1`, the default) and leaves to a front server what
it does not do:

- **HTTPS**;
- a **limit of connections and of requests per address**;
- **time limits** to receive a request (a slow client otherwise keeps a thread of the catalog), and buffering of the
  requests;
- **`X-Real-IP`**, set by itself from the address of the connection, **never passed on**: the limits per address count
  on it;
- the headers of the login (`X-Remote-User`, `X-Catalog-Proxy`, `X-Catalog-Role`, `X-Catalog-Login`) **set by
  itself or emptied**, never passed on from the visitor. nginx passes every header on by default;
- long time limits and no temporary copy for the extracts, videos and files, which may take minutes and weigh
  gigabytes.

Set `url` in `catalog.toml` to the address of the site: the links of a manifest are then never made from the `Host`
a visitor sent, and the `Origin` of a `POST` is compared with it.

`system/nginx-catalog.conf` is an example of all this, to adapt (it was not yet tried on a production server).
Its main lines:

```nginx
limit_req_zone  $binary_remote_addr zone=catalog_req:10m rate=20r/s;
limit_conn_zone $binary_remote_addr zone=catalog_conn:10m;

server {
    listen 443 ssl;
    # ...certificates...
    client_header_timeout 10s;
    client_body_timeout   10s;
    client_max_body_size  8m;     # a proposal of labels: up to 6 MB
    limit_conn catalog_conn 16;
    limit_req  zone=catalog_req burst=60 nodelay;

    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;     # SET here, never passed on
    proxy_set_header X-Remote-User "";           # without an authentication here: emptied
    proxy_set_header X-Catalog-Proxy "";
    proxy_set_header X-Catalog-Role "";
    proxy_set_header X-Catalog-Login "";

    location / { proxy_pass http://127.0.0.1:8080; proxy_read_timeout 60s; }
    location ~ ^/api/(extract|video\.mp4|replay/video\.mp4)$ {
        proxy_pass http://127.0.0.1:8080;
        proxy_read_timeout 600s;
        proxy_buffering off;
        proxy_max_temp_file_size 0;
    }
    # and /f/ (the files of a session) the same way, with proxy_read_timeout 120s
}
```

This example has no sign-in: it empties the headers of the login, so everybody is a visitor. With
accounts, the front server signs people in against the LDAP and sets `X-Remote-User` and `X-Catalog-Proxy` itself: an Apache
example is in the [Catalog reference](catalog/accounts.md).

!!! warning "Before opening the site"
    - `[accounts]` with `proxy_secret_file` (16 characters at least, mode `0600`), the same secret set by the front
      server;
    - `ldaps://` with `ldap_ca`: with `ldap://` the groups are only as trustworthy as the network to the directory;
    - the front server gives the `uid` of the LDAP entry, not what the user typed (logins are compared as written);
    - `url` set in `catalog.toml`;
    - the runner under its own account, `requests/` shared through a group ([The two
      accounts](catalog/runner.md));
    - the messages of `catalog.py serve` at start read: it says what is missing (secret, packages, encryption of the
      directory, listening address).

## Known limits

To know before the site is opened:

- the free text of a label (`note`) is published as written;
- `groundtruth.STORES` keeps one small object in memory per session visited;
- the first visit of a session reads the `.csv` of every segment of the night (seconds on a NAS), and the other first
  visits wait meanwhile;
- the limits per address are kept in memory (except the daily counts): a restart forgets them;
- the examples of front server (Apache, nginx) were not yet tried on a production server.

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
Prefer `POST_NEEDS` for anything an authenticated user does. The tests of the routes and the roles are in `dev/test_catalog.py`
and `dev/test_accounts.py` ([Tests and local demos](../dev/testing.md)).

MeteorLink Campaign has a stricter default, for a different setting (a closed Wi-Fi, no public): every `POST` is for
operators unless listed in `roles.OPEN_POST` ([Several people at once](multi-user.md#what-the-server-enforces)).
