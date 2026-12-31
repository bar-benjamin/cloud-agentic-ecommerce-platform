"""Gives the model the tools of the MCP server.

The model sees the name, the description and the arguments that the server announced. It doesn't
see ``runtime``, which LangChain fills in.
"""

import json
from typing import Any

from langchain.agents import AgentState
from langchain.tools import BaseTool, ToolRuntime
from langchain_core.tools import StructuredTool
from mcp.types import Tool

from assistant.citations import number_sources
from assistant.context import Context

type Json = dict[str, Any]
# Not a "type" alias, because LangChain recognises the argument by its class.
Runtime = ToolRuntime[Context, AgentState[Any]]

# The others prepare an action. They are for our own code, which asks the shopper first.
_FOR_THE_MODEL = {"search", "get_cart", "get_orders"}


def reading_tools(announced: list[Tool]) -> list[BaseTool]:
    return [_to_langchain(tool) for tool in announced if tool.name in _FOR_THE_MODEL]


def _to_langchain(tool: Tool) -> BaseTool:
    async def call(runtime: Runtime, **arguments: Any) -> tuple[str, list[Json]]:
        facts = await runtime.context.toolbox.call(tool.name, arguments)
        sources = number_sources(facts, runtime.state["messages"], str(runtime.tool_call_id))
        # The model names a product by its number. So it can't make one up, and it has fewer
        # letters to write than in a UUID. The full sources stay with us.
        shown = [
            {name: v for name, v in source.items() if name != "product_id"} for source in sources
        ]
        return json.dumps(shown), sources

    return StructuredTool(
        name=tool.name,
        description=tool.description or "",
        args_schema=tool.input_schema,
        coroutine=call,
        response_format="content_and_artifact",
    )
