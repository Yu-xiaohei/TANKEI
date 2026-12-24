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
    from tankei_core.muse import ConnectorError, MuseConnector, Origin
    from test_core_http import call, pair, sandbox
    from test_core_muse import Chat, execute_sample
    from test_core_postgres import serving

    with sandbox() as (db, app, _), serving(app) as (port, _):
        config = Config.read(app, migration=False)
        source = uuid4().hex
        queue = []
        emit(ready=True)
        for sample in ("sample-a", "sample-b"):
            job = json.loads(sys.stdin.readline(1024))
            if (set(job) != {"conversationId", "requestId", "sample"} or job["sample"] != sample
                    or not re.fullmatch(r"[A-Za-z0-9_-]{22}", job["conversationId"])
                    or any(job["conversationId"] == old["conversationId"] for _, _, _, old in queue)
                    or job["requestId"] != sample[-1]):
                raise AssertionError("Unexpected test input")
            # The fixture owns both identities. A Poppy ID only correlates the response.
            origin = Origin(source, uuid4().hex)
            chat = Chat(origin)
            token = pair(db, source, origin.thread_ref)
            connector = MuseConnector(port, token, origin)
            task_id = connector.submit(chat, job["requestId"], sample)
            queue.append((chat, connector, task_id, job))
            emit(queued=job["conversationId"])

        calls = phones = wrong_origin = 0
        for (chat, connector, task_id, job), (other, *_rest) in zip(reversed(queue), queue):
            outcome = execute_sample(db, config, connector.token, task_id, job["sample"])
            calls += outcome.tool_calls
            phones += outcome.phone_requests
            try:
                connector.prepare(other, task_id)
            except ConnectorError as error:
                if str(error) != "origin":
                    raise
                wrong_origin += 1
            else:
                raise AssertionError("Unexpected recipient")
            delivery = connector.prepare(chat, task_id)
            if (not delivery or delivery.receipt.origin != chat.origin
                    or delivery.receipt.task_id != task_id or outcome.state != "completed"):
                raise AssertionError("Task mismatch")
            result = json.loads(delivery.result)
            if result != outcome.result or result["tool"] != "local_map_sample":
                raise AssertionError("Unexpected tool result")
            emit(conversationId=job["conversationId"], requestId=job["requestId"], place=result["place"])

        # The parent closes stdin only after its HTTPS clients have read both results.
        if sys.stdin.read(1):
            raise AssertionError("Unexpected extra dispatch")
        pending = unconfirmed = 0
        for chat, connector, task_id, _ in queue:
            try:
                connector.confirm_saved(chat, task_id)
            except ConnectorError as error:
                if str(error) != "unconfirmed":
                    raise
                unconfirmed += 1
            else:
                raise AssertionError("Read was accepted as a receipt")
            status, inbox = call(port, connector.token, method="GET", path="/v1/inbox")
            item, = inbox["items"]
            if (status != 200 or item["task_id"] != task_id or chat.received
                    or item["thread_ref"] != chat.origin.thread_ref):
                raise AssertionError("Cannot verify pending receipt")
            pending += len(inbox["items"])
        if db.execute("SELECT count(*) FROM tankei.acknowledgements").fetchone()[0]:
            raise AssertionError("An event read must not acknowledge delivery")
        tasks = db.execute("SELECT count(*) FROM tankei.tasks").fetchone()[0]
        emit(pending=pending, tasks=tasks, tool_calls=calls, phone_requests=phones,
             wrong_origin=wrong_origin, unconfirmed=unconfirmed)


if __name__ == "__main__":
    run()
