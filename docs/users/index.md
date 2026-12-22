# User guide

MeteorLink is two applications, served by one small Python server each and used from a web browser:

| | MeteorLink Campaign | MeteorLink Catalog |
|---|---|---|
| Where it runs | the machine with the camera(s) (Ubuntu 26.04, a mini PC; a Raspberry Pi 5 is being tried) | a server that reads the recorded nights (a lab server, a NAS) |
| What it does | starts and stops the acquisition, shows the camera, the detections and the health of the machine during the night; replay and labelling after it | publishes the nights as datasets: pages, viewer, downloads, proposals of labels, versions to be cited |
| Who uses it | the observers on site (operators and observers) | authenticated users (LDAP accounts) and the public |
| Started by | `campaign.py serve` | `catalog.py serve` |

Both read the same files with the same code ([`meteorlink.recording`](../dev/modules/recording.md)), so a night looks
the same in the viewer of Campaign and in that of the Catalog.

## Where to start

- To set up a machine: [Installation](install.md), then [Cameras and dependencies](cameras.md).
- To observe: [MeteorLink Campaign](campaign/index.md), the four steps of a night ([prepare](campaign/prepare.md), [start](campaign/start.md), [watch](campaign/watch.md), [review](campaign/review.md)), [several people at once](multi-user.md).
- To visit, publish or administer a site: [MeteorLink Catalog](catalog/index.md).
- For both: [the viewer](viewer.md), its [keyboard shortcuts](shortcuts.md), and [time in MeteorLink](time.md).
- To read the data yourself: [the folder of a night](night-layout.md), [the formats](formats.md), [the Python package](python.md).
- A word you do not know: the [Glossary](glossary.md).
