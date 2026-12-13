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
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path

from sqlalchemy import delete, func, insert, select
from sqlalchemy.orm import Session

from app.db.models import CompanyLei, IssuerCusip, LeiOverride, NportFile, NportFund, NportHolding
from app.services.notes import dev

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


def _chunks(items: list, n: int = 1000):
    for i in range(0, len(items), n):
        yield items[i : i + n]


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


# --- the per-company response (docs/contracts/fund-holders.md) --------------------------------

WINDOW_DAYS = 92
# the reader notes, word for word in the endpoint, the MCP tool and chat (one source)
FUND_DISCLAIMER = "Information about what funds reported, not signals. Not investment advice."
FUND_DATES = ("Each fund reports as of its own date; rows are not one point in time. Values are as "
              "each fund filed them, never added together.")  # fmt: skip
NOTES = [
    FUND_DISCLAIMER,
    FUND_DATES,
    "Only holdings identified as this company's are shown. A fund not listed may still hold it "
    "under an identifier we cannot match. Money market funds do not file Form N-PORT.",
]
SORTS = ("value", "pct_of_fund", "shares", "report_date", "fund")


def _archives(registrant_cik: str, accession: str) -> str:
    return (f"https://www.sec.gov/Archives/edgar/data/{int(registrant_cik)}/"
            f"{accession.replace('-', '')}/{accession}-index.htm")  # fmt: skip


def _dataset(name: str) -> str:
    """2026q3_nport.zip -> 2026 Q3."""
    m = re.match(r"(\d{4})q(\d)", name)
    return f"{m.group(1)} Q{m.group(2)}" if m else name


def _f(x) -> float | None:
    return None if x is None else float(x)


def _series_key(f) -> tuple:
    return ("s", f.series_id) if f.series_id else ("r", f.registrant_cik, f.series_name or "")


def _sort_value(v: float | None, short: bool) -> float:
    """Sort key for value and percentage: largest first; a short never ranks among the largest
    (PM 2026-12-01), whatever sign the fund filed it with. The figure itself stays as filed."""
    if v is None:
        return float("-inf")
    return -abs(v) if short else v


_FUND_COLS = (NportFund.accession_number, NportFund.form, NportFund.filing_date,
              NportFund.report_date, NportFund.registrant_cik, NportFund.registrant_name,
              NportFund.series_id, NportFund.series_name, NportFund.net_assets,
              NportFund.source_file)  # fmt: skip
_HOLDING_COLS = (NportHolding.holding_id, NportHolding.title, NportHolding.asset_cat,
                 NportHolding.matched_by, NportHolding.balance, NportHolding.unit,
                 NportHolding.value_usd, NportHolding.percentage,
                 NportHolding.payoff_profile)  # fmt: skip


