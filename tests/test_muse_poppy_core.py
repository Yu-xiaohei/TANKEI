"""Opt-in SELF-11 worker. Both modes use a fresh Core and two synthetic samples."""

import hashlib
import json
import re
import secrets
import sys
from contextlib import contextmanager
from types import SimpleNamespace
from uuid import uuid4

from test_core_startup import CORE


def emit(**fields):
    print(json.dumps(fields, ensure_ascii=True), flush=True)


@contextmanager
def diagnostics(paired, db):
    # Inspect the disposable database before teardown. Never forward exception text.
    state = SimpleNamespace(stage="startup")
    try:
        yield state
    except Exception:
        if paired:
            try:
                count = db.execute("SELECT count(*) FROM tankei.tasks").fetchone()[0]
            except Exception:
                count = None
            emit(failed=state.stage, tasks=count)
        raise


def scheduled(queue, paired):
    if not paired:
        for entry in reversed(queue):
            yield "finish", entry
        return
    pending = {("finish", entry[3]["sample"], entry[3]["binding"]): entry for entry in queue}
    while pending:
        command = sys.stdin.readline(128)
        if not command:
            return
        match = re.fullmatch(r"(finish|query) (sample-[ab]) ([a-f0-9]{64})\n", command)
        if len(queue) != 2 or not match or match.groups() not in pending:
            raise AssertionError("Unexpected or duplicate command")
        action, sample, binding = match.groups()
        entry = pending.pop(match.groups())
        if action == "finish":
            pending["query", sample, binding] = entry
        yield action, entry


def run(paired):
    sys.path.insert(0, str(CORE))
    from tankei_core.config import Config
    from tankei_core.muse import ConnectorError, MuseConnector, Origin
    from test_core_http import call, pair, sandbox
    from test_core_muse import Chat, execute_sample
    from test_core_postgres import serving

    with (sandbox() as (db, app, _), serving(app) as (port, health),
          diagnostics(paired, db) as check):
        if health != (200, {"ready": True}) or db.execute("SELECT count(*) FROM tankei.tasks").fetchone()[0]:
            raise AssertionError("Expected an empty, ready Core")
        config = Config.read(app, migration=False)
        source = uuid4().hex
        queue, digests, checks = [], {}, {}
        emit(ready=True)
        for expected in ("sample-a", "sample-b"):
            check.stage = "command"
            line = sys.stdin.readline(1024)
            if paired:
                if not line:
                    break
                match = re.fullmatch(r"submit (sample-[ab]) ([a-f0-9]{64})\n", line)
                if not match:
                    raise AssertionError("Unexpected test command")
                sample, binding = match.groups()
                if any(old["sample"] == sample or old["binding"] == binding for _, _, _, old in queue):
                    raise AssertionError("Duplicate sample or binding")
                job = {"sample": sample, "requestId": uuid4().hex, "binding": binding}
            else:
                job = json.loads(line)
                sample = expected
                if (set(job) != {"conversationId", "requestId", "sample"} or job["sample"] != sample
                        or not re.fullmatch(r"[A-Za-z0-9_-]{22}", job["conversationId"])
                        or any(job["conversationId"] == old["conversationId"] for _, _, _, old in queue)
                        or job["requestId"] != sample[-1]):
                    raise AssertionError("Unexpected test input")
                job["binding"] = hashlib.sha256(job["conversationId"].encode()).hexdigest()
            # The fixture owns both identities. A Poppy ID only correlates the response.
            check.stage = "pair"
            origin = Origin(source, job["binding"])
            chat = Chat(origin)
            token = pair(db, source, origin.thread_ref)
            connector = MuseConnector(port, token, origin)
            check.stage = "submit"
            task_id = connector.submit(chat, job["requestId"], sample)
            check.stage = "readback"
            status, task = call(port, token, method="GET", path=f"/v1/tasks/{task_id}")
            if (status != 200 or task["task_id"] != task_id or task["state"] != "accepted" or task["goal"] != sample
                    or task["thread_ref"] != origin.thread_ref or task["revision"] != 1):
                raise AssertionError("Core did not persist this submission")
            queue.append((chat, connector, task_id, job))
            emit(queued=sample if paired else job["conversationId"],
                 **({"binding": job["binding"]} if paired else {}))

        calls = phones = wrong_origin = 0
        check.stage = "command"
        for action, (chat, connector, task_id, job) in scheduled(queue, paired):
            if action == "query":
                check.stage = "prepare"
                delivery = connector.prepare(chat, task_id)
                if delivery is None or delivery != job["original"]:
                    raise AssertionError("Pending event changed")
                code = secrets.token_hex(10)
                checks[job["sample"]] = hashlib.sha256(code.encode()).hexdigest()
                emit(sample=job["sample"], binding=job["binding"],
                     place=json.loads(delivery.result)["place"], check=code)
                check.stage = "command"
                continue
            check.stage = "execute"
            other, = (entry[0] for entry in queue if entry[0] is not chat)
            outcome = execute_sample(db, config, connector.token, task_id, job["sample"])
            check.stage = "prepare"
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
            if (result != outcome.result or result["tool"] != "local_map_sample"
                    or outcome.tool_calls != 1 or outcome.phone_requests != 0):
                raise AssertionError("Unexpected tool result")
            if paired:
                job["original"] = delivery
                proof = secrets.token_hex(10)
                digests[job["sample"]] = hashlib.sha256(proof.encode()).hexdigest()
                emit(sample=job["sample"], binding=job["binding"], place=result["place"], verification=proof)
            else:
                emit(conversationId=job["conversationId"], requestId=job["requestId"], place=result["place"])
            check.stage = "command"

        # EOF also ends an incomplete rehearsal. Never execute a missing or cancelled job.
        check.stage = "audit"
        if sys.stdin.read(1):
            raise AssertionError("Unexpected extra dispatch")
        pending = unconfirmed = 0
        for chat, connector, task_id, job in queue:
            if paired and job["sample"] not in digests:
                if connector.prepare(chat, task_id) is not None:
                    raise AssertionError("Unexpected completion")
                continue
            try:
                connector.confirm_saved(chat, task_id)
            except ConnectorError as error:
                if str(error) != "unconfirmed":
                    raise
                unconfirmed += 1
            else:
                raise AssertionError("Read was accepted as a receipt")
            status, inbox = call(port, connector.token, method="GET", path="/v1/inbox")
            if status != 200 or not isinstance(inbox.get("items"), list) or len(inbox["items"]) != 1:
                raise AssertionError(f"Unexpected inbox response (HTTP {status})")
            item, = inbox["items"]
            if (item["task_id"] != task_id or chat.received
                    or item["thread_ref"] != chat.origin.thread_ref):
                raise AssertionError("Cannot verify pending receipt")
            pending += len(inbox["items"])
        if db.execute("SELECT count(*) FROM tankei.acknowledgements").fetchone()[0]:
            raise AssertionError("An event read must not acknowledge delivery")
        tasks = db.execute("SELECT count(*) FROM tankei.tasks").fetchone()[0]
        emit(pending=pending, tasks=tasks, tool_calls=calls, phone_requests=phones,
             wrong_origin=wrong_origin, unconfirmed=unconfirmed, **({"digests": digests} if paired else {}),
             **({"checks": checks} if checks else {}))


if __name__ == "__main__":
    if sys.argv[1:] not in ([], ["--paired"]):
        sys.exit(2)
    run(bool(sys.argv[1:]))
