"""M5 lifecycle: superseded revisions, sweep indexes and the display name cap (M5-01).

Revision ID: 0007
Revises: 0006

Backward-compatible except for one rare case (INFRA-05): the M4 API and Worker run against it
unchanged, but the new ``users.display_name`` check refuses a provider name over 80 characters,
which M4 code still writes uncapped (a 500 on that sign-in while M4 code runs; see
``docs/architecture/rollback.md``).

- ``document_revisions.superseded_at``: set when a replacement takes over a ready revision, cleared
  when a rollback makes it current again (ADM-15, M5 decision 3). The status values do not change.
- Partial indexes for the nightly lifecycle sweep (ING-20, M5 decision 2): deleted documents and
  superseded revisions.
- ``users.display_name`` is capped at 80 characters (M5 decision 4). Longer existing values are
  shortened first, so the check constraint holds on every row.
"""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

DISPLAY_NAME_MAX_CHARS = 80


def upgrade() -> None:
    op.add_column(
        "document_revisions",
        sa.Column("superseded_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index(
        "ix_documents_deleted_at",
        "documents",
        ["deleted_at"],
        postgresql_where=sa.text("deleted_at IS NOT NULL"),
    )
    op.create_index(
        "ix_document_revisions_superseded_at",
        "document_revisions",
        ["superseded_at"],
        postgresql_where=sa.text("superseded_at IS NOT NULL"),
    )
    op.execute(
        sa.text(
            f"UPDATE users SET display_name = left(display_name, {DISPLAY_NAME_MAX_CHARS}) "
            f"WHERE char_length(display_name) > {DISPLAY_NAME_MAX_CHARS}"
        )
    )
    op.create_check_constraint(
        "users_display_name_length",
        "users",
        f"display_name IS NULL OR char_length(display_name) <= {DISPLAY_NAME_MAX_CHARS}",
    )


def downgrade() -> None:
    op.drop_constraint("users_display_name_length", "users", type_="check")
    op.drop_index("ix_document_revisions_superseded_at", table_name="document_revisions")
    op.drop_index("ix_documents_deleted_at", table_name="documents")
    op.drop_column("document_revisions", "superseded_at")
