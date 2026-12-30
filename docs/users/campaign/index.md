# MeteorLink Campaign

The dashboard of the night. It runs on the machine with the camera(s) and serves one web page. From that page you check
the machine, start one or several cameras for the whole night, watch them, and look at what was recorded. The page works
on the Wi-Fi of the machine, without Internet, on a phone as on a laptop.

=== "Indoor theme"

    ![The Monitor tab during a night, in the Indoor theme: the tiles of the camera, of the detection and of the machine](../../assets/screens/campaign-monitor.webp){ width="100%" }

=== "Outdoor theme"

    ![The same Monitor tab in the Outdoor theme with the red light on: dim and all in red, for the observing site](../../assets/screens/campaign-monitor-outdoor.webp){ width="100%" }

The screenshots of this guide were made on a Raspberry Pi 5 that records the demo camera, in the *Indoor* theme. The
first time you open it, the page is dim and all in red: the *Outdoor* theme, with its red light on, keeps your eyes used
to the dark. In daylight, choose *Indoor* or *Light* in [⚙](#the-settings).

!!! tip "No camera, no sky?"
    Everything can be tried with videos played as a camera: [Without a camera](start.md#without-a-camera).

## A night in four steps

| | You | Page |
|---|---|---|
| 1 | check the machine, choose the disk, focus and frame the camera | [Prepare](prepare.md) |
| 2 | choose the cameras, the detection and the end of the night, then start | [Start](start.md) |
| 3 | follow the rates, the disk, the meteors found; stop when you wish | [Watch](watch.md) |
| 4 | replay the night, label the meteors | [Review](review.md) |

## Which machine

MeteorLink Campaign runs on Linux, on **x86-64** (a PC, a mini PC) and on **ARM64**. It is used on an x86-64 mini PC with
a Basler camera, and tried on a **Raspberry Pi 5** (8 GB of memory, Ubuntu Server 26.04): a small and cheap machine to
discover it. On that Pi, a night of the demo camera (2048 × 1536 pixels, 25 frames per second) is recorded, and the
Viewer follows it live over the Wi-Fi at the rate of the camera.

No real camera has recorded a night on the Pi yet. An earlier trial with a USB disk ended with a power problem on its
USB ports: use a hub that has its own power supply, and see the [Power tile](watch.md#machine).

Nothing installed yet? Follow [Install the field machine](../install-campaign.md), or
[Raspberry Pi 5, step by step](../install-rpi5.md) from an empty Pi; then [Cameras and dependencies](../cameras.md).

## Open the page

The dashboard starts with the machine. From a browser:

| You are | Address |
|---|---|
| on the Wi-Fi of the machine | `http://NAME.local/`, or `http://10.42.0.1:8765/` (the address the installer proposes) |
| on the desktop of the machine, or its remote desktop | `http://localhost:8765/` |
| connected by SSH only | `ssh -L 8765:localhost:8765 USER@NAME.local`, then `http://localhost:8765/` |

`NAME` is the name given to the machine at the installation. The address without a port needs the installer step
`http-port`; without it, type `http://NAME.local:8765/`.

Look at your role, at the right of the header. If it reads *observer*, a password protects the machine: click it and log
in to prepare or start a night ([Several people at once](../multi-user.md#operators-and-observers)).

If the page does not answer, restart the dashboard on the machine. This never stops a night:

```bash
scripts/start_dashboard.sh
```

## Find your way in the page

The five tabs, in the order of the page:

| Tab | For |
|---|---|
| **Monitor** | the night as it runs |
| **Start** | the settings of a night, and the button that starts it |
| **Viewer** | the camera preview, the live view, the replay of a night, the labels |
| **Logs** | what the programs write, and the state of the services |
| **Machine** | the checks, the disks, the processor, the clock, the sounds, the network |

The header is always there. From left to right:

| In the header | What it is |
|---|---|
| the state | **IDLE**, **RUNNING**, **STOPPING**, **FINISHED** or **FAILED**. **RUNNING ×2**: two cameras record |
| the clocks | the clock of the machine, in UTC and in the local time of your computer; during a night, the time elapsed and the time left |
| **Stop night**, **Stop…** | while a night runs, or a camera has a schedule ([Stop](watch.md#stop)) |
| 🔔 | the notifications: the alerts active now, and the history |
| your role | *observer*, your name when you are an operator, or *open*, then how many people have the page open. Its bubble: log in or out, the password, who is connected ([Several people at once](../multi-user.md)) |
| ⚙ | the settings of your browser (below), the page in full screen, and the introductions at the top of each tab, shown or hidden |

- A button you cannot use now is grey, and its tooltip says why.
- **OFFLINE**, in red, means the page gets no answer from the dashboard. The night goes on, and the page recovers by
  itself.
- On a phone, the text of your role is not shown, and the clock shows the hour without the date.
- In 🔔, the button beside a message copies its text: useful to
  [report a problem](https://github.com/kouchy/meteorlink/issues).

### The settings (⚙)

They are kept in your browser: each person has their own.

| Setting | What it does |
|---|---|
| **Theme** | *Outdoor*: nearly black, for the observing site. *Indoor*: dark, more contrast, for a lit room. *Light*: a light page; the images of the sky stay on black |
| **Interface size** | the size of everything: text, buttons, icons |
| **Full screen** | the page over the whole screen, without the bars of the browser; not on an iPhone |
| **Introductions** | shows or hides the few lines at the top of each tab that say what it is for |
| **Refresh every** | how often the page asks the machine for news: 0.5, 1, 2, 5 or 10 s. Shorter is more work for the machine |
| **Night vision** | *Outdoor* theme only. **Brightness**: 55 % at first. **Red light**: everything in red, to keep your eyes used to the dark; on at first |
| **Sounds** | a sound at each error and at each meteor, played by the machine or by your browser |

## On a phone

Under 700 px of width the page changes its layout: the tabs are a bar at the bottom, tables become cards, menus open as
sheets.

![The Monitor tab on a phone: the tiles two by two, the tabs in a bar at the bottom](../../assets/screens/campaign-phone.webp){ width="300" }

| With a finger | What happens |
|---|---|
| a long press on a button or a value | its explanation (what a mouse shows by hovering) |
| one finger on the timeline of the Viewer | moves in the night |
| two fingers on the timeline | zoom, unless **Wheel zoom** is off |
| two quick taps on the timeline | the whole night |
| one finger across the image of the Viewer | to the left the next meteor, to the right the one before; a tap right after it plays that meteor |
| a tap on the image of the Viewer | play, or pause (on an object: select it) |

Labelling objects in the image still needs a mouse.

### The page as an application

The page can sit on the home screen of the phone, with its own icon, and then opens without the bars of the browser
(and without the message a browser shows each time a page goes full screen):

- **iPhone, iPad** (Safari): *Share*, then **Add to Home Screen**.
- **Android** (Chrome): menu **⋮**, then **Add to Home screen** or **Install app**.

Chrome installs an application only from an address it holds for safe (`https`, or `localhost`). From the plain `http`
address of the machine on its Wi-Fi it adds a shortcut that opens the page in the browser, with its bars.

!!! info "Closing the page never stops a night"
    Each camera is recorded by a program of its own. You may close the browser, lose the Wi-Fi or restart the
    dashboard: the recording goes on. How:
    [Inside Campaign](../../dev/campaign-internals.md#a-night-does-not-depend-on-the-page).

## Also useful

- [Several people at once](../multi-user.md): who may act, who may only look, and labelling together.
- [The viewer](../viewer.md) and the [keyboard shortcuts](../shortcuts.md).
- [Time in MeteorLink](../time.md): UTC, local time, GPS.
- [The folder of a night](../night-layout.md): where each file is.
- To drive Campaign from a script: [the HTTP API](../../dev/api.md).
