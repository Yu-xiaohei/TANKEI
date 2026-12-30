"""Manual, one-shot PNVS delivery check. No web listener or session issuance."""

import getpass
import hashlib
import hmac
import os
import re
import secrets
import sys
import warnings
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import pyotp
from argon2 import PasswordHasher

ROOT = Path(__file__).resolve().parents[1]
LOCAL = ROOT / "private"
if __name__ == "__main__":
    sys.path[:0] = [str(ROOT / "services" / "core"), str(ROOT / "scripts")]
    sys.path.append(str(ROOT / "tests"))

from pnvs_role import read_sms_role, safe_console
from tankei_core.config import Config
from tankei_core.database import MIGRATIONS, check_ready, migrate
from tankei_core.device_login import DeviceOwnerLogin
from tankei_core.device_pnvs import PnvsSms
from tankei_core.device_transport import decode_frame
from test_core_cluster import cluster, connect


def _amount(text):
    if type(text) is not str or not re.fullmatch(r"0\.[0-9]{1,6}", text):
        return None
    value = Decimal(text)
    return value if 0 < value <= Decimal("0.10") else None


def _policy(name):
    path = LOCAL / name
    if not path.is_file() or path.resolve() != path or path.stat().st_size > 512:
        return None
    return decode_frame(path.read_bytes())


def _limits():
    fields = _policy("a11-pnvs.json")
    if (not fields or set(fields) != {"role", "limit_cny"}
            or type(fields["role"]) is not str or not re.fullmatch(r"[A-Za-z0-9.-]{1,64}", fields["role"])):
        return None
    limit = _amount(fields["limit_cny"])
    return (fields["role"], limit) if limit else None


def _claim(name) -> bool:
    """An exclusive, durable local claim survives loss of the disposable login database."""
    if LOCAL.resolve(strict=True) != LOCAL:
        return False
    try:
        with (LOCAL / name).open("xb") as marker:
            marker.write(b"reserved\n")
            marker.flush()
            os.fsync(marker.fileno())
        return True
    except FileExistsError:
        return False


def claim_once() -> bool:
    return _claim("a11-pnvs.used")


def safe_environment():
    return (safe_console() and "TANKEI_TEST_PG_BIN" not in os.environ
            and not any(key.upper().startswith(("PG", "DATABASE_URL")) for key in os.environ))


def _begin(route, password_hash, password, db, config):
    authority = secrets.token_urlsafe(32)
    secret = authority.encode("ascii")
    with db.transaction():
        owner = db.execute("INSERT INTO tankei.device_owners DEFAULT VALUES RETURNING owner_id").fetchone()[0]
        db.execute("INSERT INTO tankei.device_issuers(owner_id, digest) VALUES (%s, %s)",
                   (owner, hashlib.sha256(secret).digest()))
        db.execute("""
            INSERT INTO tankei.device_sms_permits(owner_id, route, remaining, expires_at)
            VALUES (%s, %s, 1, clock_timestamp() + interval '2 minutes')
        """, (owner, route.route(secret)))
    # The trial has no endpoint, enrolled authenticator or finish step.
    login = DeviceOwnerLogin(config, authority=authority, password_hash=password_hash,
                             seed=pyotp.random_base32(), pnvs=route)
    return login.begin("web", password) is not None


@dataclass(frozen=True, slots=True, repr=False)
class TrialInputs:
    sign: str
    template: str
    cost: Decimal
    phone: str
    password: str
    repeat: str


def read_inputs(limit) -> TrialInputs | str:
    print("请先确认号码认证的赠送签名、登录模板 100001（变量 code、min）和实际计费。")
    print(f"只限本人号码，最多一次，费用上限 {limit} 元。不确定请退出，不要使用控制台快速测试。")
    read = getpass.getpass
    sign = read("赠送签名名称（不含【】）: ").strip()
    if not sign or not sign.isprintable() or len(sign) > 64 or re.search(r"[\[\]【】]", sign):
        return "SMS_SIGN"
    template = read("登录模板 Code（已核对两个变量）: ").strip()
    if template != "100001":
        return "SMS_TEMPLATE"
    cost = _amount(read("已核对的单次费用上限（元，填正小数，有套餐也请核对按量价）: ").strip())
    if cost is None or cost > limit:
        return "SMS_COST"
    phone = read("本人内地手机号（11 位）: ").strip()
    if not re.fullmatch(r"1[3-9][0-9]{9}", phone) or phone != read("请再输入本人手机号: ").strip():
        return "SMS_PHONE"
    password = read("新设本轮临时口令（至少 12 个字符，不要复用任何已有密码）: ")
    if len(password.strip()) < 12 or len(password) > 128 or not password.isprintable():
        return "SMS_PASSWORD"
    again = read("再输入一次本轮临时口令: ")
    if not hmac.compare_digest(password.encode(), again.encode()):
        return "SMS_PASSWORD"
    return TrialInputs(sign, template, cost, phone, password, again)


