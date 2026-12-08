"""NP-5b: nonprofits.name_folded, the folded names stored (a generated column), and the name
search index rebuilt on it.

Revision ID: d4f6b8c0e2a5
Revises: b2d4f6a8c0e1
"""

from alembic import op

revision = "d4f6b8c0e2a5"
down_revision = "b2d4f6a8c0e1"
branch_labels = None
depends_on = None


NAME_SQL = "lower(translate(coalesce(legal_name, '') || ' ' || coalesce(operating_name, '') || ' ' || coalesce(alt_names, ''), 'ÀÁÂÃÄÅÇÈÉÊËÌÍÎÏÑÒÓÔÕÖÙÚÛÜÝàáâãäåçèéêëìíîïñòóôõöùúûüýÿ-/,.()''’', 'AAAAAACEEEEIIIINOOOOOUUUUYaaaaaaceeeeiiiinooooouuuuyy      '))"  # noqa: E501


def upgrade() -> None:
    # Postgres only: a stored generated column needs translate(), which a bare SQLite connection
    # lacks (the test suite's tables come from the models, with the SQLite shim registered)
    if op.get_bind().dialect.name != "postgresql":
        return
    # NAME_SQL is frozen above: the expression as it was at this revision
    op.execute(f"ALTER TABLE nonprofits ADD COLUMN name_folded text "
               f"GENERATED ALWAYS AS ({NAME_SQL}) STORED")  # fmt: skip
    op.execute("DROP INDEX IF EXISTS ix_nonprofits_name_trgm")
    op.execute("CREATE INDEX ix_nonprofits_name_folded_trgm ON nonprofits "
               "USING gin (name_folded gin_trgm_ops)")  # fmt: skip


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("DROP INDEX IF EXISTS ix_nonprofits_name_folded_trgm")
    op.execute("ALTER TABLE nonprofits DROP COLUMN IF EXISTS name_folded")
    op.execute(f"CREATE INDEX ix_nonprofits_name_trgm ON nonprofits "
               f"USING gin (({NAME_SQL}) gin_trgm_ops)")  # fmt: skip
