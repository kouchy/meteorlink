# MeteorLink Campaign

The dashboard of the night. It runs on the machine with the camera(s) and serves one web page, from which you check the
machine, start one or several cameras for the whole night, watch them, and look at what was recorded. The page works
on the Wi-Fi of the machine, without Internet, on a phone as on a laptop.

![The Monitor tab during a night](../../assets/screens/campaign-monitor.webp){ width="100%" }

!!! tip "On a phone"
    Under 700 px of width the page changes its layout: the tabs are a bar at the bottom, tables become cards, menus open
    as sheets. A long press on a button or a value shows its explanation (what a mouse shows by hovering). On the
    timeline of the Viewer, one finger moves in the night, two fingers zoom, two quick taps show the whole night.
    Labelling objects in the image still needs a mouse.

## A night in four steps

| | You | Page |
|---|---|---|
| 1 | check the machine, choose the disk, focus and frame the camera | [Prepare](prepare.md) |
| 2 | choose the cameras, the detection and the end of the night, then start | [Start](start.md) |
| 3 | follow the rates, the disk, the meteors found; stop when you wish | [Watch](watch.md) |
| 4 | replay the night, label the meteors | [Review](review.md) |

!!! tip "No camera, no sky?"
    Everything can be tried with videos played as a camera: [Without a camera](start.md#without-a-camera).

## Open the page

The dashboard starts with the machine. From a browser:

| You are | Address |
|---|---|
| on the Wi-Fi of the machine | `http://NAME.local/`, or `http://10.42.0.1:8765/` (the address the installer proposes) |
| on the desktop of the machine, or its remote desktop | `http://localhost:8765/` |
| connected by SSH only | `ssh -L 8765:localhost:8765 USER@NAME.local`, then `http://localhost:8765/` |

If it does not answer, restart it on the machine. This never stops a night:

```bash
scripts/start_dashboard.sh
```

Nothing installed yet? Follow [Install the field machine](../install-campaign.md), then
[Cameras and dependencies](../cameras.md).

## Find your way in the page

| Tab | For |
|---|---|
| **Monitor** | the night as it runs |
| **Start** | the settings of a night, and the button that starts it |
| **Machine** | the checks, the disks, the clock, the network, the sounds |
| **Viewer** | the camera preview, the replay of a night, the labels |
| **Logs** | what the programs write, and the state of the services |

The header is always there: the state of the night (**RUNNING ×2**: two cameras record), the UTC and the local time,
**Stop night** while a night runs, the notifications (🔔), the people connected, your role, the settings (⚙) and the
full screen.

- A button you cannot use now is grey, and its tooltip says why.
- **?** in the header shows or hides the introduction at the top of each tab.
- ⚙ holds the theme (*Outdoor*, nearly black with a **red light**, for the site; or *Indoor*), the size of the
  interface, the sounds and how often the page is refreshed. They are kept in your browser.
- **OFFLINE** means the page lost the dashboard. The night goes on, and the page recovers by itself.

!!! info "Closing the page never stops a night"
    Each camera is recorded by a program of its own. You may close the browser, lose the Wi-Fi or restart the
    dashboard: the recording goes on. How: [Inside Campaign](../../dev/campaign-internals.md#a-night-does-not-depend-on-the-page).

## Also useful

- [Several people at once](../multi-user.md): who may act, who may only look, and labelling together.
- [The viewer](../viewer.md) and the [keyboard shortcuts](../shortcuts.md).
- [Time in MeteorLink](../time.md): UTC, local time, GPS.
- [The folder of a night](../night-layout.md): where each file is.
- To drive Campaign from a script: [the HTTP API](../../dev/api.md).
