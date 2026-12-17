"""G-1b: history mode for the knowledge graph (docs/contracts/graph.md, "History mode"). Every edge
that was ever in force around a node, each with its spans: when a filing first showed it, and
the filing (or the rule) that ended it. Depth 1. The time scrubber filters spans locally.

Span ends (to_basis):
- filing: a filing shows the end (an 8-K departure, the next
  13F or N-PORT report without the position, the next Exhibit 21 without the name, a 13D/G
  below 5%, a Form 25);
- no_longer_subject: an insider role ended by an original Form 4 or 5 that ticks "no longer
  subject to Section 16" (G-1d); `to` is that filing's date. The box says the status had ended
  by then, not when;
- two_years_without_filing: an insider role with no departure on file; shown through the day two
  years after its last filing, `to` the day after;
- not_reported: a rule end, not a filed one: a 13F manager with no report for the quarter in
  force by its deadline (`to` is the deadline), or an N-PORT report older than the plain
  response's 400-day window (`to` is report_date + 401 days).
Plain and history agree (PM, 10 Dec): on every date, the edges in force here are the plain
(as_of) response's edges, read by the same rules.
Before a kind's `coverage` date nothing can be read: it means not loaded, not absent."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import func, select

from app.db.models import (
    BeneficialOwner,
    Company,
    CoverSecurity,
    Filing13F,
    Form25Notice,
    InsiderFiling,
    NportFund,
    NportHolding,
    Subsidiary,
)
from app.services import graph as G

TWO_YEARS = timedelta(days=365 * G.INSIDER_YEARS)
# the plain response shows a role through the day two years after its last filing; the span
# ends the day after (plain and history agree, 10 Dec)
TWO_YEARS_END = TWO_YEARS + timedelta(days=1)
# an N-PORT report older than the plain response's window is no longer in force
NPORT_WINDOW_END = timedelta(days=G.NPORT_WINDOW_DAYS + 1)
COMPLETE_QUARTER_SHARE = (
    0.5  # a 13F quarter counts as loaded with half the busiest quarter's filers
)


def span(frm, to, cite_from, cite_to=None, basis=None, from_basis=None, ended_on=None) -> dict:
    """from_basis: "filing" (a filing shows the start: an earlier loaded filing of the same kind
    did not have it, a Form 3 starts the role, a first 13D/G crosses 5%) or "first_loaded" (in
    the first filing held for it, so the true start may be earlier); null when from is null."""
    return {"from": frm.isoformat() if frm else None, "to": to.isoformat() if to else None,
            "citation_from": cite_from, "citation_to": cite_to, "to_basis": basis,
            "from_basis": from_basis if frm else None,
            "ended_on": ended_on.isoformat() if ended_on else None}  # fmt: skip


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
                    off = f  # None: a rule end (no report by the deadline, a stale report)
            latest, held_now = period, held
            applied = applied or f is not None  # a rule end is not a filing we hold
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


def role_spans(ctx: G.Ctx, rows: list, flag: str, issuer: str, departure,
               ends: list | None = None) -> list[dict]:  # fmt: skip
    """Spans of one role from one owner's filings at one issuer (date order), as the plain
    response reads them: shown on a filing, ended by a "no longer subject to Section 16" box
    (G-1d), an 8-K departure or two years after the last filing showing it. from_basis is
    "filing" when a Form 3 starts the role or an earlier filing by the owner at the issuer did
    not show it, else "first_loaded"."""
    from app.services import leadership

    out, start, last, before, gap = [], None, None, False, False
    fb = "first_loaded"
    # an 8-K departure, for the officer and director roles: the stated date, and the day the end
    # is first shown, which is never before the 8-K is filed (history replays what as_of showed;
    # PM, 11 Dec): to = the later of the two, ended_on = the stated date when it is earlier
    dep_when = dep_to = dep_on = None
    if departure is not None and flag != "is_ten_percent_owner":
        dep_when = leadership.stated_date(departure, getattr(departure, "report_date", None))
        dep_to = max(dep_when, departure.filing_date)
        dep_on = dep_when if dep_when < dep_to else None

    def dep_span(start, fb):
        return span(start.filing_date, dep_to, _cite_row(start, issuer),
                    G.citation(issuer, departure.accession_number, "8-K", departure.filing_date),
                    "filing", fb, ended_on=dep_on)  # fmt: skip

    # G-1d part 2: ends an 8-K states (filed_ends: R1-R3), in date order; each closes the span
    # open at its `to` unless the two-year rule or a departure ended it first
    pending = sorted((e for e in ends or () if flag in e.flags), key=lambda e: e.to)

    def close_filed(e):
        nonlocal start, gap
        if r_last_gap(e.to):
            gap = True
            out.append(span(start.filing_date, last.filing_date + TWO_YEARS_END,
                            _cite_row(start, issuer), None, "two_years_without_filing",
                            fb))  # fmt: skip
        elif dep_to is not None and start.filing_date < dep_to < e.to:
            out.append(dep_span(start, fb))
        else:
            out.append(span(start.filing_date, e.to, _cite_row(start, issuer),
                            G.citation(issuer, e.accession, e.form, e.filed), "filing", fb,
                            ended_on=e.ended_on))  # fmt: skip
        start = None

    def r_last_gap(day) -> bool:
        return day - last.filing_date > TWO_YEARS

    for r in rows:
        while pending and pending[0].to <= r.filing_date:
            e = pending.pop(0)
            if start is not None and start.filing_date < e.to:
                close_filed(e)
        if getattr(r, flag):
            if start is not None and r.filing_date - last.filing_date > TWO_YEARS:
                gap = True  # the next span reopens after the rule closed this one
                out.append(
                    span(
                        start.filing_date,
                        last.filing_date + TWO_YEARS_END,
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
        if G.box_ends(r) and start is not None:
            # G-1d: "no longer subject to Section 16" ends every role the owner held at the
            # issuer by this filing's date (PM, 11 Dec), unless the two-year rule ended it first
            gap = r.filing_date - last.filing_date > TWO_YEARS
            if gap:
                out.append(span(start.filing_date, last.filing_date + TWO_YEARS_END,
                                _cite_row(start, issuer), None, "two_years_without_filing",
                                fb))  # fmt: skip
            elif dep_to is not None and start.filing_date < dep_to < r.filing_date:
                # an 8-K departure inside the span ended it first, as the plain response reads
                out.append(dep_span(start, fb))
            else:
                out.append(span(start.filing_date, r.filing_date, _cite_row(start, issuer),
                                _cite_row(r, issuer), "no_longer_subject", fb))  # fmt: skip
            start = None
        # a filing by the same owner without the box does not end the role (box_on_latest_filing
        # says so): filers tick these boxes inconsistently (PM, 10 Dec)
        before = True
    if start is not None:
        # the earliest of a filed end and a departure, unless the two-year rule ended it first
        rule_end = last.filing_date + TWO_YEARS_END
        filed = next((e for e in pending if start.filing_date < e.to < rule_end), None)
        dep_ok = dep_to is not None and start.filing_date < dep_to < rule_end
        if filed is not None and (not dep_ok or filed.to < dep_to):
            close_filed(filed)
        elif dep_ok:
            out.append(dep_span(start, fb))
        elif ctx.today - last.filing_date > TWO_YEARS:
            out.append(
                span(
                    start.filing_date,
                    last.filing_date + TWO_YEARS_END,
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
        dep = None  # 8-K departures are filed ends (filed_ends), since census 1 (PM, 11 Dec)
        for flag, kind in G.ROLE_EDGES:
            spans = role_spans(ctx, rs, flag, issuer, dep, ctx.filed_ends(issuer).get(owner))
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
            e["attrs"].update({k: v for k, v in G.box_attrs(issuer, kind, rs[-1]).items()
                               if v is not None})  # the latest filing held  # fmt: skip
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
                   InsiderFiling.not_subject_sec16, InsiderFiling.accession_number,
                   InsiderFiling.form_type, InsiderFiling.filing_date)  # fmt: skip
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


def _merge(spans: list[dict]) -> list[dict]:
    """One edge's spans from several groups, joined where they meet or overlap."""
    out: list[dict] = []
    for x in sorted(spans, key=lambda x: (x["from"] or "", x["to"] or "9999")):
        last = out[-1] if out else None
        if last and last["to"] is not None and (x["from"] or "") <= last["to"]:
            if x["to"] is None or x["to"] > last["to"]:
                last.update(to=x["to"], citation_to=x["citation_to"], to_basis=x["to_basis"])
        elif last and last["to"] is None:
            continue
        else:
            out.append(dict(x))
    return out


