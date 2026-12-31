import json
from typing import Any, Literal

from pydantic import BaseModel, Field

from assistant.actions import Proposal


class SendMessageRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2000)


class AnswerProposalRequest(BaseModel):
    proposal_id: str = Field(max_length=64)
    approved: bool


class Event(BaseModel):
    """One piece of the answer, sent as soon as it exists."""

    type: Literal["token", "tool", "proposal", "answer", "error"]
    data: dict[str, Any]

    def as_sse(self) -> str:
        return f"event: {self.type}\ndata: {json.dumps(self.data)}\n\n"


class StoredMessage(BaseModel):
    role: str
    content: str
    tool_calls: list[dict[str, Any]] = []


class Conversation(BaseModel):
    """Every message as the model sees it, the prompt included."""

    messages: list[StoredMessage]
    proposal: Proposal | None
