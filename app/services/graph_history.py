"""G-1b: history mode for the knowledge graph (docs/contracts/graph.md, "History mode"). Every edge
that was ever in force around a node, each with its spans: when a filing first showed it, and
the filing (or the rule) that ended it. Depth 1. The time scrubber filters spans locally.

Span ends (to_basis):
- filing: a filing shows the end (a Form 3/4/5 without the role, an 8-K departure, the next
  13F or N-PORT report without the position, the next Exhibit 21 without the name, a 13D/G
  below 5%, a Form 25);
- two_years_without_filing: an insider role with no departure on file; `to` is the last filing
  plus two years;
- not_reported: a 13F manager that filed nothing for the next quarter; `to` is that quarter's
  end.
Before a kind's `coverage` date nothing can be read: it means not loaded, not absent."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import func, select

from app.db.models import (
    BeneficialOwner,
    Company,
    Filing13F,
    Form25Notice,
    InsiderFiling,
    NportFund,
    NportHolding,
    Subsidiary,
)
from app.services import graph as G

TWO_YEARS = timedelta(days=365 * G.INSIDER_YEARS)
COMPLETE_QUARTER_SHARE = (
    0.5  # a 13F quarter counts as loaded with half the busiest quarter's filers
)


def span(frm, to, cite_from, cite_to=None, basis=None, from_basis=None) -> dict:
    """from_basis: "filing" (a filing shows the start: an earlier loaded filing of the same kind
    did not have it, a Form 3 starts the role, a first 13D/G crosses 5%) or "first_loaded" (in
    the first filing held for it, so the true start may be earlier); null when from is null."""
    return {"from": frm.isoformat() if frm else None, "to": to.isoformat() if to else None,
            "citation_from": cite_from, "citation_to": cite_to, "to_basis": basis,
            "from_basis": from_basis if frm else None}  # fmt: skip


def span_problems(edges: list[dict]) -> list[tuple]:
    """What no history may show (G-1b fix, 10 Dec): a span ending on or before its start, or two
    spans of one edge overlapping. Checked by the tests and the gate scan."""
    out = []
    for e in edges:
        sp = e.get("spans") or []
        for x in sp:
            if x["from"] and x["to"] and x["to"] <= x["from"]:
                out.append(("inverted_or_empty", e["id"], x["from"], x["to"]))
        dated = sorted((x for x in sp if x["from"]), key=lambda x: x["from"])
        for a, b in zip(dated, dated[1:], strict=False):
            if a["to"] is None or b["from"] < a["to"]:
                out.append(("overlap", e["id"], a["from"], a["to"], b["from"], b["to"]))
            elif ((a.get("citation_to") or {}).get("form") or "").endswith("/A") and (
                date.fromisoformat(b["from"]) - date.fromisoformat(a["to"])
            ).days <= 100:  # ended by an amendment, back within a quarter: a NEW HOLDINGS
                # amendment read as a replacement would do this (PM SME check, 10 Dec)
                out.append(("amendment_flap", e["id"], a["from"], a["to"], b["from"], b["to"]))
    return out


def _nonempty(spans: list[dict]) -> list[dict]:
    """Without spans that end on or before their start (a role shown and dropped on the same
    day by two Forms 4): such a span was never in force."""
    return [x for x in spans if not (x["from"] and x["to"] and x["to"] <= x["from"])]


def _replay(obs: list[tuple], cite) -> list[dict]:
    """Spans as as_of shows them over time (G-1b fix, 10 Dec). obs: (date, period, held, filing
    or None for a period with no report). At each date the latest period reported is the one in
    force, so a late filing for an older period (a 13F-HR/A or an amended N-PORT, of any type)
    never reopens or closes a span; spans come out in order and never overlap. The filings of
    one date are netted: only the state before the date and after it count, so an original and
    its same-day restatement never end and restart a span (second fix gate, seed 20261253)."""
    from itertools import groupby

    out, start, latest, seen = [], None, None, False
    held_now = False
    for d, group in groupby(sorted(obs, key=lambda o: (o[0], o[1])), key=lambda o: o[0]):
        was, on, off, applied = held_now, None, None, False
        for _, period, held, f in group:
            if latest is not None and period < latest:
                continue  # an older period, superseded by a later report already in force
            if held != held_now:  # this filing turns it on or off
                if held:
                    on = f
                else:
                    off = f  # None: a period with no report
            latest, held_now, applied = period, held, True
        if held_now and not was:
            start = (d, on, "filing" if seen else "first_loaded")
        elif was and not held_now:
            end_cite, basis = (cite(off), "filing") if off is not None else (None, "not_reported")
            out.append(span(start[0], d, cite(start[1]), end_cite, basis, start[2]))
            start = None
        seen = seen or applied
    if start is not None:
        out.append(span(start[0], None, cite(start[1]), from_basis=start[2]))
    return out


def hedge(kind: str, source: str, target: str, spans: list[dict], **attrs) -> dict:
    e = G.edge(kind, source, target, spans[-1]["citation_from"] or spans[-1]["citation_to"],
               **attrs)  # fmt: skip
    e["spans"] = spans
    return e


def _cite_row(r, cik: str) -> dict:
    return G.citation(cik, r.accession_number, r.form_type, r.filing_date)


# -- insider roles -------------------------------------------------------------------------------


def _departure(ctx: G.Ctx, issuer: str, name_as_filed: str):
    """The 8-K item 5.02 event that ended this person's roles at the issuer, if any."""
    from app.services import leadership

    if issuer not in ctx.with_departures():
        return None
    key = leadership.key_from_filed(name_as_filed)
    if not key:
        return None
    events = [c for c in leadership.changes(ctx.db, issuer)
              if leadership.key_from_text(c.person) == key]  # fmt: skip
    if not events:
        return None
    status, _, ev = leadership._status(events, ctx.today)
    return ev if status == "departed" else None


