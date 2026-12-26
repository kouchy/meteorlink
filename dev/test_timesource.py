#!/usr/bin/env python3
"""Tests of the time source: the root helper on a copy of /etc/chrony, and what the server reads.
python3 dev/test_timesource.py"""
import importlib
import os
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from meteorlink.machine import timesource  # noqa: E402

HELPER = os.path.join(ROOT, "system", "meteorlink-timesource")
CHECKS = [0, 0]
GPS = "refclock SHM 0 refid GPS precision 1e-1 offset -0.25 delay 0.2\nmakestep 1 -1\n"
UBUNTU = ("# comment kept\npool 1.ntp.ubuntu.com iburst maxsources 1 nts noselect\n"
          "pool ntp-bootstrap.ubuntu.com iburst maxsources 1 nts certset 1 noselect\n")


def check(what, ok, detail=""):
    CHECKS[0] += 1
    CHECKS[1] += not ok
    print("  %s  %s%s" % ("ok  " if ok else "FAIL", what, (" -- " + str(detail)[:300]) if not ok and detail else ""))


def tree(tmp, gps=GPS, ubuntu=UBUNTU):
    for rel, text in (("etc/chrony/conf.d/gps.conf", gps), ("etc/chrony/sources.d/ubuntu-ntp-pools.sources", ubuntu)):
        os.makedirs(os.path.dirname(os.path.join(tmp, rel)), exist_ok=True)
        if text is not None:
            with open(os.path.join(tmp, rel), "w") as f:
                f.write(text)
    return os.path.join(tmp, "etc", "chrony")


def load_helper():
    """The root program as a module (it has no .py suffix): its main() is called with a folder standing for /."""
    import importlib.machinery
    import importlib.util
    loader = importlib.machinery.SourceFileLoader("meteorlink_timesource", HELPER)
    spec = importlib.util.spec_from_loader("meteorlink_timesource", loader)
    mod = importlib.util.module_from_spec(spec)
    loader.exec_module(mod)
    return mod


H = load_helper()


def helper(tmp, *args):
    try:
        return 0, H.main(list(args), root=tmp)
    except H.Refused as e:
        return 1, {"ok": False, "error": str(e)}


def read(tmp, rel):
    with open(os.path.join(tmp, "etc/chrony", rel)) as f:
        return f.read()


