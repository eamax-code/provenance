"""issuer_cusip_rejects: CUSIP-to-company links taken out of issuer_cusips, kept with the reason
(the placeholder CUSIP 000000000, 2026-12-01). Filled by scripts/retract_cusips.py.

Revision ID: b8d0f2a4c6e9
Revises: a7c9e1b3d5f8
"""

import sqlalchemy as sa
from alembic import op

revision = "b8d0f2a4c6e9"
down_revision = "a7c9e1b3d5f8"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "issuer_cusip_rejects",
        sa.Column("cusip", sa.String(9), primary_key=True),
        sa.Column("cik", sa.String(10), primary_key=True),
        sa.Column("class_title", sa.Text(), nullable=True),
        sa.Column("method", sa.Text(), nullable=False),
        sa.Column("accession_number", sa.String(25), nullable=True),
        sa.Column("filing_date", sa.Date(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("rejected_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("issuer_cusip_rejects")
