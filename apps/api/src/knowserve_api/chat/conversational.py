"""The conversational chat design (M6-03; M6 plan 7.2, M6-AC02 to AC10, OPEN-36).

The model sees the system rules, the recent conversation (questions and answers only) and the new
message, and is offered one tool, ``search_documents``. The loop: model call, optional tool call,
search, model call, with at most ``KS_CHAT_MAX_SEARCHES_PER_ANSWER`` searches. Everything the model
can touch stays on the server:

- A search runs the Authorized Retriever with the session's department and the configured
  ``top_k`` and threshold. The model supplies only the query text and, optionally, its translation
  (``parse_search_query``, ``parse_translated_query``). The translation adds at most two passages
  to the ``top_k``, so neither tool arguments nor message text can widen it (CHAT-04, CHAT-09).
- Search results are numbered sources (``S1``...) tied to chunk ids. Citations are validated
  against this turn's sources only and the documents still visible at the end (CHAT-11); no search
  means no citation.
- Every model call first reserves its worst case through the ``CostAllowanceService`` and settles
  to the real cost right after (M6-AC09). The first reservation is taken in ``admit``; a later
  refusal ends the turn before that call.
- Stop, the periodic revalidation of the gate and of the documents the turn retrieved, the 90 s
  deadline and the error events are the pipeline's (M6-AC10).

The SSE events are the pipeline's: ``searching`` once, first; ``generating`` once when the final
answer starts, with the number of sources the turn's searches returned (may be 0); then ``delta``
and one ``done`` or ``error`` (OPEN-36 point 6). Nothing streams before the final answer.

One terminal path, as in the pipeline: ``_ConversationalRun.finalize`` saves the message, settles
an open reservation, records one usage event for the whole turn and releases the lease, shielded
from cancellation. No prompt, query or answer text is logged (MON-05, SEC-18).
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
import uuid
from collections.abc import AsyncGenerator, Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from knowserve_api.chat.merge import merge_bilingual
from knowserve_core import allowance as allowance_module
from knowserve_core.ai_budget import PostgresAiBudget, estimate_cost_micro_usd
from knowserve_core.ai_settings import PostgresAiGate
from knowserve_core.chat_contract import (
    SEARCH_DOCUMENTS_TOOL,
    SSE_KEEPALIVE,
    DeltaEvent,
    DoneCitation,
    DoneEvent,
    GeneratingEvent,
    MessageStatus,
    SearchingEvent,
    StreamErrorCode,
    UsageOutcome,
    parse_search_query,
    parse_translated_query,
)
from knowserve_core.chat_interfaces import (
    AllowanceDecision,
    ChatDelta,
    ChatToolCalls,
    ChatUsage,
    CostAllowanceService,
    PromptMessage,
    RetrievedChunk,
    StoredCitation,
    ToolCallRequest,
    UsageEventRecord,
)
from knowserve_core.clock import Clock
from knowserve_core.retrieval import PostgresRetriever
from knowserve_core.settings import Settings
from knowserve_core.stream_admission import PostgresStreamAdmission

from .citations import validate_conversational_answer
from .prompt import (
    MALFORMED_SEARCH_TEXT,
    SEARCH_LIMIT_TEXT,
    UNKNOWN_TOOL_TEXT,
    IssuedSource,
    build_conversational_prompt,
    format_search_results,
    search_tool,
    select_history,
)
from .store import PostgresChatStore
from .stream import (
    _END,
    _MESSAGES,
    COALESCE_CHARS,
    COALESCE_SECONDS,
    Admitted,
    ChatRuntime,
    _error,
    _event,
    _log_model_timeout,
    _model_failure_code,
    _pump,
    _stop,
    _stop_requested,
    _wait,
    conversational_worst_case_micro_usd,
    visible_current_revisions,
    visible_ids,
)

logger = logging.getLogger("knowserve.chat.conversational")


@dataclass
class _Call:
    """One model call of the turn and its reservation."""

    reserved_micro_usd: int
    usage: ChatUsage | None = None
    produced: bool = False  # it sent text or asked for a tool
    text_then_tool: bool = False  # it wrote text and then asked for a tool
    settled: bool = False


@dataclass
class _ConversationalRun:
    admitted: Admitted
    settings: Settings
    clock: Clock
    factory: async_sessionmaker[AsyncSession]
    store: PostgresChatStore
    allowance: CostAllowanceService
    sources: list[IssuedSource] = field(default_factory=list)
    history_context: set[tuple[uuid.UUID, uuid.UUID]] = field(default_factory=set)
    history_documents: set[uuid.UUID] = field(default_factory=set)
    _labels: dict[uuid.UUID, str] = field(default_factory=dict)
    text: str = ""
    first_token_at: float | None = None
    current: _Call | None = None
    calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    reasoning_tokens: int = 0
    spent_micro_usd: int = 0
    any_usage: bool = False
    finalized: bool = False
    _lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    # One reservation or settlement at a time: a turn that is being closed waits for the one in
    # flight, so it never misses a hold and never releases one twice.
    _money: asyncio.Lock = field(default_factory=asyncio.Lock)

    # --- sources ----------------------------------------------------------------------------

    def issue(self, chunks: Sequence[RetrievedChunk]) -> list[tuple[str, RetrievedChunk]]:
        """Label this search's chunks. Labels continue across the turn's searches; a chunk a
        previous search already returned keeps its label."""
        labelled: list[tuple[str, RetrievedChunk]] = []
        for chunk in chunks:
            label = self._labels.get(chunk.chunk_id)
            if label is None:
                label = f"S{len(self.sources) + 1}"
                self._labels[chunk.chunk_id] = label
                self.sources.append(
                    IssuedSource(
                        label=label,
                        chunk_id=chunk.chunk_id,
                        document_id=chunk.document_id,
                        revision_id=chunk.revision_id,
                        page=chunk.page,
                        title=chunk.title,
                    )
                )
            labelled.append((label, chunk))
        return labelled

    @property
    def retrieved_documents(self) -> set[uuid.UUID]:
        return {s.document_id for s in self.sources}

    @property
    def documents_in_play(self) -> set[uuid.UUID]:
        """Every document in front of the model: this turn's searches and the reused history."""
        return self.retrieved_documents | self.history_documents

    def context(self) -> tuple[tuple[uuid.UUID, uuid.UUID], ...]:
        """Every (document, revision) pair in front of the model this turn: the history's
        lineage plus this turn's search results, sorted for a stable record (0009)."""
        pairs = set(self.history_context) | {(s.document_id, s.revision_id) for s in self.sources}
        return tuple(sorted(pairs, key=lambda p: (str(p[0]), str(p[1]))))

    # --- money ------------------------------------------------------------------------------

    def _cost_of(self, call: _Call) -> int:
        """What one call cost: the provider's figure, then the price keys. A call that produced
        output with no usage report keeps its worst case (ADR 0015); a call that produced nothing
        and reported nothing costs nothing."""
        usage = call.usage
        if usage is None:
            return call.reserved_micro_usd if call.produced else 0
        if usage.cost_micro_usd is not None:
            return usage.cost_micro_usd
        return estimate_cost_micro_usd(
            self.settings, tokens_in=usage.prompt_tokens, tokens_out=usage.completion_tokens
        )

    def _account(self, call: _Call) -> int:
        actual = self._cost_of(call)
        self.spent_micro_usd += actual
        if call.usage is not None:
            self.any_usage = True
            self.tokens_in += call.usage.prompt_tokens
            self.tokens_out += call.usage.completion_tokens
            self.reasoning_tokens += call.usage.reasoning_tokens
        return actual

    async def reserve_next(self) -> AllowanceDecision:
        """Reserve the next call and remember it, even if the caller is cancelled meanwhile."""
        return await asyncio.shield(asyncio.ensure_future(self._reserve_next()))

    async def _reserve_next(self) -> AllowanceDecision:
        async with self._money:
            async with self.factory() as session:
                decision = await self.allowance.reserve_call(
                    session,
                    user_id=self.admitted.identity.user_id,
                    kind=self.admitted.identity.kind,
                    worst_case_micro_usd=conversational_worst_case_micro_usd(self.settings),
                )
            if decision.allowed:
                self.current = _Call(reserved_micro_usd=decision.reserved_micro_usd)
            return decision

    async def settle_current(self) -> None:
        """Swap the open call's reservation for its real cost (M6-AC09). The call counts as
        settled only once the swap is saved, so a failed one is tried again at the end."""
        await asyncio.shield(asyncio.ensure_future(self._settle_current()))

    async def _settle_current(self) -> None:
        async with self._money:
            call = self.current
            if call is None or call.settled:
                return
            async with self.factory() as session:
                await self.allowance.settle_call(
                    session,
                    user_id=self.admitted.identity.user_id,
                    reserved_micro_usd=call.reserved_micro_usd,
                    actual_micro_usd=self._cost_of(call),
                )
            call.settled = True
            self._account(call)

    # --- the one terminal path --------------------------------------------------------------

    async def finalize(
        self,
        *,
        status: MessageStatus,
        outcome: UsageOutcome,
        content: str,
        failure_code: str | None = None,
        citations: tuple[StoredCitation, ...] = (),
        context: tuple[tuple[uuid.UUID, uuid.UUID], ...] | None = None,
    ) -> None:
        async with self._lock:
            if self.finalized:
                return
            self.finalized = True
        await asyncio.shield(
            asyncio.ensure_future(
                self._finalize(status, outcome, content, failure_code, citations, context)
            )
        )

    async def _finalize(
        self,
        status: MessageStatus,
        outcome: UsageOutcome,
        content: str,
        failure_code: str | None,
        citations: tuple[StoredCitation, ...],
        context: tuple[tuple[uuid.UUID, uuid.UUID], ...] | None = None,
    ) -> None:
        a = self.admitted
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
                    context=context,
                )
            except Exception as exc:
                logger.error("chat message save failed", extra={"error_class": type(exc).__name__})
            try:
                await self.settle_current()
            except Exception as exc:
                logger.error(
                    "chat budget settlement failed", extra={"error_class": type(exc).__name__}
                )
            try:
                await PostgresAiBudget(self.settings, self.clock).record_usage(
                    session,
                    UsageEventRecord(
                        user_id=a.identity.user_id,
                        identity_kind=a.identity.kind,
                        department_id=a.department_id,
                        message_id=a.message_id,
                        model=self.settings.chat_model,
                        tokens_in=self.tokens_in,
                        tokens_out=self.tokens_out,
                        reasoning_tokens=self.reasoning_tokens,
                        cost_micro_usd=self.spent_micro_usd,
                        outcome=outcome,
                        latency_ms=elapsed_ms,
                        first_token_ms=first_ms,
                    ),
                )
            except Exception as exc:
                logger.error("chat usage record failed", extra={"error_class": type(exc).__name__})
            try:
                await PostgresStreamAdmission(self.settings, self.clock).release(
                    session, lease_id=a.lease_id
                )
            except Exception as exc:
                logger.error("chat lease release failed", extra={"error_class": type(exc).__name__})


