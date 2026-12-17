"""G-1g (PM, 13-14 Dec 2026): the classes of securities a company lists under Section 12(b), read
from its 10-K and 10-Q covers, as spans the graph serves (`issues` and `listed_on`).

The source: since 2019 the cover of a 10-K or 10-Q tags each 12(b) class in XBRL
(dei:Security12bTitle, with the TradingSymbol and SecurityExchangeName of the same context; a
multi-class filer tags each class on a class-of-stock dimension). They are read from the SEC's
Financial Statement and Notes data sets (`parse_zip`, `load`; scripts/load_cover_securities.py),
2021 onward.

The spans (`class_history`), read only from what was filed by the date asked (no look-ahead):
- A cover counts when it lists at least one 12(b) class; a cover with none ends nothing.
- A class starts at the first cover listing it: from_basis "first_loaded" on the company's first
  cover held (the class may be older), else "filing".
- It ends when two consecutive covers both omit it: `to` is the second omitting cover's filed
  date, to_basis "not_on_two_covers", ended_on null (an omission states no date). One omitted
  cover then listed again is no end (measured 14 Dec: 1.55% of spans have a one-cover gap,
  mostly a class left off one form type's cover).
- A Form 25 for the class ends it on its effective date, filed + 10 days (Rule 12d2-2(d)(1)),
  to_basis "filing", whichever end comes first. A Form 25 is matched to a class only by a symbol
  the class has had, or as the one open class agreeing with a one-class description
  (`match_form25`); unmatched, it keeps its own node as before.
- No 10-K or 10-Q (or amendment, 20-F, 40-F) for 15 months after the issuer's last one, its
  filing list known to that day: every open class and listing ends then, to_basis
  "fifteen_months_without_report", no citation (`_stale`).
- `last_listed` is the filed date of the last cover that listed the class.
- `listed_on` (the class to venue:<MIC>, G-1f, with the exchange as tagged, its MIC and the
  symbol): one span per exchange. A cover showing another exchange ends the old one there and
  starts the new one; a cover listing the class without an exchange is an omission (the
  two-cover rule).
- A class keeps one identity: its symbol with separators stripped (CP/40 and CP40 are one
  class), else its title; a cover that tags only the title takes the symbol an earlier cover gave
  that title, and a title-only class that a later cover gives a symbol carries on under it.
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from sqlalchemy import delete, insert
from sqlalchemy.orm import Session

from app.db.models import CoverSecurity
from app.services import form25
from app.services.sec_client import normalize_cik

TAGS = {"Security12bTitle": "title", "TradingSymbol": "symbol", "SecurityExchangeName": "exchange"}
STORED_FORMS = {"10-K", "10-Q", "10-K/A", "10-Q/A", "10-KT", "10-QT", "10-KT/A", "10-QT/A"}
SPAN_FORMS = {"10-K", "10-Q", "10-KT", "10-QT"}  # amendments restate part of a report: not read
# "N/A" is "n a" once punctuation is stripped (G-1g draw, 14 Dec: a cover's "N/A" became a class)
NONE = {"none", "n/a", "n a", "na", "not applicable", "-", "—", "–", ""}
F25_EFFECTIVE = timedelta(days=10)  # Rule 12d2-2(d)(1): effective 10 days after filing
NOT_ON_TWO_COVERS = "not_on_two_covers"
# PM, 14 Dec: an issuer that files no periodic report for 15 months has stopped (delisted,
# liquidated, deregistered): its classes and listings end on that day
STALE = "fifteen_months_without_report"
STALE_MONTHS = 15
# the periodic reports whose absence ends a class: 10-K and 10-Q and their amendments, and the
# annual reports of an issuer that moved to foreign-issuer forms (they only keep a class open)
REPORT_FORMS = {"10-K", "10-Q", "10-KT", "10-QT", "10-K/A", "10-Q/A", "10-KT/A", "10-QT/A",
                "20-F", "20-F/A", "40-F", "40-F/A"}  # fmt: skip
# dei:SecurityExchangeName as tagged -> the exchange's MIC (ISO 10383); unknown: null
EXCHANGE_MIC = {
    "NYSE": "XNYS", "NASDAQ": "XNAS", "NYSEAMER": "XASE", "NYSEARCA": "ARCX",
    "NYSENAT": "XCIS", "CHX": "XCHI", "NYSETX": "XCHI", "CBOEBZX": "BATS", "CBOE": "XCBO",
    "BX": "XBOS",
}  # fmt: skip


def _ymd(s: str | None) -> date | None:
    s = (s or "").strip()
    if len(s) < 8 or not s[:8].isdigit():
        return None
    try:
        return date(int(s[:4]), int(s[4:6]), int(s[6:8]))
    except ValueError:
        return None


def title_key(title: str | None) -> str:
    return " ".join(re.sub(r"[^\w\s]", " ", (title or "").lower()).split())


def symbol_key(symbol: str | None) -> str:
    """The symbol with separators and spaces stripped: CP/40, CP-40 and CP40 are one class."""
    return re.sub(r"[^A-Z0-9]", "", (symbol or "").upper())


def is_none(value: str | None) -> bool:
    return title_key(value) in NONE


def exchange_of(value: str | None) -> str | None:
    v = (value or "").strip()
    return None if is_none(v) else v


def parse_zip(path: str | Path) -> list[dict]:
    """The 12(b) classes each 10-K or 10-Q cover lists, one row per class (registrant rows only:
    a co-registrant's own classes are not the company's)."""
    source = "sec:fsn:" + Path(path).stem
    with zipfile.ZipFile(path) as z:

        def member(name: str) -> str:
            return next(n for n in z.namelist() if n.endswith(name))

        subs: dict[str, dict] = {}
        with z.open(member("sub.tsv")) as fh:
            text = io.TextIOWrapper(fh, encoding="utf-8", errors="replace", newline="")
            for r in csv.DictReader(text, delimiter="\t", quoting=csv.QUOTE_NONE):
                if (r.get("form") or "").upper() in STORED_FORMS:
                    subs[r["adsh"]] = r
        dims: dict[str, str] = {}
        with z.open(member("dim.tsv")) as fh:
            text = io.TextIOWrapper(fh, encoding="utf-8", errors="replace", newline="")
            text.readline()
            for line in text:
                f = line.rstrip("\n").split("\t")
                if len(f) >= 2:
                    dims[f[0]] = f[1]
        found: dict[tuple[str, str], dict] = {}
        with z.open(member("txt.tsv")) as fh:
            text = io.TextIOWrapper(fh, encoding="utf-8", errors="replace", newline="")
            header = text.readline().rstrip("\n").split("\t")
            col = {name: i for i, name in enumerate(header)}
            for line in text:
                parts = line.split("\t", 2)
                if len(parts) < 3 or parts[1] not in TAGS or parts[0] not in subs:
                    continue
                f = line.rstrip("\n").split("\t")
                if len(f) < len(header) or f[col["coreg"]]:
                    continue
                member = dims.get(f[col["dimh"]]) if f[col["dimn"]] != "0" else None
                g = found.setdefault((f[0], f[col["context"]]), {"member": member})
                g[TAGS[parts[1]]] = " ".join(f[col["value"]].split())
    _listings_axis(found)
    rows = []
    for (adsh, context), g in found.items():
        filed = _ymd(subs[adsh].get("filed"))
        if is_none(g.get("title")) or filed is None:
            continue
        rows.append({
            "accession_number": adsh, "context": context[:500],
            "cik": normalize_cik(subs[adsh]["cik"]), "form_type": subs[adsh]["form"].upper(),
            "filed_date": filed, "period_end": _ymd(subs[adsh].get("period")),
            "class_member": (g.get("member") or None) and g["member"][:500],
            "title": g["title"][:500], "symbol": (g.get("symbol") or None) and g["symbol"][:40],
            "exchange": (g.get("exchange") or None) and g["exchange"][:40], "source": source,
        })  # fmt: skip
    return rows


# dei:EntityListingsExchangeAxis as the data sets' dim.tsv names it: without "Axis"
# ("EntityListingsExchange=XNYS;", as "ClassOfStock=...")
LISTINGS_AXIS = "EntityListingsExchange="


def _segments(member: str | None) -> set[str]:
    return {x for x in (member or "").split(";") if x}


def _listings_axis(found: dict) -> None:
    """Exchanges a cover tags on dei:EntityListingsExchangeAxis in contexts without a title
    (Abbott's and P&G's 2021-22 covers; PM, 14 Dec), given to the classes they belong to, for each
    class without an exchange of its own:
    - an exchange context that carries one class's own member as well (P&G's common stock:
      ClassOfStock=CommonStock plus the axis) is that class's: one row per such exchange;
    - with one title on the cover, every other exchange context is its (Abbott): one row each;
    - with several, when the rest name one exchange only, it is every remaining class's (P&G's
      notes, NYSE each time): a 12(b) class is listed on an exchange, and none other is named;
    - when they name two exchanges or more, nothing moves: the axis does not say which is whose."""
    by_filing: dict[str, list] = {}
    for (adsh, context), g in found.items():
        by_filing.setdefault(adsh, []).append((context, g))
    for adsh, groups in by_filing.items():
        titled = [(c, g) for c, g in groups if g.get("title") and not is_none(g["title"])]
        axis = [(c, g) for c, g in groups if not g.get("title") and g.get("exchange")
                and LISTINGS_AXIS in (g.get("member") or "")]  # fmt: skip
        missing = [(c, g) for c, g in titled if not g.get("exchange")]
        if not axis or not missing:
            continue
        mine: dict[str, list] = {}
        for ac, ag in axis:  # an exchange context naming one class's own member too
            owners = [tc for tc, tg in missing
                      if _segments(tg.get("member")) and _segments(tg.get("member"))
                      <= _segments(ag.get("member"))]  # fmt: skip
            if len(owners) == 1:
                mine.setdefault(owners[0], []).append((ac, ag))
        taken = {ac for runs in mine.values() for ac, _ in runs}
        rest = [(ac, ag) for ac, ag in axis if ac not in taken]
        left = [(tc, tg) for tc, tg in missing if tc not in mine]
        if rest and left and len(titled) == 1:
            mine[left[0][0]] = rest
        elif rest and left and len({ag["exchange"] for _, ag in rest}) == 1:
            for _, tg in left:  # the one exchange named: the class keeps its own row and symbol
                tg["exchange"] = rest[0][1]["exchange"]
        titles = dict(titled)
        for tc, runs in mine.items():
            tg = titles[tc]
            symbols = {g["symbol"] for _, g in runs if g.get("symbol")}
            fallback = tg.get("symbol") or (symbols.pop() if len(symbols) == 1 else None)
            del found[(adsh, tc)]
            for ac, ag in runs:
                found[(adsh, ac)] = {"member": tg.get("member"), "title": tg["title"],
                                     "symbol": ag.get("symbol") or fallback,
                                     "exchange": ag["exchange"]}  # fmt: skip


def load(db: Session, path: str | Path) -> dict:
    """Replace the rows of every filing in one data set (a filing in two data sets keeps one copy
    of its rows: the later data set's)."""
    rows = parse_zip(path)
    accs = sorted({r["accession_number"] for r in rows})
    for i in range(0, len(accs), 1000):
        db.execute(delete(CoverSecurity).where(
            CoverSecurity.accession_number.in_(accs[i : i + 1000])))  # fmt: skip
    for i in range(0, len(rows), 5000):
        db.execute(insert(CoverSecurity), rows[i : i + 5000])
    db.commit()
    return {"cover_rows": len(rows), "covers": len(accs)}


# -- spans ---------------------------------------------------------------------------------


@dataclass
class Span:
    frm: date
    cite_from: dict
    from_basis: str
    to: date | None = None
    cite_to: dict | None = None
    to_basis: str | None = None
    last_listed: date | None = None
    last_cite: dict | None = None  # the last cover that listed it
    exchange: str | None = None  # listed_on spans only
    misses: int = 0  # listed_on: covers in a row listing the class without this exchange's tag
    pending: tuple[date, dict] | None = None  # listed_on: a delisting Form 25's effective date


@dataclass
class ClassState:
    id: str  # security:{cik}:cls:{key at first sight}
    title: str
    symbol: str | None
    category: str | None
    spans: list[Span] = field(default_factory=list)
    listed: list[Span] = field(default_factory=list)
    symbols: list = field(default_factory=list)  # [symbol as tagged, first cover, last cover]
    misses: int = 0
    pending: tuple[date, dict] | None = None  # a ceasing Form 25's effective date and citation

    @property
    def open(self) -> Span | None:
        return self.spans[-1] if self.spans and self.spans[-1].to is None else None

    @property
    def runs(self) -> list[Span]:
        """The open listed_on runs: one per exchange (Abbott lists ABT on NYSE and Chicago)."""
        return [r for r in self.listed if r.to is None]


# where a title starts describing a part of the class, or the class a part belongs to
_PART_CLAUSE = re.compile(
    r"\b(?:each|representing|exercisable|consisting|entitling|to\s+(?:purchase|acquire|receive)|"
    r"included|includes|issued|"
    r"underlying|that\s+are|(?:exchangeable|convertible)\s+(?:into|for)|"
    r"for\s+(?=(?:one|\d|common|ordinary|class|shares?|preferred)\b))\b"
)


def _head(title: str) -> str:
    """A title's first segment, before any part clause: what names the class itself."""
    text = " ".join(re.sub(r"(?<=[a-z])(?=[A-Z])", " ", title or "").lower().split())
    return _PART_CLAUSE.split(re.split(r"[,;(]", text, maxsplit=1)[0], maxsplit=1)[0]


def category(title: str) -> str | None:
    """The class category of a cover title (form25.CLASSES): its head noun, the last class word
    in its first segment (before the first comma, semicolon or parenthesis), once the clauses
    describing a part (each, representing, exercisable ...) are set aside: "Common Stock Purchase
    Rights" are rights, "Units, each consisting of one share and one-half warrant" units (G-1g
    census, 14 Dec). Glued words are split first ("CommonStock"); depositary shares of a
    preferred stock are preferred, and a fund's shares a fund wherever the title names it, as
    form25.classify reads a Form 25; a bare "Common" is common."""
    raw = " ".join((title or "").lower().replace("\u2019", "'").split())
    text = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", title or "").lower().replace("\u2019", "'")
    text = " ".join(text.split())
    # read on the title as filed too: splitting glued words turns "ProShares" into "Pro Shares"
    # (G-1g draw, 14 Dec: ProShares Short Euro had no category)
    if any(form25.PREFERRED_DEPOSITARY.search(x) for x in (raw, text)):  # of preferred: preferred
        return "preferred"
    if any(form25.FUND.search(x) for x in (raw, text)):  # a fund, wherever the title names it
        return "fund"
    head = re.split(r"[,;(]", text, maxsplit=1)[0]
    # "Class A ordinary shares included as part of the units": the part, not the unit
    head = _PART_CLAUSE.split(head, maxsplit=1)[0]
    found = form25._part_classes(head)
    if found:
        return found[-1]
    if re.search(r"\b(?:common|ordinary)\b", head):  # "Class A Common", "Common"
        return "common"
    # no class word before the first comma ("Expedia Group, Inc. 2.500% Senior Notes"): read on,
    # but never into a part's description ("SAIL securities, each consisting of one share and
    # one-half warrant" is not warrants: G-1g census, 14 Dec)
    whole = _PART_CLAUSE.split(text, maxsplit=1)[0]
    found = form25._part_classes(whole)
    return found[0] if found else None


CLS_KEY_MAX = 64  # a class key in its node id (graph._ID): at most 64 letters, digits, hyphens


def _slug(key: str) -> str:
    """A class key as its node id shows it: the symbol key (letters and digits), or "t-" and the
    title's first 60 (ids already served keep their length); never over CLS_KEY_MAX (the longest
    symbol key held is 16 characters)."""
    if not key.startswith("t:"):
        return key[:CLS_KEY_MAX]
    return "t-" + re.sub(r"[^a-z0-9]+", "-", key[2:]).strip("-")[:60]


def _close(sp: Span, to: date, cite: dict, basis: str) -> None:
    sp.to, sp.cite_to, sp.to_basis = to, cite, basis


def _end(cls: ClassState, to: date, cite: dict, basis: str) -> None:
    _close(cls.open, to, cite, basis)
    for run in cls.runs:
        _close(run, to, cite, basis)
        run.pending = None
    cls.misses = 0
    cls.pending = None


_RATE = re.compile(r"(\d+)\s+(\d)/(\d)\s*%|(\d*\.?\d+)\s*%")
_YEAR = re.compile(r"\b(?:19|20)\d\d\b")
_DUE_YY = re.compile(r"\bdue\s+(?:in\s+)?(\d{2})\b")  # "Senior Notes Due 22"


_MONTHS = {m: i for i, m in enumerate(("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug",
                                        "sep", "oct", "nov", "dec"), 1)}  # fmt: skip
_DATE_WORDS = re.compile(
    r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2}),?\s+((?:19|20)\d\d)\b"
)
_DATE_SLASH = re.compile(r"\b(\d{1,2})/(\d{1,2})/((?:19|20)\d\d)\b")