def stakes_in_history(ctx: G.Ctx, cik: str) -> list:
    """Stakes in the company, grouped as the plain response groups them
    (beneficial_owners.holders: per filer, its latest schedule in force), each schedule's
    holder node as that schedule names it: an edge is in force while the group's latest
    schedule names that holder at or above 5% (plain and history agree, 10 Dec)."""
    from app.services import beneficial_owners as bo

    rows = list(ctx.db.scalars(select(BeneficialOwner).where(BeneficialOwner.subject_cik == cik)
                               .order_by(BeneficialOwner.filing_date,
                                         BeneficialOwner.position)))  # fmt: skip
    groups: dict[str, list] = defaultdict(list)  # filer -> [(first row, pct, holder cik, main)]
    for acc_rows in _group(rows).values():
        main = bo._main(acc_rows)
        key = acc_rows[0].filer_cik or main.holder_cik or main.holder_name.lower()
        pct = max((float(r.percent) for r in acc_rows if r.percent is not None), default=None)
        groups[key].append((acc_rows[0], pct, main.holder_cik or acc_rows[0].filer_cik, main))
    ciks = {h for g in groups.values() for _, _, h, _ in g if h}
    ctx.companies(ciks)
    ctx.filers_13f(ciks)
    spans_of: dict[str, list] = defaultdict(list)
    nodes, top = {}, defaultdict(float)
    for scheds in groups.values():
        scheds.sort(key=lambda x: (x[0].filing_date, x[0].accession_number))
        ids = []
        for _r, _pct, h, main in scheds:
            nb = G.holder_node(ctx, h, main.holder_name, main.holder_type) if h else None
            ids.append(nb["id"] if nb else None)
            if nb:
                nodes[nb["id"]] = nb  # the latest schedule's naming wins the label
        for nid in dict.fromkeys(i for i in ids if i):
            mine = [
                (r, pct if i == nid else 0.0) for (r, pct, _, _), i in zip(scheds, ids, strict=True)
            ]
            sp, t = stake_spans(mine, cik)
            spans_of[nid] += sp
            top[nid] = max(top[nid], t or 0)
    out = []
    for nid, sp in spans_of.items():
        sp = _merge(sp)
        if sp:
            out.append((hedge("activist_stake", nid, f"company:{cik}", sp,
                              percent=top[nid] or None), nodes[nid]))  # fmt: skip
    out.sort(key=lambda p: (-(p[0]["attrs"].get("percent") or 0), p[0]["id"]))
    return out


