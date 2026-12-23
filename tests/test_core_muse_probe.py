"""A-09: synthetic Link subscriptions only. Never pair a device or send a chat."""

import asyncio
import unittest
from types import SimpleNamespace

from tankei_core.muse import ConnectorError


SIDES = ("side-a", "side-b")


def row(side, message="m1", **fields):
    return {"type": "event", "event": "message.user",
            "payload": {"session_id": side, "message_id": message, "role": "user", **fields}}


class Link:
    """Only the two read operations from LinkSession; no fallback chat or send API."""

    def __init__(self):
        self.rooms = {s: SimpleNamespace(session_id=s, exists=True) for s in SIDES}
        self.events = {s: [row(s)] for s in SIDES}
        self.lookups = []
        self.opened = []
        self.closed = []
        self.current = True

    async def open_side_chat(self, session_id):
        self.lookups.append(session_id)
        return self.rooms[session_id]

    async def subscribe_chat(self, session_id):
        self.opened.append(session_id)
        try:
            await asyncio.sleep(0)
            for event in self.events[session_id]:
                if isinstance(event, Exception):
                    raise event
                if isinstance(event, asyncio.Event):
                    await event.wait()
                else:
                    yield event
        finally:
            self.closed.append(session_id)


class ProbeTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.link = Link()

    async def probe(self, sides=SIDES, **options):
        from tankei_core.muse_probe import probe_side_chats

        return await probe_side_chats(self.link, sides, is_current=lambda: self.link.current, **options)

    async def test_same_local_id_is_scoped_to_its_stream_and_echoes_are_counted_once(self):
        self.link.events[SIDES[0]] = [row(SIDES[0], content="private"), row(SIDES[0]),
                                     row(SIDES[0], "m2")]
        self.link.events[SIDES[1]] = [{"type": "event", "event": "message.user",
                                      "session_id": SIDES[1], "payload": {"id": "m1"}}]
        a, b = await self.probe()
        self.assertEqual((a.distinct, a.duplicates, b.distinct, b.duplicates), (2, 1, 1, 0))
        self.assertEqual(a.incomplete + b.incomplete, 0)
        self.assertCountEqual(self.link.closed, SIDES)
        for private in ("private", "m1", *SIDES):
            self.assertNotIn(private, repr((a, b)))

    async def test_no_main_chat_implicit_pair_or_extra_room(self):
        for pair in ((), ("a",), ("a", "b", "c"), ("a", "a"), ("", "b"), ("main", "b"),
                     (" a", "b"), ("bad\0id", "b"), ("x" * 513, "b"), (None, "b"), "ab"):
            with self.subTest(pair=pair), self.assertRaisesRegex(ConnectorError, "^invalid$"):
                await self.probe(pair)
        self.assertEqual(self.link.lookups, [])

    async def test_both_sides_must_already_exist_and_match_before_subscribing(self):
        for name, value in (("exists", False), ("exists", 1), ("session_id", "elsewhere")):
            with self.subTest(name=name, value=value):
                self.link = Link()
                setattr(self.link.rooms[SIDES[1]], name, value)
                with self.assertRaisesRegex(ConnectorError, "^origin$"):
                    await self.probe()
                self.assertFalse(self.link.opened)

    async def test_missing_ids_are_evidence_gaps_not_inferred_from_order_or_chat_text(self):
        self.link.events[SIDES[0]] = [
            {"type": "event", "event": "message.user", "message_id": "m",
             "payload": {"content": "session_id=side-a"}},
            {"type": "event", "event": "message.user", "seq": 2, "payload": {"session_id": SIDES[0]}},
            row(SIDES[0], None), row(SIDES[0], "m", role="assistant"),
            row(SIDES[0], display_text_ready=False), {"type": "event", "event": "message.assistant"},
        ]
        a, b = await self.probe()
        self.assertEqual((a.distinct, a.incomplete, b.distinct), (0, 3, 1))

    async def test_conflicting_fields_abort_both_streams(self):
        for bad in (row(SIDES[1]), row(SIDES[0]) | {"session_id": SIDES[1]},
                    row(SIDES[0]) | {"message_id": "other"}, row(SIDES[0], id="other")):
            self.link = Link()
            self.link.events = {SIDES[0]: [bad], SIDES[1]: [asyncio.Event()]}
            with self.assertRaisesRegex(ConnectorError, "^origin$"):
                await self.probe()
            self.assertCountEqual(self.link.closed, SIDES)

    async def test_revoked_before_and_during_subscription(self):
        self.link.current = False
        with self.assertRaisesRegex(ConnectorError, "^denied$"):
            await self.probe()
        self.assertFalse(self.link.lookups)
        self.link.current = True
        gate = asyncio.Event()
        self.link.events[SIDES[1]] = [gate, row(SIDES[1])]
        task = asyncio.create_task(self.probe())
        async with asyncio.timeout(2):
            while not self.link.opened and not task.done():
                await asyncio.sleep(0)
        self.link.current = False
        gate.set()
        with self.assertRaisesRegex(ConnectorError, "^denied$"):
            await task
        self.assertCountEqual(self.link.closed, self.link.opened)

    async def test_errors_and_timeout_do_not_expose_details_or_leave_streams_running(self):
        for event in (RuntimeError("private detail"), asyncio.Event()):
            self.link = Link()
            self.link.events[SIDES[0]] = [event]
            with self.assertRaisesRegex(ConnectorError, "^unavailable$"):
                await self.probe(timeout=0.1)
            self.assertCountEqual(self.link.closed, SIDES)

    async def test_bounded_sample_closes_even_on_endless_unrelated_events(self):
        self.link.events[SIDES[0]] = [{"type": "event", "event": "delta.text_append"}] * 32 + [
            RuntimeError("read beyond limit")]
        a, b = await self.probe()
        self.assertEqual((a.distinct, a.limited, b.distinct, b.limited), (0, True, 1, False))
        self.assertCountEqual(self.link.closed, SIDES)

    async def test_live_stream_stops_at_deadline_with_counts_not_a_delivery_receipt(self):
        for side in SIDES:
            self.link.events[side].append(asyncio.Event())
        a, b = await self.probe(timeout=0.1)
        self.assertEqual((a.distinct, b.distinct), (1, 1))
        self.assertTrue(a.limited and b.limited)
        self.assertCountEqual(self.link.closed, SIDES)

    async def test_deadline_cannot_be_disabled_or_extended(self):
        for timeout in (True, None, 0, -1, 31, float("nan"), float("inf")):
            with self.subTest(timeout=timeout), self.assertRaisesRegex(ConnectorError, "^invalid$"):
                await self.probe(timeout=timeout)
        self.assertFalse(self.link.lookups)