def _dates(text: str) -> set[tuple]:
    """Each full maturity date a text states (month, day, year): "due April 29, 2026" is not
    "due May 29, 2026" (G-1g draw, 14 Dec: Honda's two floating-rate notes)."""
    t = text.lower()
    out = {(_MONTHS[m], int(d), int(y)) for m, d, y in _DATE_WORDS.findall(t)}
    return out | {(int(m), int(d), int(y)) for m, d, y in _DATE_SLASH.findall(t)}


def _years(text: str) -> set[str]:
    return set(_YEAR.findall(text)) | {"20" + yy for yy in _DUE_YY.findall(text)}


_SERIES = re.compile(r"\bseries\s*([a-z]{1,2}|\d{1,3})\b")
# a glued title ("SeriesFperpetualpreferredshares"): the capital letter after "Series"
_SERIES_GLUED = re.compile(r"[Ss]eries([A-Z]{1,2})(?=[a-z])")


def _series(text: str) -> set[str]:
    return set(_SERIES.findall(text.lower())) | {x.lower() for x in _SERIES_GLUED.findall(text)}


def _rates(text: str) -> set[str]:
    """Each stated rate, as a decimal string ("8 3/4%" is 8.75); a rate filed without its whole
    number (".875%", a cut description) keeps only its fraction (".875")."""
    out = set()
    for m in _RATE.finditer(text):
        if m[1]:
            out.add(f"{int(m[1]) + int(m[2]) / int(m[3]):.4f}".rstrip("0").rstrip("."))
        elif m[4].startswith("."):
            out.add(m[4].rstrip("0"))
        else:
            out.add(f"{float(m[4]):.4f}".rstrip("0").rstrip("."))
    return out


