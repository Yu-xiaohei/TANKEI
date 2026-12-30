"""Exercise the optional Alibaba Cloud STS client with synthetic credentials, no network."""

import json
import os
import secrets
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

from alibabacloud_credentials.client import Client as Credentials
from alibabacloud_credentials.provider.static_ak import StaticAKCredentialsProvider
from alibabacloud_sts20150401.client import Client
from alibabacloud_tea_openapi.client import DaraCore

from tankei_core.device_pnvs import AliyunSts
from test_core_device_pnvs import synthetic_credentials

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from pnvs_role import prepare_sms_role


class RoleSdkTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"DEBUG": ""}))
        self.account = "1" + str(secrets.randbelow(10**15)).zfill(15)
        self.role = f"acs:ram::{self.account}:role/tankei.sms-lab"
        self.fields = synthetic_credentials()
        self.provider = StaticAKCredentialsProvider(access_key_id=secrets.token_hex(12),
                                                   access_key_secret=secrets.token_hex(16))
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
