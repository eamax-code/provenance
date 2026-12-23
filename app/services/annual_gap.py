"""F-051 (QA, 23 Dec): an annual report filed but whose figures are not in SEC's data feed.

SEC's companyfacts carries a 20-F's or 40-F's statement figures only once SEC has taken in the
filing's XBRL; on 23 Dec Toyota's 20-F of 10 Jun 2026 and TSMC's of 16 Apr 2026 had only their
cover facts there (about 280 annual filers so). The company's latest year then looks like the one
before, and "missing values mean no mappable figure was filed" would be untrue. This finds the case
so the overview can say so, with the filing's link; it never guesses a figure.
"""

from __future__ import annotations

from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import Filing, FinancialFact

# the original reports (an amendment may carry no figures); 20-F and 40-F only at launch (PM,
# 23 Dec): for a 10-K without those figures "not yet in SEC's data feed" may be the wrong reason
ANNUAL_FORMS = ("20-F", "40-F")
CORE = ("revenue", "net_income", "total_assets")  # a report with statements carries one of these


def latest_annual_not_in_feed(db: Session, cik: str, as_of: date | None = None) -> dict | None:
    """{form, period_end, filed_at, archives_url} for the company's latest annual report when its
    period ends after the latest annual revenue, net income or total assets held and none of
    those came from it; None otherwise (also for a company with no such figure at all)."""
    q = select(Filing).where(Filing.cik == cik, Filing.form_type.in_(ANNUAL_FORMS),
                             Filing.report_date.is_not(None))  # fmt: skip
    if as_of:
        q = q.where(Filing.filing_date <= as_of)
    latest = db.scalars(q.order_by(Filing.filing_date.desc(),
                                   Filing.accession_number.desc()).limit(1)).first()  # fmt: skip
    if latest is None:
        return None
    f = FinancialFact
    held = select(func.max(f.period_end)).where(
        f.cik == cik, f.period_class == "annual", f.metric.in_(CORE),
        f.quality_status.in_(("ok", "partial")))  # fmt: skip
    if as_of:
        held = held.where(f.filed_date <= as_of)
    pe = db.scalar(held)
    if pe is None or latest.report_date <= pe:
        return None
    if db.scalar(select(f.id).where(f.cik == cik, f.accession_number == latest.accession_number,
                                    f.metric.in_(CORE)).limit(1)):  # fmt: skip
        return None
    return {"form": latest.form_type, "period_end": latest.report_date.isoformat(),
            "filed_at": latest.filing_date.isoformat() if latest.filing_date else None,
            "archives_url": latest.source_url}  # fmt: skip


# shown to readers on the company page and its brief: no field names (ui, 23 Dec)
NOTE = ("Figures are as reported in the company's annual reports; each links to its filing on "
        "sec.gov. The latest annual report's figures are not yet in SEC's data feed; other "
        "missing values mean no mappable figure was filed, not that there is none.")  # fmt: skip
