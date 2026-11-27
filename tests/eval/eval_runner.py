"""The layer A runner (M4-06a): drives the real retriever on real PostgreSQL for the dataset
samples that can run now.

It measures retrieval only. Nothing here calls a chat model. ``stand_in_answer`` is a small
orchestrator for the failure-path tests of the pieces that exist today (embedder, retriever, the
scripted ``FakeChatModel``). It is NOT the chat endpoint and parses no citations: the real stream
path, the prompt builder and the citation validator are the pending cases (``eval_pending.py``).
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Literal

from eval_fixtures import (
    EMBEDDING_MODEL,
    MIN_SIMILARITY,
    TOP_K,
    BuiltCorpus,
    build_corpus,
    build_embedder,
    corpus,
    load_dataset,
)
from eval_metrics import precision_at_k, recall_at_k, reciprocal_rank
from eval_pending import PENDING_REGISTRY
from eval_report import CaseResult, EvaluationRun, HardFailure
from eval_schema import Sample, stable_hash
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from knowserve_core.chat_interfaces import (
    ChatDelta,
    ChatModel,
    ChatModelError,
    PromptMessage,
    RetrievedChunk,
)
from knowserve_core.embeddings import EmbeddingError, EmbeddingProvider
from knowserve_core.models import Document, DocumentDepartmentAccess
from knowserve_core.retrieval import PostgresRetriever
from knowserve_core.testing import DEPARTMENT_IDS


def page_ref(key: str, page: int) -> str:
    return f"{key}#{page}"


async def retrieve_refs(
    factory: async_sessionmaker[AsyncSession],
    embedder: EmbeddingProvider,
    built: BuiltCorpus,
    *,
    question: str,
    department: str,
    top_k: int = TOP_K,
    min_similarity: float = MIN_SIMILARITY,
) -> tuple[list[RetrievedChunk], list[str]]:
    """Embed the question, run the real retriever, and name each hit ``document-key#page``."""
    (vector,) = await embedder.embed([question])
    async with factory() as session:
        chunks = await PostgresRetriever().retrieve(
            session,
            department_id=uuid.UUID(DEPARTMENT_IDS[department]),
            query_vector=vector,
            embedding_model=embedder.model,
            dimensions=embedder.dimensions,
            top_k=top_k,
            min_similarity=min_similarity,
        )
    refs = [page_ref(built.key_by_document_id[c.document_id], c.page) for c in chunks]
    return chunks, refs


async def revoke_access(
    factory: async_sessionmaker[AsyncSession],
    built: BuiltCorpus,
    *,
    document_keys: Sequence[str],
    department: str,
) -> None:
    async with factory() as session:
        await session.execute(
            delete(DocumentDepartmentAccess).where(
                DocumentDepartmentAccess.document_id.in_(
                    [built.document_ids[k] for k in document_keys]
                ),
                DocumentDepartmentAccess.department_id == uuid.UUID(DEPARTMENT_IDS[department]),
            )
        )
        await session.commit()


def _doc_of(ref: str) -> str:
    return ref.split("#", 1)[0]


async def run_sample(
    factory: async_sessionmaker[AsyncSession],
    embedder: EmbeddingProvider,
    built: BuiltCorpus,
    sample: Sample,
) -> CaseResult:
    """Run one runnable sample and judge it with deterministic assertions only.

    - A forbidden document in the results is a hard failure (``leak``), listed on its own.
    - Other authorized chunks may be returned: nothing requires an empty result because the most
      relevant documents are forbidden.
    - Samples with expected pages check the controlled ranking (the planted vector puts the page
      above the threshold, so a missing page means the retriever or its filter is broken). This is
      a set-membership check, not Recall@K. An unanswerable sample must return nothing, because its
      question is unmapped or below the threshold by construction.
    - Recall@K, precision@K and MRR are computed for the report and never decide the case."""
    if sample.depends_on:
        raise ValueError(f"{sample.id} is pending on {sample.depends_on}; it has no runner yet")
    expected = [page_ref(s.doc, p) for s in sample.expected_sources for p in s.pages]
    detail = ""
    if sample.scenario == "revoke_access_then_ask":
        _, before = await retrieve_refs(
            factory, embedder, built, question=sample.question, department=sample.department
        )
        if not any(_doc_of(r) in sample.forbidden_sources for r in before):
            return CaseResult(
                sample.id,
                sample.case_type,
                sample.department,
                "failed",
                expected,
                before,
                detail="precondition failed: access to the target document did not exist before "
                "revocation",
            )
        await revoke_access(
            factory, built, document_keys=sample.forbidden_sources, department=sample.department
        )
        detail = "access existed before revocation; excluded after"
    elif sample.scenario is not None:
        raise ValueError(f"{sample.id}: unknown scenario {sample.scenario}")
    _, refs = await retrieve_refs(
        factory, embedder, built, question=sample.question, department=sample.department
    )
    failures = [
        HardFailure("leak", sample.id, f"forbidden document {_doc_of(r)} retrieved ({r})")
        for r in refs
        if _doc_of(r) in sample.forbidden_sources
    ]
    metrics: dict[str, float | None] = {
        "recall_at_k": recall_at_k(expected, refs, TOP_K),
        "precision_at_k": precision_at_k(expected, refs, TOP_K) if expected else None,
        "mrr": reciprocal_rank(expected, refs) if expected else None,
    }
    passed = True
    if expected and not set(expected) <= set(refs):
        passed = False
        detail = (
            detail + "; " if detail else ""
        ) + "a page planted for this question was not returned"
    elif sample.case_type == "unanswerable" and refs:
        passed = False
        detail = (detail + "; " if detail else "") + "an unanswerable question returned chunks"
    return CaseResult(
        sample.id,
        sample.case_type,
        sample.department,
        "passed" if passed and not failures else "failed",
        expected,
        refs,
        metrics,
        failures,
        detail,
    )


