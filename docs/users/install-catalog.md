---
title: Install a Catalog server
---

# Install a Catalog server

MeteorLink Catalog publishes recorded nights as datasets: a page per dataset, a viewer, downloads, citable
versions. It needs no camera and no GPS: any server that can read the recordings will do. The
installer is made for **Ubuntu 26.04** (Server or Desktop) and was tried on no other system;
elsewhere, the Catalog needs Python 3.11 or newer and [its packages](cameras.md#python-packages). This page goes from an empty server to a site you can open; the [Catalog reference](catalog/index.md) has the rest.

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
install/install.sh --check --profile catalog
install/install.sh --profile catalog
```

The first run of the script only looks: what is there, what is missing. The second one installs.

Three steps are required, and the installer asks before each:

| Step | What it does |
|------|--------------|
| `packages` | Python, numpy, zstandard and lz4 (the compressed segments), ffmpeg (the videos made on request), git, and `python3-ldap3` (accounts: the groups of a login) |
| `linger` | the services of your user start at boot, without anyone logged in |
| `service` | the service `meteorlink-catalog`: `catalog.py serve` on your catalog folder, at every boot |

`service` asks for the catalog folder (`~/catalog` by default) and for extra arguments of `catalog.py serve`
(empty is fine: it listens on `127.0.0.1:8080`). The service starts at once: while that folder has no `catalog.toml`,
it shows the page of step 2.

The optional steps ([FMDT](https://github.com/alsoc/fmdt) to run detections from the site, SSH, firewall…) are proposed
in the same run, most of them with *no* as the default, and can be added later with `--only`. The FMDT steps only fetch and build FMDT: the program that runs the requests
(`catalog.py run-requests`, [The runner](catalog/runner.md)) is started by you, no service is installed for it.

The site reads recordings that are **on this server**, or on a disk it can read. A night comes from the field machine with
its disk (**Unmount** it first), or by a copy of its whole folder ([how](night-layout.md#take-a-night-to-another-computer)).

## 2. Set up the catalog from your browser

The site listens on the server only. From your computer, through SSH:

```bash
ssh -L 8080:127.0.0.1:8080 you@server
```

Leave it open, and open `http://localhost:8080/` on your computer.

The page asks for a **code**, printed on the server only, so that nobody else can set up your site:

```bash
journalctl --user -u meteorlink-catalog -n 20
```

Then it asks for:

- the title of the site, and its public address if it has one;
- the **folders of the recordings**: the site reads nothing outside them;
- if people are to sign in: the login of the first admin, and the directory of your organisation. The
  [front server](catalog/accounts.md#3-set-up-the-front-server) has to be set up on the machine afterwards.

It writes `catalog.toml` in the catalog folder and the site starts. The code is another one at each start, and this page
never comes back once `catalog.toml` is there.

**Your first dataset**: with accounts, sign in and open **Administration → Add and remove**
([how](catalog/administration.md#add-and-remove-datasets)), and go to step 5. Without accounts, describe it by hand: step 3.

## 3. Or write the files by hand

The catalog folder holds the descriptions, apart from the data. Two files are enough (the first one is written by step 2):

`~/catalog/catalog.toml`
```toml
title = "Meteor datasets"
# where the recordings are: one folder or several
data_roots = ["/srv/meteors"]
```

`~/catalog/datasets/cam1-2026.toml` (its name is its address on the site: `/d/cam1-2026`)
```toml
title = "Camera 1, December 2026"
# recordings of MeteorLink Campaign (also: rms-ff, video)
format = "meteorlink-segments"
# relative to one of data_roots
path = "cam1"

# one continuous recording: a night of one camera
[[sessions]]
id = "12"
# relative to the path of the dataset
path = "12"
```

A session is **one recording of one camera**. For a night recorded by Campaign, which holds a folder per camera
([The folder of a night](night-layout.md)), `path` is the folder of the camera: `path = "2026-12-12/East"`. The
night itself (the folder that holds `night.json`) is not a session and is refused as unreadable.

Licence, DOI, sensor, optics, position, events and campaigns can be added now or later, from the files or from the
page of the dataset: see [The catalog folder](catalog/describe.md#the-catalog-folder).

## 4. Check and index

```bash
./catalog.py check ~/catalog
./catalog.py fingerprint ~/catalog
./catalog.py index ~/catalog
```

- `check` reads the descriptions and says what is wrong; it writes nothing.
- `fingerprint` makes the fingerprints that let a version be cited. It is long, and can wait.
- `index` opens every session (read only) and writes `~/catalog/cache/index.json`, which the site needs.

`check` names each mistake and where it is:

```text
1 dataset(s), 0 event(s), 0 campaign(s): the descriptions are valid
  cam1-2026: fingerprint not known yet (1 piece(s) to read: catalog.py fingerprint)
```

A key that is not known is an error, so that a typing mistake cannot silently drop a licence or a visibility.
Run `index` again whenever recordings are added or a description changes: the running site takes the new index by
itself.

## 5. The service

After a change of `catalog.toml`, start it again:

```bash
systemctl --user restart meteorlink-catalog
systemctl --user status meteorlink-catalog
journalctl --user -u meteorlink-catalog -f
```

`status` must say *active (running)*; `journalctl` shows what the server prints.

It starts at boot and comes back after a crash. It does not need a restart when the index changes.
To change its folder or its port, run `install/install.sh --profile catalog --only service` again, and answer `y` to
*Install it again?*, then to *Replace it?* once it has shown the difference: both default to *no*.

What the site itself records (actions of the signed-in users, downloads, runs of FMDT) goes to plain files of the catalog
folder: [The logs of the Catalog](catalog-logs.md).

## 6. Open it to the world

- **HTTPS and limits**: put nginx or Apache in front. `system/nginx-catalog.conf` is an example to adapt (the
  name of the site, the certificates); set `url` in `catalog.toml` to the public address of the site. Why each line
  is there: [Security of a public site](security.md#what-you-must-do).
- **Accounts**: the front server signs people in (LDAP) and passes the login; `roles.toml` gives them
  their rights. See [Accounts](catalog/accounts.md).
- **What stays private**: a dataset with `visibility = ["group"]` exists only for the accounts of that group. See
  [Security](security.md).

Next: [describe and publish a dataset](catalog/describe.md).

## When something goes wrong

| What you see | Why | What to do |
|---|---|---|
| `check`: *cannot be read: no segment with a session_*.json* | `path` of the dataset or of the session does not lead to a recorded night | check `data_roots`, `path` and the session `path`; `ls` the folder |
| `check`: *unknown key* | a typing mistake in a description | the message names the file and the key |
| the site shows nothing new | the index was made before the change | `./catalog.py index ~/catalog` |
| the page asks for a code | there is no `catalog.toml` yet in the folder of the service | step 2; if you have a catalog elsewhere, give its folder: `install.sh --profile catalog --only service` (`y` to both questions) |
| *Address already in use* | something else listens on 8080 | `install.sh --profile catalog --only service`, extra arguments `--port 8081`; the same port in the front server |
| the members of a group are readers | `python3-ldap3` is missing | `install.sh --profile catalog --only packages`; the server says why when it starts |
