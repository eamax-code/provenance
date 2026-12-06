"""S-05: each company's fiscal-year naming convention, as its own 10-K words it.

Most companies name a fiscal year by the calendar year it ends in (the end-year rule, which
`periods` applies by default). Some name it by the year it starts in: Gap's year ended
2026-01-31 is "fiscal 2025" (offset -1). The DEI fiscal year a filing tags (`fy` on each fact)
only proposes a candidate: it is wrong often enough (Mentor Graphics tags 2016 for the year its
10-K calls "fiscal year 2017") that it never sets a label alone. The company's latest annual
report decides, where it states the mapping for the year it reports in words ("fiscal 2025 ...
ended February 1, 2026", "the year ended January 27, 2017 ("fiscal 2016")"). The offset applies
to every year, as that report names its prior years too. No readable wording: no offset (null,
the end-year rule).
"""

from __future__ import annotations

import html
import re
from collections import Counter
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import Company, FinancialFact
from app.services import periods

ANNUAL_FORMS = ("10-K", "10-K/A", "20-F", "20-F/A", "40-F", "40-F/A", "10-KT")
MIN_SHARE = 2 / 3  # of the wording's stated mappings that must agree
OFFSETS = (-1, 0, 1)

_MONTHS = ("january|february|march|april|may|june|july|august|september|october|november|"
           "december")  # fmt: skip
_MONTH_NO = {m: i + 1 for i, m in enumerate(_MONTHS.split("|"))}


def _date(name: str) -> str:
    """A date, the day optional ("March 28, 2026", "March 2026"): groups <name>m, d, y."""
    return rf"(?P<{name}m>{_MONTHS})\.?(?: (?P<{name}d>\d{{1,2}}),?)? (?P<{name}y>(?:19|20)\d\d)"


_FY = r"\bfiscal(?: year)? (?P<fy>(?:19|20)\d\d)\b"
_END = r"\b(?:ended|ending|ends|end)(?: on)?"
# a date followed by another is a list ("fiscal 2025 and fiscal 2024, which ended January 31,
# 2026 and February 1, 2025"): which name goes with which date is not said
_NOT_A_LIST = rf"(?!,? (?:and )?(?:{_MONTHS}|(?:19|20)\d\d\b))"  # or "..., 2025 and 2024" (DIH)


def _overlapping(pattern: str) -> re.Pattern:
    """Matches that may overlap: a rejected one ('"fiscal year 2026" or "fiscal 2026" refer to
    the period from ...') must not swallow the valid one inside it."""
    return re.compile(rf"(?=(?:{pattern}))", re.I)


