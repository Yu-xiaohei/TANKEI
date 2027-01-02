"""SELF-05: startup must fail closed before opening a listening socket."""

import os
import secrets
import subprocess
import sys
import unittest
from pathlib import Path


CORE = Path(__file__).resolve().parents[1] / "services" / "core"


def clean_env():
    return {k: v for k, v in os.environ.items()
            if not k.upper().startswith(("PG", "TANKEI_", "DATABASE_URL", "UVICORN_"))} | {
                "PYTHONDONTWRITEBYTECODE": "1"}


def sample_config():
    return {
        "TANKEI_ENV": "test",
        "TANKEI_DB_HOST": "127.0.0.1",
        "TANKEI_DB_PORT": "49152",
        "TANKEI_DB_NAME": "tankei_test",
        "TANKEI_DB_USER": "tankei_app",
        "TANKEI_DB_PASSWORD": secrets.token_hex(32),
    }


class StartupTest(unittest.TestCase):
    def test_missing_configuration_exits_before_serving(self):
        result = subprocess.run(
            [sys.executable, "-m", "tankei_core", "serve"], cwd=CORE,
            env=clean_env(), capture_output=True, timeout=10,
        )
        self.assertEqual(result.stderr.strip(), b"TANKEI_CONFIG_INVALID")
        self.assertEqual(result.returncode, 2)
        self.assertFalse(result.stdout)

    def test_every_setting_is_required(self):
        from tankei_core.config import Config, ConfigError

        env = sample_config()
        for key in env:
            with self.subTest(key=key), self.assertRaises(ConfigError):
                Config.read({k: v for k, v in env.items() if k != key}, migration=False)

    def test_no_fallback_or_target_override(self):
        from tankei_core.config import Config, ConfigError

        for key, value in (
            ("TANKEI_ENV", "staging"), ("TANKEI_DB_NAME", "postgres"),
            ("TANKEI_DB_NAME", "tankei_test_other"), ("TANKEI_DB_HOST", "localhost"),
            ("TANKEI_DB_PORT", "5432"), ("TANKEI_DB_PORT", "50000,50001"),
            ("TANKEI_DB_PORT", "65536"), ("TANKEI_DB_PASSWORD", " "),
            ("TANKEI_DB_USER", "postgres"), ("PGSERVICE", "other"),
            ("PGHOSTADDR", "192.0.2.1"), ("PGOPTIONS", "-c role=postgres"),
            ("DATABASE_URL", "postgresql://example.invalid"),
        ):
            with self.subTest(key=key), self.assertRaises(ConfigError):
                Config.read(sample_config() | {key: value}, migration=False)

    def test_production_selects_dedicated_database(self):
        from tankei_core.config import Config

        env = sample_config() | {
            "TANKEI_ENV": "production",
            "TANKEI_DB_NAME": "tankei",
            "TANKEI_DB_PORT": "5432",
        }
        config = Config.read(env, migration=False)
        self.assertEqual(config.database, "tankei")

    def test_role_separation_and_secret_redaction(self):
        from tankei_core.config import Config, ConfigError

        env = sample_config()
        for migration, role in ((False, "tankei_app"), (True, "tankei_migrator")):
            settings = env | {"TANKEI_DB_USER": role}
            config = Config.read(settings, migration=migration)
            self.assertNotIn(env["TANKEI_DB_PASSWORD"], repr(config))
            with self.assertRaises(ConfigError):
                Config.read(settings, migration=not migration)

    def test_missing_or_modified_revision_is_not_ready(self):
        from tankei_core.database import DatabaseError, MIGRATIONS, check_history

        complete = [(i, step.checksum) for i, step in enumerate(MIGRATIONS, 1)]
        self.assertGreaterEqual(len(complete), 2)
        self.assertEqual(check_history(complete, ready=True), len(complete))
        for history in ([], complete[:-1], complete[1:], [(1, "invalid")],
                        complete + [(len(complete) + 1, "unknown")]):
            with self.subTest(history=history), self.assertRaises(DatabaseError):
                check_history(history, ready=True)
