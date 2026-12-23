"""Marts: one row per company, filing counts per month and form (issue #8), and one reported value
per company, metric and period with a wide company-by-year view (issue #3).

Built with window functions in SQL so a full rebuild reads the large tables once, and a rebuild
for a few companies after an ingestion run touches only their rows. Every figure keeps the filing
it came from (accession number and the filing's index page on sec.gov).
"""

from __future__ import annotations

import json
import time
from collections import defaultdict
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import Date, cast, delete, distinct, func, insert, literal_column, select
from sqlalchemy.orm import Session

from app.db.models import (
    Company,
    Filing,
    FinancialFact,
    MartCompany,
    MartCompanyPeriod,
    MartFilingActivity,
    MartFinancial,
)
from app.services import balance_identity, fiscal_years, periods
from app.services.intel import financial_report

REGISTRATION_FORMS = ("S-1", "F-1")
IPO_PROSPECTUS_FORMS = ("424B4",)
ANNUAL_REPORT_FORMS = ("10-K", "20-F", "40-F", "10-KT")
MART_METRICS = ("revenue", "net_income", "total_assets", "operating_income", "operating_cash_flow")
HISTORY_YEARS = 5
# D-01: a periodic report under the company's own CIK within 18 months makes it periodic_active
PERIODIC_FORMS = ("10-K", "10-K/A", "10-KT", "10-KT/A", "10-Q", "10-Q/A", "20-F", "20-F/A",
                  "40-F", "40-F/A")  # fmt: skip
PERIODIC_DAYS = 548
ACTIVITY_SINCE = date(2001, 1, 1)
BATCH = 2000


def reporting_currencies(db: Session, ciks: list[str] | None = None) -> dict[str, str]:
    """{cik: the currency the company reports in} (D-04): the currency of its latest annual
    period of the mart metrics; where a convenience translation (often USD) shares that period,
    the currency with more years wins, then USD. SAP -> EUR, Toyota -> JPY, TSMC -> TWD."""
    f = FinancialFact
    stmt = (
        select(f.cik, f.unit, func.max(f.period_end), func.count(distinct(f.period_end)))
        .where(
            f.metric.in_(MART_METRICS), f.period_class == "annual", f.derived.is_(False),
            f.quality_status.in_(["ok", "partial"]), f.value.is_not(None),
            func.length(f.unit) == 3, ~f.unit.contains("/"),
        )
        .group_by(f.cik, f.unit)
    )  # fmt: skip
    if ciks:
        stmt = stmt.where(f.cik.in_(ciks))
    best: dict[str, tuple] = {}
    units: dict[str, set[str]] = {}
    for cik, unit, last, years in db.execute(stmt):
        units.setdefault(cik, set()).add(unit)
        key = (last, years, unit == "USD")
        if cik not in best or key > best[cik][0]:
            best[cik] = (key, unit)
    out = {cik: unit for cik, (_, unit) in best.items()}
    # P-01d: within the latest annual filing the reporting currency covers every comparative
    # year and a convenience translation only the latest (Vipshop's 20-F: CNY for three years,
    # USD for one); counting years across filings let one translation year per filing outnumber
    # the reported history. A tie there leaves the rule above.
    out.update(_latest_filing_currency(db, sorted(c for c, u in units.items() if len(u) > 1)))
    return out


ANNUAL_REPORT_FORMS = ("10-K", "10-K/A", "10-KT", "10-KT/A", "20-F", "20-F/A", "40-F", "40-F/A")


