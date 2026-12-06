"""AV-5: reported earnings by period (docs/contracts/earnings.md): diluted EPS and revenue as
filed, and the 8-K Item 2.02 release that first stated them, with when it was published.

Reported figures only: no estimate, consensus or surprise exists anywhere in the response.
- release: the earnings release that first stated the period's diluted EPS (first_reported, E-2,
  same start, end and value: a full year ending on the quarter's last day is not the quarter),
  else its revenue; else the earliest 8-K with Item 2.02 filed after the period ended and no later
  than the 10-Q or 10-K (matched: false, no release figure). time_of_day compares the 8-K's EDGAR
  acceptance time with 09:30-16:00 America/New_York; a press release can reach the wire minutes
  earlier, which the time_basis says.
- eps_diluted: the release's figure (only where first_reported matched it, never a non-GAAP one);
  eps_diluted_filed: the 10-Q or 10-K figure, restated_later when a later filing changed it.
- as_of: only what had been filed by that date (a later release is not shown).
"""

from __future__ import annotations

from datetime import date
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Company, Filing, FinancialFact, FirstReported
from app.services import periods
from app.services.releases import EARNINGS_ITEM
from app.services.sec_client import filing_index_url

NY = ZoneInfo("America/New_York")
TIME_BASIS = "8-K acceptance time vs 09:30-16:00 America/New_York"
DISCLAIMER = "Reported figures only. No estimates or surprise. Not investment advice."
RELEASE_WITHIN_DAYS = 130
NOTES = [
    "Each figure is as the company reported it: the release figure where its earnings release "
    "stated it, and the 10-Q or 10-K figure. No estimate, consensus or surprise is given.",
    "time_of_day is from the 8-K's acceptance by EDGAR; a press release may reach the wire "
    "minutes before.",
]


def time_of_day(accepted_at) -> str | None:
    if accepted_at is None:
        return None
    t = accepted_at.astimezone(NY)
    minutes = t.hour * 60 + t.minute
    if minutes < 9 * 60 + 30:
        return "pre-market"
    if minutes >= 16 * 60:
        return "post-market"
    return "during-market"


def _latest(rows: list[FinancialFact]) -> dict[date, list[FinancialFact]]:
    by_end: dict[date, list[FinancialFact]] = {}
    for f in rows:
        by_end.setdefault(f.period_end, []).append(f)
    for v in by_end.values():
        v.sort(key=lambda f: (f.filed_date or date.min, f.accession_number or ""))
    return by_end


def _release(db: Session, cik: str, accession: str) -> Filing | None:
    return db.scalar(select(Filing).where(Filing.cik == cik, Filing.accession_number == accession))


