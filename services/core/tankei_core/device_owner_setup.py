"""Out-of-band first owner for a disposable Core. No endpoint, persisted factors or SMS grant."""

import hmac
import math
import secrets
from dataclasses import dataclass, field
from threading import Lock
from time import monotonic
from uuid import UUID

import pyotp
from argon2 import PasswordHasher

from .config import APP, MIGRATOR, Config
from .database import DatabaseError, _history, _transaction, check_ready
from .device_enrollment import _digest
from .device_login import DeviceOwnerLogin, authenticator_step


@dataclass(frozen=True, slots=True)
class RegisteredOwner:
    owner_id: UUID
    login: DeviceOwnerLogin = field(repr=False)
    sms_route: bytes | None = field(repr=False)


class OwnerSetup:
    """One short-lived enrollment attempt. An existing owner needs separate recovery."""

    def __init__(self, password: str, repeat: str):
        if (type(password) is not str or type(repeat) is not str
                or len(password) > 128 or len(repeat) > 128 or len(password.strip()) < 12
                or not password.isprintable() or not repeat.isprintable()
                or not hmac.compare_digest(password.encode(), repeat.encode())):
            raise ValueError("invalid setup password")
        self._lock = Lock()
        self._pending = (PasswordHasher().hash(password), pyotp.TOTP(pyotp.random_base32()))
        self._label = "Setup-" + secrets.token_hex(3).upper()
        self._deadline = monotonic() + 300

    @property
    def label(self) -> str:
        return self._label

    def seconds_left(self) -> int:
        with self._lock:
            return max(0, math.ceil(self._deadline - monotonic())) if self._pending is not None else 0

    def uri(self) -> str | None:
        with self._lock:
            if monotonic() >= self._deadline:
                self._pending = None
            if self._pending is not None:
                return self._pending[1].provisioning_uri(self._label, issuer_name="TANKEI Lab")
            return None

    def close(self):
        with self._lock:
            self._pending = None

    def confirm(self, operator: Config, app: Config, code: str, *, deliver=None, pnvs=None) -> RegisteredOwner | None:
        # Consume the attempt before any I/O. A lost commit acknowledgement must not allow replay.
        with self._lock:
            pending, self._pending = self._pending, None
        if pending is None or monotonic() >= self._deadline:
            return None
        if operator.user != MIGRATOR or app.user != APP or operator.port != app.port:
            raise DatabaseError
        check_ready(app)
        password_hash, authenticator = pending
        authority = secrets.token_urlsafe(32)
        login = DeviceOwnerLogin(app, authority=authority, password_hash=password_hash,
                                 seed=authenticator.secret, deliver=deliver, pnvs=pnvs)
        route = pnvs.route(authority.encode("ascii")) if pnvs is not None else None
        with _transaction(operator, migration=True) as db:
            db.execute("SELECT pg_advisory_xact_lock_shared(873201, 3)")
            _history(db, ready=True)
            # Also serialize independent operators when there isn't a row to lock yet.
            db.execute("LOCK TABLE tankei.device_owners IN SHARE ROW EXCLUSIVE MODE")
            if db.execute("SELECT 1 FROM tankei.device_owners LIMIT 1").fetchone():
                return None
            stamp = db.execute("SELECT clock_timestamp()").fetchone()[0]
            step = authenticator_step(authenticator, code, stamp)
            if step is None or monotonic() >= self._deadline:
                return None
            owner = db.execute("INSERT INTO tankei.device_owners DEFAULT VALUES RETURNING owner_id").fetchone()[0]
            db.execute("""
                INSERT INTO tankei.device_issuers(owner_id, digest, last_step) VALUES (%s, %s, %s)
            """, (owner, _digest(authority), step))
        return RegisteredOwner(owner, login, route)
