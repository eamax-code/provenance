"""AV-14: GET /v1/companies/{cik}/news and /v1/news (docs/contracts/announcements.md)."""

from __future__ import annotations

from datetime import date

from app.db.models import Announcement, Company, utcnow
from app.schemas import documented


def _company(db, cik, name, ticker):
    db.add(Company(cik=cik, legal_name=name, ticker=ticker, quality_status="ok",
                   source_url="https://www.sec.gov/", first_detected_at=utcnow()))  # fmt: skip


def _an(db, cik, n, filed, items, title, basis="exhibit_heading", excerpt="CITY, X – today ..."):
    acc = f"{cik}-26-{n:06d}"
    db.add(Announcement(
        accession_number=acc, cik=cik, form_type="8-K", filed_date=filed, items=items,
        title=title, title_basis=basis, excerpt=excerpt,
        document_type="EX-99.1" if basis == "exhibit_heading" else "8-K",
        document_url=f"https://www.sec.gov/Archives/edgar/data/1/{acc.replace('-', '')}/d.htm",
        source_url=f"https://www.sec.gov/Archives/edgar/data/1/{acc}-index.htm",
        created_at=utcnow(),
    ))  # fmt: skip


def _seed(db):
    _company(db, "0000320193", "Apple Inc.", "AAPL")
    _company(db, "0000789019", "Microsoft Corporation", "MSFT")
    _an(
        db, "0000320193", 1, date(2026, 10, 30), "2.02,9.01", "Apple reports fourth quarter results"
    )
    _an(db, "0000320193", 2, date(2026, 9, 2), "5.02", "Departure or Appointment of Directors",
        basis="item_label", excerpt=None)  # fmt: skip
    _an(db, "0000789019", 3, date(2026, 10, 29), "2.02,9.01", "Microsoft Cloud and AI Strength")
    db.commit()


def test_a_companys_announcements_newest_first_with_their_documents(client, auth, db):
    _seed(db)
    r = client.get("/v1/companies/320193/news", headers=auth)
    assert r.status_code == 200
    body = r.json()
    titles = [a["title"] for a in body["data"]]
    assert titles == [
        "Apple reports fourth quarter results",
        "Departure or Appointment of Directors",
    ]
    first = body["data"][0]
    assert first["items"] == ["2.02", "9.01"]
    assert first["item_labels"][0] == "Results of Operations and Financial Condition"
    assert first["document"]["url"].startswith("https://www.sec.gov/Archives/")
    assert body["data"][1]["title_basis"] == "item_label" and body["data"][1]["excerpt"] is None
    assert body["meta"] == {"limit": 50, "offset": 0, "has_more": False}
    one = client.get("/v1/companies/320193/news?items=5.02", headers=auth).json()["data"]
    assert [a["accession_number"] for a in one] == ["0000320193-26-000002"]
    assert client.get("/v1/companies/320193/news?as_of=2026-10-01", headers=auth).json()[
        "data"][0]["filed_date"] == "2026-09-02"  # fmt: skip
    assert client.get("/v1/companies/320193/news?items=8.01", headers=auth).status_code == 422
    assert client.get("/v1/companies/999999/news", headers=auth).status_code == 404
    page = client.get("/v1/companies/320193/news?limit=1", headers=auth).json()
    assert page["meta"]["has_more"] is True and len(page["data"]) == 1


def test_several_companies_by_ticker_or_cik(client, auth, db):
    _seed(db)
    body = client.get("/v1/news?symbols=aapl,789019", headers=auth).json()
    assert [a["ticker"] for a in body["data"]] == ["AAPL", "MSFT", "AAPL"]
    r = client.get("/v1/news?symbols=AAPL,NOPE", headers=auth)
    assert r.status_code == 404 and "NOPE" in r.json()["error"]["message"]
    many = ",".join(str(i) for i in range(1, 27))
    assert client.get(f"/v1/news?symbols={many}", headers=auth).status_code == 422


def test_no_sentiment_score_or_summary_anywhere():
    fields = set(documented.AnnouncementItem.model_fields) | set(
        documented.AnnouncementsResponse.model_fields)  # fmt: skip
    assert not fields & {"sentiment", "score", "summary", "importance", "rating"}
