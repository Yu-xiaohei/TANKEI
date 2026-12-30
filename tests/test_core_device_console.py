"""HTTPS tests for the lab console. The synthetic owner and phone never share a session."""

import hashlib
import json
import secrets
import unittest
from datetime import UTC, datetime
from http.client import HTTPSConnection
from http.cookies import SimpleCookie
from uuid import UUID, uuid4

import pyotp
from argon2 import PasswordHasher
from websockets.sync.client import connect

from tankei_core.config import Config, HOST
from tankei_core.device_console import create_console
from tankei_core.device_enrollment import DeviceEnrollment
from tankei_core.device_lab import DeviceLab
from tankei_core.device_login import DeviceOwnerLogin
from tankei_core.server import create_app
from test_core_device_enrollment import digest
from test_core_device_lab import handshake
from test_core_device_wss import loopback
from test_core_http import sandbox


class ConsoleFixture:
    def __init__(self, db, settings, *, pnvs=None):
        self.db = db
        self.config = Config.read(settings, migration=False)
        self.service = DeviceEnrollment(self.config)
        self.lab = DeviceLab(self.service)
        self.owner = db.execute("INSERT INTO tankei.device_owners DEFAULT VALUES RETURNING owner_id").fetchone()[0]
        authority = secrets.token_urlsafe(32)
        db.execute("INSERT INTO tankei.device_issuers (owner_id,digest) VALUES (%s,%s)",
                   (self.owner, digest(authority)))
        self.password = secrets.token_urlsafe(25)
        self.authenticator = pyotp.TOTP(pyotp.random_base32())
        self.sms = None
        if pnvs is not None:
            db.execute("""
                INSERT INTO tankei.device_sms_permits(owner_id, route, remaining, expires_at)
                VALUES (%s, %s, 1, clock_timestamp() + interval '5 minutes')
            """, (self.owner, pnvs.route(authority.encode("ascii"))))
        self.login = DeviceOwnerLogin(self.config, authority=authority,
                                      password_hash=PasswordHasher().hash(self.password),
                                      seed=self.authenticator.secret, pnvs=pnvs,
                                      deliver=self._deliver if pnvs is None else None)

    def _deliver(self, value):
        self.sms = value
        return True

    def codes(self):
        stamp = self.db.execute("SELECT clock_timestamp()").fetchone()[0]
        return {"sms": self.sms, "totp": self.authenticator.at(stamp)}


class ConsoleTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db, cls.settings, _ = cls.enterClassContext(sandbox())

    def setUp(self):
        self.fixture = ConsoleFixture(self.db, self.settings)
        self.app = create_console(self.fixture.lab, self.fixture.login)
        self.port, self.context = self.enterContext(loopback(self.app))
        self.origin = f"https://{HOST}:{self.port}"
        self.cookies = {}

    def request(self, path, data=None, *, status=200, extra=None, native=None):
        headers = {"Content-Type": "application/json"}
        if native:
            headers["Authorization"] = "Bearer " + native
        elif data is not None:
            headers.update({"Origin": self.origin, "X-Tankei-Console": "1",
                            "Cookie": "; ".join(f"{k}={v}" for k, v in self.cookies.items())})
        client = HTTPSConnection(HOST, self.port, context=self.context, timeout=8)
        try:
            raw = json.dumps(data) if data is not None else None
            client.request("POST" if data is not None else "GET", path, raw, headers | (extra or {}))
            response = client.getresponse()
            self.assertEqual(response.status, status)
            self.assertEqual(response.getheader("cache-control"), "no-store")
            if native is None:
                self.assertEqual(response.getheader("referrer-policy"), "no-referrer")
                self.assertIn("frame-ancestors 'none'", response.getheader("content-security-policy"))
                for key, value in response.getheaders():
                    if key.lower() != "set-cookie":
                        continue
                    for name, item in SimpleCookie(value).items():
                        self.assertTrue(name.startswith("__Host-") and item["secure"] and item["httponly"])
                        self.assertEqual((item["samesite"].lower(), item["path"]), ("strict", "/"))
                        if item.value:
                            self.cookies[name] = item.value
                        else:
                            self.cookies.pop(name, None)
            raw = response.read()
            self.assertFalse(any(s.encode() in raw for s in [self.fixture.password, *self.cookies.values()]))
            return json.loads(raw) if data is not None else raw
        finally:
            client.close()

    def authenticate(self):
        response = self.request("/console/begin", {"password": self.fixture.password}, status=202)
        self.assertEqual(set(response), {"state", "expires_at"})
        self.assertEqual(set(self.cookies), {"__Host-challenge"})
        signed_in = self.request("/console/finish", self.fixture.codes())
        self.assertEqual(set(self.cookies), {"__Host-session"})
        self.assertEqual(set(signed_in), {"state", "expires_at"})
        self.assertEqual(signed_in["state"], "signed_in")

    def test_only_same_origin_owner_actions_and_reviewed_resources_are_served(self):
        self.assertFalse(any("/console" in r.path for r in create_app(self.fixture.config).routes))
        self.assertIn(b"TANKEI", self.request("/console/"))
        self.assertIn(b"submit", self.request("/console/console.js"))
        for path in ("foo", "login", "claim", "claim-status", "bind", "restore", "ack", "pending-stop",
                     "stop-status", "local-stop"):
            self.request("/console/" + path, {}, status=400)
        for header in ({"Origin": "https://example.invalid"}, {"Origin": "null"},
                       {"Host": "example.invalid"}, {"X-Tankei-Console": "0"},
                       {"Authorization": "Bearer " + secrets.token_urlsafe(32)}):
            self.request("/console/begin", {"password": self.fixture.password}, status=403, extra=header)
        self.assertIsNone(self.fixture.sms)
        self.request("/console/begin?client=app", {"password": self.fixture.password}, status=400)
        self.request("/console/invite", {"pair_ref": str(uuid4())}, status=403)
        self.request("/console/begin", {"password": self.fixture.password, "client": "app"}, status=400)

    def test_login_invite_claim_verify_bind_read_stop_and_logout(self):
        self.authenticate()
        fields = {"pair_ref": str(uuid4())}
        invite = self.request("/console/invite", fields, status=201)
        self.assertEqual(set(invite), {"state", "code", "image", "expires_at"})
        self.assertTrue(invite["image"].startswith("data:image/png;base64,"))
        self.assertEqual(self.request("/console/session", {})["pair_ref"], fields["pair_ref"])
        device, secret = "device-sample", secrets.token_urlsafe(32)
        identity = {"device_id": device, **fields}
        result = self.request("/v1/pairing/claim", {"code": invite["code"], "device_id": device}, native=secret)
        self.assertEqual(result, {"state": "pending", **fields})
        pending = self.request("/console/lookup", fields)
        fp = hashlib.sha256(digest(secret)).hexdigest()
        self.assertTrue(pending["fingerprint"] == fp)
        self.request("/console/confirm", identity | {"fingerprint": "0" * 64}, status=403)
        self.assertEqual(self.request("/console/confirm", identity | {"fingerprint": fp}), {"state": "confirmed"})
        self.assertEqual(self.request("/console/lookup", fields)["state"], "confirmed")
        bound = self.request("/v1/pairing/bind", identity, native=secret)
        binding = UUID(bound["binding_ref"])
        self.assertEqual(self.request("/console/lookup", fields), {"state": "bound"})
        with connect(f"wss://{HOST}:{self.port}/v1/devices/connect", ssl=self.context, proxy=None) as channel:
            channel.send(handshake(binding, device, secret, 1))
            self.assertEqual(json.loads(channel.recv(timeout=5))["state"], "connected")
            self.assertEqual(self.request("/console/snapshot", fields)["link"], "connecting")
            metric = {"battery": {"value": 0, "sampled_at": datetime.now(UTC).isoformat()}}
            channel.send(json.dumps({"device_id": device, "generation": 1, "seq": 1,
                                     "kind": "report", "metrics": metric}).encode())
            self.assertEqual(json.loads(channel.recv(timeout=5))["state"], "accepted")
            view = self.request("/console/snapshot", fields)
            self.assertEqual((view["link"], view["metrics"]), ("online", metric))
            self.assertEqual(self.request("/console/stop", fields), {"state": "stop_requested"})
            self.request("/console/snapshot", fields, status=403)
        self.request("/v1/pairing/ack", {"binding_ref": str(binding), "device_id": device}, native=secret)
        self.assertEqual(self.request("/console/lookup", fields), {"state": "stopped"})
        self.assertEqual(self.request("/console/revoke", fields), {"state": "revoked"})
        self.assertIsNone(self.request("/console/session", {})["pair_ref"])
        self.assertEqual(self.request("/console/logout", {}), {"state": "signed_out"})
        self.assertFalse(self.cookies)
        self.request("/console/lookup", fields, status=403)
