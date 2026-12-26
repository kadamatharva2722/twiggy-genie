from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    conversation_id: str | None = Field(default=None, min_length=1, max_length=100)
    message: str = Field(min_length=1, max_length=2000)


class ConversationSummary(BaseModel):
    id: str
    title: str
    created_at: datetime
    updated_at: datetime


class ConversationListResponse(BaseModel):
    conversations: list[ConversationSummary]


class ConversationDetailResponse(BaseModel):
    id: str
    title: str
    messages: list[dict[str, Any]]
    saved_constraints: dict[str, Any]
    pending_confirmation: dict[str, Any] | None = None
    pending_conflict: dict[str, Any] | None = None
    next_order: dict[str, Any] | None = None
    order_queue: list[dict[str, Any]] = Field(default_factory=list)
    created_at: datetime
    updated_at: datetime


class ConversationEnvelope(BaseModel):
    conversation: ConversationDetailResponse


class QueueUpdateResponse(BaseModel):
    order_queue: list[dict[str, Any]]
    next_order: dict[str, Any] | None = None
