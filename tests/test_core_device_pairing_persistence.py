"""A-11 persistent binding ledger rehearsal, isolated from PostgreSQL."""

import secrets
import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

from tankei_core.device_pairing_persistence import PersistentBindingLedger


class PairingPersistenceTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="tankei-pairing-")
        self.path = Path(self.temp.name) / "pairing.sqlite3"
        self.now = datetime(2026, 12, 26, 7, tzinfo=UTC)
        self.deadline = self.now + timedelta(minutes=1)
        self.ref = UUID(int=9)
        self.credential = secrets.token_urlsafe(32)

    def tearDown(self):
        self.temp.cleanup()

    def open(self):
        return PersistentBindingLedger(self.path)

    def test_pending_and_binding_survive_reopen(self):
        with self.open() as ledger:
            self.assertEqual(
                ledger.create(self.ref, "sample-a", self.deadline,
                              credential=self.credential, now=self.now),
                "pending",
            )
            self.assertEqual(
                ledger.decide(self.ref, "sample-a", "confirm", now=self.now),
                "confirmed",
            )
        with self.open() as ledger:
            self.assertEqual(ledger.bind(self.ref, self.credential, now=self.now), "bound")
            row = ledger.lookup(self.ref, now=self.now)
            self.assertEqual(row.state, "bound")
            self.assertIsInstance(row.binding_ref, UUID)
            self.assertEqual(ledger.lookup_binding(row.binding_ref, now=self.now), row)

    def test_credential_is_consumed_once_across_reopened_instances(self):
        with self.open() as ledger:
            ledger.create(self.ref, "sample-a", self.deadline,
                          credential=self.credential, now=self.now)
            ledger.decide(self.ref, "sample-a", "confirm", now=self.now)
        with self.open() as first, self.open() as second:
            self.assertEqual(first.bind(self.ref, self.credential, now=self.now), "bound")
            self.assertEqual(second.bind(self.ref, self.credential, now=self.now), "denied")

    def test_expiry_rejects_confirmation_and_binding(self):
        with self.open() as ledger:
            self.assertEqual(
                ledger.create(self.ref, "sample-a", self.deadline,
                              credential=self.credential, now=self.now),
                "pending",
            )
            expired = self.deadline
            self.assertEqual(
                ledger.decide(self.ref, "sample-a", "confirm", now=expired),
                "denied",
            )
            self.assertEqual(ledger.lookup(self.ref, now=expired).state, "expired")
            self.assertEqual(ledger.bind(self.ref, self.credential, now=expired), "denied")

    def test_revoke_and_freeze_survive_reopen(self):
        with self.open() as ledger:
            ledger.create(self.ref, "sample-a", self.deadline,
                          credential=self.credential, now=self.now)
            self.assertEqual(ledger.revoke(self.ref), "revoked")
        with self.open() as ledger:
            self.assertEqual(ledger.lookup(self.ref, now=self.now).state, "revoked")
            other = UUID(int=10)
            ledger.create(other, "sample-b", self.deadline,
                          credential=secrets.token_urlsafe(32), now=self.now)
            self.assertEqual(ledger.freeze(), "frozen")
            self.assertEqual(ledger.lookup(other, now=self.now).state, "frozen")

    def test_binding_lookup_rejects_unknown_or_revoked_marker(self):
        with self.open() as ledger:
            self.assertIsNone(ledger.lookup_binding(UUID(int=99), now=self.now))
            ledger.create(self.ref, "sample-a", self.deadline,
                          credential=self.credential, now=self.now)
            ledger.decide(self.ref, "sample-a", "confirm", now=self.now)
            ledger.bind(self.ref, self.credential, now=self.now)
            marker = ledger.lookup(self.ref, now=self.now).binding_ref
            self.assertEqual(ledger.revoke(self.ref), "revoked")
            self.assertIsNone(ledger.lookup_binding(marker, now=self.now))

    def test_fractional_deadline_and_clock_rollback_do_not_reopen_a_pairing(self):
        with self.open() as ledger:
            deadline = self.now + timedelta(microseconds=1)
            ledger.create(self.ref, "sample-a", deadline, credential=self.credential, now=self.now)
            self.assertEqual(ledger.lookup(self.ref, now=self.now).state, "pending")
            self.assertEqual(ledger.decide(self.ref, "sample-a", "confirm", now=self.now), "confirmed")
            self.assertEqual(ledger.bind(self.ref, self.credential, now=deadline), "denied")
            self.assertEqual(ledger.bind(self.ref, self.credential, now=self.now), "denied")
            self.assertEqual(ledger.lookup(self.ref, now=self.now).state, "expired")

    def test_freeze_before_first_invitation_survives_reopen(self):
        with self.open() as ledger:
            self.assertEqual(ledger.freeze(), "frozen")
        with self.open() as ledger:
            self.assertEqual(ledger.create(self.ref, "sample-a", self.deadline, now=self.now), "denied")

    def test_invalid_values_do_not_create_records(self):
        with self.open() as ledger:
            self.assertEqual(
                ledger.create(UUID(int=0), "sample-a", self.deadline, now=self.now),
                "denied",
            )
            self.assertEqual(
                ledger.create(self.ref, "sample-a", self.now, now=self.now),
                "denied",
            )
            self.assertIsNone(ledger.lookup(self.ref, now=self.now))


if __name__ == "__main__":
    unittest.main()
