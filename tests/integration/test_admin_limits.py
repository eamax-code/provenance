"""SEC-01 L-4: wrong admin tokens are limited per address (then even the right one is refused
from there for the hour), and production refuses an admin token under 32 characters."""

from __future__ import annotations

import pytest

from app.api.dependencies import ADMIN_FAILURES_PER_HOUR

# production settings from the test ones: the suite runs SEC at rate 0, which production
# refuses (P5)
PROD = {"app_env": "production", "sec_max_requests_per_second": 4.0}

BODY = {"owner_email": "a@example.com", "plan": "builder", "label": "x"}


def _post(client, token, addr):
    headers = {"X-Admin-Token": token, "X-Forwarded-For": addr}
    return client.post("/v1/developer/api-keys", json=BODY, headers=headers)


def test_failed_admin_tokens_are_limited_per_address(client, settings):
    for _ in range(ADMIN_FAILURES_PER_HOUR):
        assert _post(client, "wrong", "198.51.100.20").status_code == 403
    r = _post(client, "wrong", "198.51.100.20")
    assert r.status_code == 429 and r.headers["Retry-After"] == "3600"
    # no more guesses from there this hour, right or wrong
    assert _post(client, settings.admin_token, "198.51.100.20").status_code == 429
    # another address is not affected, and a right token never counts
    for _ in range(ADMIN_FAILURES_PER_HOUR + 2):
        assert _post(client, settings.admin_token, "198.51.100.21").status_code == 201


def test_production_refuses_a_short_admin_token(settings):
    from app.main import create_app

    base = {**PROD, "stats_refresh_seconds": 0,
            "public_base_url": "https://provenance.example"}  # fmt: skip
    with pytest.raises(RuntimeError, match="ADMIN_TOKEN must be at least 32"):
        create_app(settings.model_copy(update={**base, "admin_token": "x" * 31}))
    create_app(settings.model_copy(update={**base, "admin_token": "x" * 32}))
    create_app(settings.model_copy(update={**base, "admin_token": ""}))  # admin disabled: fine