def test_helper():
    print("the root helper, on a copy of /etc/chrony")
    with tempfile.TemporaryDirectory() as tmp:
        etc = tree(tmp)
        check("as installed: the GPS is the source", timesource.config(etc)["mode"] == "gps" and timesource.config(etc)["ubuntu"])
        rc, res = helper(tmp, "set", "gps", "ubuntu")
        check("asking for what is already there changes nothing", rc == 0 and res["changed"] == [], res)
        rc, res = helper(tmp, "set", "internet", "ubuntu")
        c = timesource.config(etc)
        check("internet, servers of Ubuntu", rc == 0 and c["mode"] == "internet" and c["ubuntu"] and len(res["changed"]) == 2, (res, c))
        check("the GPS stays watched (noselect), its offset is kept", read(tmp, "conf.d/gps.conf") == GPS.replace("delay 0.2", "delay 0.2 noselect"))
        check("the other lines and options of the Ubuntu file are kept",
              read(tmp, "sources.d/ubuntu-ntp-pools.sources") == UBUNTU.replace(" noselect", ""))
        check("the files as they were are kept once (.meteorlink-orig)", read(tmp, "conf.d/gps.conf.meteorlink-orig") == GPS
              and read(tmp, "sources.d/ubuntu-ntp-pools.sources.meteorlink-orig") == UBUNTU)
        old = os.umask(0)
        rc, res = helper(tmp, "set", "internet", "ntp.example.org,192.168.1.10,2001:db8::1")
        os.umask(old)
        modes = {f: oct(os.stat(os.path.join(d, f)).st_mode & 0o777) for d, _, fs in os.walk(etc) for f in fs if "meteorlink" in f}
        check("files written with mode 644 whatever the umask of the caller", set(modes.values()) == {"0o644"}, modes)
        c = timesource.config(etc)
        check("internet, own servers: they take the place of Ubuntu's", rc == 0 and c["mode"] == "internet" and not c["ubuntu"]
              and c["servers"] == ["ntp.example.org", "192.168.1.10", "2001:db8::1"], (res, c))
        check("the servers of Ubuntu are then only watched", "noselect" in read(tmp, "sources.d/ubuntu-ntp-pools.sources").splitlines()[1])
        rc, res = helper(tmp, "set", "gps", "ntp.example.org")
        c = timesource.config(etc)
        check("back to the GPS: own servers kept, watched", rc == 0 and c["mode"] == "gps" and c["servers"] == ["ntp.example.org"]
              and read(tmp, "sources.d/meteorlink.sources").rstrip().endswith("noselect"), (res, c))
        rc, res = helper(tmp, "set", "gps", "ubuntu")
        check("reset to the servers of Ubuntu: our file is removed, the two others are as at the start",
              rc == 0 and not os.path.exists(os.path.join(etc, "sources.d/meteorlink.sources"))
              and read(tmp, "conf.d/gps.conf") == GPS and read(tmp, "sources.d/ubuntu-ntp-pools.sources") == UBUNTU, res)
        victim = os.path.join(tmp, "victim")
        open(victim, "w").write("untouched\n")
        os.symlink(victim, os.path.join(etc, "conf.d", "gps.conf.meteorlink-tmp"))
        rc, res = helper(tmp, "set", "internet", "ubuntu")
        check("a link left in place of the temporary file is not followed", rc == 0 and open(victim).read() == "untouched\n"
              and not os.path.islink(os.path.join(etc, "conf.d", "gps.conf")), res)
        helper(tmp, "set", "gps", "ubuntu")
        check("no temporary file left", not [f for _, _, fs in os.walk(tmp) for f in fs if f.endswith("-tmp")])
        before = {r: read(tmp, r) for r in ("conf.d/gps.conf", "sources.d/ubuntu-ntp-pools.sources")}
        for bad in ("", "a b", "a;rm -rf /", "-x", "a,,b", "a,a", "srv noselect", "a\nserver evil", "x" * 300, ",".join("s%d" % i for i in range(9)),
                    "$(id)", "a/b", "ntp.example.org.", "::::::::::::::::::::::::::::::::::::::::::", "::", "999.999.999.999", "noselect", "prefer",
                    "fe80::1%x\nserver 9.9.9.9 prefer trust iburst\npeer 1.1.1.1", "fe80::1%eth0", "ff02::1", "224.0.0.1"):
            rc, res = helper(tmp, "set", "internet", bad)
            check("refused: %r" % bad[:24], rc == 1 and not res.get("ok"), res)
        for args in (["set", "auto", "ubuntu"], ["set", "gps"], ["reset"], ["set", "gps", "ubuntu", "more"], []):
            rc, res = helper(tmp, *args)
            check("refused: %s" % (" ".join(args) or "(nothing)"), rc == 1, res)
        check("a refusal writes nothing", before == {r: read(tmp, r) for r in before} and not os.path.exists(os.path.join(etc, "sources.d/meteorlink.sources")))
        with open(os.path.join(etc, "sources.d/meteorlink.sources"), "w") as f:
            f.write("server somebody.else iburst\n")
        rc, res = helper(tmp, "set", "internet", "ntp.example.org")
        check("a meteorlink.sources written by someone else is left alone", rc == 1 and "left alone" in res.get("error", ""), res)
    with tempfile.TemporaryDirectory() as tmp:
        etc = tree(tmp, gps="makestep 1 -1\n")
        rc, res = helper(tmp, "set", "gps", "ubuntu")
        check("no GPS set up: the GPS cannot be chosen", rc == 1 and "chrony-gps" in res.get("error", ""), res)
        rc, res = helper(tmp, "set", "internet", "ubuntu")
        check("... but internet can", rc == 0 and timesource.config(etc)["mode"] == "internet", res)
    with tempfile.TemporaryDirectory() as tmp:
        tree(tmp, ubuntu=None)
        rc, res = helper(tmp, "set", "internet", "ubuntu")
        check("no server of Ubuntu on this system: an address is asked for", rc == 1 and "address" in res.get("error", ""), res)
    if os.geteuid():
        for args in (["set", "gps", "ubuntu"], ["--root", "/tmp/x", "set", "gps", "ubuntu"], ["check"]):
            r = subprocess.run([sys.executable, "-I", HELPER] + args, capture_output=True, text=True)
            check("from the command line, not root: refused, whatever the arguments (%s)" % " ".join(args),
                  r.returncode == 1 and "must run as root" in r.stdout, r.stdout + r.stderr)
    src = open(HELPER).read()
    check("no option of the command line changes where it writes", "--root" not in src.split("def main")[1])
    check("umask 022, files created with O_EXCL and O_NOFOLLOW", "os.umask(0o022)" in src and "O_EXCL | os.O_NOFOLLOW" in src)


