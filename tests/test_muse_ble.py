"""A-09 transport tests, no radio or account. Run under the SDK's Linux Python."""

import io
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "muse-ble"))


class BridgeTest(unittest.TestCase):
    def setUp(self):
        import muse_bridge

        self.bridge = muse_bridge
        self.writes = []
        self.closed = []
        self.output = io.BytesIO()
        self.transport = muse_bridge.PipeServer(
            "MuseGadget000001", self.writes.append, lambda: self.closed.append(True),
            sink=self.output,
        )

    def test_notifications_respect_mtu_and_do_not_expose_payload_in_errors(self):
        self.transport.receive(b"RX 23 AQID\n")
        self.assertEqual(self.writes, [b"\x01\x02\x03"])
        self.assertEqual(self.transport.mtu(), 23)
        self.transport.send_packets([b"\xff\x00"])
        self.assertEqual(self.output.getvalue(), b"TX /wA=\n")
        with self.assertRaisesRegex(ValueError, "^packet$"):
            self.transport.send_packets([b"x" * 21])

    def test_bad_frames_never_reach_the_controller(self):
        for line in (b"", b"RX 23 AQID", b"RX 23 \n", b"RX 23 ??\n", b"RX 22 AQID\n",
                     b"RX 518 AQID\n", b"RX 23 " + b"A" * 32 + b"\n",
                     b"RX 517 " + b"A" * 684 + b"\n", b"OTHER 23 AQID\n"):
            with self.subTest(size=len(line)), self.assertRaises(ValueError):
                self.transport.receive(line)
        self.assertEqual(self.writes, [])

    def test_android_writes_and_notifications_have_different_limits(self):
        import base64

        for size in (161, 177, 241, 253, 512):
            packet = bytes(size)
            self.transport.receive(b"RX 517 " + base64.b64encode(packet) + b"\n")
            self.assertEqual(self.writes[-1], packet)
        with self.assertRaises(ValueError):
            self.transport.receive(b"RX 256 " + base64.b64encode(bytes(254)) + b"\n")
        with self.assertRaises(ValueError):
            self.transport.send_packets([bytes(161)])

    def test_longest_legal_frame_survives_the_pipe_reader(self):
        import base64

        packet = bytes(512)
        self.transport.serve(io.BytesIO(b"RX 517 " + base64.b64encode(packet) + b"\nEND\n"))
        self.assertEqual(self.writes, [packet])

    def test_stop_prevents_later_traffic(self):
        self.transport.stop()
        self.transport.stop()
        with self.assertRaises(ConnectionError):
            self.transport.receive(b"RX 23 AQID\n")
        with self.assertRaises(ConnectionError):
            self.transport.send_packets([b"x"])
        self.assertEqual(self.output.getvalue(), b"")

    def test_disconnect_signals_controller_once_and_stops(self):
        self.transport.serve(io.BytesIO(b"RX 163 AQID\nEND\nRX 23 AQID\n"))
        self.assertEqual(self.closed, [True])
        self.assertEqual(self.writes, [b"\x01\x02\x03"])
        self.assertTrue(self.transport.stopped.is_set())

    def test_eof_and_malformed_input_close_without_retry(self):
        for data in (b"", b"RX 23 !\n", b"x" * 512):
            with self.subTest(size=len(data)):
                closed = []
                transport = self.bridge.PipeServer("lab", self.writes.append,
                                                   lambda: closed.append(True), sink=self.output)
                with self.assertRaises((ValueError, ConnectionError)):
                    transport.serve(io.BytesIO(data))
                self.assertTrue(transport.stopped.is_set())
                self.assertEqual(closed, [True])

    def test_discovery_only_accepts_public_device_info(self):
        self.assertTrue(self.bridge.info_request(b'{"action": "get_device_info"}'))
        for data in (b"{}", b"null", b"no", b'{"action":"provision_v2"}',
                     b'{"action":"get_device_info","extra":1}', b'{"action":"pairing_client_hello"}'):
            self.assertFalse(self.bridge.info_request(data))

    def test_pairing_is_not_attempted_without_a_local_sdk_token(self):
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as directory:
            self.assertEqual(self.bridge.pair_once(Path(directory)), "TOKEN_REQUIRED")
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_existing_pairing_is_preserved(self):
        from tempfile import TemporaryDirectory

        with TemporaryDirectory() as directory:
            marker = Path(directory) / "pairing.json"
            marker.touch()
            self.assertEqual(self.bridge.pair_once(Path(directory)), "ALREADY_PAIRED")
            self.assertEqual(marker.stat().st_size, 0)

    def test_discovery_closes_after_one_info_transfer(self):
        import base64
        import subprocess

        request = b'RX 163 ' + base64.b64encode(b'{"action":"get_device_info"}') + b'\n'
        out = subprocess.run([sys.executable, "-I", "-B", self.bridge.__file__, "discover"],
                             input=request * 2 + b"END\n", capture_output=True, check=True,
                             timeout=8).stdout.splitlines()
        self.assertTrue(out[0].startswith(b"READY MuseGadget"))
        self.assertEqual(out[-1], b"DONE INFO")
        packets = [base64.b64decode(line[3:]) for line in out[1:-1]]
        self.assertEqual(len(packets), packets[0][2])
