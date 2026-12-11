"""G-1d part 2 (PM, 11 Dec): insider roles ended by what an 8-K states, beyond a departure.

- R1, a successor named to a title: ends the predecessor's officer role when the item 5.02 text
  names the predecessor (first and last name), the predecessor's latest Form 3/4/5 by then holds the
  same title (chief executive, chief financial, chair, or the same words), and the text gives the
  predecessor no continuing role. The end is the predecessor's own stated date if the text gives
  one, else the successor's effective date.
- R2, a role change to a role that is not an officer's (non-executive chair, director, advisor,
  senior advisor, consultant; never executive chair or vice chair): ends the officer role on the
  change's effective date. Anything else, or anything unclear, ends nothing.
- R3, not standing for re-election: ends the director role on the date of the annual meeting the
  issuer's next item 5.07 reports (filed within 15 months after the 5.02; a special meeting's 5.07
  does not count). When the 5.02 names the meeting's year, the meeting must be in it. When that
  5.07 names the person (they stood after all), nothing ends.

Every person is matched to the issuer's Form 3/4/5 owners by exact first and last name
(meeting_votes); unmatched or ambiguous, nothing ends. An end's `to` is the later of the stated
date and the citing filing's date (history replays what as_of showed), `ended_on` the stated date
when earlier. Nothing here reads a model's opinion of a fact: the 5.02 rows are the extraction
(verified against the text), and the 5.07 is read by rules.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Filing, FilingSection, InsiderFiling, OfficerChange
from app.services import leadership
from app.services import meeting_votes as mv

R3_WINDOW = timedelta(days=456)  # 15 months
# The departure path's ends (departures and retirements with a stated day, C1-C4 of census 1) are
# off in the graph: the final census failed, 6 wrong of 91 (PM, 11 Dec; ticket G-1d-dep). The graph
# ends those roles by the two-year rule; the company page keeps its own reading. Departures at an
# annual meeting are R3's path and stay on.
DEPARTURE_ENDS = False
_SUCCEEDS = re.compile(r"\b(?:succeed(?:s|ing|ed)?|replac(?:e|es|ing|ed))\s+(?:Mr\.|Ms\.|Mrs\.|"
                       r"Dr\.)?\s*([A-Z][\w.'’-]+(?:\s+[A-Z][\w.'’-]+){0,3})")  # fmt: skip
# a continuing role for the predecessor ("will remain as Executive Chair", "will become a Vice
# Chairman": attempt 2 of the gate, PM 11 Dec)
_CONTINUING = re.compile(
    r"\b(?:remain|continue|serve|stay)s?\b[^.]{0,80}?\bas\b"
    r"|\bwill\s+become\b|\bbecomes\b|\bwill\s+be\s+named\b",
    re.I,
)
_LEAVING = re.compile(r"\b(?:retire|retiring|retirement|step(?:s|ping)?\s+down|depart|leave|"
                      r"leaving|resign|resigning|resignation)\b", re.I)  # fmt: skip
_NON_OFFICER = re.compile(r"\bnon[- ]executive\s+chair|\b(?:senior\s+)?advis[eo]r\b|\bconsultant\b"
                          r"|^\s*(?:an?\s+|the\s+)?(?:independent\s+)?(?:director|member of the "
                          r"board(?: of directors)?|board member)\s*$", re.I)  # fmt: skip
_OFFICER_WORDS = re.compile(r"(?<!non-)(?<!non )\bexecutive\s+chair|\bvice[- ]chair|\bchief\b"
                            r"|\bpresident\b|\bofficer\b|\btreasurer\b|\bsecretary\b|\bcounsel\b"
                            r"|\bcontroller\b|\bhead of\b", re.I)  # fmt: skip
_DATE_IN = re.compile(r"([A-Z][a-z]+ \d{1,2}, \d{4})")


@dataclass(frozen=True)
class End:
    owner: str  # the owner CIK at the issuer
    flags: tuple[str, ...]  # the role columns it ends: is_officer, is_director
    rule: str  # departure_successor (R1), role_change (R2), not_standing (R3)
    stated: date  # the effective or meeting date
    filed: date  # the citing filing's date
    accession: str
    form: str = "8-K"

    @property
    def to(self) -> date:
        return max(self.stated, self.filed)

    @property
    def ended_on(self) -> date | None:
        return self.stated if self.stated < self.filed else None


def _sentences(text: str) -> list[str]:
    flat = re.sub(r"\s+", " ", text or "")
    return [s for s in re.split(r"(?<=[.;])\s+(?=[A-Z(“\"])", flat) if s]


def _same_title(a: str | None, b: str | None) -> bool:
    if not a or not b:
        return False
    for pattern in leadership.ROLES.values():
        if pattern.search(a) and pattern.search(b):
            return True
    norm = lambda s: re.sub(r"[^a-z ]", "", s.lower()).split()  # noqa: E731
    return norm(a) == norm(b)


def _title_on(rows: list, owner: str, day: date) -> str | None:
    """The owner's officer title on their latest Form 3/4/5 at the issuer filed by the day."""
    mine = [r for r in rows if r.owner_cik == owner and r.filing_date <= day and r.is_officer]
    return mine[-1].officer_title if mine else None


