"""Admin document views: the one place that builds ``DocumentProcessingStatus`` (M3-05a).

The list, the detail, the access update, retry, the status stream, the replace route (M3-05b,
M5-02) and rollback (M5-02) all answer from here, so the status of a document and what the Admin
may do with it (``can_retry``, ``can_replace``, ``can_rollback``) are decided in one place and the
frontend keeps no second policy (ADM-16, ADM-18). Everything is read from the database: the latest
revision of a document (ADM-02), and for a revision that is not ready, the delivery state of its
job (``knowserve_core.job_recovery``).

Admin queries never go through ``visible_documents``; they exist only behind the Admin role and
never feed a user route (SEC-17, SEC-07).
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import Select, and_, exists, func, or_, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import aliased

from knowserve_core.ingestion_contract import FailureCode, failure_message
from knowserve_core.job_recovery import JobView, read_job_view
from knowserve_core.models import (
    Department,
    Document,
    DocumentDepartmentAccess,
    DocumentRevision,
)
from knowserve_core.settings import Settings

from ..schemas import DepartmentOut
from .schemas import AdminDocumentOut, DocumentProcessingStatus, PreviousRevisionOut

# Delivery states of a failed revision's job that mean "nothing is running": the Worker marked the
# job ``failed`` together with the revision (M3-AC06). Any other state means an attempt is queued,
# publishing or running, so the file must not be replaced under it (ADM-18).
_IDLE_JOB_STATES = frozenset({"failed"})
# Revision states that mean an attempt is in progress: replace and rollback wait for them (M5).
IN_PROGRESS_STATES = ("queued", "processing")


def latest_revision_id():  # type: ignore[no-untyped-def]
    """Correlated scalar subquery: the revision the Admin sees for ``documents`` (ADM-02 shows the
    latest revision, not the current one).

    It is the newest of the current revision and the candidates, where a candidate is a revision
    that was never superseded and that no ready revision came after. So a replacement in progress
    or a failed replacement is shown over the current revision (M5-AC01, M5-AC02); after a
    rollback the restored current revision is shown, not the superseded newer one or a failed
    attempt that an earlier successful replacement had already overtaken (M5)."""
    candidate = aliased(DocumentRevision)
    newer = aliased(DocumentRevision)
    newer_ready = exists(
        select(newer.id).where(
            newer.document_id == candidate.document_id,
            newer.status == "ready",
            tuple_(newer.created_at, newer.id) > tuple_(candidate.created_at, candidate.id),
        )
    )
    return (
        select(candidate.id)
        .where(
            candidate.document_id == Document.id,
            or_(
                candidate.id == Document.current_revision_id,
                and_(candidate.superseded_at.is_(None), ~newer_ready),
            ),
        )
        .order_by(candidate.created_at.desc(), candidate.id.desc())
        .limit(1)
        .correlate(Document)
        .scalar_subquery()
    )


def admin_documents() -> Select[Document, DocumentRevision]:
    """Every non-deleted document with its latest revision, regardless of any department."""
    return (
        select(Document, DocumentRevision)
        .join(DocumentRevision, DocumentRevision.id == latest_revision_id())
        .where(Document.deleted_at.is_(None))
    )


@dataclass(frozen=True)
class JobWindows:
    """The two delivery thresholds ``job_recovery`` needs, from settings."""

    grace_seconds: int
    stuck_after_seconds: int
    # How long a superseded revision may be rolled back to (KS_LIFECYCLE_GRACE_DAYS, M5).
    lifecycle_grace_days: int = 7

    @classmethod
    def from_settings(cls, settings: Settings) -> JobWindows:
        return cls(
            settings.publish_grace_seconds,
            settings.stuck_after_seconds,
            settings.lifecycle_grace_days,
        )


async def load_job_view(
    session: AsyncSession, revision: DocumentRevision, windows: JobWindows
) -> JobView | None:
    """The delivery view of the revision's job. A ``ready`` revision has nothing to show.

    Read on the caller's session, so an Admin request never holds two pool connections at once
    (the pool deadlock behind the M4-AC30 production failure, 2026-12-14)."""
    if revision.status == "ready" or revision.job_id is None:
        return None
    return await read_job_view(
        session,
        revision.job_id,
        grace_seconds=windows.grace_seconds,
        stuck_after_seconds=windows.stuck_after_seconds,
    )


def failure_code_of(revision: DocumentRevision) -> FailureCode | None:
    """The stored reason as a ``FailureCode``; an unknown stored value reads as INTERNAL_ERROR."""
    if revision.status != "failed":
        return None
    try:
        return FailureCode(revision.failure_reason)
    except ValueError:
        return FailureCode.INTERNAL_ERROR


def compute_actions(
    document: Document, revision: DocumentRevision, job: JobView | None
) -> tuple[bool, bool]:
    """``(can_retry, can_replace)``, the only action policy (ADM-16, ADM-18).

    * Retry: the latest revision is not ready and its job is in a state ``retry_job`` accepts
      (failed, or stuck, or a publish failure). A terminal reason such as ``NO_EXTRACTABLE_TEXT``
      still allows one attempt (FE-ADM-06); the UI shows Replace first for those.
    * Replace: no job is active and either the document has no current revision and its latest
      revision is ``failed`` (ADM-18), or it has a current revision and the latest revision is
      that ready one or a ``failed`` replacement (ADM-15, M5). A candidate that is queued or
      processing is always the latest revision, so it blocks replace here.

    Each mutation checks its own precondition again inside the operation, whatever these flags
    said when the screen loaded.
    """
    if document.deleted_at is not None:
        return False, False
    can_retry = (
        revision.status != "ready"
        and revision.job_id is not None
        and job is not None
        and job.retry_action is not None
    )
    idle = job is None or job.delivery_state in _IDLE_JOB_STATES
    if document.current_revision_id is None:
        can_replace = revision.status == "failed" and idle
    elif revision.id == document.current_revision_id:
        can_replace = revision.status == "ready"
    else:
        can_replace = revision.status == "failed" and idle
    return can_retry, can_replace


@dataclass(frozen=True)
class PreviousRevision:
    """The revision a replacement took over, while it may still be rolled back to (M5)."""

    revision_id: uuid.UUID
    ready_at: datetime | None
    superseded_at: datetime
    rollback_until: datetime


async def load_previous_revisions(
    session: AsyncSession, document_ids: Sequence[uuid.UUID], grace_days: int
) -> dict[uuid.UUID, PreviousRevision]:
    """Per document, the ready revision superseded most recently, if that was at most
    ``grace_days`` ago by the database clock (the clock ``superseded_at`` is written with). Only
    this one revision can be rolled back to (PROD-11: no deeper history). Superseded revisions are
    few (the sweep removes them after the grace period), so the newest is picked here."""
    if not document_ids:
        return {}
    rows = (
        await session.execute(
            select(
                DocumentRevision.document_id,
                DocumentRevision.id,
                DocumentRevision.ready_at,
                DocumentRevision.superseded_at,
                (DocumentRevision.superseded_at > func.now() - timedelta(days=grace_days)).label(
                    "in_grace"
                ),
            )
            .join(Document, Document.id == DocumentRevision.document_id)
            .where(
                DocumentRevision.document_id.in_(document_ids),
                DocumentRevision.status == "ready",
                DocumentRevision.superseded_at.is_not(None),
                Document.current_revision_id.is_not(None),
                DocumentRevision.id != Document.current_revision_id,
            )
            .order_by(DocumentRevision.superseded_at, DocumentRevision.id)
        )
    ).all()
    newest = {row.document_id: row for row in rows}  # ascending order: the last one wins
    return {
        document_id: PreviousRevision(
            row.id,
            row.ready_at,
            row.superseded_at,
            row.superseded_at + timedelta(days=grace_days),
        )
        for document_id, row in newest.items()
        if row.in_grace
    }


def can_roll_back(
    document: Document,
    revision: DocumentRevision,
    job: JobView | None,
    previous: PreviousRevision | None,
) -> bool:
    """Rollback is offered while a previous revision is in grace and nothing is in progress: the
    latest revision is the current one or a failed replacement whose job is idle. The route checks
    again under the document lock."""
    if document.deleted_at is not None or previous is None:
        return False
    if document.current_revision_id is None or revision.status in IN_PROGRESS_STATES:
        return False
    return job is None or job.delivery_state in _IDLE_JOB_STATES


def processing_status(
    document: Document, revision: DocumentRevision, job: JobView | None
) -> DocumentProcessingStatus:
    code = failure_code_of(revision)
    can_retry, can_replace = compute_actions(document, revision, job)
    return DocumentProcessingStatus(
        document_id=document.id,
        revision_id=revision.id,
        status=revision.status,  # type: ignore[arg-type]
        phase=revision.phase if revision.status == "processing" else None,  # type: ignore[arg-type]
        failure_code=code,
        failure_message=failure_message(code.value) if code else None,
        delivery_state=job.delivery_state if job else None,
        can_retry=can_retry,
        can_replace=can_replace,
    )


async def load_status(
    factory: async_sessionmaker[AsyncSession], document_id: uuid.UUID, windows: JobWindows
) -> DocumentProcessingStatus | None:
    """The current status of one non-deleted document, or None. Used by every stream tick."""
    async with factory() as session:
        row = (await session.execute(admin_documents().where(Document.id == document_id))).first()
        if row is None:
            return None
        document, revision = row
        job = await load_job_view(session, revision, windows)
    return processing_status(document, revision, job)


async def build_outs(
    session: AsyncSession,
    factory: async_sessionmaker[AsyncSession],
    rows: Sequence[tuple[Document, DocumentRevision]],
    windows: JobWindows,
) -> list[AdminDocumentOut]:
    """Full Admin documents for already-loaded ``(document, revision)`` rows, in order."""
    if not rows:
        return []
    ids = [document.id for document, _ in rows]
    departments = {
        d.id: DepartmentOut(id=d.id, slug=d.slug, name=d.name)
        for d in (await session.execute(select(Department).order_by(Department.position)))
        .scalars()
        .all()
    }
    allowed: dict[uuid.UUID, list[DepartmentOut]] = {document_id: [] for document_id in ids}
    access = (
        await session.execute(
            select(DocumentDepartmentAccess.document_id, Department.id)
            .join(Department, Department.id == DocumentDepartmentAccess.department_id)
            .where(DocumentDepartmentAccess.document_id.in_(ids))
            .order_by(Department.position)
        )
    ).all()
    for document_id, department_id in access:
        allowed[document_id].append(departments[department_id])
    previous_by_id = await load_previous_revisions(session, ids, windows.lifecycle_grace_days)

    outs: list[AdminDocumentOut] = []
    for document, revision in rows:
        job = await load_job_view(session, revision, windows)
        status = processing_status(document, revision, job)
        previous = previous_by_id.get(document.id)
        outs.append(
            AdminDocumentOut(
                **status.model_dump(),
                title=document.title,
                filename=document.filename,
                owner_department=departments[document.owner_department_id],
                allowed_departments=allowed[document.id],
                page_count=revision.page_count,
                size_bytes=revision.size_bytes,
                created_at=document.created_at,
                updated_at=document.updated_at,
                current_revision_id=document.current_revision_id,
                previous_revision=(
                    PreviousRevisionOut(
                        revision_id=previous.revision_id,
                        ready_at=previous.ready_at,
                        superseded_at=previous.superseded_at,
                        rollback_until=previous.rollback_until,
                    )
                    if previous
                    else None
                ),
                can_rollback=can_roll_back(document, revision, job, previous),
            )
        )
    return outs


async def load_out(
    session: AsyncSession,
    factory: async_sessionmaker[AsyncSession],
    document_id: uuid.UUID,
    windows: JobWindows,
) -> AdminDocumentOut | None:
    """One full Admin document (non-deleted), or None."""
    row = (
        await session.execute(
            admin_documents()
            .where(Document.id == document_id)
            .execution_options(populate_existing=True)
        )
    ).first()
    if row is None:
        return None
    return (await build_outs(session, factory, [(row[0], row[1])], windows))[0]
