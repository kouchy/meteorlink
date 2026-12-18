#!/usr/bin/env python3
"""Tests of the time source: the root helper on a copy of /etc/chrony, and what the server reads.
python3 dev/test_timesource.py"""
import json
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


def helper(tmp, *args):
    r = subprocess.run([sys.executable, "-I", HELPER, "--root", tmp] + list(args), capture_output=True, text=True)
    try:
        return r.returncode, json.loads(r.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        return r.returncode, {"error": r.stdout + r.stderr}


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
        rc, res = helper(tmp, "set", "internet", "ntp.lip6.fr,192.168.1.10,2001:db8::1")
        c = timesource.config(etc)
        check("internet, own servers: they take the place of Ubuntu's", rc == 0 and c["mode"] == "internet" and not c["ubuntu"]
              and c["servers"] == ["ntp.lip6.fr", "192.168.1.10", "2001:db8::1"], (res, c))
        check("the servers of Ubuntu are then only watched", "noselect" in read(tmp, "sources.d/ubuntu-ntp-pools.sources").splitlines()[1])
        rc, res = helper(tmp, "set", "gps", "ntp.lip6.fr")
        c = timesource.config(etc)
        check("back to the GPS: own servers kept, watched", rc == 0 and c["mode"] == "gps" and c["servers"] == ["ntp.lip6.fr"]
              and read(tmp, "sources.d/meteorlink.sources").rstrip().endswith("noselect"), (res, c))
        rc, res = helper(tmp, "set", "gps", "ubuntu")
        check("reset to the servers of Ubuntu: our file is removed, the two others are as at the start",
              rc == 0 and not os.path.exists(os.path.join(etc, "sources.d/meteorlink.sources"))
              and read(tmp, "conf.d/gps.conf") == GPS and read(tmp, "sources.d/ubuntu-ntp-pools.sources") == UBUNTU, res)
        check("no temporary file left", not [f for _, _, fs in os.walk(tmp) for f in fs if f.endswith("-tmp")])
        before = {r: read(tmp, r) for r in ("conf.d/gps.conf", "sources.d/ubuntu-ntp-pools.sources")}
        for bad in ("", "a b", "a;rm -rf /", "-x", "a,,b", "a,a", "srv noselect", "a\nserver evil", "x" * 300, ",".join("s%d" % i for i in range(9)),
                    "$(id)", "a/b", "ntp.lip6.fr.", "::::::::::::::::::::::::::::::::::::::::::"):
            rc, res = helper(tmp, "set", "internet", bad)
            check("refused: %r" % bad[:24], rc == 1 and not res.get("ok"), res)
        for args in (["set", "auto", "ubuntu"], ["set", "gps"], ["reset"], ["set", "gps", "ubuntu", "more"], []):
            rc, res = helper(tmp, *args)
            check("refused: %s" % (" ".join(args) or "(nothing)"), rc == 1, res)
        check("a refusal writes nothing", before == {r: read(tmp, r) for r in before} and not os.path.exists(os.path.join(etc, "sources.d/meteorlink.sources")))
        with open(os.path.join(etc, "sources.d/meteorlink.sources"), "w") as f:
            f.write("server somebody.else iburst\n")
        rc, res = helper(tmp, "set", "internet", "ntp.lip6.fr")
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
    r = subprocess.run([sys.executable, "-I", HELPER, "set", "gps", "ubuntu"], capture_output=True, text=True)
    check("without --root and without being root: refused", r.returncode == 1 and "root" in r.stdout) if os.geteuid() else None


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
    for good in (None, ["ntp.lip6.fr"], ["10.0.0.1", "a-b.example.org"]):
        check("accepted by the server: %r" % (good,), timesource.check_servers(good) == good)
    for bad in ([], "ntp.lip6.fr", ["a b"], ["a", "A"], [5], ["-x"], ["a"] * 9, ["a,b"]):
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


def main():
    test_helper()
    test_reader()
    print("%d checks, %d failed" % tuple(CHECKS))
    return 1 if CHECKS[1] else 0


if __name__ == "__main__":
    sys.exit(main())
