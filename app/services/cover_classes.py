"""P-01b: the share classes on a company's 10-K or 10-Q cover (docs/contracts/valuation-inputs.md).

The SEC's company facts drop dimensioned cover facts, so a company with Class A and Class B
stock shows only an undimensioned total, or nothing. Each filing's own cover report (R1.htm,
titled "Cover" or "Document and Entity Information"; FilingSummary.xml names it when R1 is not)
lists dei:EntityCommonStockSharesOutstanding per class: a header row naming the class of stock
member, then its count. A class counts when its count is non-zero (loanDepot's Class C and D, at
zero, do not). Read through SecClient (cached, fair access); small documents (about 50 KB).
"""

from __future__ import annotations

import html
import json
import re
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import CoverShareClasses, Filing

FORMS = ("10-K", "10-Q", "10-KT")
RECENT_DAYS = 456
_ROW = re.compile(r"<tr\b([^>]*)>(.*?)</tr>", re.S | re.I)
_DEFREF = re.compile(r"defref_([\w-]+(?:=[\w-]+)?)")
_COVER_TITLE = re.compile(r"cover|document\s+and\s+entity|entity\s+information", re.I)
# members of the class-of-stock axis that are not common equity: preferred stock, depositary
# shares (of preferred, or ADSs of the ordinary shares already counted), notes, warrants, rights
_NOT_COMMON = re.compile(r"prefer|depositar|depositor|^adr|note|debenture|bond|warrant|right|due\d",
                         re.I)
_NEVER_COMMON = re.compile(r"warrant|note|depositar|depositor|^adr|debenture", re.I)
_CLASS_LABEL = re.compile(r"\bclass\b|\bcommon\b|\bordinary\b", re.I)
_ENTITY_AXES = ("LegalEntityAxis", "ConsolidatedEntitiesAxis")  # another registrant's counts
_SKIP = object()  # a section whose counts are not this company's common classes


