"""The chat's conversation flow (issue #7): named intents across companies, a small context carried
from one answer to the next, and answers read straight from the marts (issue #8).

Designed with the chatbot-flow-design skill's structured-guided pattern: every intent below has a
scope and a data source, follow-ups resolve against the previous answer, and anything outside the
intents falls back to the company flow or a short statement of what the chat covers.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import NamedTuple

from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session, object_session

from app.db.models import Company, Filing, MartCompany, MartCompanyPeriod, MartFilingActivity
from app.services.marts import loads

MAX_LIST = 200
TABLE_ROWS = 50
BLANK_CHECK_SIC = "6770"
DEFAULT_WINDOW_DAYS = 182


class ConversationContext(BaseModel):
    """What the previous answer was about; the page sends it back with the next question."""

    intent: str | None = Field(None, max_length=40)
    cik: str | None = Field(None, max_length=10)
    ciks: list[str] = Field(default_factory=list, max_length=MAX_LIST)
    label: str | None = Field(None, max_length=200)


class Exchange(BaseModel):
    """One earlier question and its answer, for the model's sense of the conversation."""

    q: str = Field(max_length=500)
    a: str = Field("", max_length=1200)


@dataclass
class Plan:
    kind: str
    days: int = DEFAULT_WINDOW_DAYS
    window_label: str = "the last 6 months"
    since: date | None = None  # C-17: the window's own dates (a named year ends before today)
    until: date | None = None
    form: str | None = None
    metric: str = "revenue"
    years: int = 3
    limit: int = 10
    order: str = "desc"
    ciks: list[str] = field(default_factory=list)
    filters: dict = field(default_factory=dict)  # C-04: a screen's parsed criteria


@dataclass
class DataAnswer:
    answer: str
    intent: str
    widgets: list[dict] = field(default_factory=list)
    context: ConversationContext | None = None
    notes: list[str] = field(default_factory=list)
    citations: list[dict] = field(default_factory=list)  # {n, label, url}: each figure's filing
    facts: list = field(default_factory=list)  # C-01: (fact, citation n) behind each figure chip
    how: list[dict] = field(default_factory=list)  # C-01: the API calls that answer it
    names: dict = field(default_factory=dict)  # C-01: {cik: display name} for the chips


def _cite(cites: list[dict], label: str, url: str | None) -> int | None:
    """The citation number for a filing link (sec.gov/Archives only), added once."""
    if not url or "sec.gov/Archives" not in url:
        return None
    same = next((c["n"] for c in cites if c["url"] == url), None)
    if same:
        return same
    cites.append({"n": len(cites) + 1, "label": label, "url": url})
    return len(cites)


_NUMBERS = {
    "a": 1, "an": 1, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "twelve": 12, "eighteen": 18, "twenty": 20,
}  # fmt: skip
_UNIT_DAYS = {"day": 1, "week": 7, "month": 30.44, "quarter": 91.3, "year": 365.25}
_WINDOW = re.compile(
    r"\b(?:last|past|previous|recent)\s+(\d+|[a-z]+)?\s*(day|week|month|quarter|year)s?\b"
    r"|\bthis\s+(week|month|quarter|year)\b|\b(today|yesterday)\b",
    re.IGNORECASE,
)
_REFERS_BACK = re.compile(
    r"\b(these|those|them|their|they|the same|that list|this list|the list|above|"
    r"each of them|all of them|which ones?)\b",
    re.IGNORECASE,
)
_IPO = re.compile(
    r"\b((?:new|recent|latest)\s+(?:us\s+)?(?:listings?|ipos?|public companies)|newly listed|"
    r"ipos?|initial public offerings?|went public|go(?:ne|ing)? public|debut(?:ed|s)?)\b",
    re.IGNORECASE,
)
_RANK = re.compile(r"\b(largest|biggest|top|highest|most|smallest|lowest|leading)\b", re.IGNORECASE)
_FORM = re.compile(
    r"\b(10-K|10-Q|8-K|S-1|F-1|20-F|40-F|424B4|DEF 14A|13D|13G|SC 13D|SC 13G|S-3|6-K)\b",
    re.IGNORECASE,
)
_COMPARE = re.compile(r"\b(compare|comparison|compared|versus|vs\.?|against)\b", re.IGNORECASE)
_FILED = re.compile(r"\b(filed?|filings?|filers?|submitted)\b", re.IGNORECASE)
_HOW_MANY = re.compile(r"\bhow many\b", re.IGNORECASE)
_OUT_OF_SCOPE = re.compile(
    r"\b(stock|share) price|\bprice target|\bshould i (buy|sell|invest)|\bbuy or sell\b|"
    r"\b(buy|sell) (the )?(stock|shares)\b|\bmarket cap(italization)?\b|\bdividend yield\b|"
    r"\bstock tips?\b",
    re.IGNORECASE,
)
_METRICS = (
    ("net_income", re.compile(r"\b(net income|profits?|earnings|net loss)\b", re.IGNORECASE)),
    ("total_assets", re.compile(r"\b(total )?assets\b", re.IGNORECASE)),
    ("operating_income", re.compile(r"\boperating income\b", re.IGNORECASE)),
    ("operating_cash_flow", re.compile(r"\b(operating )?cash flow\b", re.IGNORECASE)),
    ("revenue", re.compile(r"\b(revenue|sales|turnover|top line)\b", re.IGNORECASE)),
)
METRIC_LABELS = {
    "revenue": "Revenue",
    "net_income": "Net income",
    "total_assets": "Total assets",
    "operating_income": "Operating income",
    "operating_cash_flow": "Operating cash flow",
}


# C-04: screens in words ("software companies over $1B revenue with operating margin above
# 20%"). Industries map to SEC SIC code ranges; sizes and margins come from each company's
# latest annual figures (US-dollar reporters: sizes compare in one currency).
INDUSTRIES = {
    "software": ("7370", "7379"), "semiconductor": ("3674", "3674"), "bank": ("6020", "6199"),
    "insurance": ("6300", "6411"), "insurer": ("6300", "6411"), "pharma": ("2833", "2836"),
    "biotech": ("2833", "2836"), "oil": ("1311", "1389"), "utilit": ("4900", "4991"),
    "reit": ("6798", "6798"), "retail": ("5200", "5999"), "airline": ("4512", "4513"),
    "automaker": ("3711", "3711"), "restaurant": ("5812", "5812"), "telecom": ("4812", "4899"),
}  # fmt: skip
_INDUSTRY = re.compile(r"\b(" + "|".join(INDUSTRIES) + r")\w*", re.IGNORECASE)
_SIZE = re.compile(
    r"\b(?:over|above|more than|at least|exceeding|>)\s*\$?\s*(\d+(?:\.\d+)?)\s*"
    r"(trillion|billion|bn|b|million|mn|m)\b(?:\s+(?:in|of))?\s*(?:annual\s+)?"
    r"(revenue|sales|net income|profit)?",
    re.IGNORECASE,
)
_MARGIN_MIN = re.compile(
    r"\b(gross|operating|net|profit)\s+margins?\s*(?:of\s+)?(?:above|over|more than|at least|"
    r"greater than|>|exceeding)\s*(\d+(?:\.\d+)?)\s*%",
    re.IGNORECASE,
)
_SCALE = {"trillion": 1e12, "billion": 1e9, "bn": 1e9, "b": 1e9, "million": 1e6, "mn": 1e6,
          "m": 1e6}  # fmt: skip


def screen_filters(text: str) -> dict:
    """The criteria a screen question names; empty when it names none."""
    f: dict = {}
    ind = _INDUSTRY.search(text)
    if ind:
        key = next(k for k in INDUSTRIES if ind.group(1).lower().startswith(k))
        f["industry"], f["sic_range"] = key, list(INDUSTRIES[key])
    size = _SIZE.search(text)
    if size:
        what = (size.group(3) or "revenue").lower()
        metric = "net_income" if what in ("net income", "profit") else "revenue"
        f[f"min_{metric}_usd"] = float(size.group(1)) * _SCALE[size.group(2).lower()]
    m = _MARGIN_MIN.search(text)
    if m:
        kind = "net" if m.group(1).lower() == "profit" else m.group(1).lower()
        f[f"min_{kind}_margin_pct"] = float(m.group(2))
    return f


# D-15: private raises on Form D ("Who raised over $50M in biotech last quarter?")
_RAISE = re.compile(r"\b(raised|raising|raise|private (?:placements?|raises?|offerings?)|"
                    r"form d\b|regulation d|reg d)\b", re.IGNORECASE)  # fmt: skip
_AMOUNT = re.compile(r"\b(?:over|above|more than|at least|exceeding|>)\s*\$?\s*([\d.,]+)\s*"
                     r"(k|thousand|m|mm|mn|million|b|bn|billion)?\b", re.IGNORECASE)  # fmt: skip
