"""Recorded outputs of the tools read by the network section of the Machine tab (machine.py: the interfaces, the Wi-Fi
access point, the RDP server), and a fake runner that replays them. Used by the demo server and by test_machine_net.py, so that both go
through the real parsers. Outputs taken on Ubuntu 26.04 (NetworkManager, iw, GNOME Remote Desktop); the home folder,
the fingerprint and the addresses of the devices are made up."""

NM_DEVICE = """wlp88s0f0:wifi:connected:ap-ssh
enp86s0:ethernet:connected:netplan-enp86s0
lo:loopback:connected (externally):lo
p2p-dev-wlp88s0f0:wifi-p2p:disconnected:
enp87s0:ethernet:unavailable:
"""
NM_ACTIVE = """ap-ssh:0a1b2c3d-0000-4000-8000-00000000a001:802-11-wireless:wlp88s0f0
netplan-enp86s0:0a1b2c3d-0000-4000-8000-00000000a002:802-3-ethernet:enp86s0
lo:51ed5454-a9ab-413a-95da-15d1b5682065:loopback:lo
"""
# connection show of each active connection, as ifaces_gather asks it (named fields only)
NM_IFACE = {"0a1b2c3d-0000-4000-8000-00000000a001": """connection.id:ap-ssh
connection.type:802-11-wireless
connection.autoconnect:yes
connection.autoconnect-priority:0
ipv4.method:shared
ipv4.addresses:10.42.0.1/24
ipv4.gateway:
""", "0a1b2c3d-0000-4000-8000-00000000a002": """connection.id:netplan-enp86s0
connection.type:802-3-ethernet
connection.autoconnect:yes
connection.autoconnect-priority:0
ipv4.method:auto
ipv4.addresses:
ipv4.gateway:
"""}
IP_ADDRS = """1: lo    inet 127.0.0.1/8 scope host lo\\       valid_lft forever preferred_lft forever
2: enp86s0    inet 192.168.12.96/24 brd 192.168.12.255 scope global dynamic noprefixroute enp86s0\\       valid_lft 256258sec preferred_lft 256258sec
4: wlp88s0f0    inet 10.42.0.1/24 brd 10.42.0.255 scope global noprefixroute wlp88s0f0\\       valid_lft forever preferred_lft forever
"""
IP_LINK = """1: lo: <LOOPBACK,UP,LOWER_UP> mtu 65536 qdisc noqueue state UNKNOWN mode DEFAULT group default qlen 1000\\    link/loopback 00:00:00:00:00:00 brd 00:00:00:00:00:00
2: enp86s0: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500 qdisc fq_codel state UP mode DEFAULT group default qlen 1000\\    link/ether 02:00:5e:10:00:90 brd ff:ff:ff:ff:ff:ff\\    altname enx5847ca75fa90
3: enp87s0: <NO-CARRIER,BROADCAST,MULTICAST,UP> mtu 1500 qdisc fq_codel state DOWN mode DEFAULT group default qlen 1000\\    link/ether 02:00:5e:10:00:91 brd ff:ff:ff:ff:ff:ff\\    altname enx5847ca75fa91
4: wlp88s0f0: <BROADCAST,MULTICAST,UP,LOWER_UP> mtu 1500 qdisc noqueue state UP mode DORMANT group default qlen 1000\\    link/ether 02:00:5e:20:10:3e brd ff:ff:ff:ff:ff:ff\\    altname wlx6cf6da66103e
"""
ROUTES = "default via 192.168.12.1 dev enp86s0 proto dhcp src 192.168.12.96 metric 100 \n"
ROUTE_GET = "10.42.0.57 dev wlp88s0f0 src 10.42.0.1 uid 1000 \n    cache \n"
AVAHI_CONF = """[server]
allow-interfaces=wlp88s0f0
use-ipv6=no
use-ipv4=yes
[wide-area]
[publish]
publish-aaaa-on-ipv4=no
"""
NET_FILES = {"speed:enp86s0": "1000\n", "speed:enp87s0": "-1\n", "speed:wlp88s0f0": (1, "cat: /sys/class/net/wlp88s0f0/speed: Invalid argument\n"),
             "driver:enp86s0": "/sys/bus/pci/drivers/r8169\n", "driver:enp87s0": "/sys/bus/pci/drivers/r8169\n",
             "driver:wlp88s0f0": "/sys/bus/pci/drivers/iwlwifi\n"}
