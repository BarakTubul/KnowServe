"""M6 chat mode setting (M6-01).

Revision ID: 0008
Revises: 0007

Backward-compatible (INFRA-05): M5 code runs against it unchanged. It reads only the
``ai_chat_state`` row and never the new one.

- ``operational_settings``: a check constraint for the new key ``ai_chat_mode`` (``pipeline``,
  ``conversational_admins``, ``conversational_all``), and the row seeded with ``pipeline``, so a
  deploy changes nothing users see until an Admin switches the mode (M6 decision 11).
- The per-user cost allowance and the daily message cap use new ``metric`` values in the existing
  ``usage_counters`` table (``ai_cost_micro_usd``, ``ai_message``), so no table changes.
"""

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_check_constraint(
        "operational_settings_ai_chat_mode",
        "operational_settings",
        "key <> 'ai_chat_mode' OR "
        "value IN ('pipeline','conversational_admins','conversational_all')",
    )
    op.execute(
        "INSERT INTO operational_settings (key, value) VALUES ('ai_chat_mode', 'pipeline') "
        "ON CONFLICT (key) DO NOTHING"
    )


def downgrade() -> None:
    op.execute("DELETE FROM operational_settings WHERE key = 'ai_chat_mode'")
    op.execute("DELETE FROM usage_counters WHERE metric IN ('ai_cost_micro_usd', 'ai_message')")
    op.drop_constraint("operational_settings_ai_chat_mode", "operational_settings", type_="check")
