"""M4 chat request and response models: the shared contract (docs/contracts/chat-api.md).

Owner-written in M4-01. Slices implement the routes behind these models; changing a model needs
Owner approval and regenerating ``docs/contracts/openapi.json`` (WF-03). The SSE events of the
stream are in ``knowserve_core.chat_contract`` because OpenAPI cannot type a stream.
"""

from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from knowserve_core.chat_contract import (
    CONVERSATION_TITLE_MAX_CHARS,
    QUESTION_MAX_CHARS,
    AiChatMode,
    AiChatState,
    EffectiveChatMode,
    MessageRole,
    MessageStatus,
    StatusReason,
)


class ChatStreamRequest(BaseModel):
    """Only a message and an optional conversation id. Department, user and model all come from the
    session or the server (CHAT-09, CHAT-16, SEC-06). Extra fields are a 422."""

    model_config = ConfigDict(extra="forbid")

    conversation_id: uuid.UUID | None = None
    message: str = Field(max_length=QUESTION_MAX_CHARS)

    @field_validator("message")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("message must not be empty")
        return value


class ChatStatusResponse(BaseModel):
    """Read only and consumes nothing (CHAT-17). ``remaining_today`` and ``limit`` are the caller's
    own daily question counts, which the pipeline design uses.

    Since M6, ``mode`` says which design answers the caller's next message. In the conversational
    design the limits are the daily cost allowance and the message cap (M6 decision 9):
    ``allowance_percent_left`` (0 to 100, rounded down) and ``messages_left``. Both are ``null`` in
    the pipeline design."""

    available: bool
    reason: StatusReason
    remaining_today: int = Field(ge=0)
    limit: int = Field(ge=0)
    mode: EffectiveChatMode = "pipeline"
    allowance_percent_left: int | None = Field(default=None, ge=0, le=100)
    messages_left: int | None = Field(default=None, ge=0)


class ConversationOut(BaseModel):
    id: uuid.UUID
    title: str
    created_at: datetime
    updated_at: datetime


class ConversationListResponse(BaseModel):
    """Cursor page of the caller's conversations in the active department (M2 cursor style)."""

    items: list[ConversationOut]
    next_cursor: str | None = None
    has_more: bool


class ConversationCitationOut(BaseModel):
    """A citation of a saved answer, re-checked on every read (CHAT-13, M4-AC15). When access was
    lost, ``available`` is false and every other field is null: no link, page, title or content.

    M5 (CHAT-15, decision 3): when the document is still visible but the cited revision is no longer
    its current one (it was replaced), ``earlier_version`` is true, ``document_id`` and ``title``
    point at the current document, and ``page`` is null: the page of the old revision may say
    something else now."""

    label: str = Field(pattern=r"^S[1-9][0-9]*$")
    available: bool
    earlier_version: bool = False
    document_id: uuid.UUID | None = None
    page: int | None = Field(default=None, ge=1)
    title: str | None = None


class ConversationMessageOut(BaseModel):
    id: uuid.UUID
    role: MessageRole
    content: str
    status: MessageStatus
    failure_code: str | None = None
    created_at: datetime
    completed_at: datetime | None = None
    citations: list[ConversationCitationOut]


class ConversationDetail(ConversationOut):
    messages: list[ConversationMessageOut]


class ConversationRenameRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=CONVERSATION_TITLE_MAX_CHARS)

    @field_validator("title")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("title must not be empty")
        return value.strip()


class AiChatSettingResponse(BaseModel):
    """The three-state operational setting and the emergency override beside it (ADM-19), and
    since M6 the chat mode (``mode``, ``mode_updated_at``)."""

    state: AiChatState
    emergency_override_active: bool
    updated_at: datetime | None = None
    mode: AiChatMode = "pipeline"
    mode_updated_at: datetime | None = None


class AiChatSettingRequest(BaseModel):
    """``state``, ``mode`` or both. Each one given is set and audited on its own; at least one is
    required (422 otherwise)."""

    model_config = ConfigDict(extra="forbid")

    state: AiChatState | None = None
    mode: AiChatMode | None = None

    @model_validator(mode="after")
    def _something_to_set(self) -> AiChatSettingRequest:
        if self.state is None and self.mode is None:
            raise ValueError("give state, mode or both")
        return self
