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


def safe_console() -> bool:
    return not _unsafe_debug() and all(stream.isatty() for stream in (sys.stdin, sys.stdout, sys.stderr))


def read_sms_role(expected_role: str | None = None) -> tuple[AliyunSts | None, str]:
    """Shared by the two interactive operators only. A successful check never persists its result."""
    if not safe_console():
        return None, "STS_SETUP"
    with warnings.catch_warnings():
        # Do not let getpass fall back to echoing input on an unsupported console.
        warnings.simplefilter("error", getpass.GetPassWarning)
        # Ignore horizontal copy padding only, never join lines or rewrite credentials.
        padding = " \t\u00a0\u3000"
        role = getpass.getpass("1/3 完整角色 ARN (acs:ram::...:role/...): ").strip(padding)
        if sms_role_account(role) is None:
            print("第 1 项无效。请复制专用角色详情中的完整角色 ARN，不要填角色名、角色 ID 或用户 ARN。")
            return None, "STS_INPUT_ARN"
        if expected_role is not None and role.rsplit("/", 1)[-1] != expected_role:
            print("第 1 项 ARN 格式正确，但与本机指定角色不一致。请核对联测配置与 ARN 中 role/ 后的名称及大小写，不要改写 ARN。")
            return None, "STS_INPUT_ARN"
        key_id = getpass.getpass("2/3 RAM 子用户 AccessKey ID: ").strip(padding)
        if not re.fullmatch(r"[A-Za-z0-9]+", key_id):
            print("第 2 项无效。请只粘贴 RAM 子用户的完整 AccessKey ID，不要带字段名或星号。")
            return None, "STS_INPUT_ID"
        secret = getpass.getpass("3/3 RAM 子用户 AccessKey Secret (回车验证): ").strip(padding)
        if not re.fullmatch(r"[!-~]+", secret) or "****" in secret:
            print("第 3 项无效。请使用与上一项配套的原始 AccessKey Secret，不要填遮盖值或登录密码。")
            return None, "STS_INPUT_SECRET"
    # Empty values would make the SDK look up unrelated environment credentials.
    # Only a standalone operator owns both streams. SDK diagnostics can include request data.
    with open(os.devnull, "w", encoding="utf-8") as sink, redirect_stdout(sink), redirect_stderr(sink):
        provider = StaticAKCredentialsProvider(access_key_id=key_id, access_key_secret=secret)
        return _exchange(provider, role)


def _check() -> str:
    if sys.argv[1:] != ["--check"] or not safe_console():
        return "STS_SETUP"
    print("TANKEI | 仅验证阿里云 STS 身份和角色，不发送短信。")
    print("以下输入均不显示。请逐项粘贴并回车，Ctrl+C 取消。只反馈最后的 STS_ 状态码。")
    return read_sms_role()[1]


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
