"""What the model may only ask for. Nothing here happens before the shopper approves it.

LangChain pauses the agent before these tools. The shopper then gets a proposal, built from live
data. When the tool runs, it builds the proposal again and compares it with the approved one. So
even without the pause, a tool that nobody approved does nothing.
"""

import hashlib
from collections.abc import Sequence
from typing import Annotated, Any
from uuid import UUID, uuid5

from langchain.messages import AnyMessage, ToolCall
from langchain.tools import tool
from pydantic import BaseModel, Field, ValidationError

from assistant.citations import latest_calls, sources_in
from assistant.toolbox import Toolbox
from assistant.tools import Runtime
from shop_common.errors import Conflict, NotFound

_ORDER_KEYS = UUID("6f0f6c1e-3f0b-4d53-9f0a-0f1f5d1b7c55")


class Proposal(BaseModel):
    """Exactly what will happen, for the shopper to read."""

    id: str
    action: str
    summary: str
    total_cents: int


@tool
async def change_cart(
    source: Annotated[str, Field(description="The source of the product, like S2")],
    quantity: Annotated[int, Field(ge=0, le=100, description="How many. 0 removes the product")],
    runtime: Runtime,
) -> str:
    """Change how many of a product are in the cart. Only when the shopper asks for that."""
    proposal = await _approved_proposal(runtime)
    product_id = _product_id(source, runtime.state["messages"])
    await runtime.context.shop.set_cart_item(product_id, quantity)
    return f"The shopper approved this and it is done: {proposal.summary}"


@tool
async def place_order(runtime: Runtime) -> str:
    """Order what is in the cart. It reads the cart itself, so there is no need to do it first."""
    proposal = await _approved_proposal(runtime)
    # The same proposal always gives the same key, so a repeated yes can't order twice.
    key = uuid5(_ORDER_KEYS, proposal.id)
    await runtime.context.shop.check_out(key, proposal.total_cents)
    return f"The shopper approved this and it is done: {proposal.summary}. The payment is running."


ACTIONS = {action.name: action for action in (change_cart, place_order)}


async def propose(call: ToolCall, messages: Sequence[AnyMessage], toolbox: Toolbox) -> Proposal:
    """Describes a call the model wants to make, with the prices of this moment."""
    _check_arguments(call)
    draft: dict[str, Any]
    if call["name"] == place_order.name:
        draft = await toolbox.call("prepare_order", {})
    else:
        product_id = str(_product_id(call["args"]["source"], messages))
        change = {"product_id": product_id, "quantity": call["args"]["quantity"]}
        draft = await toolbox.call("prepare_cart_change", change)
    # The id covers every word, so approving one proposal can't approve another.
    content = f"{call['id']}|{call['name']}|{draft['summary']}|{draft['total_cents']}"
    proposal_id = hashlib.sha256(content.encode()).hexdigest()[:32]
    return Proposal(id=proposal_id, action=call["name"], **draft)


async def _approved_proposal(runtime: Runtime) -> Proposal:
    messages = runtime.state["messages"]
    call = next(call for call in latest_calls(messages) if call["id"] == runtime.tool_call_id)
    proposal = await propose(call, messages, runtime.context.toolbox)
    if proposal.id != runtime.context.approved_id:
        raise Conflict("The price or the cart has changed. Propose it again.")
    return proposal


def _check_arguments(call: ToolCall) -> None:
    schema = ACTIONS[call["name"]].tool_call_schema
    assert isinstance(schema, type)
    assert issubclass(schema, BaseModel)
    try:
        schema.model_validate(call["args"])
    except ValidationError as error:
        problems = [f"{item['loc'][0]}: {item['msg']}" for item in error.errors()]
        raise Conflict("; ".join(problems)) from error


def _product_id(source: str, messages: Sequence[AnyMessage]) -> UUID:
    product_id = sources_in(messages).get(source, {}).get("product_id")
    if product_id is None:
        raise NotFound(f"{source} is not a product. Search for the product first.")
    return UUID(product_id)
