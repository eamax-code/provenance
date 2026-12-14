"""The filings history backfill (PM, 14 Dec): a heavy filer's older submissions pages, read for
2021 on, add every filing but the issuance bulk, and nothing they add counts as newly filed: no
watch notification and no event-feed or SSE item (like a company's first ingestion, which also
stores old filings first seen now)."""

from __future__ import annotations

import copy
from datetime import UTC, date, datetime

from sqlalchemy import func, select

from app.db.models import CompanyWatch, Filing, NotificationDelivery
from app.services import filings_history

PAGE = "CIK0000320193-submissions-001.json"
ACCS = ["0000320193-21-000105", "0000320193-21-000110", "0001193125-21-350001",
        "0001193125-21-350002", "0000320193-20-000096"]  # fmt: skip


def _page():
    # the last, filed before 2021 on a page that reaches into it: left out
    return {
        "accessionNumber": ACCS,
        "filingDate": ["2021-10-29", "2021-11-05", "2021-12-01", "2021-12-02", "2020-12-30"],
        "reportDate": ["2021-09-25", "2021-11-04", "", "", "2020-12-26"],
        "acceptanceDateTime": [
            "2021-10-28T18:04:28.000Z",
            "2021-11-05T16:30:00.000Z",
            "2021-12-01T17:00:00.000Z",
            "2021-12-02T17:00:00.000Z",
            "2020-12-30T17:00:00.000Z",
        ],  # fmt: skip
        "form": ["10-K", "8-K", "424B2", "FWP", "10-Q"],
        "primaryDocument": ["aapl-20210925.htm", "d8k.htm", "d424b2.htm", "dfwp.htm", "q.htm"],
    }


def test_the_backfill_keeps_all_but_issuance_forms_and_nothing_counts_as_new(
    db, settings, sec_client, fake_sec, ingested_aapl, submissions_aapl
):
    from app.services.api_keys import create_key_record

    key, _ = create_key_record(db, settings, "h@example.com", "free", None, actor="test")
    db.add(CompanyWatch(api_key_id=key.id, cik="0000320193", destination_type="webhook",
                        destination="https://hooks.example.com/sec", is_active=True,
                        created_at=datetime.now(UTC)))  # fmt: skip
    db.commit()
    sub = copy.deepcopy(submissions_aapl)
    sub["filings"]["files"] = [
        {"name": PAGE, "filingFrom": "2020-12-15", "filingTo": "2021-12-31"},
        # before 2021: never read (the fake SEC has no such page, so a read would fail)
        {"name": "CIK0000320193-submissions-002.json", "filingFrom": "2019-01-01",
         "filingTo": "2020-12-31"},
    ]  # fmt: skip
    fake_sec.add("https://data.sec.gov/submissions/CIK0000320193.json", sub)
    fake_sec.add(f"https://data.sec.gov/submissions/{PAGE}", _page())
    notes = db.scalar(select(func.count()).select_from(NotificationDelivery))

    got = filings_history.backfill(db, sec_client, "0000320193", since=date(2021, 1, 1))
    db.commit()
    assert got == {"pages": 1, "inserted": 2, "updated": 0, "excluded": 2}
    rows = {f.accession_number: f for f in db.scalars(
        select(Filing).where(Filing.accession_number.in_(ACCS)))}  # fmt: skip
    assert sorted(f.form_type for f in rows.values()) == ["10-K", "8-K"]
    assert {f.stream_status for f in rows.values()} == {"skipped"}  # never in the event feed
    assert db.scalar(select(func.count()).select_from(NotificationDelivery)) == notes
    # a second run adds nothing
    again = filings_history.backfill(db, sec_client, "0000320193", since=date(2021, 1, 1))
    assert again["inserted"] == 0


def test_the_excluded_forms_are_the_issuance_bulk_only():
    # PM, 14 Dec: 424(b) supplements, free-writing prospectuses and funds' 497 supplements; every
    # report, proxy, ownership and registration form stays
    assert filings_history.EXCLUDED_FORMS == {
        "424B1",
        "424B2",
        "424B3",
        "424B4",
        "424B5",
        "424B7",
        "424B8",
        "FWP",
        "497",
        "497K",
        "497J",
    }
