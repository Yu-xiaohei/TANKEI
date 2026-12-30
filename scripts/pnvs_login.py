"""One isolated owner, one explicitly confirmed PNVS request, then verify login and logout."""

import getpass
import math
import re
import sys
import warnings
from datetime import UTC, datetime, timedelta
from pathlib import Path

if __name__ == "__main__":
    root = Path(__file__).resolve().parents[1]
    sys.path[:0] = [str(root / "services" / "core"), str(root / "scripts")]
    sys.path.append(str(root / "tests"))

import pnvs_trial as sms
from authenticator_trial import qr_image, run_window
from pnvs_role import read_sms_role
from tankei_core.config import Config
from tankei_core.database import MIGRATIONS, check_ready, migrate
from tankei_core.device_owner_setup import OwnerSetup
from tankei_core.device_pnvs import PnvsSms
from test_core_cluster import cluster, connect


def _limits():
    policy = sms._policy("a11-login.json")
    if (not policy or set(policy) != {"scope", "count", "limit_cny"}
            or policy["scope"] != "isolated-login" or type(policy["count"]) is not int
            or policy["count"] != 1):
        return None
    cap = sms._amount(policy["limit_cny"])
    route = sms._limits()
    if not cap or not route:
        return None
    return route[0], min(route[1], cap)


def claim_login():
    return sms._claim("a11-login.used")


def _locked():
    return (sms.LOCAL / "a11-login.used").exists()


class Registration:
    """Adapter for the scanner window. Only Core can accept the enrollment code."""

    title = "登记临时验证器"

    def __init__(self, setup, operator, app, route):
        self.setup = setup
        self.label = setup.label
        self.operator, self.app, self.route = operator, app, route
        self.owner = None

    def seconds_left(self):
        return self.setup.seconds_left()

    def image(self, scale):
        return qr_image(self.setup.uri(), scale)

    def submit(self, code):
        if not re.fullmatch(r"[0-9]{6}", code):
            return "TOTP_INPUT"
        self.owner = self.setup.confirm(self.operator, self.app, code, pnvs=self.route)
        return "TOTP_OK" if self.owner else "LOGIN_ENROLL"

    def close(self):
        self.setup.close()


def _send(admin, owner, password, sts, limits):
    with connect(admin) as db:
        if (not owner.sms_route or not sms.safe_environment() or not sts.usable_at(datetime.now(UTC))
                or _limits() != limits):
            return "LOGIN_SETUP"
        if not claim_login():
            return "LOGIN_LOCKED"
        db.execute("""
            INSERT INTO tankei.device_sms_permits(owner_id, route, remaining, expires_at)
            VALUES (%s, %s, 1, clock_timestamp() + interval '2 minutes')
        """, (owner.owner_id, owner.sms_route))
    challenge = owner.login.begin("web", password)
    return challenge if challenge is not None else "LOGIN_UNKNOWN"


def _verify(login, challenge, code, totp):
    session = login.finish(challenge.key, code, totp, client="web")
    if session is None:
        return None
    try:
        before = login.status(session.key, "web")
    finally:
        revoked = login.logout(session.key)
    after = login.status(session.key, "web")
    if (session.client == "web" and before == {"expires_at": session.expires_at.isoformat(), "pair_ref": None}
            and revoked and after is None):
        return "LOGIN_OK"
    return "LOGIN_SESSION"


