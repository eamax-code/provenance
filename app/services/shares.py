"""AV-6: a company's share counts over time (docs/contracts/shares.md): the cover count of each
10-K and 10-Q (dated at the cover date), the weighted average basic and diluted shares of each
period, and the classes on the latest cover, each with its filing.

- Every figure is as first filed. A later filing that changed a period's weighted shares (a split
  restates them) is flagged restated_later; the figure is not replaced.
- split_basis says whether a figure is on the share basis of the reference date (after every
  reviewed split, app/data/splits_reviewed.csv) or from before a split, with the splits since and
  the factor that puts it on the current basis. The figure itself is never adjusted.
- Class counts come from the cover report as printed, which may be scaled (in millions). They are
  given only when their sum, read at one scale, is within CLASS_TOLERANCE of the latest weighted
  basic shares; the scale used is stated. Otherwise classes is null with the reason.
"""

from __future__ import annotations

import json
import re
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Company, CoverShareClasses, FinancialFact
from app.services import periods
from app.services.sec_client import filing_index_url

CLASS_TOLERANCE = 0.05
SCALES = {1: None, 1_000: "thousands", 1_000_000: "millions"}
WEIGHTED_WITHIN_DAYS = 200  # the weighted figure a cover's classes are checked against
NOTES = [
    "Cover counts are as of the cover date, after the period end. Weighted shares are the "
    "period's average. Each figure is as first filed, with its filing.",
    "split_basis: current is on the share basis of today (or as_of); pre_split figures are "
    "from before the splits listed, and factor_to_current puts them on today's basis; unknown "
    "figures are from before a change that looks like a split not yet reviewed "
    "(possible_split). No figure is adjusted.",
    "Class counts are shown only where they reconcile with the reported weighted shares.",
]
ANNUAL_ONLY = ("This company reports weighted shares for its fiscal years only (a 20-F or 40-F "
               "filer, for one): use period=annual.")  # fmt: skip


def _basis(on: date, splits: list[dict]) -> dict:
    after = [s for s in splits if s["first"] > on]
    if any(s["first"] <= on <= s["last"] and s["first"] != s["last"] for s in splits):
        return {"split_basis": "unknown"}  # a split dated to a month that holds this date
    if not after:
        return {"split_basis": "current"}
    factor = 1.0
    for s in after:
        factor *= s["factor"]
    return {"split_basis": "pre_split", "splits_since": [s["hint"] for s in after],
            "factor_to_current": round(factor, 6)}  # fmt: skip


def jumps(points: list[tuple[date, float]], splits: list[dict]) -> list[tuple[date, date]]:
    """(before, after) dates of each change between consecutive figures that looks like a split
    (the statements' rule: at least SPLIT_MIN_FACTOR, within SPLIT_INTEGER_TOLERANCE of a whole
    ratio) and that no reviewed split dated between them explains."""
    from app.services.statements import SPLIT_INTEGER_TOLERANCE, SPLIT_MIN_FACTOR

    out = []
    pts = [(d, v) for d, v in points if v and v > 0]
    for (da, a), (db, b) in zip(pts, pts[1:], strict=False):
        if da == db:  # one filing states both: one basis
            continue
        f = max(a / b, b / a)
        if f < SPLIT_MIN_FACTOR or abs(f / round(f) - 1) > SPLIT_INTEGER_TOLERANCE:
            continue
        if not any(da < s["last"] and s["first"] <= db for s in splits):
            out.append((da, db))
    return out


def _first_filed(rows: list[FinancialFact]) -> dict[tuple, list[FinancialFact]]:
    out: dict[tuple, list[FinancialFact]] = {}
    for f in rows:
        out.setdefault((f.period_start, f.period_end), []).append(f)
    for v in out.values():
        v.sort(key=lambda f: (f.filed_date or date.min, f.accession_number or ""))
    return out


def _filing(f: FinancialFact) -> dict:
    return {"form": f.form_type, "filed_date": f.filed_date.isoformat() if f.filed_date else None,
            "accession_number": f.accession_number, "source_url": f.source_url}  # fmt: skip


def classes(db: Session, cik: str, ref: date, weighted: list[FinancialFact]) -> dict | None:
    """The latest cover's classes (two or more), reconciled with the weighted basic shares."""
    row = db.get(CoverShareClasses, cik)
    if row is None or row.classes < 2 or row.filing_date > ref:
        return None
    counts = {k: Decimal(v) for k, v in json.loads(row.class_counts or "{}").items() if Decimal(v)}
    near = [f for f in weighted if f.filed_date and f.filed_date <= row.filing_date
            and (row.filing_date - f.period_end).days <= WEIGHTED_WITHIN_DAYS]  # fmt: skip
    out = {"form": row.form_type, "filed_date": row.filing_date.isoformat(),
           "accession_number": row.accession_number,
           "source_url": filing_index_url(cik, row.accession_number)}  # fmt: skip
    if not near:
        return {
            **out,
            "classes": None,
            "reason": "no reported weighted shares near the cover to check its scale",
        }
    check = max(near, key=lambda f: (f.period_end, f.filed_date))
    total = sum(counts.values())
    fits = [m for m in SCALES if abs(float(total) * m / float(check.value) - 1) <= CLASS_TOLERANCE]
    if len(fits) != 1:
        return {
            **out,
            "classes": None,
            "reason": "the class counts do not reconcile with the reported weighted shares",
        }
    m = fits[0]
    return {**out, "scale": SCALES[m] or "units",
            "checked_against": {"weighted_basic": float(check.value),
                                "period_end": check.period_end.isoformat(),
                                "accession_number": check.accession_number},
            "classes": [{"class": _class_name(k), "member": k, "shares": float(v * m)}
                        for k, v in counts.items()]}  # fmt: skip


