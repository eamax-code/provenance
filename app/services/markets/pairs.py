"""UX P1-12: a delisting and a new listing of the same issuer a few days apart are one change,
not two corporate events: "ISIN changed" (a new ISIN, often a new holding company or a
re-registration) or "Moved venue" (the same ISIN on another market, e.g. EXGM to MTAA). Derived
at read time from the stored events; nothing is written.

Rules (docs/contracts/listing-changes.md): a delisting and a new listing (or IPO) of the same
instrument type, dated at most PAIR_DAYS apart in either order, pair when
  - the ISIN is the same and the venue differs: moved_venue (match "isin");
  - the ISIN differs and the issuer LEI is the same: isin_changed (match "lei");
  - the ISIN differs and the issuer name is the same, the LEIs differing or missing:
    isin_changed (match "name": a new holding company keeps the name, not the LEI).
Each event pairs at most once: same-ISIN first, then LEI, then name; on the same venue first;
the nearest date first. FIRDS dates a delisting by its file, so a Friday delisting and a Monday
listing are one change.
"""

from __future__ import annotations

from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db.models import ListedInstrument, ListingEvent

PAIR_DAYS = 5
OUT_TYPES = ("delisting",)
IN_TYPES = ("new_listing", "ipo")
_RANK = {"isin": 0, "lei": 1, "name": 2}


def _name(value: str | None) -> str:
    return " ".join((value or "").lower().split())


def _side(e: ListingEvent) -> dict:
    return {"isin": e.isin, "mic": e.mic, "event_date": e.event_date.isoformat()
            if e.event_date else None}  # fmt: skip


def pair(rows: list[tuple[ListingEvent, str | None, str | None]]) -> dict:
    """{event id: change} for (event, issuer LEI, instrument type) rows, both sides of each
    pair carrying the same change."""
    outs = [r for r in rows if r[0].event_type in OUT_TYPES and r[0].event_date]
    ins = [r for r in rows if r[0].event_type in IN_TYPES and r[0].event_date]
    edges = []
    for o, olei, otype in outs:
        for i, ilei, itype in ins:
            gap = abs((i.event_date - o.event_date).days)
            if gap > PAIR_DAYS or otype != itype:
                continue
            if o.isin and o.isin == i.isin:
                if o.mic == i.mic:
                    continue  # the same line delisted and relisted: not a change of either
                kind, match = "moved_venue", "isin"
            elif olei and olei == ilei:
                kind, match = "isin_changed", "lei"
            elif _name(o.issuer_name) and _name(o.issuer_name) == _name(i.issuer_name):
                kind, match = "isin_changed", "name"
            else:
                continue
            edges.append(((_RANK[match], o.mic != i.mic, gap, o.listing_key, i.listing_key,
                           str(o.id), str(i.id)), kind, match, o, i))  # fmt: skip
    edges.sort(key=lambda x: x[0])
    used: set = set()
    out: dict = {}
    for _, kind, match, o, i in edges:
        if o.id in used or i.id in used:
            continue
        used |= {o.id, i.id}
        change = {"kind": kind, "match": match, "derived": True, "from": _side(o),
                  "to": _side(i)}  # fmt: skip
        out[o.id] = change
        out[i.id] = change
    return out


def changes_for(db: Session, events: list[ListingEvent]) -> dict:
    """The changes of these events, paired against every delisting and new listing dated within
    two pair windows of them (so a partner outside the page is still found)."""
    dated = [e.event_date for e in events if e.event_date and e.event_type in OUT_TYPES + IN_TYPES]
    if not dated:
        return {}
    start: date = min(dated) - timedelta(days=2 * PAIR_DAYS)
    end: date = max(dated) + timedelta(days=2 * PAIR_DAYS)
    rows = db.execute(
        select(ListingEvent, ListedInstrument.issuer_lei, ListedInstrument.instrument_type)
        .join(ListedInstrument, ListedInstrument.id == ListingEvent.instrument_id)
        .where(ListingEvent.event_type.in_(OUT_TYPES + IN_TYPES),
               ListingEvent.event_date >= start, ListingEvent.event_date <= end)
    ).all()  # fmt: skip
    from app.schemas.markets import ListingChange

    found = pair([tuple(r) for r in rows])
    return {e.id: ListingChange.model_validate(found[e.id]) for e in events if e.id in found}
