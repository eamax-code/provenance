"""G-1g (PM, 13 Dec 2026): cover_securities, each Section 12(b) class a 10-K or 10-Q cover lists
(dei:Security12bTitle, TradingSymbol, SecurityExchangeName as tagged), from the SEC's Financial
Statement and Notes data sets.

Revision ID: ae5ac19e543a
Revises: 9e8235ff10dd
"""

import sqlalchemy as sa
from alembic import op

revision = "ae5ac19e543a"
down_revision = "9e8235ff10dd"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "cover_securities",
        sa.Column("accession_number", sa.String(25), primary_key=True),
        sa.Column("context", sa.Text(), primary_key=True),
        sa.Column("cik", sa.String(10), nullable=False),
        sa.Column("form_type", sa.Text(), nullable=False),
        sa.Column("filed_date", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=True),
        sa.Column("class_member", sa.Text(), nullable=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("symbol", sa.Text(), nullable=True),
        sa.Column("exchange", sa.Text(), nullable=True),
        sa.Column("source", sa.Text(), nullable=False),
    )
    op.create_index("ix_cover_securities_cik_filed", "cover_securities", ["cik", "filed_date"])


def downgrade() -> None:
    op.drop_index("ix_cover_securities_cik_filed", table_name="cover_securities")
    op.drop_table("cover_securities")