def test_dhcp():
    print("servers given by a network (DHCP): only watched")
    with tempfile.TemporaryDirectory() as tmp:
        etc = tree(tmp)
        run = os.path.join(tmp, "run", "chrony-dhcp")
        os.makedirs(run)
        with open(os.path.join(run, "usb0.sources"), "w") as f:   # as the script of the chrony package writes it
            f.write("server 172.20.10.1 iburst\n")
        victim = os.path.join(tmp, "victim.sources")
        with open(victim, "w") as f:
            f.write("server 9.9.9.9 iburst\n")
        os.symlink(victim, os.path.join(run, "evil.sources"))
        c = timesource.config(etc, dhcp_dir=run)
        check("the page sees it, and that it could be followed", c["dhcp"] == [{"name": "172.20.10.1", "selectable": True}]
              and c["dhcp_selectable"] and c["mode"] == "gps", c)
        rc, res = helper(tmp, "set", "gps", "ubuntu")
        c = timesource.config(etc, dhcp_dir=run)
        check("choosing again puts it in noselect (GPS)", rc == 0 and not c["dhcp_selectable"] and "run/chrony-dhcp/usb0.sources" in res["changed"], (res, c))
        check("no copy kept of a file of /run", not os.path.exists(os.path.join(run, "usb0.sources.meteorlink-orig")))
        check("a link in that folder is not followed", open(victim).read() == "server 9.9.9.9 iburst\n")
        rc, res = helper(tmp, "set", "internet", "ubuntu")
        c = timesource.config(etc, dhcp_dir=run)
        check("Internet chosen: still only watched (the network does not choose)", rc == 0 and c["mode"] == "internet" and not c["dhcp_selectable"], c)
        rc, res = helper(tmp, "set", "internet", "ubuntu")
        check("nothing to change: nothing changed", rc == 0 and res["changed"] == [], res)
        with open(os.path.join(run, "eth1.sources"), "w") as f:
            f.write("# a comment\nServer 10.0.0.1 iburst\npeer 10.0.0.2\n")
        rc, res = helper(tmp, "set", "internet", "ubuntu")
        check("Server (capital) and peer lines too, comments kept", open(os.path.join(run, "eth1.sources")).read()
              == "# a comment\nServer 10.0.0.1 iburst noselect\npeer 10.0.0.2 noselect\n")
        files = H.plan(tmp, "gps", None)
        os.unlink(os.path.join(run, "eth1.sources"))   # the network went down between plan() and apply()
        H.apply(files, restart=False)
        check("a file of /run gone meanwhile is not written back", not os.path.exists(os.path.join(run, "eth1.sources")))
    script = os.path.join(os.path.dirname(HELPER), "20-chrony-dhcp")
    with tempfile.TemporaryDirectory() as tmp:
        bin_ = os.path.join(tmp, "bin")
        os.makedirs(bin_)
        txt = open(script).read().replace("server_dir=/run/chrony-dhcp", "server_dir=" + os.path.join(tmp, "dhcp")) \
                                 .replace("chronyc=/usr/bin/chronyc", "chronyc=/usr/bin/true")
        fake = os.path.join(tmp, "20-chrony-dhcp")
        open(fake, "w").write(txt)
        env = dict(os.environ, DHCP4_NTP_SERVERS="172.20.10.1 bad;name", DHCP6_DHCP6_NTP_SERVERS="")
        subprocess.run(["sh", fake, "usb0", "up"], env=env, check=True)
        out = open(os.path.join(tmp, "dhcp", "usb0.sources")).read()
        check("the dispatcher script writes the DHCP servers noselect (and still skips bad names)",
              out == "server 172.20.10.1 iburst noselect\n", out)
        subprocess.run(["sh", fake, "usb0", "down"], env=env, check=True)
        check("... and removes them when the network goes", not os.path.exists(os.path.join(tmp, "dhcp", "usb0.sources")))
    pkg = "/usr/lib/NetworkManager/dispatcher.d/20-chrony-dhcp"
    if os.path.exists(pkg):   # on the machine: ours is the script of the package with one word changed
        a = open(pkg).read().split("\n")
        b = [l for l in open(script).read().split("\n") if not l.startswith("# ") and l != "#"]
        a = [l for l in a if not l.startswith("# ") and l != "#"]
        check("same as the script of the chrony package but for 'noselect'",
              [l.replace('server_options=iburst', 'server_options="iburst noselect"') for l in a] == b)


