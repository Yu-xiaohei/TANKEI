"""A-11 PNVS: synthetic credentials only. Never contact the provider."""

import hashlib
import json
import secrets
import ssl
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from http.client import HTTPSConnection
from http.cookies import SimpleCookie
from threading import Event
from unittest.mock import patch
from urllib.parse import parse_qs

import psycopg
import pyotp
from argon2 import PasswordHasher
from fastapi import FastAPI, Request

from tankei_core.config import HOST, Config
from tankei_core.database import MIGRATIONS, DatabaseError, check_ready, migrate
from tankei_core.device_console import create_console
from tankei_core.device_enrollment import DeviceEnrollment
from tankei_core.device_lab import DeviceLab
from tankei_core.device_login import DeviceOwnerLogin
from tankei_core.device_pnvs import AliyunSts, PnvsSms, _headers
from tankei_core.device_transport import MAX_FRAME_BYTES
from test_core_cluster import cluster, connect
from test_core_device_enrollment import digest
from test_core_device_wss import loopback
from test_core_http import sandbox


def synthetic_credentials():
    return {
        "AccessKeyId": "STS." + secrets.token_hex(12),
        "AccessKeySecret": secrets.token_hex(16),
        "SecurityToken": secrets.token_urlsafe(48),
        "Expiration": (datetime.now(UTC) + timedelta(minutes=15)).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


@contextmanager
def loopback_pnvs(sts):
    provider, sent = FastAPI(), []

    @provider.post("/")
    async def receive(request: Request):
        body = await request.body()
        if (request.url.query or request.headers["host"] != "dypnsapi.aliyuncs.com"
                or request.headers["content-type"] != "application/x-www-form-urlencoded"
                or request.headers["x-acs-content-sha256"] != hashlib.sha256(body).hexdigest()
                or request.headers["x-acs-security-token"] != sts.token):
            return {"Success": False}
        params = parse_qs(body.decode("ascii"), strict_parsing=True)
        sent.append(params)
        return {"Success": True, "Code": "OK", "RequestId": "loopback",
                "Model": {"OutId": params["OutId"][0], "BizId": "test-only"}}

    with loopback(provider) as (port, tls):
        def connect_local(host, *, timeout, context):
            if host != "dypnsapi.aliyuncs.com" or not context.check_hostname:
                raise ValueError("unexpected SMS transport")
            return HTTPSConnection(HOST, port, context=tls, timeout=timeout)

        yield connect_local, sent


class PnvsContractTest(unittest.TestCase):
    def test_signed_headers_match_the_offline_sdk_fixture(self):
        keys = [hashlib.sha256(bytes([i])).hexdigest()[:24] for i in range(3)]
        credentials = AliyunSts(key_id="STS." + keys[0], secret=keys[1], token=keys[2],
                                expires_at=datetime(2026, 12, 30, 5, 0, tzinfo=UTC))
        body = b"ActionFixture=offline%2Btest&CountryCode=86"
        with (patch("tankei_core.device_pnvs.datetime") as clock,
              patch("tankei_core.device_pnvs.secrets.token_hex", return_value="ab" * 16)):
            clock.now.return_value = datetime(2026, 12, 30, 4, 0, tzinfo=UTC)
            headers = _headers(body, credentials)
        # Digest of the authorization produced by alibabacloud-tea-openapi 0.4.10.
        authorization = headers.pop("Authorization")
        self.assertEqual(hashlib.sha256(authorization.encode("ascii")).hexdigest(),
                         "ab5abe9c2f5e32b317871a74917c963c1763c275339598eaee11bd3814a69924")
        self.assertEqual(authorization.split(",")[1], "SignedHeaders=" + ";".join(sorted(headers)))

    def test_sts_fields_and_expiration_are_checked_without_echoing_inputs(self):
        fields = synthetic_credentials()
        sts = AliyunSts.from_credentials(fields)
        self.assertTrue((sts.key_id, sts.secret, sts.token) == (
            fields["AccessKeyId"], fields["AccessKeySecret"], fields["SecurityToken"]))
        expiry = datetime.fromisoformat(fields["Expiration"])
        self.assertEqual(sts.expires_at, expiry)
        self.assertTrue(sts.usable_at(expiry - timedelta(seconds=31)))
        for left in (30, 1, 0, -1):
            self.assertFalse(sts.usable_at(expiry - timedelta(seconds=left)))
        for invalid in (None, {}, {**fields, "Expiration": None},
                        {**fields, "Expiration": fields["SecurityToken"]},
                        {**fields, "Expiration": "2026-02-30T12:00:00Z"},
                        {**fields, "Expiration": "2026-12-30T12:00:00"},
                        *({k: v for k, v in fields.items() if k != missing} for missing in fields)):
            with self.assertRaises(ValueError) as rejected:
                AliyunSts.from_credentials(invalid)
            self.assertFalse(any(value in str(rejected.exception) for value in fields.values()))

    def test_variable_length_token_is_preserved_in_the_signed_headers(self):
        token = secrets.token_urlsafe(6400) + "+/="
        sts = AliyunSts.from_credentials({**synthetic_credentials(), "SecurityToken": token})
        headers = _headers(b"offline", sts)
        self.assertTrue(headers["x-acs-security-token"] == token)
        self.assertIn("x-acs-security-token", headers["Authorization"])
        with self.assertRaises(ValueError):
            replace(sts, token=token + "\r")

    def test_invalid_routes_or_credentials_never_enter_a_request(self):
        sts = AliyunSts.from_credentials(synthetic_credentials())
        sms = PnvsSms(phone="13" + "0" * 9, sign_name="隔离测试", template_code="100001",
                      credentials=lambda: sts)
        for invalid in ({"phone": "+86" + sms.phone}, {"phone": "13" + "０" * 9},
                        {"sign_name": "a\r\nb"}, {"template_code": "1234567"},
                        {"template_code": "100003"}, {"credentials": None}):
            with self.assertRaises(ValueError):
                replace(sms, **invalid)
        for invalid in ({"token": ""}, {"token": "a\nb"}, {"secret": None}, {"key_id": "STS.a,b"},
                        {"key_id": "STS."}, {"key_id": "STS.a.b"}, {"key_id": "LTAI" + secrets.token_hex(10)},
                        {"expires_at": None}, {"expires_at": datetime(2026, 12, 30)}):
            with self.assertRaises(ValueError):
                replace(sts, **invalid)
        self.assertFalse(any(value in repr(sts) for value in (sts.token, sts.secret, sts.key_id)))
        self.assertNotIn(sms.phone, repr(sms))


class PnvsRoleTest(unittest.TestCase):
    def setUp(self):
        self.account = "1" + str(secrets.randbelow(10**15)).zfill(15)
        self.role = f"acs:ram::{self.account}:role/tankei.sms-lab"
        self.identity = {"IdentityType": "RAMUser", "AccountId": self.account}
        self.fields = synthetic_credentials()
        self.calls = []

    def identify(self):
        self.calls.append("identify")
        return self.identity

    def assume(self, request):
        self.calls.append(request)
        return {
            "AssumedRoleUser": {"Arn": f"{self.role}/{request['RoleSessionName']}"},
            "Credentials": self.fields,
        }

    def acquire(self, **changes):
        return AliyunSts.for_sms_role(**{
            "role_arn": self.role, "identify": self.identify, "assume": self.assume, **changes,
        })

    def test_same_account_ram_user_requests_only_login_sms_for_fifteen_minutes(self):
        sts = self.acquire()
        self.assertTrue(sts == AliyunSts.from_credentials(self.fields))
        self.assertEqual(len(self.calls), 2)
        self.assertEqual(self.calls[0], "identify")
        request = self.calls[1]
        self.assertEqual(set(request), {"RoleArn", "RoleSessionName", "DurationSeconds", "Policy"})
        self.assertEqual(request["RoleArn"], self.role)
        self.assertRegex(request["RoleSessionName"], r"^tankei-pnvs-[0-9a-f]{24}$")
        self.assertEqual(request["DurationSeconds"], 900)
        self.assertEqual(json.loads(request["Policy"]), {
            "Version": "1", "Statement": [
                {"Effect": "Allow", "Action": ["dypns:SendSmsVerifyCode"], "Resource": "*"},
            ],
        })
        self.acquire()
        self.assertNotEqual(self.calls[3]["RoleSessionName"], request["RoleSessionName"])

    def test_invalid_target_never_contacts_identity_provider(self):
        for arn in (None, "", self.role + "/second", self.role + "\n", self.role + "*",
                    self.role.replace(":role/", ":user/"), self.role.replace(self.account, "*"),
                    self.role.replace("tankei.sms-lab", "x" * 65)):
            self.assertIsNone(self.acquire(role_arn=arn))
        self.assertEqual(self.calls, [])

    def test_root_unknown_or_different_account_never_assumes_a_role(self):
        for identity in (None, {}, {"AccountId": self.account, "IdentityType": "Account"},
                         {"AccountId": self.account, "IdentityType": "AssumedRoleUser"},
                         {"AccountId": "2" + self.account[1:], "IdentityType": "RAMUser"}):
            self.calls.clear()
            self.identity = identity
            self.assertIsNone(self.acquire())
            self.assertEqual(self.calls, ["identify"])

    def test_wrong_role_session_lifetime_or_credential_type_is_rejected(self):
        def response(request):
            body = self.assume(request)
            adjust(body)
            return body

        for adjust in (
            lambda b: b.pop("AssumedRoleUser"),
            lambda b: b["AssumedRoleUser"].update(Arn=self.role + "/previous"),
            lambda b: b["AssumedRoleUser"].update(Arn=b["AssumedRoleUser"]["Arn"].replace("lab", "other")),
            lambda b: b.pop("Credentials"),
            lambda b: b.update(Credentials={**self.fields, "AccessKeyId": "LTAI" + secrets.token_hex(8)}),
            lambda b: b.update(Credentials={**self.fields, "Expiration": "2000-01-01T00:00:00Z"}),
            lambda b: b.update(Credentials={**self.fields, "Expiration": "2099-01-01T00:00:00Z"}),
        ):
            self.calls.clear()
            self.assertIsNone(self.acquire(assume=response))
            self.assertEqual(len(self.calls), 2)

    def test_provider_failure_stops_without_echo_or_retry(self):
        def fail(*args):
            self.calls.append("failed")
            raise TimeoutError(self.fields["SecurityToken"])

        self.assertIsNone(self.acquire(identify=fail))
        self.assertEqual(self.calls, ["failed"])
        self.calls.clear()
        self.assertIsNone(self.acquire(assume=fail))
        self.assertEqual(self.calls, ["identify", "failed"])


class PnvsMigrationTest(unittest.TestCase):
    def test_existing_issuer_is_preserved_but_not_granted_an_allowance(self):
        with cluster() as (admin, settings, app), connect(admin) as db:
            migrator = Config.read(settings, migration=True)
            runtime = Config.read(app, migration=False)
            migrate(migrator, "upgrade", 10)
            owner = db.execute("INSERT INTO tankei.device_owners DEFAULT VALUES RETURNING owner_id").fetchone()[0]
            issuer = digest(secrets.token_urlsafe(32))
            db.execute("INSERT INTO tankei.device_issuers (owner_id,digest) VALUES (%s,%s)", (owner, issuer))
            with self.assertRaises(DatabaseError):
                check_ready(runtime)
            migrate(migrator, "upgrade", len(MIGRATIONS))
            self.assertEqual(check_ready(runtime), len(MIGRATIONS))
            self.assertEqual(db.execute("SELECT count(*) FROM tankei.device_sms_permits").fetchone(), (0,))
            with self.assertRaises(DatabaseError):
                migrate(migrator, "downgrade", 10)
            self.assertEqual(check_ready(runtime), len(MIGRATIONS))
            self.assertEqual(db.execute("SELECT owner_id FROM tankei.device_issuers WHERE digest=%s",
                                        (issuer,)).fetchone(), (owner,))


class PnvsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db, cls.app, _ = cls.enterClassContext(sandbox())
        cls.config = Config.read(cls.app, migration=False)
        cls.password = secrets.token_urlsafe(24)
        cls.password_hash = PasswordHasher().hash(cls.password)

    def setUp(self):
        self.owner = self.db.execute(
            "INSERT INTO tankei.device_owners DEFAULT VALUES RETURNING owner_id"
        ).fetchone()[0]
        self.authority = secrets.token_urlsafe(32)
        self.db.execute("INSERT INTO tankei.device_issuers (owner_id,digest) VALUES (%s,%s)",
                        (self.owner, digest(self.authority)))
        self.authenticator = pyotp.TOTP(pyotp.random_base32())
        self.sts = AliyunSts.from_credentials(synthetic_credentials())
        self.sms = PnvsSms(phone="13" + str(secrets.randbelow(10**9)).zfill(9),
                           sign_name="隔离测试", template_code="100001", credentials=lambda: self.sts)
        self.login = self.rebuild()
        self.https = self.enterContext(patch("tankei_core.device_pnvs.HTTPSConnection", autospec=True))
        self.client = self.https.return_value
        self.response = self.client.getresponse.return_value
        self.response.status = 200
        self.response.read.side_effect = self.accept

    def rebuild(self, **changes):
        return DeviceOwnerLogin(self.config, authority=self.authority, password_hash=self.password_hash,
                                seed=self.authenticator.secret, pnvs=replace(self.sms, **changes))

    def grant(self, attempts=1):
        self.db.execute("""
            INSERT INTO tankei.device_sms_permits(owner_id, route, remaining, expires_at)
            VALUES (%s, %s, %s, clock_timestamp() + interval '10 minutes')
        """, (self.owner, self.sms.route(self.authority.encode("ascii")), attempts))

    def budget(self):
        return self.db.execute(
            "SELECT remaining, last_ref FROM tankei.device_sms_permits WHERE owner_id=%s",
            (self.owner,)).fetchone()

    def payload(self):
        return parse_qs(self.client.request.call_args.kwargs["body"].decode("ascii"),
                        strict_parsing=True, keep_blank_values=True)

    def accept(self, size):
        return json.dumps({"Code": "OK", "Success": True, "RequestId": "test-request",
                           "Model": {"OutId": self.payload()["OutId"][0], "BizId": "test-business"}}).encode()

    def totp(self):
        return self.authenticator.at(self.db.execute("SELECT clock_timestamp()").fetchone()[0])

    def test_password_and_backend_permit_are_both_required(self):
        self.assertIsNone(self.login.begin("web", self.password))
        self.grant()
        self.assertIsNone(self.login.begin("app", secrets.token_urlsafe(17)))
        self.assertIsNone(self.rebuild(sign_name="其他签名").begin("web", self.password))
        self.assertEqual(self.budget(), (1, None))
        self.https.assert_not_called()

    def test_cannot_enable_a_fallback_or_send_without_a_live_grant(self):
        with self.assertRaises(ValueError):
            DeviceOwnerLogin(self.config, authority=self.authority, password_hash=self.password_hash,
                             seed=self.authenticator.secret, deliver=lambda _: True, pnvs=self.sms)
        self.grant()
        self.assertIsNone(self.rebuild(credentials=lambda: None).begin("web", self.password))
        self.assertEqual(self.budget(), (1, None))
        self.db.execute("UPDATE tankei.device_sms_permits SET expires_at=clock_timestamp() "
                        "WHERE owner_id=%s", (self.owner,))
        self.assertIsNone(self.login.begin("web", self.password))
        self.assertEqual(self.budget(), (1, None))
        self.https.assert_not_called()

    def test_freeze_while_preparing_credentials_cancels_the_send(self):
        self.grant()

        def freeze():
            self.db.execute("UPDATE tankei.device_owners SET frozen=true WHERE owner_id=%s", (self.owner,))
            return self.sts

        self.assertIsNone(self.rebuild(credentials=freeze).begin("web", self.password))
        self.https.assert_not_called()
        self.assertEqual(self.budget(), (1, None))

    def test_stale_credentials_never_burn_the_only_permit_before_refresh(self):
        self.grant()
        for left in (-1, 15):
            self.sts = replace(self.sts, expires_at=datetime.now(UTC) + timedelta(seconds=left))
            self.assertIsNone(self.login.begin("web", self.password))
            self.assertEqual(self.budget(), (1, None))
            self.https.assert_not_called()
        self.sts = AliyunSts.from_credentials(synthetic_credentials())
        self.assertIsNotNone(self.login.begin("app", self.password))
        self.assertEqual(self.budget()[0], 0)
        self.assertTrue(self.client.request.call_args.kwargs["headers"]["x-acs-security-token"] == self.sts.token)
        self.client.request.assert_called_once()

    def test_failed_role_exchange_preserves_the_only_permit(self):
        self.grant()
        account = "1" + str(secrets.randbelow(10**15)).zfill(15)
        role = f"acs:ram::{account}:role/tankei.sms-lab"
        identity = {"IdentityType": "RAMUser", "AccountId": account}
        issued = synthetic_credentials()

        def obtain(arn):
            return AliyunSts.for_sms_role(
                role_arn=role, identify=lambda: identity,
                assume=lambda req: {"AssumedRoleUser": {"Arn": arn + "/" + req["RoleSessionName"]},
                                    "Credentials": issued})

        denied = obtain(role + "-other")
        self.assertIsNone(self.rebuild(credentials=lambda: denied).begin("web", self.password))
        self.assertEqual(self.budget(), (1, None))
        self.https.assert_not_called()
        prepared = obtain(role)
        self.assertIsNotNone(self.rebuild(credentials=lambda: prepared).begin("web", self.password))
        self.assertEqual(self.budget()[0], 0)
        self.client.request.assert_called_once()
        self.assertTrue(self.client.request.call_args.kwargs["headers"]["x-acs-security-token"]
                        == issued["SecurityToken"])

    def test_freeze_in_flight_prevents_sign_in_even_if_accepted(self):
        self.grant()

        def freeze(size):
            self.db.execute("UPDATE tankei.device_owners SET frozen=true WHERE owner_id=%s", (self.owner,))
            return self.accept(size)

        self.response.read.side_effect = freeze
        self.assertIsNone(self.login.begin("web", self.password))
        self.client.request.assert_called_once()
        self.assertEqual(self.budget()[0], 0)

    def test_redirect_rejection_and_ambiguous_response_do_not_release_a_code(self):
        self.grant(3)
        for status, body in (
            (307, self.accept),
            (200, lambda size: self.accept(size).replace(b'"OK"', b'"REJECTED"')),
            (200, lambda size: self.accept(size).replace(b'"OutId": "', b'"OutId": "other-')),
        ):
            with self.subTest(status=status):
                self.response.status = status
                self.response.read.side_effect = body
                self.assertIsNone(self.login.begin("web", self.password))
                self.db.execute("UPDATE tankei.device_sms_permits SET last_attempt=clock_timestamp() - "
                                "interval '61 seconds' WHERE owner_id=%s", (self.owner,))
        self.assertEqual(self.budget()[0], 0)
        self.assertEqual(self.client.request.call_count, 3)
        self.assertEqual(self.response.read.call_count, 2)
        self.response.read.assert_called_with(MAX_FRAME_BYTES + 1)
        self.assertEqual(self.client.close.call_count, 3)

    def test_invalid_or_oversized_success_is_not_accepted(self):
        self.grant(3)
        for make_response in (
            lambda raw: raw.replace(b'"Success": true', b'"Success": false, "Success": true'),
            lambda raw: raw.replace(b'"test-business"', b'""'),
            lambda raw: raw + b" " * MAX_FRAME_BYTES,
        ):
            self.response.read.side_effect = lambda size: make_response(self.accept(size))[:size]
            self.assertIsNone(self.login.begin("app", self.password))
            self.db.execute("UPDATE tankei.device_sms_permits SET last_attempt=clock_timestamp() - "
                            "interval '61 seconds' WHERE owner_id=%s", (self.owner,))
        self.assertEqual(self.budget()[0], 0)
        self.assertEqual(self.client.request.call_count, 3)

    def test_console_and_sms_provider_use_separate_loopback_tls_connections(self):
        self.grant()
        connect_local, sent = self.enterContext(loopback_pnvs(self.sts))
        self.https.side_effect = connect_local
        app = create_console(DeviceLab(DeviceEnrollment(self.config)), self.login)
        web_port, web_tls = self.enterContext(loopback(app))
        browser = HTTPSConnection(HOST, web_port, context=web_tls, timeout=8)
        self.addCleanup(browser.close)
        headers = {"Origin": f"https://{HOST}:{web_port}", "Content-Type": "application/json",
                   "X-Tankei-Console": "1"}

        def post(action, fields, status):
            browser.request("POST", "/console/" + action, json.dumps(fields), headers)
            reply = browser.getresponse()
            self.assertEqual(reply.status, status)
            self.assertEqual(reply.getheader("cache-control"), "no-store")
            body = json.loads(reply.read())
            if status < 300:
                self.assertEqual(set(body), {"state", "expires_at"})
                cookie = SimpleCookie()
                for name, value in reply.getheaders():
                    if name.lower() == "set-cookie":
                        cookie.load(value)
                active = [item for item in cookie.values() if item.value]
                self.assertEqual(len(active), 1)
                self.assertTrue(active[0]["secure"] and active[0]["httponly"])
                headers["Cookie"] = f"{active[0].key}={active[0].value}"
                return body["state"], active[0].key

        post("begin", {"password": self.password, "phone": self.sms.phone}, 400)
        self.https.assert_not_called()
        self.assertEqual(post("begin", {"password": self.password}, 202), ("challenge", "__Host-challenge"))
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]["SignName"], [self.sms.sign_name])
        code = json.loads(sent[0]["TemplateParam"][0])["code"]
        self.assertEqual(post("finish", {"sms": code, "totp": self.totp()}, 200), ("signed_in", "__Host-session"))
        self.https.assert_called_once()

    def test_send_is_not_login_and_the_code_is_bound_to_this_challenge(self):
        self.grant()
        pending = self.login.begin("web", self.password)
        self.assertIsNotNone(pending)
        self.assertIsNone(self.login.status(pending.key, "web"))
        self.https.assert_called_once()
        self.assertEqual(self.https.call_args.args, ("dypnsapi.aliyuncs.com",))
        self.assertLessEqual(self.https.call_args.kwargs["timeout"], 5)
        context = self.https.call_args.kwargs["context"]
        self.assertTrue(context.check_hostname)
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.client.request.assert_called_once()
        self.assertEqual(self.client.request.call_args.args, ("POST", "/"))
        self.client.close.assert_called_once()
        body, headers = (self.client.request.call_args.kwargs[k] for k in ("body", "headers"))
        self.assertEqual(headers["x-acs-action"], "SendSmsVerifyCode")
        self.assertEqual(headers["x-acs-version"], "2017-05-25")
        self.assertEqual(headers["x-acs-content-sha256"], hashlib.sha256(body).hexdigest())
        self.assertTrue(headers["x-acs-security-token"] == self.sts.token)
        self.assertTrue(headers["Authorization"].startswith("ACS3-HMAC-SHA256 Credential="))
        fields = self.payload()
        remaining, ref = self.budget()
        self.assertEqual(remaining, 0)
        params = json.loads(fields.pop("TemplateParam")[0])
        self.assertEqual(set(params), {"code", "min"})
        self.assertEqual(params["min"], "5")
        self.assertRegex(params["code"], r"^[0-9]{6}$")
        self.assertTrue(fields == {"CountryCode": ["86"], "PhoneNumber": [self.sms.phone],
                                   "SignName": [self.sms.sign_name], "TemplateCode": ["100001"],
                                   "CodeLength": ["6"], "ValidTime": ["300"], "Interval": ["60"],
                                   "ReturnVerifyCode": ["false"], "AutoRetry": ["0"], "OutId": [ref.hex]})
        self.assertIsNone(self.login.finish(pending.key, params["code"], "wrong"))
        token = self.rebuild().finish(pending.key, params["code"], self.totp())
        self.assertIsNotNone(token)
        self.assertIsNone(self.login.finish(pending.key, params["code"], self.totp()))
        self.assertIsNotNone(self.login.reenter(token.key, "web", self.password))
        self.client.request.assert_called_once()

    def test_parallel_web_and_app_share_the_send_limit_with_no_locks_across_io(self):
        self.grant(2)
        entered, release = Event(), Event()

        def pause(size):
            entered.set()
            if not release.wait(12):
                raise TimeoutError
            return self.accept(size)

        self.response.read.side_effect = pause
        with ThreadPoolExecutor(max_workers=1) as pool:
            web = pool.submit(self.login.begin, "web", self.password)
            try:
                self.assertTrue(entered.wait(8))
                self.assertEqual(self.budget()[0], 1)
                self.assertIsNone(self.rebuild().begin("app", self.password))
                self.client.request.assert_called_once()
            finally:
                release.set()
            self.assertIsNotNone(web.result())
        self.db.execute("UPDATE tankei.device_sms_permits SET last_attempt=clock_timestamp() - "
                        "interval '61 seconds' WHERE owner_id=%s", (self.owner,))
        self.response.read.side_effect = self.accept
        self.assertIsNotNone(self.rebuild().begin("app", self.password))
        self.assertEqual(self.budget()[0], 0)
        self.assertEqual(self.client.request.call_count, 2)

    def test_unknown_outcome_burns_one_attempt_and_never_opens_a_challenge(self):
        self.grant()
        self.response.read.side_effect = TimeoutError(self.sts.token)
        self.assertIsNone(self.login.begin("web", self.password))
        self.assertEqual(self.budget()[0], 0)
        self.assertFalse(self.db.execute(
            "SELECT delivered FROM tankei.device_challenges WHERE owner_id=%s", (self.owner,)
        ).fetchone()[0])
        self.assertIsNone(self.rebuild().begin("app", self.password))
        self.client.request.assert_called_once()
        self.client.close.assert_called_once()

    def test_permits_are_not_client_readable_or_refillable(self):
        self.grant()
        with connect(self.app) as app:
            for statement in ("SELECT * FROM tankei.device_sms_permits",
                              "UPDATE tankei.device_sms_permits SET remaining=2"):
                with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                    app.execute(statement)
        self.db.execute("GRANT UPDATE (remaining) ON tankei.device_sms_permits TO tankei_app")
        try:
            with self.assertRaises(DatabaseError):
                check_ready(self.config)
        finally:
            self.db.execute("REVOKE UPDATE (remaining) ON tankei.device_sms_permits FROM tankei_app")
