"""P2-16: the class of securities a Form 25 removes from listing (docs/contracts/form25.md).

An exchange files Form 25-NSE as structured XML (descriptionClassSecurity); an issuer files Form 25
as a document whose class is the text set above the caption "(Description of class of
securities)". Each notice is read once through the SEC client (the Archives copy, cached) and the
description is stored as filed. The class names (common, preferred, debt...) are read from that
description by rules, never guessed: a description the rules cannot name gives no class and a
reason.
"""

from __future__ import annotations

import html
import re
import xml.etree.ElementTree as ET

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Filing, Form25Notice, utcnow

FORMS = ("25", "25/A", "25-NSE", "25-NSE/A")
MAX_DESCRIPTION = 1000  # characters kept from the filing's description (a few list dozens of notes)


def doc_url(cik: str, accession_number: str, primary_document: str, form_type: str) -> str:
    """The notice's raw document: for a 25-NSE the XML in the filing folder (the primary
    document is an XSL rendering), else the primary document."""
    name = primary_document.split("/")[-1] if form_type.startswith("25-NSE") else primary_document
    return (f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/"
            f"{accession_number.replace('-', '')}/{name}")  # fmt: skip


def _clean(s: str | None) -> str | None:
    s = " ".join(html.unescape(s or "").split())
    return s[:MAX_DESCRIPTION] or None


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def parse_nse(xml: str) -> dict | None:
    """A Form 25-NSE: {exchange, description, rule_provision, issuer_cik}; None when it is not
    the XML."""
    try:
        root = ET.fromstring(xml.strip().encode())
    except ET.ParseError:
        return None
    if _local(root.tag) != "notificationOfRemoval":
        return None
    found: dict[str, str | None] = {"exchange": None, "description": None, "rule_provision": None,
                                    "issuer_cik": None}  # fmt: skip
    for el in root.iter():
        name = _local(el.tag)
        if name == "exchange":
            for c in el:
                if _local(c.tag) == "entityName":
                    found["exchange"] = _clean(c.text)
        elif name == "issuer":
            for c in el:
                if _local(c.tag) == "cik" and (c.text or "").strip().isdigit():
                    found["issuer_cik"] = c.text.strip().zfill(10)
        elif name == "descriptionClassSecurity":
            found["description"] = _clean(el.text)
        elif name == "ruleProvision":
            found["rule_provision"] = _clean(el.text)
    return found


def text_of(raw: str) -> str:
    raw = re.sub(r"(?is)<(script|style).*?</\1>", " ", raw)
    raw = re.sub(r"(?i)<br\s*/?>|</(p|div|tr|td|li)>", " ", raw)
    return " ".join(html.unescape(re.sub(r"(?s)<[^>]+>", " ", raw)).split())


CAPTION = re.compile(
    r"\(\s*description\s+of\s+(?:the\s+)?class(?:es)?\s+of\s+securit(?:y|ies)\s*\)", re.I
)
# The form's last field caption before the class: the address line, or in some forms separate
# "(Zip Code)" and "(Phone Number)" captions; else the issuer and exchange caption.
ADDRESS_END = re.compile(
    r"\(\s*address,?\s+including[^()]{0,200}?principal\s+execu(?:-\s*)?\w*(?:\s+offic\w*)?\s*\)?|"
    r"\(\s*address\b[^)]{0,240}\)|principal\s+executive\s+offic\w*\s*\)|\(\s*(?:tele)?phone\s+number[^)]{0,60}\)|"
    r"\(\s*zip\s+code\s*\)",
    re.I,
)
ISSUER_CAPTION = re.compile(r"\(\s*exact\s+name\s+of\s+issuer[^)]*\)", re.I)


