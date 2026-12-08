"""AV-14: announcements (an 8-K's press-release heading or item label, and its first words).

Revision ID: e5a7c9b1d3f6
Revises: d4f6b8c0e2a5
"""

import sqlalchemy as sa
from alembic import op

from app.db.types import UTCDateTime

revision = "e5a7c9b1d3f6"
down_revision = "d4f6b8c0e2a5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "announcements",
        sa.Column("accession_number", sa.String(25), primary_key=True),
        sa.Column("cik", sa.String(10), nullable=False),
        sa.Column("form_type", sa.Text(), nullable=False),
        sa.Column("filed_date", sa.Date(), nullable=False),
        sa.Column("items", sa.Text(), nullable=True),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("title_basis", sa.Text(), nullable=False),
        sa.Column("excerpt", sa.Text(), nullable=True),
        sa.Column("document_type", sa.Text(), nullable=False),
        sa.Column("document_url", sa.Text(), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("html_heading", sa.Text(), nullable=True),
        sa.Column("created_at", UTCDateTime(), nullable=False),
    )
    op.create_index("ix_announcements_cik_filed", "announcements", ["cik", "filed_date"])


def downgrade() -> None:
    op.drop_index("ix_announcements_cik_filed", table_name="announcements")
    op.drop_table("announcements")
