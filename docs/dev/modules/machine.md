# meteorlink.machine: the computer

The computer itself, for Campaign: audio and Bluetooth, the network (every interface, Wi-Fi access point, remote desktop), the file indexer, the time source (GPS and chrony).

| Module | Role |
|---|---|
| [`meteorlink.machine.machine`](#meteorlink.machine.machine) | Machine tab: the settings of the machine that the dashboard can change without sudo (indexer, audio and Bluetooth), its checklist, its network, read only. |
| [`meteorlink.machine.sounds`](#meteorlink.machine.sounds) | Sounds of the dashboard: one bank of sounds, played by the machine itself (its audio output: Bluetooth speaker, jack...) and/or by the browsers, as set in the sound mixer (Machine tab). |
| [`meteorlink.machine.timesource`](#meteorlink.machine.timesource) | Time source of the machine (Machine tab, section Chrony): what chrony can follow, what it is set to follow, and the change of one for the other. |

This package serves the **Machine tab** of Campaign and the sounds of the dashboard. It changes what a user may
change without `sudo`, reads the rest, and shows as a command what needs root. It never touches the acquisition nor
FMDT.

## How it fits together

```mermaid
flowchart LR
  cli["campaign.py"] -- "hooks: night_running, keep_awake_state" --> machine["machine: Machine tab"]
  cli -- "hooks: status_fn, keep_awake_period, keep_awake_wanted" --> sounds["sounds: bank, player, events"]
  web["web.py routes"] --> machine
  web --> sounds
  web --> ts["timesource: state, change"]
  machine --> ts
  checks["campaign.checks"] -- "config" --> ts
  ts -- "pkexec" --> helper[["system/meteorlink-timesource, as root"]]
  helper --> chrony[("/etc/chrony")]
  machine -- "systemctl, wpctl, bluetoothctl, nmcli, iw, grdctl" --> system[("the system")]
  sounds -- "pw-cat" --> speaker[("audio output")]
```

**The package never imports `meteorlink.campaign`.** What it needs from the campaign is given to it by
`campaign.py` at start, as functions (a default answers "no night" before that):

```python
# campaign.py, main()
machine.night_running = lambda: bool(scan_procs()["acq"])
machine.start()
sounds.status_fn = build_status
sounds.keep_awake_period, sounds.keep_awake_wanted = machine.keep_awake_period, machine.battery_output
machine.keep_awake_state = lambda: dict(sounds.KEEP_AWAKE)
sounds.start()
```

**What it must never do.** Raise into the HTTP handler for a failure of the machine (a failure of a tool is logged
and swallowed, a surprising output gives `{"error": ...}`; a bad parameter may still raise, and `web.py` turns it
into a 500). Run `sudo` (the checklist shows the command to
type instead). Read a password or a credential: `nmcli` is asked for named fields only, `grdctl` never gets
`--show-credentials`. Do during a night what could disturb it without being asked twice (`need_force`): a Bluetooth
scan shares the radio with the Wi-Fi access point, a flush of the indexer writes on the internal disk; the time
source is not changed at all during a night.

## The modules

### machine: the Machine tab

- **Indexer** of GNOME (`localsearch-3`): status, enable or disable (masked user units), flush its cache.
- **Audio and Bluetooth** (PipeWire through `wpctl`, bluez through `bluetoothctl`): outputs, default output, volume,
  order of the outputs with automatic fallback, speakers (scan, pair, connect, forget), and a preferred speaker
  reconnected by the thread `watcher()` (a closed RDP session restarts PipeWire and drops it).
- **Checklist** (`checks()`): the settings the machine needs, read only; each item says its fix.
- **Network** (`net_status`): every network interface (role, address, link, devices served), the source of Internet,
  where `<name>.local` is announced, the Wi-Fi access point and the remote desktop server, read only.

A route is a function `fn(p)` that returns `(code, answer)`, as everywhere in Campaign. A slow one runs in the
background through `job(label, fn)`, one at a time (409 while another runs), its result told by `status()`:

```python
def bt_scan(p):
    if night_running() and not p.get("force"):
        return 409, {"error": "a night is running: a Bluetooth scan shares the radio with the Wi-Fi access point",
                     "need_force": True}
    secs = max(5, min(30, int(p.get("seconds") or 15)))

    def fn():
        run(["bluetoothctl", "power", "on"], timeout=5)
        rc, out = run(["bluetoothctl", "--timeout", str(secs), "scan", "on"], timeout=secs + 10)
        n = len(set(re.findall(r"NEW\]\s+Device\s+([0-9A-F:]{17})", out)))
        return True, "%d device(s) seen in %d s" % (n, secs)
    return job("scan", fn)
```

The network view is split so that it can be tested without the machine: `net_gather()` runs the tools and returns
their outputs (`net_status()` calls it at most once every `NET_TTL` seconds), `net_view(facts, client, host)` only reads them, and the
`parse_*` functions are pure:

```python
from meteorlink.machine import machine

facts = machine.net_gather()                                         # nmcli, iw, ip, ss, grdctl: named fields only
dev = machine.client_iface(machine.net_run, "10.42.0.12")            # the interface this browser comes through
view = machine.net_view(facts, client="10.42.0.12", host="10.42.0.1:8765", client_dev=dev)   # what the page shows
```

`view["net"]` lists the interfaces (`ifaces_view`): `kind` is `ethernet`, `wifi`, `usb` (a phone shared by USB, found
by its driver: `rndis_host`, `cdc_ether`, `cdc_ncm`, `ipheth`…) or `other`; `role` is `ap` (Wi-Fi access point),
`server` (NetworkManager method `shared`: DHCP server and NAT), `client`, `off` or `unplugged` (no carrier). The
source of Internet is the default route of lowest metric, with the connectivity NetworkManager checked
(`full`, `limited`, `portal`, `none`); `<name>.local` follows `allow-interfaces` / `deny-interfaces` of
`/etc/avahi/avahi-daemon.conf`.

### timesource: GPS or Internet, chosen by hand

What chrony follows is chosen on the Machine tab, never automatically: the GPS, or NTP servers (those of the system,
or addresses given by the operator). This module only **reads** the files of chrony (`config()`) and what
`chronyc` sees (`state()`). The change is made by `system/meteorlink-timesource`, a small program installed as root
(install step `timesource`) and run through `pkexec`; it refuses during a night, with the same test as
`night_running()` here, so that the page and the program agree.

```python
from meteorlink.machine import timesource

timesource.config()["mode"]          # "gps", "internet", "both" or "none": what the files of chrony say
st = timesource.state()              # and what chronyc sees; st["can_change"], st["why_not"]
code, answer = timesource.change({"mode": "gps", "servers": None})   # POST /api/machine/timesource
```

`campaign/checks.py` uses `config()` too: the clock check of the pre-flight warns when the GPS is not the source
chosen.

### sounds: one bank, played by the machine and by the browsers

Every sound is rendered once to a WAV file (numpy) in `STATE_DIR/sounds`; the browsers load the same files
(`/api/sounds/<id>.wav`), so the machine and the pages play the same sound. On the machine, a PipeWire stream
(`pw-cat`) opens on demand, starts with a short silence (a Bluetooth speaker that was idle loses the start of a
sound), and closes after 25 s without sound. Two threads decide what to play: one reads the status of the dashboard
(`status_fn`) every 5 s for new alerts, the other the `fmdt/meteor_clips/` folder of the running night every 0.25 s, so a
meteor sounds a few tenths of a second after FMDT's decision. The mixer (`sounds.json`) is set from the Machine tab.

## Where to change what

| Change | Files to touch | Tests and docs |
|---|---|---|
| A new item of the checklist | `machine.checks()`: `add(name, ok, detail, fix)`, the fix a command shown, never run | `machine_checks` of `dev/mock_server.py`; [Installation](../../users/install.md) |
| A new action of the Machine tab | `fn(p) -> (code, answer)` in `machine.py` (`job()` when slow, `need_force` when it may disturb a night); its route in `meteorlink/web.py`; `static/app/machine.js` | the same route in `dev/mock_server.py`; [Campaign](../../users/campaign.md) |
| A new fact of the network | a pure `parse_*`, then `net_gather` / `net_view` | outputs recorded in `dev/net_samples.py`, checked by `dev/test_machine_net.py` |
| The time source | the read side in `timesource.py`, the write side in `system/meteorlink-timesource` (same night test), the install step `timesource` of `install/steps.sh`; `static/app/timesource.js` | `dev/test_timesource.py` (the root program in a fake `/etc`); `dev/test_install.sh` |
| A new sound | its synthesis and a line in `sounds.CATALOG`; `BANK_VERSION` + 1 so that the WAV files are rendered again | listen on the Machine tab of the demo (`dev/run.sh`) |
| When a sound plays | the threads of `sounds.py`; the alerts and their `key` in `campaign/status.py` | the `problems` scenario of `dev/mock_server.py` |

## Reference

::: meteorlink.machine.machine
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.machine.sounds
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.machine.timesource
    options:
      show_root_heading: true
      heading_level: 3
