"""What run_night.sh and the acquisition program accept: defaults of the script, its variables, emulator, codecs."""

import datetime as dt
import os
import re

from meteorlink.review import layout
from meteorlink.core import CFG, STATE_DIR, run, utc_now
from meteorlink.review.fmdtparams import parse_fmdt_help

# as run_night.sh: the exposure comes from the .pfs of the camera (each one needs its own to keep 25 fps), 40000 us
# without a .pfs
DEFAULT_CAM_OPTS = "--gain max --gamma 1 --fps 25 --pixel-format Mono12p"
DEFAULT_EXPOSURE_US = 40000
DEFAULT_FMDT_OPTS = "--mtn-no-reg"
EMULATOR_SERIAL = "0815-0000"  # with PYLON_CAMEMU=1 the real camera is still listed first: select the emulator


SAFE_OPTS_RE = re.compile(r"^[A-Za-z0-9_\-.=:/ ,+]*$")


def emulator_args(args, emulator):
    if emulator and "--serial" not in args:
        return args + ["--serial", EMULATOR_SERIAL]
    return args


RN_DEFAULT_RE = re.compile(r'^([A-Z_]+)="\$\{\1:-(.*)\}"')


def run_night_defaults():
    """VAR -> default value, read from run_night.sh (the script stays the reference for every setting)."""
    d = {}
    try:
        with open(os.path.join(CFG["acq_dir"], "run_night.sh")) as f:
            for line in f:
                m = RN_DEFAULT_RE.match(line.split("  #")[0].strip())
                if m:
                    d[m.group(1)] = m.group(2)
    except OSError:
        pass
    return d


def expand_rn(value, night=None, extra=None):
    """Expand the few shell variables used in run_night.sh defaults, for display."""
    from meteorlink.campaign.disks import DEFAULT, fs_root   # disks.py imports this module
    base = (DEFAULT.get() or {}).get("path")
    v = {"HERE": CFG["acq_dir"], "HOME": os.path.expanduser("~"), "DISK": fs_root(base) if base else "<disk>",
         "BASE": base or "<folder of the nights>", "NIGHT": night or "<night>"}
    v.update(extra or {})
    value = value.replace("$(id -u)", str(os.getuid())).replace("$(date -u +%d)", utc_now().strftime("%d"))
    for _ in range(3):
        value = re.sub(r"\$\{?([A-Z_]+)\}?", lambda m: v.get(m.group(1), m.group(0)), value)
    return os.path.normpath(value) if value.startswith("/") else value
_HELP_CACHE = {}


_CODECS_CACHE = {}


def acq_codecs():
    """Codecs the acquisition program can write raw segments with (--compress), read from its --help: ['none'] for a
    program that does not know the option (older build), ['none', 'zstd', 'lz4'] when everything is built in."""
    binary = os.path.join(CFG["acq_dir"], "basler_meteor_night")
    try:
        key = (binary, os.path.getmtime(binary))
    except OSError:
        return ["none"]
    if key not in _CODECS_CACHE:
        rc, out = run([binary, "--help"], timeout=10)
        m = re.search(r"Codecs built in:\s*(.*)", out or "")
        _CODECS_CACHE.clear()
        _CODECS_CACHE[key] = [c for c in (m.group(1).split() if m else []) if c in ("none", "zstd", "lz4")] or ["none"]
    return _CODECS_CACHE[key]


def help_options(binary, kind):
    """{option: takes a value?} read from the program's own --help, None when it cannot be read."""
    try:
        key = (binary, os.path.getmtime(binary))
    except OSError:
        return None
    if key not in _HELP_CACHE:
        rc, out = run([binary, "--help"], timeout=10)
        if kind == "acq":
            opts = {}
            for line in (out or "").splitlines():
                m = re.match(r"\s+(--[a-z0-9-]+)(\s+<)?", line)
                if m:
                    opts[m.group(1)] = bool(m.group(2))
            opts = opts if len(opts) > 5 else None
        else:   # the same reading as the runner of MeteorLink Catalog
            opts = parse_fmdt_help(out)
        _HELP_CACHE.clear()
        _HELP_CACHE[key] = opts
    return _HELP_CACHE[key]


EMULATOR_PFS = """# {05D8C294-F295-4dfb-9D01-096BD04049F4}
# GenApi persistence file (version 3.0.0)
# Device = Basler::CamEmuDeviceParams
Width\t1920
Height\t1200
PixelFormat\tMono8
TestImageSelector\tTestimage2
ImageFileMode\tOff
"""


def emulator_params(p):
    """The Pylon camera emulator (test pattern) cannot load the .pfs of the real camera ('CenterX' not found) nor take
    its gain / exposure / gamma: it gets its own small .pfs (same image size as the real camera) and the frame rate only."""
    if not p.get("emulator") or p.get("demo"):
        return p
    path = os.path.join(STATE_DIR, "emulator_test.pfs")
    try:
        os.makedirs(STATE_DIR, exist_ok=True)
        with open(path, "w") as f:
            f.write(EMULATOR_PFS)
    except OSError:
        return p
    m = re.search(r"--fps\s+(\S+)", str(p.get("cam_opts") or ""))
    return dict(p, cam_pfs=path, cam_opts="--fps %s" % (m.group(1) if m else "25"))


def default_day():
    """The evening of the night to propose, local time of the site (Machine > Disks and folders): before 08:00 it is
    the night that started the evening before, after that the coming one (layout.night_name, the same rule)."""
    from meteorlink.campaign.disks import site_zone   # disks.py imports this module
    local = utc_now().astimezone(site_zone()[0])
    return local - dt.timedelta(days=1) if local.hour < layout.NIGHT_STARTS_HOUR else local


def default_night():
    """The name of the folder of the night to propose: the date of its evening, YYYY-MM-DD."""
    return default_day().strftime("%Y-%m-%d")
