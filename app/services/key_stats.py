"""AV-8: the compact overview (Key statistics): about thirty filed figures in one call, flat
values plus one cited row per field (docs/contracts/overview-compact.md).

Fiscal-year figures are the latest of the company's own fiscal years that reports each one
(statements.annual_cells, as the statements and the page), with the change from the year before
when that year is the one before it; ratios are the existing derived ratios for one fiscal year
(both inputs from that year); TTM figures and the cover count come from valuation_inputs. A
figure from an older fiscal year than the company's latest says so (stale, last reported
FY2012). No market figure: no price, market cap or multiple.
"""

from __future__ import annotations

import difflib
from datetime import date

from sqlalchemy.orm import Session

from app.db.models import Company
from app.services import ratios, statements
from app.services import valuation_inputs as V
from app.services.fact_normalizer import CONCEPT_MAP, currency_from_unit

FY_FIELDS = ("revenue", "gross_profit", "operating_income", "net_income", "eps_diluted",
             "operating_cash_flow", "capex", "share_repurchases", "dividends_paid",
             "total_assets", "stockholders_equity", "long_term_debt",
             "cash_and_equivalents")  # fmt: skip
RATIO_FIELDS = ("gross_margin", "operating_margin", "net_margin", "free_cash_flow",
                "return_on_assets", "return_on_equity", "debt_to_equity", "current_ratio",
                "book_value_per_share")  # fmt: skip
TTM_FIELDS = {"revenue_ttm": "revenue_ttm", "operating_income_ttm": "operating_income_ttm",
              "net_income_ttm": "net_income_ttm", "ebitda_ttm": "ebitda_ttm",
              "operating_cash_flow_ttm": "operating_cash_flow_ttm",
              "capex_ttm": "capex_ttm"}  # fmt: skip
OTHER_FIELDS = {"shares_outstanding": "shares_outstanding",
                "dividends_per_share": "dividends_per_share"}  # fmt: skip
FIELDS = (*FY_FIELDS, *RATIO_FIELDS, *TTM_FIELDS, *OTHER_FIELDS)
NOT_PROVIDED = ["price", "market_cap", "pe_ratio", "ev_to_ebitda", "dividend_yield", "beta",
                "analyst_target"]  # fmt: skip
NOT_PROVIDED_REASON = ("Needs a market price or analyst data, which this service does not hold. "
                       "Use /v1/companies/{cik}/valuation-inputs to compute them at your own "
                       "price.")  # fmt: skip
NOTES = ["Figures as filed with the SEC, each with its filing. Not market data. Not investment "
         "advice.",
         "A figure the company last reported for an older fiscal year than its latest is marked "
         "stale with the year it is from."]  # fmt: skip


class UnknownField(ValueError):
    def __init__(self, unknown: list[str]):
        self.unknown = unknown
        hints = {u: difflib.get_close_matches(u, FIELDS, n=2, cutoff=0.5) for u in unknown}
        said = "; ".join(u + (f" (did you mean {' or '.join(h)}?)" if h else "")
                         for u, h in hints.items())  # fmt: skip
        super().__init__(f"Unknown field: {said}. Fields: {', '.join(FIELDS)}.")


def _filing(f) -> dict:
    return {"form": f.form_type, "filed_date": f.filed_date.isoformat() if f.filed_date else None,
            "accession_number": f.accession_number, "source_url": f.source_url}  # fmt: skip


