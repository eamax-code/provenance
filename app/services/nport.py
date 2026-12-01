"""Q-05: the SEC's Form N-PORT data sets (docs/plan-nport.md).

Registered funds and ETFs (other than money market funds) report their portfolio on Form N-PORT;
the SEC publishes the filings as quarterly ZIPs of tab-delimited files taken from the XML, as
filed, amendments included. Kept here: every NPORT-P and NPORT-P/A filing's fund metadata
(nport_funds) and its equity holdings (asset category EC or EP) whose security maps to a company
here (nport_holdings): by CUSIP (issuer_cusips), by a US or CA ISIN's CUSIP, or by the issuer's
LEI (company_lei, high confidence, one CIK; lei_overrides win). Unmatched holdings are not
stored. The CUSIP is internal only and never returned (owner rule).

The files are read straight from the ZIP (nothing is unzipped to disk). The ZIPs are kept in
SEC_BULK_DIR/nport so a reload needs no SEC request.
"""

from __future__ import annotations

import csv
import io
import re
import shutil
import zipfile
from collections import Counter
from collections.abc import Iterator
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

from sqlalchemy import delete, insert, select
from sqlalchemy.orm import Session

from app.db.models import CompanyLei, IssuerCusip, LeiOverride, NportFile, NportFund, NportHolding

BASE = "https://www.sec.gov/files/dera/data/form-n-port-data-sets/"
EQUITY = ("EC", "EP")  # common and preferred equity
FORMS = ("NPORT-P", "NPORT-P/A")  # NT NPORT-P carries no holdings
ROW_BYTES, FUND_BYTES = 275, 200  # docs/plan-nport.md: measured widths of the closest tables
csv.field_size_limit(10**9)
CUSIP = re.compile(r"^[A-Z0-9*@#]{9}$")


def last_quarters(today: date, n: int = 4) -> list[str]:
    """The n quarterly data sets before the current quarter, oldest first ("2026q3")."""
    y, q = today.year, (today.month - 1) // 3 + 1
    out = []
    for _ in range(n):
        y, q = (y - 1, 4) if q == 1 else (y, q - 1)
        out.append(f"{y}q{q}")
    return out[::-1]


def file_name(quarter: str) -> str:
    return f"{quarter}_nport.zip"


def fetch(sec, quarter: str, folder: Path) -> tuple[Path, date]:
    """Download (or keep, on 304) one quarter's ZIP through SecClient; its path and publication
    date (the ZIP's Last-Modified at the SEC, else today)."""
    folder.mkdir(parents=True, exist_ok=True)
    name = file_name(quarter)
    got = sec.download_file(BASE + name, folder / name)
    lm = got.get("last_modified")
    return Path(got["path"]), (lm.date() if lm else date.today())


def free_gb(path: Path) -> float:
    return shutil.disk_usage(path).free / 2**30


def _rows(zf: zipfile.ZipFile, table: str) -> Iterator[dict]:
    name = next(n for n in zf.namelist() if n.upper() == f"{table}.TSV")
    with zf.open(name) as fh:
        text = io.TextIOWrapper(fh, "utf-8", errors="replace", newline="")
        yield from csv.DictReader(text, delimiter="\t", quoting=csv.QUOTE_NONE)


def _day(s: str | None) -> date | None:
    try:
        return datetime.strptime((s or "").strip(), "%d-%b-%Y").date()
    except ValueError:
        return None


def _num(s: str | None) -> Decimal | None:
    s = (s or "").strip()
    if not s or s.upper() == "N/A":
        return None
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def _text(s: str | None) -> str | None:
    s = (s or "").strip()
    return s if s and s.upper() != "N/A" else None


def _cusip(s: str | None) -> str | None:
    """A CUSIP as filed (letters, digits and the private-placement * @ #), never the all-zero
    placeholder some filers put in the box (issuer_cusips holds one: it must never match)."""
    s = (s or "").strip().upper()
    return s if CUSIP.match(s) and s != "000000000" else None


class Matcher:
    """Which company a holding's security belongs to: CUSIP, then a US or CA ISIN's CUSIP, then
    the issuer's LEI (high confidence and held by one CIK only; a hand override wins)."""

    def __init__(self, db: Session) -> None:
        self.cusips = dict(db.execute(select(IssuerCusip.cusip, IssuerCusip.cik)).all())
        holders: dict[str, set[str]] = {}
        for cik, lei in db.execute(select(CompanyLei.cik, CompanyLei.lei)
                                   .where(CompanyLei.confidence == "high")):  # fmt: skip
            holders.setdefault(lei.upper(), set()).add(cik)
        overridden = {}
        for cik, lei in db.execute(select(LeiOverride.cik, LeiOverride.lei)):
            overridden[cik] = lei
        for ciks in holders.values():
            for cik in list(ciks):
                if cik in overridden and overridden[cik] is None:
                    ciks.discard(cik)  # a confirmed "no LEI"
        for cik, lei in overridden.items():
            if lei:
                holders.setdefault(lei.upper(), set()).add(cik)
        self.leis = {lei: next(iter(c)) for lei, c in holders.items() if len(c) == 1}

    def isin_cusip(self, isin: str | None) -> str | None:
        isin = (isin or "").strip().upper()
        if len(isin) == 12 and isin[:2] in ("US", "CA") and isin[2:11] in self.cusips:
            return isin[2:11]
        return None

    def match(self, cusip: str | None, isin_cusip: str | None, lei: str | None):
        """(cik, matched_by, cusip) or None."""
        if cusip and cusip in self.cusips:
            return self.cusips[cusip], "cusip", cusip
        if isin_cusip:
            return self.cusips[isin_cusip], "isin", isin_cusip
        lei = (lei or "").strip().upper()
        if lei in self.leis:
            return self.leis[lei], "lei", cusip
        return None


