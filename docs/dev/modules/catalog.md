# meteorlink.catalog: the Catalog

MeteorLink Catalog: the model of the descriptions, the index, the fingerprints, the site, the accounts, the downloads, the proposals of labels, the administration and the runner of requests. It never imports `meteorlink.campaign` nor `meteorlink.machine`.

| Module | Role |
|---|---|
| [`meteorlink.catalog.accounts`](#meteorlink.catalog.accounts) | Who asks, and what they may do: the accounts of the catalog (design, section 14; docs/catalog.md, "Accounts"). |
| [`meteorlink.catalog.admin`](#meteorlink.catalog.admin) | What an admin of the catalog does from the site (design, section 14), with the development roles until LDAP exists: |
| [`meteorlink.catalog.composite`](#meteorlink.catalog.composite) | Composite images of a session: what a stretch of frames shows at once (a meteor and its whole trail), for the thumbnail of a dataset. Reads only. Needs numpy (see requirements.txt): without it, available() is False. |
| [`meteorlink.catalog.download`](#meteorlink.catalog.download) | What a visitor of the catalog takes away (docs/catalog.md, "Downloads"). |
| [`meteorlink.catalog.fingerprint`](#meteorlink.catalog.fingerprint) | The fingerprint of a recording: a SHA-256 of what was recorded (every frame as the camera gave it, and its UTC time), not of the files that hold it. Raw segments (.bin) and the same compressed without loss (.binz) have the same fingerprint; a recompression does not change it; a frame or a time that changes does. Metadata, ground truth and the results of FMDT are not part of it. |
| [`meteorlink.catalog.index`](#meteorlink.catalog.index) | The index of a catalog: the descriptions, plus what the readers find in the files (frames, times, sizes). |
| [`meteorlink.catalog.model`](#meteorlink.catalog.model) | The description files of a catalog: what they may hold, and how they are checked. |
| [`meteorlink.catalog.people`](#meteorlink.catalog.people) | The names the accounts give themselves: the LDAP of the laboratory gives a login, not the name a person wants to be known by on the labels. An account may write its first and last name, or a pseudonym (the menu of its account); it is then the name written with the labels it proposes that the team accepts ("(proposed by NAME)" in their note), else its login. Kept in people.json of the catalog folder (people.dev.json with serve --dev-roles, where anyone may be anyone), written atomically, one change at a time. |
| [`meteorlink.catalog.proposals`](#meteorlink.catalog.proposals) | Proposals of labels by the visitors of the catalog: the only thing the public writes (docs/catalog.md). |
| [`meteorlink.catalog.quota`](#meteorlink.catalog.quota) | What one place has used today (a UTC day): bytes downloaded, proposals of labels sent. The limits are the settings of the catalog (settings.py); here only the counting. |
| [`meteorlink.catalog.runner`](#meteorlink.catalog.runner) | The runner of the requests of computation (design, section 14.4): FMDT again on a session of a dataset, with the four settings an admin chose on the site. The site never runs a command: it only puts requests in requests/ of the catalog folder. This program, started apart (`catalog.py run-requests`), runs them one at a time, one runner at a time (a lock in runs/). |
| [`meteorlink.catalog.settings`](#meteorlink.catalog.settings) | The settings of a catalog that its admins change from the site (Administration > Settings): the limits of the downloads and of the proposals of labels. Kept in settings.yaml in the catalog folder: |
| [`meteorlink.catalog.thumbnail`](#meteorlink.catalog.thumbnail) | The thumbnail of a dataset, shown on its card and its page. |
| [`meteorlink.catalog.videojobs`](#meteorlink.catalog.videojobs) | The videos of the catalog, made one after the other: a queue (videos.py makes each with ffmpeg, the overlays drawn by review/overlay.py). Transcoding costs: the server makes `videos.workers` at a time (Administration > Settings), keeps `videos.queue_max` waiting at most, and one place (address, IPv6 /56) or account has at most `videos.per_visitor` / `videos.per_account` asked and not taken yet; the videos of a day are counted (quota.py, kind "videos"). |
| [`meteorlink.catalog.web`](#meteorlink.catalog.web) | HTTP side of MeteorLink Catalog. Read-only for a visitor by construction: |

!!! todo "To be written"
    For each module: its role in a few lines, a diagram where it helps, and an example of use; then the
    reference below, read from the docstrings.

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

::: meteorlink.catalog.thumbnail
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
