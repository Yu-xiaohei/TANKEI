"""A-11: trusted device identity, version and replay boundaries."""

import hashlib
import hmac
import unittest
from datetime import UTC, datetime, timedelta

from tankei_core.device_identity import DeviceIdentity, DeviceIdentityRegistry


class DeviceIdentityTest(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 26, 6, tzinfo=UTC)
        self.device = "device-n8p"
        self.secret = "A" * 43
        self.registry = DeviceIdentityRegistry(now=lambda: self.now)
        self.deadline = self.now + timedelta(minutes=5)

    def signature(self, secret=None, version=1, nonce="nonce-000000000001"):
        key = hashlib.sha256((secret or self.secret).encode()).digest()
        return hmac.new(
            key, self.registry.canonical(self.device, version, nonce), hashlib.sha256
        ).hexdigest()

    def register(self, version=1, secret=None):
        return self.registry.register(self.device, secret or self.secret, version, self.deadline)

    def test_register_and_authenticate_returns_opaque_fingerprint(self):
        self.assertEqual(self.register(), "registered")
        identity = self.registry.authenticate(self.device, 1, "nonce-000000000001", self.signature())
        self.assertIsInstance(identity, DeviceIdentity)
        self.assertEqual((identity.device_id, identity.version), (self.device, 1))
        self.assertEqual(len(identity.fingerprint), 64)
        self.assertEqual(self.registry.fingerprint(self.device), identity.fingerprint)

    def test_wrong_secret_device_version_and_signature_are_rejected(self):
        self.assertEqual(self.register(), "registered")
        self.assertEqual(self.registry.authenticate("device-other", 1, "nonce-000000000001", self.signature()), "denied")
        self.assertEqual(self.registry.authenticate(self.device, 1, "nonce-000000000001", self.signature("B" * 43)), "denied")
        self.assertEqual(self.registry.authenticate(self.device, 2, "nonce-000000000001", self.signature()), "denied")
        self.assertEqual(self.registry.authenticate(self.device, 1, "short", "0" * 64), "denied")

    def test_nonce_replay_is_rejected_without_second_identity(self):
        self.assertEqual(self.register(), "registered")
        first = self.registry.authenticate(self.device, 1, "nonce-000000000001", self.signature())
        second = self.registry.authenticate(self.device, 1, "nonce-000000000001", self.signature())
        self.assertIsInstance(first, DeviceIdentity)
        self.assertEqual(second, "replay")
        self.assertIsInstance(
            self.registry.authenticate(self.device, 1, "nonce-000000000002",
                                       self.signature(nonce="nonce-000000000002")),
            DeviceIdentity,
        )

    def test_rotation_is_version_isolated_and_old_signature_is_stale(self):
        self.assertEqual(self.register(), "registered")
        old_fingerprint = self.registry.fingerprint(self.device)
        self.assertEqual(self.register(2, "B" * 43), "registered")
        self.assertNotEqual(self.registry.fingerprint(self.device), old_fingerprint)
        self.assertEqual(
            self.registry.authenticate(self.device, 1, "nonce-000000000001", self.signature()),
            "stale",
        )
        self.assertIsInstance(
            self.registry.authenticate(
                self.device, 2, "nonce-000000000001",
                self.signature("B" * 43, version=2),
            ),
            DeviceIdentity,
        )
        self.assertEqual(self.register(2, "C" * 43), "duplicate")
        self.assertEqual(self.register(1, "C" * 43), "stale")

    def test_expiry_revoke_and_freeze_stop_authentication(self):
        self.assertEqual(self.register(), "registered")
        self.now = self.deadline
        self.assertEqual(
            self.registry.authenticate(self.device, 1, "nonce-000000000001", self.signature()),
            "expired",
        )
        self.now -= timedelta(seconds=1)
        self.assertEqual(self.registry.revoke(self.device, version=2), "denied")
        self.assertEqual(self.registry.revoke(self.device, version=1), "revoked")
        self.assertIsNone(self.registry.fingerprint(self.device))
        self.assertEqual(
            self.registry.authenticate(self.device, 1, "nonce-000000000002",
                                       self.signature(nonce="nonce-000000000002")),
            "denied",
        )
        self.assertEqual(self.register(2, "B" * 43), "registered")
        self.assertEqual(self.registry.freeze(), "frozen")
        self.assertEqual(
            self.registry.authenticate(self.device, 2, "nonce-000000000003",
                                       self.signature("B" * 43, version=2, nonce="nonce-000000000003")),
            "denied",
        )

    def test_a_new_version_cannot_reactivate_a_retired_secret(self):
        self.assertEqual(self.register(), "registered")
        self.assertEqual(self.register(2), "denied")
        self.assertEqual(self.register(2, "C" * 43), "registered")
        self.assertEqual(self.register(3), "denied")

    def test_invalid_registration_and_clock_failure_do_not_create_identity(self):
        for device, secret, version, expires in (
            ("n8p", self.secret, 1, self.deadline),
            (self.device, "short", 1, self.deadline),
            (self.device, self.secret, 0, self.deadline),
            (self.device, self.secret, 1, self.now),
            (self.device, self.secret, 1, self.deadline.replace(tzinfo=None)),
        ):
            with self.subTest(device=device, version=version):
                self.assertEqual(self.registry.register(device, secret, version, expires), "denied")
        self.registry._now = lambda: (_ for _ in ()).throw(RuntimeError("clock"))
        self.assertEqual(self.register(), "denied")
