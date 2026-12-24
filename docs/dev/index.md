# Developer guide

MeteorLink is written to be read and changed by people **and by coding agents**. This guide explains why it is built
the way it is, where things are, and how to check a change without a camera, a GPS receiver or a server.

MeteorLink Campaign runs on x86-64 and on ARM64 with the same code. It is tried on a Raspberry Pi 5, a small and
cheap machine, where the slow steps of the machine were measured ([Technical choices](choices.md)). In the picture,
the left part runs in the field without the Internet, the right part on a server.

![What runs on the field machine and on the server: camera, driver, segments, FMDT, the night runner, Campaign, the Catalog](../assets/diagrams/overview.svg){ width="100%" }

Start here, in this order:

1. [Technical choices](choices.md): the language, the few packages, the browser side without a build step, the
   path of an image from the disk to the screen with its measures, the third-party code kept in the repository.
2. [Structure and conventions](structure.md): the folders, the layers, the rules every file follows.
3. [Tests and local demos](testing.md): every test suite and what it covers, the static checks, the demo servers
   that simulate a night, the regression bench of the interface.

Then what you need:

| You want to | Read |
|---|---|
| change how a frame is read, decoded or sent | [Recording](modules/recording.md#a-frame-from-the-disk-to-the-bytes-sent) |
| change the Viewer: the image, live, playback, the images per second | [Front end](modules/front.md#the-viewer-its-modules-and-the-state-r) |
| change the course of a night: the driver, FMDT, the night runner | [Campaign](modules/campaign.md), [Inside Campaign](campaign-internals.md) |
| change the Machine tab: network, time source, processor, power | [Machine](modules/machine.md) |
| add a route, or call one | [the API of Campaign](api.md), [of the Catalog](catalog-api.md) |
| support a new camera | [Camera drivers](camera-drivers.md) |
| read our files from another program | [raw segments](../segment-format.md), [per-frame logs](../fmdt-log-format.md) |

The whole list:

- [Modules](modules/index.md): each package, its role, an example, where to change what, and its reference read
  from the docstrings.
- [Inside Campaign](campaign-internals.md) and [Inside the Catalog](catalog-internals.md): how each part works, with its
  exact limits, files and rules, beyond what the user guide says.
- [The HTTP API of Campaign](api.md) and [of the Catalog](catalog-api.md): every route, its parameters, who may call it.
- [Security of the Catalog](catalog-security.md): how each protection is made, and how a new route gets them.
- [Camera drivers](camera-drivers.md): the contract a camera follows to be driven by Campaign, the three drivers
  shipped (Basler, V4L2 webcams, demo), and how to write one.
- The formats, which are specifications of their own: [raw segments](../segment-format.md),
  [FMDT per-frame logs](../fmdt-log-format.md), [the layout of a night](../users/night-layout.md).
- [Contributing](contributing.md) and [the guide for agents](agents.md).
