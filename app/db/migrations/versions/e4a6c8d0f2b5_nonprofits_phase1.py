"""NP-1/NP-2: nonprofits phase 1 (IRS EO BMF, Pub 78, revocation list, 990-N; CRA List of
charities T3010 2013-2025): nonprofits, nonprofit_status_events, nonprofit_returns,
nonprofit_financials, nonprofit_comp_bands, nonprofit_grants, nonprofit_source_files.

Revision ID: e4a6c8d0f2b5
Revises: d0f2a4b6c8e1
"""

import sqlalchemy as sa
from alembic import op

from app.db.types import UTCDateTime

revision = "e4a6c8d0f2b5"
down_revision = "d0f2a4b6c8e1"
branch_labels = None
depends_on = None


def _t(name: str, nullable: bool = True) -> sa.Column:
    return sa.Column(name, sa.Text(), nullable=nullable)


def _money(name: str) -> sa.Column:
    return sa.Column(name, sa.Numeric(20, 2), nullable=True)


def upgrade() -> None:
    op.create_table(
        "nonprofit_source_files",
        sa.Column("name", sa.Text(), primary_key=True),
        _t("source", False),
        _t("release", False),
        _t("citation", False),
        _t("attribution", False),
        sa.Column("published", sa.Date(), nullable=True),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("rows_read", sa.Integer(), nullable=False),
        sa.Column("rows_loaded", sa.Integer(), nullable=False),
        sa.Column("rows_rejected", sa.Integer(), nullable=False),
        sa.Column("loaded_at", UTCDateTime(), nullable=False),
    )
    op.create_table(
        "nonprofits",
        sa.Column("np_key", sa.Text(), primary_key=True),
        sa.Column("country", sa.String(2), nullable=False),
        sa.Column("ein", sa.String(9), nullable=True, unique=True),
        sa.Column("bn", sa.String(15), nullable=True, unique=True),
        sa.Column("bn9", sa.String(9), nullable=True),
        _t("legal_name", False),
        _t("sort_name"),
        _t("operating_name"),
        _t("address_line1"),
        _t("address_line2"),
        _t("city"),
        _t("region"),
        _t("postal_code"),
        _t("country_code"),
        sa.Column("identity_rank", sa.Integer(), nullable=False),
        _t("identity_citation", False),
        _t("identity_file", False),
        _t("subsection"),
        _t("classification"),
        _t("affiliation"),
        _t("foundation_code"),
        _t("deductibility_code"),
        _t("organization_code"),
        _t("activity_codes"),
        _t("exempt_status_code"),
        _t("group_exemption"),
        _t("filing_req_code"),
        _t("pf_filing_req_code"),
        _t("accounting_period"),
        _t("ntee_code"),
        _t("ruling_yyyymm"),
        _t("bmf_tax_period"),
        _money("bmf_asset_amt"),
        _money("bmf_income_amt"),
        _money("bmf_revenue_amt"),
        _t("bmf_amounts_label"),
        _t("bmf_citation"),
        _t("bmf_file"),
        _t("pub78_deductibility"),
        _t("pub78_citation"),
        _t("pub78_file"),
        _t("cra_category"),
        _t("cra_sub_category"),
        _t("cra_designation"),
        sa.Column("cra_ident_year", sa.Integer(), nullable=True),
        _t("attribution"),
        _t("status", False),
        sa.Column("status_as_of", sa.Date(), nullable=True),
        _t("status_citation"),
        _t("quality_status", False),
        _t("quality_notes"),
        sa.Column("first_detected_at", UTCDateTime(), nullable=False),
        sa.Column("processed_at", UTCDateTime(), nullable=False),
    )
    op.create_index("ix_nonprofits_bn9", "nonprofits", ["bn9"])
    op.create_index("ix_nonprofits_country_region", "nonprofits", ["country", "region"])
    op.create_index("ix_nonprofits_ntee", "nonprofits", ["ntee_code"])
    op.create_table(
        "nonprofit_status_events",
        sa.Column("event_key", sa.Text(), primary_key=True),
        _t("np_key", False),
        _t("event_type", False),
        sa.Column("effective_date", sa.Date(), nullable=True),
        _t("effective_date_raw"),
        sa.Column("posted_date", sa.Date(), nullable=True),
        _t("posted_date_raw"),
        _t("details"),
        _t("citation", False),
        _t("source_file", False),
        sa.Column("first_detected_at", UTCDateTime(), nullable=False),
        sa.Column("processed_at", UTCDateTime(), nullable=False),
    )
    op.create_index(
        "ix_np_status_events_key", "nonprofit_status_events", ["np_key", "effective_date"]
    )
    op.create_table(
        "nonprofit_returns",
        sa.Column("return_key", sa.Text(), primary_key=True),
        _t("np_key", False),
        sa.Column("country", sa.String(2), nullable=False),
        _t("form_type", False),
        _t("form_id"),
        sa.Column("tax_year", sa.Integer(), nullable=True),
        sa.Column("period_start", sa.Date(), nullable=True),
        sa.Column("period_end", sa.Date(), nullable=True),
        _t("section_used"),
        _t("name_as_filed"),
        sa.Column("terminated", sa.Boolean(), nullable=True),
        _t("website"),
        sa.Column("director_count", sa.Integer(), nullable=True),
        _t("program_areas"),
        _t("details"),
        _t("row_hashes"),
        _t("mapping_version", False),
        _t("quality_status", False),
        _t("citation", False),
        _t("attribution", False),
        _t("source_file", False),
        sa.Column("first_detected_at", UTCDateTime(), nullable=False),
        sa.Column("processed_at", UTCDateTime(), nullable=False),
    )
    op.create_index("ix_np_returns_key_period", "nonprofit_returns", ["np_key", "period_end"])
    op.create_table(
        "nonprofit_financials",
        sa.Column("observation_key", sa.Text(), primary_key=True),
        _t("return_key", False),
        _t("np_key", False),
        _t("concept"),
        _t("line_code"),
        _t("source_line"),
        _money("value"),
        _t("value_raw"),
        _t("unit", False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("derived", sa.Boolean(), nullable=False),
        _t("derivation"),
        _t("mapping_version", False),
        _t("quality_status", False),
        _t("citation", False),
        _t("source_file", False),
    )
    op.create_index("ix_np_financials_return", "nonprofit_financials", ["return_key"])
    op.create_index(
        "ix_np_financials_concept", "nonprofit_financials", ["np_key", "concept", "period_end"]
    )
    op.create_table(
        "nonprofit_comp_bands",
        sa.Column("return_key", sa.Text(), primary_key=True),
        _t("np_key", False),
        sa.Column("period_end", sa.Date(), nullable=False),
        *[
            sa.Column(c, sa.Integer(), nullable=True)
            for c in (
                "full_time_positions",
                "band_1_39999",
                "band_40000_79999",
                "band_80000_119999",
                "band_120000_159999",
                "band_160000_199999",
                "band_200000_249999",
                "band_250000_299999",
                "band_300000_349999",
                "band_350000_plus",
                "part_time_count",
            )
        ],
        _money("part_time_compensation"),
        _money("total_compensation"),
        _t("raw", False),
        _t("quality_status", False),
        _t("citation", False),
        _t("source_file", False),
    )
    op.create_index("ix_np_comp_bands_key", "nonprofit_comp_bands", ["np_key", "period_end"])
    op.create_table(
        "nonprofit_grants",
        sa.Column("grant_key", sa.Text(), primary_key=True),
        _t("return_key", False),
        _t("np_key", False),
        sa.Column("period_end", sa.Date(), nullable=False),
        _t("recipient_kind", False),
        _t("recipient_name"),
        _t("recipient_bn"),
        _t("recipient_np_key"),
        sa.Column("associated", sa.Boolean(), nullable=True),
        _t("city"),
        _t("region"),
        _money("cash"),
        _t("cash_raw"),
        _money("non_cash"),
        _t("non_cash_raw"),
        sa.Column("currency", sa.String(3), nullable=False),
        _t("citation", False),
        _t("source_file", False),
    )
    op.create_index("ix_np_grants_return", "nonprofit_grants", ["return_key"])
    op.create_index("ix_np_grants_grantor", "nonprofit_grants", ["np_key", "period_end"])
    op.create_index("ix_np_grants_recipient", "nonprofit_grants", ["recipient_np_key"])


def downgrade() -> None:
    for table in (
        "nonprofit_grants",
        "nonprofit_comp_bands",
        "nonprofit_financials",
        "nonprofit_returns",
        "nonprofit_status_events",
        "nonprofits",
        "nonprofit_source_files",
    ):
        op.drop_table(table)
