from contextlib import asynccontextmanager

import uvicorn
from fastapi import FastAPI, Response
from starlette.concurrency import run_in_threadpool

from . import VERSION
from .config import HOST, Config
from .database import DatabaseError, check_ready


def serve(config: Config, port: int) -> int:
    @asynccontextmanager
    async def lifespan(app):
        await run_in_threadpool(check_ready, config)
        yield

    app = FastAPI(title="TANKEI Core", version=VERSION, openapi_url=None, lifespan=lifespan)

    @app.get("/health/ready")
    def readiness(response: Response):
        response.headers["Cache-Control"] = "no-store"
        try:
            check_ready(config)
        except DatabaseError:
            response.status_code = 503
            return {"ready": False}
        return {"ready": True}

    server = uvicorn.Server(uvicorn.Config(
        app, host=HOST, port=port, lifespan="on", workers=1, proxy_headers=False,
        access_log=False, log_level="critical", ws="none",
    ))
    server.run()
    if not server.started:
        raise DatabaseError
    return 0