def stakes_by_history(ctx: G.Ctx, holder: str, me: str) -> list:
    rows = list(ctx.db.scalars(select(BeneficialOwner).where(
        (BeneficialOwner.holder_cik == holder) | (BeneficialOwner.filer_cik == holder))
        .order_by(BeneficialOwner.filing_date, BeneficialOwner.accession_number,
                  BeneficialOwner.position)))  # fmt: skip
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


_sub_key = G.sub_key


def subsidiary_history(ctx: G.Ctx, cik: str) -> tuple[list, date | None]:
    from app.services import company_graph

    _norm = _sub_key

    rows = list(ctx.db.scalars(select(Subsidiary).where(Subsidiary.cik == cik)
                               .order_by(Subsidiary.filing_date, Subsidiary.position)))  # fmt: skip
    from app.services.subsidiary_hide import view  # each list as served (PM, 17 Dec)

    lists: dict[str, list] = {}
    for r in rows:
        lists.setdefault(r.accession_number, []).append(r)
    lists = {a: v for a, rs in lists.items() if (v := view(rs))}
    order = sorted(lists.values(), key=lambda rs: (rs[0].filing_date, rs[0].accession_number))
    if not order:
        return [], None
    nums = ctx.sub_ids(cik, full=True)  # org:<cik>:s<hex>, as the plain response names them
    matched = company_graph._companies_named(ctx.db, [r.name for _, r in nums.values()])
    keysets = [{_norm(r.name) for r in rs} for rs in order]
    out = []
    for key, (n_id, last) in nums.items():
        spans, start = [], None
        for n, rs in enumerate(order):
            present = key in keysets[n]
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
                "id": f"org:{cik}:{n_id}",
                "kind": "org",
                "label": G._unnumbered(last.name),
                "attrs": G._sub_attrs(last),
            }
        out.append((hedge("subsidiary_of", nb["id"], f"company:{cik}", spans,
                          jurisdiction=last.jurisdiction,
                          read_corrected=getattr(last, "read_corrected", None)), nb))  # fmt: skip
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


