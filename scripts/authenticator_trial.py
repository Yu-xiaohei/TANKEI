"""Manual A-11 compatibility check. No account, database, network or session."""

import math
import re
import secrets
import sys
from datetime import UTC, datetime
from pathlib import Path
from time import monotonic

import pyotp
import segno

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "services" / "core"))

from tankei_core.device_login import authenticator_step


def qr_image(uri, scale):
    if not uri:
        return None
    qr = segno.make_qr(uri, error="m")
    return qr.png_data_uri(scale=scale, border=4).split(",", 1)[1]


class Trial:
    title = "验证器自检"

    def __init__(self):
        self.label = "Test-" + secrets.token_hex(3).upper()
        self._otp = pyotp.TOTP(pyotp.random_base32())
        self._deadline = monotonic() + 300
        self.attempts_left = 3

    def close(self):
        self._otp = None

    def seconds_left(self):
        return max(0, math.ceil(self._deadline - monotonic())) if self._otp else 0

    def uri(self):
        if self.seconds_left():
            return self._otp.provisioning_uri(self.label, issuer_name="TANKEI Lab")
        return None

    def image(self, scale=5):
        return qr_image(self.uri(), scale)

    def submit(self, code):
        if self._otp is None:
            return "TOTP_CLOSED"
        if not self.seconds_left():
            self.close()
            return "TOTP_EXPIRED"
        if type(code) is not str or not re.fullmatch(r"[0-9]{6}", code):
            return "TOTP_INPUT"
        if authenticator_step(self._otp, code, datetime.now(UTC)) is not None:
            self.close()
            return "TOTP_OK"
        self.attempts_left -= 1
        if self.attempts_left:
            return "TOTP_RETRY"
        self.close()
        return "TOTP_LIMIT"


class CheckWindow:
    """All sensitive widgets belong to a single short-lived Tk interpreter."""

    def __init__(self, root, check):
        import tkinter as tk

        self.root = root
        self.check = check
        self.status = "TOTP_CANCELLED"
        self._timer_id = None
        root.title(f"TANKEI Lab · {check.title}")
        root.resizable(False, False)
        root.configure(bg="#f5f5f5")
        root.protocol("WM_DELETE_WINDOW", self.cancel)
        root.bind("<Escape>", self.cancel)
        root.bind("<Return>", self.verify)
        root.report_callback_exception = self.error
        root.option_add("*Font", "{Microsoft YaHei UI} 11")
        root.option_add("*Label.background", "#f5f5f5")
        root.option_add("*Label.foreground", "#202020")
        body = tk.Frame(root, bg="#f5f5f5", padx=24, pady=18)
        body.grid()
        body.columnconfigure(0, weight=1)
        tk.Label(body, text=check.label, font=("Segoe UI", 15, "bold")).grid(row=0, column=0, sticky="w")
        self.timer = tk.Label(body, fg="#195996", font=("Segoe UI", 12))
        self.timer.grid(row=0, column=1, sticky="e")
        scale = 4 if root.winfo_screenheight() < 800 else 5
        self.image = tk.PhotoImage(master=root, data=check.image(scale), format="png")
        tk.Label(body, image=self.image, bg="#ffffff", bd=0).grid(
            row=1, columnspan=2, pady=(12, 8), sticky="ew")
        tk.Label(body, text="仅限本次测试，请勿截图或转发", fg="#606060").grid(row=2, columnspan=2)
        tk.Label(body, text="验证器动态码").grid(row=3, columnspan=2, sticky="w", pady=(14, 5))
        self.entry = tk.Entry(body, width=14, show="*", exportselection=False, relief="flat",
                              font=("Segoe UI", 16), justify="center", highlightthickness=2,
                              highlightbackground="#dcdcdc", highlightcolor="#195996",
                              validate="key", validatecommand=(root.register(self.valid), "%P"))
        self.entry.grid(row=4, column=0, sticky="nsew", ipady=4, padx=(0, 10))
        tk.Button(body, text="核对", command=self.verify, bg="#74b9ff", activebackground="#94c9ff",
                  fg="#111111", relief="flat", width=7, cursor="hand2").grid(row=4, column=1, sticky="nsew")
        self.hint = tk.Label(body, text="请输入本次临时条目的 6 位数字", fg="#606060",
                             anchor="w", width=28)
        self.hint.grid(row=5, columnspan=2, sticky="ew", pady=(8, 0))
        self.entry.focus_set()
        self.tick()

    @staticmethod
    def valid(text):
        return re.fullmatch(r"[0-9]{0,6}", text) is not None

    def tick(self):
        seconds = self.check.seconds_left()
        if not seconds:
            self.finish("TOTP_EXPIRED")
            return
        self.timer.configure(text=f"{seconds // 60}:{seconds % 60:02d}")
        self._timer_id = self.root.after(500, self.tick)

    def verify(self, event=None):
        result = self.check.submit(self.entry.get())
        if result == "TOTP_INPUT":
            self.hint.configure(text="请输入完整的 6 位数字", fg="#195996")
        elif result == "TOTP_RETRY":
            self.entry.delete(0, "end")
            self.hint.configure(text=f"未匹配，请核对时间。还可试 {self.check.attempts_left} 次", fg="#195996")
        else:
            self.finish(result)
            return
        self.entry.focus_set()

    def cancel(self, event=None):
        self.finish("TOTP_CANCELLED")

    def error(self, *_):
        self.finish("TOTP_SETUP")

    def finish(self, status):
        self.check.close()
        self.status = status
        if self._timer_id:
            self.root.after_cancel(self._timer_id)
            self._timer_id = None
        self.entry.delete(0, "end")
        self.image.blank()
        self.root.quit()


def run_window(check):
    import tkinter as tk

    root = tk.Tk()
    try:
        root.withdraw()
        window = CheckWindow(root, check)
        root.update_idletasks()
        if check.seconds_left():
            root.deiconify()
            root.mainloop()
        else:
            window.finish("TOTP_EXPIRED")
        return window.status
    finally:
        root.destroy()


def main(args):
    if args != ["--check"]:
        print("TOTP_SETUP")
        return 1
    check = Trial()
    try:
        status = run_window(check)
    except KeyboardInterrupt:
        status = "TOTP_CANCELLED"
    except Exception:
        status = "TOTP_SETUP"
    finally:
        check.close()
    print(f"本次自检已结束。如果已扫码，请仅删除 TANKEI Lab 下的 {check.label} 临时条目。")
    print(status)
    return 0 if status == "TOTP_OK" else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
