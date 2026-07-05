"""FastAPI app: management + monitoring surface for the crawler."""
from __future__ import annotations

import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from ..config import settings
from ..db import close_pool, get_pool
from ..logging import log
from .routes import accounts, targets, health, runs, export


@asynccontextmanager
async def lifespan(app: FastAPI):
    log.info("api.startup")
    try:
        await get_pool()
    except Exception as exc:
        log.warning("api.db_init_failed", error=str(exc))
        yield
        await close_pool()
        return
    yield
    await close_pool()
    log.info("api.shutdown")


def create_app() -> FastAPI:
    app = FastAPI(
        title="FB Feed Crawler API",
        version="0.1.0",
        lifespan=lifespan,
        docs_url="/docs",
    )

    @app.middleware("http")
    async def auth_middleware(request: Request, call_next):
        if request.url.path in ("/docs", "/redoc", "/openapi.json", "/healthz"):
            return await call_next(request)
        expected = settings.bearer_token
        token = request.headers.get("auth-token") or os.getenv("BEARER_TOKEN")
        if not expected:
            return JSONResponse(status_code=401, content={"detail": "BEARER_TOKEN not set"})
        if token != expected:
            return JSONResponse(status_code=401, content={"detail": "unauthorized"})
        return await call_next(request)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(accounts.router, prefix="/accounts", tags=["accounts"])
    app.include_router(targets.router, prefix="/targets", tags=["targets"])
    app.include_router(health.router, prefix="/health", tags=["health"])
    app.include_router(runs.router, prefix="/runs", tags=["runs"])
    app.include_router(export.router, prefix="/export", tags=["export"])

    @app.get("/healthz", tags=["meta"])
    async def healthz():
        return {"status": "ok"}

    return app


app = create_app()
