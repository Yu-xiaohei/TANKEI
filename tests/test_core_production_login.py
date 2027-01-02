"""Production login API assembly; owner loading remains explicit and fail-closed."""

import asyncio
import json
import os
import unittest
from datetime import UTC, datetime, timedelta

from tankei_core.production import create_production_app
from tankei_core.server import create_app


class _Ticket:
    def __init__(self, key, client="web"):
        self.key = key
        self.client = client
        self.expires_at = datetime(2027, 1, 2, 12, tzinfo=UTC) + timedelta(minutes=15)


class _Login:
    def __init__(self):
        self.calls = []

    def begin(self, client, password):
        self.calls.append(("begin", client, password))
        return _Ticket("c" * 43)

    def finish(self, challenge, sms, totp, *, client):
        self.calls.append(("finish", challenge, sms, totp, client))
        return _Ticket("s" * 43)

    def status(self, token, client):
        self.calls.append(("status", token, client))
        return {"expires_at": "2027-01-02T12:15:00+00:00", "pair_ref": None}

    def logout(self, token):
        self.calls.append(("logout", token))
        return True

    def reenter(self, token, client, password):
        self.calls.append(("reenter", token, client, password))
        return _Ticket("r" * 43)


class ProductionLoginTest(unittest.TestCase):
    def test_login_route_is_only_mounted_when_explicitly_supplied(self):
        self.assertFalse(any(route.path.startswith("/v1/login") for route in create_app(None).routes))
        self.assertTrue(any(route.path == "/v1/login/{action}" for route in create_app(None, login=_Login()).routes))

    def test_login_api_uses_bearer_sessions_and_never_mounts_device_routes(self):
        app = create_app(None, login=_Login())
        sent = []
        incoming = iter([
            {"type": "http.request", "body": json.dumps({"password": "secret"}).encode(), "more_body": False},
        ])

        async def receive():
            return next(incoming)

        async def send(message):
            sent.append(message)

        asyncio.run(app(
            {"type": "http", "method": "POST", "path": "/v1/login/begin",
             "raw_path": b"/v1/login/begin", "query_string": b"",
             "headers": [(b"content-type", b"application/json")], "client": ("127.0.0.1", 1),
             "server": ("127.0.0.1", 8000), "scheme": "https"},
            receive, send,
        ))
        body = b"".join(m.get("body", b"") for m in sent)
        self.assertEqual(sent[0]["status"], 202)
        self.assertEqual(json.loads(body)["state"], "challenge")
        self.assertFalse(any(route.path == "/v1/devices/connect" for route in app.routes))

    def test_production_assembly_fails_closed_without_explicit_materials(self):
        old = {key: os.environ.pop(key, None) for key in (
            "TANKEI_OWNER_RECEIPT_FILE", "TANKEI_OWNER_STORE_DIR", "TANKEI_SYSTEM_UNIT")}
        try:
            with self.assertRaisesRegex(RuntimeError, "MATERIALS_MISSING"):
                create_production_app(None, deliver=lambda _: False)
        finally:
            for key, value in old.items():
                if value is not None:
                    os.environ[key] = value
