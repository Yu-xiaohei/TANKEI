"""A-11 isolated enrollment. Owner and device credentials are never interchangeable."""

import base64
import hashlib
import re
import secrets
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

from .config import Config
from .database import transaction
from .device_report import MAX_COUNTER


_QR_PREFIX = "TANKEI:1:"
_CODE = re.compile(r"[A-Z2-7]{32}")
_MANUAL = re.compile(r"[A-Z2-7]{4}(?:-[A-Z2-7]{4}){7}")
_KEY = re.compile(r"[a-zA-Z0-9_-]{43}")
_DEVICE = re.compile(r"device-[a-z0-9]{1,32}")
_FINGERPRINT = re.compile(r"[0-9a-f]{64}")


def _matches(pattern, value):
    return type(value) is str and pattern.fullmatch(value) is not None


def _valid(ref):
    return type(ref) is UUID and ref.int != 0


def _digest(value):
    return hashlib.sha256(value.encode("ascii")).digest()


@dataclass(frozen=True)
class Invitation:
    pair_ref: UUID
    expires_at: datetime
    code: str = field(repr=False)
    qr: str = field(repr=False)


@dataclass(frozen=True)
class PairingView:
    state: str
    device_id: str | None
    fingerprint: str | None
    expires_at: datetime | None
    binding_ref: UUID | None = field(repr=False)


class DeviceEnrollment:
    """One operation per Core transaction. Only a trusted issuer can create sessions."""

    def __init__(self, config: Config):
        self.config = config

    def _manage(self, session, ref, operation, *, code=None, device=None, fingerprint=None):
        if not _matches(_KEY, session) or (operation != "freeze" and not _valid(ref)):
            return None
        with transaction(self.config) as conn:
            row = conn.execute("""
                SELECT * FROM tankei.manage_device(%s, %s, %s, %s, %s, %s)
            """, (_digest(session), ref, operation, device, fingerprint, code)).fetchone()
            if row is None:
                return None
            return PairingView(row[0], row[1], row[2].hex() if row[2] else None, row[3], row[4])

    def _action(self, session, ref, operation, **fields):
        view = self._manage(session, ref, operation, **fields)
        return view.state if view else "denied"

    def invite(self, session, ref) -> Invitation | None:
        code = base64.b32encode(secrets.token_bytes(20)).decode("ascii")
        view = self._manage(session, ref, "invite", code=_digest(code))
        if not view:
            return None
        grouped = "-".join(code[i:i + 4] for i in range(0, len(code), 4))
        return Invitation(ref, view.expires_at, grouped, _QR_PREFIX + code)

    def lookup(self, session, ref) -> PairingView | None:
        return self._manage(session, ref, "lookup")

    def decide(self, session, ref, choice, device, fingerprint) -> str:
        if (choice not in ("confirm", "reject") or not _matches(_DEVICE, device)
                or not _matches(_FINGERPRINT, fingerprint)):
            return "denied"
        return self._action(session, ref, choice, device=device, fingerprint=bytes.fromhex(fingerprint))

    def cancel(self, session, ref) -> str:
        return self._action(session, ref, "cancel")

    def stop(self, session, ref) -> str:
        return self._action(session, ref, "stop")

    def revoke(self, session, ref) -> str:
        return self._action(session, ref, "revoke")

    def freeze(self, session) -> str:
        return self._action(session, None, "freeze")

    def _exchange(self, operation, ref, device, credential, code=None, counter=None) -> UUID | None:
        if not _matches(_DEVICE, device) or (operation != "claim" and not _valid(ref)):
            return None
        if operation in ("open", "current"):
            if (type(counter) is not int or not 1 <= counter <= MAX_COUNTER
                    or type(credential) is not bytes or len(credential) != 32):
                return None
            key = credential
        elif operation == "report":
            if not _matches(_FINGERPRINT, credential):
                return None
            key = bytes.fromhex(credential)
        else:
            if not _matches(_KEY, credential):
                return None
            key = _digest(credential)
        with transaction(self.config) as conn:
            return conn.execute("SELECT tankei.device_exchange(%s,%s,%s,%s,%s,%s)",
                                (operation, ref, device, key, code, counter)).fetchone()[0]

    def claim(self, code, device, secret) -> UUID | None:
        if _matches(_MANUAL, code):
            value = code.replace("-", "")
        elif type(code) is str and code.startswith(_QR_PREFIX) and _matches(_CODE, code[len(_QR_PREFIX):]):
            value = code[len(_QR_PREFIX):]
        else:
            return None
        return self._exchange("claim", None, device, secret, _digest(value))

    def claim_status(self, device, secret) -> tuple[str, UUID] | None:
        """The original key identifies a unique claim even if its reply never arrived."""
        if not _matches(_DEVICE, device) or not _matches(_KEY, secret):
            return None
        with transaction(self.config) as conn:
            return conn.execute("SELECT * FROM tankei.device_claim_status(%s,%s)",
                                (device, _digest(secret))).fetchone()

    def bind(self, ref, device, secret) -> UUID | None:
        return self._exchange("bind", ref, device, secret)

    def resolve(self, ref, device, secret) -> UUID | None:
        """Read the original outcome after a lost reply; never submit the claim again."""
        return self._exchange("resolve", ref, device, secret)

    def acknowledge(self, binding_ref, device, secret) -> str:
        result = self._exchange("ack", binding_ref, device, secret)
        return "stopped" if result else "denied"

    def stop_pending(self, binding_ref, device, secret) -> bool:
        return self._exchange("pending_stop", binding_ref, device, secret) is not None

    def _stop_receipt(self, pair, device, secret, *, confirm):
        if not _valid(pair) or not _matches(_DEVICE, device) or not _matches(_KEY, secret):
            return "denied"
        with transaction(self.config) as conn:
            row = conn.execute("SELECT tankei.device_stop(%s,%s,%s,%s)",
                               (pair, device, _digest(secret), confirm)).fetchone()
            return row[0] or "denied"

    def inspect_stop(self, pair, device, secret):
        return self._stop_receipt(pair, device, secret, confirm=False)

    def confirm_local_stop(self, pair, device, secret):
        return self._stop_receipt(pair, device, secret, confirm=True)

    def admit_stream(self, binding_ref, device, digest, generation, *, opening: bool) -> bool:
        """Called only by the stream verifier; a public fingerprint cannot advance a generation."""
        return self._exchange("open" if opening else "current", binding_ref, device, digest,
                              counter=generation) is not None

    def can_report(self, binding_ref, device, fingerprint) -> bool:
        """Authorization check only, after device proof has been verified independently."""
        return self._exchange("report", binding_ref, device, fingerprint) is not None