def ends(db: Session, issuer: str) -> dict[str, list[End]]:
    """{owner CIK: [End]} for one issuer, from every 8-K item 5.02 change stored for it."""
    changes = list(db.scalars(select(OfficerChange).where(
        OfficerChange.cik == issuer, OfficerChange.person.is_not(None),
        OfficerChange.change_type.in_(("appointment", "election", "role_change",
                                       "not_standing_for_reelection", "departure",
                                       "retirement", "other")))
        .order_by(OfficerChange.filing_date, OfficerChange.seq)))  # fmt: skip
    if not changes:
        return {}
    rows = db.execute(select(InsiderFiling.owner_cik, InsiderFiling.owner_name,
                             InsiderFiling.is_officer, InsiderFiling.officer_title,
                             InsiderFiling.filing_date)
                      .where(InsiderFiling.issuer_cik == issuer)
                      .order_by(InsiderFiling.filing_date)).all()  # fmt: skip
    owners = {r.owner_cik: r.owner_name for r in rows}
    texts = dict(db.execute(select(FilingSection.accession_number, FilingSection.text).where(
        FilingSection.cik == issuer, FilingSection.item == "5.02",
        FilingSection.status == "ok")).all())  # fmt: skip
    votes = db.execute(select(FilingSection.accession_number, FilingSection.text)
                       .where(FilingSection.cik == issuer, FilingSection.item == "5.07",
                              FilingSection.status == "ok")).all()  # fmt: skip
    vote_dates = dict(db.execute(select(Filing.accession_number, Filing.filing_date).where(
        Filing.accession_number.in_([v[0] for v in votes]))).all()) if votes else {}  # fmt: skip
    meetings = sorted((vote_dates[a], a, t) for a, t in votes if a in vote_dates)
    # each 8-K's period of report, for "effective immediately" (leadership.stated_date)
    reports = dict(db.execute(select(Filing.accession_number, Filing.report_date).where(
        Filing.accession_number.in_({c.accession_number for c in changes})))
        .all())  # fmt: skip
    refs = leadership.undated_references(changes)  # a dated announcement decides, not a reference
    out: dict[str, list[End]] = {}
    for c in changes:
        text = texts.get(c.accession_number)
        if not text or c.filing_date is None:
            continue
        found: list[End] = []
        report = reports.get(c.accession_number)
        if c.change_type in ("appointment", "election"):
            found = [e for e in [_r1(c, text, owners, rows, report)] if e]
        elif c.change_type == "role_change":
            found = [e for e in [_r2(c, owners, report)] if e]
        elif c.change_type == "not_standing_for_reelection":
            found = _r3(c, owners, meetings, ("is_director",), "not_standing")
        elif c.id not in refs and leadership.at_annual_meeting(c):
            # a departure or retirement at an annual meeting with no day: the roles a departure
            # covers end at the meeting (attempt 1 of the gate, PM 11 Dec)
            found = _r3(c, owners, meetings, ("is_officer", "is_director"), "departure_at_meeting")
        for end in found:
            out.setdefault(end.owner, []).append(end)
    # departures and retirements: off until ticket G-1d-dep (DEPARTURE_ENDS)
    if DEPARTURE_ENDS:
        for end in _departures(changes, refs, owners, rows, texts, reports):
            out.setdefault(end.owner, []).append(end)
    return out


def _r1(c: OfficerChange, text: str, owners: dict, rows: list, report=None) -> End | None:
    """The predecessor a successor's appointment names, when every condition holds."""
    named = [c.successor or ""] + _SUCCEEDS.findall(" ".join(filter(None, [c.what, c.evidence])))
    surnames = {n.split()[-1].lower().strip(".,") for n in named if n.strip()}
    if not surnames:
        return None
    found = {cik for cik, filed in owners.items()
             if (k := mv.key_from_filed(filed)) and k[1] in surnames
             and mv.names_person(text, f"{k[0]} {k[1]}")}  # fmt: skip
    if len(found) != 1:
        return None
    pred = found.pop()
    first, last = mv.key_from_filed(owners[pred])
    if mv.key_from_text(c.person or "") == (first, last):
        return None  # the appointee is the named person
    about = [s for s in _sentences(text) if re.search(rf"\b{re.escape(last)}\b", s, re.I)]
    if any(_CONTINUING.search(s) for s in about):
        return None  # a continuing role: R2 decides, not R1
    effective = leadership.stated_date(c, report)
    title = _title_on(rows, pred, effective)
    if not _same_title(title, c.role):
        return None
    own = [leadership.effective_date(s) for s in about if _LEAVING.search(s) and _DATE_IN.search(s)]
    own = [d for d in own if d]
    stated = own[0] if len(set(own)) == 1 else effective
    return End(pred, ("is_officer",), "departure_successor", stated, c.filing_date,
               c.accession_number)  # fmt: skip


