"""DEV-11: three factors, PostgreSQL time and owner-scoped one-shot session issuance."""

import hashlib
import json
import secrets
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from http.client import HTTPSConnection
from unittest.mock import patch
from uuid import uuid4

import psycopg
import pyotp
from argon2 import PasswordHasher

from tankei_core import device_login, device_owner_setup
from tankei_core.config import Config
from tankei_core.database import DatabaseError, check_ready
from tankei_core.device_enrollment import DeviceEnrollment
from tankei_core.device_lab import DeviceLab
from tankei_core.device_lab_app import create_device_lab_app
from tankei_core.device_login import DeviceOwnerLogin
from tankei_core.device_owner_setup import OwnerSetup
from tankei_core.device_pnvs import PnvsSms
from test_core_cluster import HOST, connect
from test_core_device_wss import loopback
from test_core_http import sandbox


def digest(text):
    return hashlib.sha256(text.encode("ascii")).digest()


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
