"""The chat stream (M4-03c, CHAT-01 to CHAT-12, CHAT-19, plan 7.1 steps 6 to 12).

``admit`` runs before the response opens and raises the normal JSON errors: gate, atomic admission,
quota, budget and the two message writes. From the moment ``acquire`` returns, the 90 s cap is
measured from one monotonic timestamp (ADR 0015). ``run_stream`` is the event generator: it embeds,
retrieves, prompts, streams, revalidates every few seconds and validates the citations at the end.

One terminal path: every ending goes through ``_Run.finalize``, which saves the message, settles
the budget, records the usage event and releases the lease. It runs in a shielded task, so a client
that disconnects (Stop, a closed tab) still gets its partial text saved as ``aborted`` (F15). No
database transaction is open while the stream waits on the network, and no prompt or answer text is
ever logged (MON-05, SEC-18).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
import uuid
from collections.abc import AsyncGenerator, AsyncIterator, Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from knowserve_core import allowance as allowance_module
from knowserve_core.ai_budget import (
    PostgresAiBudget,
    estimate_cost_micro_usd,
    worst_case_micro_usd,
)
from knowserve_core.ai_settings import PostgresAiGate, read_ai_chat_mode
from knowserve_core.chat_contract import (
    SSE_KEEPALIVE,
    DeltaEvent,
    DoneCitation,
    DoneEvent,
    EffectiveChatMode,
    ErrorEvent,
    GeneratingEvent,
    MessageStatus,
    SearchingEvent,
    StreamErrorCode,
    UsageOutcome,
    ai_unavailable,
    chat_busy,
    conversation_not_found,
    effective_chat_mode,
    format_sse_event,
)
from knowserve_core.chat_interfaces import (
    AllowanceDecision,
    ChatDelta,
    ChatModel,
    ChatUsage,
    StoredCitation,
    UsageEventRecord,
)
from knowserve_core.clock import Clock
from knowserve_core.documents_access import visible_documents
from knowserve_core.identity import Identity
from knowserve_core.models import ChatCitation, ChatMessage, Conversation, Document
from knowserve_core.quotas import quota_error
from knowserve_core.quotas_pg import PostgresQuotaService
from knowserve_core.retrieval import PostgresRetriever
from knowserve_core.settings import Settings
from knowserve_core.stream_admission import PostgresStreamAdmission
from knowserve_core.web import AppError

from .citations import validate_answer
from .embedder import QueryEmbedder
from .prompt import HistoryMessage, IssuedSource, build_prompt, not_found_text
from .store import PostgresChatStore

logger = logging.getLogger("knowserve.chat.stream")


def _log_model_timeout(limit: str) -> None:
    """A model-phase ANSWER_TIMEOUT logs exactly like a provider failure, so the chat-failure alert
    (``knowserve_chat_model_failures``, backend/monitoring.md) also counts a hung provider. The
    filter matches this logger and the exact message; ``limit`` is ``first_token`` or ``deadline``.
    """
    logger.warning("chat model failed", extra={"error_class": "answer_timeout", "limit": limit})


# Deltas are sent at least this far apart, or sooner once this many characters are waiting.
COALESCE_SECONDS = 0.05
COALESCE_CHARS = 200

_END = object()


def _wants_hebrew(text: str) -> bool:
    return any("֐" <= ch <= "׿" for ch in text)


async def visible_ids(
    session: AsyncSession, department_id: uuid.UUID, candidates: set[uuid.UUID]
) -> set[uuid.UUID]:
    """Which of ``candidates`` the department can still see (the same predicate as retrieval)."""
    if not candidates:
        return set()
    statement = (
        visible_documents(department_id)
        .with_only_columns(Document.id, maintain_column_froms=True)
        .where(Document.id.in_(candidates))
    )
    return set((await session.scalars(statement)).all())


async def visible_current_revisions(
    session: AsyncSession, department_id: uuid.UUID, candidates: set[uuid.UUID]
) -> dict[uuid.UUID, uuid.UUID]:
    """For each of ``candidates`` the department can still see, its current revision id (the same
    predicate as retrieval). Used for the history filter (M5-AC14)."""
    if not candidates:
        return {}
    statement = (
        visible_documents(department_id)
        .with_only_columns(Document.id, Document.current_revision_id, maintain_column_froms=True)
        .where(Document.id.in_(candidates))
    )
    return {
        document_id: revision_id
        for document_id, revision_id in (await session.execute(statement)).all()
        if revision_id is not None
    }


async def load_history(
    session: AsyncSession,
    *,
    conversation_id: uuid.UUID,
    user_id: uuid.UUID,
    department_id: uuid.UUID,
    limit: int,
) -> list[HistoryMessage]:
    """The last ``limit`` stored ``done`` messages of this caller's own conversation, oldest first.
    An unknown, foreign or other-department id is the uniform 404."""
    owned = await session.scalar(
        select(Conversation.id).where(
            Conversation.id == conversation_id,
            Conversation.user_id == user_id,
            Conversation.department_id == department_id,
        )
    )
    if owned is None:
        raise conversation_not_found()
    if limit <= 0:
        return []
    rows = (
        await session.execute(
            select(
                ChatMessage.id,
                ChatMessage.role,
                ChatMessage.content,
                ChatMessage.context_document_ids,
                ChatMessage.context_revision_ids,
            )
            .where(ChatMessage.conversation_id == conversation_id, ChatMessage.status == "done")
            .order_by(ChatMessage.seq.desc())
            .limit(limit)
        )
    ).all()
    rows = list(reversed(rows))
    cited: dict[uuid.UUID, list[uuid.UUID]] = {}
    cited_revisions: dict[uuid.UUID, list[uuid.UUID]] = {}
    ids = [r[0] for r in rows if r[1] == "assistant"]
    if ids:
        for message_id, document_id, revision_id in (
            await session.execute(
                select(
                    ChatCitation.message_id, ChatCitation.document_id, ChatCitation.revision_id
                ).where(ChatCitation.message_id.in_(ids))
            )
        ).all():
            cited.setdefault(message_id, []).append(document_id)
            cited_revisions.setdefault(message_id, []).append(revision_id)
    return [
        HistoryMessage(
            role=role,
            content=content,
            cited_document_ids=tuple(cited.get(mid, ())),
            cited_revision_ids=tuple(cited_revisions.get(mid, ())),
            context_document_ids=None if ctx_docs is None else tuple(ctx_docs),
            context_revision_ids=None if ctx_revs is None else tuple(ctx_revs),
        )
        for mid, role, content, ctx_docs, ctx_revs in rows
    ]


@dataclass
class Admitted:
    """Everything the generator needs once the request is admitted."""

    identity: Identity
    department_id: uuid.UUID
    question: str
    history: list[HistoryMessage]
    conversation_id: uuid.UUID
    message_id: uuid.UUID
    lease_id: uuid.UUID
    started: float  # monotonic, taken right after admission returned (ADR 0015)
    # The pipeline: the one reservation of the answer. The conversational design: the reservation
    # of its first model call, taken through the allowance service (M6-AC09).
    reserved_micro_usd: int
    # Which design answers this message, read once in ``admit`` (M6-AC01, M6-AC02).
    mode: EffectiveChatMode = "pipeline"


@dataclass
class ChatRuntime:
    """The process-wide collaborators of the stream. Tests replace them on ``app.state``."""

    model: ChatModel
    embedder: QueryEmbedder
    # The conversational chat's own model client, with its own reasoning effort. ``None`` uses
    # ``model`` (tests and the evaluation, which run one design per process).
    conversational_model: ChatModel | None = None


async def admit(
    *,
    session: AsyncSession,
    settings: Settings,
    clock: Clock,
    store: PostgresChatStore,
    identity: Identity,
    question: str,
    conversation_id: uuid.UUID | None,
) -> Admitted:
    """Plan 7.1 steps 2 to 6, in the F3 order: conversation, gate, admission, quota, budget and the
    message writes. Raises the normal JSON error on any refusal and leaves nothing behind."""
    assert identity.active_department_id is not None
    department_id = identity.active_department_id
    # The mode is read once per message (M6-AC01): an answer already running keeps its design.
    # Anything unreadable is ``pipeline`` (OPEN-36 point 3).
    mode = effective_chat_mode((await read_ai_chat_mode(session)).mode, identity_kind=identity.kind)
    history: list[HistoryMessage] = []
    if conversation_id is not None:
        history = await load_history(
            session,
            conversation_id=conversation_id,
            user_id=identity.user_id,
            department_id=department_id,
            limit=(
                settings.chat_conversational_history_messages
                if mode == "conversational"
                else settings.chat_history_messages
            ),
        )
    decision = await PostgresAiGate(settings).check(session, identity)
    if not decision.allowed:
        raise ai_unavailable()

    # The history and gate reads are done. End that transaction so ``session`` hands its
    # connection back before acquire() takes one of its own for the lease: otherwise each chat
    # start holds two pool connections at once, the pattern that deadlocked the pool in the
    # M4-AC30 production run (2026-12-14). The quota, budget and message writes that follow take
    # a fresh connection.
    await session.commit()
    admission = PostgresStreamAdmission(settings, clock)
    result = await admission.acquire(session, user_id=identity.user_id)
    started = time.monotonic()
    if result.lease_id is None:
        raise chat_busy()
    lease_id = result.lease_id
    if mode == "conversational":
        return await _admit_conversational(
            session=session,
            settings=settings,
            clock=clock,
            store=store,
            identity=identity,
            question=question,
            conversation_id=conversation_id,
            history=history,
            admission=admission,
            lease_id=lease_id,
            started=started,
        )

    quota_spent = False
    reserved = 0
    budget = PostgresAiBudget(settings, clock)
    try:
        counted = await PostgresQuotaService(settings, clock).consume_ai_question(
            session, user_id=identity.user_id, kind=identity.kind
        )
        refusal = quota_error(counted)
        if refusal is not None:
            raise refusal
        quota_spent = True
        reservation = await budget.reserve_budget(
            session, worst_case_micro_usd=worst_case_micro_usd(settings)
        )
        if not reservation.allowed:
            raise ai_unavailable()
        reserved = reservation.reserved_micro_usd
        created_conversation, message_id = await store.create_exchange(
            session,
            user_id=identity.user_id,
            department_id=department_id,
            conversation_id=conversation_id,
            question=question,
            model=settings.chat_model,
        )
    except BaseException:
        # Nothing was streamed: give the question and the reservation back, free the slot.
        with contextlib.suppress(Exception):
            await asyncio.shield(
                _undo_admission(
                    session, budget, admission, identity, lease_id, quota_spent, reserved
                )
            )
        raise
    return Admitted(
        identity=identity,
        department_id=department_id,
        question=question,
        history=history,
        conversation_id=created_conversation,
        message_id=message_id,
        lease_id=lease_id,
        started=started,
        reserved_micro_usd=reserved,
    )


def conversational_worst_case_micro_usd(settings: Settings) -> int:
    """The worst case of one model call of the conversational design (OPEN-36 point 2): the
    configured input bound plus the output cap, priced like the pipeline's reservation."""
    return estimate_cost_micro_usd(
        settings,
        tokens_in=settings.chat_conversational_worst_case_input_tokens,
        tokens_out=settings.chat_max_output_tokens,
    )


