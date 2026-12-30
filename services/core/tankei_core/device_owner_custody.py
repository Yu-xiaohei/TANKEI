"""Out-of-band A-11 custody. No HTTP entry, default key, account creation or unfreeze."""

import json
import re
import secrets
from dataclasses import dataclass, field, replace
from pathlib import Path
from uuid import UUID

from .config import APP, MIGRATOR, Config
from .database import DatabaseError, _history, _transaction, transaction
from .device_enrollment import _digest
from .device_owner_keys import OwnerKey, load_owner_keys, valid_name
from .device_owner_setup import OwnerMaterial, RegisteredOwner, resume_owner
from .device_owner_store import OwnerStore
from .device_pnvs import PnvsSms


@dataclass(frozen=True, slots=True, repr=False)
class Receipt:
    """Keep in an independent operator inventory, not alongside the sealed file."""

    owner_id: UUID
    credential: str
    sha256: str

    def __post_init__(self):
        if (type(self.owner_id) is not UUID or not self.owner_id.int or not valid_name(self.credential)
                or type(self.sha256) is not str or not re.fullmatch("[0-9a-f]{64}", self.sha256)):
            raise ValueError("invalid custody receipt")

    def encode(self) -> bytes:
        fields = ["tankei-custody-v1", self.owner_id.hex, self.credential, self.sha256]
        return json.dumps(fields, separators=(",", ":")).encode("ascii")

    @classmethod
    def decode(cls, data: bytes) -> "Receipt":
        if type(data) is bytes and 0 < len(data) <= 256:
            try:
                fields = json.loads(data.decode("ascii"))
                if type(fields) is list and len(fields) == 4 and all(type(f) is str for f in fields):
                    result = cls(UUID(hex=fields[1]), fields[2], fields[3])
                    if result.encode() == data:
                        return result
            except ValueError:
                pass
        raise ValueError("invalid custody receipt")


@dataclass(frozen=True, slots=True, repr=False)
class OwnerSlot:
    directory: Path
    key: OwnerKey
    _store: OwnerStore = field(init=False, compare=False)

    def __post_init__(self):
        store = OwnerStore(self.directory, self.key.secret, recovery=self.key.recovery)
        object.__setattr__(self, "_store", store)

    def retain(self, record: OwnerMaterial) -> bool:
        """Initial enrollment can only target an operational slot."""
        return not self.key.recovery and self._store.retain(record)

    def _read(self, owner_id: UUID):
        copy = self._store.inspect(owner_id)
        if copy is None:
            return None
        return copy[0], Receipt(owner_id, self.key.name, copy[1])

    def _pinned(self, expected: Receipt) -> OwnerMaterial | None:
        if type(expected) is not Receipt or expected.credential != self.key.name:
            return None
        result = self._read(expected.owner_id)
        return result[0] if result and result[1] == expected else None


def _binding(record, pnvs):
    route = pnvs.route(record.authority.encode("ascii")) if pnvs is not None else None
    return _digest(record.authority), record.digest(route)


def _current(app, record, pnvs):
    with transaction(app, read_only=True) as db:
        return db.execute("SELECT tankei.can_resume_owner(%s,%s,%s)",
                          (record.owner_id, *_binding(record, pnvs))).fetchone()[0]


def verify_copy(app: Config, owner_id: UUID, slot: OwnerSlot, *, pnvs: PnvsSms | None = None) -> Receipt | None:
    """Reconcile a known slot with the authoritative database, also after an uncertain commit."""
    result = slot._read(owner_id)
    return result[1] if result and _current(app, result[0], pnvs) else None


def open_owner(app: Config, expected: Receipt, slot: OwnerSlot, *, deliver=None, pnvs=None) -> RegisteredOwner | None:
    if slot.key.recovery or type(expected) is not Receipt:
        return None
    return resume_owner(app, expected.owner_id, load=lambda _: slot._pinned(expected), deliver=deliver, pnvs=pnvs)


def open_host_owner(app: Config, expected: Receipt, directory: Path, *,
                    deliver=None, pnvs=None, system_unit: str | None = None) -> RegisteredOwner | None:
    """Single runtime credential from the service manager; never scan other generations."""
    if type(expected) is not Receipt or not expected.credential.startswith("tankei-owner-"):
        return None
    try:
        if system_unit is None:
            key, = load_owner_keys(expected.credential)
        else:
            key, = load_owner_keys(expected.credential, system_unit=system_unit)
        slot = OwnerSlot(directory, key)
    except (OSError, ValueError, RuntimeError):
        return None
    return open_owner(app, expected, slot, deliver=deliver, pnvs=pnvs)


