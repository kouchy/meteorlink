#!/usr/bin/env python3
"""Tests of the time source: the root helper on a copy of /etc/chrony, and what the server reads.
python3 dev/test_timesource.py"""
import importlib
import json
import os
import subprocess
import sys
import tempfile
import time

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


def helper(tmp, *args, **kw):
    """The root program, as a test: (its exit code, what it prints)."""
    return H.answer(list(args), root=tmp, **kw)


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
        for args in (["set", "auto", "ubuntu"], ["set", "gps"], ["reset"], ["set", "gps", "ubuntu", "more"], [], ["set", "manual"],
                     ["set", "manual", "ubuntu", "more"], ["settime"], ["settime", "1", "2"], ["keeprtc", "now"], ["check", "x"]):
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
        for args in (["set", "gps", "ubuntu"], ["--root", "/tmp/x", "set", "gps", "ubuntu"], ["check"], ["set", "manual", "ubuntu"],
                     ["settime", "+0.000001"], ["keeprtc"]):   # (never run as root: the last two would act on this machine)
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
    for argv, night in ((("./basler_acquire", "--out-dir", "/run/media/u/SSD/n"), True), (("/x/basler_acquire", "--configure-only"), False),
                        (("/x/basler_acquire", "--out-dir", "/dev/shm/meteor_preview/live"), False)):
        with tempfile.TemporaryDirectory() as proc:
            os.makedirs(os.path.join(proc, "31"))
            with open(os.path.join(proc, "31", "cmdline"), "wb") as f:
                f.write(b"\0".join(a.encode() for a in argv) + b"\0")
            check("the acquisition program under its name of now: %s is %s" % (" ".join(argv[1:2]), "a night" if night else "no night"),
                  H.night_running(proc) is night and timesource.night_running(proc) is night)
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
    with tempfile.TemporaryDirectory() as tmp:
        etc = tree(tmp, ubuntu=UBUNTU.replace(" noselect", ""))
        check("GPS and servers both selectable: mode 'both' (chrony would choose)", timesource.config(etc)["mode"] == "both")
        etc = tree(tmp, gps=GPS.replace("delay 0.2", "delay 0.2 noselect"), ubuntu=UBUNTU)
        check("sources, none selectable: mode 'manual' (the clock is set by hand)", timesource.config(etc)["mode"] == "manual")
    with tempfile.TemporaryDirectory() as tmp:
        etc = tree(tmp, gps="makestep 1 -1\n", ubuntu=None)
        check("no source known here: mode 'none'", timesource.config(etc)["mode"] == "none")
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
    cc = timesource.choice_check
    check("the configuration, manual chosen and chrony follows nothing: good, nothing to fix",
          cc("manual", 0, "00000000 ()", None)[:2] == (True, "chosen: Manual (the clock is set by hand); chrony follows no source"), cc("manual", 0, "00000000 ()", None))
    check("... chrony still goes by a source: not good, choose Manual again", cc("manual", 0, "C0000207 (192.0.2.7)", "192.0.2.7")[0] is False
          and "still goes by 192.0.2.7" in cc("manual", 0, "C0000207 (192.0.2.7)", "192.0.2.7")[1] and "choose Manual again" in cc("manual", 0, "", "x")[2])
    check("... chrony does not answer: nothing follows a source", cc("manual", 1, "", None)[:2] == (True, "chosen: Manual (the clock is set by hand); chrony does not answer"))
    check("the configuration, GPS chosen: good on the GPS only", cc("gps", 0, "47505300 (GPS)", "GPS")[0] is True and cc("gps", 0, "C0000207 (192.0.2.7)", "192.0.2.7")[0] is False
          and cc("gps", 0, "47505300 (GPS)", "GPS")[1] == "chosen: GPS; chrony reference: 47505300 (GPS)")
    check("the configuration, Internet chosen: good on a server, not on the GPS, not on nothing", cc("internet", 0, "C0000207 (192.0.2.7)", "192.0.2.7")[0] is True
          and cc("internet", 0, "47505300 (GPS)", "GPS")[0] is False and cc("internet", 0, "00000000 ()", None)[0] is False and cc("internet", 1, "", None)[0] is False)
    check("the configuration, no single source chosen: not good", cc("both", 0, "47505300 (GPS)", "GPS")[0] is False and cc("none", 0, "00000000 ()", None)[0] is False)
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
    src = open(web.__file__).read()
    check("the page reads the clock of the machine and sets it by the same route", '"/api/machine/clock": timesource.set_clock,' in src
          and '"/api/machine/clock": get_machine_clock,' in src)


T0 = 1750000000 * 10 ** 9   # 2025-06-15 15:06:40 UTC, in nanoseconds: before the clock of any machine these tests run on


def machine(tmp, rtc=True, hwclock=True):
    """A machine in tmp: its hardware clock (or none) and the program that sets it (or none)."""
    if rtc:
        os.makedirs(os.path.join(tmp, "sys/class/rtc/rtc0"), exist_ok=True)
    else:
        os.makedirs(os.path.join(tmp, "sys/class/rtc"), exist_ok=True)
    if hwclock:
        os.makedirs(os.path.join(tmp, "usr/sbin"), exist_ok=True)
        with open(os.path.join(tmp, "usr/sbin/hwclock"), "w") as f:
            f.write("#!/bin/false\n")
        os.chmod(os.path.join(tmp, "usr/sbin/hwclock"), 0o755)


def runner(calls, fail=(), sources="", tracking="00000000,,0,Not synchronised"):
    """In place of the programs of the system: what would have been run is listed; fail: those that end badly
    (chronyc: as when chrony is not running); sources, tracking: what chronyc answers to these (tracking False: it
    does not answer in time)."""
    def run(argv, timeout):
        calls.append(argv)
        prog = os.path.basename(argv[0])
        if prog in fail:
            return False, "506 Cannot talk to daemon" if prog == "chronyc" else "it failed"
        if argv[-1] == "tracking" and tracking is False:
            return False, "Command '%s' timed out after 5 seconds" % argv
        return True, sources if argv[-1] == "sources" else tracking if argv[-1] == "tracking" else "200 OK"
    return run


def track(ref, name, leap):
    """What chrony says of the clock, as timesource.tracking() gives it."""
    return dict(zip(timesource.TRACKING, (ref, name, 3.0, 1798311480.1, -0.0002, 0.0001, 0.0003, -9.84, 0.001, 0.19, 0.012, 0.004, 64.2, leap)))


NOT_SYNC = track("00000000", "", "Not synchronised")
SOURCES = ["/usr/bin/chronyc", "-n", "-c", "sources"]
TRACKING = ["/usr/bin/chronyc", "-n", "-c", "tracking"]
HWCLOCK = ["/usr/sbin/hwclock", "--systohc", "--utc", "--noadjfile"]
FORGET = [["/usr/bin/chronyc", "reset", "sources"], ["/usr/bin/chronyc", "burst", "1/2"]]
RESTART = ["/usr/bin/systemctl", "restart", "chrony.service"]
WATCHED = "#,?,GPS,0,4,0,-,0.0,0.0,0.0\n^,?,192.0.2.7,2,6,377,14,0.000078,0.000078,0.0054\n"
FOLLOWED = "#,?,GPS,0,4,0,-,0.0,0.0,0.0\n^,*,192.0.2.7,2,6,377,14,0.000078,0.000078,0.0054\n^,-,192.0.2.8,2,6,377,14,0.001,0.001,0.006\n"


