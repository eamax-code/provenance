"""NP-5: nonprofit name search that puts the obvious organization first (docs/contracts/
nonprofits.md, "Search ranking").

Candidates: every query word of 3 letters or more is contained in the folded name (legal name
and operating name; accents folded, punctuation spaced, apostrophes dropped), on a trigram index
(ix_nonprofits_name_trgm). Ranked in Python:
  tier 0  the whole query is the name (a leading "the" and legal forms such as Inc aside; each
          half of a bilingual "English / French" name counts, and so does the operating name)
  tier 1  every query word starts a word of the name
  tier 2  every query word is contained in the name
then active before not in the current IRS file before revoked (Canadian charities count as
active), then size (IRS master file revenue or income, CRA total revenue, as filed), then name.
"""

from __future__ import annotations

import json

from sqlalchemy import and_, func, literal_column, or_, select
from sqlalchemy.orm import Session

from app.db.models import Nonprofit, NonprofitFinancial

# accent folding and punctuation as spaces, the same in SQL (the index expression) and Python;
# characters past the end of FOLD_TO are removed (apostrophes)
FOLD_FROM = ("ÀÁÂÃÄÅÇÈÉÊËÌÍÎÏÑÒÓÔÕÖÙÚÛÜÝàáâãäåçèéêëìíîïñòóôõöùúûüýÿ-/,.()" + "'’")
FOLD_TO = "AAAAAACEEEEIIIINOOOOOUUUUYaaaaaaceeeeiiiinooooouuuuyy      "
NAME_SQL = (f"lower(translate(coalesce(legal_name, '') || ' ' || coalesce(operating_name, '') || "
            f"' ' || coalesce(alt_names, ''), '{FOLD_FROM.replace(chr(39), chr(39) * 2)}', "
            f"'{FOLD_TO}'))")  # fmt: skip
_TABLE = str.maketrans(FOLD_FROM[: len(FOLD_TO)], FOLD_TO, FOLD_FROM[len(FOLD_TO):])
LEGAL_FORMS = {"inc", "incorporated", "corp", "corporation", "ltd", "limited", "org", "co", "the",
               "llc", "foundation inc"}  # fmt: skip
CANDIDATES = 1500
CA_CANDIDATES = 300
STATUS_RANK = {"active": 0, "unknown": 1, "revoked": 2}


def fold(value: str | None) -> str:
    return " ".join((value or "").translate(_TABLE).lower().split())


# NP-5c (PM 7 Dec): words a name may lack and still match; they count only to break ties. "&"
# and "and" are one word
OPTIONAL = {"the", "of", "and", "de", "du", "la", "le", "des", "et", "a", "an", "for"}


def words_of(value: str | None) -> list[str]:
    """The folded words, "&" read as "and"."""
    return ["and" if w == "&" else w for w in fold((value or "").replace("&", " & ")).split()]


def content(words: list[str]) -> list[str]:
    """The words a name must have: all but the optional ones (all, if that leaves none)."""
    return [w for w in words if w not in OPTIONAL] or words


def _core(words: list[str]) -> list[str]:
    words = [w for w in words if w not in OPTIONAL]
    while words and words[-1] in LEGAL_FORMS:
        words = words[:-1]
    return words


def other_names(np: Nonprofit) -> list[dict]:
    """NP-5c: fuller names other IRS files give a cut master-file name, as each names it."""
    return json.loads(np.alt_names) if np.alt_names else []


def _alternatives(np: Nonprofit) -> list[list[str]]:
    """The name's readings: the legal name, each half of a bilingual one, the operating name,
    and the fuller names of a cut master-file name."""
    out = []
    for name in (np.legal_name, np.operating_name, *[a["name"] for a in other_names(np)]):
        if not name:
            continue
        out.append(words_of(name))
        # a bilingual CRA name, "English / French" (spaced slash): each half is a full name. An
        # unspaced slash ("CENTRAIDE/UNITED WAY ...") is one name, and " - " usually joins a
        # name and a branch ("THE SALVATION ARMY - ... CORPS"), so neither splits
        if " / " in name:
            out += [words_of(part) for part in name.split(" / ") if part.strip()]
    return out


def tier(np: Nonprofit, words: list[str]) -> int:
    core_q = _core(list(words))
    need = content(words)
    best = 3
    for alt in _alternatives(np):
        if core_q and _core(list(alt)) == core_q:
            return 0
        if all(any(w.startswith(q) for w in alt) for q in need):
            best = min(best, 1)
        elif all(q in " ".join(alt) for q in need):
            best = min(best, 2)
    return best if best < 3 else 2  # matched across the legal and operating names together


def optional_missing(np: Nonprofit, words: list[str]) -> int:
    """How many of the query's optional words the name lacks (a tie-break only)."""
    names = " ".join(" ".join(a) for a in _alternatives(np)).split()
    return sum(1 for w in words if w in OPTIONAL and w not in names)


def _status_rank(np: Nonprofit) -> int:
    return 0 if np.country == "CA" else STATUS_RANK.get(np.status or "unknown", 1)


# words so common in nonprofit names that a trigram scan for them costs more than it narrows;
# the database filters on the other words, and Python checks every word
COMMON = {"foundation", "association", "society", "international", "national", "american",
          "america", "community", "church", "council", "center", "centre", "club", "fund",
          "trust", "services", "service", "inc", "the", "and", "for", "of", "united", "county",
          "school", "parent", "teacher", "organization", "incorporated", "canada", "canadian",
          "fondation", "des", "les", "pour"}  # fmt: skip


