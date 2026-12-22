"""SELF-07, INT-03 and an independent A02 run against isolated Core processes."""

import unittest
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

from tankei_core.config import Config
from test_core_http import call, pair, sandbox
from test_core_postgres import serving

BODY = {"request_id": "job", "thread_ref": "thread-1", "goal": "读取测试结果"}


def get(port, token, path):
    return call(port, token, method="GET", path=path)


class RecoveryUnitTest(unittest.TestCase):
    def test_interruption_and_replay(self):
        from tankei_core.recovery import transition

        for state in ("accepted", "stopped", "completed", "unknown"):
            self.assertEqual(transition(state, "restart"), state)
        self.assertEqual(transition("running", "restart"), "unknown")
        for state in ("running", "completed", "unknown", "stopped"):
            self.assertIsNone(transition(state, "start"))
        self.assertIsNone(transition("unknown", "change"))
        self.assertIsNone(transition("running", "change"))
        self.assertEqual(transition("running", "stop"), "stopped")
        self.assertEqual(transition("accepted", "start"), "running")
        self.assertEqual(transition("running", "finish"), "completed")
        self.assertIsNone(transition("completed", "finish"))

    def test_ack_and_unconfirmed_delivery(self):
        from tankei_core.recovery import pending

        self.assertTrue(pending("result", False))
        self.assertFalse(pending("started", False))
        self.assertFalse(pending("accepted", False))
        for confirmed in (True, True):
            self.assertFalse(pending("result", confirmed))


class RecoveryDatabaseTest(unittest.TestCase):
    def test_change_conflict_stop_and_unknown(self):
        with sandbox() as (db, app, _):
            token = pair(db)
            wrong = pair(db, thread="thread-2")
            headers = ["Bearer " + token]
            config = Config.read(app, migration=False)
            with serving(app) as (port, _):
                task = call(port, token, BODY)[1]["task_id"]
                path = "/v1/tasks/" + task
                self.assertEqual(get(port, wrong, path), (403, {"error": "denied"}))
                self.assertEqual(get(port, token, "/v1/tasks/" + str(uuid4())), get(port, wrong, path))
                update = {"request_id": "edit", "revision": 1, "goal": "更新测试目标"}
                changes = path + "/changes"
                for bad in ({"revision": True}, {"revision": 1.0}, {"stop": True}, {"goal": " "},
                            {"source": "other"}, {"revision": 2**40}):
                    self.assertEqual(call(port, token, update | bad, path=changes)[0], 400)
                self.assertEqual(call(port, wrong, update, path=changes)[0], 403)
                self.assertEqual(call(port, token, update | {"request_id": "job"}, path=changes)[0], 409)
                expected = (200, {"task_id": task, "revision": 2, "state": "accepted"})
                for _ in range(2):
                    self.assertEqual(call(port, token, update, path=changes), expected)
                self.assertEqual(call(port, token, BODY | {"request_id": "edit"})[0], 409)
                self.assertEqual(call(port, token, update | {"request_id": "old"}, path=changes)[0], 409)
                self.assertEqual(call(port, token, update | {"goal": "重复号"}, path=changes)[0], 409)
                self.assertEqual(call(port, token, BODY), (200, {"task_id": task, "revision": 1}))
                self.assertEqual(get(port, token, path)[1]["goal"], update["goal"])
                from tankei_core.recovery import begin, finish
                self.assertFalse(begin(config, headers, task, 1))
                self.assertTrue(begin(config, headers, task, 2))
                self.assertFalse(begin(config, headers, task, 2))
            with serving(app) as (port, _):
                self.assertEqual(get(port, token, path)[1]["state"], "unknown")
                self.assertFalse(begin(config, headers, task, 2))
                self.assertFalse(finish(config, headers, task, 2, "晚到结果"))
                stop = {"request_id": "stop", "revision": 2, "stop": True}
                self.assertEqual(call(port, token, stop, path=changes),
                                 (200, {"task_id": task, "revision": 3, "state": "stopped"}))
                self.assertFalse(begin(config, headers, task, 3))
                self.assertEqual(get(port, token, path)[1]["waiting_for"], "reconciliation")
                self.assertEqual(db.execute(
                    "SELECT kind FROM tankei.events ORDER BY seq").fetchall(),
                    [("accepted",), ("changed",), ("started",), ("unknown",), ("stopped",)])

    def test_receipt_holes_and_rollback(self):
        from tankei_core.recovery import begin, finish
        from tankei_core.database import DatabaseError

        with sandbox() as (db, app, _), serving(app) as (port, _):
            token = pair(db)
            config = Config.read(app, migration=False)
            headers = ["Bearer " + token]
            for index in ("one", "two", "three"):
                task = call(port, token, BODY | {"request_id": index})[1]["task_id"]
                self.assertTrue(begin(config, headers, task, 1))
                if index == "one":
                    db.execute("ALTER TABLE tankei.events ADD CONSTRAINT fail_result CHECK (false) NOT VALID")
                    try:
                        with self.assertRaises(DatabaseError):
                            finish(config, headers, task, 1, index)
                        self.assertEqual(get(port, token, "/v1/tasks/" + task)[1]["state"], "running")
                    finally:
                        db.execute("ALTER TABLE tankei.events DROP CONSTRAINT fail_result")
                self.assertTrue(finish(config, headers, task, 1, index))
            inbox = "/v1/inbox"
            first = get(port, token, inbox + "?limit=2")[1]
            self.assertEqual([i["result"] for i in first["items"]], ["one", "two"])
            second = first["items"][1]["event_id"]
            self.assertEqual(first["next"], second)
            ack = inbox + "/" + second + "/ack"
            self.assertEqual(call(port, token, {"event_id": "all"}, path=ack)[0], 400)
            with ThreadPoolExecutor(max_workers=4) as pool:
                self.assertEqual(list(pool.map(lambda _: call(port, token, path=ack)[0], range(4))), [200]*4)
            page = get(port, token, inbox + "?after=" + second)[1]
            self.assertEqual([i["result"] for i in page["items"]], ["three"])
            self.assertIsNone(page["next"])
            self.assertEqual([i["result"] for i in get(port, token, inbox)[1]["items"]], ["one", "three"])
            self.assertEqual(get(port, token, inbox + "?thread_ref=thread-2")[0], 403)
            self.assertEqual(get(port, token, inbox + "?limit=0")[0], 400)
            self.assertEqual(get(port, token, inbox + "?limit=2&limit=3")[0], 400)


