"""Scheduled SEC polling job: refresh watched companies, then deliver pending notifications.

Single-run guard: PostgreSQL advisory lock (pg_try_advisory_lock) when available; a local
file lock otherwise. Safe to run from cron every INGESTION_POLL_INTERVAL_SECONDS.
"""

from __future__ import annotations

import contextlib
import fcntl
import logging
import time
from collections.abc import Iterator
from pathlib import Path

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.logging import log_event
from app.db.models import Company, CompanyWatch, utcnow
from app.jobs import connections as connections_job
from app.jobs import filings_tracker as tracker_job
from app.jobs import markets as markets_job
from app.services import alerts, quality, retention, universe
from app.services import coverage as coverage_service
from app.services import stats as stats_service
from app.services.events import publish_pending
from app.services.ingestion import finish_run, start_run
from app.services.notifications import deliver_pending
from app.services.sec_client import SecClient

logger = logging.getLogger("app.jobs.poll")
ADVISORY_LOCK_KEY = 7_201_349_001


@contextlib.contextmanager
def single_run_guard(db: Session, lock_file: str = ".poll_sec.lock") -> Iterator[bool]:
    """Yield True if this process holds the poll lock, False if another run is active."""
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        acquired = bool(
            db.execute(text("SELECT pg_try_advisory_lock(:k)"), {"k": ADVISORY_LOCK_KEY}).scalar()
        )
        try:
            yield acquired
        finally:
            if acquired:
                db.execute(text("SELECT pg_advisory_unlock(:k)"), {"k": ADVISORY_LOCK_KEY})
                db.commit()
        return
    path = Path(lock_file)
    fh = path.open("a+")
    try:
        try:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            acquired = True
        except OSError:
            acquired = False
        yield acquired
    finally:
        if acquired:
            fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        fh.close()


def watched_ciks(db: Session, include_all_companies: bool = False) -> list[str]:
    if include_all_companies:
        return list(db.scalars(select(Company.cik).where(Company.last_processed_at.is_not(None))))
    return list(
        db.scalars(select(CompanyWatch.cik).where(CompanyWatch.is_active.is_(True)).distinct())
    )


def run_once(
    db: Session,
    settings: Settings,
    client: SecClient | None = None,
    include_all_companies: bool = False,
    sender=None,
    include_universe: bool = True,
) -> dict:
    with single_run_guard(db, settings.poll_lock_file) as acquired:
        if not acquired:
            log_event(logger, logging.INFO, "poll skipped: another run holds the lock")
            return {"skipped": True}
        own_client = client is None
        client = client or SecClient(settings)
        run = start_run(db, source="sec:poll")
        db.commit()
        ciks = watched_ciks(db, include_all_companies)
        summary = {"companies": len(ciks), "succeeded": 0, "failed": 0, "notifications_created": 0}
        errors: list[str] = []
        try:
            for cik in ciks:
                now = utcnow()
                member = universe.ensure_member(db, cik, source="watch", now=now)
                db.commit()
                ok, error = universe.ingest_member(db, settings, client, member, run, now)
                run = db.merge(run)
                if ok:
                    summary["succeeded"] += 1
                    summary["notifications_created"] += (
                        universe.last_result.notifications_created if universe.last_result else 0
                    )
                else:
                    summary["failed"] += 1
                    errors.append(f"{cik}: {error}")
            if include_universe:
                summary["universe"] = universe.bulk_ingest(db, settings, client, run=run)
                run = db.merge(run)
                errors.extend(summary["universe"].get("errors", []))
            if not errors:
                status = "succeeded"
            elif summary["succeeded"] == 0 and ciks:
                status = "failed"
            else:
                status = "partial"
            finish_run(db, run, status, "; ".join(errors)[:2000] or None)
            db.commit()
            # Sweep: publishes feed rows left pending if an ingestion stopped after its commit.
            summary["events_published"] = publish_pending(db)
            summary["deliveries"] = deliver_pending(db, settings, sender=sender)
            snap = quality.take_snapshot(db, settings, run_id=run.id)
            db.commit()
            summary["snapshot_id"] = str(snap.id)
            try:
                summary["alerts"] = alerts.check_and_notify(db, settings, snap)
            except Exception:  # noqa: BLE001 - an alert failure never fails the poll
                logger.exception("alert check failed")
        finally:
            if own_client:
                client.close()
        log_event(
            logger,
            logging.INFO,
            "poll finished",
            **{k: v for k, v in summary.items() if k != "deliveries"},
        )
        return summary


def maybe_purge(db: Session, settings: Settings, last_day, now=None):
    """Run the retention purge once per UTC day; returns the day it last ran."""
    today = (now or utcnow()).date()
    if not settings.retention_enabled or last_day == today:
        return last_day
    counts = retention.purge(db, settings)
    from app.services.billing.service import expire_grace
    from app.services.oauth.tokens import purge_expired

    counts.update(purge_expired(db))  # payments stage 1: spent OAuth codes and tokens
    counts["billing_grace_checked"] = expire_grace(db)  # unpaid past the grace: back to Free
    db.commit()
    if settings.billing_enabled:  # QA F-028: every live subscription read back once a day
        from app.services.billing import get_provider
        from app.services.billing.service import reconcile

        try:
            out = reconcile(db, settings, get_provider(settings))
            counts.update({f"billing_reconcile_{k}": v for k, v in out.items()})
        except Exception:  # noqa: BLE001 - the purge's other work is done; the next day retries
            db.rollback()
            logger.exception("billing reconcile failed")
    log_event(logger, logging.INFO, "retention purge", **counts)
    return today


def run_forever(session_maker, settings: Settings, include_all_companies: bool = False) -> None:
    purged_on = connections_on = tracked_at = None
    while True:
        db = session_maker()
        try:
            run_once(db, settings, include_all_companies=include_all_companies)
            with single_run_guard(db, lock_file=settings.markets_lock_file) as acquired:
                if acquired:
                    markets_job.maybe_run(db, settings)
                    purged_on = maybe_purge(db, settings, purged_on)
                    connections_on = connections_job.maybe_run(
                        db, settings, connections_on, utcnow().date()
                    )
                    tracked_at = tracker_job.maybe_run(db, settings, tracked_at, utcnow())
                    stats_service.refresh_snapshot(db, settings)  # the public stats (P-01)
                    coverage_service.maybe_refresh(db, settings)  # once a day
                    if settings.leadership_refresh_enabled:  # F-038: withheld slots, nightly
                        from app.services import leadership_withheld

                        leadership_withheld.maybe_refresh(db, utcnow(), settings)
        except Exception:  # noqa: BLE001
            logger.exception("poll iteration crashed")
        finally:
            db.close()
        time.sleep(settings.ingestion_poll_interval_seconds)
