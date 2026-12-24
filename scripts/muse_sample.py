"""Disposable A-09 public samples. No account, task store, Core or chat identity."""

import json
import re
import secrets
import time
from http.server import BaseHTTPRequestHandler, HTTPServer


SAMPLE_DELAY = 15
WINDOW = 30 * 60


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def respond(self, status, payload):
        data = json.dumps(payload, separators=(",", ":")).encode("ascii")
        self.send_response_only(status)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(data)
        self.close_connection = True

    def process(self):
        server = self.server
        if server.finished():
            return self.respond(410, {"error": "closed"})
        server.requests += 1
        content_length = self.headers.get("Content-Length", "0")
        try:
            length = int(content_length)
        except ValueError:
            length = -1
        if 0 <= length <= 8192:
            self.rfile.read(length)
        if (self.command, self.path) not in (("POST", "/submit"), ("GET", "/result")):
            return self.respond(404, {"error": "not-found"})
        samples = self.headers.get_all("X-Tankei-Sample", [])
        refs = self.headers.get_all("X-Tankei-Ref", [])
        if (any(name in self.headers for name in ("Authorization", "Cookie", "Transfer-Encoding"))
                or self.headers.get_all("Content-Length", ["0"]) != ["0"]
                or samples not in (["A"], ["B"])
                or (self.command == "POST" and refs)
                or (self.command == "GET" and (len(refs) != 1
                    or not re.fullmatch(r"demo-[0-9a-f]{16}", refs[0])))):
            return self.respond(400, {"error": "invalid"})
        self.respond(*server.exchange(self.command, samples[0], refs[0] if refs else None))

    do_POST = do_GET = process


class Fixture(HTTPServer):
    """Serialize two public samples; refs correlate responses, never authorize a user."""

    allow_reuse_address = False
    limit = 12

    def __init__(self, *, clock=time.monotonic, port=0):
        super().__init__(("127.0.0.1", port), _Handler)
        self.clock = clock
        self.deadline = clock() + WINDOW
        self.requests = self.accepted = 0
        self.submissions = {}
        self.results = {}
        self.timeout = 0.25

    def get_request(self):
        sock, address = super().get_request()
        sock.settimeout(2)
        return sock, address

    def finished(self):
        return self.clock() >= self.deadline or self.requests >= self.limit or len(self.results) == 2

    def exchange(self, method, sample, ref):
        now = self.clock()
        if now >= self.deadline:
            return 410, {"error": "closed"}
        if method == "POST":
            if sample in self.submissions:
                return 409, {"error": "duplicate"}
            ref = "demo-" + secrets.token_hex(8)
            self.submissions[sample] = (ref, now)
            self.accepted += 1
            return 202, {"state": "accepted", "sample": sample, "ref": ref}

        if sample not in self.submissions or self.submissions[sample][0] != ref:
            return 409, {"error": "no-match"}
        if sample in self.results:
            return 410, {"error": "closed"}
        elapsed = now - self.submissions[sample][1]
        if elapsed < SAMPLE_DELAY:
            return 425, {"error": "pending"}
        # One response per fixture is a traffic cap, not a delivery acknowledgement.
        data = {"state": "completed", "sample": sample, "ref": ref,
                "result": "A09-FAKE-" + sample, "proof": secrets.token_hex(8),
                "elapsed_ms": int(elapsed * 1000)}
        self.results[sample] = data
        self.accepted += 1
        return 200, data
