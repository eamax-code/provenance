"""NP-4: the nonprofit responses (docs/contracts/nonprofits.md), from the tables NP-1/NP-2 load.

Each figure is as the organization reported it, cited to its source and release as text (no
bulk-file URL ever); nothing is summed across organizations or years. CRA directors are a count,
compensation the published bands, programme areas codes. US financials from Form 990 are phase
2: a US profile shows the BMF summary amounts, labelled as such.
"""

from __future__ import annotations

import json
import re
from datetime import date

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db.models import (
    Company,
    Nonprofit,
    NonprofitCompBand,
    NonprofitFinancial,
    NonprofitGrant,
    NonprofitReturn,
    NonprofitSourceFile,
    NonprofitStatusEvent,
)
from app.services.nonprofits_cra import REVENUE_FORMULA, REVENUE_LINES
from app.services.notes import dev, with_detail

# the PM's notes, word for word (one constant each)
NOTE_READER = ("Figures as each organization reported them to the IRS or the CRA. Not a rating, "
               "and not a recommendation to give or invest.")  # fmt: skip
NOTE_IRS = ("Source: Internal Revenue Service exempt organization data. Provenance is not "
            "affiliated with or endorsed by the IRS.")  # fmt: skip
NOTE_CRA = "Contains information licensed under the Open Government Licence – Canada."
NOTE_QUEBEC = ("Québec's provincial registry is not included; federal CRA charity data covers "
               "Québec charities.")  # fmt: skip
NOTE_DIRECTORS = "Directors are shown as a count only."
# PM 6 Dec: a filed line 4700 that is not the sum of its revenue lines (more than $1 apart)
NOTE_TOTAL_DIFFERS = ("The filed total differs from the sum of the revenue lines; both are shown "
                      "as filed.")  # fmt: skip
TOTAL_DIFFERS_BY = 1
# PM 6 Dec: both compensation figures labelled; neither is "the" compensation
COMP_4880_LABEL = "Line 4880: total expenditure on all compensation"
COMP_390_LABEL = "Schedule 3 line 390: total compensation for all positions"
CA_STATUS_TEXT = "Registration status is not in the CRA open data"
NOTE_CA_STATUS = CA_STATUS_TEXT + "."
NOTE_NO_SUMS = dev("Figures are never added across organizations or years; each year is as filed.")
NOTE_BMF = dev(
    "bmf_summary holds the amounts in the IRS master file for one tax period (IRS master file "
    "summary, tax period YYYYMM), not a financial statement."
)

# PM 7 Dec: status only from what is loaded; until the revocation list is in, nothing says or
# implies "never revoked" or "in good standing"
US_ACTIVE_TEXT = "Listed in the IRS exempt organizations file (release {release})"
PUB78_TEXT = "Listed in Publication 78: eligible to receive tax-deductible gifts"
NOTE_NOT_LOADED = {
    frozenset({"irs_revocations", "irs_990n"}):
        "Revocation history and Form 990-N (e-Postcard) filings are not loaded yet.",
    frozenset({"irs_revocations"}): "Revocation history is not loaded yet.",
    frozenset({"irs_990n"}): "Form 990-N (e-Postcard) filings are not loaded yet.",
}  # fmt: skip
NOTE_990N_SEARCH = ("Organizations that file only the Form 990-N (e-Postcard) are not loaded yet, "
                    "so small filers may not be found.")  # fmt: skip
US_STATUS_TEXT = {
    "active": "In the IRS exempt organization master file",
    "revoked": "Exemption automatically revoked (IRS list), not reinstated",
    "unknown": "Not in the current IRS exempt organization master file",
}
DESIGNATIONS = {"A": "Public foundation", "B": "Private foundation",
                "C": "Charitable organization"}  # fmt: skip
