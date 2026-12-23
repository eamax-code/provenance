"""F-014: total assets, total liabilities and stockholders' equity at one period end, chosen as a
set that holds together, once for every surface that shows them (the overview's statements, key
stats, the public page, /facts, /statements, and the marts behind the years table, screen,
Compare and rankings).

Each figure's own latest filing used to win alone. A filing that gives one of the three for an
earlier period end then overrode a complete set: SU Group's 20-F/A of 2 Nov 2026 dated FY2023's
equity at FY2022's year end (56,424,541; assets less liabilities is 41,661,077), XBP Global's
10-K of 2026 gave the accounting acquirer's 2023 equity beside the old entity's balance sheet.

The rule, per company, period class (annual, quarterly), unit and period end (round 5, option A;
PM 23 Dec). Where each figure's latest filing is one and the same filing, its figures are shown as
filed: nothing is mixed and nothing later contradicts them (two of the three, or a set with a gap,
included; a wrong tag inside one filing is a separate class, for after launch). Where the latest
figures come from more than one filing (a mix, or a figure superseded by a later filing), the three
are shown only as one filing's complete set that closes and that no later filing contradicts;
otherwise all three are left blank:

1. One filing supplies all three for the period.
2. It closes: assets - liabilities - equity is within one unit of the filing's own rounding (its
   figures' trailing zeros: 1 when it reports in dollars, 1,000 in thousands). No percentage
   allowance (Northwest Bancshares 2012 is 0.018% out, Medical Innovation 2011 7,000 on 2.8M).
   A gap closed by minority interests, preferred or temporary equity the same filing states would
   also pass, but those amounts are not stored, so such a set is left blank.
3. No later filing states a different figure for any of the three for that period beyond the
   coarser of the two filings' rounding units (a filing's unit: the finest of its three figures
   for the period; American Express's 10-Q of 2016 gives Q2 2015 assets 157.0B where 157,152M
   was filed). Nor does a proven mistake count: the same metric's value at another period end
   more than a week away in any filing (a shifted column: SU Group's 20-F/A puts FY2023's
   equity at FY2022), the set's figure with the sign turned, or one of a pair with the same
   amount and opposite signs in that later filing (an adjustment column: Multimedia Platforms'
   10-Q/A for June 2015).

Among the filings that pass, the latest wins; where none passes, the three are blank (Todos
Medical 2018's set, out by 1.04M; Cass 2017, revised by the next 10-K; XBP Global FY2023, Grindr,
Reinsurance Group and Callon FY2021, MiMedx 2015, Mitel 2013, Star Equity Q1 2017, Ford 2011).
"""

from __future__ import annotations

from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import FinancialFact
from app.services.fact_normalizer import ANNUAL_FORMS
from app.services.intel import PROXY_FORMS
from app.services.point_in_time import known_by

IDENTITY = ("total_assets", "total_liabilities", "stockholders_equity")
CHANGES = IDENTITY + ("net_income",)  # what counts as "changes a different figure" (2b)
# a later net income equal to a profit (with minority interests) an earlier filing gave is the
# same figure under another tag, not a change (SU Group's 20-F of 2026: FY2023 net income
# 9,803,144, its profit_loss in the 20-Fs of 2024 and 2025)
ALIASES = {"net_income": ("profit_loss",)}
FETCH = CHANGES + ("profit_loss",)
TOLERANCE = Decimal("0.001")  # rounding (a later filing in thousands), never a change
CLASSES = ("annual", "quarterly")
NOTE = (  # reworded at landing (PM, 23 Dec)
    "Total assets, total liabilities and stockholders' equity at a period end are shown only as "
    "one filing's figures; otherwise blank (F-014)."
)


def key(f: FinancialFact, own: str = "") -> tuple:
    """The company's own filing over a predecessor's (K-05), an annual report's figure over
    another form's, ok over partial, then the latest filed; the observation key breaks ties
    (M-01)."""
    return (f.cik == own if own else True, f.form_type in ANNUAL_FORMS,
            f.quality_status == "ok", f.filed_date or date.min, f.accession_number or "",
            getattr(f, "observation_key", "") or "")  # fmt: skip


