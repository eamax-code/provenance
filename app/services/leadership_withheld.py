"""Leadership launch fix, class D (census C0, 22 Dec): a CEO, CFO or chair slot is withheld when an
8-K item 5.02 filed after the person's last Form 3/4/5 naming the role reports a change in that
role: the person leaving it (departure_filed), or another person appointed to it
(appointment_filed).

Show less but right: nothing is ended or dated, and no successor is shown. The page says "Not
confirmed: an 8-K filed <date> reports a change in this role" with the filing's link. The decisions
are generated offline from the 8-Ks' own text (scripts/build_leadership_withheld.py) into
app/data/leadership_withheld.csv and read at request time; a withhold lapses by itself when the
person files a newer Form 3/4/5 naming the role. No model reads anything.

The text rule, one sentence of the item 5.02 text at a time:
- departure_filed: the sentence names the person (surname, as a word) with the role's words, or
  with "all" of their offices or positions, and a leaving word (resign, retire, step down,
  depart, terminate, cease, separate, no longer, former, previously served, succeeded by,
  transition from, will leave, passed away);
- appointment_filed: the sentence names the role with an appointing word (appoint, elect, name,
  promote, succeed) and not the person's surname, and the role is the company's (not "of" a unit or
  subsidiary: the K-02c unit rule, names_role);
- either way, a sentence whose stated effective dates are all after today does not count (the change
  has not happened yet), nor does an undated sentence of an 8-K that dates a change in the role
  after today (HP: the compensation sentence of a CEO appointment effective 4 January 2027).
"""

from __future__ import annotations

import csv
import re
from datetime import UTC, date, datetime
from pathlib import Path

ROLE_WORDS = {
    "ceo": r"chief\s+executive\s+officer|\bceo\b|principal\s+executive\s+officer",
    "cfo": r"chief\s+financial\s+officer|\bcfo\b|principal\s+financial\s+officer",
    "chair": r"(?<!vice )(?<!vice-)\bchair(?:man|woman|person)?\b"
             r"(?!\s+of\s+the\s+(?:audit|compensation|nominat|governance|risk|finance)\b)"
             r"(?!\s+of\s+(?:its|the)\s+\w+\s+committee)",
}  # fmt: skip
LEAVING = re.compile(
    r"\b(?:resign\w*|retir\w*|step(?:s|ped|ping)?\s+down|depart\w*|terminat\w*|ceas\w*|separat\w*|"
    r"no\s+longer|former\w*|previously\s+served|succeeded\s+by|transition\w*\s+(?:from|out)|"
    r"will\s+leave|leaving|passed\s+away|death|removed?\s+(?:as|from))\b",
    re.I,
)
ALL_OFFICES = re.compile(r"\ball\s+(?:of\s+(?:his|her|their)\s+)?(?:employment|officer|executive|"
                         r"positions|offices|roles|capacities|titles)\b", re.I)  # fmt: skip
APPOINTING = re.compile(r"\b(?:appoint\w*|elect\w*|nam(?:ed|es|ing)|promot\w*|succeed(?:s|ing)?)\b",
                        re.I)  # fmt: skip
MONTHS = ("january february march april may june july august september october november "
          "december").split()  # fmt: skip
_DATE = re.compile(r"\b(" + "|".join(MONTHS) + r")\s+(\d{1,2}),?\s+(\d{4})", re.I)
_EFFECTIVE = re.compile(r"\beffective\b[^.;]{0,40}?\b(" + "|".join(MONTHS) + r")\s+(\d{1,2}),?\s+"
                        r"(\d{4})", re.I)  # fmt: skip
DATA = Path(__file__).resolve().parents[1] / "data" / "leadership_withheld.csv"
FIELDS = ("cik", "role", "owner_cik", "reason", "after", "filing_date", "accession_number",
          "source_url")  # fmt: skip


def sentences(text: str) -> list[str]:
    flat = " ".join(text.split())
    return [s for s in re.split(r"(?<=[.;])\s+(?=[A-Z(“\"])", flat) if s]


def surname(name_as_filed: str) -> str | None:
    """The last name of a Form 3/4/5 reporting owner ("Umpleby III Donald J": last name first)."""
    skip = {"jr", "sr", "ii", "iii", "iv", "dr", "mr", "ms"}
    words = [w for w in re.findall(r"[A-Za-z'’-]+", name_as_filed or "")
             if w.lower().strip(".") not in skip]  # fmt: skip
    return words[0] if words and len(words[0]) >= 2 else None


def effective_between(text: str, role: str, after: date, today: date) -> bool:
    """A sentence about the role states an effective date after `after` and by `today` (F-088: a
    change announced before the slot's evidence, taking effect after it)."""
    role_re = re.compile(ROLE_WORDS[role], re.I)
    for s in sentences(text):
        if not role_re.search(s):
            continue
        for m, d, y in (x.groups() for x in _EFFECTIVE.finditer(s)):
            try:
                day = datetime.strptime(f"{m} {d} {y}", "%B %d %Y").date()
            except ValueError:
                continue
            if after < day <= today:
                return True
    return False