_PATTERNS = (
    # "fiscal 2025 ... ended February 1, 2026"; "fiscal 2018 refers to our fiscal year ended
    # March 31, 2018"; "fiscal 2020 relate to the 52 weeks ended January 30, 2021"
    _overlapping(rf"{_FY}(?P<mid>[^.;]{{0,60}}?){_END} {_date('e')}{_NOT_A_LIST}"),
    # "fiscal 2017 began on January 30, 2016 and ended January 27, 2017"; "Fiscal 2026 ... ran
    # from March 30, 2025 through March 28, 2026"; ""fiscal year 2025" means the period February
    # 1, 2025 to January 31, 2026" (REX)
    _overlapping(rf"{_FY}(?P<mid>[^.;]{{0,80}}?)\b(?:from|began|beginning|commenced|the period)"
               rf"(?: on)? "
               rf"{_date('s')},? (?:through|to|and end(?:ed|ing|s)?(?: on)?) {_date('e')}"),
    # "the fiscal years ended January 28, 2017 ("Fiscal 2016")"; "the years ended March 2026
    # ("Fiscal 2026")"; "..., 2017, or fiscal 2016"
    _overlapping(rf"\b(?:years?|periods?) end(?:ed|ing)(?: on)? {_date('e')}"
               rf"(?P<back>[^.;\d]{{0,40}}?){_FY}"),
    # a list continuing the one above: "... and January 30, 2016 ("Fiscal 2015")"
    _overlapping(rf"{_date('e')}\s*\(\s*\"?\s*{_FY}"),
    # a table: "Fiscal 2025 January 31, 2026 52" (weeks)
    _overlapping(rf"{_FY}\s*:?\s*{_date('e')}\s+\(?(?:52|53)\b"),
    # S-05b: a list of names each followed by its date: "Fiscal year 2012 February 2, 2013 Fiscal
    # year 2013 February 1, 2014 Fiscal year 2014 January 31, 2015" (Jos. A. Bank); the next
    # name must follow, so a header row's date is never paired with the name before it
    _overlapping(rf"{_FY} {_date('e')}(?= fiscal(?: year)? (?:19|20)\d\d (?:{_MONTHS}))"),
    # S-05b: "Our 2025 year commenced on February 3, 2025 and ended on February 1, 2026" (PVH)
    _overlapping(rf"\bour (?P<fy>(?:19|20)\d\d) (?:fiscal )?year(?P<mid>[^.;]{{0,40}}?)\b"
               rf"(?:from|began|beginning|commenced)(?: on)? {_date('s')},? (?:through|to|and "
               rf"end(?:ed|ing|s)?(?: on)?) {_date('e')}"),
    # S-05b: "We refer to the fiscal year ended February 1, 2026 as "2025"" (lululemon)
    _overlapping(rf"\brefer to (?:the|our) fiscal year end(?:ed|ing)(?: on)? {_date('e')} as "
               rf"\"?(?P<fy>(?:19|20)\d\d)\b"),
    # S-05b: "Our 2025 fiscal year ended February 1, 2026 and included 52 weeks" (Chewy), "The
    # 2013 fiscal year ended on February 2, 2014" (PetSmart)
    _overlapping(rf"\b(?:our|the) (?P<fy>(?:19|20)\d\d) fiscal year(?P<mid>[^.;]{{0,20}}?){_END} "
               rf"{_date('e')}{_NOT_A_LIST}"),
    # S-05b: a table's first row under its header, the year bare: "Fiscal Year Ended Number of
    # Weeks 2025 January 31, 2026 52" (Kohl's), "Fiscal Year Ended Weeks 2025 ..." (Academy)
    _overlapping(rf"\bfiscal years? ended(?: number of)?(?: weeks)? (?P<fy>(?:19|20)\d\d) "
               rf"{_date('e')}\s+\(?(?:52|53)\b"),
)  # fmt: skip
# S-05b: the rule itself: "Fiscal years are identified according to the calendar year in which
# they begin" (Torrid), "(e.g., "2025") refer to the calendar year in which the fiscal year
# begins" (Designer Brands), "by the calendar year in which the fiscal year commences" (Victoria's
# Secret); "... in which it ends" names the year by its end
_CALENDAR_RULE = re.compile(
    r"(?i)\bcalendar year in which (?:the fiscal year|our fiscal year|the year|it|they) "
    r"(?P<which>begins?|began|commences?|starts?|ends?|ended)\b"
)
# S-05b: a list paired by "respectively" in one sentence: "references to years 2026, 2025, 2024
# and 2023, which represent fiscal years ending or ended January 29, 2027, January 30, 2026,
# January 31, 2025 and February 2, 2024, respectively" (Dollar General, Lowe's); "references to
# 2025, 2024 and 2023 are to the fiscal years ended ..." (Kroger); quoted: "references to "fiscal
# 2026," "fiscal 2025," ... and "fiscal 2023," relate to ... the years ended ..." (Dollar Tree),
# "References to "2022" "2023," "2024," and "2025" relate to our fiscal years ended" (Academy)
_Y = r"(?:19|20)\d\d"
_ITEM = rf"\"?(?:fiscal )?{_Y}\"?"
_YEAR_LIST = re.compile(rf"(?i)\b(?:(?:fiscal )?years?|references to) ({_ITEM}"
                        rf"(?:,?\"? ?(?:and )?{_ITEM})+)\b(?![.,]?\d)")  # fmt: skip
