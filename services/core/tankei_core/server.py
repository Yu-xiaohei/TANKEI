from collections.abc import Callable
from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from . import VERSION, recovery
from .config import HOST, Config
from .database import DatabaseError, check_ready
from .device_transport import DeviceTransport
from .device_ws_app import register_device_routes
from .receipt import BadRequest, INVALID, MAX_BYTES, UNAVAILABLE, submit


async def read_json(request):
    if request.headers.get("content-type", "").partition(";")[0].strip().lower() != "application/json":
        return b""
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > MAX_BYTES:
            return b""
        raw.extend(chunk)
    return bytes(raw)


async def respond(request, operation, config, *args):
    try:
        status, data = await run_in_threadpool(
            operation, config, request.headers.getlist("authorization"), *args)
    except BadRequest:
        status, data = INVALID
    except DatabaseError:
        status, data = UNAVAILABLE
    return JSONResponse(data, status_code=status, headers={"Cache-Control": "no-store"})


def create_app(config: Config, *,
               device_transport_factory: Callable[[], DeviceTransport] | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app):
        await run_in_threadpool(recovery.recover, config)
        yield

    app = FastAPI(title="TANKEI Core", version=VERSION, openapi_url=None, lifespan=lifespan)
    if device_transport_factory is not None:
        register_device_routes(app, device_transport_factory)

    @app.post("/v1/tasks")
    async def accept(request: Request):
        return await respond(request, submit, config, await read_json(request))

    @app.get("/v1/tasks/{task_id}")
    async def current(request: Request, task_id: str):
        return await respond(request, recovery.current, config, task_id)

    @app.post("/v1/tasks/{task_id}/changes")
    async def change(request: Request, task_id: str):
        return await respond(request, recovery.change, config, task_id, await read_json(request))

    @app.get("/v1/inbox")
    async def inbox(request: Request):
        return await respond(request, recovery.inbox, config, request.query_params.multi_items())

    @app.post("/v1/inbox/{event_id}/ack")
    async def acknowledge(request: Request, event_id: str):
        async for chunk in request.stream():
            if chunk:
                return await respond(request, recovery.acknowledge, config, event_id, True)
        return await respond(request, recovery.acknowledge, config, event_id, bool(request.query_params))

    @app.get("/health/ready")
    def readiness(response: Response):
        response.headers["Cache-Control"] = "no-store"
        try:
            check_ready(config)
        except DatabaseError:
            response.status_code = 503
            return {"ready": False}
        return {"ready": True}

    return app


def serve(config: Config, port: int) -> int:
    app = create_app(config)
    server = uvicorn.Server(uvicorn.Config(
        app, host=HOST, port=port, lifespan="on", workers=1, proxy_headers=False,
        access_log=False, log_level="critical", ws="none",
    ))
    server.run()
    if not server.started:
        raise DatabaseError
    return 0