_INDUSTRIES = (  # words -> Form D industry group, as filed
    (r"biotech\w*", "Biotechnology"), (r"pharma\w*", "Pharmaceuticals"),
    (r"real estate|reits?\b", "Other Real Estate"), (r"oil|gas\b", "Oil and Gas"),
    (r"(?:hedge |private equity |venture )?funds?\b|pooled", "Pooled Investment Fund"),
    (r"banks?\b|banking", "Commercial Banking"), (r"restaurants?", "Restaurants"),
    (r"retail\w*", "Retailing"), (r"telecom\w*", "Telecommunications"),
    (r"health ?care|medical", "Other Health Care"), (r"energy", "Other Energy"),
    (r"tech\b|technology|software|\bai\b", "Other Technology"),
)  # fmt: skip


def _short(v: float) -> str:
    for div, suf in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if v >= div:
            return f"{v / div:g}{suf}"
    return f"{v:g}"


def _is_private_raise(text: str) -> bool:
    """Form D, Reg D or a private placement by name; or "raised" with an amount, an industry
    or funding words ("Which companies raised guidance?" is not one)."""
    if re.search(r"form d\b|reg(?:ulation)? d\b|private (?:placements?|raises?|offerings?)",
                 text, re.IGNORECASE):  # fmt: skip
        return True
    if not re.search(r"\b(raised|raising|raise)\b", text, re.IGNORECASE):
        return False
    return bool(
        _AMOUNT.search(text)
        and re.search(r"\$|\b(million|billion|bn|mm)\b|\d+\s*[mb]\b", text, re.IGNORECASE)
        or any(re.search(rf"\b(?:{pat})", text, re.IGNORECASE) for pat, _ in _INDUSTRIES)
        or re.search(r"\b(funding|capital|money|investors?)\b", text, re.IGNORECASE)
    )


class Span(NamedTuple):
    since: date
    until: date
    label: str


def _named_year(text: str, today: date) -> Span | None:
    """A named year is that calendar year (to today while it runs; a year not begun is the whole
    year, which answers nothing filed); "since YYYY" runs from 1 January to today."""
    m = _NAMED_YEAR.search(text)
    if not m:
        return None
    y, since = int(m.group("year")), m.group("prep").lower() == "since"
    start = date(y, 1, 1)
    if since:
        return Span(start, today, f"from {start.isoformat()} to {today.isoformat()}")
    return Span(start, date(y, 12, 31) if y > today.year else min(date(y, 12, 31), today), str(y))


def question_span(text: str, today: date, default_days: int, default_label: str) -> Span:
    """C-17: the window a chat question names, for every intent: a named year, "since YYYY", a
    relative window ("last 30 days", "this year"), else the intent's default; from today."""
    named = _named_year(text, today)
    if named:
        return named
    if _WINDOW.search(text):
        days, label = _window(text, today)
        return Span(today - timedelta(days=days), today, label)
    return Span(today - timedelta(days=default_days), today, default_label)


_NAMED_YEAR = re.compile(r"\b(?P<prep>in|during|for|throughout|since)\s+(?P<year>(?:19|20)\d{2})\b",
                         re.IGNORECASE)  # fmt: skip