def _class_name(member: str) -> str:
    """us-gaap_CommonClassAMember -> Common Class A."""
    name = member.split("_", 1)[-1].removesuffix("Member")
    return re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])", " ", name)


def build(db: Session, company: Company, period: str = "quarterly", since: date | None = None,
          as_of: date | None = None, today: date | None = None) -> dict:  # fmt: skip
    from app.services.statements import dated_splits

    cik = company.cik
    ref = as_of or today or date.today()
    splits = [s for s in dated_splits().get(cik, [])
              if s["last"] <= ref and date.fromisoformat(s["filed"]) <= ref]  # fmt: skip
    pclass = "quarterly" if period == "quarterly" else "annual"
    q = select(FinancialFact).where(
        FinancialFact.cik == cik, FinancialFact.derived.is_(False),
        FinancialFact.quality_status.in_(("ok", "partial")),
        FinancialFact.metric.in_(("shares_outstanding", "shares_basic_weighted",
                                  "shares_diluted_weighted")))  # fmt: skip
    if as_of:
        q = q.where(FinancialFact.filed_date <= as_of)
    facts = list(db.scalars(q))
    data = []
    seen = set()
    for f in sorted((f for f in facts if f.metric == "shares_outstanding"),
                    key=lambda f: (f.filed_date or date.min)):  # fmt: skip
        if (f.accession_number, f.period_end) in seen or (since and f.period_end < since):
            continue
        seen.add((f.accession_number, f.period_end))
        data.append({"date": f.period_end.isoformat(), "kind": "cover", "shares": float(f.value),
                     **_filing(f), **_basis(f.period_end, splits),
                     "_on": f.period_end})  # fmt: skip
    conv = periods.convention(company)
    weighted = {m: _first_filed([f for f in facts if f.metric == m and f.period_class == pclass])
                for m in ("shares_basic_weighted", "shares_diluted_weighted")}  # fmt: skip
    keys = set(weighted["shares_basic_weighted"]) | set(weighted["shares_diluted_weighted"])
    for start, end in keys:
        if since and end < since:
            continue
        b = weighted["shares_basic_weighted"].get((start, end)) or []
        d = weighted["shares_diluted_weighted"].get((start, end)) or []
        first = (b or d)[0]
        row = {"date": end.isoformat(), "kind": "weighted",
               "period_label": periods.label(end, pclass, conv),
               "period_start": start.isoformat() if start else None,
               "basic": float(b[0].value) if b else None,
               "diluted": float(d[0].value) if d else None, **_filing(first),
               "restated_later": any(float(x.value) != float(v[0].value)
                                     for v in (b, d) if v for x in v[1:]),
               **_basis(first.filed_date or end, splits),
               "_on": first.filed_date or end}  # fmt: skip
        if b and d and d[0].accession_number != b[0].accession_number:
            row["diluted_accession_number"] = d[0].accession_number
            row["diluted_source_url"] = d[0].source_url
        data.append(row)
    # a change that looks like a split no reviewed split explains: the figures before it are on
    # a basis this service cannot state (GeoVax: 15.2 million shares, then 544 thousand)
    cover_pts = sorted({(f.period_end, float(f.value)) for f in facts
                        if f.metric == "shares_outstanding"})  # fmt: skip
    basic_pts = [(v[0].filed_date or k[1], float(v[0].value))
                 for k, v in sorted(weighted["shares_basic_weighted"].items(),
                                    key=lambda kv: kv[0][1])]  # fmt: skip
    breaks = jumps(cover_pts, splits) + jumps(basic_pts, splits)
    for r in data:
        on = r.pop("_on")
        hit = [(a, b) for a, b in breaks if on <= a]
        if hit:
            a, b = min(hit, key=lambda x: x[1])
            for k in ("splits_since", "factor_to_current"):
                r.pop(k, None)
            r["split_basis"] = "unknown"
            r["possible_split"] = {"after": a.isoformat(), "by": b.isoformat()}
    data.sort(key=lambda r: (r["date"], r["kind"]), reverse=True)
    # every filing's figure: the classes are checked against the latest filed by the cover, on
    # the cover's share basis (a split restates the older ones)
    basic_q = [f for f in facts if f.metric == "shares_basic_weighted"
               and f.period_class in ("quarterly", "annual")]  # fmt: skip
    from app.services.valuation_inputs import share_basis

    basis, _, _ = share_basis(db, cik, ref, as_of)
    notes = list(NOTES)
    if pclass == "quarterly" and not keys and any(f.period_class == "annual" for f in basic_q):
        notes.append(ANNUAL_ONLY)
    return {"cik": cik, "period": period, "as_of": as_of.isoformat() if as_of else None,
            "share_basis": basis, "latest_cover_classes": classes(db, cik, ref, basic_q),
            "data": data,
            "splits": [{"ratio": s["hint"], "effective_date": s["date"]} for s in splits],
            "notes": notes}  # fmt: skip
