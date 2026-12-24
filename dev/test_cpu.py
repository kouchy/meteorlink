#!/usr/bin/env python3
"""Tests of the speed of the processor: the root program and what the server reads, on simulated files of Linux
(a Raspberry Pi, an Intel laptop with two kinds of cores, an AMD PC).   python3 dev/test_cpu.py"""
import importlib.machinery
import importlib.util
import json
import os
import sys
import tempfile
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.dont_write_bytecode = True
from meteorlink.machine import cpu  # noqa: E402

CHECKS = [0, 0]


def check(what, ok, detail=""):
    CHECKS[0] += 1
    CHECKS[1] += not ok
    print("  %s  %s%s" % ("ok  " if ok else "FAIL", what, (" -- " + str(detail)[:300]) if not ok and detail else ""))


loader = importlib.machinery.SourceFileLoader("meteorlink_cpu", os.path.join(ROOT, "system", "meteorlink-cpu"))
H = importlib.util.module_from_spec(importlib.util.spec_from_loader("meteorlink_cpu", loader))
loader.exec_module(H)

ARM = "conservative ondemand userspace powersave performance schedutil"


def machine(*pols, boot="b1"):
    """A folder standing for /, with these cpufreq policies."""
    root = tempfile.mkdtemp()
    put(root, "proc/sys/kernel/random/boot_id", boot)
    for i, p in enumerate(pols):
        d = dict({"scaling_min_freq": p["cpuinfo_min_freq"], "scaling_max_freq": p["cpuinfo_max_freq"], "scaling_cur_freq": p["cpuinfo_min_freq"]}, **p)
        for k, v in d.items():
            put(root, "%s/policy%d/%s" % (H.CPUFREQ, i, k), v)
    return root


def put(root, rel, value):
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write("%s\n" % value)


def get(root, name, i=0):
    return H.read(os.path.join(root, H.CPUFREQ, "policy%d" % i, name))


def run(root, *args, **kw):
    try:
        return H.main(list(args), root=root, **kw)
    except H.Refused as e:
        return {"ok": False, "error": str(e)}


def pi(gov="ondemand"):
    return {"scaling_driver": "cpufreq-dt", "scaling_governor": gov, "scaling_available_governors": ARM, "cpuinfo_min_freq": 1500000,
            "cpuinfo_max_freq": 2400000, "scaling_available_frequencies": " ".join(str(k) for k in range(1500000, 2400001, 100000))}


def intel(top, gov="powersave", epp="balance_performance"):
    return {"scaling_driver": "intel_pstate", "scaling_governor": gov, "scaling_available_governors": "performance powersave",
            "cpuinfo_min_freq": 400000, "cpuinfo_max_freq": top, "energy_performance_preference": epp,
            "energy_performance_available_preferences": "default performance balance_performance balance_power power"}


print("Raspberry Pi")
r = machine(pi())
st = cpu.state(r)
check("state: automatic, its range, its frequencies", st["available"] and (st["mode"], st["min_khz"], st["max_khz"], len(st["freqs"])) ==
      ("automatic", 1500000, 2400000, 10), st)
check("state: cannot be changed before the install step", not st["can_change"] and "--only cpu" in st["why_not"])
check("performance", run(r, "set", "performance", "full")["ok"] and get(r, "scaling_governor") == "performance" and cpu.state(r)["mode"] == "performance")
check("the choice is kept, with what the system had", cpu.state(r)["kept"] == {"mode": "performance", "max_khz": None}
      and json.loads(H.read(os.path.join(r, H.CONF)))["system"]["policy0"]["governor"] == "ondemand")
check("a highest frequency", run(r, "set", "performance", "1800000")["ok"] and get(r, "scaling_max_freq") == "1800000" and cpu.state(r)["limit_khz"] == 1800000)
check("automatic again: the governor the system had, not another one", run(r, "set", "automatic", "full")["ok"]
      and get(r, "scaling_governor") == "ondemand" and get(r, "scaling_max_freq") == "2400000")
check("never outside what the processor announces", run(r, "set", "automatic", "9000000")["ok"] and get(r, "scaling_max_freq") == "2400000"
      and run(r, "set", "automatic", "1")["ok"] and get(r, "scaling_max_freq") == "1500000")

print("at boot")
r = machine(pi("performance"))   # set by hand before the first choice: what the system does by itself is not known
run(r, "set", "performance", "2000000")
check("again in the same boot: what the system had is not replaced by our own setting", run(r, "apply")["ok"]
      and json.loads(H.read(os.path.join(r, H.CONF)))["boot"] == "b1")
