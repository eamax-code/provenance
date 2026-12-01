"""P-01b: cover_share_classes (the share classes on the cover of each company's latest 10-K or
10-Q, from the filing's cover report). Filled by scripts/load_cover_classes.py.

Revision ID: c9e1f3a5b7d0
Revises: b8d0f2a4c6e9
"""

import sqlalchemy as sa
from alembic import op

revision = "c9e1f3a5b7d0"
down_revision = "b8d0f2a4c6e9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "cover_share_classes",
        sa.Column("cik", sa.String(10), primary_key=True),
        sa.Column("accession_number", sa.String(25), nullable=False),
        sa.Column("form_type", sa.Text(), nullable=False),
        sa.Column("filing_date", sa.Date(), nullable=False),
        sa.Column("classes", sa.Integer(), nullable=False),
        sa.Column("class_counts", sa.Text(), nullable=False),
        sa.Column("undimensioned", sa.Numeric(), nullable=True),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("cover_share_classes")
