"""A-08: one authorized local tool run per task revision."""

import hashlib
import json
import secrets
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from uuid import UUID, uuid4

from tankei_core.config import Config
from tankei_core.permissions import Scope, confirm
from tankei_core.recovery import recover
from test_core_http import call, pair, sandbox
from test_core_postgres import serving

OBSERVED_AT = datetime(2026, 12, 23, 1, 0, tzinfo=UTC)


def prepare(db, app, port, *, target="sample-a", request_id=None):
    token = pair(db, source=uuid4().hex)
    owner = secrets.token_urlsafe(32)
    db.execute("""
        INSERT INTO tankei.permission_owners (digest, connection_digest, expires_at)
        VALUES (%s, %s, clock_timestamp() + interval '1 hour')
    """, (hashlib.sha256(owner.encode()).digest(),
          hashlib.sha256(token.encode()).digest()))
    body = {
        "request_id": request_id or uuid4().hex,
        "thread_ref": "thread-1",
        "goal": "读取本地地图测试样例",
    }
    status, receipt = call(port, token, body)
    if status != 201:
        raise AssertionError("fixture task not accepted")
    scope = Scope(UUID(receipt["task_id"]), 1, "read_test", target, 1, 0,
                  datetime.now(UTC) + timedelta(minutes=5))
    config = Config.read(app, migration=False)
    if confirm(config, ["Bearer " + token], owner, scope, scope.text()) != "approved":
        raise AssertionError("fixture permission not approved")
    return config, token, owner, scope, body


class LocalMapToolTest(unittest.TestCase):
    def test_local_map_sample_carries_source_and_observation_time(self):
        from tankei_core.execution import LocalMapTool

        tool = LocalMapTool()
        result = tool.lookup("sample-a", at=OBSERVED_AT)

        self.assertEqual(result["source"], "local-fixture://map-samples/v1")
        self.assertEqual(result["observed_at"], "2026-12-23T01:00:00+00:00")
        self.assertEqual(result["tool_calls"], 1)
        self.assertEqual(result["phone_requests"], 0)
        self.assertEqual(tool.calls, 1)

    def test_unknown_sample_is_not_available(self):
        from tankei_core.execution import LocalMapTool

        tool = LocalMapTool()
        self.assertFalse(tool.supports("sample-missing"))
        self.assertEqual(tool.calls, 0)


