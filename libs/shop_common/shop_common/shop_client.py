"""The shop's own APIs, called with the shopper's own token.

The assistant has no rights of its own, so it can never do more than the shopper could.
"""

from typing import Any
from uuid import UUID

import httpx

from shop_common.errors import DependencyUnavailable, ShopError
from shop_common.observability import CORRELATION_HEADER, correlation_id

type Json = dict[str, Any]


class ShopClient:
    def __init__(self, http: httpx.AsyncClient, catalog: str, ordering: str, token: str) -> None:
        self._http = http
        self._catalog = f"{catalog}/api/v1"
        self._ordering = f"{ordering}/api/v1"
        self._token = token

    async def product(self, product_id: UUID) -> Json:
        return await self._call("GET", f"{self._catalog}/products/{product_id}")

    async def stock(self, product_id: UUID) -> int:
        level = await self._call("GET", f"{self._catalog}/products/{product_id}/stock")
        stock: int = level["stock"]
        return stock

    async def cart(self) -> Json:
        return await self._call("GET", f"{self._ordering}/cart")

    async def set_cart_item(self, product_id: UUID, quantity: int) -> Json:
        url = f"{self._ordering}/cart/items/{product_id}"
        if quantity == 0:
            await self._call("DELETE", url)
            return await self.cart()
        return await self._call("PUT", url, json={"quantity": quantity})

    async def orders(self) -> list[Json]:
        page = await self._call("GET", f"{self._ordering}/orders?limit=5")
        items: list[Json] = page["items"]
        return items

    async def check_out(self, idempotency_key: UUID, expected_total_cents: int) -> Json:
        headers = {
            "Idempotency-Key": str(idempotency_key),
            "Expected-Total-Cents": str(expected_total_cents),
        }
        return await self._call("POST", f"{self._ordering}/orders", headers=headers)

    async def _call(
        self, method: str, url: str, *, headers: dict[str, str] | None = None, json: Any = None
    ) -> Json:
        own = {"Authorization": f"Bearer {self._token}", CORRELATION_HEADER: correlation_id.get()}
        try:
            response = await self._http.request(
                method, url, headers=own | (headers or {}), json=json
            )
        except httpx.HTTPError as error:
            raise DependencyUnavailable("The shop is not answering, try again soon") from error
        body: Json = response.json() if response.content else {}
        if response.is_error:
            raise ShopCallFailed(response.status_code, str(body.get("detail")))
        return body


class ShopCallFailed(ShopError):
    """A refusal from another service, passed on with its own status."""

    title = "The shop refused"

    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status
