"""Fixed-name credential slots. Only the systemd unit directory is read, never key text in env."""

import os
import re
import stat
import struct
import sys
from dataclasses import dataclass, field
from pathlib import Path

_NAME = re.compile(r"tankei-(owner|recovery)-[ab]\.key")
_UNIT = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,199}\.service")
_ERROR = "owner credentials unavailable"


def valid_name(name: str) -> bool:
    return type(name) is str and _NAME.fullmatch(name) is not None


@dataclass(frozen=True, slots=True)
class OwnerKey:
    name: str
    secret: bytes = field(repr=False)

    def __post_init__(self):
        if (not valid_name(self.name)
                or type(self.secret) is not bytes or len(self.secret) != 32 or self.secret == bytes(32)):
            raise ValueError(_ERROR)

    @property
    def recovery(self) -> bool:
        return self.name.startswith("tankei-recovery-")


def _private(fd, info, mode, system):
    uid = os.geteuid()
    if not system:
        return info.st_uid == uid and stat.S_IMODE(info.st_mode) == mode
    if (uid in (0, 65534) or uid != os.getuid() or info.st_uid != 0
            or stat.S_IMODE(info.st_mode) != (mode | (mode >> 3))
            or not (os.fstatvfs(fd).f_flag & os.ST_RDONLY)):
        return False
    if stat.S_ISDIR(info.st_mode) and "system.posix_acl_default" in os.listxattr(fd):
        return False
    # Linux posix_acl_xattr v2: owner, exactly this UID, owning group, mask, other.
    # The group bits in st_mode show the ACL mask, not the group's actual grant.
    access, unset = mode >> 6, 0xffffffff
    entries = ((1, access, unset), (2, access, uid), (4, 0, unset), (16, access, unset), (32, 0, unset))
    expected = struct.pack("<I", 2) + b"".join(struct.pack("<HHI", *entry) for entry in entries)
    return os.getxattr(fd, "system.posix_acl_access") == expected


def _read(directory, name, *, system=False):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(name, flags, dir_fd=directory), "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or not _private(stream.fileno(), info, 0o400, system)
                or (system and info.st_dev != os.fstat(directory).st_dev)
                or info.st_size != 32 or info.st_nlink != 1):
            raise ValueError(_ERROR)
        return OwnerKey(name, stream.read(33))


def load_owner_keys(*names: str, system_unit: str | None = None) -> tuple[OwnerKey, ...]:
    """Require an exact unit-specific set. A runtime unit must not inherit maintenance keys."""
    if (sys.platform != "linux" or not names or not all(map(valid_name, names))
            or len(set(names)) != len(names)):
        raise ValueError(_ERROR)
    location = os.environ.get("CREDENTIALS_DIRECTORY", "")
    system = system_unit is not None
    if system and (type(system_unit) is not str or not _UNIT.fullmatch(system_unit)
                   or location != "/run/credentials/" + system_unit
                   or len(names) != 1 or not names[0].startswith("tankei-owner-")):
        raise ValueError(_ERROR)
    root = Path(location)
    parents = (Path("/run/credentials"), Path("/run/user") / str(os.geteuid()) / "credentials")
    try:
        if root.parent not in parents or not root.name.endswith(".service") or root.resolve(strict=True) != root:
            raise ValueError(_ERROR)
        directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            if not _private(directory, os.fstat(directory), 0o500, system) or set(os.listdir(directory)) != set(names):
                raise ValueError(_ERROR)
            keys = tuple(_read(directory, name, system=system) for name in names)
        finally:
            os.close(directory)
    except (OSError, ValueError, RuntimeError):
        raise ValueError(_ERROR) from None
    if len({key.secret for key in keys}) != len(keys):
        raise ValueError(_ERROR)
    return keys
