"""API usage metering and quota checks."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.db.models import ApiUsage, CompanyWatch, ListingWatch, TypeWatch, utcnow


def record_usage(
    db: Session,
    api_key_id: uuid.UUID,
    request_id: str,
    route_template: str,
    http_status: int,
    units: int = 1,
    response_bytes: int | None = None,
    export_rows: int | None = None,
    occurred_at: datetime | None = None,
) -> None:
    db.add(
        ApiUsage(
            api_key_id=api_key_id,
            request_id=request_id,
            route_template=route_template,
            http_status=http_status,
            units=units,
            response_bytes=response_bytes,
            export_rows=export_rows,
            occurred_at=occurred_at or utcnow(),
        )
    )
    db.commit()


# F-044 (QA, 23 Dec): requests the API refused (no access, plan feature not included, over the rate
# or the quota) are recorded for the usage page's error counts but never count toward the quota
REFUSED = (401, 403, 429)


def month_start(now: datetime | None = None) -> datetime:
    now = now or datetime.now(UTC)
    return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def requests_this_month(db: Session, api_key_id: uuid.UUID, now: datetime | None = None) -> int:
    return int(
        db.scalar(
            select(func.coalesce(func.sum(ApiUsage.units), 0)).where(
                ApiUsage.api_key_id == api_key_id,
                ApiUsage.occurred_at >= month_start(now),
                ApiUsage.http_status.not_in(REFUSED),
            )
        )
        or 0
    )


def owner_key_ids(db: Session, api_key_id: uuid.UUID) -> list[uuid.UUID]:
    """F-032 (QA, 22 Dec): every key of the same owner (the account's email), revoked ones
    included: the monthly quota and the rate limit belong to the owner, not to one key."""
    from app.db.models import ApiKey

    owner = db.scalar(select(ApiKey.owner_email).where(ApiKey.id == api_key_id))
    if owner is None:
        return [api_key_id]
    return list(db.scalars(select(ApiKey.id).where(
        func.lower(ApiKey.owner_email) == owner.strip().lower())))  # fmt: skip


def owner_requests_this_month(
    db: Session, api_key_id: uuid.UUID, now: datetime | None = None
) -> int:
    """The month's requests across all of the owner's keys (the figure the quota enforces)."""
    ids = owner_key_ids(db, api_key_id)
    return int(
        db.scalar(
            select(func.coalesce(func.sum(ApiUsage.units), 0)).where(
                ApiUsage.api_key_id.in_(ids),
                ApiUsage.occurred_at >= month_start(now),
                ApiUsage.http_status.not_in(REFUSED),
            )
        )
        or 0
    )


def owner_bucket(owner_email: str | None, api_key_id) -> str:
    """The rate limiter's key for an owner: a hash of the email (no address in the counters
    table); a key without an owner keeps its own bucket."""
    import hashlib

    if not owner_email:
        return str(api_key_id)
    return "owner:" + hashlib.sha256(owner_email.strip().lower().encode()).hexdigest()[:24]


def usage_summary(db: Session, api_key_id: uuid.UUID, start: datetime, end: datetime) -> dict:
    base = select(
        func.count(ApiUsage.id),
        func.coalesce(func.sum(case((ApiUsage.http_status < 400, 1), else_=0)), 0),
        func.coalesce(func.sum(case((ApiUsage.http_status >= 400, 1), else_=0)), 0),
        func.coalesce(func.sum(ApiUsage.export_rows), 0),
        func.coalesce(
            func.sum(case((ApiUsage.export_rows.is_not(None), ApiUsage.response_bytes), else_=0)),
            0,
        ),
        func.coalesce(func.sum(ApiUsage.response_bytes), 0),
    ).where(
        ApiUsage.api_key_id == api_key_id,
        ApiUsage.occurred_at >= start,
        ApiUsage.occurred_at < end,
    )
    total, ok, errors, export_rows, export_bytes, total_bytes = db.execute(base).one()
    by_route_rows = db.execute(
        select(ApiUsage.route_template, func.count(ApiUsage.id))
        .where(
            ApiUsage.api_key_id == api_key_id,
            ApiUsage.occurred_at >= start,
            ApiUsage.occurred_at < end,
        )
        .group_by(ApiUsage.route_template)
        .order_by(func.count(ApiUsage.id).desc())
    ).all()
    return {
        "total_requests": int(total),
        "successful_requests": int(ok),
        "error_requests": int(errors),
        "requests_by_route": {r: int(c) for r, c in by_route_rows},
        "export_rows": int(export_rows),
        "export_bytes": int(export_bytes),
        "response_bytes": int(total_bytes),
    }


def watched_companies_used(db: Session, api_key_id: uuid.UUID) -> int:
    return int(
        db.scalar(
            select(func.count(func.distinct(CompanyWatch.cik))).where(
                CompanyWatch.api_key_id == api_key_id, CompanyWatch.is_active.is_(True)
            )
        )
        or 0
    ) + _type_watches(db, api_key_id)  # a type watch counts as one watch (T-01)


def _type_watches(db: Session, api_key_id: uuid.UUID) -> int:
    return int(
        db.scalar(
            select(func.count(TypeWatch.id)).where(
                TypeWatch.api_key_id == api_key_id, TypeWatch.is_active.is_(True)
            )
        )
        or 0
    )


def active_watches_used(db: Session, api_key_id: uuid.UUID) -> int:
    """Active company watches plus active listing watches: both count toward the plan."""
    companies = db.scalar(
        select(func.count(CompanyWatch.id)).where(
            CompanyWatch.api_key_id == api_key_id, CompanyWatch.is_active.is_(True)
        )
    )
    listings = db.scalar(
        select(func.count(ListingWatch.id)).where(
            ListingWatch.api_key_id == api_key_id, ListingWatch.is_active.is_(True)
        )
    )
    return int(companies or 0) + int(listings or 0) + _type_watches(db, api_key_id)


MAX_SERIES_DAYS = 366


def daily_usage(db: Session, api_key_id: uuid.UUID, start: datetime, end: datetime) -> list[dict]:
    """Requests and errors per UTC day in [start, end), every day present (zeros included);
    at most the last MAX_SERIES_DAYS days of the window."""
    first = max(start, end - timedelta(days=MAX_SERIES_DAYS)).astimezone(UTC).date()
    if db.get_bind().dialect.name == "postgresql":
        day = func.date(func.timezone("UTC", ApiUsage.occurred_at))
    else:
        day = func.date(ApiUsage.occurred_at)
    rows = db.execute(
        select(
            day.label("day"),
            func.count(ApiUsage.id),
            func.coalesce(func.sum(case((ApiUsage.http_status >= 400, 1), else_=0)), 0),
        )
        .where(
            ApiUsage.api_key_id == api_key_id,
            ApiUsage.occurred_at >= datetime.combine(first, datetime.min.time(), UTC),
            ApiUsage.occurred_at < end,
        )
        .group_by(day)
    ).all()
    found = {str(d)[:10]: (int(n), int(e)) for d, n, e in rows}
    out, d, last = [], first, (end - timedelta(microseconds=1)).astimezone(UTC).date()
    while d <= last:
        n, e = found.get(d.isoformat(), (0, 0))
        out.append({"day": d, "requests": n, "errors": e})
        d += timedelta(days=1)
    return out
