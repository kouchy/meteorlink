#!/usr/bin/env python3
"""Tests of the power of the machine: the root program and what the server reads, on simulated files of Linux (a
Raspberry Pi 5, NVIDIA Jetson, Intel and AMD with RAPL, a laptop on its battery).   python3 dev/test_power.py"""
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



def jetson(chips, compatible="nvidia,p3701-0000\0nvidia,tegra234"):
    """A Jetson: chips: [(name of the chip, {file: content})]. The files of a real one, as its kernel names them."""
    r = tempfile.mkdtemp()
    put(r, "proc/device-tree/compatible", compatible + "\0")
    for i, (chip, fs) in enumerate(chips):
        put(r, "sys/class/hwmon/hwmon%d/name" % i, chip + "\n")
        for f, v in fs.items():
            put(r, "sys/class/hwmon/hwmon%d/%s" % (i, f), "%s\n" % v)
    return r


def ina3221(**rails):
    fs = {"in7_label": "sum of shunt voltages", "in7_input": 5}
    for n, (label, mv, ma) in enumerate(rails.values(), 1):
        fs.update({"in%d_label" % n: label, "in%d_input" % n: mv, "curr%d_input" % n: ma})
    return ("ina3221", fs)


NANO = ina3221(a=("VDD_IN", 5000, 1400), b=("VDD_CPU_GPU_CV", 5000, 400), c=("VDD_SOC", 5000, 300))
r = H.Jetson(jetson([("thermal", {"temp1_input": 40000}), NANO]))
got = r.measure() if r.ok else None
check("Jetson Orin NX, Orin Nano, Xavier NX: the input of the module alone, not the rails it feeds", got and near(got["watts"], 7.0) and r.covers.startswith("the module"), got)
AGX = [ina3221(a=("VDD_GPU_SOC", 20000, 500), b=("VDD_CPU_CV", 20000, 250), c=("VIN_SYS_5V0", 5000, 1000)),
       ina3221(a=("NC", 0, 0), b=("VDDQ_VDD2_1V8AO", 5000, 600), c=("NC", 0, 0))]
r = H.Jetson(jetson(AGX))
got = r.measure() if r.ok else None
check("Jetson AGX Orin: its three rails; the memory, already in the 5 V one, is not counted twice", got and near(got["watts"], 20.0), got)
r = H.Jetson(jetson([ina3221(a=("GPU", 1000, 1000), b=("CPU", 1000, 2000), c=("SOC", 1000, 3000)),
                     ina3221(a=("CV", 1000, 100), b=("VDDRQ", 1000, 200), c=("SYS5V", 5000, 1000))]))
got = r.measure() if r.ok else None
check("Jetson AGX Xavier: the processor and the memory, on two chips", got and near(got["watts"], 6.3) and r.covers == "the processor and the memory", got)
THOR = ina3221(a=("VDD_GPU", 20000, 1000), b=("VDD_CPU_SOC_MSS", 20000, 500), c=("VIN_SYS_5V0", 5000, 1000))
r = H.Jetson(jetson([THOR, ("ina238", {"power1_input": 45500000})]))
got = r.measure() if r.ok else None
check("Jetson Thor: the input of the whole machine", got and near(got["watts"], 45.5) and r.covers == "the whole machine", got)
r = H.Jetson(jetson([THOR]))
got = r.measure() if r.ok else None
check("... on a board without that chip: the rails of the module", got and near(got["watts"], 35.0), got)
root = jetson([NANO])
r = H.Jetson(root)
os.remove(os.path.join(root, "sys/class/hwmon/hwmon0/curr1_input"))
check("Jetson: a chip that does not answer any more gives no measure", r.ok and r.measure() is None)
check("Jetson: rails of which one is missing are not a total", not H.Jetson(jetson(AGX[1:])).ok)
check("the same chip on another machine is not taken for a Jetson", not H.Jetson(jetson([NANO], "raspberrypi,5-model-b\0brcm,bcm2712")).ok)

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