def test_manual():
    print("manual: no source is followed, the clock is set by hand (root helper, with a clock of its own)")
    with tempfile.TemporaryDirectory() as tmp:
        etc = tree(tmp)
        machine(tmp)
        clock, calls = [T0], []
        run = runner(calls, sources=WATCHED)
        files = lambda: {r: read(tmp, r) for r in ("conf.d/gps.conf", "sources.d/ubuntu-ntp-pools.sources")}   # noqa: E731
        start = files()
        rc, res = helper(tmp, "settime", "+3", clock=clock, run=run)
        check("the GPS is followed: the clock is not set by hand", rc == 1 and "manual mode only" in res["error"] and "gps.conf" in res["error"]
              and clock == [T0] and calls == [], (res, clock, calls))
        rc, res = helper(tmp, "keeprtc", clock=clock, run=run)
        check("... and the hardware clock is left to chrony", rc == 1 and "manual mode only" in res["error"] and calls == [], (res, calls))
        rc, res = helper(tmp, "set", "manual", "ubuntu", clock=clock, run=run)
        c = timesource.config(etc)
        check("manual: every source is only watched", rc == 0 and c["mode"] == "manual" and c["ubuntu"] and res["mode"] == "manual"
              and read(tmp, "conf.d/gps.conf") == GPS.replace("delay 0.2", "delay 0.2 noselect")
              and read(tmp, "sources.d/ubuntu-ntp-pools.sources") == UBUNTU and res["changed"] == ["etc/chrony/conf.d/gps.conf"], (res, c))
        check("choosing manual moves no clock; chrony is only asked what it follows", clock == [T0] and calls == [SOURCES, TRACKING], calls)
        rc, res = helper(tmp, "set", "manual", "ubuntu", clock=clock, run=run)
        check("manual again changes nothing and restarts nothing; chrony went by no source", rc == 0 and res["changed"] == [] and res["restarted"] is False
              and res["went_by"] is None
              and calls == [SOURCES, TRACKING] * 2, (res, calls))
        del calls[:]
        rc, res = helper(tmp, "settime", "+3.25", clock=clock, run=run)
        check("the clock is moved by exactly what is asked", rc == 0 and clock == [T0 + 3250000000] and res["moved_s"] == 3.25
              and abs(res["utc"] - (T0 / 1e9 + 3.25)) < 1e-6, (res, clock))
        check("chrony is asked what it follows and says of the clock, the hardware clock is set from the clock, chrony forgets and asks its sources once",
              calls == [SOURCES, TRACKING, HWCLOCK] + FORGET and res["rtc"] is True and res["rtc_error"] == "" and res["chrony"] is True, (calls, res))
        for text, ns in (("-0.000001", -1000), ("3", 3 * 10 ** 9), ("-3.5", -35 * 10 ** 8), ("+0.4", 4 * 10 ** 8), ("12780102", 12780102 * 10 ** 9),
                         ("-12780105.650000", -12780105650000000), ("0", 0), ("+0.000000", 0), ("0000000001.000001", 1000001000)):
            before = clock[0]
            rc, res = helper(tmp, "settime", text, clock=clock, run=run)
            check("settime %s: %+d ns, to the nanosecond" % (text, ns), rc == 0 and clock[0] - before == ns, (res, clock[0] - before))
        del calls[:]
        before = clock[0]
        for bad in ("", "abc", "1e3", "+-1", "1.", ".5", "1.1234567", "12345678901", "0x10", "1 2", "+", "-", "nan", "inf", "\uff11", "3\n", " 3",
                    "3,5", "--3", "1.5.2", "$(id)", "3;reboot"):
            rc, res = helper(tmp, "settime", bad, clock=clock, run=run)
            check("refused: settime %r" % bad, rc == 1 and "not a number of seconds" in res["error"], res)
        check("a number that is not one is refused before anything is asked", calls == [])
        rc, res = helper(tmp, "settime", "-%d" % (T0 // 10 ** 9 - 1735689600 + 1), clock=clock, run=run)
        check("refused: a clock before 2025", rc == 1 and "2024-12-31" in res["error"], res)
        rc, res = helper(tmp, "settime", "9999999999", clock=clock, run=run)
        check("refused: a clock after 2099", rc == 1 and "outside the years" in res["error"], res)
        check("a refusal moves no clock and sets nothing", clock == [before] and all(c in (SOURCES, TRACKING) for c in calls), (clock, calls))
        rc, res = helper(tmp, "settime", "-%d" % ((clock[0] - 1735689600 * 10 ** 9) // 10 ** 9), clock=clock, run=run)
        check("the first second of 2025 is accepted", rc == 0 and clock[0] // 10 ** 9 == 1735689600, (res, clock))
        clock[0] = T0
        del calls[:]
        rc, res = helper(tmp, "keeprtc", clock=clock, run=run)
        check("keeprtc: the hardware clock is set from the clock, and nothing else is done", rc == 0 and res == {"ok": True, "rtc": True}
              and calls == [SOURCES, HWCLOCK] and clock == [T0], (res, calls))
        for job, said in ((["set", "manual", "ubuntu"], "time source is not changed"), (["settime", "1"], "clock is not set")):
            rc, res = helper(tmp, *job, clock=clock, run=run, night=True)
            check("a night runs: %s is refused" % job[0], rc == 1 and "a night is running: the %s" % said in res["error"] and clock == [T0]
                  and res["touched"] is False, res)
        rc, res = helper(tmp, "keeprtc", clock=clock, run=run, night=True)
        check("a night runs: keeprtc is done all the same (it moves no clock a night reads)", rc == 0 and res == {"ok": True, "rtc": True}, res)
        del calls[:]
        rc, res = helper(tmp, "settime", "1", clock=clock, run=runner(calls, sources=FOLLOWED))
        check("chrony follows a source this program does not manage: the clock is not set", rc == 1 and "chrony follows a source (192.0.2.7)" in res["error"]
              and clock == [T0] and calls == [SOURCES], (res, calls))
        rc, res = helper(tmp, "keeprtc", clock=clock, run=runner(calls, sources=FOLLOWED))
        check("... nor is the hardware clock (chrony has the kernel do it)", rc == 1 and "192.0.2.7" in res["error"], res)
        del calls[:]
        rc, res = helper(tmp, "set", "manual", "ubuntu", clock=clock, run=runner(calls, sources=FOLLOWED))
        check("manual chosen again while chrony still follows a source: chrony is restarted, though no file changes, and the source is told",
              rc == 0 and res["changed"] == [] and res["restarted"] is True and res["went_by"] == "192.0.2.7" and calls == [SOURCES, RESTART], (res, calls))
        rc, res = helper(tmp, "set", "manual", "ubuntu", clock=clock, run=runner(calls, fail=("systemctl",), sources=FOLLOWED))
        check("... and it is told when chrony does not restart, as a refusal after which chrony may have moved the clock",
              rc == 1 and "did not restart" in res["error"] and "192.0.2.7" in res["error"] and res["touched"] is True, res)
        del calls[:]
        rc, res = helper(tmp, "set", "manual", "ubuntu", clock=clock, run=runner(calls, sources=WATCHED, tracking="C0000207,192.0.2.7,3,1.5,0.1,Normal\n"))
        check("... and when it follows none but still says the clock is synchronized (by the last source it had): restarted too",
              rc == 0 and res["restarted"] is True and calls == [SOURCES, TRACKING, RESTART], (res, calls))
        del calls[:]
        mute = lambda argv, timeout: (calls.append(argv), (False, "Command '%s' timed out after 5 seconds" % argv))[1]   # noqa: E731
        for job in (["settime", "1"], ["keeprtc"]):
            rc, res = helper(tmp, *job, clock=clock, run=mute)
            check("chrony runs and does not say what it follows: %s is refused" % job[0], rc == 1 and "does not say what it follows" in res["error"]
                  and "timed out" in res["error"] and clock == [T0] and res["touched"] is False, res)
        check("... and nothing else was run", calls == [SOURCES] * 2, calls)
        del calls[:]
        rc, res = helper(tmp, "set", "manual", "ubuntu", clock=clock, run=mute)
        check("... Manual chosen again: chrony is restarted (the way out), and it is told when it does not, as a refusal after which chrony may have moved the clock",
              rc == 1 and "did not restart" in res["error"] and res["touched"] is True and calls == [SOURCES, RESTART], (res, calls))
        del calls[:]
        rc, res = helper(tmp, "set", "manual", "ubuntu", clock=clock, run=lambda argv, timeout: (calls.append(argv), ("systemctl" in argv[0], "timed out"))[1])
        check("... restarted, and the caller is told that chrony went by something", rc == 0 and res["restarted"] is True and res["changed"] == []
              and "does not say" in res["went_by"] and calls == [SOURCES, RESTART], (res, calls))
        del calls[:]
        slow = runner(calls, sources=WATCHED, tracking=False)
        rc, res = helper(tmp, "settime", "1", clock=clock, run=slow)
        check("chrony says what it follows and not whether the clock is synchronized: the clock is not set", rc == 1
              and "does not say whether the clock is synchronized" in res["error"] and clock == [T0] and calls == [SOURCES, TRACKING], (res, calls))
        rc, res = helper(tmp, "settime", "1", clock=clock, run=runner(calls, sources=WATCHED, tracking=""))
        check("... nor when its answer is none at all", rc == 1 and "does not say whether" in res["error"] and clock == [T0], res)
        rc, res = helper(tmp, "keeprtc", clock=clock, run=slow)
        check("... the hardware clock is set all the same (that is not asked for it)", rc == 0 and res == {"ok": True, "rtc": True}, res)
        rc, res = helper(tmp, "settime", "1", clock=clock, run=runner(calls, sources=WATCHED, tracking="C0000207,192.0.2.7,3,1.5,0.1,Insert second\n"))
        check("a leap second announced is a clock synchronized too: not set", rc == 1 and "still says the clock is synchronized" in res["error"] and clock == [T0], res)
        del calls[:]
        stale = runner(calls, sources=WATCHED, tracking="C0000207,192.0.2.7,3,1.5,0.1,Normal\n")
        rc, res = helper(tmp, "settime", "1", clock=clock, run=stale)
        check("chrony follows nothing but still says the clock is synchronized (it was not restarted): the clock is not set, Manual is to be chosen again",
              rc == 1 and "still says the clock is synchronized" in res["error"] and "Choose Manual again" in res["error"] and clock == [T0]
              and calls == [SOURCES, TRACKING], (res, calls))
        rc, res = helper(tmp, "keeprtc", clock=clock, run=stale)
        check("... the hardware clock is set from the clock all the same (nothing else is sure to do it then)", rc == 0 and res == {"ok": True, "rtc": True}, res)
        rc, res = helper(tmp, "settime", "0", clock=clock, run=runner(calls, sources=WATCHED, tracking="7F7F0101,,10,1.5,0.0,Normal\n"))
        check("... and a chrony that goes by its own clock ('local') does not prevent the setting", rc == 0, res)
        gone = lambda argv, timeout: (False, "%s is not installed" % argv[0]) if "chronyc" in argv[0] else (True, "")   # noqa: E731
        rc, res = helper(tmp, "settime", "0", clock=clock, run=gone)
        check("chrony is not installed any more (its files are): nothing would undo the clock, it is set", rc == 0 and res["chrony"] is False, res)
        del calls[:]
        rc, res = helper(tmp, "set", "manual", "ubuntu", clock=clock, run=runner(calls, sources=WATCHED, tracking="7F7F0101,,10,1.5,0.0,Normal\n"))
        check("chrony goes by its own clock ('local' in chrony.conf): no source, nothing to restart", rc == 0 and res["restarted"] is False
              and calls == [SOURCES, TRACKING], (res, calls))
        check("the program says itself that a program is not installed", H.command(["/nonexistent/chronyc"], 5) == (False, "/nonexistent/chronyc is not installed")
              and H.NOT_INSTALLED % H.CHRONYC == "/usr/bin/chronyc is not installed")
        for junk in ("", "garbage", "^,*", "*,*,x", "501 Not authorised", ",".join(["^"] * 3)):
            rc, res = helper(tmp, "settime", "0", clock=clock, run=runner([], sources=junk))
            check("an answer of chrony that names no followed source lets the clock be set: %r" % junk[:16], rc == 0, res)
        del calls[:]
        rc, res = helper(tmp, "settime", "1", clock=clock, run=runner(calls, fail=("hwclock",), sources=WATCHED))
        check("hwclock fails: the clock is set all the same, and the failure is told", rc == 0 and clock == [T0 + 10 ** 9] and res["rtc"] is False
              and res["rtc_error"] == "it failed" and res["chrony"] is True, res)
        rc, res = helper(tmp, "keeprtc", clock=clock, run=runner(calls, fail=("hwclock",), sources=WATCHED))
        check("keeprtc when hwclock fails: an error", rc == 1 and "was not set: it failed" in res["error"], res)
        del calls[:]
        rc, res = helper(tmp, "settime", "1", clock=clock, run=runner(calls, fail=("chronyc",)))
        check("chrony does not answer: the clock is set, it is told, and chrony is not asked to ask its sources", rc == 0 and res["chrony"] is False
              and res["rtc"] is True and calls == [SOURCES, TRACKING, HWCLOCK, FORGET[0]], (res, calls))
        rc, res = helper(tmp, "settime", "1", clock=clock)
        check("in a test nothing of the system is run", rc == 0 and res["rtc"] is False and "not run" in res["rtc_error"] and res["chrony"] is False, res)
        dhcp = os.path.join(tmp, "run", "chrony-dhcp")
        os.makedirs(dhcp)
        with open(os.path.join(dhcp, "usb0.sources"), "w") as f:
            f.write("server 172.20.10.1 iburst\n")
        clock[0] = T0
        rc, res = helper(tmp, "settime", "1", clock=clock, run=run)
        check("a server given by a network could be followed: the clock is not set", rc == 1 and "run/chrony-dhcp/usb0.sources" in res["error"]
              and clock == [T0], res)
        check("... and the page says so before asking", timesource.config(etc, dhcp_dir=dhcp)["mode"] == "manual"
              and timesource.config(etc, dhcp_dir=dhcp)["dhcp_selectable"] is True)
        rc, res = helper(tmp, "set", "manual", "ubuntu", clock=clock, run=run)
        check("manual chosen again: that server is only watched", rc == 0 and open(os.path.join(dhcp, "usb0.sources")).read() == "server 172.20.10.1 iburst noselect\n", res)
        rc, res = helper(tmp, "settime", "1", clock=clock, run=run)
        check("... and the clock can be set", rc == 0 and clock == [T0 + 10 ** 9], res)
        rc, res = helper(tmp, "set", "manual", "ntp.example.org,192.168.1.10", clock=clock, run=run)
        c = timesource.config(etc)
        check("manual with own servers: they are written, only watched", rc == 0 and c["mode"] == "manual" and c["servers"] == ["ntp.example.org", "192.168.1.10"]
              and all(line.endswith(" noselect") for line in read(tmp, "sources.d/meteorlink.sources").splitlines()[1:]), (res, c))
        rc, res = helper(tmp, "set", "internet", "ntp.example.org,192.168.1.10", clock=clock, run=run)
        rc2, res2 = helper(tmp, "settime", "1", clock=clock, run=run)
        check("back to Internet: the clock is not set by hand any more", rc == 0 and timesource.config(etc)["mode"] == "internet" and rc2 == 1
              and "meteorlink.sources" in res2["error"], (res, res2))
        helper(tmp, "set", "gps", "ubuntu", clock=clock, run=run)
        check("back to the GPS and the servers of Ubuntu: the files are as at the start", files() == start
              and not os.path.exists(os.path.join(etc, "sources.d/meteorlink.sources")))
    with tempfile.TemporaryDirectory() as tmp:
        etc = tree(tmp, gps="makestep 1 -1\n", ubuntu=None)
        machine(tmp)
        clock, calls = [T0], []
        rc, res = helper(tmp, "set", "manual", "ubuntu", clock=clock, run=runner(calls))
        check("no source known to the program: manual is refused (chrony may follow one it has elsewhere)", rc == 1 and "knows no source" in res["error"], res)
        rc, res = helper(tmp, "settime", "1", clock=clock, run=runner(calls))
        check("... and so is setting the clock", rc == 1 and "knows no source" in res["error"] and clock == [T0] and calls == [], res)
        rc, res = helper(tmp, "set", "manual", "ntp.example.org", clock=clock, run=runner(calls))
        check("with a server given, manual is possible", rc == 0 and timesource.config(etc)["mode"] == "manual", res)
    with tempfile.TemporaryDirectory() as tmp:
        tree(tmp, gps=GPS.replace("delay 0.2", "delay 0.2 noselect"))
        machine(tmp, rtc=False)
        clock, calls = [T0], []
        rc, res = helper(tmp, "settime", "2", clock=clock, run=runner(calls))
        check("a machine without a hardware clock: the clock is set, hwclock is not run", rc == 0 and res["rtc"] is None and calls == [SOURCES, TRACKING] + FORGET, (res, calls))
        rc, res = helper(tmp, "keeprtc", clock=clock, run=runner(calls))
        check("... and keeprtc has nothing to do", rc == 0 and res == {"ok": True, "rtc": None}, res)
    with tempfile.TemporaryDirectory() as tmp:
        tree(tmp, gps=GPS.replace("delay 0.2", "delay 0.2 noselect"))
        machine(tmp, hwclock=False)
        clock, calls = [T0], []
        rc, res = helper(tmp, "settime", "2", clock=clock, run=runner(calls))
        check("a hardware clock and no hwclock: told", rc == 0 and res["rtc"] is False and "not installed" in res["rtc_error"] and calls == [SOURCES, TRACKING] + FORGET, (res, calls))
    with tempfile.TemporaryDirectory() as tmp:
        etc = tree(tmp, gps=GPS.replace("delay 0.2", "delay 0.2 noselect"))
        machine(tmp)
        raw = b"# antenne plac\xe9e sur le toit\n" + GPS.encode()
        with open(os.path.join(etc, "conf.d", "gps.conf"), "wb") as f:   # a comment typed in Latin-1
            f.write(raw)
        clock = [T0]
        rc, res = helper(tmp, "set", "manual", "ubuntu", clock=clock, run=runner([], sources=WATCHED))
        with open(os.path.join(etc, "conf.d", "gps.conf"), "rb") as f:
            now = f.read()
        check("a file with bytes that are not UTF-8 is read and written all the same, these bytes as they were", rc == 0
              and now == raw.replace(b"delay 0.2", b"delay 0.2 noselect"), (res, now[:40]))
        rc, res = helper(tmp, "settime", "1", clock=clock, run=runner([], sources=WATCHED))
        check("... and the clock is set", rc == 0 and clock == [T0 + 10 ** 9], res)
        os.remove(os.path.join(etc, "sources.d", "ubuntu-ntp-pools.sources"))
        os.mkdir(os.path.join(etc, "sources.d", "ubuntu-ntp-pools.sources"))   # (a file that cannot be read)
        for job in (["set", "gps", "ubuntu"], ["settime", "1"]):
            rc, res = helper(tmp, *job, clock=clock, run=runner([], sources=WATCHED))
            check("an error before anything is changed (%s): said, as a refusal that did nothing" % job[0], rc == 1 and "IsADirectoryError" in res["error"]
                  and res["touched"] is False and clock == [T0 + 10 ** 9], res)
        os.rmdir(os.path.join(etc, "sources.d", "ubuntu-ntp-pools.sources"))
        if os.geteuid():   # (root writes everywhere)
            os.chmod(os.path.join(etc, "conf.d"), 0o500)
            rc, res = helper(tmp, "set", "gps", "ubuntu", clock=clock, run=runner([], sources=WATCHED))
            os.chmod(os.path.join(etc, "conf.d"), 0o700)
            check("an error once the files are being written: not a plain refusal", rc == 1 and "PermissionError" in res["error"] and res["touched"] is True, res)
    src = open(HELPER).read()
    body = src.split("def main")[1]
    check("the clock of the machine is set at one place, never in a test",
          src.count("clock_settime") == 1 and "if test:\n        clock[0] = now + by\n    else:" in body and "clock, run = None, command" in body)
    check("the programs are named in full and run without a shell", "shell=True" not in src and 'CHRONYC = "/usr/bin/chronyc"' in src
          and '["/" + prog, "--systohc", "--utc", "--noadjfile"]' in src and "env=ENV" in src)
    check("the program installed says what it knows, and MeteorLink asks for no more", H.LEVEL == timesource.NEEDS == timesource.helper_level(HELPER), H.LEVEL)


class Fake:
    """timesource with programs of its own in place of those it runs: chronyc, and pkexec with the root program
    (the real one, called as a test: a folder for /, a clock of its own). Everything is put back by close()."""

    def __init__(self, tmp, **tree_kw):
        self.tmp, self.etc = tmp, tree(tmp, **tree_kw)
        machine(tmp)
        self.note = os.path.join(tmp, "state", "manual_time.json")
        self.clock, self.calls, self.asked, self.fail, self.sources = [T0], [], [], (), WATCHED
        self.answer = None      # (exit code, text): what pkexec gives in place of running the root program
        self.seen = None        # what the server reads of the sources of chrony, when it is not what the root program reads
        self.down = None        # (exit code, text) of `chronyc sources` for the server when it does not answer
        self.track = NOT_SYNC   # what chrony says of the clock (tracking()); None: it does not answer
        self.hook = None        # called while the root program runs
        self.saved = {k: getattr(timesource, k) for k in ("_run", "HELPER", "night_running", "boot_id", "rtc_there", "tracking", "uptime_s", "config")}
        self.dhcp, real = os.path.join(tmp, "run", "chrony-dhcp"), timesource.config   # (never the folders of the machine the tests run on)
        timesource.config = lambda etc=self.etc, dhcp_dir=None, rtc_dir=None: real(etc, dhcp_dir or self.dhcp, rtc_dir or os.path.join(tmp, "sys/class/rtc"))
        self.keep, self.change = dict(timesource.KEEP), dict(timesource.CHANGE)
        self.prog = os.path.join(tmp, "helper")
        self.install(open(HELPER).read())
        timesource.HELPER = self.prog
        timesource._run = self.run
        timesource.night_running = lambda proc="/proc": False
        timesource.boot_id = lambda path=None: "boot-1"
        timesource.uptime_s = lambda path=None: 1e6
        timesource.rtc_there = lambda rtc_dir=None: True
        timesource.tracking = lambda: self.track
        timesource.KEEP.clear()
        timesource.KEEP.update(mono=None, ok=None, error=None)
        self.fresh()

    def install(self, text):
        """The root program installed (only read: its LEVEL)."""
        with open(self.prog, "w") as f:
            f.write(text)
        os.chmod(self.prog, 0o755)
        os.utime(self.prog, ns=(len(text), len(text) * 1000 + 1))   # (its level is read again when the file changes)

    def fresh(self):
        """As if nothing had been changed for a long time: a change of the source is not made to wait, a measure is not stale."""
        timesource.CHANGE.update(last=-1e9, stale=-1e9)

    def run(self, cmd, timeout=10):
        if cmd[0] != "pkexec":
            return (self.down or (0, self.sources if self.seen is None else self.seen)) if cmd[-1] == "sources" else (1, "not run: a test")
        args = cmd[2:]
        self.asked.append(args)
        if self.hook:
            self.hook()
        if self.answer is not None:
            return self.answer
        said = ",".join(str(self.track[k]) for k in timesource.TRACKING) if self.track else False
        rc, res = helper(self.tmp, *args, clock=self.clock, run=runner(self.calls, self.fail, self.sources, said))
        if rc == 0 and args[0] == "set":
            if res["changed"]:
                res["restarted"] = True   # as the real program does (as a test it restarts nothing by itself)
            if args[1] == "manual" and timesource.goes_by(self.track):
                self.track = NOT_SYNC     # chrony was restarted and follows nothing: it says nothing of the clock any more
        return rc, json.dumps(res) + "\n"

    def close(self):
        for k, v in self.saved.items():
            setattr(timesource, k, v)
        timesource.KEEP.clear()
        timesource.KEEP.update(self.keep)
        timesource.CHANGE.update(self.change)

    def read(self):
        with open(self.note) as f:
            return json.load(f)


def token(dt=0.0, run=None):
    """The token of a measure of the clock made dt seconds from now, by this run of Campaign or by another."""
    return "%s:%r" % (run or timesource.NONCE, time.monotonic() + dt)


def test_note():
    print("the note of the clock set by hand, and what such a clock is worth")
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, "state", "manual_time.json")
        check("no note: nothing", timesource.read_note(path) == {})
        e1 = {"at": 1000.0, "by": "device", "moved_s": 3.5, "uncertainty_s": 0.01, "boot": "b"}
        timesource.write_note(timesource.new_setting({}, e1, True), path)
        n = timesource.read_note(path)
        check("written then read: the setting, the history, the time seen, nothing counted nor lost yet",
              n == {"set": e1, "history": [e1], "seen": {"at": 1000.0, "boot": "b"}, "off_s": 0.0, "restarts": 0, "rtc_ok": True, "lost": None}, n)
        check("no temporary file left, the folder was made", os.listdir(os.path.dirname(path)) == ["manual_time.json"])
        n["lost"], n["off_s"], n["restarts"] = "gone", 50.0, 2
        for i in range(30):
            n = timesource.new_setting(n, dict(e1, at=2000.0 + i))
        check("the history keeps the last %d settings" % timesource.HISTORY, len(n["history"]) == timesource.HISTORY
              and n["history"][-1]["at"] == 2029.0 and n["history"][0]["at"] == 2010.0 and n["set"]["at"] == 2029.0)
        check("a new setting starts everything again: the time seen, what was counted, what was lost", n["seen"] == {"at": 2029.0, "boot": "b"}
              and n["off_s"] == 0 and n["restarts"] == 0 and n["lost"] is None and n["rtc_ok"] is None, n)
        for bad in ("", "{", "[]", "3", '{"set": 5}', '{"set": {"at": "x", "by": "device"}}', '{"set": {"at": 5, "by": "magic"}}',
                    '{"set": {"at": NaN, "by": "device"}}', '{"set": {"at": true, "by": "device"}}', '{"set": {"by": "device"}}',
                    '{"set": {"at": 1%s, "by": "device"}}' % ("0" * 400), "[" * 100000):
            with open(path, "w") as f:
                f.write(bad)
            check("a damaged note is no note: %r" % bad[:30], timesource.read_note(path) == {})
        with open(path, "w") as f:
            f.write('{"set": {"at": 5, "by": "typed"}, "history": "x", "seen": {"at": "y"}, "off_s": -3, "restarts": 2.5, "rtc_ok": "no", "lost": 7}')
        n = timesource.read_note(path)
        check("what has the wrong shape in a note is dropped, the setting is kept", n == {"set": {"at": 5, "by": "typed"}, "history": [{"at": 5, "by": "typed"}],
              "seen": None, "off_s": 0.0, "restarts": 0, "rtc_ok": None, "lost": None}, n)
        with open(path, "w") as f:
            f.write('{"set": {"at": 5, "by": "typed"}, "rtc_ok": false, "lost": "the clock went back"}')
        n = timesource.read_note(path)
        check("what was found wrong, and a hardware clock that was not set, are kept", n["lost"] == "the clock went back" and n["rtc_ok"] is False, n)
    mc = lambda mode, note, now, boot="b", uptime=1e6, rtc=True, **kw: timesource.manual_clock(mode, note, now, boot, uptime, rtc, **kw)   # noqa: E731
    note = {"set": {"at": 1000.0, "by": "device", "boot": "b"}, "seen": {"at": 5000.0, "boot": "b"}, "off_s": 12.0, "restarts": 1}
    c = mc("gps", note, 6000.0)
    check("another mode: not manual, nothing to say of validity, the last setting is still told", c["manual"] is False and c["valid"] is None
          and c["set"] == note["set"] and c["age_s"] == 5000.0, c)
    c = mc("manual", {}, 6000.0)
    check("manual and never set: not valid, and why", c["manual"] and c["valid"] is False and c["why"] == timesource.NEVER_SET and c["set"] is None
          and c["lose"] is False, c)
    c = mc("manual", note, 6000.0)
    check("manual, set, the clock after the last time seen: valid", c["valid"] is True and c["why"] is None and c["age_s"] == 5000.0
          and c["off_s"] == 12.0 and c["restarts"] == 1, c)
    check("exactly the last time seen: valid", mc("manual", note, 5000.0)["valid"] is True)
    c = mc("manual", note, 4999.0)
    check("before the last time seen: the clock went back, not valid, and for good", c["valid"] is False and c["lose"] is True and "went back in time" in c["why"]
          and "it says 1970-01-01 01:23:19 UTC" in c["why"] and "1970-01-01 01:23:20 UTC" in c["why"], c)
    c = mc("manual", dict(note, lost="it went back"), 9000.0)
    check("found wrong once: it stays so, even when the clock has run past the last time seen", c["valid"] is False and c["why"] == "it went back"
          and c["lose"] is False, c)
    c = mc("manual", {"set": {"at": 1000.0, "by": "device"}, "seen": None}, 999.0)
    check("no time seen yet: the time of the setting is the floor", c["valid"] is False and mc("manual", {"set": {"at": 1000.0, "by": "device", "boot": "b"}}, 1000.0)["valid"])
    c = mc("manual", {"set": {"at": 9000.0, "by": "device", "boot": "b"}, "seen": {"at": 5000.0, "boot": "b"}}, 8000.0)
    check("a time seen older than the setting does not lower the floor", c["valid"] is False)
    c = mc("manual", note, 6000.0, followed="192.0.2.7")
    check("chrony follows a source although manual is chosen: not valid, said, and not for good", c["valid"] is False and "192.0.2.7" in c["why"] and c["lose"] is False, c)
    c = mc("manual", note, 9000.0, boot="b2", uptime=100.0)
    check("after a restart, with a hardware clock, the machine started after the last time seen: valid", c["valid"] is True, c)
    c = mc("manual", note, 9000.0, boot="b2", uptime=4500.0)
    check("after a restart the clock started before the last time seen and has run past it since: not valid", c["valid"] is False and c["lose"] is True
          and "the machine started at 1970-01-01 01:15:00 UTC" in c["why"], c)
    c = mc("manual", note, 9000.0, boot="b2", uptime=100.0, rtc=False)
    check("after a restart, without a hardware clock: nothing kept the time, not valid", c["valid"] is False and c["lose"] is True and c["why"] == timesource.NO_RTC, c)
    c = mc("manual", dict(note, rtc_ok=False), 9000.0, boot="b2", uptime=100.0)
    check("after a restart, the hardware clock had not been set from the clock: not valid", c["valid"] is False and c["lose"] is True
          and "could not be set" in c["why"], c)
    check("... which does not matter while the machine has not restarted", mc("manual", dict(note, rtc_ok=False), 9000.0)["valid"] is True)


def test_set_clock():
    print("the clock is set from a page (the server and the root program together, with a clock of their own)")
    with tempfile.TemporaryDirectory() as tmp:
        f = Fake(tmp)
        try:
            now = timesource.clock_now()
            check("the clock of the machine and a token are given", abs(now["utc"] - time.time()) < 1 and now["token"].startswith(timesource.NONCE + ":")
                  and abs(float(now["token"].split(":")[1]) - time.monotonic()) < 1, now)
            ok = lambda **kw: dict({"offset_s": 3.25, "uncertainty_s": 0.012, "by": "device", "token": token()}, **kw)   # noqa: E731
            sc = lambda p: timesource.set_clock(p, note=f.note, etc=f.etc)   # noqa: E731
            for what, p in (("no offset", ok(offset_s=None)), ("an offset as text", ok(offset_s="3")), ("true as an offset", ok(offset_s=True)),
                            ("not a number", ok(offset_s=float("nan"))), ("infinite", ok(offset_s=float("inf"))), ("ten digits and more", ok(offset_s=1e10)), ("ten digits once rounded", ok(offset_s=9999999999.9999999)),
                            ("a whole number too large for anything", ok(offset_s=10 ** 400)), ("no uncertainty", ok(uncertainty_s=None)),
                            ("a negative uncertainty", ok(uncertainty_s=-0.1)), ("an uncertainty too large for anything", ok(uncertainty_s=10 ** 400)),
                            ("too unsure", ok(uncertainty_s=60.5)), ("another origin", ok(by="chrony")), ("no token", ok(token=None)),
                            ("a number as a token", ok(token=5.0)), ("a token without a time", ok(token=timesource.NONCE)),
                            ("a token whose time is not one", ok(token=timesource.NONCE + ":soon")), ("a token whose time is not a number", ok(token=timesource.NONCE + ":nan")),
                            ("a token far too long", ok(token=timesource.NONCE + ":" + "1" * 100))):
                c, o = sc(p)
                check("refused before anything is run: %s" % what, c == 400 and f.asked == [], (c, o))
            c, o = sc(ok())
            check("the GPS is followed: refused, the root program is not even asked", c == 409 and o["error"] == timesource.NOT_MANUAL and f.asked == [], (c, o))
            st = timesource.state(f.etc, note=f.note)
            check("the page is told that the clock cannot be set, and why", st["can_set"] is False and st["why_not_set"] == timesource.NOT_MANUAL
                  and st["clock"]["manual"] is False and st["clock"]["valid"] is None and st["helper_level"] == timesource.NEEDS and st["helper_old"] is False
                  and "lose" not in st["clock"], st)
            before_change = token()
            c, o = timesource.change({"mode": "manual", "servers": None}, note=f.note, etc=f.etc)
            check("manual chosen while chrony says nothing of the clock: no setting is noted", c == 200 and o["mode"] == "manual" and not os.path.exists(f.note)
                  and o["clock"]["manual"] and o["clock"]["valid"] is False and o["clock"]["why"] == timesource.NEVER_SET and o["can_set"] is True
                  and o["clock"]["history"] == [], (c, o))
            check("... asked to the root program as 'set manual ubuntu'", f.asked == [["set", "manual", "ubuntu"]], f.asked)
            c, o = sc(ok(token=before_change))
            check("refused: a measure made before the source was changed (chrony may have moved the clock)", c == 409 and "its source changed" in o["error"]
                  and f.clock == [T0], (c, o))
            for what, p in (("a measure too old", ok(token=token(-timesource.MEASURE_MAX_S - 1))), ("a measure of after now", ok(token=token(100))),
                            ("a measure made with another run of the dashboard (a restart of it, or of the machine)", ok(token=token(run="0123456789abcdef")))):
                c, o = sc(p)
                check("refused: %s" % what, c == 409 and "measure again" in o["error"] and f.clock == [T0], (c, o))
            timesource.night_running = lambda proc="/proc": True
            c, o = sc(ok())
            check("refused during a night", c == 409 and "a night is running: the clock is not set" in o["error"] and f.clock == [T0], (c, o))
            timesource.night_running = lambda proc="/proc": False
            f.install(open(HELPER).read().replace("\nLEVEL = 2", "\nOLD = 1"))
            st = timesource.state(f.etc, note=f.note)
            c, o = sc(ok())
            check("refused with a root program installed before the manual mode", c == 409 and o["error"] == timesource.OLD_HELPER and st["helper_level"] == 1
                  and st["helper_old"] is True and st["why_not_set"] == timesource.OLD_HELPER, (c, o, st["helper_level"]))
            f.fresh()
            c2, o2 = timesource.change({"mode": "manual", "servers": None}, note=f.note, etc=f.etc)
            check("... and manual cannot be chosen with it", c2 == 409 and o2["error"] == timesource.OLD_HELPER, (c2, o2))
            c3, o3 = timesource.change({"mode": "gps", "servers": None}, note=f.note, etc=f.etc)
            check("... but a source still can (an older program knows them)", c3 == 200 and o3["mode"] == "gps", (c3, o3))
            f.install(open(HELPER).read() + "# a comment more\n")
            check("a root program that differs by a comment is not an older one", timesource.state(f.etc, note=f.note)["helper_old"] is False)
            f.fresh()
            timesource.change({"mode": "manual", "servers": None}, note=f.note, etc=f.etc)
            f.fresh()
            dhcp = f.dhcp
            del f.asked[:], f.calls[:]
            tok = token()
            c, o = sc(ok(token=tok))
            n = f.read()
            check("set: the clock is moved by the difference, to the microsecond", c == 200 and f.clock == [T0 + 3250000000] and o["moved_s"] == 3.25
                  and f.asked == [["settime", "+3.250000"]], (c, o, f.asked))
            check("the hardware clock was set and the page is told", o["rtc"] is True and o["rtc_error"] is None and f.calls[:3] == [SOURCES, TRACKING, HWCLOCK], (o, f.calls))
            check("the note: the clock just after it was moved, by what, by how much, how sure", n["set"]["at"] == f.clock[0] / 1e9 and n["set"]["by"] == "device"
                  and n["set"]["moved_s"] == 3.25 and n["set"]["uncertainty_s"] == 0.012 and n["set"]["boot"] == "boot-1" and n["history"] == [n["set"]]
                  and n["seen"] == {"at": n["set"]["at"], "boot": "boot-1"} and n["off_s"] == 0 and n["restarts"] == 0 and n["rtc_ok"] is True and n["lost"] is None, n)
            check("the clock is now a valid manual one, and the page is given the last settings", o["clock"]["valid"] is True and o["clock"]["set"]["by"] == "device"
                  and o["clock"]["why"] is None and o["clock"]["history"] == n["history"], o["clock"])
            c, o = sc(ok(token=tok))
            check("the same measure is not applied twice", c == 409 and "after this measure" in o["error"] and f.clock == [T0 + 3250000000], (c, o))
            c, o = sc(ok(offset_s=-3600.5, by="typed"))
            n = f.read()
            check("a new measure is: back by an hour, typed from a watch, and the clock is valid at once", c == 200 and f.clock == [T0 + 3250000000 - 3600500000000]
                  and n["set"]["by"] == "typed" and n["set"]["moved_s"] == -3600.5 and n["set"]["at"] == f.clock[0] / 1e9 and len(n["history"]) == 2
                  and n["history"][0]["by"] == "device" and o["clock"]["valid"] is True, (c, o, n))
            f.answer = (1, json.dumps({"ok": False, "error": "a night is running: the clock is not set during a night", "touched": False}))
            tok = token()
            c, o = sc(ok(token=tok))
            check("the root program refuses: told, the note is as it was", c == 500 and "the clock was not set: a night is running" in o["error"]
                  and f.read() == n, (c, o))
            f.answer = None
            c, o = sc(ok(token=tok))
            check("a measure that was tried is not tried again (the answer may have been lost after the clock moved)", c == 409 and "measure again" in o["error"], (c, o))
            for what, said in (("refuses (not authorized)", (127, "Error executing command as another user: Not authorized\n\nThis incident has been reported.\n")),
                               ("refuses (the question was dismissed)", (126, "Error executing command as another user: Request dismissed\n")),
                               ("is not installed", (127, "pkexec: not found"))):
                f.answer = said
                c, o = sc(ok())
                check("pkexec %s: told with its own words and the way out, the note is as it was" % what, c == 500
                      and ("%s (the polkit rule" % said[1].splitlines()[0]) in o["error"] and "incident" not in o["error"] and f.read() == n, (c, o))
            f.answer = (1, json.dumps({"ok": False, "error": "no"}))   # (a program of before the manual mode does not say whether it did something)
            c, o = sc(ok())
            check("a refusal that does not say that nothing was done is not taken for one that did nothing", c == 500
                  and "not known whether the clock was set" in o["error"] and f.read() == dict(n, lost=timesource.UNFINISHED), (c, o))
            f.answer = None
            sc(ok(offset_s=0.0))
            n = f.read()
            for what, gone in (("does not come in time", (124, "timeout after 60s")), ("is not one (it crashed)", (1, "Traceback (most recent call last):\n  ...\n")),
                               ("could not be waited for", (126, "PermissionError: [Errno 1] Operation not permitted"))):
                f.answer = gone
                c, o = sc(ok())
                st = timesource.state(f.etc, note=f.note)
                check("the answer of the root program %s: it is not known whether the clock was set, and the setting of before is over" % what,
                      c == 500 and "not known whether the clock was set" in o["error"] and "polkit" not in o["error"]
                      and f.read() == dict(n, lost=timesource.UNFINISHED) and st["clock"]["valid"] is False and st["clock"]["why"] == timesource.UNFINISHED and st["can_set"] is True, (c, o, st["clock"]))
                f.answer = None
                c, o = sc(ok(offset_s=0.0))
                n = f.read()
                check("... setting it again makes it valid", c == 200 and o["clock"]["valid"] is True and n["lost"] is None, (c, o["clock"]))
            f.fail = ("hwclock",)
            at = f.clock[0]
            c, o = sc(ok(offset_s=0.5))
            check("hwclock fails: the clock is set, the failure is told to the page and kept in the note", c == 200 and o["rtc"] is False and o["rtc_error"] == "it failed"
                  and o["clock"]["rtc_set"] == {"ok": False, "error": "it failed"} and f.clock == [at + 500000000] and f.read()["rtc_ok"] is False, (c, o))
            f.fail = ()
            good, folder = f.read(), os.path.dirname(f.note)
            del f.asked[:]
            os.chmod(folder, 0o500)
            c, o = sc(ok(offset_s=1))
            os.chmod(folder, 0o700)
            if os.geteuid():   # (root writes everywhere)
                check("the note cannot be written: the clock is not set (nothing would say that it was)", c == 500 and "cannot be written" in o["error"]
                      and f.asked == [] and f.clock == [at + 500000000] and f.read() == good, (c, o))
                f.hook = lambda: os.chmod(folder, 0o500)   # (it becomes so while the root program runs)
                c, o = sc(ok(offset_s=1))
                f.hook = None
                os.chmod(folder, 0o700)
                st = timesource.state(f.etc, note=f.note)
                check("the note cannot be written once the clock is set: told, and for MeteorLink the clock is to be set again", c == 500
                      and "still to be set" in o["error"] and f.clock == [at + 1500000000] and f.read() == dict(good, lost=timesource.UNFINISHED)
                      and st["clock"]["valid"] is False, (c, o, f.read()))
            c, o = sc(ok(offset_s=0.0))
            at2 = f.clock[0]
            check("... and it is, once the note can be written", c == 200 and o["clock"]["valid"] is True, (c, o["clock"]))
            f.track = None
            st = timesource.state(f.etc, note=f.note)
            del f.asked[:]
            c, o = sc(ok())
            f.track = NOT_SYNC
            check("chrony says what it follows and not whether the clock is synchronized: the clock is not set, try again", st["can_set"] is False
                  and st["why_not_set"] == timesource.MUTE and c == 409 and o["error"] == timesource.MUTE and f.asked == [] and f.clock == [at2], (c, o))
            for what, down, can in (("does not answer in time", (124, "timeout after 5s"), False), ("is not running", (1, "506 Cannot talk to daemon\n"), True),
                                    ("is not installed any more", (127, "chronyc: not found"), True)):
                f.down = down
                st = timesource.state(f.etc, note=f.note)
                f.down = None
                check("chrony %s: the clock %s be set" % (what, "can" if can else "cannot"), st["can_set"] is can
                      and st["why_not_set"] == (None if can else timesource.MUTE) and st["chrony"] is False, (st["can_set"], st["why_not_set"]))
            f.sources = FOLLOWED
            st = timesource.state(f.etc, note=f.note)
            del f.asked[:]
            c, o = sc(ok())
            check("chrony follows a source although manual is chosen: the page is told that the clock is not to be trusted nor set, and why",
                  st["clock"]["valid"] is False and "192.0.2.7" in st["clock"]["why"] and st["can_set"] is False and st["why_not_set"] == st["clock"]["why"]
                  and st["mode"] == "manual", (st["clock"], st["why_not_set"]))
            check("... and setting it is refused before the root program is asked", c == 409 and "192.0.2.7" in o["error"] and f.asked == []
                  and f.clock == [at2], (c, o))
            for what, n2 in (("never set", None), ("lost", dict(f.read(), lost="it went back"))):
                kept = open(f.note).read()
                if n2 is None:
                    os.remove(f.note)
                else:
                    timesource.write_note(n2, f.note)
                st2 = timesource.state(f.etc, note=f.note)
                c2, o2 = sc(ok())
                with open(f.note, "w") as fo:
                    fo.write(kept)
                check("... with a clock %s too: the reason told is the source followed, not 'set the time'" % what, st2["can_set"] is False
                      and "192.0.2.7" in st2["why_not_set"] and "Choose Manual again" in st2["why_not_set"] and c2 == 409 and o2["error"] == st2["why_not_set"], (st2["why_not_set"], c2, o2))
            f.seen = WATCHED   # (chrony starts following it between the look of the server and the one of the root program)
            c, o = sc(ok())
            check("... and by the root program when the server did not see it", c == 500 and "the clock was not set: chrony follows a source (192.0.2.7)" in o["error"]
                  and f.asked == [["settime", "+3.250000"]] and f.clock == [at2], (c, o))
            f.sources, f.seen = WATCHED, None
            os.makedirs(dhcp)
            with open(os.path.join(dhcp, "usb0.sources"), "w") as fo:
                fo.write("server 172.20.10.1 iburst\n")
            st = timesource.state(f.etc, note=f.note)
            c, o = sc(ok())
            check("a server given by the network could be followed: the page is told before asking, the root program is not asked",
                  st["can_set"] is False and st["why_not_set"] == timesource.DHCP_FREE and c == 409 and o["error"] == timesource.DHCP_FREE, (c, o, st["why_not_set"]))
            held = timesource.CHANGE["lock"].acquire(blocking=False)
            c, o = sc(ok())
            timesource.CHANGE["lock"].release()
            check("one change at a time", held and c == 409 and "in progress" in o["error"], (c, o))
        finally:
            f.close()
    with tempfile.TemporaryDirectory() as tmp:
        f = Fake(tmp)
        try:
            def ch(mode, servers=None):
                f.fresh()
                return timesource.change({"mode": mode, "servers": servers}, note=f.note, etc=f.etc)
            sc = lambda off=0.1: timesource.set_clock({"offset_s": off, "uncertainty_s": 0.01, "by": "device", "token": token()}, note=f.note, etc=f.etc)   # noqa: E731
            state = lambda: timesource.state(f.etc, note=f.note)   # noqa: E731
            f.track = track("7F7F0101", "", "Normal")
            c, o = ch("manual")
            check("manual chosen while chrony follows nothing but its own clock ('local'): no setting is noted, and the clock can be set",
                  c == 200 and not os.path.exists(f.note) and o["clock"]["valid"] is False and o["clock"]["why"] == timesource.NEVER_SET
                  and o["can_set"] is True, (c, o["clock"]))
            ch("gps")
            f.track = track("C0A80101", "192.168.1.1", "Normal")
            before = time.time()
            timesource.KEEP.update(mono=time.monotonic(), ok=True)
            c, o = ch("manual")
            n = f.read()
            check("... the hardware clock is to be set from it at the next look, not an hour later", timesource.KEEP["mono"] is None)
            check("manual chosen while chrony is synchronized: the clock is noted as set by chrony, then", c == 200 and n["set"]["by"] == "chrony"
                  and n["set"]["source"] == "192.168.1.1" and before <= n["set"]["at"] <= time.time() and n["set"]["moved_s"] is None
                  and abs(n["set"]["uncertainty_s"] - (0.0002 + 0.004 + 0.006)) < 1e-12 and o["clock"]["valid"] is True and n["rtc_ok"] is None, (c, o, n))
            check("... and no clock was moved", f.clock == [T0] and HWCLOCK not in f.calls)
            c, o = ch("manual")
            check("manual chosen again (it already was, chrony says nothing of the clock): the note is left as it is", c == 200 and f.read() == n
                  and o["restarted"] is False, (c, f.read()))
            c, o = ch("internet")
            check("a source chosen again: what was set by hand is over, the note says so", c == 200 and o["clock"]["manual"] is False
                  and o["clock"]["valid"] is None and o["clock"]["set"]["by"] == "chrony" and o["can_set"] is False
                  and f.read()["lost"] == timesource.LEFT_MANUAL, (o["clock"], f.read()))
            c, o = ch("manual")
            check("back to manual while chrony is not synchronized: the clock is to be set", c == 200 and o["clock"]["valid"] is False
                  and o["clock"]["why"] == timesource.LEFT_MANUAL and o["can_set"] is True, (c, o["clock"]))
            c, o = sc()
            check("... and setting it makes it valid again", c == 200 and o["clock"]["valid"] is True and f.read()["lost"] is None, (c, o["clock"]))
            ch("internet")
            f.track = track("C0A80101", "192.168.1.1", "Normal")
            c, o = ch("manual")
            check("back to manual while chrony is synchronized: the clock is as chrony left it, valid", c == 200 and o["clock"]["valid"] is True
                  and f.read()["set"]["by"] == "chrony" and f.read()["lost"] is None, (c, o["clock"]))
            c, o = sc()
            hand = f.read()
            check("set by hand in manual mode: valid", c == 200 and hand["set"]["by"] == "device" and o["clock"]["valid"] is True, (c, o["clock"]))
            c, o = ch("manual", ["ntp.example.org"])
            check("Manual chosen again with other servers to watch, chrony saying nothing of the clock: the setting stands", c == 200
                  and o["changed"] == ["etc/chrony/sources.d/meteorlink.sources"]
                  and f.read() == hand and o["clock"]["valid"] is True, (c, o["changed"], f.read()))
            # chrony follows nothing and still says the clock is synchronized to the last source it had (a source of its
            # own that went away, or it was not restarted)
            f.track = track("C0000207", "192.0.2.7", "Normal")
            st = state()
            del f.asked[:]
            c, o = sc()
            check("chrony still says the clock is synchronized: the clock set by hand is not to be trusted, nor set, and the way out is told",
                  st["clock"]["valid"] is False and "still goes by a source (192.0.2.7)" in st["clock"]["why"] and "Choose Manual again" in st["clock"]["why"]
                  and st["can_set"] is False and st["why_not_set"] == st["clock"]["why"] and c == 409 and o["error"] == st["clock"]["why"]
                  and f.asked == [] and f.read() == hand, (st["clock"], c, o))
            c, o = ch("manual", ["ntp.example.org"])
            n = f.read()
            check("... Manual chosen again: chrony is restarted, the clock is noted as chrony left it (no file changed)", c == 200 and o["restarted"] is True
                  and o["changed"] == [] and n["set"]["by"] == "chrony" and n["set"]["source"] == "192.0.2.7" and n["history"][-2] == hand["set"]
                  and o["clock"]["valid"] is True and o["can_set"] is True, (c, o["clock"], n))
            sc()
            hand = f.read()
            # a server given by a network appears, chrony follows it
            os.makedirs(f.dhcp)
            with open(os.path.join(f.dhcp, "usb0.sources"), "w") as fo:
                fo.write("server 192.0.2.7 iburst\n")
            f.sources, f.track = FOLLOWED, track("C0000207", "192.0.2.7", "Normal")
            st = state()
            c, o = ch("manual", ["ntp.example.org"])
            n = f.read()
            f.sources = WATCHED
            check("a server given by a network is followed: Manual again makes it only watched (a file changes), and the clock is noted as chrony left it",
                  st["can_set"] is False and st["clock"]["valid"] is False and c == 200 and o["changed"] == ["run/chrony-dhcp/usb0.sources"]
                  and o["restarted"] is True and n["set"]["by"] == "chrony" and len(n["history"]) == len(hand["history"]) + 1, (c, o["changed"], n))
            sc()
            hand = f.read()
            f.sources = FOLLOWED   # (a source of chrony's own is followed, and chrony does not say what it makes of the clock)
            c, o = ch("manual", ["ntp.example.org"])
            f.sources = WATCHED
            check("a source was followed and chrony says nothing of the clock: what was set by hand before is over", c == 200 and o["restarted"] is True
                  and f.read() == dict(hand, lost=timesource.LEFT_MANUAL) and state()["clock"]["why"] == timesource.LEFT_MANUAL, (c, f.read()))
            sc()
            helper(tmp, "set", "gps", "ubuntu")   # the source is changed without this page (the install step, a shell)
            c, o = ch("manual")
            check("a source was chosen without the page, then Manual here: what was set before is over all the same", c == 200
                  and o["clock"]["valid"] is False and o["clock"]["why"] == timesource.LEFT_MANUAL and f.read()["lost"] == timesource.LEFT_MANUAL, (c, o["clock"]))
            # Manual again while chrony goes by a source that is not seen from the server (it did not answer it in time)
            for what, servers in (("no file changes", None), ("other servers are given too", ["other.example.org"])):
                ch("manual", ["ntp.example.org"])
                sc()
                hand = f.read()
                f.sources, f.seen, f.track = FOLLOWED, WATCHED, None
                c, o = ch("manual", servers or ["ntp.example.org"])
                f.sources, f.seen, f.track = WATCHED, None, NOT_SYNC
                check("Manual again, chrony follows a source only the root program sees (%s): what was set by hand is over" % what, c == 200
                      and o["restarted"] is True and bool(o["changed"]) is bool(servers) and f.read() == dict(hand, lost=timesource.LEFT_MANUAL), (c, o["changed"], f.read()))
            ch("manual", ["ntp.example.org"])
            sc()
            hand = f.read()
            f.answer = (124, "timeout after 120s")
            c, o = ch("manual", ["other.example.org"])
            check("Manual again and the answer of the root program does not come: it is not known what chrony went by, over", c == 500
                  and f.read() == dict(hand, lost=timesource.LEFT_MANUAL), (c, f.read()))
            f.answer = None
            sc()
            hand = f.read()
            f.answer = (1, json.dumps({"ok": False, "error": "no", "touched": False}))
            c, o = ch("manual", ["other.example.org"])
            check("Manual again and the root program refuses without doing anything: the setting stands", c == 500 and f.read() == hand, (c, f.read()))
            f.answer = (0, json.dumps({"ok": True, "mode": "manual", "servers": ["other.example.org"], "changed": ["x"], "restarted": True}))
            c, o = ch("manual", ["other.example.org"])
            f.answer = None
            check("Manual again and a root program that does not say what chrony went by: not taken for 'no source'", c == 200
                  and f.read() == dict(hand, lost=timesource.LEFT_MANUAL), (c, f.read()))
            sc()
            # the root program fails in a change of the source
            sc()
            hand, folder = f.read(), os.path.dirname(f.note)
            refuses = lambda touched: (1, json.dumps({"ok": False, "error": "no", "touched": touched}))   # noqa: E731
            f.answer = refuses(False)
            c, o = ch("gps")
            check("a source is asked and the root program refuses without doing anything: the clock set by hand stands", c == 500
                  and f.read() == hand and state()["clock"]["valid"] is True, (c, f.read()))
            f.answer = refuses(True)
            c, o = ch("gps")
            check("... it refuses after chrony was asked to restart with a source (the files are put back): chrony may have moved the clock, "
                  "what was set by hand is over", c == 500 and f.read() == dict(hand, lost=timesource.LEFT_MANUAL) and state()["mode"] == "manual"
                  and state()["clock"]["valid"] is False, (c, f.read()))
            f.answer = None
            sc()
            hand = f.read()
            f.answer = (124, "timeout after 120s")
            c, o = ch("gps")
            check("... its answer does not come: over too", c == 500 and f.read() == dict(hand, lost=timesource.LEFT_MANUAL), (c, f.read()))
            f.answer = None
            sc()
            hand = f.read()
            f.track, f.answer = track("C0000207", "192.0.2.7", "Normal"), refuses(False)
            c, o = ch("manual", ["ntp.example.org"])
            check("Manual is asked again while chrony says the clock is synchronized, and the root program refuses: chrony went by a source, "
                  "what was set by hand is over whatever comes of the change", c == 500 and f.read() == dict(hand, lost=timesource.LEFT_MANUAL), (c, f.read()))
            f.answer = None
            c, o = ch("manual", ["ntp.example.org"])
            check("... and asked once more with success: the clock is noted as chrony left it", c == 200 and f.read()["set"]["by"] == "chrony"
                  and o["clock"]["valid"] is True, (c, o["clock"]))
            sc()
            hand = f.read()
            if os.geteuid():   # (root writes everywhere)
                del f.asked[:]
                os.chmod(folder, 0o500)
                c, o = ch("gps")
                c2, o2 = sc()
                os.chmod(folder, 0o700)
                check("the note cannot be written: the source is not changed (nothing would say that the clock set by hand is over)", c == 500
                      and "cannot be written" in o["error"] and f.asked == [] and f.read() == hand and state()["mode"] == "manual", (c, o))
                check("... nor is the clock set", c2 == 500 and "cannot be written" in o2["error"] and f.asked == [], (c2, o2))
            ch("manual", ["ntp.example.org"])
            c, o = timesource.change({"mode": "gps", "servers": None}, note=f.note, etc=f.etc)
            check("two changes of the source in a row: the second waits", c == 429, (c, o))
            c, o = timesource.change({"mode": "auto"})
            check("a mode that does not exist is refused", c == 400 and "manual" in o["error"], (c, o))
        finally:
            f.close()
    saved = timesource._run
    try:
        timesource._run = lambda cmd, timeout=10: (0, "B97DBE7B,185.125.190.123,3,1798311486.270331145,-0.000205601,0.000029164,0.000256310,-9.840,0.003,0.190,0.012345678,0.000987654,64.8,Normal\n")
        t = timesource.tracking()
        check("what chrony says of the clock, as numbers", t and t["ref_name"] == "185.125.190.123" and t["stratum"] == 3.0 and t["system_offset_s"] == -0.000205601
              and t["root_delay_s"] == 0.012345678 and t["leap_status"] == "Normal" and len(t) == 14, t)
        timesource._run = lambda cmd, timeout=10: (1, "506 Cannot talk to daemon\n")
        check("chrony does not answer: nothing", timesource.tracking() is None)
        timesource._run = lambda cmd, timeout=10: (0, "a,b,c\n")
        check("an answer of another shape: nothing", timesource.tracking() is None)
    finally:
        timesource._run = saved
    with tempfile.TemporaryDirectory() as tmp:
        a = os.path.join(tmp, "a")
        check("a root program that cannot be read: its level is not known", timesource.helper_level(a) is None)
        open(a, "w").write("#!/usr/bin/python3 -I\nSYSTEMCTL_TIMEOUT = 30\n")
        check("a root program of before the levels: level 1", timesource.helper_level(a) == 1)
        open(a, "w").write("#!/usr/bin/python3 -I\nSYSTEMCTL_TIMEOUT = 30\nLEVEL = 37   # more\n")
        check("its level is read again when the file changes", timesource.helper_level(a) == 37)


def test_trust():
    print("can the clock be trusted: the one answer of the night runner, the scheduler, the checks before a night and Monitor")
    with tempfile.TemporaryDirectory() as tmp:
        manual, gps = tree(os.path.join(tmp, "m"), gps=GPS.replace("delay 0.2", "delay 0.2 noselect")), tree(os.path.join(tmp, "g"))
        none, note, boot = os.path.join(tmp, "no chrony here"), os.path.join(tmp, "note.json"), timesource.boot_id()
        T = lambda synced, etc, **kw: timesource.trust(synced, etc, note, **kw)   # noqa: E731
        check("the three machines of this test: manual, the GPS followed, no file of chrony",
              [timesource.config(e)["mode"] for e in (manual, gps, none)] == ["manual", "gps", "none"])
        for etc, mode in ((gps, "gps"), (none, "none")):
            check("a source is followed (%s): good when chrony says the clock is synchronized, and by it" % mode,
                  T(True, etc) == {"good": True, "by": "chrony", "why": None, "mode": mode, "manual": None}, T(True, etc))
            check("... not good when it says it is not; not known when nothing says", T(False, etc) == {"good": False, "by": None, "why": timesource.NOT_SYNCED,
                  "mode": mode, "manual": None} and T(None, etc) == {"good": None, "by": None, "why": timesource.SILENT, "mode": mode, "manual": None}, T(None, etc))
            check("... a chrony that goes by its own clock is taken at its word there, as before", T(True, etc, local=True)["by"] == "chrony")
        t = T(False, manual)
        check("manual, never set: not good, and why; nothing of the watch of the note leaks", t["good"] is False and t["by"] is None
              and t["why"] == timesource.NEVER_SET and t["mode"] == "manual" and t["manual"]["valid"] is False and "lose" not in t["manual"], t)
        e = {"at": time.time() - 3600, "by": "typed", "moved_s": -2.0, "uncertainty_s": 0.5, "boot": boot}
        timesource.write_note(timesource.new_setting({}, e, True), note)
        t = T(False, manual)
        check("manual, set an hour ago: good, by hand, with the setting and its age", t["good"] is True and t["by"] == "manual" and t["why"] is None
              and t["manual"]["valid"] is True and t["manual"]["set"] == e and 3590 < t["manual"]["age_s"] < 3700, t)
        check("... the same when chrony does not answer or is not there (nothing undoes a clock set by hand)", T(None, manual)["by"] == "manual")
        check("... and when chrony goes by its own clock ('local' in chrony.conf): that is no source", T(True, manual, local=True)["by"] == "manual"
              and T(True, manual, local=True)["manual"]["valid"] is True)
        t = T(True, manual)
        check("manual, yet chrony says the clock is synchronized: good, by chrony; the setting by hand does not stand",
              t["good"] is True and t["by"] == "chrony" and t["manual"]["valid"] is False and "still goes by a source" in t["manual"]["why"], t)
        t = T(False, manual, followed="192.0.2.7")
        check("manual, chrony has selected a source and does not say synchronized yet: not good, the source is named",
              t["good"] is False and t["by"] is None and "192.0.2.7" in t["why"], t)
        n = timesource.read_note(note)
        timesource.write_note(dict(n, lost="gone: set the time"), note)
        check("a clock noted as lost: not good, with the reason noted", T(False, manual)["good"] is False and T(False, manual)["why"] == "gone: set the time"
              and T(None, manual)["good"] is False)
        check("... which a chrony that synchronizes it does not need", T(True, manual)["good"] is True)
        timesource.write_note(dict(n, seen={"at": time.time() + 3600, "boot": boot}), note)
        check("a clock before the last time it was seen: not good, it went back in time", T(False, manual)["good"] is False
              and "went back in time" in T(False, manual)["why"], T(False, manual))
        with open(note, "w") as f:
            f.write("{")
        check("a damaged note is no setting", T(False, manual)["why"] == timesource.NEVER_SET)
        check("the mode the caller has read is taken, the files are not read again", T(False, gps, mode="manual")["mode"] == "manual"
              and T(False, manual, mode="gps")["manual"] is None)
    text = ("^,?,192.0.2.9,2,6,377,12,0.300000000,0.300000000,0.050000000\n^,?,192.0.2.7,2,6,377,12,-1.250000000,-1.250000000,0.004000000\n"
            "#,?,GPS,0,4,0,4294967295,0.000000000,0.000000000,0.000000000\n^,*,192.0.2.1,2,6,377,5,0.001000000,0.001000000,0.000100000\n"
            "^,+,192.0.2.2,2,6,377,5,0.001000000,0.001000000,0.000200000\n^,x,192.0.2.3,2,6,377,5,9.000000000,9.000000000,0.000010000\n"
            "^,-,192.0.2.4,2,6,377,5,0.002000000,0.002000000,0.000020000\nrubbish\n")
    w = timesource.watched(text)
    check("the best source that is only watched: the one that answers with the smallest error; never one chrony follows, combines or rejects",
          w == {"name": "192.0.2.7", "kind": "ntp", "offset_s": -1.25, "error_s": 0.004}, w)
    check("... none when none answers", timesource.watched("") is None and timesource.watched("#,?,GPS,0,4,0,-,0.0,0.0,0.0\n") is None
          and timesource.watched("^,*,192.0.2.1,2,6,377,5,0.001,0.001,0.0001\n") is None)
    check("a watched source sees the clock too far: its own error is taken off", timesource.far_off(w) is True
          and timesource.far_off(dict(w, offset_s=1.2, error_s=0.5)) is False and timesource.far_off(dict(w, offset_s=0.9)) is False
          and timesource.far_off(None) is False)
    check("a duration in a few words", [timesource.span(x) for x in (45, 600, -600, 7200, 3 * 86400)] == ["45 s", "10 min", "10 min", "2 h", "3 days"])
    h = [timesource.how_set(dict(at=1798311501.0, by=by, **kw)) for by, kw in (("device", {"uncertainty_s": 0.0123}), ("typed", {"uncertainty_s": 0.502}),
                                                                           ("chrony", {"source": "GPS", "uncertainty_s": 0.1}), ("chrony", {}))]
    check("a setting in a few words: when, how, how sure", h == ["2026-12-26 18:58:21 UTC, from the clock of a device, to within 0.0123 s of that device",
          "2026-12-26 18:58:21 UTC, typed from a watch, to within 0.502 s of that watch", "2026-12-26 18:58:21 UTC, as chrony left it (it followed GPS), to within 0.1 s",
          "2026-12-26 18:58:21 UTC, as chrony left it"], h)
    e = {"at": 1798311501.0, "by": "typed", "uncertainty_s": 0.5}
    m = {"valid": True, "why": None, "set": e, "age_s": 7300.0, "old": False, "watched": None, "rtc_ok": True}
    check("Monitor, a clock set by hand that can be trusted: nothing said", timesource.hand_alerts(m) == [] and timesource.hand_alerts(m, True) == []
          and timesource.hand_alerts(dict(m, watched=dict(w, offset_s=0.4), rtc_ok=None)) == [])
    a = timesource.hand_alerts(dict(m, valid=False, why=timesource.NEVER_SET, old=True, rtc_ok=False, watched=w))
    check("... one that cannot: one error with the reason, and nothing else", len(a) == 1 and a[0][0] == "error" and a[0][2] == "clock|manual"
          and timesource.NEVER_SET in a[0][1] and "A night is running" not in a[0][1], a)
    a = timesource.hand_alerts(dict(m, valid=False, why=timesource.NEVER_SET), True)
    check("... during a night: its times cannot be trusted", a[0][0] == "error" and "A night is running: its times cannot be trusted" in a[0][1], a)
    a = timesource.hand_alerts(dict(m, old=True, age_s=9 * 86400.0, watched=w, rtc_ok=False))
    check("... set long ago, seen far by a watched source, a hardware clock that could not be set: three warnings",
          [(x[0], x[2]) for x in a] == [("warn", "clock|manual-old"), ("warn", "clock|manual-off"), ("warn", "clock|manual-rtc")]
          and "9 days ago" in a[0][1] and "is 1.2 s behind 192.0.2.7" in a[1][1] and "not during a night" not in a[1][1], a)
    a = timesource.hand_alerts(dict(m, watched=dict(w, offset_s=4.0)), True)
    check("... ahead, during a night: said so", "is 4.0 s ahead of 192.0.2.7" in a[0][1] and "not during a night" in a[0][1], a)
    check("before a night, a clock set by hand that can be trusted: ok, when and how it was set", timesource.hand_check(m) == (
        "ok", "manual time source: set 2 h ago (2026-12-26 18:58:21 UTC, typed from a watch, to within 0.5 s of that watch)"), timesource.hand_check(m))
    c = [timesource.hand_check(dict(m, old=True)), timesource.hand_check(dict(m, watched=w)), timesource.hand_check(m, gps_here=True),
         timesource.hand_check(dict(m, old=True, watched=w), gps_here=True)]
    check("... a warning when it is old, seen far, or a GPS could be followed (said only when nothing else is)", [x[0] for x in c] == ["warn"] * 4
          and "a clock set by hand drifts" in c[0][1] and "192.0.2.7, only watched, sees it 1.2 s away" in c[1][1] and "a GPS is set up" in c[2][1]
          and "a GPS is set up" not in c[3][1] and "drifts" in c[3][1] and "1.2 s away" in c[3][1], c)
    check("... an error when it cannot be trusted, a warning with a simulated camera",
          timesource.hand_check(dict(m, valid=False, why=timesource.NEVER_SET)) == ("error", "manual time source: " + timesource.NEVER_SET)
          and timesource.hand_check(dict(m, valid=False, why=timesource.NEVER_SET), simulated=True) == (
              "warn", "manual time source: %s (a simulated camera: not needed)" % timesource.NEVER_SET))
    with tempfile.TemporaryDirectory() as tmp:
        rtc = os.path.join(tmp, "rtc")
        check("no hardware clock: nothing says whether it has a battery", timesource.rtc_battery(rtc) is None)
        os.makedirs(os.path.join(rtc, "rtc0"))
        check("a hardware clock that does not tell the voltage of its battery, as most: not known", timesource.rtc_battery(rtc) is None)
        for text, want in (("10256\n", False), ("3012345\n", True), ("junk", None), ("", None)):
            with open(os.path.join(rtc, "rtc0", "battery_voltage"), "w") as f:
                f.write(text)
            check("the battery of the hardware clock reads %r: %s" % (text, {True: "a battery", False: "no battery", None: "not known"}[want]),
                  timesource.rtc_battery(rtc) is want)
        with open(os.path.join(rtc, "rtc0", "battery_voltage"), "w") as f:
            f.write("9401\n")
        os.makedirs(os.path.join(rtc, "rtc1"))
        with open(os.path.join(rtc, "rtc1", "battery_voltage"), "w") as f:
            f.write("2950000\n")
        check("two hardware clocks, one with a battery: a battery", timesource.rtc_battery(rtc) is True)


def test_lost():
    print("a clock set by hand found wrong by a night runner: said beside the note, lost for everybody until it is set again")
    with tempfile.TemporaryDirectory() as tmp:
        path, boot = os.path.join(tmp, "state", "manual_time.json"), timesource.boot_id()
        check("no note: nothing to say", timesource.say_lost("behind", path) is False and not os.path.exists(path + timesource.LOST))
        e = {"at": time.time() - 3600, "by": "device", "moved_s": 3.5, "uncertainty_s": 0.01, "boot": boot}
        timesource.write_note(timesource.new_setting({}, e, True), path)
        before = open(path).read()
        check("a clock that can be trusted", timesource.manual_clock("manual", timesource.read_note(path))["valid"] is True)
        check("a night runner says it lost: written beside the note, which is not touched", timesource.say_lost("behind the night: set the time", path) is True
              and open(path).read() == before and sorted(os.listdir(os.path.dirname(path))) == ["manual_time.json", "manual_time.json" + timesource.LOST])
        n = timesource.read_note(path)
        c = timesource.manual_clock("manual", n)
        check("... read as lost, with the reason: the clock cannot be trusted any more", n["lost"] == "behind the night: set the time"
              and c["valid"] is False and c["why"] == "behind the night: set the time" and c["lose"] is False, (n, c))
        check("... said once: the first reason stays", timesource.say_lost("another reason", path) is True
              and timesource.read_note(path)["lost"] == "behind the night: set the time")
        timesource.write_note(dict(n, lost=None, seen={"at": time.time(), "boot": boot}), path)   # (the dashboard writes the note it read)
        check("... what the dashboard writes of the note does not undo it", timesource.read_note(path)["lost"] == "behind the night: set the time")
        timesource.write_note(dict(timesource.read_note(path), lost="the reason of the dashboard"), path)
        check("... the reason the note holds comes first", timesource.read_note(path)["lost"] == "the reason of the dashboard")
        old = open(path + timesource.LOST).read()
        with open(path + timesource.LOST, "w") as f:   # (what was said of another setting)
            f.write(old.replace(repr(e["at"]), repr(e["at"] + 1.0)))
        check("... what was said of another setting says nothing of this one", old != open(path + timesource.LOST).read()
              and timesource.read_note(path)["lost"] == "the reason of the dashboard" and timesource._said_lost(path, e) is None)
        with open(path + timesource.LOST, "w") as f:
            f.write(old)
        timesource.write_note(timesource.new_setting(timesource.read_note(path), dict(e, at=time.time())), path)
        n = timesource.read_note(path)
        check("the clock is set again: what was said of the setting of before does not hold, and is removed", n["lost"] is None
              and timesource.manual_clock("manual", n)["valid"] is True and os.listdir(os.path.dirname(path)) == ["manual_time.json"], n)
        for bad in ("", "{", "[]", '{"set_at": "x", "why": "w"}', '{"set_at": %r, "why": 5}' % n["set"]["at"], '{"set_at": %r}' % n["set"]["at"],
                    '{"set_at": true, "why": "w"}', "[" * 100000):
            with open(path + timesource.LOST, "w") as f:
                f.write(bad)
            check("a damaged word beside the note says nothing: %r" % bad[:30], timesource.read_note(path)["lost"] is None)
        os.remove(path + timesource.LOST)
        with open(path, "w") as f:
            f.write('{"set": {"at": 17')
        check("a damaged note is no note, also for who asks whether it can be read", timesource.read_note(path) == {} and timesource.read_note(path, strict=True) == {})
        os.remove(path)
        check("no note is no note", timesource.read_note(path, strict=True) == {})
        os.mkdir(path)   # (a file that is there and cannot be read)
        try:
            timesource.read_note(path, strict=True)
            raised = False
        except OSError:
            raised = True
        check("a note that is there and cannot be read: {} as a rule, said to who asks", raised and timesource.read_note(path) == {})
        os.rmdir(path)
        timesource.write_note(timesource.new_setting({}, e, True), path)
        os.chmod(os.path.dirname(path), 0o500)
        try:
            check("it cannot be written: said so", timesource.say_lost("behind", path) is (os.geteuid() == 0))
        finally:
            os.chmod(os.path.dirname(path), 0o700)


def test_tick():
    print("the watch of a clock set by hand: the time seen, the hardware clock, a clock found wrong")
    with tempfile.TemporaryDirectory() as tmp:
        f = Fake(tmp)
        try:
            tick = lambda now, mono, uptime=1e6: timesource.tick(f.etc, f.note, now, mono, uptime)   # noqa: E731
            c = tick(5000.0, 100.0)
            check("the GPS is followed: nothing is noted, the hardware clock is left to chrony", c["manual"] is False and not os.path.exists(f.note) and f.asked == [], c)
            helper(tmp, "set", "manual", "ubuntu")
            c = tick(5000.0, 100.0)
            check("manual and never set: nothing is noted nor copied", c["valid"] is False and not os.path.exists(f.note) and f.asked == [], c)
            e = {"at": 5000.0, "by": "device", "moved_s": 1.0, "uncertainty_s": 0.01, "boot": "boot-1"}
            timesource.write_note(timesource.new_setting({}, e), f.note)
            c = tick(5060.0, 160.0)
            check("valid: the hardware clock is set from the clock at the first look", c["valid"] is True and f.asked == [["keeprtc"]] and f.calls == [SOURCES, HWCLOCK]
                  and timesource.KEEP["ok"] is True and timesource.KEEP["error"] is None, (c, f.asked, timesource.KEEP))
            check("... which is kept in the note; the time seen is not noted again so soon", f.read()["seen"] == {"at": 5000.0, "boot": "boot-1"}
                  and f.read()["rtc_ok"] is True, f.read())
            tick(5000.0 + timesource.FLOOR_S - 1, 700.0)
            check("... nor just before %d min" % (timesource.FLOOR_S // 60), f.read()["seen"]["at"] == 5000.0 and f.asked == [["keeprtc"]])
            tick(5000.0 + timesource.FLOOR_S, 701.0)
            check("after %d min the time seen is noted" % (timesource.FLOOR_S // 60), f.read()["seen"] == {"at": 5000.0 + timesource.FLOOR_S, "boot": "boot-1"}
                  and f.read()["set"] == e)
            tick(8000.0, 160.0 + timesource.RTC_S - 1)
            check("the hardware clock is not set again before an hour", f.asked == [["keeprtc"]])
            tick(8700.0, 160.0 + timesource.RTC_S)
            check("... and is after an hour", f.asked == [["keeprtc"]] * 2)
            timesource.boot_id = lambda path=None: "boot-2"
            c = tick(20000.0, 4000.0, uptime=40.0)
            n = f.read()
            check("after a restart of the machine: noted at once, with how long it was off", c["valid"] is True and n["seen"] == {"at": 20000.0, "boot": "boot-2"}
                  and n["restarts"] == 1 and abs(n["off_s"] - (20000.0 - 40.0 - 8700.0)) < 1e-6, n)
            tick(20060.0, 4060.0, uptime=100.0)
            check("the same run of the machine is counted once", f.read()["restarts"] == 1 and f.read()["off_s"] == n["off_s"])
            f.fail = ("hwclock",)
            asked = len(f.asked)
            tick(20100.0, 20000.0)
            check("hwclock fails: kept in mind for the page, and in the note", timesource.KEEP["ok"] is False and "it failed" in timesource.KEEP["error"]
                  and timesource.state(f.etc, note=f.note)["clock"]["rtc_set"]["ok"] is False and f.read()["rtc_ok"] is False and len(f.asked) == asked + 1, timesource.KEEP)
            tick(20110.0, 20000.0 + timesource.RTC_RETRY_S - 1)
            check("... not tried again at every look", len(f.asked) == asked + 1)
            f.fail = ()
            tick(20120.0, 20000.0 + timesource.RTC_RETRY_S)
            check("... but tried again after %d min, not an hour" % (timesource.RTC_RETRY_S // 60), timesource.KEEP["ok"] is True and timesource.KEEP["error"] is None
                  and len(f.asked) == asked + 2 and f.read()["rtc_ok"] is True, (timesource.KEEP, f.asked))
            asked = len(f.asked)
            timesource.rtc_there = lambda rtc_dir=None: False
            tick(20130.0, 90000.0)
            check("a machine without a hardware clock: the root program is not asked", len(f.asked) == asked)
            timesource.rtc_there = lambda rtc_dir=None: True
            f.install("#!/usr/bin/python3 -I\n")
            tick(20140.0, 90010.0)
            check("a root program installed before the manual mode: not asked", len(f.asked) == asked)
            f.install(open(HELPER).read())
            os.chmod(os.path.dirname(f.note), 0o500)
            c = tick(30000.0, 90020.0)
            os.chmod(os.path.dirname(f.note), 0o700)
            if os.geteuid():
                check("the time seen cannot be noted: the watch goes on", c["valid"] is True and f.read()["seen"]["at"] == 20000.0 and len(f.asked) == asked + 1, (c, f.asked))
            tick(30000.0, 90030.0)
            n = f.read()
            c = tick(29000.0, 90040.0)
            lost = f.read()
            check("the clock went back before the last time seen: not valid, and noted as lost", c["valid"] is False and "went back" in c["why"]
                  and lost["lost"] == c["why"] and lost["seen"] == n["seen"] and lost["set"] == n["set"], (c, lost))
            asked = len(f.asked)
            c = tick(31000.0, 99999.0)
            check("... it stays lost once it has run past that time: neither noted as seen nor copied to the hardware clock",
                  c["valid"] is False and c["why"] == lost["lost"] and f.read() == lost and len(f.asked) == asked, (c, f.read()))
            timesource.write_note(timesource.new_setting(lost, dict(e, at=31000.0, boot="boot-2"), True), f.note)
            check("... until it is set again", tick(31010.0, 100000.0)["valid"] is True and f.read()["lost"] is None)
            newer = dict(e, at=31020.0, boot="boot-2", by="typed")
            f.hook = lambda: timesource.write_note(timesource.new_setting(f.read(), newer, False), f.note)   # (hwclock failed in that setting)
            timesource.KEEP.update(mono=None, ok=None, error=None, said=None)
            c = tick(31015.0, 200000.0)
            f.hook = None
            check("the clock is set while the watch has the hardware clock set: what that setting found is kept, not what the watch found before it",
                  f.asked[-1] == ["keeprtc"] and f.read()["set"] == newer and f.read()["rtc_ok"] is False and timesource.KEEP["mono"] is None, (f.read(), timesource.KEEP))
            helper(tmp, "set", "gps", "ubuntu")   # a source is chosen without the page
            good = f.read()
            with timesource.CHANGE["lock"]:   # (a change of the source in progress: it may fail, and the files be put back)
                c = tick(31050.0, 200050.0)
            check("a source is found chosen while a change is in progress: nothing is concluded yet", c["manual"] is False and f.read() == good, f.read())
            real = timesource.config
            timesource.config = lambda etc=f.etc, *a, **k: dict(real(etc), mode="none")
            c = tick(31060.0, 200060.0)
            timesource.config = real
            check("no source is found at all (files that cannot be read for a moment?): nothing is concluded", c["manual"] is False and f.read() == good, f.read())
            c = tick(31100.0, 200100.0)
            check("a source is chosen, however it was: what was set by hand is over, and noted so", c["manual"] is False
                  and f.read()["lost"] == timesource.LEFT_MANUAL, (c, f.read()))
            helper(tmp, "set", "manual", "ubuntu")
            c = tick(31200.0, 200200.0)
            check("... and stays over back in manual", c["valid"] is False and c["why"] == timesource.LEFT_MANUAL, c)
            timesource.write_note(timesource.new_setting({}, dict(e, at=31000.0, boot="boot-2"), True), f.note)
            timesource.boot_id = lambda path=None: "boot-3"
            c = tick(40000.0, 50.0, uptime=9500.0)
            check("after a restart the machine started before the last time seen, and has run past it since: lost", c["valid"] is False
                  and "the machine started at" in f.read()["lost"], (c, f.read()))
            timesource.write_note(timesource.new_setting({}, dict(e, at=40000.0, boot="boot-3"), False), f.note)
            timesource.boot_id = lambda path=None: "boot-4"
            c = tick(50000.0, 60.0, uptime=30.0)
            check("after a restart while the hardware clock had not been set from the clock: lost", c["valid"] is False and "could not be set" in f.read()["lost"], c)
            timesource.write_note(timesource.new_setting({}, dict(e, at=50000.0, boot="boot-4"), True), f.note)
            timesource.boot_id = lambda path=None: "boot-5"
            timesource.rtc_there = lambda rtc_dir=None: False
            c = tick(60000.0, 70.0, uptime=30.0)
            check("after a restart of a machine without a hardware clock: lost", c["valid"] is False and f.read()["lost"] == timesource.NO_RTC, c)
        finally:
            f.close()


def shape(v):
    """The keys of an answer, and of what it holds: what a page counts on."""
    return {k: shape(x) for k, x in v.items()} if isinstance(v, dict) else None


def test_demo():
    print("the demo server (dev/mock_server.py) answers as the dashboard does")
    spec = importlib.util.spec_from_file_location("mock_server", os.path.join(ROOT, "dev", "mock_server.py"))
    demo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(demo)

    class World:   # (what the functions of the demo look at; its own World builds whole nights)
        machine, problems, run = {"timesource": {"mode": "gps", "servers": None}}, False, None
    w, now = World(), 1750000000.0
    with tempfile.TemporaryDirectory() as tmp:
        f = Fake(tmp)
        try:
            f.sources = FOLLOWED
            real = timesource.state(f.etc, note=f.note)
            said = demo.timesource_state(w, now)
            check("the same keys as the dashboard, a source followed", shape(said) == shape(real) and said["mode"] == "gps"
                  and said["can_set"] is False and said["why_not_set"] == timesource.NOT_MANUAL
                  and real["clock"]["watched"] is None and said["clock"]["watched"] is None and real["clock"]["far"] is False,
                  sorted(set(said) ^ set(real)) or (shape(said), shape(real)))
            c, said = demo.timesource_change(w, now, {"mode": "manual", "servers": None})
            f.sources, f.track = WATCHED, track("C0000207", "192.0.2.7", "Normal")   # (chrony still goes by the last source it had)
            c2, real = timesource.change({"mode": "manual", "servers": None}, note=f.note, etc=f.etc)
            check("... and in manual mode, the clock noted as chrony left it", c == 200 and c2 == 200 and shape(said) == shape(real) and said["clock"]["valid"] is True
                  and real["clock"]["valid"] is True and said["followed"] is None and shape(said["clock"]["set"]) == shape(real["clock"]["set"])
                  and said["clock"]["set"]["by"] == "chrony" and said["clock"]["history"] == [said["clock"]["set"]] and said["can_set"] is True,
                  (c, c2, sorted(set(said) ^ set(real)), shape(said["clock"]), shape(real["clock"])))
            seen = timesource.watched(WATCHED)
            check("... and both say what the best source that is only watched sees of the clock set by hand, and that it is not far",
                  seen["name"] == "192.0.2.7" and real["clock"]["watched"] == seen and real["clock"]["far"] is False
                  and real["clock"]["far_s"] == timesource.WATCH_OFF_S and said["clock"]["far"] is False and said["clock"]["far_s"] == timesource.WATCH_OFF_S
                  and abs(said["clock"]["watched"]["offset_s"]) < 0.01, (real["clock"], said["clock"]))
            f.sources = "^,?,192.0.2.7,2,6,377,14,-2.063,-2.063,0.0131\n"
            far = timesource.state(f.etc, note=f.note)["clock"]
            f.sources = WATCHED
            check("... a source that is only watched and sees the clock 2 s behind: far, although the clock can be trusted to its setting",
                  far["valid"] is True and far["far"] is True and far["watched"]["offset_s"] == -2.063, far)
            said, real = demo.machine_clock(w, now), timesource.clock_now()
            check("the clock of the machine: the same keys, a token", shape(said) == shape(real) and said["utc"] == now and isinstance(said["token"], str), said)
            cut = demo.demo_powercut(w, now)
            st = demo.timesource_state(w, now)
            check("a power cut of the demo machine: its clock is behind and, set by hand, to be set again", cut["clock_behind_s"] == 8225.0
                  and demo.machine_clock(w, now)["utc"] == now - 8225.0 and st["clock"]["valid"] is False and "went back in time" in st["clock"]["why"]
                  and st["can_set"] is True, (cut, st["clock"]))
            tok, asked = demo.machine_clock(w, now)["token"], {"offset_s": 8225.0, "uncertainty_s": 0.004, "by": "device"}
            for what, patch in (("no token", lambda run: {"token": None}), ("a token without a time", lambda run: {"token": run}),
                                ("the token of another run", lambda run: {"token": "x%s:%r" % (run, time.monotonic())}),
                                ("a text as an offset", lambda run: {"offset_s": "8225"}), ("too unsure", lambda run: {"uncertainty_s": 61}),
                                ("another origin", lambda run: {"by": "chrony"}),
                                ("an old measure", lambda run: {"token": "%s:%r" % (run, time.monotonic() - 400)})):
                c, r = demo.machine_clock_set(w, now, dict(dict(asked, token=tok), **patch("demo")))
                c2, r2 = timesource.set_clock(dict(dict(asked, token=token()), **patch(timesource.NONCE)), note=f.note, etc=f.etc)
                check("the demo refuses as the dashboard does, in the same words: %s" % what, c == c2 and c in (400, 409) and r["error"] == r2["error"]
                      and demo.machine_clock(w, now)["utc"] == now - 8225.0 and f.clock == [T0], (c, r, c2, r2))
            c, r = demo.machine_clock_set(w, now, {"offset_s": 8225.0, "uncertainty_s": 0.004, "by": "device", "token": tok})
            check("the clock of the demo is set: it says the real time again, and can be trusted", c == 200 and r["moved_s"] == 8225.0 and r["rtc"] is True
                  and r["clock"]["valid"] is True and r["clock"]["set"]["by"] == "device" and len(r["clock"]["history"]) == 2
                  and demo.machine_clock(w, now)["utc"] == now, (c, r.get("error"), r.get("clock")))
            c, r = demo.machine_clock_set(w, now, {"offset_s": 8225.0, "uncertainty_s": 0.004, "by": "device", "token": tok})
            check("... and the same measure is not applied twice", c == 409 and "measure again" in r["error"] and demo.machine_clock(w, now)["utc"] == now, (c, r))
            c, r = demo.timesource_change(w, now, {"mode": "internet", "servers": None})
            check("a source chosen again: what was set by hand is over", c == 200 and r["mode"] == "internet" and r["can_set"] is False
                  and r["clock"]["valid"] is None and w.machine["clock"]["note"]["lost"] == timesource.LEFT_MANUAL, (c, r.get("clock")))
            cut = demo.demo_powercut(w, now)
            check("a power cut while a source is followed: the clock is corrected at once", cut["clock_behind_s"] == 0 and demo.machine_clock(w, now)["utc"] == now, cut)
            c, r = demo.timesource_change(w, now, {"mode": "manual", "servers": None})
            later = now + 5 * 3600
            check("... manual again, and trusted hours later", demo.timesource_state(w, later)["clock"]["valid"] is True)
            demo.demo_powercut(w, later)
            st = demo.timesource_state(w, later)
            check("a power cut long after the setting: the clock went back all the same (the time seen just before the cut)", st["clock"]["valid"] is False
                  and "went back in time" in st["clock"]["why"], st["clock"])
            w.run = object()
            st = demo.timesource_state(w, now)
            check("during a night of the demo neither the source nor the clock is changed", st["can_change"] is False and st["can_set"] is False
                  and "night is running" in st["why_not_set"], st["why_not_set"])
        finally:
            f.close()


def main():
    test_helper()
    test_manual()
    test_note()
    test_set_clock()
    test_tick()
    test_lost()
    test_trust()
    test_demo()
    test_dhcp()
    test_host()
    test_night()
    test_reader()
    print("%d checks, %d failed" % tuple(CHECKS))
    return 1 if CHECKS[1] else 0


if __name__ == "__main__":
    sys.exit(main())