# T3010 line labels (only lines whose wording is certain; others carry the line number alone)
T3010_LABELS = {
    "4200": "Total assets", "4350": "Total liabilities",
    "4500": "Total eligible amount of tax-receipted gifts",
    "4510": "Total amount received from other registered charities",
    "4530": "Total other gifts received (no tax receipt)",
    "4540": "Revenue from the federal government",
    "4550": "Revenue from provincial or territorial governments",
    "4560": "Revenue from municipal or regional governments",
    "4580": "Interest and investment income", "4640": "Revenue from sales of goods and services",
    "4650": "Other revenue", "4700": "Total revenue",
    "4880": COMP_4880_LABEL,
    "4950": "Total expenditures before gifts to qualified donees",
    "5000": "Total expenditure on charitable activities",
    "5010": "Total expenditure on management and administration",
    "5020": "Total expenditure on fundraising", "5030": "Total expenditure on political activities",
    "5040": "Total other expenditures", "5050": "Total gifts to qualified donees",
    "5100": "Total expenditures",
}  # fmt: skip
BAND_LABELS = (
    ("band_1_39999", "$1 – $39,999"), ("band_40000_79999", "$40,000 – $79,999"),
    ("band_80000_119999", "$80,000 – $119,999"), ("band_120000_159999", "$120,000 – $159,999"),
    ("band_160000_199999", "$160,000 – $199,999"), ("band_200000_249999", "$200,000 – $249,999"),
    ("band_250000_299999", "$250,000 – $299,999"), ("band_300000_349999", "$300,000 – $349,999"),
    ("band_350000_plus", "$350,000 and over"),
)  # fmt: skip
MAX_LIMIT = 100
_EIN = re.compile(r"\d{2}-?\d{7}")
_BN = re.compile(r"(\d{9})(RR\d{4})?", re.I)


class NotFound(Exception):
    pass


def _citation(text: str | None) -> dict:
    # a per-organization link only once hand-checked (none yet): the source and release as text
    return {"text": text, "url": None, "hand_checked": False}


def _release(np: Nonprofit) -> str | None:
    cite = np.status_citation or np.bmf_citation or ""
    if cite.startswith("IRS EO BMF, "):
        return cite.removeprefix("IRS EO BMF, ")
    return np.status_as_of.strftime("%B %Y") if np.status_as_of else None


def _status_text(np: Nonprofit) -> str:
    if np.status == "active" and _release(np):
        return US_ACTIVE_TEXT.format(release=_release(np))
    return US_STATUS_TEXT.get(np.status, np.status)


def missing_sources(db: Session) -> frozenset:
    """The IRS sources not loaded yet (no file of theirs in nonprofit_source_files)."""
    loaded = set(db.scalars(select(NonprofitSourceFile.source).distinct()))
    return frozenset({"irs_revocations", "irs_990n"} - loaded)


def _coverage(db: Session, country: str | None) -> list:
    gone = missing_sources(db) if country in (None, "US") else frozenset()
    return [NOTE_NOT_LOADED[gone]] if gone else []


def _status(np: Nonprofit) -> dict:
    if np.country == "CA":
        return {"value": None, "text": CA_STATUS_TEXT, "as_of": None}
    return {"value": np.status, "text": _status_text(np),
            "as_of": np.status_as_of.isoformat() if np.status_as_of else None,
            "citation": _citation(np.status_citation)}  # fmt: skip


def _location(np: Nonprofit) -> dict:
    return {"city": np.city, "region": np.region, "postal_code": np.postal_code,
            "country": np.country}  # fmt: skip


def _notes(country: str | None) -> list:
    out = [NOTE_READER]
    if country in (None, "US"):
        out.append(NOTE_IRS)
    if country in (None, "CA"):
        out += [NOTE_CRA, NOTE_QUEBEC, NOTE_CA_STATUS, NOTE_DIRECTORS]
    return out + [NOTE_NO_SUMS]