def all_quarters(ctx: G.Ctx) -> list[date]:
    return _memoised("13f_all_quarters", lambda: _all_quarters(ctx))


def _all_quarters(ctx: G.Ctx) -> list[date]:
    """Every quarter end from the first 13F period loaded through the quarter in force today
    (thirteenf.complete_quarter), filed for or not: the quarters the plain response steps
    through."""
    from app.services import thirteenf

    first = ctx.db.scalar(select(func.min(Filing13F.report_period)).where(
        Filing13F.form_type.in_(thirteenf.HOLDINGS_FORMS)))  # fmt: skip
    last = thirteenf.complete_quarter(date.today(), thirteenf.loaded_through(ctx.db))
    if first is None or last is None:
        return []
    out, q, first = [], last, thirteenf.quarter_ends(first)
    while q >= first:
        out.append(q)
        q = thirteenf.previous_quarter(q)
    return out[::-1]


def _quarter_spans(steps: dict, quarters: list[date], cite_of) -> list[dict]:
    """The served rule (graph.managers_of; plain and history agree, PM 10 Dec): on date d the
    quarter in force is the latest whose 13F deadline has passed by d, and a manager holds what
    its filings for that quarter made by d put in force. steps: {quarter: [(filing, held after
    it)]}, every holdings filing of the quarter in filing order (an original, then amendments).
    A quarter comes into force on its deadline with the filings made by then (so a span's from
    is max(deadline, filed date), cited to the filing); a later filing for it counts on its own
    date until the next quarter's deadline. No filing for the quarter by its deadline ends a
    span there (not_reported, a rule end), and a late filing restarts it."""
    from app.services.thirteenf import due_date

    if not steps:
        return []
    first = min(steps)
    obs = []
    for q in quarters:
        if q < first:
            continue
        due, seq = due_date(q), steps.get(q, [])
        by_due = [s for s in seq if s[0].filing_date <= due]
        f, held = None, False
        if by_due:  # cited to the first filing of the state in force at the deadline: the
            k, held = len(by_due) - 1, by_due[-1][1]  # original, not a restatement repeating it
            while k > 0 and by_due[k - 1][1] == held:
                k -= 1
            f = by_due[k][0]
        obs.append((due, q, held, f))
        obs += [(f.filing_date, q, held, f) for f, held in seq if f.filing_date > due]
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
    complete, quarters = complete_quarters(ctx), all_quarters(ctx)
    start = complete[0] if complete else None
    if not codes or not quarters:
        return [], start
    value: dict[tuple, float] = defaultdict(float)  # (accession) -> value of this issuer
    shares: dict[str, float] = defaultdict(float)
    acc_filer: dict[str, str] = {}
    for acc, filer, val, sh in ctx.db.execute(select(
            Holding13F.accession_number, Holding13F.filer_cik, Holding13F.value_usd,
            Holding13F.shares).where(
            Holding13F.cusip.in_(codes), Holding13F.report_period.in_(quarters))):  # fmt: skip
        value[acc] += float(val or 0)
        shares[acc] += float(sh or 0)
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
            # as thirteenf.effective_positions: the in-force filings' shares add to more than 0
            # (a 0 value as filed still counts)
            h = sum(shares.get(f.accession_number, 0.0) for f in cur) > 0
            seq.append((fs[k], h))
            if h:
                top[filer] = max(top[filer], held)
                present.add(filer)
        steps[filer][q] = seq
        names[filer] = fs[-1].filer_name
    out = []
    ctx.hist_total["holds"] = len(present)
    ranked = sorted(present, key=lambda f: (-top[f], f))
    keep = ranked[: ctx.hist_cap] + [f for f in ranked[ctx.hist_cap :]
                                     if f"fund:{f}" in ctx.hist_prefer]  # fmt: skip
    for filer in keep:  # the largest ever, and every manager the plain response keeps today

        def cite(f, h=filer):
            return G.citation(h, f.accession_number, f.form_type, f.filing_date)

        spans = _quarter_spans(steps[filer], quarters, cite)
        if not spans:  # held only in a late filing for an older quarter: never in force
            continue
        nb = {
            "id": f"fund:{filer}",
            "kind": "fund",
            "label": names[filer],
            "attrs": {"fund_kind": "manager"},
        }
        out.append((hedge("holds", nb["id"], f"company:{cik}", spans, value_usd=top[filer]), nb))
    return out, start