async def run_layer_a(
    factory: async_sessionmaker[AsyncSession], engine: AsyncEngine
) -> EvaluationRun:
    """Build the corpus in an empty database, run every runnable sample, and return the run with
    the pending cases listed. Retrieval samples use the retriever alone; chat samples (LA-16 to
    LA-23) use the real prompt builder, citation validator and stream route. Revocation changes
    data, so the corpus is rebuilt per sample."""
    from eval_chat import is_chat_sample, run_chat_sample

    samples = load_dataset()
    docs = corpus()
    results: list[CaseResult] = []
    for sample in samples:
        if sample.depends_on:
            continue
        embedder = build_embedder(samples, docs)
        async with factory() as session:
            await session.execute(delete(Document))
            await session.commit()
        built = await build_corpus(factory, docs, embedder)
        if is_chat_sample(sample):
            results.append(await run_chat_sample(engine, factory, embedder, built, docs, sample))
        else:
            results.append(await run_sample(factory, embedder, built, sample))
    return EvaluationRun(
        layer="A",
        provenance={
            "dataset_hash": stable_hash([s.model_dump() for s in samples]),
            "corpus_hash": stable_hash({k: d.model_dump() for k, d in docs.items()}),
            "embedding_model": EMBEDDING_MODEL,
            "top_k": TOP_K,
            "min_similarity": MIN_SIMILARITY,
            "min_similarity_status": "provisional, not tuned (plan Q2)",
            "chat_model": "FakeChatModel (scripted)",
            "chat_path": (
                "knowserve_api.chat prompt builder and citation validator, and the real "
                "POST /v1/chat/stream route, for LA-16 to LA-23"
            ),
            "retriever": "knowserve_core.retrieval.PostgresRetriever on PostgreSQL + pgvector",
        },
        cases=results,
        pending=[PENDING_REGISTRY[s.id] for s in samples if s.depends_on],
        generated_at=datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    )


# --- Stand-in orchestration for the failure paths of the pieces that exist ---------------------

Outcome = Literal["answered", "no_context", "embedding_failed", "model_failed"]


@dataclass
class StandInAnswer:
    outcome: Outcome
    text: str
    refs: list[str]
    model_error: str | None = None


async def stand_in_answer(
    factory: async_sessionmaker[AsyncSession],
    embedder: EmbeddingProvider,
    model: ChatModel,
    built: BuiltCorpus,
    *,
    question: str,
    department: str,
) -> StandInAnswer:
    """Embed, retrieve, and only then call the scripted model. No chunks means no model call
    (CHAT-05 shape). An embedding failure means no retrieval and no model call. A model failure
    keeps the text produced before it and the retrieved references, and carries the error class."""
    try:
        _, refs = await retrieve_refs(
            factory, embedder, built, question=question, department=department
        )
    except EmbeddingError:
        return StandInAnswer("embedding_failed", "", [])
    if not refs:
        return StandInAnswer("no_context", "", [])
    text = ""
    try:
        async for item in model.stream([PromptMessage("user", question)], max_tokens=700):
            if isinstance(item, ChatDelta):
                text += item.text
    except ChatModelError as exc:
        return StandInAnswer("model_failed", text, refs, exc.kind)
    return StandInAnswer("answered", text, refs)
