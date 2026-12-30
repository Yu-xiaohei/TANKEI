"""DEV-11: three factors, PostgreSQL time and owner-scoped one-shot session issuance."""

import hashlib
import json
import multiprocessing
import secrets
import tempfile
import time
import unittest
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from http.client import HTTPSConnection
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import psycopg
import pyotp
from argon2 import PasswordHasher

from tankei_core import device_login, device_owner_setup
from tankei_core.config import Config
from tankei_core.database import DatabaseError, MIGRATIONS, check_ready, migrate
from tankei_core.device_enrollment import DeviceEnrollment
from tankei_core.device_lab import DeviceLab
from tankei_core.device_lab_app import create_device_lab_app
from tankei_core.device_login import DeviceOwnerLogin
from tankei_core.device_owner_setup import OwnerSetup
from tankei_core.device_owner_store import OwnerStore
from tankei_core.device_pnvs import PnvsSms
from test_core_cluster import HOST, ROOT, cluster, connect, restartable_cluster
from test_core_device_wss import loopback
from test_core_http import sandbox


def digest(text):
    return hashlib.sha256(text.encode("ascii")).digest()


def enrollment_code(phone, now):
    # A phone one step behind during setup, synchronized at login. Avoid the rollover edge.
    stamp = now()
    remaining = phone.interval - stamp.timestamp() % phone.interval
    if remaining < 2:
        time.sleep(remaining + 0.05)
        stamp = now()
    return phone.at(stamp, counter_offset=-1)


def _enroll_worker(operator, app, password, directory, key):
    pending = OwnerSetup(password, password)
    phone = pyotp.parse_uri(pending.uri())
    inbox = []
    owner = pending.confirm(operator, app, enrollment_code(phone, lambda: datetime.now(UTC)),
                            retain=OwnerStore(directory, key).retain,
                            deliver=lambda value: inbox.append(value) is None)
    challenge = owner.login.begin("web", password)
    return owner.owner_id, challenge, inbox, phone.secret


def _reopen_worker(app, owner_id, directory, key, challenge, inbox, code):
    def no_resend(_):
        inbox.append(None)
        return False

    owner = device_owner_setup.resume_owner(app, owner_id, load=OwnerStore(directory, key).load, deliver=no_resend)
    ticket = owner.login.finish(challenge.key, inbox[0], code, client="web")
    return ticket, len(inbox)


class OwnerResumeSchemaTest(unittest.TestCase):
    def test_clean_database_restart_preserves_logged_out_session_and_limits(self):
        with restartable_cluster() as (admin, settings, app, restart):
            operator = Config.read(settings, migration=True)
            runtime = Config.read(app, migration=False)
            migrate(operator, "upgrade", len(MIGRATIONS))
            prefix = datetime.now().strftime("tmp_a11_custody_%Y%m%d_%H%M%S_")
            folder = Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT / ".agent-tmp", prefix=prefix)))
            key = secrets.token_bytes(32)
            owner_id, challenge, inbox, seed = _enroll_worker(
                operator, runtime, secrets.token_urlsafe(24), folder, key)
            ticket, deliveries = _reopen_worker(runtime, owner_id, folder, key, challenge, inbox, pyotp.TOTP(seed).now())
            self.assertIsNotNone(ticket)
            self.assertEqual(deliveries, 1)
            owner = device_owner_setup.resume_owner(
                runtime, owner_id, load=OwnerStore(folder, key).load, deliver=inbox.append)
            self.assertTrue(owner.login.logout(ticket.key))
            with connect(admin) as db:
                before = db.execute("SELECT pg_postmaster_start_time()").fetchone()[0]
                counters = db.execute("SELECT starts, entries, last_step FROM tankei.device_issuers").fetchall()
                self.assertEqual(counters[0][0], 1)
            restart()
            with connect(admin) as db:
                self.assertGreater(db.execute("SELECT pg_postmaster_start_time()").fetchone()[0], before)
                self.assertEqual(db.execute("SELECT starts, entries, last_step FROM tankei.device_issuers").fetchall(),
                                 counters)
            restored = device_owner_setup.resume_owner(
                runtime, owner_id, load=OwnerStore(folder, key).load, deliver=inbox.append)
            self.assertIsNotNone(restored)
            self.assertIsNone(restored.login.status(ticket.key, "web"))
            self.assertEqual(len(inbox), 1)

    def test_upgrade_preserves_legacy_owner_without_enabling_resume(self):
        with cluster() as (admin, settings, app), connect(admin) as db:
            operator = Config.read(settings, migration=True)
            runtime = Config.read(app, migration=False)
            migrate(operator, "upgrade", 11)
            owner = db.execute("INSERT INTO tankei.device_owners DEFAULT VALUES RETURNING owner_id").fetchone()[0]
            issuer = digest(secrets.token_urlsafe(32))
            db.execute("INSERT INTO tankei.device_issuers(owner_id,digest) VALUES (%s,%s)", (owner, issuer))
            self.assertGreater(len(MIGRATIONS), 11)
            migrate(operator, "upgrade", len(MIGRATIONS))
            self.assertEqual(check_ready(runtime), len(MIGRATIONS))
            self.assertEqual(db.execute("SELECT owner_id,digest,resume_digest FROM tankei.device_issuers").fetchall(),
                             [(owner, issuer, None)])
            with connect(app) as user:
                self.assertFalse(user.execute("SELECT tankei.can_resume_owner(%s,%s,%s)",
                                              (owner, issuer, secrets.token_bytes(32))).fetchone()[0])
                with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                    user.execute("SELECT resume_digest FROM tankei.device_issuers")
            with self.assertRaises(DatabaseError):
                migrate(operator, "downgrade", 11)
            db.execute("REVOKE EXECUTE ON FUNCTION tankei.can_resume_owner(uuid,bytea,bytea) FROM tankei_app")
            with self.assertRaises(DatabaseError):
                check_ready(runtime)


class FirstOwnerTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db, app, cls.operator = cls.enterClassContext(sandbox())
        cls.app = Config.read(app, migration=False)

    def setUp(self):
        self.password = secrets.token_urlsafe(24)
        self.inbox = []
        self.addCleanup(self.db.execute, "TRUNCATE tankei.device_owners CASCADE")

    def create(self):
        pending = OwnerSetup(self.password, self.password)
        self.addCleanup(pending.close)
        phone = pyotp.parse_uri(pending.uri())
        self.assertEqual(phone.issuer, "TANKEI Lab")
        self.assertFalse(phone.secret in repr(pending) or self.password in repr(pending))
        return pending, phone

    def now(self):
        return self.db.execute("SELECT clock_timestamp()").fetchone()[0]

    def confirm(self, pending, code):
        def deliver(value):
            self.inbox.append(value)
            return True

        return pending.confirm(self.operator, self.app, code, deliver=deliver)

    def counts(self):
        return self.db.execute("""
            SELECT (SELECT count(*) FROM tankei.device_owners),
                   (SELECT count(*) FROM tankei.device_issuers),
                   (SELECT count(*) FROM tankei.device_sessions),
                   (SELECT count(*) FROM tankei.device_challenges),
                   (SELECT count(*) FROM tankei.device_sms_permits)
        """).fetchone()

    def store_owner(self, **route):
        pending, phone = self.create()
        records = {}

        def retain(record):
            records[record.owner_id] = record
            return True

        result = pending.confirm(self.operator, self.app, phone.at(self.now()), retain=retain,
                                 **(route or {"deliver": self.inbox.append}))
        self.assertIsNotNone(result)
        record = records[result.owner_id]
        self.assertFalse(any(value in repr(record) for value in
                             (record.authority, phone.secret, self.password, record.password_hash)))
        return record

    def test_fresh_process_resumes_one_challenge_without_resending_and_honors_logout(self):
        # The parent supplies a temporary host key and acts as the separate test phone.
        prefix = datetime.now().strftime("tmp_a11_custody_%Y%m%d_%H%M%S_")
        directory = Path(self.enterContext(tempfile.TemporaryDirectory(dir=ROOT / ".agent-tmp", prefix=prefix)))
        key = secrets.token_bytes(32)
        ctx = multiprocessing.get_context("spawn")
        with ProcessPoolExecutor(1, mp_context=ctx) as first:
            owner_id, challenge, inbox, seed = first.submit(
                _enroll_worker, self.operator, self.app, self.password, directory, key).result(timeout=20)
        self.assertEqual(self.counts(), (1, 1, 0, 1, 0))
        code = pyotp.TOTP(seed).now()
        with ProcessPoolExecutor(1, mp_context=ctx) as second:
            ticket, deliveries = second.submit(
                _reopen_worker, self.app, owner_id, directory, key, challenge, inbox, code).result(timeout=20)
        self.assertEqual(deliveries, 1)
        self.assertIsNotNone(ticket)
        self.assertEqual(self.counts(), (1, 1, 1, 0, 0))

        def reopen():
            return device_owner_setup.resume_owner(self.app, owner_id, load=OwnerStore(directory, key).load,
                                                   deliver=self.inbox.append).login

        login = reopen()
        self.assertEqual(login.status(ticket.key, "web")["expires_at"], ticket.expires_at.isoformat())
        self.assertIsNone(login.finish(challenge.key, inbox[0], code))
        self.assertIsNone(login.reenter(ticket.key, "web", self.password + "x"))
        self.assertTrue(login.logout(ticket.key))
        self.assertIsNone(reopen().status(ticket.key, "web"))
        self.assertFalse(self.inbox)

    def test_resume_rejects_missing_corrupt_or_unrelated_material_and_never_enrolls(self):
        record = self.store_owner()

        def resume(load, owner=record.owner_id):
            return device_owner_setup.resume_owner(self.app, owner, load=load, deliver=self.inbox.append)

        def unavailable(_):
            raise TimeoutError(self.password)

        self.assertIsNone(resume(unavailable))
        for other in (None, object(), replace(record, owner_id=uuid4()), replace(record, seed=pyotp.random_base32()),
                      replace(record, password_hash=PasswordHasher().hash(self.password)),
                      replace(record, authority=secrets.token_urlsafe(32)), replace(record, seed=None)):
            self.assertIsNone(resume(lambda _: other))
        self.assertIsNone(resume(lambda _: record, uuid4()))
        self.assertIsNotNone(resume({record.owner_id: record}.get))
        self.assertFalse(self.inbox)
        self.assertEqual(self.counts(), (1, 1, 0, 0, 0))

    def test_resume_never_unfreezes_or_reactivates_revoked_issuer(self):
        record = self.store_owner()
        for statement in ("UPDATE tankei.device_owners SET frozen=true",
                          "UPDATE tankei.device_issuers SET revoked=true"):
            self.db.execute("UPDATE tankei.device_owners SET frozen=false")
            self.db.execute(statement)
            self.assertIsNone(device_owner_setup.resume_owner(
                self.app, record.owner_id, load=lambda _: record, deliver=self.inbox.append))
        self.assertFalse(self.inbox)
        self.assertEqual(self.counts(), (1, 1, 0, 0, 0))

    def test_resume_requires_the_same_sms_route_and_preserves_exhausted_permit(self):
        lookups = []
        route = PnvsSms(phone="13" + str(secrets.randbelow(10**9)).zfill(9),
                        sign_name="隔离测试", template_code="100001", credentials=lambda: lookups.append(True))
        record = self.store_owner(pnvs=route)
        self.db.execute("""INSERT INTO tankei.device_sms_permits(owner_id,route,expires_at)
                           VALUES (%s,%s,clock_timestamp()+interval '1 hour')""",
                        (record.owner_id, route.route(record.authority.encode("ascii"))))

        def resume(**kwargs):
            return device_owner_setup.resume_owner(self.app, record.owner_id, load=lambda _: record, **kwargs)

        self.assertIsNone(resume(deliver=self.inbox.append))
        self.assertIsNone(resume(pnvs=replace(route, sign_name="其他签名")))
        self.assertIsNone(resume(pnvs=replace(route, phone="18" + route.phone[2:])))
        owner = resume(pnvs=route)
        self.assertIsNotNone(owner)
        self.assertFalse(lookups or self.inbox)
        self.assertEqual(self.db.execute("SELECT remaining, last_attempt FROM tankei.device_sms_permits").fetchall(),
                         [(0, None)])
        self.assertEqual(self.counts(), (1, 1, 0, 0, 1))

    def test_failed_custody_acknowledgement_rolls_back_and_orphan_is_unusable(self):
        records = []

        def failed(value):
            records.append(value)
            raise TimeoutError(value.seed)

        for retain in (failed, lambda _: False, lambda _: 1):
            pending, phone = self.create()
            with self.assertRaises(DatabaseError) as failure:
                pending.confirm(self.operator, self.app, phone.at(self.now()),
                                retain=retain, deliver=self.inbox.append)
            self.assertFalse(phone.secret in str(failure.exception))
            self.assertIsNone(pending.uri())
            self.assertEqual(self.counts(), (0, 0, 0, 0, 0))
        self.assertEqual(len(records), 1)
        self.assertIsNone(device_owner_setup.resume_owner(
            self.app, records[0].owner_id, load=lambda _: records[0], deliver=self.inbox.append))
        self.assertFalse(self.inbox)

    def test_resume_database_must_be_read_only_and_retain_attempt_limits(self):
        record = self.store_owner()
        self.db.execute("UPDATE tankei.device_issuers SET starts=3, entries=3")
        original = device_owner_setup.transaction
        modes = []

        @contextmanager
        def observe(*args, **kwargs):
            with original(*args, **kwargs) as db:
                modes.append(db.execute("SHOW transaction_read_only").fetchone()[0])
                yield db

        with patch.object(device_owner_setup, "transaction", observe):
            owner = device_owner_setup.resume_owner(
                self.app, record.owner_id, load=lambda _: record, deliver=self.inbox.append)
        self.assertEqual(modes, ["on"])
        self.assertIsNotNone(owner)
        self.assertIsNone(owner.login.begin("web", self.password))
        self.assertFalse(self.inbox)
        self.assertEqual(self.db.execute("SELECT starts,entries FROM tankei.device_issuers").fetchone(), (3, 3))

    def test_late_custody_acknowledgement_cannot_commit_or_grant_recovery(self):
        retained = []
        with patch.object(device_owner_setup, "monotonic", return_value=100) as clock:
            pending, phone = self.create()

            def retain(record):
                clock.return_value = 400
                retained.append(record)
                return True

            with self.assertRaises(DatabaseError):
                pending.confirm(self.operator, self.app, phone.at(self.now()),
                                retain=retain, deliver=self.inbox.append)
        self.assertEqual(len(retained), 1)
        self.assertEqual(self.counts(), (0, 0, 0, 0, 0))
        self.assertFalse(self.inbox)

    def test_initialization_neither_sends_nor_signs_in_and_consumes_the_enrollment_step(self):
        pending, phone = self.create()
        stamp = self.now()
        code = phone.at(stamp)
        registered = self.confirm(pending, code)
        self.assertIsNotNone(registered)
        self.assertIsNone(pending.uri())
        self.assertIsNone(self.confirm(pending, code))
        self.assertFalse(self.inbox)
        self.assertEqual(self.counts(), (1, 1, 0, 0, 0))
        self.assertIsNone(registered.sms_route)
        self.assertFalse(phone.secret in repr(registered) or self.password in repr(registered))
        step = self.db.execute("SELECT last_step FROM tankei.device_issuers WHERE owner_id=%s",
                               (registered.owner_id,)).fetchone()[0]
        self.assertEqual(step, phone.timecode(stamp))
        self.assertIsNone(registered.login.begin("web", self.password + "x"))
        self.assertFalse(self.inbox)
        challenge = registered.login.begin("web", self.password)
        self.assertIsNotNone(challenge)
        self.assertIsNone(registered.login.finish(challenge.key, self.inbox[-1], code))
        self.assertEqual(self.counts(), (1, 1, 0, 1, 0))

    def test_bad_password_confirmation_invalid_code_cancel_and_timeout_never_create_an_owner(self):
        for value, repeat in (("", ""), ("short", "short"), (" " * 32, " " * 32),
                              (self.password, self.password + "x"), ("x" * 129, "x" * 129),
                              (None, None), (self.password, 123)):
            with self.assertRaises(ValueError):
                OwnerSetup(value, repeat)
        pending, phone = self.create()
        self.assertIsNone(self.confirm(pending, "invalid"))
        self.assertIsNone(self.confirm(pending, phone.at(self.now())))
        cancelled, phone = self.create()
        cancelled.close()
        self.assertIsNone(self.confirm(cancelled, phone.at(self.now())))
        with patch.object(device_owner_setup, "monotonic", return_value=100):
            expired, phone = self.create()
        with patch.object(device_owner_setup, "monotonic", return_value=400):
            self.assertIsNone(expired.uri())
            self.assertIsNone(self.confirm(expired, phone.at(self.now())))
        self.assertEqual(self.counts(), (0, 0, 0, 0, 0))

    def test_only_the_matching_operator_can_initialize_and_apps_cannot_self_provision(self):
        pending, phone = self.create()
        with self.assertRaises(DatabaseError):
            pending.confirm(self.app, self.app, phone.at(self.now()), deliver=self.inbox.append)
        self.assertIsNone(pending.uri())
        pending, phone = self.create()
        different = Config(self.app.port + 1, self.app.user, self.app.password)
        with self.assertRaises(DatabaseError):
            pending.confirm(self.operator, different, phone.at(self.now()), deliver=self.inbox.append)
        self.assertEqual(self.counts(), (0, 0, 0, 0, 0))

    def test_expiration_after_database_wait_cannot_create_an_identity(self):
        with patch.object(device_owner_setup, "monotonic", return_value=100) as clock:
            pending, phone = self.create()
            original = device_owner_setup.check_ready

            def after_wait(config):
                result = original(config)
                clock.return_value = 400
                return result

            with patch.object(device_owner_setup, "check_ready", after_wait):
                self.assertIsNone(self.confirm(pending, phone.at(self.now())))
        self.assertIsNone(pending.uri())
        self.assertEqual(self.counts(), (0, 0, 0, 0, 0))

    def test_registering_an_sms_route_does_not_grant_delivery_or_read_cloud_credentials(self):
        pending, phone = self.create()
        lookups = []
        route = PnvsSms(phone="13" + str(secrets.randbelow(10**9)).zfill(9),
                        sign_name="隔离测试", template_code="100001", credentials=lambda: lookups.append(True))
        registered = pending.confirm(self.operator, self.app, phone.at(self.now()), pnvs=route)
        self.assertIsNotNone(registered)
        self.assertEqual(len(registered.sms_route), 32)
        self.assertFalse(lookups)
        self.assertEqual(self.counts(), (1, 1, 0, 0, 0))

    def test_rejects_an_unmatched_six_digit_code_and_future_step(self):
        pending, phone = self.create()
        stamp = self.now()
        accepted = {phone.at(stamp, counter_offset=offset) for offset in (-1, 0, 1)}
        other = next(value for value in ("000000", "100000", "200000", "300000") if value not in accepted)
        self.assertIsNone(self.confirm(pending, other))
        pending, phone = self.create()
        stamp = self.now()
        accepted = {phone.at(stamp, counter_offset=offset) for offset in (-1, 0, 1)}
        future = next(code for offset in range(2, 8)
                      if (code := phone.at(stamp, counter_offset=offset)) not in accepted)
        self.assertIsNone(self.confirm(pending, future))
        self.assertEqual(self.counts(), (0, 0, 0, 0, 0))

    def test_concurrent_setups_cannot_replace_an_existing_even_frozen_owner(self):
        candidates = [self.create(), self.create()]

        def submit(pair):
            pending, phone = pair
            return self.confirm(pending, phone.at(self.now()))

        with ThreadPoolExecutor(max_workers=2) as executor:
            completed = list(executor.map(submit, candidates))
        self.assertEqual(completed.count(None), 1)
        self.assertEqual(self.counts(), (1, 1, 0, 0, 0))
        owner = next(item.owner_id for item in completed if item)
        self.db.execute("UPDATE tankei.device_owners SET frozen=true")
        self.assertIsNone(submit(self.create()))
        self.assertEqual(self.db.execute("SELECT owner_id, frozen FROM tankei.device_owners").fetchall(),
                         [(owner, True)])

    def test_issuer_write_failure_rolls_back_owner_and_invalidates_the_pending_setup(self):
        pending, phone = self.create()
        self.db.execute("ALTER TABLE tankei.device_issuers ADD CONSTRAINT test_deny CHECK (false)")
        try:
            with self.assertRaises(DatabaseError):
                self.confirm(pending, phone.at(self.now()))
        finally:
            self.db.execute("ALTER TABLE tankei.device_issuers DROP CONSTRAINT test_deny")
        self.assertIsNone(pending.uri())
        self.assertEqual(self.counts(), (0, 0, 0, 0, 0))


class DeviceLoginTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db, cls.app, _ = cls.enterClassContext(sandbox())
        cls.config = Config.read(cls.app, migration=False)
        cls.service = DeviceEnrollment(cls.config)
        cls.password = secrets.token_urlsafe(24)
        cls.verifier = PasswordHasher().hash(cls.password)

    def setUp(self):
        self.owner = self.db.execute(
            "INSERT INTO tankei.device_owners DEFAULT VALUES RETURNING owner_id"
        ).fetchone()[0]
        self.authority = secrets.token_urlsafe(32)
        self.db.execute("INSERT INTO tankei.device_issuers (owner_id,digest) VALUES (%s,%s)",
                        (self.owner, digest(self.authority)))
        self.authenticator = pyotp.TOTP(pyotp.random_base32())
        self.inbox = []
        self.login = self.rebuild()

    def rebuild(self, **options):
        settings = dict(authority=self.authority, password_hash=self.verifier,
                        seed=self.authenticator.secret, deliver=self.deliver)
        return DeviceOwnerLogin(self.config, **(settings | options))

    def deliver(self, value):
        self.inbox.append(value)
        return True

    def otp(self):
        stamp = self.db.execute("SELECT clock_timestamp()").fetchone()[0]
        return self.authenticator.at(stamp)

    def begin(self, client="app"):
        challenge = self.login.begin(client, self.password)
        self.assertIsNotNone(challenge)
        self.assertEqual(len(self.inbox[-1]), 6)
        self.assertNotIn(challenge.key, repr(challenge))
        return challenge.key, self.inbox[-1]

    def issue(self, client="app"):
        key, sms = self.begin(client)
        session = self.login.finish(key, sms, self.otp())
        self.assertIsNotNone(session)
        self.assertNotIn(session.key, repr(session))
        return session

    def test_login_issues_independent_app_session_never_extended_by_pairing(self):
        token = self.issue()
        self.assertEqual(token.client, "app")
        invitation = self.service.invite(token.key, uuid4())
        self.assertIsNotNone(invitation)
        self.assertIsNotNone(self.service.lookup(token.key, invitation.pair_ref))
        owner, issued, deadline = self.db.execute("""
            SELECT owner_id, issued_at, expires_at FROM tankei.device_sessions WHERE digest=%s
        """, (digest(token.key),)).fetchone()
        self.assertEqual((owner, deadline), (self.owner, token.expires_at))
        self.assertEqual(deadline - issued, timedelta(days=15))
        self.assertTrue(self.login.logout(token.key))
        self.assertIsNone(self.service.lookup(token.key, invitation.pair_ref))
        self.assertFalse(self.login.logout(token.key))

    def test_challenge_is_one_shot_even_across_issuer_restart_and_concurrent_finishes(self):
        challenge, sms = self.begin("web")
        otp = self.otp()
        def finish(_):
            return self.rebuild().finish(challenge, sms, otp)
        with ThreadPoolExecutor(max_workers=3) as executor:
            sessions = list(executor.map(finish, range(3)))
        self.assertEqual(sessions.count(None), 2)
        token = next(value for value in sessions if value)
        self.assertEqual(token.client, "web")
        self.assertEqual(self.db.execute("""
            SELECT expires_at - issued_at FROM tankei.device_sessions WHERE digest=%s
        """, (digest(token.key),)).fetchone()[0], timedelta(hours=72))
        self.assertIsNone(self.login.finish(challenge, sms, otp))

    def test_no_second_session_in_used_authenticator_step(self):
        challenge, sms = self.begin()
        self.db.execute("UPDATE tankei.device_issuers SET last_step=%s WHERE owner_id=%s",
                        (2**40, self.owner))
        self.assertIsNone(self.login.finish(challenge, sms, self.otp()))
        self.assertEqual(self.count(), 0)

    def test_authenticator_checks_current_then_previous_but_not_future_steps(self):
        now = datetime(2026, 12, 30, 10, 0, tzinfo=UTC)
        step = self.authenticator.timecode(now)
        codes = [self.authenticator.at(now, counter_offset=i) for i in (-2, -1, 0, 1)]
        while len(set(codes)) != len(codes):
            now += timedelta(minutes=2)
            step = self.authenticator.timecode(now)
            codes = [self.authenticator.at(now, counter_offset=i) for i in (-2, -1, 0, 1)]
        for code, expected in zip(codes, (None, step - 1, step, None), strict=True):
            self.assertEqual(device_login.authenticator_step(self.authenticator, code, now), expected)
        for invalid in (None, 123456, "", "１２３４５６", codes[2] + "\n"):
            self.assertIsNone(device_login.authenticator_step(self.authenticator, invalid, now))
        self.assertIsNone(device_login.authenticator_step(self.authenticator, codes[2], now.replace(tzinfo=None)))

    def test_independent_app_code_cannot_issue_twice_across_clients(self):
        phone = pyotp.parse_uri(self.authenticator.provisioning_uri("temporary", issuer_name="TANKEI Lab"))
        web, web_sms = self.begin("web")
        app, app_sms = self.begin("app")
        code = phone.at(self.db.execute("SELECT clock_timestamp()").fetchone()[0])
        self.assertIsNotNone(self.login.finish(web, web_sms, code, client="web"))
        self.assertIsNone(self.rebuild().finish(app, app_sms, code, client="app"))
        self.assertEqual(self.count(), 1)

    def test_wrong_password_unknown_issuer_and_failed_delivery_issue_no_session(self):
        self.assertIsNone(self.login.begin("web", secrets.token_urlsafe(20)))
        self.assertIsNone(self.rebuild(authority=secrets.token_urlsafe(32)).begin("app", self.password))
        self.assertIsNone(self.login.begin("other", self.password))
        self.assertEqual(self.inbox, [])
        def unavailable(_):
            raise TimeoutError
        self.assertIsNone(self.rebuild(deliver=unavailable).begin("app", self.password))
        self.assertIsNone(self.rebuild(deliver=lambda _: False).begin("web", self.password))
        self.assertEqual(self.db.execute(
            "SELECT count(*) FROM tankei.device_challenges WHERE owner_id=%s AND delivered",
            (self.owner,)).fetchone()[0], 0)
        self.assertEqual(self.count(), 0)

    def count(self):
        return self.db.execute("SELECT count(*) FROM tankei.device_sessions WHERE owner_id=%s",
                               (self.owner,)).fetchone()[0]

    def test_client_replacement_and_expiration_invalidate_only_their_own_challenge(self):
        old, old_sms = self.begin()
        web, web_sms = self.begin("web")
        new, new_sms = self.begin()
        self.assertIsNone(self.login.finish(old, old_sms, self.otp()))
        self.db.execute("UPDATE tankei.device_challenges SET expires_at=clock_timestamp() WHERE digest=%s",
                        (digest(new),))
        self.assertIsNone(self.login.finish(new, new_sms, self.otp()))
        self.assertIsNotNone(self.login.finish(web, web_sms, self.otp()))
        self.assertEqual(self.count(), 1)

    def test_bad_codes_and_attempt_limits_persist_without_revealing_credentials(self):
        challenge, sms = self.begin()
        invalid = str((int(sms) + 1) % 1_000_000).zfill(6)
        self.assertIsNone(self.login.finish(challenge, invalid, self.otp()))
        self.assertIsNone(self.login.finish(challenge, sms, "no-code"))
        self.assertIsNone(self.login.finish(challenge, sms, None))
        self.assertEqual(self.db.execute("SELECT attempts FROM tankei.device_challenges WHERE digest=%s",
                                         (digest(challenge),)).fetchone()[0], 3)
        self.assertIsNone(self.rebuild().finish(challenge, sms, self.otp()))
        self.db.execute("UPDATE tankei.device_issuers SET starts=3 WHERE owner_id=%s", (self.owner,))
        self.assertIsNone(self.rebuild().begin("web", self.password))
        self.assertEqual(len(self.inbox), 1)
        self.assertEqual(self.count(), 0)

    def test_mismatched_totp_is_rejected_and_delivery_cannot_be_reused_after_issuer_rotation(self):
        key, sms = self.begin()
        self.assertIsNone(self.login.finish(key, sms, "abcdef"))
        self.assertIsNone(self.login.finish(key, sms, "１２３４５６"))
        self.authority = secrets.token_urlsafe(32)
        self.db.execute("UPDATE tankei.device_issuers SET digest=%s WHERE owner_id=%s",
                        (digest(self.authority), self.owner))
        self.assertIsNone(self.login.finish(key, sms, self.otp()))
        self.assertIsNone(self.rebuild().finish(key, sms, self.otp()))
        self.assertEqual(self.count(), 0)

    def test_real_wrong_code_does_not_consume_the_valid_authenticator_step(self):
        key, sms = self.begin()
        stamp = self.db.execute("SELECT clock_timestamp()").fetchone()[0]
        known = {self.authenticator.at(stamp + timedelta(seconds=30*i)) for i in range(-1, 3)}
        invalid = next(f"{n:06d}" for n in range(6) if f"{n:06d}" not in known)
        self.assertIsNone(self.login.finish(key, sms, invalid))
        self.assertEqual(self.count(), 0)
        self.assertIsNotNone(self.login.finish(key, sms, self.otp()))

    def test_failed_password_starts_are_throttled_and_reset_only_by_server_time(self):
        for _ in range(3):
            self.assertIsNone(self.login.begin("web", secrets.token_urlsafe(20)))
        self.assertIsNone(self.rebuild().begin("web", self.password))
        self.assertEqual(self.inbox, [])
        self.db.execute("UPDATE tankei.device_issuers SET window_start=clock_timestamp()-interval '5 minutes' "
                        "WHERE owner_id=%s", (self.owner,))
        self.assertIsNotNone(self.begin("web"))
        self.assertEqual(len(self.inbox), 1)

    def test_explicit_verified_reentry_rotates_same_client_only_and_expired_sessions_stay_dead(self):
        token = self.issue("web")
        self.assertIsNone(self.login.reenter(token.key, "app", self.password))
        self.assertIsNone(self.login.reenter(token.key, "web", "not-the-password"))
        self.assertIsNotNone(self.service.invite(token.key, uuid4()))
        next_token = self.login.reenter(token.key, "web", self.password)
        self.assertIsNotNone(next_token)
        self.assertEqual(next_token.client, "web")
        self.assertGreater(next_token.expires_at, token.expires_at)
        self.assertNotEqual(digest(next_token.key), digest(token.key))
        self.assertIsNone(self.service.invite(token.key, uuid4()))
        self.assertIsNotNone(self.service.invite(next_token.key, uuid4()))
        self.db.execute("UPDATE tankei.device_sessions SET expires_at=clock_timestamp() WHERE digest=%s",
                        (digest(next_token.key),))
        self.assertIsNone(self.login.reenter(next_token.key, "web", self.password))
        self.assertIsNone(self.service.invite(next_token.key, uuid4()))

    def test_pending_bind_cannot_use_logged_out_approval(self):
        token = self.issue()
        device, secret, ref = "device-login", secrets.token_urlsafe(32), uuid4()
        invitation = self.service.invite(token.key, ref)
        self.assertEqual(self.service.claim(invitation.code, device, secret), ref)
        fp = hashlib.sha256(digest(secret)).hexdigest()
        self.assertEqual(self.service.decide(token.key, ref, "confirm", device, fp), "confirmed")
        self.assertTrue(self.login.logout(token.key))
        self.assertIsNone(self.service.bind(ref, device, secret))

    def test_another_tab_cannot_rotate_away_a_pending_approval(self):
        token = self.issue("web")
        device, secret, ref = "device-tab", secrets.token_urlsafe(32), uuid4()
        invitation = self.service.invite(token.key, ref)
        self.assertEqual(self.service.claim(invitation.code, device, secret), ref)
        fp = hashlib.sha256(digest(secret)).hexdigest()
        verify = self.login._verify_password

        def approve_during_verification(password):
            self.assertEqual(self.service.decide(token.key, ref, "confirm", device, fp), "confirmed")
            return verify(password)

        with patch.object(self.login, "_verify_password", side_effect=approve_during_verification):
            self.assertIsNone(self.login.reenter(token.key, "web", self.password))
        self.assertIsNone(self.login.reenter(token.key, "web", self.password))
        self.assertIsNotNone(self.service.bind(ref, device, secret))
        self.assertIsNotNone(self.login.reenter(token.key, "web", self.password))

    def test_pending_login_cannot_unfreeze_owner_or_bypass_revoked_issuer(self):
        first, sms = self.begin()
        self.db.execute("UPDATE tankei.device_issuers SET revoked=true WHERE owner_id=%s", (self.owner,))
        self.assertIsNone(self.login.finish(first, sms, self.otp()))
        self.db.execute("UPDATE tankei.device_issuers SET revoked=false WHERE owner_id=%s", (self.owner,))
        challenge, sms = self.begin()
        self.db.execute("UPDATE tankei.device_owners SET frozen=true WHERE owner_id=%s", (self.owner,))
        self.assertIsNone(self.login.finish(challenge, sms, self.otp()))
        self.assertIsNone(self.login.begin("web", self.password))
        self.assertEqual(self.count(), 0)

    def test_application_has_no_direct_table_grants(self):
        with connect(self.app) as app:
            for table in ("device_issuers", "device_challenges"):
                with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                    app.execute(f"SELECT * FROM tankei.{table}")
        self.db.execute("GRANT SELECT (digest) ON tankei.device_challenges TO tankei_app")
        try:
            with self.assertRaises(DatabaseError):
                check_ready(self.config)
        finally:
            self.db.execute("REVOKE SELECT (digest) ON tankei.device_challenges FROM tankei_app")

    def test_tls_login_to_invitation_and_logout_without_client_selected_identity(self):
        app = create_device_lab_app(DeviceLab(self.service), login=self.login)
        with loopback(app) as (port, context):
            def post(path, body, expected, token=None):
                headers = {"Content-Type": "application/json"}
                if token:
                    headers["Authorization"] = "Bearer " + token
                client = HTTPSConnection(HOST, port, context=context, timeout=10)
                try:
                    client.request("POST", "/v1/" + path, json.dumps(body), headers)
                    result = client.getresponse()
                    self.assertEqual(result.status, expected)
                    self.assertEqual(result.getheader("cache-control"), "no-store")
                    raw = result.read()
                    self.assertFalse(self.password.encode() in raw or self.authority.encode() in raw)
                    return json.loads(raw)
                finally:
                    client.close()
            begin = {"password": self.password, "client": "web"}
            post("login/begin", begin | {"owner_id": str(self.owner)}, 400)
            post("login/begin", begin | {"client": "app"}, 400)
            pending = post("login/begin", begin, 202)
            self.assertEqual(set(pending), {"challenge", "expires_at"})
            verify = {"challenge": pending["challenge"], "sms": self.inbox[-1], "totp": self.otp()}
            post("login/finish", verify | {"sms_ok": True}, 400)
            issued = post("login/finish", verify, 200)
            self.assertEqual(set(issued), {"session", "expires_at", "client"})
            fields = {"pair_ref": str(uuid4())}
            token = issued["session"]
            post("pairing/invite", fields, 201, token)
            renewed = post("login/reenter", {"password": self.password}, 200, token)
            post("pairing/lookup", fields, 403, token)
            token = renewed["session"]
            post("pairing/lookup", fields, 200, token)
            post("login/logout", {}, 200, token)
            post("pairing/lookup", fields, 403, token)