def _latest_filing_currency(db: Session, ciks: list[str]) -> dict[str, str]:
    """{cik: currency} where the company's latest annual report (10-K, 20-F, 40-F; not a proxy
    statement's pay-versus-performance table, which Canopy Growth tags in USD beside its CAD
    statements, nor a 6-K) gives the mart metrics' annual periods in one currency more often than
    in any other."""
    if not ciks:
        return {}
    f = FinancialFact
    base = (f.metric.in_(MART_METRICS), f.period_class == "annual", f.derived.is_(False),
            f.form_type.in_(ANNUAL_REPORT_FORMS),
            f.quality_status.in_(["ok", "partial"]), f.value.is_not(None),
            func.length(f.unit) == 3, ~f.unit.contains("/"))  # fmt: skip
    out: dict[str, str] = {}
    for i in range(0, len(ciks), 500):
        chunk = ciks[i : i + 500]
        latest = {c: db.scalar(select(f.accession_number).where(f.cik == c, *base)
                               .order_by(f.filed_date.desc(), f.accession_number.desc())
                               .limit(1)) for c in chunk}  # fmt: skip
        counts: dict[str, dict[str, int]] = {}
        q = (select(f.cik, f.accession_number, f.unit, func.count(distinct(f.period_end)))
             .where(f.cik.in_(chunk), f.accession_number.in_([a for a in latest.values() if a]),
                    *base)
             .group_by(f.cik, f.accession_number, f.unit))  # fmt: skip
        for cik, acc, unit, n in db.execute(q):
            if latest.get(cik) == acc:
                counts.setdefault(cik, {})[unit] = n
        for cik, by_unit in counts.items():
            ranked = sorted(by_unit.items(), key=lambda x: -x[1])
            if len(ranked) == 1 or ranked[0][1] > ranked[1][1]:
                out[cik] = ranked[0][0]
    return out


def build_company_marts(db: Session, ciks: list[str] | None = None) -> int:
    """Rebuild mart_company for these companies, or for every company. Returns rows written."""
    now = datetime.now(UTC)
    year_ago = now.date() - timedelta(days=365)
    scope = (lambda col: col.in_(ciks)) if ciks else (lambda col: True)  # noqa: E731

    companies = db.execute(
        select(
            Company.cik,
            Company.legal_name,
            Company.ticker,
            Company.exchange,
            Company.sic_code,
            Company.sic_description,
        ).where(scope(Company.cik))
    ).all()

    stats = {
        cik: (first, latest, int(recent or 0))
        for cik, first, latest, recent in db.execute(
            select(
                Filing.cik,
                func.min(Filing.filing_date),
                func.max(Filing.filing_date),
                func.sum(_case_count(Filing.filing_date >= year_ago)),
            )
            .where(scope(Filing.cik))
            .group_by(Filing.cik)
        )
    }
    periodic = _latest_filing(db, PERIODIC_FORMS, scope)  # D-01
    # measured back from the newest filing held (today, on a live deployment), so the status
    # follows the data rather than the clock
    newest = db.scalar(select(func.max(Filing.filing_date))) or now.date()
    since = newest - timedelta(days=PERIODIC_DAYS)
    registration = _first_filing(db, REGISTRATION_FORMS, scope)
    ipo = _first_filing(db, IPO_PROSPECTUS_FORMS, scope)
    annual_report = _latest_filing(db, ANNUAL_REPORT_FORMS, scope)
    currency = reporting_currencies(db, ciks)
    metrics = _annual_metrics(db, scope, currency, fiscal_years.left_out(db, ciks),
                              balance_identity.overrides(db, ciks))  # fmt: skip

    rows = []
    for cik, name, ticker, exchange, sic, sic_desc in companies:
        first, latest, recent = stats.get(cik, (None, None, 0))
        reg, prospectus, report = registration.get(cik), ipo.get(cik), annual_report.get(cik)
        series = metrics.get(cik, {})
        latest_annual = {m: points[0] for m, points in series.items() if points}
        revenue = series.get("revenue", [])
        rows.append(
            {
                "cik": cik,
                "legal_name": name,
                "ticker": ticker,
                "exchange": exchange,
                "sic_code": sic,
                "sic_description": sic_desc,
                "first_filing_date": first,
                "latest_filing_date": latest,
                "filings_last_12_months": recent,
                "active": recent > 0,
                "periodic_active": bool(periodic.get(cik))
                and periodic[cik]["filing_date"] >= since,
                "last_periodic_date": periodic[cik]["filing_date"] if periodic.get(cik) else None,
                "last_periodic_form": periodic[cik]["form_type"] if periodic.get(cik) else None,
                "first_registration_date": reg["filing_date"] if reg else None,
                "first_registration_form": reg["form_type"] if reg else None,
                "ipo_prospectus_date": prospectus["filing_date"] if prospectus else None,
                "ipo_prospectus_accession": prospectus["accession"] if prospectus else None,
                "ipo_prospectus_url": prospectus["url"] if prospectus else None,
                "latest_annual_report_date": report["filing_date"] if report else None,
                "latest_annual_report_form": report["form_type"] if report else None,
                "latest_revenue": revenue[0]["value"] if revenue else None,
                "latest_revenue_period_end": (
                    date.fromisoformat(revenue[0]["period_end"]) if revenue else None
                ),
                "latest_annual": json.dumps(latest_annual, default=str) if latest_annual else None,
                "revenue_history": json.dumps(revenue, default=str) if revenue else None,
                "reporting_currency": currency.get(cik),
                "built_at": now,
            }
        )
    if ciks:
        db.execute(delete(MartCompany).where(MartCompany.cik.in_(ciks)))
    else:
        db.execute(delete(MartCompany))
    for i in range(0, len(rows), BATCH):
        db.execute(insert(MartCompany), rows[i : i + BATCH])
    db.commit()
    return len(rows)


