from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from payments.config import Settings
from payments.provider import FakePaymentProvider
from payments.routes import router
from payments.service import PaymentService
from shop_common.auth import TokenVerifier
from shop_common.messaging.broker import Broker
from shop_common.messaging.contracts import Message, PaymentRefunded, PaymentSucceeded
from shop_common.messaging.outbox import outbox_relay
from shop_common.observability import configure_logging
from shop_common.postgres import create_pool
from shop_common.web import create_app, create_http_client

PUBLISHES: list[type[Message]] = [PaymentSucceeded, PaymentRefunded]


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = Settings()
    configure_logging("payments", settings.log_level)
    async with (
        create_http_client() as http,
        create_pool(str(settings.database_url), settings.database_pool_size) as pool,
        Broker(settings.kafka_servers, PUBLISHES) as broker,
    ):
        service = PaymentService(pool, FakePaymentProvider())
        app.state.service = service
        app.state.token_verifier = TokenVerifier(
            http, settings.jwks_url, settings.jwt_issuer, settings.jwt_audience
        )
        app.state.readiness_check = lambda: pool.fetchval("SELECT 1")
        async with (
            outbox_relay(pool, broker.publish),
            broker.consumer("payments", service.handlers()),
        ):
            yield


app = create_app("Payments", lifespan)
app.include_router(router)
