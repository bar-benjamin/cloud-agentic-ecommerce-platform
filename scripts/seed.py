"""Fills an empty shop with the demo products and reviews in data/catalog.json.

uv run scripts/seed.py
"""

import json
from pathlib import Path

import httpx
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")

    first_admin_email: str
    first_admin_password: str
    gateway_url: str = "http://localhost:8080"


def seed() -> int:
    settings = Settings()
    with httpx.Client(base_url=f"{settings.gateway_url}/api/v1", timeout=30) as http:
        login = {"email": settings.first_admin_email, "password": settings.first_admin_password}
        token = http.post("/auth/login", json=login).raise_for_status().json()["access_token"]
        http.headers["Authorization"] = f"Bearer {token}"

        added = 0
        for product in json.loads((ROOT / "data" / "catalog.json").read_text()):
            existing = http.get("/products", params={"category": product["category"], "limit": 100})
            if product["name"] in [item["name"] for item in existing.json()["items"]]:
                continue
            reviews = product.pop("reviews")
            created = http.post("/products", json=product).raise_for_status().json()
            for review in reviews:
                http.post(f"/products/{created['id']}/reviews", json=review).raise_for_status()
            added += 1
        return added


if __name__ == "__main__":
    print(f"Added {seed()} products")
