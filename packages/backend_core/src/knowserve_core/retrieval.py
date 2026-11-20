"""The authorized retriever (M4-02a, CHAT-04, SEC-07, SEC-08, ADR 0012).

One SQL statement. It starts from ``visible_documents(department_id)``, the only definition of what
a department may see (not deleted, current revision ``ready``, an access row for the department),
and extends it. The chunk join, the embedding-space match and the similarity threshold sit in the
same ``WHERE`` that comes before ``ORDER BY ... LIMIT``, so nothing is retrieved globally and
filtered afterwards.

Embedding-space compatibility is exact (Q8, F9): the revision's ``embedding_model`` column equals
the query's model, and its ``index_identity`` is ``<model>:<dimensions>:c<size>o<overlap>`` with
that same model and dimension. Chunk size and overlap may differ, so a chunk-size change never
hides existing documents. A null, malformed or different identity never matches, and a model whose
name is a prefix of the query's model never matches.

No vector index (ADR 0012): exact scan keeps the filter honest at this size.
"""

from __future__ import annotations

import logging
import re
import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import Select, func, literal, not_
from sqlalchemy.ext.asyncio import AsyncSession

from .chat_interfaces import RetrievedChunk
from .documents_access import visible_documents
from .models import Document, DocumentChunk, DocumentRevision

logger = logging.getLogger("knowserve.retrieval")


def identity_pattern(embedding_model: str, dimensions: int) -> str:
    """The POSIX regex an ``index_identity`` must match to be in the query's embedding space."""
    return f"^{re.escape(embedding_model)}:{int(dimensions)}:c[0-9]+o[0-9]+$"


def _compatible(embedding_model: str, dimensions: int) -> Any:
    return (
        DocumentRevision.embedding_model == embedding_model
    ) & DocumentRevision.index_identity.op("~")(identity_pattern(embedding_model, dimensions))


def build_retrieval_statement(
    department_id: uuid.UUID,
    query_vector: Sequence[float],
    *,
    embedding_model: str,
    dimensions: int,
    top_k: int,
    min_similarity: float,
) -> Select[Any]:
    """The retrieval query. Public so a test can check that it extends ``visible_documents``."""
    distance = DocumentChunk.embedding.cosine_distance(list(query_vector))
    similarity = (literal(1.0) - distance).label("similarity")
    return (  # pyright: ignore[reportReturnType]
        visible_documents(department_id)
        .with_only_columns(
            DocumentChunk.id,
            DocumentChunk.document_id,
            DocumentChunk.revision_id,
            DocumentChunk.page,
            DocumentChunk.text,
            Document.title,
            Document.filename,
            similarity,
            maintain_column_froms=True,
        )
        .join(
            DocumentChunk,
            (DocumentChunk.revision_id == Document.current_revision_id)
            & (DocumentChunk.document_id == Document.id),
        )
        .where(
            _compatible(embedding_model, dimensions),
            distance <= 1.0 - min_similarity,
        )
        .order_by(distance, DocumentChunk.id)
        .limit(top_k)
    )


class PostgresRetriever:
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
    ) -> list[RetrievedChunk]:
        statement = build_retrieval_statement(
            department_id,
            query_vector,
            embedding_model=embedding_model,
            dimensions=dimensions,
            top_k=top_k,
            min_similarity=min_similarity,
        )
        rows = (await session.execute(statement)).mappings().all()
        return [
            RetrievedChunk(
                chunk_id=row["id"],
                document_id=row["document_id"],
                revision_id=row["revision_id"],
                page=row["page"],
                text=row["text"],
                title=row["title"],
                filename=row["filename"],
                similarity=float(row["similarity"]),
            )
            for row in rows
        ]

    async def count_incompatible_revisions(
        self,
        session: AsyncSession,
        *,
        department_id: uuid.UUID,
        embedding_model: str,
        dimensions: int,
    ) -> int:
        """Visible ready revisions outside the query's embedding space. Logged without text so an
        ingestion mismatch is noticed, and never returned to a user."""
        visible = visible_documents(department_id).with_only_columns(
            func.count(DocumentRevision.id.distinct()), maintain_column_froms=True
        )
        count = (
            await session.execute(
                visible.where(not_(func.coalesce(_compatible(embedding_model, dimensions), False)))
            )
        ).scalar_one()
        if count:
            logger.warning(
                "visible revisions outside the query embedding space",
                extra={"incompatible_revisions": int(count)},
            )
        return int(count)