def _effective_later(sentence: str, today: date) -> bool:
    """The sentence's stated effective dates are all after today (a change not yet in force)."""
    found = [datetime.strptime(f"{m} {d} {y}", "%B %d %Y").date()
             for m, d, y in (x.groups() for x in _EFFECTIVE.finditer(sentence))
             if 1 <= int(d) <= 31]  # fmt: skip
    return bool(found) and all(x > today for x in found)


_OF = re.compile(r"^\s*(?:officer)?\s*,?\s*(?:of|for|at)\s+(?:the\s+|its\s+|our\s+)?"
                 r"([^,.;()]{1,80})", re.I)  # fmt: skip
_UNIT_BEFORE = re.compile(
    r"\b(?:division|segment|subsidiary|unit|region|regional|business|group|"
    r"international|americas|europe|asia|emea|global\s+\w+)\W{0,3}$",
    re.I,
)
_COMPANY = re.compile(r"^(?:company|corporation|registrant|partnership|trust|fund|board|bank|"
                      r"general\s+partner|parent)\b", re.I)  # fmt: skip


def company_role(sentence: str, m: re.Match, own: set[str]) -> bool:
    """The role mention is the company's, not a unit's or another entity's: no unit word just
    before it, and any "of / for / at ..." after it names the company, its board or its own name
    ("Chief Financial Officer of the Company", not "of the Company's Asia Pacific subsidiary")."""
    from app.services.leadership import _words

    if _UNIT_BEFORE.search(sentence[max(0, m.start() - 40) : m.start()]):
        return False
    of = _OF.match(sentence[m.end() :])
    if not of:
        return True
    what = of.group(1).strip()
    if re.search(r"\b(?:subsidiar\w*|division|segment|unit|affiliate|fund\s+\w+)\b", what, re.I):
        return False
    words = [w for w in _words(what) if w not in ("the", "s")]
    return bool(_COMPANY.match(what)) or bool(words) and all(w in own for w in words[:3])


def reason(text: str, name_as_filed: str, role: str, today: date,
           own: set[str] | None = None) -> str | None:  # fmt: skip
    """departure_filed, appointment_filed or None for one 8-K's item 5.02 text."""
    last = surname(name_as_filed)
    if not last:
        return None
    who = re.compile(rf"(?<![A-Za-z]){re.escape(last)}(?![A-Za-z])", re.I)
    role_re = re.compile(ROLE_WORDS[role], re.I)
    every = sentences(text)
    for (
        s
    ) in every:  # leaving every office at once names no role (TruGolf: "all officer ... positions")
        if who.search(s) and LEAVING.search(s) and ALL_OFFICES.search(s) \
                and not _effective_later(s, today):  # fmt: skip
            return "departure_filed"
    about = [s for s in every if role_re.search(s)]
    # a change in the role dated after today anywhere in the 8-K: its undated sentences (the
    # compensation that goes with it, "until the Start Date") describe that same future change
    ahead = any(_effective_later(s, today) for s in about)
    found = None
    for s in about:
        dated = bool(_EFFECTIVE.search(s))
        if _effective_later(s, today) or (ahead and not dated):
            continue
        if who.search(s):
            if LEAVING.search(s):
                return "departure_filed"
            continue
        if APPOINTING.search(s) and any(company_role(s, m, own or set())
                                        for m in role_re.finditer(s)):  # fmt: skip
            found = found or "appointment_filed"
    return found


def load(path: Path = DATA) -> list[dict]:
    """The reviewed CSV's rows (the seed of the leadership_withheld table)."""
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def _confirmed_day(ov: dict) -> str:
    """A hand-confirmed line's confirmed_by date ("QA 2026-12-23" -> "2026-12-23"), or ""."""
    return ((ov.get("confirmed_by") or "").split() or [""])[-1]


def withheld(db, cik: str, role: str, owner_cik: str, last_titled: str) -> dict | None:
    """The withhold for a slot, read from the leadership_withheld table on each request (so every
    worker sees the nightly replace at once), while the person's last titled form (ISO date) is on
    or before the date it was decided after: a newer titled Form 3/4/5 lifts it."""
    from app.db.models import LeadershipWithheld
    from app.services.leadership import slot_overrides

    row = db.get(LeadershipWithheld, (cik, role, owner_cik))
    ov = slot_overrides().get((cik, role)) or {}
    meant = ov.get("owner_cik") if ov.get("action") == "withhold" else None
    if row is None and meant and meant != owner_cik \
            and last_titled <= _confirmed_day(ov):  # fmt: skip
        # F-094 (QA and PM, 23 Dec): the leaver's exit form made the slot fall back to an older
        # holder with no form since the line was confirmed: not a new holder, still withheld
        row = db.get(LeadershipWithheld, (cik, role, meant))
    if row is None:
        return None
    if last_titled > row.after.isoformat() and meant != row.owner_cik:
        # F-094: the person a hand-confirmed line names stays withheld whatever they file later
        # (a leaver's routine Form 4); only another person's newer form, or the line's removal,
        # lifts it
        return None
    return {"reason": row.reason, "filing_date": row.filing_date.isoformat(),
            "source_url": row.source_url}  # fmt: skip


