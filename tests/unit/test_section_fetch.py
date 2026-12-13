"""Retrying a filing section whose fetch failed (PM, 13 Dec 2026): 1 h, 2 h, 4 h ... capped at 7
days; given up (fetch_exhausted) after 6 attempts or at once when SEC answers 404 or 410. Our own
SEC halt, SEC-wide unavailability and a 429 or 403 (our rate) are not the filing's failure: not an
attempt, and no fetch_failed row is created for them."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from app.services import section_fetch as sf
from app.services.sec_client import SecClientError, SecHalted, SecNotFound, SecUnavailable

NOW = datetime(2026, 12, 13, 12, 0, tzinfo=UTC)


def test_the_backoff_doubles_from_an_hour_to_at_most_a_week():
    assert [sf.backoff(n) for n in range(1, 7)] == [
        timedelta(hours=h) for h in (1, 2, 4, 8, 16, 32)
    ]
    assert sf.backoff(8) == timedelta(hours=128)  # under the cap
    assert sf.backoff(9) == timedelta(days=7) and sf.backoff(20) == timedelta(days=7)


@pytest.mark.parametrize("exc,attempt", [
    (SecHalted("halted"), False),
    (SecUnavailable("down", status_code=503), False),
    (SecUnavailable("rate", status_code=429), False),
    (SecClientError("forbidden", status_code=403), False),
    (SecUnavailable("timed out", status_code=408), True),  # a timeout is the request's
    (SecUnavailable("network"), True),  # a network error after retries, no status
    (SecClientError("bad request", status_code=400), True),
    (SecNotFound("gone", status_code=404), True),
    (SecNotFound("missing object", status_code=403), True),  # a 403 SecClient read as missing
    (ValueError("unparseable"), True),  # a parse error
])  # fmt: skip
def test_what_counts_as_an_attempt(exc, attempt):
    assert sf.is_attempt(exc) is attempt


def _row(status="fetch_failed", attempts=1, at=NOW):
    return SimpleNamespace(status=status, fetch_attempts=attempts, fetched_at=at)


def test_a_failed_row_is_due_after_its_backoff_and_only_while_failed():
    assert not sf.due(_row(attempts=1, at=NOW - timedelta(minutes=59)), NOW)
    assert sf.due(_row(attempts=1, at=NOW - timedelta(hours=1)), NOW)
    assert not sf.due(_row(attempts=3, at=NOW - timedelta(hours=3)), NOW)
    assert sf.due(_row(attempts=3, at=NOW - timedelta(hours=4)), NOW)
    for status in ("ok", "no_section", "fetch_exhausted"):
        assert not sf.due(_row(status=status, at=NOW - timedelta(days=30)), NOW), status
    assert sf.needs_fetch(None, NOW) and not sf.needs_fetch(_row(at=NOW), NOW)


def test_a_failure_counts_and_gives_up_after_six_or_on_gone():
    row = _row(attempts=0, at=NOW - timedelta(days=1))
    for n in range(1, 6):
        sf.record_failure(row, SecClientError("bad", status_code=400), NOW)
        assert (row.fetch_attempts, row.status, row.fetched_at) == (n, "fetch_failed", NOW)
    sf.record_failure(row, SecClientError("bad", status_code=400), NOW)
    assert (row.fetch_attempts, row.status) == (6, "fetch_exhausted")
    for code in (404, 410):
        gone = _row(attempts=0)
        sf.record_failure(gone, SecClientError("gone", status_code=code), NOW)
        assert (gone.fetch_attempts, gone.status) == (1, "fetch_exhausted"), code
    missing = _row(attempts=0)  # S3's AccessDenied for a missing object (14 Dec)
    sf.record_failure(missing, SecNotFound("missing", status_code=403), NOW)
    assert (missing.fetch_attempts, missing.status) == (1, "fetch_exhausted")
