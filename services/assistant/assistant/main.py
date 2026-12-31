import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from mcp.types import Tool
from redis.asyncio import Redis

from assistant.agent import create_shopping_agent, load_prompt
from assistant.budget import TokenBudget
from assistant.config import Settings
from assistant.conversations import create_saver
from assistant.models import create_chat_model
from assistant.routes import router
from assistant.service import AssistantService
from assistant.toolbox import Toolbox, connect_to
from shop_common.auth import TokenVerifier
from shop_common.observability import configure_logging
from shop_common.postgres import create_pool
from shop_common.web import create_app, create_http_client

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = Settings()
    configure_logging("assistant", settings.log_level)
    database_url = str(settings.database_url)
    async with (
        create_http_client() as http,
        create_pool(database_url, 1) as pool,
        create_saver(database_url) as saver,
        Redis.from_url(settings.redis_url, socket_timeout=0.5, socket_connect_timeout=0.5) as redis,
    ):
        budget = TokenBudget(redis, settings.daily_tokens_per_user)
        prompt = load_prompt()
        agent = create_shopping_agent(
            create_chat_model(settings),
            await _announced_tools(settings.toolbox_url),
            prompt,
            budget,
            settings.max_steps,
            saver,
        )
        app.state.settings = settings
        app.state.http = http
        app.state.service = AssistantService(agent, budget, prompt)
        app.state.token_verifier = TokenVerifier(
            http, settings.jwks_url, settings.jwt_issuer, settings.jwt_audience
        )
        app.state.readiness_check = lambda: pool.fetchval("SELECT 1")
        yield


async def _announced_tools(url: str) -> list[Tool]:
    """Asks the MCP server what it offers. It may start later than we do."""
    toolbox = Toolbox(connect_to(url))
    while True:
        try:
            return await toolbox.tools()
        except Exception:
            logger.warning("The toolbox is not answering yet, trying again", exc_info=True)
            await asyncio.sleep(1)


app = create_app("Assistant", lifespan)
app.include_router(router)
