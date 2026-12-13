"""Public, keyless showcase data for the website. Read-only, cached, never calls the SEC."""

from __future__ import annotations

import threading
import time
from datetime import UTC, date, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import Settings, plan_limits
from app.core.plans import (
    LAUNCH_MONTHS,
    LAUNCH_SIGNUP_WINDOW_MONTHS,
    LAUNCH_STARTS,
    PLANS,
    PUBLIC_PLAN_NAMES,
    launch_signup_ends,
    public_view,
)
from app.core.timeutil import iso_z
from app.db.models import Company, Filing, FinancialFact, ListingEvent, Market
from app.schemas.companies import CompanyOut, FactOut, FilingOut, FreshnessOut
from app.schemas.markets import ListingEventOut
from app.schemas.public import (
    LatestFilingCard,
    LatestRevenueCard,
    PublicCompanyBundle,
    PublicMetricSeries,
    PublicPlan,
    PublicPlans,
    ShowcaseCompany,
    ShowcaseList,
)
from app.services import cover as cover_service
from app.services.fact_normalizer import MAPPING_VERSION, reporting_unit
from app.services.fact_normalizer import METRIC_LABELS as _ALL_LABELS
from app.services.form_names import form_label
from app.services.freshness import company_freshness
from app.services.intel import ANNUAL_FORMS
from app.services.personal import withhold
from app.services.sec_client import normalize_cik

CACHE_TTL_SECONDS = 60
DISCLAIMER = (
    "Data from SEC EDGAR. Provenance is independent and not affiliated with or endorsed by "
    "the SEC. Missing values mean the SEC endpoint did not expose a mappable fact. "
    "Not investment advice."
)
# The showcase bundle keeps its five headline series; every metric is in /v1 for keyed callers.
PUBLIC_METRICS = (
    "revenue",
    "operating_income",
    "net_income",
    "total_assets",
    "operating_cash_flow",
)
METRIC_LABELS = {m: _ALL_LABELS[m] for m in PUBLIC_METRICS}
PERIODS_PER_METRIC = 8
FILINGS_PER_BUNDLE = 10

_lock = threading.Lock()
_cache: dict[str, tuple[float, object]] = {}


def reset_cache() -> None:
    with _lock:
        _cache.clear()


def cached(key: str, build):
    with _lock:
        hit = _cache.get(key)
        if hit and time.monotonic() - hit[0] < CACHE_TTL_SECONDS:
            return hit[1]
    value = build()
    with _lock:
        _cache[key] = (time.monotonic(), value)
    return value


def _now_iso() -> str:
    return iso_z(datetime.now(UTC)) or ""


# ---- plans --------------------------------------------------------------------------------


def _day(iso: str | None):
    from datetime import date

    return date.fromisoformat(iso) if iso else None


def _iso(d) -> str | None:
    return d.isoformat() if d else None


def public_plans(settings: Settings) -> PublicPlans:
    def build():
        out = []
        for name in PUBLIC_PLAN_NAMES:
            limits = plan_limits(name, settings)  # settings may lower Free's limits
            view = public_view(PLANS[name], chat_on=settings.chat_on, limits=limits)
            # a limit the view left out (null: chat off) stays out
            view.update({k: limits[k] for k in limits if view.get(k) is not None})
            view["keys"] = view.pop("max_keys")
            out.append(PublicPlan(**view))
        return PublicPlans(
            data=out,
            max_export_rows=settings.max_export_rows,
            launch_months=LAUNCH_MONTHS,
            launch_signup_window_months=LAUNCH_SIGNUP_WINDOW_MONTHS,
            launch_starts=LAUNCH_STARTS,
            launch_signup_ends=_iso(launch_signup_ends(_day(LAUNCH_STARTS))),
            disclaimer=DISCLAIMER,
            generated_at=_now_iso(),
        )

    return cached("plans", build)


# ---- showcase -----------------------------------------------------------------------------


def showcase_ciks(db: Session, settings: Settings) -> tuple[list[str], str]:
    """Return (ciks, source). Only ingested companies are ever exposed."""
    configured = [c.strip() for c in settings.public_showcase_ciks.split(",") if c.strip()]
    if configured:
        wanted: list[str] = []
        for raw in configured:
            try:
                cik = normalize_cik(raw)
            except ValueError:
                continue
            if cik not in wanted:
                wanted.append(cik)
        ingested = set(
            db.scalars(
                select(Company.cik).where(
                    Company.cik.in_(wanted), Company.last_processed_at.is_not(None)
                )
            )
        )
        return [c for c in wanted if c in ingested], "configured"
    latest_filing = (
        select(Filing.cik, func.max(Filing.filing_date).label("latest"))
        .group_by(Filing.cik)
        .subquery()
    )
    rows = db.execute(
        select(Company.cik)
        .join(latest_filing, latest_filing.c.cik == Company.cik, isouter=True)
        .where(Company.last_processed_at.is_not(None))
        .order_by(latest_filing.c.latest.desc().nulls_last(), Company.cik)
        .limit(max(0, settings.public_showcase_limit))
    ).all()
    return [r[0] for r in rows], "recent"


