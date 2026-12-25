"""Opt-in Muse experiment. One connection, two fixed samples, no chat identity."""

import hashlib
import re
import secrets
import time
from threading import Lock
from uuid import UUID

from fastapi import BackgroundTasks, FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from muse_cloud import SAMPLES, sample_operation
from tankei_core import receipt
from tankei_core.config import HOST
from tankei_core.database import DatabaseError, transaction


BASE = "/a09-connector/v1/"
WINDOW = 1800
LIMIT = 24


class TrialWindow:
    """Lifecycle owned by the isolated harness, not by a replaceable HTTPS listener."""

    def __init__(self, run_id, key_digest, grants, *, clock=time.monotonic):
        if (not isinstance(run_id, UUID) or run_id.version != 4 or set(grants) != set(SAMPLES)
                or not isinstance(key_digest, bytes) or len(key_digest) != 32):
            raise ValueError("invalid trial")
        self.source = f"cloud-lab:{run_id}"
        self.key_digest = key_digest
        self.grants = dict(grants)
        self.clock = clock
        self.deadline = clock() + WINDOW
        self.remaining = LIMIT
        self.lock = Lock()
        self.submitted = set()
        self.failed = set()


def _marker(ticket, purpose):
    # Opaque correlations for synthetic data only. Neither value grants access.
    return hashlib.sha256(purpose + UUID(ticket).bytes).hexdigest()


def create_trial(config, window, execute_sample):
    """Use the same limited test window when the harness replaces the adapter."""
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None, redirect_slashes=False)

    def finish(ticket, sample):
        try:
            if window.clock() >= window.deadline:
                return
            outcome = execute_sample(window.grants[sample], ticket, sample)
            if (outcome.state == "completed" and outcome.tool_calls == 1 and not outcome.phone_requests
                    and outcome.result.get("place") == SAMPLES[sample]):
                return
        except Exception:
            # A failed or uncertain worker is never run a second time in this trial.
            pass
        with window.lock:
            window.failed.add(sample)

    def exchange(action, side, ref, background):
        with window.lock:
            if window.clock() >= window.deadline:
                return 410, {"error": "closed"}
            if window.remaining == 0:
                return 429, {"error": "limit"}
            window.remaining -= 1
            if action == "check":
                # The shared outer key can outlive either internal sample grant.
                with transaction(config) as conn:
                    for sample in SAMPLES:
                        identity = receipt.identify(conn, ["Bearer " + window.grants[sample]])
                        if identity != receipt.Identity(window.source, sample):
                            return receipt.UNAVAILABLE
                if window.clock() >= window.deadline:
                    return 410, {"error": "closed"}
                return 200, {"state": "ready", "mode": "sample-only"}
            sample = "sample-" + side.lower()
            headers = ["Bearer " + window.grants[sample]]
            if action == "submit":
                # An accepted sample stays spent even if the worker's grant is later revoked.
                if sample in window.submitted:
                    return 409, {"error": "duplicate"}
                status, data = sample_operation(config, window.source, headers, "/probe/v1/submit",
                                                expected_sample=sample)
                if status == 200:
                    return 409, {"error": "duplicate"}
                if status != 201 or window.clock() >= window.deadline:
                    return receipt.UNAVAILABLE
                window.submitted.add(sample)
                background.add_task(finish, data["ticket"], sample)
                return 202, {"state": "accepted", "sample": side, "ref": _marker(data["ticket"], b"ref")[:24]}

            status, data = sample_operation(config, window.source, headers, "/probe/v1/result",
                                            expected_sample=sample)
            if status != 200 or window.clock() >= window.deadline:
                return receipt.UNAVAILABLE
            ticket = data.get("ticket")
            if not ticket or not secrets.compare_digest(ref, _marker(ticket, b"ref")[:24]):
                return 404, {"error": "not-found"}
            if sample in window.failed:
                return receipt.UNAVAILABLE
            if data["state"] in ("accepted", "running"):
                return 200, {"state": "pending", "sample": side}
            if data["state"] != "completed" or data.get("place") != SAMPLES[sample]:
                return receipt.UNAVAILABLE
            return 200, {"state": "completed", "sample": side, "place": data["place"],
                         "verification": _marker(ticket, b"completed")[:20]}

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
        if not match or not secrets.compare_digest(hashlib.sha256(match[1].encode()).digest(), window.key_digest):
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