# ---- building and the nightly refresh (F-038, PM 23 Dec) -------------------------------------

REFRESHED = "leadership_withheld.refreshed_on"  # the UTC day the poller last ran it
LAST_DAY = "leadership_withheld.data_through"  # the day the table's rows were last built to
HISTORY = "leadership_withheld.no_text_history"  # the last 7 applied runs' new 8-Ks, no-text counts
THRESHOLD = "leadership_withheld.no_text_threshold"  # {"share": 0.10, "min": 3}
SEED_DATA_DATE = "2026-12-07"  # the reviewed CSV read the 8-Ks filed to this day (census C1)
DEFAULT_THRESHOLD = {"share": 0.10, "min": 3}


MIN_TEXT = 60  # characters: a blank or a fragment (" of Form 8-K. ") is not a held text (F-077)


# the item only points elsewhere ("The information in Item 8.01 of this report relating to the
# termination of ... is incorporated by reference"): not the item's own text (hand-read, Ontrak)
_ONLY_XREF = re.compile(r"^\W*(?:departure of directors[^.]*\.)?\s*(?:the\s+)?information\s+"
                        r"(?:set\s+forth\s+)?(?:in|under)\s+item\s+\d\.\d\d\b.{0,300}?"
                        r"incorporated\s+(?:herein\s+)?by\s+reference", re.I | re.S)  # fmt: skip


def usable(t: str | None) -> bool:
    if not t or len(" ".join(t.split())) < MIN_TEXT:
        return False
    flat = " ".join(t.split())
    from app.services.announcements import title_only

    # F-091: the item's title alone (a bare heading, or an index line's) is not its text
    return not (len(flat) < 600 and (_ONLY_XREF.search(flat) or title_only(flat)))


def text_of(db, cik: str, acc: str, docs: str | None = None) -> str | None:
    """An 8-K's item 5.02 text: filing_sections, then leadership_8k_text, then (a local build only)
    a folder of fetched documents. None when no source has it: counted, never guessed."""
    import html
    import os

    from sqlalchemy import select

    from app.db.models import FilingSection, Leadership8kText
    from app.services.announcements import item_text

    t = db.scalar(select(FilingSection.text).where(
        FilingSection.accession_number == acc, FilingSection.item == "5.02",
        FilingSection.status == "ok"))  # fmt: skip
    if usable(t):
        return t
    t = db.scalar(select(Leadership8kText.text).where(
        Leadership8kText.accession_number == acc, Leadership8kText.item == "5.02"))  # fmt: skip
    if usable(t):
        return t
    if docs:
        path = os.path.join(docs, f"{cik}_{acc}.html")
        if os.path.exists(path):
            raw = open(path, errors="ignore").read()
            raw = re.sub(r"(?is)<(script|style).*?</\1>", " ", raw)
            t = item_text(html.unescape(re.sub(r"<[^>]+>", " ", raw)), "5.02")
            return t if usable(t) else None
    return None


