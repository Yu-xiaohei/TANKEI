"""Fixed-name credential slots. Only the systemd unit directory is read, never key text in env."""

import os
import re
import stat
import sys
from dataclasses import dataclass, field
from pathlib import Path

_NAME = re.compile(r"tankei-(owner|recovery)-[ab]\.key")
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


def _private(info, mode):
    return info.st_uid == os.geteuid() and stat.S_IMODE(info.st_mode) == mode


def _read(directory, name):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(name, flags, dir_fd=directory), "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or not _private(info, 0o400)
                or info.st_size != 32 or info.st_nlink != 1):
            raise ValueError(_ERROR)
        return OwnerKey(name, stream.read(33))


def load_owner_keys(*names: str) -> tuple[OwnerKey, ...]:
    """Require an exact unit-specific set. A runtime unit must not inherit maintenance keys."""
    if (sys.platform != "linux" or not names or not all(map(valid_name, names))
            or len(set(names)) != len(names)):
        raise ValueError(_ERROR)
    root = Path(os.environ.get("CREDENTIALS_DIRECTORY", ""))
    parents = (Path("/run/credentials"), Path("/run/user") / str(os.geteuid()) / "credentials")
    try:
        if root.parent not in parents or not root.name.endswith(".service") or root.resolve(strict=True) != root:
            raise ValueError(_ERROR)
        directory = os.open(root, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            if not _private(os.fstat(directory), 0o500) or set(os.listdir(directory)) != set(names):
                raise ValueError(_ERROR)
            keys = tuple(_read(directory, name) for name in names)
        finally:
            os.close(directory)
    except (OSError, ValueError, RuntimeError):
        raise ValueError(_ERROR) from None
    if len({key.secret for key in keys}) != len(keys):
        raise ValueError(_ERROR)
    return keys