INPUT_HINTS = {
    "SMS_SIGN": "请核对赠送签名的名称，不要带方括号。",
    "SMS_TEMPLATE": "请核对登录模板 100001 的编号和变量。",
    "SMS_COST": "费用格式不符或超过上限，已停止。请核对计费，不要下调估价。",
    "SMS_PHONE": "手机号格式不符或两次输入不一致。",
    "SMS_PASSWORD": "本轮临时口令需 12 至 128 个有效字符，两次输入须一致。",
}


def _trial():
    if sys.argv[1:] != ["--trial"] or not safe_environment():
        return "SMS_SETUP"
    if (LOCAL / "a11-pnvs.used").exists():
        return "SMS_LOCKED"
    limits = _limits()
    if not limits:
        return "SMS_SETUP"
    role, limit = limits
    print("TANKEI | 仅测试本人登录短信，不登录、不收取验证码。输入均隐藏，确认前可按 Ctrl+C 取消。")
    inputs = read_inputs(limit)
    if isinstance(inputs, str):
        return inputs
    password_hash = PasswordHasher().hash(inputs.password)
    again = inputs.repeat
    phone, sign, template, cost = inputs.phone, inputs.sign, inputs.template, inputs.cost
    del inputs
    print("下一步仅换取临时身份。与 STS 预检相同，第三项回车后联网，不保存凭据。")
    sts, status = read_sms_role(role)
    if sts is None:
        return status
    route = PnvsSms(phone=phone, sign_name=sign, template_code=template, credentials=lambda: sts)
    print(f"本人号码一条登录短信，你填写的费用上限为 {cost} 元。确认后即使超时也不再发。")
    if getpass.getpass("确认实发请输入大写 SEND 后回车；其他输入取消: ") != "SEND":
        return "SMS_CANCELLED"

    def ready():
        return sts.usable_at(datetime.now(UTC)) and safe_console() and _limits() == limits

    if not ready():
        return "SMS_SETUP"
    print("正在准备本机隔离库并验证临时口令，请勿关闭窗口。", flush=True)
    with cluster(quiet=True) as (admin, migrator, app):
        config = Config.read(app, migration=False)
        migrate(Config.read(migrator, migration=True), "upgrade", len(MIGRATIONS))
        check_ready(config)
        with connect(admin) as db:
            if not ready():
                return "SMS_SETUP"
            if not claim_once():
                return "SMS_LOCKED"
            accepted = _begin(route, password_hash, again, db, config)
    return "SMS_ACCEPTED" if accepted else "SMS_UNKNOWN"


def main() -> int:
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            status = _trial()
    except (KeyboardInterrupt, EOFError):
        status = "SMS_UNKNOWN" if (LOCAL / "a11-pnvs.used").exists() else "SMS_CANCELLED"
    except Exception:
        status = "SMS_UNKNOWN" if (LOCAL / "a11-pnvs.used").exists() else "SMS_SETUP"
    hints = INPUT_HINTS | {
        "SMS_CANCELLED": "已取消，未申请短信许可。",
        "SMS_SETUP": "联测环境或临时身份未就绪，已停止。",
    }
    if status in hints:
        print(hints[status])
    elif status in ("SMS_UNKNOWN", "SMS_LOCKED"):
        print("本轮已锁定。不要重试或删除记录，请核对号码认证发送记录和账单。")
    elif status == "SMS_ACCEPTED":
        print("接口已受理。请仅核对手机是否收到、账单是否符合预期，不要转发验证码。")
    print(status)
    return 0 if status == "SMS_ACCEPTED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