class LoginWindow:
    """Keep the send and verify phases mutually exclusive, even on repeated Enter."""

    def __init__(self, root, label, cost, next_code, login, send):
        import tkinter as tk

        self.root, self.login, self.send = root, login, send
        self.next_code = next_code
        self.challenge = self.status = self.timer = None
        self.attempts = 3
        self.deadline = datetime.now(UTC) + timedelta(minutes=2)
        root.title("TANKEI Lab · 隔离登录")
        root.resizable(False, False)
        root.protocol("WM_DELETE_WINDOW", self.cancel)
        root.bind("<Escape>", self.cancel)
        root.bind("<Return>", self.submit)
        root.report_callback_exception = self.error
        root.option_add("*Font", "{Microsoft YaHei UI} 11")
        root.option_add("*Label.background", "#f5f5f5")
        root.option_add("*Label.foreground", "#202020")
        body = tk.Frame(root, bg="#f5f5f5", padx=24, pady=18)
        body.grid()
        tk.Label(body, text=label, font=("Segoe UI", 15, "bold")).grid(row=0, column=0, sticky="w")
        self.clock = tk.Label(body, fg="#195996", font=("Segoe UI", 12))
        self.clock.grid(row=0, column=1, sticky="e")
        self.hint = tk.Label(body, text=f"本人短信 1 条，费用上限 {cost} 元。\n确认实发请输入大写 SEND。",
                             width=37, height=2, anchor="w", justify="left")
        self.hint.grid(row=1, columnspan=2, sticky="ew", pady=(10, 12))

        def entry(pattern):
            return tk.Entry(body, show="*", exportselection=False, relief="flat", width=12,
                            font=("Segoe UI", 15), justify="center", highlightthickness=2,
                            highlightbackground="#dcdcdc", highlightcolor="#195996", validate="key",
                            validatecommand=(root.register(lambda s: re.fullmatch(pattern, s) is not None), "%P"))

        self.consent = entry("[A-Za-z]{0,4}")
        self.consent.grid(row=2, columnspan=2, sticky="ew", ipady=4)
        self.consent.focus_set()
        self.sms, self.totp = entry("[0-9]{0,6}"), entry("[0-9]{0,6}")
        self.sms_label = tk.Label(body, text="短信验证码")
        self.totp_label = tk.Label(body, text="新动态码")
        self.button = tk.Button(body, text="发送一条短信", command=self.submit, bg="#74b9ff", fg="#111111",
                                relief="flat", activebackground="#94c9ff", cursor="hand2")
        self.button.grid(row=4, columnspan=2, sticky="ew", pady=(16, 0), ipady=4)
        self.tick()

    def tick(self):
        if self.timer:
            self.root.after_cancel(self.timer)
            self.timer = None
        if self.status:
            return
        now = datetime.now(UTC)
        left = math.ceil((self.deadline - now).total_seconds())
        if left <= 0:
            self.finish("LOGIN_EXPIRED" if self.challenge else "LOGIN_CANCELLED")
            return
        self.clock.configure(text=f"{left // 60}:{left % 60:02d}")
        if self.challenge and now < self.next_code:
            self.totp.configure(state="disabled")
            wait = math.ceil((self.next_code - now).total_seconds())
            self.button.configure(state="disabled", text=f"等待动态码刷新 · {wait} 秒")
        elif self.challenge:
            self.totp.configure(state="normal")
            self.button.configure(state="normal", text="登录并注销")
        self.timer = self.root.after(500, self.tick)

    def submit(self, event=None):
        if self.status:
            return
        if datetime.now(UTC) >= self.deadline:
            self.tick()
            return
        if self.challenge is None:
            consent = self.consent.get()
            self.consent.delete(0, "end")
            if consent != "SEND":
                self.hint.configure(text=self.hint.cget("text").splitlines()[0] + "\n请输入大写 SEND，或按 Esc 取消。")
                self.consent.focus_set()
                return
            if not self.send:
                return
            send, self.send = self.send, None
            self.button.configure(state="disabled", text="正在提交，请勿关闭")
            self.root.update_idletasks()
            result = send()
            if isinstance(result, str):
                self.finish(result)
                return
            self.challenge, self.deadline = result, result.expires_at
            self.consent.grid_remove()
            self.hint.configure(text="短信请求已受理。请用本轮短信验证码\n和登记后刷新的动态码。不会补发。")
            for row, label, field in ((2, self.sms_label, self.sms), (3, self.totp_label, self.totp)):
                label.grid(row=row, column=0, sticky="w", pady=4)
                field.grid(row=row, column=1, sticky="ew", ipady=4, pady=4)
            self.sms.focus_set()
            self.tick()
            return
        if datetime.now(UTC) < self.next_code:
            return
        if not all(len(widget.get()) == 6 for widget in (self.sms, self.totp)):
            self.hint.configure(text="短信验证码和新动态码均为 6 位数字。")
            return
        result = _verify(self.login, self.challenge, self.sms.get(), self.totp.get())
        self.attempts -= 1
        if result or not self.attempts:
            self.finish(result or "LOGIN_CODES")
            return
        self.clear()
        self.hint.configure(text=f"验证未通过，还可核对 {self.attempts} 次。\n使用同一条短信和当前动态码。")
        self.sms.focus_set()

    def clear(self):
        for widget in (self.consent, self.sms, self.totp):
            widget.delete(0, "end")

    def cancel(self, event=None):
        self.finish("LOGIN_STOPPED" if self.challenge else "LOGIN_CANCELLED")

    def error(self, *_):
        self.finish("LOGIN_UNKNOWN" if _locked() else "LOGIN_SETUP")

    def finish(self, status):
        self.status = status
        self.send = self.challenge = None
        if self.timer:
            self.root.after_cancel(self.timer)
            self.timer = None
        self.clear()
        self.root.quit()


