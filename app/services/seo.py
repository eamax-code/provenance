"""A server-rendered head for public company pages (search and link previews): title,
description, canonical link, Open Graph tags and JSON-LD, from stored data only. A company outside
the showcase with a filing gets its stub page's head (P1-9: identity, no figures); one with no
filing gets a generic head marked noindex (it is not in the sitemap either)."""

from __future__ import annotations

import html
import json
import re
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Company, MartCompany
from app.services import identity, periods, statements
from app.services.intel import display_name
from app.services.personal import contact_field
from app.services.public import cached, showcase_ciks
from app.services.sec_client import company_filings_url

DESC_MAX = 160


def _money(v: float, currency: str | None = "USD") -> str:
    """$1.2 billion in USD; "EUR 36.8 billion" in another reporting currency (D-04)."""
    sym = "$" if currency in (None, "USD") else f"{currency} "
    for div, word in ((1e12, "trillion"), (1e9, "billion"), (1e6, "million")):
        if abs(v) >= div:
            return f"{sym}{v / div:,.1f} {word}"
    return f"{sym}{v:,.0f}"


def head_for(db: Session, settings, cik: str, origin: str) -> dict:
    def build():
        allowed, _ = showcase_ciks(db, settings)
        company = db.scalar(select(Company).where(Company.cik == cik))
        if company is None:
            return {"noindex": True}
        if cik not in allowed:
            return _stub_head(db, company, origin)  # P1-9: the keyless stub page
        name = display_name(company.legal_name, company.ticker, company.registrant_name)
        ticker = company.ticker
        canonical = f"{origin}/companies/{cik}"
        title = (f"{name} ({ticker}) revenue, financials and SEC filings · Provenance" if ticker
                 else f"{name} financials and SEC filings · Provenance")  # fmt: skip
        mart = db.get(MartCompany, cik)
        latest = json.loads(mart.latest_annual) if mart and mart.latest_annual else {}
        history = json.loads(mart.revenue_history) if mart and mart.revenue_history else []
        rev = latest.get("revenue")
        tail = ("Financial statements, 8-K events, leadership and filings, every figure linked "
                "to its SEC filing.")  # fmt: skip
        if rev:
            fy = periods.label(date.fromisoformat(rev["period_end"]), "annual",
                               periods.convention(company))  # fmt: skip
            who = (
                f"{name} ({', '.join(x for x in (ticker, company.exchange) if x)})"
                if ticker
                else name
            )
            change = ""
            if len(history) > 1 and history[1]["value"]:
                pct = (history[0]["value"] - history[1]["value"]) / abs(history[1]["value"]) * 100
                change = f", {'up' if pct >= 0 else 'down'} {abs(pct):.1f}%"
            amount = _money(rev["value"], rev.get("unit"))
            desc = f"{who} reported revenue of {amount} in {fy}{change}. {tail}"
            if len(desc) > DESC_MAX:
                desc = f"{who} reported revenue of {amount} in {fy}. {tail}"
        else:
            desc = (f"{name}: financial statements, 8-K events, leadership and filings from the "
                    "SEC, every figure linked to its filing.")  # fmt: skip
        if len(desc) > DESC_MAX:
            desc = desc[: DESC_MAX - 1].rsplit(" ", 1)[0] + "…"
        st = statements.build(db, company)
        rows = [r["label"] for s in st["sections"] if s["key"] != "ratios" for r in s["rows"]]
        ident = identity.for_company(db, cik)
        ids = [{"@type": "PropertyValue", "propertyID": "SEC CIK", "value": cik}]
        if ident:
            ids.append({"@type": "PropertyValue", "propertyID": "LEI", "value": ident["lei"]})
        org = {"@type": "Corporation", "@id": f"{canonical}#org", "name": name,
               "legalName": company.legal_name, "identifier": ids}  # fmt: skip
        if ticker and company.exchange:
            org["tickerSymbol"] = f"{company.exchange.upper()}:{ticker}"
        addr = _address(contact_field(company, "business_address"))  # F-015
        if addr:
            org["address"] = addr
        fys = st["fiscal_years"]
        dataset = {
            "@type": "Dataset", "name": f"{name} financial figures from SEC filings",
            "description": f"Annual figures as reported in {name}'s annual reports, each linked "
                           "to the filing it came from.",
            "about": {"@id": f"{canonical}#org"},
            "creator": {"@type": "Organization", "name": "Provenance", "url": f"{origin}/"},
            "isBasedOn": company_filings_url(cik), "variableMeasured": rows, "url": canonical,
            "distribution": {"@type": "DataDownload", "encodingFormat": "application/json",
                             "contentUrl": f"{origin}/v1/public/companies/{cik}/overview"},
        }  # fmt: skip
        if fys:
            dataset["temporalCoverage"] = f"{fys[0][2:6]}/{fys[-1][2:6]}"
        return {"noindex": False, "title": title, "description": desc, "canonical": canonical,
                "og_title": title.removesuffix(" · Provenance"),
                "jsonld": {"@context": "https://schema.org", "@graph": [org, dataset]}}  # fmt: skip

    return cached(f"seo:{cik}:{origin}", build)


