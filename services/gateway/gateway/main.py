"""The only service clients can reach. It limits requests and passes them to the right service."""

import asyncio
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse
from redis.asyncio import Redis
from starlette.background import BackgroundTask

from gateway.config import Settings
from gateway.limits import NORMAL, STRICT, RateLimiter
from shop_common.errors import DependencyUnavailable, NotFound
from shop_common.observability import CORRELATION_HEADER, configure_logging, correlation_id
from shop_common.web import create_app, create_http_client

ROUTES = {
    "/api/v1/auth": "identity",
    "/api/v1/products": "catalog",
    "/api/v1/cart": "ordering",
    "/api/v1/orders": "ordering",
    "/api/v1/payments": "payments",
    "/api/v1/notifications": "notifications",
    "/api/v1/assistant": "assistant",
    "/api/v1/search": "toolbox",
    # For AI agents that speak MCP, for example Claude Code.
    "/mcp": "toolbox",
}
_STRICT_PATHS = {"/api/v1/auth/login", "/api/v1/auth/register"}
# These describe one connection, not the message, so each side sets its own.
_CONNECTION_HEADERS = {"connection", "content-length", "date", "server", "transfer-encoding"}


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = Settings()
    configure_logging("gateway", settings.log_level)
    async with (
        create_http_client(timeout=120) as http,
        Redis.from_url(settings.redis_url, socket_timeout=0.5, socket_connect_timeout=0.5) as redis,
    ):
        app.state.http = http
        app.state.limiter = RateLimiter(redis)
        # Always ready: one broken service must not take the others offline.
        app.state.readiness_check = lambda: asyncio.sleep(0)
        yield


app = create_app("Gateway", lifespan)


@app.api_route(
    "/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False
)
async def forward(request: Request) -> StreamingResponse:
    # Every decision uses the exact URL we are about to call, so a strange path can't be limited
    # as one thing and handled as another.
    target: bytes = request.scope["raw_path"] + b"?" + request.scope["query_string"]
    url = httpx.URL("http://gateway", raw_path=target)
    service = ROUTES.get("/".join(url.path.split("/")[:4]))
    if service is None:
        raise NotFound("Nothing lives at this address")

    limiter: RateLimiter = request.app.state.limiter
    address = request.client.host if request.client else "unknown"
    await limiter.check(STRICT if url.path in _STRICT_PATHS else NORMAL, address)

    http: httpx.AsyncClient = request.app.state.http
    headers = _without_connection_headers(request.headers)
    headers[CORRELATION_HEADER] = correlation_id.get()
    try:
        outgoing = http.build_request(
            request.method,
            url.copy_with(host=service, port=8000),
            headers=headers,
            content=await request.body(),
        )
        answer = await http.send(outgoing, stream=True)
    except httpx.HTTPError as error:
        raise DependencyUnavailable(f"The {service} service is not answering") from error
    # Passed on piece by piece, so the shopper sees the assistant's words as they are written.
    return StreamingResponse(
        answer.aiter_raw(),
        answer.status_code,
        _without_connection_headers(answer.headers),
        background=BackgroundTask(answer.aclose),
    )


def _without_connection_headers(headers: Mapping[str, str]) -> dict[str, str]:
    return {name: value for name, value in headers.items() if name not in _CONNECTION_HEADERS}
