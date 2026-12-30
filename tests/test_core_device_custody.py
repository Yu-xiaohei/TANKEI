"""DEV-11: synthetic issuer replacement with independent operational and recovery slots."""

import hashlib
import multiprocessing
import os
import secrets
import tempfile
import unittest
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import replace
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import pyotp

from tankei_core import device_owner_custody as custody
from tankei_core.config import Config
from tankei_core.database import MIGRATIONS, DatabaseError, migrate
from tankei_core.device_enrollment import DeviceEnrollment
from tankei_core.device_owner_keys import OwnerKey
from tankei_core.device_owner_setup import OwnerSetup
from tankei_core.device_owner_store import OwnerStore
from tankei_core.device_pnvs import PnvsSms
from test_core_cluster import ROOT, connect, restartable_cluster
from test_core_device_enrollment import admin_session, digest
from test_core_device_login import enrollment_code
from test_core_http import sandbox


class OwnerCustodyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db, app, cls.operator = cls.enterClassContext(sandbox())
        cls.app = Config.read(app, migration=False)

    def setUp(self):
        self.addCleanup(self.db.execute, "TRUNCATE tankei.device_owners CASCADE")
        base = ROOT / ".agent-tmp"
        self.assertEqual(base.resolve().parent, ROOT)
        prefix = datetime.now().strftime("tmp_a11_custody_%Y%m%d_%H%M%S_")
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory(dir=base, prefix=prefix)))
        self.live, self.cold = self.slot("owner-a"), self.slot("recovery-a")
        self.next_live, self.next_cold = self.slot("owner-b"), self.slot("recovery-b")
        self.password = secrets.token_urlsafe(24)
        self.inbox = []

    def slot(self, kind):
        folder = self.root / uuid4().hex
        folder.mkdir(mode=0o700)
        return custody.OwnerSlot(folder, OwnerKey(f"tankei-{kind}.key", secrets.token_bytes(32)))

    def deliver(self, value):
        self.inbox.append(value)
        return True

    def register(self, pnvs=None):
        setup = OwnerSetup(self.password, self.password)
        phone = pyotp.parse_uri(setup.uri())
        code = enrollment_code(phone, lambda: self.db.execute("SELECT clock_timestamp()").fetchone()[0])
        owner = setup.confirm(self.operator, self.app, code, retain=self.live.retain,
                              deliver=self.deliver if pnvs is None else None, pnvs=pnvs)
        self.assertIsNotNone(owner)
        self.phone, self.owner, self.login = phone, owner.owner_id, owner.login
        self.active = custody.verify_copy(self.app, self.owner, self.live, pnvs=pnvs)
        self.assertIsNotNone(self.active)
        self.saved = custody.backup_owner(self.app, self.active, self.live, self.cold, pnvs=pnvs)
        self.assertIsNotNone(self.saved)

    def recover(self, **overrides):
        args = dict(operator=self.operator, app=self.app, expected=self.saved, source=self.cold,
                    runtime=self.next_live, backup=self.next_cold)
        return custody.replace_owner_keys(**(args | overrides))

    def reopen(self, slot, receipt):
        return custody.open_owner(self.app, receipt, slot, deliver=self.deliver)

    def counts(self):
        return self.db.execute("""
            SELECT starts, entries, last_step, window_start, entry_start,
                   (SELECT count(*) FROM tankei.device_sessions WHERE NOT revoked),
                   (SELECT count(*) FROM tankei.device_challenges)
            FROM tankei.device_issuers WHERE owner_id=%s
        """, (self.owner,)).fetchone()

    def bind(self, session):
        service = DeviceEnrollment(self.app)
        pair, secret, device = uuid4(), secrets.token_urlsafe(32), "device-custody"
        invite = service.invite(session, pair)
        self.assertEqual(service.claim(invite.code, device, secret), pair)
        fp = hashlib.sha256(digest(secret)).hexdigest()
        self.assertEqual(service.decide(session, pair, "confirm", device, fp), "confirmed")
        self.assertIsNotNone(service.bind(pair, device, secret))
        return service, pair, device, secret

    def test_backup_is_not_a_login_source_even_with_its_own_key(self):
        self.register()
        active, = self.live.directory.iterdir()
        backup, = self.cold.directory.iterdir()
        self.assertTrue(active.read_bytes() != backup.read_bytes())
        self.assertEqual(self.saved.sha256, hashlib.sha256(backup.read_bytes()).hexdigest())
        self.assertIsNone(OwnerStore(self.cold.directory, self.cold.key.secret).load(self.owner))
        self.assertIsNone(self.reopen(self.cold, self.saved))
        self.assertIsNotNone(self.reopen(self.live, self.active))
        self.assertIsNone(self.reopen(self.live, self.saved))
        self.assertEqual(self.counts()[-2:], (0, 0))
        for value in (self.password, self.phone.secret, self.live.key.secret.hex(), repr(self.cold.key.secret)):
            self.assertFalse(value in repr((self.live, self.cold, self.saved)) or value.encode() in backup.read_bytes())
        self.assertFalse(self.inbox)

    def test_enrollment_must_confirm_both_copies_or_commit_neither(self):
        def attempt(runtime, backup):
            setup = OwnerSetup(self.password, self.password)
            code = pyotp.parse_uri(setup.uri()).now()
            return setup.confirm(self.operator, self.app, code, deliver=self.deliver,
                                 retain=lambda record: custody.retain_pair(record, runtime, backup))

        (self.cold.directory / "occupied").touch()
        with self.assertRaises(DatabaseError):
            attempt(self.live, self.cold)
        self.assertEqual(self.db.execute("SELECT count(*) FROM tankei.device_owners").fetchone(), (0,))
        self.assertFalse(any(self.live.directory.iterdir()))
        owner = attempt(self.next_live, self.next_cold)
        for slot in (self.next_live, self.next_cold):
            self.assertIsNotNone(custody.verify_copy(self.app, owner.owner_id, slot))
        self.assertFalse(self.inbox)

    def test_reload_uses_only_pinned_runtime_slot_and_never_guesses_another_key(self):
        self.register()
        encoded = self.active.encode()
        self.assertTrue(len(encoded) <= 256 and self.phone.secret.encode() not in encoded)
        receipt = custody.Receipt.decode(encoded)
        self.assertEqual(receipt, self.active)
        for data in (None, b"", encoded + b"\n", encoded + b"\x00", encoded[:-3], b"x" * 257):
            with self.assertRaises(ValueError):
                custody.Receipt.decode(data)
        with patch.object(custody, "load_owner_keys", return_value=(self.live.key,)) as provider:
            self.assertIsNone(custody.open_host_owner(self.app, self.saved, self.cold.directory, deliver=self.deliver))
            provider.assert_not_called()
            owner = custody.open_host_owner(self.app, receipt, self.live.directory, deliver=self.deliver)
            provider.assert_called_once_with(self.live.key.name)
            self.assertIsNotNone(owner)
        with patch.object(custody, "load_owner_keys", side_effect=ValueError("no provider")):
            self.assertIsNone(custody.open_host_owner(self.app, receipt, self.live.directory, deliver=self.deliver))
        self.assertFalse(self.inbox)

    def test_system_unit_is_explicit_and_denial_never_falls_back(self):
        self.register()
        unit = "test-tankei-system.service"
        with patch.object(custody, "load_owner_keys", return_value=(self.live.key,)) as provider:
            opened = custody.open_host_owner(self.app, self.active, self.live.directory,
                                             deliver=self.deliver, system_unit=unit)
            self.assertIsNotNone(opened)
            provider.assert_called_once_with(self.live.key.name, system_unit=unit)
        with patch.object(custody, "load_owner_keys", side_effect=ValueError) as denied:
            self.assertIsNone(custody.open_host_owner(self.app, self.active, self.live.directory,
                                                      deliver=self.deliver, system_unit=unit))
            denied.assert_called_once_with(self.live.key.name, system_unit=unit)
        self.assertEqual(self.counts()[-2:], (0, 0))
        self.assertFalse(self.inbox)

    def test_distinct_keys_private_empty_slots_and_exact_pins_are_mandatory(self):
        self.register()
        old, = self.cold.directory.iterdir()
        snapshot = old.read_bytes()
        for key in (bytes(32), secrets.token_bytes(31), secrets.token_bytes(33)):
            with self.assertRaises(ValueError):
                OwnerKey("tankei-owner-b.key", key)
        with self.assertRaises(ValueError):
            OwnerKey("../bad.key", secrets.token_bytes(32))
        wrong = replace(self.next_live, key=replace(self.next_live.key, secret=self.cold.key.secret))
        for args in (dict(runtime=wrong), dict(runtime=self.next_cold, backup=self.next_live),
                     dict(runtime=self.cold), dict(backup=self.cold),
                     dict(backup=replace(self.next_cold, directory=self.next_live.directory)),
                     dict(expected=replace(self.saved, owner_id=uuid4())),
                     dict(expected=replace(self.saved, sha256="0" * 64)),
                     dict(expected=replace(self.saved, credential=self.live.key.name)),
                     dict(source=replace(self.cold, key=replace(self.cold.key, secret=secrets.token_bytes(32))))):
            self.assertIsNone(self.recover(**args))
        self.assertIsNone(custody.backup_owner(self.app, self.active, self.live, self.cold))
        self.assertIsNone(custody.backup_owner(self.app, self.saved, self.cold, self.next_cold))
        self.assertEqual(old.read_bytes(), snapshot)
        self.assertFalse(any(self.next_live.directory.iterdir()) or any(self.next_cold.directory.iterdir()))
        (self.next_cold.directory / "occupied").touch()
        self.assertIsNone(self.recover())
        self.assertFalse(any(self.next_live.directory.iterdir()))

    def test_without_original_key_or_file_recovery_requires_a_fresh_three_factor_login(self):
        self.register()
        _, old_session = admin_session(self.db, self.owner)
        challenge = self.login.begin("web", self.password)
        self.assertIsNotNone(challenge)
        before = self.counts()
        self.assertEqual(before[-2:], (1, 1))
        old_file, = self.live.directory.iterdir()
        old_file.unlink()
        del self.live
        current, replacement = self.recover()
        self.assertEqual(self.counts(), (*before[:5], 0, 0))
        self.assertEqual(len(self.inbox), 1)
        self.assertIsNone(self.login.begin("web", self.password))
        owner = self.reopen(self.next_live, current)
        self.assertIsNotNone(owner)
        self.assertIsNone(owner.login.status(old_session, "app"))
        self.assertIsNone(owner.login.finish(challenge.key, self.inbox[0], self.phone.now()))
        self.assertIsNone(custody.verify_copy(self.app, self.owner, self.cold))
        self.assertEqual(custody.verify_copy(self.app, self.owner, self.next_cold), replacement)
        self.assertIsNone(self.recover(runtime=self.slot("owner-b"), backup=self.slot("recovery-b")))
        new = owner.login.begin("web", self.password)
        self.assertEqual(len(self.inbox), 2)
        self.assertIsNotNone(owner.login.finish(new.key, self.inbox[-1], self.phone.now(), client="web"))

    def test_planned_rotation_invalidates_old_copies_and_cancels_unfinished_pairing(self):
        self.register()
        _, session = admin_session(self.db, self.owner)
        service, pair, device, secret = self.bind(session)
        ref = uuid4()
        invite = service.invite(session, ref)
        self.assertIsNotNone(invite)
        current, _ = self.recover(source=self.live, expected=self.active)
        self.assertIsNotNone(self.reopen(self.next_live, current))
        self.assertIsNone(self.reopen(self.live, self.active))
        self.assertIsNone(custody.verify_copy(self.app, self.owner, self.cold))
        self.assertIsNone(service.resolve(pair, device, secret))
        self.assertEqual(service.inspect_stop(pair, device, secret), "stop_requested")
        self.assertEqual(self.db.execute("SELECT state,code_hash FROM tankei.device_pairings WHERE pair_ref=%s",
                                         (ref,)).fetchone(), ("cancelled", None))
        self.assertEqual(service.confirm_local_stop(pair, device, secret), "stopped")
        self.assertFalse(self.inbox)

    def test_backup_older_than_a_stop_or_logout_cannot_undo_either(self):
        self.register()
        _, session = admin_session(self.db, self.owner)
        service, pair, device, secret = self.bind(session)
        self.assertEqual(service.stop(session, pair), "stop_requested")
        self.assertEqual(service.confirm_local_stop(pair, device, secret), "stopped")
        self.assertTrue(self.login.logout(session))
        before = self.db.execute("SELECT state,stop_requested_at,stopped_at FROM tankei.device_pairings").fetchall()
        current, _ = self.recover()
        self.assertEqual(self.db.execute("SELECT state,stop_requested_at,stopped_at FROM tankei.device_pairings")
                         .fetchall(), before)
        self.assertIsNone(self.reopen(self.next_live, current).login.status(session, "app"))

    def test_freeze_revocation_and_wrong_roles_prevent_writes(self):
        self.register()
        for args in (dict(app=self.operator), dict(operator=self.app),
                     dict(operator=replace(self.operator, port=self.operator.port + 1))):
            with self.assertRaises(DatabaseError):
                self.recover(**args)
        self.db.execute("UPDATE tankei.device_owners SET frozen=true")
        self.assertIsNone(self.recover())
        self.db.execute("UPDATE tankei.device_owners SET frozen=false")
        self.db.execute("UPDATE tankei.device_issuers SET revoked=true")
        self.assertIsNone(self.recover())
        self.assertIsNone(custody.backup_owner(self.app, self.active, self.live, self.next_cold))
        self.assertFalse(any(self.next_live.directory.iterdir()) or any(self.next_cold.directory.iterdir()))

    def test_wrong_route_or_corruption_cannot_acquire_sms_permission(self):
        lookups = []
        route = PnvsSms(phone="13" + str(secrets.randbelow(10**9)).zfill(9),
                        sign_name="隔离测试", template_code="100001", credentials=lambda: lookups.append(True))
        self.register(route)
        self.db.execute("""INSERT INTO tankei.device_sms_permits(owner_id,route,expires_at,remaining)
                           VALUES (%s,%s,clock_timestamp()+interval '1 hour',1)""",
                        (self.owner, secrets.token_bytes(32)))
        self.assertIsNone(self.recover())
        self.assertIsNone(self.recover(pnvs=replace(route, sign_name="其他签名")))
        path, = self.cold.directory.iterdir()
        original = path.read_bytes()
        path.write_bytes(original[:-5])
        self.assertIsNone(self.recover(pnvs=route))
        path.write_bytes(original)
        current, _ = self.recover(pnvs=route)
        self.assertIsNotNone(custody.open_owner(self.app, current, self.next_live, pnvs=route))
        self.assertEqual(self.db.execute("SELECT remaining,last_attempt FROM tankei.device_sms_permits")
                         .fetchall(), [(0, None)])
        self.assertFalse(lookups or self.inbox)

    def test_second_copy_failure_leaves_original_live_and_orphan_inert(self):
        self.register()
        before = self.counts()
        with patch("os.fsync", side_effect=[None] * (2 if os.name == "posix" else 1) + [OSError]):
            self.assertIsNone(self.recover())
        self.assertTrue(any(self.next_live.directory.iterdir()) and any(self.next_cold.directory.iterdir()))
        self.assertEqual(self.counts(), before)
        self.assertIsNotNone(self.reopen(self.live, self.active))
        self.assertIsNone(custody.verify_copy(self.app, self.owner, self.next_live))
        self.assertIsNone(custody.verify_copy(self.app, self.owner, self.next_cold))
        self.assertIsNone(self.recover())

    def test_interrupted_database_switch_rolls_back_even_after_both_copies_are_written(self):
        self.register()
        _, session = admin_session(self.db, self.owner)
        self.login.begin("app", self.password)
        before = self.counts()
        self.db.execute("ALTER TABLE tankei.device_sessions ADD CONSTRAINT test_keep CHECK (NOT revoked)")
        try:
            with self.assertRaises(DatabaseError):
                self.recover()
        finally:
            self.db.execute("ALTER TABLE tankei.device_sessions DROP CONSTRAINT test_keep")
        self.assertEqual(self.counts(), before)
        self.assertIsNotNone(self.login.status(session, "app"))
        self.assertEqual(custody.verify_copy(self.app, self.owner, self.cold), self.saved)
        for slot in (self.next_live, self.next_cold):
            self.assertTrue(any(slot.directory.iterdir()))
            self.assertIsNone(custody.verify_copy(self.app, self.owner, slot))

    def test_silently_skipped_session_revocation_aborts_replacement(self):
        self.register()
        _, session = admin_session(self.db, self.owner)
        self.db.execute("""CREATE RULE test_ignore_revoke AS ON UPDATE TO tankei.device_sessions
                           DO INSTEAD NOTHING""")
        try:
            with self.assertRaises(DatabaseError):
                self.recover()
        finally:
            self.db.execute("DROP RULE test_ignore_revoke ON tankei.device_sessions")
        self.assertIsNotNone(self.login.status(session, "app"))
        self.assertEqual(custody.verify_copy(self.app, self.owner, self.cold), self.saved)
        self.assertIsNone(custody.verify_copy(self.app, self.owner, self.next_live))

    def test_unknown_commit_is_reconciled_without_a_second_replacement(self):
        self.register()
        real = custody._transaction

        @contextmanager
        def lost_response(*args, **kwargs):
            with real(*args, **kwargs) as db:
                yield db
            raise DatabaseError

        with patch.object(custody, "_transaction", lost_response):
            with self.assertRaises(DatabaseError):
                self.recover()
        self.assertIsNone(custody.verify_copy(self.app, self.owner, self.cold))
        recovered = custody.verify_copy(self.app, self.owner, self.next_live)
        self.assertIsNotNone(self.reopen(self.next_live, recovered))
        self.assertIsNotNone(custody.verify_copy(self.app, self.owner, self.next_cold))
        self.assertFalse(self.inbox)

    def test_loss_of_staged_backup_before_switch_leaves_live_identity_intact(self):
        self.register()
        real = custody._transaction

        @contextmanager
        def lose_file(*args, **kwargs):
            with real(*args, **kwargs) as db:
                staged, = self.next_cold.directory.iterdir()
                staged.unlink()
                yield db

        with patch.object(custody, "_transaction", lose_file):
            self.assertIsNone(self.recover())
        self.assertIsNotNone(self.reopen(self.live, self.active))
        self.assertIsNone(custody.verify_copy(self.app, self.owner, self.next_live))

    def test_freeze_after_staging_wins_over_restore(self):
        self.register()
        real = custody._transaction

        @contextmanager
        def freeze(*args, **kwargs):
            with real(*args, **kwargs) as db:
                self.db.execute("UPDATE tankei.device_owners SET frozen=true")
                yield db

        with patch.object(custody, "_transaction", freeze):
            self.assertIsNone(self.recover())
        self.assertTrue(self.db.execute("SELECT frozen FROM tankei.device_owners").fetchone()[0])
        self.assertIsNone(self.reopen(self.live, self.active))
        self.assertIsNone(custody.verify_copy(self.app, self.owner, self.next_live))

    def test_concurrent_recoveries_can_only_activate_one_successor(self):
        self.register()
        targets = [(self.slot("owner-b"), self.slot("recovery-b")) for _ in range(2)]
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda t: self.recover(runtime=t[0], backup=t[1]), targets))
        self.assertEqual(sum(result is not None for result in results), 1)
        for result, (live, cold) in zip(results, targets):
            receipts = tuple(custody.verify_copy(self.app, self.owner, slot) for slot in (live, cold))
            self.assertEqual(receipts, result if result else (None, None))