def _same_rate(a: set[str], b: set[str]) -> bool:
    def eq(x, y):
        return (
            x == y or (x.startswith(".") and y.endswith(x)) or (y.startswith(".") and x.endswith(y))
        )

    return any(eq(x, y) for x in a for y in b)


def compatible(title: str, description: str | None) -> bool:
    """Whether a Form 25's description can name this class: when both state a rate, a maturity
    year or a series, they agree (G-1g census, 14 Dec: a year alone matched 8 3/4% debentures
    to 0.375% notes)."""
    t = " ".join(title.lower().split())
    d = " ".join((description or "").lower().split())
    rt, rd = _rates(t), _rates(d)
    if rt and rd and not _same_rate(rt, rd):
        return False
    yt, yd = _years(t), _years(d)
    if yt and yd and not yt & yd:
        return False
    dt, dd = _dates(t), _dates(d)
    if dt and dd and not dt & dd:
        return False
    st, sd = _designators(title), _designators(description or "", whole=True)
    return not (st and sd and not st & sd)


# where a Form 25's description moves to its next class: a semicolon, a list marker, "&", or a
# comma or "and" before a class word, a designator or a rate (kept, to read what it was)
_F25_SEP = re.compile(
    r"(;|\n|&|(?:^|\band\b|,)\s*\(\s*\d{1,2}\s*\)|"
    r"(?:,\s*(?:and\s+)?|\s+and\s+)(?=(?:\d+(?:\.\d+)?\s*%|\d+\s+\d/\d\s*%|class\b|series\b|"
    r"common\b|preferred\b|ordinary\b|warrants?\b|units?\b|rights?\b|depositary\b|senior\b|"
    r"notes?\b|subordinated\b|floating\b)))",
    re.I,
)
_CLASS_HEAD = re.compile(
    r"(?:american\s+)?(?:depositary|common|ordinary|units?\b|warrants?\b|rights?\b|notes?\b|"
    r"shares\b|debentures?\b|senior\b|subordinated\b|guarantee)",
    re.I,
)
_LEADING_DESIGNATOR = re.compile(r"(class|series)\s*([a-z]{1,2}|\d{1,3})\b(.*)$", re.I | re.S)


