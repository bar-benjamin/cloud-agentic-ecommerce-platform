"""Many shoppers buy at the same time, and every request has to work.

    uv run scripts/load_test.py --shoppers 20 --seconds 60

Run it during a release to see that nobody notices the release.
"""

import argparse
import asyncio
import sys
import time
from collections import Counter
from datetime import timedelta
from pathlib import Path
from uuid import uuid4

import httpx

from identity.security import TokenSigner
from shop_common.auth import Role, User

ROOT = Path(__file__).parent.parent
SIGNER = TokenSigner(
    (ROOT / ".secrets" / "jwt_private_key.pem").read_bytes(), "identity", "shop", timedelta(hours=1)
)


class LoadTest:
    def __init__(self, http: httpx.AsyncClient, seconds: float) -> None:
        self._http = http
        self._end = time.monotonic() + seconds
        self.statuses: Counter[str] = Counter()
        self.request_times: list[float] = []
        self.paid_after: list[float] = []

    async def add_product(self) -> str:
        product = {"name": "Load test", "category": "load-test", "price_cents": 500}
        headers = _sign_in(Role.ADMIN)
        response = await self._http.post(
            "/products", json=product | {"stock": 1_000_000}, headers=headers
        )
        product_id: str = response.raise_for_status().json()["id"]
        return product_id

    async def shop(self, product_id: str) -> None:
        """One shopper who buys, waits for the payment and buys again."""
        headers = _sign_in(Role.SHOPPER)
        while time.monotonic() < self._end:
            started = time.monotonic()
            path = f"/cart/items/{product_id}"
            await self._send("PUT", path, headers=headers, json={"quantity": 1})
            key = {"Idempotency-Key": str(uuid4())}
            order = await self._send("POST", "/orders", headers=headers | key)
            while order and order["status"] != "PAID":
                await asyncio.sleep(0.25)
                order = await self._send("GET", f"/orders/{order['id']}", headers=headers) or order
            if order:
                self.paid_after.append(time.monotonic() - started)

    async def _send(self, method: str, path: str, **options: object) -> dict[str, str] | None:
        while True:
            started = time.monotonic()
            try:
                response = await self._http.request(method, path, **options)  # type: ignore[arg-type]
            except httpx.HTTPError as error:
                self.statuses[type(error).__name__] += 1
                return None
            self.statuses[str(response.status_code)] += 1
            if response.status_code != httpx.codes.TOO_MANY_REQUESTS:
                break
            # All these shoppers share one address, so the gateway's limit can stop them.
            await asyncio.sleep(0.5)
        self.request_times.append(time.monotonic() - started)
        body: dict[str, str] | None = response.json() if response.is_success else None
        return body


def _sign_in(role: Role) -> dict[str, str]:
    user_id = uuid4()
    token = SIGNER.sign(User(user_id, f"{user_id}@example.com", role))
    return {"Authorization": f"Bearer {token}"}


def _percentile(values: list[float], share: float) -> float:
    return sorted(values)[int(len(values) * share)]


async def main(url: str, shoppers: int, seconds: float) -> None:
    limits = httpx.Limits(max_connections=shoppers, keepalive_expiry=2)
    async with httpx.AsyncClient(base_url=f"{url}/api/v1", timeout=30, limits=limits) as http:
        test = LoadTest(http, seconds)
        product_id = await test.add_product()
        await asyncio.gather(*(test.shop(product_id) for _ in range(shoppers)))

    orders, times = test.paid_after, test.request_times
    print(f"{len(times)} requests, {len(times) / seconds:.0f} per second: {dict(test.statuses)}")
    print(f"Request   p50 {_percentile(times, 0.5) * 1000:.0f} ms, ", end="")
    print(f"p95 {_percentile(times, 0.95) * 1000:.0f} ms")
    print(f"{len(orders)} orders, {len(orders) / seconds:.1f} per second")
    print(f"Paid after p50 {_percentile(orders, 0.5):.1f} s, p95 {_percentile(orders, 0.95):.1f} s")

    failed = {s: n for s, n in test.statuses.items() if not s.startswith("2") and s != "429"}
    if failed:
        sys.exit(f"Failed requests: {failed}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://localhost:8080")
    parser.add_argument("--shoppers", type=int, default=20)
    parser.add_argument("--seconds", type=float, default=60)
    arguments = parser.parse_args()
    asyncio.run(main(arguments.url, arguments.shoppers, arguments.seconds))
