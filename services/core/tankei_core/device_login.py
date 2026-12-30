"""Opt-in single-owner lab issuer. Test credentials and delivery are supplied out of band."""

import hmac
import re
import secrets
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from uuid import UUID

import pyotp
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

from .database import transaction
from .device_enrollment import _KEY, _digest, _matches
from .device_pnvs import PnvsSms

_CODE = re.compile(r"[0-9]{6}")


def authenticator_step(authenticator: pyotp.TOTP, code: str, checked_at: datetime) -> int | None:
    """Match the current or preceding interval, never a future one. Issuance enforces replay limits."""
    if not _matches(_CODE, code) or checked_at.utcoffset() is None:
        return None
    for stamp in (checked_at, checked_at - timedelta(seconds=authenticator.interval)):
        if authenticator.verify(code, for_time=stamp):
            return authenticator.timecode(stamp)
    return None


@dataclass(frozen=True)
class Ticket:
    key: str = field(repr=False)
    client: str
    expires_at: datetime


class DeviceOwnerLogin:
    def __init__(self, config, *, authority, password_hash, seed, deliver=None, pnvs=None):
        if (not _matches(_KEY, authority)
                or not ((pnvs is None and callable(deliver))
                        or (deliver is None and isinstance(pnvs, PnvsSms)))):
            raise ValueError("invalid issuer")
        self._config = config
        self._authority = authority.encode("ascii")
        self._password_hash = password_hash
        self._passwords = PasswordHasher()
        self._authenticator = pyotp.TOTP(seed)
        self._deliver = deliver
        self._pnvs = pnvs

    def _exchange(self, conn, operation, challenge=None, client=None, verifier=None, session=None, step=None):
        return conn.execute(
            "SELECT * FROM tankei.device_login(%s,%s,%s,%s,%s,%s,%s)",
            (operation, self._authority, challenge, client, verifier, session, step),
        ).fetchone()

    def _sms_verifier(self, digest, sms):
        return hmac.digest(self._authority, b"sms-v1:" + digest + sms.encode("ascii"), "sha256")

    def _verify_password(self, password):
        try:
            return self._passwords.verify(self._password_hash, password)
        except (InvalidHashError, VerificationError):
            return False

    @staticmethod
    def _valid_request(client, password):
        if client not in ("web", "app") or type(password) is not str or not password:
            return False
        try:
            return len(password.encode("utf-8")) <= 1024
        except UnicodeError:
            return False

    def begin(self, client, password) -> Ticket | None:
        if not self._valid_request(client, password):
            return None
        challenge, sms = secrets.token_urlsafe(32), f"{secrets.randbelow(1_000_000):06d}"
        digest = _digest(challenge)
        with transaction(self._config) as conn:
            if not self._exchange(conn, "reserve", digest, client, self._sms_verifier(digest, sms)):
                return None
        # Persist the attempt limit before expensive verification. No locks across delivery.
        if not self._verify_password(password):
            return None
        try:
            sent = (self._pnvs.deliver(self._config, self._authority, digest, sms)
                    if self._pnvs is not None else self._deliver(sms))
            if sent is not True:
                return None
        except Exception:
            return None
        with transaction(self._config) as conn:
            row = self._exchange(conn, "delivered", digest)
            return Ticket(challenge, row[0], row[1]) if row else None

    def finish(self, key, sms, totp, *, client=None) -> Ticket | None:
        if not _matches(_KEY, key):
            return None
        digest = _digest(key)
        with transaction(self._config) as conn:
            attempt = self._exchange(conn, "attempt", digest)
            if (not attempt or (client is not None and client != attempt[0])
                    or not _matches(_CODE, sms)):
                return None
            verifier = self._sms_verifier(digest, sms)
            if not hmac.compare_digest(verifier, attempt[3]):
                return None
            step = authenticator_step(self._authenticator, totp, attempt[2])
            if step is None:
                return None
            session = secrets.token_urlsafe(32)
            row = self._exchange(conn, "issue", digest, verifier=verifier,
                                 session=_digest(session), step=step)
            return Ticket(session, row[0], row[1]) if row else None

    def reenter(self, session, client, password) -> Ticket | None:
        if not _matches(_KEY, session) or not self._valid_request(client, password):
            return None
        digest = _digest(session)
        with transaction(self._config) as conn:
            if not self._exchange(conn, "reentry", client=client, session=digest):
                return None
        if not self._verify_password(password):
            return None
        # Recheck the original grant inside the same transaction that revokes it and issues its successor.
        new = secrets.token_urlsafe(32)
        with transaction(self._config) as conn:
            row = self._exchange(conn, "rotate", _digest(new), client, session=digest)
            return Ticket(new, row[0], row[1]) if row else None

    def status(self, session, client):
        if not _matches(_KEY, session) or client not in ("app", "web"):
            return None
        with transaction(self._config) as conn:
            row = self._exchange(conn, "status", client=client, session=_digest(session))
            if not row:
                return None
            return {"expires_at": row[1].isoformat(),
                    "pair_ref": str(UUID(bytes=row[3])) if row[3] else None}

    def logout(self, session) -> bool:
        if not _matches(_KEY, session):
            return False
        with transaction(self._config) as conn:
            return self._exchange(conn, "logout", session=_digest(session)) is not None
