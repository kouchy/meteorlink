"""A NetworkManager for the tests of the changes of the network (test_netconf.py, test_netconf_scenarios.py): the
recorded outputs of meteor (net_samples) for what is read, plus profiles, activations and checkpoints kept as the real
one keeps them.

What it holds to, as NetworkManager 1.54 does on meteor: a checkpoint is taken on one device; rolled back, it puts
back the profile that was active on that device (its settings, its secrets) and starts it again, deletes the profiles
made after it, and nothing else: a profile changed while it was not active stays changed. nmcli names a property by
its setting or by an alias (wifi-sec.psk is 802-11-wireless-security.psk); a secret is never shown; removing a setting
a profile does not have is an error; an Ethernet port without a cable, a Wi-Fi network out of reach or a passphrase
missing make the activation fail; deleting an active profile stops it; a profile that does not exist is an error
(exit status 10) for the command that reads it. broken: the commands that fail as if NetworkManager did not answer."""
import json

import net_samples as S

DEVICES = {"enp86s0": 2, "enp87s0": 3, "wlp88s0f0": 4}
DEV_PATH = "/org/freedesktop/NetworkManager/Devices/%d"
UUIDS = {"ap-ssh": "01996a2f-5650-47af-8f2e-6d0909737650", "netplan-enp86s0": "78726eb1-282c-32c9-9ecf-1556ab2dad8d", "lo": "51ed5454-a9ab-413a-95da-15d1b5682065"}
ALIASES = {"wifi-sec.": "802-11-wireless-security.", "wifi.": "802-11-wireless.", "con.": "connection.", "ip4.": "ipv4.", "ip6.": "ipv6."}
SECRET = "802-11-wireless-security.psk"
PSK = "s3cret pass!"


def canon(k):
    for a, full in ALIASES.items():
        if k.startswith(a):
            return full + k[len(a):]
    return k


