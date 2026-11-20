"""M4-02a tests: the authorized retriever against real pgvector (M4-AC01, AC02, AC03, F10).

Every forbidden chunk is the nearest neighbour of the query (similarity 1.0), so a retriever that
filters after ordering, or not at all, would return it. Permitted chunks sit lower.
"""

from __future__ import annotations

import logging
import math
import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from sqlalchemy import delete, text, update
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from knowserve_core.documents_access import visible_documents
from knowserve_core.ingestion_contract import EMBEDDING_DIMENSIONS, build_index_identity
from knowserve_core.models import (
    Document,
    DocumentChunk,
    DocumentDepartmentAccess,
    DocumentRevision,
)
from knowserve_core.retrieval import (
    PostgresRetriever,
    build_retrieval_statement,
    identity_pattern,
)
from knowserve_core.testing import DEPARTMENT_IDS, make_document

pytestmark = [pytest.mark.m4, pytest.mark.chat, pytest.mark.integration]

MODEL = "text-embedding-3-small"
FIN = uuid.UUID(DEPARTMENT_IDS["finance"])
HR = (
    uuid.UUID(DEPARTMENT_IDS["hr"])
    if "hr" in DEPARTMENT_IDS
    else uuid.UUID(DEPARTMENT_IDS["legal"])
)
QUERY = [1.0] + [0.0] * (EMBEDDING_DIMENSIONS - 1)


def vector(similarity: float) -> list[float]:
    """A unit vector whose cosine similarity to ``QUERY`` is ``similarity``."""
    rest = math.sqrt(max(0.0, 1.0 - similarity * similarity))
    return [similarity, rest] + [0.0] * (EMBEDDING_DIMENSIONS - 2)


async def add_chunk(
    session: AsyncSession,
    doc: Document,
    *,
    similarity: float,
    page: int = 1,
    chunk_text: str = "chunk",
    chunk_id: uuid.UUID | None = None,
    ordinal: int = 0,
    revision_id: uuid.UUID | None = None,
) -> DocumentChunk:
    if revision_id is None:
        await session.refresh(doc)  # the revision pointer was set with a core UPDATE
    chunk = DocumentChunk(
        id=chunk_id or uuid.uuid4(),
        document_id=doc.id,
        revision_id=revision_id or doc.current_revision_id,
        page=page,
        ordinal=ordinal,
        text=chunk_text,
        token_count=10,
        embedding=vector(similarity),
    )
    session.add(chunk)
    await session.flush()
    return chunk


async def set_identity(
    session: AsyncSession,
    doc: Document,
    *,
    model: str | None = MODEL,
    identity: str | None = None,
    revision_id: uuid.UUID | None = None,
    use_default_identity: bool = True,
) -> None:
    value = identity
    if value is None and use_default_identity and model is not None:
        value = build_index_identity(model, EMBEDDING_DIMENSIONS, 512, 64)
    await session.execute(
        update(DocumentRevision)
        .where(DocumentRevision.id == (revision_id or doc.current_revision_id))
        .values(embedding_model=model, index_identity=value)
    )


async def indexed_document(
    session: AsyncSession,
    *,
    owner: str = "finance",
    allowed: tuple[str, ...] = ("finance",),
    status: str | None = "ready",
    deleted: bool = False,
    similarity: float = 0.9,
    title: str = "Doc",
    model: str | None = MODEL,
    identity: str | None = None,
    use_default_identity: bool = True,
) -> Document:
    doc = await make_document(
        session, owner=owner, allowed=allowed, status=status, deleted=deleted, title=title
    )
    await add_chunk(session, doc, similarity=similarity, chunk_text=title)
    await set_identity(
        session,
        doc,
        model=model,
        identity=identity,
        use_default_identity=use_default_identity,
    )
    return doc


async def retrieve(
    factory: async_sessionmaker[AsyncSession],
    *,
    department_id: uuid.UUID = FIN,
    top_k: int = 5,
    min_similarity: float = 0.30,
    model: str = MODEL,
    dimensions: int = EMBEDDING_DIMENSIONS,
) -> list[Any]:
    async with factory() as session:
        return await PostgresRetriever().retrieve(
            session,
            department_id=department_id,
            query_vector=QUERY,
            embedding_model=model,
            dimensions=dimensions,
            top_k=top_k,
            min_similarity=min_similarity,
        )


