"""When is it night: the dusk and the dawn of an evening, from the date, the position and how dark it must be.

The night is the time the centre of the Sun stays more than `angle` degrees under the horizon: 6 (civil twilight: the
brightest stars), 12 (nautical: the horizon is no longer seen, most stars are) or 18 (astronomical: the sky is as dark
as it gets). These angles are geometric: no refraction, no height of the site.

Standard library only. The position of the Sun is the low accuracy one of Meeus (Astronomical Algorithms, chapter 25),
good to 0.01 degree between 1950 and 2050: the Sun crosses these angles within a few seconds of the tables of the
almanacs, a minute at most at high latitudes where it crosses them slowly.

An evening is named by its date at the site: the 24 hours searched start at the mean solar noon of that date at the
longitude of the site (12:00 UTC at Greenwich, 11:50 UTC in Paris), whatever the time zone of the machine.
"""
import datetime as dt
import math

TWILIGHTS = {"civil": 6.0, "nautical": 12.0, "astronomical": 18.0}   # degrees under the horizon
DEFAULT = "nautical"
DAY_S = 86400
STEP_S = 60        # the altitude is looked at every minute: a night shorter than that is no night
MARGIN_MAX_S = 6 * 3600


class TwilightError(ValueError):
    pass


def sun_altitude(t, lat, lon):
    """Altitude of the centre of the Sun in degrees (negative under the horizon), without refraction, at the time t
    (seconds since 1970 UTC) seen from lat, lon (degrees, north and east positive)."""
    jd = t / DAY_S + 2440587.5
    c = (jd - 2451545.0) / 36525.0   # centuries since J2000
    rad = math.radians
    mean_long = 280.46646 + c * (36000.76983 + c * 0.0003032)
    anomaly = rad(357.52911 + c * (35999.05029 - 0.0001537 * c))
    centre = ((1.914602 - c * (0.004817 + 0.000014 * c)) * math.sin(anomaly)
              + (0.019993 - 0.000101 * c) * math.sin(2 * anomaly) + 0.000289 * math.sin(3 * anomaly))
    node = rad(125.04 - 1934.136 * c)
    lam = rad(mean_long + centre - 0.00569 - 0.00478 * math.sin(node))   # apparent longitude
    eps = rad(23 + (26 + (21.448 - c * (46.8150 + c * (0.00059 - c * 0.001813))) / 60) / 60 + 0.00256 * math.cos(node))
    ra = math.atan2(math.cos(eps) * math.sin(lam), math.cos(lam))
    dec = math.asin(math.sin(eps) * math.sin(lam))
    sidereal = 280.46061837 + 360.98564736629 * (jd - 2451545.0) + c * c * (0.000387933 - c / 38710000.0)   # Greenwich
    hour_angle = rad((sidereal + lon) % 360.0) - ra
    la = rad(lat)
    s = math.sin(la) * math.sin(dec) + math.cos(la) * math.cos(dec) * math.cos(hour_angle)
    return math.degrees(math.asin(max(-1.0, min(1.0, s))))


def angle_of(twilight):
    """Degrees under the horizon for a name of TWILIGHTS, or for a number between 0 and 18."""
    if isinstance(twilight, str) and twilight in TWILIGHTS:
        return TWILIGHTS[twilight]
    if isinstance(twilight, bool) or not isinstance(twilight, (int, float)) or not 0 <= twilight <= 18:
        raise TwilightError("twilight: one of %s, or degrees under the horizon from 0 to 18" % ", ".join(TWILIGHTS))
    return float(twilight)


def _checked(lat, lon, margin_s):
    for name, v, top in (("latitude", lat, 90), ("longitude", lon, 180)):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not -top <= v <= top:
            raise TwilightError("%s: a number of degrees between -%d and %d" % (name, top, top))
    if isinstance(margin_s, bool) or not isinstance(margin_s, (int, float)) or not math.isfinite(margin_s) \
            or abs(margin_s) > MARGIN_MAX_S:
        raise TwilightError("margin: seconds, between -%d and %d" % (MARGIN_MAX_S, MARGIN_MAX_S))


def noon(date, lon):
    """Mean solar noon of a date at a longitude, seconds since 1970 UTC: where the 24 hours of its evening start."""
    day = dt.datetime(date.year, date.month, date.day, 12, tzinfo=dt.timezone.utc).timestamp()
    return day - lon / 360.0 * DAY_S


def evening(t, lon):
    """The date of the evening a time belongs to: the one whose 24 hours (noon to noon at the longitude) hold it."""
    local = dt.datetime.fromtimestamp(t + lon / 360.0 * DAY_S - DAY_S / 2, dt.timezone.utc)
    return local.date()


def _crossing(t0, t1, lat, lon, limit):
    """The time between t0 and t1 (a minute apart, the Sun on each side of the limit) where it crosses it, to 0.5 s."""
    down = sun_altitude(t0, lat, lon) >= limit
    while t1 - t0 > 0.5:
        m = (t0 + t1) / 2
        if (sun_altitude(m, lat, lon) >= limit) == down:
            t0 = m
        else:
            t1 = m
    return (t0 + t1) / 2


def night(date, lat, lon, twilight=DEFAULT, margin_s=0):
    """The night of the evening of `date` (datetime.date) at lat, lon: None when there is none (the Sun does not go
    that far under the horizon, or the margin takes it all), else a dict:

        start, end   seconds since 1970 UTC: `margin_s` after the dusk and before the dawn (a negative margin starts
                     before the dusk and ends after the dawn), never outside the 24 hours of the evening: the nights
                     of two evenings never overlap
        dusk, dawn   when the Sun crosses the angle, seconds since 1970 UTC; None when it does not: the Sun is already
                     that far under at noon (dusk), or still is at the next noon (dawn). The night then starts or ends
                     at that noon, without margin: the polar night is one night per date, end to end

    Where the polar night starts or ends, the Sun may pass the angle for a few minutes around noon and cut the 24
    hours in two dark times: the night is the longest one."""
    limit = -angle_of(twilight)
    _checked(lat, lon, margin_s)
    w0 = noon(date, lon)
    w1 = w0 + DAY_S
    dark = sun_altitude(w0, lat, lon) < limit
    darks = []   # (dusk or None, dawn or None) of each dark time of the 24 hours
    dusk = None
    t = w0
    while t < w1:
        nxt = min(t + STEP_S, w1)
        if (sun_altitude(nxt, lat, lon) < limit) != dark:
            x = _crossing(t, nxt, lat, lon, limit)
            if dark:
                darks.append((dusk, x))
            dusk, dark = x, not dark
        t = nxt
    if dark:
        darks.append((dusk, None))
    best = None
    for dusk, dawn in darks:
        start = w0 if dusk is None else min(max(dusk + margin_s, w0), w1)
        end = w1 if dawn is None else max(min(dawn - margin_s, w1), w0)
        if end - start >= STEP_S and (best is None or end - start > best["end"] - best["start"]):
            best = {"start": start, "end": end, "dusk": dusk, "dawn": dawn}
    return best


def next_night(now, lat, lon, twilight=DEFAULT, margin_s=0, days=370):
    """The night that is going on at `now` (seconds since 1970 UTC), else the next one: (date of its evening, night()),
    or (None, None) when there is none in the `days` to come. Evenings without night are passed over (each one costs
    a few milliseconds: not something to ask for every request where the Sun does not set for months)."""
    first = evening(now, lon)   # (a night never leaves the 24 hours of its evening)
    for k in range(days + 1):
        date = first + dt.timedelta(days=k)
        n = night(date, lat, lon, twilight, margin_s)
        if n and n["end"] > now:
            return date, n
    return None, None