def role_spans(ctx: G.Ctx, rows: list, flag: str, issuer: str, departure) -> list[dict]:
    """Spans of one role from one owner's filings at one issuer (date order). from_basis is
    "filing" when a Form 3 starts the role or an earlier filing by the owner at the issuer did
    not show it (or showed it ended), else "first_loaded"."""
    out, start, last, before, gap = [], None, None, False, False
    fb = "first_loaded"
    for r in rows:
        if getattr(r, flag):
            if start is not None and r.filing_date - last.filing_date > TWO_YEARS:
                gap = True  # the next span reopens after the rule closed this one
                out.append(
                    span(
                        start.filing_date,
                        last.filing_date + TWO_YEARS,
                        _cite_row(start, issuer),
                        None,
                        "two_years_without_filing",
                        fb,
                    )
                )
                start = None
            if start is None:
                start = r
                # a reopen after two years without a filing: no filing shows a new start
                shown = (before and not gap) or (r.form_type or "").startswith("3")
                fb = "filing" if shown else "first_loaded"
                gap = False
            last = r
        elif start is not None:  # a filing by the same owner that no longer shows the role
            out.append(span(start.filing_date, r.filing_date, _cite_row(start, issuer),
                            _cite_row(r, issuer), "filing", fb))  # fmt: skip
            start = None
        before = True
    if start is not None:
        if departure is not None and flag != "is_ten_percent_owner":
            from app.services import leadership

            when = leadership.effective_date(departure.effective) or departure.filing_date
        if departure is not None and flag != "is_ten_percent_owner" and when > start.filing_date:
            out.append(span(start.filing_date, when, _cite_row(start, issuer),
                            G.citation(issuer, departure.accession_number, "8-K",
                                       departure.filing_date), "filing", fb))  # fmt: skip
        elif ctx.today - last.filing_date > TWO_YEARS:
            out.append(
                span(
                    start.filing_date,
                    last.filing_date + TWO_YEARS,
                    _cite_row(start, issuer),
                    None,
                    "two_years_without_filing",
                    fb,
                )
            )
        else:
            out.append(span(start.filing_date, None, _cite_row(start, issuer), from_basis=fb))
    return _nonempty(out)


def _role_edges(ctx: G.Ctx, rows, center_is_issuer: bool, me: str) -> dict[str, list]:
    by_pair: dict[tuple, list] = defaultdict(list)
    for r in rows:
        by_pair[(r.issuer_cik, r.owner_cik)].append(r)
    if center_is_issuer:
        ctx.companies({o for _, o in by_pair})
    else:
        ctx.companies({i for i, _ in by_pair})
    out: dict[str, list] = defaultdict(list)
    for (issuer, owner), rs in by_pair.items():
        dep = _departure(ctx, issuer, rs[-1].owner_name)
        for flag, kind in G.ROLE_EDGES:
            spans = role_spans(ctx, rs, flag, issuer, dep)
            if not spans:
                continue
            if center_is_issuer:
                nb = G.owner_node(ctx, owner, rs[-1].owner_name)
                e = hedge(kind, nb["id"], f"company:{issuer}", spans)
            else:
                comp = ctx.companies([issuer]).get(issuer)
                if comp is None:
                    continue
                nb = G.company_node(comp)
                e = hedge(kind, me, nb["id"], spans)
            if kind == "officer_of":
                title = next((r.officer_title for r in reversed(rs) if r.is_officer), None)
                if title:
                    e["attrs"]["title"] = title
            out[kind].append((e, nb))
    for kind in out:
        out[kind].sort(key=lambda p: (p[0]["spans"][-1]["from"] or "", p[0]["id"]), reverse=True)
    return out