put(r, "proc/sys/kernel/random/boot_id", "b2")
put(r, H.CPUFREQ + "/policy0/scaling_governor", "ondemand")
put(r, H.CPUFREQ + "/policy0/scaling_max_freq", 2400000)
check("the choice is set again", run(r, "apply")["ok"] and (get(r, "scaling_governor"), get(r, "scaling_max_freq")) == ("performance", "2000000"))
check("... and what the system sets by itself is learnt", run(r, "set", "automatic", "full")["ok"] and get(r, "scaling_governor") == "ondemand")
r = machine(pi("performance"))
check("not known: automatic takes a dynamic governor", run(r, "set", "automatic", "full")["ok"] and get(r, "scaling_governor") == "schedutil")
r = machine(pi())
check("no choice made: nothing is changed", "nothing" in run(r, "apply") and get(r, "scaling_governor") == "ondemand" and not os.path.exists(os.path.join(r, H.CONF)))
put(r, H.CONF, '{"mode": "warp"}')
check("a file that is not a choice is ignored", "nothing" in run(r, "apply"))

print("Intel, two kinds of cores")
r = machine(intel(5000000), intel(3800000))
st = cpu.state(r)
check("state: powersave is the automatic mode there", st["mode"] == "automatic" and st["max_khz"] == 5000000 and st["freqs"][:2] == [400000, 500000])
check("a limit: each kind of cores within its own", run(r, "set", "performance", "4500000")["ok"]
      and [get(r, "scaling_max_freq", i) for i in (0, 1)] == ["4500000", "3800000"] and cpu.state(r)["limit_khz"] == 4500000)
check("automatic: powersave and its preference", run(r, "set", "automatic", "full")["ok"] and get(r, "scaling_governor", 1) == "powersave"
      and get(r, "energy_performance_preference") == "balance_performance")
r = machine(dict(intel(5000000, "performance", "performance"), scaling_driver="amd-pstate-epp"))
check("AMD left in performance: automatic does not keep its preference", run(r, "set", "automatic", "full")["ok"]
      and (get(r, "scaling_governor"), get(r, "energy_performance_preference")) == ("powersave", "balance_performance"))
r = machine(dict(pi("powersave"), scaling_driver="acpi-cpufreq"))
check("older PC: powersave is the lowest frequency, not automatic", cpu.state(r)["mode"] == "other")

print("power-profiles-daemon")
r, asked = machine(intel(5000000)), []
with mock.patch.object(H, "profile", lambda a: (asked.append(a) or True, "")):
    res = run(r, "set", "performance", "3000000", profiles=True)
check("it is asked instead of the governor; the limit is written", res["power_profiles"] and asked == [["set", "performance"]]
      and get(r, "scaling_governor") == "powersave" and get(r, "scaling_max_freq") == "3000000")
with mock.patch.object(H, "profile", lambda a: (True, "* performance:\n    CpuDriver: x\n  balanced:\n")):
    check("its profiles are read", H.has_profile("performance") and H.has_profile("balanced") and not H.has_profile("Cpu"))

print("refusals")
r = machine(pi(), pi())
real = H.put


def refuse(path, value):
    if path.endswith("policy1/scaling_max_freq"):
        raise OSError(22, "Invalid argument")
    real(path, value)


with mock.patch.object(H, "put", refuse):
    res = run(r, "set", "performance", "1800000")
check("Linux refuses one file: everything is put back, nothing is kept", not res["ok"] and "put back" in res["error"]
      and [get(r, "scaling_governor", i) for i in (0, 1)] == ["ondemand"] * 2 and get(r, "scaling_max_freq") == "2400000"
      and not os.path.exists(os.path.join(r, H.CONF)), res)
check("anything else than its few words is refused", all(not run(r, *a)["ok"] for a in (
    (), ("set",), ("set", "turbo", "full"), ("set", "performance", "-1"), ("set", "performance", "1e6"), ("set", "performance", "\u0661"),
    ("set", "performance", "full", "x"), ("apply", "x"), ("set", "performance", "../x"))))
r = machine()
check("no cpufreq (virtual machine): said by both", not run(r, "set", "performance", "full")["ok"] and not cpu.state(r)["available"] and cpu.state(r)["why_not"])
if os.geteuid() != 0:
    try:
        H.main(["check"])
        check("not root: refused", False)
    except H.Refused:
        check("not root: refused", True)