def private_raise_filters(text: str, today: date) -> dict:
    """{industry, min_amount, start, end, label} from a private-raise question."""
    out: dict = {}
    m = _AMOUNT.search(text)
    if m:
        n = float(m.group(1).replace(",", ""))
        mult = {
            "k": 1e3,
            "thousand": 1e3,
            "m": 1e6,
            "mm": 1e6,
            "mn": 1e6,
            "million": 1e6,
            "b": 1e9,
            "bn": 1e9,
            "billion": 1e9,
        }.get((m.group(2) or "").lower(), 1)
        out["min_amount"] = n * mult
    for pat, group in _INDUSTRIES:
        if re.search(rf"\b(?:{pat})", text, re.IGNORECASE):
            out["industry"] = group
            break
    q0 = date(today.year, 3 * ((today.month - 1) // 3) + 1, 1)  # this calendar quarter
    # a named year is that calendar year (to today while it runs); "since 2025" runs to today
    # (13 Dec 2026: "in 2026" fell through to the last 90 days)
    year = _named_year(text, today)
    if year:
        out.update(start=year.since, end=year.until, label=year.label)
    elif re.search(r"\blast quarter\b|\bprevious quarter\b", text, re.IGNORECASE):
        end = q0 - timedelta(days=1)
        start = date(end.year, 3 * ((end.month - 1) // 3) + 1, 1)
        out.update(start=start, end=end, label=f"from {start.isoformat()} to {end.isoformat()}")
    elif re.search(r"\bthis quarter\b", text, re.IGNORECASE):
        out.update(start=q0, end=today, label="this quarter")
    else:
        days, label = _window(text, today)
        days = 90 if not _WINDOW.search(text) else days
        label = "the last 90 days" if not _WINDOW.search(text) else label
        out.update(start=today - timedelta(days=days), end=today, label=label)
    return out


# Q-01: "which filings mention X", "who talks about X in their risk factors"
_MENTION_VERB = (r"(?:mentions?|mentioned|discuss(?:es|ed)?|talks? about|talked about|"
                 r"disclos(?:e|es|ed)|cites?|cited|refers? to|warns? (?:about|of))")  # fmt: skip
_MENTION = re.compile(
    rf"\b(?:which|what)\b[^?]*?\b(?:filings?|compan(?:y|ies)|10-ks?|prospectus(?:es)?|"
    rf"reports?|issuers?|releases?)\b[^?]*?\b{_MENTION_VERB}\b\s*(?P<rest>.+)|"
    rf"\bwho\s+(?:else\s+)?{_MENTION_VERB}\s+(?P<rest2>.+)",
    re.IGNORECASE,
)
_MENTION_SECTIONS = (
    (re.compile(r"risk factors?", re.I), {"10k:1A", "pr:risk"}, "risk factors"),
    (re.compile(r"md&a|management'?s discussion", re.I), {"10k:7", "pr:mdna"}, "MD&A"),
    (re.compile(r"earnings releases?|press releases?", re.I), {"ex:99.1"}, "earnings releases"),
    (re.compile(r"prospectus(?:es)?|s-1s?\b", re.I), None, "prospectuses"),
)


def mention_request(text: str) -> tuple[str, set[str] | None, str | None, str | None] | None:
    """(the words asked about, section items, section label, family) for "which filings mention
    X [in their risk factors]", or None."""
    m = _MENTION.search(text)
    if not m:
        return None
    rest = (m.group("rest") or m.group("rest2") or "").strip()
    quoted = re.search(r'["“‘\']([^"”’\']{2,80})["”’\']', rest)
    tail = ""
    if quoted:
        term, tail = quoted.group(1), rest[quoted.end() :]
    else:
        cut = re.search(r"\s+in\s+(?:their|the|its|his|her)\b|\s+(?:in|within)\s+(?=\S*"
                        r"(?:10-k|prospectus|release|filing))|[?.!]", rest, re.I)  # fmt: skip
        term, tail = (rest[: cut.start()], rest[cut.start() :]) if cut else (rest, "")
    term = " ".join(term.split()).strip(" ,;:")
    if len(term) < 2:
        return None
    for pat, items, label in _MENTION_SECTIONS:
        if pat.search(tail):
            return term, items, label, None if items else "prospectus"
    if re.search(r"10-ks?|annual reports?", tail, re.I):
        return term, None, "annual reports", "annual_report"
    return term, None, None, None


# Q-03: "which insiders bought over $1M last month", "CEO sales this week", "cluster buying"
_INSIDER_WHO = re.compile(r"\b(insiders?|ceos?|cfos?|directors?|executives?|officers?)\b",
                          re.IGNORECASE)  # fmt: skip
_INSIDER_BUY = re.compile(r"\b(bought|buys?|buying|purchas\w*)\b", re.IGNORECASE)
_INSIDER_SELL = re.compile(r"\b(sold|sells?|selling|sales?)\b", re.IGNORECASE)
_CLUSTER = re.compile(r"\bcluster(?:ed)?\s+(?:buy|buying|purchases?)\b", re.IGNORECASE)


def insider_screen_request(text: str, today: date) -> dict | None:
    """Screener parameters for a cross-company insider question, or None."""
    cluster = bool(_CLUSTER.search(text))
    who = _INSIDER_WHO.search(text)
    buy, sell = _INSIDER_BUY.search(text), _INSIDER_SELL.search(text)
    if not cluster and not (who and (buy or sell)):
        return None
    out: dict = {"type": "buy" if cluster or (buy and not sell) else
                 "sell" if sell and not buy else "all", "cluster": cluster}  # fmt: skip
    m = _AMOUNT.search(text)
    if m:
        mult = {"k": 1e3, "thousand": 1e3, "m": 1e6, "mm": 1e6, "mn": 1e6, "million": 1e6,
                "b": 1e9, "bn": 1e9, "billion": 1e9}.get((m.group(2) or "").lower(), 1)  # fmt: skip
        out["min_value"] = float(m.group(1).replace(",", "")) * mult
    titles = []
    if re.search(r"\bceos?\b|chief executive", text, re.IGNORECASE):
        titles += ["ceo", "chief executive"]
    if re.search(r"\bcfos?\b|chief financial", text, re.IGNORECASE):
        titles += ["cfo", "chief financial"]
    if titles:
        out["titles"] = titles
    if re.search(r"\bdirectors?\b", text, re.IGNORECASE):
        out["roles"] = {"director"}
    span = question_span(text, today, 30, "the last 30 days")
    since = max(span.since, span.until - timedelta(days=366))  # the screen reads 366 days at most
    out.update(since=since, until=span.until, label=span.label)
    return out


# Q-07: activist stakes across companies ("new activist stakes this month"); a question naming a
# company ("which activists hold Tesla") goes to the company flow (strongly_named)
_ACTIVIST = re.compile(r"\bactivists?\b", re.IGNORECASE)
_ACTIVIST_KIND = (("exited", re.compile(r"\b(exit\w*|sold out|dropped below|below 5)", re.I)),
                  ("increased", re.compile(r"\b(increas\w*|rais\w*|add\w*|grew)\b", re.I)),
                  ("decreased", re.compile(r"\b(decreas\w*|cut|trim\w*|reduc\w*)\b", re.I)),
                  ("switched", re.compile(r"\b(switch\w*|13g)\b", re.I)))  # fmt: skip


def activist_request(text: str, today: date | None = None) -> dict | None:
    """{kind, days, since, until, label} for a question about activist stakes across companies,
    or None. The window is the question's (a named year included), 366 days at most."""
    if not _ACTIVIST.search(text):
        return None
    today = today or date.today()
    kind = next((k for k, rx in _ACTIVIST_KIND if rx.search(text)), "new")
    span = question_span(text, today, 30, "the last 30 days")
    since = max(span.since, span.until - timedelta(days=366))
    return {"kind": kind, "days": min(max((span.until - since).days, 1), 366), "since": since,
            "until": span.until, "label": span.label}  # fmt: skip


def _activists(db: Session, p: Plan, today: date) -> DataAnswer:
    """Q-07: Schedule 13D filings across companies in a window, each cited to its filing; Item 4
    quoted only as filed, never summarised."""
    from app.services import activists as act

    f = activist_request(p.filters.get("text", ""), today) or {
        "kind": "new", "since": today - timedelta(days=30), "until": today,
        "label": "the last 30 days"}  # fmt: skip
    since, until = f["since"], f["until"]
    rows = act.across(db, since, until, f["kind"])
    what = {"new": "new activist stakes (original Schedules 13D)",
            "increased": "activist stakes increased (13D/A)",
            "decreased": "activist stakes decreased (13D/A)",
            "exited": "activist stakes exited (13D/A under 5%)",
            "switched": "activist stakes switched from a passive 13G"}[f["kind"]]  # fmt: skip
    how = [{"endpoint": "/v1/activists", "parameters": {
        "since": since.isoformat(), "until": today.isoformat(), "kind": f["kind"]}}]  # fmt: skip
    tail = f" {act.COVERAGE['note']} {act.DISCLAIMER}"
    if not rows:
        return DataAnswer(f"No {what} in {f['label']} in the structured filings read.{tail}",
                          "activists", how=how)  # fmt: skip
    cites: list[dict] = []
    table_rows = []
    for r in rows[:TABLE_ROWS]:
        name = r["company"]["name"] or r["company"]["cik"]
        n = _cite(cites, f"{name} {r['form']} filed {_d(date.fromisoformat(r['filed_date']))}",
                  r["source_url"])  # fmt: skip
        pct = f"{r['percent']:g}%" if r["percent"] is not None else "—"
        chg = (f"{r['change_pct_points']:+g} pts" if r["change_pct_points"] is not None
               else "—")  # fmt: skip
        pur = r["purpose"]
        table_rows.append([_cell(name), _cell(r["filer"]["name"]), _cell(r["kind"]), _cell(pct),
                           _cell(chg), _cell(_d(date.fromisoformat(r["filed_date"]))),
                           _cell(f"{r['form']} [{n}]" if n else r["form"], r["source_url"]),
                           _cell(f"Item 4 as filed ({pur['form']} {pur['filed_date']})"
                                 if pur else "—", pur["source_url"] if pur else None)])  # fmt: skip
    lead = rows[0]
    text = (f"{len(rows):,} {what} in {f['label']}, as filed; the latest is "
            f"{lead['filer']['name']} at {lead['company']['name'] or lead['company']['cik']} "
            f"({lead['percent']:g}%).{tail}" if lead["percent"] is not None else
            f"{len(rows):,} {what} in {f['label']}, as filed.{tail}")  # fmt: skip
    widget = _table(f"Activist stakes: {what}, {f['label']}",
                    ["Company", "Filer", "Kind", "Percent", "Change", "Filed", "Filing",
                     "Purpose"], table_rows, note=_more(len(rows)))  # fmt: skip
    note = ("One row per Schedule 13D or 13D/A; Item 4 (Purpose of Transaction) is linked as "
            "filed, never summarised." + tail)  # fmt: skip
    return DataAnswer(text, "activists", [widget], citations=cites, how=how, notes=[note])


# Q-02: funds (Form 13F) in chat
_FUND_WORDS = (
    r"(?:funds?|fund managers?|managers?|institutions?|institutional investors?|hedge funds?|13f)"
)
_FUND_ACTIVITY = re.compile(
    rf"\b(?:most|top|biggest)\b[^?]*?\b(?P<verb>bought|buying|purchased|sold|selling)\b[^?]*?\b{_FUND_WORDS}\b"
    rf"|\bwhat (?:are|did|have) {_FUND_WORDS} (?P<verb2>buy|buying|bought|sell|selling|sold)\b"
    rf"|\b(?:which|what) (?:stocks?|shares|companies) (?:did|are|have) {_FUND_WORDS} "
    r"(?P<verb3>buy|buying|bought|sell|selling|sold)\b",
    re.IGNORECASE)  # fmt: skip
_MANAGER_MOVES = re.compile(
    r"\bwhat (?:did|has|have|is) (?P<who>[\w&.,' -]{2,60}?) (?P<verb>buy|bought|buying|sell|sold|"
    r"selling|add|added|adding|trim|trimmed|cut)\b", re.IGNORECASE)  # fmt: skip
_WHO_SOLD = re.compile(r"\bwho (?P<verb>sold|is selling|has sold|bought|is buying|has bought|"
                       r"trimmed|added to) (?P<co>[^?]{2,60})\??\s*$", re.IGNORECASE)  # fmt: skip
_NOT_A_MANAGER = re.compile(
    rf"^(?:the )?(?:{_FUND_WORDS}|insiders?|ceos?|cfos?|directors?|executives?|officers?|"
    r"people|they|you|it)$", re.IGNORECASE)  # fmt: skip


def fund_request(text: str) -> dict | None:
    """{kind: activity|manager|holders, ...} for a funds question, or None."""
    m = _FUND_ACTIVITY.search(text)
    if m:
        verb = (m.group("verb") or m.group("verb2") or m.group("verb3") or "").lower()
        return {"kind": "activity", "direction": "sold" if verb.startswith("s") else "bought"}
    m = _MANAGER_MOVES.search(text)
    if m and not _NOT_A_MANAGER.match(m.group("who").strip()):
        verb = m.group("verb").lower()
        sells = verb.startswith(("s", "t", "c"))
        return {"kind": "manager", "who": m.group("who").strip(), "sells": sells}
    m = _WHO_SOLD.search(text)
    if m:
        return {
            "kind": "holders",
            "company": m.group("co").strip(),
            "sells": m.group("verb").lower() in ("sold", "is selling", "has sold", "trimmed"),
        }
    return None


def plan(text: str, ctx: ConversationContext | None, db: Session | None = None,
         today: date | None = None) -> Plan | None:  # fmt: skip
    """The cross-company intent a question names, or None for the company flow. Windows are
    counted from today (the caller's; the clock when none is given)."""
    today = today or date.today()
    if _OUT_OF_SCOPE.search(text):
        return Plan("out_of_scope")
    if mention_request(text):
        return Plan("filing_search", filters={"text": text})
    if insider_screen_request(text, today):
        return Plan("insider_screen", filters={"text": text})
    if activist_request(text, today):
        return Plan("activists", filters={"text": text})
    fund = fund_request(text)
    if fund:
        return Plan("funds", filters={"text": text, **fund})
    if _is_private_raise(text):
        return Plan("private_raises", filters={"text": text})
    if db is not None and _COMPARE.search(text):
        named = compared_companies(db, text)
        if len(named) >= 2:
            from app.services.intel import asked_margin

            margin = asked_margin(text)
            return Plan(
                "compare",
                metric=f"margin:{margin}" if margin else (_metric(text) or "revenue"),
                years=_years(text) or 3,
                ciks=[c.cik for c in named],
            )
    filters = screen_filters(text)
    if len(filters) >= 2 or (filters and re.search(r"\bcompan(y|ies)\b|\bwhich\b|\blist\b",
                                                   text, re.IGNORECASE)):  # fmt: skip
        return Plan("screen", filters=filters)
    span = question_span(text, today, DEFAULT_WINDOW_DAYS, "the last 6 months")
    days, window_label = (span.until - span.since).days, span.label
    dates = {"days": days, "window_label": window_label, "since": span.since, "until": span.until}
    metric = _metric(text)
    years = _years(text)
    if ctx and ctx.ciks and _REFERS_BACK.search(text):
        return Plan("list_followup", metric=metric or "revenue", years=years or 3)
    if _IPO.search(text):
        return Plan("ipos", **dates)
    form = _FORM.search(text)
    if form and _FILED.search(text):
        kind = (
            "filing_count" if _HOW_MANY.search(text) and "compan" not in text.lower() else "filers"
        )
        return Plan(kind, **dates, form=form.group(1).upper())
    rank = _RANK.search(text)
    if rank and metric and re.search(r"\bcompan(y|ies)\b", text, re.IGNORECASE):
        low = rank.group(1).lower() in ("smallest", "lowest")
        return Plan("rank", metric=metric, limit=_top_n(text), order="asc" if low else "desc")
    return None


def answer(db: Session, p: Plan, ctx: ConversationContext | None, today: date) -> DataAnswer:
    if p.kind == "out_of_scope":
        return DataAnswer(
            "I can't help with share prices or buy and sell decisions. I answer from SEC filings: "
            "a company's reported figures and trends, leadership changes, filings, prospectuses, "
            "and lists such as recent IPOs or the largest companies by revenue.",
            "out_of_scope",
        )
    if p.kind == "ipos":
        return _ipos(db, p, today)
    if p.kind == "filers":
        return _filers(db, p, today)
    if p.kind == "filing_count":
        return _filing_count(db, p, today)
    if p.kind == "rank":
        return _rank(db, p)
    if p.kind == "list_followup":
        return _list_table(db, p, ctx)
    if p.kind == "compare":
        return _compare(db, p)
    if p.kind == "screen":
        return _screen(db, p)
    if p.kind == "private_raises":
        return _private_raises(db, p, today)
    if p.kind == "filing_search":
        return _filing_search(db, p, today)
    if p.kind == "insider_screen":
        return _insider_screen(db, p, today)
    if p.kind == "funds":
        return _funds(db, p, today)
    if p.kind == "activists":
        return _activists(db, p, today)
    raise ValueError(p.kind)


def _insider_screen(db: Session, p: Plan, today: date) -> DataAnswer:
    """Q-03: open-market insider buys and sales across companies, each cited to its Form 4."""
    from app.services import insider_screener as scr

    f = insider_screen_request(p.filters.get("text", ""), today) or {}
    codes = {scr.TYPES[f["type"]]} if f.get("type") in scr.TYPES else set(scr.TYPES.values())
    s = scr.Screen(codes=codes, since=f.get("since", today - timedelta(30)),
                   until=f.get("until", today),
                   as_of=today, min_value=f.get("min_value"), roles=f.get("roles", set()),
                   titles=f.get("titles", []), cluster=f.get("cluster", False))  # fmt: skip
    rows, _ = scr.screen(db, s)
    rows = scr.sort_rows(rows, "value" if f.get("min_value") else "date")
    top = rows[:TABLE_ROWS]
    scr.finish(db, top, s)
    what = ("cluster buying" if f.get("cluster") else
            {"buy": "open-market insider purchases", "sell": "open-market insider sales"}.get(
                f.get("type"), "open-market insider purchases and sales"))  # fmt: skip
    if f.get("min_value"):
        what += f" over ${_short(f['min_value'])}"
    when = f.get("label", "the last 30 days")
    how = [{"endpoint": "/v1/insider-transactions", "parameters": {
        k: v for k, v in {"type": f.get("type"), "since": s.since.isoformat(),
                          "until": s.until.isoformat(), "min_value": f.get("min_value"),
                          "title": ",".join(f.get("titles", [])) or None,
                          "role": "director" if f.get("roles") else None,
                          "cluster": True if f.get("cluster") else None}.items()
        if v is not None}}]  # fmt: skip
    disclaimer = scr.DISCLAIMER
    if not rows:
        return DataAnswer(f"No {what} in {when} in the stored Forms 4. {disclaimer}",
                          "insider_screen", how=how)  # fmt: skip
    cites: list[dict] = []
    names = {c.cik: c for c in db.scalars(select(Company).where(
        Company.cik.in_({r["issuer_cik"] for r in top})))}  # fmt: skip
    table_rows = []
    for r in top:
        c = names.get(r["issuer_cik"])
        name = _name(c) if c else r["issuer_cik"]
        url = r["filing"]["source_url"]
        n = _cite(cites, f"{name} Form 4 filed {_d(r['filing']['filed_date'])}", url)
        owner = r["owners"][0]
        value = "—" if r["value"] is None else _money(r["value"]) + (
            " (part priced)" if r["value_partial"] else "") + (
            " (price as filed looks wrong)" if r["price_outlier"] else "")  # fmt: skip
        table_rows.append([_cell(name), _cell(owner["name"]), _cell(owner["role"]),
                           _cell("Buy" if r["type"] == "buy" else "Sale"),
                           _cell(_d(r["last_date"])), _cell(f"{r['shares']:,.0f}"),
                           _cell(value), _cell("Yes" if r["plan_10b5_1"] else "No"),
                           _cell(f"Form 4 [{n}]" if n else "Form 4", url)])  # fmt: skip
    k = len(rows)
    lead = top[0]
    lead_name = _name(names[lead["issuer_cik"]]) if lead["issuer_cik"] in names else ""
    text = (f"{k:,} {what} in {when}, from Forms 4 as filed; "
            f"{'the largest' if f.get('min_value') else 'the latest'} is "
            f"{lead['owners'][0]['name']} at {lead_name}. {disclaimer}")  # fmt: skip
    widget = _table(f"Insider {what}, {when}",
                    ["Company", "Insider", "Role", "Type", "Date", "Shares", "Value", "10b5-1",
                     "Filing"], table_rows, note=_more(k))  # fmt: skip
    return DataAnswer(text, "insider_screen", [widget], citations=cites, how=how,
                      notes=["One row per Form 4, code and share class; open-market codes P "
                             "and S only. " + disclaimer])  # fmt: skip


def _filing_search(db: Session, p: Plan, today: date) -> DataAnswer:
    """Q-01: the stored sections that mention a phrase, newest first, each cited."""
    from app.services import filing_search as fs
    from app.services.section_search import section_title

    term, items, label, fam = mention_request(p.filters.get("text", "")) or ("", None, None, None)
    words = term.split()
    q = f'"{term}"' if 1 < len(words) <= 5 and '"' not in term else term
    where = f" in {label}" if label else ""
    try:
        query = fs.parse(q)
    except fs.InvalidQuery:
        return DataAnswer("Which words should I look for in the filings? Quote them, e.g. "
                          'which filings mention "going concern".', "filing_search")  # fmt: skip
    filters = fs.Filters(items=items, section=fam, filed_to=today)
    found = fs.search(db, query, filters, sort="date", limit=TABLE_ROWS)
    how = [{"endpoint": "/v1/search/filings",
            "parameters": {"q": q, **({"section": fam} if fam else {}),
                           "filed_to": today.isoformat()}}]  # fmt: skip
    if not found.hits:
        cov = "; ".join(
            f"{c['section'].replace('_', ' ')} ({c['sections']:,} sections, "
            f"{c['first_filed']} to {c['last_filed']})"
            for c in fs.coverage(db)
        )
        return DataAnswer(f"No stored filing section mentions “{term}”{where}. The search "
                          f"covers only the sections stored here: {cov}.", "filing_search",
                          how=how)  # fmt: skip
    cites: list[dict] = []
    names = {c.cik: c for c in db.scalars(select(Company).where(
        Company.cik.in_({h.row.cik for h in found.hits})))}  # fmt: skip
    rows, cos = [], []
    for h in found.hits:
        c = names.get(h.row.cik)
        name = _name(c) if c else h.row.cik
        n = _cite(cites, f"{name} {h.row.form} filed {_d(h.row.filed)}", h.row.source_url)
        if name not in cos:
            cos.append(name)
        rows.append([_cell(name), _cell(h.row.form, h.row.source_url), _cell(_d(h.row.filed)),
                     _cell(section_title(h.row.item)),
                     _cell(h.snippet + (f" [{n}]" if n else ""))])  # fmt: skip
    k = len(found.hits)
    more = " or more" if found.has_more else ""
    text = (f"{k}{more} stored filing {_plural(k, 'section', 'sections')} mention “{term}”"
            f"{where}, newest first; the most recent are from {', '.join(cos[:3])}.")  # fmt: skip
    widget = _table(f"Filings that mention “{term}”{where}",
                    ["Company", "Form", "Filed", "Section", "Passage"], rows,
                    note=(f"Showing the newest {TABLE_ROWS}." if found.has_more
                          else None))  # fmt: skip
    return DataAnswer(text, "filing_search", [widget], citations=cites, how=how,
                      notes=["Searches the filing sections stored here (10-K risk factors and "
                             "MD&A, prospectuses, earnings releases, 8-K item 5.02), not every "
                             "filing on EDGAR."])  # fmt: skip


def _one_offering(db: Session, asked: str, one: dict | None) -> DataAnswer:
    """The one Form D offering a quoted accession number names, as filed and cited."""
    from app.services import form_d
    from app.services.intel import money

    if one is None:
        through = form_d.covered_through(db)
        return DataAnswer(f"No Form D with accession number {asked} is in the Form D data sets "
                          "loaded here" + (f" (through {through.isoformat()})" if through else "")
                          + ". " + form_d.BASIS, "private_raises")  # fmt: skip
    cites: list[dict] = []
    text = form_d.describe(one, lambda lbl, url: _cite(cites, lbl, url), money, asked)
    how = [{"endpoint": f"/v1/companies/{int(one['issuer']['cik'])}/private-raises",
            "parameters": {}}]  # fmt: skip
    return DataAnswer(text, "private_raises", citations=cites, how=how)


def _private_raises(db: Session, p: Plan, today: date) -> DataAnswer:
    """D-15: Form D offerings, largest first, each cited to its filing. Self-reported."""
    from app.services import form_d

    asked, one = form_d.offering_for(db, p.filters.get("text", ""))
    if asked:  # an Ask link from the screener quotes the offering's accession number
        return _one_offering(db, asked, one)
    f = private_raise_filters(p.filters.get("text", ""), today)
    # "raised" is the amount sold (cumulative on the latest filing of each offering, so an
    # amended offering counts once), never the offering size; an indefinite size is unknown
    items, _ = form_d.search(db, f.get("industry"), None, None, f.get("start"), f.get("end"),
                             limit=500, min_sold=f.get("min_amount"), order="sold")  # fmt: skip
    what = (f"{f['industry'].lower()} " if f.get("industry") else "") + "offerings"
    # the asked threshold is the question's, not a filed figure: written short ($50M)
    floor = f" of ${_short(f['min_amount'])} or more" if f.get("min_amount") else ""
    when = f["label"] if f["label"].startswith(("from", "this")) else f"in {f['label']}"
    left_out = form_d.suspect_count(db, f.get("industry"), f.get("start"), f.get("end"),
                                    f.get("min_amount"))  # fmt: skip
    through = form_d.covered_through(db)
    cover = (f" The Form D data sets loaded here run through {through.isoformat()}."
             if through and f.get("end") and f["end"] > through else "")  # fmt: skip
    if left_out:
        cover += (f" {left_out} {_plural(left_out, 'offering', 'offerings')} with an implausible "
                  "self-reported amount left out.")  # fmt: skip
    if not items:
        return DataAnswer(f"No Form D notice for {what}{floor} was filed {when} in the data "
                          f"loaded here.{cover} {form_d.BASIS}", "private_raises")  # fmt: skip
    cites: list[dict] = []
    parts = []
    for i in items[:5]:
        lf = i["latest_filing"]
        n = _cite(cites, f"{i['issuer']['name']}, Form {lf['form']} filed {lf['filed_date']}",
                  lf["source_url"])  # fmt: skip
        size = (_money(i["total_offering_amount"]) if i["total_offering_amount"] is not None
                else "indefinite")  # fmt: skip
        sold = _money(i["total_amount_sold"]) if i["total_amount_sold"] is not None else "not given"
        parts.append(f"{i['issuer']['name']}, {sold} sold (offering size {size}) [{n}]")
    n_all = f"{len(items)}{'+' if len(items) >= 500 else ''}"
    text = (f"{n_all} {_plural(len(items), 'issuer', 'issuers')} reported selling {what}"
            f"{floor} on a Form D filed {when}. The largest by amount sold: " + "; ".join(parts)
            + "." + cover
            + " " + form_d.BASIS)  # fmt: skip
    rows = [[_cell(i["issuer"]["name"]), _cell(i["industry_group"] or "—"),
             _cell(_money(i["total_offering_amount"]) if i["total_offering_amount"] is not None
                   else "Indefinite"),
             _cell(_money(i["total_amount_sold"]) if i["total_amount_sold"] is not None else "—"),
             _cell(i["first_sale_date"] or "—"),
             _cell(i["latest_filing"]["filed_date"], i["latest_filing"]["source_url"])]
            for i in items[:20]]  # fmt: skip
    widget = _table(f"Form D {what}{floor}, {f['label']}",
                    ["Issuer", "Industry", "Offering size", "Sold", "First sale", "Form D"], rows,
                    note=form_d.BASIS)  # fmt: skip
    how = [{"endpoint": "/v1/private-raises", "parameters": {
        k: (v.isoformat() if isinstance(v, date) else v) for k, v in
        (("industry", f.get("industry")), ("min_sold", f.get("min_amount")), ("order", "sold"),
         ("from", f.get("start")), ("to", f.get("end"))) if v is not None}}]  # fmt: skip
    return DataAnswer(text, "private_raises", widgets=[widget], citations=cites, how=how)


# ---- intents -------------------------------------------------------------------------------


def _dates(p: Plan, today: date) -> tuple[date, date]:
    """The plan's window: its own dates (a named year), else the last p.days days to today."""
    return p.since or today - timedelta(days=p.days), p.until or today


def _ipos(db: Session, p: Plan, today: date) -> DataAnswer:
    since, until = _dates(p, today)
    rows = db.scalars(
        select(MartCompany)
        .where(
            MartCompany.ipo_prospectus_date >= since,
            MartCompany.ipo_prospectus_date <= until,
            MartCompany.first_registration_date.is_not(None),
            MartCompany.first_registration_date
            >= MartCompany.ipo_prospectus_date - timedelta(days=730),
        )
        .order_by(MartCompany.ipo_prospectus_date.desc(), MartCompany.legal_name)
    ).all()
    n = len(rows)
    if not n:
        return DataAnswer(
            f"No company filed a final IPO prospectus (Form 424B4) {_when(p)}.", "ipos"
        )
    spacs = sum(1 for r in rows if r.sic_code == BLANK_CHECK_SIC)
    cites: list[dict] = []

    def named(r) -> str:  # each company with its own final prospectus cited (C-07)
        n = _cite(cites, f"{_name(r)}, 424B4 filed {_d(r.ipo_prospectus_date)}",
                  r.ipo_prospectus_url)  # fmt: skip
        return f"{_name(r)} [{n}]" if n else _name(r)

    recent = ", ".join(named(r) for r in rows[:3])
    text = (
        f"{n} {_plural(n, 'company', 'companies')} went public {_when(p)}, going by the "
        f"final IPO prospectus (Form 424B4) each filed after registering on Form S-1 or F-1."
    )
    if spacs:
        text += f" {spacs} of them are blank-check companies (SPACs)."
    text += f" The most recent are {recent}."
    widget = _table(
        f"Went public {_when(p)}",
        ["Company", "Ticker", "IPO prospectus", "Registered", "Latest annual revenue"],
        [
            [
                _cell(_name(r)),
                _cell(r.ticker or "—"),
                _cell(_d(r.ipo_prospectus_date), r.ipo_prospectus_url),
                _cell(f"{r.first_registration_form} {_d(r.first_registration_date)}"),
                _revenue_cell(r),
            ]
            for r in rows[:TABLE_ROWS]
        ],
        note=_more(n),
    )
    return DataAnswer(
        text,
        "ipos",
        [widget],
        ConversationContext(
            intent="ipos",
            ciks=[r.cik for r in rows[:MAX_LIST]],
            label=f"companies that went public {_when(p)}",
        ),
        [
            "A 424B4 is the final prospectus filed when an offering prices. It marks an IPO on "
            "paper; it does not confirm that trading began."
        ],
        citations=cites,
        how=[{"endpoint": "/v1/ipos", "parameters": {"days": p.days}}],
    )


def _filers(db: Session, p: Plan, today: date) -> DataAnswer:
    since, until = _dates(p, today)
    filed = (
        select(Filing.cik, func.max(Filing.filing_date).label("last"), func.count().label("n"))
        .where(Filing.form_type == p.form, Filing.filing_date >= since, Filing.filing_date <= until)
        .group_by(Filing.cik)
        .subquery()
    )
    rows = db.execute(
        select(MartCompany, filed.c.last, filed.c.n)
        .join(filed, filed.c.cik == MartCompany.cik)
        .order_by(filed.c.last.desc(), MartCompany.legal_name)
    ).all()
    n = len(rows)
    if not n:
        return DataAnswer(f"No company filed a {p.form} {_when(p)}.", "filers")
    text = (
        f"{n} {_plural(n, 'company', 'companies')} filed a {p.form} {_when(p)}. The most "
        f"recent are {', '.join(_name(r[0]) for r in rows[:3])}."
    )
    widget = _table(
        f"{p.form} filers, {p.window_label}",
        ["Company", "Ticker", "Latest " + p.form, "Filings"],
        [
            [_cell(_name(m)), _cell(m.ticker or "—"), _cell(_d(last)), _cell(str(k))]
            for m, last, k in rows[:TABLE_ROWS]
        ],
        note=_more(n),
    )
    return DataAnswer(
        text,
        "filers",
        [widget],
        ConversationContext(
            intent="filers",
            ciks=[m.cik for m, _, _ in rows[:MAX_LIST]],
            label=f"companies that filed a {p.form} {_when(p)}",
        ),
    )


def _filing_count(db: Session, p: Plan, today: date) -> DataAnswer:
    since, until = _dates(p, today)
    first_month = since.replace(day=1)
    filings, companies = db.execute(
        select(
            func.coalesce(func.sum(MartFilingActivity.filings), 0),
            func.coalesce(func.max(MartFilingActivity.companies), 0),
        ).where(
            MartFilingActivity.form_type == p.form,
            MartFilingActivity.month >= first_month,
            MartFilingActivity.month <= until,
        )
    ).one()
    exact = db.scalar(
        select(func.count()).where(
            Filing.form_type == p.form, Filing.filing_date >= since, Filing.filing_date <= until
        )
    )
    n = int(exact if exact is not None else filings)
    return DataAnswer(
        f"{n:,} {p.form} {_plural(n, 'filing was', 'filings were')} filed {_when(p)} "
        f"by the companies loaded here.",
        "filing_count",
    )


def _rank(db: Session, p: Plan) -> DataAnswer:
    label = METRIC_LABELS[p.metric]
    if p.metric == "revenue":
        order = (
            MartCompany.latest_revenue.asc()
            if p.order == "asc"
            else MartCompany.latest_revenue.desc()
        )
        rows = db.scalars(
            select(MartCompany)
            .where(
                MartCompany.latest_revenue.is_not(None),
                MartCompany.latest_revenue > 0,
                MartCompany.reporting_currency == "USD",
                MartCompany.periodic_active.is_(True),  # D-01: still filing its own reports
            )  # sizes compare in one currency
            .order_by(order)
            .limit(p.limit)
        ).all()
        values = [(r, (loads(r.revenue_history) or [None])[0]) for r in rows]
    else:
        # Other metrics live in the JSON column; rank the companies with revenue first.
        usd = MartCompany.reporting_currency == "USD"  # sizes compare in one currency
        has = MartCompany.latest_annual.is_not(None)
        live = MartCompany.periodic_active.is_(True)  # D-01: still filing its own reports
        pool = db.scalars(select(MartCompany).where(has, usd, live)).all()
        scored = [(r, (loads(r.latest_annual) or {}).get(p.metric)) for r in pool]
        scored = [(r, v) for r, v in scored if v and v.get("value") is not None]
        scored.sort(key=lambda x: x[1]["value"], reverse=p.order != "asc")
        values = scored[: p.limit]
    if not values:
        return DataAnswer(f"No company has a reported annual {label.lower()} loaded yet.", "rank")
    word = "smallest" if p.order == "asc" else "largest"
    top = values[0]
    amount = _money(top[1]["value"], top[1].get("unit"))
    cites: list[dict] = []
    n = _cite(cites, f"{_name(top[0])}, {label.lower()}", top[1].get("url"))
    figure = (f", {amount} for the year ended {top[1]['period_end']} [{n}]," if n
              else f" (year ended {top[1]['period_end']}),")  # fmt: skip
    text = (
        f"{_name(top[0])} has the {word} latest annual {label.lower()}{figure} among companies "
        f"reporting in US dollars (other currencies are not converted). Fiscal years differ, so "
        f"compare the period ends in the table."
    )
    widget = _table(
        f"{word.capitalize()} by latest annual {label.lower()}",
        ["Company", "Ticker", label, "Year ended", "Source"],
        [
            [
                _cell(_name(r)),
                _cell(r.ticker or "—"),
                _cell(_money(v["value"], v.get("unit"))),
                _cell(v["period_end"]),
                _cell(f"{v['form_type']} {v['filed_date']}", v.get("url")),
            ]
            for r, v in values
        ],
    )
    return DataAnswer(
        text,
        "rank",
        [widget],
        ConversationContext(
            intent="rank",
            ciks=[r.cik for r, _ in values],
            label=f"the {word} companies by {label.lower()}",
        ),
        citations=cites,
        how=[
            {"endpoint": "/v1/facts/screen", "parameters": {"metric": p.metric, "limit": p.limit}}
        ],  # fmt: skip
    )


def _list_table(db: Session, p: Plan, ctx: ConversationContext | None) -> DataAnswer:
    ciks = list(ctx.ciks) if ctx else []
    rows = {r.cik: r for r in db.scalars(select(MartCompany).where(MartCompany.cik.in_(ciks)))}
    # Companies with figures first, in the previous answer's order; the rest after them.
    listed = [rows[c] for c in ciks if c in rows]
    ordered = [r for r in listed if _series(r, p.metric)] + [
        r for r in listed if not _series(r, p.metric)
    ]
    label = METRIC_LABELS[p.metric]
    years = max(1, min(p.years, 5))
    table_rows, with_data = [], 0
    for r in ordered[:TABLE_ROWS]:
        series = _series(r, p.metric)[:years]
        if series:
            with_data += 1
        cells = [_cell(_name(r)), _cell(r.ticker or "—")]
        for k in range(years):
            v = series[k] if k < len(series) else None
            cells.append(
                _cell(
                    f"{_money(v['value'], v.get('unit'))} (FY ended {v['period_end']})",
                    v.get("url"),
                )
                if v
                else _cell("—")
            )
        table_rows.append(cells)
    n = len(ordered)
    about = ctx.label if ctx and ctx.label else "companies in the previous answer"
    shown = min(n, TABLE_ROWS)
    text = f"{label} for the {n} {about}, up to {years} fiscal years each"
    text += f" (the first {shown} are in the table)." if n > shown else "."
    missing = shown - with_data
    if missing:
        text += (
            f" {missing} of {'those' if n > shown else 'them'} have no annual report with "
            f"{label.lower()} yet; newly public companies report it first in their prospectus, "
            "so ask about one by name to read it."
        )
    widget = _table(
        f"{label}, last {years} fiscal years",
        ["Company", "Ticker"]
        + [
            ("Latest year" if k == 0 else f"{k} year{'s' if k > 1 else ''} earlier")
            for k in range(years)
        ],
        table_rows,
        note=_more(n),
    )
    return DataAnswer(
        text,
        "list_followup",
        [widget],
        ConversationContext(intent="list_followup", ciks=ciks, label=about),
    )


def _compare(db: Session, p: Plan) -> DataAnswer:
    """Each company's latest annual figure (or margin) from its own filing, cited (C-07)."""
    from app.services import intel

    comps = {c.cik: c for c in db.scalars(select(Company).where(Company.cik.in_(p.ciks)))}
    cites: list[dict] = []
    facts: list = []
    margin = p.metric.split(":", 1)[1] if p.metric.startswith("margin:") else None
    label = f"{margin} margin" if margin else METRIC_LABELS[p.metric].lower()
    parts, ends = [], set()
    for cik in p.ciks:
        c = comps.get(cik)
        if c is None:
            continue
        name = intel.display_name(c.legal_name, c.ticker, c.registrant_name)
        if margin:
            top = intel.annual_fact(db, c, "revenue", None, None)
            part = intel._MARGIN_PARTS[margin]
            same = intel.annual_series(db, cik, part, None)
            num = top and next(
                (f for f in same if f.period_end == top.period_end and f.unit == top.unit), None
            )
            if top is None or num is None or not top.value:
                parts.append(f"{name}: not available from the filings loaded here")
                continue
            n = _cite(cites, f"{name}, {top.form_type} filed {top.filed_date}", top.source_url)
            facts += [(num, n), (top, n)]
            pct = float(num.value) / float(top.value) * 100
            parts.append(f"{name} {pct:.1f}% (year ended {top.period_end}) [{n}]")
            ends.add(top.period_end.isoformat()[5:])
            continue
        f = intel.annual_fact(db, c, p.metric, None, None)
        if f is None:
            parts.append(f"{name} not reported")
            continue
        n = _cite(cites, f"{name}, {f.form_type} filed {f.filed_date}", f.source_url)
        facts.append((f, n))
        parts.append(f"{name} {intel.display(f.value, p.metric, f.unit)} (year ended "
                     f"{f.period_end}) [{n}]")  # fmt: skip
        ends.add(f.period_end.isoformat()[5:])
    text = f"Latest annual {label}: " + "; ".join(parts) + "."
    if margin:
        text += f" Each margin is {label.split()[0]} income over revenue, derived from the filing."
    if len(ends) > 1:
        text += " Their fiscal years end in different months, so the years do not line up exactly."
    widgets = []
    if not margin:
        table = _list_table(
            db,
            Plan("list_followup", metric=p.metric, years=p.years),
            ConversationContext(intent="compare", ciks=p.ciks, label="companies compared"),
        )
        n_years = max(1, min(p.years, 5))
        table.widgets[0]["title"] = f"{METRIC_LABELS[p.metric]}, last {n_years} fiscal years"
        widgets = table.widgets
    return DataAnswer(
        text,
        "compare",
        widgets,
        ConversationContext(intent="compare", ciks=p.ciks, label="the companies compared"),
        citations=cites,
        facts=facts,
        names={
            c.cik: intel.display_name(c.legal_name, c.ticker, c.registrant_name)
            for c in comps.values()
        },
        how=[
            {
                "endpoint": f"/v1/companies/{cik}/facts",
                "parameters": {
                    "metric": f"{margin}_margin" if margin else p.metric,
                    "period": "annual",
                },
            }
            for cik in p.ciks
        ],
    )


def _screen(db: Session, p: Plan) -> DataAnswer:
    """C-04: the companies matching a screen's criteria, from each one's latest annual figures,
    every figure cited to its filing; the parsed criteria are returned to show and edit."""
    from app.services.intel import money

    f = p.filters
    q = select(MartCompany).where(MartCompany.reporting_currency == "USD",
                                  MartCompany.latest_annual.is_not(None))  # fmt: skip
    if "sic_range" in f:
        lo, hi = f["sic_range"]
        q = q.where(MartCompany.sic_code >= lo, MartCompany.sic_code <= hi)
    rows = []
    for r in db.scalars(q):
        latest = loads(r.latest_annual) or {}
        rev, op = latest.get("revenue"), latest.get("operating_income")
        gp, ni = latest.get("gross_profit"), latest.get("net_income")
        if not rev or not rev.get("value"):
            continue
        margins = {}
        for kind, part in (("operating", op), ("gross", gp), ("net", ni)):
            if (
                part
                and part.get("value") is not None
                and part.get("period_end") == rev["period_end"]
            ):
                margins[kind] = part["value"] / rev["value"] * 100
        ok = True
        if rev["value"] < f.get("min_revenue_usd", float("-inf")):
            ok = False
        if f.get("min_net_income_usd") is not None and (
            not ni or ni.get("value") is None or ni["value"] < f["min_net_income_usd"]
        ):
            ok = False
        for kind in ("operating", "gross", "net"):
            need = f.get(f"min_{kind}_margin_pct")
            if need is not None and (kind not in margins or margins[kind] <= need):
                ok = False
        if ok:
            rows.append((r, rev, margins))
    rows.sort(key=lambda x: -x[1]["value"])
    crit = []
    if "industry" in f:
        crit.append(f"{f['industry']} (SIC {f['sic_range'][0]}-{f['sic_range'][1]})")
    if "min_revenue_usd" in f:
        crit.append(f"revenue over {money(f['min_revenue_usd'], 'USD')}")
    if "min_net_income_usd" in f:
        crit.append(f"net income over {money(f['min_net_income_usd'], 'USD')}")
    for kind in ("operating", "gross", "net"):
        if f"min_{kind}_margin_pct" in f:
            crit.append(f"{kind} margin above {f[f'min_{kind}_margin_pct']:g}%")
    scope = ("US-dollar reporters by their latest annual report; the country of the company "
             "is not filtered")  # fmt: skip
    cites: list[dict] = []
    if not rows:
        text = f"No company matches {', '.join(crit)} ({scope})."
    else:
        parts = []
        for r, rev, margins in rows[:3]:
            n = _cite(cites, f"{_name(r)}, annual report", rev.get("url"))
            m = f", operating margin {margins['operating']:.1f}%" if "operating" in margins else ""
            parts.append(f"{_name(r)} {money(rev['value'], 'USD')} revenue{m} [{n}]" if n
                         else _name(r))  # fmt: skip
        text = (f"{len(rows)} {_plural(len(rows), 'company matches', 'companies match')} "
                f"{', '.join(crit)} ({scope}). The largest by revenue: " + "; ".join(parts)
                + ".")  # fmt: skip
    widget = _table(
        f"Screen: {', '.join(crit)}",
        ["Company", "Ticker", "Revenue", "Operating margin", "Year ended"],
        [[_cell(_name(r)), _cell(r.ticker or "—"),
          _cell(money(rev["value"], "USD"), rev.get("url")),
          _cell(f"{margins['operating']:.1f}%" if "operating" in margins else "—"),
          _cell(rev["period_end"])] for r, rev, margins in rows[:TABLE_ROWS]],
        note=_more(len(rows)),
    )  # fmt: skip
    screen = {"type": "screen", "parameters": f, "matches": len(rows), "scope": scope}
    return DataAnswer(
        text, "screen", [screen, widget],
        ConversationContext(intent="screen", ciks=[r.cik for r, _, _ in rows[:MAX_LIST]],
                            label="the companies in the screen"),
        citations=cites,
        how=[{"endpoint": "/v1/facts/screen", "parameters": {"metric": "revenue"},
              "filters": f, "note": "filters applied to each company's latest annual figures"}],
    )  # fmt: skip


def compared_companies(db: Session, text: str) -> list[Company]:
    """The companies a comparison names: "Apple and Microsoft", "AAPL vs MSFT", "Apple, Amazon,
    Netflix". Each part must name a company clearly on its own."""
    from app.services.intel import resolve_company

    found: list[Company] = []
    separators = r"\b(?:and|vs\.?|versus|against|with|to|compare|compared|comparison)\b|,|&|/"
    for part in re.split(separators, text, flags=re.IGNORECASE):
        if len(part.strip()) < 2:
            continue
        c = resolve_company(db, part)
        if c is not None and all(c.cik != f.cik for f in found):
            found.append(c)
    return found[:6]


# ---- helpers -------------------------------------------------------------------------------


def _series(r: MartCompany, metric: str) -> list[dict]:
    """The metric by fiscal year, newest first: {value, period_end, url}. Revenue has its own
    history in the company mart; the other metrics come from the per-year mart (B-01: they
    used to give only the latest year)."""
    if metric == "revenue":
        return loads(r.revenue_history) or []
    db = object_session(r)
    years = []
    if db is not None:
        for y in db.scalars(select(MartCompanyPeriod).where(MartCompanyPeriod.cik == r.cik)
                            .order_by(MartCompanyPeriod.period_end.desc())):  # fmt: skip
            value = getattr(y, metric, None)
            if value is not None:
                url = (loads(y.sources) or {}).get(metric)
                years.append({"value": float(value), "period_end": y.period_end.isoformat(),
                              "url": url, "unit": y.currency or "USD"})  # fmt: skip
    if years:
        return years
    latest = (loads(r.latest_annual) or {}).get(metric)
    return [latest] if latest else []


def _revenue_cell(r: MartCompany) -> dict:
    v = (loads(r.revenue_history) or [None])[0]
    if not v:
        return _cell("no annual report yet" if not r.latest_annual_report_date else "—")
    return _cell(f"{_money(v['value'], v.get('unit'))} (FY ended {v['period_end']})", v.get("url"))


def _table(title: str, columns: list[str], rows: list[list[dict]], note: str | None = None) -> dict:
    return {"type": "table", "title": title, "columns": columns, "rows": rows, "note": note}


def _cell(text: str, url: str | None = None) -> dict:
    # Links go only to filings on sec.gov.
    if url and url.startswith("https://www.sec.gov/"):
        return {"text": text, "url": url}
    return {"text": text}


def _more(n: int) -> str | None:
    return f"Showing {TABLE_ROWS} of {n}." if n > TABLE_ROWS else None


def _name(r) -> str:
    from app.services.intel import display_name

    return display_name(r.legal_name, getattr(r, "ticker", None))


def _d(d: date | None) -> str:
    return d.isoformat() if d else "—"


def _money(v: float | None, currency: str | None = "USD") -> str:
    """$1.2 billion for USD; "EUR 36.8 billion" in any other reporting currency (D-04)."""
    if v is None:
        return "—"
    sym = "$" if currency in (None, "USD") else f"{currency} "
    a, s = abs(v), f"\u2212{sym}" if v < 0 else sym  # the minus sign before the currency
    if a >= 1e12:  # JPY, KRW, TWD reporters
        return f"{s}{a / 1e12:,.1f} trillion"
    if a >= 1e9:
        return f"{s}{a / 1e9:,.1f} billion"
    if a >= 1e6:
        return f"{s}{a / 1e6:,.1f} million"
    return f"{s}{a:,.0f}"


def _when(p: Plan) -> str:
    label = p.window_label
    return label if label.startswith(("this ", "today", "yesterday", "from ")) else f"in {label}"


def _plural(n: int, one: str, many: str) -> str:
    return one if n == 1 else many


def _window(text: str, today: date | None = None) -> tuple[int, str]:
    """Days back from today and the label for a relative window ("last 30 days", "this year");
    today is the caller's (C-17: tests pin it), the clock only when none is given."""
    m = _WINDOW.search(text)
    if not m:
        return DEFAULT_WINDOW_DAYS, "the last 6 months"
    if m.group(4):
        return (0 if m.group(4).lower() == "today" else 1), m.group(4).lower()
    if m.group(3):
        # "This year" starts on January 1, "this week" on Monday.
        unit, today = m.group(3).lower(), today or date.today()
        start = {
            "week": today - timedelta(days=today.weekday()),
            "month": today.replace(day=1),
            "quarter": today.replace(month=(today.month - 1) // 3 * 3 + 1, day=1),
            "year": today.replace(month=1, day=1),
        }[unit]
        return (today - start).days, f"this {unit}"
    raw, unit = (m.group(1) or "1").lower(), m.group(2).lower()
    count = int(raw) if raw.isdigit() else _NUMBERS.get(raw, 1)
    count = max(1, min(count, 120))
    days = int(round(count * _UNIT_DAYS[unit]))
    return days, (f"the last {unit}" if count == 1 else f"the last {count} {unit}s")


def _metric(text: str) -> str | None:
    for metric, pattern in _METRICS:
        if pattern.search(text):
            return metric
    return None


def _years(text: str) -> int | None:
    m = re.search(r"\b(\d+|[a-z]+)\s+(?:fiscal\s+)?years?\b", text, re.IGNORECASE)
    if not m:
        return None
    raw = m.group(1).lower()
    n = int(raw) if raw.isdigit() else _NUMBERS.get(raw)
    return max(1, min(n, 5)) if n else None


def _top_n(text: str) -> int:
    m = re.search(r"\btop\s+(\d+|[a-z]+)\b", text, re.IGNORECASE)
    if m:
        raw = m.group(1).lower()
        n = int(raw) if raw.isdigit() else _NUMBERS.get(raw, 10)
        return max(1, min(n, 50))
    return 10


def strongly_named(db: Session, text: str) -> Company | None:
    """A company the question names clearly (ticker in capitals, CIK, or a capitalised name):
    such a question stays on that company even if it also says "filings" or "IPO"."""
    from app.services.intel import resolve_company

    return resolve_company(db, text, follow_up=True)


def _funds(db: Session, p: Plan, today: date) -> DataAnswer:
    """Q-02: funds' 13F moves: the activity list, one manager's buys or sales, or one company's
    fund activity (with the same split and structural guards)."""
    from app.services import fund_managers as fm

    f = p.filters
    q = fm.latest_quarter(db, today)
    if q is None:
        return DataAnswer("No Form 13F quarter is loaded yet.", "funds")
    lag = f" {fm.LAG} {fm.DISCLAIMER}"
    when = f"the quarter to {q.isoformat()}"
    if f["kind"] == "activity":
        rows, left = fm.activity(db, q, f["direction"], 20, TABLE_ROWS)
        verb = "bought" if f["direction"] == "bought" else "sold"
        how = [{"endpoint": "/v1/managers/activity",
                "parameters": {"direction": f["direction"], "quarter": q.isoformat()}}]  # fmt: skip
        if not rows:
            return DataAnswer(f"No company qualifies for {when}.{lag}", "funds", how=how)
        table = _table(f"Most {verb} by funds, {when}",
                       ["Company", "Class", "Net managers", "New", "Added", "Reduced", "Exited",
                        "Shares change"],
                       [[_cell(r["issuer"]["name"] or r["issuer"]["cik"]), _cell(r["class_label"]),
                         _cell(f"{r['net_managers']:+,}"), _cell(str(r["managers_new"])),
                         _cell(str(r["managers_added"])), _cell(str(r["managers_reduced"])),
                         _cell(str(r["managers_exited"])),
                         _cell("—" if r["shares_change_pct"] is None
                               else f"{r['shares_change_pct']:+.1f}%")] for r in rows])  # fmt: skip
        top = ", ".join(r["issuer"]["name"] or r["issuer"]["cik"] for r in rows[:3])
        named = "; ".join(f"{x['name']} ({x['reason']})" for x in left[:3])
        note = (f"Left out: {len(left)} companies whose managers' total shares doubled or halved "
                f"(mergers, listings, splits), e.g. {named}.") if left else None  # fmt: skip
        return DataAnswer(f"Most {verb} by funds in {when}, by managers opening or adding against "
                          f"reducing or exiting: {top}.{lag}", "funds", [table], how=how,
                          notes=[note] if note else [])  # fmt: skip
    if f["kind"] == "manager":
        found, _ = fm.search(db, f["who"], 3)
        found = [m for m in found if m["latest_quarter"] == q] or found
        if not found:
            return DataAnswer(f"No 13F manager named \u201c{f['who']}\u201d is stored.", "funds")
        m = found[0]
        port, _ = fm.cached_view(db, m["cik"], q, None)
        params = {"quarter": q.isoformat(), "sort": "change"}
        how = [{"endpoint": f"/v1/managers/{int(m['cik'])}", "parameters": params}]
        if port is None:
            nt = fm.notice(db, m["cik"], q)
            who = ", ".join(r["name"] for r in (nt or {}).get("reported_by", [])[:5])
            return DataAnswer(f"{m['name']} filed only a 13F notice for {when}; its holdings are "
                              f"reported by {who or 'other managers'}.{lag}", "funds",
                              how=how)  # fmt: skip
        want = ("reduced",) if f["sells"] else ("new", "added")
        moves = [x for x in port["positions"] if x["change"] and x["change"]["status"] in want]
        if f["sells"]:
            moves += [{"issuer": x["issuer"], "class_label": x["class_label"],
                       "change": {"status": "exited", "shares_change": -x["shares_previous"],
                                  "split_adjusted": False}, "value_usd": x["value_previous_usd"],
                       "shares": 0} for x in port["exited"]]  # fmt: skip

        def size(x):
            per = x["value_usd"] / x["shares"] if x["shares"] else 0
            return abs(x["change"]["shares_change"]) * per if per else x["value_usd"]

        moves.sort(key=lambda x: -size(x))
        cites: list[dict] = []
        url = port["filing"]["source_url"]
        n = _cite(cites, f"{m['name']} 13F for {q.isoformat()}", url)
        verb = "sold or trimmed" if f["sells"] else "bought or added"
        if not moves:
            return DataAnswer(f"{m['name']} {verb} nothing in {when} [{n}].{lag}", "funds",
                              citations=cites, how=how)  # fmt: skip
        table = _table(f"{m['name']}: {verb}, {when}",
                       ["Company", "Class", "Change", "Shares change", "Shares now"],
                       [[_cell(x["issuer"]["name"] or "—"), _cell(x["class_label"]),
                         _cell(x["change"]["status"]
                               + (" (split-adjusted)" if x["change"].get("split_adjusted")
                                  else "")),
                         _cell(f"{x['change']['shares_change']:+,.0f}"),
                         _cell(f"{x['shares']:,.0f}")] for x in moves[:TABLE_ROWS]],
                       note=_more(len(moves)))  # fmt: skip
        top = ", ".join(x["issuer"]["name"] or "—" for x in moves[:3])
        return DataAnswer(f"{m['name']} {verb} {len(moves)} positions in {when} [{n}], the "
                          f"largest {top}.{lag}", "funds", [table], citations=cites,
                          how=how)  # fmt: skip
    # who sold or bought a company: its fund activity row, and its holders view
    from app.db.models import ThirteenFActivity
    from app.services.intel import resolve_company

    c = resolve_company(db, f["company"])
    if c is None:
        return DataAnswer(f"Which company is \u201c{f['company']}\u201d? Name it by ticker or "
                          "CIK.", "funds")  # fmt: skip
    rows = list(db.scalars(select(ThirteenFActivity).where(
        ThirteenFActivity.report_period == q, ThirteenFActivity.issuer_cik == c.cik)))  # fmt: skip
    how = [{"endpoint": f"/v1/companies/{int(c.cik)}/ownership", "parameters": {}}]
    name = _name(c)
    if not rows:
        return DataAnswer(f"No 13F manager reported {name} in {when}.{lag}", "funds", how=how)
    parts = []
    for r in rows:
        if r.possible_split or fm.structural(r):
            parts.append(f"{r.class_label}: managers' total shares moved too much to compare "
                         "(a split, merger or change of security), so buyers and sellers are "
                         "not counted")  # fmt: skip
            continue
        parts.append(f"{r.class_label}: {r.managers_reduced} managers reduced and "
                     f"{r.managers_exited} exited, {r.managers_added} added and {r.managers_new} "
                     f"opened (net {r.net_managers:+,})"
                     + (f", split-adjusted {r.split}" if r.split else ""))  # fmt: skip
    return DataAnswer(f"Funds and {name} in {when}: " + "; ".join(parts) + ". Each manager's "
                      f"change is on {name}'s ownership view (/companies/{int(c.cik)}/, "
                      f"Ownership).{lag}", "funds", how=how)  # fmt: skip
