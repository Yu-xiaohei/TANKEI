"""Out-of-band first owner and opt-in host custody for the isolated Core."""

import base64
import hmac
import json
import math
import re
import secrets
from collections.abc import Callable
from dataclasses import dataclass, field
from threading import Lock
from time import monotonic
from uuid import UUID

import pyotp
from argon2 import PasswordHasher, Type, extract_parameters

from .config import APP, MIGRATOR, Config
from .database import DatabaseError, _history, _transaction, check_ready, transaction
from .device_enrollment import _KEY, _digest, _matches
from .device_login import DeviceOwnerLogin, authenticator_step
from .device_pnvs import PnvsSms


@dataclass(frozen=True, slots=True)
class RegisteredOwner:
    owner_id: UUID
    login: DeviceOwnerLogin = field(repr=False)
    sms_route: bytes | None = field(repr=False)


@dataclass(frozen=True, slots=True, repr=False)
class OwnerMaterial:
    """Trusted host only. Never return this from a route or serialize it for logging."""

    owner_id: UUID
    authority: str
    password_hash: str
    seed: str

    def valid(self) -> bool:
        if (type(self.owner_id) is not UUID or not self.owner_id.int or not _matches(_KEY, self.authority)
                or type(self.seed) is not str or not re.fullmatch("[A-Z2-7]{32}", self.seed)
                or type(self.password_hash) is not str or len(self.password_hash) > 256
                or not self.password_hash.isascii()):
            return False
        try:
            params = extract_parameters(self.password_hash)
            # extract_parameters infers sizes from text lengths without decoding the PHC fields.
            for text in self.password_hash.rsplit("$", 2)[1:]:
                raw = base64.b64decode(text + "=" * (-len(text) % 4), validate=True)
                if base64.b64encode(raw).decode("ascii").rstrip("=") != text:
                    return False
        except ValueError:
            return False
        return params.type is Type.ID and params.salt_len >= 16 and params.hash_len >= 32

    def digest(self, route: bytes | None) -> bytes:
        fields = ["owner-resume-v1", self.owner_id.hex, self.password_hash, self.seed,
                  route.hex() if route is not None else None]
        data = json.dumps(fields, separators=(",", ":")).encode("ascii")
        return hmac.digest(self.authority.encode("ascii"), data, "sha256")


def resume_owner(app: Config, owner_id: UUID, *, load: Callable[[UUID], OwnerMaterial | None],
                 deliver=None, pnvs=None) -> RegisteredOwner | None:
    """Reopen an existing issuer without issuing a session, SMS or permission."""
    if app.user != APP or type(owner_id) is not UUID or owner_id.int == 0:
        return None
    if not ((pnvs is None and callable(deliver)) or (deliver is None and isinstance(pnvs, PnvsSms))):
        return None
    check_ready(app)
    try:
        record = load(owner_id)
    except Exception:
        # Provider diagnostics can include material. No fallback to enrollment or another store.
        return None
    if type(record) is not OwnerMaterial or not record.valid() or record.owner_id != owner_id:
        return None
    route = pnvs.route(record.authority.encode("ascii")) if pnvs is not None else None
    with transaction(app, read_only=True) as db:
        accepted = db.execute("SELECT tankei.can_resume_owner(%s,%s,%s)",
                              (owner_id, _digest(record.authority), record.digest(route))).fetchone()[0]
    if not accepted:
        return None
    login = DeviceOwnerLogin(app, authority=record.authority, password_hash=record.password_hash,
                             seed=record.seed, deliver=deliver, pnvs=pnvs)
    return RegisteredOwner(owner_id, login, route)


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

    def confirm(self, operator: Config, app: Config, code: str, *, deliver=None, pnvs=None,
                retain: Callable[[OwnerMaterial], bool] | None = None) -> RegisteredOwner | None:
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
            record = OwnerMaterial(owner, authority, password_hash, authenticator.secret)
            db.execute("""
                INSERT INTO tankei.device_issuers(owner_id, digest, last_step, resume_digest)
                VALUES (%s, %s, %s, %s)
            """, (owner, _digest(authority), step, record.digest(route) if retain is not None else None))
            if retain is not None:
                # Local, bounded acknowledgement only. An orphan without the committed row cannot be used.
                try:
                    saved = retain(record)
                except Exception:
                    saved = False
                if saved is not True or monotonic() >= self._deadline:
                    raise DatabaseError
        return RegisteredOwner(owner, login, route)