def restart_scenario(case, source):
    with sandbox() as (db, app, _):
        token, other = pair(db, source), pair(db, source, "other")
        config = Config.read(app, migration=False)
        headers = ["Bearer " + token]
        with serving(app) as (port, _):
            status, received = call(port, token, BODY)
            case.assertEqual(status, 201)
        task = received["task_id"]
        path = "/v1/tasks/" + task
        with serving(app) as (port, _):
            case.assertEqual(get(port, token, path)[1]["state"], "accepted")
            case.assertEqual(call(port, token, BODY), (200, received))
            from tankei_core.recovery import begin, finish
            case.assertTrue(begin(config, headers, task, 1))
            case.assertTrue(finish(config, headers, task, 1, "测试结果"))
        with serving(app) as (port, _):
            case.assertEqual(get(port, token, path)[1]["result"], "测试结果")
            case.assertEqual(get(port, other, "/v1/inbox")[1]["items"], [])
            item, = get(port, token, "/v1/inbox")[1]["items"]
            case.assertEqual((item["task_id"], item["thread_ref"], item["result"]),
                             (task, "thread-1", "测试结果"))
        with serving(app) as (port, _):
            case.assertEqual(get(port, token, "/v1/inbox")[1]["items"], [item])
            ack = "/v1/inbox/" + item["event_id"] + "/ack"
            case.assertEqual(call(port, other, path=ack), (403, {"error": "denied"}))
            case.assertEqual(call(port, token, path=ack), (200, {"received": True}))
        with serving(app) as (port, _):
            case.assertEqual(call(port, token, path=ack), (200, {"received": True}))
            case.assertEqual(get(port, token, "/v1/inbox")[1]["items"], [])
            case.assertFalse(begin(config, headers, task, 1))
            case.assertFalse(finish(config, headers, task, 1, "重复结果"))
            case.assertEqual(db.execute("SELECT kind, seq FROM tankei.events ORDER BY seq").fetchall(),
                             [("accepted", 1), ("started", 2), ("result", 3)])
            case.assertEqual(db.execute("SELECT count(*) FROM tankei.acknowledgements").fetchone(), (1,))


class RestartTest(unittest.TestCase):
    def test_int03(self):
        restart_scenario(self, "int-03")


class AcceptanceTest(unittest.TestCase):
    def test_a02(self):
        restart_scenario(self, "a02")
