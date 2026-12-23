"""Leadership from two sources (launch plan K-02, U-03): Forms 3/4 say who reports as an
officer or director; 8-K item 5.02 says who was appointed, elected, or is leaving, and when.

A departure or retirement filed in an 8-K ends the person's insider role at once (or on its
effective date when that is later), instead of waiting two years without a Form 4. People are
matched across the two by last name and first initial ("COOK TIMOTHY D" and "Tim Cook").
"""

from __future__ import annotations

import re
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import OfficerChange
from app.services.officer_changes import CHANGE_LABELS, describe
from app.services.sec_client import filing_index_url

DEPARTING = ("departure", "retirement", "not_standing_for_reelection")
ARRIVING = ("appointment", "election")
STARTS_ROLE = ARRIVING + ("role_change",)  # a role change also starts the new role
ROLES = {
    "ceo": re.compile(r"chief executive|\bceo\b", re.I),
    "cfo": re.compile(r"chief financial|\bcfo\b|principal financial", re.I),
    # the board chair: not a vice chair, nor the chair of a committee
    "chair": re.compile(
        r"(?<!vice )(?<!vice-)\bchair(?:man|woman|person)?\b"
        r"(?! of the (?:audit|compensation|nominat))",
        re.I,
    ),
}
# K-02c step 1 (PM, 17 Dec): a title naming the role for a business unit or another entity ("CEO
# CIB", "CFO, Consumer Banking", "Chairman of Fund") does not name the company's holder; the words
# after the role decide. Built from the distinct Form 3/4/5 titles (18 Dec, census B left out).
_TITLE_WORDS = {
    "president", "pres", "ceo", "cfo", "coo", "cao", "cto", "cio", "clo", "cco", "pfo", "pao",
    "chief", "officer", "chairman", "chair", "chairwoman", "chairperson", "vice", "vp", "svp",
    "evp", "sevp", "treasurer", "treas", "secretary", "secty", "sec", "corporate", "director",
    "dir", "founder", "co", "member", "principal", "controller", "general", "counsel", "gc",
    "interim", "acting", "executive", "exec", "senior", "sr", "managing", "partner", "trustee",
}  # fmt: skip
_GENERIC = {"the", "company", "corporation", "corp", "inc", "incorporated", "holdings", "holding",
            "group", "co", "ltd", "plc", "llc", "lp", "sa", "nv", "ag"}  # fmt: skip
_BOARD = re.compile(r"(?:the\s+)?(?:board|bod\b|bd\b|boar\b)", re.I)
_SEP = re.compile(r"(?:[,&/;:+-]|and\b)\s*", re.I)