def _parts(description: str | None) -> list[str]:
    """A Form 25's description, one part per class it names (G-1g draw 9, 14 Dec: Liberty
    Broadband's Series A preferred named its Series A common stock and ruled out the Series C).
    A "Series X" or "Class X" after a plain comma closes the class before it when that class has
    no designator of its kind yet ("... Preferred Stock, Series I Depositary Shares ...": Fifth
    Third); after "and", a semicolon, "&" or a list marker it starts the next class ("Class C
    Common Stock, and Series A ... Preferred Stock"). A part that names no class, or carries on
    after a comma, qualifies the one before ("Global Medium-Term Notes, Series A, Fixed Rate ...
    Due 2026")."""
    pieces = _F25_SEP.split(description or "")
    out: list[str] = []
    sep = ""
    for i, piece in enumerate(pieces):
        if i % 2:  # a separator
            sep = piece
            continue
        p = piece.strip()
        if not p.strip(" ,."):
            continue
        strong = bool(re.search(r"\band\b|[;&(\n]", sep, re.I))
        m = _LEADING_DESIGNATOR.match(p)
        if out and m and not strong:
            kind = m.group(1).lower()
            prev_has = _series(out[-1]) if kind == "series" else _LETTER.findall(out[-1].lower())
            rest = m.group(3).strip()
            # it closes the class before when what follows is empty, a qualifier after a comma, or
            # a new class head ("Series I Depositary Shares ..."); before modifiers it leads the
            # next class ("Common Stock, Series A Cumulative Perpetual Preferred Stock")
            trails = not rest or rest.startswith(",") or _CLASS_HEAD.match(rest) is not None
            if not prev_has and trails:  # the designator closes the class before
                out[-1] = f"{out[-1]}, {m.group(1)} {m.group(2)}"
                p = m.group(3).strip()
                if not p.strip(" ,."):
                    continue
                if p.startswith(",") or not form25.classify(p)[0]:
                    out[-1] = f"{out[-1]} {p}"
                    continue
        if out and not form25.classify(p)[0]:  # names no class: qualifies the one before
            out[-1] = f"{out[-1]}, {p}"
        else:
            out.append(p)
    return out


