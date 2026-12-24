# meteorlink.machine: the computer

The computer itself, for Campaign: audio and Bluetooth, the network (every interface and its role, Wi-Fi access
point, remote desktop), the file indexer, the time source (GPS and chrony), the processor (its speed, the cores kept
for the acquisitions) and the power it uses.

| Module | Role |
|---|---|
| [`meteorlink.machine.machine`](#meteorlink.machine.machine) | Machine tab: the settings of the machine that the dashboard can change without sudo (indexer, audio and Bluetooth), its checklist, its network, read only. |
| [`meteorlink.machine.netconf`](#meteorlink.machine.netconf) | The roles of the network interfaces, changed from the Machine tab: each change undoes itself unless it is kept; the order of the Internet sources. |
| [`meteorlink.machine.sounds`](#meteorlink.machine.sounds) | Sounds of the dashboard: one bank of sounds, played by the machine itself (its audio output: Bluetooth speaker, jack...) and/or by the browsers, as set in the sound mixer (Machine tab). |
| [`meteorlink.machine.cpu`](#meteorlink.machine.cpu) | Speed of the processor (Machine tab, section Processor): its mode and its highest frequency, read and changed. |
| [`meteorlink.machine.cores`](#meteorlink.machine.cores) | Cores kept for the acquisitions: which ones, who is on them, and Campaign kept off them. |
| [`meteorlink.machine.power`](#meteorlink.machine.power) | Power used by the machine, as Monitor shows it. |
| [`meteorlink.machine.timesource`](#meteorlink.machine.timesource) | Time source of the machine (Machine tab, section Chrony): what chrony can follow, what it is set to follow, and the change of one for the other. |

This package serves the **Machine tab** of Campaign and the sounds of the dashboard. It changes what a user may
change without `sudo` (some of it through polkit rules the installer adds: steps `polkit-net`, `timesource`),
reads the rest, and shows as a command what needs root. It never touches the acquisition nor
[FMDT](https://github.com/alsoc/fmdt).

## How it fits together

```mermaid
flowchart LR
  cli["campaign.py"] -- "hooks: night_running, keep_awake_state" --> machine["machine: Machine tab"]
  cli -- "hooks: status_fn, keep_awake_period, keep_awake_wanted" --> sounds["sounds: bank, player, events"]
  web["web.py routes"] --> machine
  web --> sounds
  web --> netconf["netconf: roles of the interfaces, Internet order"]
  netconf --> machine
  netconf -- "nmcli, busctl (checkpoints)" --> system
  web --> ts["timesource: state, change"]
  machine --> ts
  checks["campaign.checks"] -- "config" --> ts
  ts -- "pkexec" --> helper[["system/meteorlink-timesource, as root"]]
  helper --> chrony[("/etc/chrony")]
  machine -- "systemctl, wpctl, bluetoothctl, nmcli, iw, grdctl" --> system[("the system")]
  sounds -- "pw-cat" --> speaker[("audio output")]
```

**The package never imports `meteorlink.campaign`** (of the review it imports only `review.layout`, for the sounds). What it needs from the campaign is given to it by
`campaign.py` at start, as functions (a default answers "no night" before that):

```python
# campaign.py, main()
machine.night_running = lambda: nightctl.running()
machine.start()
netconf.start()   # the order of the Internet sources, the watch on the one in use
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
  reconnected by the thread `watcher()` (a closed RDP session restarts PipeWire and drops it). Pair, connect and
  disconnect go through `BtShell`: one `bluetoothctl` session fed line by line, each step over as soon as its answer
  is read. Since bluez 5.8x `bluetoothctl --timeout N command` always lasts N seconds, and a device paired but not
  yet trusted is forgotten within seconds: one command per call lost the device between `pair` and `trust`. The
  search stays on while a device is paired (a device found by a search is forgotten 30 s after it).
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

### netconf: the role of an interface, undone by itself unless it is kept

![The roles an interface can take: Wi-Fi access point, Ethernet that serves a network, client of a network, a phone shared by USB](../../assets/diagrams/network-roles.svg){ width="100%" }

`netconf.py` changes the network from the Machine tab: an Ethernet port serves a network (NetworkManager method
`shared`: DHCP and NAT) or is a client of one (DHCP, or a fixed address with its router and name servers); the Wi-Fi
is an access point or a client of another network. Every change is made inside a **NetworkManager checkpoint**
(`busctl call ... CheckpointCreate`, on the device changed, flag `DELETE_NEW_CONNECTIONS`): unless
the page confirms it (`CheckpointDestroy`) within `ROLLBACK_S` = 120 s, NetworkManager itself puts the interface
back, its profiles included, and deletes the connections the change made. The rollback does not depend on Campaign:
a change that cuts the browser off undoes itself even if the service stops. Tried on the first machine (a free Ethernet port):
explicit rollback, rollback at the deadline, and a confirmed change that stays. A reboot before the deadline keeps
the change (the checkpoint lives in NetworkManager's memory): the way back in is there for that.

```python
from meteorlink.machine import netconf

netconf.apply({"iface": "enp3s0", "role": "server", "address": "10.44.0.1/24"}, client="10.42.0.57")
netconf.confirm()          # keep it; netconf.undo() puts it back now; nothing: NetworkManager undoes it at 120 s
netconf.status()           # {"pending": {..., "remaining_s"}, "last": {"what", "outcome"}, "rescue", "rollback_s"}
```

What is refused before anything runs (`validate`): an unknown interface, **the way back in** chosen at the
installation (`~/.config/meteorlink/network.toml`, step `net-roles`; HTTP 403), a role the interface cannot take, an
address that is not private or overlaps a network the machine is already on (or the network of the profile of
another interface that serves or has a fixed address: a port without its cable has no address yet), an address no
machine can have (loopback, link-local, multicast), a router off the network or that is not another machine, an SSID over
32 bytes, a passphrase that is not 8 to 63 printable ASCII characters (or 64 hexadecimal digits), a channel outside
1-13 on 2.4 GHz and the 5 GHz channels (36 to 64, 100 to 144, 149 to 165), 80 MHz elsewhere than on 5 GHz, 40 or
80 MHz on the upper channel of a pair (40, 48...: NetworkManager would start it 20 MHz wide), a
width without a channel, a new access point or an unknown network without a
passphrase (never an open network by omission), a fixed address on a network the machine is already on. One change
waits at a time (409), and none is made while NetworkManager holds a checkpoint left from before a restart of
Campaign (the flags do not include `DESTROY_ALL`, which would make that one permanent), nor while its checkpoints
cannot be read (502: not known is not "none"). A read of NetworkManager that fails is never taken as "there is none"
(502): a second access point or a profile made twice would follow. A command that fails, or that cannot even be run,
rolls the checkpoint back at once; a port without cable that cannot start is not a failure (it starts when one is
plugged). The deadline counts from `CheckpointCreate`, on the monotonic clock (a step of the wall clock by chrony does
not end a change). A checkpoint gone at its time is "undone by NetworkManager"; gone well before (NetworkManager
restarted, somebody rolled it back), the outcome is told from the profile the change made: still there, the change
is in place. Keep and Undo carry the id of the change they were shown (409 for another one), and a
`CheckpointDestroy` whose answer was lost is checked before Keep is refused. A change that waits is also an alert
of Campaign (`net-pending`), seen from every tab.

A checkpoint restores only the profile **active** on its device (and deletes the profiles made after it): the
profile active now is changed in place; another existing one (the access point while the Wi-Fi is a client) is
**cloned** (`<name>~new`) and the clone changed and started, so that NetworkManager deletes it if the change is
undone; once kept, the old profile is deleted and the clone takes its name, only when the deletion went through
(never two profiles of one name). While both exist the clone has the priority of its profile + 1, given back with the
name: a cable plugged while the change waits starts the new role. A clone left under its temporary name (the
renaming or the deletion failed, Campaign stopped between the two, NetworkManager restarted) is settled by
`finish_swaps()`, before the next change and by the watcher, only while NetworkManager holds no checkpoint and no
change waits: a clone left then is a change in place, and takes the place of its profile, unless that profile is the
one in use and the clone is not (the clone is deleted). A profile bound to another interface, or in use on one, is
never taken from it. The connections made are
`meteorlink-<interface>` and `meteorlink-wifi-<network>` (a short hash added when two names of networks give the same
profile name); a network that already has a client profile (made by the installer or by hand) is joined with that
one. The known networks are every client Wi-Fi profile (`netconf.known()`, priority and removal through `set_known`,
POST `/api/machine/net/known`, refused while a change waits, and for the networks of the way back in when it is a
Wi-Fi); their names are kept as they are, a space at either end included; a client is WPA2 (`wpa-psk`), WPA3 only (`sae`) or open
(asked for explicitly), and may be hidden. A known network joined without its security being said keeps the one of
its profile (the page sends none for a profile of another kind, WPA-Enterprise made by hand); its security setting is
removed only when open is asked and the profile had one, and a known open network is never turned into one that
asks for a passphrase it does not have; it also keeps what the request does not say (hidden, a fixed address set by
hand). The access point of the install step `wifi-ap` is changed rather than doubled (its band kept when the
channel is auto, its channel and width kept when the request gives none, as the form does for a channel it does not
offer; `netconf.ap_settings()` fills the form). On 5 GHz, `netconf.radio()` first asks the card what it may do
(`iw phy channels`: no channel marked disabled, no IR or radar; `iw reg get`: its country) and the change is refused
(409) before anything is touched when the card may not start an access point there, or on a channel shared with the
radars (52 to 144), unless the request says `force`: the page warns, asks, and sends it; the checkpoint undoes what
the card then refuses; a new one gets priority 0, the known networks 100: they
start at boot before it. NetworkManager only chooses among them when it looks for a network (at start-up, or when the
Wi-Fi is a client and loses its own): while the machine is the access point it does not scan. The networks around:
`netconf.scan()` (GET `/api/machine/net/scan?iface=`, names kept as they are, one rescan every 30 s at most).
While `apply` runs (up to a minute), GET `/api/machine/net` answers `pending.busy` instead of waiting. The passphrase goes to `nmcli` as an argument (readable in the process list while it runs: the
machine is meant to have one user), is never kept nor returned, and is replaced by `********` in any message. Rights: the polkit rule of
the install step `polkit-net`, no sudo. Tests, on the NetworkManager of `dev/net_fake.py` (profiles, secrets,
activations, cables and checkpoints kept as the real one keeps them): `dev/test_netconf.py` (each rule) and
`dev/test_netconf_scenarios.py` (whole role changes, then 3000 random sequences of changes kept, undone, left to
their deadline or cut by a restart of Campaign, on four machines: an undone, refused or failed change must leave
NetworkManager exactly as it was, a kept one the role asked and no clone, the way back in is never named by a
command, an access point never loses its passphrase; then one scenario per defect an independent reading found).
What they cannot tell is what the real NetworkManager does where `net_fake.py` only supposes it. **Still to check on
a real NetworkManager** (only a free Ethernet port was tried on the first machine, no Wi-Fi command): a passphrase changed in
place on the profile in use is restored by a rollback; the port connects again by itself after the rollback of a
device that had nothing active; `DELETE_NEW_CONNECTIONS` is global, so a connection NetworkManager made by itself
while a change waited (a phone plugged) is deleted by a rollback; deleting a profile that came from netplan; an SSID
or a passphrase that starts with `--`.

**Where Internet comes from.** The order of the sources is a list of interfaces, `usb` standing for any phone shared
by USB (found by its driver: `rndis_host`, `cdc_ether`, `cdc_ncm`, `ipheth`…, since its interface name changes with
the phone; a USB Ethernet adapter on `cdc_ether`/`cdc_ncm` counts as one too), kept in
`~/.config/meteorlink/internet.json` (POST `/api/machine/net/order`). The watcher of `netconf` (every 15 s, started by
`campaign.py`; never while a change is being made or waits, nor while NetworkManager holds a checkpoint) gives each
listed interface that has a default route the metric of its rank, 20, 25, 30…, below every default of NetworkManager
(100 Ethernet, 600 Wi-Fi): a listed source always wins over one left out. It is set on the device only
(`nmcli device modify`: the applied connection, no reconnection, the stored profile untouched), compared with the
metric of the route itself (without the 20000 NetworkManager adds when a device has no full connectivity), and given
back (-1) when an interface leaves the list, also after a restart of Campaign; a reconnection starts afresh and the
watcher sets it again. A metric that cannot be set, or a route that does not move (a default route of its own, or a
device that reconnected right after), is set again every 5 minutes, with one event per new failure and one when it
holds at last. A route whose own metric equals that of its rank is taken as set by the watcher; two phones shared at
once get the same metric (`usb`); the way back in is not left out of the order: only its metric moves, never its role.
The same watcher follows the source in use (default route of lowest metric; NetworkManager connectivity `none`,
`limited` or `portal` is "not answering", `unknown` is not): a change is believed after 3 looks in a row (about 45 s),
then an event, and two alerts of Campaign (`netconf.inet_alerts`, in `status.build_status`, never breaking it):
`inet-lost` when Internet stops after it was there (a machine that never had it, in the field, gets none),
`inet-fallback` for 10 minutes when a source further in the order takes over (the phone counted as `usb`, whatever its
interface).

### cpu: the speed of the processor

`meteorlink/machine/cpu.py` reads the files of cpufreq (`state()`), the same for Intel, AMD and ARM; the change is made by
`system/meteorlink-cpu`, installed as root by the step `cpu` and run through `pkexec`. The page says *automatic* or
*performance*, not the governors of Linux: `powersave` is the normal, dynamic mode of `intel_pstate` and `amd-pstate-epp`,
and the lowest frequency for ever with the other drivers. When power-profiles-daemon offers a profile `performance`,
the program asks it instead of writing the governor. The choice is kept in `/etc/meteorlink/cpu.json`, with what the
system had set at boot, and set again at each boot by `meteorlink-cpu.service`. Tried on a Raspberry Pi 5; the Intel and
AMD cases are tested on simulated files only (`dev/test_cpu.py`).

A third choice, *performance during nights*, is kept by the dashboard itself (`cpu_nights.json` in its state
folder), not by the root program: `sync()` asks that program for *performance* at full speed just before a night starts
(`launch.py`), and a thread started by `campaign.py` looks every 5 s whether the processor is in the mode the choice
wants, which puts *automatic* back when the night ends (or after a restart with no night). A change the root program
refuses is not asked again for 5 minutes.

### cores: the acquisition out of the way of the rest

`meteorlink/machine/cores.py` has two protections, without any right and the same on ARM, Intel and AMD.

**The page.** `Gate` surrounds the routes of `web.py` that decode (`heavy()`). While a night runs, the thread of the request
gets nice 10 and the idle class of the disk (the `ffmpeg` it starts inherits both), and one request per four processors
decodes at a time; the others wait up to 15 s, then get a 503. A priority of a thread can be lowered but not raised back:
a connection serves several requests with one thread (HTTP/1.1), so the answer of a lowered thread closes its connection
(`cores.lowered()`, read by `Handler.end_headers`) and the next request gets a new thread. A new route that decodes goes
through `GATE.heavy()`.

**A core per camera** (off by default). The choice is in `~/.config/meteorlink/cores.json`, and copied in the plan of a
night when it starts. The runner claims a physical core (`cores.json` of the state folder, under a lock; a claim is dead
with its process) and gives it to the driver in `METEORLINK_DEDICATED_CPUS`. The driver is started on the *other* cores and
moves its own thread: a program built before this existed stays harmless there, and the runner gives the core back when
no thread took it. Runners (every 5 s) and Campaign move their threads off all the cores claimed (`others()`).

Measured on a Raspberry Pi 5 on 2026-12-23, with the camera emulator of pylon (2048 x 1536, Mono8, 25 frames/s, 17 s per
case) and 8 clients that read the images of a night. No frame was lost in any case.

| Case | Longest gap between two frames | Gaps over 45 ms |
|---|---|---|
| nobody connected | 41.5 ms | 0 of about 410 |
| 8 clients, no protection | 54.6 ms | 36 |
| 8 clients, low priority | 45.3 ms | 1 |
| 8 clients, low priority and dedicated core | 45.5 ms | 1 |

With four more programs that saturate the memory at a normal priority, the dedicated core did not help either (37 and 44
late frames without it, 47 and 44 with it): the memory is shared by all the cores. The emulator also makes its images on
the dedicated core, which a real camera does not: this has to be measured again with one.

### power: what is measured, and what it covers

`meteorlink/machine/power.py` gives the tile *Power* of Monitor (`state()`, in `/api/status` under `sys.power`). No
machine measures everything, so each source says what it covers. `READERS` are tried in turn: a battery in use (the
whole machine), then the file of `system/meteorlink-power`, a root service (install step `power`) with one reader per
kind of machine: the power chip of a Raspberry Pi 5 (the board, without the USB ports) and RAPL (the processor, and the
memory on some machines). To support another machine, add a class with `ok`, `source`, `covers` and `measure()` there.
The USB line of a Raspberry Pi is not a measure: it adds up the most each device says it can ask (`usb_power()`), which
Start also checks.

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
| A new item of the checklist | `machine.checks()`: `add(name, ok, detail, fix)`, the fix a command shown, never run: the step of the installer that puts the setting in place, `machine.install_step("<step>")` (the full path of `install/install.sh` of this copy, `--profile campaign --only <step>`) | `machine_checks` of `dev/mock_server.py`; [Installation](../../users/install.md) |
| A new action of the Machine tab | `fn(p) -> (code, answer)` in `machine.py` (`job()` when slow, `need_force` when it may disturb a night); its route in `meteorlink/web.py`; `static/app/machine.js` | the same route in `dev/mock_server.py`; [Campaign](../campaign-internals.md) |
| A new fact of the network | a pure `parse_*`, then `net_gather` / `net_view` | outputs recorded in `dev/net_samples.py`, checked by `dev/test_machine_net.py` |
| A role of an interface, a rule of refusal | `netconf.validate` and `netconf.apply`; `static/app/machine.js` | `dev/test_netconf.py` (the rule), `dev/test_netconf_scenarios.py` (nothing else broke), on `dev/net_fake.py`; [the HTTP API](../api.md#machine) |
| The time source | the read side in `timesource.py`, the write side in `system/meteorlink-timesource` (same night test), the install step `timesource` of `install/steps.sh`; `static/app/timesource.js` | `dev/test_timesource.py` (the root program in a fake `/etc`); `dev/test_install.sh` |
| A new sound | its synthesis and a line in `sounds.CATALOG`; `BANK_VERSION` + 1 so that the WAV files are rendered again | listen on the Machine tab of the demo (`dev/run.sh`) |
| When a sound plays | the threads of `sounds.py`; the alerts and their `key` in `campaign/status.py` | the `problems` scenario of `dev/mock_server.py` |

## Reference

::: meteorlink.machine.machine
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.machine.netconf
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

::: meteorlink.machine.cpu
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.machine.cores
    options:
      show_root_heading: true
      heading_level: 3

::: meteorlink.machine.power
    options:
      show_root_heading: true
      heading_level: 3
