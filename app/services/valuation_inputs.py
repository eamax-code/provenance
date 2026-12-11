"""P-01b: filed figures for a price the reader types (docs/contracts/valuation-inputs.md).

Only figures from the company's own filings, each with its concept, period and filing link. There
is no market price anywhere here: the page computes multiples in the browser. Flows are TTM by the
derived-quarter rule (app/services/ttm.py: four consecutive quarters, a Q4 not reported derived as
the fiscal year minus nine months, one unit, recent); per-share figures are the fiscal year's own,
never summed or derived; balances the latest within 15 months. A figure that cannot be given is
blank with a reason, never estimated.
"""

from __future__ import annotations

import json
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import (
    Company,
    CoverShareClasses,
    DividendFact,
    Filing,
    Filing13F,
    FinancialFact,
    Holding13F,
    IssuerCusip,
)
from app.services import cover_classes, periods, ttm
from app.services.notes import dev
from app.services.point_in_time import known_by

RECENT = timedelta(days=ttm.RECENT_DAYS)  # 15 months
MIN_CLASS_HOLDERS, CLASS_HOLDER_SHARE = 5, 0.10  # a share class's 13F following (share_basis)
OK = ttm.OK
FOREIGN_FORMS = ("20-F", "20-F/A", "40-F", "40-F/A")
ANNUAL_FORMS = ("10-K", "10-K/A", "10-KT", "10-KT/A", *FOREIGN_FORMS)
PERIODIC_FORMS = ("10-K", "10-K/A", "10-Q", "10-Q/A", "10-KT", "10-KT/A")
FLOWS = {  # key: metric
    "revenue_ttm": "revenue",
    "net_income_ttm": "net_income",
    "operating_cash_flow_ttm": "operating_cash_flow",
    "capex_ttm": "capex",
    "depreciation_amortization_ttm": "d_and_a",
    "operating_income_ttm": "operating_income",
}
BALANCES = {"total_equity": "stockholders_equity", "cash": "cash_and_equivalents"}
ORDER = ["shares_outstanding", "revenue_ttm", "net_income_ttm", "eps_diluted",
         "operating_cash_flow_ttm", "capex_ttm", "depreciation_amortization_ttm",
         "operating_income_ttm", "ebitda_ttm", "total_equity", "total_debt", "cash",
         "dividends_per_share"]  # fmt: skip
NOTES = [
    "Figures from the company's filings, as filed. Not market data. Not investment advice.",
    "TTM figures add the last four quarters; a quarter not reported blanks them.",
    "Debt here is long-term debt and its current portion; short-term borrowings and commercial "
    "paper are not included, so enterprise value may be understated.",
    dev(
        "net_income_ttm is NetIncomeLoss, attributable to the parent and before preferred "
        "dividends."
    ),  # fmt: skip
    dev("capex is positive as filed (a payment)."),
]


def _archives(cik: str, accession: str | None) -> str | None:
    if not accession:
        return None
    return (f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/"
            f"{accession.replace('-', '')}/{accession}-index.html")  # fmt: skip


def _unit(unit: str | None) -> str | None:
    return unit.replace("/shares", "/share") if unit else unit


def _currency(unit: str | None) -> str | None:
    """USD from USD or USD/shares; None for shares."""
    if not unit or unit.startswith("shares"):
        return None
    return unit.split("/")[0]


def _concept(f) -> str:
    return f"{f.source_taxonomy}:{f.source_tag}"


def _blank(reason: str, unit: str | None = None) -> dict:
    return {"value": None, "unit": unit, "currency": None,
            "period": {"start": None, "end": None, "label": None}, "concept": None,
            "derived": False, "formula": None, "inputs": [], "filing": None,
            "reason": reason}  # fmt: skip


def _filing(db: Session, cik: str, f) -> dict:
    form = f.form_type
    if form is None and f.accession_number:
        form = db.scalar(select(Filing.form_type)
                         .where(Filing.accession_number == f.accession_number))  # fmt: skip
    return {"form": form, "filed_date": f.filed_date.isoformat() if f.filed_date else None,
            "accession_number": f.accession_number,
            "source_url": _archives(cik, f.accession_number)}  # fmt: skip


