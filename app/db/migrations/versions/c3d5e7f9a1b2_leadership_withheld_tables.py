"""Leadership withheld slots and their 8-K texts (F-038, PM 23 Dec): create-only.

leadership_withheld: the slots an 8-K item 5.02 reports a change in, seeded from the reviewed
app/data/leadership_withheld.csv and replaced nightly (with refusal guards) by the frozen builder.
leadership_8k_text: the item 5.02 texts the builder reads, besides filing_sections; read by the
builder alone (news and search never see it).

Revision ID: c3d5e7f9a1b2
Revises: ae5ac19e543a
"""

import sqlalchemy as sa
from alembic import op

revision = "c3d5e7f9a1b2"
down_revision = "ae5ac19e543a"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "leadership_withheld",
        sa.Column("cik", sa.String(10), primary_key=True),
        sa.Column("role", sa.String(10), primary_key=True),
        sa.Column("owner_cik", sa.String(10), primary_key=True),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("after", sa.Date(), nullable=False),
        sa.Column("filing_date", sa.Date(), nullable=False),
        sa.Column("accession_number", sa.String(25), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.Column("built_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("builder_sha", sa.Text(), nullable=False),
    )
    op.create_table(
        "leadership_8k_text",
        sa.Column("accession_number", sa.String(25), primary_key=True),
        sa.Column("item", sa.String(10), primary_key=True),
        sa.Column("cik", sa.String(10), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("fetched_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_leadership_8k_text_cik", "leadership_8k_text", ["cik"])


def downgrade() -> None:
    op.drop_index("ix_leadership_8k_text_cik", table_name="leadership_8k_text")
    op.drop_table("leadership_8k_text")
    op.drop_table("leadership_withheld")
