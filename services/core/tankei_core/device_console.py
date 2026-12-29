"""A-11 single-owner browser surface, only mounted by the disposable loopback lab."""

from datetime import UTC
from pathlib import Path

import segno
from fastapi import Request
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool

from .config import HOST
from .database import DatabaseError
from .device_lab_app import _dispatch, create_device_lab_app
from .device_transport import FrameError, decode_frame
from .receipt import DENIED, INVALID, UNAVAILABLE
from .server import read_json

_ROOT = Path(__file__).resolve().parents[3]
_FILES = {
    "/console/": ("apps/web/console/index.html", "text/html"),
    "/console/console.js": ("apps/web/console/console.js", "text/javascript"),
    "/console/console.css": ("apps/web/console/console.css", "text/css"),
    "/apps/web/device-summary.js": ("apps/web/device-summary.js", "text/javascript"),
    "/apps/web/theme.css": ("apps/web/theme.css", "text/css"),
    "/apps/web/alpha/pairing.css": ("apps/web/alpha/pairing.css", "text/css"),
    "/packages/design/components.css": ("packages/design/components.css", "text/css"),
    "/console/brand.svg": ("assets/brand/03-web/tankei-web-auto-theme.svg", "image/svg+xml"),
    "/console/node-light.png": ("assets/brand/05-node/tankei-node-light-512.png", "image/png"),
    "/console/node-dark.png": ("assets/brand/05-node/tankei-node-dark-512.png", "image/png"),
}
_HEADERS = {
    "Cache-Control": "no-store",
    "Content-Security-Policy": "default-src 'self'; img-src 'self' data:; object-src 'none'; "
                               "frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
    "Referrer-Policy": "no-referrer",
    "X-Content-Type-Options": "nosniff",
}
_SESSION, _CHALLENGE = "__Host-session", "__Host-challenge"
_COOKIE = dict(secure=True, httponly=True, samesite="strict", path="/")
_ACTIONS = {"invite", "lookup", "confirm", "reject", "cancel", "snapshot", "revoke", "stop"}


def _response(status, body):
    return JSONResponse(body, status_code=status, headers=_HEADERS)


def _safe(request):
    server = request.scope.get("server")
    if (not server or server[0] != HOST or request.scope["scheme"] != "https"
            or not request.client or request.client.host != HOST):
        return False
    origin = f"{HOST}:{server[1]}"
    headers = request.headers
    if (headers.getlist("host") != [origin] or any(h in headers for h in (
            "forwarded", "x-forwarded-for", "x-forwarded-proto", "authorization"))):
        return False
    if request.method == "GET":
        return not request.scope["query_string"]
    return (headers.getlist("origin") == ["https://" + origin]
            and headers.getlist("x-tankei-console") == ["1"]
            and len(headers.getlist("cookie")) <= 1
            and all(headers.get("cookie", "").count(name + "=") <= 1 for name in (_SESSION, _CHALLENGE)))


def _owner(lab, login, action, cookies, raw):
    data = decode_frame(raw)
    session = cookies.get(_SESSION)
    if action == "begin":
        if data.keys() != {"password"}:
            return _response(*INVALID)
        pending = login.begin("web", data["password"])
        if not pending:
            return _response(*DENIED)
        response = _response(202, {"state": "challenge", "expires_at": pending.expires_at.isoformat()})
        response.set_cookie(_CHALLENGE, pending.key, expires=pending.expires_at.astimezone(UTC), **_COOKIE)
        return response
    if action in ("finish", "reenter"):
        if action == "finish" and data.keys() == {"sms", "totp"}:
            ticket = login.finish(cookies.get(_CHALLENGE), data["sms"], data["totp"], client="web")
        elif action == "reenter" and data.keys() == {"password"}:
            ticket = login.reenter(session, "web", data["password"])
        else:
            return _response(*INVALID)
        if not ticket:
            return _response(*DENIED)
        response = _response(200, {"state": "signed_in", "expires_at": ticket.expires_at.isoformat()})
        response.delete_cookie(_CHALLENGE, **_COOKIE)
        response.set_cookie(_SESSION, ticket.key, expires=ticket.expires_at.astimezone(UTC), **_COOKIE)
        return response
    if action == "logout" and not data:
        login.logout(session)
        response = _response(200, {"state": "signed_out"})
        for name in (_CHALLENGE, _SESSION):
            response.delete_cookie(name, **_COOKIE)
        return response
    if action not in _ACTIONS and not (action == "session" and not data):
        return _response(*INVALID)
    active = login.status(session, "web")
    if not active:
        return _response(*DENIED)
    if action == "session":
        return _response(200, active)
    status, result = _dispatch(lab, action, session, raw)
    if action == "invite" and status == 201:
        result["image"] = segno.make_qr(result.pop("qr"), error="m").png_data_uri(scale=7)
    return _response(status, result)


def create_console(lab, login):
    app = create_device_lab_app(lab)

    async def resource(request: Request):
        if not _safe(request):
            return _response(*DENIED)
        path, content_type = _FILES[request.scope["path"]]
        body = await run_in_threadpool((_ROOT / path).read_bytes)
        return Response(body, media_type=content_type, headers=_HEADERS)

    for path in _FILES:
        app.add_api_route(path, resource, methods=["GET"])

    @app.post("/console/{action}")
    async def owner_action(request: Request, action: str):
        if not _safe(request):
            return _response(*DENIED)
        if request.scope["query_string"] or len(request.headers.getlist("content-type")) != 1:
            return _response(*INVALID)
        try:
            return await run_in_threadpool(_owner, lab, login, action, request.cookies, await read_json(request))
        except FrameError:
            return _response(*INVALID)
        except DatabaseError:
            return _response(*UNAVAILABLE)

    return app
