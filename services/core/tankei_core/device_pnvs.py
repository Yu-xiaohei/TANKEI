"""One opt-in PNVS login route. Only Core generates and verifies the SMS code."""

import hashlib
import hmac
import json
import re
import secrets
import ssl
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from http.client import HTTPSConnection
from urllib.parse import urlencode

from .config import Config
from .database import transaction
from .device_transport import MAX_FRAME_BYTES, decode_frame

_HOST = "dypnsapi.aliyuncs.com"
_LOGIN_TEMPLATE = "100001"
_STS_MARGIN = timedelta(seconds=30)
_ROLE_SECONDS = 900
_SMS_POLICY = json.dumps({
    "Version": "1",
    "Statement": [{"Effect": "Allow", "Action": ["dypns:SendSmsVerifyCode"], "Resource": "*"}],
}, separators=(",", ":"))


def sms_role_account(role_arn: str) -> str | None:
    if type(role_arn) is not str:
        return None
    role = re.fullmatch(r"acs:ram::([0-9]+):role/[A-Za-z0-9.-]{1,64}", role_arn)
    return role[1] if role else None


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class AliyunSts:
    key_id: str
    secret: str
    token: str
    expires_at: datetime

    def __post_init__(self):
        if (type(self.key_id) is not str or not re.fullmatch(r"STS\.[A-Za-z0-9]{1,124}", self.key_id)
                or type(self.secret) is not str or not re.fullmatch(r"[!-~]{1,8192}", self.secret)
                or type(self.token) is not str or not re.fullmatch(r"[!-~]+", self.token)
                or type(self.expires_at) is not datetime or self.expires_at.utcoffset() != timedelta(0)):
            raise ValueError("invalid temporary SMS credentials")

    @classmethod
    def from_credentials(cls, fields: dict) -> "AliyunSts":
        """Consume only the in-memory Credentials object from AssumeRole."""
        expiry = fields.get("Expiration") if type(fields) is dict else None
        if type(expiry) is not str or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", expiry, re.ASCII):
            raise ValueError("invalid SMS credential expiration")
        try:
            expires_at = datetime.fromisoformat(expiry)
        except ValueError:
            raise ValueError("invalid SMS credential expiration") from None
        return cls(key_id=fields.get("AccessKeyId"), secret=fields.get("AccessKeySecret"),
                   token=fields.get("SecurityToken"), expires_at=expires_at)

    @classmethod
    def for_sms_role(cls, *, role_arn: str, identify: Callable[[], dict | None],
                     assume: Callable[[dict], dict | None]) -> "AliyunSts | None":
        """Host-side exchange. The same trusted STS client supplies both response bodies."""
        account = sms_role_account(role_arn)
        if account is None:
            return None
        try:
            identity = identify()
            if (type(identity) is not dict or identity.get("IdentityType") != "RAMUser"
                    or identity.get("AccountId") != account):
                return None
            session = "tankei-pnvs-" + secrets.token_hex(12)
            result = assume({"RoleArn": role_arn, "RoleSessionName": session,
                             "DurationSeconds": _ROLE_SECONDS, "Policy": _SMS_POLICY})
            user = result.get("AssumedRoleUser") if type(result) is dict else None
            if type(user) is not dict or user.get("Arn") != f"{role_arn}/{session}":
                return None
            sts = cls.from_credentials(result.get("Credentials"))
        except Exception:
            # SDK errors can contain request details. Never forward them or try another identity.
            return None
        now = datetime.now(UTC)
        if not sts.usable_at(now) or sts.expires_at - now > timedelta(seconds=_ROLE_SECONDS) + _STS_MARGIN:
            return None
        return sts

    def usable_at(self, now: datetime) -> bool:
        return self.expires_at - now > _STS_MARGIN


def _headers(body: bytes, sts: AliyunSts) -> dict[str, str]:
    # ACS3 RPC POST: sign the exact form bytes, keeping all parameters out of the URL.
    headers = {
        "host": _HOST,
        "content-type": "application/x-www-form-urlencoded",
        "x-acs-action": "SendSmsVerifyCode",
        "x-acs-content-sha256": hashlib.sha256(body).hexdigest(),
        "x-acs-date": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "x-acs-security-token": sts.token,
        "x-acs-signature-nonce": secrets.token_hex(16),
        "x-acs-version": "2017-05-25",
    }
    names = sorted(headers)
    signed = ";".join(names)
    fields = "".join(f"{name}:{headers[name]}\n" for name in names)
    canonical = f"POST\n/\n\n{fields}\n{signed}\n{headers['x-acs-content-sha256']}"
    algorithm = "ACS3-HMAC-SHA256"
    message = algorithm + "\n" + hashlib.sha256(canonical.encode("ascii")).hexdigest()
    signature = hmac.digest(sts.secret.encode("ascii"), message.encode("ascii"), "sha256").hex()
    headers["Authorization"] = (f"{algorithm} Credential={sts.key_id},"
                                f"SignedHeaders={signed},Signature={signature}")
    return headers


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class PnvsSms:
    phone: str
    sign_name: str
    template_code: str
    credentials: Callable[[], AliyunSts | None]

    def __post_init__(self):
        if (type(self.phone) is not str or not re.fullmatch(r"1[3-9][0-9]{9}", self.phone)
                or type(self.sign_name) is not str or not 1 <= len(self.sign_name) <= 64
                or not self.sign_name.isprintable() or self.sign_name.strip() != self.sign_name
                or type(self.template_code) is not str or self.template_code != _LOGIN_TEMPLATE
                or not callable(self.credentials)):
            raise ValueError("invalid PNVS route")

    def route(self, authority: bytes) -> bytes:
        target = "\0".join(("pnvs-v1", self.phone, self.sign_name, self.template_code))
        return hmac.digest(authority, target.encode("utf-8"), "sha256")

    def deliver(self, config: Config, authority: bytes, challenge: bytes, code: str) -> bool:
        if type(code) is not str or not re.fullmatch(r"[0-9]{6}", code):
            return False
        sts = self.credentials()
        if not isinstance(sts, AliyunSts):
            return False
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_default_certs()
        # Recheck after local preparation. Commit before sending; never retry unknown outcomes.
        with transaction(config) as db:
            if not sts.usable_at(datetime.now(UTC)):
                return False
            ref = db.execute("SELECT tankei.reserve_login_sms(%s,%s,%s)", (
                authority, challenge, self.route(authority),
            )).fetchone()[0]
        if not ref:
            return False
        body = urlencode({
            "CountryCode": "86", "PhoneNumber": self.phone, "SignName": self.sign_name,
            "TemplateCode": self.template_code,
            "TemplateParam": json.dumps({"code": code, "min": "5"}, separators=(",", ":")),
            "CodeLength": 6, "ValidTime": 300, "Interval": 60, "ReturnVerifyCode": "false",
            "AutoRetry": 0, "OutId": ref.hex,
        }).encode("ascii")
        conn = HTTPSConnection(_HOST, timeout=5, context=context)
        try:
            conn.set_debuglevel(0)
            conn.request("POST", "/", body=body, headers=_headers(body, sts))
            response = conn.getresponse()
            if response.status != 200:
                return False
            data = decode_frame(response.read(MAX_FRAME_BYTES + 1))
        finally:
            conn.close()
        model = data.get("Model")
        return (data.get("Success") is True and data.get("Code") == "OK"
                and isinstance(model, dict) and model.get("OutId") == ref.hex
                and isinstance(model.get("BizId"), str) and bool(model["BizId"].strip()))