def portfolio_history(ctx: G.Ctx, filer: str, me: str) -> tuple[list, date | None]:
    """A 13F manager's holdings over the loaded quarters, every holdings filing of each quarter
    replayed in filing order (an original, then its amendments) with the in-force set after it."""
    from app.services import fund_managers, thirteenf

    complete, quarters = complete_quarters(ctx), all_quarters(ctx)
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
        steps = {q: [(f, issuer in value) for f, value in seq] for q, seq in seqs.items()}
        spans = _quarter_spans(steps, quarters,
                               lambda f: G.citation(filer, f.accession_number, f.form_type,
                                                    f.filing_date))  # fmt: skip
        if not spans:
            continue
        out.append((hedge("holds", me, f"company:{issuer}", spans, value_usd=top[issuer]),
                    G.company_node(comps[issuer])))  # fmt: skip
    return out, complete[0] if complete else None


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
    """{series: every report loaded for it, an original and any amendment, in filing order}.
    Reports before coverage starts count too, as the plain response counts them (plain and
    history agree, 10 Dec). An amended N-PORT restates the whole report, so each filing's
    holdings are the report in force from its date; the replay keeps the original's date."""
    by: dict[str, list] = defaultdict(list)
    for i in range(0, len(series), 1000):
        q = select(NportFund).where(NportFund.series_id.in_(series[i : i + 1000]))
        for f in ctx.db.scalars(q):
            by[f.series_id].append(f)
    return {
        s: sorted(fs, key=lambda f: (f.filing_date, f.accession_number)) for s, fs in by.items()
    }