NM_CONN = """connection.id:ap-ssh
connection.autoconnect:yes
802-11-wireless.mode:ap
802-11-wireless.ssid:meteor
802-11-wireless.band:bg
802-11-wireless.channel:0
ipv4.method:shared
ipv4.addresses:10.42.0.1/24
"""
NM_SEC = """802-11-wireless-security.key-mgmt:wpa-psk
802-11-wireless-security.proto:
"""
IW_INFO = """Interface wlp88s0f0
\tifindex 4
\twdev 0x1
\taddr 02:00:5e:20:10:3e
\tssid meteor
\ttype AP
\twiphy 0
\tchannel 13 (2472 MHz), width: 20 MHz, center1: 2472 MHz
\ttxpower 22.00 dBm
"""
IW_DEV = "phy#0\n\tUnnamed/non-netdev interface\n\t\twdev 0x2\n\t\taddr 02:00:5e:20:10:3f\n\t\ttype P2P-device\n" + \
    "".join("\t" + l + "\n" for l in IW_INFO.splitlines())


def station(mac, signal, tx, secs, inactive=20):
    return ("Station %s (on wlp88s0f0)\n\tinactive time:\t%d ms\n\trx bytes:\t183422\n\trx packets:\t1520\n\ttx bytes:\t901223\n"
            "\ttx packets:\t1411\n\ttx retries:\t12\n\ttx failed:\t0\n\trx drop misc:\t3\n\tsignal:  \t%d dBm\n\tsignal avg:\t%d dBm\n"
            "\ttx bitrate:\t%s MBit/s MCS 15 short GI\n\trx bitrate:\t130.0 MBit/s MCS 15\n\tauthorized:\tyes\n\tauthenticated:\tyes\n"
            "\tassociated:\tyes\n\tWMM/WME:\tyes\n\tconnected time:\t%d seconds\n" % (mac, inactive, signal, signal - 1, tx, secs))


STATIONS = station("a4:83:e7:12:9c:05", -48, "144.4", 5234) + station("f0:18:98:3b:77:d2", -52, "144.4", 1234) + \
    station("3c:22:fb:a0:41:6e", -67, "72.2", 311, 4120)
YOU = "10.42.0.57"   # the address the demo gives to the browser: the second device of STATIONS
NEIGH = """10.42.0.23 lladdr a4:83:e7:12:9c:05 STALE
10.42.0.57 lladdr f0:18:98:3b:77:d2 REACHABLE
10.42.0.99 FAILED
fe80::1c2b:3aff:fe4d:5e6f lladdr 3c:22:fb:a0:41:6e STALE
10.42.0.142 lladdr 3c:22:fb:a0:41:6e DELAY
"""
IP_ADDR = "4: wlp88s0f0    inet 10.42.0.1/24 brd 10.42.0.255 scope global noprefixroute wlp88s0f0\\       valid_lft forever preferred_lft forever\n"
GRDCTL = """Overall:
\tUnit status: inactive
RDP:
\tStatus: enabled
\tPort: 3389
\tAuthentication methods: credentials
\tTLS certificate: /home/user/.local/share/gnome-remote-desktop/certificates/rdp-tls.crt
\tTLS fingerprint: c0:78:eb:1d:52:9a:44:07:be:31:6f:88:d3:2c:a5:90:17:e4:6b:f2:03:8d:59:ce:71:ab:24:f6:0e:95:c8:36
\tTLS key: /home/user/.local/share/gnome-remote-desktop/certificates/rdp-tls.key
\tKerberos keytab: 
\tView-only: no
\tNegotiate port: yes
\tUsername: (empty)
\tPassword: (empty)
"""
SS = """LISTEN 0      4096   127.0.0.53%lo:53         0.0.0.0:*          
LISTEN 0      128          0.0.0.0:22         0.0.0.0:*          
LISTEN 0      5          127.0.0.1:8080       0.0.0.0:*    users:(("python3",pid=1722,fd=4))
LISTEN 0      5                  *:3389             *:*          
LISTEN 0      128             [::]:22            [::]:*          
"""
MISSING = object()   # value of an override: the tool is not installed


# iw phy phy0 channels (a Raspberry Pi 5, country FR): 36 to 48 free, 52 with radar detection, 149 not allowed, 153 free
IW_CHANNELS = """Band 1:
\t* 2412 MHz [1] 
\t  Maximum TX power: 20.0 dBm
\t  Channel widths: 20MHz HT40+
Band 2:
""" + "".join("\t* %d MHz [%d] \n\t  Maximum TX power: 20.0 dBm\n\t  Channel widths: 20MHz HT40- HT40+ VHT80\n" % (5000 + 5 * c, c) for c in (36, 40, 44, 48)) + """\t* 5260 MHz [52] 
\t  Maximum TX power: 20.0 dBm
\t  Radar detection
\t  Channel widths: 20MHz HT40- HT40+ VHT80
\t* 5745 MHz [149] (disabled)
\t* 5765 MHz [153] 
\t  Maximum TX power: 14.0 dBm
\t  Channel widths: 20MHz HT40- HT40+ VHT80
\t* 5500 MHz [100] 
\t  Maximum TX power: 20.0 dBm
\t  Channel widths: 20MHz HT40- HT40+ VHT80
"""
IW_REG = "global\ncountry FR: DFS-ETSI\n\t(2400 - 2483 @ 40), (N/A, 20), (N/A)\n\nphy#0\ncountry 99: DFS-UNSET\n\t(2402 - 2482 @ 40), (6, 20), (N/A)\n"