def allowance_error(decision: AllowanceDecision) -> AppError | None:
    """A refused allowance decision as the client-visible error (M6-AC09, M6-AC11): the message
    cap and the user's allowance are 429 ``QUOTA_EXCEEDED`` with the retry time, the global
    ceiling is 503 ``AI_UNAVAILABLE`` as in the pipeline."""
    if decision.allowed:
        return None
    if decision.reason in ("message_cap", "user_allowance"):
        retry = max(1, decision.retry_after_seconds)
        what = "message limit" if decision.reason == "message_cap" else "usage allowance"
        return AppError(
            429,
            "QUOTA_EXCEEDED",
            f"Daily {what} reached. Try again in {retry} seconds.",
            headers={"Retry-After": str(retry)},
        )
    return ai_unavailable()


async def _admit_conversational(
    *,
    session: AsyncSession,
    settings: Settings,
    clock: Clock,
    store: PostgresChatStore,
    identity: Identity,
    question: str,
    conversation_id: uuid.UUID | None,
    history: list[HistoryMessage],
    admission: PostgresStreamAdmission,
    lease_id: uuid.UUID,
    started: float,
) -> Admitted:
    """The conversational admission (OPEN-36 points 1 and 2): the message cap instead of the
    question quota, then the reservation of the first model call against the user's allowance and
    the global ceiling. A refusal raises the normal JSON error before the stream opens."""
    assert identity.active_department_id is not None
    allowance = allowance_module.get_cost_allowance_service(settings, clock)
    reserved = 0
    try:
        admitted = await allowance.admit_message(
            session, user_id=identity.user_id, kind=identity.kind
        )
        refusal = allowance_error(admitted)
        if refusal is not None:
            raise refusal
        reservation = await allowance.reserve_call(
            session,
            user_id=identity.user_id,
            kind=identity.kind,
            worst_case_micro_usd=conversational_worst_case_micro_usd(settings),
        )
        refusal = allowance_error(reservation)
        if refusal is not None:
            raise refusal
        reserved = reservation.reserved_micro_usd
        created_conversation, message_id = await store.create_exchange(
            session,
            user_id=identity.user_id,
            department_id=identity.active_department_id,
            conversation_id=conversation_id,
            question=question,
            model=settings.chat_model,
        )
    except BaseException:
        # Nothing was streamed: give the reservation back and free the slot. The message counted
        # toward the daily cap stays counted (the interface has no refund for it).
        with contextlib.suppress(Exception):
            await asyncio.shield(
                _undo_conversational_admission(
                    session, allowance, admission, identity, lease_id, reserved
                )
            )
        raise
    return Admitted(
        identity=identity,
        department_id=identity.active_department_id,
        question=question,
        history=history,
        conversation_id=created_conversation,
        message_id=message_id,
        lease_id=lease_id,
        started=started,
        reserved_micro_usd=reserved,
        mode="conversational",
    )