def _report_spans(reports: list, holding: set[str], window: bool) -> list[dict]:
    """window: the issuer's view (graph.fund_holders_of), where a series' latest report counts
    only within NPORT_WINDOW_DAYS of the date. Its span ends on the day the report leaves the
    window (to_basis not_reported, a rule end), and a report filed after it would have left the
    window is never in force. A series' own holdings (graph.series_holdings) have no window."""
    from app.services.nport import _archives

    def cite(f):
        return {
            "form": f.form,
            "filed_date": f.filing_date.isoformat(),
            "accession_number": f.accession_number,
            "url": _archives(f.registrant_cik, f.accession_number),
        }

    obs = [
        (f.filing_date, f.report_date, f.accession_number in holding, f)
        for f in reports
        if not (window and f.filing_date >= f.report_date + NPORT_WINDOW_END)
    ]
    if window:
        obs += [(p + NPORT_WINDOW_END, p, False, None) for p in {f.report_date for f in reports}]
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
    ranked = sorted(holding, key=lambda s: (-top[s], s))
    keep = ranked[: ctx.hist_cap * 2] + [s for s in ranked[ctx.hist_cap * 2 :]
                                         if f"fund:{s}" in ctx.hist_prefer]  # fmt: skip
    reports = _series_reports(ctx, keep)
    out = []
    ctx.hist_total["fund_holds"] = len(ranked)
    for sid in keep:  # the largest ever, and every series the plain response keeps today
        rs = reports.get(sid, [])
        spans = _report_spans(rs, holding[sid], window=True)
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
        spans = _report_spans(reports, holding[cik], window=False)
        if spans:
            out.append((hedge("fund_holds", me, f"company:{cik}", spans, value_usd=top[cik]),
                        G.company_node(comps[cik])))  # fmt: skip
    return out, ctx.nport_start


# -- the rest: Form 25, address, EIN --------------------------------------------------------


def cover_spans(spans) -> list[dict]:
    """A 12(b) class's spans (G-1g), each with last_listed: the filed date of the last cover that
    listed it."""
    out = []
    for sp in spans:
        x = span(sp.frm, sp.to, sp.cite_from, sp.cite_to, sp.to_basis, sp.from_basis)
        x["last_listed"] = sp.last_listed.isoformat() if sp.last_listed else None
        out.append(x)
    return out


def cover_class_history(ctx: G.Ctx, cik: str, node_id: str) -> dict:
    """A 12(b) class's history from its own spans (ui, 14 Dec: Abbott's span from 2021 cited its
    2026 cover): `issues` with every span, each citing the cover it starts on, ended or not; one
    `listed_on` edge per edge id with every run under it (CHX and NYSETX are both XCHI)."""
    cls = next((x for x in G.cover_classes(ctx, cik, None)[0] if x.id == node_id), None)
    comp = ctx.companies([cik]).get(cik)
    if cls is None or comp is None or not cls.spans:
        return {}
    e = dict(G.cover_issues_edge(cik, cls, cls.spans[-1]))
    e["spans"] = cover_spans(cls.spans)
    e["since"] = e["until"] = e["last_seen"] = None
    runs: dict[str, list] = {}
    for run in sorted(cls.listed, key=lambda r: r.frm):
        runs.setdefault(G.cover_listed_edge(cls, run)["id"], []).append(run)
    listed = []
    for group in runs.values():
        x = dict(G.cover_listed_edge(cls, group[-1]))
        x["spans"] = cover_spans(group)
        for sp, run in zip(x["spans"], group, strict=True):  # each run as its covers named it
            sp["exchange"], sp["symbol"] = run.exchange, _symbol_then(cls, run.last_listed)
        x["since"] = x["until"] = x["last_seen"] = None
        listed.append((x, G.listing_target(ctx.db, G.cs.mic_of(group[-1].exchange))[1]))
    return {"issues": [(e, G.company_node(comp))], "listed_on": listed}


def _symbol_then(cls, day):
    """The class's symbol on the covers up to `day` (its last listing on a run): the latest one
    tagged by then, null when none was."""
    got = None
    for sym, frm, _ in cls.symbols:
        if day is None or frm <= day:
            got = sym
    return got