def _r2(c: OfficerChange, owners: dict, report=None) -> End | None:
    owner = mv.match_owner(c.person, owners)
    new = leadership.new_role(c)
    if owner is None or not new or _OFFICER_WORDS.search(new) or not _NON_OFFICER.search(new):
        return None
    stated = leadership.stated_date(c, report)
    return End(owner, ("is_officer",), "role_change", stated, c.filing_date, c.accession_number)


def _r3(c: OfficerChange, owners: dict, meetings: list, flags: tuple[str, ...],
        rule: str) -> list[End]:  # fmt: skip
    """Ends at the meeting the issuer's next annual 5.07 reports. The director role does not end
    when that 5.07 names the person (they stood after all)."""
    owner = mv.match_owner(c.person, owners)
    if owner is None:
        return []
    for filed, acc, vote_text in meetings:
        if not (c.filing_date < filed <= c.filing_date + R3_WINDOW):
            continue
        if not mv.is_annual(vote_text):
            continue  # a special meeting's 5.07 does not count
        held = mv.annual_meeting_date(vote_text)
        if held is None:
            return []  # the next annual meeting's date is not stated: no end
        year = mv.meeting_year_named(" ".join(filter(None, [c.effective, c.what, c.evidence])))
        if year is not None and held.year != year:
            return []
        named = mv.names_person(vote_text, c.person or "")
        keep = tuple(f for f in flags if not (f == "is_director" and named))
        return [End(owner, keep, rule, held, filed, acc)] if keep else []
    return []


# -- departures (census 1, PM 11 Dec) -------------------------------------------------------------
# C3: the roles an event names, from its role and summary as extracted
_BOARD = re.compile(r"\bdirector\b|\bboard\b|\btrustee\b", re.I)
_OFFICE = re.compile(r"\bchief\b|\bofficer\b|\bpresident\b|\bcounsel\b|\bcontroller\b"
                     r"|\bsecretary\b|\btreasurer\b|\bhead\b|\bgeneral\s+manager\b"
                     r"|\bexecutive\s+chair|\bemploy|\bcompany\b", re.I)  # fmt: skip
# C2: a continuing officer title ("will continue to serve as a Senior Vice President", "will assume
# the role of Executive Vice President, Senior Advisor"); the title decides, not "advisor"
_GOES_ON = re.compile(r"\b(?:remain|continue|serve|stay)s?\b[^.;]{0,60}?\bas\b"
                      r"|\bwill\s+become\b|\bbecomes\b|\bwill\s+be\s+named\b"
                      r"|\bassumes?\s+the\s+(?:role|position)\s+of\b", re.I)  # fmt: skip
_OFFICER_TITLE = re.compile(r"\b(?:chief\s+\w+(?:\s+\w+)?\s+officer|president|vice\s+president"
                            r"|general\s+counsel|controller|treasurer|secretary|executive\s+chair"
                            r"|vice\s+chair)", re.I)  # fmt: skip
# C1: a successor named to the role
_UPON_SUCCESSOR = re.compile(r"upon\s+the\s+appointment\s+of\s+(?:his|her|their)\s+successor", re.I)
_TITLES = {
    **{k: p for k, p in leadership.ROLES.items()},
    "cao": re.compile(r"chief\s+accounting|principal\s+accounting|\bcontroller\b", re.I),
    "gc": re.compile(r"general\s+counsel|chief\s+legal", re.I),
}
_VP = re.compile(r"^\s*(?:executive|senior)?\s*vice\s+president\s*(?:[-,–—]|and)?\s*", re.I)


def _same_function(a: str | None, b: str | None) -> bool:
    """Titles of one job: the CEO/CFO/CAO/GC/chair patterns, the same words, or an EVP/SVP title
    whose functional part matches ("Executive Vice President-APAC" and "Senior Vice President-
    APAC")."""
    if not a or not b:
        return False
    if any(p.search(a) and p.search(b) for p in _TITLES.values()):
        return True
    norm = lambda s: " ".join(re.sub(r"[^a-z ]", " ", s.lower()).split())  # noqa: E731
    if norm(a) == norm(b):
        return True
    fa, fb = norm(_VP.sub("", a)), norm(_VP.sub("", b))
    return bool(_VP.match(a) and _VP.match(b) and fa and fa == fb)


