"""One opt-in PNVS login route. Only Core generates and verifies the SMS code."""

import hashlib
import hmac
import json
import re
import secrets
import ssl
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from http.client import HTTPSConnection
from urllib.parse import urlencode

from .config import Config
from .database import transaction
from .device_transport import MAX_FRAME_BYTES, decode_frame

_HOST = "dypnsapi.aliyuncs.com"
_LOGIN_TEMPLATE = "100001"


@dataclass(frozen=True, slots=True, repr=False, kw_only=True)
class AliyunSts:
    key_id: str
    secret: str
    token: str

    def __post_init__(self):
        if (not all(type(v) is str and re.fullmatch(r"[!-~]{1,8192}", v)
                    for v in (self.key_id, self.secret, self.token))
                or not re.fullmatch(r"[A-Za-z0-9]{1,128}", self.key_id)):
            raise ValueError("invalid temporary SMS credentials")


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
    credentials: Callable[[], AliyunSts]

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
