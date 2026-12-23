"""Schema: M0 jobs, outbox and pgvector probe; M1 identity (users, sessions, departments, audit).

M2 documents, revisions and department access. M3 chunks, the revision-to-job link and Admin
idempotency. M4 conversations, messages, citations, usage events, the operational AI Chat state and
the stream admission tables. Changes go through Alembic migrations.
"""

from __future__ import annotations

import uuid
from datetime import date, datetime
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    Integer,
    Text,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column

from .chat_contract import (
    AI_CHAT_MODE_KEY,
    AI_CHAT_MODES,
    AI_CHAT_STATE_KEY,
    AI_CHAT_STATES,
    CONVERSATION_TITLE_MAX_CHARS,
    MESSAGE_ROLES,
    MESSAGE_STATUSES,
    USAGE_OUTCOMES,
)
from .ingestion_contract import EMBEDDING_DIMENSIONS
from .lifecycle_contract import DISPLAY_NAME_MAX_CHARS

VECTOR_PROBE_DIMENSIONS = 8


class Base(DeclarativeBase):
    pass


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (
        CheckConstraint("status IN ('queued','processing','done','failed')", name="jobs_status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    job_type: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="queued")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    claimed_by: Mapped[str | None] = mapped_column(Text)
    correlation_id: Mapped[str] = mapped_column(Text, nullable=False)
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class OutboxEntry(Base):
    __tablename__ = "outbox"
    __table_args__ = (
        CheckConstraint("status IN ('pending','published')", name="outbox_status"),
        Index("ix_outbox_status_next_attempt", "status", "next_attempt_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("jobs.id", ondelete="CASCADE"), nullable=False, unique=True
    )
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="pending")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    lease_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    next_attempt_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    correlation_id: Mapped[str] = mapped_column(Text, nullable=False)
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class SpikeVectorProbe(Base):
    """pgvector feasibility only (M0-AC03). Replaced by the real chunk table in M3."""

    __tablename__ = "spike_vector_probe"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    embedding: Mapped[list[float]] = mapped_column(Vector(VECTOR_PROBE_DIMENSIONS), nullable=False)


# --- M1 identity schema (revision 0002). Owner-written; slices request changes (WF-03). ---
# Dependents of a user (the conversations and messages of M2/M4) must reference ``users.id`` with
# ON DELETE CASCADE: Demo cleanup deletes the user row and conversion keeps the same id, so the
# history follows the identity (docs/adr/0005-m1-data-model.md).

USER_KINDS = ("demo", "registered", "admin")


class Department(Base):
    __tablename__ = "departments"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    slug: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)


class User(Base):
    """One row per Firebase account. There is deliberately no password column (AUTH-01)."""

    __tablename__ = "users"
    __table_args__ = (
        CheckConstraint("kind IN ('demo','registered','admin')", name="users_kind"),
        # M5 decision 4: the name comes from the identity provider and is shortened on write.
        CheckConstraint(
            f"display_name IS NULL OR char_length(display_name) <= {DISPLAY_NAME_MAX_CHARS}",
            name="users_display_name_length",
        ),
        # One KnowServe user per email; Demo users have none (AUTH-32).
        Index("uq_users_email", "email", unique=True, postgresql_where=text("email IS NOT NULL")),
        Index("ix_users_kind_created_at", "kind", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    firebase_uid: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    email: Mapped[str | None] = mapped_column(Text)
    display_name: Mapped[str | None] = mapped_column(Text)
    last_active_department_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("departments.id")
    )
    disabled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    converted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class Session(Base):
    """Opaque server-side session (AUTH-06, AUTH-10). Only the SHA-256 of the token is stored."""

    __tablename__ = "sessions"
    __table_args__ = (Index("ix_sessions_user_id", "user_id"),)

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    token_hash: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    sign_in_provider: Mapped[str] = mapped_column(Text, nullable=False)
    active_department_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("departments.id")
    )
    # The CSRF token is the per-session random secret (AUTH-14); it never leaves the session row.
    csrf_secret: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    # Absolute: created_at + the configured lifetime. Never updated by use (AUTH-10).
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AuditEvent(Base):
    __tablename__ = "audit_events"
    __table_args__ = (Index("ix_audit_events_occurred_at", "occurred_at"),)

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    event: Mapped[str] = mapped_column(Text, nullable=False)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    request_id: Mapped[str | None] = mapped_column(Text)
    ip: Mapped[str | None] = mapped_column(Text)
    details: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )


