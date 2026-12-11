"""AV-9 and UX P2-3: the market-wide calendar (docs/contracts/market-calendar.md): what happens
across every company in a date range, from the filings and from rules.

Kinds:
- earnings: an 8-K with Item 2.02 that was filed (the release; repeats within 20 days are one
  release), and an expected date for each company still reporting: 52 weeks after its release of
  the same quarter last year, shown only for dates from today, while the company released within
  the 30-130 days before (it still reports quarterly; so a quarter already released, the latest
  release less than 30 days before, gets no expected date). Expected dates are labelled expected
  and derived. Backtest (6 Dec): within 7 days on 90.7% of 21,562 releases (large accelerated
  93.0%, smallest bucket 84.2%).
- filing_deadline: 10-K and 10-Q due dates by filer status, from the company calendar's rules
  (company_calendar._deadlines), one item per due date, form and status, with the count of
  companies and how many met it.
- late_notice: an NT 10-K, NT 10-Q or NT 20-F that was filed.
- ipo: an IPO's final prospectus (424B4) and its lock-up end (derived).
- split: a reviewed stock split taking effect (app/data/splits_reviewed.csv, day-precise dates).
"""

from __future__ import annotations

import collections
import contextvars
from datetime import date, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import Company, Filing, IpoTerms
from app.services import company_calendar as cc
from app.services.earnings import time_of_day
from app.services.intel import display_name
from app.services.releases import EARNINGS_ITEM
from app.services.sec_client import filing_index_url

KINDS = ("earnings", "filing_deadline", "late_notice", "ipo", "split")
MAX_RANGE_DAYS = 92
SAME_RELEASE_DAYS = 20  # 2.02 filings this close together are one release (a correction, an /A)
YEAR = timedelta(days=364)  # 52 weeks: the same weekday a year on
ACTIVE = (30, 130)  # days: a release this long before the expected date (still reporting)
LATE = ("NT 10-K", "NT 10-Q", "NT 20-F", "NT 10-K/A", "NT 10-Q/A")
STATUS = {"large": "large accelerated", "accelerated": "accelerated",
          "other": "non-accelerated"}  # fmt: skip
NOTES = [
    "Dated items come from the filings; derived items (filing deadlines, expected earnings "
    "dates, lock-up ends) from rules and each company's own filings, and say so.",
    "An expected earnings date is 52 weeks after the company's release of the same quarter last "
    "year. Within 7 days of the actual date for about 9 in 10 releases; not a forecast of "
    "results, and the company can move it.",
    "A filing deadline on a weekend or US federal holiday moves to the next business day.",
]


def _company(c, cik: str) -> dict:
    if c is None:
        return {"cik": cik, "name": None, "ticker": None}
    return {"cik": cik, "name": display_name(c.legal_name, c.ticker, c.registrant_name),
            "ticker": c.ticker}  # fmt: skip


def _src(cik: str, f: Filing) -> dict:
    return {"accession_number": f.accession_number, "form": f.form_type,
            "filed_date": f.filing_date.isoformat() if f.filing_date else None,
            "source_url": filing_index_url(cik, f.accession_number)}  # fmt: skip


def _release_rows(db: Session, start: date, end: date) -> list:
    q = select(  # rows of what _earnings and _src read, not ORM objects (24,000 of them)
        Filing.cik, Filing.accession_number, Filing.form_type, Filing.filing_date,
        Filing.accepted_at, Filing.items).where(
        Filing.form_type.in_(("8-K", "8-K/A")), Filing.items.like(f"%{EARNINGS_ITEM}%"),
        Filing.filing_date >= start, Filing.filing_date <= end,
    ).order_by(Filing.cik, Filing.filing_date, Filing.accession_number)  # fmt: skip
    return list(db.execute(q))


def _releases(db: Session, start: date, end: date) -> dict[str, list[Filing]]:
    """{cik: the 2.02 releases from start to end, first filing of each}."""
    rows = _inputs(db, "releases", start, end)  # start and end are the load range
    out: dict[str, list[Filing]] = collections.defaultdict(list)
    for f in rows:
        lst = out[f.cik]
        if not lst or (f.filing_date - lst[-1].filing_date).days > SAME_RELEASE_DAYS:
            lst.append(f)
    return out


