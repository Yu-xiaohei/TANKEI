"""A-11: run separately on Linux, as a regular user with a systemd user manager."""

import hashlib
import os
import secrets
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

CORE = Path(__file__).resolve().parents[1] / "services/core"
sys.path.insert(0, str(CORE))

from tankei_core.device_owner_keys import _read, load_owner_keys

LIVE = "tankei-owner-a.key"
COLD = "tankei-recovery-b.key"


class CredentialDeliveryTest(unittest.TestCase):
    def setUp(self):
        base = Path("/run/user") / str(os.geteuid())
        self.assertTrue(base.is_dir() and base.resolve() == base)
        self.assertEqual(base.stat().st_uid, os.geteuid())
        self.assertEqual(base.stat().st_mode & 0o077, 0)
        prefix = datetime.now().strftime("tmp_a11_credentials_%Y%m%d_%H%M%S_")
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory(dir=base, prefix=prefix)))
        self.live = secrets.token_bytes(32)
        self.cold = secrets.token_bytes(32)

    def invoke(self, files, *names):
        args = ["systemd-run", "--user", "--collect", "--wait", "--quiet", "--pipe"]
        for name, data in files.items():
            path = self.folder / (secrets.token_hex(8) + ".key")
            path.write_bytes(data)
            path.chmod(0o400)
            args.append(f"--property=LoadCredential={name}:{path}")
        result = subprocess.run(
            [*args, sys.executable, "-IB", Path(__file__).resolve(), "--probe", *names],
            capture_output=True, timeout=20, check=True,
        )
        self.assertFalse(result.stderr)
        for data in (self.live, self.cold):
            self.assertFalse(data in result.stdout or data.hex().encode() in result.stdout)
        return result.stdout

    def test_real_transient_units_receive_only_the_requested_material(self):
        self.assertTrue(self.invoke({LIVE: self.live}, LIVE) == hashlib.sha256(self.live).digest())
        self.assertTrue(self.invoke({COLD: self.cold, LIVE: self.live}, LIVE, COLD)
                        == hashlib.sha256(self.live + self.cold).digest())

    def test_missing_extra_malformed_and_shared_material_fail_closed(self):
        for i, (inputs, requested) in enumerate((
                ({LIVE: self.live}, (COLD,)),
                ({LIVE: self.live, COLD: self.cold}, (LIVE,)),
                ({LIVE: self.live + b"\n"}, (LIVE,)),
                ({LIVE: self.live[:-1]}, (LIVE,)),
                ({LIVE: self.live, COLD: self.live}, (LIVE, COLD)),
                ({LIVE: self.live}, (LIVE, LIVE)),
                ({LIVE: self.live}, ("../" + LIVE,)),
        )):
            with self.subTest(case=i):
                self.assertTrue(self.invoke(inputs, *requested) == b"denied")

    def test_private_file_permissions_and_single_link_are_required(self):
        path = self.folder / LIVE
        path.write_bytes(self.live)
        directory = os.open(self.folder, os.O_RDONLY | os.O_DIRECTORY)
        self.addCleanup(os.close, directory)
        for mode in (0o600, 0o440, 0o404):
            path.chmod(mode)
            with self.assertRaises(ValueError):
                _read(directory, LIVE)
        path.chmod(0o400)
        alias = self.folder / "alias.key"
        alias.hardlink_to(path)
        with self.assertRaises(ValueError):
            _read(directory, LIVE)
        alias.unlink()
        alias.symlink_to(path)
        with self.assertRaises(OSError):
            _read(directory, alias.name)

    def test_environment_values_and_ordinary_directories_are_not_credentials(self):
        path = self.folder / LIVE
        path.write_bytes(self.live)
        path.chmod(0o400)
        for raw in ("", ".", str(self.folder), "/run/credentials/../user"):
            with patch.dict(os.environ, {"CREDENTIALS_DIRECTORY": raw, LIVE: self.live.hex()}):
                with self.assertRaises(ValueError) as error:
                    load_owner_keys(LIVE)
                self.assertFalse(self.live.hex() in str(error.exception) or str(self.folder) in str(error.exception))

    def test_encrypted_credentials_require_the_original_host_and_slot(self):
        # Only /usr is shared. The two ephemeral machines have no real /etc, /var or network.
        sandbox = [
            # Simulate the machine's system manager without a host broker or host privileges.
            "bwrap", "--unshare-all", "--uid", "0", "--gid", "0", "--cap-drop", "ALL",
            "--die-with-parent", "--new-session", "--clearenv",
            "--setenv", "PATH", "/usr/bin", "--ro-bind", "/usr", "/usr", "--symlink", "usr/bin", "/bin",
            "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64", "--proc", "/proc",
            "--dev", "/dev", "--tmpfs", "/etc", "--ro-bind-data", "0", "/etc/machine-id",
            "--tmpfs", "/run", "--tmpfs", "/var", "--dir", "/var/lib/systemd", "--chdir", "/",
        ]
        script = """
import secrets, subprocess, sys

def run(*args, data=b""):
    return subprocess.run(["systemd-creds", *args], input=data, capture_output=True, timeout=5)

run("--with-key=host", "setup").check_returncode()
name = "--name=tankei-owner-a.key"
if sys.argv[1] == "create":
    raw = secrets.token_bytes(32)
    blob = run("--with-key=host", name, "encrypt", "-", "-", data=raw)
    blob.check_returncode()
    decoded = run(name, "decrypt", "-", "-", data=blob.stdout)
    decoded.check_returncode()
    wrong = run("--name=tankei-owner-b.key", "decrypt", "-", "-", data=blob.stdout)
    if decoded.stdout != raw or wrong.returncode == 0 or wrong.stdout:
        raise SystemExit(1)
    sys.stdout.buffer.write(blob.stdout)
else:
    lost = run(name, "decrypt", "-", "-", data=open("/run/candidate.cred", "rb").read())
    if lost.returncode == 0 or lost.stdout:
        raise SystemExit(1)
"""

        def machine(mode, extra=(), fds=()):
            return subprocess.run(
                [*sandbox, *extra, "/usr/bin/python3", "-IB", "-c", script, mode],
                input=(secrets.token_hex(16) + "\n").encode(), pass_fds=fds,
                capture_output=True, timeout=20, check=True,
            ).stdout

        blob = machine("create")
        self.assertTrue(len(blob) > 32)
        with tempfile.TemporaryFile(dir=self.folder) as candidate:
            candidate.write(blob)
            candidate.seek(0)
            fd = candidate.fileno()
            self.assertFalse(machine("lost", ("--ro-bind-data", str(fd), "/run/candidate.cred"), (fd,)))


if __name__ == "__main__":
    if sys.argv[1:2] == ["--probe"]:
        try:
            keys = load_owner_keys(*sys.argv[2:])
        except ValueError:
            sys.stdout.buffer.write(b"denied")
        else:
            sys.stdout.buffer.write(hashlib.sha256(b"".join(k.secret for k in keys)).digest())
    else:
        unittest.main()