def _filing(f: FinancialFact) -> tuple:
    return (f.cik, f.accession_number or f"filed:{f.filed_date}")


def _amount(f: FinancialFact) -> Decimal:
    return Decimal(str(f.value))


def _differs(a: Decimal, b: Decimal) -> bool:
    return abs(a - b) > TOLERANCE * max(abs(a), abs(b))


def choose_group(
    cands: dict[str, list], rank, trace: dict | None = None, elsewhere=None
) -> dict[str, FinancialFact | None]:
    """The rule above for one period end. cands: {metric: facts of one unit}, net income
    included where reported; rank: the preference key (key()), latest highest, its last element
    a tie-break between one filing's figures. Returns {identity metric: fact, or None for a
    figure left blank} for each identity metric with candidates.
    trace: a dict to fill with how the choice was made (for dry runs and reviews).
    elsewhere(fact) -> bool: the same value is the metric's at another period end (3)."""
    ranked = {m: sorted(cands.get(m) or [], key=rank, reverse=True) for m in FETCH}
    present = [m for m in IDENTITY if ranked[m]]
    blank = {m: None for m in present}
    latest = {m: ranked[m][0] for m in present}
    if len({_filing(f) for f in latest.values()}) <= 1:
        # A: what each figure's latest filing shows is one filing's figures, so nothing is
        # mixed and no later filing can contradict them: shown as filed, two of three or a set
        # with a gap included (a wrong tag inside one filing is not F-014's to judge)
        if trace is not None:
            trace["outcome"] = "one filing: unchanged"
        return latest

    def filed(f) -> tuple:
        return rank(f)[:-1]  # the filing's place, without the tie-break between its figures

    by_filing: dict[str, dict[tuple, FinancialFact]] = {m: {} for m in IDENTITY}
    for m in IDENTITY:
        for f in ranked[m]:
            by_filing[m].setdefault(_filing(f), f)  # each filing's preferred figure
    later_filings: dict[tuple, dict[str, FinancialFact]] = {}
    for m in IDENTITY:
        for k, f in by_filing[m].items():
            later_filings.setdefault(k, {})[m] = f
    units: dict[tuple, Decimal] = {}  # each filing's rounding unit: its finest of the three here
    for m in IDENTITY:
        for f in ranked[m]:
            step = _step(f)
            k = _filing(f)
            if step and (k not in units or step < units[k]):
                units[k] = step

    def same(f, g) -> bool:  # the same figure, within the coarser of the two filings' units
        unit = max(units.get(_filing(f), Decimal(1)), units.get(_filing(g), Decimal(1)))
        return abs(_amount(f) - _amount(g)) <= unit

    def contradicted(k: tuple, own: dict) -> tuple:
        """(1b) A later filing than k states another figure for one of own's metrics, beyond
        the coarser rounding unit and not a proven mistake. Returns (the contradicting figure or
        None, the later figures let pass: ("rounded" | proof, fact))."""
        here = max(filed(f) for f in later_filings[k].values())
        passed = []
        for k2, figures in later_filings.items():
            if k2 == k or max(filed(f) for f in figures.values()) <= here:
                continue
            pair = _adjustment_pair(figures)
            for m, f in figures.items():
                if m not in own or _amount(f) == _amount(own[m]):
                    continue
                if same(f, own[m]):
                    passed.append(("rounded", f))
                    continue
                if elsewhere is not None and elsewhere(f):
                    passed.append(("another period's value", f))
                elif _negated(f, own[m]):
                    passed.append(("own figure with the sign turned", f))
                elif m in pair:
                    passed.append(("adjustment column", f))
                else:
                    return f, passed
        return None, passed

    def note(outcome: str, passed: list, k=None) -> None:
        if trace is not None:
            trace["outcome"] = outcome
            trace["tolerated"] = sorted({why if why == "rounded" else "mistake"
                                         for why, _ in passed})  # fmt: skip
            trace["mistakes"] = [(why, f) for why, f in passed if why != "rounded"]
            if k is not None:
                trace["s"] = k

    # re-citation (PM and QA 23 Dec): the figures shown today all appear, with the same values
    # within the coarser rounding unit, in one filing: no real mix. The latest such filing is
    # cited with its own stated values (Todos 2018: -1,215,934, where -1,216,000 was shown),
    # two of three as two; three that do not close stay only with a gap that is positive and at
    # most total assets (minority interests and the like; none are stored to match it exactly)
    whole = [
        k
        for k, figures in later_filings.items()
        if set(present) <= set(figures) and all(same(figures[m], latest[m]) for m in present)
    ]
    for k in sorted(whole, key=lambda k: max(filed(f) for f in later_filings[k].values()),
                    reverse=True):  # fmt: skip
        own = {m: later_filings[k][m] for m in present}
        against, passed = contradicted(k, own)
        if against is not None:
            continue
        if len(own) == len(IDENTITY) and not _closes(own):
            gap = _amount(own[IDENTITY[0]]) - _amount(own[IDENTITY[1]]) - _amount(own[IDENTITY[2]])
            if not (0 < gap <= _amount(own[IDENTITY[0]])):
                note("re-cited set does not close, gap outside (0, assets]", passed)
                return blank
            note("re-cited to one filing, gap kept", passed, k)
            return own
        note("re-cited to one filing", passed, k)
        return own
    sets = set(by_filing[IDENTITY[0]]).intersection(*(by_filing[m] for m in IDENTITY[1:]))
    order = sorted(sets, key=lambda k: filed(by_filing[IDENTITY[0]][k]), reverse=True)
    if trace is not None:
        trace.update(filed=filed, sets=len(order))
    if not order:
        note("no filing gives all three", [])
        return blank
    reasons, last_passed = [], []
    for k in order:
        own = {m: by_filing[m][k] for m in IDENTITY}
        if not _closes(own):
            reasons.append("does not close")
            continue
        against, passed = contradicted(k, own)
        if against is not None:
            reasons.append("a later filing states another figure")
            continue
        note("shown" if k == order[0] else "shown, an earlier set", passed, k)
        return own
    note("; ".join(sorted(set(reasons))), last_passed)
    return blank


