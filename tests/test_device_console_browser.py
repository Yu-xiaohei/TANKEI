"""Optional Chrome integration with no installed trust roots or open test control endpoints."""

import base64
import hashlib
import hmac
import json
import os
import secrets
import subprocess
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from threading import Event, Timer
from unittest.mock import patch

from websockets.sync.client import connect

from tankei_core.device_console import create_console
from tankei_core.device_owner_setup import resume_owner
from tankei_core.device_owner_store import OwnerStore
from tankei_core.device_pnvs import AliyunSts, PnvsSms
from test_core_cluster import HOST, ROOT
from test_core_device_console import ConsoleFixture
from test_core_device_lab import handshake
from test_core_device_pnvs import loopback_pnvs, synthetic_credentials
from test_core_device_wss import loopback
from test_core_http import sandbox
from test_core_startup import clean_env
from test_device_lab_emulator import AndroidProbe, check_value


class BrowserTest(unittest.TestCase):
    def test_synthetic_console(self):
        self.run_console(serial=os.environ.get("TANKEI_TEST_AVD"))

    def test_pnvs_console(self):
        sts = AliyunSts.from_credentials(synthetic_credentials())
        connect_local, sent = self.enterContext(loopback_pnvs(sts))
        self.enterContext(patch("tankei_core.device_pnvs.HTTPSConnection", new=connect_local))
        sms = PnvsSms(phone="13" + str(secrets.randbelow(10**9)).zfill(9),
                      sign_name="隔离测试", template_code="100001", credentials=lambda: sts)
        self.run_console(serial=None, pnvs=sms, sent=sent)
        self.assertEqual(len(sent), 1)

    def run_console(self, *, serial, pnvs=None, sent=None):
        jar = Path(os.environ["TANKEI_TEST_ZXING"]).resolve(strict=True)
        if hashlib.sha256(jar.read_bytes()).hexdigest() != (
                "79f35eddfe9d72b3a0c84324a712d6fd4c14263e34cff15cb2ab1f3fad6e5392"):
            self.fail("Expected pinned ZXing Core 3.6.0")
        jdk = Path(os.environ["JAVA_HOME"]) / "bin"
        tmp = ROOT / ".agent-tmp"
        tmp.mkdir(exist_ok=True)
        self.assertEqual(tmp.resolve().parent, ROOT)
        classes = self.enterContext(tempfile.TemporaryDirectory(
            prefix=datetime.now().strftime("tmp_a11_qr_%Y%m%d_%H%M%S_"), dir=tmp))
        parser = ROOT / "apps/controlled/src/main/java/com/yunobase/tankei/controlled/PairingCode.java"
        subprocess.run([jdk / "javac", "-cp", jar, "-d", classes, parser,
                        ROOT / "tests/test_device_console_qr.java"], check=True, timeout=20)
        db, settings, operator = self.enterContext(sandbox())
        if pnvs is None:
            lab = ConsoleFixture(db, settings, operator)
        else:
            folder = Path(self.enterContext(tempfile.TemporaryDirectory(
                prefix=datetime.now().strftime("tmp_a11_custody_%Y%m%d_%H%M%S_"), dir=tmp)))
            key = secrets.token_bytes(32)
            lab = ConsoleFixture(db, settings, operator, pnvs=pnvs, retain=OwnerStore(folder, key).retain)
            resumed = resume_owner(lab.config, lab.owner, load=OwnerStore(folder, key).load, pnvs=pnvs)
            self.assertIsNotNone(resumed)
            self.assertIsNot(resumed.login, lab.login)
            lab.login = resumed.login
            self.assertFalse(sent)
        self.assertEqual(db.execute("""
            SELECT last_step >= 0, (SELECT count(*) FROM tankei.device_sessions),
                   (SELECT count(*) FROM tankei.device_challenges)
            FROM tankei.device_issuers WHERE owner_id=%s
        """, (lab.owner,)).fetchone(), (True, 0, 0))
        app = create_console(lab.lab, lab.login)
        native = AndroidProbe(app, serial) if serial is not None else None
        disconnected = Event()

        async def observed(scope, receive, send):
            try:
                await app(scope, receive, send)
            finally:
                if scope["type"] == "websocket":
                    disconnected.set()

        port, tls, cert = self.enterContext(loopback(observed, share_cert=True, emulator=native is not None))
        if native:
            native.configure(port, cert)
        env = clean_env() | {"NODE_EXTRA_CA_CERTS": os.fspath(cert)}
        # Test factors travel only through the private pipe, never arguments, logs or screenshots.
        process = subprocess.Popen(["node", "tests/test_device_console_web.cjs"], cwd=ROOT,
                                   text=True, encoding="utf-8", env=env,
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        timeout = Timer(120, process.kill)
        timeout.start()
        device, secret = "device-browser", secrets.token_urlsafe(32)
        def reply(value):
            process.stdin.write(json.dumps(value) + "\n")
            process.stdin.flush()

        def sessions():
            return db.execute(
                "SELECT session_id, expires_at, revoked FROM tankei.device_sessions "
                "WHERE owner_id=%s ORDER BY issued_at", (lab.owner,)).fetchall()

        try:
            reply({"origin": f"https://{HOST}:{port}", "password": lab.password, "native": native is not None})
            actions = []
            for line in process.stdout:
                step = json.loads(line)
                action = step["action"]
                actions.append(action)
                if action == "verify":
                    codes = lab.codes()
                    if pnvs is not None:
                        self.assertIsNone(codes["sms"])
                        self.assertEqual(len(sent), 1)
                        remaining, ref = db.execute(
                            "SELECT remaining, last_ref FROM tankei.device_sms_permits WHERE owner_id=%s",
                            (lab.owner,)).fetchone()
                        self.assertEqual(remaining, 0)
                        self.assertTrue(sent[0]["OutId"] == [ref.hex] and sent[0]["PhoneNumber"] == [pnvs.phone])
                        codes["sms"] = json.loads(sent[0]["TemplateParam"][0])["code"]
                    reply(codes)
                elif action == "authenticated":
                    original = sessions()
                    self.assertEqual(len(original), 1)
                    self.assertFalse(original[0][2])
                    reply({})
                elif action == "unchanged":
                    self.assertTrue(sessions() == original)
                    reply({})
                elif action == "renewed":
                    rows = sessions()
                    self.assertEqual(len(rows), 2)
                    self.assertTrue(rows[0][:2] == original[0][:2] and rows[0][2])
                    self.assertTrue(rows[1][1] > original[0][1] and not rows[1][2])
                    reply({})
                elif action == "claim":
                    png = base64.b64decode(step["png"], validate=True)
                    subprocess.run([jdk / "java", "-Djava.awt.headless=true", "-cp",
                                    classes + os.pathsep + str(jar),
                                    "com.yunobase.tankei.controlled.test_device_console_qr"],
                                   input=step["code"].encode("ascii") + png, timeout=10, check=True)
                    if native:
                        native.image = png
                        self.addCleanup(native.run, "discard")
                        native.run("claim")
                        expected = native.match
                    else:
                        self.assertIsNotNone(lab.service.claim(step["code"], device, secret))
                        # Simulate losing the reply: only the device proof survives.
                        state, pair = lab.service.claim_status(device, secret)
                        self.assertEqual(state, "pending")
                        expected = check_value(hashlib.sha256(hashlib.sha256(secret.encode()).digest()).hexdigest())
                    reply({})
                elif action == "compare":
                    self.assertTrue(expected and hmac.compare_digest(expected, step["match"]))
                    reply({})
                elif action == "bind":
                    if native:
                        native.run("bind")
                    else:
                        self.assertTrue(lab.service.claim_status(device, secret) == ("confirmed", pair))
                        binding = lab.service.bind(pair, device, secret)
                        self.assertIsNotNone(binding)
                        self.assertTrue(lab.service.claim_status(device, secret) == ("bound", pair))
                        self.assertEqual(lab.lab.restore(pair, device, secret), binding)
                    reply({})
                elif action == "report":
                    channel = self.enterContext(connect(f"wss://{HOST}:{port}/v1/devices/connect",
                                                        ssl=tls, proxy=None))
                    channel.send(handshake(binding, device, secret, 1))
                    self.assertEqual(json.loads(channel.recv(timeout=5))["state"], "connected")
                    sample = {"value": 0, "sampled_at": datetime.now(UTC).isoformat()}
                    channel.send(json.dumps({
                        "kind": "report", "device_id": device, "generation": 1, "seq": 1,
                        "metrics": {"battery": sample},
                    }).encode())
                    self.assertEqual(json.loads(channel.recv(timeout=5))["state"], "accepted")
                    reply({})
                elif action == "disconnect":
                    channel.close()
                    # The WebSocket close handshake may precede the gateway's disconnect handler.
                    self.assertTrue(disconnected.wait(5), "gateway did not finish disconnecting")
                    reply({})
                elif action == "ack":
                    if native:
                        native.run("stop")
                    else:
                        self.assertEqual(lab.service.inspect_stop(pair, device, secret), "stop_requested")
                        self.assertEqual(lab.service.confirm_local_stop(pair, device, secret), "stopped")
                        self.assertEqual(lab.service.inspect_stop(pair, device, secret), "stopped")
                    reply({})
                elif action == "revoked" and native:
                    native.run("revoked")
                    native.assert_trace()
                    reply({})
                else:
                    self.fail("unexpected console test action")
            self.assertEqual(process.wait(timeout=10), 0)
            tail = ["ack", "revoked"] if native else ["report", "disconnect", "ack"]
            self.assertEqual(actions, ["verify", "authenticated", "unchanged", "renewed",
                                       "claim", "compare", "bind", *tail])
        finally:
            timeout.cancel()
            # Closing the pipe lets Playwright run browser.close() even when a device step fails.
            try:
                process.communicate(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate(timeout=10)