def _part(cik: str, f) -> dict:
    """One quarter of a TTM; a derived Q4 lists the two filed figures it is subtracted from."""
    out = {"period_start": f.period_start.isoformat() if f.period_start else None,
           "period_end": f.period_end.isoformat(), "value": float(f.value), "concept": _concept(f),
           "derived": bool(f.derived), "accession_number": f.accession_number,
           "source_url": _archives(cik, f.accession_number)}  # fmt: skip
    if f.derived and isinstance(getattr(f, "derivation", None), dict):
        d = f.derivation
        out["formula"] = "the longer period minus the shorter one, both as filed"
        out["derived_from"] = [
            {"period_start": r.get("period_start"), "period_end": r.get("period_end"),
             "value": float(r["value"]) if r.get("value") is not None else None,
             "concept": f"{f.source_taxonomy}:{r.get('source_tag')}",
             "accession_number": r.get("accession_number"),
             "source_url": _archives(cik, r.get("accession_number"))}
            for r in (d.get("minuend") or {}, d.get("subtrahend") or {})
        ]  # fmt: skip
    return out


def _in_reporting_currency(rows: list, cur: str | None) -> list:
    """P-01d: where one period has rows in several currencies (a convenience translation beside
    the reported figure: Mango's USD beside its HKD), the reporting currency's; other periods,
    and rows with no currency (share counts), unchanged."""
    if not cur:
        return rows
    by_end: dict = {}
    for r in rows:
        by_end.setdefault(r.period_end, []).append(r)
    out = []
    for group in by_end.values():
        mine = [r for r in group if _currency(r.unit) in (cur, None)]
        out += mine or group
    return out


def _latest(rows):
    return max(rows, key=lambda r: (r.period_end, r.filed_date or date.min,
                                    r.accession_number or ""))  # fmt: skip


def _facts(db: Session, cik: str, metric: str, as_of: date | None, ref: date, model=FinancialFact,
           period_class: str | None = None, any_quality: bool = False) -> list:  # fmt: skip
    F = model
    q = select(F).where(F.cik == cik, F.metric == metric, F.derived.is_(False),
                        F.value.is_not(None), F.period_end <= ref)  # fmt: skip
    if not any_quality:
        q = q.where(F.quality_status.in_(OK))
    if period_class:
        q = q.where(F.period_class == period_class)
    if as_of:
        q = known_by(q, as_of, model=F)
    return list(db.scalars(q))


def _flow(db: Session, cik: str, metric: str, quarters: dict, ref: date, as_of,
          cur: str | None = None) -> dict:  # fmt: skip
    """TTM by ttm.py's rule, with the reason when it cannot be given; in the reporting currency
    where a quarter is also given in a convenience translation."""
    per = quarters.get(metric, {})
    if not per:
        doubtful = [
            f
            for f in _facts(db, cik, metric, as_of, ref, any_quality=True)
            if f.quality_status == "unit_doubtful" and ref - f.period_end <= RECENT
        ]
        return _blank("unit_doubtful" if doubtful else "not_reported")
    latest_end = max(e for e, _ in per)
    units = [u for e, u in per if e == latest_end]
    # the reporting currency's quarters, not the alphabetically last unit (USD over HKD)
    unit = next((u for u in units if cur and _currency(u) == cur), max(units))
    if ref - latest_end > RECENT:
        return _blank("stale")
    chain, end = [], latest_end
    for _ in range(4):
        f = per.get((end, unit))
        if f is None:
            break
        chain.append(f)
        nxt = [e for (e, u) in per if u == unit and 80 <= (end - e).days <= 100]
        end = max(nxt) if nxt else None
        if end is None:
            break
    if len(chain) < 4:
        return _blank("quarter_missing")
    if not ttm.one_concept(db, cik, metric, chain):  # R-01: two definitions are not summed
        return _blank("mixed_concept")
    chain.reverse()
    last = chain[-1]
    reported = next((f for f in reversed(chain) if not f.derived), last)
    return {"value": float(sum(f.value for f in chain)), "unit": _unit(unit),
            "currency": _currency(unit),
            "period": {"start": chain[0].period_start.isoformat() if chain[0].period_start
                       else None, "end": latest_end.isoformat(),
                       "label": f"TTM to {latest_end.isoformat()}"},
            "concept": _concept(reported), "derived": True,
            "formula": "sum of the last 4 quarters",
            "inputs": [_part(cik, f) for f in chain], "filing": _filing(db, cik, reported),
            "reason": None}  # fmt: skip