def _designators(text: str, whole: bool = False) -> set[str]:
    """A class's letter or series, one designator whichever word it comes with: "Class C" in a
    Form 25 is "Series C" on a cover (Liberty Broadband). A title's class letter counts only from
    its head ("one Class A share" inside a part's description is not the class's own letter); a
    description's counts anywhere (whole=True)."""
    letters = _LETTER.findall(" ".join(text.lower().split()) if whole else _head(text))
    return _series(text) | set(letters)


def match_form25(classes: list[ClassState], description: str | None, named: list[str]) -> list:
    """The open classes a Form 25 ends (PM, 14 Dec, after the G-1g census failed: 39 of 226 Form
    25s read otherwise than a blind reading of the filings, 9 of them ending a class that had not
    ended): every open class whose symbol as tagged the description states; else, when the
    description names one class (`_parts`), the one open class of a named category whose
    category is that part's head-noun category and whose rate, maturity and series (when both
    state one) agree with it; else none, and the class is left to the two-cover and 15-month
    rules. The head-noun check only removes ends ("Common Share Purchase Rights" names rights,
    not the common stock: Zymeworks)."""
    desc = description or ""
    open_ = [c for c in classes if c.open]
    by_symbol = [c for c in open_ if _named_by_symbol(c, desc)]
    if by_symbol:
        return by_symbol
    parts = _parts(desc)
    if len(parts) != 1:
        return []
    cands = [c for c in open_ if c.category in named and compatible(c.title, desc)]
    if len(cands) != 1:
        return []
    # the one class found must be of the part's head-noun kind when the part names one ("Shares"
    # names none): checked after the count, so it only ever removes an end
    head = category(parts[0])
    return [] if head and head != cands[0].category else cands