def build_rows(db, today: date, docs: str | None = None,
               since: str = "2024-12-17") -> tuple[list[dict], dict]:  # fmt: skip
    """The frozen builder's rule over current data: (rows, stats). Reads only."""
    from sqlalchemy import select

    from app.db.models import Filing, InsiderFiling
    from app.services import insiders, leadership
    from app.services.leadership import slot_overrides
    from app.services.sec_client import filing_index_url

    issuers = select(InsiderFiling.issuer_cik).distinct().where(
        InsiderFiling.filing_date >= date.fromisoformat(since))  # fmt: skip
    ciks = list(db.scalars(issuers.order_by(InsiderFiling.issuer_cik)))
    rows, stats = [], {"companies": len(ciks), "slots": 0, "withheld": 0, "8-Ks": 0, "no text": 0}
    seen: dict[str, tuple[str, bool, str]] = {}  # accession -> (filed, has text, cik), each once
    for cik in ciks:
        rif = leadership.roles_in_force(db, cik)
        display = {o["owner_cik"]: o["name"] for o in insiders.roles(db, cik)}
        own = leadership.own_words(db, cik)
        for role in leadership.ROLES:
            slot = leadership._pick(cik, rif, display, role, own)
            if not slot:
                continue
            stats["slots"] += 1
            owner = next((o for o, e in rif.items() for r in e["rows"]
                          if filing_index_url(cik, r.accession_number) == slot["source_url"]),
                         None)  # fmt: skip
            if owner is None:
                continue
            unread = None  # the first later 8-K item 5.02 no source has a usable text of
            slot_day = date.fromisoformat(slot["filing_date"])
            gone = _not_standing(db, cik, owner, rif[owner]["name_as_filed"], slot_day, today) \
                if role == "chair" else None  # fmt: skip
            if gone:  # F-089: did not stand for re-election; the annual meeting has passed
                acc, filed = gone
                rows.append({"cik": cik, "role": role, "owner_cik": owner,
                             "reason": "departure_filed", "after": slot["filing_date"],
                             "filing_date": filed.isoformat(), "accession_number": acc,
                             "source_url": filing_index_url(cik, acc)})  # fmt: skip
                stats["withheld"] += 1
                stats["not_standing"] = stats.get("not_standing", 0) + 1
                continue
            ov = slot_overrides().get((cik, role)) or {}
            confirmed = (ov.get("confirmed_by") or "").split()[-1:] or [""]
            starts = ov.get("from") or ""  # a dated change: withheld from that day (PM, 23 Dec)
            # F-094 (PM, 23 Dec): a line names the person it withholds (owner_cik). That person's
            # own later forms (a leaver's routine Form 4) never cancel it; another person shown in
            # the slot does: the line is stale, the forms are served and the refresh reports it.
            # A line without owner_cik keeps the date rule: any form newer than confirmed_by
            # An older holder the slot falls back to (the leaver's exit form) has no form since
            # confirmed_by and is not a new holder: the line still applies (QA and PM, 23 Dec)
            meant = ov.get("owner_cik") or ""
            newer = slot["filing_date"] > confirmed[0]
            if ov.get("action") == "withhold" and (owner != meant and newer if meant else newer):
                stats.setdefault("override_stale", []).append(f"{cik} {role}")
            elif ov.get("action") == "withhold" and starts and today.isoformat() < starts:
                stats.setdefault("override_pending", []).append(f"{cik} {role} from {starts}")
            elif ov.get("action") == "withhold":  # F-088: read by hand, announced before it
                acc = ov["accession"]
                filed = db.scalar(select(Filing.filing_date).where(
                    Filing.cik == cik, Filing.accession_number == acc)) or slot_day  # fmt: skip
                rows.append({"cik": cik, "role": role, "owner_cik": owner,
                             "reason": ov["withheld_reason"], "after": slot["filing_date"],
                             "filing_date": filed.isoformat(), "accession_number": acc,
                             "source_url": filing_index_url(cik, acc)})  # fmt: skip
                stats["withheld"] += 1
                stats["override"] = stats.get("override", 0) + 1
                continue
            for acc, filed in db.execute(select(Filing.accession_number, Filing.filing_date).where(
                Filing.cik == cik, Filing.form_type.in_(("8-K", "8-K/A")),
                Filing.items.like("%5.02%"),
                Filing.filing_date > date.fromisoformat(slot["filing_date"]),
                Filing.filing_date <= today,
            ).order_by(Filing.filing_date, Filing.accession_number)):  # fmt: skip
                stats["8-Ks"] += 1
                t = text_of(db, cik, acc, docs)
                seen[acc] = (filed.isoformat(), bool(t), cik)
                if not t:
                    stats["no text"] += 1
                # read by a person: no change to this slot (F-109: with or without a text)
                if leadership.no_change(acc, role, owner):
                    continue
                if not t:
                    unread = unread or (acc, filed)
                    continue
                why = reason(t, rif[owner]["name_as_filed"], role, today, own)
                if why:
                    rows.append({"cik": cik, "role": role, "owner_cik": owner, "reason": why,
                                 "after": slot["filing_date"], "filing_date": filed.isoformat(),
                                 "accession_number": acc,
                                 "source_url": filing_index_url(cik, acc)})  # fmt: skip
                    stats["withheld"] += 1
                    break
            else:
                if unread:  # F-078 (PM, 23 Dec): fail closed, never shown past an unread 8-K
                    acc, filed = unread
                    rows.append({"cik": cik, "role": role, "owner_cik": owner,
                                 "reason": "filing_unread", "after": slot["filing_date"],
                                 "filing_date": filed.isoformat(), "accession_number": acc,
                                 "source_url": filing_index_url(cik, acc)})  # fmt: skip
                    stats["unread"] = stats.get("unread", 0) + 1
    rows.sort(key=lambda r: (r["cik"], r["role"]))
    stats["blocked"] = []  # F-078 replaced keeping a company's rows with withholding the slot
    stats["examined"] = seen
    return rows, stats


