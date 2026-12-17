"""Recorded outputs of the tools read by the network section of the Machine tab (machine.py: Wi-Fi access point, RDP
server), and a fake runner that replays them. Used by the demo server and by test_machine_net.py, so that both go
through the real parsers. Outputs taken on Ubuntu 26.04 (NetworkManager, iw, GNOME Remote Desktop); the home folder,
the fingerprint and the addresses of the devices are made up."""

NM_DEVICE = """wlp88s0f0:wifi:connected:ap-ssh
lo:loopback:connected (externally):lo
p2p-dev-wlp88s0f0:wifi-p2p:disconnected:
enp86s0:ethernet:unavailable:
enp87s0:ethernet:unavailable:
"""
NM_ACTIVE = """ap-ssh:01996a2f-5650-47af-8f2e-6d0909737650:802-11-wireless:wlp88s0f0
lo:51ed5454-a9ab-413a-95da-15d1b5682065:loopback:lo
"""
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
\taddr 6c:f6:da:66:10:3e
\tssid meteor
\ttype AP
\twiphy 0
\tchannel 13 (2472 MHz), width: 20 MHz, center1: 2472 MHz
\ttxpower 22.00 dBm
"""
IW_DEV = "phy#0\n\tUnnamed/non-netdev interface\n\t\twdev 0x2\n\t\taddr 6c:f6:da:66:10:3f\n\t\ttype P2P-device\n" + \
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


def runner(**over):
    """A stand-in for machine.net_run: answers the commands of net_gather() with the recorded outputs. An override
    replaces one answer: its value is a text (exit status 0), a pair (status, text) or MISSING. Keys: nm_device,
    nm_active, nm_conn, nm_sec, iw_info, iw_dev, stations, neigh, ip_addr, grdctl, version, user_unit, headless_unit,
    system_unit, system_enabled, ss; and nmcli, iw, ip, grdctl_bin, ss_bin = MISSING to remove a whole tool."""
    base = {"nm_device": NM_DEVICE, "nm_active": NM_ACTIVE, "nm_conn": NM_CONN, "nm_sec": NM_SEC, "iw_info": IW_INFO, "iw_dev": IW_DEV,
            "stations": STATIONS, "neigh": NEIGH, "ip_addr": IP_ADDR, "grdctl": GRDCTL, "version": "50.0-0ubuntu1",
            "user_unit": (3, "inactive\n"), "headless_unit": (3, "inactive\n"), "system_unit": "active\n", "system_enabled": "enabled\n", "ss": SS}
    base.update(over)
    calls = []

    def key_of(cmd):
        c = " ".join(cmd)
        if cmd[0] == "nmcli":
            return "nm_sec" if "802-11-wireless-security" in c else "nm_conn" if "connection.id" in c else "nm_active" if "--active" in c else "nm_device"
        if cmd[0] == "iw":
            return "stations" if "station" in cmd else "iw_info" if "info" in cmd else "iw_dev"
        if cmd[0] == "ip":
            return "neigh" if "neigh" in cmd else "ip_addr"
        if cmd[0] == "systemctl":
            return "headless_unit" if "headless" in c else ("user_unit" if "--user" in cmd else "system_enabled" if "is-enabled" in cmd else "system_unit")
        return {"grdctl": "grdctl", "dpkg-query": "version", "ss": "ss"}.get(cmd[0])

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