def build(db: Session, cik: str, since: date | None = None, until: date | None = None,
          as_of: date | None = None, sort: str = "value", limit: int = 100,
          offset: int = 0) -> dict:  # fmt: skip
    """The company's fund holders: each fund series' latest report (after amendments) with a
    report date in the window, and that report's holdings of this company, as filed."""
    files = {f.name: f for f in db.scalars(select(NportFile))}
    known = {n for n, f in files.items() if as_of is None or f.published <= as_of}
    eligible = [NportFund.source_file.in_(known)] if known else [NportFund.source_file.in_([""])]
    if as_of is not None:
        eligible.append(NportFund.filing_date <= as_of)
    # O-2: the company's holdings with their funds, read once as plain rows (it was read three
    # times as ORM objects: for the latest date, the window's holders and the chosen rows)
    held = db.execute(
        select(*_FUND_COLS, *_HOLDING_COLS)
        .join(NportHolding, NportHolding.accession_number == NportFund.accession_number)
        .where(NportHolding.cik == cik, *eligible)
    ).all()  # fmt: skip
    latest = max((r.report_date for r in held), default=None)
    until = until or latest or as_of or date.today()
    since = since or until - timedelta(days=WINDOW_DAYS)
    in_window = [NportFund.report_date >= since, NportFund.report_date <= until, *eligible]
    # the funds that hold the company in the window, then every report of those series there
    holders = list({r.accession_number: r for r in held
                    if since <= r.report_date <= until}.values())  # fmt: skip
    series_ids = sorted({f.series_id for f in holders if f.series_id})
    registrants = sorted({f.registrant_cik for f in holders if not f.series_id})
    reports: list = list(holders)
    for part in _chunks(series_ids):
        reports += db.execute(select(*_FUND_COLS)
                              .where(NportFund.series_id.in_(part), *in_window)).all()  # fmt: skip
    for part in _chunks(registrants):
        reports += db.execute(
            select(*_FUND_COLS).where(
                NportFund.registrant_cik.in_(part), NportFund.series_id.is_(None), *in_window
            )
        ).all()
    best: dict[tuple, object] = {}
    for f in reports:  # the latest report per series; an amendment replaces its original
        k = _series_key(f)
        if k not in best or (f.report_date, f.filing_date, f.accession_number) > (
            best[k].report_date,
            best[k].filing_date,
            best[k].accession_number,
        ):
            best[k] = f
    chosen = {f.accession_number: f for f in best.values()}
    originals: dict[tuple, str] = {}
    for f in reports:
        if f.form == "NPORT-P":
            originals[(_series_key(f), f.report_date)] = f.accession_number
    rows = []
    for h in held:  # the chosen reports' holdings of this company, from the same read
        f = chosen.get(h.accession_number)
        if f is None:
            continue
        payoff = (h.payoff_profile or "").lower() or None
        amends = None
        if f.form == "NPORT-P/A":
            amends = originals.get((_series_key(f), f.report_date))
        rows.append({
            "fund": {"series_id": f.series_id, "series_name": f.series_name,
                     "registrant_cik": f.registrant_cik,
                     "registrant_name": f.registrant_name},
            "report_date": f.report_date.isoformat(),
            "fund_net_assets_usd": _f(f.net_assets),
            "class_label": h.title,
            "asset_category": {"EC": "common", "EP": "preferred"}.get(h.asset_cat),
            "identified_by": "issuer" if h.matched_by == "lei" else "security",
            "shares": _f(h.balance),
            "unit": "shares" if h.unit == "NS" else "other",
            "value_usd": _f(h.value_usd),
            "pct_of_fund": _f(h.percentage),
            "payoff": payoff if payoff in ("long", "short") else None,
            "filing": {"accession_number": f.accession_number, "form": f.form,
                       "filed_date": f.filing_date.isoformat(),
                       "source_url": _archives(f.registrant_cik, f.accession_number),
                       "amends": amends},
            "source": {"file": f.source_file, "dataset": _dataset(f.source_file)},
            "_tie": (f.accession_number, h.holding_id),
        })  # fmt: skip
    short = lambda r: r["payoff"] == "short"  # noqa: E731
    keys = {
        "value": lambda r: (-_sort_value(r["value_usd"], short(r)), r["_tie"]),
        "pct_of_fund": lambda r: (-_sort_value(r["pct_of_fund"], short(r)), r["_tie"]),
        "shares": lambda r: (-_sort_value(r["shares"], short(r)), r["_tie"]),
        "report_date": lambda r: (-date.fromisoformat(r["report_date"]).toordinal(), r["_tie"]),
        "fund": lambda r: ((r["fund"]["series_name"] or r["fund"]["registrant_name"] or "").upper(),
                           r["_tie"]),
    }  # fmt: skip
    rows.sort(key=keys[sort])
    for r in rows:
        r.pop("_tie")
    page, more = rows[offset : offset + limit], len(rows) > offset + limit
    loaded = sorted(n for n in known)
    span = db.execute(select(func.min(NportFund.report_date), func.max(NportFund.report_date))
                      .where(*eligible)).one()  # fmt: skip
    notes = list(NOTES)
    notes.append(dev("value_usd and pct_of_fund are as the fund filed them; pct_of_fund is a "
                     "percentage (7.04 means 7.04%)."))  # fmt: skip
    notes.append(dev("An NPORT-P/A replaces its original for the same series and report date."))
    if not rows:
        if latest is None:
            notes.append("No fund holdings of this company were found in the Form N-PORT data "
                         "loaded.")  # fmt: skip
        else:
            notes.append(
                f"No fund reported holding this company with a report date in this "
                f"window; the latest report date with holdings is {latest.isoformat()}."
            )
    return {
        "cik": cik, "since": since.isoformat(), "until": until.isoformat(),
        "total": len(rows), "data": page,
        "meta": {"limit": limit, "offset": offset, "has_more": more,
                 "next_offset": offset + limit if more else None},
        "coverage": {"from": span[0].isoformat() if span[0] else None,
                     "through": span[1].isoformat() if span[1] else None,
                     "files": loaded, "latest_file": loaded[-1] if loaded else None,
                     "latest_dataset": _dataset(loaded[-1]) if loaded else None},
        "notes": notes,
    }  # fmt: skip