def build_filing_activity(db: Session) -> int:
    """Rebuild mart_filing_activity: filings and distinct companies per month and form."""
    month = _month(Filing.filing_date, db)
    result = db.execute(
        select(month, Filing.form_type, func.count(), func.count(distinct(Filing.cik)))
        .where(Filing.filing_date >= ACTIVITY_SINCE)
        .group_by(month, Filing.form_type)
    ).all()
    db.execute(delete(MartFilingActivity))
    rows = [
        {
            "month": m if isinstance(m, date) else date.fromisoformat(str(m)[:10]),
            "form_type": form,
            "filings": int(n),
            "companies": int(c),
        }
        for m, form, n, c in result
        if m is not None and form
    ]
    for i in range(0, len(rows), BATCH):
        db.execute(insert(MartFilingActivity), rows[i : i + BATCH])
    db.commit()
    return len(rows)


def _case_count(condition):
    from sqlalchemy import case

    return case((condition, 1), else_=0)


def _month(column, db: Session):
    if db.get_bind().dialect.name == "postgresql":
        return cast(func.date_trunc("month", column), Date)
    return func.date(column, literal_column("'start of month'"))


def _ranked_filings(forms, scope, order):
    rank = func.row_number().over(partition_by=Filing.cik, order_by=order).label("rn")
    inner = (
        select(
            Filing.cik,
            Filing.form_type,
            Filing.filing_date,
            Filing.accession_number,
            Filing.source_url,
            rank,
        )
        .where(Filing.form_type.in_(forms), Filing.filing_date.is_not(None), scope(Filing.cik))
        .subquery()
    )
    return select(inner).where(inner.c.rn == 1)


def _filing_dict(row) -> dict:
    return {
        "form_type": row.form_type,
        "filing_date": row.filing_date,
        "accession": row.accession_number,
        "url": row.source_url,
    }


def _first_filing(db: Session, forms, scope) -> dict[str, dict]:
    stmt = _ranked_filings(forms, scope, [Filing.filing_date.asc(), Filing.accession_number])
    return {r.cik: _filing_dict(r) for r in db.execute(stmt)}


def _latest_filing(db: Session, forms, scope) -> dict[str, dict]:
    stmt = _ranked_filings(forms, scope, [Filing.filing_date.desc(), Filing.accession_number])
    return {r.cik: _filing_dict(r) for r in db.execute(stmt)}


