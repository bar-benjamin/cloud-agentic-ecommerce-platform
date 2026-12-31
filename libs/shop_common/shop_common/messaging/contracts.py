"""Every message that crosses a service boundary.

Commands ask one service to act. Events say what already happened. The type doubles as the
Kafka topic. Only add optional fields: old messages may still be waiting in a topic.
"""

from datetime import datetime
from typing import ClassVar
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class Message(BaseModel):
    model_config = ConfigDict(frozen=True)

    type: ClassVar[str]


class StockLine(BaseModel):
    model_config = ConfigDict(frozen=True)

    product_id: UUID
    quantity: int = Field(gt=0)


class PricedStockLine(StockLine):
    unit_price_cents: int = Field(ge=0)


class SoldLine(PricedStockLine):
    category: str


# Commands


class DeductStock(Message):
    type = "catalog.deduct_stock"

    order_id: UUID
    lines: list[PricedStockLine]


class RestoreStock(Message):
    type = "catalog.restore_stock"

    order_id: UUID
    lines: list[StockLine]


class ChargePayment(Message):
    type = "payments.charge"

    order_id: UUID
    user_id: UUID
    amount_cents: int = Field(ge=0)
    currency: str


class RefundPayment(Message):
    type = "payments.refund"

    order_id: UUID


# Events


class ProductChanged(Message):
    """A product as it is now. Readers keep the newest one and ignore the rest."""

    type = "product.changed"

    product_id: UUID
    name: str
    description: str
    category: str
    price_cents: int
    attributes: dict[str, str | int | float | bool]
    updated_at: datetime


class ProductDeleted(Message):
    type = "product.deleted"

    product_id: UUID


class ReviewAdded(Message):
    type = "review.added"

    review_id: UUID
    product_id: UUID
    rating: int
    text: str


class StockDeducted(Message):
    type = "stock.deducted"

    order_id: UUID


class StockRejected(Message):
    type = "stock.rejected"

    order_id: UUID
    reason: str


class PaymentSucceeded(Message):
    type = "payment.succeeded"

    order_id: UUID


class PaymentRefunded(Message):
    type = "payment.refunded"

    order_id: UUID


class OrderEvent(Message):
    order_id: UUID
    user_id: UUID
    email: str
    total_cents: int
    currency: str
    # Optional, because events from before the sales report don't have them.
    ordered_at: datetime | None = None
    lines: list[SoldLine] = []


class OrderPaid(OrderEvent):
    type = "order.paid"


class OrderRejected(OrderEvent):
    type = "order.rejected"

    reason: str


class OrderCancelled(OrderEvent):
    type = "order.cancelled"
