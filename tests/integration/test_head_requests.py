"""HEAD answers as GET does, without the body (PM, 14 Dec 2026; RFC 9110 9.3.2): uptime monitors
(UptimeRobot's HTTP check) and link checkers send HEAD, and every GET route but the static
files answered it 404, so a healthy site would page "down"."""

from __future__ import annotations

import pytest

PUBLIC = ("/healthz", "/readyz", "/v1/stats", "/v1/public/plans", "/companies/320193", "/",
          "/plans.json", "/no-such-page")  # fmt: skip


@pytest.mark.parametrize("path", PUBLIC)
def test_head_matches_get_without_a_body(client, ingested_aapl, path):
    got, head = client.get(path), client.head(path)
    assert head.status_code == got.status_code, path
    assert head.content == b"", path
    for name in ("content-type", "cache-control"):
        assert head.headers.get(name) == got.headers.get(name), (path, name)


def test_head_on_a_keyed_route_keeps_the_key_rules(client, auth, ingested_aapl):
    assert client.head("/v1/companies/320193", headers=auth).status_code == 200
    assert client.head("/v1/companies/320193").status_code == 401  # as GET without a key


def test_a_keyed_head_counts_like_a_get(client, auth, ingested_aapl):
    # HEAD runs as the GET: it is metered against the key's quota and usage, as documented
    def used():
        body = client.get("/v1/developer/usage", headers=auth).json()
        return body["requests_by_route"].get("/v1/companies/{cik}", 0)

    before = used()
    client.head("/v1/companies/320193", headers=auth)
    assert used() == before + 1
