"""One local decision per task revision. A release is not an execution result."""

import hashlib
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from .database import transaction
from .receipt import identify


@dataclass(frozen=True)
class Scope:
    task_id: UUID
    revision: int
    action: str
    target: str
    quantity: int
    amount_micro: int
    expires_at: datetime

    def text(self) -> str:
        return (f"确认任务 {self.task_id} 版本 {self.revision} 仅一次：{self.action} "
                f"对象 {self.target} 数量 {self.quantity} 金额 {self.amount_micro} 微元 "
                f"有效期至 {self.expires_at.astimezone(UTC).isoformat()}")

    def valid(self):
        return (isinstance(self.task_id, UUID)
                and type(self.revision) is int and 1 <= self.revision <= 2**31 - 1
                and self.action == "read_test"
                and isinstance(self.target, str) and re.fullmatch(r"sample-[a-z0-9]{1,32}", self.target)
                and type(self.quantity) is int and 1 <= self.quantity <= 2**31 - 1
                and type(self.amount_micro) is int and self.amount_micro == 0
                and isinstance(self.expires_at, datetime) and self.expires_at.tzinfo is UTC)


def decision(scope, text):
    if not isinstance(scope, Scope) or not scope.valid():
        return "scope"
    if scope.expires_at <= datetime.now(UTC):
        return "expired"
    if text in ("拒绝", "取消"):
        return "rejected"
    return "approved" if text == scope.text() else "text"


def _apply(config, headers, scope, operation, *, owner=None, text=None):
    with transaction(config) as conn:
        task_id = revision = None

        def record(reason):
            conn.execute("""
                INSERT INTO tankei.permission_audit (task_id, revision, operation, reason)
                VALUES (%s, %s, %s, %s)
            """, (task_id, revision, operation, reason))
            return reason if reason in ("approved", "rejected", "released") else "denied"

        if not isinstance(headers, (list, tuple)) or len(headers) != 1 or not isinstance(headers[0], str):
            return record("identity")
        identity = identify(conn, headers)
        if not identity:
            return record("identity")
        if not isinstance(scope, Scope) or not scope.valid():
            return record("scope")
        row = conn.execute("""
            SELECT revision, state, reconcile FROM tankei.tasks
            WHERE task_id = %s AND source = %s AND thread_ref = %s FOR UPDATE
        """, (scope.task_id, identity.source, identity.thread_ref)).fetchone()
        if not row:
            return record("wrong_thread")
        task_id, revision = scope.task_id, scope.revision
        if row[0] != revision:
            return record("revision")
        if row[1] == "unknown" or row[2]:
            return record("unknown")
        if row[1] != "accepted":
            return record("inactive")

        owner_key = None
        choice = "consume"
        if operation == "confirm":
            if not isinstance(owner, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{43}", owner):
                return record("owner")
            owner_key = hashlib.sha256(owner.encode()).digest()
            choice = decision(scope, text)
            if choice not in ("approved", "rejected"):
                return record(choice)

        # Recheck the pairing and timestamps after waiting for the task row.
        connector_key = hashlib.sha256(headers[0].split(" ")[1].encode()).digest()
        scope_key = hashlib.sha256(scope.text().encode()).digest()
        result = conn.execute("""
            SELECT tankei.apply_permission(%s, %s, %s, %s, %s, %s, %s)
        """, (task_id, revision, scope_key, scope.expires_at,
              connector_key, owner_key, choice)).fetchone()[0]
        return record(result)


def confirm(config, headers, owner, scope, text):
    """Accept an exact decision from the independently paired owner only."""
    return _apply(config, headers, scope, "confirm", owner=owner, text=text)


def consume(config, headers, scope):
    """Atomically consume an approved local scope; never invoke a tool."""
    return _apply(config, headers, scope, "consume")
