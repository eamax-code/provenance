"""F-032 (QA, 22 Dec): the monthly quota and the rate limit belong to the key's owner (the account's
email), not to one key: revoking a key and making a new one does not reset the month, and two keys
of one owner share the plan's quota and rate. Watchlists and chat stay per key, as the plans define
them."""

from __future__ import annotations

import pytest

from app.services.api_keys import create_key_record, revoke_key


def _limits(monkeypatch, rate=100, quota=1000):
    from app.api import dependencies

    limits = {"rate_limit_per_minute": rate, "monthly_request_quota": quota, "max_export_rows": 10}
    monkeypatch.setattr(dependencies, "plan_limits", lambda plan, s: limits)


def _key(db, settings, owner="owner@example.com"):
    key, raw = create_key_record(db, settings, owner, "free", "t", actor="test")
    db.commit()
    return key, {"X-API-Key": raw}


def test_a_new_key_after_a_revoke_does_not_reset_the_month(client, db, settings, monkeypatch):
    _limits(monkeypatch, quota=2)
    old, h_old = _key(db, settings)
    assert client.get("/v1/companies/search?q=x", headers=h_old).status_code == 200
    assert client.get("/v1/companies/search?q=x", headers=h_old).status_code == 200
    revoke_key(db, old, actor="test")
    db.commit()
    _, h_new = _key(db, settings)
    r = client.get("/v1/companies/search?q=x", headers=h_new)
    assert r.status_code == 429 and r.json()["error"]["code"] == "quota_exceeded"


def test_two_keys_of_one_owner_share_the_quota(client, db, settings, monkeypatch):
    _limits(monkeypatch, quota=2)
    _, a = _key(db, settings)
    _, b = _key(db, settings, owner="OWNER@example.com")  # the same owner, any case
    assert client.get("/v1/companies/search?q=x", headers=a).status_code == 200
    assert client.get("/v1/companies/search?q=x", headers=b).status_code == 200
    assert client.get("/v1/companies/search?q=x", headers=b).json()["error"]["code"] == \
        "quota_exceeded"  # fmt: skip
    # another owner has a month of their own
    _, c = _key(db, settings, owner="someone-else@example.com")
    assert client.get("/v1/companies/search?q=x", headers=c).status_code == 200


def test_two_keys_of_one_owner_share_the_rate(client, db, settings, monkeypatch):
    _limits(monkeypatch, rate=2)
    _, a = _key(db, settings)
    _, b = _key(db, settings)
    assert client.get("/v1/companies/search?q=x", headers=a).status_code == 200
    assert client.get("/v1/companies/search?q=x", headers=b).status_code == 200
    r = client.get("/v1/companies/search?q=x", headers=a)
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"


@pytest.mark.parametrize("path", ["/v1/developer/usage"])
def test_the_usage_page_shows_the_owners_month(client, db, settings, monkeypatch, path):
    _limits(monkeypatch, quota=100)
    _, a = _key(db, settings)
    _, b = _key(db, settings)
    for _ in range(3):
        client.get("/v1/companies/search?q=x", headers=a)
    used = client.get(path, headers=b).json()["plan"]["monthly_requests_used"]
    assert used >= 3  # a's three requests count on b's page too


def test_refused_requests_do_not_use_up_the_quota(client, db, settings, monkeypatch):
    # F-044 (QA, 23 Dec): 12 refused calls on a spent key made the same owner's next key refused
    _limits(monkeypatch, quota=2)
    _, a = _key(db, settings)
    _, b = _key(db, settings)
    assert [client.get("/v1/companies/search?q=x", headers=a).status_code for _ in range(2)] == \
        [200, 200]  # fmt: skip
    for _ in range(12):
        assert client.get("/v1/companies/search?q=x", headers=a).status_code == 429
    _limits(monkeypatch, quota=3)  # one more request in the plan: only the two served count
    assert client.get("/v1/companies/search?q=x", headers=b).status_code == 200
    assert client.get("/v1/companies/search?q=x", headers=b).status_code == 429


def test_refused_requests_do_not_use_up_the_rate(client, db, settings, monkeypatch):
    import types

    from app.core import rate_limits

    monkeypatch.setattr(rate_limits, "time", types.SimpleNamespace(time=lambda: 1_800_000_010.0))
    _limits(monkeypatch, rate=4, quota=1)
    _, a = _key(db, settings)
    assert client.get("/v1/companies/search?q=x", headers=a).status_code == 200
    for _ in range(3):  # refused for the quota: their rate slots are given back
        assert client.get("/v1/companies/search?q=x", headers=a).json()["error"]["code"] == \
            "quota_exceeded"  # fmt: skip
    _limits(monkeypatch, rate=4, quota=100)
    codes = [client.get("/v1/companies/search?q=x", headers=a).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]  # 1 + 3 served in the minute; the rate is 4