def test_night():
    print("a night is seen by its command line")
    with tempfile.TemporaryDirectory() as proc:
        def p(pid, *argv):
            os.makedirs(os.path.join(proc, pid))
            with open(os.path.join(proc, pid, "cmdline"), "wb") as f:
                f.write(b"\0".join(a.encode() for a in argv) + b"\0")
        p("1", "/sbin/init")
        p("20", "/home/u/workspace/basleracq/basler_meteor_night", "--configure-only", "x.pfs")
        os.makedirs(os.path.join(proc, "self"))
        check("no night: a camera configured only is not a night", not H.night_running(proc))
        p("25", "./basler_meteor_night", "--pfs", "x.pfs", "/dev/shm/meteor_preview/frames")
        check("the camera preview is not a night", not H.night_running(proc))
        check("the page and the root program agree (preview, configuration)", timesource.night_running(proc) is False)
        p("30", "./basler_meteor_night", "--out", "/run/media/u/SSD/n")
        check("the acquisition program (its kernel name is cut to basler_meteor_n) is seen", H.night_running(proc))
        check("... by the page too", timesource.night_running(proc))
    with tempfile.TemporaryDirectory() as proc:
        os.makedirs(os.path.join(proc, "40"))
        with open(os.path.join(proc, "40", "cmdline"), "wb") as f:
            f.write(b"/bin/bash\0/home/u/workspace/basleracq/run_night.sh\0")
        check("the script of a night is seen", H.night_running(proc))
        os.makedirs(os.path.join(proc, "41"))
        with open(os.path.join(proc, "41", "cmdline"), "wb") as f:
            f.write(b"/usr/bin/python3\0/home/u/workspace/meteorlink/nightrun.py\0run\0--state-dir\0/home/u/.local/state/meteorlink\0")
        os.remove(os.path.join(proc, "40", "cmdline"))
        check("the night runner is seen, by the root program and by the page", H.night_running(proc) and timesource.night_running(proc))