def _annual_metrics(
    db: Session, scope, currency: dict[str, str], gone: set = frozenset(), identity=None
) -> dict[str, dict[str, list[dict]]]:
    """Up to HISTORY_YEARS reported annual values per company and metric, newest first, one per
    period (the latest-filed observation), each with the filing it came from, in the company's
    reporting currency (D-04: a convenience translation in another currency is left out).
    gone: (cik, period type, unit, end, metric) of figures not in a fiscal year's column (S-07b).
    identity: balance_identity.overrides(), the balance identity's figures as a set (F-014)."""
    f = FinancialFact
    per_period = (
        func.row_number()
        .over(
            partition_by=(f.cik, f.metric, f.unit, f.period_end),
            # The annual report's figure over a proxy statement's repeat of it, then the latest.
            order_by=(
                f.form_type.in_(ANNUAL_REPORT_FORMS).desc(),
                (f.quality_status == "ok").desc(),  # F-011: ok over partial
                f.filed_date.desc(),
                f.accession_number.desc(),
                f.observation_key.desc(),  # M-01: a stable pick among ties, run after run
            ),
        )
        .label("rn")
    )
    observations = (
        select(
            f.cik,
            f.metric,
            f.value,
            f.unit,
            f.period_end,
            f.period_type,
            f.form_type,
            f.filed_date,
            f.accession_number,
            f.source_url,
            per_period,
        )
        .where(
            f.metric.in_(MART_METRICS),
            f.period_class == "annual",
            f.derived.is_(False),
            f.quality_status.in_(["ok", "partial"]),
            f.value.is_not(None),
            func.length(f.unit) == 3,
            financial_report(f.form_type),  # F-011
            scope(f.cik),
        )
        .subquery()
    )
    newest = (
        func.row_number()
        .over(
            partition_by=(observations.c.cik, observations.c.metric, observations.c.unit),
            order_by=observations.c.period_end.desc(),
        )
        .label("k")
    )
    ranked = select(observations, newest).where(observations.c.rn == 1).subquery()
    out: dict[str, dict[str, list[dict]]] = defaultdict(lambda: defaultdict(list))
    for r in db.execute(
        select(ranked)
        .where(ranked.c.k <= 2 * HISTORY_YEARS)  # room for the periods S-07b leaves out
        .order_by(ranked.c.cik, ranked.c.metric, ranked.c.k)
    ):
        r = (identity or {}).get((r.cik, "annual", r.unit, r.period_end, r.metric), r)
        if r is None:
            continue  # F-014: left blank beside a restated figure
        figure = (r.cik, r.period_type, r.unit, r.period_end, r.metric)
        if r.unit != currency.get(r.cik) or figure in gone:
            continue
        if len(out[r.cik][r.metric]) >= HISTORY_YEARS:
            continue
        out[r.cik][r.metric].append(
            {
                "value": float(r.value),
                "unit": r.unit,
                "period_end": r.period_end.isoformat(),
                "form_type": r.form_type,
                "filed_date": r.filed_date.isoformat() if r.filed_date else None,
                "accession": r.accession_number,
                "url": r.source_url,
            }
        )
    return out


def company_row(db: Session, cik: str) -> MartCompany | None:
    return db.get(MartCompany, cik)


def loads(text: str | None):
    return json.loads(text) if text else None


FINANCIAL_BATCH = 10000
WIDE_METRICS = ("revenue", "operating_income", "net_income", "total_assets", "operating_cash_flow")


def _own_end(period_end: date, own_ends: tuple) -> bool:
    """The date is within a week of one of the company's own fiscal year ends (the period each
    annual report covers, Company.fiscal_year_ends)."""
    return any(abs((period_end - e).days) <= 7 for e in own_ends)


def place(wide: dict, key: tuple, period_end: date, metric: str, value, source: str | None,
          own_ends: tuple = ()) -> None:  # fmt: skip
    """One annual figure into its company-year row (mart_company_period).

    Ends within a week are one year's (S-07b: Delta Tucker's 2011 income at December 30, its
    balance sheet at December 31): both are kept, dated by the later. Two ends further apart in
    one fiscal year: the one at the company's own fiscal year end wins (F-006, QA 22 Dec: Tyson's
    restated quarter-end balance at 2018-12-29, from a 10-K/A, replaced fiscal 2018 ended
    2018-09-29 and dropped its revenue; Ferguson's transition period to 2025-12-31 replaced fiscal
    2025 ended 2025-07-31). When both or neither are own year ends (a change of year end the
    company reports), the later one, as before."""
    row = wide.setdefault(key, {"period_end": period_end, "values": {}, "sources": {}})
    gap = (period_end - row["period_end"]).days
    if abs(gap) > 7:
        mine, theirs = _own_end(period_end, own_ends), _own_end(row["period_end"], own_ends)
        if mine == theirs and gap < 0 or theirs and not mine:
            return  # the row's period stands
        row.update(period_end=period_end, values={}, sources={})
    row["period_end"] = max(row["period_end"], period_end)
    row["values"][metric] = value
    row["sources"][metric] = source


