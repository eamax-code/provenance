"""SEC-01 M-2: the demo key's chat never gets more than the free plan, and a process-wide cap
on model calls in flight answers 503 with Retry-After when it is full."""

from __future__ import annotations

import threading
from types import SimpleNamespace

from app.core.plans import PLANS
from app.services.llm import LLMReply

DEMO = {"X-API-Key": "demo"}


def test_the_demo_chat_stops_at_the_free_plans_daily_questions(client, settings, ingested_aapl):
    settings.public_showcase_ciks = "320193"
    settings.chat_rate_limit_per_minute = 1000
    settings.demo_rate_limit_per_minute = 1000
    free = PLANS["free"].chat_questions_per_day
    assert settings.chat_requests_per_day > free  # the site-wide cap alone would allow more
    q = {"message": "Which funds hold Apple?", "cik": "0000320193"}  # answered from data
    for _ in range(free):
        assert client.post("/v1/chat", json=q, headers=DEMO).status_code == 200
    r = client.post("/v1/chat", json=q, headers=DEMO)
    assert r.status_code == 429 and r.json()["error"]["code"] == "quota_exceeded"
    assert f"At most {free} chat questions a day" in r.json()["error"]["message"]
    assert "Retry-After" in r.headers


class BlockingLLM:
    """Holds every call until released, as a slow model would."""

    def __init__(self):
        self.started = threading.Semaphore(0)
        self.release = threading.Event()

    def chat(self, messages, **kw):
        self.started.release()
        self.release.wait(10)
        return LLMReply(text="Revenue was $391.0 billion [2].", model="fake:1b", duration_ms=1,
                        output_tokens=5)  # fmt: skip


def test_the_fifth_model_call_at_once_gets_503(app, client, auth, settings, items_aapl):
    from app.api.routes_chat import get_llm

    assert settings.llm_max_concurrency == 4
    llm = BlockingLLM()
    app.state.llm_factory = lambda: llm
    stub = SimpleNamespace(app=app)
    busy = [threading.Thread(target=lambda: get_llm(stub, settings).chat([])) for _ in range(4)]
    for t in busy:
        t.start()
    try:
        for _ in busy:
            assert llm.started.acquire(timeout=5)  # four calls in flight
        r = client.post("/v1/chat", json={"message": "Apple: what is the capital of France?"},
                        headers=auth)  # fmt: skip
        assert r.status_code == 503, r.text
        assert r.json()["error"]["code"] == "model_busy" and r.headers["Retry-After"] == "5"
    finally:
        llm.release.set()
        for t in busy:
            t.join(5)
    r = client.post(
        "/v1/chat", json={"message": "Apple: what is the capital of France?"}, headers=auth
    )
    assert r.status_code == 200, r.text  # the slots are free again
