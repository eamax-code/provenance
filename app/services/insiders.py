"""Insiders from Forms 3, 4 and 5: who reports as a director, officer or 10% owner of a company,
what they bought, sold and hold (GH #24, ADR 0011).

Two sources, one shape:
- The SEC's insider transaction data sets: every Form 3, 4 and 5 of a quarter as tab-separated
  tables, published a few weeks after the quarter ends. One download per quarter.
- For filings newer than the latest data set, the filing's own XML (the `filings` table already
  lists every Form 4 by accession, so only the gap is fetched).

Owner street addresses are in both sources and are never stored. Rows are replaced per
accession, so reloading a quarter or refetching a filing is idempotent.
"""

from __future__ import annotations

import csv
import hashlib
import io
import logging
import re
import zipfile
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path
from xml.etree import ElementTree

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.orm import Session

from app.core.logging import log_event
from app.db.models import Filing, InsiderDataset, InsiderFiling, InsiderTransaction, utcnow
from app.services.sec_client import SecClient, SecClientError, normalize_cik

logger = logging.getLogger("app.insiders")

DATASETS_PAGE = "https://www.sec.gov/data-research/sec-markets-data/insider-transactions-data-sets"
FORMS = ("3", "3/A", "4", "4/A", "5", "5/A")
# Transaction codes (Form 4 general instructions, 8): open-market and private purchases and sales
OPEN_MARKET = {"P": "purchase", "S": "sale"}
CODE_LABELS = {
    "P": "open-market purchase",
    "S": "open-market sale",
    "A": "grant or award",
    "M": "option exercise",
    "F": "shares withheld for tax",
    "G": "gift",
    "D": "disposition to the issuer",
    "C": "conversion",
    "X": "exercise of in-the-money option",
    "J": "other acquisition or disposition",
    "W": "acquired or disposed by will",
    "I": "discretionary transaction",
    "E": "expiration of short position",
    "H": "expiration of long position",
    "O": "exercise of out-of-the-money option",
    "K": "equity swap",
    "U": "tender of shares in a change of control",
    "V": "voluntarily reported",
    "Z": "deposit into or withdrawal from a voting trust",
    "L": "small acquisition",
}
CURRENT_YEARS = 2  # an insider who has not filed for this long is shown as former
_BATCH = 5000


# ---- parsing -----------------------------------------------------------------------------


