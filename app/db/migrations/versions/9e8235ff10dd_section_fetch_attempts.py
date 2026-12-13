"""Fetch retry (PM, 13 Dec 2026): filing_sections.fetch_attempts, the failed fetches so far. A
fetch_failed row is retried after a backoff (app/services/section_fetch.py) and becomes
fetch_exhausted after 6 attempts or at once on 404/410. Rows that already failed count one
attempt.

Revision ID: 9e8235ff10dd
Revises: a7c9e1b3d5f6
"""

import sqlalchemy as sa
from alembic import op

revision = "9e8235ff10dd"
down_revision = "a7c9e1b3d5f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "filing_sections",
        sa.Column("fetch_attempts", sa.Integer(), nullable=False, server_default="0"),
    )
    op.execute("UPDATE filing_sections SET fetch_attempts = 1 WHERE status = 'fetch_failed'")


def downgrade() -> None:
    op.drop_column("filing_sections", "fetch_attempts")
