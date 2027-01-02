import json
import re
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


_BEARER = re.compile(r"Bearer ([A-Za-z0-9_-]{43})")


def _login_response(status, body):
    return JSONResponse(body, status_code=status, headers={"Cache-Control": "no-store"})


def _login_request(login, action, headers, raw):
    try:
        data = json.loads(raw.decode("utf-8")) if raw else {}
    except (UnicodeDecodeError, json.JSONDecodeError):
        return 400, {"state": "invalid"}
    if type(data) is not dict or any(type(key) is not str for key in data):
        return 400, {"state": "invalid"}
    authorization = headers.getlist("authorization")
    token = None
    if len(authorization) == 1:
        match = _BEARER.fullmatch(authorization[0])
        token = match.group(1) if match else None
    if action == "begin" and set(data) == {"password"} and token is None:
        ticket = login.begin("web", data["password"])
        return (202, {"state": "challenge", "challenge": ticket.key,
                      "expires_at": ticket.expires_at.isoformat()}) if ticket else (403, {"state": "denied"})
    if action == "finish" and set(data) == {"challenge", "sms", "totp"} and token is None:
        ticket = login.finish(data["challenge"], data["sms"], data["totp"], client="web")
        return (200, {"state": "signed_in", "session": ticket.key,
                      "expires_at": ticket.expires_at.isoformat()}) if ticket else (403, {"state": "denied"})
    if action == "reenter" and set(data) == {"password"} and token is not None:
        ticket = login.reenter(token, "web", data["password"])
        return (200, {"state": "signed_in", "session": ticket.key,
                      "expires_at": ticket.expires_at.isoformat()}) if ticket else (403, {"state": "denied"})
    if action == "status" and not data and token is not None:
        result = login.status(token, "web")
        return (200, result) if result else (403, {"state": "denied"})
    if action == "logout" and not data and token is not None:
        return (200, {"state": "signed_out"}) if login.logout(token) else (403, {"state": "denied"})
    return 400, {"state": "invalid"}


def create_app(config: Config, *,
               device_transport_factory: Callable[[], DeviceTransport] | None = None,
               login=None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app):
        await run_in_threadpool(recovery.recover, config)
        yield

    app = FastAPI(title="TANKEI Core", version=VERSION, openapi_url=None, lifespan=lifespan)
    if device_transport_factory is not None:
        register_device_routes(app, device_transport_factory)

    if login is not None:
        @app.post("/v1/login/{action}")
        async def authenticate(request: Request, action: str):
            if request.scope["query_string"]:
                return _login_response(400, {"state": "invalid"})
            return _login_response(*_login_request(
                login, action, request.headers, await read_json(request)
            ))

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
