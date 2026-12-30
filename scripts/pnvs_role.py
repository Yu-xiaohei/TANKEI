"""Optional host adapter. No credential discovery, SMS delivery or Core startup."""

import os

from alibabacloud_credentials.client import Client as Credentials
from alibabacloud_credentials.provider.static_ak import StaticAKCredentialsProvider
from alibabacloud_sts20150401.client import Client
from alibabacloud_sts20150401.models import AssumeRoleRequest
from alibabacloud_tea_openapi.models import Config
from darabonba.policy.retry import RetryOptions
from darabonba.runtime import RuntimeOptions

from tankei_core.device_pnvs import AliyunSts


def prepare_sms_role(provider: StaticAKCredentialsProvider, role_arn: str) -> AliyunSts | None:
    """Construct one STS client around an explicit host provider, outside the login handler."""
    if type(provider) is not StaticAKCredentialsProvider or os.environ.get("DEBUG", "").lower() == "sdk":
        return None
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

    def assume(fields):
        request = AssumeRoleRequest().from_map(fields)
        return body(client.assume_role_with_options(request, runtime))

    return AliyunSts.for_sms_role(
        role_arn=role_arn, identify=lambda: body(client.get_caller_identity_with_options(runtime)),
        assume=assume,
    )
