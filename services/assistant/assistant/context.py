from dataclasses import dataclass
from uuid import UUID

from assistant.toolbox import Toolbox
from shop_common.shop_client import ShopClient


@dataclass(frozen=True, slots=True)
class Context:
    """Belongs to one request. LangChain doesn't save it, so no token ends up in the database."""

    user_id: UUID
    # Reads and prepares, over MCP.
    toolbox: Toolbox
    # Changes things. Only an approved action uses it.
    shop: ShopClient
    # The one proposal the shopper said yes to in this request.
    approved_id: str | None = None
