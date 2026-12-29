"""Read back stop receipts by the exact device claim, even when the bind reply was lost."""

import secrets
import unittest
from concurrent.futures import ThreadPoolExecutor

from tankei_core.config import Config
from tankei_core.device_enrollment import DeviceEnrollment
from test_core_device_lab import enroll
from test_core_http import sandbox


class StopSyncTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db, app, _ = cls.enterClassContext(sandbox())
        cls.service = DeviceEnrollment(Config.read(app, migration=False))

    def setUp(self):
        self.device = "device-stop"
        _, self.session, self.pair, self.key, self.binding = enroll(self.db, self.service, self.device)

    def read(self):
        return self.service.inspect_stop(self.pair, self.device, self.key)

    def confirm(self):
        return self.service.confirm_local_stop(self.pair, self.device, self.key)

    def test_acknowledge_by_original_pair_before_binding_reference_was_saved(self):
        self.assertEqual(self.read(), "bound")
        self.assertEqual(self.service.stop(self.session, self.pair), "stop_requested")
        self.assertIsNone(self.service.resolve(self.pair, self.device, self.key))
        self.assertEqual(self.read(), "stop_requested")
        self.assertEqual(self.confirm(), "stopped")
        self.assertEqual(self.read(), "stopped")
        self.assertEqual(self.service.lookup(self.session, self.pair).state, "stopped")
        self.assertIsNone(self.service.resolve(self.pair, self.device, self.key))

    def test_local_stop_persists_once_and_never_returns_a_new_grant(self):
        with ThreadPoolExecutor(max_workers=3) as pool:
            outcomes = list(pool.map(lambda _: self.confirm(), range(3)))
        self.assertCountEqual(outcomes, ["stopped", "denied", "denied"])
        def times():
            return self.db.execute(
                "SELECT stop_requested_at,stopped_at FROM tankei.device_pairings WHERE pair_ref=%s",
                (self.pair,)).fetchone()
        before = times()
        self.assertIsNotNone(before[0])
        self.assertEqual(before[0], before[1])
        self.assertEqual(self.read(), "stopped")
        self.assertEqual(self.confirm(), "denied")
        self.assertEqual(times(), before)
        self.assertIsNone(self.service.resolve(self.pair, self.device, self.key))
        self.assertEqual(self.service.revoke(self.session, self.pair), "revoked")
        self.assertEqual(self.read(), "denied")
        self.assertEqual(self.confirm(), "denied")

    def test_wrong_scope_never_reads_or_confirms_a_request(self):
        self.service.stop(self.session, self.pair)
        for pair, device, key in (
            (self.binding, self.device, self.key), (self.pair, self.device, self.session),
            (self.pair, "device-other", self.key), (self.pair, self.device, secrets.token_urlsafe(32)),
        ):
            self.assertEqual(self.service.inspect_stop(pair, device, key), "denied")
            self.assertEqual(self.service.confirm_local_stop(pair, device, key), "denied")
        self.assertEqual(self.read(), "stop_requested")
        self.assertEqual(self.service.freeze(self.session), "frozen")
        self.assertEqual(self.read(), "denied")
        self.assertEqual(self.confirm(), "denied")