class RateLimitCounter(Base):
    """Fixed-window counters (ADR 0005). Rows older than their window are purge candidates."""

    __tablename__ = "rate_limit_counters"

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    window_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")


class UsageCounter(Base):
    """Per-user per-UTC-day usage (AUTH-36). ``metric`` is ``ai_question`` in M1."""

    __tablename__ = "usage_counters"

    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True
    )
    day: Mapped[date] = mapped_column(Date, primary_key=True)
    metric: Mapped[str] = mapped_column(Text, primary_key=True)
    count: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")


class AiUsageDaily(Base):
    """Global AI usage guard total per UTC day (AUTH-36, COST-03)."""

    __tablename__ = "ai_usage_daily"

    day: Mapped[date] = mapped_column(Date, primary_key=True)
    used: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    # Reserved plus spent dollars, in millionths (M4, COST-02). A reservation is made at the worst
    # case and reconciled to the provider's reported cost (ADR 0015).
    cost_micro_usd: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")


REVISION_STATUSES = ("queued", "processing", "ready", "failed")


class Document(Base):
    """Ownership label plus the current-revision pointer. Access lives only in
    ``document_department_access`` (SEC-04); ``owner_department_id`` grants nothing."""

    __tablename__ = "documents"
    __table_args__ = (
        # The lifecycle sweep finds deleted documents through this index (ING-20, M5).
        Index(
            "ix_documents_deleted_at", "deleted_at", postgresql_where=text("deleted_at IS NOT NULL")
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    title: Mapped[str] = mapped_column(Text, nullable=False)
    filename: Mapped[str] = mapped_column(Text, nullable=False)
    owner_department_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("departments.id"), nullable=False
    )
    current_revision_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class DocumentRevision(Base):
    __tablename__ = "document_revisions"
    __table_args__ = (
        # The lifecycle sweep finds superseded revisions through this index (ING-20, M5).
        Index(
            "ix_document_revisions_superseded_at",
            "superseded_at",
            postgresql_where=text("superseded_at IS NOT NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), nullable=False
    )
    storage_key: Mapped[str] = mapped_column(Text, nullable=False)
    # The uploaded file name of this version (0009); copied to documents.filename when live.
    filename: Mapped[str | None] = mapped_column(Text)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    phase: Mapped[str | None] = mapped_column(Text)
    failure_reason: Mapped[str | None] = mapped_column(Text)
    page_count: Mapped[int | None] = mapped_column(Integer)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    content_type: Mapped[str] = mapped_column(Text, nullable=False)
    embedding_model: Mapped[str | None] = mapped_column(Text)
    index_identity: Mapped[str | None] = mapped_column(Text)
    # The ingestion job that processes this revision (M3). Null for seeded revisions until the
    # reindex run. The Worker finds the revision from the job id (ING-21).
    job_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("jobs.id"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    ready_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Set when a replacement takes over this ready revision; cleared by a rollback (ADM-15, M5
    # decision 3). The lifecycle sweep removes a superseded revision after the grace period.
    superseded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class DocumentDepartmentAccess(Base):
    __tablename__ = "document_department_access"

    document_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("documents.id", ondelete="CASCADE"), primary_key=True
    )
    department_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("departments.id"), primary_key=True
    )


class DocumentChunk(Base):
    """One page-bound chunk with its embedding (ING-02, ING-17). Never read by a user route
    directly: retrieval goes through ``visible_documents`` (SEC-07, SEC-08). No vector index in
    M3 (OPEN-31 D5)."""

    __tablename__ = "document_chunks"
    __table_args__ = (
        ForeignKeyConstraint(
            ["revision_id", "document_id"],
            ["document_revisions.id", "document_revisions.document_id"],
            name="fk_document_chunks_revision_document",
            ondelete="CASCADE",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    document_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    revision_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    page: Mapped[int] = mapped_column(Integer, nullable=False)
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    token_count: Mapped[int] = mapped_column(Integer, nullable=False)
    embedding: Mapped[Any] = mapped_column(Vector(EMBEDDING_DIMENSIONS), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AdminIdempotencyKey(Base):
    """A completed Admin operation, keyed by the Admin and the client's ``Idempotency-Key``."""

    __tablename__ = "admin_idempotency_keys"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    admin_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    idempotency_key: Mapped[str] = mapped_column(Text, nullable=False)
    operation: Mapped[str] = mapped_column(Text, nullable=False)
    request_hash: Mapped[str] = mapped_column(Text, nullable=False)
    result_status: Mapped[int] = mapped_column(Integer, nullable=False)
    result: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ImportBatchEntry(Base):
    """Outcome of one manifest entry in a ZIP confirmation (ADM-13, ADM-14)."""

    __tablename__ = "import_batch_entries"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    idempotency_key_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("admin_idempotency_keys.id", ondelete="CASCADE"),
        nullable=False,
    )
    entry_key: Mapped[str] = mapped_column(Text, nullable=False)
    outcome: Mapped[str] = mapped_column(Text, nullable=False)
    document_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("documents.id")
    )
    error_code: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


# --- M4 chat schema (revision 0005). Owner-written; slices request changes (WF-03). ---------------
# Conversations reference ``users.id`` with ON DELETE CASCADE (ADR 0005, ADR 0011), so the Demo
# cleanup and the conversion keep working unchanged. Citation rows hold plain ids with no foreign
# key to documents or chunks, so a deleted or replaced document never deletes saved answers
# (OPEN-11).


def _in_list(column: str, values: tuple[str, ...]) -> str:
    return f"{column} IN (" + ",".join(f"'{value}'" for value in values) + ")"


class Conversation(Base):
    __tablename__ = "conversations"
    __table_args__ = (
        CheckConstraint(
            f"char_length(title) BETWEEN 1 AND {CONVERSATION_TITLE_MAX_CHARS}",
            name="conversations_title",
        ),
        Index("ix_conversations_user_dept_updated", "user_id", "department_id", "updated_at", "id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    department_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("departments.id"), nullable=False
    )
    title: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    __table_args__ = (
        CheckConstraint(_in_list("role", MESSAGE_ROLES), name="chat_messages_role"),
        CheckConstraint(_in_list("status", MESSAGE_STATUSES), name="chat_messages_status"),
        # A user message is complete when it is written; only an answer can stream, fail or abort.
        CheckConstraint("role = 'assistant' OR status = 'done'", name="chat_messages_user_done"),
        CheckConstraint("seq >= 1", name="chat_messages_seq"),
        Index("uq_chat_messages_conversation_seq", "conversation_id", "seq", unique=True),
        Index(
            "ix_chat_messages_streaming",
            "created_at",
            postgresql_where=text("status = 'streaming'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    conversation_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("conversations.id", ondelete="CASCADE"), nullable=False
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    role: Mapped[str] = mapped_column(Text, nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default="done")
    failure_code: Mapped[str | None] = mapped_column(Text)
    model: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Set by POST /v1/conversations/{id}/stop on a streaming answer; the stream polls it (0006).
    stop_requested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Conversational answers only (0009, OPEN-37 point 2): aligned arrays of every document
    # version in front of the model when it wrote this answer. NULL for pipeline answers.
    context_document_ids: Mapped[list[uuid.UUID] | None] = mapped_column(ARRAY(UUID(as_uuid=True)))
    context_revision_ids: Mapped[list[uuid.UUID] | None] = mapped_column(ARRAY(UUID(as_uuid=True)))


class ChatCitation(Base):
    """A validated citation of a saved answer. ``ordinal`` is the label number (``S2`` is 2).
    Plain ids, no foreign key to documents, revisions or chunks (ADR 0011). History re-checks
    access on read (CHAT-13)."""

    __tablename__ = "chat_citations"
    __table_args__ = (
        CheckConstraint("ordinal >= 1", name="chat_citations_ordinal"),
        CheckConstraint("page >= 1", name="chat_citations_page"),
        Index("uq_chat_citations_message_ordinal", "message_id", "ordinal", unique=True),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    message_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("chat_messages.id", ondelete="CASCADE"), nullable=False
    )
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    document_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    revision_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    chunk_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    page: Mapped[int] = mapped_column(Integer, nullable=False)


class AiUsageEvent(Base):
    """One row per chat attempt that got past the AI gate. No text of any kind (MON-02, MON-05).
    The user is set to null when the user is deleted (ADR 0011, Q4)."""

    __tablename__ = "ai_usage_events"
    __table_args__ = (
        CheckConstraint(_in_list("outcome", USAGE_OUTCOMES), name="ai_usage_events_outcome"),
        CheckConstraint(_in_list("identity_kind", USER_KINDS), name="ai_usage_events_kind"),
        CheckConstraint(
            "tokens_in >= 0 AND tokens_out >= 0 AND reasoning_tokens >= 0 AND cost_micro_usd >= 0",
            name="ai_usage_events_nonnegative",
        ),
        Index("ix_ai_usage_events_created_at", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        default=uuid.uuid4,
        server_default=text("gen_random_uuid()"),
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    identity_kind: Mapped[str] = mapped_column(Text, nullable=False)
    department_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("departments.id")
    )
    # No foreign key: deleting a conversation must not delete its cost record.
    message_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    model: Mapped[str] = mapped_column(Text, nullable=False)
    tokens_in: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    tokens_out: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    reasoning_tokens: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    cost_micro_usd: Mapped[int] = mapped_column(BigInteger, nullable=False, server_default="0")
    outcome: Mapped[str] = mapped_column(Text, nullable=False)
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    first_token_ms: Mapped[int | None] = mapped_column(Integer)


class OperationalSetting(Base):
    """Admin-changeable operational values (ADR 0016). Two rows: ``ai_chat_state`` (who may chat)
    and, since M6, ``ai_chat_mode`` (which design answers). The code allow-lists the keys; one
    check constraint per key allows only its values."""

    __tablename__ = "operational_settings"
    __table_args__ = (
        CheckConstraint(
            f"key <> '{AI_CHAT_STATE_KEY}' OR " + _in_list("value", AI_CHAT_STATES),
            name="operational_settings_ai_chat_state",
        ),
        CheckConstraint(
            f"key <> '{AI_CHAT_MODE_KEY}' OR " + _in_list("value", AI_CHAT_MODES),
            name="operational_settings_ai_chat_mode",
        ),
    )

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    updated_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )


class ChatAdmissionGate(Base):
    """One seeded row. Admission locks it for the length of one short transaction so that the
    global count and the insert are atomic (ADR 0015). It holds no data."""

    __tablename__ = "chat_admission_gate"
    __table_args__ = (CheckConstraint("id = 1", name="chat_admission_gate_single_row"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)


class ChatStreamLease(Base):
    """An admitted stream. Unique per user (one active stream per user). A lease past
    ``expires_at`` counts for nothing and is removed by the next admission, so a crashed process
    cannot hold capacity (ADR 0015)."""

    __tablename__ = "chat_stream_leases"
    __table_args__ = (
        Index("uq_chat_stream_leases_user", "user_id", unique=True),
        Index("ix_chat_stream_leases_expires_at", "expires_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    acquired_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