def _all_insider_rows(ctx: G.Ctx, issuer: str | None = None, owner: str | None = None):
    saved, ctx.as_of = ctx.as_of, None
    try:
        q = select(InsiderFiling.issuer_cik, InsiderFiling.owner_cik, InsiderFiling.owner_name,
                   InsiderFiling.is_director, InsiderFiling.is_officer,
                   InsiderFiling.is_ten_percent_owner, InsiderFiling.officer_title,
                   InsiderFiling.accession_number, InsiderFiling.form_type,
                   InsiderFiling.filing_date)  # fmt: skip
        q = (
            q.where(InsiderFiling.issuer_cik == issuer)
            if issuer
            else q.where(InsiderFiling.owner_cik == owner)
        )
        return ctx.db.execute(q.order_by(InsiderFiling.filing_date, InsiderFiling.accession_number,
                                         InsiderFiling.owner_cik)).all()  # fmt: skip
    finally:
        ctx.as_of = saved


# -- 13D/G stakes -------------------------------------------------------------------------------


def _schedules(rows) -> list[tuple]:
    """[(first row of the schedule, its largest percent)] in filing order."""
    by_acc: dict[str, list] = {}
    for r in rows:
        by_acc.setdefault(r.accession_number, []).append(r)
    out = []
    for rs in by_acc.values():
        pct = max((float(r.percent) for r in rs if r.percent is not None), default=None)
        out.append((rs[0], pct))
    out.sort(key=lambda x: (x[0].filing_date, x[0].accession_number))
    return out


def stake_spans(schedules: list[tuple], subject: str) -> tuple[list[dict], float | None]:
    from app.services.beneficial_owners import THRESHOLD

    out, start, top, before = [], None, None, False
    fb = "first_loaded"
    for r, pct in schedules:
        above = pct is None or pct >= float(THRESHOLD)
        if above:
            top = max(top or 0, pct or 0) or top
            if start is None:
                start = r  # an original schedule is filed on crossing 5%; an amendment is not
                original = not (r.form_type or "").endswith("/A")
                fb = "filing" if before or original else "first_loaded"
        elif start is not None:
            out.append(span(start.filing_date, r.filing_date,
                            G.citation(subject, start.accession_number, start.form_type,
                                       start.filing_date, start.source_url),
                            G.citation(subject, r.accession_number, r.form_type, r.filing_date,
                                       r.source_url), "filing", fb))  # fmt: skip
            start = None
        before = True
    if start is not None:
        out.append(span(start.filing_date, None, G.citation(
            subject, start.accession_number, start.form_type, start.filing_date,
            start.source_url), from_basis=fb))  # fmt: skip
    return _nonempty(out), top


def stakes_in_history(ctx: G.Ctx, cik: str) -> list:
    from app.services import beneficial_owners as bo

    rows = list(ctx.db.scalars(select(BeneficialOwner).where(BeneficialOwner.subject_cik == cik)
                               .order_by(BeneficialOwner.filing_date,
                                         BeneficialOwner.position)))  # fmt: skip
    by_holder: dict[str, list] = defaultdict(list)
    names: dict[str, tuple] = {}
    for acc_rows in _group(rows).values():
        main = bo._main(acc_rows)
        h = main.holder_cik or acc_rows[0].filer_cik
        if not h:
            continue
        by_holder[h] += acc_rows
        names[h] = (main.holder_name, main.holder_type)
    ctx.companies(by_holder)
    ctx.filers_13f(by_holder)
    out = []
    for h, hrows in by_holder.items():
        spans, top = stake_spans(_schedules(hrows), cik)
        if not spans:
            continue
        nb = G.holder_node(ctx, h, *names[h])
        out.append((hedge("activist_stake", nb["id"], f"company:{cik}", spans,
                          percent=top), nb))  # fmt: skip
    out.sort(key=lambda p: (-(p[0]["attrs"].get("percent") or 0), p[0]["id"]))
    return out