class ExecutionDatabaseTest(unittest.TestCase):
    def test_duplicate_receipt_conflict_and_concurrent_run_call_once(self):
        from tankei_core.execution import LocalMapTool, execute

        with sandbox() as (db, app, _), serving(app) as (port, _):
            config, token, _, scope, body = prepare(
                db, app, port, request_id="same-request"
            )
            replay_status, replay = call(port, token, body)
            conflict_status, conflict = call(
                port, token, body | {"goal": "改为另一件事"}
            )
            self.assertEqual(replay_status, 200)
            self.assertEqual(replay, {"task_id": str(scope.task_id), "revision": 1})
            self.assertEqual((conflict_status, conflict), (409, {"error": "conflict"}))
            self.assertEqual(db.execute(
                "SELECT count(*) FROM tankei.tasks WHERE request_id=%s",
                (body["request_id"],),
            ).fetchone(), (1,))
            tool = LocalMapTool()
            barrier = Barrier(2)

            def run():
                barrier.wait(timeout=10)
                return execute(config, ["Bearer " + token], scope, tools=tool,
                               clock=lambda: OBSERVED_AT)

            with ThreadPoolExecutor(max_workers=2) as pool:
                results = list(pool.map(lambda _: run(), range(2)))

            self.assertCountEqual([item.state for item in results], ["completed", "denied"])
            self.assertEqual(tool.calls, 1)
            completed, = [item for item in results if item.state == "completed"]
            self.assertEqual((completed.tool_calls, completed.phone_requests), (1, 0))
            self.assertEqual(completed.result["source"], "local-fixture://map-samples/v1")
            self.assertEqual(completed.result["observed_at"], "2026-12-23T01:00:00+00:00")
            self.assertEqual(db.execute("""
                SELECT t.state, e.kind, e.result
                FROM tankei.tasks t JOIN tankei.events e USING (task_id)
                WHERE t.task_id=%s ORDER BY e.seq
            """, (scope.task_id,)).fetchall(), [
                ("completed", "accepted", None),
                ("completed", "started", None),
                ("completed", "result", json.dumps(
                    completed.result, ensure_ascii=False, sort_keys=True, separators=(",", ":"))),
            ])
            self.assertEqual(db.execute(
                "SELECT decision FROM tankei.approvals WHERE task_id=%s", (scope.task_id,)
            ).fetchall(), [("released",)])
            self.assertEqual(db.execute(
                "SELECT count(*) FROM tankei.budget_calls WHERE task_id=%s", (scope.task_id,)
            ).fetchone(), (0,))

    def test_stopped_task_does_not_call_tool(self):
        from tankei_core.execution import LocalMapTool, execute

        with sandbox() as (db, app, _), serving(app) as (port, _):
            config, token, _, scope, _ = prepare(db, app, port)
            stopped = call(port, token, {"request_id": "stop", "revision": 1, "stop": True},
                           path=f"/v1/tasks/{scope.task_id}/changes")
            self.assertEqual(stopped[1]["state"], "stopped")
            tool = LocalMapTool()

            result = execute(config, ["Bearer " + token], scope, tools=tool,
                             clock=lambda: OBSERVED_AT)

            self.assertEqual((result.state, result.tool_calls, result.phone_requests),
                             ("denied", 0, 0))
            self.assertEqual(tool.calls, 0)

    def test_revoked_connection_does_not_call_tool(self):
        from tankei_core.execution import LocalMapTool, execute

        with sandbox() as (db, app, _), serving(app) as (port, _):
            config, token, _, scope, _ = prepare(db, app, port)
            db.execute("UPDATE tankei.connections SET revoked=true WHERE digest=%s",
                       (hashlib.sha256(token.encode()).digest(),))
            tool = LocalMapTool()

            result = execute(config, ["Bearer " + token], scope, tools=tool,
                             clock=lambda: OBSERVED_AT)

            self.assertEqual((result.state, result.tool_calls, result.phone_requests),
                             ("denied", 0, 0))
            self.assertEqual(tool.calls, 0)

    def test_unknown_tool_result_is_not_replayed_after_restart(self):
        from tankei_core.execution import LocalMapTool, execute

        class UncertainMapTool(LocalMapTool):
            def lookup(self, target, *, at):
                self.calls += 1
                raise TimeoutError

        with sandbox() as (db, app, _), serving(app) as (port, _):
            config, token, _, scope, _ = prepare(db, app, port)
            tool = UncertainMapTool()

            first = execute(config, ["Bearer " + token], scope, tools=tool,
                            clock=lambda: OBSERVED_AT)
            second = execute(config, ["Bearer " + token], scope, tools=tool,
                             clock=lambda: OBSERVED_AT)

            self.assertEqual((first.state, first.tool_calls), ("unknown", 1))
            self.assertEqual((second.state, second.tool_calls, tool.calls), ("denied", 0, 1))
            task = call(port, token, method="GET", path=f"/v1/tasks/{scope.task_id}")[1]
            self.assertEqual((task["state"], task["waiting_for"]), ("unknown", "reconciliation"))
            recover(config)
            third = execute(config, ["Bearer " + token], scope, tools=tool,
                            clock=lambda: OBSERVED_AT)
            self.assertEqual((third.state, third.tool_calls, tool.calls), ("denied", 0, 1))

    def test_result_write_failure_stays_unknown_and_cannot_replay(self):
        from tankei_core.execution import LocalMapTool, execute

        with sandbox() as (db, app, _), serving(app) as (port, _):
            config, token, _, scope, _ = prepare(db, app, port)
            tool = LocalMapTool()
            db.execute("ALTER TABLE tankei.events ADD CONSTRAINT fail_execution_result "
                       "CHECK (kind <> 'result') NOT VALID")
            try:
                first = execute(config, ["Bearer " + token], scope, tools=tool,
                                clock=lambda: OBSERVED_AT)
            finally:
                db.execute("ALTER TABLE tankei.events DROP CONSTRAINT fail_execution_result")

            self.assertEqual((first.state, first.tool_calls, tool.calls), ("unknown", 1, 1))
            current = call(port, token, method="GET", path=f"/v1/tasks/{scope.task_id}")[1]
            second = execute(config, ["Bearer " + token], scope, tools=tool,
                             clock=lambda: OBSERVED_AT)
            self.assertEqual((current["state"], current["waiting_for"]), ("unknown", "reconciliation"))
            self.assertEqual((second.state, second.tool_calls, tool.calls), ("denied", 0, 1))