def search(db: Session, q: str | None, country: str | None, region: str | None,
           status: str | None, designation: str | None, limit: int,
           offset: int) -> dict:  # fmt: skip
    stmt = select(Nonprofit)
    text = (q or "").strip()
    filters = []
    if country:
        filters.append(Nonprofit.country == country)
    if region:
        filters.append(Nonprofit.region == region.upper())
    if status:
        filters.append(Nonprofit.status == status)
    if designation:
        filters.append(Nonprofit.cra_designation == designation.upper())
    digits = text.replace("-", "")
    match = "strict"  # NP-5c: or cut_name / looser, when the strict search finds nothing
    if text and not (_EIN.fullmatch(text) or (digits.isdigit() and len(digits) == 9)
                     or _BN.fullmatch(text)):  # fmt: skip
        # NP-5: a name is ranked (exact, then words starting words, then contained)
        from app.services import nonprofit_search as ns

        hits, match = ns.search(db, text, filters)
        rows, more = hits[offset : offset + limit], len(hits) > offset + limit
    else:
        if text and _BN.fullmatch(text) and not digits.isdigit():  # a full 15-character BN
            stmt = stmt.where(Nonprofit.bn == text.upper())
        elif text:
            stmt = stmt.where(or_(Nonprofit.ein == digits, Nonprofit.bn9 == digits))
        rows = list(db.scalars(stmt.where(*filters).order_by(Nonprofit.legal_name,
                                                             Nonprofit.np_key)
                               .offset(offset).limit(limit + 1)))  # fmt: skip
        more = len(rows) > limit
        rows = rows[:limit]
    latest = dict(db.execute(
        select(NonprofitFinancial.np_key, func.max(NonprofitFinancial.period_end))
        .where(NonprofitFinancial.np_key.in_([r.np_key for r in rows]))
        .group_by(NonprofitFinancial.np_key)).all()) if rows else {}  # fmt: skip
    data = [{"np_key": r.np_key, "country": r.country, "ein": r.ein, "bn": r.bn,
             "name": r.legal_name, "city": r.city, "region": r.region, "status": _status(r),
             "designation": r.cra_designation,
             "latest_year_with_financials": latest[r.np_key].year if latest.get(r.np_key)
             else None} for r in rows]  # fmt: skip
    notes = _notes(country) + _coverage(db, country)
    if match != "strict":
        from app.services.nonprofit_search import MATCH_NOTES

        notes.insert(0, MATCH_NOTES[match])
    if not data and country in (None, "US") and "irs_990n" in missing_sources(db):
        notes.append(NOTE_990N_SEARCH)  # the empty state says why a small filer may be missing
    return with_detail({"data": data, "match": match,
                        "meta": {"limit": limit, "offset": offset, "has_more": more,
                                 "next_offset": offset + limit if more else None},
                        "notes": notes})  # fmt: skip


def _company(db: Session, ein: str | None) -> dict | None:
    if not ein:
        return None
    c = db.scalar(select(Company).where(Company.ein == ein).limit(1))
    return {"cik": c.cik, "name": c.legal_name} if c else None


def us_profile(db: Session, ein: str) -> dict:
    ein = ein.replace("-", "")
    np = db.scalar(select(Nonprofit).where(Nonprofit.ein == ein))
    if np is None:
        raise NotFound(ein)
    events = list(db.scalars(select(NonprofitStatusEvent)
                             .where(NonprofitStatusEvent.np_key == np.np_key)
                             .order_by(NonprofitStatusEvent.effective_date)))  # fmt: skip
    epostcard = list(db.scalars(select(NonprofitReturn.tax_year).where(
        NonprofitReturn.np_key == np.np_key, NonprofitReturn.form_type == "990N")
        .order_by(NonprofitReturn.tax_year.desc())))  # fmt: skip
    bmf = None
    if np.bmf_tax_period:
        bmf = {"label": np.bmf_amounts_label, "tax_period": np.bmf_tax_period,
               "assets": _num(np.bmf_asset_amt), "income": _num(np.bmf_income_amt),
               "revenue": _num(np.bmf_revenue_amt), "currency": "USD",
               "citation": _citation(np.bmf_citation)}  # fmt: skip
    return with_detail({
        "np_key": np.np_key, "country": "US", "ein": np.ein, "name": np.legal_name,
        "location": _location(np),
        "classification": {"subsection": np.subsection, "classification": np.classification,
                           "foundation_code": np.foundation_code, "ntee_code": np.ntee_code,
                           "deductibility_code": np.deductibility_code,
                           "ruling_year": int(np.ruling_yyyymm[:4]) if np.ruling_yyyymm
                           and np.ruling_yyyymm[:4].isdigit() else None},
        "pub78": {"listed": bool(np.pub78_deductibility),
                  "deductibility": np.pub78_deductibility,
                  "text": PUB78_TEXT if np.pub78_deductibility else None,
                  "citation": _citation(np.pub78_citation)} if np.pub78_citation else
                 {"listed": False, "deductibility": None, "text": None, "citation": None},
        "status": _status(np),
        "other_names": _other_names(np),
        "status_history": [_event(e) for e in events],
        "epostcard_years": [y for y in epostcard if y is not None],
        "bmf_summary": bmf,
        "sec_company": _company(db, np.ein),
        "citation": _citation(np.identity_citation),
        "notes": _notes("US") + [NOTE_BMF] + _coverage(db, "US"),
    })  # fmt: skip


