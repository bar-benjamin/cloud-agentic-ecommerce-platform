"""Catalog's part of the checkout saga: take stock for an order, or put it back."""

import logging
from uuid import UUID

from catalog.repository import ProductRepository
from shop_common.messaging.broker import Handlers
from shop_common.messaging.contracts import (
    DeductStock,
    PricedStockLine,
    RestoreStock,
    StockDeducted,
    StockRejected,
)
from shop_common.messaging.outbox import PostgresInbox, PostgresOutbox
from shop_common.postgres import Connection, Pool

logger = logging.getLogger(__name__)


class _LineUnavailable(Exception):
    """Rolls the stock changes back, so an order gets all of its lines or none."""


class StockHandlers:
    def __init__(self, pool: Pool) -> None:
        self._pool = pool

    def handlers(self) -> Handlers:
        return Handlers().on(DeductStock, self.deduct).on(RestoreStock, self.restore)

    async def deduct(self, message_id: UUID, command: DeductStock) -> None:
        async with self._pool.acquire() as connection, connection.transaction():
            if not await PostgresInbox(connection).is_new(message_id):
                logger.info("Skipped duplicate message %s", message_id)
                return
            outbox = PostgresOutbox(connection)
            try:
                # A transaction inside a transaction is a savepoint. A rejected order undoes its
                # stock changes and still saves the inbox row and the answer.
                async with connection.transaction():
                    await _deduct_all(connection, command.lines)
            except _LineUnavailable as error:
                await outbox.add(StockRejected(order_id=command.order_id, reason=str(error)))
            else:
                await outbox.add(StockDeducted(order_id=command.order_id))

    async def restore(self, message_id: UUID, command: RestoreStock) -> None:
        async with self._pool.acquire() as connection, connection.transaction():
            if not await PostgresInbox(connection).is_new(message_id):
                logger.info("Skipped duplicate message %s", message_id)
                return
            products = ProductRepository(connection)
            for line in sorted(command.lines, key=lambda line: line.product_id):
                if await products.adjust_stock(line.product_id, line.quantity) is None:
                    logger.warning("Product %s was deleted, nothing to restore", line.product_id)


async def _deduct_all(connection: Connection, lines: list[PricedStockLine]) -> None:
    products = ProductRepository(connection)
    # The same order every time, so two orders can't each hold what the other needs.
    for line in sorted(lines, key=lambda line: line.product_id):
        stock = await products.adjust_stock(
            line.product_id, -line.quantity, expected_price_cents=line.unit_price_cents
        )
        if stock is None:
            raise _LineUnavailable(
                f"Product {line.product_id} is sold out or its price has changed"
            )
