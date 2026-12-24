#!/usr/bin/env python3
"""Tests of the network section of the Machine tab (machine.py: Wi-Fi access point, RDP server) on recorded outputs.
Plain python3, no dependency:   python3 dev/test_machine_net.py"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from meteorlink.machine import machine as M        # noqa: E402
import net_samples as S    # noqa: E402

N = [0, 0]


def eq(got, want, what):
    N[0] += 1
    if got != want:
        N[1] += 1
        print("FAIL %s: got %r, want %r" % (what, got, want))


def view(client=S.YOU, host="10.42.0.1:8080", **over):
    rn = S.runner(**over)
    v = M.net_view(M.net_gather(rn), client, host)
    json.dumps(v)   # everything the API returns must be JSON
    blob = json.dumps(v)
    eq("(empty)" in blob or "(hidden)" in blob or "Password" in blob or "Username" in blob, False, "no credential line in the output %r" % (over,))
    eq(any("--show-credentials" in c or "--show-secrets" in c or "psk" in " ".join(c) for c in rn.calls), False, "no secret asked %r" % (over,))
    return v


def row(v, block, key):
    return next((r for r in v[block]["rows"] if r["key"] == key), None)


# ---- parsers ----
eq(M.nm_split(r"a\:b:c\\d::e"), ["a:b", "c\\d", "", "e"], "nm_split escapes")
d = M.parse_nm_table(S.NM_DEVICE + "garbage\n\n", ["device", "type", "state", "connection"])
eq(len(d), 5, "nm devices")
eq(d[0], {"device": "wlp88s0f0", "type": "wifi", "state": "connected", "connection": "ap-ssh"}, "nm device 0")
eq(d[2]["state"], "connected (externally)", "nm state with spaces")
p = M.parse_nm_props(S.NM_CONN + "Warning: something unexpected\nssid with\\: colon:x\n")
eq(p["802-11-wireless.mode"], "ap", "nm mode")
eq(p["ipv4.addresses"], "10.42.0.1/24", "nm address")
eq(M.parse_nm_props("802-11-wireless.ssid:my\\:net\n802-11-wireless.band:--\n"), {"802-11-wireless.ssid": "my:net", "802-11-wireless.band": None}, "nm escaped ssid, empty value")
i = M.parse_iw_info(S.IW_INFO)
eq((i["iface"], i["mac"], i["ssid"], i["type"], i["channel"], i["freq_mhz"], i["width_mhz"], i["txpower_dbm"]),
   ("wlp88s0f0", "02:00:5e:20:10:3e", "meteor", "AP", 13, 2472, 20, 22.0), "iw info")
i = M.parse_iw_info("Interface wlan0\n\tifindex 3\n\ttype managed\n\tsomething new 12\n")
eq((i["iface"], i["type"], i["channel"], i["ssid"]), ("wlan0", "managed", None, None), "iw info, interface down")
eq(M.parse_iw_info("")["iface"], None, "iw info empty")
i = M.parse_iw_info("Interface wlan0\n\tssid my net 5G\n\ttype AP\n\tchannel 36 (5180 MHz), width: 80 MHz, center1: 5210 MHz\n")
eq((i["ssid"], i["channel"], i["width_mhz"], M.wifi_band(i["freq_mhz"])), ("my net 5G", 36, 80, "5 GHz"), "iw info 5 GHz, ssid with spaces")
eq(M.parse_iw_info("Interface wlan0\n\tchannel 1 (2412 MHz)\n")["width_mhz"], None, "iw channel without width")
eq([x["iface"] for x in M.parse_iw_dev(S.IW_DEV)], ["wlp88s0f0"], "iw dev skips the P2P device")
eq((M.wifi_band(5955), M.wifi_band(None, "a"), M.wifi_band(None, None)), ("6 GHz", "5 GHz", None), "bands")
st = M.parse_stations(S.STATIONS)
eq(len(st), 3, "stations")
eq(st[1], {"mac": "f0:18:98:3b:77:d2", "signal_dbm": -52, "signal_avg_dbm": -53, "tx_mbps": 144.4, "rx_mbps": 130.0, "connected_s": 1234, "inactive_ms": 20}, "station 1")
eq(M.parse_stations(""), [], "empty station dump")
st = M.parse_stations("Station AA:BB:CC:DD:EE:FF (on wlan0)\n\tsignal:  \t-61 [-61, -70] dBm\n\tweird line\n\ttx bitrate:\t6.0 MBit/s\nStation broken\n")
eq((len(st), st[0]["mac"], st[0]["signal_dbm"], st[0]["tx_mbps"], st[0]["connected_s"]), (1, "aa:bb:cc:dd:ee:ff", -61, 6.0, None), "station with chains, missing fields")
ng = M.parse_neigh(S.NEIGH)
eq(ng.get("10.42.0.57"), "f0:18:98:3b:77:d2", "neigh")
eq("10.42.0.99" in ng, False, "neigh FAILED skipped")
eq(M.parse_neigh("10.0.0.5 dev wlan0 lladdr AA:BB:CC:DD:EE:FF REACHABLE\n"), {"10.0.0.5": "aa:bb:cc:dd:ee:ff"}, "neigh with dev")
eq(M.parse_ip_addr(S.IP_ADDR), ("10.42.0.1", 24), "ip addr")
eq(M.parse_ip_addr("Device \"wlan9\" does not exist.\n"), (None, None), "ip addr error")
eq([M.wifi_security(k)[0] for k in ("wpa-psk", "sae", None, "none")], ["WPA2-Personal", "WPA3-Personal", "open (no password)", "WEP (obsolete)"], "security labels")
eq(M.wifi_security("wpa-psk", "wpa")[1], "warn", "first WPA is a warning")
eq(M.wifi_security("something-new"), ("something-new", "info"), "unknown key-mgmt kept")
g = M.parse_grdctl(S.GRDCTL)
eq((g["rdp"]["status"], g["rdp"]["port"], g["rdp"]["view-only"], g["overall"]["unit status"]), ("enabled", "3389", "no", "inactive"), "grdctl")
eq((g["rdp"]["username"], g["rdp"]["password"]), ("empty", "empty"), "grdctl credentials empty")
g = M.parse_grdctl("RDP:\n\tStatus: disabled\n\tUsername: alice\n\tPassword: s3cret-value\nVNC:\n\tStatus: disabled\n\tPassword: (hidden)\nstray line\n")
eq((g["rdp"]["username"], g["rdp"]["password"], g["vnc"]["password"]), ("set", "set", "set"), "grdctl credentials never kept")
eq("s3cret" in json.dumps(g) or "alice" in json.dumps(g), False, "grdctl credential values dropped")
ss = M.parse_ss(S.SS + "State Recv-Q Send-Q Local Address:Port Peer Address:Port\nnonsense\n")
eq([x["port"] for x in ss], [53, 22, 8080, 3389, 22], "ss ports")
eq((ss[3]["addr"], ss[3]["process"], ss[2]["process"], ss[4]["addr"]), ("*", None, "python3", "[::]"), "ss address and process")
eq(M.first_line("\nPassword: x\nreal message\n"), "real message", "first_line skips secrets")
eq((M.norm_ip("::ffff:10.42.0.57"), M.norm_ip("fe80::1%wlan0"), M.norm_ip(None)), ("10.42.0.57", "fe80::1", ""), "norm_ip")

# ---- the machine as it is ----
v = view()
w, r = v["wifi"], v["rdp"]
eq((w["iface"], w["mode"], w["ssid"], w["security"], w["band"], w["channel"], w["freq_mhz"], w["address"], w["prefix"], w["autoconnect"]),
   ("wlp88s0f0", "ap", "meteor", "WPA2-Personal", "2.4 GHz", 13, 2472, "10.42.0.1", 24, True), "wifi nominal")
eq(w["uuid"], "0a1b2c3d-0000-4000-8000-00000000a001", "uuid of the active connection")
eq([s["you"] for s in w["stations"]], [False, True, False], "your device is marked")
eq([s["ip"] for s in w["stations"]], ["10.42.0.23", "10.42.0.57", "10.42.0.142"], "addresses of the devices (IPv4 preferred)")
eq((w["you"]["via_wifi"], w["you"]["mac"]), (True, "f0:18:98:3b:77:d2"), "you are on the Wi-Fi")
eq("neigh" in w, False, "the neighbour table is not sent")
eq([x["level"] for x in w["rows"] if x["level"] in ("warn", "error")], [], "wifi nominal: no warning")
eq(row(v, "wifi", "stations")["value"], "3", "3 devices")
eq((r["installed"], r["enabled"], r["port"], r["view_only"], r["credentials_set"], r["user_unit"], r["system_unit"], r["listening"], r["connect"]),
   (True, True, 3389, False, False, "inactive", "active", True, "10.42.0.1:3389"), "rdp nominal")
eq(r["summary"]["level"], "ok", "rdp nominal: remote login up")
eq(row(v, "rdp", "credentials")["level"], "info", "credentials unset but user level unused: not a warning")
eq(row(v, "rdp", "system")["cmd"], "grdctl --system status", "system status as a command")
eq("set-credentials <username> <password>" in row(v, "rdp", "set")["cmd"], True, "set-credentials with placeholders")
eq(r["version"], "50.0-0ubuntu1", "version")
v = view(client="127.0.0.1")
eq((v["wifi"]["you"]["local"], v["wifi"]["you"]["via_wifi"], any(s["you"] for s in v["wifi"]["stations"])), (True, False, False), "browser on the machine")
v = view(client="10.42.0.200")
eq((v["wifi"]["you"]["via_wifi"], v["wifi"]["you"]["mac"]), (True, None), "in the subnet but not in the neighbour table")
v = view(client="192.168.1.20")
eq(v["wifi"]["you"]["via_wifi"], False, "another network")
v = view(client="::ffff:10.42.0.57")
eq(v["wifi"]["you"]["mac"], "f0:18:98:3b:77:d2", "IPv4-mapped client address")
v = view(client=None, host=None)
eq(v["wifi"]["you"]["address"], None, "no client address")

# ---- degraded ----
v = view(nm_conn=S.NM_CONN.replace("autoconnect:yes", "autoconnect:no"))
a = row(v, "wifi", "autoconnect")
eq((a["level"], a["cmd"]), ("warn", "sudo nmcli connection modify 0a1b2c3d-0000-4000-8000-00000000a001 connection.autoconnect yes"), "autoconnect off")
v = view(stations="")
eq((v["wifi"]["stations"], row(v, "wifi", "stations")["value"]), ([], "0"), "empty station dump")
v = view(nmcli=S.MISSING)
eq((row(v, "wifi", "nmcli")["level"], row(v, "wifi", "nmcli")["cmd"]), ("warn", "sudo apt install network-manager"), "nmcli missing")
eq((v["wifi"]["iface"], v["wifi"]["mode"], v["wifi"]["ssid"], v["wifi"]["channel"], len(v["wifi"]["stations"])), ("wlp88s0f0", "ap", "meteor", 13, 3), "without nmcli, iw still describes the access point")
v = view(nm_device=(8, "Error: NetworkManager is not running.\n"))
eq(row(v, "wifi", "nmcli")["detail"], "Error: NetworkManager is not running.", "NetworkManager stopped")
v = view(iw=S.MISSING)
eq((row(v, "wifi", "iw")["cmd"], v["wifi"]["channel"], v["wifi"]["stations"], v["wifi"]["band"], v["wifi"]["mode"]), (M.install_step("packages"), None, None, "2.4 GHz", "ap"), "iw missing")
v = view(nmcli=S.MISSING, iw=S.MISSING, ip=S.MISSING)
eq((v["wifi"]["iface"], sorted(x["key"] for x in v["wifi"]["rows"])), (None, ["iw", "nmcli"]), "nothing installed: one line per missing tool")
v = view(ip=S.MISSING)
eq((v["wifi"]["address"], row(v, "wifi", "ip")["level"], any(s["you"] for s in v["wifi"]["stations"])), ("10.42.0.1", "warn", False), "ip missing: address of the profile, nobody marked")
v = view(nm_device="lo:loopback:connected (externally):lo\nenp86s0:ethernet:connected:Wired\n", iw_dev="")
eq((v["wifi"]["iface"], row(v, "wifi", "iface")["value"], v["wifi"]["you"]["via_wifi"]), (None, "no Wi-Fi interface", False), "no Wi-Fi device")
eq(v["rdp"]["connect"], "10.42.0.1:3389", "without Wi-Fi address, the host used by the browser")
v = view(nm_device="wlp88s0f0:wifi:disconnected:\n", iw_info="Interface wlp88s0f0\n\tifindex 4\n\taddr 02:00:5e:20:10:3e\n\ttype managed\n", ip_addr="", host="localhost:8080")
eq((v["wifi"]["mode"], row(v, "wifi", "mode")["level"], v["wifi"]["stations"], v["rdp"]["connect"]), ("off", "warn", None, None), "Wi-Fi off")
v = view(nm_device="wlan0:wifi:connected:Home\\: box\n", nm_active="Home\\: box:11111111-2222-3333-4444-555555555555:802-11-wireless:wlan0\n",
         nm_conn="connection.id:Home\\: box\nconnection.autoconnect:yes\n802-11-wireless.mode:infrastructure\n802-11-wireless.ssid:Home\\: box\n"
                 "802-11-wireless.band:\n802-11-wireless.channel:0\nipv4.method:auto\nipv4.addresses:\n",
         nm_sec="802-11-wireless-security.key-mgmt:sae\n", ip_addr="3: wlan0    inet 192.168.1.42/24 brd 192.168.1.255 scope global dynamic wlan0\n",
         iw_info="Interface wlan0\n\taddr 00:11:22:33:44:55\n\tssid Home: box\n\ttype managed\n\tchannel 44 (5220 MHz), width: 80 MHz, center1: 5210 MHz\n",
         client="192.168.1.20")
w = v["wifi"]
eq((w["iface"], w["connection"], w["mode"], w["ssid"], w["security"], w["band"], w["address"], w["stations"], w["you"]["via_wifi"]),
   ("wlan0", "Home: box", "client", "Home: box", "WPA3-Personal", "5 GHz", "192.168.1.42", None, True), "client mode")
eq(row(v, "wifi", "stations"), None, "client mode: no list of devices")
v = view(nm_sec=(10, "Error: invalid field\n"))
eq((v["wifi"]["security"], row(v, "wifi", "security")["value"]), (None, "unknown"), "security not given")
v = view(nm_sec="")
eq(row(v, "wifi", "security")["level"], "warn", "open network")

v = view(grdctl_bin=S.MISSING)
r = v["rdp"]
eq((r["installed"], row(v, "rdp", "installed")["value"], row(v, "rdp", "installed")["cmd"]), (False, "GNOME Remote Desktop is not installed", M.install_step("rdp")), "grdctl not installed")
# the command of a step of the installer: the installer of this copy, ~ for the home, quoted when it must be
import tempfile                                    # noqa: E402
d = tempfile.mkdtemp()
os.makedirs(os.path.join(d, "my link", "install")); open(os.path.join(d, "my link", "install", "install.sh"), "w").close()
os.makedirs(os.path.join(d, "meteorlink", "install")); open(os.path.join(d, "meteorlink", "install", "install.sh"), "w").close()
eq(M.install_step("sleep-off", here=os.path.join(d, "meteorlink"), home=d), "~/meteorlink/install/install.sh --profile campaign --only sleep-off", "installer under the home: ~")
eq(M.install_step("audio-group", "audio-greeter", here=os.path.join(d, "my link"), home="/nowhere"),
   "'%s/my link/install/install.sh' --profile campaign --only audio-group,audio-greeter" % d, "a path with a space is quoted, several steps in one command")
eq(M.check_step("~/meteorlink/install/install.sh --profile campaign --only audio-group,audio-greeter"),
   "~/meteorlink/install/install.sh --check --profile campaign --only audio-group,audio-greeter", "the command that only checks a step")
eq((M.check_step("systemctl status NetworkManager"), M.check_step(None)), (None, None), "no check for a command that is no step of the installer")
eq(M.install_step("rdp", here=os.path.join(d, "none"), home=d), "install/install.sh --profile campaign --only rdp (from the folder of MeteorLink)", "no installer beside the code: as the documentation gives it")
v = view(grdctl=S.GRDCTL.replace("Status: enabled", "Status: disabled"), system_unit=(3, "inactive\n"), system_enabled=(1, "disabled\n"),
         ss=S.SS.replace("LISTEN 0      5                  *:3389             *:*", ""))
r = v["rdp"]
eq((r["enabled"], r["listening"], r["summary"]["level"], row(v, "rdp", "port")["level"]), (False, False, "warn", "info"), "RDP disabled everywhere")
v = view(ss=S.SS.replace("LISTEN 0      5                  *:3389             *:*", ""))
eq((v["rdp"]["listening"], v["rdp"]["summary"]["level"], row(v, "rdp", "port")["level"]), (False, "warn", "warn"), "service active, port not listening")
v = view(user_unit="active\n", system_unit=(3, "inactive\n"), ss=S.SS.replace("*:3389             *:*", "*:3389             *:*    users:((\"gnome-remote-de\",pid=4242,fd=12))"))
eq((v["rdp"]["summary"]["level"], row(v, "rdp", "credentials")["level"], v["rdp"]["listeners"][0]["process"]), ("warn", "warn", "gnome-remote-de"), "session sharing up without credentials")
v = view(user_unit="active\n", system_unit=(3, "inactive\n"), grdctl=S.GRDCTL.replace("Username: (empty)", "Username: (hidden)").replace("Password: (empty)", "Password: (hidden)"))
eq((v["rdp"]["credentials_set"], v["rdp"]["summary"]["level"], row(v, "rdp", "credentials")["cmd"]), (True, "ok", None), "session sharing up with credentials")
v = view(grdctl=(1, "Failed to connect to the session bus\nPassword: leak\n"))
eq((v["rdp"]["installed"], v["rdp"]["status_ok"], row(v, "rdp", "user")["detail"]), (True, False, "Failed to connect to the session bus"), "grdctl fails")
v = view(grdctl="Something entirely new\n\tfoo\nRDP:\n\tStatus: enabled\n\tPort: abc\n\tBrand new key: 1\n")
eq((v["rdp"]["enabled"], v["rdp"]["port"], v["rdp"]["effective_port"], v["rdp"]["credentials_set"]), (True, None, 3389, None), "grdctl unexpected lines")
v = view(ss_bin=S.MISSING)
eq((v["rdp"]["listening"], row(v, "rdp", "port")["value"]), (None, "unknown"), "ss missing")
v = view(grdctl=S.GRDCTL.replace("Port: 3389", "Port: 3390"))
eq((v["rdp"]["connect"], v["rdp"]["listening"]), ("10.42.0.1:3390", False), "another port")
v = view(version=(1, "dpkg-query: no packages found matching gnome-remote-desktop\n"))
eq((v["rdp"]["version"], row(v, "rdp", "installed")["value"]), (None, "installed"), "version unknown")

# ---- every interface: role, address, link, devices, Internet, meteor.local ----
def nview(client=S.YOU, **over):
    rn = S.runner(**over)
    v = M.net_view(M.net_gather(rn), client, "10.42.0.1:8080", M.client_iface(rn, client))
    json.dumps(v)
    eq(any("psk" in " ".join(c) or "--show-secrets" in c for c in rn.calls), False, "no secret asked (interfaces) %r" % (over,))
    return v["net"]


def iface(n, name):
    return next((x for x in n["ifaces"] if x["iface"] == name), None)


eq(M.parse_routes("default via 10.0.0.1 dev a metric 600\ndefault via 192.168.1.1 dev b proto dhcp metric 100\ndefault dev c\n"),
   [{"dev": "c", "via": None, "metric": 0}, {"dev": "b", "via": "192.168.1.1", "metric": 100}, {"dev": "a", "via": "10.0.0.1", "metric": 600}],
   "default routes, the one in use first")
eq(M.parse_avahi_conf("[server]\n# allow-interfaces=x\nallow-interfaces = a, b\ndeny-interfaces=c\n[publish]\nallow-interfaces=z\n"),
   (["a", "b"], ["c"]), "avahi interfaces of [server] only")
eq(M.parse_ip_links(S.IP_LINK)["enp87s0"], {"carrier": False, "up": True, "mac": "02:00:5e:10:00:91"}, "no carrier")
n = nview()
eq([(x["iface"], x["kind"], x["role"]) for x in n["ifaces"]],
   [("enp86s0", "ethernet", "client"), ("enp87s0", "ethernet", "unplugged"), ("wlp88s0f0", "wifi", "ap")], "the interfaces of meteor")
e = iface(n, "enp86s0")
eq((e["address"], e["gateway"], e["link"], e["internet"], e["method"], e["mdns"]), ("192.168.12.96", "192.168.12.1", "1 Gb/s", True, "auto", False), "Ethernet client")
w = iface(n, "wlp88s0f0")
eq((w["address"], w["link"], len(w["devices"]), [d["you"] for d in w["devices"]], w["you"], w["mdns"]),
   ("10.42.0.1", "2.4 GHz, channel 13, 20 MHz", 3, [False, True, False], True, True), "access point, its devices, you")
eq((n["internet"]["iface"], n["internet"]["level"], n["you"]["iface"], n["mdns"]["name"], n["mdns"]["everywhere"], n["mdns"]["ifaces"]),
   ("enp86s0", "ok", "wlp88s0f0", "meteor.local", False, ["wlp88s0f0"]), "Internet through the Ethernet, you on the Wi-Fi, meteor.local on the Wi-Fi only")
# a phone shared by USB, which carries Internet; the second Ethernet serves a laptop (you)
phone = dict(nm_device=S.NM_DEVICE.replace("enp87s0:ethernet:unavailable:", "enp87s0:ethernet:connected:shared-eth") +
             "enx0a1b2c3d4e5f:ethernet:connected:Wired connection 2\n",
             nm_active=S.NM_ACTIVE + "Wired connection 2:aaaa-phone:802-3-ethernet:enx0a1b2c3d4e5f\nshared-eth:bbbb-srv:802-3-ethernet:enp87s0\n",
             **{"nm_iface:aaaa-phone": "connection.id:Wired connection 2\nconnection.type:802-3-ethernet\nconnection.autoconnect-priority:0\nipv4.method:auto\n",
                "nm_iface:bbbb-srv": "connection.id:shared-eth\nconnection.type:802-3-ethernet\nconnection.autoconnect-priority:5\nipv4.method:shared\nipv4.addresses:10.43.0.1/24\n",
                "driver:enx0a1b2c3d4e5f": "/sys/bus/usb/drivers/rndis_host\n", "speed:enp87s0": "1000\n",
                "neigh:enp87s0": "10.43.0.12 lladdr 3a:00:11:22:33:44 REACHABLE\nfe80::1 lladdr 3a:00:11:22:33:44 STALE\n"},
             ip_addrs=S.IP_ADDRS + "3: enp87s0    inet 10.43.0.1/24 brd 10.43.0.255 scope global enp87s0\n"
             "6: enx0a1b2c3d4e5f    inet 192.168.42.17/24 scope global dynamic enx0a1b2c3d4e5f\n",
             ip_link=S.IP_LINK.replace("<NO-CARRIER,BROADCAST,MULTICAST,UP>", "<BROADCAST,MULTICAST,UP,LOWER_UP>"),
             routes="default via 192.168.42.129 dev enx0a1b2c3d4e5f proto dhcp metric 50\ndefault via 192.168.12.1 dev enp86s0 metric 100\n",
             route_get="10.43.0.12 dev enp87s0 src 10.43.0.1 uid 1000\n", avahi_conf="[server]\nuse-ipv6=no\n")
n = nview("10.43.0.12", **phone)
u, s = iface(n, "enx0a1b2c3d4e5f"), iface(n, "enp87s0")
eq((u["kind"], u["label"], u["role"], u["internet"], u["gateway"]), ("usb", "USB (phone)", "client", True, "192.168.42.129"), "phone by USB carries Internet")
eq((s["role"], s["address"], s["priority"], s["devices"], s["you"]), ("server", "10.43.0.1", 5,
   [{"mac": "3a:00:11:22:33:44", "ip": "10.43.0.12", "you": True, "detail": None}], True), "Ethernet that serves, its device (you)")
eq((n["internet"]["iface"], n["internet"]["others"], n["you"]["via"], n["mdns"]["everywhere"], [x["iface"] for x in n["ifaces"]]),
   ("enx0a1b2c3d4e5f", ["enp86s0"], "Ethernet enp87s0", True, ["enp86s0", "enp87s0", "wlp88s0f0", "enx0a1b2c3d4e5f"]), "the phone first; meteor.local everywhere")
n = nview("10.43.0.12", **dict(phone, ip_link=S.IP_LINK, **{"speed:enp87s0": "-1\n"}))
eq((iface(n, "enp87s0")["role"], iface(n, "enp87s0")["link"]), ("server", "no cable"), "a port that serves, without its cable")
n = nview(routes="", connectivity="none\n")
eq((n["internet"]["level"], n["internet"]["iface"]), ("warn", None), "no default route: no Internet")
n = nview(connectivity="limited\n")
eq((n["internet"]["level"], "not Internet" in n["internet"]["text"]), ("warn", True), "limited connectivity")
n = nview(avahi_unit=(3, "inactive\n"))
eq((n["mdns"]["ifaces"], n["mdns"]["running"]), ([], "inactive"), "Avahi stopped: meteor.local nowhere")
n = nview(client="127.0.0.1")
eq((n["you"]["iface"], n["you"]["local"], iface(n, "wlp88s0f0")["you"]), (None, True, False), "the page on the machine itself")
n = nview(nmcli=S.MISSING)
eq((n["tools"]["nmcli"]["missing"], sorted(x["iface"] for x in n["ifaces"])), (True, ["enp86s0", "enp87s0", "wlp88s0f0"]), "without NetworkManager: the interfaces of ip")

# ---- the real runner on a machine that has none of the tools must not raise ----
out = M.net_status("127.0.0.1", "localhost:8080")
eq("error" in out, False, "net_status on this machine: %r" % (out.get("error"),))
t0 = M.NET_CACHE["t"]
M.net_status()
eq(M.NET_CACHE["t"], t0, "second call within the TTL uses the cache")

print("%d checks, %d failed" % (N[0], N[1]))
sys.exit(1 if N[1] else 0)
