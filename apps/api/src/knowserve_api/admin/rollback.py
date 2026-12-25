"""Rollback of a replacement (M5-02; ADM-15, LIFE-08, M5 decision 3, docs/milestones/M5/plan.md).

``POST /v1/admin/documents/{id}/rollback`` with ``{"revision_id": ...}`` makes that superseded
revision current again, in one compare-and-swap, if it is the document's previous revision, it was
superseded at most ``KS_LIFECYCLE_GRACE_DAYS`` ago, and no other revision is queued or processing.
Otherwise 409 ``ROLLBACK_NOT_AVAILABLE`` and nothing changes; a repeated request therefore cannot
flip the document back. Access rows are never touched (ADM-05). Audited as
``admin.document.rolled_back`` with ids only and no client IP (SEC-18).

Checks: session 401, Origin and CSRF 403, Admin role 403, uniform 404, body 422.

Concurrency. Everything runs in one transaction that first locks the document row, the lock the
Worker's promotion, replace and delete also take, so a rollback and a promotion or a second
rollback serialize and the loser sees the new state and answers 409. Only the document row is
locked (no job row), which the lock order in ``docs/contracts/jobs-outbox.md`` allows. The grace
period is measured with the database clock, the one ``superseded_at`` is written with, so a
revision past its grace (which the lifecycle sweep may be removing) is never rolled back to. The
request uses only its own ``db`` session, one connection at a time (M4-AC30).
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from sqlalchemy import exists, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from knowserve_core import audit
from knowserve_core.documents_access import document_not_found
from knowserve_core.identity import Identity
from knowserve_core.ingestion_contract import AdminErrorCode, admin_error
from knowserve_core.lifecycle_contract import AUDIT_ROLLED_BACK
from knowserve_core.models import Document, DocumentChunk, DocumentRevision
from knowserve_core.web import AppError

from ..auth.deps import get_db
from .deps import AdminDocumentId, require_admin_csrf
from .document_views import IN_PROGRESS_STATES, JobWindows, load_out, load_previous_revisions
from .schemas import AdminDocumentOut, RollbackRequest, admin_error_responses

router = APIRouter(tags=["admin"])


def rollback_not_available() -> AppError:
    return AppError(*admin_error(AdminErrorCode.ROLLBACK_NOT_AVAILABLE))


async def roll_back(
    session: AsyncSession,
    *,
    admin_id: uuid.UUID,
    document_id: uuid.UUID,
    revision_id: uuid.UUID,
    grace_days: int,
) -> None:
    """The checks and the swap, in the caller's transaction. Raises 404 or 409."""
    document = (
        await session.execute(
            select(Document)
            .where(Document.id == document_id, Document.deleted_at.is_(None))
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if document is None:
        raise document_not_found()
    current_id = document.current_revision_id
    if current_id is None or current_id == revision_id:
        raise rollback_not_available()
    in_progress = (
        await session.execute(
            select(
                exists().where(
                    DocumentRevision.document_id == document_id,
                    DocumentRevision.status.in_(IN_PROGRESS_STATES),
                )
            )
        )
    ).scalar()
    if in_progress:
        raise rollback_not_available()
    previous = (await load_previous_revisions(session, [document_id], grace_days)).get(document_id)
    if previous is None or previous.revision_id != revision_id:
        raise rollback_not_available()
    # The target must still be whole: ready, superseded and with its chunks. Locked so nothing
    # changes it before the commit.
    target = (
        await session.execute(
            select(DocumentRevision.status, DocumentRevision.superseded_at)
            .where(DocumentRevision.id == revision_id, DocumentRevision.document_id == document_id)
            .with_for_update()
        )
    ).one_or_none()
    has_chunks = (
        await session.execute(select(exists().where(DocumentChunk.revision_id == revision_id)))
    ).scalar()
    if target is None or target.status != "ready" or target.superseded_at is None or not has_chunks:
        raise rollback_not_available()

    await session.execute(
        update(DocumentRevision)
        .where(DocumentRevision.id == revision_id)
        .values(superseded_at=None)
    )
    await session.execute(
        update(DocumentRevision)
        .where(DocumentRevision.id == current_id)
        .values(superseded_at=func.now())
    )
    swapped = await session.execute(
        update(Document)
        .where(Document.id == document_id, Document.current_revision_id == current_id)
        .values(
            current_revision_id=revision_id,
            updated_at=func.now(),
            # the live version's file name (0009); a version from before 0009 keeps the old name
            filename=func.coalesce(
                select(DocumentRevision.filename)
                .where(DocumentRevision.id == revision_id)
                .scalar_subquery(),
                Document.filename,
            ),
        )
    )
    if swapped.rowcount != 1:  # type: ignore[attr-defined]  # impossible under the row lock
        raise rollback_not_available()
    await audit.record(
        session,
        AUDIT_ROLLED_BACK,
        user_id=admin_id,
        document_id=str(document_id),
        revision_id=str(revision_id),
        previous_revision_id=str(current_id),
    )


@router.post(
    "/documents/{document_id}/rollback",
    response_model=AdminDocumentOut,
    responses=admin_error_responses(401, 403, 404, 409, 422),
)
async def admin_rollback_document(
    request: Request,
    admin: Annotated[Identity, Depends(require_admin_csrf)],
    document_id: AdminDocumentId,
    body: RollbackRequest,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> AdminDocumentOut:
    """Make the previous revision current again (M5-02)."""
    windows = JobWindows.from_settings(request.app.state.settings)
    async with db.begin():
        await roll_back(
            db,
            admin_id=admin.user_id,
            document_id=document_id,
            revision_id=body.revision_id,
            grace_days=windows.lifecycle_grace_days,
        )
    out = await load_out(db, request.app.state.session_factory, document_id, windows)
    if out is None:  # deleted between the commit and this read
        raise document_not_found()
    return out
