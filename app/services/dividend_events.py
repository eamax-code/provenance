"""AV-17: dividend events read from a company's own 8-K announcement (docs/contracts/
dividend-events.md), by fixed rules on date and amount phrases, never by a model.

A declaration is a sentence that says a dividend was declared (declared, declares, approved the
declaration of ...) and gives a per-share amount. The next sentence is read with it when it
carries the dates ("The dividend is payable on ... to shareholders of record on ..."). Totals
("dividends declared during 2025 totaled"), intentions, past payments and a dividend paid to a
parent company are not declarations and are skipped.
"""

from __future__ import annotations

import re
from datetime import date, timedelta

T1_FIRST_RECORD_DATE = date(2024, 5, 29)  # from here the ex-date is the record date (T+1)
MAX_EVIDENCE = 600

MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august", "september",
     "october", "november", "december"], 1)}  # fmt: skip
MONTHS |= {k[:3]: v for k, v in list(MONTHS.items())} | {"sept": 9}
_MON = r"(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?|" \
       r"sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?"  # fmt: skip
DATE = (
    rf"(?P<mon>{_MON})\s+(?P<day>\d{{1,2}})(?:st|nd|rd|th)?(?:\s*,\s*|\s+)?"
    r"(?P<year>(?:19|20)\d\d)?"
)
DATE_RE = re.compile(DATE, re.I)

DECLARE = re.compile(
    r"\b(?:declared|declares|declaring|approved\s+(?:the\s+)?(?:declaration|payment)|"
    r"approved\s+an?\s+(?:\w+\s+){0,3}dividend|announced\s+(?:the\s+)?declaration|"
    r"declaration\s+of|will\s+pay\s+(?:an?|its)\s+(?:\w+\s+){0,3}dividend|"
    r"dividend\s+of\s+[^.;]{0,60}?\bpayable\b[^.;]{0,120}?\bof\s+record|"
    r"(?:increased|raised)\s+(?:its|the)\s+(?:\w+\s+){0,3}dividend\s+to\s+\$)",
    re.I,
)
DIVIDEND = re.compile(r"\bdividends?\b", re.I)
NOT_A_DECLARATION = re.compile(
    r"\b(?:totall?ed|in\s+total|intends?|intention|expects?|anticipates?|plans?\s+to|"
    r"may\s+declare|future\s+dividends|must\s+be\s+declared|"
    r"during\s+(?:the\s+)?(?:fiscal\s+)?(?:year|quarter|20\d\d)|in\s+fiscal\s+20\d\d|"
    r"during\s+the\s+(?:first|second|third|fourth)\s+quarter|declared\s+and\s+paid|"
    r"year[- ]to[- ]date|payable\s+to\s+(?:hei|the\s+parent|its\s+parent)|"
    r"returned\b[^.;]{0,120}\bdividends|of\s+declared\s+dividends|paid\s+or\s+declared|"
    r"dividends\s+declared\s+(?:were|was|of)|(?:past|last|trailing)\s+twelve\s+months|"
    r"since\s+(?:initiating|inception|its\s+ipo|20\d\d))\b",
    re.I,
)
# an amount per share: "$0.25 per share", "$1.29 per share of common stock", "25 cents per share",
# "a dividend of $0.98, payable ..." (right after "dividend of"); never "$10 million"
PER = r"(?:per|a|for\s+each(?:\s+issued\s+and\s+outstanding)?)\s+(?:common\s+|ordinary\s+)?(?:share|unit|depositary)"  # noqa: E501
AMOUNT = re.compile(
    rf"(?:\$|US\$|USD\s?)\s?(?P<d>\d{{1,4}}(?:\.\d{{1,6}})?)(?!\s*(?:million|billion|thousand|%))"
    rf"(?P<per>\s+{PER})?|(?P<c>\d{{1,3}}(?:\.\d{{1,4}})?)\s+cents\s+{PER}",
    re.I,
)
INCREASE_TO = re.compile(r"\bfrom\s+\$\s?\d[\d.]*\s*(?:per\s+share\s+)?to\s+\$\s?(\d[\d.]*)", re.I)
# a gap between a phrase and its date: no sentence end, but the points in "$0.25" and "5:00 p.m."
GAP = r"(?:[^.;]|\.(?=\d)|(?<=\b[ap])\.(?=m\b)|(?<=\b[ap]\.m)\.)"
PAYABLE = re.compile(
    r"\b(?:payable|to\s+be\s+paid|will\s+be\s+paid|will\s+pay|paid|payment\s+will\s+be\s+made|"
    r"(?:set\s+aside\s+)?for\s+payment|"
    rf"payment\s+date)\b(?:(?!record){GAP}){{0,90}}?\b(?:on\s+|in\s+cash\s+on\s+)?{DATE}",
    re.I,
)
RECORD = re.compile(
    rf"\b(?:of\s+record|record\s+holders|holders\s+of\s+record|record\s+date)\b"
    rf"{GAP}{{0,90}}?{DATE}",
    re.I,
)
EX_DATE = re.compile(rf"\bex-?dividend\s+date\b{GAP}{{0,40}}?{DATE}", re.I)
# "On May 22, 2024, the board declared ..." (a heading or "As previously announced" may come
# first); "... declared on July 30, 2026"; "... $0.32 per share on July 30, 2026." with no dates
DECLARED_ON = re.compile(
    rf"\b(?:on|effective)\s+{DATE}\s*,(?=[^;]{{0,170}}\b(?:declared|declares|approved|"
    r"authorized|increased|raised)\b)",
    re.I,
)
DECLARED_AFTER = [
    re.compile(rf"\bdeclared\s+on\s+{DATE}", re.I),
    re.compile(rf"\bshare\s+on\s+{DATE}\s*\.?$", re.I),
]
DECLARED_THEN_ON = re.compile(
    rf"\bdeclared\b(?:(?!payable|paid|payment|record)(?:[^.;]|\.(?=\d))){{0,70}}?\bon\s+{DATE}",
    re.I,
)
SPAN_BEFORE, SPAN_AFTER = 160, 380  # the read stops this far from "declared" (tables run on)
SPECIAL = re.compile(r"\b(?:special|extra|one-time|supplemental|variable)\b", re.I)
FREQUENCY = [("quarterly", r"\bquarterly\b|\b(?:first|second|third|fourth)[- ]quarter\b"),
             ("monthly", r"\bmonthly\b"), ("semi-annual", r"\bsemi-?annual\b"),
             ("annual", r"\bannual\b(?!ized)")]  # fmt: skip
