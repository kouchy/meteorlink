#!/usr/bin/env python3
"""Tests of the power of the machine: the root program and what the server reads, on simulated files of Linux (a
Raspberry Pi 5, Intel and AMD with RAPL, a laptop on its battery).   python3 dev/test_power.py"""
import importlib.machinery
import importlib.util
import json
import os
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.dont_write_bytecode = True
from meteorlink.machine import power  # noqa: E402

CHECKS = [0, 0]


def check(what, ok, detail=""):
    CHECKS[0] += 1
    CHECKS[1] += not ok
    print("  %s  %s%s" % ("ok  " if ok else "FAIL", what, (" -- " + str(detail)[:300]) if not ok and detail else ""))


loader = importlib.machinery.SourceFileLoader("meteorlink_power", os.path.join(ROOT, "system", "meteorlink-power"))
H = importlib.util.module_from_spec(importlib.util.spec_from_loader("meteorlink_power", loader))
loader.exec_module(H)


def put(root, path, text):
    p = os.path.join(root, path)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w") as f:
        f.write(str(text))


def near(a, b):
    return a is not None and abs(a - b) < 1e-6


print("the root program")
ANSWER = """ 3V7_WL_SW_A current(0)=0.10000000A
   VDD_CORE_A current(7)=2.00000000A
 3V7_WL_SW_V volt(8)=3.70000000V
   VDD_CORE_V volt(15)=0.90000000V
      EXT5V_V volt(24)=5.10000000V
       BATT_V volt(25)=0.00000000V
"""
got = H.pmic(ANSWER)
check("Pi 5: the sum of current x voltage, the supply apart", got and near(got[0], 2.17) and got[1] == 5.1, got)
check("Pi 5: an answer without any rail gives nothing", H.pmic("Can't open device file: /dev/vcio") is None)
root = tempfile.mkdtemp()
put(root, "proc/device-tree/model", "Raspberry Pi 5 Model B Rev 1.0\0")
check("Pi 5: found", H.Pi5(root, lambda: H.pmic(ANSWER)).ok)
check("Pi 5: not found when the chip does not answer", not H.Pi5(root, lambda: None).ok)
put(root, "proc/device-tree/model", "Raspberry Pi 4 Model B Rev 1.4\0")
check("Pi 4: no power chip", not H.Pi5(root, lambda: H.pmic(ANSWER)).ok)

root, now = tempfile.mkdtemp(), [100.0]
RA = "sys/class/powercap/intel-rapl:"


def zone(z, name, uj):
    put(root, RA + z + "/name", name + "\n")
    put(root, RA + z + "/energy_uj", uj)
    put(root, RA + z + "/max_energy_range_uj", 1000000000)


zone("0", "package-0", 999000000)
zone("0:0", "core", 5)
zone("0:1", "dram", 0)
zone("1", "psys", 0)
r = H.Rapl(root, lambda: now[0])
check("RAPL: the package and the memory; not the cores, already in the package", r.ok and [n for _, n in r.zones] == ["package-0", "dram"], r.zones)
check("RAPL: what it covers is said", r.covers == "the processor and the memory")
check("RAPL: nothing before time has passed", r.measure() is None)
now[0] = 105.0
zone("0", "package-0", 99000000)
zone("0:0", "core", 900000000)
zone("0:1", "dram", 10000000)
got = r.measure()
check("RAPL: energy over time, the counter having gone back to 0", got and near(got["watts"], 22.0), got)
root = tempfile.mkdtemp()
check("no RAPL: not found", not H.Rapl(root).ok)
out = os.path.join(root, "state.json")
H.write({"source": None}, out)
check("the file can be read by everybody", os.stat(out).st_mode & 0o777 == 0o644)
check("an unknown word is refused", H.main(["set"]) == 2)

wish = os.path.join(root, "period")
check("how often: 5 s when nobody asks", H.period(wish) == 5)
H.offer(wish)
check("... the group may write it, not the others", os.stat(wish).st_mode & 0o777 == 0o660)
check("... an empty file changes nothing", H.period(wish) == 5)


def asked(text, age=1):
    with open(wish, "w") as f:
        f.write(text)
    return H.period(wish, now=os.stat(wish).st_mtime + age)


check("... followed, within 0.5 to 5 s", [asked(x) for x in ("0.5\n", "1\n", "2\n", "0", "60")] == [0.5, 1, 2, 0.5, 5])
check("... anything else is ignored", [asked(x) for x in ("-1", "nan", "1e3", "1 2")] == [5] * 4)
check("... and forgotten when it is no longer written", asked("1", age=11) == 5 and asked("1", age=-60) == 5)

print("what the page shows")
root = tempfile.mkdtemp()
s = power.state(root)
check("nothing installed: not measured, and how to", s["watts"] is None and s["source"] is None and "step power" in s["note"] and s["usb"] is None, s)
put(root, power.UNIT, "")
put(root, power.MEASURED, json.dumps({"source": None}))
s = power.state(root)
check("no sensor: said", s["source"] is None and s["note"] == "no sensor for this machine", s)
mine = {"watts": 6.5, "source": "x", "covers": "the board", "supply_v": 4.7, "mono": 1000.0}
put(root, power.MEASURED, json.dumps(mine))
check("a recent measure is taken", power.measured(root, now=1005.0)["watts"] == 6.5)
check("an old one is not, nor one of another boot", power.measured(root, now=1030.0) is None and power.measured(root, now=10.0) is None)
put(root, power.MEASURED, "{half")
check("a damaged file is no measure", power.measured(root, now=1005.0) is None)
B = "sys/class/power_supply/"
put(root, B + "hid/type", "Battery")
put(root, B + "hid/scope", "Device")
put(root, B + "hid/status", "Discharging")
put(root, B + "hid/power_now", 1000000)
check("the battery of a mouse is not the machine", power.battery(root) is None)
put(root, B + "BAT0/type", "Battery")
put(root, B + "BAT0/status", "Discharging")
put(root, B + "BAT0/current_now", -1500000)
put(root, B + "BAT0/voltage_now", 12000000)
s = power.state(root)
check("a laptop on its battery: the whole machine", near(s["watts"], 18.0) and s["covers"] == "the whole machine", s)
put(root, B + "BAT0/status", "Charging")
check("a battery being charged says nothing of the machine", power.battery(root) is None)

power.ask(1, root)
check("asking: nothing is made when the root program is not there", not os.path.exists(os.path.join(root, power.WISH)))
put(root, power.WISH, "4 and more\n")
power.ask(None, root)
check("... nobody asks: not written", open(os.path.join(root, power.WISH)).read() == "4 and more\n")
power.ask(0.5, root)
check("... written as a number of seconds the root program reads", open(os.path.join(root, power.WISH)).read() == "0.5\n"
      and H.period(os.path.join(root, power.WISH)) == 0.5)

print("%d checks, %d failed" % tuple(CHECKS))
sys.exit(1 if CHECKS[1] else 0)