def _step(f) -> Decimal:
    """The figure's own rounding unit: 10 to the power of its trailing zeros (1 for dollars)."""
    x = abs(int(_amount(f)))
    if x == 0:
        return Decimal(0)
    digits = str(x)
    return Decimal(10) ** (len(digits) - len(digits.rstrip("0")))


def _closes(own: dict) -> bool:
    """(2): assets - liabilities - equity within one unit of the filing's own rounding (the
    finest unit its three figures share)."""
    steps = [_step(f) for f in own.values() if _amount(f) != 0]
    unit = min(steps) if steps else Decimal(1)
    gap = _amount(own[IDENTITY[0]]) - _amount(own[IDENTITY[1]]) - _amount(own[IDENTITY[2]])
    return abs(gap) <= unit


def _rounded(f, exact) -> bool:
    """f is exact's figure rounded to f's own precision (its trailing zeros), not a new one."""
    x, e = _amount(f), _amount(exact)
    if x == 0 or x == e or x != x.to_integral_value():
        return False
    zeros = len(str(abs(int(x)))) - len(str(abs(int(x))).rstrip("0"))
    step = Decimal(10) ** zeros
    if zeros < 3 or step * 10 > abs(e):  # at least thousands, and two digits kept
        return False
    return (e / step).quantize(Decimal(1), rounding="ROUND_HALF_UP") * step == x


def _negated(f, old) -> bool:
    x, e = _amount(f), _amount(old)
    return x != 0 and not _differs(x, -e)


def _adjustment_pair(figures: dict) -> set:
    """Metrics of a pair in one filing with the same amount and opposite signs (3b)."""
    out = set()
    items = list(figures.items())
    for i, (m1, f1) in enumerate(items):
        for m2, f2 in items[i + 1 :]:
            a, b = _amount(f1), _amount(f2)
            if a != 0 and not _differs(a, -b):
                out |= {m1, m2}
    return out