PREFERRED = re.compile(r"\bpreferred\b|\bpreference\s+shares?\b", re.I)
SERIES = re.compile(r"\bSeries\s+[A-Z]{1,2}\b")
# a sentence ends at ". " or "; " before a capital, but not after "p.m.", "Inc." and the like
SENTENCES = re.compile(
    r"(?<!\bp\.m\.)(?<!\ba\.m\.)(?<!\bInc\.)(?<!\bCo\.)(?<!\bCorp\.)(?<!\bLtd\.)"
    r"(?<!\bU\.S\.)(?<!\bNo\.)(?<!\bSt\.)(?<=[.;])\s+(?=[A-Z(“\"])"
)


def _date(m: re.Match, ref: date, past: bool = False) -> tuple[date | None, bool]:
    """(date, year_inferred). A date written without its year takes the year that puts it within
    30 days before to 300 days after `ref`; a declaration date (past) within 330 days before to 5
    days after the filing."""
    mon = MONTHS.get(m.group("mon").lower().rstrip(".")[:4].rstrip("t") if m.group("mon").lower()
                     .startswith("sept") else m.group("mon").lower().rstrip(".")[:3])  # fmt: skip
    if mon is None and m.group("mon").lower().rstrip(".") in MONTHS:
        mon = MONTHS[m.group("mon").lower().rstrip(".")]
    try:
        day = int(m.group("day"))
        if m.group("year"):
            return date(int(m.group("year")), mon, day), False
        lo, hi = (330, 5) if past else (30, 300)
        for y in (ref.year, ref.year + 1, ref.year - 1):
            d = date(y, mon, day)
            if ref - timedelta(days=lo) <= d <= ref + timedelta(days=hi):
                return d, True
    except (TypeError, ValueError):
        return None, False
    return None, False


