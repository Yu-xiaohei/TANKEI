"""Exercise a real isolated binding through the report transport, with no hardware."""

import hashlib
import hmac
import json
import secrets
import unittest
from datetime import UTC, datetime, timedelta
from uuid import uuid4

from tankei_core.config import Config
from tankei_core.device_enrollment import DeviceEnrollment
from tankei_core.device_identity import DeviceIdentityRegistry
from tankei_core.device_lab import DeviceLab
from test_core_device_enrollment import admin_session, digest
from test_core_http import sandbox


def handshake(binding, device, secret, generation):
    nonce = secrets.token_urlsafe(20)
    payload = DeviceIdentityRegistry.canonical(device, generation, nonce)
    return json.dumps({
        "binding_ref": str(binding), "device_id": device, "generation": generation, "nonce": nonce,
        "signature": hmac.new(digest(secret), payload, hashlib.sha256).hexdigest(),
    }).encode()


def enroll(db, service, device):
    owner, session = admin_session(db)
    pair_ref, key = uuid4(), secrets.token_urlsafe(32)
    invite = service.invite(session, pair_ref)
    if service.claim(invite.qr, device, key) != pair_ref:
        raise AssertionError("claim failed")
    fingerprint = hashlib.sha256(digest(key)).hexdigest()
    if service.decide(session, pair_ref, "confirm", device, fingerprint) != "confirmed":
        raise AssertionError("approval failed")
    binding = service.bind(pair_ref, device, key)
    if binding is None:
        raise AssertionError("binding failed")
    return owner, session, pair_ref, key, binding


class DeviceLabTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db, app, _ = cls.enterClassContext(sandbox())
        cls.service = DeviceEnrollment(Config.read(app, migration=False))

    def setUp(self):
        self.now = datetime.now(UTC)
        self.device = "device-sample"
        self.owner, self.session, self.ref, self.key, self.binding = enroll(self.db, self.service, self.device)
        self.lab = self.restore()
        self.channel = self.lab.transport()
        self.heartbeat = json.dumps({"kind": "heartbeat", "device_id": self.device,
                                     "generation": 1, "seq": 1}).encode()

    def restore(self):
        lab = DeviceLab(self.service, now=lambda: self.now)
        self.assertIsNone(lab.restore(self.ref, self.device, secrets.token_urlsafe(32)))
        self.assertEqual(lab.restore(self.ref, self.device, self.key), self.binding)
        return lab

    def open(self, channel, generation=1):
        return channel.connect(handshake(self.binding, self.device, self.key, generation)).state

    def test_identical_device_labels_cannot_share_a_binding_or_owner_view(self):
        _, other, ref, key, binding = enroll(self.db, self.service, self.device)
        self.assertEqual(self.lab.restore(ref, self.device, key), binding)
        for target, wrong in ((binding, self.key), (self.binding, key)):
            frame = handshake(target, self.device, wrong, 1)
            self.assertEqual(self.channel.connect(frame).state, "denied")
        self.assertEqual(self.open(self.channel), "connected")
        self.assertIsNone(self.lab.snapshot(other, self.ref))
        self.assertIsNone(self.lab.snapshot(self.session, ref))
        self.assertEqual(self.lab.snapshot(self.session, self.ref)["link"], "connecting")
        self.assertEqual(self.channel.receive(self.heartbeat).state, "accepted")
        web = admin_session(self.db, self.owner, client="web")[1]
        self.assertEqual(self.lab.snapshot(web, self.ref)["link"], "online")
        self.db.execute("UPDATE tankei.device_sessions SET revoked=true WHERE digest=%s", (digest(web),))
        self.assertIsNone(self.lab.snapshot(web, self.ref))
        self.assertEqual(self.lab.snapshot(self.session, self.ref)["seq"], 1)

    def test_only_allowed_readings_leave_the_lab(self):
        self.assertEqual(self.open(self.channel), "connected")
        def send(name, value):
            metric = {name: {"value": value, "sampled_at": self.now.isoformat()}}
            frame = json.loads(self.heartbeat) | {"kind": "report", "metrics": metric}
            return self.channel.receive(json.dumps(frame).encode()).state
        for name, value in (("task", 1), ("battery", -1), ("battery", True),
                            ("battery", 101), ("battery", "0"), ("charging", 1)):
            self.assertEqual(send(name, value), "invalid")
        self.assertEqual(send("battery", 0), "accepted")
        view = self.lab.snapshot(self.session, self.ref)
        self.assertEqual(set(view), {"device_id", "generation", "seq", "link", "received_at", "metrics"})
        self.assertEqual(view["metrics"]["battery"]["value"], 0)
        self.assertEqual(view["metrics"]["battery"]["sampled_at"], view["received_at"])
        self.assertNotIn(str(self.binding), json.dumps(view))
        self.channel.close()
        self.assertEqual(self.lab.snapshot(self.session, self.ref)["link"], "disconnected")

    def test_restart_requires_new_counter_and_invalidates_old_process(self):
        self.assertEqual(self.open(self.channel), "connected")
        other = self.restore()
        channel = other.transport()
        self.assertEqual(self.open(channel), "denied")
        self.assertEqual(self.open(channel, 2), "connected")
        self.assertEqual(self.channel.receive(self.heartbeat).state, "denied")
        self.assertIsNone(self.lab.snapshot(self.session, self.ref))
        self.assertEqual(other.snapshot(self.session, self.ref)["generation"], 2)
        self.assertEqual(self.service.revoke(self.session, self.ref), "revoked")
        self.assertIsNone(other.snapshot(self.session, self.ref))
        self.assertIsNone(other.restore(self.ref, self.device, self.key))
        self.assertEqual(self.open(other.transport(), 3), "denied")

    def test_stop_and_freeze_include_connected_channels(self):
        self.assertEqual(self.open(self.channel), "connected")
        self.assertEqual(self.service.stop(self.session, self.ref), "stop_requested")
        self.assertEqual(self.channel.receive(self.heartbeat).state, "denied")
        self.assertIsNone(self.channel.snapshot())
        self.assertIsNone(self.lab.snapshot(self.session, self.ref))
        self.assertEqual(self.open(self.lab.transport(), 2), "denied")
        self.assertEqual(self.service.freeze(self.session), "frozen")
        self.assertEqual(self.service.acknowledge(self.binding, self.device, self.key), "denied")

    def test_unavailable_clock_or_expired_identity_closes_both_directions(self):
        self.assertEqual(self.open(self.channel), "connected")
        self.now += timedelta(days=1)
        self.assertEqual(self.channel.receive(self.heartbeat).state, "denied")
        self.assertIsNone(self.lab.snapshot(self.session, self.ref))
