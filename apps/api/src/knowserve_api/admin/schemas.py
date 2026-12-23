"""M3 Admin request and response models: the shared contract (docs/contracts/admin-api.md).

Owner-written in M3-01. Slices implement the routes behind these models; changing a model needs
Owner approval and regenerating ``docs/contracts/openapi.json`` (WF-03). Slices add their own
helper models in their own modules, not here.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict

from knowserve_core.ingestion_contract import AdminErrorCode, FailureCode, Phase
from knowserve_core.job_recovery import DeliveryState
from knowserve_core.web import ErrorBody

from ..schemas import DepartmentOut

RevisionStatus = Literal["queued", "processing", "ready", "failed"]


# --- Documents -----------------------------------------------------------------------------------


class DocumentProcessingStatus(BaseModel):
    """What the status stream sends (`event: status`) and what every Admin document carries.

    Built from the database of the document's latest revision (ADM-02). ``failure_message`` is the
    English fallback; the interface languages come from the frontend catalog by ``failure_code``.
    ``can_retry`` and ``can_replace`` are derived on the server so the client keeps no rules.
    """

    document_id: uuid.UUID
    revision_id: uuid.UUID
    status: RevisionStatus
    phase: Phase | None = None
    failure_code: FailureCode | None = None
    failure_message: str | None = None
    delivery_state: DeliveryState | None = None
    can_retry: bool
    can_replace: bool


class PreviousRevisionOut(BaseModel):
    """The ready revision a replacement took over, kept for rollback until ``rollback_until``
    (ADM-15, M5 decision 3)."""

    revision_id: uuid.UUID
    ready_at: datetime | None = None
    superseded_at: datetime
    rollback_until: datetime


class AdminDocumentOut(DocumentProcessingStatus):
    """The top-level status fields describe the latest revision. ``current_revision_id`` is the
    revision users see; during a replacement it is the previous ready one (M5)."""

    title: str
    filename: str
    owner_department: DepartmentOut
    allowed_departments: list[DepartmentOut]
    page_count: int | None = None
    size_bytes: int
    created_at: datetime
    updated_at: datetime
    current_revision_id: uuid.UUID | None = None
    previous_revision: PreviousRevisionOut | None = None
    can_rollback: bool = False


class RollbackRequest(BaseModel):
    """Rollback names the revision it expects to restore, so a repeated or stale request cannot
    flip the document back and forth (M5-AC04, M5-AC05)."""

    model_config = ConfigDict(extra="forbid")

    revision_id: uuid.UUID


class DeletedDocumentOut(BaseModel):
    """A soft-deleted document still inside the grace period (M5 decision 1)."""

    document_id: uuid.UUID
    title: str
    filename: str
    owner_department: DepartmentOut
    deleted_at: datetime
    purge_after: datetime


class DeletedDocumentList(BaseModel):
    """Newest deletion first, a cursor page in the style of the Admin list (M6-AC21). No total
    count. ``next_cursor`` and ``has_more`` were added in M6; a client that reads only ``items``
    still gets the first page."""

    items: list[DeletedDocumentOut]
    next_cursor: str | None = None
    has_more: bool


class AdminDocumentList(BaseModel):
    """Cursor page in the style of the library list (DOC-01). No total count."""

    items: list[AdminDocumentOut]
    next_cursor: str | None = None
    has_more: bool


class AccessUpdateRequest(BaseModel):
    """Replaces the allowed departments (ADM-07). An empty list is 422
    ``ALLOWED_DEPARTMENTS_EMPTY``; the field is not constrained here so the route can return that
    stable code (ADM-05)."""

    allowed_department_ids: list[uuid.UUID]


# --- ZIP import ----------------------------------------------------------------------------------


class ImportEntryPreview(BaseModel):
    """One manifest entry as validated by the backend (ADM-12). Nothing was created."""

    index: int
    file: str
    title: str | None = None
    owner_department: DepartmentOut | None = None
    allowed_departments: list[DepartmentOut] = []
    valid: bool
    error_code: AdminErrorCode | None = None
    error_message: str | None = None
    # The offending value, for example an unknown department slug.
    detail: str | None = None


class ImportPreviewResponse(BaseModel):
    entries: list[ImportEntryPreview]
    valid_count: int
    invalid_count: int


class ImportEntryResult(BaseModel):
    """Per-file outcome of a confirmation (ADM-14)."""

    index: int
    file: str
    status: Literal["created", "rejected"]
    document_id: uuid.UUID | None = None
    error_code: AdminErrorCode | None = None
    error_message: str | None = None
    detail: str | None = None


class ImportConfirmResponse(BaseModel):
    results: list[ImportEntryResult]
    created_count: int
    rejected_count: int


# --- Errors --------------------------------------------------------------------------------------


class AdminErrorBody(ErrorBody):
    """The shared error body with the Admin codes of M3 spelled out in the schema, so the
    frontend catalog is checked against them at compile time. Other routes keep other codes."""

    code: AdminErrorCode | str  # type: ignore[assignment]


class AdminErrorEnvelope(BaseModel):
    error: AdminErrorBody


def admin_error_responses(*statuses: int) -> dict[int | str, dict[str, Any]]:
    """OpenAPI ``responses`` entries for Admin routes."""
    return {status: {"model": AdminErrorEnvelope} for status in statuses}