def read_funds(zf: zipfile.ZipFile, name: str) -> dict[str, dict]:
    """{accession: nport_funds row} for every NPORT-P and NPORT-P/A in the data set."""
    funds = {}
    for r in _rows(zf, "SUBMISSION"):
        form = (r.get("SUB_TYPE") or "").strip()
        filed, period = _day(r.get("FILING_DATE")), _day(r.get("REPORT_DATE"))
        if form in FORMS and filed and period:
            funds[r["ACCESSION_NUMBER"]] = {
                "accession_number": r["ACCESSION_NUMBER"], "form": form, "filing_date": filed,
                "report_date": period, "registrant_cik": None, "registrant_name": None,
                "series_id": None, "series_name": None, "net_assets": None, "source_file": name,
            }  # fmt: skip
    for r in _rows(zf, "REGISTRANT"):
        f = funds.get(r["ACCESSION_NUMBER"])
        if f:
            f["registrant_cik"] = (r.get("CIK") or "").strip().zfill(10)
            f["registrant_name"] = _text(r.get("REGISTRANT_NAME"))
    for r in _rows(zf, "FUND_REPORTED_INFO"):
        f = funds.get(r["ACCESSION_NUMBER"])
        if f:
            f["series_id"] = _text(r.get("SERIES_ID"))
            f["series_name"] = _text(r.get("SERIES_NAME"))
            f["net_assets"] = _num(r.get("NET_ASSETS"))
    return {a: f for a, f in funds.items() if f["registrant_cik"]}


def read_holdings(zf: zipfile.ZipFile, funds: dict, matcher: Matcher, stats: Counter,
                  unmatched: list | None = None) -> Iterator[dict]:  # fmt: skip
    """The matched equity holdings of the data set's filings, as nport_holdings rows."""
    isins: dict[int, str] = {}
    for r in _rows(zf, "IDENTIFIERS"):
        c = matcher.isin_cusip(r.get("IDENTIFIER_ISIN"))
        if c:
            isins[int(r["HOLDING_ID"])] = c
    for r in _rows(zf, "FUND_REPORTED_HOLDING"):
        stats["holdings"] += 1
        if r.get("ASSET_CAT") not in EQUITY or r["ACCESSION_NUMBER"] not in funds:
            continue
        stats["equities"] += 1
        hid = int(r["HOLDING_ID"])
        got = matcher.match(_cusip(r.get("ISSUER_CUSIP")), isins.get(hid), r.get("ISSUER_LEI"))
        if not got:
            if unmatched is not None and len(unmatched) < 50:
                unmatched.append({"accession_number": r["ACCESSION_NUMBER"], "holding_id": hid,
                                  "issuer_name": _text(r.get("ISSUER_NAME"))})  # fmt: skip
            continue
        cik, by, cusip = got
        stats["matched"] += 1
        stats[f"matched_by_{by}"] += 1
        yield {
            "accession_number": r["ACCESSION_NUMBER"], "holding_id": hid, "cik": cik,
            "matched_by": by, "cusip": cusip, "issuer_name": _text(r.get("ISSUER_NAME")),
            "title": _text(r.get("ISSUER_TITLE")), "balance": _num(r.get("BALANCE")),
            "unit": _text(r.get("UNIT")), "currency_code": _text(r.get("CURRENCY_CODE")),
            "value_usd": _num(r.get("CURRENCY_VALUE")), "percentage": _num(r.get("PERCENTAGE")),
            "payoff_profile": _text(r.get("PAYOFF_PROFILE")), "asset_cat": r["ASSET_CAT"],
        }  # fmt: skip


def load_quarter(db: Session, path: Path, published: date, matcher: Matcher, write: bool = True,
                 unmatched: list | None = None) -> dict:  # fmt: skip
    """Read one quarterly ZIP; with write, replace its filings and holdings as a whole (a filing
    is in one data set only). Returns counts (and an estimate of the bytes stored)."""
    name = path.name
    stats: Counter = Counter()
    companies: set[str] = set()
    with zipfile.ZipFile(path) as zf:
        funds = read_funds(zf, name)
        stats["filings"] = len(funds)
        stats["amendments"] = sum(f["form"] == "NPORT-P/A" for f in funds.values())
        if write:
            old = select(NportFund.accession_number).where(NportFund.source_file == name)
            db.execute(delete(NportHolding).where(NportHolding.accession_number.in_(old)))
            db.execute(delete(NportFund).where(NportFund.source_file == name))
            rows = list(funds.values())
            for i in range(0, len(rows), 5000):
                db.execute(insert(NportFund), rows[i : i + 5000])
        batch: list[dict] = []
        for h in read_holdings(zf, funds, matcher, stats, unmatched):
            companies.add(h["cik"])
            if write:
                batch.append(h)
                if len(batch) >= 5000:
                    db.execute(insert(NportHolding), batch)
                    batch = []
        if write and batch:
            db.execute(insert(NportHolding), batch)
    if write:
        db.merge(NportFile(name=name, published=published, filings=stats["filings"],
                           holdings=stats["holdings"], equities=stats["equities"],
                           matched=stats["matched"], loaded_at=datetime.now(UTC)))  # fmt: skip
    size = stats["matched"] * ROW_BYTES + stats["filings"] * FUND_BYTES
    return {"file": name, "published": published.isoformat(), **stats,
            "companies": len(companies), "estimated_bytes": size}  # fmt: skip
