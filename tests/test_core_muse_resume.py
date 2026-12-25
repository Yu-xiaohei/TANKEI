"""SELF-12: real loopback Core, disposable database, simulated trusted Muse host."""

import hashlib
import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Barrier, Lock
from uuid import uuid4

import tankei_core
from tankei_core import recovery
from tankei_core.config import Config
from tankei_core.muse import ConnectorError, MuseConnector, Origin
from test_core_http import pair, sandbox
from test_core_muse import Chat, execute_sample
from test_core_postgres import serving


class Host(Chat):
    def __init__(self, origin):
        super().__init__(origin)
        self.lock = Lock()
        self.posted = []
        self.attempts = 0

    def accept_once(self, delivery):
        with self.lock:
            self.attempts += 1
            new = delivery.receipt.event_id not in self.received
            saved = super().accept_once(delivery)
            if new:
                self.posted.append(saved.event_id)
            return saved


class ResumeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db, cls.env, _ = cls.enterClassContext(sandbox())
        cls.port, _ = cls.enterClassContext(serving(cls.env))
        cls.config = Config.read(cls.env, migration=False)

    def setUp(self):
        self.origin = Origin(uuid4().hex, "A")
        self.chat = Host(self.origin)
        self.other = Host(Origin(self.origin.source, "B"))
        self.key = pair(self.db, self.origin.source, self.origin.thread_ref)
        self.connector = self.reopen()

    def reopen(self):
        return MuseConnector(self.port, self.key, self.origin)

    def complete(self, title="sample-a"):
        task = self.connector.submit(self.chat, uuid4().hex, title)
        outcome = execute_sample(self.db, self.config, self.key, task, title)
        self.assertEqual((outcome.state, outcome.tool_calls, outcome.phone_requests), ("completed", 1, 0))
        return task

    def test_current_version_and_resume_entry_points(self):
        self.assertEqual(tankei_core.MODULE_VERSIONS.get("muse_resume"), "v0.1.0.0-alpha011.1.1226")
        self.assertEqual(tankei_core.VERSION, tankei_core.MODULE_VERSIONS["muse_resume"])
        self.assertTrue(callable(getattr(self.connector, "resume", None)))
        self.assertTrue(callable(getattr(self.connector, "notify_pending", None)))

    def test_disconnected_client_can_read_after_core_restart_without_replaying(self):
        with serving(self.env) as (port, _):
            old = MuseConnector(port, self.key, self.origin)
            task = old.submit(self.chat, "one", "sample-a")
        with self.assertRaisesRegex(ConnectorError, "^unavailable$"):
            old.resume(self.chat)
        result = execute_sample(self.db, self.config, self.key, task, "sample-a")
        self.assertEqual(result.tool_calls, 1)
        with serving(self.env) as (new_port, _):
            fresh = MuseConnector(new_port, self.key, Origin(self.origin.source, "A"))
            chat = Host(fresh.origin)
            batch = fresh.resume(chat)
            self.assertEqual(fresh.resume(chat), batch)
            item, = batch.items
            self.assertEqual((item.receipt.task_id, json.loads(item.result)["place"]), (task, "样例地点 A"))
            self.assertEqual(chat.posted, [])
            self.assertEqual(fresh.collect(chat, task), item.receipt)
            self.assertEqual(fresh.notify_pending(chat, is_current=lambda: True).sent, ())
            self.assertEqual(chat.posted, [item.receipt.event_id])
        self.assertEqual(self.db.execute(
            "SELECT kind FROM tankei.events WHERE task_id=%s ORDER BY seq", (task,)
        ).fetchall(), [("accepted",), ("started",), ("result",)])

    def test_previously_stored_result_only_confirms_even_on_a_replaced_host(self):
        task = self.complete()
        saved = self.connector.prepare(self.chat, task)
        self.chat.accept_once(saved)
        replacement = Host(self.origin)
        replacement.received = self.chat.received
        outcome = self.reopen().notify_pending(replacement, is_current=lambda: True)
        self.assertEqual((outcome.sent, outcome.reconciled), ((), (saved.receipt,)))
        self.assertEqual(replacement.attempts, 0)
        self.assertEqual(self.connector.resume(self.chat).items, ())

    def test_out_of_order_events_and_bounded_pages(self):
        tasks = [self.connector.submit(self.chat, str(i), "sample-a") for i in range(12)]
        headers = ["Bearer " + self.key]
        for task in reversed(tasks[1:]):
            self.assertTrue(recovery.begin(self.config, headers, task, 1))
            self.assertTrue(recovery.finish(self.config, headers, task, 1, "test result"))
        page = self.connector.resume(self.chat)
        self.assertEqual(len(page.items), 10)
        self.assertEqual(page.after, page.items[-1].receipt.event_id)
        last = self.reopen().resume(self.chat, after=page.after)
        self.assertIsNone(last.after)
        self.assertEqual([x.receipt.task_id for x in page.items + last.items], tasks[:0:-1])
        first = self.connector.notify_pending(self.chat, is_current=lambda: True)
        self.assertTrue(first.more)
        second = self.reopen().notify_pending(self.chat, is_current=lambda: True)
        self.assertFalse(second.more)
        self.assertEqual(first.sent + second.sent, tuple(x.receipt for x in page.items + last.items))
        self.assertEqual(len(self.chat.posted), 11)

    def test_failure_after_host_saved_does_not_redeliver(self):
        task = self.complete()
        self.db.execute("ALTER TABLE tankei.acknowledgements ADD CONSTRAINT interrupted_ack "
                        "CHECK (false) NOT VALID")
        try:
            with self.assertRaisesRegex(ConnectorError, "^unavailable$"):
                self.connector.notify_pending(self.chat, is_current=lambda: True)
        finally:
            self.db.execute("ALTER TABLE tankei.acknowledgements DROP CONSTRAINT interrupted_ack")
        report = self.reopen().notify_pending(self.chat, is_current=lambda: True)
        self.assertEqual(report.reconciled[0].task_id, task)
        self.assertEqual((report.sent, self.chat.attempts), ((), 1))

    def test_wrong_or_unavailable_receipt_is_not_permission_to_send(self):
        task = self.complete()
        item = self.connector.prepare(self.chat, task)

        def unavailable(_):
            raise TimeoutError("private")

        for lookup in (unavailable, lambda _: replace(item.receipt, origin=self.other.origin)):
            self.chat.saved_receipt = lookup
            with self.assertRaisesRegex(ConnectorError, "^unconfirmed$"):
                self.connector.notify_pending(self.chat, is_current=lambda: True)
        self.assertEqual(self.chat.attempts, 0)
        self.assertEqual(self.connector.resume(self.chat).items, (item,))

    def test_returning_an_expected_receipt_without_saving_is_not_delivery(self):
        task = self.complete()
        pending = self.connector.prepare(self.chat, task)
        self.chat.accept_once = lambda item: item.receipt
        with self.assertRaisesRegex(ConnectorError, "^unconfirmed$"):
            self.connector.notify_pending(self.chat, is_current=lambda: True)
        self.assertEqual(self.reopen().resume(self.chat).items, (pending,))

    def test_lost_response_after_save_is_reconciled_without_resending(self):
        task = self.complete()
        save = self.chat.accept_once

        def dropped(item):
            save(item)
            raise TimeoutError("unknown")

        self.chat.accept_once = dropped
        with self.assertRaisesRegex(ConnectorError, "^unconfirmed$"):
            self.connector.notify_pending(self.chat, is_current=lambda: True)
        self.assertEqual(self.reopen().notify_pending(self.chat, is_current=lambda: True)
                         .reconciled[0].task_id, task)
        self.assertEqual(self.chat.attempts, 1)

    def test_lost_wake_authority_leaves_result_pending_without_a_second_post(self):
        self.complete()
        with self.assertRaisesRegex(ConnectorError, "^denied$"):
            self.connector.notify_pending(self.chat, is_current=lambda: not self.chat.posted)
        pending, = self.connector.resume(self.chat).items
        self.assertEqual(self.chat.posted, [pending.receipt.event_id])
        report = self.reopen().notify_pending(self.chat, is_current=lambda: True)
        self.assertEqual(report.reconciled, (pending.receipt,))
        self.assertEqual(self.chat.attempts, 1)

    def test_foreign_cursor_and_malformed_cursor_do_not_change_either_inbox(self):
        self.complete()
        pending, = self.connector.resume(self.chat).items
        key = pair(self.db, self.origin.source, self.other.origin.thread_ref)
        other = MuseConnector(self.port, key, self.other.origin)
        with self.assertRaisesRegex(ConnectorError, "^denied$"):
            other.resume(self.other, after=pending.receipt.event_id)
        with self.assertRaisesRegex(ConnectorError, "^invalid$"):
            self.connector.resume(self.chat, after="")
        self.assertEqual(other.resume(self.other).items, ())
        self.assertEqual(self.connector.resume(self.chat).items, (pending,))

    def test_inactive_or_changed_chat_never_receives_other_results(self):
        self.complete()
        for invalid in (False, None, 1):
            with self.assertRaisesRegex(ConnectorError, "^denied$"):
                self.connector.notify_pending(self.chat, is_current=lambda: invalid)
        with self.assertRaisesRegex(ConnectorError, "^origin$"):
            self.connector.resume(self.other)
        with self.assertRaisesRegex(ConnectorError, "^origin$"):
            self.connector.notify_pending(self.other, is_current=lambda: True)

        def switched(_):
            self.chat.origin = self.other.origin

        self.chat.saved_receipt = switched
        with self.assertRaisesRegex(ConnectorError, "^origin$"):
            self.connector.notify_pending(self.chat, is_current=lambda: True)
        self.assertFalse(self.chat.posted or self.other.posted)

    def test_revoked_after_lookup_cannot_send_or_ack(self):
        self.complete()

        def revoke(_):
            self.db.execute("UPDATE tankei.connections SET revoked=true WHERE digest=%s",
                            (hashlib.sha256(self.key.encode()).digest(),))

        self.chat.saved_receipt = revoke
        with self.assertRaisesRegex(ConnectorError, "^denied$"):
            self.connector.notify_pending(self.chat, is_current=lambda: True)
        self.assertFalse(self.chat.posted)
        with self.assertRaisesRegex(ConnectorError, "^denied$"):
            self.reopen().resume(self.chat)

    def test_concurrent_manual_and_event_wakes_only_save_once(self):
        task = self.complete()
        ready = Barrier(3)

        def run(i):
            client = self.reopen()
            ready.wait(timeout=6)
            if not i:
                client.collect(self.chat, task)
            else:
                client.notify_pending(self.chat, is_current=lambda: True)

        with ThreadPoolExecutor(3) as pool:
            list(pool.map(run, range(3)))
        self.assertEqual(len(self.chat.posted), 1)
        self.assertEqual(self.connector.resume(self.chat).items, ())
