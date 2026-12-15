"""Chat Stop request: a nullable timestamp on chat messages (M4 follow-up, 2026-12-15).

Revision ID: 0006
Revises: 0005

Additive only: one nullable column, no default, no backfill. The previous API and Worker revisions
keep working against it (INFRA-05), so an application rollback needs no downgrade.

In production the client's disconnect never reaches the Cloud Run container, so Stop could not end
the model call (M4-AC34 limitation). ``POST /v1/conversations/{id}/stop`` now writes
``stop_requested_at`` on the streaming answer, and the stream, on whichever instance runs it, polls
that column and ends the model call like a disconnect.
"""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "chat_messages",
        sa.Column("stop_requested_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("chat_messages", "stop_requested_at")
