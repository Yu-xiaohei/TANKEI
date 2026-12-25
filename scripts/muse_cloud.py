"""A-09 C: disposable loopback-only HTTPS adapter, never mounted on the Core app."""

import json
from uuid import UUID, uuid4

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from tankei_core import receipt, recovery
from tankei_core.config import HOST
from tankei_core.database import DatabaseError, transaction


SAMPLES = {"sample-a": "样例地点 A", "sample-b": "样例地点 B"}


def sample_operation(config, source, headers, path, *, expected_sample=None):
    # A grant selects a synthetic test slot, never a Muse chat or a user.
    with transaction(config) as conn:
        identity = receipt.identify(conn, headers)
        if not identity or identity.source != source:
            return receipt.DENIED
        if path == "/probe/v1/roundtrip":
            if identity.thread_ref != "connection-only":
                return receipt.DENIED
            # A fresh transport marker, never stored or accepted as a lookup key.
            return 200, {"state": "echo", "probe_id": str(uuid4())}
        if identity.thread_ref not in SAMPLES or (expected_sample is not None and identity.thread_ref != expected_sample):
            return receipt.DENIED
        sample = identity.thread_ref
        if path == "/probe/v1/result":
            row = conn.execute("""
                SELECT task_id FROM tankei.tasks
                WHERE source=%s AND thread_ref=%s AND request_id=%s AND original_goal=%s
            """, (source, sample, sample, sample)).fetchone()
            if not row:
                return 200, {"state": "empty"}
            task_id = str(row[0])

    if path == "/probe/v1/submit":
        raw = json.dumps({"request_id": sample, "thread_ref": sample, "goal": sample}).encode()
        status, data = receipt.submit(config, headers, raw)
        if status not in (200, 201):
            return status, data
        return status, {"state": "accepted", "ticket": data["task_id"]}

    status, task = recovery.current(config, headers, task_id)
    if status != 200:
        return status, task
    if task["revision"] != 1 or task["goal"] != sample or task["thread_ref"] != sample:
        return receipt.CONFLICT
    response = {"state": task["state"], "ticket": task_id}
    if task["state"] == "completed":
        result = json.loads(task["result"])
        if (not isinstance(result, dict) or result.get("tool") != "local_map_sample"
                or result.get("place") != SAMPLES[sample]
                or type(result.get("tool_calls")) is not int or result["tool_calls"] != 1
                or type(result.get("phone_requests")) is not int or result["phone_requests"] != 0):
            return receipt.UNAVAILABLE
        response["place"] = SAMPLES[sample]
    return 200, response


def create_probe(config, run_id: UUID):
    """Only the local test harness supplies the listener and the disposable grant set."""
    if not isinstance(run_id, UUID) or run_id.version != 4:
        raise ValueError("invalid test run")
    source = f"cloud-lab:{run_id}"
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None, redirect_slashes=False)

    @app.middleware("http")
    async def local_only(request, call_next):
        if (not request.client or request.client.host != HOST or request.url.scheme != "https"
                or request.url.hostname != HOST):
            response = JSONResponse({"error": "denied"}, 403)
        else:
            response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.post("/probe/v1/roundtrip")
    @app.post("/probe/v1/submit")
    @app.get("/probe/v1/result")
    async def probe(request: Request):
        if request.scope["query_string"]:
            return JSONResponse({"error": "invalid"}, 400)
        async for chunk in request.stream():
            if chunk:
                return JSONResponse({"error": "invalid"}, 400)
        try:
            status, body = await run_in_threadpool(
                sample_operation, config, source, request.headers.getlist("authorization"), request.scope["path"])
        except (DatabaseError, ValueError, TypeError, RecursionError):
            status, body = receipt.UNAVAILABLE
        return JSONResponse(body, status)

    return app
