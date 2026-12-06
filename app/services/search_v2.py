"""AV-10: light, ranked company search across US filers and the EU/UK listings held
(docs/contracts/search-v2.md), for autocompletes: /v1/companies/search?view=compact&scope=.

US hits come from the existing search (company_lookup.search_companies, its ranking kept);
listings from the ESMA and FCA FIRDS instruments (shares listed today), one hit per ISIN on its
home venue. A listing whose issuer LEI is a US filer's LEI is that filer's hit (listings added),
never a second one. match_score (0-1) follows the match type: CIK, ISIN, LEI and ticker first,
then exact name, prefix, contains, former name or ticker, fuzzy; down the US order it never rises.
"""

from __future__ import annotations

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db.models import Company, CompanyLei, ListedInstrument, Market, MartCompany
from app.services.company_lookup import (
    core_name,
    normalize_name,
    normalize_ticker,
    search_companies,
)
from app.services.intel import display_name

SCOPES = ("us", "intl", "all")
TYPES = ("operating", "fund", "spac", "other")
SCORE = {"cik": 1.0, "isin": 1.0, "lei": 1.0, "ticker": 0.97, "name_exact": 0.9,
         "name_prefix": 0.75, "name_contains": 0.6, "former_ticker": 0.5, "former_name": 0.5,
         "name_fuzzy": 0.3}  # fmt: skip
SOURCES = {"esma_firds": "ESMA FIRDS", "fca_firds": "FCA FIRDS"}
# European legal forms that end a listed issuer's name rather than identify it ("Siemens
# Aktiengesellschaft" is "siemens"); for listings only, so the US ranking is unchanged
EU_FORMS = {"aktiengesellschaft", "kgaa", "gmbh", "spa", "ab", "publ", "asa", "oyj", "as", "bv",
            "sas", "se", "nv", "sa", "plc", "public", "limited", "company", "societas",
            "europaea"}  # fmt: skip
ACTIVE_DAYS = 730  # a US filer with an annual report in two years is active (a listing, if listed)
NOTES = ["US hits are SEC filers, with their filings and figures. EU and UK hits are shares "
         "listed today, from ESMA FIRDS and the FCA's FIRDS: identity only "
         "(has_financials false)."]  # fmt: skip


def us_type(c: Company) -> str:
    if (c.entity_type or "").lower() == "investment":
        return "fund"
    if (c.sic_code or "") == "6770":  # blank checks
        return "spac"
    return "operating" if (c.entity_type or "operating") == "operating" else "other"


def _us(db: Session, q: str, limit: int, type_: str | None, exchange: str | None) -> list[dict]:
    hits, _ = search_companies(db, q, limit * 3 if (type_ or exchange) else limit + 5)
    if type_:
        hits = [h for h in hits if us_type(h.company) == type_]
    if exchange:
        hits = [h for h in hits if (h.company.exchange or "").upper() == exchange.upper()]
    ciks = [h.company.cik for h in hits]
    leis = dict(db.execute(select(CompanyLei.cik, CompanyLei.lei)
                           .where(CompanyLei.cik.in_(ciks))).all()) if ciks else {}  # fmt: skip
    # the companies mart: who has figures, and who filed an annual report in two years (active,
    # as the US ranking counts it)
    from datetime import date, timedelta

    since = date.today() - timedelta(days=ACTIVE_DAYS)
    mart = dict(db.execute(select(MartCompany.cik, MartCompany.latest_annual_report_date)
                           .where(MartCompany.cik.in_(ciks))).all()) if ciks else {}  # fmt: skip
    marts = set(mart)
    active = {c for c, d in mart.items() if d and d >= since}
    out, cap = [], 1.0
    q_core = _eu_core(normalize_name(q))
    for h in hits:
        c = h.company
        mt = h.match_type
        if mt in ("name_prefix", "name_contains") and q_core and _eu_core(
                normalize_name(c.legal_name)) == q_core:  # fmt: skip
            mt = "name_exact"  # "Eni SpA" is "eni", its legal form aside
        cap = min(cap, SCORE.get(mt, 0.3)) if mt == h.match_type else SCORE[mt]
        out.append({"id": f"cik:{c.cik}", "name": display_name(c.legal_name, c.ticker,
                                                               c.registrant_name),
                    "type": us_type(c), "region": "us", "ticker": c.ticker,
                    "exchange": c.exchange, "cik": c.cik, "lei": leis.get(c.cik),
                    "match_type": mt, "match_score": round(cap, 2),
                    "matched_name": h.former_name, "has_financials": c.cik in marts,
                    "_active": c.cik in active})  # fmt: skip
    return out


def _eu_core(name: str) -> str:
    """The name without its legal form, European ones too ("eni s p a" and "Eni SpA" are
    "eni"): runs of single letters are one word first ("s p a" is "spa")."""
    words, run = [], ""
    for w in core_name(name).split():
        if len(w) == 1:
            run += w
            continue
        if run:
            words.append(run)
            run = ""
        words.append(w)
    if run:
        words.append(run)
    while words and words[-1] in EU_FORMS | {"inc", "corp", "co", "ltd", "llc"}:
        words.pop()
    return " ".join(words)