def _latest_filing(db: Session, cik: str) -> Filing | None:
    return db.scalar(
        select(Filing)
        .where(Filing.cik == cik)
        .order_by(Filing.filing_date.desc().nulls_last(), Filing.accession_number.desc())
        .limit(1)
    )


def _annual_series(db: Session, cik: str, metric: str, limit: int) -> list[FinancialFact]:
    """One ok/partial observation per annual period, newest first: the annual report's when
    there is one (a proxy statement repeats net income in its pay-versus-performance table),
    then the latest filed."""
    rows = db.scalars(
        select(FinancialFact).where(
            FinancialFact.cik == cik,
            FinancialFact.metric == metric,
            FinancialFact.period_class == "annual",
            FinancialFact.derived.is_(False),
            FinancialFact.quality_status.in_(["ok", "partial"]),
        )
    ).all()
    unit = reporting_unit(rows, metric)  # D-04: the company's own unit, not a translation
    by_period: dict[tuple, FinancialFact] = {}
    for r in rows:
        if r.unit != unit:
            continue
        key = (r.unit, r.period_start, r.period_end)
        cur = by_period.get(key)
        if cur is None or _preference(r) > _preference(cur):
            by_period[key] = r
    ordered = sorted(by_period.values(), key=lambda r: r.period_end, reverse=True)
    return ordered[:limit]


def _preference(f: FinancialFact) -> tuple:
    return (f.form_type in ANNUAL_FORMS, f.filed_date or date.min, f.accession_number or "")


def _revenue_card(db: Session, cik: str) -> LatestRevenueCard | None:
    facts = _annual_series(db, cik, "revenue", 1)
    if not facts:
        return None
    f = facts[0]
    return LatestRevenueCard(
        value=f.value,
        unit=f.unit,
        currency=f.currency,
        period_start=f.period_start.isoformat() if f.period_start else None,
        period_end=f.period_end.isoformat(),
        fiscal_year=f.fiscal_year,
        form_type=f.form_type,
        filed_date=f.filed_date.isoformat() if f.filed_date else None,
        accession_number=f.accession_number,
        source_tag=f.source_tag,
        source_url=f.source_url,
        quality_status=f.quality_status,
    )


def _fy_figure(label: str, f, unit: str | None) -> dict:
    return {"fiscal_year": label, "period_end": f.period_end.isoformat(), "value": float(f.value),
            "unit": unit, "form": f.form_type,
            "filed_date": f.filed_date.isoformat() if f.filed_date else None,
            "accession_number": f.accession_number, "source_url": f.source_url}  # fmt: skip


def _fiscal_year_cards(db: Session, company: Company) -> dict:
    """The Explorer card's trend: the prior fiscal year's revenue and the change, the latest
    operating margin and five years of revenue, from the statements' fiscal years (as the page
    and the compact overview: key_stats)."""
    from app.services import key_stats, statements

    cells, units, ends = statements.annual_cells(db, company)
    rev = cells.get("revenue") or {}
    labs = sorted(rev, key=lambda lab: ends[lab])
    out: dict = {"revenue_history": [_fy_figure(lab, rev[lab], units.get("revenue"))
                                     for lab in labs[-5:]]}  # fmt: skip
    if len(labs) >= 2 and 330 <= (ends[labs[-1]] - ends[labs[-2]]).days <= 400:
        prior, latest = rev[labs[-2]], rev[labs[-1]]
        out["revenue_prior_year"] = _fy_figure(labs[-2], prior, units.get("revenue"))
        if float(prior.value) != 0:
            out["revenue_yoy_pct"] = round(
                (float(latest.value) - float(prior.value)) / abs(float(prior.value)) * 100, 1
            )
    ks = key_stats.build(db, company, fields=["operating_margin"])
    m = next((r for r in ks["rows"] if r["field"] == "operating_margin"), None)
    # only the latest fiscal year's (Berkshire's last is FY2012: not beside FY2025 revenue)
    if m is not None and labs and m["period_label"] == labs[-1]:
        out["operating_margin"] = {"fiscal_year": m["period_label"], "period_end": m["period_end"],
                                   "value": m["value"], "unit": m["unit"], "form": m.get("form"),
                                   "filed_date": m.get("filed_date"),
                                   "accession_number": m.get("accession_number"),
                                   "source_url": m.get("source_url"), "formula": m["formula"],
                                   "inputs": m.get("inputs") or []}  # fmt: skip
    return out