def nyse_holidays(year: int) -> set[date]:
    """The NYSE's full-day closures (it trades on Columbus and Veterans Day, closes on Good
    Friday; a Saturday New Year's Day is not observed on the Friday before)."""
    from app.services.company_calendar import _last, _nth

    def observed(d: date, saturday_back: bool = True) -> date | None:
        if d.weekday() == 5:
            return d - timedelta(days=1) if saturday_back else None
        return d + timedelta(days=1) if d.weekday() == 6 else d

    easter = _easter(year)  # Good Friday is two days before
    days = {observed(date(year, 1, 1), saturday_back=False), _nth(year, 1, 0, 3),
            _nth(year, 2, 0, 3), easter - timedelta(days=2), _last(year, 5, 0),
            observed(date(year, 7, 4)), _nth(year, 9, 0, 1), _nth(year, 11, 3, 4),
            observed(date(year, 12, 25))}  # fmt: skip
    if year >= 2022:
        days.add(observed(date(year, 6, 19)))
    days |= SPECIAL_CLOSURES.get(year, set())
    return {x for x in days if x is not None}


SPECIAL_CLOSURES = {2018: {date(2018, 12, 5)}, 2025: {date(2025, 1, 9)}}  # national mourning


def _easter(year: int) -> date:
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = (a + 11 * h + 22 * m) // 451
    month, day = divmod(h + m - 7 * n + 114, 31)
    return date(year, month, day + 1)


def previous_trading_day(d: date) -> date:
    d -= timedelta(days=1)
    hol = nyse_holidays(d.year)
    while d.weekday() >= 5 or d in hol:
        d -= timedelta(days=1)
    return d


def ex_date(stated: date | None, record: date | None) -> dict | None:
    if stated:
        return {"date": stated.isoformat(), "derived": False, "basis": "stated"}
    if record is None:
        return None
    if record >= T1_FIRST_RECORD_DATE:
        basis = "the record date (T+1 settlement, record dates from 2024-05-29)"
        return {"date": record.isoformat(), "derived": True, "basis": basis}
    return {"date": previous_trading_day(record).isoformat(), "derived": True,
            "basis": "the NYSE business day before the record date (T+2 settlement, record "
                     "dates through 2024-05-28)"}  # fmt: skip


def _preferred(sentence: str) -> bool:
    """A preferred dividend names its preferred stock next to the declaration: from "dividend"
    to just past the amount ("a dividend on its Series A Preferred Stock of $16.875"), not
    anywhere in a run-on line ("Dividends paid: $59.2 million (preferred) ...")."""
    m = DECLARE.search(sentence)
    d = DIVIDEND.search(sentence, m.start() if m else 0) or DIVIDEND.search(sentence)
    if not d:
        return False
    a = AMOUNT.search(sentence, d.start())
    end = a.end() + 80 if a else d.end() + 160
    return bool(PREFERRED.search(sentence[max(0, d.start() - 40) : end]))


def _amount(sentence: str) -> float | None:
    inc = INCREASE_TO.search(sentence)
    if inc:
        return float(inc.group(1).rstrip("."))
    # the declaring clause first ("Increased annual base dividend by 5% to $4.20 per share;
    # declared Q4 2025 base cash dividend of $1.05 per share"), then from "dividend", then all
    d = DECLARE.search(sentence)
    clause = sentence[d.start() :] if d else sentence
    after = sentence[DIVIDEND.search(sentence).start() :] if DIVIDEND.search(sentence) else sentence
    for text in (clause, after, sentence):
        for m in AMOUNT.finditer(text):
            if m.group("c"):
                if re.search(
                    r"\b(?:prior|previous|last)\b[^$]{0,40}$",
                    text[max(0, m.start() - 50) : m.start()],
                    re.I,
                ):
                    continue
                return round(float(m.group("c")) / 100, 6)
            # a dollar figure counts with "per share", or straight after "dividend of"
            before = text[max(0, m.start() - 14) : m.start()].lower()
            if re.search(
                r"\b(?:prior|previous|last|current)\b[^$]{0,40}$",
                text[max(0, m.start() - 50) : m.start()],
                re.I,
            ):
                continue  # "a 5% increase over the prior quarterly dividend of $0.95"
            if m.group("per") or re.search(r"dividend\s+of\s*$", before):
                return float(m.group("d"))
    return None