def choose(
    rows, own: str = "", rank=None, elsewhere=None
) -> dict[tuple, dict[str, FinancialFact | None]]:
    """{(period_class, unit, period_end): choose_group's result} for these facts (identity
    metrics and net income; other metrics are ignored). elsewhere: rule 2c's test; by default
    from these rows, which must then be all of the company's periods (db_elsewhere otherwise)."""
    rank = rank or (lambda f: key(f, own))
    if elsewhere is None:
        elsewhere = rows_elsewhere(rows)
    groups: dict[tuple, dict[str, list]] = {}
    for r in rows:
        if r.metric in FETCH and r.period_class in CLASSES:
            groups.setdefault((r.period_class, r.unit, r.period_end), {}).setdefault(
                r.metric, []).append(r)  # fmt: skip
    out = {}
    for k, cands in groups.items():
        if any(cands.get(m) for m in IDENTITY):
            out[k] = choose_group(cands, rank, elsewhere=elsewhere)
    return out


WEEK = 7


def rows_elsewhere(rows):
    """Rule 2c from these rows: {(cik, metric, unit, value): period ends}."""
    seen: dict[tuple, set] = {}
    for r in rows:
        if r.metric in IDENTITY and r.value is not None:
            seen.setdefault((r.cik, r.metric, r.unit, _amount(r)), set()).add(r.period_end)

    def elsewhere(f) -> bool:
        ends = seen.get((f.cik, f.metric, f.unit, _amount(f)), ())
        return f.value != 0 and any(abs((e - f.period_end).days) > WEEK for e in ends)

    return elsewhere


def db_elsewhere(db: Session, as_of: date | None = None):
    """Rule 2c from the database, for callers that hold only some periods (a screen's year):
    read only when a figure is about to be accepted as a restatement."""

    def elsewhere(f) -> bool:
        if f.value == 0:
            return False
        x = FinancialFact
        same = (x.cik == f.cik, x.metric == f.metric, x.unit == f.unit, x.value == f.value)
        stmt = candidates(select(x.period_end).where(*same))
        if as_of:
            stmt = known_by(stmt, as_of)
        return any(abs((e - f.period_end).days) > WEEK for e in db.scalars(stmt))

    return elsewhere


def candidates(stmt):
    """The candidate filter, the same for every surface: stored, not derived, ok or partial,
    with a value, from a financial report (not a proxy statement, F-011)."""
    f = FinancialFact
    return stmt.where(
        f.metric.in_(FETCH), f.period_class.in_(CLASSES), f.derived.is_(False),
        f.quality_status.in_(("ok", "partial")), f.value.is_not(None),
        f.form_type.is_(None) | f.form_type.not_in(PROXY_FORMS),
    )  # fmt: skip


def picks(
    db: Session, ciks: list[str], own: str, as_of: date | None = None,
    period_class: str | None = None,
) -> dict[tuple, dict[str, FinancialFact | None]]:  # fmt: skip
    """choose() over the company's (and its predecessors') stored facts, filed by as_of."""
    stmt = candidates(select(FinancialFact).where(FinancialFact.cik.in_(ciks)))
    if period_class:
        stmt = stmt.where(FinancialFact.period_class == period_class)
    if as_of:
        stmt = known_by(stmt, as_of)
    return choose(db.scalars(stmt).all(), own)


def is_candidate(f) -> bool:
    return (f.metric in FETCH and f.period_class in CLASSES and not f.derived
            and f.quality_status in ("ok", "partial") and f.value is not None
            and f.form_type not in PROXY_FORMS)  # fmt: skip


MART_COLUMNS = ("cik", "metric", "value", "unit", "currency", "period_start", "period_end",
                "period_type", "period_class", "form_type", "filed_date", "accession_number",
                "source_tag", "source_url", "quality_status", "mapping_version", "derived",
                "observation_key")  # fmt: skip