async def _undo_conversational_admission(
    session: AsyncSession,
    allowance: Any,
    admission: PostgresStreamAdmission,
    identity: Identity,
    lease_id: uuid.UUID,
    reserved: int,
) -> None:
    try:
        if reserved:
            await allowance.settle_call(
                session, user_id=identity.user_id, reserved_micro_usd=reserved, actual_micro_usd=0
            )
    finally:
        await admission.release(session, lease_id=lease_id)


async def _undo_admission(
    session: AsyncSession,
    budget: PostgresAiBudget,
    admission: PostgresStreamAdmission,
    identity: Identity,
    lease_id: uuid.UUID,
    quota_spent: bool,
    reserved: int,
) -> None:
    try:
        if quota_spent:
            await budget.refund_ai_question(
                session, user_id=identity.user_id, reserved_micro_usd=reserved
            )
    finally:
        await admission.release(session, lease_id=lease_id)


@dataclass
class _Run:
    """State of one stream. ``finalize`` is the single terminal path."""

    admitted: Admitted
    settings: Settings
    clock: Clock
    factory: async_sessionmaker[AsyncSession]
    store: PostgresChatStore
    sources: tuple[IssuedSource, ...] = ()
    text: str = ""
    first_token_at: float | None = None
    usage: ChatUsage | None = None
    finalized: bool = False
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    async def finalize(
        self,
        *,
        status: MessageStatus,
        outcome: UsageOutcome,
        content: str,
        failure_code: str | None = None,
        citations: tuple[StoredCitation, ...] = (),
        settle_to_zero: bool = False,
    ) -> None:
        """Save the message, settle the budget, record usage and release the lease. Idempotent and
        shielded: a cancelled request still completes it."""
        async with self._lock:
            if self.finalized:
                return
            self.finalized = True
        await asyncio.shield(
            asyncio.ensure_future(
                self._finalize(status, outcome, content, failure_code, citations, settle_to_zero)
            )
        )

    async def _finalize(
        self,
        status: MessageStatus,
        outcome: UsageOutcome,
        content: str,
        failure_code: str | None,
        citations: tuple[StoredCitation, ...],
        settle_to_zero: bool,
    ) -> None:
        a = self.admitted
        budget = PostgresAiBudget(self.settings, self.clock)
        no_token = self.first_token_at is None
        refund = no_token and outcome in ("failed", "aborted")
        # A provider that billed without sending text still reported usage: the question is
        # refunded, but the reported cost stays in the daily budget (EX3 R2, ADR 0015).
        billed_without_text = refund and self.usage is not None
        elapsed_ms = int((time.monotonic() - a.started) * 1000)
        first_ms = (
            None if self.first_token_at is None else int((self.first_token_at - a.started) * 1000)
        )

        async with self.factory() as session:
            try:
                await self.store.finish_message(
                    session,
                    message_id=a.message_id,
                    status=status,
                    content=content,
                    failure_code=failure_code,
                    citations=citations,
                )
            except Exception as exc:
                # No traceback: a driver error can quote the answer text (MON-05, SEC-18).
                logger.error("chat message save failed", extra={"error_class": type(exc).__name__})
            try:
                if billed_without_text:
                    actual = self._actual_cost()
                    await budget.refund_ai_question(
                        session, user_id=a.identity.user_id, reserved_micro_usd=0
                    )
                    await budget.reconcile_budget(
                        session, reserved_micro_usd=a.reserved_micro_usd, actual_micro_usd=actual
                    )
                elif refund:
                    await budget.refund_ai_question(
                        session, user_id=a.identity.user_id, reserved_micro_usd=a.reserved_micro_usd
                    )
                    actual = 0
                elif settle_to_zero:
                    actual = 0
                    await budget.reconcile_budget(
                        session, reserved_micro_usd=a.reserved_micro_usd, actual_micro_usd=0
                    )
                else:
                    actual = self._actual_cost()
                    await budget.reconcile_budget(
                        session, reserved_micro_usd=a.reserved_micro_usd, actual_micro_usd=actual
                    )
            except Exception as exc:
                # No traceback: a driver error can quote the answer text (MON-05, SEC-18).
                logger.error(
                    "chat budget settlement failed", extra={"error_class": type(exc).__name__}
                )
                actual = 0
            try:
                usage = self.usage
                await budget.record_usage(
                    session,
                    UsageEventRecord(
                        user_id=a.identity.user_id,
                        identity_kind=a.identity.kind,
                        department_id=a.department_id,
                        message_id=a.message_id,
                        model=self.settings.chat_model,
                        tokens_in=usage.prompt_tokens if usage else 0,
                        tokens_out=usage.completion_tokens if usage else 0,
                        reasoning_tokens=usage.reasoning_tokens if usage else 0,
                        cost_micro_usd=actual,
                        outcome=outcome,
                        latency_ms=elapsed_ms,
                        first_token_ms=first_ms,
                    ),
                )
            except Exception as exc:
                # No traceback: a driver error can quote the answer text (MON-05, SEC-18).
                logger.error("chat usage record failed", extra={"error_class": type(exc).__name__})
            try:
                await PostgresStreamAdmission(self.settings, self.clock).release(
                    session, lease_id=a.lease_id
                )
            except Exception as exc:
                # No traceback: a driver error can quote the answer text (MON-05, SEC-18).
                logger.error("chat lease release failed", extra={"error_class": type(exc).__name__})

    def _actual_cost(self) -> int:
        """What the call cost. The provider's own figure first, then the price keys. Without any
        usage report the worst case stays reserved (conservative, ADR 0015)."""
        usage = self.usage
        if usage is None:
            return self.admitted.reserved_micro_usd
        if usage.cost_micro_usd is not None:
            return usage.cost_micro_usd
        return estimate_cost_micro_usd(
            self.settings, tokens_in=usage.prompt_tokens, tokens_out=usage.completion_tokens
        )


