#!/usr/bin/env python3
"""The night of an evening (meteorlink/campaign/twilight.py): against published tables, and the cases without night.

The reference times were read on 2026-12-25 from two services, for eight places and dates:
    USNO  the Astronomical Applications API of the US Naval Observatory (civil twilight only, to the minute)
    SS    api.sunrise-sunset.org (the three twilights, to the second; its accuracy is not stated)
A time must be within 60 s of each reference that gives it.
"""
import datetime as dt
import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from meteorlink.campaign import twilight as tw  # noqa: E402

FAILED = []
N = [0]


def check(what, ok, detail=""):
    N[0] += 1
    print("  %s  %s" % ("ok  " if ok else "FAIL", what))
    if not ok:
        FAILED.append(what)
        if detail:
            print("        %s" % (detail,))


def utc(s):
    return dt.datetime.strptime(s, "%Y-%m-%d %H:%M:%S").replace(tzinfo=dt.timezone.utc).timestamp()


def day(s):
    return dt.date(*map(int, s.split("-")))


PARIS, SYDNEY, TROMSO, QUITO, LA_SILLA, HELSINKI = (48.85, 2.35), (-33.87, 151.21), (69.65, 18.96), (-0.22, -78.51), (-29.26, -70.73), (60.17, 24.94)
# (place, evening, twilight, dusk or dawn, the time, source)
REFERENCES = [
    (PARIS, "2026-12-13", "civil", "dusk", "2026-12-13 16:30:53", "SS"), (PARIS, "2026-12-13", "civil", "dusk", "2026-12-13 16:31:00", "USNO"),
    (PARIS, "2026-12-13", "nautical", "dusk", "2026-12-13 17:11:12", "SS"), (PARIS, "2026-12-13", "astronomical", "dusk", "2026-12-13 17:49:37", "SS"),
    (PARIS, "2026-12-12", "civil", "dawn", "2026-12-13 06:58:38", "SS"), (PARIS, "2026-12-12", "civil", "dawn", "2026-12-13 06:58:00", "USNO"),
    (PARIS, "2026-12-12", "nautical", "dawn", "2026-12-13 06:18:19", "SS"), (PARIS, "2026-12-12", "astronomical", "dawn", "2026-12-13 05:39:53", "SS"),
    (PARIS, "2027-06-21", "civil", "dusk", "2027-06-21 20:40:23", "SS"), (PARIS, "2027-06-21", "civil", "dusk", "2027-06-21 20:40:00", "USNO"),
    (PARIS, "2027-06-21", "nautical", "dusk", "2027-06-21 21:41:06", "SS"),
    (PARIS, "2027-06-20", "civil", "dawn", "2027-06-21 03:04:22", "SS"), (PARIS, "2027-06-20", "civil", "dawn", "2027-06-21 03:04:00", "USNO"),
    (PARIS, "2027-06-20", "nautical", "dawn", "2027-06-21 02:03:38", "SS"),
    (SYDNEY, "2027-03-20", "civil", "dusk", "2027-03-20 08:32:33", "SS"), (SYDNEY, "2027-03-20", "civil", "dusk", "2027-03-20 08:32:00", "USNO"),
    (SYDNEY, "2027-03-20", "nautical", "dusk", "2027-03-20 09:01:39", "SS"), (SYDNEY, "2027-03-20", "astronomical", "dusk", "2027-03-20 09:31:05", "SS"),
    (SYDNEY, "2027-03-20", "civil", "dawn", "2027-03-20 19:34:00", "USNO"),
    (SYDNEY, "2027-03-19", "civil", "dawn", "2027-03-19 19:33:03", "SS"), (SYDNEY, "2027-03-19", "nautical", "dawn", "2027-03-19 19:03:57", "SS"),
    (SYDNEY, "2027-03-19", "astronomical", "dawn", "2027-03-19 18:34:31", "SS"),
    (TROMSO, "2026-12-21", "civil", "dusk", "2026-12-21 12:53:11", "SS"), (TROMSO, "2026-12-21", "civil", "dusk", "2026-12-21 12:53:00", "USNO"),
    (TROMSO, "2026-12-21", "nautical", "dusk", "2026-12-21 14:37:39", "SS"), (TROMSO, "2026-12-21", "astronomical", "dusk", "2026-12-21 15:56:00", "SS"),
    (TROMSO, "2026-12-20", "civil", "dawn", "2026-12-21 08:31:12", "SS"), (TROMSO, "2026-12-20", "civil", "dawn", "2026-12-21 08:31:00", "USNO"),
    (TROMSO, "2026-12-20", "nautical", "dawn", "2026-12-21 06:46:44", "SS"), (TROMSO, "2026-12-20", "astronomical", "dawn", "2026-12-21 05:28:23", "SS"),
    (QUITO, "2027-09-23", "civil", "dusk", "2027-09-23 23:30:24", "SS"), (QUITO, "2027-09-23", "civil", "dusk", "2027-09-23 23:30:00", "USNO"),
    (QUITO, "2027-09-23", "nautical", "dusk", "2027-09-23 23:54:24", "SS"), (QUITO, "2027-09-23", "astronomical", "dusk", "2027-09-24 00:18:24", "SS"),
    (QUITO, "2027-09-22", "civil", "dawn", "2027-09-23 10:42:24", "SS"), (QUITO, "2027-09-22", "civil", "dawn", "2027-09-23 10:43:00", "USNO"),
    (QUITO, "2027-09-22", "nautical", "dawn", "2027-09-23 10:18:24", "SS"), (QUITO, "2027-09-22", "astronomical", "dawn", "2027-09-23 09:54:24", "SS"),
    (LA_SILLA, "2027-01-15", "civil", "dusk", "2027-01-16 00:12:51", "SS"), (LA_SILLA, "2027-01-14", "civil", "dusk", "2027-01-15 00:13:00", "USNO"),
    (LA_SILLA, "2027-01-15", "nautical", "dusk", "2027-01-16 00:44:46", "SS"), (LA_SILLA, "2027-01-15", "astronomical", "dusk", "2027-01-16 01:18:29", "SS"),
    (LA_SILLA, "2027-01-14", "civil", "dawn", "2027-01-15 09:31:45", "SS"), (LA_SILLA, "2027-01-14", "civil", "dawn", "2027-01-15 09:32:00", "USNO"),
    (LA_SILLA, "2027-01-14", "nautical", "dawn", "2027-01-15 08:59:50", "SS"), (LA_SILLA, "2027-01-14", "astronomical", "dawn", "2027-01-15 08:26:07", "SS"),
    (HELSINKI, "2027-06-21", "civil", "dusk", "2027-06-21 21:42:16", "SS"), (HELSINKI, "2027-06-21", "civil", "dusk", "2027-06-21 21:42:00", "USNO"),
    (HELSINKI, "2027-06-21", "civil", "dawn", "2027-06-21 23:02:00", "USNO"), (HELSINKI, "2027-06-20", "civil", "dawn", "2027-06-20 23:01:44", "SS"),
]
# no night: the Sun does not go that far under the horizon (both services say so)
NO_NIGHT = [(PARIS, "2027-06-21", "astronomical"), (TROMSO, "2027-06-21", "civil"), (TROMSO, "2027-06-21", "nautical"),
            (TROMSO, "2027-06-21", "astronomical"), (HELSINKI, "2027-06-21", "nautical"), (HELSINKI, "2027-06-21", "astronomical")]