def _roles_named(c: OfficerChange) -> tuple[str, ...]:
    words = " ".join(filter(None, [c.role, c.what]))
    board, office = bool(_BOARD.search(words)), bool(_OFFICE.search(words))
    if board and not office:
        return ("is_director",)
    if office and not board:
        return ("is_officer",)
    return ("is_officer", "is_director")


def _about(text: str, person: str | None) -> list[str]:
    last = (mv.key_from_text(person or "") or ("", ""))[1]
    return [s for s in _sentences(text) if last and re.search(rf"\b{re.escape(last)}\b", s, re.I)]


# the title itself ends before "to the CEO", a comma or a clause: "serve as Special Advisor to the
# Chief Executive Officer" names the CEO, not the person's title
_TITLE_END = re.compile(r"\s+to\s+|[,;.]|\s+(?:and|while|until|through|reporting|for)\b", re.I)


def _goes_on_as_officer(text: str, person: str | None) -> bool:
    for s in _about(text, person):
        m = _GOES_ON.search(s)
        if m:
            title = _TITLE_END.split(s[m.end() :], maxsplit=1)[0]
            if _OFFICER_TITLE.search(title):
                return True
    return False


def _successor_start(c: OfficerChange, title: str | None, same_filing: list, text: str,
                     report) -> date | None:  # fmt: skip
    """The day a successor named to the person's role starts, from the same 8-K."""
    last = (mv.key_from_text(c.person or "") or ("", ""))[1]
    if not last:
        return None
    named = re.compile(rf"succe\w*\s+(?:Mr\.|Ms\.|Mrs\.|Dr\.)?\s*(?:[A-Z][\w.'’-]*\s+){{0,2}}"
                       rf"{re.escape(last)}\b|replac\w*\s+(?:Mr\.|Ms\.|Mrs\.|Dr\.)?\s*"
                       rf"(?:[A-Z][\w.'’-]*\s+){{0,2}}{re.escape(last)}\b", re.I)  # fmt: skip
    arrivals = [
        a
        for a in same_filing
        if a.change_type in ("appointment", "election")
        and a.person
        and mv.key_from_text(a.person) != mv.key_from_text(c.person or "")
    ]
    tied = [a for a in arrivals
            if (a.successor and re.search(rf"\b{re.escape(last)}\b", a.successor, re.I))
            or named.search(" ".join(filter(None, [a.what, a.evidence])))]  # fmt: skip
    if not tied and _UPON_SUCCESSOR.search(" ".join(_about(text, c.person))) and len(arrivals) == 1:
        tied = arrivals
    starts = [leadership.stated_date(a, report) for a in tied if _same_function(title, a.role)]
    return min(starts) if len(set(starts)) == 1 else None  # one successor start, or unsure


def _departures(changes, refs, owners, rows, texts, reports) -> list[End]:
    """Per person and role, the latest dated departure or retirement that names the role ends it
    (C3: a later event about the other role never moves this one), unless an arrival for that
    role came after it. The officer end moves to a named successor's start when that is earlier
    (C1), and does not happen when the text keeps the person in an officer title (C2)."""
    by_person: dict[str, list] = {}
    for c in changes:
        if c.change_type not in ("departure", "retirement", "appointment", "election"):
            continue
        key = leadership.key_from_text(c.person)
        found = [cik for cik, n in owners.items() if leadership.key_from_filed(n) == key]
        if key and len(found) == 1:
            by_person.setdefault(found[0], []).append(c)
    out = []
    for owner, events in by_person.items():
        for flag in ("is_officer", "is_director"):
            mine = [c for c in events if flag in _roles_named(c) and c.id not in refs
                    and not leadership.at_annual_meeting(c)]  # fmt: skip
            if not mine:
                continue
            last = mine[-1]
            if last.change_type not in ("departure", "retirement") or leadership.future_undated(
                last
            ):
                continue  # an arrival came after, or a future point with no day
            text = texts.get(last.accession_number) or ""
            report = reports.get(last.accession_number)
            stated = leadership.stated_date(last, report)
            if flag == "is_officer":
                if _goes_on_as_officer(text, last.person):
                    continue  # C2: still an officer; a later filing gives the day
                title = _title_on(rows, owner, stated) or last.role
                same = [x for x in changes if x.accession_number == last.accession_number]
                start = _successor_start(last, title, same, text, report)
                if start is not None and start < stated:
                    stated = start  # C1
            out.append(End(owner, (flag,), "departure", stated, last.filing_date,
                           last.accession_number))  # fmt: skip
    return out