def departure_after(
    db, cik: str, name_as_filed: str, role: str, last_titled: str, today: date, own: set[str]
) -> dict | None:
    """F-086 (PM, 23 Dec): the slots' own departure detection for one person: the first 8-K item
    5.02 filed after their last Form 3/4/5 naming the role (by `today`) whose text reports them
    leaving it (reason() gives departure_filed; an effective date still ahead does not count)."""
    from sqlalchemy import select

    from app.db.models import Filing
    from app.services.sec_client import filing_index_url

    for acc, filed in db.execute(select(Filing.accession_number, Filing.filing_date).where(
        Filing.cik == cik, Filing.form_type.in_(("8-K", "8-K/A")), Filing.items.like("%5.02%"),
        Filing.filing_date > date.fromisoformat(last_titled), Filing.filing_date <= today,
    ).order_by(Filing.filing_date, Filing.accession_number)):  # fmt: skip
        t = text_of(db, cik, acc)
        if t and reason(t, name_as_filed, role, today, own) == "departure_filed":
            return {"reason": "departure_filed", "filing_date": filed.isoformat(),
                    "source_url": filing_index_url(cik, acc)}  # fmt: skip
    return None


def _not_standing(db, cik: str, owner: str, name_as_filed: str, slot_day: date, today: date):
    """F-089 (PM, 23 Dec; blank-only): the chair did not stand for re-election, by R3's own reading
    (filed_ends._r3): an 8-K item 5.02 not_standing_for_reelection event naming them, and the
    annual meeting a later annual 5.07 reports (within 15 months; in the year the 5.02 names; a
    special meeting never counts; the 5.07 not naming them) held after the slot's evidence and by
    today: (5.02 accession, filed), or None. A board seat only: never a CEO or CFO slot."""
    from sqlalchemy import select

    from app.db.models import Filing, FilingSection, OfficerChange
    from app.services import filed_ends

    changes = list(db.scalars(select(OfficerChange).where(
        OfficerChange.cik == cik,
        OfficerChange.change_type == "not_standing_for_reelection")))  # fmt: skip
    if not changes:
        return None
    votes = db.execute(select(FilingSection.accession_number, FilingSection.text).where(
        FilingSection.cik == cik, FilingSection.item == "5.07",
        FilingSection.status == "ok")).all()  # fmt: skip
    dates = dict(db.execute(select(Filing.accession_number, Filing.filing_date).where(
        Filing.accession_number.in_([v[0] for v in votes]))).all()) if votes else {}  # fmt: skip
    meetings = sorted((dates[a], a, t) for a, t in votes if a in dates)
    for c in sorted(changes, key=lambda c: c.filing_date or date.min, reverse=True):
        if c.filing_date is None:
            continue
        for end in filed_ends._r3(c, {owner: name_as_filed}, meetings, ("is_director",),
                                  "not_standing"):  # fmt: skip
            if end.owner == owner and slot_day < end.stated <= today:
                return c.accession_number, c.filing_date
    return None


def builder_sha() -> str:
    import hashlib

    return hashlib.sha256(Path(__file__).read_bytes()).hexdigest()[:16]


def _row(r: dict, now, sha: str):
    from app.db.models import LeadershipWithheld

    return LeadershipWithheld(
        cik=r["cik"], role=r["role"], owner_cik=r["owner_cik"], reason=r["reason"],
        after=date.fromisoformat(r["after"]), filing_date=date.fromisoformat(r["filing_date"]),
        accession_number=r["accession_number"], source_url=r["source_url"], built_at=now,
        builder_sha=sha)  # fmt: skip


def replace_rows(db, rows: list[dict], now, keep: set[str] | frozenset = frozenset()) -> None:
    """Every company's rows replaced in one transaction (the caller commits), except the companies
    in `keep`, whose rows stay exactly as they are."""
    from sqlalchemy import delete

    from app.db.models import LeadershipWithheld

    sha = builder_sha()
    stmt = delete(LeadershipWithheld)
    if keep:
        stmt = stmt.where(LeadershipWithheld.cik.not_in(sorted(keep)))
    db.execute(stmt)
    for r in rows:
        if r["cik"] not in keep:
            db.add(_row(r, now, sha))


def _state(db, name: str, default):
    import json

    from app.db.models import JobState

    row = db.get(JobState, name)
    return json.loads(row.value) if row is not None and row.value else default


def _set_state(db, name: str, value, now) -> None:
    import json

    from app.db.models import JobState

    db.merge(JobState(name=name, value=json.dumps(value), updated_at=now))


def seed(db, now, through: str = SEED_DATA_DATE) -> int:
    """Load the reviewed CSV into the table; its data date starts the nightly refresh's count of
    new 8-Ks. The threshold is left as it is (set_threshold changes it alone)."""
    rows = load()
    replace_rows(db, rows, now)
    _set_state(db, LAST_DAY, through, now)
    _set_state(db, HISTORY, [], now)
    return len(rows)


def set_threshold(db, now, share: float | None = None, minimum: int | None = None) -> dict:
    """Change the refusal threshold alone, without touching the rows (QA, 23 Dec)."""
    cur = {**DEFAULT_THRESHOLD, **_state(db, THRESHOLD, {})}
    if share is not None:
        cur["share"] = float(share)
    if minimum is not None:
        cur["min"] = int(minimum)
    _set_state(db, THRESHOLD, cur, now)
    return cur


