"""A-11 async gateway tests using an in-memory socket double."""

import asyncio
import json
import unittest
from datetime import UTC, datetime
from types import SimpleNamespace

from tankei_core.device_gateway import DeviceGateway


class SocketDouble:
    def __init__(self, frames):
        self.frames = list(frames)
        self.sent = []
        self.accepted = False
        self.closed = None

    async def accept(self):
        self.accepted = True

    async def receive_bytes(self):
        if not self.frames:
            raise StopAsyncIteration
        return self.frames.pop(0)

    async def send_json(self, value):
        self.sent.append(value)

    async def close(self, code=1000):
        self.closed = code


class TransportDouble:
    def __init__(self, replies):
        self.replies = iter(replies)
        self.closed = False

    def connect(self, _raw):
        return next(self.replies)

    def receive(self, _raw):
        return next(self.replies)

    def close(self):
        self.closed = True


class DeviceGatewayTest(unittest.TestCase):
    def test_accepts_connects_reports_and_closes_cleanly(self):
        transport = TransportDouble([
            SimpleNamespace(state="connected", generation=1, snapshot=None),
            SimpleNamespace(
                state="accepted", generation=1,
                snapshot=SimpleNamespace(link="online", seq=1),
            ),
        ])
        socket = SocketDouble([b"connect", b"heartbeat"])
        asyncio.run(DeviceGateway(lambda: transport).serve(socket))
        self.assertTrue(socket.accepted)
        self.assertEqual(socket.sent, [
            {"state": "connected", "generation": 1},
            {"state": "accepted", "generation": 1, "link": "online", "seq": 1},
        ])
        self.assertEqual(socket.closed, 1000)
        self.assertTrue(transport.closed)

    def test_rejects_connection_before_reading_more_frames(self):
        transport = TransportDouble([
            SimpleNamespace(state="denied", generation=None, snapshot=None),
        ])
        socket = SocketDouble([b"bad-connect", b"must-not-read"])
        asyncio.run(DeviceGateway(lambda: transport).serve(socket))
        self.assertEqual(socket.sent, [{"state": "denied"}])
        self.assertEqual(socket.closed, 4403)
        self.assertEqual(socket.frames, [b"must-not-read"])
        self.assertTrue(transport.closed)

    def test_real_transport_reply_is_json_safe_and_stop_closes(self):
        from tankei_core.device_transport import TransportReply

        transport = TransportDouble([
            TransportReply("connected", generation=2),
            TransportReply("denied", generation=2),
        ])
        socket = SocketDouble([json.dumps({"x": 1}).encode(), b"stop"])
        asyncio.run(DeviceGateway(lambda: transport).serve(socket))
        json.dumps(socket.sent)
        self.assertEqual(socket.closed, 4403)

    def test_duplicate_generation_is_not_a_second_authorized_socket(self):
        from tankei_core.device_transport import TransportReply

        socket = SocketDouble([b"connect", b"unread"])
        transport = TransportDouble([TransportReply("duplicate"), TransportReply("denied")])
        asyncio.run(DeviceGateway(lambda: transport).serve(socket))
        self.assertEqual(socket.frames, [b"unread"])
        self.assertEqual(socket.closed, 4403)


if __name__ == "__main__":
    unittest.main()
