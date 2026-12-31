from uuid import UUID

from catalog.cache import ProductCache
from catalog.repository import ProductRepository, ReviewRepository
from catalog.schemas import (
    CreateProductRequest,
    CreateReviewRequest,
    Product,
    ProductPage,
    ProductQuery,
    Review,
    UpdateProductRequest,
)
from shop_common.errors import Conflict, NotFound
from shop_common.messaging.contracts import ProductChanged, ProductDeleted, ReviewAdded
from shop_common.messaging.outbox import PostgresOutbox
from shop_common.postgres import Pool


class CatalogService:
    def __init__(self, pool: Pool, cache: ProductCache) -> None:
        self._pool = pool
        self._cache = cache

    async def create(self, request: CreateProductRequest) -> Product:
        async with self._pool.acquire() as connection, connection.transaction():
            product = await ProductRepository(connection).add(request)
            await PostgresOutbox(connection).add(_changed(product))
        return product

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
        async with self._pool.acquire() as connection, connection.transaction():
            product = _found(await ProductRepository(connection).update(product_id, request))
            await PostgresOutbox(connection).add(_changed(product))
        # Evict after the write. The other order would let a reader cache the old version again.
        await self._cache.evict(product_id)
        return product

    async def delete(self, product_id: UUID) -> None:
        async with self._pool.acquire() as connection, connection.transaction():
            if not await ProductRepository(connection).delete(product_id):
                raise NotFound("No product has this id")
            await PostgresOutbox(connection).add(ProductDeleted(product_id=product_id))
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

    async def add_review(
        self, product_id: UUID, user_id: UUID, request: CreateReviewRequest
    ) -> Review:
        async with self._pool.acquire() as connection, connection.transaction():
            _found(await ProductRepository(connection).find(product_id))
            review = await ReviewRepository(connection).add(product_id, user_id, request)
            await PostgresOutbox(connection).add(
                ReviewAdded(
                    review_id=review.id,
                    product_id=product_id,
                    rating=review.rating,
                    text=review.text,
                )
            )
        return review

    async def list_reviews(self, product_id: UUID, limit: int) -> list[Review]:
        async with self._pool.acquire() as connection:
            return await ReviewRepository(connection).list_for_product(product_id, limit)


def _changed(product: Product) -> ProductChanged:
    return ProductChanged(product_id=product.id, **product.model_dump(exclude={"id", "currency"}))


def _found[T](value: T | None) -> T:
    if value is None:
        raise NotFound("No product has this id")
    return value