# quoted names need no lead-in: "As used herein, "2025" and "2024" refer to the fifty-two-week
# periods ended January 31, 2026 and February 1, 2025, respectively" (Victoria's Secret)
_QITEM = rf"\"(?:fiscal )?{_Y},?\""
_QUOTED_LIST = re.compile(rf"(?i)({_QITEM}(?:,? ?(?:and )?{_QITEM})+)")
# each name with "fiscal" needs no lead-in either: "Fiscal 2014 and Fiscal 2013, which ended January
# 31, 2015 and February 2, 2014, respectively" (Pep Boys)
_FITEM = rf"\"?fiscal (?:year )?{_Y},?\"?"
_FISCAL_LIST = re.compile(rf"(?i)({_FITEM}(?:,? ?(?:and )?{_FITEM})+)")
# dates first, names after: "Our fiscal years ended January 31, 2026, February 1, 2025, and
# February 3, 2024 are referred to as fiscal 2025, fiscal 2024, and fiscal 2023" (Ross), "We refer
# to our fiscal years ended ... as "fiscal 2025," "fiscal 2024" and "fiscal 2023,"" (DXL)
_AS_LIST = re.compile(rf"(?i)\bas ({_ITEM}(?:,?\"? ?(?:and )?{_ITEM})+)\b(?![.,]?\d)")
# a date, then bare years sharing its month and day: "January 31, 2012 and 2011" (Comverse)
_LIST_DATE = re.compile(
    rf"\b({_MONTHS})\.? (\d{{1,2}}),? ({_Y})\b((?:,? (?:and )?{_Y}\b(?![,.]?\d))*)", re.I
)


def _list_dates(s: str) -> list[tuple[str, int, int]]:
    out = []
    for month, day, year, more in _LIST_DATE.findall(s):
        out += [(month, int(day), int(y)) for y in (year, *re.findall(_Y, more))]
    return out


# words between that make it a part of a year (a quarter's end would give a wrong mapping)
_PART_OF_YEAR = re.compile(
    r"(?i)quarter|month|half|interim|transition|thirteen|fourteen|sixteen|twelve|twenty|thirty|"
    r"three|six|nine|\b(?:1[2-7]|2[4-8]|3[6-9]|40)[- ]weeks?\b"
)
# words between that put a second period between the two ("fiscal 2025 compared to the year
# ended ...")
_SECOND_PERIOD = re.compile(
    r"(?i)\b(?:and|or|to|from|than|versus|vs|compared|prior|previous|preceding|last|through|"
    r"until|since|over|against|relative|next|while|whereas|both|each|all|respectively|"
    r"consist\w*|includ\w*|years|periods)\b"
)
_REFERS = re.compile(r"(?i)\b(?:refers?|relates?|corresponds?|references?|applies) to\b")
_BACK_WORDS = {"or", "the", "referred", "to", "as", "hereinafter", "herein", "which", "we",
               "refer", "our", "also", "is", "called", "and", "a", "being"}  # fmt: skip


def _text(doc: str) -> str:
    t = re.sub(r"(?is)<(script|style|ix:header)\b.*?</\1>", " ", doc)
    t = re.sub(r"<[^>]+>", " ", t)
    t = re.sub(r"[\xa0 -  ]", " ", html.unescape(t))
    return re.sub(r"\s+", " ", t.replace("“", '"').replace("”", '"'))


def _near_year_end(month: str, fiscal_year_end: str | None) -> bool:
    """The stated date is the company's fiscal year end (give or take a month for 52/53-week
    years), not a quarter's end."""
    if not (fiscal_year_end and len(fiscal_year_end) == 4 and fiscal_year_end.isdigit()):
        return True
    fye = int(fiscal_year_end[:2])
    return (_MONTH_NO[month.lower()] - fye) % 12 in (0, 1, 11)


