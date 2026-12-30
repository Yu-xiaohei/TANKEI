"""A-11 operator trial: synthetic identity and loopback only, no live allowance."""

import getpass
import io
import json
import os
import secrets
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from alibabacloud_sts20150401.client import Client

from test_core_cluster import ROOT
from test_core_device_pnvs import loopback_pnvs, synthetic_credentials
from tankei_core.device_pnvs import AliyunSts

sys.path.insert(0, str(ROOT / "scripts"))
import pnvs_trial as trial


class TrialFixture(unittest.TestCase):
    def setUp(self):
        base = ROOT / ".agent-tmp"
        base.mkdir(exist_ok=True)
        prefix = datetime.now().strftime("tmp_pnvs_trial_%Y%m%d_%H%M%S_")
        self.local = Path(self.enterContext(tempfile.TemporaryDirectory(dir=base, prefix=prefix))).resolve()
        self.enterContext(patch.object(trial, "LOCAL", self.local))
        self.enterContext(patch.dict(os.environ, {"DEBUG": "", "SSLKEYLOGFILE": ""}))
        self.profile = self.local / "a11-pnvs.json"
        self.marker = self.local / "a11-pnvs.used"
        self.policy = {"role": "Example.SMS-Lab", "limit_cny": "0.08"}
        self.profile.write_text(json.dumps(self.policy), encoding="utf-8")
        self.account = "1" + str(secrets.randbelow(10**15)).zfill(15)
        self.role = f"acs:ram::{self.account}:role/{self.policy['role']}"
        self.fields = synthetic_credentials()
        self.key_id, self.secret = secrets.token_hex(12), secrets.token_hex(16)
        self.phone = "13" + str(secrets.randbelow(10**9)).zfill(9)
        self.password = secrets.token_urlsafe(20)
        self.sign = "隔离测试"
        self.api = self.enterContext(patch.object(Client, "call_api", side_effect=self.respond))
        self.transport = self.enterContext(patch("tankei_core.device_pnvs.HTTPSConnection", autospec=True))

    def respond(self, params, request, runtime):
        if params.action == "GetCallerIdentity":
            body = {"IdentityType": "RAMUser", "AccountId": self.account}
        else:
            body = {"AssumedRoleUser": {"Arn": self.role + "/" + request.query["RoleSessionName"]},
                    "Credentials": self.fields}
        return {"headers": {}, "statusCode": 200, "body": body}

    def inputs(self):
        return [self.sign, "100001", "0.06", self.phone, self.phone, self.password,
                self.password, self.role, self.key_id, self.secret, "SEND"]

    def invoke(self, values, expected, *, interactive=True, args=("--trial",), hint=None, main=trial.main):
        with (patch.object(sys, "argv", ["pnvs_trial.py", *args]),
              patch.object(sys, "stdin", io.StringIO()) as stdin,
              patch.object(sys, "stdout", io.StringIO()) as stdout,
              patch.object(sys, "stderr", io.StringIO()) as stderr,
              patch.object(getpass, "getpass", side_effect=values) as prompt):
            for stream in (stdin, stdout, stderr):
                stream.isatty = lambda: interactive
            code = main()
        self.assertEqual(stdout.getvalue().strip().splitlines()[-1], expected)
        if hint:
            self.assertIn(hint, stdout.getvalue())
        self.assertEqual(code == 0, expected in ("SMS_ACCEPTED", "LOGIN_OK"))
        self.assertEqual(stderr.getvalue(), "")
        visible = stdout.getvalue() + str(prompt.call_args_list)
        for value in (self.role, self.account, self.phone, self.sign, self.password,
                      self.key_id, self.secret, *self.fields.values()):
            self.assertNotIn(value, visible)
        return prompt.call_count