def overrides(db: Session, ciks: list[str] | None = None, chunk: int = 500) -> dict:
    """For the marts' rebuild: {(cik, period_class, unit, period_end, metric): row or None} where
    the rule's choice differs from each figure's own latest (the marts' plain pick, which ranks
    as key() does for a company's own facts). Read in chunks of companies, as plain rows."""
    from app.db.models import Company

    f = FinancialFact
    if ciks is None:
        ciks = list(db.scalars(select(Company.cik).order_by(Company.cik)))
    out: dict = {}
    cols = [getattr(f, c) for c in MART_COLUMNS]
    for i in range(0, len(ciks), chunk):
        rows = db.execute(candidates(select(*cols).where(f.cik.in_(ciks[i : i + chunk])))).all()
        by_cik: dict[str, list] = {}
        for r in rows:
            by_cik.setdefault(r.cik, []).append(r)
        for cik, mine in by_cik.items():
            plain: dict[tuple, object] = {}
            for r in mine:
                k = (r.period_class, r.unit, r.period_end, r.metric)
                if k not in plain or key(r, cik) > key(plain[k], cik):
                    plain[k] = r
            for (cls, unit, end), picked in choose(mine, cik).items():
                for m, p in picked.items():
                    if p is not plain.get((cls, unit, end, m)):
                        out[(cik, cls, unit, end, m)] = p
    return out


def narrow(db: Session, rows: list, as_of: date | None = None, chunk: int = 500) -> list:
    """For a screen across companies: observations narrowed to the rule's choice for the
    identity metrics (the chosen observation of each company and period end; none where it is
    left blank). Other metrics, and rows the rule never sees (not a candidate: a proxy's, say),
    pass unchanged. Reads plain rows for these companies, classes and periods only (F-042)."""
    mine_rows = [r for r in rows if r.metric in IDENTITY]
    if not mine_rows:
        return rows
    f = FinancialFact
    from sqlalchemy import tuple_

    classes = sorted({r.period_class for r in mine_rows} & set(CLASSES))
    pairs = sorted({(r.cik, r.period_end) for r in mine_rows})  # only the periods held
    cols = [f.id, *(getattr(f, c) for c in MART_COLUMNS)]
    decided: dict[tuple, dict] = {}
    check = db_elsewhere(db, as_of)  # the rows here are one window of periods
    for i in range(0, len(pairs), chunk):
        stmt = candidates(select(*cols).where(
            tuple_(f.cik, f.period_end).in_(pairs[i : i + chunk]),
            f.period_class.in_(classes)))  # fmt: skip
        if as_of:
            stmt = known_by(stmt, as_of)
        mine: dict[str, list] = {}
        for r in db.execute(stmt):
            mine.setdefault(r.cik, []).append(r)
        for cik, facts in mine.items():
            for (cls, unit, end), picked in choose(facts, cik, elsewhere=check).items():
                decided[(cik, cls, unit, end)] = picked
    out = []
    for r in rows:
        picked = decided.get((r.cik, r.period_class, r.unit, r.period_end))
        if r.metric not in IDENTITY or picked is None or r.metric not in picked:
            out.append(r)
        elif not is_candidate(r):
            out.append(r)
        elif picked[r.metric] is not None and picked[r.metric].id == r.id:
            out.append(r)
    return out


def narrow_latest(db: Session, rows: list, as_of: date | None = None) -> list:
    """narrow() for a screen that keeps each company's latest period: the latest period end of
    each company first, and an earlier one only for a company whose latest was left blank (the
    same result as narrowing every period, reading a fraction of them)."""
    if not any(r.metric in IDENTITY for r in rows):
        return rows
    last: dict[str, date] = {}
    for r in rows:
        if r.cik not in last or r.period_end > last[r.cik]:
            last[r.cik] = r.period_end
    kept = narrow(db, [r for r in rows if r.period_end == last[r.cik]], as_of)
    have = {r.cik for r in kept}
    rest = [r for r in rows if r.cik not in have and r.period_end != last[r.cik]]
    return kept + (narrow_latest(db, rest, as_of) if rest else [])