_LETTER = re.compile(r"\bclass\s+([a-z])\b")


def _named_by_symbol(cls: ClassState, description: str) -> bool:
    """Whether a description states a symbol the class has had, as tagged ("Security Symbol: FDX
    31"); symbols under three characters never count."""
    d = " ".join(description.lower().split())
    for sym in {x[0] for x in cls.symbols} | {cls.symbol or ""}:
        if len(symbol_key(sym)) < 3:
            continue
        pat = r"[\s./-]*".join(re.escape(ch) for ch in sym.lower() if ch.isalnum())
        if re.search(rf"(?<![a-z0-9]){pat}(?![a-z0-9])", d):
            return True
    return False


def _stale(classes, at: date) -> None:
    """End every open class and listing on `at`, 15 months after the last periodic report: Form 25
    ends effective by then first. No filing shows this end: no citation, ended_on null."""
    for cls in classes:
        _apply_due(cls, at)
        if cls.open:  # its listings with it
            _end(cls, at, None, STALE)


def _apply_due(cls: ClassState, when: date | None) -> None:
    """The Form 25 ends effective by `when` (all of them when None), earliest first: a delisting
    effective before a ceasing Form 25 ends the listing on its own date (G-1g census, 14 Dec)."""
    due = [(r.pending[0], 0, i) for i, r in enumerate(cls.listed) if r.to is None and r.pending]
    if cls.pending:
        due.append((cls.pending[0], 1, -1))
    for at, which, i in sorted(due):
        if when is not None and at > when:
            break
        if which == 0:
            run = cls.listed[i]
            if run.to is None and run.pending:
                _close(run, *run.pending, "filing")
                run.pending = None
        elif cls.pending and cls.open:
            _end(cls, cls.pending[0], cls.pending[1], "filing")


def _add(into: dict, key: str, title: str, symbol: str | None, exch: str | None) -> None:
    """One row of a cover into its class: the first row's title and symbol, every exchange."""
    entry = into.setdefault(key, (title, symbol, []))
    if exch is not None and exch not in entry[2]:
        entry[2].append(exch)


def _renames(fresh: dict[str, tuple], missing: list, key_to_id: dict[str, str]) -> None:
    """A ticker change (PM, 14 Dec): on one cover, exactly one open class of a title and category
    is missing and exactly one new symbol with that same title and category appears: the same
    class under its new symbol. Anything else (two candidates either side, a changed title) is
    left as an end and a new class."""
    groups: dict[tuple, list] = {}
    for key, (title, _, _) in fresh.items():
        if not key.startswith("t:"):
            groups.setdefault((title_key(title), category(title)), []).append(key)
    for (tk, cat), keys in groups.items():
        gone = [m for m in missing if title_key(m.title) == tk and m.category == cat]
        if len(keys) == 1 and len(gone) == 1:
            key_to_id[keys[0]] = gone[0].id


def add_months(d: date, n: int) -> date:
    """`d` plus `n` calendar months, the day kept or the month's last day (31 Jan + 1 = 28 Feb)."""
    y, m = divmod(d.month - 1 + n, 12)
    y, m = d.year + y, m + 1
    nxt = date(y + (m == 12), m % 12 + 1, 1)
    return date(y, m, min(d.day, (nxt - timedelta(days=1)).day))


