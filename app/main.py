from __future__ import annotations

import logging
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.api.routes import contacts, health, leads, pipeline
from app.core.config import BASE_DIR, get_settings
from app.core.logging import setup_logging
from app.db.init_db import init_db
from app.scheduler.scheduler import start_scheduler, stop_scheduler

log = logging.getLogger("app.main")


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging()
    s = get_settings()
    log.info("Starting cold-email-agent (env=%s, send_mode=%s)", s.app_env, s.send_mode.value)
    try:
        init_db()
    except Exception:
        log.exception("Database init failed. Is PostgreSQL running? (docker compose up -d)")
        raise
    start_scheduler()
    yield
    stop_scheduler()
    log.info("Shutdown complete")


app = FastAPI(title="Cold Email Agent", version="0.1.0", lifespan=lifespan)


@app.middleware("http")
async def request_logger(request: Request, call_next):
    request_id = uuid.uuid4().hex[:8]
    start = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        log.exception("Unhandled error %s %s [%s]", request.method, request.url.path, request_id)
        raise
    ms = (time.perf_counter() - start) * 1000
    log.info("%s %s -> %s (%.0f ms) [%s]", request.method, request.url.path, response.status_code, ms, request_id)
    response.headers["X-Request-ID"] = request_id
    return response


app.include_router(health.router)
app.include_router(contacts.router)
app.include_router(pipeline.router)
app.include_router(leads.router)
# The API has no login: only answer requests addressed to this machine.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])


@app.get("/", include_in_schema=False)
def ui() -> FileResponse:
    return FileResponse(BASE_DIR / "app" / "ui" / "index.html")

