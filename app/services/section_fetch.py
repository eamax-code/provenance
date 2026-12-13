"""Retrying a filing section whose fetch failed (PM, 13 Dec 2026).

A stored fetch_failed row used to count as read, so a filing whose document failed once was never
read again. Now every reader that stores a section (officer changes 5.02/5.07, earnings releases
EX-99.1, prospectuses) follows one rule:

- A failure is retried after 1 h, 2 h, 4 h ... doubling, at most 7 days apart (`backoff`).
- After MAX_ATTEMPTS failures, or at once when SEC answers 404 or 410 (or a 403 that SecClient
  reads as a missing object, raised as SecNotFound), the row is fetch_exhausted: never fetched
  again, and the daily operator alert counts it.
- Our own SEC halt, SEC-wide unavailability (5xx after retries) and a 429 or a rate 403 (our
  request rate) are not the filing's failure: not an attempt, and no row is stored for them, so
  the next normal run fetches the filing. A timeout, another 4xx or a parse error is an attempt.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from app.services.sec_client import SecClientError, SecHalted, SecNotFound

FAILED, EXHAUSTED = "fetch_failed", "fetch_exhausted"
MAX_ATTEMPTS = 6
FIRST_WAIT, LONGEST_WAIT = timedelta(hours=1), timedelta(days=7)
GONE = (404, 410)
NOT_THE_FILING = (429, 403, 500, 502, 503, 504)  # our rate, or SEC down for everyone


def backoff(attempts: int) -> timedelta:
    """The wait after the given number of failed attempts (1 h after the first)."""
    return min(FIRST_WAIT * 2 ** max(attempts - 1, 0), LONGEST_WAIT)


def is_attempt(exc: Exception) -> bool:
    """Whether a failure counts against the filing."""
    if isinstance(exc, SecHalted):
        return False
    if isinstance(exc, SecNotFound):
        return True  # a missing object (404, or a 403 SecClient read as missing)
    code = getattr(exc, "status_code", None) if isinstance(exc, SecClientError) else None
    return code not in NOT_THE_FILING


def due(row, now: datetime) -> bool:
    """A failed row whose wait is over."""
    if row.status != FAILED:
        return False
    return row.fetched_at + backoff(row.fetch_attempts or 1) <= now


def needs_fetch(row, now: datetime) -> bool:
    """Nothing stored yet, or a failed fetch due again."""
    return row is None or due(row, now)


def record_failure(row, exc: Exception, now: datetime) -> None:
    """Count one failed attempt on the row (the caller has checked is_attempt)."""
    row.fetch_attempts = (row.fetch_attempts or 0) + 1
    row.fetched_at = now
    gone = isinstance(exc, SecNotFound) or (
        isinstance(exc, SecClientError) and exc.status_code in GONE
    )
    row.status = EXHAUSTED if gone or row.fetch_attempts >= MAX_ATTEMPTS else FAILED
