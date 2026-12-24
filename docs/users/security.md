# Security of a public site

What protects your recordings and your server when MeteorLink Catalog is open to the Internet, and what is left for you
to do.

## What the Catalog guarantees

| | |
|---|---|
| **The recordings cannot be changed** | the site opens them for reading only, and refuses to start if its own files are among them |
| **Only what you publish is reachable** | a visitor asks for a dataset by its name, never for a file by its path |
| **A reserved dataset does not show** | for whoever may not see it, its address answers as if it never existed |
| **Every right is checked by the server** | hiding a button is a comfort, never the protection |
| **The site reads no other folder** | the data folders and the accounts are changed on the machine only, never from the pages, even by an admin |
| **No visitor makes the server run a command of theirs** | the site starts two programs only, `ffmpeg` and `ffprobe`, for the videos ([below](#the-programs-the-server-starts)). A detection is run by [another program](catalog/runner.md), which you start |
| **One visitor cannot take it all** | downloads, videos and proposals are limited, per visitor and per day |
| **Visitors stay anonymous** | their address is never kept by the Catalog, and the log of the downloads names nobody |
| **A new server is set up by you only** | the page of the first installation asks for a code printed on the machine, another one at each start |

## What you must do

The Catalog listens on its own machine only (`127.0.0.1:8080`). In front of it, a web server (nginx, Apache) must bring:

| The front server brings | Why |
|---|---|
| **HTTPS** | the Catalog speaks plain HTTP, to the machine only |
| **limits** on the connections and the requests of each address, and on the time a request may take | the Catalog makes a thread for each connection |
| **the address of the visitor** in `X-Real-IP`, set by itself | the limits per visitor count on it |
| **the headers of the login set or emptied by itself**, never passed on from the visitor | else anyone says who they are |
| long time limits, without buffering, for `/api/extract`, `/api/video/file` and `/f/` | the large downloads last |

`system/nginx-catalog.conf` does all this, for a site without accounts: adapt the name and the certificates. It was
not yet tried on a production server. With accounts, start from [the example for
Apache](catalog/accounts.md#3-set-up-the-front-server).

!!! danger "Before opening the site"
    - [ ] The data are mounted read-only for the account of the site, if you can.
    - [ ] `url` is set in `catalog.toml` (or in **Administration → Settings**).
    - [ ] With accounts: `proxy_secret_file` is set, and the directory is read with `ldaps://` and `ldap_ca`.
    - [ ] `--dev-roles` is **not** used: with it, anybody may say they are admin.
    - [ ] `--bind` is left alone: the site listens on the machine, the front server on the Internet.
    - [ ] The [program that runs the detection](catalog/runner.md) has an account of its own, and `--data-root`.
    - [ ] You read what `catalog.py serve` prints when it starts: it says what is missing.

## The programs the server starts

| Program | Started by | For |
|---|---|---|
| `ffmpeg` | the site | the videos visitors ask: one at a time by default, a minute of frames at most, stopped after 5 minutes |
| `ffprobe`, `ffmpeg` | the site | reading a dataset whose format is `video` |
| FMDT | [the runner](catalog/runner.md), never the site | a detection asked by a validator |

The site writes the arguments itself and gives them one by one, never through a shell. Of what a visitor sends, only
values it has checked get there. Without `ffmpeg` on the server, the site works and offers no video. The exact commands:
[The programs the site starts](../dev/catalog-security.md#the-programs-the-site-starts).

## Known limits

- The note of a label is published as it was written: read it before you publish.
- The first visit of a night takes a few seconds on a slow disk.
- After a restart, the limits per address start again, except those of the day.
- The front server keeps its own log, with the addresses of the visitors: how long is for you to decide.
- The logs of the Catalog name the accounts that changed something: they are readable by the account of the site and its
  group only ([Logs](catalog-logs.md)).

Found a weakness? See `SECURITY.md` at the root of the repository. How each protection is made:
[Security of the Catalog: the code](../dev/catalog-security.md).