def build_financial_marts(db: Session, ciks: list[str] | None = None, log=None) -> tuple[int, int]:
    """Rebuild mart_financials and mart_company_period for these companies, or all of them.
    Returns (financial rows, company-year rows)."""
    f = FinancialFact
    scope = f.cik.in_(ciks) if ciks else True
    currency = reporting_currencies(db, ciks)  # D-04: company years in the reporting currency
    best = (
        func.row_number()
        .over(
            partition_by=(f.cik, f.metric, f.period_class, f.unit, f.period_end),
            # The annual report's figure over a proxy statement's repeat of it, then the latest.
            order_by=(
                f.form_type.in_(ANNUAL_REPORT_FORMS).desc(),
                (f.quality_status == "ok").desc(),  # F-011: ok over partial
                f.filed_date.desc(),
                f.accession_number.desc(),
                f.observation_key.desc(),  # M-01: a stable pick among ties, run after run
            ),
        )
        .label("rn")
    )
    chosen = (
        select(
            f.cik, f.metric, f.period_class, f.unit, f.period_end, f.period_start, f.value,
            f.period_type, f.currency, f.form_type, f.filed_date, f.accession_number,
            f.source_tag, f.source_url, f.quality_status, f.mapping_version, best,
        )
        .where(
            f.period_class.in_(("annual", "quarterly")),
            f.derived.is_(False),
            f.quality_status.in_(("ok", "partial")),
            f.value.is_not(None),
            financial_report(f.form_type),  # F-011
            scope,
        )
        .subquery()
    )  # fmt: skip
    # S-05: each company's fiscal year end with its naming convention
    fye = {
        cik: (end, off, periods.parse_year_ends(ends))
        for cik, end, off, ends in db.execute(
            select(
                Company.cik,
                Company.fiscal_year_end,
                Company.fiscal_year_offset,
                Company.fiscal_year_ends,
            ).where(  # fmt: skip
                Company.cik.in_(ciks) if ciks else True
            )
        )
    }
    gone = fiscal_years.left_out(db, ciks)  # S-07b: one annual period per fiscal year end
    identity = balance_identity.overrides(db, ciks)  # F-014: the balance identity as a set
    if ciks:
        db.execute(delete(MartFinancial).where(MartFinancial.cik.in_(ciks)))
        db.execute(delete(MartCompanyPeriod).where(MartCompanyPeriod.cik.in_(ciks)))
    else:
        db.execute(delete(MartFinancial))
        db.execute(delete(MartCompanyPeriod))
    written, batch = 0, []
    wide: dict[tuple[str, int], dict] = {}
    result = db.execute(
        select(chosen).where(chosen.c.rn == 1),
        execution_options={"yield_per": FINANCIAL_BATCH},
    )
    for r in result:
        swap = identity.get((r.cik, r.period_class, r.unit, r.period_end, r.metric), r)
        if swap is None:
            continue  # F-014: left blank beside a restated figure
        r = swap
        figure = (r.cik, r.period_type, r.unit, r.period_end, r.metric)
        if r.period_class == "annual" and figure in gone:
            continue
        year_end = fye.get(r.cik)
        fiscal_year = periods.fiscal_year(r.period_end, year_end, period_class=r.period_class)
        quarter = (
            periods.fiscal_quarter(r.period_end, year_end)
            if r.period_class == "quarterly"
            else None
        )
        batch.append(
            {
                "cik": r.cik, "metric": r.metric, "period_class": r.period_class, "unit": r.unit,
                "period_end": r.period_end, "period_start": r.period_start, "value": r.value,
                "currency": r.currency, "fiscal_year": fiscal_year, "fiscal_quarter": quarter,
                "form_type": r.form_type, "filed_date": r.filed_date,
                "accession_number": r.accession_number, "source_tag": r.source_tag,
                "source_url": r.source_url, "quality_status": r.quality_status,
                "mapping_version": r.mapping_version,
            }
        )  # fmt: skip
        if (r.period_class == "annual" and r.unit == currency.get(r.cik)
                and r.metric in WIDE_METRICS):  # fmt: skip
            place(wide, (r.cik, fiscal_year), r.period_end, r.metric, r.value, r.source_url,
                  (year_end or (None, None, ()))[2])  # fmt: skip
        if len(batch) >= FINANCIAL_BATCH:
            written += _flush(db, MartFinancial, batch)
            if log:
                log(f"mart_financials: {written} rows")
    written += _flush(db, MartFinancial, batch)
    company_years = [
        {
            "cik": cik,
            "fiscal_year": fy,
            "period_end": row["period_end"],
            **{m: row["values"].get(m) for m in WIDE_METRICS},
            "sources": json.dumps(row["sources"]),
            "currency": currency.get(cik),
        }
        for (cik, fy), row in wide.items()
    ]
    for i in range(0, len(company_years), FINANCIAL_BATCH):
        db.execute(insert(MartCompanyPeriod), company_years[i : i + FINANCIAL_BATCH])
    db.commit()
    return written, len(company_years)


