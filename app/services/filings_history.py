"""A company's older filings, from the submissions pages its `recent` block leaves out (PM, 14 Dec).

SEC's submissions JSON lists about the last 1,000 filings in `recent` and points to older pages in
`files`. Ingestion reads only `recent`, so for a heavy filer (JPMorgan, Bank of America, Goldman
Sachs) the filings list started in late 2025. `backfill` reads the pages that reach back to a date
and adds every filing on them since that date, except the issuance bulk (EXCLUDED_FORMS: the
pricing supplements and free-writing prospectuses that fill a bank's pages, and funds' 497s).

What it adds is history, never news: rows keep stream_status "skipped" (no event-feed or SSE item,
ADR 0007) and no notification is created (ADR 0004), as for a company's first ingestion, which also
stores old filings first seen now (and counts them as processed that day, as quality does).
"""

from __future__ import annotations

from datetime import date

from sqlalchemy.orm import Session

from app.db.models import utcnow
from app.services.ingestion import history_page_names, parse_filings_block, upsert_filings
from app.services.sec_client import SecClient

# the issuance bulk left out of a company's history (docs/data-rights.md, PM 14 Dec): prospectus
# supplements under Rule 424(b), free-writing prospectuses, and funds' prospectus supplements
# (497, 497K, 497J): about 720,000 of the 871,000 filings on the measured pages
EXCLUDED_FORMS = frozenset(
    {"424B1", "424B2", "424B3", "424B4", "424B5", "424B7", "424B8", "FWP", "497", "497K", "497J"}
)


def backfill(db: Session, client: SecClient, cik: str, since: date, run_id=None,
             excluded: frozenset[str] = EXCLUDED_FORMS) -> dict:  # fmt: skip
    """Add the filings since `since` on the company's older submissions pages, but `excluded`
    forms; only pages whose range reaches `since` are read. Returns pages read and rows inserted,
    updated and excluded."""
    sub = client.fetch_submissions(cik).data
    listed = set(history_page_names(sub))
    files = ((sub.get("filings") or {}).get("files") or []) if isinstance(sub, dict) else []
    names = [f["name"] for f in files if isinstance(f, dict) and f.get("name") in listed
             and (f.get("filingTo") or "9999") >= since.isoformat()]  # fmt: skip
    www = client.settings.sec_base_www_url
    recs, seen, dropped = [], set(), 0
    for name in names:
        page = client.get_json(f"{client.settings.sec_base_data_url}/submissions/{name}").data
        for rec in parse_filings_block(cik, page, www) if isinstance(page, dict) else []:
            if rec.filing_date is None or rec.filing_date < since or rec.accession_number in seen:
                continue
            if (rec.form_type or "").upper() in excluded:
                dropped += 1
                continue
            rec.from_history_page = True
            seen.add(rec.accession_number)
            recs.append(rec)
    ins, upd, _ = upsert_filings(db, recs, run_id, utcnow())
    return {"pages": len(names), "inserted": ins, "updated": upd, "excluded": dropped}
