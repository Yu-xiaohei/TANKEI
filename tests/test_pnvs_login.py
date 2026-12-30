"""A-11: isolated three-factor operator, synthetic identities and local HTTPS only."""

import json
import os
import time
import tkinter as tk
from tkinter import font
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from unittest.mock import patch

import pyotp

from test_pnvs_trial import TrialFixture
from test_core_device_pnvs import loopback_pnvs
from tankei_core.device_login import DeviceOwnerLogin, Ticket
from tankei_core.device_pnvs import AliyunSts
import authenticator_trial
import pnvs_login as login
import pnvs_trial


class LoginTrialTest(TrialFixture):
    def setUp(self):
        super().setUp()
        self.marker.write_bytes(b"reserved\n")
        self.grant = self.local / "a11-login.json"
        self.used = self.local / "a11-login.used"
        self.limits = {"scope": "isolated-login", "count": 1, "limit_cny": "0.10"}
        self.grant.write_text(json.dumps(self.limits), encoding="utf-8")
        self.register = self.enterContext(patch.object(login, "run_window", side_effect=self.scan))
        self.window = self.enterContext(patch.object(login, "run_login", side_effect=self.interact))
        self.action = "success"
        self.sent = []

    def run_trial(self, expected, *, args=("--login-trial",), interactive=True):
        return self.invoke(self.inputs()[:-1], expected, args=args, interactive=interactive, main=login.main)

    def test_requires_separate_explicit_grant_and_safe_interactive_terminal(self):
        self.assertEqual(self.run_trial("LOGIN_SETUP", args=("--trial",)), 0)
        self.assertEqual(self.run_trial("LOGIN_SETUP", interactive=False), 0)
        for key in ("TANKEI_TEST_PG_BIN", "PGSERVICE", "DATABASE_URL", "SSLKEYLOGFILE", "DEBUG"):
            with patch.dict(os.environ, {key: "sdk"}):
                self.assertEqual(self.run_trial("LOGIN_SETUP"), 0)
        self.grant.unlink()
        self.assertEqual(self.run_trial("LOGIN_SETUP"), 0)
        for change in ({"scope": "sms"}, {"count": 2}, {"count": True}, {"count": 1.0},
                       {"limit_cny": "0.101"}, {"automatic": True}):
            self.grant.write_text(json.dumps(self.limits | change), encoding="utf-8")
            self.assertEqual(self.run_trial("LOGIN_SETUP"), 0)
        self.api.assert_not_called()
        self.transport.assert_not_called()
        self.assertFalse(self.used.exists())

    def test_lower_of_both_cost_limits_and_exact_role_apply_before_sts(self):
        self.invoke(self.inputs()[:2] + ["0.09"], "SMS_COST", args=("--login-trial",), main=login.main)
        self.grant.write_text(json.dumps(self.limits | {"limit_cny": "0.04"}), encoding="utf-8")
        self.run_trial("SMS_COST")
        self.grant.write_text(json.dumps(self.limits), encoding="utf-8")
        self.role += "-wrong"
        self.run_trial("STS_INPUT_ARN")
        self.api.assert_not_called()
        self.assertFalse(self.used.exists())

    def test_login_allowance_is_exclusive_and_separate_from_sms_trial(self):
        with ThreadPoolExecutor(max_workers=6) as pool:
            winners = list(pool.map(lambda _: login.claim_login(), range(12)))
        self.assertEqual(winners.count(True), 1)
        self.assertEqual(self.run_trial("LOGIN_LOCKED"), 0)
        self.assertEqual(self.invoke([], "SMS_LOCKED"), 0)
        self.assertEqual(self.marker.read_bytes(), b"reserved\n")
        self.assertEqual(self.used.read_bytes(), b"reserved\n")
        self.api.assert_not_called()

    def test_window_holds_old_interval_blocks_double_send_and_fits_longest_prompt(self):
        root = tk.Tk()
        root.withdraw()
        self.addCleanup(root.destroy)
        requests = []
        now = datetime.now(UTC)

        def sent():
            requests.append(True)
            return Ticket("unused", "web", now + timedelta(minutes=5))

        window = login.LoginWindow(root, "Setup-FFFFFF", "0.099999", now + timedelta(seconds=30), None, sent)
        root.update_idletasks()
        label_font = font.Font(root=root, font=window.hint.cget("font"))
        width = window.hint.winfo_reqwidth()
        self.assertLessEqual(max(label_font.measure(line) for line in window.hint.cget("text").splitlines()), width)
        self.assertTrue(root.bind("<Return>") and root.bind("<Escape>"))
        window.consent.insert(0, "send")
        window.submit()
        self.assertFalse(requests)
        self.assertIn("SEND", window.hint.cget("text"))
        window.consent.insert(0, "SEND")
        window.submit()
        window.submit()
        self.assertEqual(requests, [True])
        self.assertEqual(str(window.button.cget("state")), "disabled")
        self.assertEqual(str(window.totp.cget("state")), "disabled")
        window.totp.insert(0, "123456")
        self.assertFalse(window.totp.get())
        window.next_code = now
        window.tick()
        root.update_idletasks()
        self.assertEqual(str(window.totp.cget("state")), "normal")
        self.assertEqual(str(window.button.cget("state")), "normal")
        self.assertEqual(width, window.hint.winfo_reqwidth())
        window.sms.insert(0, "１２３４５６")
        window.totp.insert(0, "1234567")
        self.assertFalse(window.sms.get() or window.totp.get())
        window.cancel()
        self.assertEqual(window.status, "LOGIN_STOPPED")
        window.submit()
        self.assertEqual(requests, [True])
        self.assertFalse(self.used.exists())

    def scan(self, check):
        root = tk.Tk()
        root.withdraw()
        try:
            self.phone_otp = pyotp.parse_uri(check.setup.uri())
            self.assertRegex(self.phone_otp.name, r"^Setup-[0-9A-F]{6}$")
            window = authenticator_trial.CheckWindow(root, check)
            root.update_idletasks()
            self.assertTrue(window.entry.cget("show"))
            if self.action == "cancel_scan":
                window.cancel()
            else:
                # Like the console fixture, register a phone one interval behind.
                remaining = 30 - time.time() % 30
                if remaining < 2:
                    time.sleep(remaining + 0.05)
                self.initial = self.phone_otp.at(datetime.now(UTC), counter_offset=-1)
                if self.action == "bad_scan":
                    invalid = {self.initial, self.phone_otp.now()}
                    self.initial = next(f"{n:06d}" for n in range(3) if f"{n:06d}" not in invalid)
                window.entry.insert(0, self.initial)
                window.verify()
            self.assertIsNone(check.setup.uri())
            self.assertFalse(window.entry.get())
            self.assertTrue(window.image.transparency_get(0, 0))
            return window.status
        finally:
            root.destroy()

    def interact(self, *args):
        root = tk.Tk()
        root.withdraw()
        try:
            window = login.LoginWindow(root, *args)
            root.update_idletasks()
            self.assertFalse(self.used.exists())
            self.assertFalse(self.sent)
            window.submit()
            self.assertFalse(self.used.exists())
            if self.action == "cancel":
                window.cancel()
                return window.status
            if self.action == "withdraw":
                self.grant.unlink()
            window.consent.insert(0, "SEND")
            # Use Tk's callback boundary so failed reservations also close the window and timer.
            window.button.invoke()
            if not self.sent:
                return window.status
            self.assertTrue(self.used.is_file())
            self.assertEqual(len(self.sent), 1)
            self.assertEqual(self.sent[0]["PhoneNumber"], [self.phone])
            self.assertEqual(self.sent[0]["AutoRetry"], ["0"])
            self.assertTrue(window.sms.cget("show") and window.totp.cget("show"))
            if self.action == "stop":
                window.cancel()
                return window.status
            if self.action == "expired":
                window.deadline = datetime.now(UTC) - timedelta(seconds=1)
                window.tick()
                return window.status
            code = json.loads(self.sent[0]["TemplateParam"][0])["code"]
            if self.action not in ("wrong", "corrected"):
                window.sms.insert(0, code)
                window.totp.insert(0, self.phone_otp.now())
                root.after_idle(window.submit)
                timeout = root.after(5000, window.cancel)
                try:
                    root.mainloop()
                finally:
                    root.after_cancel(timeout)
                self.assertFalse(root.tk.call("after", "info"))
                self.assertFalse(window.sms.get() or window.totp.get())
                return window.status
            wrong = f"{(int(code) + 1) % 1_000_000:06d}"
            for attempt in range(3):
                window.sms.insert(0, wrong if self.action == "wrong" or attempt == 0 else code)
                window.totp.insert(0, self.initial if attempt == 1 else self.phone_otp.now())
                window.submit()
                self.assertFalse(window.sms.get() or window.totp.get())
            return window.status
        finally:
            self.addCleanup(self.assertFalse, root.tk.call("after", "info"), "orphaned login timer")
            root.destroy()

    def local_delivery(self):
        local, self.sent = self.enterContext(loopback_pnvs(AliyunSts.from_credentials(self.fields)))

        def deliver(*args, **kwargs):
            if self.used.read_bytes() != b"reserved\n":
                raise AssertionError("request before durable reservation")
            return local(*args, **kwargs)

        self.transport.side_effect = deliver

    def test_no_sms_before_registration_and_explicit_confirmation(self):
        for action, status in (("cancel_scan", "LOGIN_CANCELLED"), ("bad_scan", "LOGIN_ENROLL"),
                               ("cancel", "LOGIN_CANCELLED"), ("withdraw", "LOGIN_SETUP")):
            with self.subTest(action=action):
                self.action = action
                self.run_trial(status)
                self.assertFalse(self.used.exists())
                self.transport.assert_not_called()
                self.assertEqual(self.marker.read_bytes(), b"reserved\n")

    def test_register_one_sms_reject_wrong_and_reused_codes_login_then_verify_logout(self):
        self.local_delivery()
        self.action = "corrected"
        states = []
        status = DeviceOwnerLogin.status

        def observe(issuer, key, client):
            result = status(issuer, key, client)
            states.append(result is not None)
            return result

        with patch.object(DeviceOwnerLogin, "status", observe):
            self.run_trial("LOGIN_OK")
        self.assertEqual(states, [True, False])
        self.assertEqual(self.run_trial("LOGIN_LOCKED"), 0)
        self.assertEqual(self.api.call_count, 2)
        self.transport.assert_called_once()
        self.assertFalse(pnvs_trial.claim_once())

    def test_first_correct_entry_closes_window_and_cannot_be_reopened(self):
        self.local_delivery()
        self.run_trial("LOGIN_OK")
        self.assertEqual(self.run_trial("LOGIN_LOCKED"), 0)
        self.transport.assert_called_once()

    def test_three_mismatches_never_resend(self):
        self.local_delivery()
        self.action = "wrong"
        self.run_trial("LOGIN_CODES")
        self.assertEqual(self.run_trial("LOGIN_LOCKED"), 0)
        self.transport.assert_called_once()

    def test_expired_window_never_verifies(self):
        self.local_delivery()
        self.action = "expired"
        with patch.object(DeviceOwnerLogin, "finish") as finish:
            self.run_trial("LOGIN_EXPIRED")
            finish.assert_not_called()
        self.transport.assert_called_once()

    def test_timeout_after_reservation_never_reopens_the_allowance(self):
        self.transport.return_value.getresponse.side_effect = TimeoutError(self.secret)
        self.run_trial("LOGIN_UNKNOWN")
        self.assertEqual(self.run_trial("LOGIN_LOCKED"), 0)
        self.transport.return_value.request.assert_called_once()

    def test_failed_durable_write_stops_before_transport_and_retains_lock(self):
        with patch.object(os, "fsync", side_effect=OSError(self.secret)):
            self.run_trial("LOGIN_UNKNOWN")
        self.assertEqual(self.run_trial("LOGIN_LOCKED"), 0)
        self.transport.assert_not_called()

    def test_cancellation_after_send_never_reopens_the_allowance(self):
        self.local_delivery()
        self.action = "stop"
        self.run_trial("LOGIN_STOPPED")
        self.assertEqual(self.run_trial("LOGIN_LOCKED"), 0)
        self.transport.assert_called_once()

    def test_unconfirmed_logout_cannot_complete(self):
        self.local_delivery()
        with patch.object(DeviceOwnerLogin, "logout", return_value=False):
            self.run_trial("LOGIN_SESSION")
        self.assertEqual(self.run_trial("LOGIN_LOCKED"), 0)
        self.transport.assert_called_once()

    def test_lost_status_confirmation_still_logs_out_without_claiming_success(self):
        self.local_delivery()
        logout = DeviceOwnerLogin.logout
        revoked = []

        def observe(issuer, key):
            revoked.append(logout(issuer, key))
            return revoked[-1]

        with (patch.object(DeviceOwnerLogin, "status", side_effect=KeyboardInterrupt()),
              patch.object(DeviceOwnerLogin, "logout", observe)):
            self.run_trial("LOGIN_UNKNOWN")
        self.assertEqual(revoked, [True])
        self.assertEqual(self.run_trial("LOGIN_LOCKED"), 0)
        self.transport.assert_called_once()
