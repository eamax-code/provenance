"""G-1d: the "no longer subject to Section 16" box of each Form 3, 4 or 5, kept on its owner
rows (NOT_SUBJECT_SEC16 in the SEC's quarterly insider data sets, notSubjectToSection16 in the
filing's XML). Null where it was not read: rows loaded before this column, filled by
scripts/backfill_sec16_box.py.

Revision ID: a7c9e1b3d5f6
Revises: b4d6f8a0c2e5
"""

import sqlalchemy as sa
from alembic import op

revision = "a7c9e1b3d5f6"
down_revision = "b4d6f8a0c2e5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("insider_filings", sa.Column("not_subject_sec16", sa.Boolean(), nullable=True))


def downgrade() -> None:
    op.drop_column("insider_filings", "not_subject_sec16")
