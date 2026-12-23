"""F-001 + F-010 (QA, 22 Dec): annual figures that the same filing's other figures, or the company's
own adjacent years, show cannot be right as filed. Show less but right: the fact keeps its value and
becomes "unit_doubtful" (S-06's status: left out of ratios, screens and per-share maths), with a
note naming the check. Nothing is rescaled. Rules (fixed before the census, provenance-review
2026-12-22/f001/rules.md):

- S: a weighted share count W against the same filing's cover count C (dei shares outstanding):
  C / W within 500-2,000 or 500,000-2,000,000, and the same filing's EPS E and net income N, in one
  currency, give |E x C / N| within 0.5-2: the cover is the corroborated count (McDonald's 716.4
  diluted shares beside a cover of 710,398,642). A wrong cover (Packaging Corp) never is.
Round 2 (22 Dec; final): witnesses share the fact's currency (a filing reporting in CNY and USD
gives two sets: round 1 compared CNY gross profit with USD revenue); the adjacent-years jump (J)
and the cover-without-EPS case (S(b)) are dropped. The EPS (E) and gross-profit (G) checks failed
their census slices (a two-class SPAC EPS; a gross profit after a biological-assets gain, and one
beside a component revenue) and wait for after launch (TODO F-010b).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import FinancialFact

STATUS = "unit_doubtful"
SINCE = date(2021, 1, 1)
SHARES = ("shares_diluted_weighted", "shares_basic_weighted")
EPS_OF = {"eps_diluted": "shares_diluted_weighted", "eps_basic": "shares_basic_weighted"}
CHECKED = SHARES
WITNESSES = ("net_income", "shares_outstanding") + tuple(EPS_OF)
NOTES = {
    "SQ": "about {f:,.0f} times below the same filing's cover share count, which the period's EPS "
          "and net income agree with",
    "S": "about {f:,.0f} times below the same filing's cover share count, which its EPS and net "
         "income agree with",
}  # fmt: skip


def scale_band(ratio: float) -> bool:
    """1,000 or 1,000,000 times, within a factor of two."""
    return 500 <= ratio <= 2_000 or 500_000 <= ratio <= 2_000_000


def near_one(ratio: float) -> bool:
    return 0.5 <= ratio <= 2


def adjacent(series: dict[date, float], end: date) -> list[float]:
    """The values for the fiscal years just before and after (ends 330 to 400 days apart)."""
    return [v for e, v in series.items() if 330 <= abs((e - end).days) <= 400]


def judge(filing: dict[str, float], metric: str, value: float,
          own: dict[str, list[float]]) -> tuple[str, float] | None:  # fmt: skip
    """(rule, factor) when the fact is implausible, else None. `filing`: the same filing's other
    figures for the period, all in the fact's currency, with the share counts and the cover
    (shares_outstanding); `own`: the same metric's adjacent-year values (same currency)."""
    if metric in SHARES and value > 0:
        cover = filing.get("shares_outstanding")
        eps = filing.get(metric.replace("shares", "eps").replace("_weighted", ""))
        ni = filing.get("net_income")
        if cover and scale_band(cover / value) and eps and ni and near_one(abs(eps * cover / ni)):
            return "S", cover / value  # E x W / N is then 500 times off: the count is
        return None
    return None


def currency(unit: str | None) -> str | None:
    """The currency of a unit ("USD", "USD/shares" -> "USD"); None for share counts."""
    u = (unit or "").split("/")[0].strip().upper()
    return None if u in ("", "SHARES", "PURE") else u


PERIOD_CLASSES = ("annual", "quarterly", "ytd")


