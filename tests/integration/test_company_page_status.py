"""UXA-1: /companies/{cik} answers with real status codes: 404 for a CIK no company here has,
503 when the database cannot answer (never a 200 page that then fails in the browser)."""

from __future__ import annotations

from sqlalchemy.exc import OperationalError

HTML = {"Accept": "text/html"}


def test_unknown_company_is_404_and_a_failing_database_is_503(client, site_companies, monkeypatch):
    assert client.get("/companies/0000320193", headers=HTML).status_code == 200
    r = client.get("/companies/0009999999", headers=HTML)
    assert r.status_code == 404 and "This page is not here" in r.text

    from app import main

    class Down:
        def scalar(self, *a, **k):
            raise OperationalError("SELECT 1", {}, Exception("database unavailable"))

        def close(self):
            pass

    monkeypatch.setattr(main, "session_factory", lambda: lambda: Down())
    r = client.get("/companies/0000320193", headers=HTML)
    assert r.status_code == 503 and r.headers["content-type"].startswith("text/html")
