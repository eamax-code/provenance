"""NP-5: a trigram index on the folded nonprofit name (legal and operating), for search.

Revision ID: a1c3e5f7b9d2
Revises: e4a6c8d0f2b5
"""

from alembic import op

revision = "a1c3e5f7b9d2"
down_revision = "e4a6c8d0f2b5"
branch_labels = None
depends_on = None


NAME_SQL = "lower(translate(coalesce(legal_name, '') || ' ' || coalesce(operating_name, ''), 'ÀÁÂÃÄÅÇÈÉÊËÌÍÎÏÑÒÓÔÕÖÙÚÛÜÝàáâãäåçèéêëìíîïñòóôõöùúûüýÿ-/,.()''’', 'AAAAAACEEEEIIIINOOOOOUUUUYaaaaaaceeeeiiiinooooouuuuyy      '))"  # noqa: E501


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    # NAME_SQL is frozen above: the search expression as it was at this revision
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.execute(f"CREATE INDEX IF NOT EXISTS ix_nonprofits_name_trgm ON nonprofits "
               f"USING gin (({NAME_SQL}) gin_trgm_ops)")  # fmt: skip


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("DROP INDEX IF EXISTS ix_nonprofits_name_trgm")