def _text(fragment: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", fragment))).strip()


def _number(fragment: str) -> Decimal | None:
    s = _text(fragment).replace(",", "").replace("$", "").strip()
    if s.startswith("(") and s.endswith(")"):
        s = "-" + s[1:-1]
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def parse(report: str) -> dict | None:
    """{title, members: {member: count}, undimensioned} from a cover report (counts as the
    report shows them, possibly scaled: used to count classes, never as a share count); None
    when the report is not the cover. A row whose definition reference names an axis member
    (us-gaap_StatementClassOfStockAxis=us-gaap_CommonClassAMember) opens that class's section;
    the share-count rows after it are that class's."""
    first = _ROW.search(report)
    title = _text(first.group(2)) if first else ""
    if not _COVER_TITLE.search(title):
        return None
    member, members, undimensioned = None, {}, None
    for _attrs, row in _ROW.findall(report):
        ref = _DEFREF.search(row)
        if not ref:
            continue
        name = ref.group(1)
        if "=" in name and "Axis=" in name:
            axis, mem = name.split("=", 1)
            member = _section(axis, mem, _label(row))
            continue
        if not name.endswith("EntityCommonStockSharesOutstanding"):
            continue
        cells = re.findall(r"<td[^>]*class=\"nump\"[^>]*>(.*?)</td>", row, re.S | re.I)
        values = [v for v in (_number(c) for c in cells) if v is not None]
        if not values:
            continue
        value = values[-1]  # the latest column: the cover date
        if member is None:
            undimensioned = value
        elif member is not _SKIP:
            members[member] = value
    return {"title": title, "members": members, "undimensioned": undimensioned}


def common_member(member: str) -> bool:
    """A class-of-stock member that is common equity, by its name (not its label: "common stock
    and associated preferred stock purchase rights" is common stock)."""
    local = member.split("_", 1)[-1]
    if "common" in local.lower() and not _NEVER_COMMON.search(local):
        return True
    return not _NOT_COMMON.search(local)


def _label(row: str) -> list[str]:
    """The row label's members: "Excelerate Energy, Inc [Member] | Common Class A [Member]"."""
    pl = re.search(r'<td class="pl[^"]*"[^>]*>(.*?)</td>', row, re.S | re.I)
    text = _text(pl.group(1)) if pl else ""
    return [p.replace("[Member]", "").strip() for p in text.split("|") if p.strip()]


def _section(axis: str, member: str, label: list[str]):
    """The class a section's counts belong to, or _SKIP. A class axis (ClassOfStock,
    ClassesOfShareCapital, CapitalUnitsByClass, LimitedPartnersCapitalAccountByClass,
    EquityComponents) names it; a second class named in the row's label ("Common Stock |
    Non-voting Common Stock") makes a class of its own, a co-registrant or a series there does
    not. On another axis (a co-registrant on LegalEntityAxis or ConsolidatedEntitiesAxis, a
    subsequent event) only a class named in the label counts (Excelerate: "Excelerate Energy,
    Inc | Common Class A" on OwnershipAxis)."""
    local = axis.split("_", 1)[-1]
    if "Class" in local or "EquityComponents" in local:
        if not common_member(member) or any(_NOT_COMMON.search(p) for p in label[1:]):
            return _SKIP
        more = [p for p in label[1:] if _CLASS_LABEL.search(p)]  # not an entity or a series
        return member + "".join("|" + p for p in more)
    if local in _ENTITY_AXES:
        return _SKIP
    named = [p for p in label if _CLASS_LABEL.search(p) and not _NOT_COMMON.search(p)]
    return member + "|" + named[-1] if named else _SKIP


_PLAIN_COMMON = re.compile(
    r"^(CommonStock|OrdinaryShares|CommonUnits|CommonStockVoting|VotingCommonStock)Member$")


def confirms_single(class_counts: dict) -> bool:
    """Whether a one-class cover shows that it is one class: it names the class and gives the
    other classes at zero, or its one count is plain common stock. A cover with one undimensioned
    total, or one count for a lettered class alone, does not: some filers tag only that while the
    printed cover lists more classes (Hartman vREIT XXI: one total, Class A, S, I and T printed;
    Longeveron: Class B only, Class A printed beside it)."""
    if len(class_counts) >= 2:
        return True
    if len(class_counts) == 1:
        local = next(iter(class_counts)).split("|")[0].split("_", 1)[-1]
        return bool(_PLAIN_COMMON.match(local))
    return False


def classes_of(parsed: dict) -> int:
    """Classes with a non-zero count; one undimensioned count alone is one class. A member whose
    label sub-members add up to its count is their total, not a class (Aligos: Common Stock
    6,248,478 = Voting 5,448,478 + Non-voting 800,000)."""
    members = parsed["members"]

    def total(key: str) -> bool:
        subs = [v for k, v in members.items() if k.startswith(key + "|")]
        return bool(subs) and sum(subs) == members[key]

    n = sum(1 for k, v in members.items() if v and v > 0 and not total(k))
    if n == 0 and parsed["undimensioned"] and parsed["undimensioned"] > 0:
        return 1
    return n


def read(sec, cik: str, accession: str) -> dict | None:
    """The filing's cover report, parsed: R1.htm, else the report FilingSummary.xml names as the
    cover. None when the filing has no readable cover report (older filings have no R files)."""
    from app.services.sec_client import SecClientError, SecNotFound

    base = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{accession.replace('-', '')}/"
    try:
        got = parse(sec.get_text(base + "R1.htm").data)
        if got is not None:
            return got
        summary = sec.get_text(base + "FilingSummary.xml").data
    except SecNotFound:
        return None
    except SecClientError as e:
        if e.status_code in (403, 429):
            raise  # fair access: stop the run
        return None
    for rep in re.findall(r"<Report\b.*?</Report>", summary, re.S):
        short = re.search(r"<ShortName>(.*?)</ShortName>", rep, re.S)
        url = re.search(r"<HtmlFileName>(.*?)</HtmlFileName>", rep)
        if short and url and _COVER_TITLE.search(html.unescape(short.group(1))):
            try:
                return parse(sec.get_text(base + url.group(1).strip()).data)
            except SecNotFound:
                return None
    return None


def latest_periodic(db: Session, today: date | None = None, ciks: list[str] | None = None):
    """(cik, accession, form, filing date) of each company's latest 10-K or 10-Q in 15 months."""
    today = today or date.today()
    q = (select(Filing.cik, Filing.accession_number, Filing.form_type, Filing.filing_date)
         .where(Filing.form_type.in_(FORMS),
                Filing.filing_date >= today - timedelta(days=RECENT_DAYS))
         .order_by(Filing.cik, Filing.filing_date.desc(),
                   Filing.accession_number.desc()))  # fmt: skip
    if ciks:
        q = q.where(Filing.cik.in_(ciks))
    seen, out = set(), []
    for cik, acc, form, filed in db.execute(q):
        if cik not in seen:
            seen.add(cik)
            out.append((cik, acc, form, filed))
    return out


def store(db: Session, cik: str, accession: str, form: str, filed: date, parsed: dict) -> None:
    db.merge(CoverShareClasses(
        cik=cik, accession_number=accession, form_type=form, filing_date=filed,
        classes=classes_of(parsed),
        class_counts=json.dumps({k: str(v) for k, v in parsed["members"].items()}),
        undimensioned=parsed["undimensioned"], read_at=datetime.now(UTC)))  # fmt: skip


def stale(db: Session, limit: int | None = None, today: date | None = None) -> list:
    """Companies whose latest 10-K or 10-Q is not the one their stored cover was read from."""
    stored = select(CoverShareClasses.cik, CoverShareClasses.accession_number)
    have = dict(db.execute(stored).all())
    todo = [r for r in latest_periodic(db, today) if have.get(r[0]) != r[1]]
    return todo[:limit] if limit else todo


def refresh(db: Session, sec, limit: int = 300, today: date | None = None) -> dict:
    """The daily job: re-read the covers of companies with a new 10-K or 10-Q (at most limit)."""
    todo = stale(db, limit, today)
    stats = {"to_read": len(todo), "stored": 0, "unreadable": 0}
    for cik, acc, form, filed in todo:
        got = read(sec, cik, acc)
        if got is None:
            stats["unreadable"] += 1
            continue
        store(db, cik, acc, form, filed, got)
        stats["stored"] += 1
    db.commit()
    stats["companies"] = db.scalar(select(func.count()).select_from(CoverShareClasses))
    return stats