def _plain(m: re.Match) -> bool:
    """Nothing between the name and the date that names another period."""
    d = m.groupdict()
    if d.get("back") is not None:  # the name given to that date: in parentheses, or ", or"
        back = d["back"].lower()
        named = "(" in back or re.fullmatch(r"\W*or\W*", back) or re.search(r"\bas\b", back)
        return bool(named) and set(re.findall(r"[a-z]+", back)) <= _BACK_WORDS
    mid = (d.get("mid") or "").replace(d["fy"], " ")
    # '"fiscal year 2025" or similar references refer to the fiscal year ended' (Torrid)
    mid = re.sub(r"(?i)\bor similar references?\b", " ", mid)
    mid = _REFERS.sub(" ", mid)
    mid = re.sub(r"(?i)\b5[23][- ]weeks?\b", " ", mid)  # "the 52 weeks ended", "52-week year"
    # "Fiscal year 2016 ("2016") consisted of the 52 weeks ended January 28, 2017" (Staples),
    # "Fiscal year 2012 contained 53 weeks and ended on February 2, 2013" (Saks)
    mid = re.sub(r"(?i)\b(?:consist(?:s|ed)? of(?: the)?|contain(?:s|ed)?\s+and)\s*$", " ", mid)
    # no figure, table header or sentence between: "fiscal 2024: Fiscal Year Ended January 31,
    # 2026 January 25, 2025 ..." or "Fiscal 2025 We had net income of $1,305,722 for the year"
    return not (re.search(r"[\d:$]", mid) or len(re.findall(r"[a-z']+", mid, re.I)) > 8
                or _PART_OF_YEAR.search(mid) or _SECOND_PERIOD.search(mid))  # fmt: skip


def _respectively(t: str):
    """(named year, month, day, year) pairs from "years A, B and C ... fiscal years ended D1, D2
    and D3, respectively" (the listed years before the "ended", the dates after it) or "fiscal
    years ended D1, D2 and D3 are referred to as A, B and C, respectively" (the dates between
    the "ended" and the "as" list); the same count."""
    for m in re.finditer(r"(?i)\brespectively\b", t):
        start = max(t.rfind(". ", 0, m.start()), t.rfind("; ", 0, m.start())) + 1
        sentence = t[start : m.start()]
        cut = re.search(r"(?i)\b(?:ended|ending)\b", sentence)
        if not cut or _PART_OF_YEAR.search(sentence[: cut.start()]):
            continue
        before, after = sentence[: cut.start()], sentence[cut.start() :]
        # the names: a list right after "years" ("years 2026, 2025, 2024, and 2023") or quoted,
        # not years inside dates or a table; and close to the "respectively"
        found = (_YEAR_LIST, _QUOTED_LIST, _FISCAL_LIST)
        lists = sorted([x for rx in found for x in rx.finditer(before)],
                       key=lambda x: x.start())  # fmt: skip
        names_after = _AS_LIST.search(after)
        if lists and len(sentence) - lists[-1].start() <= 300:
            names, dates = lists[-1].group(1), _list_dates(after)
        elif names_after:
            names, dates = names_after.group(1), _list_dates(after[: names_after.start()])
        else:
            continue
        # a fiscal year, by the word or by quoted names
        if not (re.search(r"(?i)\bfiscal\b", sentence) or names.count('"') >= 4):
            continue
        years = re.findall(_Y, names)
        if len(years) >= 2 and len(years) == len(dates):
            for y, (mo, d, ey) in zip(years, dates, strict=True):
                yield int(y), mo, int(d), int(ey)


