"""Keeps the search index in step with the catalog and the store policies.

The embedding model is slow, so it runs outside the database transaction, and only for text that
changed.
"""

import asyncio
import logging
from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from importlib import resources
from uuid import UUID

from shop_common.messaging.broker import Handlers
from shop_common.messaging.contracts import ProductChanged, ProductDeleted, ReviewAdded
from shop_common.messaging.outbox import PostgresInbox
from shop_common.postgres import Connection, Pool
from toolbox.chunks import Chunk, split
from toolbox.embedder import Embedder
from toolbox.repository import ChunkRepository, ProductRepository

logger = logging.getLogger(__name__)

_BATCH_SIZE = 16
_RETRY_SECONDS = 5

type Vectors = dict[str, list[float]]


class Indexer:
    def __init__(self, pool: Pool, embedder: Embedder) -> None:
        self._pool = pool
        self._embedder = embedder

    def handlers(self) -> Handlers:
        return (
            Handlers()
            .on(ProductChanged, self._product_changed)
            .on(ProductDeleted, self._product_deleted)
            .on(ReviewAdded, self._review_added)
        )

    @asynccontextmanager
    async def catching_up(self) -> AsyncIterator[None]:
        """Does what no message will ask for, in the background, until the block ends."""
        task = asyncio.create_task(self._catch_up())
        try:
            yield
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def _catch_up(self) -> None:
        while True:
            try:
                await self.index_policies()
                await self.replace_old_embeddings()
                return
            except Exception:
                logger.exception("Could not finish the search index, trying again")
                await asyncio.sleep(_RETRY_SECONDS)

    async def index_policies(self) -> None:
        """Runs at every start. Policies that didn't change cost one query."""
        for file in resources.files("toolbox.policies").iterdir():
            if file.name.endswith(".md"):
                title, text = file.read_text().removeprefix("# ").split("\n\n", 1)
                chunks = split("policy", file.name.removesuffix(".md"), title, text)
                vectors = await self._embed_new(chunks)
                async with self._pool.acquire() as connection, connection.transaction():
                    await self._save(connection, chunks, vectors)

    async def replace_old_embeddings(self) -> None:
        """After a switch to another model, embeds everything again."""
        while True:
            async with self._pool.acquire() as connection:
                old = await ChunkRepository(connection).made_by_other_models(
                    self._embedder.name, _BATCH_SIZE
                )
            if not old:
                return
            logger.info("Embedding %d chunks again", len(old))
            vectors = await self._embed_new(old)
            async with self._pool.acquire() as connection, connection.transaction():
                for chunk in old:
                    await ChunkRepository(connection).save(
                        chunk, self._embedder.name, vectors[chunk.id]
                    )

    async def _product_changed(self, message_id: UUID, product: ProductChanged) -> None:
        details = ", ".join(f"{name}: {value}" for name, value in product.attributes.items())
        text = f"{product.description}\n\nCategory: {product.category}. {details}".strip()
        chunks = split("product", str(product.product_id), product.name, text, product.product_id)
        vectors = await self._embed_new(chunks)
        async with self._pool.acquire() as connection, connection.transaction():
            if not await PostgresInbox(connection).is_new(message_id):
                logger.info("Skipped duplicate message %s", message_id)
            elif await ProductRepository(connection).save(product):
                await self._save(connection, chunks, vectors)

    async def _product_deleted(self, message_id: UUID, event: ProductDeleted) -> None:
        async with self._pool.acquire() as connection, connection.transaction():
            if await PostgresInbox(connection).is_new(message_id):
                await ProductRepository(connection).mark_deleted(event.product_id)

    async def _review_added(self, message_id: UUID, review: ReviewAdded) -> None:
        async with self._pool.acquire() as connection:
            name = await ProductRepository(connection).find_name(review.product_id)
        if name is None:
            # The review overtook its product. A retry topic brings it back in a second.
            raise LookupError(f"Product {review.product_id} is not indexed yet")
        text = f"{review.rating} of 5 stars. {review.text}"
        title = f"Review of {name}"
        chunks = split("review", str(review.review_id), title, text, review.product_id)
        vectors = await self._embed_new(chunks)
        async with self._pool.acquire() as connection, connection.transaction():
            if await PostgresInbox(connection).is_new(message_id):
                await self._save(connection, chunks, vectors)

    async def _embed_new(self, chunks: Sequence[Chunk]) -> Vectors:
        async with self._pool.acquire() as connection:
            known = await ChunkRepository(connection).unchanged(chunks, self._embedder.name)
        new = [chunk for chunk in chunks if chunk.id not in known]
        if not new:
            return {}
        vectors = await self._embedder.documents([f"{c.title}\n{c.text}" for c in new])
        return {chunk.id: vector for chunk, vector in zip(new, vectors, strict=True)}

    async def _save(
        self, connection: Connection, chunks: Sequence[Chunk], vectors: Vectors
    ) -> None:
        repository = ChunkRepository(connection)
        for chunk in chunks:
            if chunk.id in vectors:
                await repository.save(chunk, self._embedder.name, vectors[chunk.id])
        first = chunks[0]
        await repository.delete_rest(first.kind, first.source_id, [chunk.id for chunk in chunks])
