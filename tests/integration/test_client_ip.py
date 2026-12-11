"""SEC-01 H-1: the client address is the Nth X-Forwarded-For entry from the right
(TRUSTED_PROXY_HOPS), never the client-written leftmost one; 0 uses the socket peer."""

from __future__ import annotations

from types import SimpleNamespace

from starlette.requests import Request

from app.api.dependencies import client_ip

# production settings from the test ones: the suite runs SEC at rate 0, which production
# refuses (P5)
PROD = {"app_env": "production", "sec_max_requests_per_second": 4.0}

ADMIN = "a" * 32  # production refuses a shorter admin token (SEC-01 L-4)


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


def test_production_links_never_come_from_the_request(settings):
    """SEC-01 H-2: in production the origin is PUBLIC_BASE_URL, whatever Host says."""
    from app.api.dependencies import public_origin

    req = Request({"type": "http", "scheme": "http", "server": ("evil.example", 80),
                   "path": "/", "headers": [(b"host", b"evil.example")]})  # fmt: skip
    dev = settings.model_copy(update={"app_env": "development", "public_base_url": ""})
    site = "https://provenance.example/"
    prod = settings.model_copy(update={**PROD, "public_base_url": site})
    assert public_origin(req, dev) == "http://evil.example"  # local development only
    assert public_origin(req, prod) == "https://provenance.example"
    unset = prod.model_copy(update={"public_base_url": ""})  # startup refuses this; never Host
    assert "evil" not in public_origin(req, unset)


def test_production_refuses_to_start_without_an_https_public_base_url(settings):
    import pytest

    from app.main import create_app

    for bad in ("", "http://provenance.example"):
        prod = settings.model_copy(update={**PROD, "public_base_url": bad,
                                           "stats_refresh_seconds": 0,
                                           "admin_token": ADMIN})  # fmt: skip
        with pytest.raises(RuntimeError, match="PUBLIC_BASE_URL"):
            create_app(prod)


def test_production_startup_warns_with_the_hop_count(settings, monkeypatch):
    from app import main

    said: list[str] = []
    monkeypatch.setattr(main.logger, "warning", lambda msg, *a, **k: said.append(msg % a))
    prod = settings.model_copy(update={**PROD, "trusted_proxy_hops": 2,
                                       "public_base_url": "https://provenance.example",
                                       "stats_refresh_seconds": 0,
                                       "admin_token": ADMIN})  # fmt: skip
    main.create_app(prod)
    text = " ".join(said)
    assert "TRUSTED_PROXY_HOPS=2" in text and "0 when the app is reached directly" in text
    said.clear()
    main.create_app(settings)  # not production: nothing to say
    assert not [m for m in said if "TRUSTED_PROXY_HOPS" in m]


def test_a_forged_host_never_reaches_a_production_link(client, settings, monkeypatch):
    """SEC-01 H-2: a sign-in request sent with "Host: evil.example" emails a link to this site;
    the sitemap and robots name this site too."""
    from fastapi.testclient import TestClient

    from app.api import routes_account
    from app.main import create_app

    sent: list[str] = []
    monkeypatch.setattr(routes_account, "can_send", lambda s: True)
    monkeypatch.setattr(routes_account, "send_sign_in_email",
                        lambda s, to, link, minutes: sent.append(link))  # fmt: skip
    site = "https://provenance.example"
    prod = settings.model_copy(update={**PROD, "stats_refresh_seconds": 0,
                                       "public_base_url": site, "admin_token": ADMIN})  # fmt: skip
    evil = {"Host": "evil.example", "Origin": "http://evil.example"}
    with TestClient(create_app(prod)) as c:
        r = c.post("/v1/account/sign-in", json={"email": "victim@example.com"}, headers=evil)
        assert r.status_code == 202, r.text
        assert sent and sent[0].startswith("https://provenance.example/account/verify/#token=")
        for path in ("/sitemap.xml", "/robots.txt"):
            body = c.get(path, headers={"Host": "evil.example"}).text
            assert "evil.example" not in body and "https://provenance.example" in body, path
