"""AV-4: every keyed or demo response says where the caller stands (X-RateLimit-Limit,
-Remaining, -Reset; with a key, X-Quota-Limit and -Remaining), and errors carry machine pointers:
doc_url always, param where one parameter is at fault, retry_after on 429."""

from __future__ import annotations

DEMO = {"X-API-Key": "demo"}


def _pin_clock(monkeypatch, limiter, at: float = 1_800_000_030.0) -> None:
    """Every request lands in one fixed window: a minute boundary between two requests would
    otherwise reset the count and let one more through (once in a few hundred runs)."""
    check = limiter.check
    monkeypatch.setattr(limiter, "check", lambda key, limit, now=None: check(key, limit, now=at))


def test_keyed_and_demo_responses_carry_rate_limit_headers(client, auth, ingested_aapl, settings):
    settings.public_showcase_ciks = "320193"
    a = client.get("/v1/companies/320193", headers=auth)
    b = client.get("/v1/companies/320193", headers=auth)
    assert a.status_code == b.status_code == 200
    for h in ("X-RateLimit-Limit", "X-RateLimit-Remaining", "X-RateLimit-Reset",
              "X-Quota-Limit", "X-Quota-Remaining"):  # fmt: skip
        assert a.headers[h].isdigit(), h
    assert int(b.headers["X-RateLimit-Remaining"]) == int(a.headers["X-RateLimit-Remaining"]) - 1
    assert int(b.headers["X-Quota-Remaining"]) <= int(a.headers["X-Quota-Remaining"])
    assert 1 <= int(a.headers["X-RateLimit-Reset"]) <= 60
    d = client.get("/v1/companies/320193", headers=DEMO)
    assert d.headers["X-RateLimit-Limit"] == str(settings.demo_rate_limit_per_minute)
    assert d.headers["X-RateLimit-Remaining"].isdigit() and "X-Quota-Limit" not in d.headers


def test_errors_carry_doc_url_param_and_retry_after(client, auth, settings, monkeypatch):
    r = client.get("/v1/companies/search", params={"limit": 999, "q": "a"}, headers=auth)
    err = r.json()["error"]
    assert r.status_code == 422 and err["param"] == "limit"
    assert err["doc_url"] == "/docs/errors/#invalid_parameter"
    r = client.get("/v1/companies/search", params={"q": "a", "lmit": 5}, headers=auth)
    err = r.json()["error"]
    assert err["code"] == "unknown_parameter" and err["param"] == "lmit"
    assert err["doc_url"] == "/docs/errors/#unknown_parameter"
    assert client.get("/v1/companies/1").json()["error"]["doc_url"] == (
        "/docs/errors/#missing_api_key")  # fmt: skip
    from app.api import routes_stats

    routes_stats.ip_limiter.reset()
    monkeypatch.setattr(routes_stats, "STATS_RATE_LIMIT_PER_MINUTE", 1)
    _pin_clock(monkeypatch, routes_stats.ip_limiter)
    client.get("/v1/stats")
    r = client.get("/v1/stats")
    err = r.json()["error"]
    assert r.status_code == 429 and err["retry_after"] == int(r.headers["Retry-After"]) >= 1
    routes_stats.ip_limiter.reset()
