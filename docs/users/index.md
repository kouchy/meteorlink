# User guide

MeteorLink is two applications, served by one small Python server each and used from a web browser:

| | MeteorLink Campaign | MeteorLink Catalog |
|---|---|---|
| Where it runs | the machine with the camera(s) (Ubuntu 26.04, a mini PC; a Raspberry Pi 5 is being tried) | a server that reads the recorded nights (a lab server, a NAS) |
| What it does | starts and stops the acquisition, shows the camera, the detections and the health of the machine during the night; replay and labelling after it | publishes the nights as datasets: pages, viewer, downloads, proposals of labels, versions to be cited |
| Who uses it | the observers on site (operators and observers) | authenticated users (LDAP accounts) and the public |
| Started by | `campaign.py serve` | `catalog.py serve` |

Both read the same files with the same code (`meteorlink.review`), so a night looks the same in the replay of
Campaign and in the viewer of the Catalog.

## Where to start

- To set up a machine: [Installation](install.md), then [Cameras and dependencies](cameras.md).
- To observe: [MeteorLink Campaign](campaign/index.md), [a night with it](campaign/night.md), [several people at once](multi-user.md), [keyboard shortcuts](shortcuts.md).
- To publish: the [Catalog reference](catalog/index.md), its [logs](catalog-logs.md) and [why it is safe to open](security.md).
- To read the data yourself: [the folder of a night](night-layout.md), [the formats](formats.md), [the Python package](python.md).
- A word you do not know: the [Glossary](glossary.md).