def test_references():
    worst = {}
    for (lat, lon), date, name, which, when, src in REFERENCES:
        n = tw.night(day(date), lat, lon, name)
        d = None if not n or n[which] is None else n[which] - utc(when)
        if d is not None:
            worst[src] = max(worst.get(src, 0), abs(d))
        check("%-4s %6.2f %7.2f evening %s %-12s %s %s" % (src, lat, lon, date, name, which, when), d is not None and abs(d) <= 60,
              "no such time" if d is None else "%+.0f s" % d)
    print("  largest difference: %s" % ", ".join("%s %.0f s" % kv for kv in sorted(worst.items())))
    for (lat, lon), date, name in NO_NIGHT:
        check("no night: %6.2f %7.2f evening %s %s" % (lat, lon, date, name), tw.night(day(date), lat, lon, name) is None)


def test_night():
    lat, lon = PARIS
    d = day("2026-12-13")
    n = tw.night(d, lat, lon)
    check("the default is the nautical twilight", n == tw.night(d, lat, lon, "nautical") == tw.night(d, lat, lon, 12))
    check("at the dusk and at the dawn the Sun is at the angle", all(abs(tw.sun_altitude(n[k], lat, lon) + 12) < 0.001 for k in ("dusk", "dawn")))
    check("without margin the night is from the dusk to the dawn", (n["start"], n["end"]) == (n["dusk"], n["dawn"]))
    check("the Sun stays under the angle all night", all(tw.sun_altitude(n["start"] + k, lat, lon) < -12 for k in range(30, int(n["end"] - n["start"]) - 30, 300)))
    c, a = tw.night(d, lat, lon, "civil"), tw.night(d, lat, lon, "astronomical")
    check("civil, nautical, astronomical: each night inside the one before", c["start"] < n["start"] < a["start"] < a["end"] < n["end"] < c["end"])
    m = tw.night(d, lat, lon, margin_s=1800)
    check("a margin starts later and ends earlier; the dusk and the dawn stay", (m["start"], m["end"], m["dusk"], m["dawn"]) == (n["start"] + 1800, n["end"] - 1800, n["dusk"], n["dawn"]))
    m = tw.night(d, lat, lon, margin_s=-600)
    check("a negative margin starts before the dusk and ends after the dawn", (m["start"], m["end"]) == (n["start"] - 600, n["end"] + 600))
    short = tw.night(day("2027-06-21"), *HELSINKI, "civil")   # 80 minutes of civil night
    check("a margin that takes the whole night: no night", 4000 < short["end"] - short["start"] < 5500 and tw.night(day("2027-06-21"), *HELSINKI, "civil", 2700) is None)
    check("the night is within the 24 hours of its evening", all(
        tw.noon(dd, lo) <= x["start"] < x["end"] <= tw.noon(dd, lo) + 86400
        for la, lo in (PARIS, SYDNEY, QUITO, LA_SILLA, (40.0, 180.0), (40.0, -180.0), (-45.0, 179.9))
        for dd in (day("2027-01-01") + dt.timedelta(days=k) for k in range(0, 365, 7)) for x in [tw.night(dd, la, lo)]))
    # every evening of a year, at many latitudes: no error, and nights that follow each other without overlap
    bad = []
    for la in (-89.9, -78, -66.6, -50, -23.4, 0, 23.4, 45, 58, 66.6, 71, 80, 90):
        for name in tw.TWILIGHTS:
            prev = None
            for k in range(366):
                dd = day("2027-01-01") + dt.timedelta(days=k)
                x = tw.night(dd, la, 10.0, name)
                if x and (x["end"] - x["start"] > 86400 or x["end"] <= x["start"] or (prev and x["start"] < prev - 1e-6)):
                    bad.append((la, name, dd, x))
                prev = x["end"] if x else prev
    check("a year at 13 latitudes, the three twilights: at most 24 hours, no overlap", not bad, bad[:2])
    # the same with the largest negative margin, and every dark time of a year belongs to a night, but for the short
    # one the Sun cuts off around noon where the polar night starts or ends
    bad, lost = [], []
    for la in (-80, -66.6, -30, 0, 48.85, 60, 69.65, 77.8, 85):
        for name in tw.TWILIGHTS:
            prev = None
            for k in range(366):
                dd = day("2027-01-01") + dt.timedelta(days=k)
                x = tw.night(dd, la, 19.0, name)
                w = tw.night(dd, la, 19.0, name, -tw.MARGIN_MAX_S)
                if w and (w["end"] - w["start"] > 86400 or (prev and w["start"] < prev) or not x or w["start"] > x["start"] or w["end"] < x["end"]):
                    bad.append((la, name, dd, w))
                prev = w["end"] if w else prev
                w0 = tw.noon(dd, 19.0)
                out = sum(1 for m in range(0, 1440, 10) if tw.sun_altitude(w0 + 60 * m + 30, la, 19.0) < -tw.TWILIGHTS[name] - 0.05
                          and not (x and x["start"] <= w0 + 60 * m + 30 <= x["end"]))
                if out > 4:
                    lost.append((la, name, dd, out))
    check("a margin of -6 h: the nights of two evenings never overlap, none is over 24 hours, each holds the night without margin", not bad, bad[:2])
    check("every dark time of a year is in a night (9 latitudes), but for 40 minutes at most around noon", not lost, lost[:3])
    x = tw.night(day("2027-01-28"), 77.8, 19.0, "civil")   # the Sun passes -6 degrees for a few minutes around noon
    check("the end of the polar night: the night is the long dark time, not the few minutes before the Sun shows",
          x and x["end"] - x["start"] > 20 * 3600 and x["dusk"] is not None, x)
    p = tw.night(day("2026-12-21"), 80.0, 10.0)   # the polar night
    check("the polar night: one night per date, from noon to noon, no dusk nor dawn",
          p["dusk"] is None and p["dawn"] is None and p["end"] - p["start"] == 86400 and p["start"] == tw.noon(day("2026-12-21"), 10.0))
    check("... and the margin does not shorten it", tw.night(day("2026-12-21"), 80.0, 10.0, margin_s=3600) == p)
    check("the midnight Sun: no night", tw.night(day("2027-06-21"), 80.0, 10.0, "civil") is None)


