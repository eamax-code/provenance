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
from datetime import date, datetime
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


def load(path: Path = DATA) -> dict[tuple[str, str, str], dict]:
    """(cik, role, owner_cik) -> the row; missing file: nothing withheld."""
    if not path.exists():
        return {}
    with open(path, newline="", encoding="utf-8") as fh:
        return {(r["cik"], r["role"], r["owner_cik"]): r for r in csv.DictReader(fh)}


_CACHE: dict = {}


def withheld(cik: str, role: str, owner_cik: str, last_titled: str) -> dict | None:
    """The withhold for a slot, while the person's last titled form (ISO date) is on or before the
    date it was decided after: a newer titled Form 3/4/5 lifts it."""
    if "rows" not in _CACHE:
        _CACHE["rows"] = load()
    row = _CACHE["rows"].get((cik, role, owner_cik))
    if not row or last_titled > row["after"]:
        return None
    return {"reason": row["reason"], "filing_date": row["filing_date"],
            "source_url": row["source_url"]}  # fmt: skip
