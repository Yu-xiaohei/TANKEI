"""A-11 round trip over TLS, loopback sockets and a disposable PostgreSQL database."""

import asyncio
import hashlib
import json
import secrets
import ssl
import subprocess
import tempfile
import threading
import time
import unittest
from contextlib import contextmanager
from datetime import UTC, datetime
from http.client import HTTPSConnection
from pathlib import Path
from uuid import UUID, uuid4

import uvicorn
from websockets.asyncio.client import connect as async_connect
from websockets.exceptions import ConnectionClosed, InvalidStatus
from websockets.sync.client import connect

from tankei_core.config import Config, HOST
from tankei_core.device_enrollment import DeviceEnrollment
from tankei_core.device_lab import DeviceLab
from tankei_core.device_lab_app import create_device_lab_app
from tankei_core.device_transport import MAX_FRAME_BYTES
from test_core_cluster import ROOT, local_port
from test_core_device_enrollment import admin_session, digest
from test_core_device_lab import handshake
from test_core_http import sandbox


@contextmanager
def loopback(app, *, share_cert=False, emulator=False):
    base = ROOT / ".agent-tmp"
    if base.resolve(strict=True).parent != ROOT:
        raise RuntimeError("test directory outside workspace")
    with tempfile.TemporaryDirectory(dir=base, prefix=datetime.now().strftime(
            "tmp_a11_tls_%Y%m%d_%H%M%S_")) as tmp:
        cert, key = Path(tmp) / "cert.pem", Path(tmp) / "key.pem"
        identities = f"IP:{HOST}" + (",IP:10.0.2.2" if emulator else "")
        subprocess.run([
            "openssl", "req", "-new", "-x509", "-newkey", "rsa:2048", "-noenc",
            "-keyout", key, "-out", cert, "-days", "1", "-subj", "/CN=localhost",
            "-addext", f"subjectAltName={identities}",
        ], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=15, check=True)
        port = local_port()
        config = uvicorn.Config(
            app, host=HOST, port=port, ws="websockets-sansio", ws_max_size=MAX_FRAME_BYTES,
            access_log=False, log_level="error", proxy_headers=False, ssl_keyfile=str(key),
            ssl_certfile=str(cert), timeout_graceful_shutdown=3, ws_per_message_deflate=False,
        )
        server = uvicorn.Server(config)
        # Use a selector for this socket-only fixture. Windows' Proactor may try
        # to shut down a reset TLS socket a second time on a rejected upgrade.
        errors = []
        def run():
            with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
                runner.get_loop().set_exception_handler(lambda loop, context: errors.append(context["message"]))
                runner.run(server.serve())
        thread = threading.Thread(target=run, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 15
            while not server.started:
                if not thread.is_alive() or time.monotonic() >= deadline:
                    raise RuntimeError("test server not ready")
                time.sleep(.02)
            context = ssl.create_default_context(cafile=str(cert))
            yield (port, context, cert) if share_cert else (port, context)
        finally:
            server.should_exit = True
            thread.join(10)
            if thread.is_alive():
                raise RuntimeError("test server did not stop")
            if errors:
                raise AssertionError(errors)


class DeviceWssTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db, app, _ = cls.enterClassContext(sandbox())
        service = DeviceEnrollment(Config.read(app, migration=False))
        cls.port, cls.context = cls.enterClassContext(loopback(create_device_lab_app(DeviceLab(service))))

    def setUp(self):
        self.owner, self.session = admin_session(self.db)
        self.ref = str(uuid4())
        self.secret = secrets.token_urlsafe(32)
        self.device = "device-pilot"

    def post(self, operation, token, data, *, expected=200, extra=None):
        client = HTTPSConnection(HOST, self.port, context=self.context, timeout=8)
        headers = {"Content-Type": "application/json", "Authorization": "Bearer " + token}
        try:
            client.request("POST", "/v1/pairing/" + operation,
                           data if isinstance(data, bytes) else json.dumps(data), headers | (extra or {}))
            result = client.getresponse()
            self.assertEqual(result.status, expected)
            self.assertEqual(result.getheader("cache-control"), "no-store")
            raw = result.read()
            self.assertFalse(token.encode() in raw)
            return json.loads(raw)
        finally:
            client.close()

    def socket(self):
        return connect(f"wss://{HOST}:{self.port}/v1/devices/connect",
                       ssl=self.context, proxy=None, open_timeout=5, close_timeout=3)

    def pair(self, method="code"):
        fields = {"pair_ref": self.ref}
        identity = fields | {"device_id": self.device}
        invite = self.post("invite", self.session, fields, expected=201)
        self.assertEqual(set(invite), {"state", "code", "qr", "expires_at"})
        claim = {"device_id": self.device, "code": invite[method]}
        self.assertEqual(self.post("claim", self.secret, claim), {"state": "pending", **fields})
        self.post("claim", self.secret, claim, expected=403)
        self.post("bind", self.secret, identity, expected=403)
        pending = self.post("lookup", self.session, fields)
        self.assertEqual(set(pending), {"state", "device_id", "fingerprint", "expires_at"})
        fingerprint = hashlib.sha256(digest(self.secret)).hexdigest()
        self.assertEqual(pending["fingerprint"], fingerprint)
        confirmed = self.post("confirm", self.session, identity | {"fingerprint": fingerprint})
        self.assertEqual(confirmed, {"state": "confirmed"})
        self.post("snapshot", self.session, fields, expected=403)
        bound = self.post("bind", self.secret, identity)
        self.assertEqual(bound, self.post("restore", self.secret, identity))
        self.assertEqual(self.post("lookup", self.session, fields), {"state": "bound"})
        return UUID(bound["binding_ref"])

    def test_manual_pair_report_read_by_another_owner_session_then_stop_and_revoke(self):
        binding = self.pair()
        fields = {"pair_ref": self.ref}
        web = admin_session(self.db, self.owner, client="web")[1]
        with self.socket() as channel:
            channel.send(handshake(binding, self.device, self.secret, 1))
            self.assertEqual(json.loads(channel.recv(timeout=5)), {"state": "connected", "generation": 1})
            self.assertEqual(self.post("snapshot", web, fields)["link"], "connecting")
            heartbeat = {"kind": "heartbeat", "device_id": self.device, "generation": 1, "seq": 1}
            metric = {"battery": {"value": 0, "sampled_at": datetime.now(UTC).isoformat()}}
            for frame in (heartbeat, heartbeat | {"kind": "report", "seq": 2, "metrics": metric}):
                channel.send(json.dumps(frame).encode())
                self.assertEqual(json.loads(channel.recv(timeout=5)), {"state": "accepted", "generation": 1})
            view = self.post("snapshot", web, fields)
            self.assertEqual(view, self.post("snapshot", self.session, fields))
            self.assertEqual((view["link"], view["metrics"]), ("online", metric))
            self.post("snapshot", self.secret, fields, expected=403)
            self.assertEqual(self.post("stop", self.session, fields), {"state": "stop_requested"})
            self.post("snapshot", web, fields, expected=403)
            channel.send(json.dumps(heartbeat | {"seq": 3}).encode())
            self.assertEqual(json.loads(channel.recv(timeout=5))["state"], "denied")
            with self.assertRaises(ConnectionClosed):
                channel.recv(timeout=5)
            self.assertEqual(channel.close_code, 4403)
        device = {"binding_ref": str(binding), "device_id": self.device}
        self.assertEqual(self.post("pending-stop", self.secret, device), {"state": "stop_requested"})
        self.assertEqual(self.post("ack", self.secret, device), {"state": "stopped"})
        self.assertEqual(self.post("revoke", web, fields), {"state": "revoked"})
        self.post("restore", self.secret, fields | {"device_id": self.device}, expected=403)
        self.assertEqual(self.post("lookup", web, fields), {"state": "revoked"})

    def test_durable_local_stop_cannot_be_replayed_or_used_to_reconnect(self):
        binding = self.pair()
        fields = {"pair_ref": self.ref, "device_id": self.device}
        self.post("local-stop", self.session, fields, expected=403)
        self.assertEqual(self.post("stop-status", self.secret, fields), {"state": "bound"})
        self.assertEqual(self.post("local-stop", self.secret, fields), {"state": "stopped"})
        self.post("local-stop", self.secret, fields, expected=403)
        self.assertEqual(self.post("stop-status", self.secret, fields), {"state": "stopped"})
        self.post("restore", self.secret, fields, expected=403)
        with self.socket() as channel:
            channel.send(handshake(binding, self.device, self.secret, 1))
            self.assertEqual(json.loads(channel.recv(timeout=5))["state"], "denied")

    def test_qr_payload_bound_then_disconnected_and_reconnected(self):
        binding = self.pair("qr")
        with self.socket() as channel:
            channel.send(handshake(binding, self.device, self.secret, 1))
            self.assertEqual(json.loads(channel.recv(timeout=5))["state"], "connected")
        with self.socket() as channel:
            channel.send(handshake(binding, self.device, self.secret, 2))
            self.assertEqual(json.loads(channel.recv(timeout=5))["state"], "reconnected")
            self.assertEqual(self.post("snapshot", self.session, {"pair_ref": self.ref})["seq"], 0)
            self.assertEqual(self.post("freeze", self.session, {}), {"state": "frozen"})
            channel.send(json.dumps({"device_id": self.device, "generation": 2,
                                     "kind": "heartbeat", "seq": 1}).encode())
            self.assertEqual(json.loads(channel.recv(timeout=5))["state"], "denied")

    def test_no_client_authentication_flags_unknown_fields_or_query_tokens(self):
        fields = {"pair_ref": self.ref}
        for body in (fields | {"password_ok": True}, {"pair_ref": uuid4().hex},
                     b'{"pair_ref":"a","pair_ref":"b"}', b"[]", b" " * 8193):
            self.post("invite", self.session, body, expected=400)
        self.post("invite?foo=1", self.session, fields, expected=400)
        self.post("invite", self.session, fields, expected=403, extra={"Origin": "https://example.invalid"})
        self.post("invite", self.secret, fields, expected=403)
        self.post("invite", self.session, fields, expected=201)
        self.assertEqual(self.post("cancel", self.session, fields), {"state": "cancelled"})


class DeviceUpgradeTest(unittest.IsolatedAsyncioTestCase):
    # A single client loop processes both the HTTP refusal and TLS shutdown.
    loop_factory = asyncio.SelectorEventLoop

    @classmethod
    def setUpClass(cls):
        app = create_device_lab_app(DeviceLab(None))
        cls.port, cls.context = cls.enterClassContext(loopback(app))

    def socket(self, suffix="", **options):
        return async_connect(f"wss://{HOST}:{self.port}/v1/devices/connect{suffix}",
                             ssl=self.context, proxy=None, open_timeout=5, close_timeout=3, **options)

    async def test_upgrade_rejects_query_or_origin(self):
        for suffix, options in (("?debug=1", {}), ("", {"origin": "https://example.invalid"})):
            with self.assertRaises(InvalidStatus) as failure:
                async with self.socket(suffix, **options):
                    self.fail("request admitted")
            self.assertEqual(failure.exception.response.status_code, 403)

    async def test_connected_socket_rejects_text(self):
        async with self.socket() as channel:
            await channel.send("text-not-binary")
            with self.assertRaises(ConnectionClosed):
                await asyncio.wait_for(channel.recv(), timeout=5)
            self.assertEqual(channel.close_code, 1003)
