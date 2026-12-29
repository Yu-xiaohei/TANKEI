"""The device may re-read its own claim. Reads never claim, approve or bind."""

import hashlib
import json
import secrets
import unittest
from http.client import HTTPSConnection
from uuid import uuid4

from tankei_core.config import HOST, Config
from tankei_core.database import DatabaseError, check_ready
from tankei_core.device_enrollment import DeviceEnrollment
from tankei_core.device_lab import DeviceLab
from tankei_core.device_lab_app import create_device_lab_app
from test_core_device_enrollment import admin_session, digest
from test_core_device_wss import loopback
from test_core_http import sandbox


class ClaimStatusTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db, app, _ = cls.enterClassContext(sandbox())
        cls.config = Config.read(app, migration=False)
        cls.service = DeviceEnrollment(cls.config)
        cls.port, cls.context = cls.enterClassContext(loopback(create_device_lab_app(DeviceLab(cls.service))))

    def setUp(self):
        self.owner, self.session = admin_session(self.db)
        self.device = "device-claim"
        self.key = secrets.token_urlsafe(32)
        self.ref = uuid4()
        self.invite = self.service.invite(self.session, self.ref)
        self.fp = hashlib.sha256(digest(self.key)).hexdigest()

    def read(self):
        return self.service.claim_status(self.device, self.key)

    def claim(self):
        self.assertEqual(self.service.claim(self.invite.code, self.device, self.key), self.ref)

    def confirm(self):
        self.assertEqual(self.service.decide(self.session, self.ref, "confirm", self.device, self.fp),
                         "confirmed")

    def post(self, token, data, status):
        conn = HTTPSConnection(HOST, self.port, context=self.context, timeout=8)
        try:
            conn.request("POST", "/v1/pairing/claim-status", json.dumps(data),
                         {"Authorization": "Bearer " + token, "Content-Type": "application/json"})
            response = conn.getresponse()
            self.assertEqual(response.status, status)
            self.assertEqual(response.getheader("cache-control"), "no-store")
            raw = response.read()
            self.assertFalse(any(value.encode() in raw for value in (token, self.invite.code, self.fp)))
            return json.loads(raw)
        finally:
            conn.close()

    def test_missing_claim_reply_recovers_one_reference_without_replay(self):
        self.assertIsNone(self.read())
        self.claim()
        fields = {"device_id": self.device}
        expected = {"state": "pending", "pair_ref": str(self.ref)}
        self.assertEqual(self.post(self.key, fields, 200), expected)
        self.assertEqual(self.post(self.key, fields, 200), expected)
        self.assertEqual(DeviceEnrollment(self.config).claim_status(self.device, self.key),
                         ("pending", self.ref))
        self.assertIsNone(self.service.claim(self.invite.qr, self.device, self.key))
        self.assertIsNone(self.service.resolve(self.ref, self.device, self.key))
        self.confirm()
        self.assertEqual(self.post(self.key, fields, 200), expected | {"state": "confirmed"})
        self.assertIsNone(self.service.resolve(self.ref, self.device, self.key))
        binding = self.service.bind(self.ref, self.device, self.key)
        self.assertIsNotNone(binding)
        self.assertEqual(self.post(self.key, fields, 200), expected | {"state": "bound"})
        self.assertEqual(self.service.resolve(self.ref, self.device, self.key), binding)
        self.assertEqual(self.service.stop(self.session, self.ref), "stop_requested")
        self.assertIsNone(self.read())
        self.assertEqual(self.service.inspect_stop(self.ref, self.device, self.key), "stop_requested")

    def test_read_requires_original_target_and_proof_not_owner_or_pair_id(self):
        self.claim()
        fields = {"device_id": self.device}
        self.post(self.session, fields, 403)
        self.post(self.key, {"device_id": "device-other"}, 403)
        self.post(secrets.token_urlsafe(32), fields, 403)
        self.post(self.key, fields | {"pair_ref": str(self.ref)}, 400)
        self.assertIsNone(self.service.claim_status(self.device, self.fp))
        self.assertEqual(self.read(), ("pending", self.ref))
        self.assertEqual(self.service.decide(self.session, self.ref, "reject", self.device, self.fp),
                         "rejected")
        self.assertIsNone(self.read())

    def test_expired_invitation_does_not_reappear_on_status_read(self):
        self.claim()
        self.confirm()
        self.db.execute("UPDATE tankei.device_pairings SET expires_at=clock_timestamp() WHERE pair_ref=%s",
                        (self.ref,))
        self.assertIsNone(self.read())
        self.assertIsNone(self.service.bind(self.ref, self.device, self.key))

    def test_invalidated_approval_and_frozen_owner_never_appear_ready(self):
        self.claim()
        self.confirm()
        self.db.execute("UPDATE tankei.device_sessions SET revoked=true WHERE digest=%s", (digest(self.session),))
        self.assertIsNone(self.read())
        other = admin_session(self.db, self.owner)[1]
        self.assertEqual(self.service.freeze(other), "frozen")
        self.assertIsNone(self.read())

    def test_replacement_waits_for_revocation_without_consuming_approval(self):
        self.claim()
        self.confirm()
        self.assertIsNotNone(self.service.bind(self.ref, self.device, self.key))
        second, key = uuid4(), secrets.token_urlsafe(32)
        invite = self.service.invite(self.session, second)
        self.assertEqual(self.service.claim(invite.code, self.device, key), second)
        fp = hashlib.sha256(digest(key)).hexdigest()
        self.assertEqual(self.service.decide(self.session, second, "confirm", self.device, fp), "confirmed")
        self.assertEqual(self.service.claim_status(self.device, key), ("pending", second))
        self.assertEqual(self.service.revoke(self.session, self.ref), "revoked")
        self.assertIsNone(self.read())
        self.assertEqual(self.service.claim_status(self.device, key), ("confirmed", second))
        self.assertIsNotNone(self.service.bind(second, self.device, key))

    def test_missing_function_grant_fails_readiness_without_consuming_a_claim(self):
        self.claim()
        self.db.execute("REVOKE EXECUTE ON FUNCTION tankei.device_claim_status(text,bytea) FROM tankei_app")
        try:
            with self.assertRaises(DatabaseError):
                check_ready(self.config)
            with self.assertRaises(DatabaseError):
                self.read()
        finally:
            self.db.execute("GRANT EXECUTE ON FUNCTION tankei.device_claim_status(text,bytea) TO tankei_app")
        self.assertEqual(self.read(), ("pending", self.ref))