def securities_history(ctx: G.Ctx, c: Company) -> list:
    """The 12(b) classes its 10-K and 10-Q covers list, every span (G-1g); then the Form 25
    classes no cover class took, from their filed date (first_loaded), as the plain response
    shows them (graph.f25_issues_edge: no look-ahead; a class that ceased under 12d2-2(a) has no
    span)."""
    out = []
    classes, matched = G.cover_classes(ctx, c.cik, None)
    for cls in classes:
        e = dict(G.cover_issues_edge(c.cik, cls, cls.spans[-1]))
        e["spans"] = cover_spans(cls.spans)
        e["since"] = e["until"] = e["last_seen"] = None
        out.append((e, G.cover_security_node(cls)))
    for n in ctx.db.scalars(select(Form25Notice).where(Form25Notice.cik == c.cik)
                            .order_by(Form25Notice.filing_date.desc())):  # fmt: skip
        if n.accession_number in matched:
            continue
        nb = G.security_f25_node(n)
        e = G.f25_issues_edge(n, f"company:{c.cik}", nb["id"])
        if e is not None:
            out.append((dated(e), nb))
    if c.lei:  # international listings by LEI: admitted to terminated, as the plain response
        ctx.keep_ended = True
        try:
            pairs = [p for p in G.securities_of(ctx, c) if p[1]["id"].startswith("security:")
                     and p[0]["citation"].get("accession_number") is None]  # fmt: skip
        finally:
            ctx.keep_ended = False
        out += [(dated(e), nb) for e, nb in pairs]
    return out


def dated(e: dict) -> dict:
    """An edge with since and until (a listing; a Form 25 class from its filed date) as one
    span."""
    e = dict(e)
    since = date.fromisoformat(e["since"]) if e.get("since") else None
    until = date.fromisoformat(e["until"]) if e.get("until") else None
    # a listing's admission is its start ("filing"); a Form 25 is only the first filing we hold
    # naming its class ("first_loaded")
    fb = "first_loaded" if e["citation"].get("accession_number") else "filing"
    e["spans"] = [span(since, until, e["citation"] if since else None,
                       e["citation"] if until else None, "filing" if until else None,
                       fb)]  # fmt: skip
    e["since"] = e["until"] = e["last_seen"] = None
    return e


def timeless(ctx: G.Ctx, pairs: list) -> list:
    """located_in and same_ein: not point-in-time. The plain response shows them once the
    company has a periodic filing by the date, so the one span starts at its first periodic
    filing held (first_loaded) and stays open (plain and history agree, 10 Dec)."""
    firsts = G.first_filing_cites(ctx, [e["source"].split(":", 1)[1] for e, _ in pairs])
    out = []
    for e, nb in pairs:
        e = dict(e)
        f = firsts.get(e["source"].split(":", 1)[1])
        frm = date.fromisoformat(f["filed_date"]) if f else None
        e["spans"] = [span(frm, None, f or e["citation"], from_basis="first_loaded")]
        e["since"] = e["until"] = e["last_seen"] = None
        out.append((e, nb))
    return out


# kept whole under the cap, ahead of the large kinds (PM, 11 Dec): few per centre, and each one
# a role, stake, security, listing, place or EIN link the as_of response shows at its date
SMALL_KINDS = frozenset({"officer_of", "director_of", "ten_pct_owner_of", "activist_stake",
                         "issues", "listed_on", "located_in", "operates_in",
                         "same_ein"})  # fmt: skip


def _recent(pair) -> tuple:
    """Most recent span first: an open span, then the latest end, then the latest start."""
    last = pair[0]["spans"][-1]
    return (last["to"] is None, last["to"] or "", last["from"] or "")


def _complete_from(every: list, kept: list, available: int) -> str | None:
    """The date from which a capped kind is complete in history: every edge left out had ended
    by then. None when one left out is in force today, or was cut before its spans were read
    (the largest holders are ranked first, the rest never replayed)."""
    if available > len(every):
        return None
    ids = {e["id"] for e, _ in kept}
    ends = [e["spans"][-1]["to"] for e, _ in every if e["id"] not in ids]
    return None if not ends or None in ends else max(ends)


