import logging

from shop_common.postgres import Pool
from toolbox.embedder import Embedder
from toolbox.repository import ChunkRepository, Filters, Found, Mode

logger = logging.getLogger(__name__)

_CANDIDATES = 20


class SearchService:
    def __init__(self, pool: Pool, embedder: Embedder) -> None:
        self._pool = pool
        self._embedder = embedder

    async def search(
        self, text: str, filters: Filters, limit: int = 5, mode: Mode = Mode.HYBRID
    ) -> list[Found]:
        embedding = None
        if mode is not Mode.WORDS:
            try:
                embedding = await self._embedder.query(text)
            except Exception:
                logger.exception("The embedding model failed, searching by words only")
                mode = Mode.WORDS
        async with self._pool.acquire() as connection:
            found = await ChunkRepository(connection).search(
                mode, text, embedding, filters, _CANDIDATES
            )
        return _one_per_source(found)[:limit]


def _one_per_source(found: list[Found]) -> list[Found]:
    """Keeps the best chunk of each product and policy, so five results are five choices."""
    best: dict[str, Found] = {}
    for item in found:
        best.setdefault(str(item.product_id or item.source_id), item)
    return list(best.values())
