"""Operator alerts posted to a chat webhook (ticket 12; see docs/operations.md).

After each poll the poller checks the conditions operations.md asks to alert on and, if
ALERT_WEBHOOK_URL is set, posts one message per condition that has newly started, then again at
most every ALERT_REPEAT_SECONDS while it lasts. The body carries both "text" (Slack) and "content"
(Discord), so either accepts it. Nothing is sent when the URL is unset; the conditions are still
logged.
"""

from __future__ import annotations

import logging
import time

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.logging import log_event
from app.db.models import DataQualitySnapshot, IngestionRun
from app.services import company_calendar

logger = logging.getLogger("app.alerts")
FAILED_RUNS_IN_A_ROW = 2
PENDING_DELIVERY_SECONDS = 3600
LATENCY_SLACK_SECONDS = 600
_last_sent: dict[str, float] = {}  # condition -> when it was last posted (this process)
# The market calendar's deadline query bounds filing_date at the report period less
# company_calendar.REPORT_FILED_SLACK (PM, 11 Dec). Two periodic reports in the data predate their
# period (1997, by 82 days; 2012, by 1 day), both inside the slack; none by more (11 Dec). One that
# does could drop a calendar item, so it alerts. The count reads every filing, so it runs at most
# once a day per process.
EARLY_REPORTS_KNOWN = 0
# P5 (PM, 10 Dec): the disk the database and the dumps share; "/" in the scheduler's container is
# the server's root filesystem, where Docker keeps its volumes
DISK_PATH = "/"
DISK_ALERT_PERCENT = 80
EARLY_REPORTS_EVERY_SECONDS = 86400
# a condition that holds by choice is said once a day, not every alert_repeat_seconds
REPEAT_SECONDS = {"officer_extraction_off": 86400, "sections_exhausted": 86400}
_early: dict[str, float | int | None] = {"at": None, "count": None}


def sec_403_state(settings: Settings) -> tuple[bool, int]:
    """(halted, rate 403s in the last 24 hours) from SecClient's machine-wide state files."""
    from app.services.sec_client import HALT_WINDOW_SECONDS, MachineLimiter

    state = MachineLimiter(settings.sec_rate_file, 1.0)
    count = 0
    try:
        now = time.time()
        for x in state.forbidden_path.read_text().split():
            try:
                count += now - float(x) < HALT_WINDOW_SECONDS
            except ValueError:
                continue
    except OSError:
        pass
    return state.halt_path.exists(), count


def sections_exhausted(db: Session) -> dict[str, tuple[int, int]]:
    """{item: (sections given up, of which in the last 24 hours)} (app/services/section_fetch)."""
    from datetime import UTC, datetime, timedelta

    from sqlalchemy import case, func, select

    from app.db.models import FilingSection
    from app.services.section_fetch import EXHAUSTED

    day = datetime.now(UTC) - timedelta(hours=24)
    rows = db.execute(
        select(FilingSection.item, func.count(),
               func.count(case((FilingSection.fetched_at >= day, 1))))
        .where(FilingSection.status == EXHAUSTED)
        .group_by(FilingSection.item)
    ).all()  # fmt: skip
    return {item: (n, recent) for item, n, recent in rows}


