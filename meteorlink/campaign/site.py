"""Where the machine is: the position the scheduled nights are computed from (twilight.py).

The GPS says it when it has a fix. A position typed in the Machine tab is used when the GPS has none, or always when
it is forced (a GPS that is wrong, or a site the nights are planned for before going there). When neither gives one,
the last fix the GPS gave to a schedule is used, and said so: a receiver that is slow to find its satellites one
evening must not cost the night.

The position typed is kept for this user (~/.config/meteorlink/site.json), the last fix in the state folder.
"""
import json
import math
import os
import time

from meteorlink.core import STATE_DIR, iso

LAST_FIX = "site_last_fix.json"   # in STATE_DIR
SOURCES = ("typed (forced)", "gps", "typed", "last gps fix")


def conf_path():
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "meteorlink", "site.json")


def _number(v, lo, hi):
    return not isinstance(v, bool) and isinstance(v, (int, float)) and math.isfinite(v) and lo <= v <= hi


def _read(path):
    try:
        with open(path) as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = "%s.%d.tmp" % (path, os.getpid())
    with open(tmp, "w") as f:
        json.dump(data, f)
    os.replace(tmp, path)


def config():
    """{"lat", "lon", "alt", "force"}: the position typed (lat and lon None when there is none), and whether it is
    used even when the GPS has a fix."""
    d = _read(conf_path())
    if _number(d.get("lat"), -90, 90) and _number(d.get("lon"), -180, 180):
        return {"lat": float(d["lat"]), "lon": float(d["lon"]),
                "alt": float(d["alt"]) if _number(d.get("alt"), -500, 9000) else None, "force": d.get("force") is True}
    return {"lat": None, "lon": None, "alt": None, "force": False}


def change(p, gps=None):
    """POST /api/machine/site: {lat, lon, alt (optional, metres), force (optional)} sets the position typed; {clear:
    true} removes it. gps: what the GPS says now, for the answer. Returns (HTTP code, answer)."""
    if p.get("clear") is True:
        try:
            os.remove(conf_path())
        except FileNotFoundError:
            pass
        return 200, {"ok": True, "site": state(gps)}
    lat, lon, alt = p.get("lat"), p.get("lon"), p.get("alt")
    if not _number(lat, -90, 90):
        return 400, {"error": "latitude: a number of degrees from -90 to 90 (north positive)"}
    if not _number(lon, -180, 180):
        return 400, {"error": "longitude: a number of degrees from -180 to 180 (east positive)"}
    if alt is not None and not _number(alt, -500, 9000):
        return 400, {"error": "altitude: metres, from -500 to 9000 (or none)"}
    if "force" in p and not isinstance(p["force"], bool):
        return 400, {"error": "force: true or false"}
    _write(conf_path(), {"lat": float(lat), "lon": float(lon), "alt": None if alt is None else float(alt),
                         "force": p.get("force") is True})
    return 200, {"ok": True, "site": state(gps)}


def gps_fix(gps):
    """{lat, lon, alt} of what checks.check_gps() returned when it holds a fix (2D or 3D) with a position, else None."""
    if not isinstance(gps, dict) or (gps.get("mode") or 0) < 2:
        return None
    if not _number(gps.get("lat"), -90, 90) or not _number(gps.get("lon"), -180, 180):
        return None
    if gps["lat"] == 0 and gps["lon"] == 0:   # what a receiver without a position answers: not a place
        return None
    return {"lat": float(gps["lat"]), "lon": float(gps["lon"]), "alt": float(gps["alt"]) if _number(gps.get("alt"), -500, 9000) else None}


def position(gps=None, remember=False, state_dir=None):
    """The position to use now: ({lat, lon, alt, source, since}, None), or (None, why there is none). gps: what
    checks.check_gps() returned (None: the GPS is not asked). source is one of SOURCES. remember: a fix of the GPS is
    kept as the last one (what a schedule does each time it uses one)."""
    c = config()
    typed = c["lat"] is not None
    if typed and c["force"]:
        return {"lat": c["lat"], "lon": c["lon"], "alt": c["alt"], "source": SOURCES[0], "since": None}, None
    last_path = os.path.join(state_dir or STATE_DIR, LAST_FIX)
    fix = gps_fix(gps)
    if fix:
        last = _read(last_path) if remember else {}
        same = all(_number(last.get(k), -180, 180) and abs(last[k] - fix[k]) < 1e-3 for k in ("lat", "lon"))
        if remember and not (same and 0 <= time.time() - (last.get("t") or 0) < 86400):   # (not written again for the same place)
            try:
                _write(last_path, dict(fix, t=time.time(), t_iso=iso(time.time())))
            except OSError:
                pass
        return dict(fix, source=SOURCES[1], since=None), None
    if typed:
        return {"lat": c["lat"], "lon": c["lon"], "alt": c["alt"], "source": SOURCES[2], "since": None}, None
    last = _read(last_path)
    if _number(last.get("lat"), -90, 90) and _number(last.get("lon"), -180, 180):
        return {"lat": float(last["lat"]), "lon": float(last["lon"]), "alt": last.get("alt") if _number(last.get("alt"), -500, 9000) else None,
                "source": SOURCES[3], "since": last.get("t_iso")}, None
    return None, "no position: the GPS has no fix and none is typed (Machine > Site)"


def state(gps=None):
    """What the page shows: the position typed, what the GPS says, and the one that would be used now."""
    pos, why = position(gps)
    return {"typed": config(), "gps": gps_fix(gps), "used": pos, "why_none": why}