def test_reader():
    print("what the server reads")
    text = ("#,?,GPS,0,4,0,-,0.000000000,0.000000000,0.000000000\n"
            "^,*,185.125.190.122,2,8,377,11,-0.001200000,-0.001917000,0.005368000\n"
            "^,+,91.189.91.112,2,7,377,7,-0.001300000,-0.001919000,0.060000000\n"
            "^,?,10.0.0.1,0,6,0,-,0.0,0.0,0.0\nnot a line\n")
    s = timesource.sources(text)
    check("four sources read, the junk line ignored", [x["name"] for x in s] == ["GPS", "185.125.190.122", "91.189.91.112", "10.0.0.1"])
    check("the GPS that answers nothing is not reachable and has no offset", s[0]["kind"] == "gps" and not s[0]["reachable"] and s[0]["offset_s"] is None)
    check("a server: offset and error in seconds, state in words", abs(s[1]["offset_s"] + 0.001917) < 1e-9 and abs(s[1]["error_s"] - 0.005368) < 1e-9
          and s[1]["state_text"] == "followed" and s[1]["reach"] == 255)
    check("both selectable = 'both', none = 'none'", True)
    with tempfile.TemporaryDirectory() as tmp:
        etc = tree(tmp, ubuntu=UBUNTU.replace(" noselect", ""))
        check("GPS and servers both selectable: mode 'both' (chrony would choose)", timesource.config(etc)["mode"] == "both")
        etc = tree(tmp, gps=GPS.replace("delay 0.2", "delay 0.2 noselect"), ubuntu=UBUNTU)
        check("nothing selectable: mode 'none'", timesource.config(etc)["mode"] == "none")
    with tempfile.TemporaryDirectory() as tmp:
        etc, rtc, none = tree(tmp), os.path.join(tmp, "rtc"), os.path.join(tmp, "no_rtc")
        os.makedirs(os.path.join(rtc, "rtc0"))
        os.makedirs(none)
        kept = lambda d=rtc: timesource.config(etc, rtc_dir=d)["rtc_kept"]   # noqa: E731
        check("no chrony.conf to read: whether chrony sets the hardware clock is not known", kept() is None)
        with open(os.path.join(etc, "chrony.conf"), "w") as f:
            f.write("driftfile /var/lib/chrony/chrony.drift\n#rtcsync\nmakestep 1 3\n")
        check("chrony.conf without rtcsync (a comment does not count): the hardware clock is not set", kept() is False)
        check("... nothing to say on a machine without such a clock", kept(none) is None and kept(os.path.join(tmp, "absent")) is None)
        with open(os.path.join(etc, "conf.d", "rtc.conf"), "w") as f:
            f.write("  RTCSync\n")
        check("rtcsync in a file of conf.d that chrony.conf does not name: chrony does not read it", kept() is False)
        with open(os.path.join(etc, "chrony.conf"), "a") as f:
            f.write("confdir /etc/chrony/conf.d\n")
        check("rtcsync in a file of conf.d, named by confdir: set", kept() is True)
        with open(os.path.join(etc, "conf.d", "rtc.conf"), "w") as f:
            f.write("confdir /srv/chrony\n")
        check("a confdir in a file of conf.d: more files than the ones read, not known", kept() is None)
        os.remove(os.path.join(etc, "conf.d", "rtc.conf"))
        with open(os.path.join(etc, "conf.d", "rtc.txt"), "w") as f:
            f.write("rtcsync\n")
        check("a file of conf.d that chrony does not read (not .conf) does not count", kept() is False)
        with open(os.path.join(etc, "chrony.conf"), "w") as f:
            f.write("rtcfile /var/lib/chrony/rtc\n")
        check("rtcfile: chrony follows that clock another way, not known, nothing said", kept() is None)
        with open(os.path.join(etc, "chrony.conf"), "w") as f:
            f.write("include /etc/chrony/more/*.conf\n")
        check("include: more files than the ones read, not known", kept() is None)
        with open(os.path.join(etc, "chrony.conf"), "w") as f:
            f.write("confdir /etc/chrony/conf.d /srv/chrony\n")
        check("another confdir: more files than the ones read, not known", kept() is None)
        with open(os.path.join(etc, "chrony.conf"), "wb") as f:
            f.write(b"# r\xe9gl\xe9 \xe0 la main\nmakestep 1 3\nconfdir /etc/chrony/conf.d\n")
        with open(os.path.join(etc, "conf.d", "gps.conf"), "ab") as f:
            f.write(b"# d\xe9lai mesur\xe9\n")
        check("a comment typed in another encoding breaks nothing: the files are read all the same",
              kept() is False and timesource.config(etc)["mode"] == "gps", timesource.config(etc, rtc_dir=rtc))
        os.chmod(os.path.join(etc, "conf.d", "gps.conf"), 0)
        if os.geteuid():   # (root reads everything)
            check("a file of conf.d that cannot be read: not known", kept() is None)
        os.chmod(os.path.join(etc, "conf.d", "gps.conf"), 0o644)
    for good in (None, ["ntp.example.org"], ["10.0.0.1", "a-b.example.org"]):
        check("accepted by the server: %r" % (good,), timesource.check_servers(good) == good)
    for bad in ([], "ntp.example.org", ["a b"], ["a", "A"], [5], ["-x"], ["a"] * 9, ["a,b"], ["fe80::1%x\nserver 9.9.9.9 prefer"], ["::"], ["noselect"]):
        try:
            timesource.check_servers(bad)
            check("refused by the server: %r" % (bad,), False)
        except ValueError:
            check("refused by the server: %r" % (bad,), True)
    for st, want in (({"mode": "gps", "followed": {"kind": "gps", "name": "GPS"}}, True), ({"mode": "gps", "followed": {"kind": "ntp", "name": "x"}}, False),
                     ({"mode": "internet", "followed": {"kind": "ntp", "name": "x"}}, True), ({"mode": "gps", "followed": None}, False),
                     ({"mode": "both", "followed": None}, None)):
        check("chosen %s, followed %s -> %s" % (st["mode"], st["followed"] and st["followed"]["kind"], want), timesource.follows_choice(st) is want)
    c, o = timesource.change({"mode": "auto"})
    check("the server refuses a mode that does not exist", c == 400)
    c, o = timesource.change({"mode": "internet", "servers": ["a;b"]})
    check("the server refuses a bad address before running anything", c == 400)


def test_host():
    print("a POST must name this machine (DNS rebinding)")
    import socket
    try:
        importlib.import_module("numpy")
    except ImportError:   # a development machine without numpy: the sound module (the only user of numpy) is stubbed
        import types
        import meteorlink.machine
        stub = types.ModuleType("meteorlink.machine.sounds")
        sys.modules["meteorlink.machine.sounds"] = stub
        meteorlink.machine.sounds = stub
    from meteorlink import web
    me = socket.gethostname().split(".")[0]
    for h, want in (("10.42.0.1:8765", True), ("127.0.0.1:8765", True), ("[::1]:8765", True), ("localhost:8765", True),
                    (me + ":8765", True), (me + ".local", True), ("evil.example:8765", False), ("", False), (None, False),
                    ("10.42.0.1.evil.example", False)):
        check("Host %r -> %s" % (h, want), web.own_host(h) is want)


def main():
    test_helper()
    test_dhcp()
    test_host()
    test_night()
    test_reader()
    print("%d checks, %d failed" % tuple(CHECKS))
    return 1 if CHECKS[1] else 0


if __name__ == "__main__":
    sys.exit(main())
