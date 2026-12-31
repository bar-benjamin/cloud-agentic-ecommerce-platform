"""What happens around every call to the model: the budget, the step limit and the history."""

from collections.abc import Awaitable, Callable, Sequence
from typing import Any

from langchain.agents import AgentState
from langchain.agents.middleware import AgentMiddleware, ModelRequest, ModelResponse
from langchain.messages import AIMessage, AnyMessage, HumanMessage, trim_messages

from assistant.budget import TokenBudget
from assistant.context import Context

_HISTORY_MESSAGES = 30
_OUT_OF_STEPS = "You have no tools left for this question. Answer with what you know now."
_GAVE_UP = "I looked in several places and couldn't finish this. Please ask it in another way."


class ModelUnavailable(Exception):
    """The model didn't answer. The shopper gets search results instead."""


class ModelLimits(AgentMiddleware[AgentState[Any], Context]):
    def __init__(self, budget: TokenBudget, max_steps: int) -> None:
        super().__init__()
        self._budget = budget
        self._max_steps = max_steps

    async def awrap_model_call(
        self,
        request: ModelRequest[Context],
        handler: Callable[[ModelRequest[Context]], Awaitable[ModelResponse[Any]]],
    ) -> ModelResponse[Any]:
        user_id = request.runtime.context.user_id
        await self._budget.check(user_id)

        messages = _recent(request.messages)
        out_of_steps = _steps_taken(request.messages) >= self._max_steps
        if out_of_steps:
            messages.append(HumanMessage(_OUT_OF_STEPS))
        try:
            response = await handler(request.override(messages=messages))
        except Exception as error:
            raise ModelUnavailable from error

        answer = response.result[-1]
        if isinstance(answer, AIMessage):
            if answer.usage_metadata:
                await self._budget.spend(user_id, answer.usage_metadata["total_tokens"])
            if out_of_steps and answer.tool_calls:
                # It was told to stop and asked for another tool anyway.
                return ModelResponse(result=[AIMessage(answer.text or _GAVE_UP)])
        return response


def _steps_taken(messages: Sequence[AnyMessage]) -> int:
    """Counts the model's turns since the shopper last wrote."""
    steps = 0
    for message in reversed(messages):
        if isinstance(message, HumanMessage):
            break
        steps += isinstance(message, AIMessage)
    return steps


def _recent(messages: list[AnyMessage]) -> list[AnyMessage]:
    """The newest part of a long conversation. It starts with the shopper, not in mid-answer."""
    return trim_messages(  # type: ignore[return-value]
        messages, max_tokens=_HISTORY_MESSAGES, token_counter=len, start_on="human"
    )