def parse_issuer(raw: str) -> dict:
    """An issuer's Form 25 (HTML or text): {exchange: None, description, rule_provision: None}.
    The description is the text between the address caption and the class caption; with no
    caption found, description is None."""
    t = text_of(raw)
    m = CAPTION.search(t)
    if not m:
        return {"exchange": None, "description": None, "rule_provision": None}
    before = t[: m.start()]
    starts = [a.end() for a in ADDRESS_END.finditer(before)]
    if not starts:
        starts = [a.end() for a in ISSUER_CAPTION.finditer(before)]
    desc = before[starts[-1] :] if starts else ""
    desc = re.sub(r"^[\s_\-–—:;,.]+|[\s_\-–—:;,]+$", "", desc)
    return {"exchange": None, "description": _clean(desc), "rule_provision": None}


def read(client, f: Filing, other_ciks: list[str] | None = None) -> dict:
    """{description, exchange, rule_provision, read_status}: read_status is "read", "paper"
    (no electronic document), "missing" (not in the Archives), "no_description". A 25-NSE is
    listed under the exchange and the issuer, and the Archives serve it under either CIK: the
    copy already cached is read (other_ciks), so no document is fetched twice."""
    from app.services.sec_client import SecNotFound

    base = {"description": None, "exchange": None, "rule_provision": None}
    prim = f.primary_document or ""
    if not prim or prim.endswith(".paper"):
        return {**base, "read_status": "paper"}
    try:
        urls = [doc_url(c, f.accession_number, prim, f.form_type)
                for c in [f.cik, *(other_ciks or [])]]  # fmt: skip
        cached = getattr(client, "_cache_read", None)
        url = next((u for u in urls if cached and cached(u) is not None), urls[0])
        doc = client.get_text(url).data or ""
    except SecNotFound:
        return {**base, "read_status": "missing"}
    parsed = parse_nse(doc) if f.form_type.startswith("25-NSE") else None
    if parsed is None:
        parsed = parse_issuer(doc)
    return {**parsed, "read_status": "read" if parsed["description"] else "no_description"}


MIN_FREE_BYTES = 10 * 1024**3  # a long read stops cleanly below 10 GB free (it resumes)
DISK_CHECK_EVERY = 200


def low_disk(path: str = ".") -> bool:
    import shutil

    return shutil.disk_usage(path).free < MIN_FREE_BYTES


def load(db: Session, client, write: bool = True, limit: int | None = None,
         only: list[str] | None = None, disk_path: str = ".") -> dict:  # fmt: skip
    """Read every Form 25 not stored yet (cached documents cost no request). With write False
    nothing is stored and the rows are returned for review. Below 10 GB free it stops cleanly
    (stats["stopped"] = "low_disk"); the next run skips what is stored."""
    from app.services.sec_client import SecClientError

    have = set(db.scalars(select(Form25Notice.accession_number)))
    q = select(Filing).where(Filing.form_type.in_(FORMS))
    if only:
        q = q.where(Filing.accession_number.in_(only))
    filings, seen = [], set(have)
    ciks_of: dict[str, list[str]] = {}
    for f in db.scalars(q.order_by(Filing.filing_date.desc(), Filing.accession_number,
                                   Filing.cik)):  # fmt: skip
        ciks_of.setdefault(f.accession_number, []).append(f.cik)
        if f.accession_number not in seen:
            seen.add(f.accession_number)
            filings.append(f)
    filings = filings[:limit]
    stats: dict = {"filings": len(filings), "stored": 0, "failed": 0}
    rows = []
    for n, f in enumerate(filings):
        if n % DISK_CHECK_EVERY == 0 and low_disk(disk_path):
            stats["stopped"] = "low_disk"
            break
        try:
            got = read(client, f, [c for c in ciks_of[f.accession_number] if c != f.cik])
        except SecClientError:  # a 5xx after retries: left for the next run, which skips stored
            stats["failed"] += 1
            continue
        classes, reason = classify(got["description"], got["read_status"])
        # a 25-NSE is listed under the exchange and the issuer: the notice's own issuer CIK
        cik = got.get("issuer_cik") or f.cik
        row = {"accession_number": f.accession_number, "cik": cik, "form_type": f.form_type,
               "filing_date": f.filing_date, "exchange": got["exchange"],
               "description": got["description"], "rule_provision": got["rule_provision"],
               "classes": classes, "reason": reason}  # fmt: skip
        stats[got["read_status"]] = stats.get(got["read_status"], 0) + 1
        rows.append(row)
        if write:
            db.add(Form25Notice(**{**row, "classes": ",".join(classes) or None,
                                   "created_at": utcnow()}))  # fmt: skip
            stats["stored"] += 1
            if stats["stored"] % 2000 == 0:
                db.commit()
    if write:
        db.commit()
    stats["rows"] = rows if not write else None
    return stats


