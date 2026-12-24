"""A-09 public, synthetic transport. These tests never contact Muse or Core."""

import http.client
import json
import sys
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from muse_sample import Fixture, SAMPLE_DELAY, WINDOW


class SampleTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.server = Fixture(clock=lambda: self.now)
        self.addCleanup(self.server.server_close)
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        thread = threading.Thread(target=self.server.serve_forever, args=(0.01,), daemon=True)
        thread.start()
        self.addCleanup(thread.join, 3)
        self.addCleanup(self.server.shutdown)

    def request(self, method, sample="A", ref=None, *, path=None, headers=(), body=b""):
        path = path or ("/submit" if method == "POST" else "/result")
        with closing(http.client.HTTPConnection(*self.server.server_address, timeout=4)) as client:
            client.putrequest(method, path)
            if sample:
                client.putheader("X-Tankei-Sample", sample)
            if ref:
                client.putheader("X-Tankei-Ref", ref)
            for name, value in headers:
                client.putheader(name, value)
            client.putheader("Content-Length", str(len(body)))
            client.endheaders(body)
            response = client.getresponse()
            self.assertEqual(response.getheader("Cache-Control"), "no-store")
            return response.status, json.loads(response.read())

    def submit(self, sample):
        status, data = self.request("POST", sample)
        self.assertEqual(status, 202)
        self.assertEqual(set(data), {"state", "sample", "ref"})
        self.assertEqual((data["state"], data["sample"]), ("accepted", sample))
        self.assertRegex(data["ref"], "^demo-[0-9a-f]{16}$")
        return data["ref"]

    def test_reverse_results_are_joined_to_the_right_submission(self):
        refs = {side: self.submit(side) for side in "AB"}
        self.assertNotEqual(refs["A"], refs["B"])
        self.now = SAMPLE_DELAY
        self.assertEqual(self.request("GET", "B", refs["A"])[0], 409)
        proofs = []
        for side in "BA":
            status, result = self.request("GET", side, refs[side])
            self.assertEqual(status, 200)
            self.assertEqual(result["state"], "completed")
            self.assertEqual(result["ref"], refs[side])
            self.assertEqual(result["sample"], side)
            self.assertEqual(result["result"], "A09-FAKE-" + side)
            self.assertRegex(result["proof"], "^[0-9a-f]{16}$")
            proofs.append(result["proof"])
        self.assertNotEqual(*proofs)
        self.assertTrue(self.server.finished())
        self.assertEqual(self.server.accepted, 4)

    def test_expiry_stops_new_work_and_collection(self):
        ref = self.submit("A")
        self.now = WINDOW
        self.assertTrue(self.server.finished())
        self.assertEqual(self.request("GET", "A", ref)[0], 410)
        self.assertEqual(self.request("POST", "B")[0], 410)

    def test_no_replay_or_early_result(self):
        self.assertEqual(self.request("GET", "A", "demo-0123456789abcdef")[0], 409)
        ref = self.submit("A")
        self.assertEqual(self.request("POST", "A")[0], 409)
        self.assertEqual(self.request("GET", "A", ref)[0], 425)
        self.now = SAMPLE_DELAY + 1
        self.assertEqual(self.request("GET", "A", ref)[0], 200)
        self.assertEqual(self.request("GET", "A", ref)[0], 410)
        self.assertEqual(self.server.accepted, 2)

    def test_concurrent_clones_do_not_double_count(self):
        with ThreadPoolExecutor(2) as pool:
            submits = list(pool.map(lambda _: self.request("POST"), range(2)))
            self.assertCountEqual([status for status, _ in submits], [202, 409])
            ref = next(row["ref"] for code, row in submits if code == 202)
            self.now = SAMPLE_DELAY + 1
            reads = list(pool.map(lambda _: self.request("GET", "A", ref)[0], range(2)))
            self.assertCountEqual(reads, [200, 410])
            self.assertEqual(self.server.accepted, 2)

    def test_no_free_form_input_or_credentials(self):
        for name in ("Cookie", "Authorization", "X-Tankei-Sample", "Content-Length"):
            self.assertEqual(self.request("POST", headers=[(name, "A")])[0], 400)
        self.assertEqual(self.request("POST", body=b"invalid")[0], 400)
        self.assertEqual(self.request("POST", path="/submit?chat=A")[0], 404)
        self.assertEqual(self.request("POST", "other")[0], 400)
        self.assertEqual(self.request("POST", None)[0], 400)
        self.assertEqual(self.server.accepted, 0)

    def test_method_and_route_allowlist(self):
        for path in ["/", "/healthz", "/submit", "/v1/tasks", "/result/"]:
            self.assertEqual(self.request("GET", path=path)[0], 404)
        self.assertEqual(self.request("POST", path="/result")[0], 404)
        self.assertEqual(self.server.accepted, 0)

    def test_request_budget(self):
        for _ in range(self.server.limit):
            self.assertEqual(self.request("GET")[0], 400)
        self.assertTrue(self.server.finished())
        self.assertEqual(self.request("POST")[0], 410)
        self.assertEqual(self.server.accepted, 0)

    def test_a_new_process_has_no_previous_result(self):
        ref = self.submit("A")
        with Fixture() as other:
            self.assertEqual(other.exchange("GET", "A", ref)[0], 409)
            self.assertFalse(other.finished())
