"""A-09: a shared custom connection is not an authenticated Muse chat."""

import hashlib
import json
import secrets
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from http.client import HTTPSConnection
from threading import Event
from uuid import uuid4

from tankei_core.config import Config, HOST
from test_core_http import pair, sandbox
from test_core_muse import execute_sample
from test_muse_cloud import https_server
from muse_custom import TrialWindow, create_trial


BASE = "/a09-connector/v1/"


def sample_window(db, run_id, digest, **options):
    grants = {sample: pair(db, f"cloud-lab:{run_id}", sample) for sample in ("sample-a", "sample-b")}
    return TrialWindow(run_id, digest, grants, **options)


def sample_app(db, config, run_id, digest, *, executor=execute_sample, **options):
    def run(token, ticket, sample):
        return executor(db, config, token, ticket, sample)

    return create_trial(config, sample_window(db, run_id, digest, **options), run)


class CustomTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.db, env, _ = cls.enterClassContext(sandbox())
        cls.config = Config.read(env, migration=False)

    def setUp(self):
        self.key = secrets.token_urlsafe(32)
        self.run_id = uuid4()
        self.now = 0
        self.release = Event()
        self.release.set()
        self.finished = {side: Event() for side in "AB"}
        self.calls = []
        digest = hashlib.sha256(self.key.encode()).digest()
        self.window = sample_window(self.db, self.run_id, digest, clock=lambda: self.now)
        self.servers = self.enterContext(ExitStack())
        self.start_adapter()
        self.addCleanup(self.release.set)

    def start_adapter(self):
        self.servers.close()
        app = create_trial(self.config, self.window, self.run_sample)
        self.port, self.tls = self.servers.enter_context(https_server(app))

    def run_sample(self, token, ticket, sample):
        self.calls.append(sample)
        try:
            if not self.release.wait(3):
                raise AssertionError("worker not released")
            return execute_sample(self.db, self.config, token, ticket, sample)
        finally:
            self.finished[sample[-1].upper()].set()

    def request(self, action, sample=None, ref=None, *, method=None, key=None, extra=(), body=b""):
        client = HTTPSConnection(HOST, self.port, context=self.tls, timeout=10)
        try:
            client.putrequest(method or ("POST" if action == "submit" else "GET"), BASE + action)
            if key != "":
                client.putheader("Authorization", "Bearer " + (key or self.key))
            if sample is not None:
                client.putheader("X-Tankei-Sample", sample)
            if ref is not None:
                client.putheader("X-Tankei-Ref", ref)
            for header, value in extra:
                client.putheader(header, value)
            client.putheader("Content-Length", str(len(body)))
            client.endheaders(body)
            response = client.getresponse()
            raw = response.read()
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            self.assertNotIn(self.key.encode(), raw)
            return response.status, json.loads(raw)
        finally:
            client.close()

    def submit(self, sample):
        status, item = self.request("submit", sample)
        self.assertEqual(status, 202)
        self.assertEqual(set(item), {"sample", "ref", "state"})
        self.assertEqual((item["sample"], item["state"]), (sample, "accepted"))
        self.assertRegex(item["ref"], r"^[a-f0-9]{24}$")
        return item["ref"]

    def test_check_never_creates_a_task(self):
        before = self.db.execute("SELECT count(*) FROM tankei.tasks").fetchone()
        self.assertEqual(self.request("check"), (200, {"state": "ready", "mode": "sample-only"}))
        self.assertEqual(self.db.execute("SELECT count(*) FROM tankei.tasks").fetchone(), before)

    def test_two_submissions_reverse_read_and_no_receipt(self):
        refs = {sample: self.submit(sample) for sample in "AB"}
        self.assertNotEqual(refs["A"], refs["B"])
        self.assertEqual(self.request("result", "B", refs["A"]), (404, {"error": "not-found"}))
        proofs = []
        for sample in "BA":
            self.assertTrue(self.finished[sample].wait(6))
            status, result = self.request("result", sample, refs[sample])
            self.assertEqual(status, 200)
            self.assertEqual(set(result), {"sample", "state", "place", "verification"})
            self.assertEqual((result["sample"], result["state"], result["place"]),
                             (sample, "completed", "样例地点 " + sample))
            self.assertRegex(result["verification"], r"^[0-9a-f]{20}$")
            proofs.append(result["verification"])
            # A different client with the identical grant and matching pair also sees it.
            self.assertEqual(self.request("result", sample, refs[sample]), (200, result))
        self.assertNotEqual(*proofs)
        self.assertEqual(self.db.execute("SELECT count(*) FROM tankei.acknowledgements").fetchone(), (0,))

    def test_concurrent_duplicate_is_not_reexecuted_or_given_the_ref(self):
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda _: self.request("submit", "A"), range(2)))
        self.assertCountEqual([status for status, _ in results], [202, 409])
        self.assertIn((409, {"error": "duplicate"}), results)
        self.assertTrue(self.finished["A"].wait(6))
        self.assertEqual(self.calls, ["sample-a"])
        self.assertEqual(self.db.execute(
            "SELECT count(*) FROM tankei.tasks WHERE source=%s", (f"cloud-lab:{self.run_id}",)
        ).fetchone(), (1,))

    def test_wrong_key_duplicate_header_and_timeout(self):
        for key in ("", secrets.token_urlsafe(32), "invalid"):
            self.assertEqual(self.request("check", key=key)[0], 403)
            self.assertEqual(self.request("submit", "A", key=key)[0], 403)
        self.assertEqual(self.request("check", extra=[("Authorization", "Bearer invalid")])[0], 403)
        ref = self.submit("A")
        self.assertEqual(self.request("result", "A", ref, key="")[0], 403)
        self.now = 1800
        self.assertEqual(self.request("submit", "B")[0], 410)
        self.assertEqual(self.request("result", "A", ref)[0], 410)

    def test_explicit_actions_only(self):
        for key in ("chat_id", "task_id", "goal"):
            self.assertEqual(self.request("submit", "A", body=json.dumps({key: "B"}).encode())[0], 400)
        for action, method in (("check", "POST"), ("submit", "GET"), ("result", "POST")):
            self.assertEqual(self.request(action, method=method)[0], 405)
        self.assertEqual(self.request("submit?sample=A", "A", method="POST")[0], 400)
        self.assertEqual(self.request("submit", "A", extra=[("X-Tankei-Sample", "B")])[0], 400)
        self.assertEqual(self.request("submit", "A", extra=[("Cookie", "unused")])[0], 400)
        self.assertEqual(self.request("submit", "A", "0" * 24)[0], 400)
        self.assertEqual(self.request("submit", "C")[0], 400)
        self.assertEqual(self.request("result", "A")[0], 400)
        self.assertEqual(self.request("result", "A", "0" * 24)[0], 404)
        self.assertEqual(self.request("ack")[0], 404)
        self.assertEqual(self.request("check", "A")[0], 400)

    def test_request_budget_is_bounded(self):
        for _ in range(24):
            self.assertEqual(self.request("check")[0], 200)
        self.assertEqual(self.request("submit", "A")[0], 429)

    def test_reconnect_before_first_read_preserves_the_original_task(self):
        ref = self.submit("A")
        self.assertTrue(self.finished["A"].wait(6))
        self.servers.close()
        with self.assertRaises(ConnectionRefusedError):
            self.request("result", "A", ref)
        self.start_adapter()
        self.assertEqual(self.request("check")[0], 200)
        status, result = self.request("result", "A", ref)
        self.assertEqual((status, result["state"], result["place"]), (200, "completed", "样例地点 A"))
        self.assertEqual(self.request("result", "A", ref), (status, result))
        self.assertEqual(self.request("submit", "A"), (409, {"error": "duplicate"}))
        self.assertEqual(self.calls, ["sample-a"])
        self.assertEqual(self.db.execute("SELECT count(*) FROM tankei.acknowledgements").fetchone(), (0,))

    def test_reconnect_check_tracks_a_frozen_sample_until_restored(self):
        ref = self.submit("B")
        self.assertTrue(self.finished["B"].wait(6))
        freeze = "UPDATE tankei.connections SET frozen=%s WHERE source=%s AND thread_ref='sample-b'"
        self.db.execute(freeze, (True, self.window.source))
        self.start_adapter()
        self.assertEqual(self.request("check"), (503, {"error": "unavailable"}))
        self.assertEqual(self.request("result", "B", ref), (503, {"error": "unavailable"}))
        self.db.execute(freeze, (False, self.window.source))
        self.assertEqual(self.request("check")[0], 200)
        self.assertEqual(self.request("result", "B", ref)[1]["place"], "样例地点 B")
        self.assertEqual(self.calls, ["sample-b"])

    def test_reconnect_rejects_mispaired_slots_before_task_creation(self):
        self.window.grants["sample-a"] = self.window.grants["sample-b"]
        self.start_adapter()
        self.assertEqual(self.request("check"), (503, {"error": "unavailable"}))
        self.assertEqual(self.request("submit", "A"), (503, {"error": "unavailable"}))
        self.assertEqual(self.request("result", "A", "0" * 24), (503, {"error": "unavailable"}))
        self.assertEqual(self.db.execute(
            "SELECT count(*) FROM tankei.tasks WHERE source=%s", (self.window.source,)
        ).fetchone(), (0,))
        self.assertEqual(self.calls, [])

    def test_recreated_adapter_reads_completed_task_without_reexecution(self):
        ref = self.submit("A")
        self.assertTrue(self.finished["A"].wait(6))
        result = self.request("result", "A", ref)
        self.assertEqual(result[1]["state"], "completed")
        self.start_adapter()
        self.assertEqual(self.request("result", "A", ref), result)
        self.assertEqual(self.request("result", "B", ref)[0], 404)
        self.assertEqual(self.request("submit", "A"), (409, {"error": "duplicate"}))
        self.assertEqual(self.calls, ["sample-a"])
        self.assertEqual(self.db.execute("SELECT count(*) FROM tankei.acknowledgements").fetchone(), (0,))

    def test_recreated_adapter_does_not_renew_window_or_budget(self):
        for _ in range(23):
            self.assertEqual(self.request("check")[0], 200)
        self.now = 1790
        self.start_adapter()
        self.assertEqual(self.request("check")[0], 200)
        self.assertEqual(self.request("check")[0], 429)
        self.now = 1800
        self.assertEqual(self.request("check")[0], 410)

    def test_pending_then_completed_without_second_submit(self):
        self.release.clear()
        ref = self.submit("A")
        self.assertEqual(self.request("result", "A", ref), (200, {"state": "pending", "sample": "A"}))
        self.release.set()
        self.assertTrue(self.finished["A"].wait(6))
        self.assertEqual(self.request("result", "A", ref)[1]["state"], "completed")
        self.assertEqual(self.calls, ["sample-a"])

    def test_revoked_before_execution_no_result_no_replay(self):
        self.release.clear()
        ref = self.submit("B")
        self.db.execute("UPDATE tankei.connections SET revoked=true WHERE source=%s",
                        (f"cloud-lab:{self.run_id}",))
        self.release.set()
        self.assertTrue(self.finished["B"].wait(6))
        self.assertEqual(self.request("result", "B", ref), (503, {"error": "unavailable"}))
        self.assertEqual(self.request("submit", "B")[0], 409)
        self.assertEqual(self.calls, ["sample-b"])