def stakes_by_history(ctx: G.Ctx, holder: str, me: str) -> list:
    rows = list(ctx.db.scalars(select(BeneficialOwner).where(
        (BeneficialOwner.holder_cik == holder) | (BeneficialOwner.filer_cik == holder))
        .order_by(BeneficialOwner.filing_date, BeneficialOwner.position)))  # fmt: skip
    by_subject: dict[str, list] = defaultdict(list)
    for r in rows:
        by_subject[r.subject_cik].append(r)
    comps = ctx.companies(by_subject)
    out = []
    for subject, srows in by_subject.items():
        if subject not in comps:
            continue
        spans, top = stake_spans(_schedules(srows), subject)
        if spans:
            out.append((hedge("activist_stake", me, f"company:{subject}", spans, percent=top),
                        G.company_node(comps[subject])))  # fmt: skip
    out.sort(key=lambda p: (-(p[0]["attrs"].get("percent") or 0), p[0]["id"]))
    return out


def _group(rows) -> dict[str, list]:
    out: dict[str, list] = {}
    for r in rows:
        out.setdefault(r.accession_number, []).append(r)
    return out


# -- Exhibit 21 -----------------------------------------------------------------------------------


def _sub_key(name: str) -> str:
    """A subsidiary's name for matching across lists: without trailing notes such as
    "(indirect)", "(1)" or "*" ("SUZANO PACKAGING LLC (indirect)" is still SUZANO PACKAGING LLC;
    G-1b gate, 10 Dec)."""
    import re

    from app.services.subsidiaries import _norm

    n = re.sub(r"(?:\s*(?:\([^()]{0,40}\)|\*+|\[\d+\]))+\s*$", "", name or "")
    return _norm(n or name or "")


def subsidiary_history(ctx: G.Ctx, cik: str) -> tuple[list, date | None]:
    from app.services import company_graph

    _norm = _sub_key

    rows = list(ctx.db.scalars(select(Subsidiary).where(Subsidiary.cik == cik)
                               .order_by(Subsidiary.filing_date, Subsidiary.position)))  # fmt: skip
    lists: dict[str, list] = {}
    for r in rows:
        lists.setdefault(r.accession_number, []).append(r)
    order = sorted(lists.values(), key=lambda rs: (rs[0].filing_date, rs[0].accession_number))
    if not order:
        return [], None
    names = {}
    for rs in order:
        for r in rs:
            names[_norm(r.name)] = r  # the latest row for each name
    matched = company_graph._companies_named(ctx.db, [r.name for r in names.values()])
    out = []
    for key, last in names.items():
        spans, start = [], None
        for n, rs in enumerate(order):
            present = any(_norm(r.name) == key for r in rs)
            cite = G.citation(cik, rs[0].accession_number, rs[0].form_type, rs[0].filing_date)
            if present and start is None:  # not in an earlier list held: a filing shows it
                start = (rs[0].filing_date, cite, "filing" if n else "first_loaded")
            elif not present and start is not None:
                spans.append(span(start[0], rs[0].filing_date, start[1], cite, "filing",
                                  start[2]))  # fmt: skip
                start = None
        if start is not None:
            spans.append(span(start[0], None, start[1], from_basis=start[2]))
        spans = _nonempty(spans)
        if not spans:
            continue
        comp = matched.get(last.name)
        if comp is not None and comp.cik != cik:
            nb = G.company_node(comp)
        else:
            nb = {
                "id": f"org:{cik}:{last.position}",
                "kind": "org",
                "label": G._unnumbered(last.name),
                "attrs": {"jurisdiction": last.jurisdiction} if last.jurisdiction else {},
            }
        out.append((hedge("subsidiary_of", nb["id"], f"company:{cik}", spans,
                          jurisdiction=last.jurisdiction), nb))  # fmt: skip
    out.sort(key=lambda p: (p[0]["spans"][-1]["from"] or "", p[0]["id"]), reverse=True)
    return out, order[0][0].filing_date


# -- 13F holdings by quarter ------------------------------------------------------------------


_memo: dict[str, tuple[float, object]] = {}
MEMO_TTL = 600


def _memoised(key: str, fn):
    import time

    hit = _memo.get(key)
    if hit and time.monotonic() - hit[0] < MEMO_TTL:
        return hit[1]
    val = fn()
    _memo[key] = (time.monotonic(), val)
    return val


def first_filed(ctx: G.Ctx, kind: str, start: date | None) -> date | None:
    """The first filed date loaded for a period-based kind (ui, 10 Dec): coverage gives the
    period ("from") and this ("from_filed"), so a client never guesses the filing lag."""
    if start is None:
        return None
    from app.services import thirteenf

    if kind == "holds":
        q = select(func.min(Filing13F.filing_date)).where(
            Filing13F.report_period == start, Filing13F.form_type.in_(thirteenf.HOLDINGS_FORMS)
        )
    else:
        q = select(func.min(NportFund.filing_date)).where(NportFund.report_date >= start)
    return _memoised(f"first_filed:{kind}:{start}", lambda: ctx.db.scalar(q))