def classify_drops(db, old: list, new: list[dict], today: date) -> tuple[list, list[dict]]:
    """Each row in the table that the new build leaves out: (unexplained keys, explained drops).
    A drop is explained by a newer titled form for the slot (newer_form), by its 8-K text no longer
    giving the reason (text_no_longer_gives_reason), and since F-114 (PM, 23 Dec) by the same slot
    still withheld under another holder (still_withheld: F-087 put the holder in a deputy's place)
    or by the slot now blank, which is fail-closed: nothing is shown that the row withheld
    (blank_empty_line, blank_not_a_person, blank_roles_ended, blank_no_titled_holder), or by a
    read_no_change line on the row's own 8-K for this slot and person (read_no_change_line: QA's
    F-109 lines lift such a slot by hand). Anything else is unexplained: the slot shows someone
    with no newer form and the text gives the reason."""
    from app.services import insiders, leadership

    keep = {(r["cik"], r["role"], r["owner_cik"]) for r in new}
    still = {(r["cik"], r["role"]): r["owner_cik"] for r in new}
    unexplained, explained, cache = [], [], {}
    for row in old:
        key = (row.cik, row.role, row.owner_cik)
        if key in keep:
            continue
        item = {"cik": row.cik, "role": row.role, "owner_cik": row.owner_cik,
                "reason": row.reason, "accession_number": row.accession_number}  # fmt: skip
        if (row.cik, row.role) in still:
            explained.append({**item, "why": "still_withheld",
                              "now_owner_cik": still[(row.cik, row.role)]})  # fmt: skip
            continue
        if row.cik not in cache:
            rif = leadership.roles_in_force(db, row.cik)
            display = {o["owner_cik"]: o["name"] for o in insiders.roles(db, row.cik)}
            cache[row.cik] = (rif, display, leadership.own_words(db, row.cik))
        rif, display, own = cache[row.cik]
        slot = leadership._pick(row.cik, rif, display, row.role, own)
        if slot is None:
            explained.append({**item, "why": _blank_cause(row, rif)})
            continue
        if slot["filing_date"] > row.after.isoformat():
            explained.append({**item, "why": "newer_form", "shown": slot["name"]})
            continue
        if leadership.no_change(row.accession_number, row.role, row.owner_cik):
            # F-114/F-109: a person read the row's own 8-K and found no change for this slot
            explained.append({**item, "why": "read_no_change_line", "shown": slot["name"]})
            continue
        t = text_of(db, row.cik, row.accession_number)
        name = rif.get(row.owner_cik, {}).get("name_as_filed", "")
        if t and name and reason(t, name, row.role, today, own):
            unexplained.append(key)
        else:
            explained.append({**item, "why": "text_no_longer_gives_reason", "shown": slot["name"]})
    return unexplained, explained


def _blank_cause(row, rif: dict) -> str:
    """Why a slot that had a row is blank now (F-114): an empty line, the row's person no longer
    a person by name (F-110), their roles no longer in force, or no titled holder (F-087)."""
    from app.services import leadership

    if (leadership.slot_overrides().get((row.cik, row.role)) or {}).get("action") == "empty":
        return "blank_empty_line"
    entry = rif.get(row.owner_cik)
    if entry and leadership.not_a_person(entry["name_as_filed"]):
        return "blank_not_a_person"
    if not entry or not any(r["in_force"] for r in entry["roles"]):
        return "blank_roles_ended"
    return "blank_no_titled_holder"


def unexplained_drops(db, old: list, new: list[dict], today: date) -> list:
    """Rows the new build would drop with no reason (classify_drops)."""
    return classify_drops(db, old, new, today)[0]


