"""Single-write encrypted custody for an explicitly provisioned, private lab directory."""

import base64
import hashlib
import json
import os
import stat
from pathlib import Path
from uuid import UUID

from cryptography.fernet import Fernet, InvalidToken

from .device_owner_setup import OwnerMaterial

_LIMIT = 2048


class OwnerStore:
    """The trusted host supplies a separate key. There is no default directory or key."""

    def __init__(self, directory: Path, key: bytes, *, recovery: bool = False):
        if (type(key) is not bytes or len(key) != 32 or not isinstance(directory, Path) or not directory.is_absolute()
                or not directory.is_dir() or directory.resolve() != directory or type(recovery) is not bool):
            raise ValueError("invalid owner store")
        self._format = "tankei-owner-recovery-v1" if recovery else "tankei-owner-v1"
        self._directory = directory
        self._root = directory.lstat()
        if not self._same_directory():
            raise ValueError("invalid owner store")
        self._cipher = Fernet(base64.urlsafe_b64encode(key))

    def _same_directory(self) -> bool:
        try:
            info = self._directory.lstat()
            return (stat.S_ISDIR(info.st_mode) and os.path.samestat(info, self._root)
                    and (os.name != "posix" or not info.st_mode & 0o077))
        except OSError:
            return False

    def retain(self, record: OwnerMaterial) -> bool:
        if type(record) is not OwnerMaterial or not record.valid() or not self._same_directory():
            return False
        body = [self._format, record.owner_id.hex, record.authority, record.password_hash, record.seed]
        token = self._cipher.encrypt(json.dumps(body, separators=(",", ":")).encode("ascii"))
        if len(token) > _LIMIT:
            return False
        path = self._directory / (record.owner_id.hex + ".sealed")
        try:
            # Never replace an existing record, even after an ambiguous write.
            with open(path, "xb", opener=_private_file) as stream:
                stream.write(token)
                stream.flush()
                os.fsync(stream.fileno())
            if os.name == "posix":
                fd = os.open(self._directory, os.O_RDONLY | os.O_DIRECTORY)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
        except OSError:
            return False
        return self.load(record.owner_id) == record

    def load(self, owner_id: UUID) -> OwnerMaterial | None:
        snapshot = self.inspect(owner_id)
        return snapshot[0] if snapshot else None

    def inspect(self, owner_id: UUID) -> tuple[OwnerMaterial, str] | None:
        """Identify the exact authenticated bytes, never a separately reopened path."""
        if type(owner_id) is not UUID or not owner_id.int or not self._same_directory():
            return None
        path = self._directory / (owner_id.hex + ".sealed")
        try:
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size > _LIMIT:
                return None
            with path.open("rb") as stream:
                if not os.path.samestat(info, os.fstat(stream.fileno())):
                    return None
                token = stream.read(_LIMIT + 1)
            if len(token) != info.st_size:
                return None
            if base64.urlsafe_b64encode(base64.urlsafe_b64decode(token)) != token:
                return None
            fields = json.loads(self._cipher.decrypt(token))
        except (OSError, ValueError, InvalidToken):
            return None
        if (type(fields) is not list or len(fields) != 5 or fields[:2] != [self._format, owner_id.hex]
                or not all(type(value) is str for value in fields[2:])):
            return None
        record = OwnerMaterial(owner_id, *fields[2:])
        return (record, hashlib.sha256(token).hexdigest()) if record.valid() else None


def _private_file(path, flags):
    return os.open(path, flags, 0o600)
