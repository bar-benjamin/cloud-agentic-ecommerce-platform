"""Puts the agent together: a model, the tools from the MCP server, and the rules around them.

LangChain runs the loop. It asks the model, runs the tools it wants, and asks again until the
model answers in words. The conversation is in PostgreSQL, so any instance can go on from there.
"""

from importlib import resources
from typing import Any

from langchain.agents import create_agent
from langchain.agents.middleware import (
    HumanInTheLoopMiddleware,
    InterruptOnConfig,
    ToolCallRequest,
    ToolErrorMiddleware,
)
from langchain_core.language_models import BaseChatModel
from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph.state import CompiledStateGraph
from mcp.types import Tool

from assistant.actions import ACTIONS
from assistant.budget import TokenBudget
from assistant.context import Context
from assistant.middleware import ModelLimits
from assistant.tools import reading_tools
from shop_common.errors import ShopError

# What create_agent returns.
type Agent = CompiledStateGraph[Any, Context, Any, Any]


def load_prompt() -> str:
    return resources.files("assistant.prompts").joinpath("shopping.md").read_text()


def create_shopping_agent(
    model: BaseChatModel,
    announced: list[Tool],
    prompt: str,
    budget: TokenBudget,
    max_steps: int,
    conversations: BaseCheckpointSaver[Any],
) -> Agent:
    # "approve" and "reject" are the shopper's answers. "respond" is ours, for a call that
    # can't be proposed at all.
    needs_approval = InterruptOnConfig(allowed_decisions=["approve", "reject", "respond"])
    return create_agent(
        model,
        tools=[*reading_tools(announced), *ACTIONS.values()],
        system_prompt=prompt,
        middleware=[
            ModelLimits(budget, max_steps),
            HumanInTheLoopMiddleware(interrupt_on=dict.fromkeys(ACTIONS, needs_approval)),
            ToolErrorMiddleware(_explain),
        ],
        context_schema=Context,
        checkpointer=conversations,
    )


def _explain(error: Exception, _: ToolCallRequest) -> str | None:
    """The model may read why the shop refused. Any other error is ours and stops the answer."""
    return error.detail if isinstance(error, ShopError) else None