def refresh(db, now, today: date | None = None) -> dict:
    """The nightly refresh (F-038; QA and PM, 23 Dec), company by company:

    - a slot with a later 8-K item 5.02 that no source has a usable text of is withheld as
      filing_unread (F-078, PM 23 Dec: fail closed), counted and logged; every company gets the
      builder's rows;
    - the whole run is refused, every row kept, only when a row's 8-K text that existed is gone,
      when a row would drop with no reason, or when the new 8-Ks (filed after the last applied
      run's data day) lacking text are at least the threshold's minimum and their share is above
      the threshold (10%) or above twice the share over the last 7 applied runs."""
    from sqlalchemy import select

    from app.db.models import LeadershipWithheld

    today = today or now.date()
    rows, stats = build_rows(db, today)
    blocked = set(stats.pop("blocked"))
    examined = stats.pop("examined")
    old = list(db.scalars(select(LeadershipWithheld)))
    since = _state(db, LAST_DAY, SEED_DATA_DATE)
    dropped = given_up(db)  # F-070: unreadable after GIVE_UP_AFTER days, counted apart
    new = [has for acc, (filed, has, _) in examined.items() if filed > since
           and acc not in dropped]  # fmt: skip
    new_unreadable = sum(1 for acc, (filed, has, _) in examined.items() if filed > since
                         and acc in dropped and not has)  # fmt: skip
    new_no_text = sum(1 for has in new if not has)
    share = new_no_text / len(new) if new else 0.0
    hist = _state(db, HISTORY, [])
    h_new, h_none = sum(h["new"] for h in hist), sum(h["no_text"] for h in hist)
    trailing = h_none / h_new if h_new else None
    th = {**DEFAULT_THRESHOLD, **_state(db, THRESHOLD, {})}
    out = {**stats, "before": len(old), "kept_companies": len(blocked),
           "kept": sorted(blocked)[:50], "new_8ks": len(new), "new_no_text": new_no_text,
           "new_unreadable": new_unreadable,
           "share": round(share, 4), "trailing_share": trailing, "threshold": th,
           "since": since, "applied": False}  # fmt: skip
    # rows built from an 8-K's text only: a hand-confirmed `withhold` line's 8-K may hold only a
    # pointer to another item (Ontrak's) or no held text at all; it was read by a person
    from app.services.leadership import slot_overrides

    by_hand = {k for k, v in slot_overrides().items() if v.get("action") == "withhold"}
    gone = [(r.cik, r.role, r.owner_cik) for r in old if r.reason != "filing_unread"
            and (r.cik, r.role) not in by_hand
            and text_of(db, r.cik, r.accession_number) is None]  # fmt: skip
    if gone:
        return {**out, "refused": f"{len(gone)} rows' 8-K text is gone",
                "unexplained": [list(g) for g in gone[:20]]}  # fmt: skip
    if new_no_text >= th["min"] and (
            share > th["share"] or (trailing and share > 2 * trailing)):  # fmt: skip
        why = (f"no text for {new_no_text} of {len(new)} new 8-Ks (share {share:.0%}; "
               f"threshold {th['share']:.0%}, trailing {trailing})")  # fmt: skip
        return {**out, "refused": why}
    drops, explained = classify_drops(db, [r for r in old if r.cik not in blocked], rows, today)
    out["explained_drops"] = explained  # F-114: each with its reason, read before a real run
    if drops:
        return {**out, "refused": f"{len(drops)} rows would drop with no reason",
                "unexplained": [list(d) for d in drops]}  # fmt: skip
    replace_rows(db, rows, now, keep=blocked)
    _set_state(db, HISTORY, (hist + [{"day": today.isoformat(), "new": len(new),
                                      "no_text": new_no_text}])[-7:], now)  # fmt: skip
    _set_state(db, LAST_DAY, today.isoformat(), now)
    after = sum(r["cik"] not in blocked for r in rows) + sum(r.cik in blocked for r in old)
    return {**out, "applied": True, "after": after}


FETCH_CAP = 300  # SEC reads a night at most (about 200 new 8-K 5.02s a day)
UNREADABLE = "leadership_withheld.unreadable"  # accession -> [tries, last UTC day] (F-070)
GIVE_UP_AFTER = 3  # an 8-K whose 5.02 text could not be read this many days is left alone


def unreadable(db) -> dict:
    """The 8-Ks read but without an item 5.02 text, with how many days they were tried."""
    return _state(db, UNREADABLE, {})


def given_up(db) -> set[str]:
    return {a for a, (tries, _) in unreadable(db).items() if tries >= GIVE_UP_AFTER}


