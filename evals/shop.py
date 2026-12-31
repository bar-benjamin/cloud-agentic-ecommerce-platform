"""What the evals share: a signed-in shopper who talks to the running platform."""

import json
import time
from collections.abc import Iterator
from typing import Any
from uuid import uuid4

import httpx

GATEWAY = "http://localhost:8080"

type Json = dict[str, Any]


class Shopper:
    def __init__(self) -> None:
        self._http = httpx.Client(base_url=f"{GATEWAY}/api/v1", timeout=300)
        self.new_account()

    def new_account(self) -> None:
        """A fresh cart, no orders and a full token budget."""
        account = {"email": f"{uuid4()}@example.com", "password": "a-long-password"}
        self._http.headers.pop("Authorization", None)
        self.call("POST", "/auth/register", json=account)
        token = self.call("POST", "/auth/login", json=account)["access_token"]
        self._http.headers["Authorization"] = f"Bearer {token}"

    def call(self, method: str, path: str, **options: Any) -> Any:
        response = self._http.request(method, path, **options)
        while response.status_code == 429:  # the login limit, when the model is fast
            time.sleep(5)
            response = self._http.request(method, path, **options)
        return response.raise_for_status().json()

    def stream(self, path: str, body: Json) -> Iterator[tuple[str, Json]]:
        """Reads server-sent events: (type, data)."""
        with self._http.stream("POST", path, json=body) as response:
            if response.is_error:
                response.read()
                response.raise_for_status()
            kind = ""
            for line in response.iter_lines():
                if line.startswith("event: "):
                    kind = line.removeprefix("event: ")
                elif line.startswith("data: "):
                    yield kind, json.loads(line.removeprefix("data: "))