def wording(doc: str, fiscal_year_end: str | None, own_end: date | None = None) -> Counter:
    """Counter(offset -> times the document states it): each explicit "fiscal YYYY" tied to
    the date its year ended, as the named year minus that date's end-year fiscal year. With
    `own_end` (the year end the filing reports), only statements naming that year count: a
    10-K may name a future year after a change of year end (Xura's December 2015 10-K: "year
    ending January 31, 2017 (or fiscal 2016)"), which says nothing about the years it reports."""
    t = _text(doc)
    out: Counter = Counter()
    for pattern in _PATTERNS:
        for m in pattern.finditer(t):
            if not _plain(m):
                continue
            ended = date(int(m.group("ey")), _MONTH_NO[m.group("em").lower()],
                         min(int(m.group("ed") or 15), 28))  # fmt: skip
            if own_end:  # naming the reported year end is the year-end check itself (a stored
                # fiscal year end can be stale after a change: 99 Cents Only's March)
                if abs((ended - own_end).days) > (10 if m.group("ed") else 31):
                    continue
            elif not _near_year_end(m.group("em"), fiscal_year_end):
                continue
            # against the end-year rule, which already puts the first days of January in the
            # year before (Soho House's year ended January 1, 2023 is fiscal 2022)
            out[int(m.group("fy")) - periods.fiscal_year(ended, fiscal_year_end)] += 1
    for fy, month, day, year in _respectively(t):
        ended = date(year, _MONTH_NO[month.lower()], min(day, 28))
        if own_end and abs((ended - own_end).days) > 10:
            continue
        if not own_end and not _near_year_end(month, fiscal_year_end):
            continue
        out[fy - periods.fiscal_year(ended, fiscal_year_end)] += 1
    if own_end:  # the rule, applied to the year the filing reports (it began about a year
        # before its end: a year ended January 31, 2026 began in 2025)
        for m in _CALENDAR_RULE.finditer(t):
            named = own_end.year if m.group("which").lower().startswith("end") else (
                own_end - timedelta(days=364)).year  # fmt: skip
            out[named - periods.fiscal_year(own_end, fiscal_year_end)] += 1
    return out


def wording_offset(counts: Counter) -> int | None:
    """The offset the wording states, when its statements agree (two thirds or more of all of
    them, any that make no sense included) and it is a convention (-1, 0 or +1)."""
    if not counts:
        return None
    value, n = counts.most_common(1)[0]
    return value if value in OFFSETS and n / sum(counts.values()) >= MIN_SHARE else None


def filings(db: Session, ciks: list[str] | None = None) -> dict[str, list[tuple[date, int, str]]]:
    """{cik: [(year end, DEI fiscal year minus the end-year fiscal year, accession)]}, one per
    annual filing, oldest first: the income statement year it covers (net income or revenue)."""
    f = FinancialFact
    q = (select(f.cik, f.accession_number, func.max(f.period_end), func.max(f.fiscal_year))
         .where(f.form_type.in_(ANNUAL_FORMS), f.period_class == "annual",
                f.fiscal_year.is_not(None), f.metric.in_(("net_income", "revenue")))
         .group_by(f.cik, f.accession_number))  # fmt: skip
    if ciks is not None:
        q = q.where(f.cik.in_(ciks))
    rows = db.execute(q).all()
    fye = dict(db.execute(select(Company.cik, Company.fiscal_year_end)
                          .where(Company.cik.in_({r[0] for r in rows}))).all())  # fmt: skip
    out: dict[str, list] = {}
    for cik, acc, end, fy in rows:
        out.setdefault(cik, []).append((end, fy - periods.fiscal_year(end, fye.get(cik)), acc))
    for v in out.values():
        v.sort()
    return out


def candidates(by_cik: dict[str, list]) -> list[str]:
    """Companies whose DEI most often names the year otherwise than the end-year rule."""
    return sorted(c for c, rows in by_cik.items()
                  if Counter(d for _, d, _ in rows).most_common(1)[0][0] != 0)  # fmt: skip


def dei_disagrees(rows: list[tuple[date, int, str]], offset: int,
                  fiscal_year_end: str | None) -> list[int]:  # fmt: skip
    """End-year fiscal years whose filings' DEI names them otherwise than the offset: listed
    for review only. The offset applies to every year, as the latest 10-K names its prior
    years: splitting a company's history at a stray DEI tag would give two years one name."""
    by_year: dict[int, Counter] = {}
    for end, d, _ in rows:
        by_year.setdefault(periods.fiscal_year(end, fiscal_year_end), Counter())[d] += 1
    return sorted((y for y, c in by_year.items() if c.most_common(1)[0][0] != offset),
                  reverse=True)  # fmt: skip


def document_url(cik: str, accession: str, primary_document: str) -> str:
    acc = accession.replace("-", "")
    return f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc}/{primary_document.split('/')[-1]}"
