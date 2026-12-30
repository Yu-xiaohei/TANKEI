"""Exercise the optional Alibaba Cloud STS client with synthetic credentials, no network."""

import getpass
import io
import json
import os
import secrets
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import requests
from alibabacloud_credentials.client import Client as Credentials
from alibabacloud_credentials.provider.static_ak import StaticAKCredentialsProvider
from alibabacloud_sts20150401.client import Client
from alibabacloud_tea_openapi.client import DaraCore

from tankei_core.device_pnvs import AliyunSts
from test_core_device_pnvs import synthetic_credentials

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import pnvs_role
from pnvs_role import prepare_sms_role


class RoleSdkTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"DEBUG": "", "SSLKEYLOGFILE": ""}))
        self.account = "1" + str(secrets.randbelow(10**15)).zfill(15)
        self.role = f"acs:ram::{self.account}:role/tankei.sms-lab"
        self.fields = synthetic_credentials()
        self.provider = StaticAKCredentialsProvider(access_key_id=secrets.token_hex(12),
                                                   access_key_secret=secrets.token_hex(16))
        self.prepare_request = DaraCore.do_action
        self.transport = self.enterContext(patch.object(DaraCore, "do_action", side_effect=TimeoutError))
        self.status = {"GetCallerIdentity": 200, "AssumeRole": 200}
        self.identity_type = "RAMUser"

    def respond(self, params, request, runtime):
        if params.action == "GetCallerIdentity":
            body = {"IdentityType": self.identity_type, "AccountId": self.account}
        else:
            body = {"AssumedRoleUser": {"Arn": self.role + "/" + request.query["RoleSessionName"]},
                    "Credentials": self.fields}
        return {"headers": {}, "statusCode": self.status[params.action],
                "body": {"RequestId": secrets.token_hex(16), **body}}

    def test_sdk_serializes_only_the_restricted_role_and_returns_temporary_credentials(self):
        with patch.object(Client, "call_api", side_effect=self.respond) as call_api:
            result = prepare_sms_role(self.provider, self.role)
        self.assertTrue(result == AliyunSts.from_credentials(self.fields))
        self.assertEqual([call.args[0].action for call in call_api.call_args_list],
                         ["GetCallerIdentity", "AssumeRole"])
        for call in call_api.call_args_list:
            params, request, runtime = call.args
            self.assertEqual((params.protocol, params.method, params.version), ("HTTPS", "POST", "2015-04-01"))
            self.assertIs(runtime.autoretry, False)
            self.assertEqual(runtime.max_attempts, 1)
            self.assertIs(runtime.ignore_ssl, False)
        query = call_api.call_args.args[1].query
        self.assertEqual(query["RoleArn"], self.role)
        self.assertEqual(query["DurationSeconds"], "900")
        self.assertEqual(json.loads(query["Policy"])["Statement"], [
            {"Effect": "Allow", "Action": ["dypns:SendSmsVerifyCode"], "Resource": "*"},
        ])

    def test_sdk_error_never_uses_an_otherwise_valid_response_body(self):
        for action, count in (("GetCallerIdentity", 1), ("AssumeRole", 2)):
            self.status[action] = 403
            with patch.object(Client, "call_api", side_effect=self.respond) as call_api:
                self.assertIsNone(prepare_sms_role(self.provider, self.role))
            self.assertEqual(call_api.call_count, count)
            self.status[action] = 200

    def test_main_account_does_not_attempt_an_exchange(self):
        self.identity_type = "Account"
        with patch.object(Client, "call_api", side_effect=self.respond) as call_api:
            self.assertIsNone(prepare_sms_role(self.provider, self.role))
        self.assertEqual(call_api.call_count, 1)
        self.assertEqual(call_api.call_args.args[0].action, "GetCallerIdentity")

    def test_no_implicit_provider_and_no_raw_key_inputs(self):
        for invalid in (None, {}, secrets.token_hex(12), Credentials(provider=self.provider)):
            self.assertIsNone(prepare_sms_role(invalid, self.role))
        self.transport.assert_not_called()

    def test_sdk_debug_output_is_not_permitted(self):
        with patch.dict(os.environ, {"DEBUG": "SDK"}):
            self.assertIsNone(prepare_sms_role(self.provider, self.role))
        self.transport.assert_not_called()

    def test_timeout_stops_at_one_signed_https_request_to_the_fixed_sts_endpoint(self):
        with patch.dict(os.environ, {"ALIBABA_CLOUD_ENDPOINT_SUFFIX": "invalid.example"}):
            self.assertIsNone(prepare_sms_role(self.provider, self.role))
        self.assertEqual(self.transport.call_count, 1)
        request, options = self.transport.call_args.args
        self.assertEqual(request.protocol.lower(), "https")
        self.assertEqual(request.headers["host"], "sts.cn-hangzhou.aliyuncs.com")
        self.assertEqual(request.headers["x-acs-action"], "GetCallerIdentity")
        self.assertTrue(any(k.lower() == "authorization" for k in request.headers))
        self.assertIs(options["ignoreSSL"], False)
        self.assertIs(options["retryOptions"].retryable, False)

    def run_check(self, inputs, expected, *, interactive=True, args=("--check",), hint=None):
        with (patch.object(sys, "argv", ["pnvs_role.py", *args]),
              patch.object(sys, "stdin", io.StringIO()) as stdin,
              patch.object(sys, "stdout", io.StringIO()) as stdout,
              patch.object(sys, "stderr", io.StringIO()) as stderr,
              patch.object(getpass, "getpass", side_effect=inputs) as prompt):
            for stream in (stdin, stdout, stderr):
                stream.isatty = lambda: interactive
            code = pnvs_role.main()
        self.assertEqual(code == 0, expected == "STS_OK")
        output = stdout.getvalue()
        self.assertEqual(output.strip().splitlines()[-1], expected)
        self.assertEqual(stderr.getvalue(), "")
        if hint:
            self.assertIn(hint, output)
        for value in (self.account, self.role, self.provider.access_key_id,
                      self.provider.access_key_secret, *self.fields.values()):
            self.assertNotIn(value, output + str(prompt.call_args_list))
        return prompt.call_count

    def inputs(self):
        return [self.role, self.provider.access_key_id, self.provider.access_key_secret]

    def test_console_passes_explicit_inputs_and_only_reports_status(self):
        with (patch.object(Client, "call_api", side_effect=self.respond) as api,
              patch.object(StaticAKCredentialsProvider, "__init__", autospec=True,
                           side_effect=StaticAKCredentialsProvider.__init__) as provider):
            self.assertEqual(self.run_check(self.inputs(), "STS_OK"), 3)
        self.assertEqual(provider.call_args.kwargs, {"access_key_id": self.provider.access_key_id,
                                                     "access_key_secret": self.provider.access_key_secret})
        self.assertEqual([call.args[0].action for call in api.call_args_list],
                         ["GetCallerIdentity", "AssumeRole"])
        self.assertEqual(api.call_args.args[1].query["RoleArn"], self.role)

    def test_console_checks_its_launch_context_before_prompting(self):
        for args in ((), ("--check", "extra")):
            self.assertEqual(self.run_check([], "STS_SETUP", args=args), 0)
        self.assertEqual(self.run_check([], "STS_SETUP", interactive=False), 0)
        for env in ({"DEBUG": "SDK"}, {"SSLKEYLOGFILE": "not-a-log"}):
            with patch.dict(os.environ, env):
                self.assertEqual(self.run_check([], "STS_SETUP"), 0)
        self.transport.assert_not_called()

    def test_console_accepts_mixed_case_role_and_preserves_spelling(self):
        self.role = self.role.replace("tankei.sms-lab", "Example.Role-01")
        with patch.object(Client, "call_api", side_effect=self.respond) as api:
            self.assertEqual(self.run_check(self.inputs(), "STS_OK"), 3)
        self.assertEqual(api.call_args.args[1].query["RoleArn"], self.role)

    def test_console_ignores_only_outer_horizontal_padding(self):
        fields = [f" \t{value}\u3000" for value in self.inputs()]
        with (patch.object(Client, "call_api", side_effect=self.respond) as api,
              patch.object(StaticAKCredentialsProvider, "__init__", autospec=True,
                           side_effect=StaticAKCredentialsProvider.__init__) as provider):
            self.assertEqual(self.run_check(fields, "STS_OK"), 3)
        self.assertEqual(api.call_args.args[1].query["RoleArn"], self.role)
        self.assertEqual(provider.call_args.kwargs, {"access_key_id": self.provider.access_key_id,
                                                     "access_key_secret": self.provider.access_key_secret})

    def test_console_refuses_empty_fields_and_does_not_fall_back_to_the_environment(self):
        with patch.object(pnvs_role, "StaticAKCredentialsProvider") as provider:
            for index, status in enumerate(("STS_INPUT_ARN", "STS_INPUT_ID", "STS_INPUT_SECRET")):
                for bad in ("", "  ", "\x16", "invalid\nfield", "two fields", self.inputs()[index] + "\r"):
                    data = self.inputs()
                    data[index] = bad
                    self.assertEqual(self.run_check(data, status, hint=f"第 {index + 1} 项"), index + 1)
            provider.assert_not_called()
        self.transport.assert_not_called()

    def test_console_rejects_user_arn_role_name_and_masked_values_before_sending(self):
        for wrong in (self.role.replace(":role/", ":user/"), "Example-Role", self.role + "/session",
                      self.role.replace("tankei", "\u212aey"), self.role + "*"):
            self.assertEqual(self.run_check([wrong], "STS_INPUT_ARN", hint="完整角色 ARN"), 1)
        self.assertEqual(self.run_check([self.role, "AK****"], "STS_INPUT_ID", hint="AccessKey ID"), 2)
        self.assertEqual(self.run_check(self.inputs()[:2] + ["********"], "STS_INPUT_SECRET",
                                        hint="AccessKey Secret"), 3)
        self.transport.assert_not_called()

    def test_console_cancellation_and_unsafe_echo_never_send(self):
        def echo_warning(*args):
            import warnings
            warnings.warn("no secure terminal", getpass.GetPassWarning)

        for error in (KeyboardInterrupt(), EOFError()):
            self.assertEqual(self.run_check([self.role, error], "STS_CANCELLED"), 2)
        self.assertEqual(self.run_check(echo_warning, "STS_SETUP"), 1)
        self.transport.assert_not_called()

    def test_console_separates_identity_and_exchange_failure_without_disclosing_errors(self):
        for identity in ("Account", "AssumedRoleUser"):
            self.identity_type = identity
            with patch.object(Client, "call_api", side_effect=self.respond) as api:
                self.run_check(self.inputs(), "STS_IDENTITY")
                self.assertEqual(api.call_count, 1)
        self.identity_type = "RAMUser"
        self.status["AssumeRole"] = 403
        with patch.object(Client, "call_api", side_effect=self.respond) as api:
            self.run_check(self.inputs(), "STS_ROLE")
            self.assertEqual(api.call_count, 2)
        self.transport.side_effect = TimeoutError(self.provider.access_key_secret)
        self.run_check(self.inputs(), "STS_IDENTITY")
        self.assertEqual(self.transport.call_count, 1)

    def test_console_does_not_print_sdk_diagnostics(self):
        def noisy(*args):
            print(self.provider.access_key_id)
            print(self.provider.access_key_secret, file=sys.stderr)
            raise RuntimeError(self.provider.access_key_secret)

        with patch.object(Client, "call_api", side_effect=noisy):
            self.run_check(self.inputs(), "STS_IDENTITY")
        self.transport.assert_not_called()

    def test_console_accepts_synthetic_https_responses_through_the_sdk(self):
        def respond(request, **kwargs):
            if request.headers["x-acs-action"] == "GetCallerIdentity":
                body = {"IdentityType": "RAMUser", "AccountId": self.account}
            else:
                query = parse_qs(urlsplit(request.url).query)
                arn = self.role + "/" + query["RoleSessionName"][0]
                body = {"AssumedRoleUser": {"Arn": arn}, "Credentials": self.fields}
            response = requests.Response()
            response.status_code = 200
            response._content = json.dumps(body).encode()
            response.headers["Content-Type"] = "application/json"
            return response

        with patch.object(requests.Session, "send", side_effect=respond) as send:
            self.transport.side_effect = self.prepare_request
            self.run_check(self.inputs(), "STS_OK")
        self.assertEqual([call.args[0].headers["x-acs-action"] for call in send.call_args_list],
                         ["GetCallerIdentity", "AssumeRole"])
        for call in send.call_args_list:
            url = urlsplit(call.args[0].url)
            self.assertEqual((url.scheme, url.netloc), ("https", "sts.cn-hangzhou.aliyuncs.com"))
            self.assertIs(call.kwargs["verify"], True)
            self.assertEqual(call.kwargs["timeout"], (5.0, 5.0))
