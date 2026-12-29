"""Network-neutral async gateway for the A-11 device transport contract."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any, Protocol

from .device_transport import DeviceTransport, TransportReply


class SocketLike(Protocol):
    async def accept(self) -> None: ...
    async def receive_bytes(self) -> bytes: ...
    async def send_json(self, value: dict[str, Any]) -> None: ...
    async def close(self, code: int = 1000) -> None: ...


def _payload(reply: TransportReply) -> dict[str, Any]:
    body: dict[str, Any] = {"state": reply.state}
    if reply.generation is not None:
        body["generation"] = reply.generation
    if reply.snapshot is not None:
        body["link"] = reply.snapshot.link
        body["seq"] = reply.snapshot.seq
    return body


class DeviceGateway:
    """Serve one socket with an already configured DeviceTransport."""

    def __init__(self, transport_factory: Callable[[], DeviceTransport], *, threaded=False):
        self._transport_factory = transport_factory
        self._threaded = threaded

    async def _run(self, operation, *args):
        # The PostgreSQL adapter may wait for a transaction; SQLite fixtures are thread-bound.
        if self._threaded:
            return await asyncio.to_thread(operation, *args)
        return operation(*args)

    async def serve(self, socket: SocketLike) -> None:
        transport = self._transport_factory()
        await socket.accept()
        try:
            connect = await self._run(transport.connect, await socket.receive_bytes())
            await socket.send_json(_payload(connect))
            if connect.state not in ("connected", "reconnected"):
                await socket.close(4403)
                return
            while True:
                reply = await self._run(transport.receive, await socket.receive_bytes())
                await socket.send_json(_payload(reply))
                if reply.state in ("denied", "stale", "unavailable", "invalid", "not_connected"):
                    await socket.close(4403)
                    return
        except StopAsyncIteration:
            await socket.close(1000)
        except (ConnectionError, EOFError):
            return
        finally:
            await self._run(transport.close)
