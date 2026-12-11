"""P5 (PM, 10 Dec): the SEC halt file stops a job in production. A second 403 within 24 hours
writes <SEC_RATE_FILE>.halt (app/services/sec_client.MachineLimiter); while it exists no process
reads SEC. Proven here on the poller itself: with the file present, a poll makes no SEC request
and records a failed run; removed, the next poll reads again."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select

from app.db.models import Company, IngestionRun
from app.jobs.poll_sec import run_once


def _watched(db):
    now = datetime.now(UTC)  # processed once: the poller keeps it current
    db.add(Company(cik="0000320193", legal_name="Apple Inc.", source_url="https://www.sec.gov/",
                   first_detected_at=now, last_processed_at=now, quality_status="ok"))  # fmt: skip
    db.commit()


def test_the_halt_file_stops_a_poll_before_any_sec_request(db, settings, fake_sec):
    from app.services.sec_client import SecClient

    # as in production: the machine limiter on (production refuses 0, which would turn the halt
    # file off with it); the test suite's settings turn it off
    settings = settings.model_copy(update={"sec_max_requests_per_second": 4.0})
    sec_client = SecClient(settings, http=fake_sec.client(), sleep=lambda s: None)
    _watched(db)
    halt = (
        Path(settings.sec_rate_file)
        .expanduser()
        .with_name(Path(settings.sec_rate_file).name + ".halt")
    )
    halt.parent.mkdir(parents=True, exist_ok=True)
    halt.write_text("403 at 1.0; earlier 403 at 0.5\n")
    summary = run_once(db, settings, client=sec_client, include_all_companies=True,
                       include_universe=False)  # fmt: skip
    assert fake_sec.calls == []  # not one request while halted
    assert summary["succeeded"] == 0 and summary["failed"] == 1
    run = db.scalars(select(IngestionRun).order_by(IngestionRun.started_at.desc())).first()
    assert run.status == "failed" and "SecHalted" in (run.error_summary or "")
    # removed once the cause is reviewed: the next poll reads SEC again
    halt.unlink()
    summary = run_once(db, settings, client=sec_client, include_all_companies=True,
                       include_universe=False)  # fmt: skip
    assert fake_sec.calls and summary["succeeded"] == 1
