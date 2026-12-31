import json
import logging
from uuid import UUID

from archive.storage import Storage
from shop_common.messaging.broker import Handlers
from shop_common.messaging.contracts import OrderCancelled, OrderEvent, OrderPaid

logger = logging.getLogger(__name__)


class ArchiveService:
    """Copies order events from Kafka to files, one per event, for the sales report.

    Kafka deletes messages after a week. The files stay.
    """

    def __init__(self, storage: Storage) -> None:
        self._storage = storage

    def handlers(self) -> Handlers:
        return Handlers().on(OrderPaid, self._save).on(OrderCancelled, self._save)

    async def _save(self, message_id: UUID, event: OrderEvent) -> None:
        if event.ordered_at is None:
            logger.warning("Order %s is older than the archive, left it out", event.order_id)
            return
        # A folder per day of the order, so a report can read only the days it needs. The name
        # comes from the message, so a repeated message writes the same file again.
        name = f"day={event.ordered_at:%Y-%m-%d}/{message_id}.json"
        # Who bought it is nobody's business in a sales report.
        facts = event.model_dump(mode="json", include={"order_id", "ordered_at", "lines"})
        content = json.dumps({"type": event.type, **facts}) + "\n"
        await self._storage.write(name, content.encode())