def _balance(db: Session, cik: str, metric: str, ref: date, as_of, model=FinancialFact,
             cur: str | None = None) -> dict:  # fmt: skip
    rows = _in_reporting_currency([r for r in _facts(db, cik, metric, as_of, ref, model=model)
                                   if ref - r.period_end <= RECENT], cur)  # fmt: skip
    if not rows:
        return _blank("not_reported")
    f = _latest(rows)
    return _single(db, cik, f, label=f.period_end.isoformat())


def _single(db: Session, cik: str, f, label: str) -> dict:
    return {"value": float(f.value), "unit": _unit(f.unit), "currency": _currency(f.unit),
            "period": {"start": f.period_start.isoformat() if f.period_start else None,
                       "end": f.period_end.isoformat(), "label": label},
            "concept": _concept(f), "derived": False, "formula": None, "inputs": [],
            "filing": _filing(db, cik, f), "reason": None}  # fmt: skip


def _fiscal_year_figure(db: Session, cik: str, metric: str, ref: date, as_of, splits,
                        model=FinancialFact, conv=None,
                        cur: str | None = None) -> tuple[dict, object | None]:  # fmt: skip
    """The latest fiscal year's figure as filed (per-share: never summed or derived), labelled
    as the statements label it (app/services/periods.py: the period's end and the company's
    naming convention), not by the filing's DEI fiscal year, which some filers mis-set (Federal
    Realty's FY2025 10-K tags 2024)."""
    rows = _in_reporting_currency(
        [r for r in _facts(db, cik, metric, as_of, ref, model=model, period_class="annual")
         if ref - r.period_end <= RECENT], cur)  # fmt: skip
    if not rows:
        return _blank("not_reported"), None
    f = _latest(rows)
    if any(f.period_end < s["first"] <= ref for s in splits):
        return _blank("split_since_period", _unit(f.unit)), f
    label = periods.label(f.period_end, "annual", conv or (None, None, ()))
    return _single(db, cik, f, label=label), f


def _sum(db: Session, cik: str, parts: dict[str, dict], formula: str, same_end: bool) -> dict:
    """A derived figure from two given ones (EBITDA, total debt): both required."""
    if any(p["value"] is None for p in parts.values()):
        return _blank("parts_missing")
    ends = {p["period"]["end"] for p in parts.values()}
    units = {p["unit"] for p in parts.values()}
    if (same_end and len(ends) != 1) or len(units) != 1:
        return _blank("parts_missing")
    first = next(iter(parts.values()))
    latest = max(parts.values(), key=lambda p: (p["filing"] or {}).get("filed_date") or "")
    return {"value": sum(p["value"] for p in parts.values()), "unit": first["unit"],
            "currency": first["currency"], "period": dict(first["period"]), "concept": None,
            "derived": True, "formula": formula,
            "inputs": [{"key": k, "value": p["value"], "concept": p["concept"],
                        "period_end": p["period"]["end"],
                        "accession_number": (p["filing"] or {}).get("accession_number"),
                        "source_url": (p["filing"] or {}).get("source_url")}
                       for k, p in parts.items()],
            "filing": latest["filing"], "reason": None}  # fmt: skip


