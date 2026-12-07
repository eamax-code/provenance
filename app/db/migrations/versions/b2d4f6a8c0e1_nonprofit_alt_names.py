"""NP-5c: nonprofits.alt_names (fuller names from Pub 78 and the 990-N for names the master file
cuts short), and the name search index rebuilt over them.

Revision ID: b2d4f6a8c0e1
Revises: a1c3e5f7b9d2
"""

import sqlalchemy as sa
from alembic import op

revision = "b2d4f6a8c0e1"
down_revision = "a1c3e5f7b9d2"
branch_labels = None
depends_on = None


NAME_SQL = "lower(translate(coalesce(legal_name, '') || ' ' || coalesce(operating_name, '') || ' ' || coalesce(alt_names, ''), 'ÀÁÂÃÄÅÇÈÉÊËÌÍÎÏÑÒÓÔÕÖÙÚÛÜÝàáâãäåçèéêëìíîïñòóôõöùúûüýÿ-/,.()''’', 'AAAAAACEEEEIIIINOOOOOUUUUYaaaaaaceeeeiiiinooooouuuuyy      '))"  # noqa: E501


def upgrade() -> None:
    op.add_column("nonprofits", sa.Column("alt_names", sa.Text(), nullable=True))
    if op.get_bind().dialect.name != "postgresql":
        return
    # NAME_SQL is frozen above: the search expression as it was at this revision
    op.execute("DROP INDEX IF EXISTS ix_nonprofits_name_trgm")
    op.execute(f"CREATE INDEX ix_nonprofits_name_trgm ON nonprofits "
               f"USING gin (({NAME_SQL}) gin_trgm_ops)")  # fmt: skip


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP INDEX IF EXISTS ix_nonprofits_name_trgm")
    op.drop_column("nonprofits", "alt_names")
