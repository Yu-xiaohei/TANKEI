"""SELF-11: synthetic Muse conversations against an isolated Core process."""

import hashlib
import json
import secrets
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from threading import Barrier
from uuid import UUID, uuid4

import tankei_core
from tankei_core import recovery
from tankei_core.config import Config
from tankei_core.execution import LocalMapTool, execute
from tankei_core.permissions import Scope, confirm
from test_core_http import call, pair, sandbox
from test_core_postgres import serving


def execute_sample(db, config, token, task_id, target):
    """One permission, one local read, no phone. Only for disposable Core fixtures."""
    owner = secrets.token_urlsafe(32)
    db.execute("""
        INSERT INTO tankei.permission_owners (digest, connection_digest, expires_at)
        VALUES (%s, %s, clock_timestamp() + interval '5 minutes')
    """, (hashlib.sha256(owner.encode()).digest(), hashlib.sha256(token.encode()).digest()))
    scope = Scope(UUID(task_id), 1, "read_test", target, 1, 0,
                  datetime.now(UTC) + timedelta(minutes=3))
    headers = ["Bearer " + token]
    if confirm(config, headers, owner, scope, scope.text()) != "approved":
        raise AssertionError("Sample permission not granted")
    return execute(config, headers, scope, tools=LocalMapTool(), clock=lambda: datetime.now(UTC))


class Chat:
    """Only the platform boundary is simulated; Core, HTTP and storage are real."""

    def __init__(self, origin):
        self.origin = origin
        self.received = {}

    def accept_once(self, delivery):
        if delivery.receipt.origin != self.origin:
            raise AssertionError("wrong recipient")
        saved = self.received.setdefault(delivery.receipt.event_id, delivery)
        if saved != delivery:
            raise AssertionError("event contents changed")
        return saved.receipt

    def saved_receipt(self, event_id):
        saved = self.received.get(event_id)
        return saved.receipt if saved else None


class MuseMappingTest(unittest.TestCase):
    def test_connector_is_part_of_the_core_build(self):
        self.assertEqual(tankei_core.MODULE_VERSIONS.get("muse"), "v0.1.0.0-alpha009.3.1224")
        self.assertEqual(tankei_core.VERSION, tankei_core.MODULE_VERSIONS["muse_resume"])

    def test_identity_and_request_keys_are_scoped_and_stable(self):
        from tankei_core.muse import Origin

        left, right = Origin("source", "a:b"), Origin("source:a", "b")
        self.assertNotEqual(left.thread_ref, right.thread_ref)
        self.assertNotEqual(left.thread_ref, Origin("other", "a:b").thread_ref)
        self.assertEqual(left.request_id("one"), Origin("source", "a:b").request_id("one"))
        self.assertNotEqual(left.request_id("one"), right.request_id("one"))
        self.assertNotEqual(left.request_id("one"), left.request_id("two"))
        for invalid in ("", " ", None, 1, "\0", "\ud800", "x" * 513):
            with self.subTest(invalid=invalid):
                with self.assertRaises(ValueError):
                    Origin("source", invalid)
                with self.assertRaises(ValueError):
                    left.request_id(invalid)


class MuseRoundTripTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db, app, _ = cls.enterClassContext(sandbox())
        cls.port, _ = cls.enterClassContext(serving(app))
        cls.config = Config.read(app, migration=False)

    def setUp(self):
        from tankei_core.muse import MuseConnector, Origin

        self.source = uuid4().hex
        self.a = Chat(Origin(self.source, "chat-a"))
        self.b = Chat(Origin(self.source, "chat-b"))
        self.ta = pair(self.db, self.source, self.a.origin.thread_ref)
        self.tb = pair(self.db, self.source, self.b.origin.thread_ref)
        self.left = MuseConnector(self.port, self.ta, self.a.origin)
        self.right = MuseConnector(self.port, self.tb, self.b.origin)

    def run_sample(self, token, task_id, target):
        outcome = execute_sample(self.db, self.config, token, task_id, target)
        self.assertEqual((outcome.state, outcome.tool_calls), ("completed", 1))

    def pending(self, token):
        status, inbox = call(self.port, token, method="GET", path="/v1/inbox")
        self.assertEqual(status, 200)
        return inbox["items"]

    def test_prepare_is_repeatable_and_cannot_confirm_a_read(self):
        from tankei_core.muse import ConnectorError

        task = self.left.submit(self.a, "one", "sample-a")
        self.assertIsNone(self.left.prepare(self.a, task))
        self.run_sample(self.ta, task, "sample-a")
        delivery = self.left.prepare(self.a, task)
        self.assertEqual(json.loads(delivery.result)["place"], "样例地点 A")
        self.assertEqual(self.left.prepare(self.a, task), delivery)
        with self.assertRaisesRegex(ConnectorError, "^unconfirmed$"):
            self.left.confirm_saved(self.a, task)
        self.assertFalse(self.a.received)
        self.assertEqual([i["event_id"] for i in self.pending(self.ta)], [delivery.receipt.event_id])

    def test_saved_receipt_survives_reconnect_and_only_confirms_its_event_once(self):
        from tankei_core.muse import MuseConnector

        tasks = [self.left.submit(self.a, str(i), "sample-a") for i in range(2)]
        for task in tasks:
            self.run_sample(self.ta, task, "sample-a")
        first, second = (self.left.prepare(self.a, task) for task in tasks)
        self.a.accept_once(second)
        reopened = MuseConnector(self.port, self.ta, self.a.origin)
        barrier = Barrier(2)

        def confirm(_):
            barrier.wait(timeout=10)
            return reopened.confirm_saved(self.a, tasks[1])

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(pool.map(confirm, range(2)), [second.receipt, None])
        self.assertIsNone(self.left.prepare(self.a, tasks[1]))
        self.assertEqual(self.left.prepare(self.a, tasks[0]), first)
        self.assertEqual(list(self.a.received), [second.receipt.event_id])

    def test_split_delivery_requires_the_original_pair_and_exact_saved_receipt(self):
        from tankei_core.muse import ConnectorError

        task = self.left.submit(self.a, "one", "sample-a")
        self.run_sample(self.ta, task, "sample-a")
        for method in ("prepare", "confirm_saved"):
            with self.assertRaisesRegex(ConnectorError, "^origin$"):
                getattr(self.left, method)(self.b, task)
            with self.assertRaisesRegex(ConnectorError, "^denied$"):
                getattr(self.right, method)(self.b, task)
        item = self.left.prepare(self.a, task)
        for change in ({"origin": self.b.origin}, {"task_id": str(uuid4())},
                       {"event_id": str(uuid4())}, {"revision": 2}, {"revision": True}):
            with self.subTest(change=change):
                self.a.saved_receipt = lambda event_id: replace(item.receipt, **change)
                with self.assertRaisesRegex(ConnectorError, "^unconfirmed$"):
                    self.left.confirm_saved(self.a, task)
        self.assertEqual(len(self.pending(self.ta)), 1)
        self.assertFalse(self.a.received or self.b.received)

    def test_receipt_lookup_failure_or_origin_switch_keeps_event_pending(self):
        from tankei_core.muse import ConnectorError

        task = self.left.submit(self.a, "one", "sample-b")
        self.run_sample(self.ta, task, "sample-b")
        item = self.left.prepare(self.a, task)

        def timeout(event_id):
            raise TimeoutError("private details")

        def switch(event_id):
            self.a.origin = self.b.origin
            return item.receipt

        for lookup, error in ((timeout, "^unconfirmed$"), (switch, "^origin$")):
            self.a.saved_receipt = lookup
            with self.assertRaisesRegex(ConnectorError, error):
                self.left.confirm_saved(self.a, task)
        self.assertEqual(len(self.pending(self.ta)), 1)

    def test_revocation_after_prepare_stops_confirmation(self):
        from tankei_core.muse import ConnectorError

        task = self.left.submit(self.a, "one", "sample-b")
        self.run_sample(self.ta, task, "sample-b")
        receipt = self.a.accept_once(self.left.prepare(self.a, task))
        self.db.execute("UPDATE tankei.connections SET revoked=true WHERE digest=%s",
                        (hashlib.sha256(self.ta.encode()).digest(),))
        with self.assertRaisesRegex(ConnectorError, "^denied$"):
            self.left.confirm_saved(self.a, task)
        self.assertIsNone(self.db.execute(
            "SELECT 1 FROM tankei.acknowledgements WHERE event_id=%s", (receipt.event_id,)).fetchone())

    def test_interleaved_submit_replay_and_reverse_delivery(self):
        from tankei_core.muse import ConnectorError

        first = self.left.submit(self.a, "1", "sample-a")
        second = self.right.submit(self.b, "1", "sample-b")
        self.assertNotEqual(first, second)
        self.assertEqual(self.left.submit(self.a, "1", "sample-a"), first)
        with self.assertRaisesRegex(ConnectorError, "conflict"):
            self.left.submit(self.a, "1", "sample-b")
        self.assertIsNone(self.left.collect(self.a, first))
        self.run_sample(self.ta, first, "sample-a")
        self.run_sample(self.tb, second, "sample-b")

        for connector, chat, task_id, label in (
            (self.right, self.b, second, "样例地点 B"),
            (self.left, self.a, first, "样例地点 A"),
        ):
            receipt = connector.collect(chat, task_id)
            self.assertEqual((receipt.origin, receipt.task_id), (chat.origin, task_id))
            delivery, = chat.received.values()
            self.assertEqual(json.loads(delivery.result)["place"], label)
            self.assertIsNone(connector.collect(chat, task_id))
            self.assertEqual(len(chat.received), 1)
        self.assertEqual(self.pending(self.ta) + self.pending(self.tb), [])

    def test_wrong_chat_wrong_pair_and_wrong_task_do_not_forward(self):
        from tankei_core.muse import ConnectorError, MuseConnector, Origin

        task = self.left.submit(self.a, "m", "sample-a")
        self.run_sample(self.ta, task, "sample-a")
        alien = Chat(Origin("unrelated", "chat-a"))
        for wrong in (self.b, alien):
            with self.assertRaisesRegex(ConnectorError, "origin"):
                self.left.collect(wrong, task)
            with self.assertRaisesRegex(ConnectorError, "origin"):
                self.left.submit(wrong, "m", "sample-a")
        mixed = MuseConnector(self.port, self.tb, self.a.origin)
        with self.assertRaisesRegex(ConnectorError, "denied"):
            mixed.submit(self.a, "m", "sample-a")
        with self.assertRaisesRegex(ConnectorError, "denied"):
            mixed.collect(self.a, task)
        with self.assertRaisesRegex(ConnectorError, "denied"):
            self.right.collect(self.b, task)
        self.assertEqual([self.a.received, self.b.received, alien.received], [{}, {}, {}])
        self.assertEqual(len(self.pending(self.ta)), 1)

    def test_missing_or_inconsistent_platform_receipt_keeps_result_pending(self):
        from tankei_core.muse import ConnectorError

        task = self.left.submit(self.a, "m", "sample-a")
        self.run_sample(self.ta, task, "sample-a")
        for change in (None, {"origin": self.b.origin}, {"task_id": str(uuid4())},
                       {"event_id": str(uuid4())}, {"revision": 2}):
            with self.subTest(change=change):
                self.a.accept_once = lambda item: replace(item.receipt, **change) if change else None
                with self.assertRaisesRegex(ConnectorError, "unconfirmed"):
                    self.left.collect(self.a, task)
                self.assertEqual(len(self.pending(self.ta)), 1)
        self.assertFalse(self.b.received)

    def test_revoked_and_frozen_connections_cannot_deliver(self):
        from tankei_core.muse import ConnectorError

        for connector, chat, token, flag in (
            (self.left, self.a, self.ta, "revoked"),
            (self.right, self.b, self.tb, "frozen"),
        ):
            task = connector.submit(chat, "m", "sample-a")
            self.run_sample(token, task, "sample-a")
            self.db.execute("UPDATE tankei.connections SET revoked=%s, frozen=%s WHERE digest=%s",
                            (flag == "revoked", flag == "frozen", hashlib.sha256(token.encode()).digest()))
            with self.assertRaisesRegex(ConnectorError, "denied"):
                connector.collect(chat, task)
            self.assertFalse(chat.received)

    def test_simultaneous_collection_and_duplicate_acknowledgement(self):
        task = self.left.submit(self.a, "m", "sample-a")
        self.run_sample(self.ta, task, "sample-a")
        barrier = Barrier(2)

        def collect(_):
            barrier.wait(timeout=10)
            return self.left.collect(self.a, task)

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(collect, range(2)))
        item, = self.a.received.values()
        self.assertCountEqual(results, [item.receipt, None])
        path = f"/v1/inbox/{item.receipt.event_id}/ack"
        self.assertEqual(call(self.port, self.ta, path=path), (200, {"received": True}))
        self.assertEqual(call(self.port, self.tb, path=path)[0], 403)
        self.assertEqual(self.pending(self.ta), [])
        self.assertFalse(self.b.received)

    def test_second_page_does_not_acknowledge_the_first_ten(self):
        headers = ["Bearer " + self.ta]
        tasks = []
        for i in range(11):
            task = self.left.submit(self.a, str(i), "read sample")
            self.assertTrue(recovery.begin(self.config, headers, task, 1))
            self.assertTrue(recovery.finish(self.config, headers, task, 1, f"value {i}"))
            tasks.append(task)
        receipt = self.left.collect(self.a, tasks[-1])
        self.assertEqual(self.a.received[receipt.event_id].result, "value 10")
        self.assertEqual([item["task_id"] for item in self.pending(self.ta)], tasks[:-1])

    def test_ack_failure_and_reconnect_use_the_same_delivery_key(self):
        from tankei_core.muse import ConnectorError, MuseConnector

        task = self.left.submit(self.a, "m", "sample-a")
        self.run_sample(self.ta, task, "sample-a")
        self.db.execute("ALTER TABLE tankei.acknowledgements ADD CONSTRAINT reject_ack "
                        "CHECK (false) NOT VALID")
        try:
            with self.assertRaisesRegex(ConnectorError, "unavailable"):
                self.left.collect(self.a, task)
        finally:
            self.db.execute("ALTER TABLE tankei.acknowledgements DROP CONSTRAINT reject_ack")
        pending, = self.pending(self.ta)
        self.assertEqual(list(self.a.received), [pending["event_id"]])
        reopened = MuseConnector(self.port, self.ta, self.a.origin)
        self.assertEqual(reopened.collect(self.a, task), self.a.received[pending["event_id"]].receipt)
        self.assertEqual(len(self.a.received), 1)
        self.assertFalse(self.pending(self.ta))

    def test_switch_during_acceptance_cannot_confirm_or_redirect(self):
        from tankei_core.muse import ConnectorError

        task = self.left.submit(self.a, "m", "sample-a")
        self.run_sample(self.ta, task, "sample-a")

        def switch(item):
            self.a.origin = self.b.origin
            return item.receipt

        self.a.accept_once = switch
        with self.assertRaisesRegex(ConnectorError, "origin"):
            self.left.collect(self.a, task)
        self.assertEqual(len(self.pending(self.ta)), 1)
        self.assertFalse(self.b.received)

    def test_timeout_does_not_ack_or_leak_platform_details(self):
        from tankei_core.muse import ConnectorError

        task = self.left.submit(self.a, "m", "sample-a")
        self.run_sample(self.ta, task, "sample-a")

        def timeout(item):
            raise TimeoutError("private details")

        self.a.accept_once = timeout
        with self.assertRaisesRegex(ConnectorError, "^unconfirmed$"):
            self.left.collect(self.a, task)
        self.assertNotIn(self.ta, repr(self.left))
        self.assertEqual(len(self.pending(self.ta)), 1)
        self.assertFalse(self.b.received)

    def test_invalid_request_is_rejected_without_storing_or_leaking_the_input(self):
        from tankei_core.muse import ConnectorError

        for message, goal in (("m", " "), ("", "sample-a"), ("m", "\ud800"),
                              ("m", "\0"), ("m", "x" * 65536)):
            with self.subTest(length=len(goal)), self.assertRaisesRegex(ConnectorError, "^invalid$"):
                self.left.submit(self.a, message, goal)
        self.assertEqual(self.db.execute("SELECT count(*) FROM tankei.tasks WHERE source=%s",
                                         (self.source,)).fetchone(), (0,))