def _other_names(np: Nonprofit) -> list[dict]:
    from app.services.nonprofit_search import other_names

    labels = {"irs_pub78": "IRS Publication 78 data",
              "irs_990n": "IRS Form 990-N (e-Postcard) data"}  # fmt: skip
    return [{"name": a["name"], "source": labels.get(a["source"], a["source"])}
            for a in other_names(np)]  # fmt: skip


def _event(e: NonprofitStatusEvent) -> dict:
    return {"type": e.event_type,
            "effective_date": e.effective_date.isoformat() if e.effective_date else None,
            "posted_date": e.posted_date.isoformat() if e.posted_date else None,
            "citation": _citation(e.citation)}  # fmt: skip


def _num(v):
    return float(v) if v is not None else None


def _ca(db: Session, bn: str) -> Nonprofit:
    np = db.scalar(select(Nonprofit).where(Nonprofit.bn == bn.upper()))
    if np is None:
        raise NotFound(bn)
    return np


def ca_profile(db: Session, bn: str) -> dict:
    np = _ca(db, bn)
    returns = list(db.scalars(select(NonprofitReturn).where(
        NonprofitReturn.np_key == np.np_key, NonprofitReturn.form_type == "T3010")
        .order_by(NonprofitReturn.period_end.desc())))  # fmt: skip
    years = [{"period_end": r.period_end.isoformat() if r.period_end else None,
              "form_id": r.form_id, "directors_count": r.director_count,
              "program_areas": json.loads(r.program_areas) if r.program_areas else [],
              "citation": _citation(r.citation)} for r in returns]  # fmt: skip
    return with_detail({
        "np_key": np.np_key, "country": "CA", "bn": np.bn, "name": np.legal_name,
        "operating_name": np.operating_name, "location": _location(np),
        "designation": {"code": np.cra_designation,
                        "label": DESIGNATIONS.get(np.cra_designation or "")},
        "category": {"code": np.cra_category, "label": None},
        "sub_category": np.cra_sub_category,
        "status": _status(np),
        "returns": years,
        "sec_company": None,
        "citation": _citation(np.identity_citation),
        "attribution": NOTE_CRA,
        "notes": _notes("CA"),
    })  # fmt: skip


