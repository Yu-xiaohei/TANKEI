"""INT-01: run the actual CLI, HTTP listener and DDL on a fresh database."""

import json
import subprocess
import sys
import time
import unittest
from contextlib import contextmanager
from http.client import HTTPConnection

import psycopg

from tankei_core.database import MIGRATIONS
from test_core_cluster import HOST, cluster, connect, local_port
from test_core_startup import CORE, clean_env


def request(port, *, starting=False):
    client = HTTPConnection(HOST, port, timeout=0.4 if starting else 5)
    try:
        try:
            client.connect()
        except (ConnectionRefusedError, TimeoutError):
            if starting:
                return None
            raise
        client.sock.settimeout(5)
        client.request("GET", "/health/ready")
        response = client.getresponse()
        return response.status, json.loads(response.read())
    finally:
        client.close()


@contextmanager
def serving(app):
    port = local_port()
    process = subprocess.Popen(
        [sys.executable, "-m", "tankei_core", "serve", "--port", str(port)],
        cwd=CORE, env=clean_env() | app, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    try:
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if process.poll() is not None:
                raise AssertionError("Server exited before becoming ready")
            response = request(port, starting=True)
            if response is not None:
                break
            time.sleep(0.08)
        else:
            raise AssertionError("Readiness timeout")
        yield port, response
    finally:
        if process.poll() is None:
            process.terminate()
        out, err = process.communicate(timeout=8)
        if app["TANKEI_DB_PASSWORD"].encode() in out + err:
            raise AssertionError("Secret in service output")


class PostgresTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.admin, cls.migrator, cls.app = cls.enterClassContext(cluster())

    def cli(self, env, *args, expected=0):
        process = subprocess.run(
            [sys.executable, "-m", "tankei_core", *args], cwd=CORE,
            env=clean_env() | env, timeout=15, capture_output=True,
        )
        self.assertFalse(env["TANKEI_DB_PASSWORD"].encode() in process.stdout + process.stderr)
        self.assertEqual(process.returncode, expected, process.stderr.decode(errors="replace"))
        return process.stdout.strip()

    def test_database_permissions(self):
        for settings in (self.app, self.migrator):
            with self.assertRaises(psycopg.OperationalError):
                connect(settings, "postgres")
            with connect(settings) as conn:
                for statement in ("CREATE SCHEMA stray", "CREATE TEMP TABLE stray(i int)",
                                  "CREATE TABLE public.stray(i int)", "SET ROLE fixture_owner"):
                    with self.subTest(sql=statement), self.assertRaises(psycopg.errors.InsufficientPrivilege):
                        conn.execute(statement)
        with connect(self.app) as conn, self.assertRaises(psycopg.errors.InsufficientPrivilege):
            conn.execute("CREATE TABLE tankei.stray(i int)")

    def test_migration_cycle(self):
        with connect(self.admin) as owner:
            self.assertIsNone(owner.execute("SELECT to_regclass('tankei.schema_migrations')").fetchone()[0])
            self.cli(self.app, "serve", "--port", str(local_port()), expected=3)
            self.cli(self.app, "upgrade", expected=2)
            self.cli(self.migrator, "check", expected=2)

            # The second step fails AFTER the first table and history row were created.
            owner.execute("CREATE TABLE tankei.core_status (collision int)")
            try:
                self.cli(self.migrator, "upgrade", expected=3)
                self.assertIsNone(owner.execute(
                    "SELECT to_regclass('tankei.schema_migrations')").fetchone()[0])
                self.cli(self.app, "serve", "--port", str(local_port()), expected=3)
            finally:
                owner.execute("DROP TABLE tankei.core_status")

            self.assertEqual(self.cli(self.migrator, "upgrade", "--target", "1"), b"revision=1")
            self.cli(self.app, "check", expected=3)
            self.assertEqual(self.cli(self.migrator, "upgrade", "--target", "2"), b"revision=2")
            self.assertEqual(self.cli(self.migrator, "upgrade", "--target", "2"), b"revision=2")
            self.cli(self.app, "check", expected=3)
            with connect(self.app) as app:
                self.assertEqual(app.execute("SELECT revision FROM tankei.core_status").fetchone(), (2,))
                with self.assertRaises(psycopg.errors.InsufficientPrivilege):
                    app.execute("DELETE FROM tankei.schema_migrations")
            self.cli(self.migrator, "downgrade", "--target", "1")
            self.assertIsNone(owner.execute("SELECT to_regclass('tankei.core_status')").fetchone()[0])
            self.cli(self.app, "check", expected=3)
            latest = f"revision={len(MIGRATIONS)}".encode()
            self.assertEqual(self.cli(self.migrator, "upgrade"), latest)
            self.assertEqual(self.cli(self.migrator, "upgrade"), latest)
            self.cli(self.migrator, "rebuild", "--confirm", "other", expected=2)
            before = owner.execute("SELECT 'tankei.schema_migrations'::regclass::oid").fetchone()
            self.cli(self.migrator, "rebuild", "--confirm", "tankei_test")
            self.assertNotEqual(before, owner.execute(
                "SELECT 'tankei.schema_migrations'::regclass::oid").fetchone())

            with self.subTest("never rebuild over unrelated data"):
                owner.execute("CREATE TABLE tankei.other_data AS SELECT 42 AS kept")
                try:
                    self.cli(self.migrator, "rebuild", "--confirm", "tankei_test", expected=3)
                    self.assertEqual(owner.execute("SELECT kept FROM tankei.other_data").fetchone(), (42,))
                finally:
                    owner.execute("DROP TABLE tankei.other_data")

            with serving(self.app) as (port, response):
                self.assertEqual(response, (200, {"ready": True}))
                with self.subTest("a column grant must also fail the readiness check"):
                    owner.execute("GRANT UPDATE (checksum) ON tankei.schema_migrations TO tankei_app")
                    try:
                        self.assertEqual(request(port), (503, {"ready": False}))
                    finally:
                        owner.execute("REVOKE UPDATE (checksum) ON tankei.schema_migrations FROM tankei_app")
                owner.execute("ALTER ROLE tankei_app CREATEDB")
                try:
                    self.assertEqual(request(port), (503, {"ready": False}))
                    self.cli(self.app, "check", expected=3)
                finally:
                    owner.execute("ALTER ROLE tankei_app NOCREATEDB")
                self.assertEqual(request(port), (200, {"ready": True}))
                self.cli(self.migrator, "downgrade", "--target", "1")
                self.assertEqual(request(port), (503, {"ready": False}))
                self.cli(self.migrator, "upgrade")
                self.assertEqual(request(port), (200, {"ready": True}))

            owner.execute("UPDATE tankei.schema_migrations SET checksum = repeat('0',64) WHERE revision=2")
            self.cli(self.app, "check", expected=3)
            self.cli(self.migrator, "rebuild", "--confirm", "tankei_test", expected=3)
            self.assertEqual(owner.execute("SELECT count(*) FROM tankei.schema_migrations").fetchone(),
                             (len(MIGRATIONS),))