def _intl_match(q: str, row) -> str | None:
    up = q.strip().upper()
    if row.isin and up == row.isin:
        return "isin"
    if row.issuer_lei and up == row.issuer_lei:
        return "lei"
    if row.symbol and normalize_ticker(q) == (row.symbol or "").upper():
        return "ticker"
    name, lname = normalize_name(q), normalize_name(row.issuer_name)
    if not name:
        return None
    if lname == name or (_eu_core(lname) and _eu_core(lname) == _eu_core(name)):
        return "name_exact"
    if lname.startswith(name):
        return "name_prefix"
    if len(name) >= 3 and f" {name}" in f" {lname}":  # at a word's start: "fb" is not in
        return "name_contains"  # "pfandbriefbank"
    return None


def _intl(db: Session, q: str, limit: int, exchange: str | None) -> list[dict]:
    up, name = q.strip().upper(), normalize_name(q)
    conds = [ListedInstrument.isin == up, ListedInstrument.issuer_lei == up,
             func.upper(ListedInstrument.symbol) == normalize_ticker(q)]  # fmt: skip
    if name and len(name) >= 2:
        conds.append(func.lower(ListedInstrument.issuer_name).like(f"%{name}%"))
    stmt = (select(ListedInstrument, Market.country, Market.source)
            .join(Market, Market.mic == ListedInstrument.mic)
            .where(ListedInstrument.status == "listed",
                   ListedInstrument.instrument_type == "share", or_(*conds))
            .limit(400))  # fmt: skip
    if exchange:
        stmt = stmt.where(ListedInstrument.mic == exchange.upper())
    by_isin: dict[str, dict] = {}
    for row, country, source in db.execute(stmt):
        mt = _intl_match(q, row)
        if mt is None:
            continue
        key = row.isin or row.listing_key
        hit = by_isin.get(key)
        home = bool(row.isin and row.isin[:2] == country)
        if hit is None or (home and not hit["_home"]):
            mics = hit["listings"] if hit else []
            hit = {"id": f"isin:{key}" if row.isin else f"listing:{key}",
                   "name": row.issuer_name, "type": "equity", "region": None, "mic": row.mic,
                   "symbol": row.symbol, "isin": row.isin, "lei": row.issuer_lei, "cik": None,
                   "match_type": mt, "match_score": SCORE[mt], "has_financials": False,
                   "source": SOURCES.get(source, source), "listings": mics,
                   "_home": home, "_country": country, "_active": True}  # fmt: skip
            by_isin[key] = hit
        if row.mic not in hit["listings"]:
            hit["listings"].append(row.mic)
    regions = dict(db.execute(select(Market.mic, Market.region)).all())
    out = sorted(by_isin.values(), key=lambda h: (-h["match_score"], len(h["name"]), h["name"]))
    for h in out:
        h["region"] = regions.get(h["mic"])
        h.pop("_home")
        h.pop("_country")
    return out[: limit + 5]


PUBLIC_FIELDS = ("id", "name", "type", "region", "ticker", "exchange", "symbol", "mic", "isin",
                 "lei", "cik", "match_type", "match_score", "matched_name", "source",
                 "listings")  # fmt: skip
PUBLIC_MIN_Q = 2


def public_search(db: Session, settings, q: str, scope: str = "all") -> dict:
    """The keyless compact view (PM 6 Dec): identity fields only (never has_financials or a
    figure), at most 10 hits, is_public_page on the US hits."""
    from app.services import public as public_service

    body = search(db, q, scope, 10)
    showcase, _ = public_service.showcase_ciks(db, settings)
    data = []
    for h in body["data"]:
        hit = {k: h[k] for k in PUBLIC_FIELDS if k in h}
        if h.get("cik"):
            hit["is_public_page"] = h["cik"] in showcase
        data.append(hit)
    body["data"] = data
    return body


def search(db: Session, q: str, scope: str = "all", limit: int = 10, type_: str | None = None,
           exchange: str | None = None) -> dict:  # fmt: skip
    us = _us(db, q, limit, type_, exchange) if scope in ("us", "all") else []
    intl = _intl(db, q, limit, exchange) if scope in ("intl", "all") and type_ in (
        None, "operating") else []  # fmt: skip
    by_lei = {h["lei"]: h for h in us if h["lei"]}
    rest = []
    for h in intl:
        twin = by_lei.get(h["lei"]) if h["lei"] else None
        if twin is not None:  # the same issuer: one hit, the filer's, with its listings
            twin.setdefault("listings", [])
            twin["listings"] += [m for m in h["listings"] if m not in twin["listings"]]
            if h["match_score"] > twin["match_score"]:  # matched better as listed ("Eni SpA"
                twin["match_type"], twin["match_score"] = h["match_type"], h["match_score"]
            continue
        rest.append(h)
    # by score; on a tie an active issuer first (a defunct US "Tesco Corp" after Tesco PLC
    # listed today); otherwise the US order is kept (a stable sort)
    merged = sorted([*us, *rest], key=lambda h: (-h["match_score"], not h["_active"]))
    data = [
        {k: v for k, v in h.items() if v is not None and not k.startswith("_")}
        for h in merged[:limit]
    ]
    return {
        "query": q,
        "scope": scope,
        "data": data,
        "meta": {"limit": limit, "has_more": len(merged) > limit},
        "notes": list(NOTES),
    }
