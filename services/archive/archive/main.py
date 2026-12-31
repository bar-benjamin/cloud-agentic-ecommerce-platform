from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from archive.config import Settings
from archive.service import ArchiveService
from archive.storage import create_storage
from shop_common.messaging.broker import Broker
from shop_common.observability import configure_logging
from shop_common.web import create_app


async def _always_ready() -> None:
    """Nobody calls this service, it only reads from Kafka."""


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = Settings()
    configure_logging("archive", settings.log_level)
    app.state.readiness_check = _always_ready
    service = ArchiveService(create_storage(settings.archive_url))
    async with (
        Broker(settings.kafka_servers) as broker,
        broker.consumer("archive", service.handlers()),
    ):
        yield


app = create_app("Archive", lifespan)
