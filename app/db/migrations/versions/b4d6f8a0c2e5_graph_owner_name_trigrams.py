"""Trigram index on reporting owners' names, for the graph's people typeahead (G-1,
GET /v1/graph/nodes): an ILIKE over 1.1 million Form 3/4/5 rows took about a second without it.

PostgreSQL only: other databases (the test suite's SQLite) skip it.

Revision ID: b4d6f8a0c2e5
Revises: c3e5a7b9d1f4
"""

from alembic import op

revision = "b4d6f8a0c2e5"
down_revision = "c3e5a7b9d1f4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_insider_filings_owner_name_trgm "
        "ON insider_filings USING gin (lower(owner_name) gin_trgm_ops)"
    )


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("DROP INDEX IF EXISTS ix_insider_filings_owner_name_trgm")
