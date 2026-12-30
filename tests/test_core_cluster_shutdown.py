"""Only the fixture's own, fully stopped PostgreSQL may be removed."""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import test_core_cluster as fixture


class ShutdownTest(unittest.TestCase):
    def setUp(self):
        base = fixture.ROOT / ".agent-tmp"
        base.mkdir(exist_ok=True)
        self.assertEqual(base.resolve().parent, fixture.ROOT)
        self.parent = Path(self.enterContext(tempfile.TemporaryDirectory(
            dir=base, prefix="test_cluster_shutdown_")))
        self.marker = None
        self.stop_calls = 0

        def run(args, **kwargs):
            if "start" in args:
                data = Path(args[args.index("-D") + 1])
                data.mkdir()
                self.marker = data / "postmaster.pid"
                if self.simulate == "interrupted":
                    raise subprocess.TimeoutExpired("start", 1)
                self.marker.touch()
            elif "stop" in args:
                self.stop_calls += 1
                self.assertTrue(self.marker.exists())
                if self.simulate == "timeout":
                    raise subprocess.TimeoutExpired("pg_ctl", 1)
                if self.simulate == "stopped":
                    self.marker.unlink()
            return subprocess.CompletedProcess(args, 0)

        self.enterContext(patch.object(fixture, "ROOT", self.parent))
        self.enterContext(patch.dict(os.environ, {"TANKEI_TEST_PG_BIN": str(self.parent)}))
        self.enterContext(patch.object(fixture.subprocess, "check_output", return_value=b"postgres (PostgreSQL) 16.16"))
        self.enterContext(patch.object(fixture.subprocess, "run", side_effect=run))
        self.enterContext(patch.object(fixture, "bootstrap"))

    def test_interrupted_start_keeps_original_error_and_does_not_guess_a_pid(self):
        self.simulate = "interrupted"
        with self.assertRaises(subprocess.TimeoutExpired), fixture.cluster():
            self.fail("failed startup yielded a cluster")
        self.assertEqual(self.stop_calls, 0)
        self.assertTrue(self.marker.parent.exists())

    def test_timeout_keeps_the_directory(self):
        self.simulate = "timeout"
        with self.assertRaises(subprocess.TimeoutExpired), fixture.cluster():
            pass
        self.assertTrue(self.marker.is_file())

    def test_unverified_exit_keeps_the_directory(self):
        self.simulate = "marker_left"
        with self.assertRaises(RuntimeError), fixture.cluster():
            pass
        self.assertTrue(self.marker.is_file())

    def test_clean_exit_removes_only_the_fixture(self):
        self.simulate = "stopped"
        with fixture.cluster():
            self.assertTrue(self.marker.is_file())
        self.assertFalse(self.marker.parent.parent.exists())
        self.assertTrue(self.parent.is_dir())

    def test_restart_is_scoped_to_the_live_fixture(self):
        self.simulate = "stopped"
        with fixture.restartable_cluster() as (_, _, _, restart):
            self.assertTrue(self.marker.is_file())
            other = self.marker.parent.with_name("original")
            self.marker.parent.rename(other)
            self.marker.parent.mkdir()
            self.marker.touch()
            try:
                with self.assertRaises(RuntimeError):
                    restart()
            finally:
                self.marker.unlink()
                self.marker.parent.rmdir()
                other.rename(self.marker.parent)
        with self.assertRaises(RuntimeError):
            restart()
        self.assertEqual(self.stop_calls, 1)