def run_login(label, cost, next_code, login, send):
    import tkinter as tk

    root = tk.Tk()
    try:
        window = LoginWindow(root, label, cost, next_code, login, send)
        root.mainloop()
        return window.status or "LOGIN_UNKNOWN"
    finally:
        root.destroy()


def _trial():
    if sys.argv[1:] != ["--login-trial"] or not sms.safe_environment():
        return "LOGIN_SETUP"
    if _locked():
        return "LOGIN_LOCKED"
    limits = _limits()
    if not limits:
        return "LOGIN_SETUP"
    role, limit = limits
    print("TANKEI | 本机临时登记、三重登录和注销。请关闭录屏和共享，输入均隐藏，Ctrl+C 取消。")
    inputs = sms.read_inputs(limit)
    if isinstance(inputs, str):
        return inputs
    print("下一步仅验证 STS。第三项回车后联网，扫码登记后仍需在新窗口确认实发。")
    sts, status = read_sms_role(role)
    if sts is None:
        return status
    route = PnvsSms(phone=inputs.phone, sign_name=inputs.sign, template_code=inputs.template,
                    credentials=lambda: sts)
    print("正在准备隔离库。请用验证器扫码并核对，登录需等动态码刷新。", flush=True)
    with cluster(quiet=True) as (admin, migrator, app):
        operator, config = Config.read(migrator, migration=True), Config.read(app, migration=False)
        migrate(operator, "upgrade", len(MIGRATIONS))
        check_ready(config)
        setup = OwnerSetup(inputs.password, inputs.repeat)
        password, cost = inputs.repeat, inputs.cost
        del inputs
        registration = Registration(setup, operator, config, route)
        try:
            status = run_window(registration)
            if status == "TOTP_CANCELLED":
                return "LOGIN_CANCELLED"
            if status != "TOTP_OK" or registration.owner is None:
                return "LOGIN_ENROLL" if status in ("TOTP_EXPIRED", "LOGIN_ENROLL") else "LOGIN_SETUP"
            owner = registration.owner
            with connect(admin) as db:
                step = db.execute("SELECT last_step FROM tankei.device_issuers WHERE owner_id = %s",
                                  (owner.owner_id,)).fetchone()[0]
            # The enrollment interval was consumed. Core independently enforces this at issuance.
            next_code = datetime.fromtimestamp((step + 1) * 30, UTC)
            return run_login(setup.label, cost, next_code, owner.login,
                             lambda: _send(admin, owner, password, sts, limits))
        finally:
            setup.close()
            print(f"联测结束。如已扫码，只删除本次 TANKEI Lab 下的 {setup.label} 临时条目。")


def main():
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", getpass.GetPassWarning)
            status = _trial()
    except (KeyboardInterrupt, EOFError):
        status = "LOGIN_UNKNOWN" if _locked() else "LOGIN_CANCELLED"
    except Exception:
        status = "LOGIN_UNKNOWN" if _locked() else "LOGIN_SETUP"
    hints = sms.INPUT_HINTS | {
        "LOGIN_OK": "三项验证通过，注销后原会话已失效。请另核对收件和账单。",
        "LOGIN_SETUP": "联测环境、授权或临时身份未就绪，已停止。",
        "LOGIN_CANCELLED": "已取消，未申请发送。",
        "LOGIN_ENROLL": "登记码未匹配或已过期，未申请发送。",
        "LOGIN_CODES": "两项验证码未通过，未完成登录。",
        "LOGIN_EXPIRED": "本次短信验证已过期，未完成登录。",
        "LOGIN_STOPPED": "已停止验证，短信许可已占用。",
        "LOGIN_SESSION": "未能核实登录及注销的完整结果。",
        "LOGIN_UNKNOWN": "已占用本次许可，执行结果待核对。",
        "LOGIN_LOCKED": "本次许可已锁定。",
    }
    if status in hints:
        print(hints[status])
    if _locked() and status != "LOGIN_OK":
        print("不要补发、重开或删除占用记录，请核对发送记录和账单。")
    print(status)
    return 0 if status == "LOGIN_OK" else 1


if __name__ == "__main__":
    raise SystemExit(main())
