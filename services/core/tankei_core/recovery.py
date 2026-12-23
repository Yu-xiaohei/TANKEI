"""Durable checkpoints and per-event delivery for the single local Core."""

from uuid import UUID, uuid4

from .database import transaction
from .receipt import CONFLICT, DENIED, INVALID, MAX_BYTES, decode, identify, lock_request


def transition(state, operation):
    if operation == "restart":
        return "unknown" if state == "running" else state
    if operation == "stop" and state in ("accepted", "running", "unknown"):
        return "stopped"
    return {
        ("accepted", "start"): "running",
        ("accepted", "change"): "accepted",
        ("running", "finish"): "completed",
        ("running", "uncertain"): "unknown",
    }.get((state, operation))


def pending(kind, confirmed):
    return kind == "result" and not confirmed


def _uuid(value):
    try:
        return UUID(str(value))
    except ValueError:
        return None


def _lock(conn, identity, task_id):
    if not identity:
        return None
    return conn.execute("""
        SELECT revision, state FROM tankei.tasks
        WHERE task_id=%s AND source=%s AND thread_ref=%s FOR UPDATE
    """, (_uuid(task_id), identity.source, identity.thread_ref)).fetchone()


def _record(conn, task_id, revision, kind, result=None):
    # Every writer holds the task row lock until both state and event commit.
    conn.execute("""
        INSERT INTO tankei.events (event_id,task_id,seq,kind,revision,result)
        SELECT %s,%s,max(seq)+1,%s,%s,%s FROM tankei.events WHERE task_id=%s
    """, (uuid4(), task_id, kind, revision, result, task_id))


def recover(config):
    with transaction(config) as conn:
        for task_id, revision, state in conn.execute("""
            SELECT task_id,revision,state FROM tankei.tasks
            WHERE state='running' ORDER BY task_id FOR UPDATE
        """).fetchall():
            state = transition(state, "restart")
            conn.execute("UPDATE tankei.tasks SET state=%s, reconcile=true WHERE task_id=%s",
                         (state, task_id))
            _record(conn, task_id, revision, state)


def _advance(config, headers, task_id, revision, operation, kind, result=None):
    if type(revision) is not int:
        return False
    with transaction(config) as conn:
        task = _lock(conn, identify(conn, headers), task_id)
        if not task or task[0] != revision:
            return False
        state = transition(task[1], operation)
        if not state:
            return False
        conn.execute("UPDATE tankei.tasks SET state=%s WHERE task_id=%s", (state, task_id))
        _record(conn, task_id, revision, kind, result)
        return True


def begin(config, headers, task_id, revision):
    return _advance(config, headers, task_id, revision, "start", "started")


def finish(config, headers, task_id, revision, result):
    if not isinstance(result, str) or not result.strip() or "\0" in result or len(result.encode()) > MAX_BYTES:
        return False
    return _advance(config, headers, task_id, revision, "finish", "result", result)


def uncertain(config, headers, task_id, revision):
    if type(revision) is not int:
        return False
    with transaction(config) as conn:
        task = _lock(conn, identify(conn, headers), task_id)
        if not task or task[0] != revision:
            return False
        state = transition(task[1], "uncertain")
        if not state:
            return False
        conn.execute("UPDATE tankei.tasks SET state=%s, reconcile=true WHERE task_id=%s",
                     (state, _uuid(task_id)))
        _record(conn, _uuid(task_id), revision, state)
        return True


def current(config, headers, task_id):
    with transaction(config) as conn:
        identity = identify(conn, headers)
        if not identity:
            return DENIED
        row = conn.execute("""
            SELECT t.revision,t.state,coalesce(t.goal,t.original_goal),t.reconcile,e.result
            FROM tankei.tasks t LEFT JOIN tankei.events e
                ON e.task_id=t.task_id AND e.revision=t.revision AND e.kind='result'
            WHERE t.task_id=%s AND t.source=%s AND t.thread_ref=%s
        """, (_uuid(task_id), identity.source, identity.thread_ref)).fetchone()
        if not row:
            return DENIED
        return 200, {"task_id": str(_uuid(task_id)), "thread_ref": identity.thread_ref,
                     "revision": row[0], "state": row[1], "goal": row[2],
                     "waiting_for": "reconciliation" if row[3] else None, "result": row[4]}


