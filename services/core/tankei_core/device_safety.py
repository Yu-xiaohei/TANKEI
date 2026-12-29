"""A-11 local stop latch rehearsal.

The latch is intentionally small and persistent. A stop request survives
reconnects and process reopens; only an explicit acknowledgement changes the
state from unconfirmed to stopped. It does not execute a device command.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID


@dataclass(frozen=True)
class StopStatus:
    binding_ref: UUID
    state: str
    requested_at: datetime | None
    acknowledged_at: datetime | None

    @property
    def report_allowed(self) -> bool:
        return self.state == "armed"


def _timestamp(value: datetime) -> str:
    if type(value) is not datetime or value.tzinfo is not UTC:
        raise ValueError("UTC datetime required")
    return value.isoformat().replace("+00:00", "Z")


def _datetime(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value.replace("Z", "+00:00")) if value else None


class PersistentStopLatch:
    """One stop latch per opaque binding marker."""

    def __init__(self, path: str | Path):
        self._db = sqlite3.connect(path, timeout=5, isolation_level=None)
        self._db.execute("PRAGMA busy_timeout = 5000")
        self._db.execute("CREATE TABLE IF NOT EXISTS safety_freeze (id INTEGER PRIMARY KEY CHECK(id=1))")
        self._db.execute(
            """
            CREATE TABLE IF NOT EXISTS device_safety (
                binding_ref TEXT PRIMARY KEY,
                state TEXT NOT NULL CHECK (state IN
                    ('armed', 'stop_requested', 'stopped', 'frozen')),
                requested_at TEXT,
                acknowledged_at TEXT,
                CHECK ((state = 'armed') = (requested_at IS NULL)),
                CHECK ((state IN ('stopped', 'frozen')) = (acknowledged_at IS NOT NULL
                    OR state = 'frozen'))
            )
            """
        )

    def close(self) -> None:
        self._db.close()

    def __enter__(self) -> "PersistentStopLatch":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    @staticmethod
    def _valid_ref(binding_ref: UUID) -> bool:
        return type(binding_ref) is UUID and binding_ref.int != 0

    def _row(self, binding_ref: UUID):
        if not self._valid_ref(binding_ref):
            return None
        return self._db.execute(
            """
            SELECT binding_ref, state, requested_at, acknowledged_at
            FROM device_safety WHERE binding_ref = ?
            """,
            (str(binding_ref),),
        ).fetchone()

    @staticmethod
    def _status(row) -> StopStatus | None:
        if row is None:
            return None
        return StopStatus(UUID(row[0]), row[1], _datetime(row[2]), _datetime(row[3]))

    def arm(self, binding_ref: UUID) -> str:
        """Create an armed latch; never re-arms a stopped or frozen binding."""
        if not self._valid_ref(binding_ref):
            return "denied"
        try:
            added = self._db.execute(
                """INSERT INTO device_safety (binding_ref, state)
                   SELECT ?, 'armed' WHERE NOT EXISTS (SELECT 1 FROM safety_freeze)
                   AND NOT EXISTS (SELECT 1 FROM device_safety WHERE state='frozen')""",
                (str(binding_ref),),
            ).rowcount
            return "armed" if added else "denied"
        except sqlite3.IntegrityError:
            row = self._row(binding_ref)
            return "armed" if row and row[1] == "armed" else "denied"

    def status(self, binding_ref: UUID) -> StopStatus | None:
        return self._status(self._row(binding_ref))

    def request_stop(self, binding_ref: UUID, *, now: datetime) -> str:
        if not self._valid_ref(binding_ref):
            return "denied"
        try:
            requested_at = _timestamp(now)
        except ValueError:
            return "denied"
        try:
            self._db.execute("BEGIN IMMEDIATE")
            row = self._row(binding_ref)
            if row is None or row[1] == "frozen":
                self._db.execute("ROLLBACK")
                return "denied"
            if row[1] in ("stop_requested", "stopped"):
                self._db.execute("COMMIT")
                return row[1]
            self._db.execute(
                """
                UPDATE device_safety
                SET state = 'stop_requested', requested_at = ?, acknowledged_at = NULL
                WHERE binding_ref = ? AND state = 'armed'
                """,
                (requested_at, str(binding_ref)),
            )
            self._db.execute("COMMIT")
            return "stop_requested"
        except Exception:
            self._db.execute("ROLLBACK")
            raise

    def acknowledge_stop(self, binding_ref: UUID, *, now: datetime) -> str:
        if not self._valid_ref(binding_ref):
            return "denied"
        try:
            acknowledged_at = _timestamp(now)
        except ValueError:
            return "denied"
        try:
            self._db.execute("BEGIN IMMEDIATE")
            row = self._row(binding_ref)
            if row is None or row[1] != "stop_requested" or now < _datetime(row[2]):
                self._db.execute("ROLLBACK")
                return "denied"
            self._db.execute(
                """
                UPDATE device_safety
                SET state = 'stopped', acknowledged_at = ?
                WHERE binding_ref = ? AND state = 'stop_requested'
                """,
                (acknowledged_at, str(binding_ref)),
            )
            self._db.execute("COMMIT")
            return "stopped"
        except Exception:
            self._db.execute("ROLLBACK")
            raise

    def freeze(self, *, now: datetime) -> str:
        try:
            frozen_at = _timestamp(now)
        except ValueError:
            return "denied"
        try:
            self._db.execute("BEGIN IMMEDIATE")
            self._db.execute("INSERT OR IGNORE INTO safety_freeze VALUES (1)")
            self._db.execute(
                """
                UPDATE device_safety
                SET state = 'frozen',
                    requested_at = COALESCE(requested_at, ?)
                WHERE state IN ('armed', 'stop_requested', 'stopped')
                """,
                (frozen_at,),
            )
            self._db.execute("COMMIT")
            return "frozen"
        except Exception:
            self._db.execute("ROLLBACK")
            raise

    def can_report(self, binding_ref: UUID) -> bool:
        status = self.status(binding_ref)
        return status is not None and status.report_allowed
