"""Opt-in A-11 lab with loopback TLS, synthetic sessions and no task routes."""

import re
from uuid import UUID

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from .config import HOST
from .database import DatabaseError
from .device_lab import DeviceLab
from .device_transport import FrameError, decode_frame
from .device_ws_app import register_device_routes
from .receipt import DENIED, INVALID, UNAVAILABLE
from .server import read_json

_AUTH = re.compile(r"(?i:Bearer) ([a-zA-Z0-9_-]{43})")
_PAIR = {"pair_ref"}
_TARGET = _PAIR | {"device_id"}
_DECISION = _TARGET | {"fingerprint"}
_STOP = {"binding_ref", "device_id"}
_FIELDS = {
    "invite": _PAIR, "lookup": _PAIR, "confirm": _DECISION, "reject": _DECISION,
    "revoke": _PAIR, "cancel": _PAIR, "stop": _PAIR, "freeze": set(), "snapshot": _PAIR,
    "claim": {"code", "device_id"}, "claim-status": {"device_id"}, "bind": _TARGET, "restore": _TARGET,
    "pending-stop": _STOP, "ack": _STOP,
    "stop-status": _TARGET, "local-stop": _TARGET,
}


def _local(request):
    return (request.scope["scheme"] in ("https", "wss") and request.client
            and request.client.host == HOST and request.scope["server"][0] == HOST
            and not any(name in request.headers for name in ("origin", "cookie", "forwarded",
                                                            "x-forwarded-for", "x-forwarded-proto")))


def _dispatch(lab, action, token, raw):
    data = decode_frame(raw)
    if action not in _FIELDS or data.keys() != _FIELDS[action] or any(
            type(v) is not str for v in data.values()):
        return INVALID
    service = lab.enrollment
    ref = None
    for name in ("pair_ref", "binding_ref"):
        if name in data:
            try:
                ref = UUID(data[name])
            except ValueError:
                return INVALID
            if not ref.int or str(ref) != data[name]:
                return INVALID
    device = data.get("device_id")
    if action == "invite":
        invite = service.invite(token, ref)
        if invite is None:
            return DENIED
        return 201, {"state": "issued", "code": invite.code, "qr": invite.qr,
                     "expires_at": invite.expires_at.isoformat()}
    if action == "claim":
        pair = service.claim(data["code"], device, token)
        return (200, {"state": "pending", "pair_ref": str(pair)}) if pair else DENIED
    if action == "claim-status":
        status = service.claim_status(device, token)
        return (200, {"state": status[0], "pair_ref": str(status[1])}) if status else DENIED
    if action == "lookup":
        view = service.lookup(token, ref)
        if view is None:
            return DENIED
        result = {"state": view.state}
        if view.state in ("issued", "pending", "confirmed"):
            result["expires_at"] = view.expires_at.isoformat()
        if view.state == "pending":
            result.update(device_id=view.device_id, fingerprint=view.fingerprint)
        return 200, result
    if action == "snapshot":
        snapshot = lab.snapshot(token, ref)
        return (200, snapshot) if snapshot else DENIED
    if action in ("bind", "restore"):
        if action == "bind" and service.bind(ref, device, token) is None:
            return DENIED
        binding = lab.restore(ref, device, token)
        if binding is None:
            return UNAVAILABLE if action == "bind" else DENIED
        return 200, {"state": "bound", "binding_ref": str(binding)}
    if action in ("confirm", "reject"):
        state = service.decide(token, ref, action, device, data["fingerprint"])
    elif action == "freeze":
        state = service.freeze(token)
    elif action == "pending-stop":
        state = "stop_requested" if service.stop_pending(ref, device, token) else "denied"
    elif action == "ack":
        state = service.acknowledge(ref, device, token)
    elif action == "stop-status":
        state = service.inspect_stop(ref, device, token)
    elif action == "local-stop":
        state = service.confirm_local_stop(ref, device, token)
    else:
        state = {"cancel": service.cancel, "stop": service.stop, "revoke": service.revoke}[action](token, ref)
    return (200, {"state": state}) if state != "denied" else DENIED


def _login(login, action, token, raw):
    data = decode_frame(raw)
    if action == "logout":
        if data or not token:
            return INVALID
        return (200, {"state": "signed_out"}) if login.logout(token) else DENIED
    if action == "reenter" and token and data.keys() == {"password"}:
        ticket = login.reenter(token, "web", data["password"])
    elif token:
        return DENIED
    elif action == "begin" and data.keys() == {"password", "client"}:
        # This lab entry is for the web console; the caller cannot select a longer lifetime.
        if data["client"] != "web":
            return INVALID
        ticket = login.begin("web", data["password"])
        return (202, {"challenge": ticket.key, "expires_at": ticket.expires_at.isoformat()}) if ticket else DENIED
    elif action == "finish" and data.keys() == {"challenge", "sms", "totp"}:
        ticket = login.finish(data["challenge"], data["sms"], data["totp"], client="web")
    else:
        return INVALID
    if not ticket:
        return DENIED
    return 200, {"session": ticket.key, "expires_at": ticket.expires_at.isoformat(), "client": ticket.client}


def create_device_lab_app(lab: DeviceLab, *, login=None) -> FastAPI:
    app = FastAPI(title="TANKEI A-11 isolated lab", openapi_url=None, redirect_slashes=False)
    register_device_routes(app, lab.transport, allow=_local, threaded=True)

    async def respond(request, target, operation, action, *, anonymous=False):
        headers = request.headers.getlist("authorization")
        token = _AUTH.fullmatch(headers[0]) if len(headers) == 1 else None
        if not _local(request) or (not token and (not anonymous or headers)):
            status, body = DENIED
        elif request.scope["query_string"] or len(request.headers.getlist("content-type")) != 1:
            status, body = INVALID
        else:
            try:
                status, body = await run_in_threadpool(operation, target, action, token[1] if token else None,
                                                       await read_json(request))
            except FrameError:
                status, body = INVALID
            except DatabaseError:
                status, body = UNAVAILABLE
        return JSONResponse(body, status_code=status, headers={"Cache-Control": "no-store"})

    @app.post("/v1/pairing/{action}")
    async def pairing(request: Request, action: str):
        return await respond(request, lab, _dispatch, action)

    if login is not None:
        @app.post("/v1/login/{action}")
        async def authenticate(request: Request, action: str):
            return await respond(request, login, _login, action, anonymous=action in ("begin", "finish"))

    return app