def change(config, headers, task_id, raw):
    with transaction(config) as conn:
        identity = identify(conn, headers)
        task_id = _uuid(task_id)
        task = _lock(conn, identity, task_id)
        if not task:
            return DENIED
        body = decode(raw, change=True)
        key = (identity.source, body["request_id"])
        lock_request(conn, *key)
        if conn.execute("SELECT 1 FROM tankei.tasks WHERE source=%s AND request_id=%s", key).fetchone():
            return CONFLICT
        revision, goal = body["revision"], body.get("goal")
        previous = conn.execute("""
            SELECT task_id,prior_revision,goal FROM tankei.task_changes
            WHERE source=%s AND request_id=%s
        """, key).fetchone()
        if previous:
            if previous != (task_id, revision, goal):
                return CONFLICT
            state = "accepted" if goal else "stopped"
        else:
            state = transition(task[1], "change" if goal else "stop")
            if not state or task[0] != revision:
                return CONFLICT
            conn.execute("""
                INSERT INTO tankei.task_changes (source,request_id,task_id,prior_revision,goal)
                VALUES (%s,%s,%s,%s,%s)
            """, (*key, task_id, revision, goal))
            conn.execute("""
                UPDATE tankei.tasks SET revision=revision+1, goal=coalesce(%s,goal),
                    state=%s, reconcile=(reconcile OR state='running') WHERE task_id=%s
            """, (goal, state, task_id))
            _record(conn, task_id, revision + 1, "changed" if goal else "stopped")
        return 200, {"task_id": str(task_id), "revision": revision + 1, "state": state}


def _delivery(conn, identity, event_id):
    return conn.execute("""
        SELECT e.occurred_at,e.event_id,e.kind,a.event_id IS NOT NULL
        FROM tankei.events e JOIN tankei.tasks t USING (task_id)
        LEFT JOIN tankei.acknowledgements a USING (event_id)
        WHERE e.event_id=%s AND e.kind='result' AND t.source=%s AND t.thread_ref=%s
    """, (_uuid(event_id), identity.source, identity.thread_ref)).fetchone()


def inbox(config, headers, query):
    with transaction(config) as conn:
        identity = identify(conn, headers)
        if not identity:
            return DENIED
        options = dict(query)
        if len(query) != len(options) or options.keys() - {"limit", "thread_ref", "after"}:
            return INVALID
        if options.get("thread_ref", identity.thread_ref) != identity.thread_ref:
            return DENIED
        limit = options.get("limit", "20")
        if not limit.isascii() or not limit.isdecimal() or len(limit) > 3 or not 1 <= int(limit) <= 100:
            return INVALID
        limit = int(limit)
        cursor = None, None
        if "after" in options:
            anchor = _delivery(conn, identity, options["after"])
            if not anchor:
                return DENIED
            cursor = anchor[:2]
        rows = conn.execute("""
            SELECT e.event_id,e.task_id,e.revision,e.seq,e.result
            FROM tankei.events e JOIN tankei.tasks t USING (task_id)
            LEFT JOIN tankei.acknowledgements a USING (event_id)
            WHERE t.source=%s AND t.thread_ref=%s AND e.kind='result' AND a.event_id IS NULL
              AND (%s::timestamptz IS NULL OR (e.occurred_at,e.event_id)>(%s,%s))
            ORDER BY e.occurred_at,e.event_id LIMIT %s
        """, (identity.source, identity.thread_ref, cursor[0], *cursor, limit + 1)).fetchall()
        items = [{"event_id": str(event), "task_id": str(task), "thread_ref": identity.thread_ref,
                  "revision": revision, "seq": seq, "result": result}
                 for event, task, revision, seq, result in rows[:limit]]
        return 200, {"items": items, "next": items[-1]["event_id"] if len(rows) > limit else None}


def acknowledge(config, headers, event_id, has_payload):
    with transaction(config) as conn:
        identity = identify(conn, headers)
        row = _delivery(conn, identity, event_id) if identity else None
        if not row:
            return DENIED
        if has_payload:
            return INVALID
        if pending(row[2], row[3]):
            conn.execute("""
                INSERT INTO tankei.acknowledgements (event_id) VALUES (%s) ON CONFLICT DO NOTHING
            """, (row[1],))
        return 200, {"received": True}
