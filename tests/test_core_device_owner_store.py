"""DEV-11: disposable sealed records, never the user's identity or host credentials."""

import base64
import secrets
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import pyotp
from argon2 import PasswordHasher

from tankei_core.device_owner_setup import OwnerMaterial
from tankei_core.device_owner_store import OwnerStore
from test_core_cluster import ROOT


class SealedOwnerTest(unittest.TestCase):
    def setUp(self):
        self.key = secrets.token_bytes(32)
        base = ROOT / ".agent-tmp"
        base.mkdir(exist_ok=True)
        self.assertEqual(base.resolve().parent, ROOT)
        prefix = datetime.now(UTC).strftime("tmp_a11_custody_%Y%m%d_%H%M%S_")
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory(dir=base, prefix=prefix)))
        self.store = OwnerStore(self.path, self.key)
        self.owner = uuid4()
        self.record = OwnerMaterial(self.owner, secrets.token_urlsafe(32),
                                    PasswordHasher().hash(secrets.token_urlsafe(24)), pyotp.random_base32())

    def test_restart_requires_the_separate_key_and_never_stores_readable_factors(self):
        self.assertIsNone(self.store.load(self.owner))
        self.assertTrue(self.store.retain(self.record))
        files = list(self.path.iterdir())
        self.assertEqual(len(files), 1)
        sealed = files[0].read_bytes()
        self.assertTrue(0 < len(sealed) <= 2048)
        for item in (self.record.authority, self.record.password_hash, self.record.seed):
            self.assertFalse(item.encode() in sealed or item in repr(self.store))
        self.assertFalse(self.key in sealed or base64.urlsafe_b64encode(self.key) in sealed)
        self.assertIsNone(OwnerStore(self.path, secrets.token_bytes(32)).load(self.owner))
        self.assertEqual(OwnerStore(self.path, self.key).load(self.owner), self.record)
        self.assertEqual(files[0].read_bytes(), sealed)

    def test_competing_creates_never_overwrite_the_first_record(self):
        options = [replace(self.record, seed=pyotp.random_base32()) for _ in range(6)]
        with ThreadPoolExecutor(6) as workers:
            results = list(workers.map(self.store.retain, options))
        self.assertEqual(results.count(True), 1)
        self.assertFalse(self.store.retain(self.record))
        self.assertEqual(self.store.load(self.owner), options[results.index(True)])

    def test_another_owners_file_corruption_and_oversize_all_fail_closed(self):
        self.assertTrue(self.store.retain(self.record))
        first, = self.path.iterdir()
        second = replace(self.record, owner_id=uuid4())
        self.assertTrue(self.store.retain(second))
        other, = (file for file in self.path.iterdir() if file != first)
        original = first.read_bytes()
        corrupt = bytearray(original)
        corrupt[len(original) // 2] ^= 1
        for data in (other.read_bytes(), b"", original[:80], corrupt, original + b"\n", b"x" * 2049):
            first.write_bytes(data)
            self.assertIsNone(self.store.load(self.owner))
            self.assertFalse(self.store.retain(self.record))
        self.assertEqual(self.store.load(second.owner_id), second)

    def test_unusable_root_key_or_owner_never_creates_files(self):
        for key in (None, self.key[:16], self.key + b"0", "x" * 32):
            with self.assertRaises(ValueError):
                OwnerStore(self.path, key)
        for path in (self.path / "missing", Path(".")):
            with self.assertRaises(ValueError):
                OwnerStore(path, self.key)
        for value in (None, "../anything", self.owner.hex):
            self.assertIsNone(self.store.load(value))
            self.assertFalse(self.store.retain(replace(self.record, owner_id=value)))
        self.assertEqual(list(self.path.iterdir()), [])

    def test_failed_disk_sync_is_not_a_positive_acknowledgement(self):
        with patch("os.fsync", side_effect=OSError):
            self.assertFalse(self.store.retain(self.record))
        self.assertFalse(self.store.retain(self.record))

    def test_invalid_factor_material_is_not_written(self):
        for record in (replace(self.record, password_hash=secrets.token_urlsafe(24)),
                       replace(self.record, password_hash="$argon2id$not-a-verifier"),
                       replace(self.record, password_hash=self.record.password_hash[:-1] + "!"),
                       replace(self.record, password_hash=self.record.password_hash[:-1] + "\N{FULLWIDTH DIGIT ZERO}"),
                       replace(self.record, seed="invalid"),
                       replace(self.record, authority="invalid")):
            self.assertFalse(self.store.retain(record))
        self.assertEqual(list(self.path.iterdir()), [])

    def test_isolated_key_change_keeps_original_untouched_and_copies_no_host_key(self):
        original = self.path / "original"
        original.mkdir(mode=0o700)
        first = OwnerStore(original, self.key)
        self.assertTrue(first.retain(self.record))
        source, = original.iterdir()
        snapshot = source.read_bytes()
        target = self.path / "next"
        target.mkdir(mode=0o700)
        next_key = secrets.token_bytes(32)
        second = OwnerStore(target, next_key)
        self.assertTrue(second.retain(first.load(self.owner)))
        self.assertFalse(second.retain(self.record))
        self.assertEqual(source.read_bytes(), snapshot)
        output, = target.iterdir()
        self.assertTrue(output.read_bytes() != snapshot)
        self.assertIsNone(OwnerStore(target, self.key).load(self.owner))
        self.assertIsNone(OwnerStore(original, next_key).load(self.owner))
        self.assertEqual(OwnerStore(target, next_key).load(self.owner), self.record)
        self.assertEqual(OwnerStore(original, self.key).load(self.owner), self.record)

    def test_replaced_directory_and_record_alias_cannot_be_used(self):
        host = self.path / "host"
        host.mkdir(mode=0o700)
        store = OwnerStore(host, self.key)
        self.assertTrue(store.retain(self.record))
        item, = host.iterdir()
        alias = self.path / "duplicate.sealed"
        alias.hardlink_to(item)
        self.assertIsNone(store.load(self.owner))
        alias.unlink()
        self.assertEqual(store.load(self.owner), self.record)
        token = item.read_bytes()
        host.rename(self.path / "previous")
        host.mkdir(mode=0o700)
        item.write_bytes(token)
        self.assertIsNone(store.load(self.owner))
        self.assertFalse(store.retain(replace(self.record, owner_id=uuid4())))
