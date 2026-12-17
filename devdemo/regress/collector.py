#!/usr/bin/env python3
"""Collector of the regression bench: gives bench.js to the two pages and writes their records into res/<name>.json.

    python3 devdemo/regress/collector.py [--port 8767]

It listens on this computer only. The pages reach it from another origin, hence the access headers.
"""

import argparse
import http.server
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
RES = os.path.join(HERE, "res")


class Handler(http.server.BaseHTTPRequestHandler):
    def head(self, code, ctype="text/plain"):
        self.send_response(code)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Headers", "*")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", ctype)
        self.end_headers()

    def do_OPTIONS(self):
        self.head(204)

    def do_GET(self):   # bench.js, nothing else
        if os.path.basename(self.path) != "bench.js":
            return self.head(404)
        self.head(200, "text/javascript")
        with open(os.path.join(HERE, "bench.js"), "rb") as f:
            self.wfile.write(f.read())

    def do_POST(self):   # the record of one page, under the name it gives (letters, digits, - and _)
        name = os.path.basename(self.path)
        if not re.match(r"^[A-Za-z0-9_-]{1,40}$", name):
            return self.head(400)
        os.makedirs(RES, exist_ok=True)
        body = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        tmp = os.path.join(RES, name + ".json.part")
        with open(tmp, "wb") as f:
            f.write(body)
        os.replace(tmp, os.path.join(RES, name + ".json"))
        self.head(200)
        self.wfile.write(b"ok")

    def log_message(self, *a):
        pass


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--port", type=int, default=8767)
    a = ap.parse_args()
    print("collector on http://127.0.0.1:%d, records in %s" % (a.port, RES), flush=True)
    http.server.ThreadingHTTPServer(("127.0.0.1", a.port), Handler).serve_forever()
