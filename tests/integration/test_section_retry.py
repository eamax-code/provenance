"""Fetch retry in the readers (PM, 13 Dec 2026): a failed section is fetched again when its
backoff is over, in place (the same row); 404/410 gives up at once; our SEC halt, SEC-wide
unavailability or our rate (429) stores no row at all, so the next normal run fetches it. The
same rule for officer changes (5.02), earnings releases (EX-99.1) and prospectuses, the live 8-K
job's "already read", and the daily operator alert's count of sections given up."""

# ruff: noqa: F811  (pytest fixtures imported by name and taken as parameters)
from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

from sqlalchemy import func, select

from app.db.models import Company, Filing, FilingSection, utcnow
from app.services import officer_changes as oc
from app.services import prospectus as pr
from app.services import releases
from tests.integration.test_officer_changes import (
    HOFFMAN,
    ExtractingLLM,
    change,
    leadership_8k,  # noqa: F401
)
from tests.integration.test_prospectus import S1, going_public  # noqa: F401


def _rows(db, accession, item):
    return db.scalars(select(FilingSection).where(FilingSection.accession_number == accession,
                                                  FilingSection.item == item)).all()  # fmt: skip


def _age(db, row, hours):
    row.fetched_at = datetime.now(UTC) - timedelta(hours=hours)
    db.commit()


def test_officer_changes_retry_in_place_then_extract(db, leadership_8k, fake_sec, sec_client):
    url = oc.document_url(leadership_8k)
    fake_sec.add(url, None, status=400)
    oc.ensure_extracted(db, [leadership_8k], sec=sec_client, llm=None)
    (row,) = _rows(db, leadership_8k.accession_number, oc.LEADERSHIP_ITEM)
    assert (row.status, row.fetch_attempts) == ("fetch_failed", 1)
    calls = len(fake_sec.calls)
    oc.ensure_extracted(db, [leadership_8k], sec=sec_client, llm=None)
    assert len(fake_sec.calls) == calls  # not due yet: no request
    _age(db, row, 1)
    fake_sec.add(url, HOFFMAN)
    done = oc.ensure_extracted(db, [leadership_8k], sec=sec_client, llm=ExtractingLLM([change()]))
    (again,) = _rows(db, leadership_8k.accession_number, oc.LEADERSHIP_ITEM)
    assert again.id == row.id and again.status == "ok" and again.fetch_attempts == 1
    assert done["extracted"] == 1


def test_a_halt_or_our_rate_stores_nothing(db, leadership_8k, fake_sec, sec_client):
    url = oc.document_url(leadership_8k)
    for status in (429, 503):
        fake_sec.add(url, None, status=status)
        oc.ensure_extracted(db, [leadership_8k], sec=sec_client, llm=None)
        assert _rows(db, leadership_8k.accession_number, oc.LEADERSHIP_ITEM) == [], status
    fake_sec.add(url, HOFFMAN)
    oc.ensure_extracted(db, [leadership_8k], sec=sec_client, llm=None)
    (row,) = _rows(db, leadership_8k.accession_number, oc.LEADERSHIP_ITEM)
    assert (row.status, row.fetch_attempts) == ("ok", 0)


def test_gone_gives_up_at_once_and_is_never_fetched_again(db, leadership_8k, fake_sec,
                                                          sec_client):  # fmt: skip
    fake_sec.add(oc.document_url(leadership_8k), None, status=410)
    oc.ensure_extracted(db, [leadership_8k], sec=sec_client, llm=None)
    (row,) = _rows(db, leadership_8k.accession_number, oc.LEADERSHIP_ITEM)
    assert (row.status, row.fetch_attempts) == ("fetch_exhausted", 1)
    _age(db, row, 24 * 30)
    calls = len(fake_sec.calls)
    oc.ensure_extracted(db, [leadership_8k], sec=sec_client, llm=None)
    assert len(fake_sec.calls) == calls


