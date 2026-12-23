"""Read-only Link compatibility probe. No pairing, task access, delivery or approvals."""

import asyncio
import re
from collections.abc import AsyncGenerator, Callable
from contextlib import aclosing
from dataclasses import dataclass
from typing import Protocol

from .muse import ConnectorError


class Side(Protocol):
    session_id: str
    exists: bool


class ReadLink(Protocol):
    async def open_side_chat(self, session_id: str) -> Side: ...

    def subscribe_chat(self, session_id: str) -> AsyncGenerator[dict, None]: ...


@dataclass(frozen=True)
class Observation:
    distinct: int
    duplicates: int
    incomplete: int
    limited: bool


def _identifier(value):
    return type(value) is str and re.fullmatch(r"[A-Za-z0-9_.:-]{1,512}", value) is not None


def _message(event, side):
    """Return False for unrelated events, None for insufficient metadata, or an ID."""
    if not isinstance(event, dict) or event.get("type") != "event":
        return False
    payload = event.get("payload")
    if not isinstance(payload, dict):
        payload = {}
    sessions = [obj["session_id"] for obj in (payload, event) if "session_id" in obj]
    if any(value != side for value in sessions):
        raise ConnectorError("origin")
    if (event.get("event") != "message.user" or payload.get("role") not in (None, "user")
            or payload.get("display_text_ready") is False):
        return False
    ids = [obj["message_id"] for obj in (payload, event) if "message_id" in obj]
    if "id" in payload:
        ids.append(payload["id"])
    if not sessions or not ids or not all(map(_identifier, ids)):
        return None
    if len(set(ids)) != 1:
        raise ConnectorError("origin")
    return ids[0]


async def probe_side_chats(link: ReadLink, sides: tuple[str, str], *,
                           is_current: Callable[[], bool], timeout: float = 30) -> tuple[Observation, Observation]:
    """The local host supplies the approved pair and checks its continued authorization."""
    if (type(sides) is not tuple or len(sides) != 2 or sides[0] == sides[1]
            or not all(_identifier(s) and s.lower() != "main" for s in sides)
            or type(timeout) not in (int, float) or not 0 < timeout <= 30):
        raise ConnectorError("invalid")

    def check():
        if is_current() is not True:
            raise ConnectorError("denied")

    deadline = asyncio.get_running_loop().time() + timeout

    async def observe(side):
        check()
        seen = set()
        duplicates = incomplete = count = 0
        window = asyncio.timeout_at(deadline)
        try:
            async with window, aclosing(link.subscribe_chat(side)) as events:
                async for event in events:
                    check()
                    message = _message(event, side)
                    if message is None:
                        incomplete += 1
                    elif message is not False:
                        if message in seen:
                            duplicates += 1
                        seen.add(message)
                    count += 1
                    if count == 32:
                        break
        except TimeoutError:
            if not window.expired() or not count:
                raise
        return Observation(len(seen), duplicates, incomplete, count == 32 or window.expired())

    try:
        async with asyncio.timeout_at(deadline):
            for side in sides:
                check()
                room = await link.open_side_chat(side)
                if room.exists is not True or room.session_id != side:
                    raise ConnectorError("origin")
        # Open neither stream until both lookups pass. Close both on any failure.
        readers = [asyncio.create_task(observe(side)) for side in sides]
        try:
            a, b = await asyncio.gather(*readers)
        finally:
            for reader in readers:
                reader.cancel()
            await asyncio.gather(*readers, return_exceptions=True)
        check()
        return a, b
    except ConnectorError:
        raise
    except Exception:
        raise ConnectorError("unavailable") from None