def public_companies(db: Session, settings: Settings) -> ShowcaseList:
    def build():
        ciks, source = showcase_ciks(db, settings)
        companies = (
            {c.cik: c for c in db.scalars(select(Company).where(Company.cik.in_(ciks)))}
            if ciks
            else {}
        )
        cards = []
        for cik in ciks:
            c = companies.get(cik)
            if c is None:
                continue
            lf = _latest_filing(db, cik)
            cards.append(
                ShowcaseCompany(
                    cik=c.cik,
                    legal_name=c.legal_name,
                    ticker=c.ticker,
                    exchange=c.exchange,
                    sic_description=c.sic_description,
                    last_processed_at=iso_z(c.last_processed_at),
                    filings_count=int(
                        db.scalar(select(func.count(Filing.id)).where(Filing.cik == cik)) or 0
                    ),
                    facts_count=int(
                        db.scalar(
                            select(func.count(FinancialFact.id)).where(FinancialFact.cik == cik)
                        )
                        or 0
                    ),
                    latest_filing=LatestFilingCard(
                        form_type=lf.form_type,
                        form_label=form_label(lf.form_type),
                        filing_date=lf.filing_date.isoformat() if lf.filing_date else None,
                        accession_number=lf.accession_number,
                        source_url=lf.source_url,
                    )
                    if lf
                    else None,
                    latest_annual_revenue=_revenue_card(db, cik),
                    **_fiscal_year_cards(db, c),
                )
            )
        return ShowcaseList(
            data=cards,
            meta={
                "showcase_source": source,
                "limit": settings.public_showcase_limit,
                "count": len(cards),
            },
            generated_at=_now_iso(),
            disclaimer=DISCLAIMER,
        )

    return cached("companies", build)


def company_bundle(db: Session, settings: Settings, cik: str) -> PublicCompanyBundle | None:
    cik = normalize_cik(cik)

    def build():
        ciks, _ = showcase_ciks(db, settings)
        if cik not in ciks:
            return None
        company = db.scalar(select(Company).where(Company.cik == cik))
        if company is None or company.last_processed_at is None:
            return None
        filings = db.scalars(
            select(Filing)
            .where(Filing.cik == cik)
            .order_by(Filing.filing_date.desc().nulls_last(), Filing.accession_number.desc())
            .limit(FILINGS_PER_BUNDLE)
        ).all()
        series = []
        for metric in PUBLIC_METRICS:
            facts = _annual_series(db, cik, metric, PERIODS_PER_METRIC)
            if facts:
                status, note = "ok", "Latest-filed annual observation per period."
            else:
                has_ambiguous = db.scalar(
                    select(FinancialFact.id)
                    .where(
                        FinancialFact.cik == cik,
                        FinancialFact.metric == metric,
                        FinancialFact.quality_status.in_(
                            ["ambiguous_mapping", "invalid_source_value"]
                        ),
                    )
                    .limit(1)
                )
                if has_ambiguous is not None:
                    status = "ambiguous_mapping"
                    note = (
                        "Candidate XBRL tags disagree or values could not be parsed; shown only "
                        "with a key via include_all_observations."
                    )
                else:
                    status = "unavailable"
                    note = (
                        "The SEC company-facts API exposed no mappable standard tag for this "
                        "metric. The issuer may still report it under a custom tag."
                    )
            series.append(
                PublicMetricSeries(
                    metric=metric,
                    label=METRIC_LABELS[metric],
                    status=status,
                    note=note,
                    facts=[FactOut.model_validate(f) for f in facts],
                )
            )
        fresh = FreshnessOut(**company_freshness(db, company, settings))
        return PublicCompanyBundle(
            company=withhold(CompanyOut.model_validate(company), db, company),
            filings=[FilingOut.model_validate(f) for f in filings],
            metrics=series,
            cover=cover_service.cover(db, company),
            freshness=fresh,
            mapping_version=MAPPING_VERSION,
            notes=[
                DISCLAIMER,
                "Annual series only; quarterly and derived values require an API key.",
                "period_class comes from the reported period dates, not the SEC fiscal-period "
                "label.",
            ],
            generated_at=_now_iso(),
        )

    return cached(f"company:{cik}", build)


LISTINGS_ATTRIBUTION = (
    "Listing data from ESMA FIRDS, FCA FIRDS and GLEIF; Provenance is independent and not "
    "affiliated with ESMA, the FCA, GLEIF or any exchange. new_listing "
    "means an instrument first traded on a venue recently and is not an IPO determination."
)


def public_listing_events(db: Session, limit: int = 30) -> dict:
    def build():
        rows = db.scalars(
            select(ListingEvent)
            .join(Market, Market.mic == ListingEvent.mic)
            .where(ListingEvent.event_type.in_(["new_listing", "ipo", "delisting", "suspended"]))
            .order_by(
                ListingEvent.event_date.desc().nulls_last(),
                ListingEvent.detected_at.desc(),  # a tiebreaker only, never returned
                ListingEvent.listing_key,
            )
            .limit(limit)
        ).all()
        venues = {
            m.mic: {"name": m.name, "country": m.country, "region": m.region}
            for m in db.scalars(select(Market))
        }
        from app.services.markets.pairs import changes_for

        changes = changes_for(db, rows)
        return {
            "data": [
                ListingEventOut.model_validate(r)
                .model_copy(update={"change": changes.get(r.id)})
                .model_dump(mode="json", by_alias=True)
                for r in rows
            ],  # fmt: skip
            "venues": venues,
            "generated_at": _now_iso(),
            "disclaimer": LISTINGS_ATTRIBUTION,
        }

    return cached("listing_events", build)
