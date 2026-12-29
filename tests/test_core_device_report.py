"""A-11: isolated device heartbeat and read-only report tests."""

import unittest
from datetime import UTC, datetime, timedelta
from uuid import UUID

from tankei_core.device_report import DeviceReportStore


class DeviceReportTest(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 26, 5, tzinfo=UTC)
        self.binding = UUID(int=1)
        self.store = DeviceReportStore(
            is_bound=lambda binding: binding == self.binding,
            now=lambda: self.now,
            heartbeat_timeout=timedelta(seconds=30),
        )

    def connect(self, generation=1):
        self.assertEqual(self.store.connect(self.binding, "device-n8p", generation), "connected"
                         if generation == 1 else "reconnected")

    def test_connect_requires_bound_device_and_monotonic_generation(self):
        self.assertEqual(self.store.connect(UUID(int=2), "device-n8p", 1), "denied")
        self.assertEqual(self.store.connect(self.binding, "n8p", 1), "denied")
        self.connect(1)
        self.assertEqual(self.store.connect(self.binding, "device-other", 2), "denied")
        self.assertEqual(self.store.connect(self.binding, "device-n8p", 1), "duplicate")
        self.assertEqual(self.store.connect(self.binding, "device-n8p", 0), "denied")
        self.assertEqual(self.store.connect(self.binding, "device-n8p", 2), "reconnected")
        self.assertEqual(self.store.connect(self.binding, "device-n8p", 1), "stale")

    def test_heartbeat_and_report_accept_only_increasing_sequence(self):
        self.connect()
        self.assertEqual(self.store.heartbeat(self.binding, "device-n8p", 1, 1), "accepted")
        self.assertEqual(self.store.heartbeat(self.binding, "device-n8p", 1, 1), "duplicate")
        self.assertEqual(self.store.heartbeat(self.binding, "device-n8p", 1, 0), "denied")
        self.assertEqual(self.store.report(
            self.binding, "device-n8p", 1, 2,
            {"battery": {"value": 0, "sampled_at": self.now}},
        ), "accepted")
        self.assertEqual(self.store.heartbeat(self.binding, "device-n8p", 1, 1), "stale")
        snapshot = self.store.snapshot(self.binding)
        self.assertEqual((snapshot.seq, snapshot.link, snapshot.metrics["battery"].value), (2, "online", 0))

    def test_old_generation_and_wrong_device_cannot_advance_state(self):
        self.connect()
        self.assertEqual(self.store.heartbeat(self.binding, "device-n8p", 1, 1), "accepted")
        self.assertEqual(self.store.connect(self.binding, "device-n8p", 2), "reconnected")
        self.assertEqual(self.store.heartbeat(self.binding, "device-n8p", 1, 9), "stale")
        self.assertEqual(self.store.heartbeat(self.binding, "device-other", 2, 1), "denied")
        self.assertEqual(self.store.snapshot(self.binding).seq, 0)

    def test_missing_and_zero_are_distinct_and_heartbeat_does_not_refresh_sample(self):
        self.connect()
        self.assertEqual(self.store.report(
            self.binding, "device-n8p", 1, 1,
            {
                "battery": {"value": 0, "sampled_at": self.now},
                "temperature": {"value": None, "sampled_at": None},
            },
        ), "accepted")
        before = self.store.snapshot(self.binding)
        self.now += timedelta(seconds=20)
        self.assertEqual(self.store.heartbeat(self.binding, "device-n8p", 1, 2), "accepted")
        after = self.store.snapshot(self.binding)
        self.assertEqual(after.metrics["battery"].value, 0)
        self.assertIsNone(after.metrics["temperature"].value)
        self.assertEqual(after.metrics["battery"].sampled_at, before.metrics["battery"].sampled_at)

    def test_stale_heartbeat_and_revoke_do_not_restore_online(self):
        self.connect()
        self.assertEqual(self.store.heartbeat(self.binding, "device-n8p", 1, 1), "accepted")
        self.now += timedelta(seconds=31)
        self.assertEqual(self.store.snapshot(self.binding).link, "stale")
        self.assertEqual(self.store.heartbeat(self.binding, "device-n8p", 1, 2), "accepted")
        self.assertEqual(self.store.snapshot(self.binding).link, "online")
        self.assertEqual(self.store.revoke(self.binding), "revoked")
        self.assertIsNone(self.store.snapshot(self.binding))
        self.assertEqual(self.store.heartbeat(self.binding, "device-n8p", 1, 3), "denied")

    def test_invalid_future_sample_and_clock_failure_do_not_mutate(self):
        self.connect()
        future = self.now + timedelta(seconds=1)
        self.assertEqual(self.store.report(
            self.binding, "device-n8p", 1, 1,
            {"battery": {"value": 50, "sampled_at": future}},
        ), "invalid")
        self.assertEqual(self.store.snapshot(self.binding).seq, 0)
        self.store._now = lambda: (_ for _ in ()).throw(RuntimeError("clock"))
        self.assertEqual(self.store.heartbeat(self.binding, "device-n8p", 1, 1), "unavailable")
        self.assertEqual(self.store.snapshot(self.binding), None)

    def test_freeze_stops_new_reports(self):
        self.connect()
        self.assertEqual(self.store.freeze(), "frozen")
        self.assertEqual(self.store.heartbeat(self.binding, "device-n8p", 1, 1), "denied")
        self.assertIsNone(self.store.snapshot(self.binding))

    def test_late_sample_never_rolls_back_a_metric_or_advances_seq(self):
        self.connect()
        first = {"battery": {"value": 70, "sampled_at": self.now}}
        self.assertEqual(self.store.report(self.binding, "device-n8p", 1, 1, first), "accepted")
        self.now += timedelta(seconds=2)
        late = {"battery": {"value": 90, "sampled_at": self.now - timedelta(seconds=3)}}
        for gen in (1, 2):
            if gen == 2:
                self.connect(2)
            before = self.store.snapshot(self.binding)
            self.assertEqual(self.store.report(self.binding, "device-n8p", gen, 2, late), "invalid")
            self.assertEqual(self.store.snapshot(self.binding), before)

    def test_missing_reading_and_reconnect_preserve_the_last_known_sample_time(self):
        self.connect()
        def report(gen, seq, data):
            return self.store.report(self.binding, "device-n8p", gen, seq, data)
        sample = {"value": 34, "sampled_at": self.now}
        self.assertEqual(report(1, 1, {"battery": sample}), "accepted")
        self.assertEqual(report(1, 2, {}), "accepted")
        self.assertEqual(self.store.snapshot(self.binding).metrics, {})
        self.connect(2)
        sample["sampled_at"] -= timedelta(microseconds=1)
        self.assertEqual(report(2, 1, {"battery": sample}), "invalid")
        self.assertEqual(self.store.snapshot(self.binding).seq, 0)

    def test_disconnect_has_priority_and_old_close_does_not_affect_new_stream(self):
        self.connect()
        self.assertEqual(self.store.heartbeat(self.binding, "device-n8p", 1, 1), "accepted")
        self.assertTrue(hasattr(self.store, "disconnect"))
        self.store.disconnect(self.binding, "device-n8p", 1)
        self.assertEqual(self.store.snapshot(self.binding).link, "disconnected")
        self.assertEqual(self.store.heartbeat(self.binding, "device-n8p", 1, 2), "stale")
        self.connect(2)
        self.store.disconnect(self.binding, "device-n8p", 1)
        self.assertEqual(self.store.snapshot(self.binding).link, "connecting")
        self.assertEqual(self.store.heartbeat(self.binding, "device-n8p", 2, 1), "accepted")
        self.assertEqual(self.store.snapshot(self.binding).link, "online")

    def test_backward_clock_does_not_refresh_or_rewind_the_stream(self):
        self.connect()
        self.assertEqual(self.store.heartbeat(self.binding, "device-n8p", 1, 1), "accepted")
        self.now -= timedelta(microseconds=1)
        self.assertEqual(self.store.snapshot(self.binding).link, "stale")
        self.assertEqual(self.store.heartbeat(self.binding, "device-n8p", 1, 2), "unavailable")
        self.assertEqual(self.store.snapshot(self.binding).seq, 1)
        self.connect(2)
        self.assertEqual(self.store.heartbeat(self.binding, "device-n8p", 2, 1), "unavailable")

    def test_cross_client_counters_cannot_exceed_safe_integers(self):
        self.assertEqual(self.store.connect(self.binding, "device-n8p", 2**53), "denied")
        self.connect()
        self.assertEqual(self.store.heartbeat(self.binding, "device-n8p", 1, 2**53), "denied")
        self.assertEqual(self.store.heartbeat(self.binding, "device-n8p", 1, 2**53 - 1), "accepted")