def ca_financials(db: Session, bn: str, years: list[int] | None) -> dict:
    np = _ca(db, bn)
    fin = select(NonprofitFinancial).where(NonprofitFinancial.np_key == np.np_key)
    if years:
        fin = fin.where(func.extract("year", NonprofitFinancial.period_end).in_(years))
    by_year: dict[date, dict] = {}
    for f in db.scalars(fin.order_by(NonprofitFinancial.period_end.desc(),
                                     NonprofitFinancial.line_code)):  # fmt: skip
        y = by_year.setdefault(f.period_end, {"period_end": f.period_end.isoformat(),
                                              "lines": [], "derived": [], "bands": None,
                                              "gifts_to_qualified_donees": []})  # fmt: skip
        row = {"concept": f.concept, "value": _num(f.value), "value_as_filed": f.value_raw,
               "unit": f.unit, "quality_status": f.quality_status,
               "citation": _citation(f.citation)}  # fmt: skip
        if f.derived:
            y["derived"].append({**row, "derivation": f.derivation})
        else:
            y["lines"].append({"line": f.line_code, "label": T3010_LABELS.get(f.line_code or ""),
                               **row})  # fmt: skip
    for b in db.scalars(select(NonprofitCompBand).where(NonprofitCompBand.np_key == np.np_key)):
        y = by_year.get(b.period_end)
        if y is None:
            continue
        y["bands"] = {
            "full_time_positions": b.full_time_positions,
            "bands": [{"range": label, "count": getattr(b, col)} for col, label in BAND_LABELS],
            "part_time_count": b.part_time_count,
            "part_time_compensation": _num(b.part_time_compensation),
            "total_compensation": _num(b.total_compensation),
            "total_compensation_label": COMP_390_LABEL,
        }  # fmt: skip
    for g in db.scalars(select(NonprofitGrant).where(NonprofitGrant.np_key == np.np_key)
                        .order_by(NonprofitGrant.grant_key)):  # fmt: skip
        y = by_year.get(g.period_end)
        if y is None:
            continue
        y["gifts_to_qualified_donees"].append({
            "recipient": g.recipient_name, "recipient_bn": g.recipient_bn,
            "recipient_np_key": g.recipient_np_key, "associated": g.associated,
            "city": g.city, "region": g.region, "currency": g.currency,
            "cash": _num(g.cash), "cash_as_filed": g.cash_raw,
            "non_cash": _num(g.non_cash), "non_cash_as_filed": g.non_cash_raw,
            "citation": _citation(g.citation)})  # fmt: skip
    notes = _notes("CA")
    if any(_revenue_checks(y) for y in by_year.values()):
        notes.append(NOTE_TOTAL_DIFFERS)
    return with_detail({"np_key": np.np_key, "bn": np.bn, "name": np.legal_name,
                        "currency": "CAD", "years": list(by_year.values()),
                        "attribution": NOTE_CRA, "notes": notes})  # fmt: skip


def _revenue_checks(y: dict) -> bool:
    """A derived total revenue (line 4700 blank) gets its basis, formula and inputs; a filed line
    4700 that differs from the sum of its revenue lines gets {lines_sum, differs}. True when a
    filed total differs (the response then carries the reader note)."""
    lines = {x["line"]: x for x in y["lines"]}
    inputs = [{"line": ln, "value": lines[ln]["value"]} for ln in REVENUE_LINES
              if ln in lines and lines[ln]["value"] is not None]  # fmt: skip
    lines_sum = round(sum(i["value"] for i in inputs), 2) if inputs else None
    for d in y["derived"]:
        if d["concept"] == "total_revenue":
            d.update({"basis": "derived", "formula": REVENUE_FORMULA, "inputs": inputs})
    filed = lines.get("4700")
    if filed is None or filed["value"] is None or lines_sum is None:
        return False
    if abs(filed["value"] - lines_sum) > TOTAL_DIFFERS_BY:
        filed["check"] = {"lines_sum": lines_sum, "differs": True}
        return True
    return False


def ca_status(db: Session, bn: str) -> dict:
    np = _ca(db, bn)
    return with_detail({"np_key": np.np_key, "bn": np.bn, "status": _status(np),
                        "notes": [NOTE_CA_STATUS, NOTE_CRA]})  # fmt: skip


def revocations(db: Session, since: date | None, region: str | None, limit: int,
                offset: int) -> dict:  # fmt: skip
    stmt = (select(NonprofitStatusEvent, Nonprofit)
            .join(Nonprofit, Nonprofit.np_key == NonprofitStatusEvent.np_key)
            .where(NonprofitStatusEvent.event_type == "irs_auto_revoked"))  # fmt: skip
    if since:
        stmt = stmt.where(NonprofitStatusEvent.posted_date >= since)
    if region:
        stmt = stmt.where(Nonprofit.region == region.upper())
    rows = db.execute(stmt.order_by(NonprofitStatusEvent.posted_date.desc(),
                                    NonprofitStatusEvent.event_key)
                      .offset(offset).limit(limit + 1)).all()  # fmt: skip
    more = len(rows) > limit
    data = [{"np_key": n.np_key, "ein": n.ein, "name": n.legal_name, "city": n.city,
             "region": n.region, "status": _status(n), **_event(e)}
            for e, n in rows[:limit]]  # fmt: skip
    return with_detail({"data": data,
                        "meta": {"limit": limit, "offset": offset, "has_more": more,
                                 "next_offset": offset + limit if more else None},
                        "notes": _notes("US") + _coverage(db, "US")})  # fmt: skip
