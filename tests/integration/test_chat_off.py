"""P7 (owner, 11 Dec): chat is off at launch. CHAT_ENABLED, unset, means off in production and on
elsewhere. Off, every chat route and the /chat/ page answer 404, neither is listed (OpenAPI,
sitemap), and /v1/stats says so in features.chat for the site to hide its links. The model's
settings are refused while the model is off (nothing configured without a purpose), and an empty
line in the env file means the default, as deploy/.env.prod.example is written."""

from __future__ import annotations

import pytest

CHAT_ROUTES = (
    ("POST", "/v1/chat"),
    ("GET", "/v1/chat/sessions"),
    ("GET", "/v1/chat/sessions/123"),
    ("DELETE", "/v1/chat/sessions/123"),
)


def _prod(settings, monkeypatch, **extra):
    monkeypatch.setattr(settings, "app_env", "production")
    monkeypatch.setattr(settings, "sec_max_requests_per_second", 4.0)  # production refuses 0
    monkeypatch.setattr(settings, "public_base_url", "https://provenance.example")
    monkeypatch.setattr(settings, "admin_token", "a" * 32)
    for k, v in extra.items():
        monkeypatch.setattr(settings, k, v)
    return settings


def _chat_status(c, auth) -> dict:
    return {f"{m} {p}": c.request(m, p, headers=auth, json={"message": "revenue?"}).status_code
            for m, p in CHAT_ROUTES}  # fmt: skip


def test_production_answers_404_for_chat_and_lists_it_nowhere(settings, monkeypatch, auth):
    from fastapi.testclient import TestClient

    from app.main import create_app

    _prod(settings, monkeypatch)
    assert settings.chat_on is False
    with TestClient(create_app(settings)) as c:
        assert _chat_status(c, auth) == {f"{m} {p}": 404 for m, p in CHAT_ROUTES}
        assert c.get("/chat/").status_code == 404
        assert c.get("/chat/index.html").status_code == 404
        assert c.get("/chat").status_code == 404
        assert c.get("/companies/").status_code == 200  # the rest of the site is served
        spec = c.get("/openapi.json").json()
        assert not [p for p in spec["paths"] if p.startswith("/v1/chat")]
        assert "chat" not in {t["name"] for t in spec.get("tags", [])}
        assert "/chat/" not in c.get("/sitemap.xml").text
        assert c.get("/v1/stats").json()["features"]["chat"] is False


def test_production_with_chat_enabled_serves_it(settings, monkeypatch, auth):
    from fastapi.testclient import TestClient

    from app.main import create_app

    _prod(settings, monkeypatch, chat_enabled=True)
    with TestClient(create_app(settings)) as c:
        assert 404 not in _chat_status(c, auth).values()
        assert c.get("/chat/").status_code == 200
        assert "/chat/" in c.get("/sitemap.xml").text
        assert c.get("/v1/stats").json()["features"]["chat"] is True


def test_development_keeps_chat_on_unless_turned_off(client, settings, monkeypatch, auth):
    from fastapi.testclient import TestClient

    from app.main import create_app

    assert settings.chat_enabled is None and settings.chat_on is True
    assert 404 not in _chat_status(client, auth).values()
    assert client.get("/v1/stats").json()["features"]["chat"] is True
    monkeypatch.setattr(settings, "chat_enabled", False)
    with TestClient(create_app(settings)) as c:
        assert set(_chat_status(c, auth).values()) == {404}
        assert c.get("/chat/").status_code == 404


@pytest.mark.parametrize("name,value", [("llm_provider", "openai"),
                                        ("llm_base_url", "https://models.example/v1"),
                                        ("llm_api_key", "k" * 20)])  # fmt: skip
def test_production_refuses_model_settings_while_the_model_is_off(settings, name, value):
    prod = settings.model_copy(update={"app_env": "production", "llm_enabled": False,
                                       name: value})  # fmt: skip
    found = [p for p in prod.fatal_problems() if name.upper() in p]
    assert found and "LLM_ENABLED" in found[0], prod.fatal_problems()
    # the same settings with the model on, or outside production, are not refused for it
    on = prod.model_copy(update={"llm_enabled": True, "llm_api_key": "k" * 20})
    assert not [p for p in on.fatal_problems() if "LLM_" in p]
    dev = prod.model_copy(update={"app_env": "development"})
    assert not [p for p in dev.fatal_problems() if "LLM_" in p]


