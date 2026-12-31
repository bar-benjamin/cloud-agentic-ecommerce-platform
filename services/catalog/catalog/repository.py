import json
from uuid import UUID

import asyncpg

from catalog.schemas import (
    CreateProductRequest,
    CreateReviewRequest,
    Product,
    ProductQuery,
    Review,
    UpdateProductRequest,
)
from shop_common.postgres import Connection

# Everything except stock, which changes on every sale and has its own endpoint.
_COLUMNS = "id, name, description, category, price_cents, currency, attributes, updated_at"


class ProductRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    async def add(self, request: CreateProductRequest) -> Product:
        row = await self._connection.fetchrow(
            f"""
            INSERT INTO products (name, description, category, price_cents, attributes, stock)
            VALUES ($1, $2, $3, $4, $5, $6)
            RETURNING {_COLUMNS}
            """,  # noqa: S608
            request.name,
            request.description,
            request.category,
            request.price_cents,
            json.dumps(request.attributes),
            request.stock,
        )
        assert row is not None
        return _to_product(row)

    async def find(self, product_id: UUID) -> Product | None:
        row = await self._connection.fetchrow(
            f"SELECT {_COLUMNS} FROM products WHERE id = $1",  # noqa: S608
            product_id,
        )
        return _to_product(row) if row else None

    async def find_stock(self, product_id: UUID) -> int | None:
        stock: int | None = await self._connection.fetchval(
            "SELECT stock FROM products WHERE id = $1", product_id
        )
        return stock

    async def search(self, query: ProductQuery, limit: int) -> list[Product]:
        """Newest first. The id is the cursor, so page 1000 costs the same as page 1."""
        rows = await self._connection.fetch(
            f"""
            SELECT {_COLUMNS} FROM products
            WHERE ($1::text IS NULL OR category = $1)
              AND ($2::bigint IS NULL OR price_cents >= $2)
              AND ($3::bigint IS NULL OR price_cents <= $3)
              AND ($4::uuid IS NULL OR id < $4)
            ORDER BY id DESC
            LIMIT $5
            """,  # noqa: S608
            query.category,
            query.min_price_cents,
            query.max_price_cents,
            query.cursor,
            limit,
        )
        return [_to_product(row) for row in rows]

    async def update(self, product_id: UUID, changes: UpdateProductRequest) -> Product | None:
        """A field that is None keeps its value."""
        row = await self._connection.fetchrow(
            f"""
            UPDATE products
            SET name = coalesce($2, name),
                description = coalesce($3, description),
                category = coalesce($4, category),
                price_cents = coalesce($5, price_cents),
                attributes = coalesce($6, attributes),
                updated_at = now()
            WHERE id = $1
            RETURNING {_COLUMNS}
            """,  # noqa: S608
            product_id,
            changes.name,
            changes.description,
            changes.category,
            changes.price_cents,
            None if changes.attributes is None else json.dumps(changes.attributes),
        )
        return _to_product(row) if row else None

    async def delete(self, product_id: UUID) -> bool:
        deleted = await self._connection.fetchval(
            "DELETE FROM products WHERE id = $1 RETURNING true", product_id
        )
        return deleted is True

    async def adjust_stock(
        self, product_id: UUID, delta: int, *, expected_price_cents: int | None = None
    ) -> int | None:
        """Changes stock in one atomic step and returns the new level.

        The conditions are part of the update itself. Reading first and writing after would let
        two buyers take the last item. Returns None when nothing matched.
        """
        stock: int | None = await self._connection.fetchval(
            """
            UPDATE products SET stock = stock + $2
            WHERE id = $1
              AND stock + $2 >= 0
              AND ($3::bigint IS NULL OR price_cents = $3)
            RETURNING stock
            """,
            product_id,
            delta,
            expected_price_cents,
        )
        return stock


class ReviewRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    async def add(self, product_id: UUID, user_id: UUID, request: CreateReviewRequest) -> Review:
        row = await self._connection.fetchrow(
            """
            INSERT INTO reviews (product_id, user_id, rating, text) VALUES ($1, $2, $3, $4)
            RETURNING *
            """,
            product_id,
            user_id,
            request.rating,
            request.text,
        )
        assert row is not None
        return Review.model_validate(dict(row))

    async def list_for_product(self, product_id: UUID, limit: int) -> list[Review]:
        rows = await self._connection.fetch(
            "SELECT * FROM reviews WHERE product_id = $1 ORDER BY id DESC LIMIT $2",
            product_id,
            limit,
        )
        return [Review.model_validate(dict(row)) for row in rows]


def _to_product(row: asyncpg.Record) -> Product:
    return Product.model_validate({**dict(row), "attributes": json.loads(row["attributes"])})
