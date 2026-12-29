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
        self.identity, self.reports = identity, reports
        return ledger, safety, binding_ref, DeviceTransport(
            identity_for=lambda ref: identity if ref == binding_ref else None, reports=reports,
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

    def test_strict_frame_kind_counters_and_utc_are_checked_before_advancing(self):
        ledger, safety, ref, transport = self._transport()
        with ledger, safety:
            self.assertEqual(transport.connect(self._connect(ref)).state, "connected")
            base = {"kind": "report", "device_id": self.device_id, "generation": 1, "seq": 1,
                    "metrics": {"battery": {"value": 0, "sampled_at": self.now.isoformat()}}}
            for extra in ({"kind": "other"}, {"kind": None}, {"generation": True},
                          {"generation": 1.0}, {"seq": 2**53},
                          {"metrics": {"battery": {"value": 1, "sampled_at": "2026-12-26 10:00:00Z"}}}):
                with self.subTest(fields=list(extra)):
                    self.assertEqual(transport.receive(json.dumps(base | extra).encode()).state, "invalid")
                    self.assertEqual(transport.snapshot().seq, 0)
            self.assertEqual(transport.receive(json.dumps(base).encode()).state, "accepted")

    def test_unusable_json_is_a_frame_error(self):
        for malformed in ('{"a":0}'.encode('utf-16'), b'{"a":NaN}',
                          b'{"v":' + b'[' * 1500 + b'0' + b']' * 1500 + b'}',
                          memoryview(bytearray(8200)).cast("I")):
            with self.assertRaises(FrameError):
                decode_frame(malformed)

    def test_stream_loses_authority_on_credential_revocation(self):
        ledger, safety, ref, transport = self._transport()
        with ledger, safety:
            self.assertEqual(transport.connect(self._connect(ref)).state, "connected")
            self.identity.revoke(self.device_id)
            self.assertIsNone(transport.snapshot())
            heartbeat = {"kind": "heartbeat", "device_id": self.device_id, "generation": 1, "seq": 1}
            self.assertEqual(transport.receive(json.dumps(heartbeat).encode()).state, "denied")

    def test_reconnect_uses_fresh_generation_without_rotating_device_secret(self):
        ledger, safety, ref, transport = self._transport()
        with ledger, safety:
            self.assertEqual(transport.connect(self._connect(ref)).state, "connected")
            newer = DeviceTransport(identity_for=lambda r: self.identity if r == ref else None,
                                    reports=self.reports)
            self.assertEqual(newer.connect(self._connect(ref, generation=2)).state, "reconnected")
            self.assertIsNone(transport.snapshot())
            transport.close()
            self.assertEqual(newer.snapshot().link, "connecting")
            newer.close()
            self.assertEqual(self.reports.snapshot(ref).link, "disconnected")

    def test_second_stream_cannot_take_ownership_of_same_generation(self):
        ledger, safety, ref, transport = self._transport()
        with ledger, safety:
            self.assertEqual(transport.connect(self._connect(ref)).state, "connected")
            other = DeviceTransport(identity_for=lambda r: self.identity if r == ref else None,
                                    reports=self.reports)
            nonce = "nonce-transport-0003"
            frame = json.loads(self._connect(ref)) | {"nonce": nonce, "signature": self._signature(nonce)}
            self.assertEqual(other.connect(json.dumps(frame).encode()).state, "duplicate")
            self.assertFalse(other.connected)
            other.close()
            self.assertEqual(transport.snapshot().link, "connecting")


if __name__ == "__main__":
    unittest.main()