def build(db: Session, company: Company, as_of: date | None = None,
          fields: list[str] | None = None) -> dict:  # fmt: skip
    from app.services.personal import PERSONAL_FIELDS

    contact = [f for f in fields or [] if f in PERSONAL_FIELDS]
    fields = [f for f in fields or [] if f not in PERSONAL_FIELDS] if fields else fields
    if fields:
        unknown = [f for f in fields if f not in FIELDS]
        if unknown:
            raise UnknownField(unknown)
    wanted = list(fields) if fields else ([] if contact else list(FIELDS))
    cells, units, ends = statements.annual_cells(db, company, as_of)
    flows = [lab for m, per in cells.items() if CONCEPT_MAP[m]["statement"] != "balance"
             for lab in per] or list(ends)  # fmt: skip
    latest = max(flows, key=lambda lab: ends[lab]) if flows else None
    rows: dict[str, dict] = {}

    def stale(label: str | None) -> bool:
        return bool(latest and label and ends[label] < ends[latest])

    def prior(per: dict, label: str):
        """The fiscal year just before label, if this metric has it."""
        before = [lab for lab in per if ends[lab] < ends[label]]
        if not before:
            return None
        p = max(before, key=lambda lab: ends[lab])
        return p if 330 <= (ends[label] - ends[p]).days <= 400 else None

    for m in FY_FIELDS:
        per = cells.get(m) or {}
        if m not in wanted or not per:
            continue
        lab = max(per, key=lambda x: ends[x])
        f = per[lab]
        p = prior(per, lab)
        yoy = None
        if p is not None and float(per[p].value) != 0:
            yoy = round((float(f.value) - float(per[p].value)) / abs(float(per[p].value)) * 100, 1)
        rows[m] = {"field": m, "label": CONCEPT_MAP[m]["label"], "basis": "FY",
                   "value": float(f.value), "unit": units[m], "period_label": lab,
                   "period_end": f.period_end.isoformat(), "yoy_pct": yoy, "stale": stale(lab),
                   "derived": False, "formula": None, "inputs": None, **_filing(f)}  # fmt: skip

    for name in RATIO_FIELDS:
        if name not in wanted:
            continue
        r = ratios.RATIOS[name]
        num, den = cells.get(r.numerator) or {}, cells.get(r.denominator) or {}
        common = [lab for lab in num if lab in den and num[lab].cik == den[lab].cik]
        if not common or not ratios.compatible(r, units[r.numerator], units[r.denominator]):
            continue
        lab = max(common, key=lambda x: ends[x])
        n, d = num[lab], den[lab]
        value = ratios.compute(r, float(n.value), float(d.value))
        if value is None:
            continue
        unit = ratios.unit_of(r, units[r.numerator])
        rows[name] = {"field": name, "label": r.label, "basis": "FY", "value": value,
                      "unit": unit, "period_label": lab, "period_end": n.period_end.isoformat(),
                      "yoy_pct": None, "stale": stale(lab), "derived": True,
                      "formula": r.formula,
                      "inputs": [n.accession_number] if n.accession_number == d.accession_number
                      else [n.accession_number, d.accession_number],
                      **_filing(n)}  # fmt: skip

    needs_inputs = [k for k in (*TTM_FIELDS, *OTHER_FIELDS) if k in wanted]
    inputs = V.build(db, company, as_of=as_of)["inputs"] if needs_inputs else {}
    for field in needs_inputs:
        src = {**TTM_FIELDS, **OTHER_FIELDS}[field]
        i = inputs.get(src) or {}
        if i.get("value") is None:
            continue
        period = i.get("period") or {}
        filing = i.get("filing") or {}
        if not filing and i.get("inputs"):  # a TTM: its latest quarter's filing
            last = i["inputs"][-1]
            filing = {"form": None, "filed_date": None,
                      "accession_number": last.get("accession_number"),
                      "source_url": last.get("source_url")}  # fmt: skip
        rows[field] = {"field": field, "label": field.replace("_", " ").replace("ttm", "(TTM)"),
                       "basis": "TTM" if field.endswith("_ttm") else (
                           "cover" if field == "shares_outstanding" else "FY"),
                       "value": i["value"], "unit": i.get("unit"),
                       "period_label": period.get("label"), "period_end": period.get("end"),
                       "yoy_pct": None, "stale": False, "derived": bool(i.get("derived")),
                       "formula": i.get("formula"),
                       "inputs": [x.get("accession_number") for x in i.get("inputs") or []]
                       or None,
                       "form": filing.get("form"), "filed_date": filing.get("filed_date"),
                       "accession_number": filing.get("accession_number"),
                       "source_url": filing.get("source_url")}  # fmt: skip

    # compact: a key with nothing to say is left out of its row (under 6 KB for a company)
    ordered = [{k: v for k, v in rows[k].items() if v is not None and v is not False or k in
                ("value", "stale", "derived")} for k in wanted if k in rows]  # fmt: skip
    currency = next((currency_from_unit(r["unit"]) for r in ordered
                     if r["unit"] and currency_from_unit(r["unit"])), None)  # fmt: skip
    from app.services.intel import display_name

    return {
        "cik": company.cik, "ticker": company.ticker,
        "name": display_name(company.legal_name, company.ticker, company.registrant_name),
        "view": "compact", "as_of": as_of.isoformat() if as_of else None,
        "reporting_currency": currency, "fiscal_year_end": company.fiscal_year_end,
        "latest_fiscal_year": {"label": latest,
                               "period_end": ends[latest].isoformat() if latest else None},
        **{r["field"]: r["value"] for r in ordered},
        **contact_fields(db, company, contact),
        "rows": ordered,
        "not_provided": NOT_PROVIDED, "not_provided_reason": NOT_PROVIDED_REASON,
        "notes": list(NOTES),
    }  # fmt: skip


def contact_fields(db: Session, company: Company, names: list[str]) -> dict:
    """F-015 (QA, 22 Dec): contact fields asked for by name (an agent's fields=) answer as REST
    does: the value for a known organisation, null for anyone else; never an error."""
    if not names:
        return {}
    from app.schemas.companies import CompanyOut
    from app.services.personal import withhold

    out = withhold(CompanyOut.model_validate(company), db, company).model_dump(mode="json")
    return {n: out.get(n) for n in names}