CLASSES = ("common", "preferred", "depositary", "debt", "warrants", "rights", "units", "fund")
# A part naming a fund (an ETF, a mutual fund's shares) is that fund's class, whatever else its
# name says ("High Yield Bond ETF"); an exchange-traded note is a note (debt).
FUND = re.compile(
    r"\betfs?\b|exchange[- ]traded\s+funds?|\bfunds?\b|"
    r"\b(?:proshares|direxion|ishares|spdr|wisdomtree)\b"  # ETF families named without "ETF"
)
ETN = re.compile(r"\betns?\b|exchange[- ]traded\s+notes?")
# Depositary shares that represent preferred stock are a preferred issue; American depositary
# shares (of ordinary or common shares) are their own class.
PREFERRED_DEPOSITARY = re.compile(
    r"(?<!american )deposit[ao]ry\s+(?:shares?|receipts?)\b[^;]*?\bpreferred"
)
# What follows "each", "representing", "exercisable for" ... describes the class just named (a
# unit's parts, a warrant's share): set aside up to the next "per share" or the part's end.
SUBORDINATE = re.compile(
    r",?\s*\b(?:each|representing|exercisable|to\s+purchase|entitl\w*|consisting|"
    r"convertible\s+(?:into|for)|exchangeable\s+(?:into|for)|which|evidenced\s+by|with\s+respect)"
    r"\b.*?(?:\bper\s+(?:whole\s+)?share\b|$)"
)
TOKENS = [  # tried left to right in the text; at one place the first that matches wins
    (
        "rights",
        r"(?:preferred\s+)?(?:stock\s+)?(?:share\s+)?(?:purchase|subscription)\s+rights|"
        r"\brights?\b",
    ),
    ("warrants", r"\bwarrants?\b"),
    (
        "preferred",
        r"(?<!non )(?<!non-)preferred\s+(?:stock|shares?|units?|securities)|"
        r"preference\s+(?:shares?|securities)|(?<!non )(?<!non-)\bpreferred\b|\bpfd\b",
    ),
    (
        "depositary",
        r"(?:american|global)\s+deposit[ao]ry\s+(?:shares?|receipts?)|\badss?\b|\badrs?\b|"
        r"deposit[ao]ry\s+(?:shares?|receipts?)",
    ),
    ("debt", r"\bnotes?\b|\bdebentures?\b|\bbonds?\b|\bdebt\s+securities\b"),
    (
        "common",
        r"common\s+(?:stock|shares?|units?)|ordinary\s+shares?|capital\s+stock|"
        r"(?:shares|units)\s+of\s+beneficial\s+interest|"
        r"limited\s+partner(?:ship)?\s+(?:units?|interests?)|voting\s+shares?|"
        r"class\s+[a-z]\s+(?:shares|stock)",
    ),
    ("units", r"\bunits?\b"),
]
TOKEN = re.compile("|".join(f"(?P<{name}>{pat})" for name, pat in TOKENS))
# parts: "...; ...", and "(1) Units ... and (2) Class A ..." list markers, not "twenty (20)"
PARTS = re.compile(r";|(?:^|\band\b|,)\s*\(\s*\d{1,2}\s*\)|\n")


