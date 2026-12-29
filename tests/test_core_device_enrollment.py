"""DEV-11: real, disposable PostgreSQL, synthetic sessions, no phone or live identity."""

import hashlib
import secrets
import unittest
from concurrent.futures import ThreadPoolExecutor
from importlib.util import find_spec
from threading import Barrier
from uuid import uuid4

import psycopg

from tankei_core.config import Config
from tankei_core.database import DatabaseError, MIGRATIONS, check_ready, migrate
from test_core_cluster import connect
from test_core_http import pair, sandbox


def digest(value):
    return hashlib.sha256(value.encode("ascii")).digest()


def admin_session(db, owner=None, *, factors=(True, True, True), client="app"):
    if owner is None:
        owner = db.execute("INSERT INTO tankei.device_owners DEFAULT VALUES RETURNING owner_id").fetchone()[0]
    session = secrets.token_urlsafe(32)
    db.execute("""
        INSERT INTO tankei.device_sessions
            (digest, owner_id, client, password_ok, sms_ok, totp_ok, expires_at)
        VALUES (%s, %s, %s, %s, %s, %s, clock_timestamp() + interval '1 hour')
    """, (digest(session), owner, client, *factors))
    return owner, session


class EnrollmentTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db, cls.app, cls.migrator = cls.enterClassContext(sandbox())
        cls.config = Config.read(cls.app, migration=False)

    def setUp(self):
        self.assertIsNotNone(find_spec("tankei_core.device_enrollment"),
                             "missing database-backed device enrollment")
        from tankei_core.device_enrollment import DeviceEnrollment

        self.service = DeviceEnrollment(self.config)
        self.owner, self.session = admin_session(self.db)
        self.other = admin_session(self.db)[1]
        self.ref = uuid4()
        self.secret = secrets.token_urlsafe(32)
        self.device = "device-" + uuid4().hex
        self.fingerprint = hashlib.sha256(digest(self.secret)).hexdigest()

    def issue(self):
        invite = self.service.invite(self.session, self.ref)
        self.assertIsNotNone(invite)
        return invite

    def pending(self, *, qr=False):
        invite = self.issue()
        code = invite.qr if qr else invite.code
        self.assertEqual(self.service.claim(code, self.device, self.secret), self.ref)
        self.assertIsNone(self.service.claim(code, self.device, self.secret))
        self.assertIsNone(self.service.bind(self.ref, self.device, self.secret))
        result = self.service.lookup(self.session, self.ref)
        self.assertEqual((result.state, result.device_id, result.fingerprint),
                         ("pending", self.device, self.fingerprint))
        return invite

    def decide(self, choice="confirm"):
        return self.service.decide(self.session, self.ref, choice, self.device, self.fingerprint)

    def bound(self):
        self.pending(qr=True)
        self.assertEqual(self.decide(), "confirmed")
        ref = self.service.bind(self.ref, self.device, self.secret)
        self.assertIsNotNone(ref)
        return ref

    def test_qr_and_manual_share_a_single_invitation(self):
        invite = self.pending()
        self.assertNotIn(invite.code, repr(invite))
        self.assertNotIn(invite.qr, repr(invite))
        self.assertIsNone(self.service.claim(invite.qr, self.device, self.secret))
        self.assertIsNone(self.service.invite(self.session, self.ref))
        self.assertEqual(self.decide("reject"), "rejected")
        self.assertEqual(self.decide(), "denied")
        self.assertIsNone(self.service.bind(self.ref, self.device, self.secret))

    def test_only_an_independent_active_three_factor_session_can_invite(self):
        for bad in (None, "", pair(self.db), self.secret, "0" * 43):
            self.assertIsNone(self.service.invite(bad, self.ref))
        for flags in ((False, True, True), (True, False, True), (True, True, False)):
            key = admin_session(self.db, self.owner, factors=flags)[1]
            self.assertIsNone(self.service.invite(key, self.ref))
        self.issue()
        self.assertIsNone(self.service.lookup(self.other, self.ref))
        self.assertEqual(self.service.cancel(self.other, self.ref), "denied")
        self.assertEqual(self.service.cancel(self.session, self.ref), "cancelled")
        self.assertEqual(self.service.cancel(self.session, self.ref), "denied")

    def test_bad_codes_or_mismatched_decision_do_not_change_pending(self):
        invite = self.issue()
        for code in ("", None, self.ref.hex, invite.code + "1", " " + invite.qr,
                     invite.qr.lower(), "https://invalid.example/" + invite.code):
            self.assertIsNone(self.service.claim(code, self.device, self.secret))
        self.assertIsNone(self.service.claim(invite.code, "wrong", self.secret))
        self.assertIsNone(self.service.claim(invite.code, self.device, "short"))
        self.assertEqual(self.service.claim(invite.qr, self.device, self.secret), self.ref)
        for who, target, expected in ((self.other, self.device, self.fingerprint),
                                      (self.session, "device-other", self.fingerprint),
                                      (self.session, self.device, "0" * 64)):
            self.assertEqual(self.service.decide(who, self.ref, "confirm", target, expected), "denied")
        self.assertEqual(self.service.lookup(self.session, self.ref).state, "pending")
        self.assertEqual(self.decide(), "confirmed")
        self.assertIsNone(self.service.bind(self.ref, self.device, secrets.token_urlsafe(32)))
        self.assertIsNone(self.service.bind(self.ref, "device-other", self.secret))
        self.assertIsNotNone(self.service.bind(self.ref, self.device, self.secret))

    def test_concurrent_decision_consumption_and_lost_reply(self):
        self.pending()

        def race(operation):
            barrier = Barrier(5)
            def once(_):
                barrier.wait(timeout=10)
                return operation()
            with ThreadPoolExecutor(max_workers=5) as pool:
                return list(pool.map(once, range(5)))

        self.assertCountEqual(race(self.decide), ["confirmed"] + ["denied"] * 4)
        results = race(lambda: self.service.bind(self.ref, self.device, self.secret))
        self.assertEqual(results.count(None), 4)
        original = next(value for value in results if value)
        from tankei_core.device_enrollment import DeviceEnrollment
        rebuilt = DeviceEnrollment(self.config)
        self.assertIsNone(rebuilt.bind(self.ref, self.device, self.secret))
        self.assertEqual(rebuilt.resolve(self.ref, self.device, self.secret), original)
        self.assertIsNone(rebuilt.resolve(self.ref, self.device, secrets.token_urlsafe(32)))
        self.assertEqual(rebuilt.lookup(self.session, self.ref).state, "bound")

    def test_expiry_and_session_revocation_block_a_delayed_bind(self):
        self.pending()
        self.assertEqual(self.decide(), "confirmed")
        self.db.execute("UPDATE tankei.device_sessions SET revoked = true WHERE digest = %s",
                        (digest(self.session),))
        self.assertIsNone(self.service.bind(self.ref, self.device, self.secret))
        self.assertIsNone(self.service.lookup(self.session, self.ref))
        self.session = admin_session(self.db, self.owner, client="web")[1]
        self.db.execute("UPDATE tankei.device_pairings SET expires_at = clock_timestamp() WHERE pair_ref = %s",
                        (self.ref,))
        self.assertIsNone(self.service.bind(self.ref, self.device, self.secret))
        self.assertEqual(self.service.lookup(self.session, self.ref).state, "expired")

    def test_owner_and_connector_credentials_cannot_be_device_credentials(self):
        invite = self.issue()
        for key in (self.session, self.other, pair(self.db, thread=uuid4().hex)):
            self.assertIsNone(self.service.claim(invite.code, self.device, key))
        self.assertEqual(self.service.claim(invite.code, self.device, self.secret), self.ref)

    def test_aborted_binding_never_consumes_the_approved_slot(self):
        self.pending()
        self.assertEqual(self.decide(), "confirmed")
        with connect(self.app) as app:
            with self.assertRaises(InterruptedError), app.transaction():
                ref = app.execute("""
                    SELECT tankei.device_exchange('bind',%s,%s,%s,NULL,NULL)
                """, (self.ref, self.device, digest(self.secret))).fetchone()[0]
                self.assertIsNotNone(ref)
                raise InterruptedError
        self.assertIsNone(self.service.resolve(self.ref, self.device, self.secret))
        self.assertEqual(self.service.lookup(self.session, self.ref).state, "confirmed")
        self.assertIsNotNone(self.service.bind(self.ref, self.device, self.secret))

    def test_replace_requires_revocation_and_does_not_restore_prior_identity(self):
        first = self.bound()
        replacement, key = uuid4(), secrets.token_urlsafe(32)
        invite = self.service.invite(self.session, replacement)
        self.assertIsNone(self.service.claim(invite.code, self.device, self.secret))
        self.assertEqual(self.service.claim(invite.code, self.device, key), replacement)
        fingerprint = hashlib.sha256(digest(key)).hexdigest()
        self.assertEqual(self.service.decide(self.session, replacement, "confirm",
                                             self.device, fingerprint), "confirmed")
        self.assertIsNone(self.service.bind(replacement, self.device, key))
        self.assertEqual(self.service.revoke(self.session, self.ref), "revoked")
        second = self.service.bind(replacement, self.device, key)
        self.assertIsNotNone(second)
        self.assertNotEqual(first, second)
        self.assertFalse(self.service.can_report(first, self.device, self.fingerprint))
        self.assertFalse(self.service.can_report(second, self.device, self.fingerprint))
        self.assertTrue(self.service.can_report(second, self.device, fingerprint))

    def test_stop_is_not_an_ack_and_revoke_survives_new_sessions(self):
        binding = self.bound()
        self.assertTrue(self.service.can_report(binding, self.device, self.fingerprint))
        self.assertFalse(self.service.can_report(binding, "device-other", self.fingerprint))
        self.assertFalse(self.service.can_report(binding, self.device, "0" * 64))
        self.assertEqual(self.service.acknowledge(binding, self.device, self.secret), "denied")
        self.assertEqual(self.service.stop(self.other, self.ref), "denied")
        self.assertFalse(self.service.stop_pending(binding, self.device, self.secret))
        self.assertEqual(self.service.stop(self.session, self.ref), "stop_requested")
        self.assertTrue(self.service.stop_pending(binding, self.device, self.secret))
        self.assertFalse(self.service.stop_pending(binding, self.device, self.session))
        self.assertFalse(self.service.can_report(binding, self.device, self.fingerprint))
        self.assertEqual(self.service.acknowledge(binding, self.device, secrets.token_urlsafe(32)), "denied")
        self.assertEqual(self.service.lookup(self.session, self.ref).state, "stop_requested")
        self.assertEqual(self.service.acknowledge(binding, self.device, self.secret), "stopped")
        self.assertFalse(self.service.stop_pending(binding, self.device, self.secret))
        self.assertEqual(self.service.stop(self.session, self.ref), "stopped")
        self.assertEqual(self.service.revoke(self.other, self.ref), "denied")
        self.assertEqual(self.service.revoke(self.session, self.ref), "revoked")
        self.assertIsNone(self.service.resolve(self.ref, self.device, self.secret))
        other_session = admin_session(self.db, self.owner)[1]
        self.assertEqual(self.service.lookup(other_session, self.ref).state, "revoked")
        self.assertFalse(self.service.can_report(binding, self.device, self.fingerprint))

    def test_owner_freeze_rejects_pending_and_bound_even_with_fresh_session(self):
        binding = self.bound()
        another = self.service.invite(self.session, uuid4())
        self.assertEqual(self.service.freeze(self.session), "frozen")
        self.assertFalse(self.service.can_report(binding, self.device, self.fingerprint))
        self.assertIsNone(self.service.claim(another.qr, self.device, self.secret))
        self.assertIsNone(self.service.invite(admin_session(self.db, self.owner)[1], uuid4()))
        self.assertIsNotNone(self.service.invite(self.other, uuid4()))

    def test_protected_tables_and_nonempty_rollback_guard(self):
        self.bound()
        self.assertEqual(check_ready(self.config), len(MIGRATIONS))
        with connect(self.app) as app:
            for table in ("device_owners", "device_sessions", "device_pairings"):
                with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                    app.execute(f"SELECT * FROM tankei.{table}")
        with self.assertRaises(DatabaseError):
            migrate(self.migrator, "downgrade", len(MIGRATIONS) - 1)
        self.db.execute("GRANT UPDATE (state) ON tankei.device_pairings TO tankei_app")
        try:
            with self.assertRaises(DatabaseError):
                check_ready(self.config)
        finally:
            self.db.execute("REVOKE UPDATE (state) ON tankei.device_pairings FROM tankei_app")
        self.assertEqual(self.service.lookup(self.session, self.ref).state, "bound")