def _event(name: str, model: Any) -> str:
    return format_sse_event(name, model)  # type: ignore[arg-type]


def _error(code: StreamErrorCode, message: str) -> str:
    return _event("error", ErrorEvent(code=code, message=message))


_MESSAGES: dict[str, str] = {
    "GENERATION_FAILED": "The answer could not be completed. Please try again.",
    "ANSWER_TIMEOUT": "The answer took too long. Please try again.",
    "SOURCE_ACCESS_CHANGED": "A source is no longer available to you, so the answer was stopped.",
    "AI_UNAVAILABLE": "AI features are temporarily unavailable.",
    "RETRIEVAL_FAILED": "The documents could not be searched. Please try again.",
    "ANSWER_TRUNCATED": "The answer reached the length limit and is incomplete.",
}


def _model_failure_code(error: BaseException) -> StreamErrorCode:
    """An answer cut at the output limit gets its own code, so the user is told it is partial."""
    if getattr(error, "kind", None) == "provider_length_limit":
        return "ANSWER_TRUNCATED"
    return "GENERATION_FAILED"


async def _pump(iterator: AsyncIterator[Any], queue: asyncio.Queue[Any]) -> None:
    try:
        async for item in iterator:
            await queue.put(item)
        await queue.put(_END)
    except asyncio.CancelledError:
        raise
    except BaseException as exc:  # handed to the consumer, which maps it to an error event
        await queue.put(exc)
    finally:
        aclose = getattr(iterator, "aclose", None)
        if aclose is not None:
            with contextlib.suppress(Exception):
                await aclose()