def build(db: Session, company: Company, period: str = "quarterly", limit: int = 8,
          as_of: date | None = None) -> dict:  # fmt: skip
    cik = company.cik
    pclass = "quarterly" if period == "quarterly" else "annual"
    q = select(FinancialFact).where(
        FinancialFact.cik == cik, FinancialFact.metric.in_(("eps_diluted", "revenue")),
        FinancialFact.period_class == pclass, FinancialFact.derived.is_(False),
        FinancialFact.quality_status.in_(("ok", "partial")))  # fmt: skip
    if as_of:
        q = q.where(FinancialFact.filed_date <= as_of)
    facts = list(db.scalars(q))
    eps = _latest([f for f in facts if f.metric == "eps_diluted"])
    rev = _latest([f for f in facts if f.metric == "revenue"])
    conv = periods.convention(company)
    fr_rows = list(db.scalars(select(FirstReported).where(
        FirstReported.cik == cik,
        FirstReported.metric.in_(("eps_diluted", "revenue")))))  # fmt: skip
    if as_of:
        fr_rows = [r for r in fr_rows if r.release_filing_date <= as_of]
    first: dict[tuple, list] = {}
    for r in sorted(fr_rows, key=lambda r: r.release_filing_date):
        first.setdefault((r.metric, r.period_start, r.period_end), []).append(r)

    def stated(metric: str, end: date, filed) -> FirstReported | None:
        """The earliest release that stated this period's own first-filed value: the same start
        and end (the full year ending on the quarter's last day is another period) and the same
        value."""
        if filed is None:
            return None
        v = float(filed.value)
        rows = first.get((metric, filed.period_start, end), [])
        return next((r for r in rows if float(r.value) == v), None)

    data = []
    for end in sorted(eps, reverse=True)[:limit]:
        e_rows = eps[end]
        e = e_rows[0]  # the period's own report (the first filing of the figure)
        latest = e_rows[-1]
        r_rows = rev.get(end) or []
        fr_eps = stated("eps_diluted", end, e)
        fr_rev = stated("revenue", end, r_rows[0] if r_rows else None)
        rel, matched = None, False
        anchor = fr_eps or fr_rev
        if anchor is not None:
            rel, matched = _release(db, cik, anchor.release_accession), True
        else:
            cands = list(db.scalars(select(Filing).where(
                Filing.cik == cik, Filing.form_type.in_(("8-K", "8-K/A")),
                Filing.items.like(f"%{EARNINGS_ITEM}%"), Filing.filing_date > end,
                Filing.filing_date <= (e.filed_date or end))
                .order_by(Filing.filing_date)))  # fmt: skip
            cands = [c for c in cands if (c.filing_date - end).days <= RELEASE_WITHIN_DAYS
                     and (as_of is None or c.filing_date <= as_of)]  # fmt: skip
            rel = cands[0] if cands else None
        release = None
        if rel is not None:
            release = {"form": rel.form_type,
                       "items": [i.strip() for i in (rel.items or "").split(",") if i.strip()],
                       "filed_date": rel.filing_date.isoformat() if rel.filing_date else None,
                       "accepted_at": rel.accepted_at.isoformat().replace("+00:00", "Z")
                       if rel.accepted_at else None,
                       "time_of_day": time_of_day(rel.accepted_at), "time_basis": TIME_BASIS,
                       "matched": matched, "accession_number": rel.accession_number,
                       "source_url": filing_index_url(cik, rel.accession_number)}  # fmt: skip
        row = {
            "period_label": periods.label(end, pclass, conv),
            "period_start": e.period_start.isoformat() if e.period_start else None,
            "period_end": end.isoformat(),
            "calendar_period": periods.calendar_period(e.period_start, end, pclass),
            "release": release,
            "eps_diluted": {"value": float(fr_eps.value), "unit": fr_eps.unit,
                            "first_reported": True, "stated_as": fr_eps.stated_as,
                            "evidence": fr_eps.evidence, "release_url": fr_eps.release_url}
            if fr_eps else None,
            "eps_diluted_filed": {"value": float(latest.value), "unit": latest.unit,
                                  "form": latest.form_type,
                                  "filed_date": latest.filed_date.isoformat()
                                  if latest.filed_date else None,
                                  "accession_number": latest.accession_number,
                                  "source_url": latest.source_url,
                                  "restated_later": any(float(x.value) != float(e.value)
                                                        for x in e_rows[1:])},
            "revenue": None,
            "derived": False,
        }  # fmt: skip
        if r_rows:
            rv = r_rows[-1]
            row["revenue"] = {"value": float(rv.value), "unit": rv.unit,
                              "first_reported": fr_rev is not None,
                              "form": rv.form_type, "accession_number": rv.accession_number,
                              "source_url": rv.source_url}  # fmt: skip
        data.append(row)
    currency = next((d["eps_diluted_filed"]["unit"].split("/")[0] for d in data), None)
    return {"cik": cik, "period": period, "as_of": as_of.isoformat() if as_of else None,
            "currency": currency, "data": data,
            "labels": {"disclaimer": DISCLAIMER}, "notes": list(NOTES)}  # fmt: skip
