"""M6 follow-ups (OPEN-37 points 2 and 3).

Revision ID: 0009
Revises: 0008

Backward-compatible (INFRA-05): only nullable columns are added, so M5 and M6-01 code runs
against it unchanged (it neither reads nor writes them).

- ``document_revisions.filename``: the uploaded file name of each version. Backfilled from
  ``documents.filename`` (for documents replaced before this migration that is the original
  name, the best value available). When a version becomes live, ``documents.filename`` is set
  from it, so every screen shows the live version's name.
- ``chat_messages.context_document_ids`` / ``context_revision_ids`` (aligned arrays): for an
  answer of the conversational design, every document version that was in front of the model
  (the lineage of the history it saw plus this turn's search results). The history filter keeps
  an answer only while all of them are still visible and current, so a reworked answer without
  citations cannot carry a revoked document's content forward. NULL for pipeline answers.
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import ARRAY, UUID

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("document_revisions", sa.Column("filename", sa.Text(), nullable=True))
    op.execute(
        "UPDATE document_revisions r SET filename = d.filename "
        "FROM documents d WHERE d.id = r.document_id AND r.filename IS NULL"
    )
    op.add_column(
        "chat_messages",
        sa.Column("context_document_ids", ARRAY(UUID(as_uuid=True)), nullable=True),
    )
    op.add_column(
        "chat_messages",
        sa.Column("context_revision_ids", ARRAY(UUID(as_uuid=True)), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("chat_messages", "context_revision_ids")
    op.drop_column("chat_messages", "context_document_ids")
    op.drop_column("document_revisions", "filename")
