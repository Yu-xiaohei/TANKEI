"""A-11 strict device transport contract tests."""

import hashlib
import hmac
import json
import secrets
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

from tankei_core.device_identity import DeviceIdentityRegistry
from tankei_core.device_pairing_persistence import PersistentBindingLedger
from tankei_core.device_report import DeviceReportStore
from tankei_core.device_safety import PersistentStopLatch
from tankei_core.device_transport import DeviceTransport, FrameError, decode_frame


class DeviceTransportTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="tankei-device-transport-")
        self.path = Path(self.temp.name) / "pairing.sqlite3"
        self.safety_path = Path(self.temp.name) / "safety.sqlite3"
        self.now = datetime(2026, 12, 26, 10, tzinfo=UTC)
        self.deadline = self.now + timedelta(minutes=5)
        self.pair_ref = UUID(int=61)
        self.credential = secrets.token_urlsafe(32)
        self.secret = secrets.token_urlsafe(32)
        self.device_id = "device-transporta"

    def tearDown(self):
        self.temp.cleanup()

    def _signature(self, nonce="nonce-transport-0001", generation=1):
        digest = hashlib.sha256(self.secret.encode()).digest()
        payload = DeviceIdentityRegistry.canonical(self.device_id, generation, nonce)
        return hmac.new(digest, payload, hashlib.sha256).hexdigest()

    def _transport(self):
        ledger = PersistentBindingLedger(self.path)
        ledger.create(self.pair_ref, "sample-a", self.deadline,
                      credential=self.credential, now=self.now)
        ledger.decide(self.pair_ref, "sample-a", "confirm", now=self.now)
        ledger.bind(self.pair_ref, self.credential, now=self.now)
        binding_ref = ledger.lookup(self.pair_ref, now=self.now).binding_ref
        safety = PersistentStopLatch(self.safety_path)
        safety.arm(binding_ref)
        identity = DeviceIdentityRegistry(now=lambda: self.now)
        identity.register(self.device_id, self.secret, 1, self.deadline)
        reports = DeviceReportStore(
            is_bound=lambda ref: ledger.lookup_binding(ref, now=self.now) is not None,
            can_report=safety.can_report,
            now=lambda: self.now,
        )
        return ledger, safety, binding_ref, DeviceTransport(
            identity=identity, reports=reports,
            is_bound=lambda ref: ledger.lookup_binding(ref, now=self.now) is not None,
        )

    def _connect(self, binding_ref, generation=1):
        return json.dumps({
            "binding_ref": str(binding_ref),
            "device_id": self.device_id,
            "generation": generation,
            "nonce": "nonce-transport-0001" if generation == 1 else "nonce-transport-0002",
            "signature": self._signature(
                "nonce-transport-0001" if generation == 1 else "nonce-transport-0002",
                generation,
            ),
        }).encode()

    def test_connect_authenticates_and_accepts_heartbeat_and_report(self):
        ledger, safety, binding_ref, transport = self._transport()
        try:
            self.assertEqual(transport.connect(self._connect(binding_ref)).state, "connected")
            self.assertEqual(
                transport.receive(json.dumps({
                    "kind": "heartbeat", "device_id": self.device_id,
                    "generation": 1, "seq": 1,
                }).encode()).state,
                "accepted",
            )
            self.assertEqual(
                transport.receive(json.dumps({
                    "kind": "report", "device_id": self.device_id,
                    "generation": 1, "seq": 2,
                    "metrics": {"battery": {"value": 80, "sampled_at": self.now.isoformat()}},
                }).encode()).state,
                "accepted",
            )
            self.assertEqual(transport.snapshot().metrics["battery"].value, 80)
        finally:
            safety.close()
            ledger.close()

    def test_duplicate_unknown_and_wrong_frames_are_rejected(self):
        ledger, safety, binding_ref, transport = self._transport()
        try:
            self.assertEqual(transport.connect(self._connect(binding_ref)).state, "connected")
            duplicate = b'{"kind":"heartbeat","kind":"report","device_id":"device-transporta","generation":1,"seq":1}'
            self.assertEqual(transport.receive(duplicate).state, "invalid")
            self.assertEqual(
                transport.receive(json.dumps({
                    "kind": "heartbeat", "device_id": "device-other",
                    "generation": 1, "seq": 2,
                }).encode()).state,
                "denied",
            )
            self.assertEqual(
                transport.receive(json.dumps({
                    "kind": "heartbeat", "device_id": self.device_id,
                    "generation": 1, "seq": 1, "extra": True,
                }).encode()).state,
                "invalid",
            )
        finally:
            safety.close()
            ledger.close()

    def test_stop_latch_denies_new_frames_and_reconnect(self):
        ledger, safety, binding_ref, transport = self._transport()
        try:
            self.assertEqual(transport.connect(self._connect(binding_ref)).state, "connected")
            self.assertEqual(safety.request_stop(binding_ref, now=self.now), "stop_requested")
            self.assertEqual(
                transport.receive(json.dumps({
                    "kind": "heartbeat", "device_id": self.device_id,
                    "generation": 1, "seq": 1,
                }).encode()).state,
                "denied",
            )
            transport.close()
            self.assertEqual(transport.connect(self._connect(binding_ref, generation=2)).state, "denied")
        finally:
            safety.close()
            ledger.close()

    def test_decode_frame_rejects_oversized_and_non_object_payloads(self):
        with self.assertRaises(FrameError):
            decode_frame(b"[]" )
        with self.assertRaises(FrameError):
            decode_frame(b"x" * 8193)


if __name__ == "__main__":
    unittest.main()
