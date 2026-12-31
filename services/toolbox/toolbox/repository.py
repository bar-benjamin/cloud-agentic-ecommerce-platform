from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID

import asyncpg

from shop_common.messaging.contracts import ProductChanged
from shop_common.postgres import Connection
from toolbox.chunks import Chunk

_CANDIDATES = 20
# From the paper on reciprocal rank fusion. It keeps one very high rank from deciding everything.
_FUSION = 60


class Mode(StrEnum):
    HYBRID = "hybrid"
    MEANING = "meaning"
    WORDS = "words"


@dataclass(frozen=True, slots=True)
class Filters:
    category: str | None = None
    max_price_cents: int | None = None


@dataclass(frozen=True, slots=True)
class Found:
    kind: str
    source_id: str
    product_id: UUID | None
    title: str
    text: str


class ProductRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    async def find_name(self, product_id: UUID) -> str | None:
        name: str | None = await self._connection.fetchval(
            "SELECT name FROM products WHERE id = $1", product_id
        )
        return name

    async def save(self, product: ProductChanged) -> bool:
        """False means we already have a newer version. Topics don't promise an order."""
        saved = await self._connection.fetchval(
            """
            INSERT INTO products (id, name, category, price_cents, updated_at)
            VALUES ($1, $2, $3, $4, $5)
            ON CONFLICT (id) DO UPDATE
            SET name = excluded.name,
                category = excluded.category,
                price_cents = excluded.price_cents,
                updated_at = excluded.updated_at
            WHERE products.updated_at <= excluded.updated_at AND NOT products.deleted
            RETURNING true
            """,
            product.product_id,
            product.name,
            product.category,
            product.price_cents,
            product.updated_at,
        )
        return saved is True

    async def mark_deleted(self, product_id: UUID) -> None:
        """The row stays, so a late ProductChanged can't bring the product back."""
        await self._connection.execute(
            """
            INSERT INTO products (id, name, category, price_cents, updated_at, deleted)
            VALUES ($1, '', '', 0, now(), true)
            ON CONFLICT (id) DO UPDATE SET deleted = true
            """,
            product_id,
        )
        await self._connection.execute("DELETE FROM chunks WHERE product_id = $1", product_id)


class ChunkRepository:
    def __init__(self, connection: Connection) -> None:
        self._connection = connection

    async def unchanged(self, chunks: Sequence[Chunk], model: str) -> set[str]:
        """Ids of the chunks that are stored with the same text and the same model."""
        rows = await self._connection.fetch(
            """
            SELECT c.id
            FROM chunks c
            JOIN unnest($1::text[], $2::text[], $3::text[]) AS new (id, title, text)
              USING (id, title, text)
            WHERE c.model = $4
            """,
            [chunk.id for chunk in chunks],
            [chunk.title for chunk in chunks],
            [chunk.text for chunk in chunks],
            model,
        )
        return {row["id"] for row in rows}

    async def save(self, chunk: Chunk, model: str, embedding: list[float]) -> None:
        await self._connection.execute(
            """
            INSERT INTO chunks (id, kind, source_id, product_id, title, text, model, embedding)
            VALUES ($1, $2, $3, $4, $5, $6, $7, $8::text::vector)
            ON CONFLICT (id) DO UPDATE
            SET title = excluded.title,
                text = excluded.text,
                model = excluded.model,
                embedding = excluded.embedding
            """,
            chunk.id,
            chunk.kind,
            chunk.source_id,
            chunk.product_id,
            chunk.title,
            chunk.text,
            model,
            str(embedding),
        )

    async def delete_rest(self, kind: str, source_id: str, keep: list[str]) -> None:
        """Removes what is left over when a text got shorter."""
        await self._connection.execute(
            "DELETE FROM chunks WHERE kind = $1 AND source_id = $2 AND id <> ALL($3::text[])",
            kind,
            source_id,
            keep,
        )

    async def made_by_other_models(self, model: str, limit: int) -> list[Chunk]:
        rows = await self._connection.fetch(
            """
            SELECT id, kind, source_id, product_id, title, text
            FROM chunks WHERE model <> $1 ORDER BY id LIMIT $2
            """,
            model,
            limit,
        )
        return [Chunk(**dict(row)) for row in rows]

    async def search(
        self, mode: Mode, text: str, embedding: list[float] | None, filters: Filters, limit: int
    ) -> list[Found]:
        """Runs both searches and adds up 1 / (60 + rank), so a chunk that both like wins.

        The two scores can't be added directly, because they have nothing in common. Ranks can.
        """
        # Without this, an index scan can find 20 neighbours and lose them all to the filters.
        await self._connection.execute("SET hnsw.iterative_scan = relaxed_order")
        rows = await self._connection.fetch(
            """
            WITH question AS (
                -- Beside the search by meaning, every word has to match. That finds names and
                -- product codes and stays silent on the rest. Alone, any word may match.
                SELECT CASE WHEN $2::text IS NOT NULL
                    THEN plainto_tsquery('english', $1)
                    ELSE replace(plainto_tsquery('english', $1)::text, '&', '|')::tsquery
                END AS words
            ),
            by_meaning AS (
                SELECT c.id, row_number() OVER (ORDER BY c.embedding <=> $2::text::vector) AS rank
                FROM chunks c LEFT JOIN products p ON p.id = c.product_id
                WHERE $2::text IS NOT NULL
                  AND ($3::text IS NULL OR p.category = $3)
                  AND ($4::bigint IS NULL OR p.price_cents <= $4)
                ORDER BY c.embedding <=> $2::text::vector
                LIMIT $5
            ),
            by_words AS (
                SELECT c.id, row_number() OVER (ORDER BY ts_rank_cd(c.words, q.words) DESC) AS rank
                FROM question q
                JOIN chunks c ON c.words @@ q.words
                LEFT JOIN products p ON p.id = c.product_id
                WHERE $6
                  AND ($3::text IS NULL OR p.category = $3)
                  AND ($4::bigint IS NULL OR p.price_cents <= $4)
                ORDER BY rank
                LIMIT $5
            )
            SELECT c.kind, c.source_id, c.product_id, c.title, c.text
            FROM by_meaning m
            FULL JOIN by_words w USING (id)
            JOIN chunks c USING (id)
            ORDER BY coalesce(1.0 / ($7 + m.rank), 0) + coalesce(1.0 / ($7 + w.rank), 0) DESC, id
            LIMIT $8
            """,
            text,
            str(embedding) if embedding and mode is not Mode.WORDS else None,
            filters.category,
            filters.max_price_cents,
            _CANDIDATES,
            mode is not Mode.MEANING,
            _FUSION,
            limit,
        )
        return [_to_found(row) for row in rows]


def _to_found(row: asyncpg.Record) -> Found:
    return Found(**dict(row))
