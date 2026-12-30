"""A-11: unprivileged read-only mount and real Linux ACLs; emulate only root ownership."""

import hashlib
import os
import secrets
import stat
import struct
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

CORE = Path(__file__).resolve().parents[1] / "services/core"
sys.path.insert(0, str(CORE))

from tankei_core.device_owner_keys import load_owner_keys

UNIT = "test-tankei-system.service"
LIVE = "tankei-owner-a.key"
COLD = "tankei-recovery-b.key"
TARGET = "/run/credentials/" + UNIT


def set_acl(path, access, *, group=0, extra=False, default=False, other_uid=False):
    nobody = 0xffffffff
    entries = [(1, access, nobody), (2, access, os.geteuid() + int(other_uid))]
    if extra:
        entries.append((2, 0, os.geteuid() + 1))
    entries += [(4, group, nobody), (16, access, nobody), (32, 0, nobody)]
    data = struct.pack("<I", 2) + b"".join(struct.pack("<HHI", *entry) for entry in entries)
    os.setxattr(path, "system.posix_acl_default" if default else "system.posix_acl_access", data)


def probe(ownership, requested, unit):
    fstat = os.fstat

    def reported_owner(fd):
        info = fstat(fd)
        kind = "dir" if stat.S_ISDIR(info.st_mode) else "file"
        if ownership in ("both", kind):
            fields = list(info)
            fields[stat.ST_UID] = 0
            return os.stat_result(fields)
        return info

    with patch.object(os, "fstat", reported_owner):
        try:
            if unit == "default":
                key, = load_owner_keys(requested)
            else:
                key, = load_owner_keys(requested, system_unit=unit)
        except ValueError:
            return b"denied"
    return hashlib.sha256(key.secret).digest()


class SystemUnitTest(unittest.TestCase):
    def setUp(self):
        base = Path("/run/user") / str(os.geteuid())
        self.assertNotEqual(os.geteuid(), 0)
        self.assertEqual(base.resolve(strict=True), base)
        self.assertEqual(base.stat().st_uid, os.geteuid())
        self.assertFalse(base.stat().st_mode & 0o077)
        prefix = datetime.now().strftime("tmp_a11_unit_%Y%m%d_%H%M%S_")
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=base, prefix=prefix)))
        self.folder = self.root / "credentials"
        self.folder.mkdir(mode=0o700)
        self.addCleanup(self.folder.chmod, 0o700)
        self.live = self.folder / LIVE
        self.raw = secrets.token_bytes(32)
        self.live.write_bytes(self.raw)
        set_acl(self.live, 4)
        set_acl(self.folder, 5)

    def invoke(self, *, unit=UNIT, ownership="both", requested=LIVE, writable=False):
        cmd = [
            "bwrap", "--unshare-all", "--die-with-parent", "--new-session", "--clearenv", "--cap-drop", "ALL",
            "--setenv", "CREDENTIALS_DIRECTORY", TARGET, "--ro-bind", "/usr", "/usr",
            "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64", "--proc", "/proc", "--dev", "/dev",
            "--ro-bind", str(CORE / "tankei_core"), "/app/services/core/tankei_core",
            "--ro-bind", str(Path(__file__).resolve()), "/app/tests/test_owner_system_unit_linux.py",
            "--bind" if writable else "--ro-bind", str(self.folder), TARGET,
            "/usr/bin/python3", "-IBS", "/app/tests/test_owner_system_unit_linux.py",
            "--probe", ownership, requested, unit,
        ]
        result = subprocess.run(cmd, capture_output=True, timeout=10)
        self.assertEqual(result.returncode, 0, "isolated system unit probe failed")
        self.assertFalse(result.stderr or self.raw in result.stdout)
        if result.stdout == b"denied":
            return False
        self.assertTrue(result.stdout == hashlib.sha256(self.raw).digest())
        return True

    def test_named_unit_with_read_only_acl_supplies_one_runtime_key(self):
        self.assertTrue(self.invoke())

    def test_no_automatic_selection_or_wrong_unit(self):
        for unit in ("default", "", "another.service", "../credentials/" + UNIT):
            with self.subTest(unit=unit):
                self.assertFalse(self.invoke(unit=unit))

    def test_incomplete_root_ownership_or_writable_mount_is_denied(self):
        for ownership in ("dir", "file", "none"):
            with self.subTest(ownership=ownership):
                self.assertFalse(self.invoke(ownership=ownership))
        self.assertFalse(self.invoke(writable=True))

    def test_group_access_or_extra_principal_with_identical_mode_is_denied(self):
        for path, mask in ((self.live, 4), (self.folder, 5)):
            for options in ({"group": 4}, {"extra": True}, {"other_uid": True}):
                with self.subTest(credential=path == self.live, options=options):
                    set_acl(path, mask, **options)
                    self.assertEqual(stat.S_IMODE(path.stat().st_mode), mask * 0o110)
                    self.assertFalse(self.invoke())
                    set_acl(path, mask)
        set_acl(self.folder, 5, default=True)
        self.assertFalse(self.invoke())

    def test_no_acl_or_maintenance_key_in_service(self):
        os.removexattr(self.live, "system.posix_acl_access")
        self.live.chmod(0o440)
        self.assertFalse(self.invoke())
        self.folder.chmod(0o700)
        self.live.rename(self.folder / COLD)
        set_acl(self.folder / COLD, 4)
        set_acl(self.folder, 5)
        self.assertFalse(self.invoke(requested=COLD))

    def test_extra_slot_hard_link_and_symbolic_link_are_rejected(self):
        self.folder.chmod(0o700)
        other = self.folder / COLD
        other.write_bytes(secrets.token_bytes(32))
        set_acl(other, 4)
        set_acl(self.folder, 5)
        self.assertFalse(self.invoke())
        self.folder.chmod(0o700)
        other.unlink()
        alias = self.root / "alias"
        alias.hardlink_to(self.live)
        set_acl(self.folder, 5)
        self.assertFalse(self.invoke())
        self.folder.chmod(0o700)
        self.live.unlink()
        self.live.symlink_to(alias)
        set_acl(self.folder, 5)
        self.assertFalse(self.invoke())

    def test_wrong_size_empty_or_zero_bytes_never_reach_the_caller(self):
        for size in (0, 31, 32, 33):
            with self.subTest(size=size):
                self.live.chmod(0o600)
                self.live.write_bytes(bytes(size))
                set_acl(self.live, 4)
                self.assertFalse(self.invoke())


if __name__ == "__main__":
    if sys.argv[1:2] == ["--probe"]:
        sys.stdout.buffer.write(probe(*sys.argv[2:]))
    else:
        unittest.main()