def _flush(db: Session, model, batch: list[dict]) -> int:
    if not batch:
        return 0
    db.execute(insert(model), batch)
    n = len(batch)
    batch.clear()
    return n


INACTIVE_NOTE = ("By default, companies with no 10-K, 10-Q, 20-F or 40-F of their own in 18 "
                 "months are left out (registrants that no longer file, and subsidiaries that "
                 "file only debt offerings while carrying their parent's figures); "
                 "include_inactive=true lists them.")  # fmt: skip


_NEWEST: dict[str, tuple[float, date | None]] = {}
NEWEST_TTL = 60.0  # seconds (F-042a, PM 23 Dec)


def reset_newest_cache() -> None:
    _NEWEST.clear()


def newest_filing_date(db: Session) -> date | None:
    """The newest filing date held, kept for 60 s per database in this process (F-042a, PM 23
    Dec): with no index on filings.filing_date it is a scan of 9M rows (1.4 to 2.3 s), read on
    every as_of screen and dated overview. Filings are only ever added, so a kept value is never
    newer than the database's, at most 60 s older; its one use (measuring the 18 months back from
    the newest filing when as_of is later) can then start the window at most a day early at a
    date rollover. Only API requests call it (screens, the overview)."""
    key = db.get_bind().url.render_as_string(hide_password=True)
    now = time.monotonic()
    hit = _NEWEST.get(key)
    if hit is not None and now - hit[0] < NEWEST_TTL:
        return hit[1]
    value = db.scalar(select(func.max(Filing.filing_date)))
    _NEWEST[key] = (now, value)
    return value


def periodic_status(db: Session, ciks: set[str], as_of: date | None = None) -> dict[str, bool]:
    """D-01 per company, by the same rule as periodic_only: today from mart_company, as_of from the
    filings up to that date (no look-ahead). A company without a mart row is left out."""
    if not ciks:
        return {}
    if as_of is None:
        return dict(db.execute(select(MartCompany.cik, MartCompany.periodic_active)
                               .where(MartCompany.cik.in_(ciks))).all())  # fmt: skip
    newest = newest_filing_date(db)
    since = min(as_of, newest or as_of) - timedelta(days=PERIODIC_DAYS)
    live = set(db.scalars(select(Filing.cik).where(
        Filing.cik.in_(ciks), Filing.form_type.in_(PERIODIC_FORMS), Filing.filing_date <= as_of,
        Filing.filing_date > since)))  # fmt: skip
    return {c: c in live for c in ciks}


def periodic_only(col, as_of: date | None = None, db: Session | None = None):
    """D-01: a condition on a CIK column keeping companies with a periodic report of their own
    within 18 months (today: mart_company.periodic_active; as_of: filings up to that date,
    measured back from as_of, or from the newest filing held when that is earlier, as the build
    does)."""
    if as_of is None:
        return col.not_in(select(MartCompany.cik).where(MartCompany.periodic_active.is_(False)))
    newest = newest_filing_date(db) if db is not None else None
    since = min(as_of, newest or as_of) - timedelta(days=PERIODIC_DAYS)
    return col.in_(select(Filing.cik).where(
        Filing.form_type.in_(PERIODIC_FORMS), Filing.filing_date <= as_of,
        Filing.filing_date > since))  # fmt: skip