def _words(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", text.lower()) if w]


def _own(qualifier: str, own: set[str]) -> bool:
    """The qualifier names the issuer itself ("CEO NBT Bancorp", "CEO of NCLH"): every word of its
    first part is the issuer's name, ticker or a corporate word."""
    first = _SEP.split(qualifier, maxsplit=1)[0]
    ws = [w for w in _words(first) if w != "the"]
    return bool(ws) and all(w in own or w in _GENERIC for w in ws)


def _qualified(tail: str, own: set[str]) -> bool:
    tail = re.sub(r"^\((?:ceo|cfo|pfo)\)", "", tail.strip(" .*"), flags=re.I).strip(" .*")
    if not tail:
        return False
    of = re.match(r"(?:of|for)\s+(.*)", tail, re.I)
    if of:
        return not (_BOARD.match(of.group(1)) or _own(of.group(1), own))
    sep = _SEP.match(tail)
    rest = tail[sep.end() :] if sep else tail
    if not rest:
        return False
    first = _words(rest)[:1]
    return not ((first and first[0] in _TITLE_WORDS) or _BOARD.match(rest) or _own(rest, own))


# Launch fix T (census C0, 22 Dec): a mention right after "to (the)" or "of (the)", alone or in a
# run of role words ("Advisor to CEO", "Office of the CEO", "COS to the Chairman & CEO"), names the
# person the filer serves, not the filer's own role.
_SERVES = re.compile(
    r"\b(?:to|of|off|ofc)\s+(?:the\s+)?"
    r"(?:(?:chairman|chairwoman|chair|ceo|cfo|chief\s+executive\s+officer)\s*(?:&|and|,)\s*)*$",
    re.I,
)


def names_role(role: str, title: str, own: set[str]) -> bool:
    """The title names the company's holder of the role: some mention of it is not qualified by a
    unit or another entity, nor names the person the filer serves. `own` is the issuer's name words
    and tickers (lower case)."""
    for m in ROLES[role].finditer(title):
        if _SERVES.search(title[: m.start()]):
            continue
        tail = title[m.end() :]
        if role != "chair" and m.group(0).lower().startswith(("chief", "principal")):
            # "Officer", or a truncated "Off.", "Ofcr", "Office"
            tail = re.sub(r"^\s*o[a-z]*\.?(?=$|[\s,&/;(*])", "", tail, flags=re.I)
        if not _qualified(tail, own):
            return True
    return False


# not the holder: "Deputy CFO", "Assistant Chief Financial Officer", "Former CEO", "Vice Chair"
# (QA's F-085 rules for the people list, 23 Dec)
_NOT_HOLDER = re.compile(
    r"\b(?:deputy|assistant|asst\.?|former|ex|vice|associate)"
    r"(?:[\s-]+(?:interim|acting))?[\s-]*$",
    re.I,
)  # "Former Interim CEO"


def holds_title(role: str, title: str | None, own: set[str]) -> bool:
    """names_role, and the first mention of the role is not a deputy's, an assistant's, a former
    holder's or a vice chair's (the people list's matching, F-085/F-086)."""
    if not title or not names_role(role, title, own):
        return False
    m = ROLES[role].search(title)
    return not (m and _NOT_HOLDER.search(title[: m.start()]))


def own_words(db: Session, cik: str) -> set[str]:
    """The issuer's name words and ticker, for names_role."""
    from app.db.models import Company

    co = db.scalar(select(Company).where(Company.cik == cik))
    if co is None:
        return set()
    names = " ".join(n for n in (co.legal_name, co.registrant_name) if n)
    return set(_words(names)) | set(_words(co.ticker or ""))


_SUFFIX = {"jr", "sr", "ii", "iii", "iv", "md", "phd", "esq", "cpa"}
_DATE = re.compile(r"([A-Z][a-z]+ \d{1,2}, \d{4})")
PEOPLE_MAX = 12


_NICK_GROUPS = (
    "timothy tim", "william bill will billy", "robert bob rob bobby", "james jim jimmy jamie",
    "michael mike mick", "thomas tom tommy", "david dave", "daniel dan danny",
    "christopher chris", "jeffrey jeff geoffrey", "benjamin ben", "arthur art", "steven steve",
    "stephen steve", "edward ed eddie ted", "joseph joe joey", "samuel sam", "matthew matt",
    "andrew andy drew", "nicholas nick", "anthony tony", "patrick pat", "richard rick rich dick",
    "kenneth ken kenny", "lawrence larry", "elizabeth liz beth betsy", "katherine kate kathy",
    "catherine cathy kate", "jennifer jen jenny", "susan sue", "margaret meg maggie peggy",
    "alexander alex", "alexandra alex", "gregory greg", "jonathan jon", "john jack",
    "charles charlie chuck", "frederick fred", "raymond ray", "ronald ron", "donald don",
    "douglas doug", "gerald jerry", "kimberly kim", "deborah deb debbie", "rebecca becky",
    "victoria vicki", "theodore ted", "philip phil", "bradford brad", "bradley brad",
)  # fmt: skip
# a name may sit in more than one group (kate: katherine and catherine; steve: steven and
# stephen), so each name maps to every formal name it can stand for (K-02b: a single map let the
# last group win, and "Kate Adams" never matched "ADAMS KATHERINE L.")
NICKNAMES: dict[str, frozenset[str]] = {}
for _g in _NICK_GROUPS:
    for _n in _g.split():
        NICKNAMES[_n] = NICKNAMES.get(_n, frozenset()) | {_g.split()[0]}


def _tokens(name: str) -> list[str]:
    words = re.sub(r"[^A-Za-z\s\-']", " ", name or "").lower().split()
    return [w for w in words if w not in _SUFFIX and len(w) > 0]


def _parts_filed(name: str) -> tuple[str, str] | None:
    t = _tokens(name)
    return (t[0], t[1]) if len(t) >= 2 else None  # "COOK TIMOTHY D": last name first


def _parts_text(name: str | None) -> tuple[str, str] | None:
    t = _tokens(name or "")
    return (t[-1], t[0]) if len(t) >= 2 else None  # "Timothy D. Cook": first name first


def key_from_filed(name_as_filed: str) -> tuple[str, str] | None:
    """Forms 3/4: "COOK TIMOTHY D" -> ("cook", "t")."""
    p = _parts_filed(name_as_filed)
    return (p[0], p[1][0]) if p else None


def key_from_text(name: str | None) -> tuple[str, str] | None:
    """8-K text: "Tim Cook" -> ("cook", "t")."""
    p = _parts_text(name)
    return (p[0], p[1][0]) if p else None


def match_people(owner_name_as_filed: str, person: str | None) -> tuple[str, str] | None:
    """How a Form 4 reporting owner and an 8-K person are the same: (method, confidence), or
    None. Same last name and first name -> name_exact/high; a known nickname (Tim, Timothy)
    -> name_nickname/high; the same first initial only -> name_initial/medium."""
    a, b = _parts_filed(owner_name_as_filed), _parts_text(person)
    if not a or not b or a[0] != b[0]:
        return None
    if a[1] == b[1]:
        return "name_exact", "high"
    if NICKNAMES.get(a[1], frozenset({a[1]})) & NICKNAMES.get(b[1], frozenset({b[1]})):
        return "name_nickname", "high"
    if a[1][0] == b[1][0] and (len(a[1]) == 1 or len(b[1]) == 1):
        return "name_initial", "medium"
    return None


_NEW_ROLE = re.compile(r"(?:\bto\b|\bbecomes?\b|\bnamed\b|\bas\b)\s+(?:the\s+)?(.+)$", re.I)


def new_role(e: OfficerChange) -> str:
    """The role a change starts. For a role change the record's `role` is the role being left
    ("transitions from Chief Executive Officer to Executive Chair"), so read `what`."""
    if e.change_type != "role_change":
        return e.role or ""
    m = _NEW_ROLE.search(e.what or "")
    return m.group(1) if m else ""


def effective_date(text: str | None) -> date | None:
    m = _DATE.search(text or "")
    if not m:
        return None
    try:
        return datetime.strptime(m.group(1), "%B %d, %Y").date()
    except ValueError:
        return None


_IMMEDIATE = re.compile(r"\bimmediate", re.I)
_AT_MEETING = re.compile(r"\bannual\s+(?:general\s+)?(?:(?:share|stock)holders['’]?\s+)?meeting\b"
                         r"|\bAGM\b", re.I)  # fmt: skip


def stated_date(c, report_date: date | None = None) -> date | None:
    """The date an 8-K change states: its effective date, or for "effective immediately" the 8-K's
    period of report (Date of Report, the earliest event; PM 11 Dec), else the filing date."""
    when = effective_date(c.effective)
    if when is None and report_date is not None and _IMMEDIATE.search(c.effective or ""):
        return report_date
    return when or c.filing_date


# a future point: a condition ("following ...", "upon ...") or a time with no day ("late 2026",
# "March 2026", "2026"; census 1, PM 11 Dec)
_FUTURE = re.compile(r"\b(?:following|upon|after|at\s+the\s+(?:end|close|conclusion|completion)|"
                     r"once|when|on\s+or\s+about|later|subject\s+to|until|early|mid|late)\b"
                     r"|\b(?:19|20)\d\d\b", re.I)  # fmt: skip


def future_undated(c) -> bool:
    """A departure or retirement at a future point the 8-K gives no day for ("following its
    first-quarter 2027 financial reporting", "upon the appointment of his successor"): no end from
    it until a filing gives the day (attempt 2 of the gate, PM 11 Dec). A dated one ("after the
    close of business on March 1, 2024") keeps its end; an annual meeting is at_annual_meeting."""
    return (c.change_type in ("departure", "retirement") and effective_date(c.effective) is None
            and bool(_FUTURE.search(c.effective or ""))
            and not _AT_MEETING.search(c.effective or ""))  # fmt: skip


def undated_references(events) -> set:
    """Departure or retirement events that only refer back to a dated announcement: no day stated,
    and an earlier departure or retirement for the same person (by key_from_text), within 12 months
    before it, states one ("follows the previously announced retirement of ..."). The dated event
    decides and is cited, so the reference never moves an end earlier (attempt 3 of the gate, PM 11
    Dec). Returns the ids of the references."""
    out = set()
    dated: dict[tuple, list] = {}
    for c in sorted(events, key=lambda e: (e.filing_date or date.min, e.seq)):
        if c.change_type not in ("departure", "retirement") or c.filing_date is None:
            continue
        key = key_from_text(c.person)
        if effective_date(c.effective) is not None:
            dated.setdefault(key, []).append(c.filing_date)
        elif any(0 <= (c.filing_date - d).days <= 365 for d in dated.get(key, [])):
            out.add(c.id)
    return out


def at_annual_meeting(c) -> bool:
    """A departure or retirement whose effective text is an annual meeting with no day ("the 2024
    annual meeting", "to be held in March 2024"): it ends at the meeting a 5.07 reports, not on the
    8-K's filing date (G-1d, PM 11 Dec)."""
    return (c.change_type in ("departure", "retirement") and effective_date(c.effective) is None
            and bool(_AT_MEETING.search(c.effective or "")))  # fmt: skip


def changes(db: Session, cik: str, as_of: date | None = None) -> list[OfficerChange]:
    stmt = select(OfficerChange).where(
        OfficerChange.cik == cik, OfficerChange.person.is_not(None),
        OfficerChange.change_type.in_(DEPARTING + ARRIVING + ("role_change",)),
    )  # fmt: skip
    if as_of:
        stmt = stmt.where(OfficerChange.filing_date <= as_of)
    return list(db.scalars(stmt.order_by(OfficerChange.filing_date, OfficerChange.seq)))


def _status(events: list[OfficerChange], today: date) -> tuple[str, date | None, OfficerChange]:
    """("departed" | "leaving" | "appointed" | "in office", leaving date, the deciding event)."""
    last = events[-1]
    if last.change_type in DEPARTING:
        when = effective_date(last.effective)
        if when and when > today:
            return "leaving", when, last
        return "departed", None, last
    if last.change_type in ARRIVING:
        return "appointed", None, last
    return "in office", None, last


def apply_to_roles(db: Session, cik: str, owners: list[dict], as_of: date | None = None) -> None:
    """K-02: end the insider role of anyone an 8-K says has left (in place on roles() output).
    The company page's reading; the graph reads 8-K ends from filed_ends (G-1d)."""
    today = as_of or date.today()
    by_key: dict[tuple, list[OfficerChange]] = {}
    for c in changes(db, cik, as_of):
        k = key_from_text(c.person)
        if k:
            by_key.setdefault(k, []).append(c)
    for o in owners:
        if o.get("kind") != "person":
            continue
        events = by_key.get(key_from_filed(o["name_as_filed"]) or ("", ""))
        if not events:
            continue
        status, leaving, ev = _status(events, today)
        if status == "departed" and o["current"]:
            o["current"] = False
            o["ended"] = {"date": (effective_date(ev.effective) or ev.filing_date).isoformat(),
                          "basis": "8-K item 5.02", "source_url": ev.source_url}  # fmt: skip
        elif status == "leaving":
            o["leaving_on"] = leaving.isoformat()


_CHAIR_FIELDS = ("officer_title", "other_text")  # a director-only chair names it in otherText


def roles_in_force(db: Session, cik: str, as_of: date | None = None) -> dict[str, dict]:
    """K-02b (PM, 11 Dec): each reporting owner's roles at the issuer by the graph's own rule
    (graph._roles: Forms 3/4/5, the Section 16 box, the 8-K ends R1-R3, the two-year rule), so the
    company page, the insiders list and the graph agree. 8-K departures and retirements with a
    stated day end nothing here, as in the graph (filed_ends.DEPARTURE_ENDS).

    {owner_cik: {"name_as_filed", "rows": [the owner's rows], "roles": [{"role", "flag",
    "in_force", "title", "since", "last_seen", "ended"}]}}; `ended` is the graph history's span end
    ({to, ended_on, to_basis, citation}) for a role no longer in force, when a filing or rule
    ended it by the date."""
    from collections import defaultdict

    from app.services import graph as G
    from app.services import graph_history as H

    ctx = G.Ctx(db, as_of)
    today = ctx.today
    rows = G._insider_rows(ctx, issuer=cik)
    by_owner: dict[str, list] = defaultdict(list)
    for r in rows:
        by_owner[r.owner_cik].append(r)
    in_force = {(owner, kind): last for _, owner, kind, last, _shown, _l in G._roles(ctx, rows)}
    ends = ctx.filed_ends(cik)
    out: dict[str, dict] = {}
    for owner, rs in by_owner.items():
        known = [e for e in ends.get(owner, ()) if e.filed <= today]  # filed by the date
        roles = []
        for flag, kind in G.ROLE_EDGES:
            shown = [r for r in rs if getattr(r, flag)]
            if not shown:
                continue
            last = in_force.get((owner, kind))
            role = {"role": kind, "flag": flag, "in_force": last is not None,
                    "title": (last or shown[-1]).officer_title if flag == "is_officer" else None,
                    "since": shown[0].filing_date.isoformat(),
                    "last_seen": shown[-1].filing_date.isoformat(), "ended": None}  # fmt: skip
            if last is None:
                spans = H.role_spans(ctx, rs, flag, cik, None, known)
                past = [x for x in spans if x["to"] and x["to"] <= today.isoformat()]
                if past:
                    x = past[-1]
                    role["ended"] = {
                        "to": x["to"],
                        "ended_on": x.get("ended_on"),
                        "to_basis": x["to_basis"],
                        "citation": x["citation_to"],
                    }
            roles.append(role)
        out[owner] = {"name_as_filed": rs[-1].owner_name, "rows": rs, "roles": roles}
    return out


def mark_current(db: Session, cik: str, owners: list[dict], as_of: date | None = None) -> None:
    """K-02b: `current` on insiders.roles() output by roles_in_force (any role in force), in
    place of "a filing within two years" and of the 8-K reading (apply_to_roles)."""
    rif = roles_in_force(db, cik, as_of)
    for o in owners:
        entry = rif.get(o["owner_cik"])
        o["current"] = bool(entry and any(r["in_force"] for r in entry["roles"]))


OVERRIDES = Path(__file__).resolve().parents[1] / "data" / "leadership_slot_overrides.csv"


@lru_cache(maxsize=1)
def slot_overrides() -> dict[tuple[str, str], dict]:
    """(cik, role) -> action from app/data/leadership_slot_overrides.csv: `empty` leaves the slot
    empty (F-087, PM 23 Dec: a substitute QA could not confirm lands empty, one line per slot);
    `keep` keeps today's pick (the title mapping before F-087); `withhold` withholds the slot with
    the reason and 8-K given (F-088: announced before the slot's evidence, read by hand)."""
    import csv

    if not OVERRIDES.exists():
        return {}
    with open(OVERRIDES, newline="", encoding="utf-8") as fh:
        lines = (line for line in fh if not line.startswith("#"))
        return {(r["cik"], r["role"]): r for r in csv.DictReader(lines)
                if r["action"] != "read_no_change"}  # fmt: skip


@lru_cache(maxsize=1)
def read_no_change() -> frozenset[str]:
    """8-K accessions a person read and found to change no CEO, CFO or chair (hand-reads, 23 Dec):
    they no longer withhold a slot as filing_unread; a newer unreadable 8-K still would."""
    import csv

    if not OVERRIDES.exists():
        return frozenset()
    with open(OVERRIDES, newline="", encoding="utf-8") as fh:
        lines = (line for line in fh if not line.startswith("#"))
        return frozenset(r["accession"] for r in csv.DictReader(lines)
                         if r["action"] == "read_no_change")  # fmt: skip


@lru_cache(maxsize=1)
def no_change_lines() -> dict[str, list[tuple[str, str]]]:
    """accession -> [(role, owner_cik)] of its read_no_change lines (F-109, PM 23 Dec)."""
    import csv

    if not OVERRIDES.exists():
        return {}
    out: dict[str, list[tuple[str, str]]] = {}
    with open(OVERRIDES, newline="", encoding="utf-8") as fh:
        lines = (line for line in fh if not line.startswith("#"))
        for r in csv.DictReader(lines):
            if r["action"] == "read_no_change":
                out.setdefault(r["accession"], []).append((r["role"], r.get("owner_cik") or ""))
    return out


def no_change(accession: str, role: str, owner_cik: str) -> bool:
    """F-109 (PM, 23 Dec): a person read this 8-K and it changes nothing for this slot: a line
    with role * or this role, and no owner_cik or this one. The slot's builder then neither
    withholds by its text nor counts it unread (Boreta, 0000930245: an 8-K whose text reads as a
    departure from another role)."""
    return any(r in ("*", role) and o in ("", owner_cik)
               for r, o in no_change_lines().get(accession, ()))  # fmt: skip


def no_change_for_person(accession: str, owner_cik: str) -> bool:
    """F-109: a read_no_change line on this 8-K naming this person: the people list does not mark
    them change_filed from it."""
    return any(o == owner_cik for _, o in no_change_lines().get(accession, ()))


# F-110: a reporting owner that is not a person (QA and PM, 23 Dec: Berkshire's chair served as
# "of Warren E. Buffett, Deceased, Personal Corepresentatives Estate"): an entity form anywhere
# (LLC, PLLC, Inc, Corp, Ltd, PLC), a partnership or company form at the end (L.P., S.A., N.V.;
# never "(SA)"), a trust by its kind (living, family, revocable, irrevocable, or "dated"), an
# estate, a deceased person's representatives or executor, a trustee, a foundation. A surname
# alone is never one ("HOLDING FRANK B JR", "Trust Jane")
_NOT_A_PERSON = re.compile(
    r"\b(?:l\.?\s?l\.?\s?c|inc|corp|corporation|ltd|limited|plc|gmbh|pllc|lllp)\b\.?"
    r"|\b(?:l\.?\s?p|s\.\s?a|n\.\s?v)\.?\s*$"
    r"|\b(?:living|family|revocable|irrevocable)\s+trust\b|\btrust\s+(?:dated|dtd|u/?a)\b"
    r"|\b(?:estate|deceased|co-?representatives?|corepresentatives?|executor|executrix|trustees?|"
    r"foundation)\b",
    re.I,
)


def not_a_person(name: str) -> bool:
    """F-110: a name that reads as an entity, not a person (see _NOT_A_PERSON). Narrower than
    insiders.is_entity, which also takes a surname like Holding or Trust for an entity: here a
    match blanks a slot or drops a people entry, so only entity forms count."""
    return bool(_NOT_A_PERSON.search(name or ""))


def _pick(cik: str, rif: dict, display: dict, role: str, own: set[str]) -> dict | None:
    """The person in force whose filing showing the title is the most recent (PM, 11 Dec: an old
    CEO whose departure end is off and a new CEO's Form 3, the new one wins). A single value:
    co-holders are a known limitation of the shape. A deputy's, an assistant's, a former or ex-
    holder's, a vice chair's or an associate's title never names the holder (F-087, PM 23 Dec:
    blank-only; no other person is put in its place at launch)."""
    action = (slot_overrides().get((cik, role)) or {}).get("action")
    if action == "empty":
        return None
    # `keep`: the slot keeps today's pick (the title mapping before F-087); others: holds_title
    qualifies = names_role if action == "keep" else holds_title
    best, chair = None, role == "chair"
    for owner, entry in rif.items():
        live = {r["flag"] for r in entry["roles"] if r["in_force"]}
        flags = ("is_officer", "is_director") if chair else ("is_officer",)
        if not live & set(flags):
            continue
        fields = _CHAIR_FIELDS if chair else ("officer_title",)
        hits = [(r, t) for r in entry["rows"] if any(getattr(r, f, False) for f in flags)
                for t in [next((getattr(r, f) for f in fields
                                if getattr(r, f, None)
                                and qualifies(role, getattr(r, f), own)), None)]
                if t]  # fmt: skip
        if not hits:
            continue
        last_r, title = hits[-1]
        key = (last_r.filing_date, last_r.accession_number)
        if best is None or key > best[0]:
            best = (key, owner, title, hits[0][0], last_r)
    if best is None:
        return None
    _, owner, title, first_r, last_r = best
    name = display.get(owner) or entry_name(rif[owner]["name_as_filed"])
    # F-110, blank-only: the person who would be shown is not a person; no one in their place
    if not_a_person(rif[owner]["name_as_filed"]) or not_a_person(name):
        return None
    return {"name": name, "title": title, "since": first_r.filing_date.isoformat(),
            "basis": "Form 3/4/5", "reporting_since": rif[owner]["rows"][0].filing_date.isoformat(),
            "filing_date": last_r.filing_date.isoformat(),
            "source_url": filing_index_url(cik, last_r.accession_number)}  # fmt: skip


def entry_name(name_as_filed: str) -> str:
    from app.services.insiders import display_name

    return display_name(name_as_filed)


def overview(db: Session, cik: str, owners: list[dict], as_of: date | None = None) -> dict:
    """U-03 with K-02b (PM, 11 Dec): people named in 8-K item 5.02 with their announcements, and
    the current CEO, CFO and chair, where every role in force comes from roles_in_force (the
    graph's rule). The 8-K news is shown as filed (events), never turned into a status: roles end
    only by the filings rules, so an announcement may be more recent than the roles shown."""
    rif = roles_in_force(db, cik, as_of)
    owner_list = [o for o in owners if o.get("kind") == "person"]
    display = {o["owner_cik"]: o["name"] for o in owners}
    groups: dict[tuple, list[OfficerChange]] = {}
    for c in changes(db, cik, as_of):
        k = key_from_text(c.person)
        if k and not not_a_person(c.person):  # F-110: an entity is never listed as a person
            groups.setdefault(k, []).append(c)
    people = []
    for events in groups.values():
        found = [(o, m) for o in owner_list if (m := match_people(o["name_as_filed"],
                                                                 events[-1].person))]  # fmt: skip
        o, match = found[0] if len(found) == 1 else (None, None)  # ambiguous stays unmatched
        entry = rif.get(o["owner_cik"]) if o else None
        roles = [{kk: v for kk, v in r.items() if kk != "flag"} for r in entry["roles"]] \
            if entry else []  # fmt: skip
        spelled = sorted({e.person for e in events if e.person})
        people.append({
            "name": o["name"] if o else events[-1].person,
            "aliases": [n for n in spelled if not o or n != o["name"]],
            "match": {"method": match[0], "confidence": match[1],
                      "reporting_owner_cik": o["owner_cik"]} if o else None,
            "current": any(r["in_force"] for r in roles) if entry else None,
            "role": (o["role"] if o else None) or events[-1].role,
            "roles": roles,
            "reporting_since": o["first_filed"].isoformat() if o and o["first_filed"] else None,
            "events": [{
                "filing_date": e.filing_date.isoformat() if e.filing_date else None,
                "accession_number": e.accession_number,
                "change": e.change_type, "change_label": CHANGE_LABELS.get(e.change_type),
                "role": e.role, "effective": e.effective, "sentence": describe(e),
                "verified": e.verified, "source_url": e.source_url,
            } for e in reversed(events)],
        })  # fmt: skip
    people.sort(key=lambda p: p["events"][0]["filing_date"] or "", reverse=True)
    own = own_words(db, cik)
    current = {role: _pick(cik, rif, display, role, own) for role in ROLES}
    slot_owner: dict[str, str] = {}
    withheld = withhold(db, cik, rif, current, slot_owner)
    people = people[:PEOPLE_MAX]
    people_withheld(db, cik, rif, people, withheld, slot_owner, own, as_of)
    return {"current_leadership": current, "withheld": withheld, "people": people}


def people_withheld(
    db: Session,
    cik: str,
    rif: dict,
    people: list,
    withheld: dict,
    slot_owner: dict,
    own: set[str],
    as_of: date | None = None,
) -> None:
    """F-085/F-086 (QA and PM, 23 Dec): the people list never shows "in office" a person a later
    8-K may have changed. Each entry gets `withheld` ({} when nothing applies):

    - F-086 (neutral): an 8-K item 5.02 event naming the person whose date (its stated effective
      date, else its filing date; never one still ahead) is after their latest Form 3/4/5:
      {reason: "change_filed", filing_date, effective_date, source_url}; `current` and every role's
      `in_force` become null. No direction is read from the text: not confirmed, never ended.
    - F-085: otherwise, the slot's own withhold when this person holds that slot and the entry's
      current title shows the role: {reason, filing_date, source_url, role}; that role's `in_force`
      becomes null, `current` null when no other role is in force.
    Matching is by the reporting owner and the builder's title mapping (holds_title)."""
    today = as_of or date.today()
    for p in people:
        p["withheld"] = {}
        oc = (p.get("match") or {}).get("reporting_owner_cik")
        entry = rif.get(oc) if oc else None
        if not entry:
            continue
        change = None
        for ev in p["events"]:  # newest first
            if ev.get("change") not in CHANGES_HOLDER:
                continue
            if no_change_for_person(ev.get("accession_number") or "", oc):  # F-109: read by hand
                continue
            board = ev["change"] in BOARD_ONLY
            # the roles it may leave unconfirmed: a board seat only, or every role in force; each
            # compared with the person's last Form 3/4/5 showing that role, as served
            hit = [r for r in p["roles"] if r["in_force"]
                   and (not board or r["role"] == "director_of")]  # fmt: skip
            eff = event_date(ev, today)
            hit = [r for r in hit if eff and r.get("last_seen")
                   and eff > date.fromisoformat(r["last_seen"])]  # fmt: skip
            if hit:
                stated = _stated_date(ev.get("effective"))  # none stated: show only the filed date
                change = ({"reason": "change_filed", "filing_date": ev["filing_date"],
                           "effective_date": stated.isoformat() if stated else None,
                           "source_url": ev["source_url"],
                           "roles": [r["role"] for r in hit]}, hit)  # fmt: skip
                break
        if change:
            p["withheld"], hit = change
            for r in hit:
                r["in_force"] = None
            p["current"] = True if any(r["in_force"] for r in p["roles"]) else None
            continue
        for role in ROLES:
            shown = [r for r in p["roles"] if r["role"] == "officer_of" and r["in_force"]
                     and holds_title(role, r.get("title"), own)]  # fmt: skip
            if shown and slot_owner.get(role) == oc and role in withheld:
                p["withheld"] = {**withheld[role], "role": role,
                                 "roles": sorted({r["role"] for r in shown})}  # fmt: skip
                for r in shown:
                    r["in_force"] = None
                p["current"] = True if any(r["in_force"] for r in p["roles"]) else None
                break


# the 8-K event kinds in which someone leaves a role (QA's simulation, PM 23 Dec): appointment and
# election never mark (they marked ACI's incoming directors), nor compensation (5.02 e)
CHANGES_HOLDER = ("departure", "retirement", "role_change", "not_standing_for_reelection")
BOARD_ONLY = ("not_standing_for_reelection",)  # ends only a board seat: never an officer role
_YEAR = re.compile(r"\b(20\d\d)\b")


def event_date(ev: dict, today: date) -> date | None:
    """The day an 8-K event takes effect, if it has by `today`: its full stated effective date
    (none ahead of today); a stated future reference without a full date ("after Q1 2027", a later
    year) counts as not yet; with no reference, the filing date (F-086, PM 23 Dec)."""
    text = ev.get("effective") or ""
    stated = _stated_date(text)
    if stated:
        return stated if stated <= today else None
    if any(int(y) > today.year for y in _YEAR.findall(text)):
        return None
    return date.fromisoformat(ev["filing_date"]) if ev.get("filing_date") else None


def _stated_date(text: str | None) -> date | None:
    """A full date stated in an 8-K event's effective text ("November 12, 2026"); None otherwise
    ("late 2026", "immediately")."""
    from datetime import datetime

    m = _DATE.search(text or "")
    if not m:
        return None
    try:
        return datetime.strptime(m.group(1).replace(",", ""), "%B %d %Y").date()
    except ValueError:
        return None


def withhold(db: Session, cik: str, rif: dict, current: dict,
             slot_owner: dict | None = None) -> dict:  # fmt: skip
    """Launch fix D (census C0, 22 Dec): a slot an 8-K item 5.02 filed after the person's last
    titled Form 3/4/5 reports a change in (leadership_withheld) is emptied, and the reason, the
    8-K's date and link go in `withheld`; so is a CEO or CFO whose latest Form 3/4/5, filed after
    the last one naming the role, no longer marks them an officer (Berkshire: Buffett's
    director-only Form 4 after Abel became CEO). Nothing says who holds the role now."""
    from app.services.leadership_withheld import withheld

    out = {}
    for role, slot in current.items():
        if not slot:
            continue
        url = slot["source_url"]
        owner = next((o for o, e in rif.items() for r in e["rows"]
                      if filing_index_url(cik, r.accession_number) == url), None)  # fmt: skip
        held = withheld(db, cik, role, owner, slot["filing_date"]) if owner else None
        if not held and owner and role != "chair":
            held = title_dropped(cik, rif[owner]["rows"], slot["filing_date"])
        if held:
            current[role] = None
            out[role] = held
            if slot_owner is not None:
                slot_owner[role] = owner
    return out


def title_dropped(cik: str, rows: list, last_titled: str) -> dict | None:
    """officer_title_dropped: the person's latest Form 3/4/5 here, filed after their last titled
    one, does not mark them an officer (never for the chair, who may file as a director)."""
    latest = rows[-1] if rows else None
    if latest is None or latest.is_officer or latest.filing_date.isoformat() <= last_titled:
        return None
    return {"reason": "officer_title_dropped", "filing_date": latest.filing_date.isoformat(),
            "source_url": filing_index_url(cik, latest.accession_number)}  # fmt: skip
