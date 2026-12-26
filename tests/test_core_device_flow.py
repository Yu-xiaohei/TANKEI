"""A-11 isolated pairing-to-report flow, without network or real devices."""

import hashlib
import hmac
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


class DeviceFlowTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="tankei-device-flow-")
        self.path = Path(self.temp.name) / "pairing.sqlite3"
        self.now = datetime(2026, 12, 26, 8, tzinfo=UTC)
        self.deadline = self.now + timedelta(minutes=5)
        self.pair_ref = UUID(int=41)
        self.credential = secrets.token_urlsafe(32)
        self.secret = secrets.token_urlsafe(32)
        self.device_id = "device-samplea"

    def tearDown(self):
        self.temp.cleanup()

    def _bound_ref(self, ledger):
        ledger.create(self.pair_ref, "sample-a", self.deadline,
                      credential=self.credential, now=self.now)
        ledger.decide(self.pair_ref, "sample-a", "confirm", now=self.now)
        self.assertEqual(ledger.bind(self.pair_ref, self.credential, now=self.now), "bound")
        row = ledger.lookup(self.pair_ref, now=self.now)
        return row.binding_ref

    def _signature(self, version=1, nonce="nonce-000000000001"):
        digest = hashlib.sha256(self.secret.encode()).digest()
        payload = DeviceIdentityRegistry.canonical(self.device_id, version, nonce)
        return hmac.new(digest, payload, hashlib.sha256).hexdigest()

    def test_confirmed_binding_authenticates_and_accepts_report(self):
        with PersistentBindingLedger(self.path) as ledger:
            binding_ref = self._bound_ref(ledger)
            identity = DeviceIdentityRegistry(now=lambda: self.now)
            self.assertEqual(
                identity.register(self.device_id, self.secret, 1, self.deadline),
                "registered",
            )
            self.assertEqual(
                identity.authenticate(self.device_id, 1, "nonce-000000000001",
                                      self._signature()),
                identity.authenticate(self.device_id, 1, "nonce-000000000002",
                                      self._signature(nonce="nonce-000000000002")),
            )
            reports = DeviceReportStore(
                is_bound=lambda ref: ledger.lookup_binding(ref, now=self.now) is not None,
                now=lambda: self.now,
            )
            self.assertEqual(reports.connect(binding_ref, self.device_id, 1), "connected")
            self.assertEqual(
                reports.report(
                    binding_ref, self.device_id, 1, 1,
                    {"battery": {"value": 80, "sampled_at": self.now}},
                ),
                "accepted",
            )
            snapshot = reports.snapshot(binding_ref)
            self.assertEqual(snapshot.device_id, self.device_id)
            self.assertEqual(snapshot.metrics["battery"].value, 80)
            self.assertEqual(snapshot.link, "online")

    def test_revoke_blocks_existing_stream_without_restoring_old_state(self):
        with PersistentBindingLedger(self.path) as ledger:
            binding_ref = self._bound_ref(ledger)
            reports = DeviceReportStore(
                is_bound=lambda ref: ledger.lookup_binding(ref, now=self.now) is not None,
                now=lambda: self.now,
            )
            self.assertEqual(reports.connect(binding_ref, self.device_id, 1), "connected")
            self.assertEqual(reports.heartbeat(binding_ref, self.device_id, 1, 1), "accepted")
            self.assertEqual(ledger.revoke(self.pair_ref), "revoked")
            self.assertEqual(reports.heartbeat(binding_ref, self.device_id, 1, 2), "denied")
            self.assertIsNone(reports.snapshot(binding_ref))

    def test_wrong_identity_cannot_advance_bound_report(self):
        with PersistentBindingLedger(self.path) as ledger:
            binding_ref = self._bound_ref(ledger)
            reports = DeviceReportStore(
                is_bound=lambda ref: ledger.lookup_binding(ref, now=self.now) is not None,
                now=lambda: self.now,
            )
            self.assertEqual(reports.connect(binding_ref, self.device_id, 1), "connected")
            self.assertEqual(
                reports.report(
                    binding_ref, "device-sample-b", 1, 1,
                    {"battery": {"value": 1, "sampled_at": self.now}},
                ),
                "denied",
            )

    def test_new_generation_keeps_binding_but_resets_sequence(self):
        with PersistentBindingLedger(self.path) as ledger:
            binding_ref = self._bound_ref(ledger)
            reports = DeviceReportStore(
                is_bound=lambda ref: ledger.lookup_binding(ref, now=self.now) is not None,
                now=lambda: self.now,
            )
            self.assertEqual(reports.connect(binding_ref, self.device_id, 1), "connected")
            self.assertEqual(reports.heartbeat(binding_ref, self.device_id, 1, 3), "accepted")
            self.assertEqual(reports.connect(binding_ref, self.device_id, 2), "reconnected")
            self.assertEqual(reports.heartbeat(binding_ref, self.device_id, 2, 1), "accepted")
            self.assertEqual(reports.heartbeat(binding_ref, self.device_id, 1, 4), "stale")

    def test_stop_latch_blocks_report_and_reconnect_after_binding(self):
        with PersistentBindingLedger(self.path) as ledger:
            binding_ref = self._bound_ref(ledger)
            safety_path = self.path.with_name("safety.sqlite3")
            with PersistentStopLatch(safety_path) as safety:
                self.assertEqual(safety.arm(binding_ref), "armed")
                reports = DeviceReportStore(
                    is_bound=lambda ref: ledger.lookup_binding(ref, now=self.now) is not None,
                    can_report=safety.can_report,
                    now=lambda: self.now,
                )
                self.assertEqual(reports.connect(binding_ref, self.device_id, 1), "connected")
                self.assertEqual(safety.request_stop(binding_ref, now=self.now), "stop_requested")
                self.assertEqual(reports.heartbeat(binding_ref, self.device_id, 1, 1), "denied")
                self.assertEqual(reports.connect(binding_ref, self.device_id, 2), "denied")
                self.assertEqual(safety.status(binding_ref).state, "stop_requested")


if __name__ == "__main__":
    unittest.main()