def _date(value: str | None) -> date | None:
    value = (value or "").strip()
    if not value:
        return None
    for fmt in ("%d-%b-%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(value[:11] if fmt == "%d-%b-%Y" else value[:10], fmt).date()
        except ValueError:
            continue
    return None


def _num(value: str | None) -> Decimal | None:
    value = (value or "").strip().replace(",", "")
    if not value:
        return None
    try:
        d = Decimal(value)
    except InvalidOperation:
        return None
    return d if d.is_finite() and abs(d) < Decimal("1e19") else None


def _flag(value: str | None) -> bool | None:
    v = (value or "").strip().lower()
    if v in ("1", "true", "y"):
        return True
    if v in ("0", "false", "n"):
        return False
    return None


def _text(value: str | None, limit: int = 300) -> str | None:
    v = " ".join((value or "").split())
    return v[:limit] or None


def _owner_row(acc: str, cik: str, name: str, rel: Iterable[str], title, other) -> dict:
    rel = {r.strip().lower() for r in rel}
    return {
        "accession_number": acc,
        "owner_cik": normalize_cik(cik),
        "owner_name": _text(name, 200) or "Unknown",
        "is_director": "director" in rel,
        "is_officer": "officer" in rel,
        "is_ten_percent_owner": "tenpercentowner" in rel,
        "is_other": "other" in rel,
        "officer_title": _text(title, 200),
        "other_text": _text(other, 200),
    }


# F-03f: a purchase under a plan, not in the open market: an employee or director stock purchase
# plan, a plan trust or dividend reinvestment, named by the line's ownership text or by a footnote
# on the line itself (not one on the shares held after it, which often lists plan holdings). A
# footnote that says "includes" (other shares, as Gould Investors' and the dividend-reinvestment
# shares "included" in a total) or names a Rule 10b5-1 plan (a trading plan for open-market buys:
# "a Rule 10b5-1 stock purchase plan") does not make it one; nor does one that says "open market",
# unless it names an employee stock purchase plan or a plan trust (Kingsway's ESPP administrator
# buys in the open market)
PLAN_STRONG = re.compile(r"employee (?:stock|share) purchase|\bESPP\b|plan trust", re.I)
PLAN_WORDS = re.compile(r"employee (?:stock|share) purchase|stock purchase plan|\bESPP\b"
                        r"|dividend reinvest|\bDRIP\b|plan trust", re.I)  # fmt: skip
NOT_PLAN = re.compile(r"\bincludes?\b|\bincluding\b|10b5", re.I)
OPEN_MARKET_WORDS = re.compile(r"open[- ]market", re.I)
LINE_FN = ("SECURITY_TITLE_FN", "TRANS_DATE_FN", "DEEMED_EXECUTION_DATE_FN", "TRANS_CODE_FN",
           "TRANS_TIMELINESS_FN", "TRANS_SHARES_FN", "TRANS_PRICEPERSHARE_FN",
           "TRANS_ACQUIRED_DISP_CD_FN", "DIRECT_INDIRECT_OWNERSHIP_FN",
           "NATURE_OF_OWNERSHIP_FN")  # fmt: skip


def _plan_note(n: str) -> bool:
    if not PLAN_WORDS.search(n) or NOT_PLAN.search(n):
        return False
    return bool(PLAN_STRONG.search(n)) or not OPEN_MARKET_WORDS.search(n)


def plan_purchase(code: str | None, nature: str | None, notes: Iterable[str]) -> bool | None:
    """F-03f: True for a code-P line bought under a plan, False for one in the open market,
    None for any other code."""
    if (code or "").strip() != "P":
        return None
    return bool(PLAN_WORDS.search(nature or "")) or any(_plan_note(n) for n in notes)


def plan_inferred(code: str | None, shares, stated: bool | None) -> bool | None:
    """F-03g: a code-P line whose filing states no plan but whose shares are a fraction under 100
    (in a check of 30: dividend reinvestment, director and employee plans, fund subscriptions;
    1 wrong, an adult son's fractional buys through a broker). Three insiders buying on one
    date at one price was checked too and is not a rule: half were one purchase reported by
    related filers (BRT's Gould Investors, ICONIQ, Endeavor)."""
    if (code or "").strip() != "P":
        return None
    if stated or shares is None:
        return False
    v = Decimal(str(shares))
    return v < 100 and v != v.to_integral_value()


def _tx_row(acc: str, kind: str, derivative: bool, key: str, r: dict,
            notes: Iterable[str] = ()) -> dict:  # fmt: skip
    out = {
        "accession_number": acc,
        "row_kind": kind,
        "is_derivative": derivative,
        "row_key": key,
        "security_title": _text(r.get("SECURITY_TITLE"), 200),
        "trans_date": _date(r.get("TRANS_DATE")),
        "trans_code": _text(r.get("TRANS_CODE"), 4),
        "shares": _num(r.get("TRANS_SHARES")),
        "price": _num(r.get("TRANS_PRICEPERSHARE")),
        "acquired_disposed": _text(r.get("TRANS_ACQUIRED_DISP_CD"), 1),
        "shares_after": _num(r.get("SHRS_OWND_FOLWNG_TRANS")),
        "direct_indirect": _text(r.get("DIRECT_INDIRECT_OWNERSHIP"), 1),
        "nature_of_ownership": _text(r.get("NATURE_OF_OWNERSHIP"), 200),
        "underlying_title": _text(r.get("UNDLYNG_SEC_TITLE"), 200),
        "underlying_shares": _num(r.get("UNDLYNG_SEC_SHARES")),
        "exercise_price": _num(r.get("CONV_EXERCISE_PRICE")),
        "plan_purchase": None
        if derivative or kind != "transaction"
        else plan_purchase(r.get("TRANS_CODE"), r.get("NATURE_OF_OWNERSHIP"), notes),  # fmt: skip
    }
    if not derivative and kind == "transaction":  # F-03g
        out["plan_inferred"] = plan_inferred(r.get("TRANS_CODE"), out["shares"],
                                             out["plan_purchase"])  # fmt: skip
    else:
        out["plan_inferred"] = None
    return out


@dataclass
class Parsed:
    """Filings (by accession), their owners and their rows, ready to store."""

    filings: dict[str, dict] = field(default_factory=dict)
    owners: list[dict] = field(default_factory=list)
    rows: list[dict] = field(default_factory=list)
    # F-03e: signatures, remarks and footnotes, as filed (XML only; the data sets load theirs
    # through scripts/load_insider_filing_text.py)
    texts: dict[str, dict] = field(default_factory=dict)


def _tsv(zf: zipfile.ZipFile, name: str) -> Iterator[dict]:
    member = next((n for n in zf.namelist() if n.upper().endswith(name)), None)
    if member is None:
        return
    with zf.open(member) as raw:
        text = io.TextIOWrapper(raw, encoding="utf-8", errors="replace", newline="")
        yield from csv.DictReader(text, delimiter="\t", quoting=csv.QUOTE_NONE)


def parse_dataset(path: Path, issuers: set[str] | None = None) -> Parsed:
    """One quarter's zip. `issuers` keeps only those issuer CIKs (None keeps all)."""
    out = Parsed()
    with zipfile.ZipFile(path) as zf:
        for r in _tsv(zf, "SUBMISSION.TSV"):
            form = (r.get("DOCUMENT_TYPE") or "").strip()
            filed = _date(r.get("FILING_DATE"))
            try:
                issuer = normalize_cik(r.get("ISSUERCIK") or "")
            except ValueError:
                continue
            if (
                form not in FORMS
                or filed is None
                or (issuers is not None and issuer not in issuers)
            ):
                continue
            out.filings[r["ACCESSION_NUMBER"].strip()] = {
                "issuer_cik": issuer,
                "form_type": form,
                "filing_date": filed,
                "period_of_report": _date(r.get("PERIOD_OF_REPORT")),
                "plan_10b5_1": _flag(r.get("AFF10B5ONE")),
                "not_subject_sec16": _flag(r.get("NOT_SUBJECT_SEC16")),
            }
        seen: set[tuple[str, str]] = set()
        for r in _tsv(zf, "REPORTINGOWNER.TSV"):
            acc = r["ACCESSION_NUMBER"].strip()
            cik = (r.get("RPTOWNERCIK") or "").strip()
            if acc not in out.filings or not cik.isdigit() or (acc, cik) in seen:
                continue
            seen.add((acc, cik))
            rel = (r.get("RPTOWNER_RELATIONSHIP") or "").split(",")
            out.owners.append(
                _owner_row(
                    acc,
                    cik,
                    r.get("RPTOWNERNAME") or "",
                    rel,
                    r.get("RPTOWNER_TITLE"),
                    r.get("RPTOWNER_TXT"),
                )  # fmt: skip
            )
        from app.services.insider_screener import unquote

        notes: dict[tuple, str] = {}  # F-03f: (accession, footnote id) -> text
        for r in _tsv(zf, "FOOTNOTES.TSV"):
            acc = r["ACCESSION_NUMBER"].strip()
            if acc in out.filings and r.get("FOOTNOTE_TXT"):
                notes[(acc, (r.get("FOOTNOTE_ID") or "").strip())] = unquote(r["FOOTNOTE_TXT"])
        for name, kind, deriv in (
            ("NONDERIV_TRANS.TSV", "transaction", False),
            ("NONDERIV_HOLDING.TSV", "holding", False),
            ("DERIV_TRANS.TSV", "transaction", True),
            ("DERIV_HOLDING.TSV", "holding", True),
        ):
            sk = name.replace(".TSV", "_SK")
            for r in _tsv(zf, name):
                acc = r["ACCESSION_NUMBER"].strip()
                if acc in out.filings:
                    mine = [notes.get((acc, i.strip()), "") for f in LINE_FN
                            for i in (r.get(f) or "").split(",") if i.strip()]  # fmt: skip
                    out.rows.append(_tx_row(acc, kind, deriv, (r.get(sk) or "").strip(), r,
                                            mine))  # fmt: skip
    return out


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _find(node, path: str) -> str | None:
    """Text of the first descendant matching a slash path of local names; <value> is unwrapped."""
    cur = [node]
    for part in path.split("/"):
        cur = [c for n in cur for c in n if _local(c.tag) == part]
        if not cur:
            return None
    n = cur[0]
    val = next((c for c in n if _local(c.tag) == "value"), None)
    return ((val if val is not None else n).text or "").strip() or None


def safe_xml(text: str):
    """Parse an EDGAR XML document. Documents that declare a DTD or entities are refused."""
    head = text[:4096].upper()
    if "<!DOCTYPE" in head or "<!ENTITY" in text.upper():
        raise ValueError("XML with a DTD or entities is not accepted")
    return ElementTree.fromstring(text.encode("utf-8"))


_XML_FLAGS = (
    ("isDirector", "director"),
    ("isOfficer", "officer"),
    ("isTenPercentOwner", "tenpercentowner"),
    ("isOther", "other"),
)


def parse_ownership_xml(text: str, accession: str, filing_date: date) -> Parsed:
    """One Form 3, 4 or 5 XML (ownershipDocument) in the data set's shape."""
    root = safe_xml(text)
    out = Parsed()
    form = _find(root, "documentType") or ""
    issuer = _find(root, "issuer/issuerCik") or ""
    if form not in FORMS or not issuer.isdigit():
        return out
    out.filings[accession] = {
        "issuer_cik": normalize_cik(issuer),
        "form_type": form,
        "filing_date": filing_date,
        "period_of_report": _date(_find(root, "periodOfReport")),
        "plan_10b5_1": _flag(_find(root, "aff10b5One")),
        "not_subject_sec16": _flag(_find(root, "notSubjectToSection16")),
    }
    for ro in (c for c in root if _local(c.tag) == "reportingOwner"):
        cik = _find(ro, "reportingOwnerId/rptOwnerCik") or ""
        if not cik.isdigit():
            continue
        rel = ro.find("{*}reportingOwnerRelationship")
        flags = []
        for tag, word in _XML_FLAGS:
            if rel is not None and _flag(_find(rel, tag)):
                flags.append(word)
        out.owners.append(
            _owner_row(
                accession,
                cik,
                _find(ro, "reportingOwnerId/rptOwnerName") or "",
                flags,
                _find(rel, "officerTitle") if rel is not None else None,
                _find(rel, "otherText") if rel is not None else None,
            )  # fmt: skip
        )
    tables = (
        ("nonDerivativeTable", "nonDerivativeTransaction", "transaction", False),
        ("nonDerivativeTable", "nonDerivativeHolding", "holding", False),
        ("derivativeTable", "derivativeTransaction", "transaction", True),
        ("derivativeTable", "derivativeHolding", "holding", True),
    )
    notes = {n.get("id"): " ".join(" ".join(n.itertext()).split())
             for n in root.iter() if _local(n.tag) == "footnote"}  # fmt: skip

    def line_ids(node) -> list[str]:
        """F-03f: the footnotes on a line, not those on the shares held after it."""
        out_ids = []
        for c in node:
            if _local(c.tag) == "postTransactionAmounts":
                continue
            if _local(c.tag) == "footnoteId" and c.get("id"):
                out_ids.append(c.get("id"))
            out_ids += line_ids(c)
        return out_ids

    for table, tag, kind, deriv in tables:
        t = next((c for c in root if _local(c.tag) == table), None)
        if t is None:
            continue
        for i, n in enumerate(c for c in t if _local(c.tag) == tag):
            r = {
                "SECURITY_TITLE": _find(n, "securityTitle"),
                "TRANS_DATE": _find(n, "transactionDate"),
                "TRANS_CODE": _find(n, "transactionCoding/transactionCode"),
                "TRANS_SHARES": _find(n, "transactionAmounts/transactionShares"),
                "TRANS_PRICEPERSHARE": _find(n, "transactionAmounts/transactionPricePerShare"),
                "TRANS_ACQUIRED_DISP_CD": _find(
                    n, "transactionAmounts/transactionAcquiredDisposedCode"
                ),
                "SHRS_OWND_FOLWNG_TRANS": _find(
                    n, "postTransactionAmounts/sharesOwnedFollowingTransaction"
                ),
                "DIRECT_INDIRECT_OWNERSHIP": _find(n, "ownershipNature/directOrIndirectOwnership"),
                "NATURE_OF_OWNERSHIP": _find(n, "ownershipNature/natureOfOwnership"),
                "UNDLYNG_SEC_TITLE": _find(n, "underlyingSecurity/underlyingSecurityTitle"),
                "UNDLYNG_SEC_SHARES": _find(n, "underlyingSecurity/underlyingSecurityShares"),
                "CONV_EXERCISE_PRICE": _find(n, "conversionOrExercisePrice"),
            }
            out.rows.append(_tx_row(accession, kind, deriv, f"x{i}", r,
                                    [notes.get(x, "") for x in line_ids(n)]))  # fmt: skip

    def flat(node) -> str:
        return " ".join(" ".join(node.itertext()).split())

    sigs = [flat(n) for n in root.iter() if _local(n.tag) == "signatureName"]
    notes = [flat(n) for n in root.iter() if _local(n.tag) == "footnote"]
    remarks = next((flat(n) for n in root if _local(n.tag) == "remarks"), None)
    out.texts[accession] = {"signatures": [x for x in sigs if x],
                            "remarks": remarks or None,
                            "footnotes": [x for x in notes if x]}  # fmt: skip
    return out


# ---- storing -----------------------------------------------------------------------------


def _chunks(items: list, size: int) -> Iterator[list]:
    for i in range(0, len(items), size):
        yield items[i : i + size]


def store(db: Session, parsed: Parsed, source: str) -> tuple[int, int]:
    """Replace the given filings' owners and rows, and the screener's groups of those filings
    (Q-03f). Returns (owner rows, transaction rows)."""
    from app.services import insider_screener

    accs = list(parsed.filings)
    fresh = insider_screener.groups_fresh(db)  # only fresh groups stay stamped fresh
    for chunk in _chunks(accs, 500):
        db.execute(delete(InsiderFiling).where(InsiderFiling.accession_number.in_(chunk)))
        db.execute(delete(InsiderTransaction).where(InsiderTransaction.accession_number.in_(chunk)))
    owners = [{**o, **parsed.filings[o["accession_number"]], "source": source}
              for o in parsed.owners]  # fmt: skip
    rows = [{**r, "issuer_cik": parsed.filings[r["accession_number"]]["issuer_cik"]}
            for r in parsed.rows]  # fmt: skip
    for chunk in _chunks(owners, _BATCH):
        db.execute(insert(InsiderFiling), chunk)
    for chunk in _chunks(rows, _BATCH):
        db.execute(insert(InsiderTransaction), chunk)
    insider_screener.refresh_groups(db, accs, stamp=fresh)
    store_texts(db, parsed, source)
    return len(owners), len(rows)


# K-02c F1 (PM, 18 Dec): an officer title of "See Remarks": the title is in the filing's remarks
SEE_REMARKS = re.compile(r"\(?\s*(?:please\s+)?see\s+remarks?\b[^)]*\)?\.?", re.I)


def keeps_text(owner_name: str | None, officer_title: str | None) -> bool:
    """A Form 3/4/5 whose texts are stored (insider_filing_text): one with an entity reporting
    owner (F-03d/F-03e), or one whose officer title is "See Remarks" (K-02c F1)."""
    return is_entity(owner_name or "") or bool(officer_title and SEE_REMARKS.search(officer_title))


def store_texts(db: Session, parsed: Parsed, source: str) -> int:
    """F-03e: the signatures, remarks and footnotes of the parsed filings that have an entity
    reporting owner (cluster buying links a fund to whoever controls it from these), or an officer
    title of "See Remarks" (K-02c F1: the title is in the remarks)."""
    import json

    from app.db.models import InsiderFilingText

    entity = {o["accession_number"] for o in parsed.owners
              if keeps_text(o.get("owner_name"), o.get("officer_title"))}  # fmt: skip
    keep = [a for a in parsed.texts if a in entity]
    for a in keep:
        t = parsed.texts[a]
        db.merge(InsiderFilingText(accession_number=a, signatures=json.dumps(t["signatures"]),
                                   remarks=t["remarks"], footnotes=json.dumps(t["footnotes"]),
                                   source=source))  # fmt: skip
    return len(keep)


def discover_datasets(client: SecClient) -> dict[str, str]:
    """Quarter -> download URL, read from the SEC's data set page."""
    page = client.get_text(DATASETS_PAGE).data
    found = {}
    for href, q in re.findall(r'href="([^"]*/(\d{4}q[1-4])_form345\.zip)"', page):
        found[q] = href if href.startswith("http") else "https://www.sec.gov" + href
    return dict(sorted(found.items()))


def load_dataset(db: Session, path: Path, quarter: str, issuers: set[str] | None = None) -> dict:
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    prev = db.get(InsiderDataset, quarter)
    if prev is not None and prev.sha256 == digest:
        return {"quarter": quarter, "skipped": True}
    parsed = parse_dataset(path, issuers)
    n_owners, n_rows = store(db, parsed, f"dataset:{quarter}")
    last = max((f["filing_date"] for f in parsed.filings.values()), default=None)
    if prev is None:
        prev = InsiderDataset(quarter=quarter, sha256=digest)
        db.add(prev)
    prev.sha256, prev.filings, prev.rows = digest, len(parsed.filings), n_rows
    prev.last_filing_date, prev.loaded_at = last, utcnow()
    db.commit()
    stats = {"quarter": quarter, "filings": len(parsed.filings), "owners": n_owners,
             "rows": n_rows, "last_filing_date": last and last.isoformat()}  # fmt: skip
    log_event(logger, logging.INFO, "insider dataset loaded", **stats)
    return stats


def apply_sec16_box(db: Session, path: Path) -> dict:
    """G-1d backfill: set not_subject_sec16 on the owner rows already stored from one quarterly
    data set, from its SUBMISSION.TSV (the rows themselves are left as they are). Filings in the
    data set that are not stored are skipped."""
    ticked, clear = [], []
    with zipfile.ZipFile(path) as zf:
        for r in _tsv(zf, "SUBMISSION.TSV"):
            box = _flag(r.get("NOT_SUBJECT_SEC16"))
            if box is not None:
                (ticked if box else clear).append(r["ACCESSION_NUMBER"].strip())
    updated = 0
    for value, accs in ((True, ticked), (False, clear)):
        for chunk in _chunks(accs, 5000):
            updated += db.execute(update(InsiderFiling)
                                  .where(InsiderFiling.accession_number.in_(chunk))
                                  .values(not_subject_sec16=value)).rowcount or 0  # fmt: skip
    db.commit()
    return {"data_set": path.name, "filings": len(ticked) + len(clear), "ticked": len(ticked),
            "owner_rows_updated": updated}  # fmt: skip


def apply_sec16_box_from_cache(db: Session, client: SecClient) -> dict:
    """G-1d backfill for rows read from a filing's XML (not a data set), stored before the box
    was kept: the box from that XML when the SEC cache on disk holds it. Cache only: never a
    request (an uncached filing is counted, not fetched). An XML without the element stays null,
    as a blank in the data sets does."""
    todo = db.execute(
        select(InsiderFiling.accession_number, Filing.primary_document, Filing.source_url)
        .join(Filing, Filing.accession_number == InsiderFiling.accession_number)
        .where(InsiderFiling.not_subject_sec16.is_(None),
               InsiderFiling.source.not_like("dataset:%"))
        .distinct()
    ).all()  # fmt: skip
    seen, cached, ticked, clear = set(), 0, [], []
    for acc, doc, src in todo:
        if acc in seen:
            continue
        seen.add(acc)
        url = _xml_url(Filing(primary_document=doc, source_url=src))
        entry = client._cache_read(url) if url else None
        if not entry or not entry.get("body"):
            continue
        cached += 1
        try:
            box = _flag(_find(safe_xml(entry["body"]), "notSubjectToSection16"))
        except Exception:  # noqa: BLE001 - a cached body that is not XML gives no box
            continue
        if box is not None:
            (ticked if box else clear).append(acc)
    for value, accs in ((True, ticked), (False, clear)):
        for chunk in _chunks(accs, 5000):
            db.execute(update(InsiderFiling).where(InsiderFiling.accession_number.in_(chunk))
                       .values(not_subject_sec16=value))  # fmt: skip
    db.commit()
    return {"xml_filings_without_box": len(seen), "cached": cached,
            "box_read": len(ticked) + len(clear), "ticked": len(ticked),
            "not_cached": len(seen) - cached}  # fmt: skip


class BoxFileError(Exception):
    pass


def apply_sec16_box_file(db: Session, path: Path) -> dict:
    """G-1d: apply a file of (accession_number, not_subject_sec16) read from filings' XML
    (deploy/data/sec16_box_xml.csv, PM 11 Dec), so the server needs no SEC reads for rows the dump
    already holds. The file's sha256 must match `<file>.sha256` beside it. Idempotent: a null
    value is set (applied), an equal one is left (skipped), an accession the database does not
    hold is not applied (refused). A non-null value that differs stops the whole file before
    anything is written."""
    want = hashlib.sha256(path.read_bytes()).hexdigest()
    side = path.with_name(path.name + ".sha256")
    stated = side.read_text().split()[0] if side.exists() else None
    if stated != want:
        raise BoxFileError(f"{path.name}: sha256 {want} does not match {side.name} ({stated})")
    values: dict[str, bool] = {}
    with path.open(newline="") as fh:
        for r in csv.DictReader(fh):
            v = _flag(r["not_subject_sec16"])
            if v is None:
                raise BoxFileError(f"{r['accession_number']}: not a true/false value")
            values[r["accession_number"].strip()] = v
    have: dict[str, set] = {}
    for chunk in _chunks(list(values), 5000):
        for acc, box in db.execute(select(InsiderFiling.accession_number,
                                          InsiderFiling.not_subject_sec16)
                                   .where(InsiderFiling.accession_number.in_(chunk))):  # fmt: skip
            have.setdefault(acc, set()).add(box)
    conflicts = [acc for acc, boxes in have.items()
                 if any(b is not None and b != values[acc] for b in boxes)]  # fmt: skip
    if conflicts:
        raise BoxFileError(f"{len(conflicts)} accession(s) hold a different value; nothing "
                           f"written: {', '.join(sorted(conflicts)[:10])}")  # fmt: skip
    todo = {acc: values[acc] for acc, boxes in have.items() if None in boxes}
    for value in (True, False):
        accs = [a for a, v in todo.items() if v is value]
        for chunk in _chunks(accs, 5000):
            db.execute(update(InsiderFiling)
                       .where(InsiderFiling.accession_number.in_(chunk),
                              InsiderFiling.not_subject_sec16.is_(None))
                       .values(not_subject_sec16=value))  # fmt: skip
    db.commit()
    return {"applied": len(todo), "skipped": len(have) - len(todo),
            "refused": len(values) - len(have)}  # fmt: skip


def dataset_coverage(db: Session) -> date | None:
    """The newest filing date the loaded data sets cover."""
    return db.scalar(select(func.max(InsiderDataset.last_filing_date)))


def _xml_url(f: Filing) -> str | None:
    doc = (f.primary_document or "").split("/")[-1]
    if not doc.lower().endswith(".xml"):
        return None
    base = f.source_url.rsplit("/", 1)[0]
    return f"{base}/{doc}"


def fill_recent(db: Session, client: SecClient, cik: str, limit: int = 40) -> dict:
    """Fetch Forms 3, 4 and 5 about `cik` filed after the newest loaded data set."""
    cik = normalize_cik(cik)
    since = dataset_coverage(db) or (date.today() - timedelta(days=120))
    have = select(InsiderFiling.accession_number).where(InsiderFiling.issuer_cik == cik)
    todo = db.scalars(
        select(Filing)
        .where(Filing.cik == cik, Filing.form_type.in_(FORMS), Filing.filing_date > since)
        .where(Filing.accession_number.not_in(have))
        .order_by(Filing.filing_date.desc())
        .limit(limit)
    ).all()
    fetched = failed = 0
    for f in todo:
        url = _xml_url(f)
        if url is None:
            continue
        try:
            text = client.get_text(url).data
            parsed = parse_ownership_xml(text, f.accession_number, f.filing_date)
        except (SecClientError, ValueError, ElementTree.ParseError):
            failed += 1
            continue
        if parsed.filings:
            store(db, parsed, "filing")
            fetched += 1
    db.commit()
    return {"cik": cik, "since": since.isoformat(), "fetched": fetched, "failed": failed,
            "pending": len(todo)}  # fmt: skip


# ---- reading -----------------------------------------------------------------------------

_ENTITY = re.compile(
    r"\b(inc|corp|corporation|co|company|llc|l\.l\.c|lp|l\.p|llp|ltd|limited|plc|fund|funds|"
    r"trust|holdings?|capital|partners|management|group|bank|associates|advisors|advisers|"
    r"investments?|ventures|foundation|sa|ag|nv|bv|gmbh|se|ab|asa|kk)\b\.?",
    re.I,
)


def is_entity(name: str) -> bool:
    return bool(_ENTITY.search(name or ""))


def display_name(name: str) -> str:
    """'COOK TIMOTHY D' -> 'Timothy D Cook'. EDGAR files people last name first; entity names
    are kept as filed. The name as filed is always returned alongside."""
    name = " ".join((name or "").split())
    if not name or is_entity(name) or " " not in name:
        return name
    last, rest = name.split(" ", 1)
    out = f"{rest} {last}"
    if out.isupper():
        out = re.sub(r"[A-Z]+", lambda m: m.group(0)[0] + m.group(0)[1:].lower(), out)
        out = re.sub(r"\bMc([a-z])", lambda m: "Mc" + m.group(1).upper(), out)
    return out


def role_label(r) -> str:
    parts = []
    if r["is_officer"]:
        parts.append(r["officer_title"] or "Officer")
    if r["is_director"]:
        parts.append("Director")
    if r["is_ten_percent_owner"]:
        parts.append("10% owner")
    if r["is_other"] and not parts:
        parts.append(r["other_text"] or "Other")
    return ", ".join(parts) or "Reporting person"


def _flags(r: InsiderFiling) -> dict:
    return {
        "is_director": r.is_director,
        "is_officer": r.is_officer,
        "is_ten_percent_owner": r.is_ten_percent_owner,
        "is_other": r.is_other,
        "officer_title": r.officer_title,
        "other_text": r.other_text,
    }


def roles(db: Session, cik: str, as_of: date | None = None) -> list[dict]:
    """Every reporting owner of `cik`, with the roles of their latest filing, first and last
    filing dates and filing count; `as_of` keeps only filings made by that date."""
    stmt = select(InsiderFiling).where(InsiderFiling.issuer_cik == normalize_cik(cik))
    if as_of:
        stmt = stmt.where(InsiderFiling.filing_date <= as_of)
    by_owner: dict[str, list[InsiderFiling]] = defaultdict(list)
    for r in db.scalars(stmt.order_by(InsiderFiling.filing_date, InsiderFiling.accession_number)):
        by_owner[r.owner_cik].append(r)
    today = as_of or date.today()
    out = []
    for owner, rows in by_owner.items():
        last = rows[-1]
        latest = _flags(last)
        out.append(
            {
                "owner_cik": owner,
                "name": display_name(last.owner_name),
                "name_as_filed": last.owner_name,
                "kind": "entity" if is_entity(last.owner_name) else "person",
                **latest,
                "role": role_label(latest),
                "first_filed": rows[0].filing_date,
                "last_filed": last.filing_date,
                "filings": len(rows),
                "current": (today - last.filing_date).days <= 365 * CURRENT_YEARS,
                "last_accession": last.accession_number,
                "last_form": last.form_type,
                "accessions": [r.accession_number for r in rows],
            }
        )
    out.sort(key=lambda o: (not o["current"], not o["is_officer"], not o["is_director"],
                            o["name"].lower()))  # fmt: skip
    return out


def activity(db: Session, cik: str, owners: list[dict], as_of: date | None = None) -> None:
    """Adds open-market buys and sells over the last 12 months and shares held after the latest
    report to each owner in `owners` (from roles()). Joint filings count for every owner."""
    cik = normalize_cik(cik)
    end = as_of or date.today()
    start = end - timedelta(days=365)
    acc_owner: dict[str, list[str]] = defaultdict(list)
    for o in owners:
        for a in o["accessions"]:
            acc_owner[a].append(o["owner_cik"])
    stmt = select(InsiderTransaction).where(
        InsiderTransaction.issuer_cik == cik, InsiderTransaction.is_derivative.is_(False)
    )
    rows = db.scalars(stmt).all()
    stats = {o["owner_cik"]: {"bought": Decimal(0), "sold": Decimal(0), "buys": 0, "sells": 0}
             for o in owners}  # fmt: skip
    last_acc = {o["owner_cik"]: o["last_accession"] for o in owners}
    held: dict[str, dict[tuple, Decimal]] = defaultdict(dict)
    for t in rows:
        for owner in acc_owner.get(t.accession_number, ()):
            if (
                t.row_kind == "transaction"
                and t.trans_code in OPEN_MARKET
                and t.trans_date
                and start < t.trans_date <= end
                and t.shares
            ):
                value = t.shares * (t.price or 0)
                if t.trans_code == "P":
                    stats[owner]["bought"] += value
                    stats[owner]["buys"] += 1
                else:
                    stats[owner]["sold"] += value
                    stats[owner]["sells"] += 1
            if t.accession_number == last_acc[owner] and t.shares_after is not None:
                key = (t.security_title, t.direct_indirect, t.nature_of_ownership)
                held[owner][key] = t.shares_after  # the last row per holding wins
    for o in owners:
        s = stats[o["owner_cik"]]
        o["open_market_12m"] = {
            "bought_value": float(round(s["bought"], 2)),
            "sold_value": float(round(s["sold"], 2)),
            "buys": s["buys"],
            "sells": s["sells"],
        }
        h = held.get(o["owner_cik"])
        o["shares_held"] = float(sum(h.values())) if h else None


def transactions(
    db: Session, cik: str, as_of: date | None = None, since: date | None = None,
    codes: set[str] | None = None, owner_cik: str | None = None, limit: int = 50,
    offset: int = 0,
) -> tuple[list[tuple[InsiderTransaction, InsiderFiling]], bool]:  # fmt: skip
    """Transactions about `cik`, newest first, each with one of its filing's owners."""
    cik = normalize_cik(cik)
    stmt = (
        select(InsiderTransaction, InsiderFiling)
        .join(InsiderFiling, InsiderFiling.accession_number == InsiderTransaction.accession_number)
        .where(InsiderTransaction.issuer_cik == cik, InsiderTransaction.row_kind == "transaction")
    )
    if as_of:
        stmt = stmt.where(InsiderFiling.filing_date <= as_of)
    if since:
        stmt = stmt.where(InsiderTransaction.trans_date >= since)
    if codes:
        stmt = stmt.where(InsiderTransaction.trans_code.in_(sorted(codes)))
    if owner_cik:
        stmt = stmt.where(InsiderFiling.owner_cik == normalize_cik(owner_cik))
    stmt = stmt.order_by(
        InsiderTransaction.trans_date.desc().nulls_last(),
        InsiderTransaction.accession_number.desc(),
        InsiderTransaction.id,
    )
    rows = db.execute(stmt.offset(offset).limit(limit + 1)).all()
    return [(r[0], r[1]) for r in rows[:limit]], len(rows) > limit


def other_roles(
    db: Session, owner_ciks: list[str], exclude_cik: str, as_of: date | None = None
) -> dict[str, list[dict]]:
    """For each owner, the other companies they report on (board interlocks and other roles),
    with the role of their latest filing there."""
    if not owner_ciks:
        return {}
    out: dict[str, dict[str, InsiderFiling]] = defaultdict(dict)
    for chunk in _chunks(owner_ciks, 500):
        stmt = select(InsiderFiling).where(
            InsiderFiling.owner_cik.in_(chunk), InsiderFiling.issuer_cik != exclude_cik
        )
        if as_of:
            stmt = stmt.where(InsiderFiling.filing_date <= as_of)
        for r in db.scalars(stmt.order_by(InsiderFiling.filing_date)):
            out[r.owner_cik][r.issuer_cik] = r  # the latest per issuer wins
    today = as_of or date.today()
    result: dict[str, list[dict]] = {}
    for owner, issuers in out.items():
        result[owner] = [
            {
                "issuer_cik": i,
                "role": role_label(_flags(r)),
                "is_director": r.is_director,
                "is_officer": r.is_officer,
                "is_ten_percent_owner": r.is_ten_percent_owner,
                "last_filed": r.filing_date,
                "last_accession": r.accession_number,
                "current": (today - r.filing_date).days <= 365 * CURRENT_YEARS,
            }
            for i, r in issuers.items()
        ]
    return result
