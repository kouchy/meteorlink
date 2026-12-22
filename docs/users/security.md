# Security of a public site

What protects your recordings and your server when MeteorLink Catalog is open to the Internet, and what is left for you
to do.

## What the Catalog guarantees

| | |
|---|---|
| **The recordings cannot be changed** | the site opens them for reading only, and refuses to start if its own files are among them. A night cannot be recorded twice |
| **Only what you publish is reachable** | a visitor asks for a dataset by its name, never for a file by its path |
| **A reserved dataset does not show** | for whoever may not see it, its address answers as if it never existed |
| **Every right is checked by the server** | hiding a button is a comfort, never the protection |
| **One visitor cannot take it all** | downloads, videos and proposals are limited, per visitor and per day |
| **Visitors stay anonymous** | their address is never kept by the Catalog, and the log of the downloads names nobody |

## What you must do

The Catalog listens on its own machine only. In front of it, a web server (nginx, Apache) must bring:

- **HTTPS**;
- **limits** on the connections and the requests of each address, and on the time a request may take;
- **the address of the visitor** in `X-Real-IP`, set by itself: the limits count on it;
- **the headers of the login set or emptied by itself**, never passed on from the visitor;
- long time limits for the large downloads.

`system/nginx-catalog.conf` does all this, for a site without accounts: adapt the name and the certificates. It was not yet
tried on a production server. With accounts, start from [the example for Apache](catalog/accounts.md#3-set-up-the-front-server).

!!! danger "Before opening the site"
    - [ ] The data are mounted read-only for the account of the site, if you can.
    - [ ] `url` is set in `catalog.toml`.
    - [ ] With accounts: `proxy_secret_file` is set, and the directory is read with `ldaps://` and `ldap_ca`.
    - [ ] `--dev-roles` is **not** used: with it, anybody may say they are admin.
    - [ ] The [program that runs the detection](catalog/runner.md) has an account of its own.
    - [ ] You read what `catalog.py serve` prints when it starts: it says what is missing.

## Known limits

- The note of a label is published as it was written: read it before you publish.
- The first visit of a night takes a few seconds on a slow disk.
- After a restart, the limits per address start again, except those of the day.
- The front server keeps its own log, with the addresses of the visitors: how long is for you to decide.

Found a weakness? See `SECURITY.md` at the root of the repository. How each protection is made:
[Security of the Catalog: the code](../dev/catalog-security.md).
