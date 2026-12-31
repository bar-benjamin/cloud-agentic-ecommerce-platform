from collections.abc import AsyncIterator
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from assistant.context import Context
from assistant.schemas import (
    AnswerProposalRequest,
    Conversation,
    Event,
    SendMessageRequest,
)
from assistant.service import AssistantService
from assistant.toolbox import Toolbox, connect_to
from shop_common.auth import CurrentUser
from shop_common.shop_client import ShopClient

router = APIRouter(prefix="/api/v1/assistant", tags=["assistant"])


def _service(request: Request) -> AssistantService:
    service: AssistantService = request.app.state.service
    return service


def _context(request: Request, user: CurrentUser) -> Context:
    state = request.app.state
    # Checked by CurrentUser already. The other services check it again.
    token = request.headers["Authorization"].split()[1]
    shop = ShopClient(state.http, state.settings.catalog_url, state.settings.ordering_url, token)
    toolbox = Toolbox(connect_to(state.settings.toolbox_url, token))
    return Context(user.id, toolbox, shop)


Service = Annotated[AssistantService, Depends(_service)]
ShopperContext = Annotated[Context, Depends(_context)]


@router.post("/conversations/{conversation_id}/messages")
async def send_message(
    conversation_id: UUID, body: SendMessageRequest, service: Service, context: ShopperContext
) -> StreamingResponse:
    """Streams the answer as server-sent events. Any new UUID starts a conversation."""
    return _stream(await service.ask(conversation_id, body.text, context))


@router.post("/conversations/{conversation_id}/approval")
async def answer_proposal(
    conversation_id: UUID, body: AnswerProposalRequest, service: Service, context: ShopperContext
) -> StreamingResponse:
    """The shopper's yes or no to exactly one proposal."""
    return _stream(
        await service.answer_proposal(conversation_id, body.proposal_id, body.approved, context)
    )


@router.get("/conversations/{conversation_id}")
async def get_conversation(
    conversation_id: UUID, service: Service, context: ShopperContext
) -> Conversation:
    return await service.get(conversation_id, context)


def _stream(events: AsyncIterator[Event]) -> StreamingResponse:
    return StreamingResponse(
        (event.as_sse() async for event in events), media_type="text/event-stream"
    )
