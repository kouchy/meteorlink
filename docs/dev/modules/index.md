# Modules

| Package | Role | Page |
|---|---|---|
| `meteorlink.core`, `roles`, `web` | shared helpers; the roles and the routes of Campaign | [Core](core.md), [the HTTP API](../api.md) |
| `meteorlink.recording` | reads a recorded night: formats, frames, replay, tracks, ground truth (shared); the image of a frame for the pages, and the optional C module that makes it fast | [Recording](recording.md) |
| `meteorlink.campaign` | drives a night: the camera drivers, the night runner, FMDT and its presets, disks, checks, status | [Campaign](campaign.md) |
| `meteorlink.catalog` | MeteorLink Catalog | [Catalog](catalog.md) |
| `meteorlink.machine` | the computer: network and the roles of its interfaces, audio, sounds, time source, processor and cores, power | [Machine](machine.md) |
| `static/` | the browser side of both applications: the pages, the layers of `static/app`, the Viewer (live, playback, images per second) | [Front end](front.md) |

The page of a Python package has the same parts each time: its role and what it must never do, how its modules fit
together, examples, a table "where to change what", then the reference.

The reference of each Python module is read from its docstrings when the site is built (the `::: meteorlink.…`
lines at the end of a page): a docstring is documentation, keep it true. A new module gets its line there, and its
row in the table at the top of the page.

The camera drivers are not modules of the package but separate programs: [Camera drivers](../camera-drivers.md).