def disk_full(path: str = DISK_PATH) -> str | None:
    """The message when the disk is DISK_ALERT_PERCENT full or more, else None."""
    import shutil

    usage = shutil.disk_usage(path)
    if not usage.total:
        return None
    percent = int(usage.used * 100 // usage.total)
    if percent < DISK_ALERT_PERCENT:
        return None
    free = (f"{usage.free / 1024**3:.1f} GB" if usage.free >= 1024**3
            else f"{usage.free} bytes")  # fmt: skip
    return (f"The disk is {percent}% full ({free} free). The nightly dumps and the database "
            "share it: see docs/runbook-hetzner.md, 'Disk'.")  # fmt: skip


def early_report_filings(db: Session, now: float | None = None) -> int:
    """Periodic reports filed more than REPORT_FILED_SLACK before their period ends."""
    from app.db.models import Filing
    from app.services import company_calendar as cc

    now = time.time() if now is None else now
    if _early["at"] is not None and now - _early["at"] < EARLY_REPORTS_EVERY_SECONDS:
        return int(_early["count"] or 0)
    rows = db.execute(select(Filing.filing_date, Filing.report_date).where(
        Filing.form_type.in_(cc.ANNUAL + cc.QUARTERLY + ("20-F",)),
        Filing.filing_date < Filing.report_date))  # fmt: skip
    count = sum(1 for filed, period in rows if period - filed > cc.REPORT_FILED_SLACK)
    _early.update(at=now, count=count)
    return count


def conditions(db: Session, settings: Settings, snap: DataQualitySnapshot | None) -> dict[str, str]:
    """The alert conditions holding now, as {key: message}."""
    found: dict[str, str] = {}
    recent = db.scalars(
        select(IngestionRun.status)
        .where(IngestionRun.source == "sec:poll", IngestionRun.status != "running")
        .order_by(IngestionRun.started_at.desc())
        .limit(FAILED_RUNS_IN_A_ROW)
    ).all()
    if len(recent) == FAILED_RUNS_IN_A_ROW and all(s == "failed" for s in recent):
        found["ingestion_failing"] = (
            f"The last {FAILED_RUNS_IN_A_ROW} SEC poll runs failed. Check ingestion_runs."
            "error_summary and the SEC User-Agent."
        )
    if snap is not None:
        age = snap.oldest_pending_age_seconds
        if age is not None and age > PENDING_DELIVERY_SECONDS:
            found["delivery_backlog"] = (
                f"{snap.pending_deliveries} webhook or email deliveries are waiting; the oldest "
                f"for {age // 60} minutes."
            )
        p95 = snap.detect_to_process_p95_s
        allowed = settings.ingestion_poll_interval_seconds + LATENCY_SLACK_SECONDS
        if p95 is not None and p95 > allowed:
            found["slow_processing"] = (
                f"Filings take {p95 // 60} minutes from detection to processing (95th percentile, "
                f"last 24 hours), longer than the poll interval allows."
            )
        if snap.duplicate_filings:
            found["duplicate_filings"] = f"{snap.duplicate_filings} duplicate filings recorded."
    full = disk_full()
    if full:
        found["disk_full"] = full
    halted, rate_403s = sec_403_state(settings)
    if halted:
        found["sec_halted"] = (
            "SEC reads are halted (a second rate 403 within 24 hours): every job is stopped. "
            'Review the cause, then remove the halt file. docs/operations.md, "SEC 403s".'
        )
    elif rate_403s:
        # PM, 14 Dec: alert on the first rate 403, not only on a halt
        found["sec_rate_403"] = (
            f"SEC answered {rate_403s} rate 403{'s' if rate_403s != 1 else ''} in the last 24 "
            "hours (every reader paused 10 minutes; a second within 24 hours halts all SEC "
            'reads). Check the logs for "sec 403". docs/operations.md, "SEC 403s".'
        )
    if settings.is_production and not settings.llm_enabled:
        # PM, 11 Dec: production launches without the model (the owner's cost call)
        found["officer_extraction_off"] = (
            "Officer-change extraction is off: LLM_ENABLED is false, so new 8-K item 5.02 "
            "filings are read but no officer changes are extracted from them. Existing rows are "
            'still served. docs/operations.md, "Chat and the language model in production".'
        )
    gave_up = sections_exhausted(db)
    if gave_up:
        total = sum(n for n, _ in gave_up.values())
        recent = sum(r for _, r in gave_up.values())
        by_item = ", ".join(f"{item} {n}" for item, (n, _) in sorted(gave_up.items()))
        found["sections_exhausted"] = (
            f"{total} filing sections could not be fetched (given up after 6 attempts, or SEC "
            f"answered 404 or 410), by item: {by_item}; {recent} in the last 24 hours. "
            'docs/operations.md, "Filing sections: fetch retry".'
        )
    early = early_report_filings(db)
    if early > EARLY_REPORTS_KNOWN:
        found["early_report_filings"] = (
            f"{early} periodic report{'s were' if early != 1 else ' was'} filed more than "
            f"{company_calendar.REPORT_FILED_SLACK.days} days before the period ends. The market "
            "calendar's deadline query may drop it: check the filing dates, and widen "
            "company_calendar.REPORT_FILED_SLACK."
        )
    return found


def check_and_notify(
    db: Session, settings: Settings, snap: DataQualitySnapshot | None, http=None, now=None
) -> list[str]:
    """Post the conditions that are due; returns the keys posted."""
    now = time.time() if now is None else now
    found = conditions(db, settings, snap)
    for key in list(_last_sent):
        if key not in found:  # resolved: a new occurrence alerts again at once
            del _last_sent[key]
    due = [k for k in found if now - _last_sent.get(k, -1e12)
           >= REPEAT_SECONDS.get(k, settings.alert_repeat_seconds)]  # fmt: skip
    for key in due:
        log_event(logger, logging.WARNING, "alert", condition=key, message=found[key])
    if not due or not settings.alert_webhook_url:
        for key in due:
            _last_sent[key] = now
        return []
    text = "\n".join(f"Provenance alert ({settings.app_env}): {found[k]}" for k in due)
    client = http or httpx.Client(timeout=settings.webhook_timeout_seconds)
    try:
        client.post(settings.alert_webhook_url, json={"text": text, "content": text})
    except httpx.HTTPError as exc:
        log_event(logger, logging.WARNING, "alert post failed", error=type(exc).__name__)
        return []
    finally:
        if http is None:
            client.close()
    for key in due:
        _last_sent[key] = now
    return due


def reset() -> None:
    _last_sent.clear()
    _early.update(at=None, count=None)
