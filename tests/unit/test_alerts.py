"""Operator alerts and the poller's daily retention purge (ticket 12)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest

from app.db.models import DataQualitySnapshot, IngestionRun
from app.jobs.poll_sec import maybe_purge
from app.services import alerts


@pytest.fixture(autouse=True)
def _fresh(monkeypatch):
    import shutil
    from collections import namedtuple

    # the conditions never depend on the machine running the tests (this Mac's disk is 95% full)
    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(shutil, "disk_usage", lambda p: usage(100, 10, 90))
    alerts.reset()
    yield
    alerts.reset()


def _runs(db, *statuses):
    start = datetime(2026, 11, 6, tzinfo=UTC)
    for i, status in enumerate(statuses):
        db.add(
            IngestionRun(source="sec:poll", status=status, started_at=start + timedelta(minutes=i))
        )
    db.commit()


def _snap(**kw):
    return DataQualitySnapshot(
        oldest_pending_age_seconds=kw.get("age"),
        pending_deliveries=kw.get("pending", 0),
        detect_to_process_p95_s=kw.get("p95"),
        duplicate_filings=kw.get("dups", 0),
    )


def _webhook():
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        return httpx.Response(200)

    return sent, httpx.Client(transport=httpx.MockTransport(handler))


def test_conditions(db, settings):
    _runs(db, "succeeded", "failed", "failed")
    found = alerts.conditions(db, settings, _snap(age=7200, pending=4, p95=3600, dups=1))
    assert set(found) == {
        "ingestion_failing",
        "delivery_backlog",
        "slow_processing",
        "duplicate_filings",
    }
    assert "120 minutes" in found["delivery_backlog"]
    db.query(IngestionRun).delete()
    _runs(db, "failed", "succeeded")
    assert alerts.conditions(db, settings, _snap(age=60, p95=60)) == {}


def test_posts_once_then_repeats_hourly_and_again_after_recovery(db, settings, monkeypatch):
    monkeypatch.setattr(settings, "alert_webhook_url", "https://hooks.example.test/x")
    sent, http = _webhook()
    snap = _snap(age=7200, pending=2)
    assert alerts.check_and_notify(db, settings, snap, http=http, now=0) == ["delivery_backlog"]
    assert "deliveries are waiting" in sent[0]["text"] and sent[0]["content"] == sent[0]["text"]
    assert alerts.check_and_notify(db, settings, snap, http=http, now=600) == []
    assert alerts.check_and_notify(db, settings, snap, http=http, now=3600) == ["delivery_backlog"]
    assert alerts.check_and_notify(db, settings, _snap(age=10), http=http, now=3700) == []
    assert alerts.check_and_notify(db, settings, snap, http=http, now=3800) == ["delivery_backlog"]
    assert len(sent) == 3


def test_no_url_sends_nothing(db, settings):
    sent, http = _webhook()
    assert alerts.check_and_notify(db, settings, _snap(dups=3), http=http, now=0) == []
    assert sent == []


def test_retention_runs_once_a_day(db, settings, monkeypatch):
    calls = []
    monkeypatch.setattr(
        "app.services.retention.purge", lambda db, settings: calls.append(1) or {"api_usage": 0}
    )
    day1 = datetime(2026, 11, 6, 3, tzinfo=UTC)
    last = maybe_purge(db, settings, None, now=day1)
    last = maybe_purge(db, settings, last, now=day1 + timedelta(hours=5))
    last = maybe_purge(db, settings, last, now=day1 + timedelta(days=1))
    assert len(calls) == 2
    monkeypatch.setattr(settings, "retention_enabled", False)
    assert maybe_purge(db, settings, None, now=day1) is None and len(calls) == 2


def _report(db, n, filed, period, form="10-Q"):
    from app.db.models import Filing

    db.add(Filing(cik="0000999001", accession_number=f"0000999001-99-{n:06d}", form_type=form,
                  filing_date=filed, report_date=period, source_url="https://www.sec.gov/x",
                  first_detected_at=datetime.now(UTC), quality_status="ok"))  # fmt: skip
    db.commit()


def test_a_report_filed_more_than_the_slack_before_its_period_alerts(db, settings):
    # PM, 11 Dec: the market calendar's deadline query bounds filing_date at the report period
    # less 120 days (company_calendar.REPORT_FILED_SLACK). The data's two early reports are
    # inside it (82 days, 1997; 1 day, 2012). One beyond it could drop an item: say so.
    from datetime import date

    from app.db.models import Company

    db.add(Company(cik="0000999001", legal_name="EARLY CO", source_url="https://www.sec.gov/",
                   first_detected_at=datetime.now(UTC), quality_status="ok"))  # fmt: skip
    _report(db, 1, date(1997, 2, 28), date(1997, 5, 21), "10-K")  # 82 days before
    _report(db, 2, date(2012, 5, 15), date(2012, 5, 16), "10-Q/A")  # 1 day
    _report(db, 3, date(2026, 1, 1), date(2026, 5, 1))  # 120 days: inside the slack
    assert "early_report_filings" not in alerts.conditions(db, settings, None)
    _report(db, 4, date(2026, 1, 1), date(2026, 6, 30))  # 180 days before its period
    assert "early_report_filings" not in alerts.conditions(db, settings, None)  # once a day
    alerts.reset()
    found = alerts.conditions(db, settings, None)
    assert found["early_report_filings"].startswith("1 periodic report was filed more than 120")


def test_a_disk_80_percent_full_alerts(db, settings, monkeypatch):
    # P5 (PM, 10 Dec): the server's disk at 80% alerts, through the same channel
    import shutil
    from collections import namedtuple

    usage = namedtuple("usage", "total used free")
    monkeypatch.setattr(shutil, "disk_usage", lambda p: usage(100, 79, 21))
    assert "disk_full" not in alerts.conditions(db, settings, None)
    monkeypatch.setattr(shutil, "disk_usage", lambda p: usage(1000, 805, 195))
    found = alerts.conditions(db, settings, None)
    assert found["disk_full"].startswith("The disk is 80% full (195 bytes free")


def test_production_without_the_model_says_officer_changes_are_not_extracted(
    db, settings, monkeypatch
):
    # PM, 11 Dec: production launches with LLM_ENABLED=false (a hosted model is the owner's cost
    # call), so new 8-K item 5.02 officer changes are not extracted. The gap is said, once a day,
    # so it is not forgotten; existing rows are still served.
    monkeypatch.setattr(settings, "alert_webhook_url", "https://hooks.example.test/x")
    assert "officer_extraction_off" not in alerts.conditions(db, settings, None)  # development
    monkeypatch.setattr(settings, "app_env", "production")
    found = alerts.conditions(db, settings, None)
    assert "LLM_ENABLED is false" in found["officer_extraction_off"]
    assert "5.02" in found["officer_extraction_off"]
    sent, http = _webhook()
    assert alerts.check_and_notify(db, settings, None, http=http, now=0) == [
        "officer_extraction_off"
    ]
    for hour in range(1, 24):  # the hourly checks of one day post nothing more
        assert alerts.check_and_notify(db, settings, None, http=http, now=hour * 3600) == []
    assert alerts.check_and_notify(db, settings, None, http=http, now=86400) == [
        "officer_extraction_off"
    ]
    monkeypatch.setattr(settings, "llm_enabled", True)
    assert "officer_extraction_off" not in alerts.conditions(db, settings, None)


def test_the_first_rate_403_alerts_and_a_halt_alerts(db, settings):
    # PM, 14 Dec: the operator hears of the first rate 403, not only of a halt
    import time
    from pathlib import Path

    rate = Path(settings.sec_rate_file)
    rate.parent.mkdir(parents=True, exist_ok=True)
    forbidden, halt = rate.with_name(rate.name + ".403"), rate.with_name(rate.name + ".halt")
    try:
        assert not {"sec_rate_403", "sec_halted"} & set(alerts.conditions(db, settings, None))
        forbidden.write_text(f"{time.time() - 25 * 3600!r}\n")  # older than a day: quiet
        assert "sec_rate_403" not in alerts.conditions(db, settings, None)
        forbidden.write_text(f"{time.time() - 25 * 3600!r}\n{time.time() - 60!r}\n")
        found = alerts.conditions(db, settings, None)
        assert "1 rate 403 in the last 24" in found["sec_rate_403"] and "sec_halted" not in found
        halt.write_text("403 at 2.0; earlier 403 at 1.0\n")
        found = alerts.conditions(db, settings, None)
        assert "halted" in found["sec_halted"] and "sec_rate_403" not in found
    finally:
        forbidden.unlink(missing_ok=True)
        halt.unlink(missing_ok=True)
