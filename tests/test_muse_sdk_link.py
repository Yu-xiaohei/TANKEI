"""A-09 opt-in interoperability checks with Meta's real Link client and in-memory VM.

Run with the fixed SDK's linux/src and linux/tests on PYTHONPATH. No network,
pairing, user configuration, real device commands, tasks or chat history.
"""

import asyncio
import json
import threading
import unittest
from contextlib import aclosing

from musegadget.link_client import acknowledgement
from musegadget.muse_turn import MuseTurn
from musegadget.noise import ApplicationResponse, BodyChunk, ServiceFrame
from test_link_client import make_session

from tankei_core.muse import ConnectorError
from tankei_core.muse_probe import probe_side_chats


SIDES = ("sample-a", "sample-b")


def event(side, kind, **data):
    return {"type": "event", "event": kind, "payload": {"session_id": side, **data}}


class LinkContract(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.link, self.vm = make_session(self.fail, [], register_device=False)
        self.stop = asyncio.Event()
        self.client = asyncio.create_task(self.link.run(self.stop))
        self.addAsyncCleanup(self.shutdown)
        async with asyncio.timeout(5):
            await self.vm.handshake()
            await self.link.wait_transport_ready()
        self.assertFalse(self.link.registered.is_set())

    async def shutdown(self):
        self.stop.set()
        await asyncio.wait_for(self.client, 5)

    async def request(self, path):
        frame = await asyncio.wait_for(self.vm.next_frame(), 3)
        self.assertEqual(frame.kind, "request")
        self.assertEqual((frame.value.verb, frame.value.path), ("POST", path))
        body = json.loads(frame.value.body)
        self.assertIn(body["session_id"], SIDES)
        return frame.stream_id, body

    async def respond(self, stream, status=200, body=None):
        await self.vm.send_frame(ServiceFrame.response(stream, ApplicationResponse(
            status=status, body=b"" if body is None else json.dumps(body).encode(),
            end_body=body is not None or status >= 400)))

    async def publish(self, stream, events, *, end=True):
        data = b"".join(json.dumps(e).encode() + b"\n" for e in events)
        await self.vm.send_frame(ServiceFrame.body_chunk(stream, BodyChunk(data=data, end_body=end)))

    async def check_pair(self, missing=False):
        for side in SIDES:
            stream, body = await self.request("/chat/subscribe")
            self.assertEqual(body, {"session_id": side})
            if missing and side == SIDES[1]:
                await self.respond(stream, 404)
                return
            await self.respond(stream)
            reset = await asyncio.wait_for(self.vm.next_frame(), 3)
            self.assertEqual((reset.kind, reset.stream_id), ("reset", stream))

    async def subscriptions(self):
        streams = {}
        for _ in SIDES:
            stream, body = await self.request("/chat/subscribe")
            streams[body["session_id"]] = stream
            await self.respond(stream)
        self.assertCountEqual(streams, SIDES)
        return streams

    async def test_existing_tankei_probe_counts_interleaved_streams(self):
        observer = asyncio.create_task(probe_side_chats(self.link, SIDES, is_current=lambda: True, timeout=5))
        await self.check_pair()
        streams = await self.subscriptions()
        for side in reversed(SIDES):
            msg = event(side, "message.user", message_id="same", role="user")
            await self.publish(streams[side], [msg, msg] if side == SIDES[0] else [msg])
        a, b = await observer
        self.assertEqual((a.distinct, a.duplicates, b.distinct, b.duplicates), (1, 1, 1, 0))

    async def test_missing_room_never_starts_a_subscription_or_sends(self):
        observer = asyncio.create_task(probe_side_chats(self.link, SIDES, is_current=lambda: True, timeout=5))
        await self.check_pair(missing=True)
        with self.assertRaisesRegex(ConnectorError, "^origin$"):
            await observer
        self.assertFalse(self.link.chat_subscribed.is_set())

    async def test_crossed_stream_is_rejected_by_tankei(self):
        observer = asyncio.create_task(probe_side_chats(self.link, SIDES, is_current=lambda: True, timeout=5))
        await self.check_pair()
        streams = await self.subscriptions()
        await self.publish(streams[SIDES[0]], [event(SIDES[1], "message.user", message_id="m")])
        with self.assertRaisesRegex(ConnectorError, "^origin$"):
            await observer
        reset = await asyncio.wait_for(self.vm.next_frame(), 3)
        self.assertEqual((reset.kind, reset.stream_id), ("reset", streams[SIDES[1]]))

    async def test_device_messages_and_bound_assistant_replies_are_separate(self):
        # This sends only through the upstream make_session() in-memory pipe.
        turns = {side: MuseTurn(side) for side in SIDES}
        opened = {side: asyncio.Event() for side in SIDES}
        observed = {side: asyncio.Event() for side in SIDES}

        async def listen(side):
            async with aclosing(self.link.subscribe_chat(side, opened=opened[side])) as events:
                async for item in events:
                    turns[side].feed(item)
                    observed[side].set()

        async with asyncio.timeout(5), asyncio.TaskGroup() as group:
            for side in SIDES:
                group.create_task(listen(side))
            streams = await self.subscriptions()
            await asyncio.gather(*(ready.wait() for ready in opened.values()))
            outgoing = {}
            for side in SIDES:
                pending = group.create_task(self.link.send_chat(f"TANKEI {side}", side))
                stream, body = await self.request("/chat/stream")
                self.assertEqual((body["session_id"], body["message"]), (side, f"TANKEI {side}"))
                self.assertTrue(body["device_id"])
                outgoing[side] = (stream, pending)
            for side in reversed(SIDES):
                stream, pending = outgoing[side]
                rows = [
                    event(side, "message.assistant", message_id="unrelated",
                          reply_to_message_id="old", display_text="ignore"),
                    event(side, "message.assistant", message_id="r1",
                          reply_to_message_id="u1", display_text=f"OK {side}"),
                ]
                if side == SIDES[1]:
                    await self.publish(streams[side], rows)
                    await observed[side].wait()
                self.assertFalse(turns[side].replies)
                await self.respond(stream, body={"result": {"message_id": "u1", "session_id": side}})
                turns[side].acknowledge(acknowledgement(await pending))
                if side == SIDES[0]:
                    self.assertFalse(turns[side].replies)
                    await self.publish(streams[side], rows)
        for side, turn in turns.items():
            reply, = turn.replies.values()
            self.assertTrue(reply.bound and reply.done)
            self.assertEqual(reply.text, f"OK {side}")


class LinkInvocationContract(unittest.IsolatedAsyncioTestCase):
    async def test_reversed_results_keep_call_ids_but_handler_has_no_origin(self):
        loop = asyncio.get_running_loop()
        first_started = asyncio.Event()
        release_first = threading.Event()
        calls = []

        def observe(command, params, timeout_ms):
            # Hold the first callback until the VM has received the second result.
            calls.append((command, params, timeout_ms))
            ordinal = len(calls)
            if ordinal == 1:
                loop.call_soon_threadsafe(first_started.set)
                if not release_first.wait(8):
                    raise TimeoutError("first callback was not released")
            return {"ok": True, "payload": {"ordinal": ordinal}}

        link, vm = make_session(observe, [])
        stop = asyncio.Event()
        client = asyncio.create_task(link.run(stop))
        try:
            async with asyncio.timeout(7):
                await vm.handshake()
                await vm.accept_control_stream()
                registration = await vm.next_message()
                self.assertEqual(registration["method"], "link.register")
                await vm.send_message({"type": "res", "id": registration["id"], "ok": True})
                await link.registered.wait()
                request = {"method": "link.invoke", "command": "tankei.sample",
                           "params": {"sample": "public"}, "timeout_ms": 10000}
                await vm.send_message({**request, "id": "call-1"})
                await first_started.wait()
                await vm.send_message({**request, "id": "call-2"})
                for ordinal in (2, 1):
                    result = await vm.next_message()
                    self.assertEqual(result, {"method": "link.result", "id": f"call-{ordinal}",
                                              "ok": True, "payload": {"ordinal": ordinal}})
                    release_first.set()
                self.assertEqual(calls, [("tankei.sample", {"sample": "public"}, 10000)] * 2)
        finally:
            release_first.set()
            stop.set()
            await asyncio.wait_for(client, 5)
