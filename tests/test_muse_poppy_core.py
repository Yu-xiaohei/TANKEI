"""Opt-in SELF-11 worker for test_muse_poppy.mjs. Stdio carries only two synthetic samples."""

import json
import re
import sys
from uuid import uuid4

from test_core_startup import CORE


def emit(**fields):
    print(json.dumps(fields, ensure_ascii=True), flush=True)


def run():
    sys.path.insert(0, str(CORE))
    from tankei_core.config import Config
    from tankei_core.muse import MuseConnector, Origin
    from test_core_http import call, pair, sandbox
    from test_core_muse import Chat, execute_sample
    from test_core_postgres import serving

    with sandbox() as (db, app, _), serving(app) as (port, _):
        config = Config.read(app, migration=False)
        source = uuid4().hex
        queue = {}
        emit(ready=True)
        for sample in ("sample-a", "sample-b"):
            job = json.loads(sys.stdin.readline(1024))
            if (set(job) != {"conversationId", "requestId", "sample"} or job["sample"] != sample
                    or not re.fullmatch(r"[A-Za-z0-9_-]{22}", job["conversationId"])
                    or job["conversationId"] in queue or job["requestId"] != sample[-1]):
                raise AssertionError("Unexpected test input")
            # These are server-generated Poppy conversation IDs, not Muse chat identities.
            origin = Origin(source, job["conversationId"])
            token = pair(db, source, origin.thread_ref)
            connector = MuseConnector(port, token, origin)
            task_id = connector.submit(Chat(origin), job["requestId"], sample)
            queue[origin.chat] = (origin, token, task_id, job)
            emit(queued=origin.chat)

        calls = phones = 0
        for origin, token, task_id, job in reversed(queue.values()):
            outcome = execute_sample(db, config, token, task_id, job["sample"])
            calls += outcome.tool_calls
            phones += outcome.phone_requests
            status, task = call(port, token, method="GET", path="/v1/tasks/" + task_id)
            if (status != 200 or task["state"] != "completed" or task["task_id"] != task_id
                    or task["thread_ref"] != origin.thread_ref or outcome.state != "completed"):
                raise AssertionError("Task mismatch")
            status, inbox = call(port, token, method="GET", path="/v1/inbox")
            item, = inbox["items"]
            if (status != 200 or any(item[k] != task[k] for k in
                                     ("task_id", "thread_ref", "revision", "result"))):
                raise AssertionError("Inbox mismatch")
            result = json.loads(item["result"])
            if result != outcome.result or result["tool"] != "local_map_sample":
                raise AssertionError("Unexpected tool result")
            emit(conversationId=origin.chat, requestId=job["requestId"], place=result["place"])

        # The parent closes stdin only after its HTTPS clients have read both results.
        if sys.stdin.read(1):
            raise AssertionError("Unexpected extra dispatch")
        pending = 0
        for _, token, _, _ in queue.values():
            status, inbox = call(port, token, method="GET", path="/v1/inbox")
            if status != 200:
                raise AssertionError("Cannot verify pending receipt")
            pending += len(inbox["items"])
        if db.execute("SELECT count(*) FROM tankei.acknowledgements").fetchone()[0]:
            raise AssertionError("An event read must not acknowledge delivery")
        tasks = db.execute("SELECT count(*) FROM tankei.tasks").fetchone()[0]
        emit(pending=pending, tasks=tasks, tool_calls=calls, phone_requests=phones)


if __name__ == "__main__":
    run()