def class_history(cik: str, covers: list[dict], notices: list, cite, reports: list | None = None,
                  known_through: date | None = None) -> tuple[list, list]:  # fmt: skip
    """(classes, unmatched Form 25 notices) from the covers (dicts: accession_number, form_type,
    filed_date, classes [(title, symbol, exchange)]) and Form 25 notices of one company, read in
    filed order. Pass only what was filed by a date to get what was known on it. `cite(cik,
    accession, form, filed)` builds a citation. `reports`: the filed dates of the company's
    periodic reports (REPORT_FORMS) filed by that date; `known_through`: the day through which its
    filing list is known whole (the date asked, or the list's fetch date if earlier), None when it
    is not known: then the 15-month rule never fires."""
    covers = [{**c, "classes": [x for x in c["classes"] if not is_none(x[0])]} for c in covers]
    covers = sorted((c for c in covers if c["form_type"] in SPAN_FORMS and c["classes"]),
                    key=lambda c: (c["filed_date"], c["accession_number"]))  # fmt: skip
    # a cover before a Form 25 of the same date: the class it lists is open when the Form 25 is
    # read (G-1g draw, 14 Dec: Acacia's Form 25 came the day of its first cover)
    reported = sorted({d for d in reports or ()} | {c["filed_date"] for c in covers})
    events = [(d, -1, "", "report", None) for d in reported]
    events += [(c["filed_date"], 0, c["accession_number"], "cover", c) for c in covers]
    events += [(n.filing_date, 1, n.accession_number, "f25", n) for n in notices]
    events.sort(key=lambda e: e[:3])
    by_id: dict[str, ClassState] = {}
    key_to_id: dict[str, str] = {}
    title_sym: dict[str, str] = {}
    unmatched = []
    first_cover = covers[0]["accession_number"] if covers else None
    last_report: date | None = None

    def stale_by(day: date) -> date | None:  # the 15-month end due by `day`, if the list shows it
        at = add_months(last_report, STALE_MONTHS) if last_report and known_through else None
        return at if at and at <= day and at <= known_through else None  # type: ignore[operator]

    for when, _, _, what, obj in events:
        if (at := stale_by(when - timedelta(days=1))) is not None:
            _stale(by_id.values(), at)
        for cls in by_id.values():  # a Form 25 effective by now ends its class or its listing
            _apply_due(cls, when)
        if what == "report":
            last_report = when
            continue
        if what == "f25":
            got = match_form25(list(by_id.values()), obj.description,
                               [c for c in (obj.classes or "").split(",") if c])  # fmt: skip
            eff = obj.filing_date + F25_EFFECTIVE
            c25 = cite(cik, obj.accession_number, obj.form_type, obj.filing_date)
            for cls in got:
                if ceased(obj.rule_provision):  # the class itself ended: issues and listing
                    if cls.pending is None or eff < cls.pending[0]:
                        cls.pending = (eff, c25)
                else:  # a delisting only (PM, 14 Dec): the listing it names
                    for run in _runs_named(obj, cls.runs):
                        if run.pending is None or eff < run.pending[0]:
                            run.pending = (eff, c25)
            if not got:
                unmatched.append(obj)
            continue
        c = obj
        here = cite(cik, c["accession_number"], c["form_type"], c["filed_date"])
        basis = "first_loaded" if c["accession_number"] == first_cover else "filing"
        present: dict[str, tuple] = {}
        fresh: dict[str, tuple] = {}  # keys that name no class yet
        titles_of: dict[str, set] = {}
        for title, symbol, _ in c["classes"]:
            if symbol_key(symbol) and not is_none(symbol):
                titles_of.setdefault(symbol_key(symbol), set()).add(title_key(title))
        for title, symbol, exchange in c["classes"]:
            tk, sk = title_key(title), symbol_key(symbol)
            if sk and len(titles_of.get(sk, ())) > 1:
                # one symbol on classes of different titles (Microsoft tags its common stock and
                # every note "MSFT"): the title tells them apart, and the symbol names none
                symbol, sk = None, ""
            if sk and not is_none(symbol):
                if sk not in key_to_id and title_sym.get(tk) is None:
                    old = key_to_id.get("t:" + tk)  # a title-only class given its symbol
                    if old and by_id[old].open:
                        key_to_id[sk] = old
                title_sym[tk] = sk
                key = sk
            else:
                key = title_sym.get(tk) or "t:" + tk
            if key in key_to_id:
                _add(present, key_to_id[key], title, symbol, exchange_of(exchange))
            else:
                _add(fresh, key, title, symbol, exchange_of(exchange))
        _renames(fresh, [x for x in by_id.values() if x.open and x.id not in present], key_to_id)
        for key, (title, symbol, exchanges) in fresh.items():
            if key not in key_to_id:
                cid = f"security:{cik}:cls:{_slug(key)}"
                key_to_id[key] = cid
                by_id.setdefault(cid, ClassState(cid, title, symbol, category(title)))
            for exch in exchanges or [None]:
                _add(present, key_to_id[key], title, symbol, exch)
        for cid, (title, symbol, exchanges) in present.items():
            cls = by_id[cid]
            cls.title, cls.symbol = title, symbol or cls.symbol
            if symbol and not is_none(symbol):  # the symbols it has had, by cover date
                last = cls.symbols[-1] if cls.symbols else None
                if last is None or symbol_key(last[0]) != symbol_key(symbol):
                    cls.symbols.append([symbol, c["filed_date"], c["filed_date"]])
                else:
                    last[2] = c["filed_date"]
            cls.category = category(title) or cls.category
            if cls.open is None:
                cls.spans.append(Span(c["filed_date"], here, basis))
            sp = cls.open
            sp.last_listed, sp.last_cite, cls.misses = c["filed_date"], here, 0
            if not exchanges:  # listed without an exchange: an omission of every listing
                for run in cls.runs:
                    run.misses += 1
                    if run.misses == 2:
                        _close(run, c["filed_date"], here, NOT_ON_TWO_COVERS)
                continue
            for run in cls.runs:
                if run.exchange not in exchanges:  # this cover shows the class elsewhere
                    _close(run, c["filed_date"], here, "filing")
            on = {r.exchange: r for r in cls.runs}
            for exch in exchanges:
                run = on.get(exch)
                if run is None:
                    run = Span(c["filed_date"], here, basis, exchange=exch)
                    cls.listed.append(run)
                run.misses, run.last_listed, run.last_cite = 0, c["filed_date"], here
        for cid, cls in by_id.items():
            if cid in present or cls.open is None:
                continue
            cls.misses += 1
            if cls.misses == 2:
                _end(cls, c["filed_date"], here, NOT_ON_TWO_COVERS)
    if known_through and (at := stale_by(known_through)) is not None:
        _stale(by_id.values(), at)
    for cls in by_id.values():  # a Form 25 filed by now ends on its effective date
        _apply_due(cls, None)
    # a span closed on the day it opened (two covers of one date) is no span (span_problems)
    for cls in by_id.values():
        cls.spans = [x for x in cls.spans if x.to is None or x.to > x.frm]
        cls.listed = [x for x in cls.listed if x.to is None or x.to > x.frm]
    return [c for c in by_id.values() if c.spans], unmatched


