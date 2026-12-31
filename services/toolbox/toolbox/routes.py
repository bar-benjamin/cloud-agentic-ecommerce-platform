from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, ConfigDict

from shop_common.auth import CurrentUser
from toolbox.repository import Filters, Mode
from toolbox.search import SearchService

router = APIRouter(prefix="/api/v1/search", tags=["search"])


class SearchResult(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    kind: str
    title: str
    text: str
    product_id: UUID | None


@router.get("")
async def search(
    request: Request,
    query: Annotated[str, Query(min_length=1, max_length=500)],
    _: CurrentUser,
    mode: Mode = Mode.HYBRID,
    category: str | None = None,
    max_price_cents: int | None = None,
    limit: Annotated[int, Query(ge=1, le=20)] = 5,
) -> list[SearchResult]:
    """The search behind the assistant, for a search box on a page."""
    service: SearchService = request.app.state.search
    found = await service.search(query, Filters(category, max_price_cents), limit, mode)
    return [SearchResult.model_validate(item) for item in found]