def candidates(db: Session, q: str, filters: list) -> list[Nonprofit]:
    """Rows whose folded name contains the query's distinctive words, the active and larger
    first (capped), plus Canadian charities by name (their size is ranked in Python)."""
    words = content(words_of(q))
    long = [w for w in words if len(w) >= 3] or words or [fold(q)]
    rare = [w for w in long if w not in COMMON] or long
    name = literal_column(NAME_SQL)
    # a short distinctive word is matched at a word start ("ford" is inside 44,000 names, Stanford
    # and Bradford among them); a longer one anywhere
    def has(w):
        if len(w) <= 4:
            return or_(name.op("LIKE")(f"{w}%"), name.op("LIKE")(f"% {w}%"))
        return name.op("LIKE")(f"%{w}%")

    # the common words are checked on those rows only: strpos(), which the trigram index cannot
    # use, so Postgres filters with it instead of scanning the index for "foundation"
    common = [func.strpos(name, w) > 0 for w in long if w not in rare]
    cond = and_(*[has(w) for w in rare], *common, *filters)
    us_size = func.coalesce(Nonprofit.bmf_revenue_amt, Nonprofit.bmf_income_amt, 0)
    order = (
        func.coalesce(Nonprofit.status, "unknown") != "active",
        Nonprofit.status == "revoked",
        us_size.desc(),
        Nonprofit.legal_name,
    )
    rows = {n.np_key: n for n in db.scalars(select(Nonprofit).where(cond).order_by(*order)
                                           .limit(CANDIDATES))}  # fmt: skip
    for n in db.scalars(select(Nonprofit).where(cond, Nonprofit.country == "CA")
                        .order_by(Nonprofit.legal_name).limit(CA_CANDIDATES)):  # fmt: skip
        rows.setdefault(n.np_key, n)
    return [n for n in rows.values()
            if all(w in " ".join(words_of(" ".join([n.legal_name, n.operating_name or "",
                                                    *[a["name"] for a in other_names(n)]])))
                   for w in words)]  # fmt: skip


def ca_revenue(db: Session, keys: list[str]) -> dict[str, float]:
    """Each Canadian charity's latest total revenue (T3010 line 4700, or derived), as filed."""
    if not keys:
        return {}
    f = NonprofitFinancial
    latest = (select(f.np_key, func.max(f.period_end).label("pe"))
              .where(f.np_key.in_(keys), f.concept == "total_revenue").group_by(f.np_key)
              .subquery())  # fmt: skip
    rows = db.execute(select(f.np_key, f.value).join(
        latest, and_(f.np_key == latest.c.np_key, f.period_end == latest.c.pe))
        .where(f.concept == "total_revenue"))  # fmt: skip
    return {k: float(v) for k, v in rows if v is not None}


def ranked(db: Session, q: str, filters: list) -> list[Nonprofit]:
    words = words_of(q)
    if not words:
        return []
    rows = candidates(db, q, filters)
    sizes = ca_revenue(db, [n.np_key for n in rows if n.country == "CA"])

    def size(n: Nonprofit) -> float:
        if n.country == "CA":
            return sizes.get(n.np_key, 0.0)
        return float(n.bmf_revenue_amt or n.bmf_income_amt or 0)

    # a revoked organization drops one tier: an exact name the IRS revoked comes after active
    # organizations whose names start with the words (golden set: "american red cross")
    return sorted(rows, key=lambda n: (tier(n, words) + (_status_rank(n) == 2), _status_rank(n),
                                       -size(n), optional_missing(n, words), n.legal_name,
                                       n.np_key))  # fmt: skip


# NP-5c: when the strict search finds nothing
BMF_NAME_LEN = 70
CONNECTORS = {"of", "and", "for", "in", "at", "on", "to", "&", "de", "du", "des", "la", "le",
              "et", "a", "an", "by", "with"}  # fmt: skip
MATCH_NOTES = {
    "cut_name": "Matched on the start of a name the IRS master file cuts short: its words past "
                "the cut are not in the file.",
    "looser": "Looser match: some words ignored.",
}  # fmt: skip


def is_cut(name: str) -> bool:
    words = name.split()
    return bool(words) and (len(name) >= BMF_NAME_LEN - 1 or words[-1].lower() in CONNECTORS)


def cut_names(db: Session, q: str, filters: list) -> list[Nonprofit]:
    """A query that runs past a cut master-file name: the longest start of the query (two words
    at least) whose words all start words of a name that is cut, those names only."""
    words = words_of(q)
    for k in range(len(words) - 1, 1, -1):
        hits = [n for n in ranked(db, " ".join(words[:k]), filters)
                if n.country == "US" and is_cut(n.legal_name)
                and tier(n, words[:k]) <= 1]  # fmt: skip
        if hits:
            return hits
    return []


def looser(db: Session, q: str, filters: list) -> list[Nonprofit]:
    """The query without its other short words (the optional ones never had to match), when
    that leaves something different to search for."""
    words = content(words_of(q))
    kept = [w for w in words if len(w) > 3]
    if not kept or kept == words:
        return []
    return ranked(db, " ".join(kept), filters)


def search(db: Session, q: str, filters: list) -> tuple[list[Nonprofit], str]:
    """(hits, match): strict first; only when it finds nothing, cut names, then looser. Each
    kind is labelled and never mixed with another."""
    hits = ranked(db, q, filters)
    if hits:
        return hits, "strict"
    hits = cut_names(db, q, filters)
    if hits:
        return hits, "cut_name"
    hits = looser(db, q, filters)
    return hits, "looser" if hits else "strict"
