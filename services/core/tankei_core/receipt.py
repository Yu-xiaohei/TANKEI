import hashlib
import json
import re
from dataclasses import dataclass
from uuid import uuid4

from .database import transaction

MAX_BYTES = 65536
DENIED = (403, {"error": "denied"})
CONFLICT = (409, {"error": "conflict"})
INVALID = (400, {"error": "invalid"})
UNAVAILABLE = (503, {"error": "unavailable"})


class BadRequest(ValueError):
    pass


@dataclass(frozen=True)
class Identity:
    source: str
    thread_ref: str


def identify(conn, headers):
    if len(headers) != 1:
        return None
    match = re.fullmatch(r"(?i:Bearer) ([a-zA-Z0-9_-]{43})", headers[0])
    if not match:
        return None
    digest = hashlib.sha256(match[1].encode()).digest()
    row = conn.execute("SELECT * FROM tankei.resolve_connection(%s)", (digest,)).fetchone()
    return Identity(*row) if row else None


def _unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise BadRequest
    return data


def decode(raw, *, change=False):
    if not raw or len(raw) > MAX_BYTES:
        raise BadRequest
    try:
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
        if not isinstance(data, dict):
            raise BadRequest
        if change:
            if data.keys() not in ({"request_id", "revision", "goal"}, {"request_id", "revision", "stop"}):
                raise BadRequest
            if type(data["revision"]) is not int or not 1 <= data["revision"] < 2**31 - 1:
                raise BadRequest
            if "stop" in data and data["stop"] is not True:
                raise BadRequest
        elif data.keys() != {"request_id", "thread_ref", "goal"}:
            raise BadRequest
        for key, value in data.items():
            if key in ("revision", "stop"):
                continue
            if not isinstance(value, str) or not value.strip() or "\0" in value:
                raise BadRequest
            if len(value.encode()) > (MAX_BYTES if key == "goal" else 512):
                raise BadRequest
        return data
    except (UnicodeError, RecursionError, ValueError):
        raise BadRequest from None


def receipt(body, row, *, created=False):
    if row is None:
        return UNAVAILABLE
    task, thread, original = row
    if (thread, original) != (body["thread_ref"], body["goal"]):
        return CONFLICT
    return (201 if created else 200), {"task_id": str(task), "revision": 1}


def lock_request(conn, source, request_id):
    # Creation and changes share one request namespace, across both tables.
    conn.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))",
                 (json.dumps([source, request_id]),))


def submit(config, headers, raw):
    with transaction(config) as conn:
        identity = identify(conn, headers)
        if not identity:
            return DENIED
        body = decode(raw)
        if body["thread_ref"] != identity.thread_ref:
            return DENIED
        key = (identity.source, body["request_id"])
        lock_request(conn, *key)
        if conn.execute("SELECT 1 FROM tankei.task_changes WHERE source=%s AND request_id=%s", key).fetchone():
            return CONFLICT
        row = conn.execute("""
            INSERT INTO tankei.tasks (task_id, source, request_id, thread_ref, original_goal)
            VALUES (%s, %s, %s, %s, %s) ON CONFLICT (source, request_id) DO NOTHING
            RETURNING task_id, thread_ref, original_goal
        """, (uuid4(), *key, identity.thread_ref, body["goal"])).fetchone()
        if row:
            conn.execute("""
                INSERT INTO tankei.events (event_id, task_id, seq, kind)
                VALUES (%s, %s, 1, 'accepted')
            """, (uuid4(), row[0]))
            return receipt(body, row, created=True)
        # A separate statement sees the winner after a concurrent insert commits.
        original = conn.execute("""
            SELECT task_id, thread_ref, original_goal FROM tankei.tasks
            WHERE source = %s AND request_id = %s
        """, key).fetchone()
        return receipt(body, original)
