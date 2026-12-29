"""A-11 isolated persistent binding ledger.

This module is a local rehearsal for the transaction boundaries required by the
real Core store. It deliberately uses SQLite only; it is not a production
database adapter and does not authenticate a management session.
"""

from __future__ import annotations

import hashlib
import re
import secrets
import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4


_TARGET = re.compile(r"sample-[a-z0-9]{1,32}\Z")
_CREDENTIAL = re.compile(r"[A-Za-z0-9_-]{43}\Z")


@dataclass(frozen=True)
class BindingRecord:
    pair_ref: UUID
    target: str
    expires_at: datetime
    state: str
    binding_ref: UUID | None


def _timestamp(value: datetime) -> str:
    if type(value) is not datetime or value.tzinfo is not UTC:
        raise ValueError("UTC datetime required")
    return value.isoformat().replace("+00:00", "Z")


def _datetime(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


class PersistentBindingLedger:
    """Small transactional ledger for one isolated test database.

    Callers must perform owner/session authorization before invoking this
    storage layer. The ledger only enforces state transitions, expiry and
    single-use credential consumption.
    """

    def __init__(self, path: str | Path):
        self._db = sqlite3.connect(path, timeout=5, isolation_level=None)
        self._db.execute("PRAGMA foreign_keys = ON")
        self._db.execute("PRAGMA busy_timeout = 5000")
        self._db.execute("CREATE TABLE IF NOT EXISTS pairing_freeze (id INTEGER PRIMARY KEY CHECK(id=1))")
        self._db.execute(
            """
            CREATE TABLE IF NOT EXISTS pair_bindings (
                pair_ref TEXT PRIMARY KEY,
                target TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                state TEXT NOT NULL CHECK (state IN
                    ('pending','confirmed','rejected','cancelled','expired',
                     'bound','revoked','frozen')),
                credential_digest BLOB,
                binding_ref TEXT UNIQUE,
                CHECK ((state = 'bound') = (binding_ref IS NOT NULL)),
                CHECK (length(pair_ref) = 36)
            )
            """
        )

    def close(self) -> None:
        self._db.close()

    def __enter__(self) -> "PersistentBindingLedger":
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    @staticmethod
    def _valid_ref(pair_ref: UUID) -> bool:
        return type(pair_ref) is UUID and pair_ref.int != 0

    @staticmethod
    def _valid_credential(credential: str) -> bool:
        return type(credential) is str and _CREDENTIAL.fullmatch(credential) is not None

    @staticmethod
    def _digest(credential: str) -> bytes:
        return hashlib.sha256(credential.encode("ascii")).digest()

    def create(self, pair_ref: UUID, target: str, expires_at: datetime,
               *, credential: str | None = None, now: datetime) -> str:
        if (not self._valid_ref(pair_ref) or type(target) is not str
                or _TARGET.fullmatch(target) is None):
            return "denied"
        if credential is not None and not self._valid_credential(credential):
            return "denied"
        try:
            expires = _timestamp(expires_at)
            _timestamp(now)
        except ValueError:
            return "denied"
        if now >= expires_at:
            return "denied"
        try:
            self._db.execute("BEGIN IMMEDIATE")
            if self._db.execute("""
                SELECT 1 FROM pairing_freeze UNION ALL
                SELECT 1 FROM pair_bindings WHERE state='frozen' LIMIT 1
            """).fetchone():
                self._db.execute("ROLLBACK")
                return "denied"
            self._db.execute(
                """
                INSERT INTO pair_bindings
                    (pair_ref, target, expires_at, state, credential_digest)
                VALUES (?, ?, ?, 'pending', ?)
                """,
                (str(pair_ref), target, expires, self._digest(credential)
                 if credential is not None else None),
            )
            self._db.execute("COMMIT")
            return "pending"
        except sqlite3.IntegrityError:
            self._db.execute("ROLLBACK")
            return "denied"
        except Exception:
            self._db.execute("ROLLBACK")
            raise

    def _row(self, pair_ref: UUID):
        if not self._valid_ref(pair_ref):
            return None
        return self._db.execute(
            """
            SELECT pair_ref, target, expires_at, state, binding_ref
            FROM pair_bindings WHERE pair_ref = ?
            """,
            (str(pair_ref),),
        ).fetchone()

    @staticmethod
    def _record(row) -> BindingRecord | None:
        if row is None:
            return None
        return BindingRecord(UUID(row[0]), row[1], _datetime(row[2]), row[3],
                             UUID(row[4]) if row[4] else None)

    def lookup(self, pair_ref: UUID, *, now: datetime) -> BindingRecord | None:
        try:
            _timestamp(now)
        except ValueError:
            return None
        row = self._row(pair_ref)
        if row and row[3] in ("pending", "confirmed") and now >= _datetime(row[2]):
            self._db.execute(
                """UPDATE pair_bindings SET state='expired', credential_digest=NULL
                   WHERE pair_ref=? AND state IN ('pending','confirmed')""",
                (str(pair_ref),),
            )
            row = self._row(pair_ref)
        return self._record(row)

    def lookup_binding(self, binding_ref: UUID, *, now: datetime) -> BindingRecord | None:
        """Resolve an opaque binding marker without exposing the pair reference."""
        if not self._valid_ref(binding_ref):
            return None
        try:
            _timestamp(now)
        except ValueError:
            return None
        row = self._db.execute(
            """
            SELECT pair_ref, target, expires_at, state, binding_ref
            FROM pair_bindings
            WHERE binding_ref = ? AND state = 'bound'
            """,
            (str(binding_ref),),
        ).fetchone()
        return self._record(row)

    def decide(self, pair_ref: UUID, target: str, choice: str, *, now: datetime) -> str:
        states = {"confirm": "confirmed", "reject": "rejected", "cancel": "cancelled"}
        if type(target) is not str or type(choice) is not str or choice not in states:
            return "denied"
        try:
            _timestamp(now)
        except ValueError:
            return "denied"
        try:
            self._db.execute("BEGIN IMMEDIATE")
            row = self._row(pair_ref)
            if row is None or row[1] != target or row[3] != "pending":
                self._db.execute("ROLLBACK")
                return "denied"
            if now >= _datetime(row[2]):
                self._db.execute(
                    "UPDATE pair_bindings SET state = 'expired', credential_digest=NULL WHERE pair_ref = ?",
                    (str(pair_ref),),
                )
                self._db.execute("COMMIT")
                return "denied"
            self._db.execute(
                "UPDATE pair_bindings SET state = ? WHERE pair_ref = ? AND state = 'pending'",
                (states[choice], str(pair_ref)),
            )
            self._db.execute("COMMIT")
            return states[choice]
        except Exception:
            self._db.execute("ROLLBACK")
            raise

    def bind(self, pair_ref: UUID, credential: str, *, now: datetime) -> str:
        if not self._valid_ref(pair_ref) or not self._valid_credential(credential):
            return "denied"
        try:
            _timestamp(now)
        except ValueError:
            return "denied"
        try:
            self._db.execute("BEGIN IMMEDIATE")
            row = self._db.execute(
                """
                SELECT expires_at, state, credential_digest
                FROM pair_bindings WHERE pair_ref = ?
                """,
                (str(pair_ref),),
            ).fetchone()
            if row and row[1] == "confirmed" and now >= _datetime(row[0]):
                self._db.execute("UPDATE pair_bindings SET state='expired', credential_digest=NULL "
                                 "WHERE pair_ref=?", (str(pair_ref),))
                self._db.execute("COMMIT")
                return "denied"
            if (row is None or row[1] != "confirmed" or row[2] is None
                    or not secrets.compare_digest(
                        row[2], self._digest(credential))):
                self._db.execute("ROLLBACK")
                return "denied"
            binding_ref = str(uuid4())
            updated = self._db.execute(
                """
                UPDATE pair_bindings
                SET state = 'bound', binding_ref = ?, credential_digest = NULL
                WHERE pair_ref = ? AND state = 'confirmed'
                """,
                (binding_ref, str(pair_ref)),
            ).rowcount
            if updated != 1:
                self._db.execute("ROLLBACK")
                return "denied"
            self._db.execute("COMMIT")
            return "bound"
        except Exception:
            self._db.execute("ROLLBACK")
            raise

    def revoke(self, pair_ref: UUID) -> str:
        try:
            self._db.execute("BEGIN IMMEDIATE")
            row = self._row(pair_ref)
            if row is None or row[3] not in {"pending", "confirmed", "bound"}:
                self._db.execute("ROLLBACK")
                return "denied"
            self._db.execute(
                """
                UPDATE pair_bindings
                SET state = 'revoked', credential_digest = NULL, binding_ref = NULL
                WHERE pair_ref = ?
                """,
                (str(pair_ref),),
            )
            self._db.execute("COMMIT")
            return "revoked"
        except Exception:
            self._db.execute("ROLLBACK")
            raise

    def freeze(self) -> str:
        try:
            self._db.execute("BEGIN IMMEDIATE")
            self._db.execute("INSERT OR IGNORE INTO pairing_freeze VALUES (1)")
            self._db.execute(
                """
                UPDATE pair_bindings
                SET state = 'frozen', credential_digest = NULL, binding_ref = NULL
                WHERE state IN ('pending', 'confirmed', 'bound')
                """
            )
            self._db.execute("COMMIT")
            return "frozen"
        except Exception:
            self._db.execute("ROLLBACK")
            raise