print("the request")
r = machine(pi())
put(r, cpu.HELPER.lstrip("/"), "")
calls, base, real_state = [], {"night": False}, cpu.state
with mock.patch.object(cpu, "state", lambda: dict(real_state(r), **base)), \
        mock.patch.object(cpu, "_run", lambda c, timeout: (calls.append(c) or 0, 'x\n{"ok": true}')):
    check("a change goes through pkexec", cpu.change({"mode": "performance", "max_khz": 1800000})[0] == 200
          and calls == [["pkexec", cpu.HELPER, "set", "performance", "1800000"]])
    check("the highest frequency is the full speed", cpu.change({"mode": "automatic", "max_khz": 2400000})[0] == 200 and calls[-1][-1] == "full")
    check("only what is offered", [cpu.change(p)[0] for p in ({}, {"mode": "x"}, {"mode": "automatic", "max_khz": 1234567},
                                                              {"mode": "automatic", "max_khz": "1800000"}, {"mode": "automatic", "max_khz": True})] == [400] * 5)
    check("Monitor: nothing to say of a machine without cpufreq", cpu.speed(tempfile.mkdtemp()) is None)
    base["night"] = True
    n = len(calls)
    check("during a night: only the full speed", cpu.change({"mode": "automatic"})[0] == 409 and cpu.change({"mode": "performance", "max_khz": 1800000})[0] == 409
          and len(calls) == n and cpu.change({"mode": "performance"})[0] == 200)
    check("during a night: the nights choice is performance at once", cpu.change({"mode": "nights"})[0] == 200 and calls[-1][-2:] == ["performance", "full"]
          and cpu.change({"mode": "nights", "max_khz": 1800000})[0] == 409)

print("performance during the nights")
tmp = tempfile.mkdtemp()
calls, night = [], {"on": False}


def helper(c, timeout):   # the root program: writes what is asked in the simulated machine
    calls.append(c[3:])
    for q in cpu.policies(r):
        put(r, os.path.relpath(q["path"], r) + "/scaling_governor", "performance" if c[3] == "performance" else "ondemand")
        put(r, os.path.relpath(q["path"], r) + "/scaling_max_freq", q["max_khz"] if c[4] == "full" else c[4])
    return 0, '{"ok": true}'


r = machine(pi())
put(r, cpu.HELPER.lstrip("/"), "")
real_state, real_speed = cpu.state, cpu.speed
with mock.patch.object(cpu, "PREF", os.path.join(tmp, "state", "cpu_nights.json")), mock.patch.object(cpu, "HELPER", os.path.join(r, cpu.HELPER.lstrip("/"))), \
        mock.patch.object(cpu, "state", lambda: dict(real_state(r), night=night["on"], can_change=True, why_not="", nights=cpu.nights_pref() is not None)), \
        mock.patch.object(cpu, "speed", lambda root=None, pols=None: real_speed(root or r, pols)), mock.patch.object(cpu.timesource, "night_running", lambda: night["on"]), \
        mock.patch.object(cpu, "_run", helper):
    check("not chosen: the watch asks nothing", cpu.sync() is False and cpu.sync(night=True) is False and not calls and not cpu.state()["nights"])
    c, st = cpu.change({"mode": "nights"})
    check("chosen with no night: automatic now, and kept by the dashboard", c == 200 and st["nights"] and st["mode"] == "automatic"
          and calls == [["automatic", "full"]] and cpu.nights_pref() == {"max_khz": None})
    check("no night: the watch has nothing to change", cpu.sync() is False and len(calls) == 1)
    check("a night is about to start: performance at full speed, before the camera", cpu.sync(night=True) is True
          and calls[-1] == ["performance", "full"] and real_speed(r)["mode"] == "performance")
    night["on"] = True
    check("during the night: nothing more is asked", cpu.sync() is False and len(calls) == 2)
    night["on"] = False
    check("the night ended: automatic again", cpu.sync() is True and calls[-1] == ["automatic", "full"] and real_speed(r)["mode"] == "automatic")
    c, st = cpu.change({"mode": "nights", "max_khz": 1800000})
    check("a limit outside the nights is kept...", c == 200 and cpu.nights_pref() == {"max_khz": 1800000} and calls[-1] == ["automatic", "1800000"])
    night["on"] = True
    check("... and lifted for a night, then set again", cpu.sync() is True and calls[-1] == ["performance", "full"]
          and not night.update(on=False) and cpu.sync() is True and calls[-1] == ["automatic", "1800000"])
    put(r, "sys/devices/system/cpu/cpufreq/policy0/scaling_governor", "performance")   # the machine restarted during a night: the root program set performance again
    check("after a restart with no night: the watch puts automatic back", cpu.sync() is True and calls[-1] == ["automatic", "1800000"])
    n = len(calls)
    with mock.patch.object(cpu, "_run", lambda c, timeout: (126, "not authorized")):
        night["on"] = True
        check("the root program refuses: said once, not asked again at once", cpu.sync() is False and cpu.sync() is False and cpu.SYNC["failed"] > 0)
    check("... nor by the watch before a while", cpu.sync() is False and len(calls) == n)
    cpu.SYNC["failed"] = 0
    night["on"] = False
    c, st = cpu.change({"mode": "performance"})
    check("another mode chosen: the choice of the nights is forgotten", c == 200 and not st["nights"] and cpu.nights_pref() is None
          and cpu.sync() is False and calls[-1] == ["performance", "full"])
    with open(cpu.PREF, "w") as f:
        f.write("not json")
    check("a file that is not a choice is ignored", cpu.nights_pref() is None and cpu.sync() is False)

print("%d checks, %d failed" % tuple(CHECKS))
sys.exit(1 if CHECKS[1] else 0)
