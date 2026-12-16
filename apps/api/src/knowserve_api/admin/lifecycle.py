"""Delete grace and restore (M5-01 contract stubs; behaviour in M5-03, docs/milestones/M5/plan.md).

- ``GET /v1/admin/documents/deleted``: documents deleted within the grace period, newest first,
  with ``purge_after`` (M5 decision 1).
- ``POST /v1/admin/documents/{id}/restore``: clears the deletion within the grace period. Restoring
  a document that is not deleted returns it unchanged (idempotent). After the grace period, or once
  the sweep removed it, the id is the uniform 404 ``DOCUMENT_NOT_FOUND``.

Checks run in the order of the other Admin routes: session 401, then (mutations) Origin and CSRF
403, then the Admin role 403, then the id. This module is mounted before ``manage`` so that
``/documents/deleted`` is not read as a document id.
"""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from knowserve_core.identity import Identity

from ..auth.deps import require_admin
from ..schemas import not_implemented
from .deps import AdminDocumentId, require_admin_csrf
from .schemas import AdminDocumentOut, DeletedDocumentList, admin_error_responses

router = APIRouter(tags=["admin"])


@router.get(
    "/documents/deleted",
    response_model=DeletedDocumentList,
    responses=admin_error_responses(401, 403, 422),
)
async def admin_list_deleted_documents(
    _: Annotated[Identity, Depends(require_admin)],
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
) -> DeletedDocumentList:
    """Soft-deleted documents still restorable (M5-03)."""
    raise not_implemented()


@router.post(
    "/documents/{document_id}/restore",
    response_model=AdminDocumentOut,
    responses=admin_error_responses(401, 403, 404),
)
async def admin_restore_document(
    _: Annotated[Identity, Depends(require_admin_csrf)],
    document_id: AdminDocumentId,
) -> AdminDocumentOut:
    """Undo a delete within the grace period (M5-03). Audited as ``admin.document.restored``."""
    raise not_implemented()
