import http.server, os, sys
D = os.path.dirname(os.path.abspath(__file__))
class H(http.server.BaseHTTPRequestHandler):
    def _h(self, code, ct="text/plain"):
        self.send_response(code); self.send_header("Access-Control-Allow-Origin", "*"); self.send_header("Access-Control-Allow-Headers", "*")
        self.send_header("Content-Type", ct); self.end_headers()
    def do_OPTIONS(self): self._h(204)
    def do_GET(self):
        self._h(200, "text/javascript"); self.wfile.write(open(os.path.join(D, os.path.basename(self.path) or "harness.js"), "rb").read())
    def do_POST(self):
        name = os.path.basename(self.path) or "out"
        os.makedirs(os.path.join(D, "res"), exist_ok=True)
        open(os.path.join(D, "res", name + ".json"), "wb").write(self.rfile.read(int(self.headers.get("Content-Length", 0))))
        self._h(200); self.wfile.write(b"ok")
    def log_message(self, *a): pass
http.server.ThreadingHTTPServer(("127.0.0.1", 8767), H).serve_forever()