def _stub_head(db: Session, company: Company, origin: str) -> dict:
    """The stub page's head: identity and the latest filing, never a figure (P1-9)."""
    from app.db.models import Filing
    from app.services.form_names import form_label

    cik = company.cik
    latest = db.scalar(select(Filing).where(Filing.cik == cik)
                       .order_by(Filing.filing_date.desc().nulls_last()).limit(1))  # fmt: skip
    if latest is None:
        return {"noindex": True}
    name = display_name(company.legal_name, company.ticker, company.registrant_name)
    ticker = company.ticker
    canonical = f"{origin}/companies/{cik}"
    title = (f"{name} ({ticker}): SEC filings and company identity · Provenance" if ticker
             else f"{name}: SEC filings and company identity · Provenance")  # fmt: skip
    what = ", ".join(
        x
        for x in (
            company.sic_description and company.sic_description.title(),
            company.state_of_incorporation and f"incorporated in {company.state_of_incorporation}",
        )
        if x
    )
    filed = (f" Latest filing: {form_label(latest.form_type)}, "
             f"{latest.filing_date.isoformat()}." if latest.filing_date else "")  # fmt: skip
    desc = f"{name} (SEC CIK {cik}{', ' + what if what else ''}).{filed} SEC filings, each linked."
    if len(desc) > DESC_MAX:
        desc = desc[: DESC_MAX - 1].rsplit(" ", 1)[0] + "…"
    org = {
        "@type": "Corporation",
        "@id": f"{canonical}#org",
        "name": name,
        "legalName": company.legal_name,
        "identifier": [{"@type": "PropertyValue", "propertyID": "SEC CIK", "value": cik}],
    }
    if ticker and company.exchange:
        org["tickerSymbol"] = f"{company.exchange.upper()}:{ticker}"
    addr = _address(contact_field(company, "business_address"))  # F-015
    if addr:
        org["address"] = addr
    return {"noindex": False, "title": title, "description": desc, "canonical": canonical,
            "og_title": title.removesuffix(" · Provenance"),
            "jsonld": {"@context": "https://schema.org", "@graph": [org]}}  # fmt: skip


