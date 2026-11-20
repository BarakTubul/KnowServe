"""M4 chat: conversations, messages, citations, usage events, the AI Chat state, stream admission.

Revision ID: 0005
Revises: 0004

Additive only: new tables, one new column with a default, and two seeded rows. The previous API and
Worker revisions keep working against it (INFRA-05), so an application rollback needs no downgrade.
M3 code never touches the new tables.

Seeds (both are part of the contract, not sample data):
- ``operational_settings``: ``ai_chat_state = 'disabled'``. Chat ships dark and an Admin turns it on
  (ADR 0016). A fresh database and production both start closed.
- ``chat_admission_gate``: the single row that stream admission locks (ADR 0015).

There is no vector index (OPEN-31 D5, ADR 0012).
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def _uuid_pk() -> sa.Column:
    return sa.Column(
        "id",
        postgresql.UUID(as_uuid=True),
        primary_key=True,
        server_default=sa.text("gen_random_uuid()"),
    )


def _now(name: str) -> sa.Column:
    return sa.Column(name, sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now())


def upgrade() -> None:
    # Dependents of a user reference users.id with ON DELETE CASCADE (ADR 0005): the Demo cleanup
    # deletes the user row and the conversation history goes with it.
    op.create_table(
        "conversations",
        _uuid_pk(),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "department_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("departments.id"),
            nullable=False,
        ),
        sa.Column("title", sa.Text(), nullable=False),
        _now("created_at"),
        _now("updated_at"),
        sa.CheckConstraint("char_length(title) BETWEEN 1 AND 120", name="conversations_title"),
    )
    op.create_index(
        "ix_conversations_user_dept_updated",
        "conversations",
        ["user_id", "department_id", "updated_at", "id"],
    )

    op.create_table(
        "chat_messages",
        _uuid_pk(),
        sa.Column(
            "conversation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("conversations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("role", sa.Text(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False, server_default=""),
        sa.Column("status", sa.Text(), nullable=False, server_default="done"),
        sa.Column("failure_code", sa.Text()),
        sa.Column("model", sa.Text()),
        _now("created_at"),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.CheckConstraint("role IN ('user','assistant')", name="chat_messages_role"),
        sa.CheckConstraint(
            "status IN ('done','streaming','failed','aborted')", name="chat_messages_status"
        ),
        sa.CheckConstraint("role = 'assistant' OR status = 'done'", name="chat_messages_user_done"),
        sa.CheckConstraint("seq >= 1", name="chat_messages_seq"),
    )
    op.create_index(
        "uq_chat_messages_conversation_seq",
        "chat_messages",
        ["conversation_id", "seq"],
        unique=True,
    )
    op.create_index(
        "ix_chat_messages_streaming",
        "chat_messages",
        ["created_at"],
        postgresql_where=sa.text("status = 'streaming'"),
    )

    # Plain ids on purpose: no foreign key to documents, revisions or chunks (ADR 0011, OPEN-11).
    op.create_table(
        "chat_citations",
        _uuid_pk(),
        sa.Column(
            "message_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("chat_messages.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("document_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("revision_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("chunk_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("page", sa.Integer(), nullable=False),
        sa.CheckConstraint("ordinal >= 1", name="chat_citations_ordinal"),
        sa.CheckConstraint("page >= 1", name="chat_citations_page"),
    )
    op.create_index(
        "uq_chat_citations_message_ordinal",
        "chat_citations",
        ["message_id", "ordinal"],
        unique=True,
    )

    # Cost and operational data only, never text. The user is set to null on deletion, and the
    # message id has no foreign key, so deleting a conversation keeps its cost record (Q4).
    op.create_table(
        "ai_usage_events",
        _uuid_pk(),
        _now("created_at"),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
        ),
        sa.Column("identity_kind", sa.Text(), nullable=False),
        sa.Column("department_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("departments.id")),
        sa.Column("message_id", postgresql.UUID(as_uuid=True)),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("tokens_in", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("tokens_out", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("reasoning_tokens", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("cost_micro_usd", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("outcome", sa.Text(), nullable=False),
        sa.Column("latency_ms", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("first_token_ms", sa.Integer()),
        sa.CheckConstraint(
            "outcome IN ('done','aborted','failed','not_found')", name="ai_usage_events_outcome"
        ),
        sa.CheckConstraint(
            "identity_kind IN ('demo','registered','admin')", name="ai_usage_events_kind"
        ),
        sa.CheckConstraint(
            "tokens_in >= 0 AND tokens_out >= 0 AND reasoning_tokens >= 0 AND cost_micro_usd >= 0",
            name="ai_usage_events_nonnegative",
        ),
    )
    op.create_index("ix_ai_usage_events_created_at", "ai_usage_events", ["created_at"])

    # Reserved plus spent dollars for the UTC day, in millionths (ADR 0015).
    op.add_column(
        "ai_usage_daily",
        sa.Column("cost_micro_usd", sa.BigInteger(), nullable=False, server_default="0"),
    )

    op.create_table(
        "operational_settings",
        sa.Column("key", sa.Text(), primary_key=True),
        sa.Column("value", sa.Text(), nullable=False),
        _now("updated_at"),
        sa.Column(
            "updated_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
        ),
        sa.CheckConstraint(
            "key <> 'ai_chat_state' OR value IN ('disabled','admin_only','enabled')",
            name="operational_settings_ai_chat_state",
        ),
    )
    op.execute("INSERT INTO operational_settings (key, value) VALUES ('ai_chat_state', 'disabled')")

    # Stream admission (correction A, ADR 0015). The gate row serializes admission for one short
    # transaction. The lease is unique per user and carries its own expiry.
    op.create_table(
        "chat_admission_gate",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.CheckConstraint("id = 1", name="chat_admission_gate_single_row"),
    )
    op.execute("INSERT INTO chat_admission_gate (id) VALUES (1)")
    op.create_table(
        "chat_stream_leases",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("acquired_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("uq_chat_stream_leases_user", "chat_stream_leases", ["user_id"], unique=True)
    op.create_index("ix_chat_stream_leases_expires_at", "chat_stream_leases", ["expires_at"])


def downgrade() -> None:
    # Drops every conversation, message, citation, usage event and the AI Chat state. Never part
    # of an application rollback: take a Neon branch first and decide it on its own
    # (docs/milestones/M4/plan.md section 16).
    op.drop_table("chat_stream_leases")
    op.drop_table("chat_admission_gate")
    op.drop_table("operational_settings")
    op.drop_column("ai_usage_daily", "cost_micro_usd")
    op.drop_table("ai_usage_events")
    op.drop_table("chat_citations")
    op.drop_table("chat_messages")
    op.drop_table("conversations")