def mic_of(exchange: str | None) -> str | None:
    return EXCHANGE_MIC.get((exchange or "").replace(" ", "").upper())


# Rule 12d2-2(a)(1)-(4): the class was redeemed, paid at maturity, exchanged in a merger or
# conversion, or its rights extinguished. (b) exchange removal, (c) issuer withdrawal and an
# issuer's Form 25 with no provision are delistings only: the security still exists (PM SME,
# 10 Dec; for cover classes PM, 14 Dec).
_CEASED = re.compile(r"12d2-2\s*\(a\)\s*\([1-4]\)")
# a Form 25-NSE's exchange as filed -> MIC (the specific names first)
_F25_EXCHANGES = [
    (r"nasdaq", "XNAS"), (r"nyse\s+american|nyse\s+mkt|american\s+stock", "XASE"),
    (r"arca", "ARCX"), (r"nyse\s+national", "XCIS"), (r"chicago|nyse\s+texas", "XCHI"),
    (r"bzx|bats", "BATS"), (r"cboe", "XCBO"), (r"boston|\bbx\b", "XBOS"),
    (r"new\s+york\s+stock|\bnyse\b", "XNYS"),
]  # fmt: skip


def ceased(rule_provision: str | None) -> bool:
    """A Form 25 that ends the security itself, not only its listing."""
    return bool(rule_provision and _CEASED.search(rule_provision))


def f25_mic(exchange: str | None) -> str | None:
    e = (exchange or "").lower()
    return next((mic for pat, mic in _F25_EXCHANGES if re.search(pat, e)), None)


def _runs_named(notice, runs: list[Span]) -> list[Span]:
    """The open listings a delisting Form 25 ends: the run on the exchange it names (a run whose
    exchange we cannot map counts as named); when it names none, the one open run, and none when
    there are several."""
    named = f25_mic(getattr(notice, "exchange", None))
    if named is None:
        return runs if len(runs) == 1 else []
    return [r for r in runs if mic_of(r.exchange) in (None, named)]


def in_force(sp: Span, day: date) -> bool:
    return sp.frm <= day and (sp.to is None or sp.to > day)