def fetch_missing_texts(db, sec, today: date, cap: int = FETCH_CAP) -> dict:
    """F-061 (QA, 23 Dec): read the item 5.02 text of each 8-K the builder would examine that no
    source has (the days between the dump and go-live, and any 8-K current8k missed), from the
    filing's full submission text, rules only (no model), into leadership_8k_text. One serial
    reader, `cap` reads at most; stops on SEC's halt or a 403 and keeps what it read.

    F-069 (QA, 23 Dec): each text is saved as it is read, in its own commit, and a text another
    run stored meanwhile is skipped, never a duplicate key that loses the run's work. F-070: an 8-K
    read without an item 5.02 text is tried once a day and left alone after GIVE_UP_AFTER days
    (counted as `unreadable`, out of `missing`)."""
    import html

    from sqlalchemy import select
    from sqlalchemy.exc import IntegrityError

    from app.db.models import Filing, Leadership8kText
    from app.services.announcements import item_text
    from app.services.sec_client import SecClientError, SecHalted, SecNotFound

    _, stats = build_rows(db, today)
    tried = unreadable(db)
    day = today.isoformat()
    lacking = sorted((cik, acc) for acc, (_, has, cik) in stats["examined"].items() if not has)
    gave_up = {a for _, a in lacking if tried.get(a, [0, ""])[0] >= GIVE_UP_AFTER}
    todo = [(c, a) for c, a in lacking if a not in gave_up and tried.get(a, [0, ""])[1] != day]
    out = {"missing": len(lacking) - len(gave_up), "unreadable": len(gave_up), "read": 0,
           "added": 0, "replaced": 0, "already": 0, "raced": 0, "no_item_text": 0,
           "not_found": 0, "too_large": 0, "stopped": None}  # fmt: skip
    now = datetime.now(UTC)
    for cik, acc in todo[:cap]:
        held = db.get(Leadership8kText, (acc, "5.02"))
        if held is not None and usable(held.text):  # another run stored a usable text
            out["already"] += 1
            continue
        # the 8-K's own document when the filing names it (an 8-K's full submission text can carry
        # exhibits past the client's size limit), else the full submission text
        doc = db.scalar(select(Filing.primary_document).where(Filing.accession_number == acc))
        base = f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/{acc.replace('-', '')}/"
        url = base + (doc if doc else f"{acc}.txt")
        try:
            raw = sec.get_text(url, store=False).data
        except SecNotFound:
            out["read"] += 1
            out["not_found"] += 1
            _tried(db, tried, acc, day, now)
            continue
        except SecHalted as exc:
            out["stopped"] = f"halted: {str(exc)[:120]}"
            break
        except Exception as exc:  # noqa: BLE001 - a 403 or an outage: stop, keep what was read
            if isinstance(exc, SecClientError) and "size limit" in str(exc):
                out["read"] += 1  # too large to read: unreadable, not a reason to stop (23 Dec)
                out["too_large"] += 1
                _tried(db, tried, acc, day, now)
                continue
            if getattr(exc, "status_code", None) == 403:
                out["stopped"] = "403"
                break
            out["stopped"] = f"error: {str(exc)[:120]}"
            break
        out["read"] += 1
        raw = re.sub(r"(?is)<(script|style).*?</\1>", " ", raw or "")
        t = item_text(html.unescape(re.sub(r"<[^>]+>", " ", raw)), "5.02")
        if not usable(t):
            out["no_item_text"] += 1
            _tried(db, tried, acc, day, now)
            continue
        if held is not None:  # a blank or fragment stored before F-077: replaced
            held.text, held.source, held.fetched_at = t, "refresh-read", now
        else:
            db.add(Leadership8kText(accession_number=acc, item="5.02", cik=cik, text=t,
                                    source="refresh-read", fetched_at=now))  # fmt: skip
        try:
            db.commit()  # each text kept as soon as it is read
            out["replaced" if held is not None else "added"] += 1
        except IntegrityError:  # stored by a run alongside since the check: keep theirs
            db.rollback()
            out["raced"] += 1  # read, but the other run's text is kept
    db.commit()
    return out


def _tried(db, tried: dict, acc: str, day: str, now) -> None:
    """Count one more try for `acc`, merged into the record as stored now (a run alongside may have
    written other accessions since this run read it; production runs one scheduler)."""
    db.expire_all()
    current = unreadable(db)
    tries = max(current.get(acc, [0, ""])[0], tried.get(acc, [0, ""])[0]) + 1
    current[acc] = [tries, day]
    tried.clear()
    tried.update(current)
    _set_state(db, UNREADABLE, current, now)
    db.commit()


def maybe_refresh(db, now, settings=None) -> dict | None:
    """Once a UTC day, from the poller: refresh, commit when applied, roll back when refused (the
    refusal logged at ERROR for the operator alert); companies kept for want of a text are logged
    at WARNING."""
    import logging

    from app.db.models import JobState

    log = logging.getLogger("app.leadership")
    state = db.get(JobState, REFRESHED)
    if state is not None and state.value == now.date().isoformat():
        return None
    fetched = None
    if settings is not None and settings.leadership_text_fetch_enabled:  # F-061
        from app.services.sec_client import SecClient

        sec = SecClient(settings)
        try:
            fetched = fetch_missing_texts(db, sec, now.date())
        finally:
            sec.close()
        if fetched["stopped"]:
            log.warning("leadership_withheld text fetch stopped: %s", fetched["stopped"])
    out = refresh(db, now)
    out["fetched"] = fetched
    if out["applied"]:
        db.commit()
        if out.get("override_stale"):
            log.warning("leadership slot overrides contradicted by a newer Form 3/4/5 (review the "
                        "line): %s", ", ".join(out["override_stale"]))  # fmt: skip
        if out.get("unread"):
            log.warning("leadership_withheld refresh withheld %d slots as filing_unread: a later "
                        "8-K item 5.02 could not be read", out["unread"])  # fmt: skip
    else:
        db.rollback()
        log.error("leadership_withheld refresh refused: %s", out.get("refused"))
    state = db.get(JobState, REFRESHED) or JobState(name=REFRESHED, value="")
    state.value, state.updated_at = now.date().isoformat(), now
    db.merge(state)
    db.commit()
    return out
