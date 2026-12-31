from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from redis.asyncio import Redis

from catalog.cache import ProductCache
from catalog.config import Settings
from catalog.routes import router
from catalog.service import CatalogService
from catalog.stock_handlers import StockHandlers
from shop_common.auth import TokenVerifier
from shop_common.messaging.broker import Broker
from shop_common.messaging.contracts import (
    Message,
    ProductChanged,
    ProductDeleted,
    ReviewAdded,
    StockDeducted,
    StockRejected,
)
from shop_common.messaging.outbox import outbox_relay
from shop_common.observability import configure_logging
from shop_common.postgres import create_pool
from shop_common.web import create_app, create_http_client

PUBLISHES: list[type[Message]] = [
    StockDeducted,
    StockRejected,
    ProductChanged,
    ProductDeleted,
    ReviewAdded,
]


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = Settings()
    configure_logging("catalog", settings.log_level)
    async with (
        create_http_client() as http,
        create_pool(str(settings.database_url), settings.database_pool_size) as pool,
        Redis.from_url(settings.redis_url, socket_timeout=0.5, socket_connect_timeout=0.5) as redis,
        Broker(settings.kafka_servers, PUBLISHES) as broker,
    ):
        app.state.service = CatalogService(
            pool, ProductCache(redis, settings.product_cache_seconds)
        )
        app.state.token_verifier = TokenVerifier(
            http, settings.jwks_url, settings.jwt_issuer, settings.jwt_audience
        )
        app.state.readiness_check = lambda: pool.fetchval("SELECT 1")
        async with (
            outbox_relay(pool, broker.publish),
            broker.consumer("catalog", StockHandlers(pool).handlers()),
        ):
            yield


app = create_app("Catalog", lifespan)
app.include_router(router)
