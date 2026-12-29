"""Isolated FastAPI WebSocket adapter. Not mounted by the regular Core server."""

from __future__ import annotations

from collections.abc import Callable

from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from .device_gateway import DeviceGateway
from .device_transport import DeviceTransport


class _BinarySocket:
    def __init__(self, websocket):
        self.socket = websocket
        self.accept = websocket.accept
        self.send_json = websocket.send_json
        self.close = websocket.close

    async def receive_bytes(self):
        event = await self.socket.receive()
        if event["type"] == "websocket.disconnect":
            raise WebSocketDisconnect(event["code"])
        if event.get("bytes") is None:
            await self.socket.close(1003)
            raise WebSocketDisconnect(1003)
        return event["bytes"]


def register_device_routes(app: FastAPI, transport_factory: Callable[[], DeviceTransport],
                           *, allow=None, threaded=False) -> FastAPI:
    gateway = DeviceGateway(transport_factory, threaded=threaded)

    @app.websocket("/v1/devices/connect")
    async def connect(websocket: WebSocket):
        if websocket.scope["query_string"] or (allow is not None and not allow(websocket)):
            await websocket.close(4403)
            return
        try:
            await gateway.serve(_BinarySocket(websocket))
        except WebSocketDisconnect:
            return

    return app


def create_device_app(transport_factory: Callable[[], DeviceTransport]) -> FastAPI:
    app = FastAPI(title="TANKEI A-11 device transport", openapi_url=None)
    register_device_routes(app, transport_factory)
    return app
