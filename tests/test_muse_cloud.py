"""A-09 C opt-in probe: real loopback HTTPS and PostgreSQL, synthetic grants only."""

import hashlib
import json
import secrets
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from datetime import UTC, datetime, timedelta
from http.client import HTTPSConnection
from pathlib import Path
from uuid import UUID, uuid4

import uvicorn

from tankei_core import recovery
from tankei_core.config import Config, HOST
from tankei_core.execution import LocalMapTool, execute
from tankei_core.permissions import Scope, confirm
from test_core_http import pair, sandbox
from test_core_startup import CORE

ROOT = CORE.parents[1]
sys.path.insert(0, str(ROOT / "scripts"))


def https_probe(config, run_id):
    from muse_cloud import create_probe
    return https_server(create_probe(config, run_id))


@contextmanager
def https_server(app):
    prefix = datetime.now().strftime("tmp_a09_tls_%Y%m%d_%H%M%S_")
    with tempfile.TemporaryDirectory(dir=ROOT / ".agent-tmp", prefix=prefix) as directory:
        cert, key = Path(directory) / "localhost.crt", Path(directory) / "localhost.key"
        subprocess.run([
            "openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256",
            "-noenc", "-days", "1", "-subj", "/CN=localhost", "-addext",
            "subjectAltName=IP:127.0.0.1", "-keyout", key, "-out", cert,
        ], check=True, capture_output=True, timeout=15)
        client = ssl.create_default_context(cafile=str(cert))
        with socket.socket() as listener:
            listener.bind((HOST, 0))
            port = listener.getsockname()[1]
            server = uvicorn.Server(uvicorn.Config(
                app, host=HOST, port=port, ssl_keyfile=str(key),
                ssl_certfile=str(cert), access_log=False, log_level="critical", ws="none",
                proxy_headers=False,
            ))
            thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
            thread.start()
            try:
                deadline = time.monotonic() + 10
                while thread.is_alive() and not server.started and time.monotonic() < deadline:
                    time.sleep(0.05)
                if not server.started:
                    raise RuntimeError("HTTPS probe did not start")
                yield port, client
            finally:
                server.should_exit = True
                thread.join(timeout=10)
                if thread.is_alive():
                    raise RuntimeError("HTTPS probe did not stop")


class CloudProbeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db, env, _ = cls.enterClassContext(sandbox())
        cls.config = Config.read(env, migration=False)

    def setUp(self):
        self.run_id = uuid4()
        self.source = f"cloud-lab:{self.run_id}"
        self.a, self.b = [pair(self.db, self.source, label) for label in ("sample-a", "sample-b")]
        self.shared = pair(self.db, self.source, "connection-only")
        self.port, self.tls = self.enterContext(https_probe(self.config, self.run_id))

    def request(self, token, method="POST", path="/probe/v1/submit", body=b"", *, duplicate=False):
        conn = HTTPSConnection(HOST, self.port, context=self.tls, timeout=8)
        try:
            conn.putrequest(method, path)
            if token:
                conn.putheader("Authorization", "Bearer " + token)
            if duplicate:
                conn.putheader("Authorization", "Bearer " + self.b)
            conn.putheader("Content-Length", str(len(body)))
            conn.endheaders(body)
            response = conn.getresponse()
            raw = response.read()
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            self.assertNotIn(self.a.encode(), raw)
            self.assertNotIn(self.b.encode(), raw)
            self.assertNotIn(self.shared.encode(), raw)
            return response.status, json.loads(raw)
        finally:
            conn.close()

    def read(self, token):
        return self.request(token, "GET", "/probe/v1/result")

    def approve_sample(self, token, ticket, label):
        owner = secrets.token_urlsafe(32)
        self.db.execute("""
            INSERT INTO tankei.permission_owners (digest, connection_digest, expires_at)
            VALUES (%s, %s, clock_timestamp() + interval '3 minutes')
        """, (hashlib.sha256(owner.encode()).digest(), hashlib.sha256(token.encode()).digest()))
        scope = Scope(UUID(ticket), 1, "read_test", label, 1, 0, datetime.now(UTC) + timedelta(minutes=2))
        headers = ["Bearer " + token]
        self.assertEqual(confirm(self.config, headers, owner, scope, scope.text()), "approved")
        outcome = execute(self.config, headers, scope, tools=LocalMapTool(), clock=lambda: datetime.now(UTC))
        self.assertEqual((outcome.state, outcome.tool_calls, outcome.phone_requests), ("completed", 1, 0))

    def test_two_credentials_reverse_queries_and_no_implicit_receipt(self):
        self.assertEqual(self.read(self.a), (200, {"state": "empty"}))
        tickets = []
        for token in (self.a, self.b):
            status, response = self.request(token)
            self.assertEqual(status, 201)
            self.assertEqual(response["state"], "accepted")
            self.assertEqual(self.read(token), (200, response))
            tickets.append(response["ticket"])
        self.assertNotEqual(*tickets)
        for index in (1, 0):
            token, target = ((self.a, "sample-a"), (self.b, "sample-b"))[index]
            self.approve_sample(token, tickets[index], target)
            result = self.read(token)
            self.assertEqual(result, (200, {"state": "completed", "ticket": tickets[index],
                                            "place": "样例地点 " + "AB"[index]}))
            self.assertEqual(self.read(token), result)
            if index == 1:
                self.assertEqual(self.read(self.a)[1]["state"], "accepted")
        self.assertEqual(self.db.execute("""
            SELECT count(*) FROM tankei.acknowledgements a JOIN tankei.events e USING(event_id)
            JOIN tankei.tasks t USING(task_id) WHERE t.source=%s
        """, (self.source,)).fetchone(), (0,))

    def test_completed_result_requires_one_recorded_tool_call(self):
        for token, side, count in ((self.a, "A", None), (self.b, "B", 2)):
            status, response = self.request(token)
            self.assertEqual(status, 201)
            task = response["ticket"]
            headers = ["Bearer " + token]
            result = {"tool": "local_map_sample", "place": "样例地点 " + side, "phone_requests": 0}
            if count is not None:
                result["tool_calls"] = count
            self.assertTrue(recovery.begin(self.config, headers, task, 1))
            self.assertTrue(recovery.finish(self.config, headers, task, 1, json.dumps(result)))
            self.assertEqual(self.read(token), (503, {"error": "unavailable"}))

    def test_duplicate_delivery_and_lost_response_recover_one_ticket(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            attempts = list(pool.map(self.request, [self.a, self.a]))
        self.assertCountEqual([status for status, _ in attempts], [200, 201])
        self.assertEqual(attempts[0][1], attempts[1][1])
        self.assertEqual(self.read(self.a), (200, attempts[0][1]))
        self.assertEqual(self.read(self.b), (200, {"state": "empty"}))

    def test_no_selectors_no_core_routes_and_no_shared_identity_claim(self):
        for field in ("chat_id", "message_id", "task_id", "thread_ref", "goal", "source"):
            self.assertEqual(self.request(self.a, body=json.dumps({field: "sample-b"}).encode())[0], 400)
            self.assertEqual(self.request(self.a, "GET", "/probe/v1/result?" + field + "=b")[0], 400)
        for path in ("/v1/tasks", "/v1/inbox", "/probe/v1/ack", "/docs", "/openapi.json"):
            self.assertEqual(self.request(self.a, "GET", path)[0], 404)
        self.assertEqual(self.read(self.a), (200, {"state": "empty"}))
        # Two clients sharing a credential are indistinguishable, not two authenticated chats.
        ticket = self.request(self.a)[1]
        self.assertEqual(self.read(self.a), (200, ticket))

    def test_invalid_duplicate_wrong_run_revoked_and_expired_grants(self):
        for bad in (None, secrets.token_urlsafe(32), pair(self.db, "other", "sample-a"),
                    pair(self.db, self.source, "another"), pair(self.db, self.source, "sample-a", frozen=True)):
            self.assertEqual(self.request(bad), (403, {"error": "denied"}))
            self.assertEqual(self.read(bad), (403, {"error": "denied"}))
        self.assertEqual(self.request(self.a, duplicate=True)[0], 403)
        self.assertEqual(self.request(self.a)[0], 201)
        self.db.execute("UPDATE tankei.connections SET revoked=true WHERE source=%s AND thread_ref='sample-a'",
                        (self.source,))
        self.db.execute("UPDATE tankei.connections SET expires_at=clock_timestamp() WHERE source=%s AND thread_ref='sample-b'",
                        (self.source,))
        for token in (self.a, self.b):
            self.assertEqual(self.read(token)[0], 403)
            self.assertEqual(self.request(token)[0], 403)

    def test_untrusted_server_certificate_is_rejected(self):
        with self.assertRaises(ssl.SSLCertVerificationError):
            with closing(HTTPSConnection(HOST, self.port, timeout=5)) as client:
                client.connect()

    def test_shared_connection_only_returns_a_fresh_probe_not_a_task(self):
        def roundtrip(_):
            return self.request(self.shared, path="/probe/v1/roundtrip")

        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(roundtrip, range(2)))
        for status, result in responses:
            self.assertEqual(status, 200)
            self.assertEqual(set(result), {"state", "probe_id"})
            self.assertEqual(result["state"], "echo")
            self.assertEqual(UUID(result["probe_id"]).version, 4)
        self.assertNotEqual(responses[0], responses[1])
        self.assertEqual(self.db.execute(
            "SELECT count(*) FROM tankei.tasks WHERE source=%s", (self.source,)).fetchone(), (0,))

    def test_shared_connection_cannot_act_on_or_fetch_an_existing_result(self):
        ticket = self.request(self.a)[1]["ticket"]
        self.approve_sample(self.a, ticket, "sample-a")
        self.assertEqual(self.request(self.shared), (403, {"error": "denied"}))
        self.assertEqual(self.read(self.shared), (403, {"error": "denied"}))
        path = "/probe/v1/roundtrip"
        for field in ("chat_id", "slug", "task_id", "message_id", "thread_ref", "probe_id", "goal"):
            body = json.dumps({field: ticket}).encode()
            self.assertEqual(self.request(self.shared, path=path, body=body)[0], 400)
            self.assertEqual(self.request(self.shared, path=f"{path}?{field}={ticket}")[0], 400)
        self.assertEqual(self.request(self.shared, "GET", path)[0], 405)
        self.assertEqual(self.request(self.shared, "POST", "/probe/v1/ack")[0], 404)
        self.assertEqual(self.read(self.a)[1]["place"], "样例地点 A")

    def test_roundtrip_requires_a_current_dedicated_grant(self):
        path = "/probe/v1/roundtrip"
        other = pair(self.db, "another-run", "connection-only")
        for token in (None, self.a, self.b, other):
            self.assertEqual(self.request(token, path=path), (403, {"error": "denied"}))
        self.assertEqual(self.request(self.shared, path=path, duplicate=True)[0], 403)
        self.db.execute("UPDATE tankei.connections SET revoked=true WHERE source=%s AND thread_ref='connection-only'",
                        (self.source,))
        self.assertEqual(self.request(self.shared, path=path), (403, {"error": "denied"}))
