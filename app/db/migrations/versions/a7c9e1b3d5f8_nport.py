"""Q-05: nport_funds, nport_holdings, nport_files (the SEC's Form N-PORT data sets: equity
holdings matched to companies here, plus fund metadata). Filled by scripts/load_nport.py.

Revision ID: a7c9e1b3d5f8
Revises: f6c8e0a2b4d7
"""

import sqlalchemy as sa
from alembic import op

revision = "a7c9e1b3d5f8"
down_revision = "f6c8e0a2b4d7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "nport_funds",
        sa.Column("accession_number", sa.String(25), primary_key=True),
        sa.Column("form", sa.Text(), nullable=False),
        sa.Column("filing_date", sa.Date(), nullable=False),
        sa.Column("report_date", sa.Date(), nullable=False),
        sa.Column("registrant_cik", sa.String(10), nullable=False),
        sa.Column("registrant_name", sa.Text(), nullable=True),
        sa.Column("series_id", sa.Text(), nullable=True),
        sa.Column("series_name", sa.Text(), nullable=True),
        sa.Column("net_assets", sa.Numeric(), nullable=True),
        sa.Column("source_file", sa.Text(), nullable=False),
    )
    op.create_index("ix_nport_funds_series_date", "nport_funds", ["series_id", "report_date"])
    op.create_table(
        "nport_holdings",
        sa.Column("accession_number", sa.String(25), primary_key=True),
        sa.Column("holding_id", sa.BigInteger(), primary_key=True),
        sa.Column("cik", sa.String(10), nullable=False),
        sa.Column("matched_by", sa.Text(), nullable=False),
        sa.Column("cusip", sa.String(9), nullable=True),
        sa.Column("issuer_name", sa.Text(), nullable=True),
        sa.Column("title", sa.Text(), nullable=True),
        sa.Column("balance", sa.Numeric(), nullable=True),
        sa.Column("unit", sa.Text(), nullable=True),
        sa.Column("currency_code", sa.String(3), nullable=True),
        sa.Column("value_usd", sa.Numeric(), nullable=True),
        sa.Column("percentage", sa.Numeric(), nullable=True),
        sa.Column("payoff_profile", sa.Text(), nullable=True),
        sa.Column("asset_cat", sa.Text(), nullable=False),
    )
    op.create_index("ix_nport_holdings_cik", "nport_holdings", ["cik"])
    op.create_table(
        "nport_files",
        sa.Column("name", sa.Text(), primary_key=True),
        sa.Column("published", sa.Date(), nullable=False),
        sa.Column("filings", sa.Integer(), nullable=False),
        sa.Column("holdings", sa.Integer(), nullable=False),
        sa.Column("equities", sa.Integer(), nullable=False),
        sa.Column("matched", sa.Integer(), nullable=False),
        sa.Column("loaded_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("nport_files")
    op.drop_index("ix_nport_holdings_cik", table_name="nport_holdings")
    op.drop_table("nport_holdings")
    op.drop_index("ix_nport_funds_series_date", table_name="nport_funds")
    op.drop_table("nport_funds")
