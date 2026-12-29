"""A-11 isolated trusted-device identity rehearsal.

This module uses a device-specific secret digest plus HMAC as the smallest
dependency-free proof of possession. It is intentionally not a production
public-key implementation; the API keeps version, expiry, revocation and
replay boundaries explicit so it can be replaced by Ed25519 later.
"""

import hashlib
import hmac
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from threading import Lock


_DEVICE_ID = re.compile(r"device-[a-z0-9]{1,32}\Z")
_SECRET = re.compile(r"[A-Za-z0-9_-]{43}\Z")
_NONCE = re.compile(r"[A-Za-z0-9_-]{16,128}\Z")
_SIGNATURE = re.compile(r"[0-9a-f]{64}\Z")


@dataclass(frozen=True)
class DeviceIdentity:
    device_id: str
    version: int
    fingerprint: str


@dataclass
class _Record:
    version: int
    key_digest: bytes
    expires_at: datetime
    fingerprint: str
    revoked: bool = False
    nonces: set[str] | None = None


class DeviceIdentityRegistry:
    """Process-local identity registry with one active version per device."""

    def __init__(self, *, now: Callable[[], datetime]):
        self._now = now
        self._lock = Lock()
        self._records: dict[str, _Record] = {}
        self._issued: set[str] = set()
        self._frozen = False

    @staticmethod
    def canonical(device_id: str, version: int, nonce: str) -> bytes:
        return f"{device_id}|{version}|{nonce}".encode("utf-8")

    @staticmethod
    def _valid_device(device_id: str) -> bool:
        return type(device_id) is str and _DEVICE_ID.fullmatch(device_id) is not None

    @staticmethod
    def _valid_secret(secret: str) -> bool:
        return type(secret) is str and _SECRET.fullmatch(secret) is not None

    @staticmethod
    def _valid_version(version: int) -> bool:
        return type(version) is int and version >= 1

    @staticmethod
    def _valid_nonce(nonce: str) -> bool:
        return type(nonce) is str and _NONCE.fullmatch(nonce) is not None

    @staticmethod
    def _time_value(now: Callable[[], datetime]) -> datetime | None:
        try:
            value = now()
        except Exception:
            return None
        return value if type(value) is datetime and value.tzinfo is UTC else None

    def register(self, device_id: str, secret: str, version: int, expires_at: datetime) -> str:
        """Register or rotate the active identity version without retaining the secret."""
        if (not self._valid_device(device_id) or not self._valid_secret(secret)
                or not self._valid_version(version)
                or type(expires_at) is not datetime or expires_at.tzinfo is not UTC):
            return "denied"
        now = self._time_value(self._now)
        if now is None or now >= expires_at:
            return "denied"
        key_digest = hashlib.sha256(secret.encode("utf-8")).digest()
        fingerprint = hashlib.sha256(key_digest).hexdigest()
        with self._lock:
            if self._frozen:
                return "denied"
            current = self._records.get(device_id)
            if current is not None and version <= current.version:
                return "duplicate" if version == current.version else "stale"
            if fingerprint in self._issued:
                return "denied"
            self._issued.add(fingerprint)
            self._records[device_id] = _Record(
                version, key_digest, expires_at, fingerprint, nonces=set()
            )
            return "registered"

    def authenticate(self, device_id: str, version: int, nonce: str, signature: str) -> DeviceIdentity | str:
        return self._verify(device_id, version, nonce, signature, match_version=True)

    def authenticate_stream(self, device_id: str, generation: int, nonce: str,
                            signature: str) -> DeviceIdentity | str:
        """A reconnect signs its connection counter with the current identity, not a new key."""
        return self._verify(device_id, generation, nonce, signature, match_version=False)

    def _verify(self, device_id, counter, nonce, signature, *, match_version):
        if (not self._valid_device(device_id) or not self._valid_version(counter)
                or not self._valid_nonce(nonce)
                or type(signature) is not str or _SIGNATURE.fullmatch(signature) is None):
            return "denied"
        with self._lock:
            if self._frozen:
                return "denied"
            record = self._records.get(device_id)
            if record is None or record.revoked:
                return "denied"
            if match_version and counter != record.version:
                return "stale" if counter < record.version else "denied"
            now = self._time_value(self._now)
            if now is None:
                return "unavailable"
            if now >= record.expires_at:
                return "expired"
            expected = hmac.new(
                record.key_digest, self.canonical(device_id, counter, nonce), hashlib.sha256
            ).hexdigest()
            if not hmac.compare_digest(expected, signature):
                return "denied"
            if nonce in (record.nonces or set()):
                return "replay"
            record.nonces.add(nonce)
            return DeviceIdentity(device_id, record.version, record.fingerprint)

    def active(self, proof: DeviceIdentity) -> bool:
        with self._lock:
            record = self._records.get(proof.device_id)
            now = self._time_value(self._now)
            return (not self._frozen and record is not None and not record.revoked
                    and record.version == proof.version and record.fingerprint == proof.fingerprint
                    and now is not None and now < record.expires_at)

    def fingerprint(self, device_id: str, version: int | None = None) -> str | None:
        with self._lock:
            record = self._records.get(device_id)
            if record is None or record.revoked or (version is not None and version != record.version):
                return None
            return record.fingerprint

    def revoke(self, device_id: str, *, version: int | None = None) -> str:
        with self._lock:
            record = self._records.get(device_id)
            if record is None or (version is not None and version != record.version):
                return "denied"
            record.revoked = True
            record.nonces.clear()
            return "revoked"

    def freeze(self) -> str:
        with self._lock:
            self._frozen = True
            for record in self._records.values():
                record.revoked = True
                record.nonces.clear()
            return "frozen"
