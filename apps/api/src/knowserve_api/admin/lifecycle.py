"""Delete grace and restore (M5-03, docs/milestones/M5/plan.md, M5 decision 1).

- ``GET /v1/admin/documents/deleted``: documents deleted within the grace period, newest deletion
  first, with ``purge_after``. Cursor pages like the Admin list (``next_cursor``, ``has_more``;
  M6-AC21), keyed on ``(deleted_at, id)``.
- ``POST /v1/admin/documents/{id}/restore``: clears the deletion within the grace period. Restoring
  a document that is not deleted returns it unchanged (idempotent). After the grace period, or once
  the sweep removed it, the id is the uniform 404 ``DOCUMENT_NOT_FOUND``.

The grace period is ``KS_LIFECYCLE_GRACE_DAYS`` counted from ``deleted_at`` on the app clock: a
document is restorable while ``now < deleted_at + grace`` and sweepable from that moment on
(``knowserve_core.lifecycle_sweep`` uses the same rule), so the two never overlap.

Checks run in the order of the other Admin routes: session 401, then (mutations) Origin and CSRF
403, then the Admin role 403, then the id. This module is mounted before ``manage`` so that
``/documents/deleted`` is not read as a document id.

A request holds at most one pool connection at a time: the restore commits its own session before
the response is read on the request session.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from knowserve_core import audit
from knowserve_core.clock import Clock
from knowserve_core.documents_access import document_not_found
from knowserve_core.identity import Identity
from knowserve_core.lifecycle_contract import AUDIT_RESTORED, purge_after
from knowserve_core.models import Department, Document
from knowserve_core.settings import Settings

from ..auth.deps import get_db, require_admin
from ..documents.router import decode_cursor, encode_cursor
from ..schemas import DepartmentOut
from .deps import AdminDocumentId, require_admin_csrf
from .document_views import JobWindows, load_out
from .schemas import (
    AdminDocumentOut,
    DeletedDocumentList,
    DeletedDocumentOut,
    admin_error_responses,
)

router = APIRouter(tags=["admin"])


def _settings(request: Request) -> Settings:
    return request.app.state.settings


def _clock(request: Request) -> Clock:
    return request.app.state.clock


def _factory(request: Request) -> async_sessionmaker[AsyncSession]:
    return request.app.state.session_factory


def _restorable_after(request: Request) -> datetime:
    """Deletions after this moment are still inside the grace period."""
    return _clock(request).now() - timedelta(days=_settings(request).lifecycle_grace_days)


@router.get(
    "/documents/deleted",
    response_model=DeletedDocumentList,
    responses=admin_error_responses(401, 403, 422),
)
async def admin_list_deleted_documents(
    request: Request,
    _: Annotated[Identity, Depends(require_admin)],
    db: Annotated[AsyncSession, Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    cursor: Annotated[str | None, Query(max_length=512)] = None,
) -> DeletedDocumentList:
    """Soft-deleted documents still restorable (M5-03), a cursor page (M6-AC21)."""
    # Newest deletion first, with ``purge_after`` (M5 decision 1). The cursor is the opaque
    # ``(deleted_at, id)`` of the last item, in the Admin list format; a malformed cursor is 422.
    # The docstring above is the OpenAPI description in docs/contracts/openapi.json; change both
    # together.
    position = decode_cursor(cursor) if cursor else None
    grace_days = _settings(request).lifecycle_grace_days
    stmt = (
        select(Document, Department)
        .join(Department, Department.id == Document.owner_department_id)
        .where(
            Document.deleted_at.is_not(None),
            Document.deleted_at > _restorable_after(request),
        )
    )
    if position is not None:
        last_at, last_id = position
        stmt = stmt.where(
            or_(
                Document.deleted_at < last_at,
                and_(Document.deleted_at == last_at, Document.id < last_id),
            )
        )
    rows = (
        await db.execute(
            stmt.order_by(Document.deleted_at.desc(), Document.id.desc()).limit(limit + 1)
        )
    ).all()
    has_more = len(rows) > limit
    page = rows[:limit]
    items: list[DeletedDocumentOut] = []
    for document, department in page:
        assert document.deleted_at is not None
        items.append(
            DeletedDocumentOut(
                document_id=document.id,
                title=document.title,
                filename=document.filename,
                owner_department=DepartmentOut(
                    id=department.id, slug=department.slug, name=department.name
                ),
                deleted_at=document.deleted_at,
                purge_after=purge_after(document.deleted_at, grace_days),
            )
        )
    next_cursor = encode_cursor(items[-1].deleted_at, items[-1].document_id) if has_more else None
    return DeletedDocumentList(items=items, next_cursor=next_cursor, has_more=has_more)


@router.post(
    "/documents/{document_id}/restore",
    response_model=AdminDocumentOut,
    responses=admin_error_responses(401, 403, 404),
)
async def admin_restore_document(
    request: Request,
    identity: Annotated[Identity, Depends(require_admin_csrf)],
    document_id: AdminDocumentId,
    db: Annotated[AsyncSession, Depends(get_db)],
) -> AdminDocumentOut:
    """Undo a delete within the grace period (M5-03). Audited as ``admin.document.restored``."""
    # Nothing but ``deleted_at`` (and ``updated_at``) changes: the id, access rows, revisions and
    # the current revision stay as they were. The row is locked, so a restore and a sweep step on
    # the same document serialize; the sweep re-checks the deletion under the same lock and skips
    # a restored document. (The docstring is the OpenAPI description; keep it in step.)
    async with _factory(request)() as session, session.begin():
        document = (
            await session.execute(
                select(Document.id, Document.deleted_at)
                .where(Document.id == document_id)
                .with_for_update()
            )
        ).first()
        if document is None:
            raise document_not_found()
        if document.deleted_at is not None:
            if document.deleted_at <= _restorable_after(request):
                # Past the grace period: the sweep owns it now, the same 404 as a removed id.
                raise document_not_found()
            await session.execute(
                update(Document)
                .where(Document.id == document_id, Document.deleted_at.is_not(None))
                .values(deleted_at=None, updated_at=func.now())
            )
            await audit.record(
                session, AUDIT_RESTORED, user_id=identity.user_id, document_id=str(document_id)
            )
    out = await load_out(
        db, _factory(request), document_id, JobWindows.from_settings(_settings(request))
    )
    if out is None:
        # Deleted again between the commit above and this read.
        raise document_not_found()
    return out
