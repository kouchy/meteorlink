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
change without `sudo`, reads the rest, and shows as a command what needs root. It never touches the acquisition nor
[FMDT](https://github.com/alsoc/fmdt).

It is the same code on x86-64 and on ARM64: it reads what Linux says of the machine (`/sys`, `/proc`, `nmcli`,
`wpctl`, `chronyc`). It runs on an Intel mini PC and on a Raspberry Pi 5. The two places that depend on the machine
say so: the number of one system call, per architecture (`cores.IOPRIO_SET`), and the reader of the power, per kind
of machine (`system/meteorlink-power`).

Three ways to change something, from the lightest:

| What changes | How | Installed by the step |
|---|---|---|
| audio, Bluetooth, the file indexer, the cores of the cameras | as the user, nothing to install | |
| the network (`nmcli`, checkpoints) | as the user, allowed by a polkit rule | `polkit-net` |
| the time source, the mode of the processor | a small root program run through `pkexec`, allowed by a polkit rule for this program only | `timesource`, `cpu` |

The power the machine uses is only read: a root service measures it and writes a file (step `power`).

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
  web --> cpu["cpu: mode, frequency"]
  web -- "GATE, the cores of the cameras" --> cores["cores: Gate, claims"]
  machine --> ts
  cpu -- "night_running" --> ts
  checks["campaign.checks"] -- "config" --> ts
  ts -- "pkexec" --> helper[["system/meteorlink-timesource, as root"]]
  cpu -- "pkexec" --> cpuhelper[["system/meteorlink-cpu, as root"]]
  helper --> chrony[("/etc/chrony")]
  cpuhelper --> cpufreq[("cpufreq")]
  machine -- "systemctl, wpctl, bluetoothctl, nmcli, iw, grdctl" --> system[("the system")]
  sounds -- "pw-cat" --> speaker[("audio output")]
```

`power` is read by the monitor of the machine (`campaign/status.py`); `cores` is also used by the night runner,
which claims the core of its camera.

**The package never imports `meteorlink.campaign`** (of `meteorlink.recording` it imports only `layout`, for the
sounds). What it needs from the campaign is given to it by `campaign.py` at start, as functions (a default answers
"no night" before that):

```python
# campaign.py, main()
machine.night_running = lambda: nightctl.running()
machine.start()
netconf.start()   # the order of the Internet sources, the watch on the one in use
sounds.status_fn = build_status
sounds.keep_awake_period, sounds.keep_awake_wanted = machine.keep_awake_period, machine.battery_output
machine.keep_awake_state = lambda: dict(sounds.KEEP_AWAKE)
sounds.start()
cpu.start()   # the choice "performance during the nights" follows the nights
```

Four of these lines start something that watches for the whole life of Campaign (one thread each, several for the
sounds):

| Started by | Looks every | What for |
|---|---|---|
| `machine.start()` | 10 s | the preferred Bluetooth speaker, connected again; the order of the audio outputs |
| `netconf.start()` | 15 s | the order of the sources of Internet, the source in use |
| `sounds.start()` | 5 s and 0.25 s | new alerts; new meteors of the running nights; a Bluetooth speaker kept awake |
| `cpu.start()` | 5 s | the mode *Performance during nights* |

They are drawn with the rest of Campaign in
[Inside Campaign](../campaign-internals.md#the-processes-and-who-talks-to-whom).

**What it must never do.** Raise into the HTTP handler for a failure of the machine (a failure of a tool is logged
and swallowed, a surprising output gives `{"error": ...}`; a bad parameter may still raise, and `web.py` turns it
into a 500). Run `sudo` (the checklist shows the command to
type instead). Read a password or a credential: `nmcli` is asked for named fields only, `grdctl` never gets
`--show-credentials`. Do during a night what could disturb it without being asked twice (`need_force`): a Bluetooth
scan shares the radio with the Wi-Fi access point, a flush of the indexer writes on the internal disk; the time
source is not changed at all during a night, and the processor can only be made faster.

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
their outputs (`net_status()` calls it at most once every `NET_TTL` seconds), `net_view(facts, client, host)` only
reads them, and the `parse_*` functions are pure:

```python
from meteorlink.machine import machine

# nmcli, iw, ip, ss, grdctl: named fields only
facts = machine.net_gather()
# the interface this browser comes through
dev = machine.client_iface(machine.net_run, "10.42.0.12")
# what the page shows
view = machine.net_view(facts, client="10.42.0.12", host="10.42.0.1:8765", client_dev=dev)
```

`view["net"]` lists the interfaces (`ifaces_view`): `kind` is `ethernet`, `wifi`, `usb` (a phone shared by USB, found
by its driver: `rndis_host`, `cdc_ether`, `cdc_ncm`, `ipheth`…) or `other`; `role` is `ap` (Wi-Fi access point),
`server` (NetworkManager method `shared`: DHCP server and NAT), `client`, `off` or `unplugged` (no carrier). The
source of Internet is the default route of lowest metric, with the connectivity NetworkManager checked
(`full`, `limited`, `portal`, `none`); `<name>.local` follows `allow-interfaces` / `deny-interfaces` of
`/etc/avahi/avahi-daemon.conf`.

### netconf: the role of an interface, undone by itself unless it is kept

`netconf.py` changes the network from the Machine tab. The picture shows the roles an interface can take: an
Ethernet port serves a network (NetworkManager method `shared`: DHCP and NAT) or is a client of one (DHCP, or a
fixed address with its router and name servers); the Wi-Fi is an access point or a client of another network.

![The roles an interface can take: Wi-Fi access point, Ethernet that serves a network, client of a network, a phone shared by USB](../../assets/diagrams/network-roles.svg){ width="100%" }

#### The change undoes itself

A wrong network setting can cut off the very browser that made it. So every change is made inside a
**NetworkManager checkpoint**, and NetworkManager itself undoes it unless somebody says to keep it. Follow the
picture from left to right, then down: the three boxes of the bottom are the three ways a change ends.

![Apply creates a checkpoint then makes the change; the change waits 120 seconds; Keep destroys the checkpoint, Undo rolls it back at once, and when nothing is said NetworkManager rolls back by itself](../../assets/diagrams/dev-machine-net-rollback.svg){ width="100%" }

- The checkpoint is made on the device changed (`busctl call ... CheckpointCreate`, flag
  `DELETE_NEW_CONNECTIONS`). Unless the page confirms it (`CheckpointDestroy`) within `ROLLBACK_S` = 120 s,
  NetworkManager puts the interface back, its profiles included, and deletes the connections the change made.
- The rollback does not depend on Campaign: a change that cuts the browser off undoes itself even if the service
  stops.
- A reboot before the deadline keeps the change (the checkpoint lives in the memory of NetworkManager): the way back
  in is there for that.
- The deadline counts from `CheckpointCreate`, on the monotonic clock: a step of the wall clock by chrony does not
  end a change.
- A change that waits is also an alert of Campaign (`net-pending`), seen from every tab.

Tried on the first machine (a free Ethernet port): explicit rollback, rollback at the deadline, and a confirmed
change that stays.

```python
from meteorlink.machine import netconf

netconf.apply({"iface": "enp3s0", "role": "server", "address": "10.44.0.1/24"},
              client="10.42.0.57")
# keep it; netconf.undo() puts it back now; neither: NetworkManager undoes it at 120 s
netconf.confirm()
# {"pending": {..., "remaining_s"}, "last": {"what", "outcome"}, "rescue", "rollback_s"...}
netconf.status()
```

#### What is refused before anything runs

`validate` refuses, before any command:

- an unknown interface, or a role the interface cannot take;
- **the way back in** chosen at the installation (`~/.config/meteorlink/network.toml`, step `net-roles`; HTTP 403);
- on a network the machine serves (an Ethernet port that serves, the access point), an address that is not private;
- an address that overlaps a network the machine is already on (or the network of the profile of another interface
  that serves or has a fixed address: a port without its cable has no address yet);
- an address no machine can have (loopback, link-local, multicast);
- a fixed address on a network the machine is already on; a router off the network, or that is not another machine;
- an SSID over 32 bytes; a passphrase that is not 8 to 63 printable ASCII characters (or 64 hexadecimal digits);
- a new access point or an unknown network without a passphrase (never an open network by omission);
- a channel outside 1-13 on 2.4 GHz and the 5 GHz channels (36 to 64, 100 to 144, 149 to 165);
- 80 MHz elsewhere than on 5 GHz; 40 or 80 MHz on the upper channel of a pair (40, 48...: NetworkManager would
  start it 20 MHz wide); a width without a channel.

Then, around the change itself:

- One change waits at a time (409).
- None is made while NetworkManager holds a checkpoint left from before a restart of Campaign (the flags do not
  include `DESTROY_ALL`, which would make that one permanent), nor while its checkpoints cannot be read (502).
- A read of NetworkManager that fails is never taken as "there is none" (502): a second access point or a profile
  made twice would follow.
- A command that fails, or that cannot even be run, rolls the checkpoint back at once. A port without cable that
  cannot start is not a failure (it starts when one is plugged).
- A checkpoint gone at its time is "undone by NetworkManager". Gone well before (NetworkManager restarted, somebody
  rolled it back), the outcome is told from the profile the change made: still there, the change is in place.
- Keep and Undo carry the id of the change they were shown (409 for another one), and a `CheckpointDestroy` whose
  answer was lost is checked before Keep is refused.
- While `apply` runs (up to a minute), GET `/api/machine/net` answers `pending.busy` instead of waiting.

#### Profiles: changed in place, or cloned

A checkpoint restores only the profile **active** on its device, and deletes the profiles made after it. So what is
changed must be either the active profile, or a new one. In the picture, follow the column of your case down to its
two ends, Keep and Undo.

![Three cases: the profile in use is changed in place and restored by an undo; an existing profile not in use is cloned, the clone replacing it when kept and deleted when undone; without a profile one is made, and deleted when undone](../../assets/diagrams/dev-machine-net-profiles.svg){ width="100%" }

- The profile active now is changed in place.
- Without a profile, one is made (`nmcli connection add`).
- Another existing one (the access point while the Wi-Fi is a client) is **cloned** (`<name>~new`), and the clone
  is changed and started, so that NetworkManager deletes it if the change is undone. Once kept, the old profile is
  deleted and the clone takes its name, only when the deletion went through (never two profiles of one name).
- While both exist the clone has the priority of its profile + 1, given back with the name: a cable plugged while
  the change waits starts the new role.
- A clone left under its temporary name (the renaming or the deletion failed, Campaign stopped between the two,
  NetworkManager restarted) is settled by `finish_swaps()`, before the next change and by the watcher, only while
  NetworkManager holds no checkpoint and no change waits. A clone left then is a change in place, and takes the
  place of its profile, unless that profile is the one in use and the clone is not (the clone is deleted).
- A profile bound to another interface, or in use on one, is never taken from it.

The connections made are `meteorlink-<interface>` (an Ethernet port), `meteorlink-<interface>-ap` (a new access point)
and `meteorlink-wifi-<network>` (a short hash added when two names of networks give the same profile name). A network
that already has a client profile (made by the installer or by hand) is joined with that one.

#### Wi-Fi: the known networks and the access point

- **The known networks** are every client Wi-Fi profile (`netconf.known()`). Priority and removal go through
  `set_known` (POST `/api/machine/net/known`), refused while a change waits, and for the networks of the way back in
  when it is a Wi-Fi. Their names are kept as they are, a space at either end included.
- **A client** is WPA2 (`wpa-psk`), WPA3 only (`sae`) or open (asked for explicitly), and may be hidden.
- **A known network joined without its security being said** keeps the one of its profile (the page sends none for
  a profile of another kind, WPA-Enterprise made by hand). Its security setting is removed only when open is asked
  and the profile had one, and a known open network is never turned into one that asks for a passphrase it does not
  have. It also keeps what the request does not say (hidden, a fixed address set by hand).
- **The access point** of the install step `wifi-ap` is changed rather than doubled: its band is kept when the
  channel is auto, its channel and width are kept when the request gives none, as the form does for a channel it
  does not offer (`netconf.ap_settings()` fills the form).
- **On 5 GHz**, `netconf.radio()` first asks the card what it may do (`iw phy channels`: no channel marked disabled,
  no IR or radar; `iw reg get`: its country). The change is refused (409) before anything is touched when the card
  may not start an access point there, or on a channel shared with the radars (52 to 144), unless the request says
  `force`: the page warns, asks, and sends it. The checkpoint undoes what the card then refuses.
- **Priorities**: a new access point gets priority 0, the known networks 100: they start at boot before it.
  NetworkManager only chooses among them when it looks for a network (at start-up, or when the Wi-Fi is a client and
  loses its own): while the machine is the access point it does not scan.
- **The networks around**: `netconf.scan()` (GET `/api/machine/net/scan?iface=`, names kept as they are, one rescan
  every 30 s at most).

The passphrase goes to `nmcli` as an argument (readable in the process list while it runs: the machine is meant to
have one user), is never kept nor returned, and is replaced by `********` in any message. Rights: the polkit rule of
the install step `polkit-net`, no sudo.

#### How it is tested, and what is still to check

The tests run on the NetworkManager of `dev/net_fake.py` (profiles, secrets, activations, cables and checkpoints
kept as the real one keeps them):

- `dev/test_netconf.py`: each rule.
- `dev/test_netconf_scenarios.py`: whole role changes, then 3000 random sequences of changes kept, undone, left to
  their deadline or cut by a restart of Campaign, on four machines. An undone, refused or failed change must leave
  NetworkManager exactly as it was, a kept one the role asked and no clone; the way back in is never named by a
  command; an access point never loses its passphrase. Then one scenario per defect an independent reading found.

What they cannot tell is what the real NetworkManager does where `net_fake.py` only supposes it. **Still to check on
a real NetworkManager** (only a free Ethernet port was tried on the first machine, no Wi-Fi command):

- a passphrase changed in place on the profile in use is restored by a rollback;
- the port connects again by itself after the rollback of a device that had nothing active;
- `DELETE_NEW_CONNECTIONS` is global, so a connection NetworkManager made by itself while a change waited (a phone
  plugged) is deleted by a rollback;
- deleting a profile that came from netplan;
- an SSID or a passphrase that starts with `--`.

#### The order of the Internet sources

When several interfaces reach Internet (a cable, a Wi-Fi, a phone), the operator says which one comes first
(**Order of the Internet sources** in the Machine tab, POST `/api/machine/net/order`). The order is a list of
interfaces kept in `~/.config/meteorlink/internet.json`. `usb` stands for any phone shared by USB, found by its
driver (`rndis_host`, `cdc_ether`, `cdc_ncm`, `ipheth`…) since its interface name changes with the phone; a USB
Ethernet adapter on `cdc_ether`/`cdc_ncm` counts as one too.

Linux already chooses between several default routes: it takes the one of lowest metric. So the order needs no switch
of our own, only the right metrics. The picture shows four interfaces, three of them in the order.

![Four interfaces with a default route: enp3s0, wlan0 and usb, in the order, have the metrics 20, 25 and 30; enp4s0, left out, keeps the 100 of NetworkManager; Linux takes the lowest metric that has a route](../../assets/diagrams/dev-machine-inet-order.svg){ width="100%" }

The watcher of `netconf` applies it every 15 s (never while a change is being made or waits, nor while
NetworkManager holds a checkpoint):

- Each listed interface that has a default route gets the metric of its rank, 20, 25, 30…, below every default of
  NetworkManager (100 Ethernet, 600 Wi-Fi): a listed source always wins over one left out.
- The metric is set on the device only (`nmcli device modify`: the applied connection, no reconnection, the stored
  profile untouched), and compared with the metric of the route itself (without the 20000 NetworkManager adds when a
  device has no full connectivity).
- It is given back (-1) when an interface leaves the list, also after a restart of Campaign. A reconnection starts
  afresh and the watcher sets it again.
- A metric that cannot be set, or a route that does not move (a default route of its own, or a device that
  reconnected right after), is set again every 5 minutes, with one event per new failure and one when it holds at
  last.
- A route whose own metric equals that of its rank is taken as set by the watcher. Two phones shared at once get the
  same metric (`usb`). The way back in is not left out of the order: only its metric moves, never its role.

The same watcher follows the source in use: the default route of lowest metric; NetworkManager connectivity `none`,
`limited` or `portal` is "not answering", `unknown` is not. A change is believed after 3 looks in a row (about
45 s). Then comes an event, and two alerts of Campaign (`netconf.inet_alerts`, in `status.build_status`, never
breaking it):

| Alert | When |
|---|---|
| `inet-lost` | Internet stops after it was there (a machine that never had it, in the field, gets none) |
| `inet-fallback` | for 10 minutes, when a source further in the order takes over (the phone counted as `usb`, whatever its interface) |

### cpu: the speed of the processor

`meteorlink/machine/cpu.py` reads the files of cpufreq (`state()`), the same for Intel, AMD and ARM. The page says
*Automatic* or *Performance*, not the governors of Linux: `powersave` is the normal, dynamic mode of `intel_pstate`
and `amd-pstate-epp`, and the lowest frequency for ever with the other drivers.

#### A change that needs root

Writing the files of cpufreq needs root, and Campaign runs as an ordinary user. The picture shows the path of one
change. The left column runs as the user of the dashboard; only the dashed zone runs as root, and the only door
into it is the polkit rule in the middle.

![The Machine tab sends POST /api/machine/cpu; cpu.change runs pkexec meteorlink-cpu; a polkit rule lets this user run this one program as root; the program writes the files of cpufreq and /etc/meteorlink/cpu.json, and answers one line of JSON](../../assets/diagrams/dev-machine-privileged.svg){ width="100%" }

1. The page sends `{"mode", "max_khz"}` to `POST /api/machine/cpu`. `cpu.change` checks them against what the
   machine offers (`freqs`), and refuses during a night what would slow the processor (409).
2. `cpu.py` runs `pkexec /usr/local/sbin/meteorlink-cpu set automatic|performance full|<kHz>`, one at a time.
3. The polkit rule `/etc/polkit-1/rules.d/50-meteorlink-cpu.rules` (install step `cpu`) answers yes without a
   password for this program, as root, asked by the user who installed Campaign. Nothing else is allowed by it.
4. `system/meteorlink-cpu` trusts nothing: `python3 -I` (no environment, no user module), root only, two words
   checked, one run at a time (a lock in `/run`). It writes the governor, the energy preference and the highest
   frequency of every cpufreq policy, and puts them back when the kernel refuses one. When power-profiles-daemon
   offers a profile `performance`, it asks it instead of writing the governor.
5. The choice is kept in `/etc/meteorlink/cpu.json`, with what the system had set at boot, and set again at each
   boot by `meteorlink-cpu.service` (`meteorlink-cpu apply`).

Why a program and a rule, and not `sudo`: the page never holds a password, and the rule names one program whose
arguments are two words. The time source is built the same way (`system/meteorlink-timesource`, step
`timesource`).

Tried on a Raspberry Pi 5; the Intel and AMD cases are tested on simulated files only (`dev/test_cpu.py`).

#### Performance during nights

A third choice, *Performance during nights*, is kept by the dashboard itself, not by the root program. The picture
is a time line: the band is the mode of the processor, the green bar under it the life of a night.

![Before a night the processor is automatic; at Start launch.py calls cpu.sync(night=True) and it becomes performance at full speed; when no night runs any more the watch of cpu.py puts automatic back](../../assets/diagrams/dev-machine-cpu-nights.svg){ width="100%" }

- The choice is the file `cpu_nights.json` of the state folder: `{"max_khz": ...}`, the limit of frequency wanted
  *outside* the nights (`null`: none). The file there means the mode is chosen; any other choice removes it.
- `sync(night=True)` is called by `launch.py` just before a night starts: the root program is asked for
  *performance* at full speed before the driver opens the camera.
- A thread started by `campaign.py` (`cpu.start()`) calls `sync()` every 5 s. It asks the root program only when
  the processor is not in the mode the choice wants: this is what puts *automatic* back when the night ends, or
  after a restart of Campaign with no night.
- A change the root program refuses is not asked again for 5 minutes (`RETRY_S`).
- "A night runs" is read from the processes (`timesource.night_running()`), the same test as the root program of the
  time source. The root program of the processor does not look: `cpu.change` is what refuses.

### cores: the acquisition out of the way of the rest

A camera cannot wait: a frame that nobody takes is lost. `meteorlink/machine/cores.py` has two protections, without
any right and the same on ARM, Intel and AMD.

#### The gate of the page

During a night, ten people looking at images must slow their images down, not the night. `Gate` surrounds the
routes of `web.py` that decode (`GATE.run(fn, ...)`). Follow the picture from the top left.

![A request that decodes: without a night its own thread does the work as it comes; during a night the work is handed to a thread of a low priority, nice 10 and the idle disk class, one per four processors, while the request waits; when one takes it, it decodes and the request answers on a connection that is kept; after 15 seconds without one the request answers 503](../../assets/diagrams/dev-machine-gate.svg){ width="100%" }

- **Low priority**: the work is done by a thread that has nice 10 and the idle class of the disk
  (`lower_thread()`); the `ffmpeg` it starts inherits both.
- **A few at a time**: one such thread per four processors (one on a Raspberry Pi 5, which has four), started when
  first needed and ended after 60 s with nothing to do (`IDLE_S`). Work that no thread took within 15 s (`WAIT_S`)
  is forgotten and its request gets a 503.
- **Why another thread**: a priority of a thread can be lowered but not raised back, and a connection serves
  several requests with one thread (HTTP/1.1), the next of which may be the status of the page. Lowering the thread
  of the request therefore meant closing its connection: one new connection for each image of the live view during
  a night. Handed over, the work is the only thing that is slow, and the connection is kept (400 images on a
  Raspberry Pi 5: 400 connections before, 1 now; 17 to 15.5 ms per image on the machine itself, and the 7 ms of a
  handshake over Wi-Fi no longer paid for each image). Should the thread of a request be lowered all the same,
  `Handler.end_headers` still closes its connection (`cores.lowered()`).
- **What is handed over** is a function and its arguments, never the request: the answer is written by the thread
  of the request. An error raised by the work is raised again there.
- **Whether a night runs** is asked at most every 2 s.

| Route | Slot |
|---|---|
| `/api/frame.png`, `/api/replay/frame.png` | yes |
| `/api/clip` (the conversion for the browser) | yes |
| `/api/black/measure`, `/api/compress/estimate` | yes |
| `/api/replay/info`, `/api/replay/video.mp4` | no: a low thread of its own (`run(..., slot=False)`) |

A new route that decodes goes through `GATE.run()`.

#### A core per camera

Off by default (**Machine → Processor → Cores of the cameras**). The picture shows a processor of four cores, such
as a Raspberry Pi 5: the last core is given to the camera, and the four steps below it say how.

![On four cores, core 0 is not given in automatic mode, cores 1 and 2 are shared by FMDT, Campaign and the rest, and core 3 holds only the thread of the driver that takes the frames; the runner claims the core, tells the driver, the driver moves its thread, and everything else is kept off every 5 seconds](../../assets/diagrams/dev-machine-cores.svg){ width="100%" }

- **The choice** is in `~/.config/meteorlink/cores.json` (`off`, `automatic` or `manual` with a list), and copied in
  the plan of a night when it starts: it holds for the nights started after it.
- **Which cores** (`candidates`): two physical cores are never given (`KEEP`). *Automatic* never gives the core of
  processor 0, where Linux sends most interrupts of the devices; it takes the fast cores first (a processor may have
  slow ones), then the last ones.
- **The claim**: the runner claims a physical core in `cores.json` of the state folder, under a lock. A claim is dead
  with its process.
- **The driver** gets the core in `METEORLINK_DEDICATED_CPUS`. It is started on the *other* cores and moves its own
  thread: a program built before this existed stays harmless there, and the runner gives the core back when no
  thread took it. A driver says that it knows how with `dedicated_core` in its `driver.toml`.
- **The rest**: runners (every 5 s) and Campaign (`Follower`, in the loop that measures the machine) move their
  threads off all the cores claimed (`others()`). The other programs of the machine may still use them.

#### What was measured

Measured on a Raspberry Pi 5 on 2026-12-23, with the camera emulator of pylon (2048 x 1536, Mono8, 25 frames/s, 17 s
per case) and 8 clients that read the images of a night. No frame was lost in any case.

| Case | Longest gap | Gaps over 45 ms |
|---|---|---|
| nobody connected | 41.5 ms | 0 of about 410 |
| 8 clients, no protection | 54.6 ms | 36 |
| 8 clients, low priority | 45.3 ms | 1 |
| 8 clients, low priority and dedicated core | 45.5 ms | 1 |

The gap is the time between two frames (40 ms at 25 frames/s). The low priority is what helps; the dedicated core
adds nothing here. With four more programs that saturate the memory at a normal priority, the dedicated core did not
help either (37 and 44 late frames without it, 47 and 44 with it): the memory is shared by all the cores. The
emulator also makes its images on the dedicated core, which a real camera does not: this has to be measured again
with one.

### power: what is measured, and what it covers

`meteorlink/machine/power.py` gives the tile *Power* of Monitor (`state()`, in `/api/status` under `sys.power`). No
machine measures everything, so each source says what it covers. `READERS` are tried in turn:

| Source | Covers |
|---|---|
| a battery in use | the whole machine |
| the power chip of a Raspberry Pi 5 | the board, without the USB ports |
| RAPL (Intel, AMD) | the processor, and the memory on some machines |

The last two come from the file of `system/meteorlink-power`, a root service (install step `power`) with one reader
per kind of machine. To support another machine, add a class with `ok`, `source`, `covers` and `measure()` there.
The USB line of a Raspberry Pi is not a measure: it adds up the most each device says it can ask (`usb_power()`),
which Start also checks.

### timesource: GPS or Internet, chosen by hand

What chrony follows is chosen on the Machine tab (block **Chrony**), never automatically: the GPS, or NTP servers
(those of the system, or addresses given by the operator). The picture shows the two sources and what a night keeps
of them.

![A GPS receiver read by gpsd, and NTP servers, are the two sources chrony can follow; one is chosen and sets the clock of the machine; the night keeps the state of chrony in its folder time](../../assets/diagrams/time-sources.svg){ width="100%" }

This module only **reads** the files of chrony (`config()`) and what `chronyc` sees (`state()`). The change is made
by `system/meteorlink-timesource`, a small program installed as root (install step `timesource`) and run through
`pkexec`, as [for the processor](#a-change-that-needs-root):

- `meteorlink-timesource set gps|internet|manual ubuntu|<address>,...`: `ubuntu` is the servers that came with the
  system; 1 to 8 addresses take their place.
- The source that is not chosen stays watched (`noselect`): chrony shows its offset but never follows it. The
  servers a network gives through DHCP are only watched, whatever the choice. `manual`: every source is watched.
- `meteorlink-timesource settime <seconds>` moves the clock by that much, then sets the hardware clock from it
  (`hwclock --systohc`) and has chrony forget what it measured before. `meteorlink-timesource keeprtc` only sets
  the hardware clock. Both in manual mode only: chrony would undo the first, and has the kernel do the second
  when it follows a source. Manual is read in the files this program manages; a source written in another file
  of chrony is seen only once chrony follows it (`chronyc sources`), and the clock is then not set either, nor
  when chrony runs and does not answer. The clock is not set either while chrony still says it is synchronized
  to a source (`chronyc tracking`, which goes on saying so long after the source is gone): `set manual` restarts
  chrony whenever it goes by a source, also when no file changes, and chrony then says nothing of the clock.
  A refusal says whether something was done all the same (`touched`: files written, chrony asked to restart);
  the answer to `set manual` says what chrony went by until then (`went_by`).
- It refuses during a night (chrony is restarted, which may step the clock; the clock is moved), with the same
  test as `night_running()` here, so that the page and the program agree. `keeprtc` alone runs during a night. It
  puts the files back when chrony does not restart.
- Two changes of the source are at least 10 s apart (429).

```python
from meteorlink.machine import timesource

timesource.config()["mode"]          # "gps", "internet", "manual", "both" or "none": what the files of chrony say
st = timesource.state()              # and what chronyc sees; st["can_change"], st["why_not"], st["clock"]
code, answer = timesource.change({"mode": "gps", "servers": None})   # POST /api/machine/timesource
```

### A clock set by hand

In manual mode chrony follows nothing and says nothing of the clock (`Not synchronised`): MeteorLink keeps its own
note of it, `manual_time.json` in the state folder.

- **Setting.** The page (`static/app/timesource.js`) asks `GET /api/machine/clock` a few times and compares with
  the clock of its device: the answer with the shortest round trip gives the difference, and half that round trip
  how sure it is. It sends the difference (`POST /api/machine/clock`), not a time: a difference stays true while
  the request travels and while the root program starts. Two ways to set, the same route:
    - *Set to the time of this device*: the difference just measured, at once under an hour, after a question
      from an hour up. The difference is then measured again after the answer, and nothing is sent when it is not
      the one the question showed (the clock of the device may have been set while the question was open);
    - *Set when the watch shows it*: a time typed in UTC, and a click at the moment a watch shows it. The device is
      then only the stopwatch between the click and the measure (`performance.now()`, not its clock, which has
      no part in this setting): the difference sent is the time typed minus what the machine said at the click,
      always after a question that shows it, and noted half a second less sure (the hand on the button).

  The page measures again at every click, every 10 s while the section is shown, and after every setting. The `token` of the measure names the run of Campaign that gave it and dates it by the
  monotonic clock of the machine. A measure of another run, older than 5 min, or made before the last time the
  clock may have been moved (a setting or a change of the source, tried or done) is refused: no difference is
  applied twice, nor to a clock that is not the one that was measured.
- **The note.** `set`: when, by what (`device`, `typed`, or `chrony` when manual is chosen while chrony is
  synchronized: the clock is then as chrony left it), by how much, how sure. `history`: the last 20 settings.
  `seen`: the last time the clock was seen good, noted every 10 min, and the run of the machine it was seen in.
  `off_s`, `restarts`: since the setting, the time between the last time seen before a restart and the start of
  the machine (its clock was then kept by the hardware clock alone, which drifts much more). `rtc_ok`: the
  hardware clock was set from the clock the last time it was tried. `lost`: why the clock cannot be trusted any
  more. A night runner that finds the clock wrong cannot write the note (the dashboard alone does, read then
  written under a lock of its own): `say_lost(why)` writes `manual_time.json.lost` beside it, `{set_at, why}`,
  and `read_note()` gives its reason as `lost` while `set_at` is the setting the note holds. A new setting makes
  it void.
- **What it is worth.** `manual_clock(mode, note)` says `valid` when the mode is manual, the clock was set, and:
    - in the same run of the machine, it does not say a time before the last one seen;
    - after a restart, the machine has a hardware clock, that clock had been set from the clock, and the machine
      **started** after the last time seen. A clock that started before and ran past that time since is late by as
      long as the machine was off.

  A machine without a clock battery that loses its power starts again from an old date: the clock is then to be
  set again. What is found wrong is written in the note (`lost`) and stays wrong until a new setting. Choosing a
  source again ends what was set by hand: back in manual, the clock is to be set, unless chrony is synchronized
  at that moment (the clock is then noted as set by chrony). The same whenever Manual is chosen while chrony
  went by a source all the same (one of its own, a server given by a network): noted as set by chrony when it
  says the clock is synchronized, over when it says nothing. In manual mode, while chrony follows a source or
  still says the clock is synchronized to one, the clock is neither valid nor set (`can_set`), and that is the
  reason told: no setting by hand can then be more recent than what chrony says. A note damaged by a power cut
  is no note.
- **When it fails.** Before the root program is asked to set the clock, or to change the source while a clock set
  by hand is at stake (Manual is left, or asked), the note is marked `lost`. It is taken back only when it is
  sure that the setting still stands: the program refused without doing anything (it says so: `touched`), or
  Manual was asked again and the program found chrony going by no source (`went_by`). A dashboard stopped
  meanwhile, an answer that does not come, a restart of chrony that fails half way, a note that cannot be written
  afterwards: all leave a clock that is to be set again, never a setting that passes for good. When the note
  cannot be written beforehand, nothing is done.
- **The watch.** `tick()`, every minute in Campaign (`start()`), notes the time seen, writes `lost` (also when it
  finds a source chosen without the page, unless a change is in progress), and has the hardware clock set again
  from the clock every hour (`keeprtc`; every 5 min while it fails): in manual mode nothing else does, and the
  machine starts from that clock after a restart. A clock that cannot be trusted is neither noted as seen nor
  copied.
- **One answer for everybody.** `trust(synced, etc, note, followed=, mode=, local=)` says whether the clock can
  be trusted: `{"good", "by", "why", "mode", "manual"}`. The night runner, the scheduler, the checks before a
  night and Monitor all ask it (`checks.check_clock()` carries it as `good`, `by`, `why`, `manual`), so that a
  night is never started to be refused. A clock chrony says synchronized is good, whatever the mode (`by`:
  `chrony`). In manual mode the clock is good while `manual_clock()` says it valid (`by`: `manual`): also when
  chrony does not answer or is not installed any more (nothing undoes a clock set by hand), and when chrony says
  the clock is synchronized to its own clock (`local` in chrony.conf, the reference `7F7F0101`), which is no
  source. In the other modes a clock that is not synchronized is not good; `good` is `None` when nothing can
  tell (no chrony, and systemd does not say).
- **What is told with it.** `watched(text)` reads `chronyc -n -c sources` and gives the best source that is only
  watched (state `?`, it answers, the smallest error): `{name, kind, offset_s, error_s}`, where `offset_s` above 0
  is a clock **ahead** of that source (the other way round from the `System time` of `chronyc tracking`).
  `far_off()` says it further than `WATCH_OFF_S` (1 s), its own error taken off. A clock set more than `OLD_S`
  (7 days) ago is `old`. `rtc_battery()` reads `battery_voltage` of the hardware clocks: `False` under 1 V (a
  Raspberry Pi 5 without its battery reads some millivolts), `None` where the clock does not tell.
  `hand_alerts(m, running)` and `hand_check(m, gps_here, simulated)` are the words of Monitor and of the line
  **Clock (set by hand)** of the checks before a night; the demo server uses the same.
- **The program installed.** It carries a `LEVEL`; `helper_level()` reads it in the file installed. A program of
  before the manual mode (no level) still changes the source; Manual and the setting are refused with it, and the
  page says to run the install step again.
- **The rest of the dashboard.** The roles count on the monotonic clock: a clock set by months logs nobody out,
  and the date of a login is worked out from the clock when it is shown.

```python
st = timesource.state()["clock"]     # {"manual", "valid", "why", "set", "age_s", "off_s", "restarts", "rtc_ok", "rtc", "battery", "rtc_set", "history"}
t = timesource.trust(synced)         # {"good": True, "by": "manual", "why": None, "mode": "manual", "manual": {...}}
now = timesource.clock_now()         # GET /api/machine/clock: {"utc", "token"}
code, answer = timesource.set_clock({"offset_s": 3.25, "uncertainty_s": 0.012, "by": "device", "token": now["token"]})
```

Limits. Whether the hardware clock kept running while the machine was off cannot be told: a machine that restores
a saved time at boot (fake-hwclock, systemd-timesyncd) may start after the last time seen and be late all the
same, by as much as the 10 minutes between two notes of the time seen plus the time it was off. The runner of a
night that was recording then still sees a clock before the last time that night wrote, by more than 2 minutes
(6 hours for a night recorded with the clock not checked), when it is started again (a resume, or a night that is
not resumed): it says the clock lost (`say_lost`). A time saved at a clean shutdown and restored at the start is
within those 2 minutes: it is not seen, however long the machine was off. A machine that recorded no night, or
whose runner is not started again, has nothing to tell it either. A source chosen without the page and
undone before the watch looks (a minute), or while Campaign is stopped, is not seen: the setting of before
stands. Other times the dashboard keeps in memory are not moved with the clock, and the durations of a night are
still counted on the clock (it is not set during a night).

`campaign/checks.py` uses `config()` too: on a machine that has a GPS, the clock check of the pre-flight warns when the
GPS is not the source chosen, also when the clock is set by hand.

### sounds: one bank, played by the machine and by the browsers

Every sound is rendered once to a WAV file (numpy) in `STATE_DIR/sounds`; the browsers load the same files
(`/api/sounds/<id>.wav`), so the machine and the pages play the same sound. On the machine, a PipeWire stream
(`pw-cat`) opens on demand, starts with a short silence (a Bluetooth speaker that was idle loses the start of a
sound), and closes after 25 s without sound. The mixer (`sounds.json`) is set from the Machine tab.

Three threads feed this player:

| Thread | Every | Plays |
|---|---|---|
| `_status_loop` | 5 s | the new alerts, read from the status of the dashboard (`status_fn`); an error repeats until it is acknowledged |
| `_clip_loop` | 0.25 s | the meteors: the new files of `fmdt/meteor_clips/` of each camera that records or, for a run without clips, the meteors FMDT counts. A meteor sounds a few tenths of a second after FMDT's decision |
| `_keep_awake_loop` | 5 s | a signal nobody hears, for a Bluetooth speaker on battery that would switch itself off, when nothing was played for the time chosen |

## Where to change what

| Change | Files to touch | Tests and docs |
|---|---|---|
| A new item of the checklist | `machine.checks()`: `add(name, ok, detail, fix)`, the fix a command shown, never run: the step of the installer that puts the setting in place, `machine.install_step("<step>")` (the full path of `install/install.sh` of this copy, `--profile campaign --only <step>`) | `machine_checks` of `dev/mock_server.py`; [Installation](../../users/install.md) |
| A new action of the Machine tab | `fn(p) -> (code, answer)` in `machine.py` (`job()` when slow, `need_force` when it may disturb a night); its route in `meteorlink/web.py`; `static/app/machine.js` | the same route in `dev/mock_server.py`; [Campaign](../campaign-internals.md) |
| A new fact of the network | a pure `parse_*`, then `net_gather` / `net_view` | outputs recorded in `dev/net_samples.py`, checked by `dev/test_machine_net.py` |
| A role of an interface, a rule of refusal | `netconf.validate` and `netconf.apply`; `static/app/machine.js` | `dev/test_netconf.py` (the rule), `dev/test_netconf_scenarios.py` (nothing else broke), on `dev/net_fake.py`; [the HTTP API](../api.md#machine) |
| The time source | the read side in `timesource.py`, the write side in `system/meteorlink-timesource` (same night test), the install step `timesource` of `install/steps.sh`; `static/app/timesource.js` | `dev/test_timesource.py` (the root program in a fake `/etc`); `dev/test_install.sh` |
| The mode of the processor | the read side and `sync()` in `cpu.py`, the write side in `system/meteorlink-cpu`, the install step `cpu` of `install/steps.sh`; `static/app/cpu.js` | `dev/test_cpu.py` (simulated files of cpufreq) |
| A route that decodes images | `GATE.run(fn, ...)` in `web.py` (`slot=False` when it already runs one at a time) | `dev/test_cores.py`, `dev/test_connection.py` |
| Which cores a camera may take | `cores.candidates`, `cores.claim`; the runner side in `campaign/nightrun.py` (`take_core`, `tend_cores`) | `dev/test_cores.py` |
| The power of another kind of machine | a reader class in `system/meteorlink-power` (`ok`, `source`, `covers`, `measure()`) | `dev/test_power.py` |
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
