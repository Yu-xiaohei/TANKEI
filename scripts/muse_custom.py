"""Opt-in A-09 experiment. One connection, two fixed samples, no chat identity."""

import hashlib
import re
import secrets
import time
from dataclasses import dataclass
from threading import Lock
from uuid import UUID

from fastapi import BackgroundTasks, FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from muse_cloud import SAMPLES, sample_operation
from tankei_core import receipt
from tankei_core.config import HOST
from tankei_core.database import DatabaseError


BASE = "/a09-connector/v1/"
WINDOW = 1800
LIMIT = 24


@dataclass
class Slot:
    ticket: str
    ref: str
    state: str = "pending"
    proof: str | None = None


def create_trial(config, run_id, key_digest, grants, execute_sample, *, clock=time.monotonic):
    """The disposable harness provides private, local-only grants, never the caller."""
    if (not isinstance(run_id, UUID) or run_id.version != 4 or set(grants) != set(SAMPLES)
            or not isinstance(key_digest, bytes) or len(key_digest) != 32):
        raise ValueError("invalid trial")
    source = f"cloud-lab:{run_id}"
    deadline = clock() + WINDOW
    remaining = LIMIT
    issued = {}
    lock = Lock()
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None, redirect_slashes=False)

    def finish(slot, sample):
        try:
            if clock() >= deadline:
                return
            outcome = execute_sample(grants[sample], slot.ticket, sample)
            if (outcome.state == "completed" and outcome.tool_calls == 1 and not outcome.phone_requests
                    and outcome.result.get("place") == SAMPLES[sample]):
                with lock:
                    slot.proof = secrets.token_hex(10)
                    slot.state = "completed"
        except Exception:
            # A failed or uncertain worker is never run a second time in this trial.
            pass
        finally:
            with lock:
                if slot.state == "pending":
                    slot.state = "unavailable"

    def exchange(action, side, ref, background):
        nonlocal remaining
        # Serialize the two disposable slots, including a concurrent duplicate POST.
        with lock:
            if clock() >= deadline:
                return 410, {"error": "closed"}
            if remaining == 0:
                return 429, {"error": "limit"}
            remaining -= 1
            if action == "check":
                return 200, {"state": "ready", "mode": "sample-only"}
            sample = "sample-" + side.lower()
            headers = ["Bearer " + grants[sample]]
            if action == "submit":
                if side in issued:
                    return 409, {"error": "duplicate"}
                status, data = sample_operation(config, source, headers, "/probe/v1/submit")
                if status != 201 or clock() >= deadline:
                    return receipt.UNAVAILABLE
                slot = issued[side] = Slot(data["ticket"], secrets.token_hex(12))
                background.add_task(finish, slot, sample)
                return 202, {"state": "accepted", "sample": side, "ref": slot.ref}

            slot = issued.get(side)
            if not slot or not secrets.compare_digest(ref, slot.ref):
                return 404, {"error": "not-found"}
            status, data = sample_operation(config, source, headers, "/probe/v1/result")
            if status != 200 or data.get("ticket") != slot.ticket or slot.state == "unavailable":
                return receipt.UNAVAILABLE
            if slot.state == "pending":
                return 200, {"state": "pending", "sample": side}
            if data.get("place") != SAMPLES[sample]:
                return receipt.UNAVAILABLE
            return 200, {"state": "completed", "sample": side, "place": data["place"],
                         "verification": slot.proof}

    @app.middleware("http")
    async def local_only(request, call_next):
        if (not request.client or request.client.host != HOST or request.url.scheme != "https"
                or request.url.hostname != HOST):
            response = JSONResponse({"error": "denied"}, 403)
        else:
            response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get(BASE + "check")
    @app.post(BASE + "submit")
    @app.get(BASE + "result")
    async def probe(request: Request, background: BackgroundTasks):
        auth = request.headers.getlist("authorization")
        match = len(auth) == 1 and re.fullmatch(r"Bearer ([A-Za-z0-9_-]{43})", auth[0])
        if not match or not secrets.compare_digest(hashlib.sha256(match[1].encode()).digest(), key_digest):
            return JSONResponse({"error": "denied"}, 403)
        action = request.scope["path"].removeprefix(BASE)
        sides = request.headers.getlist("x-tankei-sample")
        refs = request.headers.getlist("x-tankei-ref")
        if (request.scope["query_string"] or "cookie" in request.headers or "transfer-encoding" in request.headers
                or request.headers.getlist("content-length") not in ([], ["0"])
                or (bool(sides) if action == "check" else sides not in (["A"], ["B"]))
                or (action == "result" and (len(refs) != 1 or not re.fullmatch("[a-f0-9]{24}", refs[0])))
                or (action != "result" and refs)):
            return JSONResponse({"error": "invalid"}, 400)
        async for chunk in request.stream():
            if chunk:
                return JSONResponse({"error": "invalid"}, 400)
        try:
            status, payload = await run_in_threadpool(
                exchange, action, sides[0] if sides else None, refs[0] if refs else None, background)
        except (DatabaseError, ValueError, TypeError, AssertionError):
            status, payload = receipt.UNAVAILABLE
        return JSONResponse(payload, status)

    return app
