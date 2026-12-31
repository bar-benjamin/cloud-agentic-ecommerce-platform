"""Numbers the sources of an answer, and removes citations of sources that don't exist."""

import re
from collections.abc import Sequence
from typing import Any

from langchain.messages import AIMessage, AnyMessage, ToolCall, ToolMessage

type Json = dict[str, Any]

_CITATION = re.compile(r"\s*\[(S\d+)\]")


def number_sources(
    results: list[Json], messages: Sequence[AnyMessage], tool_call_id: str
) -> list[Json]:
    """Goes on counting where the last search in this conversation stopped."""
    position = [call["id"] for call in latest_calls(messages)].index(tool_call_id)
    # Two searches can run at the same time, so the second one starts a hundred later.
    first = len(sources_in(messages)) + 1 + 100 * position
    return [
        {"source": f"S{number}", **item} if "title" in item else item
        for number, item in enumerate(results, first)
    ]


def latest_calls(messages: Sequence[AnyMessage]) -> list[ToolCall]:
    """The tools the model asked for in its last message."""
    answers = (message for message in reversed(messages) if isinstance(message, AIMessage))
    return next(answers).tool_calls


def sources_in(messages: Sequence[AnyMessage]) -> dict[str, Json]:
    return {
        source["source"]: source
        for message in messages
        if isinstance(message, ToolMessage)
        for source in message.artifact or []
        if "source" in source
    }


def check_citations(text: str, sources: dict[str, Json]) -> tuple[str, list[Json]]:
    """Returns the text without invented citations, and the sources it really cites."""
    cited: dict[str, Json] = {}

    def keep(match: re.Match[str]) -> str:
        source = sources.get(match[1])
        if source is None:
            return ""
        cited[match[1]] = source
        return match[0]

    return _CITATION.sub(keep, text), list(cited.values())