def test_evening():
    check("the noon of the evening: 12:00 UTC at Greenwich, earlier to the east", tw.noon(day("2027-03-01"), 0) == utc("2027-03-01 12:00:00")
          and tw.noon(day("2027-03-01"), 15) == utc("2027-03-01 11:00:00") and tw.noon(day("2027-03-01"), -90) == utc("2027-03-01 18:00:00"))
    ok = all(tw.evening(tw.noon(d, lon) + s, lon) == d for lon in (-180, -70.73, 0, 2.35, 151.21, 180) for d in (day("2026-12-31"), day("2027-02-28"))
             for s in (0, 1, 43200, 86399))
    check("the evening of a time: the date whose 24 hours hold it", ok and tw.evening(tw.noon(day("2027-01-01"), 2.35) - 1, 2.35) == day("2026-12-31"))
    lat, lon = PARIS
    n13 = tw.night(day("2026-12-13"), lat, lon)
    check("next night, in the afternoon: the one of this evening", tw.next_night(utc("2026-12-13 14:00:00"), lat, lon) == (day("2026-12-13"), n13))
    check("... during the night, and after midnight: the one going on", tw.next_night(n13["start"] + 60, lat, lon)[0] == day("2026-12-13")
          and tw.next_night(utc("2026-12-14 03:00:00"), lat, lon) == (day("2026-12-13"), n13))
    check("... at its end: the next one", tw.next_night(n13["end"], lat, lon)[0] == day("2026-12-14"))
    check("... with a negative margin, between the dawn and the end: still the one going on",
          tw.next_night(n13["dawn"] + 300, lat, lon, margin_s=-600)[0] == day("2026-12-13"))
    dd, x = tw.next_night(utc("2027-06-01 12:00:00"), *TROMSO)   # no nautical night in Tromso from April to the end of August
    check("evenings without night are passed over (Tromso in June: the next nautical night is around the 1st of September)",
          dd and day("2027-08-28") <= dd <= day("2027-09-03") and x["end"] - x["start"] < 3 * 3600, dd)
    check("no night in the days asked for: none", tw.next_night(utc("2027-06-01 12:00:00"), *TROMSO, days=30) == (None, None))


def test_refused():
    d = day("2027-01-01")
    for what, f in (("a latitude out of range", lambda: tw.night(d, 91, 0)), ("a longitude out of range", lambda: tw.night(d, 0, 181)),
                    ("a position that is not a number", lambda: tw.night(d, "48", 2)), ("nan", lambda: tw.night(d, math.nan, 2)),
                    ("true for a number", lambda: tw.night(d, True, 2)), ("an unknown twilight", lambda: tw.night(d, 48, 2, "dark")),
                    ("an angle over 18", lambda: tw.night(d, 48, 2, 19)), ("a margin of a day", lambda: tw.night(d, 48, 2, margin_s=86400))):
        try:
            f()
            check("refused: " + what, False)
        except tw.TwilightError:
            check("refused: " + what, True)
    check("the names and their angles", tw.TWILIGHTS == {"civil": 6, "nautical": 12, "astronomical": 18} and tw.DEFAULT == "nautical" and tw.angle_of("civil") == 6)


def main():
    for t in (test_references, test_night, test_evening, test_refused):
        print(t.__name__)
        t()
    print("%d checks, %d failed" % (N[0], len(FAILED)))
    return 1 if FAILED else 0


if __name__ == "__main__":
    sys.exit(main())