def _earnings(db, start, end, today, companies) -> list[dict]:
    # actual releases in the range, and the history the expected dates come from
    hist_start = min(start, today) - YEAR - timedelta(days=ACTIVE[1] + 40)
    rel = _releases(db, hist_start, max(end, today))
    out = []
    for cik, fs in rel.items():
        dates = [f.filing_date for f in fs]
        for f in fs:
            if start <= f.filing_date <= end:
                out.append({"date": f.filing_date.isoformat(), "kind": "earnings",
                            "title": "Earnings release (8-K Item 2.02)", "derived": False,
                            "expected": False, "time_of_day": time_of_day(f.accepted_at),
                            "cik": cik, "source": _src(cik, f)})  # fmt: skip
        known = [d for d in dates if d <= today]
        if not known:
            continue
        last = known[-1]
        for f in fs:
            p = f.filing_date + YEAR
            if not (max(start, today) <= p <= end):
                continue
            if not (ACTIVE[0] <= (p - last).days <= ACTIVE[1]):
                continue  # already released, beyond next quarter, or no longer reporting
            out.append({"date": p.isoformat(), "kind": "earnings",
                        "title": "Earnings release expected", "derived": True, "expected": True,
                        "basis": f"52 weeks after the release of {f.filing_date.isoformat()} "
                                 "(the same quarter last year); the company can move it",
                        "cik": cik, "source": _src(cik, f)})  # fmt: skip
    return out


def status_of(c, form: str) -> str:
    """The filer status a deadline is grouped by: a 20-F's due date does not depend on it."""
    if form == "20-F":
        return "foreign private issuer"
    return STATUS.get(cc.category(c.filer_category) or "", "other")


def _deadlines(db, start, end, today, companies) -> list[dict]:
    reports = _inputs(db, "reports", start - timedelta(days=cc.REPORT_HISTORY_DAYS))
    groups: dict[tuple, dict] = {}
    for cik, fs in reports.items():
        c = companies.get(cik)
        if c is None:
            continue
        for item in cc._deadlines(db, c, start, end, today, reports=fs):
            form = item["title"].split(" ", 1)[0]
            status = status_of(c, form)
            key = (item["date"], form, status)
            g = groups.setdefault(key, {"date": item["date"], "kind": "filing_deadline",
                                        "derived": True, "form": form, "filer_status": status,
                                        "basis": item["basis"], "companies": 0, "met": 0,
                                        "period_ends": set()})  # fmt: skip
            g["companies"] += 1
            g["met"] += item.get("met_by") is not None
            g["period_ends"].add(item["period_end"])
    out = []
    for g in groups.values():
        ends = sorted(g.pop("period_ends"))
        span = ends[0] if len(ends) == 1 else f"{ends[0]} to {ends[-1]}"
        g["title"] = (
            f"{g['form']} due: {g['companies']} {g['filer_status']} "
            f"filer{'s' if g['companies'] != 1 else ''} (period ending {span})"
        )
        g["period_end"] = ends[-1]
        g["upcoming"] = date.fromisoformat(g["date"]) >= today
        out.append(g)
    return out


def _late(db, start, end, today, companies) -> list[dict]:
    q = select(Filing).where(Filing.form_type.in_(LATE), Filing.filing_date >= start,
                             Filing.filing_date <= end)  # fmt: skip
    return [{"date": f.filing_date.isoformat(), "kind": "late_notice",
             "title": f"{f.form_type} filed", "derived": False, "cik": f.cik,
             "source": _src(f.cik, f)} for f in db.scalars(q)]  # fmt: skip


def _ipos(db, start, end, today, companies) -> list[dict]:
    import json

    out = []
    q = select(IpoTerms).where(IpoTerms.form_type == "424B4")
    for t in db.scalars(q):
        src = {"accession_number": t.accession_number, "form": "424B4",
               "filed_date": t.filing_date.isoformat() if t.filing_date else None,
               "source_url": t.source_url}  # fmt: skip
        if t.filing_date and start <= t.filing_date <= end:
            out.append({"date": t.filing_date.isoformat(), "kind": "ipo",
                        "title": "IPO priced (final prospectus filed)", "derived": False,
                        "cik": t.cik, "source": src})  # fmt: skip
        lock = (json.loads(t.terms or "{}").get("lockup_expiry") or {}).get("value")
        if lock and start <= date.fromisoformat(lock) <= end:
            days = (json.loads(t.terms or "{}").get("lockup_days") or {}).get("value")
            out.append({"date": lock, "kind": "ipo", "title": "IPO lock-up ends",
                        "derived": True, "basis": f"{days} days after the final prospectus",
                        "cik": t.cik, "source": src})  # fmt: skip
    return out