def complete_quarters(ctx: G.Ctx) -> list[date]:
    return _memoised("13f_quarters", lambda: _complete_quarters(ctx))


def _complete_quarters(ctx: G.Ctx) -> list[date]:
    from app.services import thirteenf

    rows = ctx.db.execute(select(Filing13F.report_period, func.count(func.distinct(
        Filing13F.filer_cik))).where(Filing13F.form_type.in_(thirteenf.HOLDINGS_FORMS))
        .group_by(Filing13F.report_period)).all()  # fmt: skip
    if not rows:
        return []
    top = max(n for _, n in rows)
    return sorted(q for q, n in rows if n >= top * COMPLETE_QUARTER_SHARE)


def _quarter_spans(present: list[tuple], quarters: list[date], filed: dict, holder: str,
                   cite_of, steps: dict | None = None) -> list[dict]:  # fmt: skip
    """steps: {quarter: [(filing, held after it)]}, every holdings filing of the holder for that
    quarter in filing order (an original, then its amendments), so a restatement never replaces
    its original's date (fix gate, seed 20261251). Without steps, present ([(quarter, filing)]
    for the quarters holding it) and filed ({quarter: filing}) give one step per quarter. A
    quarter with no 13F holdings report, after the holder's first, ends a span at the quarter's
    end (not_reported)."""
    if steps is None:
        have = dict(present)
        steps = {q: [(have.get(q, f), q in have)] for q, f in filed.items()}
    first = min(steps) if steps else None
    obs = []
    for q in quarters:
        if q in steps:
            obs += [(f.filing_date, q, held, f) for f, held in steps[q]]
        elif first is not None and q > first:
            obs.append((q, q, False, None))
    return _replay(obs, cite_of)


def _in_force(fs: list) -> list:
    """A quarter's filings in force after amendment precedence (thirteenf.effective_positions):
    NEW HOLDINGS amendments add, an original or a restatement replaces."""
    fs = sorted(fs, key=lambda f: (f.filing_date, f.accession_number))
    current: list = []
    for f in fs:
        if f.amendment_type == "NEW HOLDINGS":
            current.append(f)
        else:
            current = [f]
    return current


def managers_history(ctx: G.Ctx, cik: str) -> tuple[list, date | None]:
    """13F managers holding the company, quarter by quarter over the loaded quarters, in two
    queries (holdings, then the managers' filings), with the same amendment precedence as the
    as_of view."""
    from app.db.models import Holding13F
    from app.services import thirteenf

    codes = ctx.cusips(cik)
    quarters = complete_quarters(ctx)
    if not codes or not quarters:
        return [], quarters[0] if quarters else None
    value: dict[tuple, float] = defaultdict(float)  # (accession) -> value of this issuer
    acc_filer: dict[str, str] = {}
    for acc, filer, val in ctx.db.execute(select(
            Holding13F.accession_number, Holding13F.filer_cik, Holding13F.value_usd).where(
            Holding13F.cusip.in_(codes), Holding13F.report_period.in_(quarters))):  # fmt: skip
        value[acc] += float(val or 0)
        acc_filer[acc] = filer
    filers = sorted(set(acc_filer.values()))
    per: dict[tuple, list] = defaultdict(list)
    fq = select(
        Filing13F.filer_cik,
        Filing13F.filer_name,
        Filing13F.report_period,
        Filing13F.accession_number,
        Filing13F.form_type,
        Filing13F.filing_date,
        Filing13F.amendment_type,
    ).where(
        Filing13F.report_period.in_(quarters), Filing13F.form_type.in_(thirteenf.HOLDINGS_FORMS)
    )
    for i in range(0, len(filers), 1000):
        for f in ctx.db.execute(fq.where(Filing13F.filer_cik.in_(filers[i : i + 1000]))):
            per[(f.filer_cik, f.report_period)].append(f)
    steps: dict[str, dict] = defaultdict(dict)  # filer -> {quarter: [(filing, held after it)]}
    names, top, present = {}, defaultdict(float), set()
    for (filer, q), fs in per.items():
        fs = sorted(fs, key=lambda f: (f.filing_date, f.accession_number))
        seq = []
        for k in range(len(fs)):  # the in-force set after each filing (original, amendments)
            cur = _in_force(fs[: k + 1])
            held = sum(value.get(f.accession_number, 0.0) for f in cur)
            h = any(f.accession_number in value for f in cur) and held > 0
            seq.append((fs[k], h))
            if h:
                top[filer] = max(top[filer], held)
                present.add(filer)
        steps[filer][q] = seq
        names[filer] = fs[-1].filer_name
    out = []
    ctx.hist_total["holds"] = len(present)
    for filer in sorted(present, key=lambda f: (-top[f], f))[: ctx.hist_cap]:

        def cite(f, h=filer):
            return G.citation(h, f.accession_number, f.form_type, f.filing_date)

        spans = _quarter_spans([], quarters, {}, filer, cite, steps[filer])
        if not spans:  # held only in a late filing for an older quarter: never in force
            continue
        nb = {
            "id": f"fund:{filer}",
            "kind": "fund",
            "label": names[filer],
            "attrs": {"fund_kind": "manager"},
        }
        out.append((hedge("holds", nb["id"], f"company:{cik}", spans, value_usd=top[filer]), nb))
    return out, quarters[0]


