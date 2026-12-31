from uuid import UUID

from catalog.cache import ProductCache
from catalog.repository import ProductRepository
from catalog.schemas import (
    CreateProductRequest,
    Product,
    ProductPage,
    ProductQuery,
    UpdateProductRequest,
)
from shop_common.errors import Conflict, NotFound
from shop_common.postgres import Pool


class CatalogService:
    def __init__(self, pool: Pool, cache: ProductCache) -> None:
        self._pool = pool
        self._cache = cache

    async def create(self, request: CreateProductRequest) -> Product:
        async with self._pool.acquire() as connection:
            return await ProductRepository(connection).add(request)

    async def get(self, product_id: UUID) -> Product:
        if cached := await self._cache.get(product_id):
            return cached
        async with self._pool.acquire() as connection:
            product = _found(await ProductRepository(connection).find(product_id))
        await self._cache.put(product)
        return product

    async def search(self, query: ProductQuery) -> ProductPage:
        # One extra row tells us whether another page exists, without a separate count.
        async with self._pool.acquire() as connection:
            found = await ProductRepository(connection).search(query, query.limit + 1)
        items = found[: query.limit]
        has_more = len(found) > query.limit
        return ProductPage(items=items, next_cursor=items[-1].id if has_more else None)

    async def update(self, product_id: UUID, request: UpdateProductRequest) -> Product:
        async with self._pool.acquire() as connection:
            product = _found(await ProductRepository(connection).update(product_id, request))
        # Evict after the write. The other order would let a reader cache the old version again.
        await self._cache.evict(product_id)
        return product

    async def delete(self, product_id: UUID) -> None:
        async with self._pool.acquire() as connection:
            if not await ProductRepository(connection).delete(product_id):
                raise NotFound("No product has this id")
        await self._cache.evict(product_id)

    async def get_stock(self, product_id: UUID) -> int:
        async with self._pool.acquire() as connection:
            return _found(await ProductRepository(connection).find_stock(product_id))

    async def adjust_stock(self, product_id: UUID, delta: int) -> int:
        async with self._pool.acquire() as connection:
            products = ProductRepository(connection)
            stock = await products.adjust_stock(product_id, delta)
            if stock is None:
                _found(await products.find_stock(product_id))
                raise Conflict("There is not enough stock to remove that many")
            return stock


def _found[T](value: T | None) -> T:
    if value is None:
        raise NotFound("No product has this id")
    return value
