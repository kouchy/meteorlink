# Modules

| Package | Role | Page |
|---|---|---|
| `meteorlink.core`, `roles`, `web` | shared helpers; the roles and the routes of Campaign | [Core](core.md), [the HTTP API](../api.md) |
| `meteorlink.recording` | reads a recorded night: formats, frames, replay, tracks, ground truth (shared) | [Recording](recording.md) |
| `meteorlink.campaign` | drives a night: the camera drivers, the night runner, FMDT and its presets, disks, checks, status | [Campaign](campaign.md) |
| `meteorlink.catalog` | MeteorLink Catalog | [Catalog](catalog.md) |
| `meteorlink.machine` | the computer: network and the roles of its interfaces, audio, sounds, time source | [Machine](machine.md) |
| `static/` | the browser side of both applications | [Front end](front.md) |

The reference of each Python module is read from its docstrings when the site is built: a docstring is
documentation, keep it true.

The camera drivers are not modules of the package but separate programs: [Camera drivers](../camera-drivers.md).