def _first_host(operator, app, directory, vault_spec):
    runtime = custody.OwnerSlot(directory, OwnerKey("tankei-owner-a.key", secrets.token_bytes(32)))
    vault = custody.OwnerSlot(*vault_spec)
    password = secrets.token_urlsafe(24)
    setup = OwnerSetup(password, password)
    owner = setup.confirm(operator, app, pyotp.parse_uri(setup.uri()).now(), deliver=lambda _: False,
                          retain=lambda record: custody.retain_pair(record, runtime, vault))
    return custody.verify_copy(app, owner.owner_id, vault).encode()


def _second_host(operator, app, encoded, *specs):
    vault, live, archive = (custody.OwnerSlot(*spec) for spec in specs)
    result = custody.replace_owner_keys(operator, app, custody.Receipt.decode(encoded), vault, live, archive)
    return tuple(r.encode() for r in result)


class ColdStartTest(unittest.TestCase):
    def test_restore_after_loss_of_the_first_process_key_and_database_restart(self):
        with restartable_cluster(quiet=True) as (admin, settings, config, restart):
            operator, app = Config.read(settings, migration=True), Config.read(config, migration=False)
            migrate(operator, "upgrade", len(MIGRATIONS))
            prefix = datetime.now().strftime("tmp_a11_custody_%Y%m%d_%H%M%S_")
            with tempfile.TemporaryDirectory(dir=ROOT / ".agent-tmp", prefix=prefix) as folder:
                root = Path(folder)
                for name in ("lost", "vault", "runtime", "archive"):
                    (root / name).mkdir(mode=0o700)
                vault = (root / "vault", OwnerKey("tankei-recovery-a.key", secrets.token_bytes(32)))
                ctx = multiprocessing.get_context("spawn")
                with ProcessPoolExecutor(1, mp_context=ctx) as first:
                    saved = first.submit(_first_host, operator, app, root / "lost", vault).result(timeout=45)
                with connect(admin) as db:
                    before = db.execute("SELECT pg_postmaster_start_time()").fetchone()[0]
                    db.execute("UPDATE tankei.device_issuers SET starts=3, entries=3")
                restart()
                current = (root / "runtime", OwnerKey("tankei-owner-b.key", secrets.token_bytes(32)))
                backup = (root / "archive", OwnerKey("tankei-recovery-b.key", secrets.token_bytes(32)))
                with ProcessPoolExecutor(1, mp_context=ctx) as second:
                    active, cold = second.submit(
                        _second_host, operator, app, saved, vault, current, backup).result(timeout=45)
                receipt = custody.Receipt.decode(active)
                self.assertIsNotNone(custody.open_owner(app, receipt, custody.OwnerSlot(*current), deliver=self.fail))
                self.assertEqual(custody.verify_copy(app, receipt.owner_id, custody.OwnerSlot(*backup)),
                                 custody.Receipt.decode(cold))
                self.assertIsNone(custody.verify_copy(app, receipt.owner_id, custody.OwnerSlot(*vault)))
                with connect(admin) as db:
                    self.assertGreater(db.execute("SELECT pg_postmaster_start_time()").fetchone()[0], before)
                    self.assertEqual(db.execute("SELECT starts, entries FROM tankei.device_issuers").fetchone(), (3, 3))
                    self.assertEqual(db.execute("SELECT count(*) FROM tankei.device_sessions").fetchone(), (0,))
