"""Optional host adapter. No credential discovery, SMS delivery or Core startup."""

import getpass
import os
import re
import sys
import warnings
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from alibabacloud_credentials.client import Client as Credentials
from alibabacloud_credentials.provider.static_ak import StaticAKCredentialsProvider
from alibabacloud_sts20150401.client import Client
from alibabacloud_sts20150401.models import AssumeRoleRequest
from alibabacloud_tea_openapi.models import Config
from darabonba.policy.retry import RetryOptions
from darabonba.runtime import RuntimeOptions

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services" / "core"))

from tankei_core.device_pnvs import AliyunSts, sms_role_account


def prepare_sms_role(provider: StaticAKCredentialsProvider, role_arn: str) -> AliyunSts | None:
    """Construct one STS client around an explicit host provider, outside the login handler."""
    return _exchange(provider, role_arn)[0]


def _unsafe_debug() -> bool:
    return os.environ.get("DEBUG", "").lower() == "sdk" or bool(os.environ.get("SSLKEYLOGFILE"))


def _exchange(provider, role_arn) -> tuple[AliyunSts | None, str]:
    if type(provider) is not StaticAKCredentialsProvider or _unsafe_debug():
        return None, "STS_SETUP"
    # Tea OpenAPI reads retries from the client, not only from each call's runtime options.
    client = Client(Config(
        credential=Credentials(provider=provider),
        endpoint="sts.cn-hangzhou.aliyuncs.com", endpoint_suffix="aliyuncs.com",
        protocol="HTTPS", retry_options=RetryOptions(retryable=False), disable_sdk_user_agent_insights=True,
    ))
    runtime = RuntimeOptions(autoretry=False, max_attempts=1, ignore_ssl=False,
                             connect_timeout=5000, read_timeout=5000)

    def body(response):
        if response.status_code != 200 or response.body is None:
            return None
        return response.body.to_map()

    failure = "STS_IDENTITY"

    def assume(fields):
        nonlocal failure
        failure = "STS_ROLE"
        request = AssumeRoleRequest().from_map(fields)
        return body(client.assume_role_with_options(request, runtime))

    result = AliyunSts.for_sms_role(
        role_arn=role_arn, identify=lambda: body(client.get_caller_identity_with_options(runtime)),
        assume=assume,
    )
    return result, "STS_OK" if result is not None else failure


def _check() -> str:
    if (sys.argv[1:] != ["--check"] or _unsafe_debug()
            or not all(stream.isatty() for stream in (sys.stdin, sys.stdout, sys.stderr))):
        return "STS_SETUP"
    print("TANKEI | 仅验证阿里云 STS 身份和角色，不发送短信。")
    print("以下输入均不显示。仅使用指定 RAM 子用户，Ctrl+C 取消。")
    with warnings.catch_warnings():
        # Do not let getpass fall back to echoing input on an unsupported console.
        warnings.simplefilter("error", getpass.GetPassWarning)
        role = getpass.getpass("1/3 角色 ARN (:role/): ")
        if sms_role_account(role) is None:
            return "STS_INPUT"
        key_id = getpass.getpass("2/3 RAM AccessKey ID: ")
        if not re.fullmatch(r"[A-Za-z0-9]+", key_id):
            return "STS_INPUT"
        secret = getpass.getpass("3/3 RAM AccessKey Secret (回车验证): ")
        if not re.fullmatch(r"[!-~]+", secret):
            return "STS_INPUT"
    # Empty values would make the SDK look up unrelated environment credentials.
    # Only the standalone check owns both streams. SDK diagnostics can include request data.
    with open(os.devnull, "w", encoding="utf-8") as sink, redirect_stdout(sink), redirect_stderr(sink):
        provider = StaticAKCredentialsProvider(access_key_id=key_id, access_key_secret=secret)
        return _exchange(provider, role)[1]


def main() -> int:
    try:
        status = _check()
    except (KeyboardInterrupt, EOFError):
        status = "STS_CANCELLED"
    except Exception:
        # No raw SDK diagnostics or temporary credentials on the operator console.
        status = "STS_SETUP"
    print(status)
    return 0 if status == "STS_OK" else 1


if __name__ == "__main__":
    raise SystemExit(main())