def _separate(*targets, source=None):
    slots = (source, *targets) if source else targets
    if len({s.key.name for s in slots}) != len(slots) or len({s.key.secret for s in slots}) != len(slots):
        return False
    try:
        for i, slot in enumerate(slots):
            path = slot.directory
            if any(path.samefile(s.directory) or path in s.directory.parents or s.directory in path.parents
                   for s in slots[:i]):
                return False
        return all(not any(slot.directory.iterdir()) for slot in targets)
    except OSError:
        return False


def _stage_pair(record, runtime, backup, *, source=None):
    if runtime.key.recovery or not backup.key.recovery or not _separate(runtime, backup, source=source):
        return None
    if not runtime.retain(record) or not backup._store.retain(record):
        return None
    live, cold = runtime._read(record.owner_id), backup._read(record.owner_id)
    if not live or not cold or live[0] != record or cold[0] != record:
        return None
    return live[1], cold[1]


def retain_pair(record: OwnerMaterial, runtime: OwnerSlot, backup: OwnerSlot) -> bool:
    """One explicit OwnerSetup.confirm callback for an out-of-band first enrollment."""
    return _stage_pair(record, runtime, backup) is not None


def backup_owner(app: Config, expected: Receipt, source: OwnerSlot, backup: OwnerSlot, *,
                 pnvs: PnvsSms | None = None) -> Receipt | None:
    """Create one independent, recovery-only copy. No database write privileges needed."""
    if source.key.recovery or not backup.key.recovery or not _separate(backup, source=source):
        return None
    record = source._pinned(expected)
    if not record or not _current(app, record, pnvs) or not backup._store.retain(record):
        return None
    return verify_copy(app, record.owner_id, backup, pnvs=pnvs)


def replace_owner_keys(operator: Config, app: Config, expected: Receipt, source: OwnerSlot,
                       runtime: OwnerSlot, backup: OwnerSlot, *,
                       pnvs: PnvsSms | None = None) -> tuple[Receipt, Receipt] | None:
    """Rotate from the live slot or restore from the vault. Both retire the old issuer."""
    if operator.user != MIGRATOR or app.user != APP or operator.port != app.port:
        raise DatabaseError
    original = source._pinned(expected)
    if not original or not _current(app, original, pnvs):
        return None

    # Stage outside the transaction. Neither orphan can authenticate before the DB switch.
    successor = replace(original, authority=secrets.token_urlsafe(32))
    owner = original.owner_id
    receipts = _stage_pair(successor, runtime, backup, source=source)
    if not receipts:
        return None

    with _transaction(operator, migration=True) as db:
        db.execute("SELECT pg_advisory_xact_lock_shared(873201, 3)")
        _history(db, ready=True)
        # Recheck after staging and serialize with login, freeze and any competing replacement.
        if not db.execute("""
            SELECT 1 FROM tankei.device_issuers i JOIN tankei.device_owners o USING (owner_id)
            WHERE i.owner_id=%s AND i.digest=%s AND i.resume_digest=%s AND NOT i.revoked AND NOT o.frozen
            FOR UPDATE OF o, i
        """, (owner, *_binding(original, pnvs))).fetchone():
            return None
        if runtime._pinned(receipts[0]) != successor or backup._pinned(receipts[1]) != successor:
            return None
        issuer, material = _binding(successor, pnvs)
        db.execute("UPDATE tankei.device_issuers SET digest=%s, resume_digest=%s WHERE owner_id=%s",
                   (issuer, material, owner))
        db.execute("UPDATE tankei.device_sessions SET revoked=true WHERE owner_id=%s AND NOT revoked", (owner,))
        db.execute("DELETE FROM tankei.device_challenges WHERE owner_id=%s", (owner,))
        db.execute("UPDATE tankei.device_sms_permits SET remaining=0 WHERE owner_id=%s", (owner,))
        db.execute("""UPDATE tankei.device_pairings SET state='cancelled', code_hash=NULL
                      WHERE owner_id=%s AND state IN ('issued','pending','confirmed')""", (owner,))
        db.execute("""UPDATE tankei.device_pairings SET state='stop_requested', stop_requested_at=clock_timestamp()
                      WHERE owner_id=%s AND state='bound'""", (owner,))
        # A successful statement can affect zero rows. Check the actual state before commit.
        if not db.execute("""
            SELECT tankei.can_resume_owner(%(owner)s, %(issuer)s, %(material)s)
                AND NOT EXISTS (SELECT FROM tankei.device_sessions WHERE owner_id=%(owner)s AND NOT revoked)
                AND NOT EXISTS (SELECT FROM tankei.device_challenges WHERE owner_id=%(owner)s)
                AND NOT EXISTS (SELECT FROM tankei.device_sms_permits WHERE owner_id=%(owner)s AND remaining<>0)
                AND NOT EXISTS (SELECT FROM tankei.device_pairings WHERE owner_id=%(owner)s
                                AND state IN ('issued','pending','confirmed','bound'))
        """, {"owner": owner, "issuer": issuer, "material": material}).fetchone()[0]:
            raise DatabaseError
    return receipts