class SmsTrialTest(TrialFixture):
    def test_noninteractive_debug_or_unexpected_invocation_never_prompts(self):
        self.assertEqual(self.invoke([], "SMS_SETUP", interactive=False), 0)
        self.assertEqual(self.invoke([], "SMS_SETUP", args=()), 0)
        self.assertEqual(self.invoke([], "SMS_SETUP", args=("--trial", "extra")), 0)
        for key in ("SSLKEYLOGFILE", "TANKEI_TEST_PG_BIN", "PGSERVICE", "DEBUG"):
            with patch.dict(os.environ, {key: "sdk"}):
                self.assertEqual(self.invoke([], "SMS_SETUP"), 0)
        self.api.assert_not_called()
        self.transport.assert_not_called()

    def test_missing_or_malformed_local_limits_never_allow_a_trial(self):
        self.profile.unlink()
        self.assertEqual(self.invoke([], "SMS_SETUP"), 0)
        for invalid in ({}, None, {"extra": 1, **self.policy}, {**self.policy, "role": "*"},
                        *({**self.policy, "limit_cny": v} for v in (0.08, "NaN", "-1", "1e6", "0", "0.101"))):
            self.profile.write_text(json.dumps(invalid), encoding="utf-8")
            self.assertEqual(self.invoke([], "SMS_SETUP"), 0)
        self.profile.write_text('{"limit_cny":"0.01",' + json.dumps(self.policy)[1:], encoding="utf-8")
        self.assertEqual(self.invoke([], "SMS_SETUP"), 0)
        self.assertFalse(self.marker.exists())
        self.api.assert_not_called()
        self.transport.assert_not_called()

    def test_bad_route_cost_or_password_stops_before_identity_and_allowance(self):
        for index, status, bad_values in (
                (0, "SMS_SIGN", ["", "【隔离测试】", "a\tb", "x" * 65]),
                (1, "SMS_TEMPLATE", ["100002", "", "100001 extra"]),
                (2, "SMS_COST", ["0", "0.000", "0.080001", "0.0800001", "-0.01", "NaN", "6e-2", "0,06", "0.09"]),
                (3, "SMS_PHONE", ["", "+86" + self.phone, "13" + "０" * 9]),
                (4, "SMS_PHONE", [self.phone[:-1] + str((int(self.phone[-1]) + 1) % 10)]),
                (5, "SMS_PASSWORD", ["", "short", " " * 15]),
                (6, "SMS_PASSWORD", [self.password + "x"]),
                (7, "STS_INPUT_ARN", [self.role + "-other", self.role.lower()])):
            for value in bad_values:
                with self.subTest(field=index, status=status):
                    self.assertEqual(self.invoke(self.inputs()[:index] + [value], status), index + 1)
        self.api.assert_not_called()
        self.transport.assert_not_called()
        self.assertFalse(self.marker.exists())

    def test_cancellation_unsafe_echo_and_failed_sts_never_reserve(self):
        def bad_terminal(*args):
            import warnings
            warnings.warn("no secure terminal", getpass.GetPassWarning)

        self.invoke(bad_terminal, "SMS_SETUP")
        self.invoke([KeyboardInterrupt()], "SMS_CANCELLED")
        self.invoke([EOFError()], "SMS_CANCELLED")
        self.api.assert_not_called()
        self.api.side_effect = TimeoutError(self.secret)
        self.invoke(self.inputs(), "STS_IDENTITY")
        self.assertEqual(self.api.call_count, 1)
        self.transport.assert_not_called()
        self.assertFalse(self.marker.exists())

    def test_role_pin_uses_the_arn_suffix_not_the_console_display_name(self):
        self.role = self.role.lower()
        self.assertEqual(self.invoke(self.inputs()[:8], "STS_INPUT_ARN", hint="本机指定角色"), 8)
        self.assertEqual(self.invoke(self.inputs()[:7] + ["invalid"], "STS_INPUT_ARN", hint="完整角色 ARN"), 8)
        self.api.assert_not_called()
        self.assertFalse(self.marker.exists())

        self.policy["role"] = self.role.rsplit("/", 1)[-1]
        self.profile.write_text(json.dumps(self.policy), encoding="utf-8")
        self.assertEqual(self.invoke(self.inputs()[:-1] + [""], "SMS_CANCELLED"), 11)
        self.assertEqual(self.api.call_args.args[1].query["RoleArn"], self.role)
        self.transport.assert_not_called()
        self.assertFalse(self.marker.exists())

    def test_no_implicit_consent_even_with_valid_role_and_exact_price_cap(self):
        values = self.inputs()
        values[2] = self.policy["limit_cny"]
        values[-1] = ""
        self.assertEqual(self.invoke(values, "SMS_CANCELLED"), len(values))
        self.assertEqual(self.api.call_count, 2)
        self.transport.assert_not_called()
        self.assertFalse(self.marker.exists())

    def test_changed_limits_or_expiry_while_confirming_stop_before_database_and_claim(self):
        for change in ("expired", "withdrawn"):
            with self.subTest(change=change), patch.object(trial, "cluster") as database:
                self.profile.write_text(json.dumps(self.policy), encoding="utf-8")
                values = iter(self.inputs())

                def enter(_prompt):
                    value = next(values)
                    if value == "SEND":
                        if change == "expired":
                            usable.return_value = False
                        else:
                            self.profile.unlink()
                    return value

                with patch.object(AliyunSts, "usable_at", return_value=True) as usable:
                    self.invoke(enter, "SMS_SETUP")
                database.assert_not_called()
                self.transport.assert_not_called()
                self.assertFalse(self.marker.exists())

    def test_claim_write_failure_blocks_delivery_even_if_marker_was_created(self):
        with patch.object(os, "fsync", side_effect=OSError(self.secret)):
            with self.assertRaises(OSError):
                trial.claim_once()
        self.assertEqual(self.invoke([], "SMS_LOCKED"), 0)
        self.api.assert_not_called()
        self.transport.assert_not_called()

    def test_concurrent_launches_cannot_claim_the_same_allowance(self):
        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(lambda _: trial.claim_once(), range(12)))
        self.assertEqual(results.count(True), 1)
        self.assertEqual(results.count(False), 11)
        self.assertEqual(self.invoke([], "SMS_LOCKED"), 0)
        self.api.assert_not_called()
        self.transport.assert_not_called()

    def test_one_matching_login_request_and_no_second_launch(self):
        sts = AliyunSts.from_credentials(self.fields)
        local, sent = self.enterContext(loopback_pnvs(sts))

        def check_claim(*args, **kwargs):
            if not self.marker.is_file():
                raise AssertionError("missing claim at transport boundary")
            return local(*args, **kwargs)

        self.transport.side_effect = check_claim
        self.invoke(self.inputs(), "SMS_ACCEPTED")
        self.assertEqual(len(sent), 1)
        self.assertEqual(sent[0]["PhoneNumber"], [self.phone])
        self.assertEqual(sent[0]["TemplateCode"], ["100001"])
        self.assertEqual(sent[0]["SignName"], [self.sign])
        self.assertEqual(sent[0]["AutoRetry"], ["0"])
        self.assertEqual(sent[0]["ReturnVerifyCode"], ["false"])
        self.assertEqual(self.invoke([], "SMS_LOCKED"), 0)
        self.assertEqual(self.api.call_count, 2)
        self.transport.assert_called_once()
        self.assertEqual(self.marker.read_bytes(), b"reserved\n")

    def test_unknown_outcome_is_not_a_cancellation_or_permission_to_resend(self):
        client = self.transport.return_value
        client.getresponse.side_effect = TimeoutError(self.secret)
        self.invoke(self.inputs(), "SMS_UNKNOWN")
        self.assertEqual(self.invoke([], "SMS_LOCKED"), 0)
        client.request.assert_called_once()
        self.assertEqual(self.marker.read_bytes(), b"reserved\n")

    def test_interrupt_after_request_stays_locked_and_never_issues_a_session(self):
        client = self.transport.return_value
        client.getresponse.side_effect = KeyboardInterrupt()
        with patch.object(trial.DeviceOwnerLogin, "finish") as finish:
            self.invoke(self.inputs(), "SMS_UNKNOWN")
            self.assertEqual(self.invoke([], "SMS_LOCKED"), 0)
            finish.assert_not_called()
        client.request.assert_called_once()
        client.close.assert_called_once()
