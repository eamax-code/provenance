"""D-08: filing_entities (the registrant a combined filing's company facts belong to: the CIK in
the undimensioned dei:EntityCentralIndexKey of its cover report). Filled by the facts loader and
scripts/d08_recredit_combined.py.

Revision ID: d0f2a4b6c8e1
Revises: c9e1f3a5b7d0
"""

import sqlalchemy as sa
from alembic import op

revision = "d0f2a4b6c8e1"
down_revision = "c9e1f3a5b7d0"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "filing_entities",
        sa.Column("accession_number", sa.String(25), primary_key=True),
        sa.Column("default_cik", sa.String(10), nullable=True),
        sa.Column("read_cik", sa.String(10), nullable=True),
        sa.Column("read_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("filing_entities")
