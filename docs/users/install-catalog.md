---
title: Install a Catalog server
---

# Install a Catalog server

MeteorLink Catalog publishes recorded nights as datasets: a page per dataset, a viewer, downloads, citable
versions. It needs no camera and no GPS: any Ubuntu server that can read the recordings (a lab server, a NAS) will
do. This page goes from an empty server to a site you can open; the [Catalog reference](catalog/index.md) has the rest.

```mermaid
flowchart LR
    D[("Recordings<br/>(read only)")] --> C["catalog.py serve<br/>127.0.0.1:8080"]
    F["Catalog folder<br/>catalog.toml, datasets/"] --> C
    C --> N["Front server<br/>nginx or Apache: HTTPS, limits, sign-in"]
    N --> V["Visitors, signed-in users"]
```

The Python server reads the recordings, never writes in them, and listens on the machine only. A front server in
front of it gives the site its HTTPS address, limits the connections and signs in the people who have an
account.

## 1. Get MeteorLink and install it

```bash
mkdir -p ~/software && cd ~/software
git clone https://github.com/kouchy/meteorlink
cd meteorlink
install/install.sh --check --profile catalog     # what is there, what is missing; changes nothing
install/install.sh --profile catalog
```

Three steps are required, and the installer asks before each:

| Step | What it does |
|------|--------------|
| `packages` | Python, numpy, zstandard and lz4 (the compressed segments), ffmpeg (the videos made on request), git, and the two packages of the accounts: `python3-ldap3` (the groups of a login) and `python3-ruamel.yaml` (`roles.yaml`) |
| `linger` | the services of your user start at boot, without anyone logged in |
| `dashboard-service` | the service `meteorlink-catalog`: `catalog.py serve` on your catalog folder, at every boot |

`dashboard-service` asks for the catalog folder (`~/catalog` by default) and for extra arguments of `catalog.py serve`
(empty is fine: it listens on `127.0.0.1:8080`). While that folder has no `catalog.toml`, the service is enabled
but not started: it is started at step 5.

The optional steps ([FMDT](https://github.com/alsoc/fmdt) to run detections from the site, SSH, firewall…) are proposed after, and can be added later
with `--only`. The FMDT steps only fetch and build FMDT: the program that runs the requests
(`catalog.py run-requests`, [The runner](catalog/runner.md)) is started by you, no service is installed for it.

## 2. Describe your datasets

The catalog folder holds the descriptions, apart from the data. Two files are enough to begin:

`~/catalog/catalog.toml`
```toml
title = "Meteor datasets"
data_root = "/srv/meteors"          # where the recordings are; every path below is relative to it
```

`~/catalog/datasets/cam1-2026.toml` (its name is its address on the site: `/d/cam1-2026`)
```toml
title = "Camera 1, December 2026"
format = "meteorlink-segments"      # recordings of MeteorLink Campaign (also: rms-ff, video)
path = "cam1"                       # relative to data_root

[[sessions]]                        # one continuous recording: a night of one camera
id = "12"
path = "12"                         # relative to the path of the dataset
```

A session is **one recording of one camera**. For a night recorded by Campaign, which holds a folder per camera
([The folder of a night](night-layout.md)), `path` is the folder of the camera: `path = "2026-12-12/East"`. The
night itself (the folder that holds `night.json`) is not a session and is refused as unreadable.

Licence, DOI, sensor, optics, position, events and campaigns can be added now or later, from the files or from the
page of the dataset: see [The catalog folder](catalog/describe.md#the-catalog-folder).

## 3. Check and index

```bash
./catalog.py check ~/catalog         # reads the descriptions, says what is wrong; writes nothing
./catalog.py fingerprint ~/catalog   # optional now, long: the fingerprints that make a version citable
./catalog.py index ~/catalog         # opens every session (read only), writes ~/catalog/cache/index.json
```

`check` names each mistake and where it is:

```text
1 dataset(s), 0 event(s), 0 campaign(s): the descriptions are valid
  cam1-2026: fingerprint not known yet (1 piece(s) to read: catalog.py fingerprint)
```

A key that is not known is an error, so that a typing mistake cannot silently drop a licence or a visibility.
Run `index` again whenever recordings are added or a description changes: the running site takes the new index by
itself.

## 4. Open it

```bash
./catalog.py serve ~/catalog          # http://127.0.0.1:8080/
```

It listens on the server only. From your computer, through SSH:

```bash
ssh -L 8080:127.0.0.1:8080 you@server    # then open http://localhost:8080/ on your computer
```

## 5. Start the service

The installer of step 1 set up the service: start it, now that the catalog is described.

```bash
systemctl --user start meteorlink-catalog
systemctl --user status meteorlink-catalog       # active (running)
journalctl --user -u meteorlink-catalog -f      # what it prints
```

From now on it starts at boot and comes back after a crash. It does not need a restart when the index changes.
To change its folder or its port, run `install.sh --profile catalog --only dashboard-service` again: it
shows the difference and asks before writing.

What the site itself records (actions of the signed-in users, downloads, runs of FMDT) goes to plain files of the catalog
folder: [The logs of the Catalog](catalog-logs.md).

## 6. Open it to the world

- **HTTPS and limits**: put nginx or Apache in front. `system/nginx-catalog.conf` is an example to adapt (the
  name of the site, the certificates); set `url` in `catalog.toml` to the public address of the site. Why each line
  is there: [What protects the data and the site](catalog/served.md#what-protects-the-data-and-the-site).
- **Accounts**: the front server signs people in (LDAP) and passes the login; `roles.yaml` gives them
  their rights. See [Accounts](catalog/accounts.md).
- **What stays private**: a dataset with `visibility = ["group"]` exists only for the accounts of that group. See
  [Security](security.md).

## When something goes wrong

| What you see | Why | What to do |
|---|---|---|
| `check`: *cannot be read: no segment with a session_*.json* | `path` of the dataset or of the session does not lead to a recorded night | check `data_root`, `path` and the session `path`; `ls` the folder |
| `check`: *unknown key* | a typing mistake in a description | the message names the file and the key |
| the site shows nothing new | the index was made before the change | `./catalog.py index ~/catalog` |
| the service is *inactive (dead)* after the installation | there was no `catalog.toml` yet | describe the catalog (step 2), then `systemctl --user start meteorlink-catalog` |
| *Address already in use* | something else listens on 8080 | `install.sh --profile catalog --only dashboard-service`, extra arguments `--port 8081`; the same port in the front server |
| every account is a reader | `python3-ldap3` or `python3-ruamel.yaml` is missing | `install.sh --profile catalog --only packages`; the server says why when it starts |
