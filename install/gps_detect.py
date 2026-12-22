#!/usr/bin/env python3
"""Find the GPS receiver among serial devices: listen to each of them at the usual speeds, and print one line
"DEVICE SPEED PROTOCOL" per receiver recognized (used by the step gps of install.sh, as root: a serial device belongs
to the group dialout). Nothing is ever sent to a device. Standard library only.

    python3 install/gps_detect.py /dev/serial/by-id/usb-...
"""

import os
import re
import select
import sys
import termios
import time
import tty

SPEEDS = (4800, 9600, 38400, 115200, 57600, 19200)
LISTEN_S = 2.5                      # a receiver talks once per second
NMEA = re.compile(rb"\$((?:G[A-Z]|BD|QZ)[A-Z]{3},[^*\r\n$]{0,90})\*([0-9A-Fa-f]{2})")


def nmea(data):
    """True when data holds an NMEA sentence of a satellite receiver, its checksum right."""
    for body, given in NMEA.findall(data):
        x = 0
        for b in body:
            x ^= b
        if x == int(given, 16):
            return True
    return False


def ubx(data):
    """True when data holds a u-blox binary message, its checksum right."""
    i = data.find(b"\xb5\x62")
    while i >= 0:
        n = int.from_bytes(data[i + 4:i + 6], "little")
        msg, a, b = data[i + 2:i + 6 + n], 0, 0
        for v in msg:
            a = (a + v) & 255
            b = (b + a) & 255
        if len(data) >= i + 8 + n and data[i + 6 + n:i + 8 + n] == bytes((a, b)):
            return True
        i = data.find(b"\xb5\x62", i + 1)
    return False


def sirf(data):
    """True when data holds a SiRF binary message, its checksum right."""
    i = data.find(b"\xa0\xa2")
    while i >= 0:
        n = int.from_bytes(data[i + 2:i + 4], "big")
        body, end = data[i + 4:i + 4 + n], data[i + 4 + n:i + 8 + n]
        if 0 < n < 1024 and len(end) == 4 and end == (sum(body) & 0x7fff).to_bytes(2, "big") + b"\xb0\xb3":
            return True
        i = data.find(b"\xa0\xa2", i + 1)
    return False


def listen(fd, speed, seconds):
    """What the device says at that speed: "NMEA", "UBX", "SiRF" or None."""
    tty.setraw(fd)
    at = termios.tcgetattr(fd)
    at[2] |= termios.CLOCAL | termios.CREAD
    at[4] = at[5] = getattr(termios, "B%d" % speed)
    termios.tcsetattr(fd, termios.TCSAFLUSH, at)
    data, end = b"", time.monotonic() + seconds
    while time.monotonic() < end:
        if select.select([fd], [], [], max(0.0, end - time.monotonic()))[0]:
            got = os.read(fd, 4096)
            if not got:
                return None          # unplugged
            data += got
            if nmea(data):
                return "NMEA"
            if ubx(data):
                return "UBX"
            if sirf(data):
                return "SiRF"
    return None


def detect(path, speeds=SPEEDS, seconds=LISTEN_S):
    """(speed, protocol) of the receiver on that device, None when nothing was recognized."""
    try:
        fd = os.open(path, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    except OSError as e:
        print("%s: %s" % (path, e.strerror), file=sys.stderr)
        return None
    try:
        before = termios.tcgetattr(fd)
        try:
            for speed in speeds:
                proto = listen(fd, speed, seconds)
                if proto:
                    return speed, proto
        finally:
            termios.tcsetattr(fd, termios.TCSANOW, before)
    except (OSError, termios.error) as e:
        print("%s: %s" % (path, e), file=sys.stderr)
    finally:
        os.close(fd)
    return None


if __name__ == "__main__":
    for dev in sys.argv[1:]:
        r = detect(dev)
        if r:
            print(dev, r[0], r[1], flush=True)