def find(db: Session, ciks: list[str] | None = None, flagged: bool = False,
         classes: tuple[str, ...] = PERIOD_CLASSES) -> list[dict]:  # fmt: skip
    """Every implausible weighted share count filed since 2021: {id, cik, accession, metric,
    period_class, period_end, value, rule, factor, note, was}; rule S for a fiscal year, S-Q for a
    quarter or a year to date (the same filing's cover, and the period's own EPS and net income).
    Reads only. `flagged`: also read facts already marked unit_doubtful (the statements' notes
    find them again after apply)."""
    f = FinancialFact
    q = select(f.id, f.cik, f.accession_number, f.metric, f.period_class, f.period_start,
               f.period_end, f.value, f.unit, f.quality_status, f.filed_date).where(
        f.period_class.in_(classes) | (f.metric == "shares_outstanding"),
        f.metric.in_(CHECKED + WITNESSES),
        f.quality_status.in_(("ok", "partial", STATUS) if flagged else ("ok", "partial")),
        f.value.is_not(None),
        f.filed_date >= SINCE, f.accession_number.is_not(None))  # fmt: skip
    if ciks:
        q = q.where(f.cik.in_(ciks))
    # (cik, accession, start, end) -> currency (None for counts) -> metric -> value
    filings: dict[tuple, dict] = defaultdict(lambda: defaultdict(dict))
    covers: dict[tuple, float] = {}
    series: dict[tuple, dict[date, tuple]] = defaultdict(dict)  # (cik, metric, cur) -> end -> v
    facts = []
    for r in db.execute(q):
        v, cur = float(r.value), currency(r.unit)
        if r.metric == "shares_outstanding":  # the cover's count: one per filing
            covers[(r.cik, r.accession_number)] = v
            continue
        filings[(r.cik, r.accession_number, r.period_start, r.period_end)][cur][r.metric] = v
        if r.metric in CHECKED:
            facts.append((r, cur))
            old = series[(r.cik, r.metric, cur)].get(r.period_end)
            if old is None or r.filed_date >= old[0]:
                series[(r.cik, r.metric, cur)][r.period_end] = (r.filed_date, v)
    out = []
    for r, cur in facts:
        key = (r.cik, r.accession_number, r.period_start, r.period_end)
        groups = filings[key]
        counts = dict(groups.get(None, {}))
        cover = covers.get((r.cik, r.accession_number))
        if cover:
            counts["shares_outstanding"] = cover
        # a count is judged against each currency's EPS and net income; anything else against
        # its own currency's figures only
        sets = [{**g, **counts} for c, g in groups.items() if c is not None] or [counts] \
            if cur is None else [{**groups.get(cur, {}), **counts}]  # fmt: skip
        own = {r.metric: adjacent({e: x[1] for e, x in series[(r.cik, r.metric, cur)].items()},
                                  r.period_end)}  # fmt: skip
        verdict = next((v for v in (judge(w, r.metric, float(r.value), own) for w in sets) if v),
                       None)  # fmt: skip
        if verdict is None:
            continue
        rule, factor = verdict
        if r.period_class != "annual":
            rule = "SQ"
        out.append({"id": str(r.id), "cik": r.cik, "accession": r.accession_number,
                    "metric": r.metric, "period_class": r.period_class,
                    "period_end": r.period_end.isoformat(),
                    "value": float(r.value), "rule": rule, "factor": round(factor, 1),
                    "note": NOTES[rule].format(f=factor), "was": r.quality_status})  # fmt: skip
    return out


NOTE = ("Weighted shares as filed are about 1,000 or 1,000,000 times below the same filing's cover "
        "share count, which its EPS and net income agree with. Shown as filed; left out of ratios "
        "and screens.")  # fmt: skip


def siblings(db: Session, base: list[dict], flagged: bool = False) -> list[dict]:
    """F-001 (QA, 23 Dec): the same proven-wrong count filed again in another filing (a later
    10-K's comparative column, a 10-Q/A): every fact with the same CIK, metric, period end, unit
    and value as one in `base`, in any filing and year and of any status, not itself in `base`.
    Without them the site fell back to that other filing's row, showing the same wrong value (747
    periods). Each carries the rule and note of the fact it repeats. Reads only."""
    if not base:
        return []
    f = FinancialFact
    want = {(b["cik"], b["metric"], b["period_end"], b["value"]): b for b in base}
    seen = {b["id"] for b in base}
    ciks = sorted({b["cik"] for b in base})
    out = []
    for k in range(0, len(ciks), 500):
        q = select(f.id, f.cik, f.accession_number, f.metric, f.period_class, f.period_end,
                   f.value, f.unit, f.quality_status).where(
            f.cik.in_(ciks[k : k + 500]), f.metric.in_(CHECKED),
            f.value.is_not(None))  # fmt: skip
        if not flagged:  # any status but the flag itself (ambiguous_mapping rows came back too)
            q = q.where(f.quality_status != STATUS)
        for r in db.execute(q):
            b = want.get((r.cik, r.metric, r.period_end.isoformat(), float(r.value)))
            if b is None or str(r.id) in seen or currency(r.unit) is not None:
                continue
            out.append({"id": str(r.id), "cik": r.cik, "accession": r.accession_number,
                        "metric": r.metric, "period_class": r.period_class,
                        "period_end": r.period_end.isoformat(), "value": float(r.value),
                        "rule": b["rule"], "factor": b["factor"], "note": b["note"],
                        "was": r.quality_status, "repeats": b["id"]})  # fmt: skip
    return out


def candidates(db: Session, ciks: list[str] | None = None) -> list[dict]:
    """What apply sets unit_doubtful: each ok or partial count the rules find, and each repeat,
    of any status, of a found or already flagged count in another filing."""
    every = find(db, ciks, flagged=True)
    fresh = [x for x in every if x["was"] in ("ok", "partial")]
    return fresh + siblings(db, every)


def apply(db: Session, ciks: list[str] | None = None, found: list[dict] | None = None) -> int:
    """Set unit_doubtful on each candidate (a found count, ok or partial; a repeat, any status);
    returns how many changed."""
    from sqlalchemy import update

    if found is None:
        found = candidates(db, ciks)
    import uuid

    def changes(f: dict) -> bool:
        return f["was"] != STATUS and ("repeats" in f or f["was"] in ("ok", "partial"))

    ids = [uuid.UUID(i) for i in sorted({f["id"] for f in found if changes(f)})]
    for k in range(0, len(ids), 1000):
        db.execute(update(FinancialFact).where(FinancialFact.id.in_(ids[k : k + 1000]))
                   .values(quality_status=STATUS))  # fmt: skip
    return len(ids)
