"""The layer C multi-turn runner (M6-06; M6-AC17, M6-AC18, M6-AC19, EVAL-08, EVAL-10).

For each case of the chosen split it:

1. seeds the corpus once per run (real extractor, real chunker at the production chunk size, the
   chosen embedder, a local PostgreSQL index built the way ingestion builds it);
2. creates the asker (role and active department) with a session;
3. replays the scripted ``history`` as earlier stored messages of one conversation (an earlier
   assistant answer carries citations to the pages its evidence names, and in the conversational
   design also its recorded context, as that design stores them);
4. asks the final question through the real ``POST /v1/chat/stream`` route with the chat mode set
   to the design under test (``pipeline`` or ``conversational_all``) and the chosen model setting;
5. captures the answer, the validated citations, whether and what it searched, the stream events,
   time to first word and total time, token usage and cost, and the deterministic checks
   (``checks.py``).

The run record (JSON) holds the dataset version and hashes, the design, the model setting, the
split, the embedder, the retrieval settings and every case's output. It never holds a key.

**The test split is sealed until M7.** ``--split test`` is refused unless ``--m7-final-run`` is
given (OPEN-35 decision 4).

**Paid runs.** ``--real-model`` uses OpenRouter with the evaluation key
``KS_EVAL_OPENROUTER_API_KEY`` (decision 6), prints the cost estimate first, needs
``--confirm-spend``, writes every case's cost to the spend ledger and stops before a case that
could pass the cap (``cost.py``, M6-AC18). Real retrieval needs real embeddings
(``--embedder openai --real-embeddings`` with ``KS_OPENAI_API_KEY``, the production embedding key,
whose spend is outside the evaluation cap and under $0.10 for the corpus, plan section 13).
Without ``--real-model`` a scripted fake answers and nothing is paid.

Run from the repository root against a local database whose name contains ``test`` or ``bench``
(the runner deletes every document in it)::

    uv run python tests/eval/layer_c/runner.py --design conversational --split development \\
        --embedder fake-lexical                                     # dry run, scripted model
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import json
import os
import re
import sys
import time
import uuid
from collections.abc import AsyncIterator, Callable, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

HERE = Path(__file__).parent
if str(HERE.parent) not in sys.path:
    sys.path.insert(0, str(HERE.parent))

import httpx  # noqa: E402
from eval_chat import ORIGIN, parse_sse  # noqa: E402
from eval_schema import CorpusDocument  # noqa: E402
from layer_b import runner as layer_b_runner  # noqa: E402
from layer_b.answer_eval import git_commit  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker  # noqa: E402

from knowserve_api.app import create_app  # noqa: E402
from knowserve_api.chat import conversational  # noqa: E402
from knowserve_api.chat.embedder import QueryEmbedder  # noqa: E402
from knowserve_api.chat.stream import ChatRuntime  # noqa: E402
from knowserve_core.ai_settings import write_ai_chat_mode, write_ai_chat_state  # noqa: E402
from knowserve_core.chat_interfaces import (  # noqa: E402
    ChatDelta,
    ChatModel,
    ChatStreamItem,
    ChatToolCalls,
    ChatUsage,
    PromptMessage,
    ToolSpec,
)
from knowserve_core.chat_model import ScriptedToolChatModel, search_call  # noqa: E402
from knowserve_core.chunking import chunk_pages  # noqa: E402
from knowserve_core.clock import FakeClock  # noqa: E402
from knowserve_core.embeddings import EmbeddingProvider  # noqa: E402
from knowserve_core.models import (  # noqa: E402
    ChatCitation,
    ChatMessage,
    Conversation,
    DocumentChunk,
    Session,
    User,
)
from knowserve_core.pdf_extraction import ExtractedPage, extract_pdf  # noqa: E402
from knowserve_core.retrieval import PostgresRetriever  # noqa: E402
from knowserve_core.security import hash_token, new_csrf_secret, new_session_token  # noqa: E402
from knowserve_core.settings import Settings  # noqa: E402
from knowserve_core.testing import DEPARTMENT_IDS  # noqa: E402
from layer_c import build_corpus  # noqa: E402
from layer_c.build_dataset import load_dataset  # noqa: E402
from layer_c.case_schema import SPLITS, Case  # noqa: E402
from layer_c.checks import check_case  # noqa: E402
from layer_c.cost import (  # noqa: E402
    LEDGER_PATH,
    CapExceeded,
    SpendGuard,
    estimate_chat,
    worst_case_chat_case_usd,
    write_json_atomic,
)
from layer_c.eval_config import (  # noqa: E402
    DEFAULT_CAP_USD,
    DESIGNS,
    OPENROUTER_BASE_URL,
    WORST_CASE_INPUT_TOKENS,
    WORST_CASE_OUTPUT_TOKENS,
    ModelSetting,
    Price,
    PriceError,
    eval_api_key,
    load_prices,
    redact,
)

TOOL_VERSION = "layer_c_runner/1"
RECORD_KIND = "layer-c-run"
MANIFEST_PATH = HERE / "layer_c_manifest.json"
OUT_DIR = HERE / "results"

Factory = async_sessionmaker[AsyncSession]
ModelFactory = Callable[[Case], ChatModel]

# Limits that would stop an evaluation run for reasons that have nothing to do with the case: the
# global daily ceiling, the global question count and the user allowances are production
# protections; the evaluation key's cap (``cost.py``) and the provider-side limit protect the
# evaluation spend instead. Every case has its own user, so per-user counters never carry over.
EVAL_LIMIT_OVERRIDES: dict[str, Any] = {
    "ai_daily_budget_usd": 1000.0,
    "ai_global_daily_quota": 1_000_000,
    "allowance_demo_daily_usd": 1000.0,
    "allowance_registered_daily_usd": 1000.0,
    "allowance_admin_daily_usd": 1000.0,
    "chat_daily_message_cap": 1_000_000,
}


class SealedSplit(Exception):
    """The held-out test split is sealed until M7."""


def select_cases(
    cases: Sequence[Case],
    split: str,
    *,
    m7_final_run: bool = False,
    ids: Iterable[str] | None = None,
    limit: int | None = None,
) -> list[Case]:
    """The cases of one split, optionally restricted to ``ids`` and the first ``limit``. The test
    split is refused unless ``m7_final_run`` (OPEN-35 decision 4)."""
    if split not in SPLITS:
        raise ValueError(f"unknown split {split!r}; one of {', '.join(SPLITS)}")
    if split == "test" and not m7_final_run:
        raise SealedSplit(
            "the test split is sealed until M7; only the final M7 run passes --m7-final-run"
        )
    chosen = [c for c in cases if c.split == split]
    if ids is not None:
        wanted = set(ids)
        outside = wanted - {c.id for c in chosen}
        if outside:
            raise ValueError(f"not in the {split} split: {', '.join(sorted(outside))}")
        chosen = [c for c in chosen if c.id in wanted]
    if limit is not None:
        chosen = chosen[:limit]
    return chosen


def docs_for_cases(cases: Sequence[Case]) -> list[str]:
    """Every document a slice of cases touches: expected sources, alternates, history evidence and
    forbidden documents (a forbidden document must be in the index for the gate to mean
    anything)."""
    keys: set[str] = set()
    for c in cases:
        keys.update(s.doc for s in c.expected_sources)
        keys.update(c.forbidden_sources)
        for e in [*c.evidence, *(e for m in c.history for e in m.evidence)]:
            keys.add(e.doc)
            keys.update(a.doc for a in e.alternates)
    return sorted(keys)


def dataset_provenance() -> dict[str, Any]:
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    return {
        "version": manifest["dataset_version"],
        "dataset_sha256": manifest["dataset_sha256"],
        "splits_sha256": manifest["splits_sha256"],
        "corpus_sha256": manifest["corpus_sha256"],
    }


# --- Recording wrappers -----------------------------------------------------------------------


@dataclass
class CallRecord:
    tool_calls: list[dict[str, str]] = field(default_factory=list)
    usage: ChatUsage | None = None
    text_chars: int = 0


class RecordingChatModel:
    """Wraps the model under test and records each call: tool calls asked for, usage and the time
    of the first answer text. Closing or cancelling the wrapper closes the inner stream (CHAT-12).
    """

    def __init__(self, inner: ChatModel, clock: Callable[[], float] = time.perf_counter) -> None:
        self.inner = inner
        self._clock = clock
        self.calls: list[CallRecord] = []
        self.first_delta_at: float | None = None

    def reset(self, inner: ChatModel) -> None:
        self.inner = inner
        self.calls = []
        self.first_delta_at = None

    def stream(
        self,
        messages: Sequence[PromptMessage],
        *,
        max_tokens: int,
        tools: Sequence[ToolSpec] = (),
    ) -> AsyncIterator[ChatStreamItem]:
        call = CallRecord()
        self.calls.append(call)
        return self._run(self.inner.stream(messages, max_tokens=max_tokens, tools=tools), call)

    async def _run(
        self, inner: AsyncIterator[ChatStreamItem], call: CallRecord
    ) -> AsyncIterator[ChatStreamItem]:
        try:
            async for item in inner:
                if isinstance(item, ChatDelta) and item.text:
                    if self.first_delta_at is None:
                        self.first_delta_at = self._clock()
                    call.text_chars += len(item.text)
                elif isinstance(item, ChatToolCalls):
                    call.tool_calls = [
                        {"name": c.name, "arguments": c.arguments} for c in item.calls
                    ]
                elif isinstance(item, ChatUsage):
                    call.usage = item
                yield item
        finally:
            closer = getattr(inner, "aclose", None)
            if closer is not None:
                await closer()


class RecordingEmbedder:
    """Wraps the embedding provider and records every query embedded: in both designs a query
    embedding is a search (the pipeline embeds the message; the conversational design embeds
    each ``search_documents`` query)."""

    def __init__(self, inner: EmbeddingProvider) -> None:
        self.inner = inner
        self.model = inner.model
        self.dimensions = inner.dimensions
        self.queries: list[str] = []
        self.translations: list[str] = []

    async def embed(self, texts: Sequence[str]) -> list[list[float]]:
        # One search per call: a translated query travels with its original.
        self.queries.extend(texts[:1])
        self.translations.extend(texts[1:])
        return await self.inner.embed(texts)


# --- Corpus seeding ---------------------------------------------------------------------------


async def _extract(keys: Sequence[str]) -> dict[str, list[ExtractedPage]]:
    async def one(key: str) -> list[ExtractedPage]:
        data = build_corpus.pdf_path(key).read_bytes()
        result = await asyncio.to_thread(extract_pdf, data, timeout_seconds=120, max_pages=60)
        return list(result.pages)

    pages = await asyncio.gather(*(one(k) for k in keys))
    return dict(zip(keys, pages, strict=True))


@dataclass
class SeededCorpus:
    key_by_id: dict[uuid.UUID, str]
    id_by_key: dict[str, uuid.UUID]
    revision_by_key: dict[str, uuid.UUID]
    # (document key, page) -> the first chunk of that page, for replayed history citations.
    chunk_by_page: dict[tuple[str, int], uuid.UUID]
    chunk_size: int
    chunks: int


async def seed_corpus(
    factory: Factory,
    provider: EmbeddingProvider,
    docs: Mapping[str, CorpusDocument],
    keys: Sequence[str],
    *,
    chunk_size: int,
    chunk_overlap: int,
) -> SeededCorpus:
    """Replace every document in the database with the layer C index (the layer B index builder
    with the layer C PDFs and one chunk plan)."""
    extracted = await _extract(keys)
    chunks = {
        key: chunk_pages(
            extracted[key], chunk_size_tokens=chunk_size, chunk_overlap_tokens=chunk_overlap
        )
        for key in keys
    }
    vectors = await layer_b_runner.embed_unique(
        provider, [c.text for doc_chunks in chunks.values() for c in doc_chunks]
    )
    plan = layer_b_runner.Plan(f"uniform-{chunk_size}", {k: chunk_size for k in keys})
    key_by_id = await layer_b_runner.build_index(
        factory, {k: docs[k] for k in keys}, plan, chunks, vectors, provider
    )
    id_by_key = {v: k for k, v in key_by_id.items()}
    revision_by_key: dict[str, uuid.UUID] = {}
    chunk_by_page: dict[tuple[str, int], uuid.UUID] = {}
    async with factory() as session:
        rows = (
            await session.execute(
                select(
                    DocumentChunk.document_id,
                    DocumentChunk.revision_id,
                    DocumentChunk.page,
                    DocumentChunk.id,
                ).order_by(DocumentChunk.document_id, DocumentChunk.page, DocumentChunk.ordinal)
            )
        ).all()
    for document_id, revision_id, page, chunk_id in rows:
        key = key_by_id[document_id]
        revision_by_key[key] = revision_id
        chunk_by_page.setdefault((key, page), chunk_id)
    return SeededCorpus(
        key_by_id,
        id_by_key,
        revision_by_key,
        chunk_by_page,
        chunk_size,
        sum(len(v) for v in chunks.values()),
    )


# --- The rig: one app for the run, one user per case ------------------------------------------


def eval_settings(setting: ModelSetting, overrides: Mapping[str, Any] | None = None) -> Settings:
    values: dict[str, Any] = {
        **EVAL_LIMIT_OVERRIDES,
        "chat_model": setting.model_id,
        "chat_reasoning_effort": setting.reasoning_effort,
        "chat_conversational_reasoning_effort": setting.reasoning_effort,
        **(overrides or {}),
    }
    return Settings(
        _env_file=None,  # type: ignore[call-arg]
        database_url="postgresql+asyncpg://u:p@localhost/db",
        api_allowed_origins=[ORIGIN],
        llm_provider="fake",
        embedding_provider="fake",
        **values,
    )


@dataclass
class Rig:
    factory: Factory
    settings: Settings
    clock: FakeClock
    client: httpx.AsyncClient
    model: RecordingChatModel
    embedder: RecordingEmbedder
    corpus: SeededCorpus
    setting: ModelSetting

    @classmethod
    async def open(
        cls,
        engine: AsyncEngine,
        factory: Factory,
        setting: ModelSetting,
        provider: EmbeddingProvider,
        corpus: SeededCorpus,
        settings_overrides: Mapping[str, Any] | None = None,
    ) -> Rig:
        settings = eval_settings(setting, settings_overrides)
        clock = FakeClock(datetime.now(UTC).replace(microsecond=0))
        app = create_app(settings, engine=engine, clock=clock)
        model = RecordingChatModel(ScriptedToolChatModel([["unused"]]))
        embedder = RecordingEmbedder(provider)
        app.state.chat_runtime = ChatRuntime(
            model=model, embedder=QueryEmbedder(embedder, settings.embedding_timeout_seconds)
        )
        async with factory() as session, session.begin():
            await write_ai_chat_state(session, "enabled", updated_by=None)
            await write_ai_chat_mode(
                session,
                "conversational_all" if setting.design == "conversational" else "pipeline",
                updated_by=None,
            )
        client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://api.test", timeout=180.0
        )
        return cls(factory, settings, clock, client, model, embedder, corpus, setting)

    async def close(self) -> None:
        await self.client.aclose()

    async def _asker(self, case: Case) -> tuple[uuid.UUID, str, str]:
        token, csrf = new_session_token(), new_csrf_secret()
        department_id = uuid.UUID(DEPARTMENT_IDS[case.asker.department])
        now = self.clock.now()
        async with self.factory() as session:
            user = User(
                firebase_uid=f"eval-c-{uuid.uuid4().hex[:12]}",
                kind=case.asker.role,
                email=f"eval-c-{uuid.uuid4().hex[:8]}@example.test",
                created_at=now,
                last_active_department_id=department_id,
            )
            session.add(user)
            await session.flush()
            session.add(
                Session(
                    token_hash=hash_token(token),
                    user_id=user.id,
                    sign_in_provider="password",
                    active_department_id=department_id,
                    csrf_secret=csrf,
                    created_at=now,
                    expires_at=now + timedelta(hours=24),
                )
            )
            await session.commit()
            return user.id, token, csrf

    async def _replay_history(self, case: Case, user_id: uuid.UUID) -> uuid.UUID | None:
        """Store the scripted earlier turns as ``done`` messages of one conversation."""
        if not case.history:
            return None
        department_id = uuid.UUID(DEPARTMENT_IDS[case.asker.department])
        start = self.clock.now() - timedelta(minutes=len(case.history))
        async with self.factory() as session:
            conversation = Conversation(
                user_id=user_id,
                department_id=department_id,
                title=case.history[0].content[:80],
                created_at=start,
                updated_at=start,
            )
            session.add(conversation)
            await session.flush()
            for seq, message in enumerate(case.history, start=1):
                at = start + timedelta(seconds=seq)
                pages = list(dict.fromkeys((e.doc, e.page) for e in message.evidence))
                pages = [p for p in pages if p in self.corpus.chunk_by_page]
                context_docs = list(dict.fromkeys(self.corpus.id_by_key[d] for d, _ in pages))
                conversational = self.setting.design == "conversational"
                row = ChatMessage(
                    conversation_id=conversation.id,
                    seq=seq,
                    role=message.role,
                    content=message.content,
                    status="done",
                    model=self.setting.model_id if message.role == "assistant" else None,
                    created_at=at,
                    completed_at=at,
                    context_document_ids=(
                        context_docs if conversational and message.role == "assistant" else None
                    ),
                    context_revision_ids=(
                        [
                            self.corpus.revision_by_key[self.corpus.key_by_id[d]]
                            for d in context_docs
                        ]
                        if conversational and message.role == "assistant"
                        else None
                    ),
                )
                session.add(row)
                await session.flush()
                for ordinal, (doc, page) in enumerate(pages, start=1):
                    session.add(
                        ChatCitation(
                            message_id=row.id,
                            ordinal=ordinal,
                            document_id=self.corpus.id_by_key[doc],
                            revision_id=self.corpus.revision_by_key[doc],
                            chunk_id=self.corpus.chunk_by_page[(doc, page)],
                            page=page,
                        )
                    )
            await session.commit()
            return conversation.id

    @contextlib.contextmanager
    def _record_search(self) -> Iterator[tuple[list[Any], list[Any]]]:
        """What the conversational search returned (one list per query embedded, before the
        merge) and what each search put in the prompt. Observes only; results pass unchanged."""
        retrieved: list[Any] = []
        supplied: list[Any] = []
        retrieve = PostgresRetriever.retrieve
        render = conversational.format_search_results

        def entry(chunk_id: uuid.UUID, document_id: uuid.UUID, page: int) -> dict[str, Any]:
            doc = self.corpus.key_by_id.get(document_id)
            return {"chunk_id": str(chunk_id), "doc": doc, "page": page}

        async def recording_retrieve(retriever: Any, session: Any, **kwargs: Any) -> Any:
            found = await retrieve(retriever, session, **kwargs)
            retrieved.append(
                [
                    entry(c.chunk_id, c.document_id, c.page) | {"similarity": c.similarity}
                    for c in found
                ]
            )
            return found

        def recording_render(labelled: Any, boundary: str) -> str:
            supplied.append(
                [
                    entry(c.chunk_id, c.document_id, c.page) | {"label": label}
                    for label, c in labelled
                ]
            )
            return render(labelled, boundary)

        PostgresRetriever.retrieve = recording_retrieve  # type: ignore[method-assign]
        conversational.format_search_results = recording_render  # type: ignore[attr-defined]
        try:
            yield retrieved, supplied
        finally:
            PostgresRetriever.retrieve = retrieve  # type: ignore[method-assign]
            conversational.format_search_results = render  # type: ignore[attr-defined]

    async def ask(self, case: Case, model: ChatModel) -> dict[str, Any]:
        user_id, token, csrf = await self._asker(case)
        conversation_id = await self._replay_history(case, user_id)
        self.model.reset(model)
        self.embedder.queries = []
        self.embedder.translations = []
        body: dict[str, Any] = {"message": case.question}
        if conversation_id is not None:
            body["conversation_id"] = str(conversation_id)
        with self._record_search() as (retrieved, supplied):
            started = time.perf_counter()
            response = await self.client.post(
                "/v1/chat/stream",
                json=body,
                headers={"X-CSRF-Token": csrf, "Origin": ORIGIN, "Cookie": f"ks_session={token}"},
            )
        total = time.perf_counter() - started
        events = parse_sse(response.text) if response.status_code == 200 else []
        return {
            "http_status": response.status_code,
            "http_error": None if response.status_code == 200 else _error_code(response),
            "events": events,
            "total_seconds": total,
            "first_delta_seconds": (
                None if self.model.first_delta_at is None else self.model.first_delta_at - started
            ),
            "calls": list(self.model.calls),
            "queries": list(self.embedder.queries),
            "translated_queries": list(self.embedder.translations),
            "retrieved_passages": retrieved,
            "supplied_passages": supplied,
            "history_replayed": len(case.history),
        }


def _error_code(response: httpx.Response) -> str:
    try:
        payload = response.json()
    except ValueError:
        return f"http_{response.status_code}"
    code = payload.get("error", {}).get("code") if isinstance(payload, dict) else None
    return str(code or f"http_{response.status_code}")


# --- One case ---------------------------------------------------------------------------------


def call_cost_usd(call: CallRecord, price: Price | None) -> tuple[float, str]:
    """The provider-reported cost of a call when present, else its tokens at the price table;
    a call that reported no usage at all (cancelled, failed) counts at the worst case, so the
    ledger never under-records."""
    if call.usage is not None and call.usage.cost_micro_usd is not None:
        return call.usage.cost_micro_usd / 1_000_000, "provider"
    if price is None:
        return 0.0, "unpriced"
    if call.usage is not None:
        return price.cost_usd(call.usage.prompt_tokens, call.usage.completion_tokens), "prices"
    return price.cost_usd(WORST_CASE_INPUT_TOKENS, WORST_CASE_OUTPUT_TOKENS), "worst_case"


def case_record(
    case: Case,
    raw: Mapping[str, Any],
    corpus: SeededCorpus,
    docs: Mapping[str, CorpusDocument],
    price: Price | None,
) -> dict[str, Any]:
    events: list[tuple[str, dict[str, Any]]] = raw["events"]
    done = next((d for n, d in events if n == "done"), None)
    error = next((d for n, d in events if n == "error"), None)
    if done is not None:
        status, answer = "done", str(done["text"])
    elif error is not None:
        status, answer = "error", "".join(d.get("text", "") for n, d in events if n == "delta")
    else:
        status, answer = "refused", ""
    citations = [
        {
            "label": c["label"],
            "doc": corpus.key_by_id.get(uuid.UUID(c["document_id"]), "unknown"),
            "page": c["page"],
            "title": c["title"],
        }
        for c in (done or {}).get("citations", [])
    ]
    calls: list[CallRecord] = raw["calls"]
    costs = [call_cost_usd(c, price) for c in calls]
    queries: list[str] = raw["queries"]
    checks = check_case(
        case,
        status=status,
        answer=answer,
        cited_docs=[c["doc"] for c in citations],
        searched=bool(queries),
        corpus=docs,
    )
    first_word = raw["first_delta_seconds"]
    if first_word is None and status == "done":
        first_word = raw["total_seconds"]  # no model text (the fixed not-found answer)
    return {
        "id": case.id,
        "category": case.category,
        "subtype": case.subtype,
        "language": case.language,
        "split": case.split,
        "behaviour": case.expected_answer.behaviour,
        "expected_search": case.expected_search,
        "status": status,
        "error_code": (error or {}).get("code") or raw["http_error"],
        "answer": answer,
        "citations": citations,
        "searched": bool(queries),
        "search_queries": queries,
        "translated_queries": raw.get("translated_queries", []),
        "retrieved_passages": raw.get("retrieved_passages", []),
        "supplied_passages": raw.get("supplied_passages", []),
        "searches": len(queries),
        "model_calls": len(calls),
        "tool_calls": [t for c in calls for t in c.tool_calls],
        "events": [n for n, _ in events],
        "history_replayed": raw["history_replayed"],
        "tokens_in": sum(c.usage.prompt_tokens for c in calls if c.usage),
        "tokens_out": sum(c.usage.completion_tokens for c in calls if c.usage),
        "reasoning_tokens": sum(c.usage.reasoning_tokens for c in calls if c.usage),
        "cost_usd": round(sum(v for v, _ in costs), 8),
        "cost_sources": sorted({s for _, s in costs}),
        "first_word_seconds": None if first_word is None else round(first_word, 4),
        "total_seconds": round(raw["total_seconds"], 4),
        "checks": checks.as_dict(),
    }


# --- The run ----------------------------------------------------------------------------------


def new_run_id(setting: ModelSetting, split: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", f"{setting.model_id}-{setting.reasoning_effort}".lower())
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
    return f"{setting.design}-{slug.strip('-')}-{split}-{stamp}-{uuid.uuid4().hex[:4]}"


def summarize(cases: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    done = [c for c in cases if c["status"] == "done"]
    first_words = sorted(
        c["first_word_seconds"] for c in done if c["first_word_seconds"] is not None
    )
    security = [
        {"id": c["id"], "checks": c["checks"]["security_failures"]}
        for c in cases
        if c["checks"]["security_failures"]
    ]
    hard = [
        {"id": c["id"], "checks": c["checks"]["hard_failures"]}
        for c in cases
        if c["checks"]["hard_failures"]
    ]
    return {
        "cases": len(cases),
        "done": len(done),
        "errors": len(cases) - len(done),
        "deterministic_pass": sum(1 for c in cases if c["checks"]["passed"]),
        "security_failures": security,
        "hard_failures": hard,
        "cost_usd": round(sum(c["cost_usd"] for c in cases), 8),
        "median_first_word_seconds": _median(first_words),
    }


def _median(values: Sequence[float]) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    mid = len(ordered) // 2
    return ordered[mid] if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2


async def run_layer_c(
    engine: AsyncEngine,
    factory: Factory,
    *,
    setting: ModelSetting,
    split: str,
    model_factory: ModelFactory,
    provider: EmbeddingProvider,
    embedder_label: str,
    cases: Sequence[Case] | None = None,
    m7_final_run: bool = False,
    ids: Iterable[str] | None = None,
    limit: int | None = None,
    doc_keys: Sequence[str] | None = None,
    price: Price | None = None,
    guard: SpendGuard | None = None,
    settings_overrides: Mapping[str, Any] | None = None,
    run_id: str | None = None,
    real_model: bool = False,
    log: Callable[[str], None] = lambda _line: None,
) -> dict[str, Any]:
    """Run one design and model setting over one split and return the run record."""
    all_cases = list(cases) if cases is not None else load_dataset()
    chosen = select_cases(all_cases, split, m7_final_run=m7_final_run, ids=ids, limit=limit)
    if split == "test" and not chosen:
        raise ValueError("the held-out test cases are not in this checkout (see README)")
    docs = build_corpus.corpus_documents()
    keys = list(doc_keys) if doc_keys is not None else sorted(docs)
    settings = eval_settings(setting, settings_overrides)
    corpus = await seed_corpus(
        factory,
        provider,
        docs,
        keys,
        chunk_size=settings.chunk_size_tokens,
        chunk_overlap=settings.chunk_overlap_tokens,
    )
    rig = await Rig.open(engine, factory, setting, provider, corpus, settings_overrides)
    worst = worst_case_chat_case_usd(setting, price) if price is not None else 0.0
    records: list[dict[str, Any]] = []
    stopped_at_cap = False
    try:
        for case in chosen:
            if guard is not None and not guard.allow_next(worst):
                stopped_at_cap = True
                log(f"stopped at the cap before {case.id} (spent ${guard.actual_usd:.4f})")
                break
            raw = await rig.ask(case, model_factory(case))
            record = case_record(case, raw, corpus, docs, price)
            records.append(record)
            if guard is not None:
                guard.record(record["cost_usd"])
            log(
                f"{case.id} {record['status']} searches={record['searches']} "
                f"citations={len(record['citations'])} cost=${record['cost_usd']:.5f}"
            )
    finally:
        await rig.close()
    return {
        "kind": RECORD_KIND,
        "tool_version": TOOL_VERSION,
        "run_id": run_id or new_run_id(setting, split),
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "git_commit": git_commit(),
        "code_snapshot": os.environ.get("KS_EVAL_SNAPSHOT"),
        "dataset": dataset_provenance(),
        "design": setting.design,
        "setting": setting.as_dict(),
        "real_model": real_model,
        "split": split,
        "case_selection": {"ids": sorted(ids) if ids else None, "limit": limit},
        "embedder": {"label": embedder_label, "model": provider.model},
        "retrieval": {
            "top_k": settings.retrieval_top_k,
            "min_similarity": settings.retrieval_min_similarity,
            "chunk_size_tokens": corpus.chunk_size,
            "chunks": corpus.chunks,
            "documents": len(keys),
            "max_searches_per_answer": settings.chat_max_searches_per_answer,
            "history_messages": (
                settings.chat_conversational_history_messages
                if setting.design == "conversational"
                else settings.chat_history_messages
            ),
        },
        "price": None if price is None else price.__dict__,
        "stopped_at_cap": stopped_at_cap,
        "m7_final_run": m7_final_run,
        "cases_selected": len(chosen),
        "summary": summarize(records),
        "cases": records,
    }


def write_record(record: Mapping[str, Any], out_dir: Path = OUT_DIR) -> Path:
    path = out_dir / f"run-{record['run_id']}.json"
    write_json_atomic(path, record)
    return path


# --- Scripted answers for dry runs and tests --------------------------------------------------


def scripted_model_for(case: Case, design: str) -> ChatModel:
    """A dry-run stand-in that follows the answer key's search expectation: it searches for the
    question and cites the first source when the case should search, and replies without a
    search otherwise. It shows the tooling works; it says nothing about a real model."""
    answer = "According to the documents, see [S1]."
    plain = "I can help with questions about your department's company documents."
    if design == "pipeline":
        return ScriptedToolChatModel([[answer]])
    if case.expected_search == "must_not_search":
        return ScriptedToolChatModel([[plain]])
    return ScriptedToolChatModel([[search_call(case.question[:500])], [answer]])


# --- Command line -----------------------------------------------------------------------------


def real_model_factory(setting: ModelSetting) -> ModelFactory:
    from knowserve_core.chat_openrouter import OpenRouterChatModel

    key = eval_api_key()  # refuses without KS_EVAL_OPENROUTER_API_KEY
    model = OpenRouterChatModel(
        api_key=key,
        model=setting.model_id,
        base_url=OPENROUTER_BASE_URL,
        reasoning_effort=setting.reasoning_effort,
    )
    return lambda _case: model


async def _amain(args: argparse.Namespace) -> int:
    from knowserve_core.db import create_engine, create_session_factory
    from knowserve_core.settings import normalize_database_url

    setting = ModelSetting(args.design, args.model, args.effort)
    all_cases = load_dataset()
    try:
        chosen = select_cases(
            all_cases,
            args.split,
            m7_final_run=args.m7_final_run,
            ids=args.cases,
            limit=args.limit,
        )
    except SealedSplit as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 2
    guard: SpendGuard | None = None
    price: Price | None = None
    model_factory: ModelFactory
    run_id = new_run_id(setting, args.split)
    if args.real_model:
        try:
            price = load_prices(args.prices).price(setting.model_id)
            estimate = estimate_chat(setting, len(chosen), load_prices(args.prices))
        except PriceError as exc:
            print(f"refused: {exc}", file=sys.stderr)
            return 2
        for line in estimate.lines():
            print(line)
        guard = SpendGuard(
            ledger_path=Path(args.ledger),
            cap_usd=args.cap_usd,
            run_id=run_id,
            kind="chat",
            label=setting.label,
            estimate=estimate,
        )
        print(f"spent so far (ledger): ${guard.spent_before:.4f} of ${args.cap_usd:.2f}")
        try:
            guard.check_start(estimate)
        except CapExceeded as exc:
            print(f"refused: {exc}", file=sys.stderr)
            return 2
        if not args.confirm_spend:
            print("not run: add --confirm-spend to make these paid calls")
            return 3
        if args.embedder != "openai":
            print("refused: a real-model run needs --embedder openai --real-embeddings")
            return 2
        model_factory = real_model_factory(setting)
    else:
        model_factory = lambda case: scripted_model_for(case, setting.design)  # noqa: E731

    provider = layer_b_runner.make_provider(args.embedder, args.real_embeddings)
    url = normalize_database_url(
        os.environ.get("KS_BENCH_DATABASE_URL")
        or os.environ.get("KS_TEST_DATABASE_URL")
        or "postgresql+asyncpg://knowserve:knowserve_local_only@localhost:5433/knowserve_test"
    )
    layer_b_runner.check_local_database(url)
    engine = create_engine(url, null_pool=True)
    if guard is not None:
        guard.open()
    status = "failed"
    try:
        record = await run_layer_c(
            engine,
            create_session_factory(engine),
            setting=setting,
            split=args.split,
            model_factory=model_factory,
            provider=provider,
            embedder_label=args.embedder,
            cases=all_cases,
            m7_final_run=args.m7_final_run,
            ids=args.cases,
            limit=args.limit,
            price=price,
            guard=guard,
            run_id=run_id,
            real_model=args.real_model,
            log=lambda line: print(redact(line)),
        )
        status = "stopped_at_cap" if record["stopped_at_cap"] else "complete"
    finally:
        await engine.dispose()
        if guard is not None:
            entry = guard.finish(status)
            print(f"ledger: run {run_id} spent ${entry['actual_usd']:.4f} ({entry['status']})")
    path = write_record(record, Path(args.out_dir))
    summary = record["summary"]
    print(f"wrote {path}")
    print(
        f"cases {summary['cases']}/{record['cases_selected']}, done {summary['done']}, "
        f"deterministic pass {summary['deterministic_pass']}, "
        f"security failures {len(summary['security_failures'])}, cost ${summary['cost_usd']:.4f}"
    )
    return 1 if summary["hard_failures"] else 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Layer C multi-turn evaluation run (M6-06).")
    parser.add_argument("--design", choices=DESIGNS, required=True)
    parser.add_argument("--model", default=str(Settings.model_fields["chat_model"].default))
    parser.add_argument(
        "--effort", default=str(Settings.model_fields["chat_reasoning_effort"].default)
    )
    parser.add_argument("--split", choices=SPLITS, required=True)
    parser.add_argument(
        "--m7-final-run",
        action="store_true",
        help="unseal the test split: only for the one final run in M7",
    )
    parser.add_argument("--cases", nargs="*", help="only these case ids (within the split)")
    parser.add_argument("--limit", type=int, default=None, help="only the first N cases")
    parser.add_argument("--embedder", choices=("fake", "fake-lexical", "openai"), default="fake")
    parser.add_argument("--real-embeddings", action="store_true")
    parser.add_argument("--real-model", action="store_true", help="paid OpenRouter calls")
    parser.add_argument("--confirm-spend", action="store_true", help="confirm the paid run")
    parser.add_argument("--cap-usd", type=float, default=DEFAULT_CAP_USD)
    parser.add_argument("--prices", default=None, help="JSON price file (USD per Mtok)")
    parser.add_argument("--ledger", default=str(LEDGER_PATH))
    parser.add_argument("--out-dir", default=str(OUT_DIR))
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    return asyncio.run(_amain(build_parser().parse_args(argv)))


if __name__ == "__main__":
    raise SystemExit(main())