def parse(text: str, filed: date) -> tuple[list[dict], int]:
    """(events, skipped): every declaration in a document's text, and the count of declaring
    sentences skipped (no single per-share amount, or several amounts without a class each)."""
    t = " ".join(text.split())
    sentences = []
    for s in SENTENCES.split(t):  # bullets and table runs end a sentence too; long ones are cut
        for part in re.split(r"\s*[•▪●]\s*|\s\|\s", s):
            m = DECLARE.search(part)
            if m:
                part = part[max(0, m.start() - SPAN_BEFORE) : m.end() + SPAN_AFTER]
            sentences.append(part)
    events, skipped, seen = [], 0, set()
    for i, s in enumerate(sentences):
        if not (DECLARE.search(s) and DIVIDEND.search(s)) or NOT_A_DECLARATION.search(s):
            continue
        amount = _amount(s)
        if amount is None:
            skipped += 1
            continue
        window = s
        for nxt in sentences[i + 1 : i + 3]:  # "The dividend is payable on ... of record on ..."
            if not re.search(r"\b(?:payable|record|ex-?dividend|dividends?)\b", nxt, re.I):
                break
            if DECLARE.search(nxt) and _amount(nxt) is not None:
                break  # the next declaration
            window = f"{window} {nxt}"
            if re.search(r"\b(?:payable|record)\b", nxt, re.I):
                break
        # "On May 22, 2024, the board declared ..."; "declared a second quarter 2025 dividend on
        # March 4, 2025 of $2.38"; with no other date in it, "... $0.32 per share on July 30"
        on = DECLARED_ON.search(s) or DECLARED_THEN_ON.search(s)
        if not on and not PAYABLE.search(s) and not RECORD.search(s):
            on = next((m for rx in DECLARED_AFTER if (m := rx.search(s))), None)
        declared, inferred = _date(on, filed, past=True) if on else (None, False)
        ref = declared or filed
        flags = [inferred]
        found = {}
        for name, rx in (("record", RECORD), ("payable", PAYABLE), ("ex", EX_DATE)):
            m = rx.search(window)
            found[name], inf = _date(m, ref) if m else (None, False)
            flags.append(inf)
        record, payable, stated_ex = found["record"], found["payable"], found["ex"]
        if not (record or payable):
            skipped += 1  # no record or payment date stated with it: not read, never guessed
            continue
        only_increase = not re.search(
            r"\b(?:declared|declares|declaring|declaration|approved|will\s+pay|payable)\b", s, re.I
        )
        if only_increase and not (record or payable):
            skipped += 1  # "increased the 2026 dividend to $1.90 per share": a rate, no dividend
            continue
        preferred = _preferred(s)
        key = (amount, record, payable, preferred)
        if key in seen:  # the same declaration repeated (a heading and its paragraph)
            continue
        seen.add(key)
        freq = next((name for name, rx in FREQUENCY if re.search(rx, s, re.I)), None)
        series = SERIES.search(s)
        events.append({
            "declared_date": declared.isoformat() if declared else None,  # as stated, never guessed
            "amount": amount, "currency": "USD",
            "security_class": "preferred" if preferred else "common",
            "series": series.group(0) if preferred and series else None,
            "kind": "special" if SPECIAL.search(s) else "regular", "frequency": freq,
            "record_date": record.isoformat() if record else None,
            "payable_date": payable.isoformat() if payable else None,
            "ex_date": ex_date(stated_ex, record),
            "year_inferred": any(flags),
            "evidence": window[:MAX_EVIDENCE],
        })  # fmt: skip
    return _merge(events), skipped


def _merge(events: list[dict]) -> list[dict]:
    """A document often states a declaration twice (a highlight, then the paragraph): one event
    per amount, class and series, the one stating the most."""

    def richness(e):
        return (sum(e[k] is not None for k in ("record_date", "payable_date", "ex_date")),
                e["declared_date"] is not None, -len(e["evidence"]))  # fmt: skip

    best: dict[tuple, dict] = {}
    for e in events:
        k = (e["amount"], e["security_class"], e["series"])
        if k not in best or richness(e) > richness(best[k]):
            best[k] = e
    return [e for e in events if best[(e["amount"], e["security_class"], e["series"])] is e]