def _splits(db, start, end, today, companies) -> list[dict]:
    from app.services import splits as splits_service
    from app.services.statements import dated_splits

    out = []
    for cik, splits in dated_splits().items():
        for s in splits:
            if s["first"] != s["last"] or not (start <= s["first"] <= end):
                continue  # a split dated to a month has no day for a calendar
            if date.fromisoformat(s["filed"]) > today:
                continue
            row = next(
                (
                    d
                    for d in splits_service.build(cik)["data"]
                    if d["ratio"] == s["hint"] and d["effective_date"] == s["date"]
                ),
                None,
            )
            if row is None:
                continue
            out.append({"date": s["date"], "kind": "split",
                        "title": f"{'Reverse' if row['kind'] == 'reverse' else 'Stock'} split "
                                 f"{s['hint']} takes effect", "derived": False, "cik": cik,
                        "ratio": s["hint"], "source": {
                            "accession_number": row["disclosed"]["accession_number"],
                            "form": row["disclosed"]["form"],
                            "filed_date": row["disclosed"]["filed_date"],
                            "source_url": row["disclosed"]["source_url"]}})  # fmt: skip
    return out


BUILDERS = {"earnings": _earnings, "filing_deadline": _deadlines, "late_notice": _late,
            "ipo": _ipos, "split": _splits}  # fmt: skip


CACHE_SECONDS = 600  # the same for every caller; filings land through the day
_cache: dict[tuple, tuple[float, dict]] = {}


def cached_build(db: Session, start: date, end: date, kinds: tuple[str, ...],
                 today: date) -> dict:  # fmt: skip
    """build(), kept CACHE_SECONDS per range, kinds and day (a market calendar takes seconds)."""
    import copy
    import time

    key = (start, end, kinds, today)
    hit = _cache.get(key)
    if hit is not None and time.monotonic() - hit[0] < CACHE_SECONDS:
        return copy.deepcopy(hit[1])
    body = build(db, start, end, kinds, today)
    if len(_cache) > 32:
        _cache.clear()
    _cache[key] = (time.monotonic(), body)
    return copy.deepcopy(body)


def reset_cache() -> None:
    _cache.clear()
    _inputs_cache.clear()


# -- inputs shared by the weeks of the keyless window (PM, 11 Dec: p95 under 300 ms a week) ----
# An uncached week took 1.7 s, most of it three loads every week repeats: the companies, the
# periodic reports from 500 days back (for the deadlines) and the 2.02 releases from about 14
# months back (for the expected dates). They are loaded once per CACHE_SECONDS for the whole
# keyless window (7 days back to 30 ahead) and each week takes exactly the rows its own load would
# return. A range outside the window loads its own, as before.
KEYLESS_BACK, KEYLESS_AHEAD = 7, 30
_inputs_cache: dict[tuple, tuple[float, Any]] = {}


def _window(kind: str, today: date) -> tuple[date | None, date | None]:
    """The load range that covers every week of the keyless window: reports by report_date
    from 500 days before its first day (company_calendar.report_filings); releases by
    filing_date over _earnings' history range for its first and last days."""
    w_start, w_end = today - timedelta(days=KEYLESS_BACK), today + timedelta(days=KEYLESS_AHEAD)
    if kind == "reports":
        return w_start - timedelta(days=cc.REPORT_HISTORY_DAYS), None
    if kind == "releases":
        return (min(w_start, today) - YEAR - timedelta(days=ACTIVE[1] + 40), max(w_end, today))
    return None, None


def _load(db: Session, kind: str, lo: date | None, hi: date | None):
    if kind == "companies":
        rows = db.execute(select(Company.cik, Company.legal_name, Company.ticker,
                                 Company.registrant_name, Company.filer_category))  # fmt: skip
        return {r.cik: r for r in rows}
    if kind == "reports":
        return cc.report_filings(db, None, lo + timedelta(days=cc.REPORT_HISTORY_DAYS))
    return _release_rows(db, lo, hi)