def run_stream(
    admitted: Admitted,
    *,
    settings: Settings,
    clock: Clock,
    factory: async_sessionmaker[AsyncSession],
    store: PostgresChatStore,
    runtime: ChatRuntime,
    now: Callable[[], float] = time.monotonic,
) -> AsyncGenerator[str, None]:
    """The event generator of the design ``admit`` chose for this message (M6-AC02)."""
    if admitted.mode == "conversational":
        from .conversational import run_conversational_stream

        return run_conversational_stream(
            admitted,
            settings=settings,
            clock=clock,
            factory=factory,
            store=store,
            runtime=runtime,
            now=now,
        )
    return _run_pipeline_stream(
        admitted,
        settings=settings,
        clock=clock,
        factory=factory,
        store=store,
        runtime=runtime,
        now=now,
    )


async def _run_pipeline_stream(
    admitted: Admitted,
    *,
    settings: Settings,
    clock: Clock,
    factory: async_sessionmaker[AsyncSession],
    store: PostgresChatStore,
    runtime: ChatRuntime,
    now: Callable[[], float] = time.monotonic,
) -> AsyncGenerator[str, None]:
    run = _Run(admitted, settings, clock, factory, store)
    a = admitted
    deadline = a.started + settings.chat_max_stream_seconds
    first_token_limit = a.started + settings.chat_first_token_timeout_seconds
    gate = PostgresAiGate(settings)
    citations_for_final: tuple[StoredCitation, ...] = ()
    pump: asyncio.Task[None] | None = None
    try:
        yield _event(
            "searching",
            SearchingEvent(conversation_id=a.conversation_id, message_id=a.message_id),
        )

        # --- retrieval (plan 7.1 step 7) -------------------------------------------------------
        try:
            remaining = max(0.01, deadline - now())
            vector = await asyncio.wait_for(runtime.embedder.embed(a.question), remaining)
            async with factory() as session:
                chunks = await PostgresRetriever().retrieve(
                    session,
                    department_id=a.department_id,
                    query_vector=vector,
                    embedding_model=runtime.embedder.model,
                    dimensions=runtime.embedder.dimensions,
                    top_k=settings.retrieval_top_k,
                    min_similarity=settings.retrieval_min_similarity,
                )
        except TimeoutError:
            logger.warning("chat retrieval failed", extra={"error_class": "answer_timeout"})
            await run.finalize(
                status="failed",
                outcome="failed",
                content="",
                failure_code="ANSWER_TIMEOUT",
            )
            yield _error("ANSWER_TIMEOUT", _MESSAGES["ANSWER_TIMEOUT"])
            return
        except Exception as exc:  # EmbeddingError and anything else the search can raise
            logger.warning("chat retrieval failed", extra={"error_class": type(exc).__name__})
            await run.finalize(
                status="failed",
                outcome="failed",
                content="",
                failure_code="RETRIEVAL_FAILED",
            )
            yield _error("RETRIEVAL_FAILED", _MESSAGES["RETRIEVAL_FAILED"])
            return

        # --- nothing above the threshold: fixed text, no model call (step 8) -------------------
        if not chunks:
            text = not_found_text("he" if _wants_hebrew(a.question) else "en")
            await run.finalize(
                status="done", outcome="not_found", content=text, settle_to_zero=True
            )
            yield _event(
                "done",
                DoneEvent(message_id=a.message_id, text=text, citations=[], usage_available=False),
            )
            return

        # --- prompt and generation (step 9) ----------------------------------------------------
        cited_ids = {d for m in a.history for d in m.lineage_document_ids}
        async with factory() as session:
            current_for_history = await visible_current_revisions(
                session, a.department_id, cited_ids
            )
        built = build_prompt(
            question=a.question,
            chunks=chunks,
            history=a.history,
            visible_document_ids=set(current_for_history),
            current_revision_ids=set(current_for_history.values()),
            history_messages=settings.chat_history_messages,
        )
        run.sources = built.sources
        retrieved_docs = {s.document_id for s in built.sources}
        if await _stop_requested(factory, store, a.message_id):
            # Stop before the model call: no provider request at all (CHAT-12).
            await run.finalize(status="aborted", outcome="aborted", content="", failure_code=None)
            return
        yield _event("generating", GeneratingEvent(sources=len(built.sources)))

        queue: asyncio.Queue[Any] = asyncio.Queue()
        pump = asyncio.ensure_future(
            _pump(
                runtime.model.stream(built.messages, max_tokens=settings.chat_max_output_tokens),
                queue,
            )
        )
        buffer = ""
        last_flush = now()
        last_sent = now()
        next_check = now() + settings.chat_revalidate_seconds
        next_stop_check = now() + settings.chat_stop_poll_seconds
        stopped = False
        failure: tuple[StreamErrorCode, str] | None = None

        while True:
            current = now()
            if current >= deadline:
                _log_model_timeout("deadline")
                failure = ("ANSWER_TIMEOUT", "ANSWER_TIMEOUT")
                break
            wake = min(
                deadline,
                next_check,
                next_stop_check,
                last_sent + settings.chat_keepalive_seconds,
            )
            if run.first_token_at is None:
                wake = min(wake, first_token_limit)
            elif buffer:
                wake = min(wake, last_flush + COALESCE_SECONDS)
            try:
                item = await asyncio.wait_for(queue.get(), max(0.001, wake - current))
            except TimeoutError:
                item = None
            current = now()
            if item is _END:
                break
            if isinstance(item, BaseException):
                logger.warning(
                    "chat model failed",
                    extra={
                        "error_class": getattr(item, "kind", type(item).__name__),
                        "status": getattr(item, "status", None),
                    },
                )
                failure = (_model_failure_code(item), _model_failure_code(item))
                break
            if isinstance(item, ChatDelta):
                if run.first_token_at is None:
                    run.first_token_at = current
                run.text += item.text
                buffer += item.text
            elif isinstance(item, ChatUsage):
                run.usage = item

            if run.first_token_at is None and current >= first_token_limit:
                _log_model_timeout("first_token")
                failure = ("ANSWER_TIMEOUT", "ANSWER_TIMEOUT")
                break
            if buffer and (
                len(buffer) >= COALESCE_CHARS or current - last_flush >= COALESCE_SECONDS
            ):
                yield _event("delta", DeltaEvent(text=buffer))
                buffer, last_flush, last_sent = "", current, current
            elif item is None and current - last_sent >= settings.chat_keepalive_seconds:
                yield SSE_KEEPALIVE
                last_sent = current
            if current >= next_stop_check:
                next_stop_check = current + settings.chat_stop_poll_seconds
                if await _stop_requested(factory, store, a.message_id):
                    stopped = True
                    break
            if current >= next_check:
                next_check = current + settings.chat_revalidate_seconds
                async with factory() as session:
                    decision = await gate.check(session, a.identity)
                    still = await visible_ids(session, a.department_id, retrieved_docs)
                if not decision.allowed:
                    failure = ("AI_UNAVAILABLE", "AI_UNAVAILABLE")
                    break
                if still != retrieved_docs:
                    failure = ("SOURCE_ACCESS_CHANGED", "SOURCE_ACCESS_CHANGED")
                    break

        if stopped:
            # The owner pressed Stop (POST /v1/conversations/{id}/stop). In production the client's
            # disconnect never reaches this instance, so this is how the model call ends. Same
            # result as a disconnect: the provider request is cancelled and the partial text is
            # saved as ``aborted``. No terminal event: the client has already closed the stream.
            await _stop(pump)
            await run.finalize(
                status="aborted", outcome="aborted", content=run.text, failure_code=None
            )
            return

        if failure is None and not run.text.strip():
            failure = ("GENERATION_FAILED", "GENERATION_FAILED")

        if failure is not None:
            code, stored = failure
            if buffer:
                yield _event("delta", DeltaEvent(text=buffer))
                buffer = ""
            await _stop(pump)
            await run.finalize(
                status="failed",
                outcome="failed",
                content=run.text,
                failure_code=stored,
            )
            yield _error(code, _MESSAGES[code])  # type: ignore[arg-type]
            return

        # --- the end: validate the citations and re-check access (step 11) ---------------------
        if buffer:
            yield _event("delta", DeltaEvent(text=buffer))
        await _stop(pump)
        async with factory() as session:
            still = await visible_ids(session, a.department_id, retrieved_docs)
        if still != retrieved_docs:
            await run.finalize(
                status="failed",
                outcome="failed",
                content=run.text,
                failure_code="SOURCE_ACCESS_CHANGED",
            )
            yield _error("SOURCE_ACCESS_CHANGED", _MESSAGES["SOURCE_ACCESS_CHANGED"])
            return
        validated = validate_answer(run.text, built.sources, still_visible_document_ids=still)
        citations_for_final = tuple(
            StoredCitation(
                ordinal=int(c.label[1:]),
                document_id=c.document_id,
                revision_id=c.revision_id,
                chunk_id=c.chunk_id,
                page=c.page,
            )
            for c in validated.citations
        )
        await run.finalize(
            status="done",
            outcome="done",
            content=validated.text,
            citations=citations_for_final,
        )
        yield _event(
            "done",
            DoneEvent(
                message_id=a.message_id,
                text=validated.text,
                citations=[
                    DoneCitation(
                        label=c.label, document_id=c.document_id, page=c.page, title=c.title
                    )
                    for c in validated.citations
                ],
                usage_available=run.usage is not None,
            ),
        )
    except Exception as exc:
        # Anything unexpected (for example a database error during a re-check) still ends the
        # stream with exactly one terminal event and a ``failed`` message (M4-AC06). Cancellation
        # and generator close are BaseException and go to the ``aborted`` path below.
        logger.error("chat stream failed", extra={"error_class": type(exc).__name__})
        if not run.finalized:
            await _stop(pump)
            await run.finalize(
                status="failed",
                outcome="failed",
                content=run.text,
                failure_code="GENERATION_FAILED",
            )
            yield _error("GENERATION_FAILED", _MESSAGES["GENERATION_FAILED"])
    finally:
        if pump is not None and not pump.done():
            pump.cancel()
            with contextlib.suppress(BaseException):
                await asyncio.shield(_wait(pump))
        if not run.finalized:
            # Client gone (Stop, closed tab, dropped network): keep the partial text as
            # ``aborted`` and settle everything in a task a cancel cannot reach.
            await run.finalize(
                status="aborted",
                outcome="aborted",
                content=run.text,
                failure_code=None,
            )


async def _stop_requested(
    factory: async_sessionmaker[AsyncSession], store: PostgresChatStore, message_id: uuid.UUID
) -> bool:
    async with factory() as session:
        return await store.stop_requested(session, message_id)


async def _wait(task: asyncio.Task[Any]) -> None:
    with contextlib.suppress(BaseException):
        await task


async def _stop(task: asyncio.Task[Any] | None) -> None:
    """Cancel the provider call and wait until its request is closed."""
    if task is None or task.done():
        return
    task.cancel()
    await _wait(task)
