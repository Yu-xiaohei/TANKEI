"""Optional, explicitly selected AVD for the browser test. No install or physical devices."""

import asyncio
import base64
import hashlib
import hmac
import os
import re
import ssl
import subprocess
from collections import Counter
from pathlib import Path
from threading import Event, Timer

from fastapi import Request, Response

from test_core_cluster import HOST


def check_value(value):
    return base64.urlsafe_b64encode(hashlib.sha256(value.encode("ascii")).digest()).decode().rstrip("=")


class AndroidProbe:
    def __init__(self, app, serial):
        if not re.fullmatch(r"emulator-[0-9]{4,5}", serial):
            raise ValueError("An isolated emulator serial is required")
        adb = "adb.exe" if os.name == "nt" else "adb"
        self.adb = [str(Path(os.environ["ANDROID_HOME"]) / "platform-tools" / adb), "-s", serial]
        self.verify_target()
        self.image = self.match = self.expected = None
        self.ready = Event()
        self.calls = Counter()

        @app.middleware("http")
        async def count(request, call_next):
            response = await call_next(request)
            if request.method == "POST" and request.url.path.startswith("/v1/pairing/"):
                self.calls[(request.url.path.split("/")[-1], response.status_code)] += 1
            return response

        # Optical handoff substitute. One PNG for the waiting instrumentation process.
        # The test process sends a digest through adb. Its proof is only sent over TLS.
        @app.post("/test/qr")
        async def scan(request: Request):
            credentials = request.headers.getlist("authorization")
            if (not request.client or request.client.host != HOST or request.scope["scheme"] != "https"
                    or request.scope["query_string"] or "origin" in request.headers
                    or len(credentials) != 1 or not re.fullmatch(r"Bearer [\w-]{43}", credentials[0], re.ASCII)
                    or not self.image or not await asyncio.to_thread(self.ready.wait, 5)
                    or not self.image or not hmac.compare_digest(self.expected, check_value(credentials[0][7:]))):
                return Response(status_code=403)
            image, self.image = self.image, None
            return Response(image, media_type="image/png", headers={"Cache-Control": "no-store"})

    def verify_target(self):
        def adb(*args):
            return subprocess.check_output([*self.adb, *args], text=True, timeout=8).strip()

        if (adb("emu", "avd", "name").splitlines()[0] != "test_tankei_36"
                or adb("shell", "getprop", "ro.kernel.qemu") != "1"
                or adb("shell", "getprop", "ro.build.version.sdk") != "36"
                or adb("shell", "getprop", "sys.boot_completed") != "1"):
            raise RuntimeError("Only a booted test_tankei_36 AVD is supported")
        version = adb("shell", "dumpsys", "package", "com.yunobase.tankei.controlled.alpha.lab")
        if "versionName=v0.1.0.0-alpha010.19.1229" not in version:
            raise RuntimeError("Expected the isolated Node Lab package")

    def configure(self, port, certificate):
        der = ssl.PEM_cert_to_DER_cert(certificate.read_text(encoding="ascii"))
        self.port = str(port)
        self.certificate = base64.urlsafe_b64encode(der).decode().rstrip("=")

    def run(self, phase):
        self.verify_target()
        runner = ("com.yunobase.tankei.controlled.alpha.lab.test/"
                  "com.yunobase.tankei.controlled.test_device_https")
        args = [*self.adb, "shell", "am", "instrument", "-w", "-r", "-e", "port", self.port,
                "-e", "certificate", self.certificate, "-e", "phase", phase, runner]
        with subprocess.Popen(args, stdout=subprocess.PIPE, text=True, errors="replace") as proc:
            deadline = Timer(40, proc.kill)
            deadline.start()
            try:
                ok = done = False
                failure = "no result"
                for line in proc.stdout:
                    line = line.strip()
                    if m := re.fullmatch(r"INSTRUMENTATION_STATUS: image_check=([\w-]{43})", line):
                        self.expected = m[1]
                        self.ready.set()
                    if m := re.fullmatch(r"INSTRUMENTATION_RESULT: match=([\w-]{43})", line):
                        self.match = m[1]
                    if m := re.fullmatch(r"INSTRUMENTATION_RESULT: error=([a-z]+: [A-Za-z]+)", line):
                        failure = m[1]
                    ok |= line.startswith("INSTRUMENTATION_RESULT: stream=PASS: local HTTPS ")
                    done |= line == "INSTRUMENTATION_CODE: -1"
                if proc.wait(timeout=5) or not ok or not done:
                    raise AssertionError(f"Lab phase {phase}: {failure}")
            finally:
                deadline.cancel()
                if proc.poll() is None:
                    proc.kill()

    def assert_trace(self):
        expected = Counter({("claim", 200): 1, ("claim-status", 200): 5, ("bind", 200): 1,
                            ("stop-status", 200): 3, ("stop-status", 403): 1, ("local-stop", 200): 1})
        if self.calls != expected or self.image is not None:
            raise AssertionError("Unexpected device request counts: " + str(self.calls))