def _debt(db: Session, cik: str, ref: date, as_of, rep: str | None = None) -> dict:
    """Long-term debt + its current portion at the latest date both are filed."""
    lt = {r.period_end: r for r in _facts(db, cik, "long_term_debt", as_of, ref)
          if ref - r.period_end <= RECENT}  # fmt: skip
    cur = {r.period_end: r for r in _facts(db, cik, "long_term_debt_current", as_of, ref)
           if ref - r.period_end <= RECENT}  # fmt: skip
    if not lt and not cur:
        return _blank("not_reported")
    both = sorted(set(lt) & set(cur))
    if not both:
        return _blank("parts_missing")
    end = both[-1]
    rows_lt = [r for r in _facts(db, cik, "long_term_debt", as_of, ref) if r.period_end == end]
    rows_cur = [r for r in _facts(db, cik, "long_term_debt_current", as_of, ref)
                if r.period_end == end]  # fmt: skip
    rows_lt, rows_cur = _in_reporting_currency(rows_lt, rep), _in_reporting_currency(rows_cur, rep)
    parts = {
        "long_term_debt": _single(db, cik, _latest(rows_lt), end.isoformat()),
        "long_term_debt_current": _single(db, cik, _latest(rows_cur), end.isoformat()),
    }
    return _sum(db, cik, parts, "long-term debt + its current portion", same_end=True)


def latest_13f_quarter(db: Session, ref: date) -> date | None:
    """The latest 13F report period with holdings on file, on or before `ref`.

    O-1: walks the filings' period index backwards and stops at the first filing with holdings
    of that period, instead of max() over every holding (12.7M rows, about 250 ms on each of the
    company page's compact overview, valuation inputs and shares calls). The same answer at every
    period boundary (census of 320 dates, provenance-review/2026-12-10/o1/q13f_census.json)."""
    held = (
        select(Holding13F.accession_number)
        .where(Holding13F.accession_number == Filing13F.accession_number,
               Holding13F.report_period == Filing13F.report_period)
        .exists()
    )  # fmt: skip
    return db.scalar(
        select(Filing13F.report_period)
        .where(Filing13F.report_period <= ref, held)
        .order_by(Filing13F.report_period.desc())
        .limit(1)
    )