def nonprofit_head(db: Session, country: str, ident: str, origin: str) -> dict | None:
    """NP SSR head for /nonprofits/org/?id=us:EIN or ca:BN: identity only, from stored fields
    (name, city and region, EIN or BN, and the IRS status line as the API words it). No filer
    text, no street address, no figure (ticket 12 rules). None when no such organization."""
    from app.db.models import Nonprofit
    from app.services import nonprofits_api as np_api

    if country == "us":
        np = db.scalar(select(Nonprofit).where(Nonprofit.ein == ident))
    else:
        np = db.scalar(select(Nonprofit).where(Nonprofit.bn == ident.upper()))
    if np is None:
        return None
    name = np.legal_name or ("EIN " + ident if country == "us" else "BN " + ident.upper())
    place = ", ".join(x for x in (np.city, np.region) if x)
    where = f" ({place})" if place else ""
    if country == "us":
        canonical = f"{origin}/nonprofits/org/?id=us:{np.ein}"
        title = f"{name}: US tax-exempt organization · Provenance"
        ein = f"{np.ein[:2]}-{np.ein[2:]}" if np.ein and len(np.ein) == 9 else np.ein
        desc = f"{name}{where}, EIN {ein}. {np_api._status_text(np)}."
        tail = " Status and IRS filings, each cited."
        desc += tail if len(desc) + len(tail) <= DESC_MAX else ""
    else:
        canonical = f"{origin}/nonprofits/org/?id=ca:{np.bn}"
        title = f"{name}: Canadian registered charity · Provenance"
        kind = np_api.DESIGNATIONS.get(np.cra_designation or "")
        desc = (f"{name}{where}, CRA BN {np.bn}{', ' + kind.lower() if kind else ''}. Identity "
                "and the figures filed each year (T3010), as filed with the CRA.")  # fmt: skip
    if len(desc) > DESC_MAX:
        desc = desc[: DESC_MAX - 1].rsplit(" ", 1)[0] + "…"
    return {"noindex": False, "title": title, "description": desc, "canonical": canonical,
            "og_title": title.removesuffix(" · Provenance"), "jsonld": None}  # fmt: skip


def _address(raw) -> dict | None:
    try:
        a = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return None
    if not isinstance(a, dict) or not a.get("city"):
        return None
    out = {"@type": "PostalAddress", "streetAddress": " ".join(
        x for x in (a.get("street1"), a.get("street2")) if x) or None,
        "addressLocality": a.get("city"), "addressRegion": a.get("stateOrCountry"),
        "postalCode": a.get("zipCode"), "addressCountry": a.get("country")}  # fmt: skip
    return {k: v for k, v in out.items() if v}


def render(page: str, head: dict) -> str:
    """The page with its head filled in for this company or organization (or marked
    noindex)."""
    if head.get("noindex"):
        return page.replace("</head>", '<meta name="robots" content="noindex">\n</head>', 1)
    e = html.escape

    def put(pattern: str, text: str, flags: int = 0) -> str:  # text never read as a template
        return re.sub(pattern, lambda _m: text, page, count=1, flags=flags)

    page = put(r"<title>.*?</title>", f"<title>{e(head['title'])}</title>", re.S)
    page = put(
        r'<meta name="description" content="[^"]*">',
        f'<meta name="description" content="{e(head["description"])}">',
    )
    extra = ""
    for prop, value in (("og:title", head["og_title"]), ("og:description", head["description"])):
        tag = f'<meta property="{prop}" content="{e(value)}">'
        pattern = rf'<meta property="{prop}" content="[^"]*">'
        if re.search(pattern, page):  # the template's own tag, rewritten
            page = put(pattern, tag)
        else:  # a template without it (a noindex page's generic head): added
            extra += tag + "\n"
    page = re.sub(r'<link rel="canonical" href="[^"]*">\n?', "", page)
    page = re.sub(r'<meta name="robots" content="noindex">\n?', "", page)  # a page's generic head
    extra += (f'<link rel="canonical" href="{e(head["canonical"])}">\n'
              f'<meta property="og:url" content="{e(head["canonical"])}">\n')  # fmt: skip
    if head.get("jsonld"):
        ld = json.dumps(head["jsonld"], ensure_ascii=False, separators=(",", ":"))
        extra += f'<script type="application/ld+json">{ld.replace("</", "<\\/")}</script>\n'
    return page.replace("</head>", extra + "</head>", 1)
