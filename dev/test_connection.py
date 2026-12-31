#!/usr/bin/env python3
"""Tests of the connections of the dashboard (meteorlink/web.py): one connection serves the requests of a browser one
after the other, and is closed with the answer whenever what follows on it could not be read as a request.
python3 dev/test_connection.py"""
import io
import json
import os
import socket
import sys
import tempfile
import threading
import time
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
sys.dont_write_bytecode = True
from meteorlink import web  # noqa: E402
from meteorlink.core import Server  # noqa: E402
from meteorlink.machine import cores  # noqa: E402

CHECKS = [0, 0]


def check(what, ok, detail=""):
    CHECKS[0] += 1
    CHECKS[1] += not ok
    print("  %s  %s%s" % ("ok  " if ok else "FAIL", what, (" -- " + str(detail)[:300]) if not ok and detail else ""))


class Wire:
    """A connection driven by hand: what is sent and what comes back are seen as they are."""

    def __init__(self, port):
        self.so = socket.create_connection(("127.0.0.1", port), timeout=10)
        self.f = self.so.makefile("rb")

    def ask(self, method, path, body=None, version="1.1", headers=()):
        """(status line, headers in lower case, body) of the answer; the body is read by its announced length."""
        head = ["%s %s HTTP/%s" % (method, path, version), "Host: 127.0.0.1"] + list(headers)
        if body is not None:
            head.append("Content-Length: %d" % len(body))
        self.so.sendall(("\r\n".join(head) + "\r\n\r\n").encode() + (body or b""))
        return self.answer()

    def answer(self):
        status, hd = self.f.readline().decode().strip(), {}
        while True:
            line = self.f.readline().decode().strip()
            if not line:
                break
            k, _, v = line.partition(":")
            hd.setdefault(k.strip().lower(), []).append(v.strip())
        return status, hd, self.f.read(int(hd["content-length"][0])) if "content-length" in hd else None

    def closed(self, secs=3):
        """The other side closed the connection (nothing more comes, within secs)."""
        self.so.settimeout(secs)
        try:
            return self.f.read(1) == b""
        except (socket.timeout, OSError):
            return False

    def close(self):
        self.f.close()
        self.so.close()


JSON = ["Content-Type: application/json"]


def test_waiting():
    """A page opens 6 connections at once and the live view one per image: while the server is late to take them
    (a machine busy with a night), they wait. With the 5 of the standard library the system dropped the next ones, and
    the browser asked again one second later."""
    srv = Server(("127.0.0.1", 0), web.Handler)   # (nothing takes the connections: serve_forever is not started)
    held = []
    try:
        for _ in range(40):
            c = socket.socket()
            c.settimeout(0.5)
            try:
                c.connect(("127.0.0.1", srv.server_port))
            except OSError:
                c.close()
                break
            held.append(c)
        check("40 connections wait while the server takes none (5 before)", len(held) == 40 and Server.request_queue_size >= 64, len(held))
        check("its threads end with the program", srv.daemon_threads is True)
    finally:
        for c in held:
            c.close()
        srv.server_close()