class NM:
    """settings: {connection: {property: value}}; active: {device: connection}; carrier: the Ethernet ports with a
    cable; in_range: the Wi-Fi networks in reach (None: every one). fail: "up" or "add" makes that command fail."""
    def __init__(self, fail=None, carrier=True, active=None, in_range=None, **over):
        self.base = S.runner(**over)
        self.carrier = {"enp86s0"} | ({"enp87s0"} if carrier else set())   # carrier=False: no cable on enp87s0, as on meteor
        self.in_range = in_range
        self.conns = {"ap-ssh": "802-11-wireless", "netplan-enp86s0": "802-3-ethernet", "lo": "loopback"}
        self.settings = {n: {} for n in self.conns}
        self.settings["ap-ssh"] = {"802-11-wireless.ssid": "meteor", "802-11-wireless.mode": "ap", "connection.interface-name": "wlp88s0f0",
                                   "802-11-wireless.channel": "13", "802-11-wireless.channel-width": "20mhz", "802-11-wireless.band": "bg",
                                   "ipv4.method": "shared", "ipv4.addresses": "10.42.0.1/24",
                                   "802-11-wireless-security.key-mgmt": "wpa-psk", SECRET: "the passphrase of meteor"}
        self.settings["netplan-enp86s0"] = {"connection.interface-name": "enp86s0", "ipv4.method": "auto"}
        self.active = active or {"wlp88s0f0": "ap-ssh", "enp86s0": "netplan-enp86s0"}
        self.ck, self.n, self.calls, self.fail = set(), 0, [], fail
        self.rolled, self.destroyed, self.snap = [], [], {}
        self.broken = []   # texts: a command that holds one fails as a tool that timed out (NetworkManager busy)

    # ---- the profiles ----
    def profile(self, name, typ, **settings):
        """A profile that exists already (made by the installer, by hand, by an earlier change)."""
        self.conns[name] = typ
        self.settings[name] = {k.replace("__", ".").replace("_", "-") if "__" in k else k: v for k, v in settings.items()}   # connection__interface_name
        return self

    def set(self, name, pairs):
        s = self.settings[name]
        i = 0
        while i < len(pairs):
            if pairs[i] == "remove":
                pre = pairs[i + 1] + "."
                if not any(k.startswith(pre) for k in s):
                    return 1, "Error: setting '%s' is not present in the connection.\n" % pairs[i + 1]
                for k in [k for k in s if k.startswith(pre)]:
                    del s[k]
            elif canon(pairs[i]) == "connection.id":
                new = pairs[i + 1]
                self.conns[new] = self.conns.pop(name)
                self.settings[new] = self.settings.pop(name)
                self.active = {d: (new if n == name else n) for d, n in self.active.items()}
                name = new
            else:
                s[canon(pairs[i])] = pairs[i + 1]
            i += 2
        return 0, ""

    def up(self, name):
        s, typ = self.settings[name], self.conns[name]
        dev = s.get("connection.interface-name") or self.snap.get("dev")
        if self.fail == "up":
            return 4, "Error: Connection activation failed: Secrets were required, but not provided (psk %s)\n" % PSK
        if typ == "802-3-ethernet" and dev not in self.carrier:
            return 4, "Error: Connection activation failed: No suitable device found for this connection (device %s not available because device has no carrier).\n" % dev
        if typ == "802-11-wireless" and s.get("802-11-wireless.mode") != "ap":
            if self.in_range is not None and s.get("802-11-wireless.ssid") not in self.in_range:
                return 4, "Error: Connection activation failed: (53) The Wi-Fi network could not be found.\n"
            if s.get("802-11-wireless-security.key-mgmt") and not s.get(SECRET):
                return 4, "Error: Connection activation failed: Secrets were required, but not provided.\n"
        self.active[dev] = name
        return 0, "Connection successfully activated\n"

    # ---- the cables ----
    def unplug(self, dev):
        self.carrier.discard(dev)
        self.active.pop(dev, None)   # no carrier: the connection of the port stops

    def plug(self, dev):
        """A cable plugged: the profile of the port that starts by itself, the highest priority first."""
        self.carrier.add(dev)
        c = [n for n, t in self.conns.items() if t == "802-3-ethernet" and self.settings[n].get("connection.interface-name") == dev
             and self.settings[n].get("connection.autoconnect", "yes") != "no"]
        if c and dev not in self.active:
            self.active[dev] = max(c, key=lambda n: int(self.settings[n].get("connection.autoconnect-priority") or 0))

    # ---- the checkpoints ----
    def rollback(self):
        s = self.snap
        for n in set(self.conns) - s["names"]:   # DELETE_NEW_CONNECTIONS
            del self.conns[n]
            self.settings.pop(n, None)
        self.active = {d: n for d, n in self.active.items() if n in self.conns}
        if s["active"] and s["active"] in self.conns:
            self.settings[s["active"]] = dict(s["settings"])
            self.active[s["dev"]] = s["active"]
        else:
            self.active.pop(s["dev"], None)

    def expire(self):
        """The time of the checkpoint is over: NetworkManager rolls back by itself."""
        for p in list(self.ck):
            self.ck.discard(p)
            self.rolled.append(p)
            self.rollback()

    def bus(self, cmd):
        if "get-property" in cmd:
            return 0, json.dumps({"type": "ao", "data": sorted(self.ck)})
        m = cmd[cmd.index("call") + 4]
        if m == "CheckpointCreate":
            if self.ck:
                return 1, "Call failed: device already in a checkpoint"
            self.n += 1
            p = "/org/freedesktop/NetworkManager/Checkpoint/%d" % self.n
            dev = {DEV_PATH % v: k for k, v in DEVICES.items()}[cmd[-3]]
            act = self.active.get(dev)
            self.snap = {"names": set(self.conns), "active": act, "settings": dict(self.settings.get(act, {})), "dev": dev}
            self.ck = {p}
            return 0, json.dumps({"type": "o", "data": [p]})
        p = cmd[-1]
        if p not in self.ck:
            return 1, "Call failed: checkpoint does not exist"
        self.ck.discard(p)
        if m == "CheckpointRollback":
            self.rolled.append(p)
            self.rollback()
        else:
            self.destroyed.append(p)
        return 0, "{}"

    # ---- the commands ----
    def __call__(self, cmd, timeout=4):
        self.calls.append(list(cmd))
        c = " ".join(cmd)
        if any(b in c for b in self.broken):
            return 1, "Error: Timeout 4 seconds expired\n"
        if cmd[0] == "busctl":
            return self.bus(cmd)
        if c.startswith("nmcli -g GENERAL.DBUS-PATH device show "):
            return 0, DEV_PATH % DEVICES.get(cmd[-1], 9) + "\n"
        if c in ("nmcli -t -f NAME,UUID,TYPE,DEVICE connection show --active", "nmcli -t -f NAME connection show --active"):
            rows = [(n, UUIDS.get(n, n), self.conns[n], d) for d, n in self.active.items() if n in self.conns] + [("lo", UUIDS["lo"], "loopback", "lo")]
            return 0, "".join(":".join(r if "UUID" in c else r[:1]) + "\n" for r in rows)
        if c.startswith("nmcli -t -f connection.id,connection.type,") and cmd[-1] in self.conns:
            return 0, "connection.id:%s\nconnection.type:%s\n" % (cmd[-1], self.conns[cmd[-1]]) + \
                "".join("%s:%s\n" % kv for kv in self.settings[cmd[-1]].items() if kv[0].startswith("ipv4."))
        if c == "nmcli -t -f NAME,TYPE connection show":
            return 0, "".join("%s:%s\n" % kv for kv in self.conns.items())
        if cmd[:3] == ["nmcli", "-t", "-f"] and cmd[4:6] == ["connection", "show"] and len(cmd) == 7 and cmd[-1] in self.conns:   # fields of a profile
            s = self.settings[cmd[-1]]
            return 0, "".join("%s:%s\n" % (k, s[k].replace(":", "\\:")) for k in cmd[3].split(",") if k in s and k != SECRET)
        if cmd[:3] == ["nmcli", "-t", "-f"] and cmd[4:6] == ["connection", "show"] and len(cmd) == 7 and cmd[-1] not in UUIDS.values():
            return 10, "Error: %s - no such connection profile.\n" % cmd[-1]
        if c == "nmcli -t -f DEVICE,TYPE device":
            return 0, "".join("%s:%s\n" % (d, "wifi" if d.startswith("wl") else "ethernet") for d in DEVICES) + "lo:loopback\n"
        if cmd[:3] == ["nmcli", "connection", "add"]:
            if self.fail == "add":
                return 4, "Error: failed to add: " + c
            a = dict(zip(cmd[3:13:2], cmd[4:13:2]))
            n = a["con-name"]
            self.conns[n] = {"ethernet": "802-3-ethernet", "wifi": "802-11-wireless"}[a["type"]]
            self.settings[n] = {"connection.interface-name": a["ifname"]}
            return self.set(n, cmd[11:])
        if cmd[:3] == ["nmcli", "connection", "modify"]:
            if cmd[3] not in self.conns:
                return 10, "Error: unknown connection '%s'.\n" % cmd[3]
            return self.set(cmd[3], cmd[4:])
        if cmd[:3] == ["nmcli", "connection", "clone"]:
            if cmd[3] not in self.conns:
                return 10, "Error: unknown connection '%s'.\n" % cmd[3]
            self.conns[cmd[4]] = self.conns[cmd[3]]
            self.settings[cmd[4]] = dict(self.settings[cmd[3]])   # its secrets too
            return 0, ""
        if cmd[:3] == ["nmcli", "connection", "delete"]:
            self.conns.pop(cmd[3], None)
            self.settings.pop(cmd[3], None)
            self.active = {d: n for d, n in self.active.items() if n != cmd[3]}
            return 0, ""
        if cmd[:3] == ["nmcli", "connection", "up"]:
            return self.up(cmd[3])
        if cmd[:4] == ["ip", "-o", "link", "show"]:   # the cables as this NetworkManager has them
            out = []
            for l in S.IP_LINK.splitlines():
                dev = l.split(":")[1].strip()
                if dev in ("enp86s0", "enp87s0"):
                    l = l.replace("<NO-CARRIER,BROADCAST,MULTICAST,UP>", "<BROADCAST,MULTICAST,UP,LOWER_UP>") if dev in self.carrier else \
                        l.replace("<BROADCAST,MULTICAST,UP,LOWER_UP>", "<NO-CARRIER,BROADCAST,MULTICAST,UP>")
                out.append(l)
            return 0, "\n".join(out) + "\n"
        if cmd[:4] == ["ip", "-4", "route", "get"]:
            dev = "enp87s0" if cmd[4].startswith("10.44.") else "enp86s0" if cmd[4].startswith("192.168.12.") else "wlp88s0f0"
            return 0, "%s dev %s src 10.42.0.1 uid 1000\n    cache\n" % (cmd[4], dev)
        return self.base(cmd, timeout)

    def ran(self, verb):
        return [c for c in self.calls if c[:3] == ["nmcli", "connection", verb]]

    def state(self):
        """Everything a change may alter: the profiles, their settings, what is active."""
        return {"conns": dict(self.conns), "settings": {k: dict(v) for k, v in self.settings.items()}, "active": dict(self.active)}
