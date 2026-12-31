"""The client side of MCP: how the assistant reaches the shop's tools in the toolbox service."""

from collections.abc import Callable
from typing import Any

import httpx2
from mcp import MCPError
from mcp.client.client import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.types import TextContent, Tool

from shop_common.errors import DependencyUnavailable, ShopError

type Connect = Callable[[], Client]

_TIMEOUT_SECONDS = 30


class ToolRefused(ShopError):
    """The tool answered with a reason why not. The model may read it."""

    status = 409
    title = "The tool refused"


class Toolbox:
    def __init__(self, connect: Connect) -> None:
        self._connect = connect

    async def tools(self) -> list[Tool]:
        async with self._connect() as client:
            return (await client.list_tools()).tools

    async def call(self, name: str, arguments: dict[str, Any]) -> Any:
        try:
            async with self._connect() as client:
                result = await client.call_tool(name, arguments)
        except* (MCPError, httpx2.HTTPError) as errors:
            raise DependencyUnavailable("The shop's tools are not answering") from errors
        if result.is_error:
            raise ToolRefused(
                " ".join(part.text for part in result.content if isinstance(part, TextContent))
            )
        # MCP wraps a list in an object, because an answer has to be an object.
        content = result.structured_content or {}
        return content.get("result", content)


def connect_to(url: str, token: str | None = None) -> Connect:
    """Every call carries the shopper's own token, so a tool sees only what this shopper may see."""
    headers = {"Authorization": f"Bearer {token}"} if token else {}

    def connect() -> Client:
        http = httpx2.AsyncClient(headers=headers, timeout=_TIMEOUT_SECONDS)
        return Client(streamable_http_client(url, http_client=http))

    return connect