def test_connections(tmp):
    srv = Server(("127.0.0.1", 0), web.Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    port = srv.server_port
    with mock.patch.object(web, "STATE_DIR", tmp), mock.patch.dict(os.environ, XDG_CONFIG_HOME=tmp):
        w = Wire(port)
        a = [w.ask("GET", p) for p in ("/ui/machine.css", "/api/machine/cores", "/nothing/here", "/", "/app/main.js")]
        check("five requests on one connection: each answered, in order", [x[0].split()[1] for x in a] == ["200", "200", "404", "200", "200"]
              and json.loads(a[1][2])["cores"] and a[0][2] == open(os.path.join(ROOT, "static", "ui", "machine.css"), "rb").read(), [x[0] for x in a])
        check("every answer is HTTP/1.1, says its length, and does not close the connection",
              all(x[0].startswith("HTTP/1.1 ") and "content-length" in x[1] and "connection" not in x[1] for x in a), [x[1].get("connection") for x in a])
        s, hd, body = w.ask("POST", "/api/nothing", b"{}", headers=JSON)
        check("a POST read whole (route unknown, 404): the connection stays", s.split()[1] == "404" and "connection" not in hd, (s, hd))
        s, hd, body = w.ask("POST", "/api/sounds/test", b"{not json", headers=JSON)
        check("a body that is not JSON was read whole (400): the connection stays", s.split()[1] == "400" and "connection" not in hd, (s, hd))
        s, hd, body = w.ask("GET", "/api/machine/cores")
        check("the request after them on the same connection", s.split()[1] == "200" and json.loads(body)["cores"], s)
        # refused before the body is read: that body must not be taken for the next request
        s, hd, body = w.ask("POST", "/api/sounds/test", b"GET /ui/machine.css HTTP/1.1\r\nHost: x\r\n\r\n", headers=["Content-Type: text/plain"])
        check("a POST refused before its body is read (415) closes the connection, and says so",
              s.split()[1] == "415" and hd.get("connection") == ["close"] and w.closed(), (s, hd))
        w.close()
        for what, kw in (("from another site (403)", dict(headers=JSON + ["Origin: http://elsewhere.example"])),
                         ("with a length that is not a number (400)", dict(headers=JSON + ["Content-Length: many"], body=None)),
                         ("sent by pieces, without a length", dict(headers=JSON + ["Transfer-Encoding: chunked"], body=None))):
            w = Wire(port)
            s, hd, body = w.ask("POST", "/api/nothing", **dict(dict(body=b"{}"), **kw))
            check("a POST %s closes the connection" % what, hd.get("connection") == ["close"] and w.closed(), (s, hd))
            w.close()
        w = Wire(port)
        s, hd, body = w.ask("POST", "/api/nothing", b"x" * 100, headers=JSON + ["Content-Length: %d" % (web.MAX_BODY + 1)])
        check("a POST larger than allowed (413) closes the connection", s.split()[1] == "413" and hd.get("connection") == ["close"], (s, hd))
        w.close()
        w = Wire(port)
        s, hd, body = w.ask("GET", "/api/machine/cores", version="1.0")
        check("a request in HTTP/1.0: answered, the connection closed and said so", s.split()[1] == "200" and hd.get("connection") == ["close"] and w.closed(), (s, hd))
        w.close()
        w = Wire(port)
        s, hd, body = w.ask("GET", "/api/machine/cores", headers=["Connection: close"])
        check("a request that asks to close", s.split()[1] == "200" and hd.get("connection") == ["close"] and w.closed(), (s, hd))
        w.close()
        # during a night an image is made by a thread of a low priority, not by the one of the request: the connection
        # is kept, and serves the next requests at the priority it always had
        night, low, made = cores.Gate(lambda: True, 4), threading.local(), []

        def frame(q):
            made.append((threading.current_thread().name, cores.lowered()))
            raise ValueError("no such night")
        with mock.patch.object(web, "GATE", night), mock.patch.object(cores, "lower_thread", lambda: setattr(low, "on", True)), \
                mock.patch.object(cores, "lowered", lambda: getattr(low, "on", False)), mock.patch.object(web, "replay_frame", frame):
            w = Wire(port)
            s1, hd1, _ = w.ask("GET", "/api/machine/cores")
            s2, hd2, _ = w.ask("GET", "/api/replay/frame.png?folder=/x&g=1")
            s3, hd3, _ = w.ask("GET", "/api/replay/frame.png?folder=/x&g=2")
            s4, hd4, _ = w.ask("GET", "/api/machine/cores")
            check("images during a night: made by a low thread, and the connection is kept for what follows",
                  [s.split()[1] for s in (s1, s2, s3, s4)] == ["200", "404", "404", "200"] and made == [("gate-low", True)] * 2
                  and not any("connection" in h for h in (hd1, hd2, hd3, hd4)) and not w.closed(), (s2, hd2, s4, hd4, made))
            w.close()
            # should the thread of a request be lowered all the same, it must not serve the next request
            def lowers(q):   # an answer like any other (404), by a thread that lowered itself
                cores.lower_thread()
                raise ValueError("no such night")
            with mock.patch.object(web, "replay_frame", lowers), mock.patch.object(web, "GATE", cores.Gate(lambda: False)):
                w = Wire(port)
                s1, hd1, _ = w.ask("GET", "/api/machine/cores")
                s2, hd2, _ = w.ask("GET", "/api/replay/frame.png?folder=/x&g=1")
                check("a request whose own thread was lowered closes the connection, the request before it did not",
                      "connection" not in hd1 and s2.split()[1] == "404" and hd2.get("connection") == ["close"] and w.closed(), (hd1, s2, hd2))
                w.close()
        w = Wire(port)
        s, hd, _ = w.ask("GET", "/api/replay/frame.png?folder=/x&g=1")
        check("an image outside a night keeps the connection", s.split()[1] == "404" and "connection" not in hd and not cores.lowered(), (s, hd))
        w.close()
        # an answer that fails: nothing else on that connection
        with mock.patch.object(web.Handler, "get_cores", lambda self, q: 1 / 0):
            routes = dict(web.Handler.GET, **{"/api/machine/cores": web.Handler.get_cores})
            with mock.patch.object(web.Handler, "GET", routes):
                w = Wire(port)
                s, hd, body = w.ask("GET", "/api/machine/cores")
                check("a route that fails: 500, said, the connection closed", s.split()[1] == "500" and "ZeroDivisionError" in json.loads(body)["error"]
                      and hd.get("connection") == ["close"] and w.closed(), (s, hd))
                w.close()
        # an answer that fails once it has started: nothing is written after it
        def half(self, q):
            self.send_response(200)
            self.send_header("Content-Length", "100")
            self.end_headers()
            self.wfile.write(b"x" * 40)
            raise ValueError("stopped")
        with mock.patch.object(web.Handler, "GET", dict(web.Handler.GET, **{"/api/machine/cores": half})):
            w = Wire(port)
            w.so.sendall(b"GET /api/machine/cores HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
            w.so.settimeout(5)
            got = w.f.read()
            check("an answer that fails after its start: what was sent, then the connection closed, no second answer",
                  got.count(b"HTTP/1.1") == 1 and got.endswith(b"x" * 40), got[-80:])
            w.close()
        w = Wire(port)
        s, hd, body = w.ask("GET", "/api/machine/cores", body=b"GET /ui/machine.css HTTP/1.1\r\nHost: x\r\n\r\n")
        check("a GET with a body closes the connection", s.split()[1] == "200" and hd.get("connection") == ["close"] and w.closed(), (s, hd))
        w.close()
        w = Wire(port)
        s, hd, body = w.ask("GET", "/api/machine/cores")
        check("a kept connection says for how long", hd.get("keep-alive") == ["timeout=55"], hd)
        w.close()
        # the cookie of a first visit is of its request, not of every answer that follows on the connection
        with mock.patch.object(web, "build_status", lambda: {}):
            w = Wire(port)
            s1, hd1, _ = w.ask("GET", "/api/status")
            s2, hd2, _ = w.ask("GET", "/api/machine/cores")
            check("the cookie of a first visit comes once", s1.split()[1] == "200" and len(hd1.get("set-cookie", [])) == 1 and "set-cookie" not in hd2, (s1, hd1, hd2))
            w.close()
        # a connection left open and silent
        with mock.patch.object(web.Handler, "timeout", 0.4):
            w = Wire(port)
            s, hd, _ = w.ask("GET", "/api/machine/cores")
            t0 = time.monotonic()
            gone = w.closed(5)
            check("a silent connection is closed after its time (%.1f s)" % (time.monotonic() - t0), s.split()[1] == "200" and gone and time.monotonic() - t0 < 3)
            w.close()
        # many connections kept open at once do not hold each other
        ws = [Wire(port) for _ in range(12)]
        ok = all(w.ask("GET", "/api/machine/cores")[0].split()[1] == "200" for _ in range(3) for w in ws)
        check("twelve connections kept open, asked in turn three times", ok)
        [w.close() for w in ws]
    srv.shutdown()
    srv.server_close()


def test_errors():
    """What the server writes in the journal of an error of the thread of a request."""
    srv, said = Server(("127.0.0.1", 0), web.Handler), []
    try:
        for e in (ConnectionResetError(104, "reset"), BrokenPipeError(32, "pipe"), TimeoutError(), ValueError("a fault of the program")):
            err = io.StringIO()
            with mock.patch.object(sys, "stderr", err):
                try:
                    raise e
                except Exception:   # noqa: BLE001
                    srv.handle_error(None, ("192.0.2.7", 5))
            said.append(err.getvalue())
        check("a browser that goes away writes nothing in the journal; a fault of the program does, whole", said[:3] == [""] * 3
              and "Traceback" in said[3] and "a fault of the program" in said[3], said)
    finally:
        srv.server_close()


test_waiting()
test_errors()
with tempfile.TemporaryDirectory() as d:
    test_connections(d)
print("%d checks, %d failed" % tuple(CHECKS))
sys.exit(1 if CHECKS[1] else 0)
