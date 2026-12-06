"""SEC-01 H-1: the client address is the Nth X-Forwarded-For entry from the right
(TRUSTED_PROXY_HOPS), never the client-written leftmost one; 0 uses the socket peer."""

from __future__ import annotations

from types import SimpleNamespace

from starlette.requests import Request

from app.api.dependencies import client_ip


def _request(xff: list[str], hops: int, peer: str = "10.0.0.9") -> Request:
    app = SimpleNamespace(state=SimpleNamespace(settings=SimpleNamespace(trusted_proxy_hops=hops)))
    headers = [(b"x-forwarded-for", v.encode()) for v in xff]
    return Request({"type": "http", "headers": headers, "client": (peer, 1234), "app": app})


def test_the_client_is_the_nth_entry_from_the_right():
    assert client_ip(_request(["6.6.6.6, 203.0.113.7"], 1)) == "203.0.113.7"
    assert client_ip(_request(["6.6.6.6", "203.0.113.7"], 1)) == "203.0.113.7"  # two headers
    assert client_ip(_request(["6.6.6.6, 203.0.113.7, 172.16.0.2"], 2)) == "203.0.113.7"
    # fewer entries than proxies: the request did not come through them; the socket peer
    assert client_ip(_request([], 1)) == "10.0.0.9"
    assert client_ip(_request(["203.0.113.7"], 2)) == "10.0.0.9"
    assert client_ip(_request([" , "], 1)) == "10.0.0.9"
    # no proxy: the header is never read
    assert client_ip(_request(["6.6.6.6, 203.0.113.7"], 0)) == "10.0.0.9"


def test_a_spoofed_leftmost_entry_does_not_change_the_bucket(client, settings):
    from app.api import routes_public

    routes_public.ip_limiter.reset()
    settings.public_rate_limit_per_minute = 2
    try:
        settings.trusted_proxy_hops = 1
        for spoof in ("1.1.1.1", "2.2.2.2"):
            h = {"X-Forwarded-For": f"{spoof}, 198.51.100.4"}
            assert client.get("/v1/public/plans", headers=h).status_code == 200
        h = {"X-Forwarded-For": "3.3.3.3, 198.51.100.4"}
        assert client.get("/v1/public/plans", headers=h).status_code == 429
        h = {"X-Forwarded-For": "198.51.100.5"}  # another client behind the proxy
        assert client.get("/v1/public/plans", headers=h).status_code == 200

        routes_public.ip_limiter.reset()
        settings.trusted_proxy_hops = 0  # the socket peer, whatever the header says
        for addr in ("198.51.100.6", "198.51.100.7"):
            h = {"X-Forwarded-For": addr}
            assert client.get("/v1/public/plans", headers=h).status_code == 200
        h = {"X-Forwarded-For": "198.51.100.8"}
        assert client.get("/v1/public/plans", headers=h).status_code == 429
    finally:
        settings.public_rate_limit_per_minute = 0
        settings.trusted_proxy_hops = 1
        routes_public.ip_limiter.reset()
