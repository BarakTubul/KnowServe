"""Rollback of a replacement (M5-01 contract stub; behaviour in M5-02, docs/milestones/M5/plan.md).

``POST /v1/admin/documents/{id}/rollback`` with ``{"revision_id": ...}`` makes that superseded
revision current again, in one compare-and-swap, if it is the document's previous revision, it was
superseded at most ``KS_LIFECYCLE_GRACE_DAYS`` ago, and no other revision is queued or processing.
Otherwise 409 ``ROLLBACK_NOT_AVAILABLE`` and nothing changes; a repeated request therefore cannot
flip the document back. Access rows are never touched (ADM-05). Audited as
``admin.document.rolled_back``.

Checks: session 401, Origin and CSRF 403, Admin role 403, uniform 404, body 422.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends

from knowserve_core.identity import Identity

from ..schemas import not_implemented
from .deps import AdminDocumentId, require_admin_csrf
from .schemas import AdminDocumentOut, RollbackRequest, admin_error_responses

router = APIRouter(tags=["admin"])


@router.post(
    "/documents/{document_id}/rollback",
    response_model=AdminDocumentOut,
    responses=admin_error_responses(401, 403, 404, 409, 422),
)
async def admin_rollback_document(
    _: Annotated[Identity, Depends(require_admin_csrf)],
    document_id: AdminDocumentId,
    body: RollbackRequest,
) -> AdminDocumentOut:
    """Make the previous revision current again (M5-02)."""
    raise not_implemented()
