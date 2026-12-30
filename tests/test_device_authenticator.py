"""A-11: local-only temporary authenticator, no owner account or external SMS."""

import base64
import contextlib
import hashlib
import io
import os
import struct
import subprocess
import sys
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

import pyotp

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import authenticator_trial as trial
sys.path.pop(0)


class AuthenticatorTrialTest(unittest.TestCase):
    def setUp(self):
        self.check = trial.Trial()
        self.addCleanup(self.check.close)
        self.phone = pyotp.parse_uri(self.check.uri())

    def test_unique_throwaway_label_and_secret_and_no_reusable_setup(self):
        self.assertEqual(self.phone.issuer, "TANKEI Lab")
        self.assertRegex(self.phone.name, r"^Test-[0-9A-F]{6}$")
        self.assertEqual((self.phone.interval, self.phone.digits), (30, 6))
        other = trial.Trial()
        self.addCleanup(other.close)
        self.assertFalse(self.phone.secret == pyotp.parse_uri(other.uri()).secret)
        self.assertFalse(self.phone.secret in repr(self.check))
        self.assertTrue(base64.b64decode(self.check.image(), validate=True).startswith(b"\x89PNG\r\n"))
        self.assertEqual(self.check.submit(self.phone.now()), "TOTP_OK")
        self.assertEqual(self.check.submit(self.phone.now()), "TOTP_CLOSED")
        self.assertIsNone(self.check.uri())

    def test_input_shape_and_three_mismatches_end_the_trial(self):
        for invalid in (None, "", "１２３４５６", "12345", "1234567"):
            self.assertEqual(self.check.submit(invalid), "TOTP_INPUT")
        now = trial.datetime.now(trial.UTC)
        valid = {self.phone.at(now, counter_offset=n) for n in (-1, 0, 1)}
        wrong = next(f"{n:06d}" for n in range(4) if f"{n:06d}" not in valid)
        for expected in ("TOTP_RETRY", "TOTP_RETRY", "TOTP_LIMIT"):
            self.assertEqual(self.check.submit(wrong), expected)
        self.assertEqual(self.check.submit(self.phone.now()), "TOTP_CLOSED")
        self.assertIsNone(self.check.uri())

    def test_deadline_and_cancel_are_terminal_even_with_a_fresh_code(self):
        with patch.object(trial, "monotonic", return_value=100):
            check = trial.Trial()
            phone = pyotp.parse_uri(check.uri())
        with patch.object(trial, "monotonic", return_value=400):
            self.assertIsNone(check.uri())
            self.assertEqual(check.submit(phone.now()), "TOTP_EXPIRED")
        self.assertIsNone(check.uri())
        self.check.close()
        self.assertEqual(self.check.submit(self.phone.now()), "TOTP_CLOSED")
        self.assertIsNone(self.check.uri())

    def test_error_and_invalid_invocation_never_print_inputs_or_open_a_second_trial(self):
        output = io.StringIO()
        with (contextlib.redirect_stdout(output), contextlib.redirect_stderr(output),
              patch.object(trial, "run_window", side_effect=RuntimeError(self.phone.secret)) as window):
            self.assertNotEqual(trial.main([]), 0)
            window.assert_not_called()
            self.assertNotEqual(trial.main(["--check"]), 0)
            self.assertEqual(window.call_count, 1)
        self.assertFalse(self.phone.secret in output.getvalue())
        self.assertIn("TOTP_SETUP", output.getvalue())

    def test_hidden_window_masks_limits_and_clears_input_without_network_or_account(self):
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        with (patch("socket.socket.connect", side_effect=AssertionError("unexpected network")),
              patch("psycopg.connect", side_effect=AssertionError("unexpected database"))):
            window = trial.CheckWindow(root, self.check)
            root.update_idletasks()
            size = root.winfo_reqwidth(), root.winfo_reqheight()
            self.assertTrue(root.bind("<Return>") and root.bind("<Escape>"))
            self.assertTrue(window.entry.cget("show"))
            self.assertFalse(int(window.entry.cget("exportselection")))
            window.entry.insert(0, "1234567")
            window.entry.insert(0, "１２３４５６")
            self.assertFalse(window.entry.get())
            window.verify()
            self.assertEqual(self.check.attempts_left, 3)
            now = trial.datetime.now(trial.UTC)
            valid = {self.phone.at(now, counter_offset=n) for n in (-1, 0, 1)}
            window.entry.insert(0, next(f"{n:06d}" for n in range(4) if f"{n:06d}" not in valid))
            window.verify()
            self.assertFalse(window.entry.get())
            root.update_idletasks()
            self.assertEqual(size, (root.winfo_reqwidth(), root.winfo_reqheight()))
            window.entry.insert(0, self.phone.now())
            root.after_idle(window.verify)
            root.mainloop()
            self.assertEqual(window.status, "TOTP_OK")
            self.assertFalse(window.entry.get())
            self.assertTrue(window.image.transparency_get(0, 0))
            self.assertIsNone(self.check.uri())

    def test_rendered_qr_matches_temporary_uri_in_pinned_independent_reader(self):
        jar = Path(os.environ["TANKEI_TEST_ZXING"]).resolve(strict=True)
        self.assertEqual(hashlib.sha256(jar.read_bytes()).hexdigest(),
                         "79f35eddfe9d72b3a0c84324a712d6fd4c14263e34cff15cb2ab1f3fad6e5392")
        reader = Path(__file__).with_name("test_device_authenticator_qr.java")
        java = Path(os.environ["JAVA_HOME"]) / "bin" / "java"
        uri = self.check.uri().encode("utf-8")
        for scale in (4, 5):
            image = base64.b64decode(self.check.image(scale), validate=True)
            data = struct.pack(">H", len(uri)) + uri + image
            result = subprocess.run([java, "-Djava.awt.headless=true", "-cp", jar, reader],
                                    input=data, capture_output=True, timeout=20)
            self.assertEqual(result.returncode, 0)
            self.assertFalse(result.stdout)
