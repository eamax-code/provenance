"""F-042: index on financial_facts (metric, period_class, unit, period_end), for point-in-time
(as_of) screens, which read one metric across every company for a year. Without it the query
scans the table (11 to 17 s on the local database, 23 Dec). Index only.

Revision ID: f4a6c8e0b2d3
Revises: c3d5e7f9a1b2
"""

from alembic import op

revision = "f4a6c8e0b2d3"
down_revision = "c3d5e7f9a1b2"
branch_labels = None
depends_on = None

NAME = "ix_facts_metric_class_unit_period_end"
COLUMNS = "financial_facts (metric, period_class, unit, period_end)"


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        with op.get_context().autocommit_block():  # built without locking fact loads
            op.execute(f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {NAME} ON {COLUMNS}")
    else:
        op.execute(f"CREATE INDEX IF NOT EXISTS {NAME} ON {COLUMNS}")


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        with op.get_context().autocommit_block():
            op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {NAME}")
    else:
        op.execute(f"DROP INDEX IF EXISTS {NAME}")
