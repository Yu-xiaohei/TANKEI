"""A-11 isolated FastAPI WebSocket app tests."""

import asyncio
import hashlib
import hmac
import json
import secrets
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import UUID

from tankei_core.device_identity import DeviceIdentityRegistry
from tankei_core.device_pairing_persistence import PersistentBindingLedger
from tankei_core.device_report import DeviceReportStore
from tankei_core.device_safety import PersistentStopLatch
from tankei_core.device_transport import DeviceTransport
from tankei_core.device_ws_app import create_device_app


class DeviceWsAppTest(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory(prefix="tankei-device-ws-")
        root = Path(self.temp.name)
        self.pairing = PersistentBindingLedger(root / "pairing.sqlite3")
        self.safety = PersistentStopLatch(root / "safety.sqlite3")
        self.now = datetime(2026, 12, 26, 11, tzinfo=UTC)
        self.deadline = self.now + timedelta(minutes=5)
        self.pair_ref = UUID(int=71)
        self.credential = secrets.token_urlsafe(32)
        self.secret = secrets.token_urlsafe(32)
        self.device_id = "device-wsclient"
        self.pairing.create(self.pair_ref, "sample-a", self.deadline,
                            credential=self.credential, now=self.now)
        self.pairing.decide(self.pair_ref, "sample-a", "confirm", now=self.now)
        self.pairing.bind(self.pair_ref, self.credential, now=self.now)
        self.binding_ref = self.pairing.lookup(self.pair_ref, now=self.now).binding_ref
        self.safety.arm(self.binding_ref)
        identity = DeviceIdentityRegistry(now=lambda: self.now)
        identity.register(self.device_id, self.secret, 1, self.deadline)
        reports = DeviceReportStore(
            is_bound=lambda ref: self.pairing.lookup_binding(ref, now=self.now) is not None,
            can_report=self.safety.can_report,
            now=lambda: self.now,
        )
        self.transport = DeviceTransport(
            identity_for=lambda ref: identity if ref == self.binding_ref else None, reports=reports,
        )
        self.app = create_device_app(lambda: self.transport)

    def tearDown(self):
        self.safety.close()
        self.pairing.close()
        self.temp.cleanup()

    def _connect(self):
        nonce = "nonce-wsclient-0001"
        digest = hashlib.sha256(self.secret.encode()).digest()
        payload = DeviceIdentityRegistry.canonical(self.device_id, 1, nonce)
        signature = hmac.new(digest, payload, hashlib.sha256).hexdigest()
        return {
            "binding_ref": str(self.binding_ref),
            "device_id": self.device_id,
            "generation": 1,
            "nonce": nonce,
            "signature": signature,
        }

    def test_websocket_route_is_registered_without_http_alias(self):
        matches = [route for route in self.app.routes if route.path == "/v1/devices/connect"]
        self.assertEqual(len(matches), 1)
        self.assertTrue(type(matches[0]).__name__.endswith("WebSocketRoute"))

    def test_websocket_route_runs_connect_heartbeat_report_and_disconnect(self):
        frames = [
            self._connect(),
            {
                "kind": "heartbeat",
                "device_id": self.device_id,
                "generation": 1,
                "seq": 1,
            },
            {
                "kind": "report",
                "device_id": self.device_id,
                "generation": 1,
                "seq": 2,
                "metrics": {
                    "battery": {
                        "value": "0",
                        "sampled_at": "2026-12-26T11:00:00Z",
                    }
                },
            },
        ]
        incoming = iter(
            [{"type": "websocket.connect"}]
            + [{"type": "websocket.receive", "bytes": json.dumps(frame).encode()} for frame in frames]
            + [{"type": "websocket.disconnect", "code": 1000}]
        )
        sent = []

        async def receive():
            return next(incoming)

        async def send(message):
            sent.append(message)

        async def run():
            await self.app(
                {
                    "type": "websocket",
                    "path": "/v1/devices/connect",
                    "raw_path": b"/v1/devices/connect",
                    "root_path": "",
                    "scheme": "ws",
                    "query_string": b"",
                    "headers": [],
                    "client": ("127.0.0.1", 1),
                    "server": ("127.0.0.1", 8000),
                    "subprotocols": [],
                },
                receive,
                send,
            )

        asyncio.run(run())
        accepts = [message for message in sent if message["type"] == "websocket.accept"]
        replies = [message for message in sent if message["type"] == "websocket.send"]
        closes = [message for message in sent if message["type"] == "websocket.close"]
        self.assertEqual(len(accepts), 1)
        self.assertEqual(
            [json.loads(message["text"])["state"] for message in replies],
            ["connected", "accepted", "accepted"],
        )
        # ASGI 2.4 forbids sending another close after the peer disconnected.
        self.assertEqual(closes, [])
        self.assertFalse(self.transport.connected)


if __name__ == "__main__":
    unittest.main()