def history_expand(ctx: G.Ctx, node: dict, cap: int, prefer: set[str] | None = None
                   ) -> tuple[list, dict, dict, dict, dict]:  # fmt: skip
    """(kept pairs, available per kind, kept_by, coverage, complete_from) for one node, every
    edge ever. The small kinds come first, whole (PM, 11 Dec, option i); then prefer, the
    holders and subsidiaries the plain response keeps today, largest first (PM, 10 Dec; for
    these kinds the smallest may now be dropped); then the other large-kind edges.
    complete_from: per capped kind, the date from which nothing of it is left out."""
    kind, g = G.parse(node["id"])
    by: dict[str, list] = {}
    coverage: dict[str, dict] = {}
    order: dict[str, str] = {}
    saved, ctx.as_of, ctx.today = ctx.as_of, None, date.today()
    ctx.hist_cap, ctx.hist_total = cap, {}
    ctx.hist_prefer = prefer or set()  # kept past the per-kind pre-cut too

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
            firsts = [d for d in (
                ctx.db.scalar(select(func.min(CoverSecurity.filed_date)).where(
                    CoverSecurity.cik == c.cik)),
                ctx.db.scalar(select(func.min(Form25Notice.filing_date)).where(
                    Form25Notice.cik == c.cik))) if d is not None]  # fmt: skip
            cov("issues", min(firsts) if firsts else None)  # the first cover or Form 25 held
            by["located_in"] = timeless(ctx, G.located(ctx, c))
            by["same_ein"] = timeless(ctx, G.same_ein(ctx, c))
            order.update(holds="value_usd as filed (largest in any span)",
                         fund_holds="value_usd as filed (largest in any span)",
                         activist_stake="percent as filed (largest in any span)")  # fmt: skip
        elif kind in ("person", "org") and not g.get("orgsid"):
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
        elif kind == "security" and g.get("clscik"):  # a 12(b) cover class: its own spans
            by.update(cover_class_history(ctx, G._cik(g["clscik"]), node["id"]))
        else:  # security, place, nonprofit: the plain edges carry no history of their own
            ctx.keep_ended = True  # an ended listing or security is part of the history
            try:
                pairs, _, _ = G.expand_uncached(ctx, node, cap)
            finally:
                ctx.keep_ended = False
            by = defaultdict(list)
            for e, nb in pairs:
                if e["kind"] in ("located_in", "same_ein"):
                    by[e["kind"]] += timeless(ctx, [(e, nb)])
                elif e.get("since") or e.get("until"):  # a listing; a Form 25 class
                    by[e["kind"]].append((dated(e), nb))
                else:
                    e = dict(e)
                    e["spans"] = [span(None, None, e["citation"])]
                    e["since"] = e["until"] = e["last_seen"] = None
                    by[e["kind"]].append((e, nb))
    finally:
        ctx.as_of = saved
        ctx.today = saved or date.today()
    by = {k: v for k, v in by.items() if v}
    available = {k: max(len(v), ctx.hist_total.get(k, 0)) for k, v in by.items()}
    # the cap reaches holders (13F, N-PORT) and large subsidiary lists before anything else (PM,
    # 11 Dec, option i): every edge of the small kinds first, by most recent span when they alone
    # exceed the cap; then the large kinds' neighbours the plain response keeps today; then the
    # large kinds share what is left
    small = G._share({k: sorted(v, key=_recent, reverse=True) for k, v in by.items()
                      if k in SMALL_KINDS}, cap)  # fmt: skip
    room = cap - sum(len(v) for v in small.values())
    large = {k: v for k, v in by.items() if k not in SMALL_KINDS}
    today = G._share({k: [p for p in v if prefer and p[1]["id"] in prefer]
                      for k, v in large.items()}, room)  # fmt: skip
    room -= sum(len(v) for v in today.values())
    rest = G._share({k: [p for p in v if not (prefer and p[1]["id"] in prefer)]
                     for k, v in large.items()}, room)  # fmt: skip
    kept = {k: small.get(k, []) + today.get(k, []) + rest.get(k, []) for k in by}
    capped = [k for k in by if available[k] > len(kept.get(k, []))]
    kept_by = {k: "most recent span" if k in SMALL_KINDS else
               "in force today first (as the plain response keeps), then "
               + order.get(k, "most recent span") for k in capped}  # fmt: skip
    complete_from = {k: _complete_from(by[k], kept[k], available[k]) for k in capped}
    pairs = [p for k in by for p in kept.get(k, [])]
    return pairs, available, kept_by, coverage, complete_from