def portfolio_history(ctx: G.Ctx, filer: str, me: str) -> tuple[list, date | None]:
    """A 13F manager's holdings over the loaded quarters, every holdings filing of each quarter
    replayed in filing order (an original, then its amendments) with the in-force set after it."""
    from app.services import fund_managers, thirteenf

    quarters = complete_quarters(ctx)
    cmap = ctx.cusip_cik()
    by_q: dict[date, list] = defaultdict(list)
    for f in ctx.db.execute(select(Filing13F.accession_number, Filing13F.form_type,
                                   Filing13F.filing_date, Filing13F.amendment_type,
                                   Filing13F.report_period).where(
            Filing13F.filer_cik == filer, Filing13F.report_period.in_(quarters),
            Filing13F.form_type.in_(thirteenf.HOLDINGS_FORMS))):  # fmt: skip
        by_q[f.report_period].append(f)
    per_acc: dict[str, dict[str, float]] = {}  # accession -> {issuer: value}
    for fs in by_q.values():
        for f in fs:
            v: dict[str, float] = defaultdict(float)
            for cusip, p in fund_managers._positions(ctx.db, [f.accession_number]).items():
                if (issuer := cmap.get(cusip)) is not None:
                    v[issuer] += p["value"]
            per_acc[f.accession_number] = v
    seqs: dict[date, list] = {}  # quarter -> [(filing, {issuer: value in force after it})]
    top: dict[str, float] = defaultdict(float)
    for q, fs in by_q.items():
        fs = sorted(fs, key=lambda f: (f.filing_date, f.accession_number))
        seq = []
        for k in range(len(fs)):
            value: dict[str, float] = defaultdict(float)
            for f in _in_force(fs[: k + 1]):
                for issuer, v in per_acc[f.accession_number].items():
                    value[issuer] += v
            seq.append((fs[k], value))
            for issuer, v in value.items():
                top[issuer] = max(top[issuer], v)
        seqs[q] = seq
    comps = ctx.companies(top)
    out = []
    for issuer in sorted(top, key=lambda i: (-top[i], i)):
        if issuer not in comps:
            continue
        steps = {q: [(f, value.get(issuer, 0) > 0) for f, value in seq] for q, seq in seqs.items()}
        spans = _quarter_spans([], quarters, {}, filer,
                               lambda f: G.citation(filer, f.accession_number, f.form_type,
                                                    f.filing_date), steps)  # fmt: skip
        if not spans:
            continue
        out.append((hedge("holds", me, f"company:{issuer}", spans, value_usd=top[issuer]),
                    G.company_node(comps[issuer])))  # fmt: skip
    return out, quarters[0] if quarters else None


# -- N-PORT by report ---------------------------------------------------------------------------


def nport_coverage(ctx: G.Ctx) -> date | None:
    return _memoised("nport_start", lambda: _nport_coverage(ctx))