def _inputs(db: Session, kind: str, lo: date | None = None, hi: date | None = None):
    """kind's rows for the load range [lo, hi] (hi None: open): exactly what its own load
    returns, from the window's cached load when the range falls inside it."""
    import time

    today = _today.get() or date.today()
    w_lo, w_hi = _window(kind, today)
    if kind != "companies" and not (w_lo <= lo and (w_hi is None or (hi is not None
                                                                     and hi <= w_hi))):  # fmt: skip
        return _load(db, kind, lo, hi)  # outside the keyless window: its own load, as before
    key = (kind, today)
    hit = _inputs_cache.get(key)
    if hit is None or time.monotonic() - hit[0] >= CACHE_SECONDS:
        hit = (time.monotonic(), _load(db, kind, w_lo, w_hi))
        for old in [k for k in _inputs_cache if k[1] != today]:
            _inputs_cache.pop(old, None)  # a past day's window
        _inputs_cache[key] = hit
    data = hit[1]
    if kind == "companies":
        return data
    if kind == "reports":  # each company's reports as report_filings(start) selects them
        out = {}
        slack = lo - cc.REPORT_FILED_SLACK
        for cik, fs in data.items():
            kept = [f for f in fs if f.report_date >= lo and f.filing_date >= slack]
            if kept:
                out[cik] = kept
        return out
    return [f for f in data if lo <= f.filing_date <= hi]


# the day build() is computing for (the cache key of its inputs)
_today: contextvars.ContextVar[date | None] = contextvars.ContextVar("calendar_today", default=None)


def build(db: Session, start: date, end: date, kinds: tuple[str, ...], today: date) -> dict:
    token = _today.set(today)
    try:
        return _build(db, start, end, kinds, today)
    finally:
        _today.reset(token)


def _build(db: Session, start: date, end: date, kinds: tuple[str, ...], today: date) -> dict:
    # every company, once, with only what the items need (names, filer status)
    companies = _inputs(db, "companies")
    items = []
    for kind in kinds:
        items += BUILDERS[kind](db, start, end, today, companies)
    for it in items:
        cik = it.pop("cik", None)
        if cik is not None:
            it["company"] = _company(companies.get(cik), cik)
    order = {k: i for i, k in enumerate(KINDS)}
    items.sort(key=lambda i: (i["date"], order[i["kind"]], (i.get("company") or {}).get("name")
                              or "", i.get("form") or ""))  # fmt: skip
    counts = collections.Counter(i["kind"] for i in items)
    return {
        "from": start.isoformat(),
        "to": end.isoformat(),
        "kinds": list(kinds),
        "counts": {k: counts.get(k, 0) for k in kinds},
        "data": items,
        "notes": list(NOTES),
    }


def _ics_text(s: str) -> str:
    """RFC 5545 TEXT: backslash, semicolon and comma escaped, a newline as \\n."""
    for a, b in (("\\", "\\\\"), (";", "\\;"), (",", "\\,"), ("\r\n", "\\n"), ("\n", "\\n")):
        s = s.replace(a, b)
    return s


def _fold(line: str) -> list[str]:
    """RFC 5545: lines of at most 75 octets, continued with a leading space."""
    out, cur = [], ""
    for ch in line:
        if len((cur + ch).encode()) > (75 if not out else 74):
            out.append(cur)
            cur = ""
        cur += ch
    out.append(cur)
    return [out[0]] + [" " + x for x in out[1:]]


def to_ics(body: dict, stamp: str) -> str:
    """The calendar as iCalendar (RFC 5545): one all-day event per item. stamp is the
    DTSTAMP (UTC, YYYYMMDDTHHMMSSZ)."""
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Provenance//Market calendar//EN",
             "CALSCALE:GREGORIAN", "X-WR-CALNAME:Provenance market calendar",
             "X-WR-CALDESC:" + _ics_text(" ".join(body.get("notes") or []))]  # fmt: skip
    for i in body["data"]:
        d = date.fromisoformat(i["date"])
        who = (i.get("company") or {}).get("name")
        summary = f"{who}: {i['title']}" if who else i["title"]
        src = i.get("source") or {}
        uid = "-".join(str(x) for x in (i["date"], i["kind"], src.get("accession_number")
                                        or f"{i.get('form')}-{i.get('filer_status')}"))  # fmt: skip
        desc = " ".join(x for x in (i.get("basis"), src.get("source_url")) if x)
        event = ["BEGIN:VEVENT", f"UID:{uid}@provenance", f"DTSTAMP:{stamp}",
                 f"DTSTART;VALUE=DATE:{d:%Y%m%d}",
                 f"DTEND;VALUE=DATE:{d + timedelta(days=1):%Y%m%d}",
                 f"SUMMARY:{_ics_text(summary)}", f"CATEGORIES:{i['kind']}"]  # fmt: skip
        if desc:
            event.append(f"DESCRIPTION:{_ics_text(desc)}")
        if src.get("source_url"):
            event.append(f"URL:{src['source_url']}")
        event.append("END:VEVENT")
        lines += event
    lines.append("END:VCALENDAR")
    return "\r\n".join(x for line in lines for x in _fold(line)) + "\r\n"
