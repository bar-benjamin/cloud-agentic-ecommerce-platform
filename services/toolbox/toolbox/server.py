"""The shop's tools for AI agents, offered over MCP, the Model Context Protocol.

Our own assistant uses them, and so can any other MCP client. No tool here changes anything. The
two "prepare" tools only describe a change, so an agent can't order, whatever it is told.
"""

import asyncio
import functools
from collections.abc import Awaitable, Callable
from typing import Annotated, Any
from uuid import UUID

from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from shop_common.errors import ShopError
from shop_common.shop_client import ShopClient
from toolbox.repository import Filters, Found
from toolbox.search import SearchService

type Json = dict[str, Any]
type SignIn = Callable[[Context], Awaitable[ShopClient]]


class Draft(BaseModel):
    """A change that nobody has made yet, in words for the shopper."""

    summary: str
    total_cents: int


class ShopTools:
    """The docstrings and descriptions are what a model reads before it picks a tool."""

    def __init__(self, search: SearchService, sign_in: SignIn) -> None:
        self._search = search
        # Turns the caller's token into a client that can do what this one shopper can do.
        self._sign_in = sign_in

    async def search(
        self,
        query: Annotated[str, Field(description="What to look for, in a few words")],
        context: Context,
        max_price_dollars: Annotated[
            float | None, Field(description="The shopper's budget")
        ] = None,
    ) -> list[Json]:
        """Find products with their current price and stock, customer reviews and store policies."""
        shop = await self._sign_in(context)
        limit = None if max_price_dollars is None else round(max_price_dollars * 100)
        found = await self._search.search(query, Filters(max_price_cents=limit))
        return await asyncio.gather(*(_with_live_facts(item, shop) for item in found))

    async def get_cart(self, context: Context) -> list[Json]:
        """Get what is in the shopper's cart now."""
        cart = await (await self._sign_in(context)).cart()
        items = [
            {
                "product_id": item["product_id"],
                "title": item["name"],
                "quantity": item["quantity"],
                "subtotal": _dollars(item["subtotal_cents"]),
            }
            for item in cart["items"]
        ]
        return [*items, {"cart_total": _dollars(cart["total_cents"])}]

    async def get_orders(self, context: Context) -> list[Json]:
        """Get the shopper's five newest orders and their status. Answers "where is my order"."""
        return [
            {
                "status": order["status"],
                "reason": order["status_reason"],
                "ordered_at": order["created_at"],
                "total": _dollars(order["total_cents"]),
                "items": [f"{line['quantity']} x {line['name']}" for line in order["lines"]],
            }
            for order in await (await self._sign_in(context)).orders()
        ]

    async def prepare_cart_change(
        self,
        product_id: UUID,
        quantity: Annotated[int, Field(ge=0, le=100, description="0 removes the product")],
        context: Context,
    ) -> Draft:
        """Describe a change to the cart. Nothing changes before the shopper approves it."""
        product = await (await self._sign_in(context)).product(product_id)
        price = product["price_cents"]
        summary = f"Set {product['name']} to {quantity} in your cart, {_dollars(price)} each"
        return Draft(summary=summary, total_cents=price * quantity)

    async def prepare_order(self, context: Context) -> Draft:
        """Describe the order for this cart. Nothing is ordered before the shopper approves it."""
        cart = await (await self._sign_in(context)).cart()
        if not cart["items"]:
            raise ToolError("The cart is empty")
        items = ", ".join(f"{item['quantity']} x {item['name']}" for item in cart["items"])
        total = cart["total_cents"]
        return Draft(summary=f"Order {items} for {_dollars(total)}", total_cents=total)


def create_mcp_server(search: SearchService, sign_in: SignIn) -> MCPServer[Any]:
    server: MCPServer[Any] = MCPServer("shop")
    tools = ShopTools(search, sign_in)
    offered: list[Callable[..., Awaitable[Any]]] = [
        tools.search,
        tools.get_cart,
        tools.get_orders,
        tools.prepare_cart_change,
        tools.prepare_order,
    ]
    for tool in offered:
        server.add_tool(_explained(tool), annotations=ToolAnnotations(read_only_hint=True))
    return server


def _explained[**P, T](tool: Callable[P, Awaitable[T]]) -> Callable[P, Awaitable[T]]:
    """The model may read why the shop refused. Any other error is ours, and MCP hides it."""

    @functools.wraps(tool)
    async def run(*args: P.args, **kwargs: P.kwargs) -> T:
        try:
            return await tool(*args, **kwargs)
        except ShopError as error:
            raise ToolError(error.detail) from error

    return run


async def _with_live_facts(item: Found, shop: ShopClient) -> Json:
    """Price and stock come from the catalog now, never from the search index."""
    facts: Json = {"title": item.title, "text": item.text}
    if item.product_id is not None:
        product, stock = await asyncio.gather(
            shop.product(item.product_id), shop.stock(item.product_id)
        )
        facts |= {
            "product_id": str(item.product_id),
            "price": _dollars(product["price_cents"]),
            "in_stock": stock,
        }
    return facts


def _dollars(cents: int) -> str:
    return f"${cents // 100}.{cents % 100:02d}"
