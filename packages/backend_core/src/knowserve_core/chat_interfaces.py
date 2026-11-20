"""M4 interfaces (M4-01): the signatures the slices implement and call, with no behavior.

Owner-written. Each protocol has one owner slice (docs/milestones/M4/plan.md section 9 and the
collision table in section 9). Other slices call it through these signatures and do not edit them.

Not in this file: the retriever SQL (M4-02a, ``retrieval.py``), the OpenRouter client (M4-03b), the
Postgres gate (M4-04c), the budget and the usage events (M4-04b), the conversation store (M4-04a).
The stream admission mechanism is the exception, because it is the contract of correction A and its
concurrency test needs it (``stream_admission.py``).
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from .chat_contract import GateDecision, MessageRole, MessageStatus, UsageOutcome
from .identity import Identity

# --- Chat model (CHAT-12, CHAT-16, MON-02; ADR 0013) ---------------------------------------------

PromptRole = Literal["system", "user", "assistant"]


@dataclass(frozen=True)
class PromptMessage:
    role: PromptRole
    content: str


@dataclass(frozen=True)
class ChatDelta:
    """A piece of answer text, in order."""

    text: str


@dataclass(frozen=True)
class ChatUsage:
    """The final item of a stream, when the provider reported it (``usage_available``).

    ``cost_micro_usd`` is the provider-reported cost in millionths of a dollar. ``None`` means the
    provider did not report one and the caller falls back to the configured price keys.
    """

    prompt_tokens: int
    completion_tokens: int
    reasoning_tokens: int = 0
    cost_micro_usd: int | None = None


ChatStreamItem = ChatDelta | ChatUsage


class ChatModelError(Exception):
    """The provider failed before or during a stream. Carries a class name, never prompt text."""

    def __init__(self, kind: str, status: int | None = None) -> None:
        super().__init__(f"{kind}" if status is None else f"{kind} ({status})")
        self.kind = kind
        self.status = status


class ChatModel(Protocol):
    """One streamed completion. No tools, no function calling, no user-chosen model (CHAT-09,
    CHAT-16).

    ``stream`` yields ``ChatDelta`` items and at most one final ``ChatUsage``. It is cancellable:
    cancelling the consuming task, or closing the iterator, stops the upstream request (CHAT-12).
    The timeouts (first token 20 s, total 90 s) belong to the caller.
    """

    def stream(
        self, messages: Sequence[PromptMessage], *, max_tokens: int
    ) -> AsyncIterator[ChatStreamItem]: ...


# --- Retriever (CHAT-04, SEC-07, SEC-08; ADR 0012) -----------------------------------------------


@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    revision_id: uuid.UUID
    page: int
    text: str
    title: str
    filename: str
    similarity: float


class Retriever(Protocol):
    """Authorized retrieval. The access filter (``visible_documents(department_id)``) and the exact
    embedding model and dimension match are part of the same ``WHERE`` that precedes
    ``ORDER BY ... LIMIT`` (plan 7.2). ``department_id`` comes from the session, never from the
    request. Results are ordered by similarity, ties by chunk id."""

    async def retrieve(
        self,
        session: AsyncSession,
        *,
        department_id: uuid.UUID,
        query_vector: Sequence[float],
        embedding_model: str,
        dimensions: int,
        top_k: int,
        min_similarity: float,
    ) -> list[RetrievedChunk]: ...


# --- AI gate (CHAT-17, CHAT-20, M4-AC26 to AC29) -------------------------------------------------


class AiGate(Protocol):
    """Reads the operational state (one primary-key read) and the emergency override, then applies
    ``chat_contract.decide_gate``. A failed or missing read counts as ``disabled`` (fail closed)."""

    async def check(self, session: AsyncSession, identity: Identity) -> GateDecision: ...


# --- Conversation store (CHAT-02, CHAT-14, SEC-09, SEC-10) ---------------------------------------


@dataclass(frozen=True)
class StoredCitation:
    ordinal: int  # 1-based label number: ordinal 2 is the label ``S2``
    document_id: uuid.UUID
    revision_id: uuid.UUID
    chunk_id: uuid.UUID
    page: int


@dataclass(frozen=True)
class StoredMessage:
    id: uuid.UUID
    conversation_id: uuid.UUID
    seq: int
    role: MessageRole
    content: str
    status: MessageStatus
    failure_code: str | None
    model: str | None
    created_at: datetime
    completed_at: datetime | None
    citations: tuple[StoredCitation, ...] = ()


class ChatStore(Protocol):
    """Short, separate transactions: a waiting stream holds no connection (plan 7.1). Every read of
    a conversation filters by ``user_id`` and ``department_id`` taken from the session, and an
    unknown, foreign or other-department id is the same ``CONVERSATION_NOT_FOUND`` (M4-AC04)."""

    async def create_exchange(
        self,
        session: AsyncSession,
        *,
        user_id: uuid.UUID,
        department_id: uuid.UUID,
        conversation_id: uuid.UUID | None,
        question: str,
        model: str,
    ) -> tuple[uuid.UUID, uuid.UUID]:
        """Write the user message and a ``streaming`` assistant message in one transaction (and a
        new conversation titled from the question, with no model call). Returns the conversation id
        and the assistant message id."""
        ...

    async def finish_message(
        self,
        session: AsyncSession,
        *,
        message_id: uuid.UUID,
        status: MessageStatus,
        content: str,
        failure_code: str | None,
        citations: Sequence[StoredCitation],
    ) -> None:
        """The shielded final save (F15). It must survive cancellation of the request task."""
        ...


# --- Usage and budget (COST-02 to COST-04, MON-02; ADR 0015) -------------------------------------


@dataclass(frozen=True)
class UsageEventRecord:
    """One row of ``ai_usage_events``. Never any text (MON-05, SEC-18)."""

    user_id: uuid.UUID | None
    identity_kind: str
    department_id: uuid.UUID | None
    message_id: uuid.UUID | None
    model: str
    tokens_in: int
    tokens_out: int
    reasoning_tokens: int
    cost_micro_usd: int
    outcome: UsageOutcome
    latency_ms: int
    first_token_ms: int | None


@dataclass(frozen=True)
class BudgetDecision:
    allowed: bool
    reason: Literal["ok", "budget"]
    reserved_micro_usd: int
    ceiling_micro_usd: int


class AiBudgetService(Protocol):
    """The dollar side of CHAT-19 (M4-04b implements it next to the question count).

    The reservation is atomic and made at the worst case before any provider call, then reconciled
    to the provider's reported usage. Reserved plus spent never exceeds the daily ceiling under
    parallel requests (M4-AC13)."""

    async def reserve_budget(
        self, session: AsyncSession, *, worst_case_micro_usd: int
    ) -> BudgetDecision: ...

    async def reconcile_budget(
        self, session: AsyncSession, *, reserved_micro_usd: int, actual_micro_usd: int
    ) -> None: ...

    async def refund_ai_question(
        self,
        session: AsyncSession,
        *,
        user_id: uuid.UUID,
        reserved_micro_usd: int,
    ) -> None:
        """Give back one counted question and the whole reservation. Called only for a failure
        before the first token (CHAT-19). After the first token nothing is refunded."""
        ...


# --- Stream admission (correction A, M4-AC36, ADR 0015) ------------------------------------------

AdmissionRefusal = Literal["user_busy", "global_busy"]


@dataclass(frozen=True)
class AdmissionResult:
    lease_id: uuid.UUID | None
    refusal: AdmissionRefusal | None

    @property
    def admitted(self) -> bool:
        return self.lease_id is not None


class StreamAdmission(Protocol):
    """Atomic admission control for chat streams.

    ``acquire`` either returns a lease or a refusal, and two simultaneous calls can never both pass
    the same limit. ``release`` is idempotent and is called from the shielded cleanup. A lease that
    nobody releases expires by itself (``KS_CHAT_MAX_STREAM_SECONDS`` plus the grace)."""

    async def acquire(self, session: AsyncSession, *, user_id: uuid.UUID) -> AdmissionResult: ...

    async def release(self, session: AsyncSession, *, lease_id: uuid.UUID) -> None: ...