def share_basis(db: Session, cik: str, ref: date, as_of) -> tuple[str, str | None, str | None]:
    """(share_basis, developer reason, shares reason) by the contract's rule."""
    annual = db.execute(select(Filing.form_type, Filing.filing_date)
                        .where(Filing.cik == cik, Filing.form_type.in_(ANNUAL_FORMS),
                               Filing.filing_date <= ref)
                        .order_by(Filing.filing_date.desc()).limit(1)).first()  # fmt: skip
    if annual and annual[0] in FOREIGN_FORMS:
        return "foreign_issuer", f"the latest annual report is a {annual[0]}", None
    # the cover itself, when its classes were read for a filing made by the reference date
    # (cover_share_classes): it decides; the 13F and missing-count rules below are fallbacks
    cover_row = db.get(CoverShareClasses, cik)
    if cover_row is not None and cover_row.filing_date <= ref \
            and ref - cover_row.filing_date <= RECENT:  # fmt: skip
        if cover_row.classes >= 2:
            return "multi_class", f"the cover lists {cover_row.classes} classes", "per_class"
        if cover_row.classes == 1 and cover_classes.confirms_single(
                json.loads(cover_row.class_counts or "{}")):  # fmt: skip
            have = [r for r in _facts(db, cik, "shares_outstanding", as_of, ref)
                    if ref - r.period_end <= RECENT]  # fmt: skip
            return "single", "the cover lists one class", None if have else "no_cover_count"
    # classes: common-class CUSIPs held in the latest 13F quarter (a CUSIP replaced in a
    # reorganisation is not a second class)
    latest_q = latest_13f_quarter(db, ref)
    classes = 0
    if latest_q:
        from app.services.cusips import debt_issue_number, is_share_class

        mapped = db.execute(select(IssuerCusip.cusip, IssuerCusip.class_title)
                            .where(IssuerCusip.cik == cik)).all()  # fmt: skip
        holders = dict(db.execute(
            select(Holding13F.cusip, func.count(Holding13F.filer_cik.distinct()))
            .where(Holding13F.report_period == latest_q,
                   Holding13F.cusip.in_([c for c, _ in mapped]))
            .group_by(Holding13F.cusip)).all())  # fmt: skip
        titles = {c: t for c, t in mapped}
        common = {c: n for c, n in holders.items() if not debt_issue_number(c)
                  and (titles[c] is None or "pref" not in titles[c].lower())
                  and (titles[c] is None or is_share_class(titles[c]) or "common" in
                       titles[c].lower() or "capital" in titles[c].lower())}  # fmt: skip
        # a class is held by a real following: an old CUSIP a few managers still list after a
        # reverse split or a reorganisation is not a second class (Ocean Power, 2026-12-01)
        floor = max(MIN_CLASS_HOLDERS, CLASS_HOLDER_SHARE * max(common.values(), default=0))
        classes = sum(1 for n in common.values() if n >= floor)
    if classes > 1:
        return "multi_class", f"{classes} common share classes held on Forms 13F", "per_class"
    cover = [r for r in _facts(db, cik, "shares_outstanding", as_of, ref)
             if ref - r.period_end <= RECENT]  # fmt: skip
    if cover:
        return "single", None, None
    periodic = db.scalar(
        select(func.max(Filing.filing_date)).where(
            Filing.cik == cik, Filing.form_type.in_(PERIODIC_FORMS), Filing.filing_date <= ref
        )
    )
    if periodic is None or ref - periodic > RECENT:
        return "single", None, "not_reported"
    # a periodic filer without a cover count: per class (its other figures are in the company
    # facts) or a late or incomplete cover (no figures from its recent filings either)
    recent_facts = db.scalar(select(func.count()).select_from(FinancialFact).where(
        FinancialFact.cik == cik, FinancialFact.filed_date >= ref - RECENT,
        FinancialFact.filed_date <= ref))  # fmt: skip
    if recent_facts:
        return "multi_class", "the cover gives share counts per class only", "per_class"
    return "single", None, "no_cover_count"


def sector_basis(sic: str | None) -> str | None:
    try:
        n = int(sic or "")
    except ValueError:
        return None
    if n == 6798:  # REITs: EV-based measures are meaningful
        return None
    return "financial" if 6000 <= n <= 6411 or 6500 <= n <= 6799 else None


def _newer_cover(db: Session, cik: str, f, ref: date) -> dict | None:
    """The filing whose cover was read (cover_share_classes) when it was filed after the filing the
    share count comes from, by the reference date: its count is given by class only (Quoin's
    10-Q tags it on CommonStockMember), which the company facts drop, so the stored count is an
    older one. Its own cover count is not used (the cover report may show it scaled), except to
    see that it equals the stored one. A cover filed the same day as the count's filing is not
    newer."""
    cover = db.get(CoverShareClasses, cik)
    if cover is None or cover.filing_date > ref or f.filed_date is None:
        return None
    if cover.filing_date <= f.filed_date or cover.accession_number == f.accession_number:
        return None
    # the newer cover's own count equal to the stored one: the figure is current (Compass
    # Diversified, J W Mays, Berkshire Hathaway Energy's 1 share); equality cannot be a scaling
    counts = [Decimal(v) for v in json.loads(cover.class_counts or "{}").values() if Decimal(v)]
    own = counts[0] if len(counts) == 1 else cover.undimensioned if not counts else None
    if own is not None and Decimal(own) == Decimal(f.value):
        return None
    return {"form": cover.form_type, "filed_date": cover.filing_date.isoformat(),
            "accession_number": cover.accession_number,
            "source_url": _archives(cik, cover.accession_number)}  # fmt: skip