def test_production_with_nothing_set_for_the_model_is_not_refused(settings):
    prod = settings.model_copy(update={"app_env": "production"})
    assert not prod.llm_enabled
    assert not [p for p in prod.fatal_problems() if "LLM_" in p]


def test_an_empty_line_in_the_env_file_means_the_default(monkeypatch):
    """deploy/.env.prod.example lists every name with an empty value; an empty value must not
    fail validation (LLM_ENABLED= is not a boolean) nor count as set."""
    from app.core.config import Settings

    for name in ("LLM_ENABLED", "LLM_PROVIDER", "LLM_BASE_URL", "LLM_API_KEY", "CHAT_ENABLED",
                 "NEWS_PROVIDER"):  # fmt: skip
        monkeypatch.setenv(name, "")
    s = Settings(_env_file=None)
    assert s.llm_enabled is False and s.chat_enabled is None
    assert not {"llm_provider", "llm_base_url", "llm_api_key"} & s.model_fields_set
    monkeypatch.setenv("CHAT_ENABLED", "false")
    assert Settings(_env_file=None).chat_enabled is False


def test_llms_files_leave_chat_out_while_it_is_off(settings, monkeypatch):
    from pathlib import Path

    from fastapi.testclient import TestClient

    from app.main import create_app

    site = Path(__file__).resolve().parents[2] / "site"
    files = {"/llms.txt": (site / "llms.txt").read_text(),
             "/llms-full.txt": (site / "llms-full.txt").read_text()}  # fmt: skip
    assert all("/v1/chat" in text for text in files.values())  # the files describe chat
    _prod(settings, monkeypatch)
    with TestClient(create_app(settings)) as c:
        for path, text in files.items():
            r = c.get(path)
            assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")
            assert "/v1/chat" not in r.text and "chat" not in r.text.lower(), path
            assert "/v1/companies/{cik}/filings" in r.text  # the rest is all there
            # only lines are taken out, in order, and every other endpoint is still listed
            lines = iter(text.splitlines())
            assert all(any(x == y for y in lines) for x in r.text.splitlines()), path
            listed = [x for x in text.splitlines() if x.startswith(("- GET /v1/", "## GET /v1/"))
                      and "/v1/chat" not in x]  # fmt: skip
            assert listed and set(listed) <= set(r.text.splitlines()), path
    monkeypatch.setattr(settings, "chat_enabled", True)
    with TestClient(create_app(settings)) as c:
        assert {p: c.get(p).text for p in files} == files  # on: the files as written


def test_production_warns_when_news_is_on_while_chat_is_off(settings):
    # PM, 11 Dec: headlines feed only chat's forecasts; with chat off, news is a source with no
    # use, and the data-sources page no longer names GDELT
    prod = settings.model_copy(update={"app_env": "production", "news_enabled": True})
    (w,) = [w for w in prod.startup_warnings() if "NEWS_ENABLED" in w]
    assert "CHAT_ENABLED" in w and "GDELT" in w
    for update in ({"news_enabled": False}, {"chat_enabled": True},
                   {"app_env": "development"}):  # fmt: skip
        quiet = prod.model_copy(update=update)
        assert not [w for w in quiet.startup_warnings() if "NEWS_ENABLED" in w], update


def test_stats_features_report_billing_oauth_and_the_mcp_demo_both_ways(
    client, settings, monkeypatch
):
    # the site shows billing and sign-in only on an explicit true (ui, PM 23 Dec)
    monkeypatch.setattr(settings, "billing_provider", "none")
    monkeypatch.setattr(settings, "oauth_enabled", False)
    monkeypatch.setattr(settings, "mcp_anonymous_demo", True)
    first = client.get("/v1/stats").json()
    f = first["features"]
    assert (f["billing"], f["oauth"], f["mcp_anonymous_demo"]) == (False, False, True)
    monkeypatch.setattr(type(settings), "billing_enabled", property(lambda s: True))
    monkeypatch.setattr(settings, "oauth_enabled", True)
    monkeypatch.setattr(settings, "mcp_anonymous_demo", False)
    from app.api import routes_stats

    # QA F-080: the stub is a whole stats payload (the documented-model check reads every
    # response), the first answer without its features
    snapshot = {k: v for k, v in first.items() if k != "features"}
    monkeypatch.setattr(routes_stats, "cached_stats", lambda db, s: snapshot)
    f = client.get("/v1/stats").json()["features"]
    assert (f["billing"], f["oauth"], f["mcp_anonymous_demo"]) == (True, True, False)