def test_the_live_8k_job_reads_a_due_failure_again(db, leadership_8k):
    from app.jobs import current_8k

    row = FilingSection(cik=leadership_8k.cik, accession_number=leadership_8k.accession_number,
                        item=oc.LEADERSHIP_ITEM, status="fetch_failed", fetch_attempts=2,
                        source_url="https://www.sec.gov/x",
                        fetched_at=datetime.now(UTC))  # fmt: skip
    db.add(row)
    db.commit()
    assert current_8k._already_read(db, leadership_8k.accession_number)  # waiting
    _age(db, row, 2)
    assert not current_8k._already_read(db, leadership_8k.accession_number)  # due again
    row.status = "fetch_exhausted"
    db.commit()
    assert current_8k._already_read(db, leadership_8k.accession_number)  # given up


def _release(db):
    db.add(Company(cik="0000990001", legal_name="Release Co", source_url="https://www.sec.gov/",
                   first_detected_at=utcnow(), quality_status="ok"))  # fmt: skip
    f = Filing(cik="0000990001", accession_number="0000990001-26-000001", form_type="8-K",
               filing_date=date(2026, 11, 2), first_detected_at=utcnow(), quality_status="ok",
               source_url="https://www.sec.gov/Archives/edgar/data/990001/x-index.htm")  # fmt: skip
    db.add(f)
    db.commit()
    return f


def test_earnings_releases_follow_the_same_rule(db, fake_sec, sec_client):
    f = _release(db)
    fake_sec.add(f.source_url, None, status=503)
    assert releases.ensure_read(db, f, sec_client) == "failed"
    assert _rows(db, f.accession_number, releases.ITEM) == []  # SEC down: nothing stored
    fake_sec.add(f.source_url, None, status=400)
    releases.ensure_read(db, f, sec_client)
    (row,) = _rows(db, f.accession_number, releases.ITEM)
    assert (row.status, row.fetch_attempts) == ("fetch_failed", 1)
    assert releases.ensure_read(db, f, sec_client) == "stored"  # waiting
    _age(db, row, 1)
    fake_sec.add(f.source_url, None, status=404)
    releases.ensure_read(db, f, sec_client)
    (row,) = _rows(db, f.accession_number, releases.ITEM)
    assert (row.status, row.fetch_attempts) == ("fetch_exhausted", 2)


def test_prospectuses_follow_the_same_rule(db, going_public, fake_sec, sec_client):
    url = pr.document_url(going_public)
    fake_sec.add(url, None, status=400)
    pr.ensure_read(db, going_public, sec_client)
    failed = db.scalars(select(FilingSection).where(
        FilingSection.accession_number == going_public.accession_number)).all()  # fmt: skip
    assert [(r.status, r.fetch_attempts) for r in failed] == [("fetch_failed", 1)]
    _age(db, failed[0], 1)
    fake_sec.add(url, S1)
    assert pr.ensure_read(db, going_public, sec_client) == "read"
    n = db.scalar(select(func.count()).select_from(FilingSection).where(
        FilingSection.accession_number == going_public.accession_number,
        FilingSection.status == "fetch_failed"))  # fmt: skip
    assert n == 0  # the failure gave way to the sections read


def test_the_daily_alert_counts_sections_given_up(db, settings):
    from app.services import alerts

    for i, item in enumerate(("5.02", "ex:99.1", "ex:99.1")):
        db.add(FilingSection(cik="0000990002", accession_number=f"0000990002-26-00000{i}",
                             item=item, status="fetch_exhausted", fetch_attempts=6,
                             source_url="https://www.sec.gov/x", fetched_at=utcnow()))  # fmt: skip
    db.commit()
    found = alerts.conditions(db, settings, None)
    msg = found["sections_exhausted"]
    assert "3 filing sections" in msg and "ex:99.1 2" in msg and "5.02 1" in msg
    assert alerts.REPEAT_SECONDS["sections_exhausted"] == 86400
