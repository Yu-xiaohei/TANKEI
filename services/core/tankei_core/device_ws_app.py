"""Isolated FastAPI WebSocket app factory for the A-11 gateway.

The production Core server does not mount this app yet. It exists so the
transport boundary can be tested with an actual WebSocket client before
database migrations, certificates and device credentials are available.
"""

from __future__ import annotations

from collections.abc import Callable

from fastapi import FastAPI, WebSocket, WebSocketDisconnect

from .device_gateway import DeviceGateway
from .device_transport import DeviceTransport


def create_device_app(transport_factory: Callable[[], DeviceTransport]) -> FastAPI:
    app = FastAPI(title="TANKEI A-11 device transport", openapi_url=None)
    gateway = DeviceGateway(transport_factory)

    @app.websocket("/v1/devices/connect")
    async def connect(websocket: WebSocket):
        try:
            await gateway.serve(websocket)
        except WebSocketDisconnect:
            await websocket.close(1000)

    return app