class _TurnFailed(Exception):
    """Ends the turn with one ``error`` event; ``message`` overrides the default text."""

    def __init__(self, code: StreamErrorCode, message: str | None = None) -> None:
        super().__init__(code)
        self.code: StreamErrorCode = code
        self.message: str = message or _MESSAGES[code]


class _Stopped(Exception):
    """The owner pressed Stop: saved as ``aborted``, no terminal event (CHAT-12)."""


def _limit_message(retry_after_seconds: int) -> str:
    return (
        "The daily AI limit was reached during this answer. "
        f"Try again in {max(1, retry_after_seconds)} seconds."
    )


async def run_conversational_stream(
    admitted: Admitted,
    *,
    settings: Settings,
    clock: Clock,
    factory: async_sessionmaker[AsyncSession],
    store: PostgresChatStore,
    runtime: ChatRuntime,
    now: Callable[[], float] = time.monotonic,
) -> AsyncGenerator[str, None]:
    a = admitted
    model = runtime.conversational_model or runtime.model
    allowance = allowance_module.get_cost_allowance_service(settings, clock)
    run = _ConversationalRun(a, settings, clock, factory, store, allowance)
    run.current = _Call(reserved_micro_usd=a.reserved_micro_usd)
    deadline = a.started + settings.chat_max_stream_seconds
    gate = PostgresAiGate(settings)
    tools = (search_tool(),)
    max_searches = settings.chat_max_searches_per_answer
    # Every search needs a call to ask for it and the answer needs one more; one extra call lets
    # the model answer after a refused search. A model that still asks for tools then fails.
    max_calls = max_searches + 2
    searches = 0
    pump: asyncio.Task[None] | None = None
    buffer = ""
    generating_sent = False

    async def search(query: str, translated: str | None) -> list[RetrievedChunk]:
        """The Authorized Retriever, scoped by the session only (CHAT-04, CHAT-09)."""

        async def work() -> list[RetrievedChunk]:
            queries = [query] if translated is None else [query, translated]
            vectors = await runtime.embedder.embed_many(queries)
            async with factory() as session:
                found = [
                    await PostgresRetriever().retrieve(
                        session,
                        department_id=a.department_id,
                        query_vector=vector,
                        embedding_model=runtime.embedder.model,
                        dimensions=runtime.embedder.dimensions,
                        top_k=settings.retrieval_top_k,
                        min_similarity=settings.retrieval_min_similarity,
                    )
                    for vector in vectors
                ]
            if translated is None:
                return found[0]
            return merge_bilingual(found[0], found[1])

        try:
            return await asyncio.wait_for(work(), max(0.01, deadline - now()))
        except TimeoutError:
            logger.warning("chat retrieval failed", extra={"error_class": "answer_timeout"})
            raise _TurnFailed("ANSWER_TIMEOUT") from None
        except Exception as exc:  # EmbeddingError and anything else the search can raise
            logger.warning("chat retrieval failed", extra={"error_class": type(exc).__name__})
            raise _TurnFailed("RETRIEVAL_FAILED") from None

    async def revalidate() -> None:
        """The gate, and the visibility of every document in front of the model: this turn's
        searches and the reused history (CHAT-13, CHAT-20)."""
        in_play = run.documents_in_play
        async with factory() as session:
            decision = await gate.check(session, a.identity)
            still = await visible_ids(session, a.department_id, in_play)
        if not decision.allowed:
            raise _TurnFailed("AI_UNAVAILABLE")
        if still != in_play:
            raise _TurnFailed("SOURCE_ACCESS_CHANGED")

    try:
        yield _event(
            "searching",
            SearchingEvent(conversation_id=a.conversation_id, message_id=a.message_id),
        )
        cited = {d for m in a.history for d in m.lineage_document_ids}
        async with factory() as session:
            current_for_history = await visible_current_revisions(session, a.department_id, cited)
        # The lineage of the history the model sees (OPEN-37 point 2): recorded with the answer
        # so a later turn drops it once any of these versions is revoked or replaced.
        reused = [
            m
            for m in select_history(
                a.history,
                limit=settings.chat_conversational_history_messages,
                visible_document_ids=set(current_for_history),
                current_revision_ids=set(current_for_history.values()),
            )
            if m.role == "assistant"
        ]
        run.history_context = {pair for m in reused for pair in m.lineage}
        # Watched while the answer streams, like the documents this turn retrieves (CHAT-13).
        run.history_documents = {d for m in reused for d in m.lineage_document_ids}
        messages, boundary = build_conversational_prompt(
            question=a.question,
            history=a.history,
            visible_document_ids=set(current_for_history),
            current_revision_ids=set(current_for_history.values()),
            history_messages=settings.chat_conversational_history_messages,
            max_searches=max_searches,
        )

        while True:
            # --- before every call: Stop, revalidation and the reservation -------------------
            if await _stop_requested(factory, store, a.message_id):
                raise _Stopped
            if run.calls > 0:
                await revalidate()
                decision = await run.reserve_next()
                if not decision.allowed:
                    logger.warning("chat call refused", extra={"reason": decision.reason})
                    if decision.reason == "budget":
                        raise _TurnFailed("AI_UNAVAILABLE")
                    raise _TurnFailed(
                        "AI_UNAVAILABLE", _limit_message(decision.retry_after_seconds)
                    )
            call = run.current
            assert call is not None
            call_start = now()
            first_output_limit = (
                a.started if run.calls == 0 else call_start
            ) + settings.chat_first_token_timeout_seconds
            run.calls += 1
            if now() >= deadline:
                _log_model_timeout("deadline")
                raise _TurnFailed("ANSWER_TIMEOUT")

            # --- one model call ----------------------------------------------------------------
            queue: asyncio.Queue[Any] = asyncio.Queue()
            pump = asyncio.ensure_future(
                _pump(
                    model.stream(messages, max_tokens=settings.chat_max_output_tokens, tools=tools),
                    queue,
                )
            )
            requested: tuple[ToolCallRequest, ...] = ()
            last_flush = now()
            last_sent = now()
            next_check = now() + settings.chat_revalidate_seconds
            next_stop_check = now() + settings.chat_stop_poll_seconds
            while True:
                current = now()
                if current >= deadline:
                    _log_model_timeout("deadline")
                    raise _TurnFailed("ANSWER_TIMEOUT")
                wake = min(
                    deadline,
                    next_check,
                    next_stop_check,
                    last_sent + settings.chat_keepalive_seconds,
                )
                if not call.produced:
                    wake = min(wake, first_output_limit)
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
                    raise _TurnFailed(_model_failure_code(item))
                if isinstance(item, ChatDelta) and item.text:
                    call.produced = True
                    if not run.text and not item.text.strip():
                        pass  # blank lines before a search or before the answer are not the answer
                    elif not generating_sent:
                        # The final answer starts: streaming begins here (plan 7.2).
                        generating_sent = True
                        yield _event("generating", GeneratingEvent(sources=len(run.sources)))
                    if run.text or item.text.strip():
                        if run.first_token_at is None:
                            run.first_token_at = current
                        run.text += item.text
                        buffer += item.text
                elif isinstance(item, ChatToolCalls):
                    call.produced = True
                    if run.text:
                        # The text was written before the model had what it asked for, so it
                        # must not be saved as an answer (CHAT-11). Fail once the call ends.
                        logger.warning("chat tool call after answer text")
                        call.text_then_tool = True
                    else:
                        requested = item.calls
                elif isinstance(item, ChatUsage):
                    call.usage = item

                if not call.produced and current >= first_output_limit:
                    _log_model_timeout("first_token")
                    raise _TurnFailed("ANSWER_TIMEOUT")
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
                        raise _Stopped
                if current >= next_check:
                    next_check = current + settings.chat_revalidate_seconds
                    await revalidate()

            await _stop(pump)
            pump = None
            await run.settle_current()

            if call.text_then_tool:
                raise _TurnFailed("GENERATION_FAILED")
            if run.text.strip():
                break  # the final answer
            if not requested:
                raise _TurnFailed("GENERATION_FAILED")  # neither text nor a tool call
            if run.calls >= max_calls:
                logger.warning("chat tool loop ended without an answer")
                raise _TurnFailed("GENERATION_FAILED")

            # --- the tool calls: at most ``max_searches`` searches in the turn ----------------
            messages.append(PromptMessage("assistant", "", tool_calls=requested))
            for tool_call in requested:
                if tool_call.name != SEARCH_DOCUMENTS_TOOL:
                    logger.warning("chat unknown tool ignored")
                    result = UNKNOWN_TOOL_TEXT
                else:
                    query = parse_search_query(tool_call.arguments)
                    if query is None:
                        logger.warning("chat malformed search ignored")
                        result = MALFORMED_SEARCH_TEXT
                    elif searches >= max_searches:
                        logger.info("chat search refused at the limit")
                        result = SEARCH_LIMIT_TEXT
                    else:
                        searches += 1
                        translated = parse_translated_query(tool_call.arguments, query)
                        chunks = await search(query, translated)
                        result = format_search_results(run.issue(chunks), boundary)
                messages.append(PromptMessage("tool", result, tool_call_id=tool_call.call_id))

        # --- the end: re-check access and validate the citations (CHAT-11, CHAT-13) -----------
        if buffer:
            yield _event("delta", DeltaEvent(text=buffer))
            buffer = ""
        in_play = run.documents_in_play
        async with factory() as session:
            still = await visible_ids(session, a.department_id, in_play)
        if still != in_play:
            raise _TurnFailed("SOURCE_ACCESS_CHANGED")
        validated = validate_conversational_answer(
            run.text, run.sources, still_visible_document_ids=still
        )
        citations = tuple(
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
            citations=citations,
            context=run.context(),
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
                usage_available=run.any_usage,
            ),
        )
    except _Stopped:
        await _stop(pump)
        await run.finalize(status="aborted", outcome="aborted", content=run.text)
    except _TurnFailed as failure:
        # Text not yet sent is dropped when a source was withdrawn (CHAT-13).
        if buffer and failure.code != "SOURCE_ACCESS_CHANGED":
            yield _event("delta", DeltaEvent(text=buffer))
            buffer = ""
        await _stop(pump)
        await run.finalize(
            status="failed", outcome="failed", content=run.text, failure_code=failure.code
        )
        yield _error(failure.code, failure.message)
    except Exception as exc:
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
            # Client gone: keep the partial text as ``aborted``, settled in a shielded task.
            await run.finalize(status="aborted", outcome="aborted", content=run.text)