def _part_classes(part: str) -> list[str]:
    if FUND.search(part):
        return ["fund"]
    if ETN.search(part):
        return ["debt"]
    found = []
    if PREFERRED_DEPOSITARY.search(part):
        found.append("preferred")
        part = PREFERRED_DEPOSITARY.sub(" ", part)
    main = SUBORDINATE.sub(" ", part)
    for m in TOKEN.finditer(main):
        found.append(m.lastgroup)
    return found


def classify(description: str | None, read_status: str = "read") -> tuple[list[str], str | None]:
    """(classes, reason): every class the description names, in order, and why there is no
    single class. reason is None for exactly one class, "several_classes", "not_named" (a
    description the rules cannot name), or the read status ("paper", "missing",
    "no_description")."""
    if read_status != "read" or not description:
        return [], (read_status if read_status != "read" else "no_description")
    text = " ".join(description.lower().replace("’", "'").split())
    per_part = [_part_classes(p) for p in PARTS.split(text) if p.strip()]
    named = [c for cs in per_part for c in cs]
    if named and set(named) == {"fund"}:
        named = ["fund"]  # a list of funds: a part cut short of "ETF" is still one of them
    classes = list(dict.fromkeys(named))
    if not classes:
        return [], "not_named"
    return classes, (None if len(classes) == 1 else "several_classes")


LABELS = {"common": "common stock", "preferred": "preferred stock",
          "depositary": "depositary shares", "debt": "notes", "warrants": "warrants",
          "rights": "rights", "units": "units", "fund": "fund shares"}  # fmt: skip


def as_security(row: Form25Notice | None) -> dict:
    """The `security` object of a delisting event (docs/contracts/form25.md); a filing not read
    yet gives reason "not_read"."""
    if row is None:
        return {"description": None, "classes": [], "security_class": None,
                "reason": "not_read", "exchange": None, "rule_provision": None}  # fmt: skip
    classes = row.classes.split(",") if row.classes else []
    return {"description": row.description, "classes": classes,
            "security_class": classes[0] if len(classes) == 1 else None,
            "reason": row.reason, "exchange": row.exchange,
            "rule_provision": row.rule_provision}  # fmt: skip


def securities(db: Session, accessions: list[str]) -> dict[str, dict]:
    """{accession: security} for these Form 25 filings, not read ones included."""
    if not accessions:
        return {}
    q = select(Form25Notice).where(Form25Notice.accession_number.in_(set(accessions)))
    rows = {r.accession_number: r for r in db.scalars(q)}
    return {a: as_security(rows.get(a)) for a in accessions}


def title(security: dict) -> str | None:
    """ "Form 25: warrants removed from listing"; None when no class is named."""
    names = [LABELS[c] for c in security["classes"] if c in LABELS]
    if not names:
        return None
    said = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]
    return f"Form 25: {said} removed from listing"


def for_company(db: Session, cik: str, as_of=None, limit: int = 50, offset: int = 0) -> dict:
    """A company's Form 25 notices, newest first (docs/contracts/form25.md)."""
    q = select(Form25Notice).where(Form25Notice.cik == cik)
    if as_of:
        q = q.where(Form25Notice.filing_date <= as_of)
    q = q.order_by(Form25Notice.filing_date.desc(), Form25Notice.accession_number.desc())
    rows = list(db.scalars(q.offset(offset).limit(limit + 1)))
    data = [{
        "accession_number": r.accession_number, "form_type": r.form_type,
        "filing_date": r.filing_date.isoformat(),
        "source_url": (f"https://www.sec.gov/Archives/edgar/data/{int(r.cik)}/"
                       f"{r.accession_number.replace('-', '')}/{r.accession_number}-index.html"),
        "security": as_security(r),
    } for r in rows[:limit]]  # fmt: skip
    return {"cik": cik, "data": data,
            "meta": {"limit": limit, "offset": offset, "has_more": len(rows) > limit},
            "notes": [NOTE]}  # fmt: skip


NOTE = ("A Form 25 removes one or more classes of securities from an exchange; a class other than "
        "the common stock (or depositary shares) does not mean the company left the exchange. "
        "The description is as filed; the classes are read from it by rules.")  # fmt: skip
