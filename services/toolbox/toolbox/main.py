from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from mcp.server.mcpserver import Context
from mcp.server.transport_security import TransportSecuritySettings

from shop_common.auth import TokenVerifier
from shop_common.errors import Unauthorized
from shop_common.messaging.broker import Broker
from shop_common.observability import configure_logging
from shop_common.postgres import create_pool
from shop_common.shop_client import ShopClient
from shop_common.web import create_app, create_http_client
from toolbox.config import Settings
from toolbox.embedder import create_embedder
from toolbox.indexer import Indexer
from toolbox.routes import router
from toolbox.search import SearchService
from toolbox.server import create_mcp_server

# The gateway is in front of us, so the host name in a request is not ours to check.
_ANY_HOST = TransportSecuritySettings(enable_dns_rebinding_protection=False)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = Settings()
    configure_logging("toolbox", settings.log_level)
    async with (
        create_http_client() as http,
        create_pool(str(settings.database_url), settings.database_pool_size) as pool,
        Broker(settings.kafka_servers) as broker,
    ):
        verifier = TokenVerifier(
            http, settings.jwks_url, settings.jwt_issuer, settings.jwt_audience
        )

        async def sign_in(context: Context) -> ShopClient:
            headers = context.headers or {}
            token = headers.get("authorization", "").removeprefix("Bearer ")
            if not token:
                raise Unauthorized("An access token is required")
            await verifier.verify(token)
            return ShopClient(http, settings.catalog_url, settings.ordering_url, token)

        embedder = create_embedder(settings)
        search = SearchService(pool, embedder)
        indexer = Indexer(pool, embedder)
        server = create_mcp_server(search, sign_in)
        # Stateless: every call stands alone, so any copy of this service can answer it.
        app.mount(
            "/",
            server.streamable_http_app(
                stateless_http=True, json_response=True, transport_security=_ANY_HOST
            ),
        )
        app.state.search = search
        app.state.token_verifier = verifier
        app.state.readiness_check = lambda: pool.fetchval("SELECT 1")
        async with (
            server.session_manager.run(),
            broker.consumer("toolbox", indexer.handlers()),
            indexer.catching_up(),
        ):
            yield


app = create_app("Toolbox", lifespan)
app.include_router(router)
