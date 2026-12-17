"""Exhibit 21 rows hidden at read time because they are not subsidiaries (PM, 17 Dec 2026): trade
names under a d/b/a heading, a place alone, legal-form words alone, a jurisdiction phrase, a date.
The parser stores what the exhibit's layout gives (ticket 28 fixes it after launch); this filter
only hides, by strict whole-name patterns, and never changes a stored row. Not hidden: the
registrant's own name (a real subsidiary can share it), percentages, anything else."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

from app.services.subsidiaries import _ENTITY, COUNTRIES, US_CODES, US_STATES

PROVINCES = [
    "alberta", "british columbia", "manitoba", "new brunswick", "newfoundland and labrador",
    "nova scotia", "ontario", "prince edward island", "quebec", "québec", "saskatchewan",
    "northwest territories", "nunavut", "yukon",
]  # fmt: skip
_BASE = sorted(set(US_STATES + COUNTRIES + PROVINCES), key=len, reverse=True)
_SUFFIX = r"(?:,\s*(?:canada|usa|u\.s\.a\.?|u\.s\.?|united states))?"
_P = r"(?:" + "|".join(re.escape(p) for p in _BASE) + r")" + _SUFFIX
_FORMS = (
    r"(?:corporation|company|limited liability company|limited partnership|general partnership|"
    r"partnership|trust|statutory trust|business trust|bank|business corporation|nonprofit "
    r"corporation|private limited company|public limited company|unlimited liability company|"
    r"professional corporation)"
)  # fmt: skip
_MONTH = (r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|"
          r"sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?")  # fmt: skip

DBA_HEADING = re.compile(
    r"^(?:doing business as|d/?b/?a|trade names?|assumed (?:business )?names?)\s*:?$", re.I
)
PLACE_ONLY = re.compile(rf"^{_P}$", re.I)
LEGAL_FORM_ONLY = re.compile(
    r"^(?:[\s,.&()]*(?:inc|incorporated|llc|l\.l\.c|ltd|limited|corp|corporation|co|company|plc|"
    r"gmbh|s\.a|b\.v|n\.v|l\.p|lp|llp|ag|sa|s\.a\.s|sas|pte|pty)\b\.?)+[\s,.()]*$",
    re.I,
)  # fmt: skip
JURISDICTION_PHRASE = re.compile(
    rf"^\(?(?:an?\s+{_P}(?:\s+state)?\s+{_FORMS}"
    rf"|(?:incorporated|organized|organised|formed)\s+(?:in|under the laws of)\s+(?:the\s+)?"
    rf"(?:(?:state|province|commonwealth|republic|kingdom)\s+of\s+)?{_P})\)?$",
    re.I,
)  # fmt: skip
DATE = re.compile(
    rf"^(?:as of\s+)?(?:{_MONTH}\s+\d{{1,2}},?\s+\d{{4}}|\d{{1,2}}\s+{_MONTH},?\s+\d{{4}}"
    rf"|{_MONTH}\s+\d{{4}}|\d{{1,2}}/\d{{1,2}}/\d{{4}})$",
    re.I,
)  # fmt: skip


def _whole(name: str) -> str:
    n = (name or "").strip()
    return n[:-1].strip() if n[-1:] in ".," else n


def _names_entity(place: str | None) -> bool:
    """The jurisdiction field may hold an entity's name: it is not empty and not a whole place (a
    legal-form test misses forms such as ApS; a place inside a name is not a place)."""
    p = (place or "").strip()
    whole_place = bool(PLACE_ONLY.match(_whole(p))) or p.strip("()") in US_CODES
    return bool(p) and not whole_place


def hidden(rows: list[tuple[str, str | None]]) -> dict[int, str]:
    """{index: class} of the rows to hide, for one list's (name, jurisdiction) rows in stored
    position order."""
    out: dict[int, str] = {}
    in_dba = False
    for i, (name, place) in enumerate(rows):
        n = (name or "").strip()
        if DBA_HEADING.match(n):
            out[i], in_dba = "dba", True
            continue
        if in_dba and not place and not _ENTITY.search(n):
            out[i] = "dba"
            continue
        in_dba = False
        if _names_entity(place):  # a column swap: the subsidiary is in the jurisdiction field
            continue
        w = _whole(n)
        for cls, pat in (("place_only", PLACE_ONLY), ("legal_form_only", LEGAL_FORM_ONLY),
                         ("jurisdiction_phrase", JURISDICTION_PHRASE), ("date", DATE)):  # fmt: skip
            if pat.match(n) or pat.match(w):
                out[i] = cls
                break
    return out


# Step B' (PM, 17 Dec): a column-order swap read back the right way round at read time. The row's
# name is a place from the fixed list and its jurisdiction field names an entity with a legal form;
# the entity is shown as the name and the place as its jurisdiction, and the API marks the row
# read_corrected: "column_order". A date beside an entity is left as stored: the documents give the
# place in another column (step B failed on it; ticket 28).
_EXTRA_FORMS = re.compile(
    r"\b(?:aps|a/s|s\.r\.o|d\.o\.o|limitada|s\.l\.u|s\.à\.r\.l|s\.a\.r\.l|sarl|kk|k\.k|y\.k|"
    r"sdn\.? bhd|oyj|ltda|sa de cv|s\. de r\.l)\b",
    re.I,
)  # fmt: skip


def unswapped(rows: list[tuple[str, str | None]]) -> dict[int, tuple[str, str | None]]:
    """{index: (name, jurisdiction) as shown} for the rows read back from a column swap."""
    out: dict[int, tuple[str, str | None]] = {}
    for i, (name, place) in enumerate(rows):
        n, p = _whole(name or ""), (place or "").strip()
        # a whole place can read as a form (", U.S.A." holds "s.a"): it is never an entity
        if not p or not (_ENTITY.search(p) or _EXTRA_FORMS.search(p)) or not _names_entity(p):
            continue
        if PLACE_ONLY.match(n):
            out[i] = (p, (name or "").strip())
    return out


@dataclass(frozen=True)
class SubsidiaryView:
    """A stored Exhibit 21 row as served: never the ORM object itself, so nothing read-time ever
    writes back. read_corrected is "column_order" when the row was read back from a swap."""

    id: int
    cik: str
    accession_number: str
    form_type: str
    filing_date: date | None
    exhibit: str
    position: int
    name: str
    jurisdiction: str | None
    source_url: str
    read_corrected: str | None = None


def view(rows: list) -> list[SubsidiaryView]:
    """One list's stored rows (in position order) as served: the hidden rows left out, the column
    swaps read back the right way round. Positions are kept, not renumbered."""
    pairs = [(r.name, r.jurisdiction) for r in rows]
    gone, fixed = hidden(pairs), unswapped(pairs)
    out = []
    for i, r in enumerate(rows):
        if i in gone:
            continue
        name, jur = fixed.get(i, (r.name, r.jurisdiction))
        out.append(SubsidiaryView(r.id, r.cik, r.accession_number, r.form_type, r.filing_date,
                                  r.exhibit, r.position, name, jur, r.source_url,
                                  "column_order" if i in fixed else None))  # fmt: skip
    return out
