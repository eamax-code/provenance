"""P2-16: form25_notices (the class of securities each Form 25 or 25-NSE removes from listing).

Revision ID: c3e5a7b9d1f4
Revises: e5a7c9b1d3f6
"""

import sqlalchemy as sa
from alembic import op

from app.db.types import UTCDateTime

revision = "c3e5a7b9d1f4"
down_revision = "e5a7c9b1d3f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "form25_notices",
        sa.Column("accession_number", sa.String(25), primary_key=True),
        sa.Column("cik", sa.String(10), nullable=False),
        sa.Column("form_type", sa.Text(), nullable=False),
        sa.Column("filing_date", sa.Date(), nullable=False),
        sa.Column("exchange", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("rule_provision", sa.Text(), nullable=True),
        sa.Column("classes", sa.Text(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("created_at", UTCDateTime(), nullable=False),
    )
    op.create_index("ix_form25_notices_cik_filed", "form25_notices", ["cik", "filing_date"])


def downgrade() -> None:
    op.drop_index("ix_form25_notices_cik_filed", table_name="form25_notices")
    op.drop_table("form25_notices")
