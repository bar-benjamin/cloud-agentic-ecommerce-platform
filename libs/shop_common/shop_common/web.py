"""The parts every FastAPI app in this repo has in common."""

import logging
from collections.abc import Awaitable, Callable
from contextlib import AbstractAsyncContextManager

import httpx
from fastapi import FastAPI
from fastapi.responses import JSONResponse

from shop_common.draining import DrainingMiddleware
from shop_common.errors import register_error_handlers
from shop_common.observability import RequestContextMiddleware

logger = logging.getLogger(__name__)

type ReadinessCheck = Callable[[], Awaitable[object]]


def create_app(
    title: str, lifespan: Callable[[FastAPI], AbstractAsyncContextManager[None]]
) -> FastAPI:
    app = FastAPI(title=title, version="1.0.0", lifespan=lifespan)
    app.add_middleware(RequestContextMiddleware)
    app.add_middleware(DrainingMiddleware)
    register_error_handlers(app)

    @app.get("/health/live", include_in_schema=False)
    async def live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready", include_in_schema=False)
    async def ready() -> JSONResponse:
        check: ReadinessCheck = app.state.readiness_check
        try:
            await check()
        except Exception:
            logger.exception("Readiness check failed")
            return JSONResponse({"status": "unavailable"}, status_code=503)
        return JSONResponse({"status": "ok"})

    return app


def create_http_client(timeout: float = 3.0) -> httpx.AsyncClient:
    return httpx.AsyncClient(
        timeout=httpx.Timeout(timeout, connect=1.0),
        # Uvicorn closes a connection after 5 idle seconds, so we have to stop using it earlier.
        limits=httpx.Limits(max_connections=100, keepalive_expiry=2),
    )
