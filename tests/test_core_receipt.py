"""SELF-06 and INT-02: check the protocol against real HTTP and PostgreSQL."""

import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import UUID

from tankei_core.database import DatabaseError, migrate
from test_core_cluster import ROOT
from test_core_http import call, pair, sandbox
from test_core_postgres import serving

BODY = {"request_id": "first", "thread_ref": "thread-1", "goal": "读取测试结果"}


class ReceiptTest(unittest.TestCase):
    def test_strict_input_and_replay(self):
        from tankei_core.receipt import decode, BadRequest, receipt

        self.assertEqual(decode(json.dumps(BODY).encode()), BODY)
        for raw in (b"", b"null", b"[]", b"{}", b"\xff", b'{"a":1,"a":2}',
                    b'{"request_id":"r","thread_ref":"t","goal":"a","goal":"b"}',
                    b'{"request_id":"r","thread_ref":"t","goal":"\\ud800"}'):
            with self.subTest(raw=raw), self.assertRaises(BadRequest):
                decode(raw)
        for key in BODY:
            for value in (0, True, None, "  ", "\0", [], {}):
                with self.subTest(key=key, value=value), self.assertRaises(BadRequest):
                    decode(json.dumps({**BODY, key: value}).encode())
        self.assertEqual(receipt(BODY, None), (503, {"error": "unavailable"}))
        saved = ("id", BODY["thread_ref"], BODY["goal"])
        self.assertEqual(receipt(BODY, saved), (200, {"task_id": "id", "revision": 1}))
        for update in ({"goal": "other"}, {"thread_ref": "other"}):
            self.assertEqual(receipt(BODY | update, saved), (409, {"error": "conflict"}))


class ReceiptDatabaseTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db, cls.app, cls.migration = cls.enterClassContext(sandbox())
        cls.port, _ = cls.enterClassContext(serving(cls.app))

    def test_authentication_precedes_parsing(self):
        self.assertEqual(call(self.port, body=b"!"), (403, {"error": "denied"}))
        token = pair(self.db)
        for body in (b"{}", b"!" * 65537, BODY | {"request_id": "r"*513}):
            self.assertEqual(call(self.port, token, body), (400, {"error": "invalid"}))
        self.assertEqual(call(self.port, token, BODY | {"thread_ref": "hidden"})[0], 403)

    def test_contract(self):
        cases = json.loads((ROOT / "contracts/submit.json").read_text(encoding="utf-8"))["cases"]
        keys = {("demo-a", "thread-1"): pair(self.db), ("demo-a", "thread-2"): pair(self.db, thread="thread-2"),
                ("demo-b", "thread-3"): pair(self.db, "demo-b", "thread-3")}
        aliases = {}
        for case in cases:
            with self.subTest(name=case["name"]):
                body = case["body"]
                token = keys.get((case["caller"], body["thread_ref"]), keys.get((case["caller"], "thread-3")))
                if case.get("frozen"):
                    token = pair(self.db, frozen=True)
                status, result = call(self.port, token, body)
                self.assertEqual(status, case["expect"][0])
                if status < 300:
                    task_id = str(UUID(result["task_id"]))
                    name = aliases.setdefault(task_id, f"task-{len(aliases)+1}")
                    self.assertEqual(result, {"task_id": task_id, "revision": 1})
                    self.assertEqual([status, name, 1], case["expect"])
                else:
                    self.assertEqual(result, {"error": case["expect"][1]})

    def test_concurrent_submission(self):
        token = pair(self.db)
        barrier = Barrier(8)

        def submit(_):
            barrier.wait(timeout=10)
            return call(self.port, token, BODY)

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(submit, range(8)))
        self.assertEqual(sorted(status for status, _ in results), [200]*7 + [201])
        self.assertTrue(all(result == results[0][1] for _, result in results))
        self.assertEqual(self.db.execute("""
            SELECT t.task_id::text, e.seq, e.kind FROM tankei.tasks t
            LEFT JOIN tankei.events e USING (task_id) WHERE t.request_id = 'first'
        """).fetchall(), [(results[0][1]["task_id"], 1, "accepted")])
        for command in ("rebuild", "downgrade"):
            with self.assertRaises(DatabaseError):
                migrate(self.migration, command, 1)
        self.assertEqual(call(self.port, token, BODY), (200, results[0][1]))

    def test_event_failure_rolls_back_task(self):
        token = pair(self.db)
        payload = BODY | {"request_id": "interrupted"}
        self.db.execute("ALTER TABLE tankei.events ADD CONSTRAINT interrupt_write CHECK (false) NOT VALID")
        try:
            self.assertEqual(call(self.port, token, payload), (503, {"error": "unavailable"}))
            self.assertEqual(self.db.execute(
                "SELECT count(*) FROM tankei.tasks WHERE request_id='interrupted'").fetchone(), (0,))
        finally:
            self.db.execute("ALTER TABLE tankei.events DROP CONSTRAINT interrupt_write")
        self.assertEqual(call(self.port, token, payload)[0], 201)
