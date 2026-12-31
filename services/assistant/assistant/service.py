import dataclasses
import logging
from collections.abc import AsyncIterator
from typing import Any
from uuid import UUID

from langchain.messages import AIMessage, AIMessageChunk, HumanMessage, SystemMessage, ToolCall
from langchain_core.runnables import RunnableConfig
from langgraph.types import Command

from assistant.actions import ACTIONS, Proposal, propose
from assistant.agent import Agent
from assistant.budget import TokenBudget
from assistant.citations import check_citations, latest_calls, sources_in
from assistant.context import Context
from assistant.middleware import ModelUnavailable
from assistant.schemas import Conversation, Event, StoredMessage
from shop_common.errors import Conflict, ShopError

logger = logging.getLogger(__name__)


class AssistantService:
    def __init__(self, agent: Agent, budget: TokenBudget, prompt: str) -> None:
        self._agent = agent
        self._budget = budget
        self._prompt = prompt

    async def ask(self, conversation_id: UUID, text: str, context: Context) -> AsyncIterator[Event]:
        """Checks what can be checked before the first byte goes out, then streams the answer."""
        await self._budget.check(context.user_id)
        config = _config(context.user_id, conversation_id)
        if await self._waiting_actions(config):
            raise Conflict("Approve or refuse the open proposal first")
        return self._run({"messages": [HumanMessage(text)]}, config, context, text)

    async def answer_proposal(
        self, conversation_id: UUID, proposal_id: str, approved: bool, context: Context
    ) -> AsyncIterator[Event]:
        config = _config(context.user_id, conversation_id)
        proposal = (await self.get(conversation_id, context)).proposal
        if proposal is None:
            raise Conflict("No proposal is open")
        if approved and proposal.id != proposal_id:
            raise Conflict("This is not the open proposal, or its price has changed since")
        # The action makes the same comparison once more, right before it runs.
        context = dataclasses.replace(context, approved_id=proposal_id if approved else None)
        answer = {"type": "approve" if approved else "reject"}
        return self._run(_decide(answer, await self._waiting_actions(config)), config, context, "")

    async def get(self, conversation_id: UUID, context: Context) -> Conversation:
        config = _config(context.user_id, conversation_id)
        state = await self._agent.aget_state(config)
        messages = state.values.get("messages", [])
        proposal: Proposal | None = None
        if waiting := await self._waiting_actions(config):
            proposal = await propose(waiting[0], messages, context.toolbox)
        return Conversation(
            messages=[
                StoredMessage(
                    role=message.type,
                    content=message.text,
                    tool_calls=[
                        {"name": call["name"], "args": call["args"]}
                        for call in getattr(message, "tool_calls", [])
                    ],
                )
                for message in [SystemMessage(self._prompt), *messages]
            ],
            proposal=proposal,
        )

    async def _run(
        self, agent_input: Any, config: RunnableConfig, context: Context, question: str
    ) -> AsyncIterator[Event]:
        try:
            while agent_input is not None:
                async for mode, piece in self._agent.astream(
                    agent_input, config, context=context, stream_mode=["messages", "updates"]
                ):
                    for event in _to_events(mode, piece):
                        yield event
                result, agent_input = await self._result(config, context)
                if result:
                    yield result
        except ModelUnavailable:
            logger.exception("The model failed, answering with search results")
            yield await self._search_instead(question, context)
        except ShopError as error:
            yield Event(type="error", data={"status": error.status, "detail": error.detail})

    async def _result(
        self, config: RunnableConfig, context: Context
    ) -> tuple[Event | None, Command[Any] | None]:
        """What the shopper gets now that the agent stopped, or how the agent goes on without
        asking: when an action can't be proposed, only the model has to know."""
        messages = (await self._agent.aget_state(config)).values["messages"]
        waiting = await self._waiting_actions(config)
        if not waiting:
            text, cited = check_citations(messages[-1].text, sources_in(messages))
            return Event(type="answer", data={"text": text, "sources": cited}), None
        try:
            proposal = await propose(waiting[0], messages, context.toolbox)
        except ShopError as error:
            return None, _decide({"type": "respond", "message": error.detail}, waiting)
        return Event(type="proposal", data=proposal.model_dump()), None

    async def _waiting_actions(self, config: RunnableConfig) -> list[ToolCall]:
        """The actions the agent stopped in front of. Empty when it isn't waiting."""
        state = await self._agent.aget_state(config)
        if not state.interrupts:
            return []
        return [call for call in latest_calls(state.values["messages"]) if call["name"] in ACTIONS]

    async def _search_instead(self, question: str, context: Context) -> Event:
        """The toolbox works without the model, so the shopper still gets something useful."""
        found = await context.toolbox.call("search", {"query": question}) if question else []
        text = "I can't think right now, so I can only show what fits your words."
        return Event(type="answer", data={"text": text, "sources": found})


def _decide(answer: dict[str, str], waiting: list[ToolCall]) -> Command[Any]:
    """Answers the first action. The shopper saw only that one, so the others have to wait."""
    later = {"type": "respond", "message": "Only one action at a time. Ask for this one again."}
    return Command(resume={"decisions": [answer, *[later] * (len(waiting) - 1)]})


def _to_events(mode: str, piece: Any) -> list[Event]:
    if mode == "messages":
        chunk, _ = piece
        is_text = isinstance(chunk, AIMessageChunk) and bool(chunk.text)
        return [Event(type="token", data={"text": chunk.text})] if is_text else []
    messages = (piece.get("model") or {}).get("messages", [])
    return [
        Event(type="tool", data={"name": call["name"], "args": call["args"]})
        for message in messages
        if isinstance(message, AIMessage)
        for call in message.tool_calls
    ]


def _config(user_id: UUID, conversation_id: UUID) -> RunnableConfig:
    # The user id is part of the key, so nobody can open someone else's conversation.
    return {"configurable": {"thread_id": f"{user_id}:{conversation_id}"}}