async def test_m4_ac01_the_retriever_returns_only_permitted_chunks_and_fills_top_k(
    engine: AsyncEngine, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with session_factory() as session:
        # Permitted: eight ready documents the finance department may see.
        permitted = [
            await indexed_document(session, title=f"ok-{i}", similarity=0.9 - i * 0.05)
            for i in range(8)
        ]
        # Forbidden, each the nearest neighbour of the query.
        await indexed_document(session, title="queued", status="queued", similarity=1.0)
        await indexed_document(session, title="processing", status="processing", similarity=1.0)
        await indexed_document(session, title="failed", status="failed", similarity=1.0)
        await indexed_document(session, title="deleted", deleted=True, similarity=1.0)
        await indexed_document(
            session, title="other-dept", owner="legal", allowed=("legal",), similarity=1.0
        )
        no_revision = await make_document(session, status=None, title="no-revision")
        assert no_revision.current_revision_id is None
        # An old revision of a ready document: it holds a near-perfect chunk but is not current.
        old = await indexed_document(session, title="current", similarity=0.5)
        old_revision = DocumentRevision(
            id=uuid.uuid4(),
            document_id=old.id,
            storage_key="old.pdf",
            status="ready",
            page_count=1,
            ready_at=datetime.now(UTC),
            size_bytes=1,
            content_type="application/pdf",
            embedding_model=MODEL,
            index_identity=build_index_identity(MODEL, EMBEDDING_DIMENSIONS, 512, 64),
        )
        session.add(old_revision)
        await session.flush()
        await add_chunk(
            session, old, similarity=1.0, chunk_text="old-revision", revision_id=old_revision.id
        )
        # A candidate (queued) revision of a ready document, not promoted yet.
        candidate = DocumentRevision(
            id=uuid.uuid4(),
            document_id=old.id,
            storage_key="cand.pdf",
            status="queued",
            size_bytes=1,
            content_type="application/pdf",
            embedding_model=MODEL,
            index_identity=build_index_identity(MODEL, EMBEDDING_DIMENSIONS, 512, 64),
        )
        session.add(candidate)
        await session.flush()
        await add_chunk(
            session, old, similarity=1.0, chunk_text="candidate", revision_id=candidate.id
        )
        await session.commit()
    results = await retrieve(session_factory)
    titles = [r.text for r in results]
    assert len(results) == 5, titles  # filled to top_k from permitted chunks
    assert set(titles) <= {f"ok-{i}" for i in range(8)} | {"current"}
    assert titles[:5] == ["ok-0", "ok-1", "ok-2", "ok-3", "ok-4"]
    assert len(permitted) == 8


async def test_m4_ac01_the_same_data_gives_another_department_only_its_own_documents(
    engine: AsyncEngine, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with session_factory() as session:
        await indexed_document(session, title="fin-only", allowed=("finance",), similarity=0.95)
        await indexed_document(
            session, title="legal-only", owner="legal", allowed=("legal",), similarity=0.9
        )
        await indexed_document(
            session, title="shared", allowed=("finance", "legal"), similarity=0.8
        )
        await session.commit()
    finance = [r.text for r in await retrieve(session_factory, department_id=FIN)]
    legal = [
        r.text
        for r in await retrieve(session_factory, department_id=uuid.UUID(DEPARTMENT_IDS["legal"]))
    ]
    assert finance == ["fin-only", "shared"]
    assert legal == ["legal-only", "shared"]
    assert await retrieve(session_factory, department_id=uuid.uuid4()) == []


async def test_m4_ac15_access_revoked_after_ingestion_removes_the_chunk_from_the_next_query(
    engine: AsyncEngine, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with session_factory() as session:
        doc = await indexed_document(session, title="revocable", similarity=0.9)
        await session.commit()
    assert [r.text for r in await retrieve(session_factory)] == ["revocable"]
    async with session_factory() as session:
        await session.execute(
            delete(DocumentDepartmentAccess).where(DocumentDepartmentAccess.document_id == doc.id)
        )
        await session.commit()
    assert await retrieve(session_factory) == []
    async with session_factory() as session:
        session.add(DocumentDepartmentAccess(document_id=doc.id, department_id=FIN))
        await session.execute(
            update(Document).where(Document.id == doc.id).values(deleted_at=text("now()"))
        )
        await session.commit()
    assert await retrieve(session_factory) == []  # soft-deleted


async def test_m4_ac02_only_chunks_in_the_query_embedding_space_come_back(
    engine: AsyncEngine, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    identity = build_index_identity
    async with session_factory() as session:
        # Compatible: the query's space with three chunk settings.
        await indexed_document(
            session, title="same-512", similarity=0.99, identity=identity(MODEL, 1536, 512, 64)
        )
        await indexed_document(
            session, title="same-256", similarity=0.98, identity=identity(MODEL, 1536, 256, 32)
        )
        await indexed_document(
            session, title="same-768", similarity=0.97, identity=identity(MODEL, 1536, 768, 96)
        )
        # Incompatible, each placed nearer than the compatible ones in every other way.
        await indexed_document(
            session,
            title="other-model",
            similarity=1.0,
            model="text-embedding-3-large",
            identity=identity("text-embedding-3-large", 1536, 512, 64),
        )
        await indexed_document(
            session,
            title="other-dimension",
            similarity=1.0,
            identity=identity(MODEL, 3072, 512, 64),
        )
        await indexed_document(
            session,
            title="prefix-model",
            similarity=1.0,
            model="text-embedding-3",
            identity=identity("text-embedding-3", 1536, 512, 64),
        )
        await indexed_document(
            session,
            title="query-model-is-prefix",
            similarity=1.0,
            model=MODEL + "-xl",
            identity=identity(MODEL + "-xl", 1536, 512, 64),
        )
        await indexed_document(
            session, title="malformed", similarity=1.0, identity=f"{MODEL}:1536:c512"
        )
        await indexed_document(
            session, title="trailing", similarity=1.0, identity=f"{MODEL}:1536:c512o64:extra"
        )
        await indexed_document(
            session,
            title="mismatched-columns",
            similarity=1.0,
            model="other",
            identity=identity(MODEL, 1536, 512, 64),
        )
        await indexed_document(
            session, title="null-identity", similarity=1.0, use_default_identity=False
        )
        await indexed_document(
            session,
            title="null-model",
            similarity=1.0,
            model=None,
            identity=identity(MODEL, 1536, 512, 64),
        )
        await session.commit()
    results = [r.text for r in await retrieve(session_factory, top_k=20)]
    assert results == ["same-512", "same-256", "same-768"]


async def test_m4_ac02_a_regex_special_model_name_matches_only_itself(
    engine: AsyncEngine, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    model = "vendor/embed.v2+beta (x)"
    async with session_factory() as session:
        await indexed_document(session, title="exact", similarity=0.9, model=model)
        await indexed_document(
            session,
            title="lookalike",
            similarity=0.95,
            model="vendor/embedXv2+beta (x)",
            identity=build_index_identity("vendor/embedXv2+beta (x)", 1536, 512, 64),
        )
        await session.commit()
    assert [r.text for r in await retrieve(session_factory, model=model)] == ["exact"]


async def test_m4_ac02_incompatible_visible_revisions_are_counted_and_logged_without_text(
    engine: AsyncEngine,
    session_factory: async_sessionmaker[AsyncSession],
    caplog: pytest.LogCaptureFixture,
) -> None:
    async with session_factory() as session:
        await indexed_document(session, title="ok")
        await indexed_document(session, title="secret text", model="other-model")
        await indexed_document(session, title="no identity", use_default_identity=False)
        await session.commit()
    caplog.set_level(logging.WARNING, logger="knowserve.retrieval")
    async with session_factory() as session:
        count = await PostgresRetriever().count_incompatible_revisions(
            session, department_id=FIN, embedding_model=MODEL, dimensions=EMBEDDING_DIMENSIONS
        )
    assert count == 2
    logged = " ".join(r.getMessage() + str(r.__dict__) for r in caplog.records)
    assert "incompatible_revisions" in logged
    assert "secret text" not in logged


async def test_m4_ac03_threshold_top_k_order_and_the_empty_result(
    engine: AsyncEngine, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with session_factory() as session:
        for i, similarity in enumerate([0.95, 0.9, 0.8, 0.7, 0.6, 0.5, 0.4, 0.31, 0.29, 0.1]):
            await indexed_document(session, title=f"s{i}", similarity=similarity)
        await session.commit()
    results = await retrieve(session_factory, top_k=5)
    assert [r.text for r in results] == ["s0", "s1", "s2", "s3", "s4"]
    similarities = [r.similarity for r in results]
    assert similarities == sorted(similarities, reverse=True)
    assert similarities[0] == pytest.approx(0.95, abs=1e-6)
    everything = await retrieve(session_factory, top_k=50)
    assert [r.text for r in everything] == [f"s{i}" for i in range(8)]  # 0.29 and 0.1 fall below
    assert await retrieve(session_factory, min_similarity=0.99) == []
    assert [r.text for r in await retrieve(session_factory, min_similarity=0.9)] == ["s0", "s1"]


async def test_m4_ac03_a_chunk_exactly_at_the_threshold_is_kept(
    engine: AsyncEngine, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with session_factory() as session:
        await indexed_document(session, title="edge", similarity=0.5)
        await session.commit()
    assert [r.text for r in await retrieve(session_factory, min_similarity=0.499)] == ["edge"]
    assert await retrieve(session_factory, min_similarity=0.51) == []


async def test_m4_ac03_ties_are_broken_by_chunk_id_so_results_are_stable(
    engine: AsyncEngine, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    ids = sorted(uuid.uuid4() for _ in range(6))
    async with session_factory() as session:
        doc = await indexed_document(session, title="tie", similarity=0.9)
        for n, chunk_id in enumerate(reversed(ids), start=1):
            await add_chunk(
                session, doc, similarity=0.9, chunk_id=chunk_id, ordinal=n, chunk_text="tie"
            )
        await session.commit()
    first = await retrieve(session_factory, top_k=20)
    second = await retrieve(session_factory, top_k=20)
    assert [r.chunk_id for r in first] == [r.chunk_id for r in second]
    tied = [r.chunk_id for r in first if r.chunk_id in set(ids)]
    assert tied == ids


async def test_m4_ac03_a_result_carries_what_the_prompt_and_citations_need(
    engine: AsyncEngine, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    async with session_factory() as session:
        doc = await make_document(session, title="Leave policy", filename="leave.pdf")
        chunk = await add_chunk(session, doc, similarity=0.9, page=3, chunk_text="Ten days.")
        await set_identity(session, doc)
        await session.commit()
    (result,) = await retrieve(session_factory)
    assert (result.chunk_id, result.document_id, result.revision_id) == (
        chunk.id,
        doc.id,
        doc.current_revision_id,
    )
    assert (result.page, result.text, result.title, result.filename) == (
        3,
        "Ten days.",
        "Leave policy",
        "leave.pdf",
    )


def test_m4_f10_the_retriever_statement_extends_visible_documents() -> None:
    """One predicate stays the only definition of visibility (SEC-07): every condition of
    ``visible_documents`` appears in the retrieval statement."""
    visible = visible_documents(FIN)
    statement = build_retrieval_statement(
        FIN,
        QUERY,
        embedding_model=MODEL,
        dimensions=EMBEDDING_DIMENSIONS,
        top_k=5,
        min_similarity=0.3,
    )
    sql = str(statement)
    conditions = [str(c) for c in visible.whereclause.clauses]  # type: ignore[union-attr]
    assert len(conditions) == 3
    for condition in conditions:
        assert condition in sql, condition
    # The filters come before the ordering and the limit, in the same statement.
    where_at = sql.index("WHERE")
    assert where_at < sql.index("ORDER BY") < sql.index("LIMIT")
    assert "document_revisions.embedding_model" in sql
    assert "document_revisions.index_identity" in sql


def test_m4_identity_pattern_escapes_and_pins_the_whole_identity() -> None:
    assert identity_pattern("a.b", 1536) == r"^a\.b:1536:c[0-9]+o[0-9]+$"
    assert identity_pattern("text-embedding-3-small", 3072).endswith(":3072:c[0-9]+o[0-9]+$")
