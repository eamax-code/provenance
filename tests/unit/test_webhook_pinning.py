"""SEC-01 M-1: a webhook resolves once and connects to the address it checked (no second lookup
a DNS rebinding could answer with a private address); the test event never says which step
failed."""

from __future__ import annotations

import socket
from types import SimpleNamespace

import httpx

from app.services.notifications import TEST_NOT_ACCEPTED, WebhookSender, send_test_event


def _rebinding(monkeypatch, first: str, then: str = "127.0.0.1"):
    """A resolver that answers a public address once, then a private one."""
    answers = [first]
    calls: list[str] = []

    def getaddrinfo(host, port, *a, **k):
        calls.append(host)
        addr = answers.pop(0) if answers else then
        family = socket.AF_INET6 if ":" in addr else socket.AF_INET
        return [(family, socket.SOCK_STREAM, 6, "", (addr, port))]

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    return calls


def test_delivery_connects_to_the_address_it_checked(settings, monkeypatch):
    calls = _rebinding(monkeypatch, "93.184.216.34")
    seen: list[httpx.Request] = []
    sender = WebhookSender(settings, http=httpx.Client(transport=httpx.MockTransport(
        lambda r: seen.append(r) or httpx.Response(200))))  # fmt: skip
    r = sender.send("https://hooks.example.com:8443/in?x=1", b"{}", {"X-Event-Id": "e"})
    assert r.status_code == 200 and calls == ["hooks.example.com"]  # one lookup only
    (req,) = seen
    assert req.url.host == "93.184.216.34" and req.url.port == 8443 and req.url.query == b"x=1"
    assert req.headers["Host"] == "hooks.example.com:8443" and req.headers["X-Event-Id"] == "e"
    assert req.extensions["sni_hostname"] == "hooks.example.com"  # TLS checks the name
    # IPv6: bracketed in the URL
    _rebinding(monkeypatch, "2606:2800:220:1:248:1893:25c8:1946")
    sender.send("https://hooks.example.com/in", b"{}", {})
    assert seen[-1].url.host == "2606:2800:220:1:248:1893:25c8:1946"
    assert seen[-1].headers["Host"] == "hooks.example.com"


def test_the_test_event_gives_one_generic_reason(settings, monkeypatch):
    watch = SimpleNamespace(id="00000000-0000-0000-0000-000000000001",
                            destination="https://hooks.example.com/in")  # fmt: skip

    def sender(handler):
        return WebhookSender(settings, http=httpx.Client(transport=httpx.MockTransport(handler)))

    def refused(request):
        raise httpx.ConnectError("connection refused")

    def slow(request):
        raise httpx.ReadTimeout("timed out")

    outcomes = []
    for addr, handler in (("127.0.0.1", lambda r: httpx.Response(200)),  # refused at lookup
                          ("93.184.216.34", refused), ("93.184.216.34", slow),
                          ("93.184.216.34", lambda r: httpx.Response(404))):  # fmt: skip
        _rebinding(monkeypatch, addr)
        outcomes.append(send_test_event(settings, watch, sender(handler)))
    assert [o["error"] for o in outcomes] == [TEST_NOT_ACCEPTED] * 4
    assert [o["delivered"] for o in outcomes] == [False] * 4
    assert outcomes[-1]["status_code"] == 404  # the receiver's own answer is still shown
    _rebinding(monkeypatch, "93.184.216.34")
    ok = send_test_event(settings, watch, sender(lambda r: httpx.Response(204)))
    assert ok["delivered"] is True and ok["error"] is None