def runner(**over):
    """A stand-in for machine.net_run: answers the commands of net_gather() with the recorded outputs. An override
    replaces one answer: its value is a text (exit status 0), a pair (status, text) or MISSING. Keys: nm_device,
    nm_active, nm_conn, nm_sec, iw_info, iw_dev, stations, neigh, ip_addr, grdctl, version, user_unit, headless_unit,
    system_unit, system_enabled, ss; of the interfaces: nm_iface:<uuid>, ip_addrs, ip_link, routes, route_get,
    connectivity, speed:<iface>, driver:<iface>, neigh:<iface> (an Ethernet that serves), hostname, avahi_unit,
    avahi_conf; and nmcli, iw, ip, grdctl_bin, ss_bin = MISSING to remove a whole tool."""
    base = {"nm_device": NM_DEVICE, "nm_active": NM_ACTIVE, "nm_conn": NM_CONN, "nm_sec": NM_SEC, "iw_info": IW_INFO, "iw_dev": IW_DEV,
            "stations": STATIONS, "neigh": NEIGH, "ip_addr": IP_ADDR, "grdctl": GRDCTL, "version": "50.0-0ubuntu1",
            "user_unit": (3, "inactive\n"), "headless_unit": (3, "inactive\n"), "system_unit": "active\n", "system_enabled": "enabled\n", "ss": SS,
            "ip_addrs": IP_ADDRS, "ip_link": IP_LINK, "routes": ROUTES, "route_get": ROUTE_GET, "connectivity": "full\n",
            "hostname": "meteor\n", "avahi_unit": "active\n", "avahi_conf": AVAHI_CONF, "iw_channels": IW_CHANNELS, "iw_reg": IW_REG}
    base.update({"nm_iface:" + u: v for u, v in NM_IFACE.items()})
    base.update(NET_FILES)
    base.update(over)
    calls = []

    def key_of(cmd):
        c = " ".join(cmd)
        if cmd[0] == "nmcli":
            return "connectivity" if "networking" in cmd else "nm_iface:" + cmd[-1] if "connection.type" in c else \
                "nm_sec" if "802-11-wireless-security" in c else "nm_conn" if "connection.id" in c else "nm_active" if "--active" in c else "nm_device"
        if cmd[0] == "iw":
            return "stations" if "station" in cmd else "iw_info" if "info" in cmd else "iw_reg" if "reg" in cmd else \
                "iw_channels" if "channels" in cmd else "iw_dev"
        if cmd[0] == "ip":
            if "neigh" in cmd:
                dev = cmd[cmd.index("dev") + 1]
                return "neigh:" + dev if "neigh:" + dev in base else "neigh"
            if "route" in cmd:
                return "route_get" if "get" in cmd else "routes"
            return "ip_link" if "link" in cmd else "ip_addr" if "dev" in cmd else "ip_addrs"
        if cmd[0] == "systemctl":
            return "avahi_unit" if "avahi" in c else "headless_unit" if "headless" in c else \
                ("user_unit" if "--user" in cmd else "system_enabled" if "is-enabled" in cmd else "system_unit")
        if cmd[0] in ("cat", "readlink"):
            m = cmd[-1].split("/")
            return "avahi_conf" if "avahi" in cmd[-1] else ("speed:" if m[-1] == "speed" else "driver:") + m[4]
        return {"grdctl": "grdctl", "dpkg-query": "version", "ss": "ss", "hostname": "hostname"}.get(cmd[0])

    def rn(cmd, timeout=4):
        calls.append(list(cmd))
        tool = {"grdctl": "grdctl_bin", "ss": "ss_bin"}.get(cmd[0], cmd[0])
        k = key_of(cmd)
        v = MISSING if base.get(tool) is MISSING else base.get(k, MISSING)
        if v is MISSING:
            return 127, "%s: not found" % cmd[0]
        return v if isinstance(v, tuple) else (0, v)
    rn.calls = calls
    return rn