def _nport_coverage(ctx: G.Ctx) -> date | None:
    """The first report quarter loaded for at least half the busiest quarter's series (read in
    Python: a quarter function differs between databases)."""
    series_by_q: dict[date, set] = defaultdict(set)
    for d, sid in ctx.db.execute(select(NportFund.report_date, NportFund.series_id).distinct()):
        if d is not None:
            series_by_q[date(d.year, 3 * ((d.month - 1) // 3) + 1, 1)].add(sid)
    if not series_by_q:
        return None
    top = max(len(v) for v in series_by_q.values())
    return min(q for q, v in series_by_q.items() if len(v) >= top * COMPLETE_QUARTER_SHARE)


def _series_reports(ctx: G.Ctx, series: list[str]) -> dict[str, list]:
    """{series: every report filed for it since coverage starts, an original and any amendment,
    in filing order}. An amended N-PORT restates the whole report, so each filing's holdings are
    the report in force from its date; the replay keeps the original's date (fix gate)."""
    by: dict[str, list] = defaultdict(list)
    start = ctx.nport_start if hasattr(ctx, "nport_start") else None
    for i in range(0, len(series), 1000):
        q = select(NportFund).where(NportFund.series_id.in_(series[i : i + 1000]))
        if start:
            q = q.where(NportFund.report_date >= start)
        for f in ctx.db.scalars(q):
            by[f.series_id].append(f)
    return {
        s: sorted(fs, key=lambda f: (f.filing_date, f.accession_number)) for s, fs in by.items()
    }


def _report_spans(reports: list, holding: set[str], value: dict[str, float]) -> list[dict]:
    from app.services.nport import _archives

    def cite(f):
        return {
            "form": f.form,
            "filed_date": f.filing_date.isoformat(),
            "accession_number": f.accession_number,
            "url": _archives(f.registrant_cik, f.accession_number),
        }

    obs = [(f.filing_date, f.report_date, f.accession_number in holding, f) for f in reports]
    return _replay(obs, cite)


def fund_holders_history(ctx: G.Ctx, cik: str) -> tuple[list, date | None]:
    ctx.nport_start = nport_coverage(ctx)
    same = NportFund.accession_number == NportHolding.accession_number
    q = (select(NportHolding.accession_number, NportHolding.value_usd, NportFund.series_id)
         .join(NportFund, same)
         .where(NportHolding.cik == cik, NportFund.series_id.is_not(None)))  # fmt: skip
    rows = ctx.db.execute(q).all()
    holding: dict[str, set] = defaultdict(set)
    top: dict[str, float] = defaultdict(float)
    for acc, val, sid in rows:
        holding[sid].add(acc)
        top[sid] = max(top[sid], float(val or 0))
    reports = _series_reports(ctx, sorted(holding, key=lambda s: (-top[s], s))[: ctx.hist_cap * 2])
    out = []
    ranked = sorted(holding, key=lambda s: (-top[s], s))
    ctx.hist_total["fund_holds"] = len(ranked)
    for sid in ranked[: ctx.hist_cap * 2]:  # a series may have no report since coverage starts
        rs = reports.get(sid, [])
        spans = _report_spans(rs, holding[sid], {})
        if not spans:
            continue
        nb = {
            "id": f"fund:{sid}",
            "kind": "fund",
            "label": rs[-1].series_name or sid,
            "attrs": {"fund_kind": "series", "registrant_cik": rs[-1].registrant_cik},
        }
        out.append((hedge("fund_holds", nb["id"], f"company:{cik}", spans, value_usd=top[sid]),
                    nb))  # fmt: skip
    return out, ctx.nport_start


def series_history(ctx: G.Ctx, series_id: str, me: str) -> tuple[list, date | None]:
    ctx.nport_start = nport_coverage(ctx)
    reports = _series_reports(ctx, [series_id]).get(series_id, [])
    if not reports:
        return [], None
    accs = [f.accession_number for f in reports]
    holding: dict[str, set] = defaultdict(set)
    top: dict[str, float] = defaultdict(float)
    for i in range(0, len(accs), 500):
        for acc, cik, val in ctx.db.execute(select(NportHolding.accession_number, NportHolding.cik,
                                                   NportHolding.value_usd).where(
                NportHolding.accession_number.in_(accs[i:i + 500]),
                NportHolding.cik.is_not(None))):  # fmt: skip
            holding[cik].add(acc)
            top[cik] = max(top[cik], float(val or 0))
    comps = ctx.companies(holding)
    out = []
    for cik in sorted(holding, key=lambda c: (-top[c], c)):
        if cik not in comps:
            continue
        spans = _report_spans(reports, holding[cik], {})
        if spans:
            out.append((hedge("fund_holds", me, f"company:{cik}", spans, value_usd=top[cik]),
                        G.company_node(comps[cik])))  # fmt: skip
    return out, ctx.nport_start


# -- the rest: Form 25, address, EIN --------------------------------------------------------


def securities_history(ctx: G.Ctx, c: Company) -> list:
    out = []
    for n in ctx.db.scalars(select(Form25Notice).where(Form25Notice.cik == c.cik)
                            .order_by(Form25Notice.filing_date.desc())):  # fmt: skip
        nb = G.security_f25_node(n)
        out.append((hedge("issues", f"company:{c.cik}", nb["id"], [span(
            None, n.filing_date, None, G.citation(n.cik, n.accession_number, n.form_type,
                                                  n.filing_date), "filing")]), nb))  # fmt: skip
    return out


def timeless(pairs: list) -> list:
    """located_in and same_ein: not point-in-time; one open span with the edge's citation."""
    out = []
    for e, nb in pairs:
        e = dict(e)
        e["spans"] = [span(None, None, e["citation"])]
        e["since"] = e["until"] = e["last_seen"] = None
        out.append((e, nb))
    return out


def history_expand(ctx: G.Ctx, node: dict, cap: int) -> tuple[list, dict, dict, dict]:
    """(kept pairs, available per kind, kept_by, coverage) for one node, every edge ever."""
    kind, g = G.parse(node["id"])
    by: dict[str, list] = {}
    coverage: dict[str, dict] = {}
    order: dict[str, str] = {}
    saved, ctx.as_of, ctx.today = ctx.as_of, None, date.today()
    ctx.hist_cap, ctx.hist_total = cap, {}

    def cov(k, d):
        if d is not None:
            coverage[k] = {"from": d.isoformat()}
            if k in ("holds", "fund_holds"):
                f = first_filed(ctx, k, d)
                coverage[k]["from_filed"] = f.isoformat() if f else None

    try:
        if kind == "company":
            cik = node["id"].split(":", 1)[1]
            c = ctx.companies([cik])[cik]
            rows = _all_insider_rows(ctx, issuer=cik)
            by.update(_role_edges(ctx, rows, True, node["id"]))
            if rows:
                for k in ("officer_of", "director_of", "ten_pct_owner_of"):
                    cov(k, rows[0].filing_date)
            by["activist_stake"] = stakes_in_history(ctx, cik)
            cov(
                "activist_stake",
                ctx.db.scalar(
                    select(func.min(BeneficialOwner.filing_date)).where(
                        BeneficialOwner.subject_cik == cik
                    )
                ),
            )
            by["subsidiary_of"], d = subsidiary_history(ctx, cik)
            cov("subsidiary_of", d)
            by["holds"], d = managers_history(ctx, cik)
            cov("holds", d)
            by["fund_holds"], d = fund_holders_history(ctx, cik)
            cov("fund_holds", d)
            by["issues"] = securities_history(ctx, c)
            if by["issues"]:
                coverage["issues"] = {"from": None}  # a Form 25 gives only the end
            by["located_in"] = timeless(G.located(ctx, c))
            by["same_ein"] = timeless(G.same_ein(ctx, c))
            order.update(holds="value_usd as filed (largest in any span)",
                         fund_holds="value_usd as filed (largest in any span)",
                         activist_stake="percent as filed (largest in any span)")  # fmt: skip
        elif kind in ("person", "org") and not g.get("orgpos"):
            owner = G._cik(g.get("person") or g["orgcik"])
            by.update(_role_edges(ctx, _all_insider_rows(ctx, owner=owner), False, node["id"]))
            by["activist_stake"] = stakes_by_history(ctx, owner, node["id"])
        elif kind == "org":
            parent = G._cik(g["orgcik"])
            pairs, d = subsidiary_history(ctx, parent)
            by["subsidiary_of"] = [(e, nb) for e, nb in pairs if e["source"] == node["id"]]
            comp = ctx.companies([parent]).get(parent)
            if comp is not None:
                by["subsidiary_of"] = [(e, G.company_node(comp)) for e, _ in by["subsidiary_of"]]
            cov("subsidiary_of", d)
        elif kind == "fund":
            key = g["fund"]
            if key.startswith("S"):
                by["fund_holds"], d = series_history(ctx, key, node["id"])
                cov("fund_holds", d)
            else:
                by["holds"], d = portfolio_history(ctx, G._cik(key), node["id"])
                cov("holds", d)
                by["activist_stake"] = stakes_by_history(ctx, G._cik(key), node["id"])
            order.update(holds="value_usd as filed (largest in any span)",
                         fund_holds="value_usd as filed (largest in any span)")  # fmt: skip
        else:  # security, place, nonprofit: the plain edges carry no history of their own
            pairs, _, _ = G.expand_uncached(ctx, node, cap)
            by = defaultdict(list)
            for e, nb in pairs:
                if e["kind"] == "issues" and e.get("until"):
                    e = dict(e)
                    e["spans"] = [span(None, date.fromisoformat(e["until"]), None,
                                       e["citation"], "filing")]  # fmt: skip
                    by[e["kind"]].append((e, nb))
                else:
                    by[e["kind"]] += timeless([(e, nb)])
    finally:
        ctx.as_of = saved
        ctx.today = saved or date.today()
    by = {k: v for k, v in by.items() if v}
    available = {k: max(len(v), ctx.hist_total.get(k, 0)) for k, v in by.items()}
    kept = G._share(by, cap)
    kept_by = {k: order.get(k, "most recent span") for k in by
               if available[k] > len(kept.get(k, []))}  # fmt: skip
    return [p for k in by for p in kept.get(k, [])], available, kept_by, coverage