def build(db: Session, company: Company, as_of: date | None = None,
          today: date | None = None) -> dict:  # fmt: skip
    cik = company.cik
    ref = as_of or today or date.today()
    from app.services.statements import dated_splits

    splits = dated_splits().get(cik, [])
    quarters = ttm._quarters(db, cik, list(FLOWS.values()), as_of)
    inputs: dict[str, dict] = {}
    basis, basis_reason, shares_reason = share_basis(db, cik, ref, as_of)
    if shares_reason:
        inputs["shares_outstanding"] = _blank(shares_reason, "shares")
    else:
        rows = [r for r in _facts(db, cik, "shares_outstanding", as_of, ref)
                if ref - r.period_end <= RECENT]  # fmt: skip
        newer = None
        if rows:  # a foreign issuer's 20-F or 40-F may give none
            f = _latest(rows)
            newer = _newer_cover(db, cik, f, ref)
        if newer:  # an old count after a newer cover would understate market capitalisation
            inputs["shares_outstanding"] = {**_blank("stale", "shares"), "filing": newer}
        elif rows:
            inputs["shares_outstanding"] = _single(db, cik, f, f"cover date {f.period_end}")
        else:
            inputs["shares_outstanding"] = _blank("not_reported", "shares")
    from app.services.marts import reporting_currencies

    rep = reporting_currencies(db, [cik]).get(cik)  # D-04: the currency the company reports in
    for key, metric in FLOWS.items():
        inputs[key] = _flow(db, cik, metric, quarters, ref, as_of, cur=rep)
    conv = periods.convention(company)
    inputs["eps_diluted"], _ = _fiscal_year_figure(db, cik, "eps_diluted", ref, as_of, splits,
                                                   conv=conv, cur=rep)  # fmt: skip
    for key, metric in BALANCES.items():
        inputs[key] = _balance(db, cik, metric, ref, as_of, cur=rep)
    inputs["total_debt"] = _debt(db, cik, ref, as_of, rep=rep)
    inputs["ebitda_ttm"] = _sum(db, cik, {"operating_income_ttm": inputs["operating_income_ttm"],
                                          "depreciation_amortization_ttm":
                                              inputs["depreciation_amortization_ttm"]},
                                "operating income + D&A (TTM)", same_end=True)  # fmt: skip
    dps, _ = _fiscal_year_figure(db, cik, "dividends_per_share", ref, as_of, splits,
                                 model=DividendFact, conv=conv, cur=rep)  # fmt: skip
    if dps["reason"] == "not_reported" and inputs["eps_diluted"]["reason"] is None:
        # the fiscal year the reader is told about: the one whose EPS is shown (FY2025)
        dps = {**_blank("none_declared", inputs["eps_diluted"]["unit"]),
               "period": dict(inputs["eps_diluted"]["period"])}  # fmt: skip
    inputs["dividends_per_share"] = dps
    # the reporting currency; an input in another is blank, never converted
    counts: dict[str, int] = {}
    for v in inputs.values():
        if v["currency"]:
            counts[v["currency"]] = counts.get(v["currency"], 0) + 1
    currency = rep or inputs["revenue_ttm"]["currency"] or (
        max(counts, key=counts.get) if counts else None)  # fmt: skip
    for k, v in inputs.items():
        if v["currency"] and currency and v["currency"] != currency:
            inputs[k] = _blank("mixed_currency", v["unit"])
    if basis in ("single", "multi_class") and currency and currency != "USD":
        # the reader types a price in US dollars: figures in another currency would give a wrong
        # multiple (Enbridge's 10-K reports in CAD), and entering a price in that currency is not
        # supported yet; the share count, which has no currency, stays
        for k, v in inputs.items():
            if v["currency"]:
                inputs[k] = {**_blank("not_usd", v["unit"]), "currency": currency}
    return {
        "cik": cik,
        "currency": currency,
        "share_basis": basis,
        "share_basis_reason": basis_reason,
        "sector_basis": sector_basis(company.sic_code),
        "inputs": {k: inputs[k] for k in ORDER},
        "notes": list(NOTES),
    }
