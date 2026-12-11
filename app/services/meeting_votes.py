"""G-1d (PM, 11 Dec): the 8-K item 5.07 facts the graph uses, read by rules, never by a model.

Only two things are read from a 5.07: the date of an annual meeting, and whether a person is named
in it. A special meeting's 5.07 gives no date. Absence from a 5.07 never ends anything (a staggered
board elects each class once in three years); presence among the names blocks an end for a director
who said they would not stand.

Names are compared exactly after normalising: case, punctuation, suffixes and middle names or
initials dropped, "LAST FIRST MIDDLE" (as Forms 3/4/5 file it) and "First Middle Last" (as text
writes it) brought to (first, last). No nicknames: an unmatched or ambiguous name ends nothing.
"""

from __future__ import annotations

import re
from datetime import date, datetime

_MONTH = (r"(?:January|February|March|April|May|June|July|August|September|October|November|"
          r"December)")  # fmt: skip
_DATE = rf"({_MONTH}\s+\d{{1,2}},\s+\d{{4}})"
# "annual meeting", "Annual Shareholders Meeting", "Annual General Meeting of Shareholders", "AGM"
_MEETING = r"annual\s+(?:general\s+)?(?:(?:share|stock)holders['’]?\s+)?meeting"
_ANNUAL = re.compile(rf"\b{_MEETING}\b|\bAGM\b", re.I)
# within one sentence: any character but ";", and a period only when no capitalised word follows
# it ("Caterpillar Inc. (the Company) held" stays one sentence)
_IN = r"(?:(?!\.\s+[A-Z])[^;])"
_PATTERNS = (
    # "the 2025 Annual Meeting of Shareholders ... was held on May 5, 2025"
    re.compile(rf"{_MEETING}{_IN}{{0,200}}?\b(?:was\s+)?held\b{_IN}{{0,40}}?\bon\s+{_DATE}",
               re.I | re.S),
    # "On May 5, 2025, the Company held its (a virtual) 2025 Annual Shareholders Meeting"
    re.compile(rf"\bOn\s+{_DATE},?{_IN}{{0,160}}?\bheld\b{_IN}{{0,60}}?{_MEETING}", re.I | re.S),
    # "On May 6, 2021, at the Annual General Meeting of Shareholders"
    re.compile(rf"\bOn\s+{_DATE},?\s+at\s+the\s+{_MEETING}", re.I | re.S),
    # "held its Annual Meeting of Shareholders on May 25, 2022"
    re.compile(rf"\bheld\b{_IN}{{0,40}}?{_MEETING}{_IN}{{0,80}}?\bon\s+{_DATE}", re.I | re.S),
)  # fmt: skip
_YEAR_NAMED = re.compile(rf"\b(20\d\d)\s+{_MEETING}", re.I)
_SUFFIX = {"jr", "sr", "ii", "iii", "iv", "v", "md", "phd", "esq", "cpa", "dr", "mr", "mrs", "ms"}


def _day(text: str) -> date | None:
    try:
        return datetime.strptime(re.sub(r"\s+", " ", text), "%B %d, %Y").date()
    except ValueError:
        return None


def is_annual(text: str | None) -> bool:
    """Whether a 5.07 reports an annual meeting (a special meeting's does not)."""
    return bool(text and _ANNUAL.search(text))


def annual_meeting_date(text: str | None) -> date | None:
    """The date of the annual meeting a 5.07 reports, or None (no annual meeting named, a special
    meeting, or no date stated in a form read). The form found earliest in the text wins."""
    if not text or not _ANNUAL.search(text):
        return None
    found = [(m.start(), m.group(1)) for p in _PATTERNS if (m := p.search(text))]
    return _day(min(found)[1]) if found else None


def meeting_year_named(text: str | None) -> int | None:
    """The year a 5.02 names for the meeting ("will not stand for re-election at the 2025 annual
    meeting"), when it names exactly one."""
    years = {int(y) for y in _YEAR_NAMED.findall(text or "")}
    return years.pop() if len(years) == 1 else None


def _words(name: str) -> list[str]:
    name = re.sub(r"\([^)]*\)", " ", name)  # "(Tim)"
    parts = [p for p in re.split(r"[\s,]+", re.sub(r"[.'’]", "", name.lower())) if p]
    return [p for p in parts if p not in _SUFFIX]


def key_from_filed(name: str) -> tuple[str, str] | None:
    """("first", "last") from a Form 3/4/5 name, filed "LAST FIRST MIDDLE"."""
    w = _words(name)
    return (w[1], w[0]) if len(w) >= 2 else None


def key_from_text(name: str) -> tuple[str, str] | None:
    """("first", "last") from a name as text writes it, "First Middle Last"."""
    w = _words(name)
    return (w[0], w[-1]) if len(w) >= 2 else None


def match_owner(person: str | None, owners: dict[str, str]) -> str | None:
    """The one owner CIK whose filed name has the person's exact (first, last); None when none
    or more than one does. `owners` maps owner CIK to the name as filed."""
    key = key_from_text(person or "")
    if key is None:
        return None
    found = {cik for cik, filed in owners.items() if key_from_filed(filed) == key}
    return found.pop() if len(found) == 1 else None


def names_person(text: str | None, person: str) -> bool:
    """Whether the text names the person: first and last name, in that order, close together."""
    key = key_from_text(person)
    if key is None or not text:
        return False
    first, last = (re.escape(k) for k in key)
    return re.search(rf"\b{first}\b[\w\s.'’-]{{0,40}}?\b{last}\b", text, re.I) is not None
