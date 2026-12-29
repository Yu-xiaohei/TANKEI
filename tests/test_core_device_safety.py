"""A-11 persistent stop latch rehearsal."""

import tempfile
import unittest
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

from tankei_core.device_safety import PersistentStopLatch


class DeviceSafetyTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="tankei-device-safety-")
        self.path = Path(self.temp.name) / "safety.sqlite3"
        self.now = datetime(2026, 12, 26, 9, tzinfo=UTC)
        self.binding = UUID(int=51)

    def tearDown(self):
        self.temp.cleanup()

    def test_armed_latch_allows_reports_and_survives_reopen(self):
        with PersistentStopLatch(self.path) as latch:
            self.assertEqual(latch.arm(self.binding), "armed")
            self.assertTrue(latch.can_report(self.binding))
        with PersistentStopLatch(self.path) as latch:
            status = latch.status(self.binding)
            self.assertEqual(status.state, "armed")
            self.assertTrue(status.report_allowed)

    def test_stop_request_is_unconfirmed_and_blocks_reports(self):
        with PersistentStopLatch(self.path) as latch:
            latch.arm(self.binding)
            self.assertEqual(latch.request_stop(self.binding, now=self.now), "stop_requested")
            status = latch.status(self.binding)
            self.assertEqual(status.state, "stop_requested")
            self.assertIsNone(status.acknowledged_at)
            self.assertFalse(latch.can_report(self.binding))

    def test_acknowledgement_is_terminal_and_reconnect_cannot_rearm(self):
        with PersistentStopLatch(self.path) as latch:
            latch.arm(self.binding)
            latch.request_stop(self.binding, now=self.now)
            self.assertEqual(
                latch.acknowledge_stop(self.binding, now=self.now + timedelta(seconds=1)),
                "stopped",
            )
            self.assertEqual(latch.request_stop(self.binding, now=self.now), "stopped")
            self.assertEqual(latch.arm(self.binding), "denied")
            self.assertFalse(latch.can_report(self.binding))

    def test_duplicate_stop_and_ack_are_idempotently_blocked(self):
        with PersistentStopLatch(self.path) as latch:
            latch.arm(self.binding)
            self.assertEqual(latch.request_stop(self.binding, now=self.now), "stop_requested")
            self.assertEqual(latch.request_stop(self.binding, now=self.now), "stop_requested")
            self.assertEqual(
                latch.acknowledge_stop(self.binding, now=self.now + timedelta(seconds=1)),
                "stopped",
            )
            self.assertEqual(
                latch.acknowledge_stop(self.binding, now=self.now + timedelta(seconds=2)),
                "denied",
            )

    def test_invalid_time_or_unknown_binding_does_not_change_state(self):
        with PersistentStopLatch(self.path) as latch:
            self.assertEqual(latch.arm(UUID(int=0)), "denied")
            self.assertEqual(latch.request_stop(self.binding, now=self.now.replace(tzinfo=None)), "denied")
            self.assertIsNone(latch.status(self.binding))

    def test_freeze_blocks_all_rearming(self):
        with PersistentStopLatch(self.path) as latch:
            latch.arm(self.binding)
            self.assertEqual(latch.freeze(now=self.now), "frozen")
            self.assertEqual(latch.status(self.binding).state, "frozen")
            self.assertIsNone(latch.status(self.binding).acknowledged_at)
            self.assertFalse(latch.can_report(self.binding))
            self.assertEqual(latch.arm(self.binding), "denied")
        with PersistentStopLatch(self.path) as reopened:
            self.assertEqual(reopened.arm(UUID(int=52)), "denied")

    def test_acknowledgement_cannot_precede_request(self):
        with PersistentStopLatch(self.path) as latch:
            latch.arm(self.binding)
            latch.request_stop(self.binding, now=self.now)
            before = self.now - timedelta(microseconds=1)
            self.assertEqual(latch.acknowledge_stop(self.binding, now=before), "denied")
            self.assertIsNone(latch.status(self.binding).acknowledged_at)


if __name__ == "__main__":
    unittest.main()
