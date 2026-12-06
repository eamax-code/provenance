"""P1-9: the keyless company stub (docs/contracts/company-stub.md) for any company in the data,
and the company sitemaps (an index of files of at most SITEMAP_MAX_URLS pages)."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime

from app.db.models import Company, CompanyAlias, Filing
from app.services import company_stub
from app.services import public as public_service

OTHER = "0000999001"  # a company outside the showcase, never ingested


def _reset():
    from app.api import routes_public

    public_service.reset_cache()
    routes_public.reset_public_cache()
    routes_public.ip_limiter.reset()


def _company(db, cik, name, filings=0):
    now = datetime.now(UTC)
    db.add(Company(cik=cik, legal_name=name, ticker=None, sic_code="2834",
                   sic_description="Pharmaceutical Preparations", state_of_incorporation="DE",
                   fiscal_year_end="1231", source_url="https://www.sec.gov/",
                   first_detected_at=now, quality_status="ok"))  # fmt: skip
    for i in range(filings):
        db.add(Filing(cik=cik, accession_number=f"{cik}-25-{i:06d}", form_type="8-K",
                      filing_date=date(2025, 1, 1 + i), source_url="https://www.sec.gov/x",
                      first_detected_at=now, quality_status="ok"))  # fmt: skip
    db.commit()


def test_a_company_outside_the_showcase_has_a_stub_without_a_key(client, db, ingested_aapl):
    _reset()
    _company(db, OTHER, "EXAMPLE THERAPEUTICS INC", filings=12)
    db.add(CompanyAlias(cik=OTHER, alias="EXAMPLE PHARMA CORP", kind="former",
                        valid_from=date(2001, 5, 1), valid_to=date(2019, 3, 1)))  # fmt: skip
    db.commit()
    r = client.get(f"/v1/public/companies/{OTHER}/stub")  # no key
    assert r.status_code == 200, r.text
    assert r.headers["cache-control"].startswith("public, max-age=")
    b = r.json()
    assert b["cik"] == OTHER and b["showcase"] is False
    assert b["sic"] == {"code": "2834", "label": "Pharmaceutical Preparations"}
    assert (b["state_of_incorporation"], b["fiscal_year_end"]) == ("DE", "1231")
    assert b["former_names"] == [{"name": "EXAMPLE PHARMA CORP", "from": "2001-05-01",
                                  "to": "2019-03-01"}]  # fmt: skip
    f = b["filings"]
    assert len(f) == 10 and f[0]["filed_date"] == "2025-01-12"  # the latest 10, newest first
    assert f[0]["form_label"] and f[0]["form"] == "8-K"
    assert all(re.fullmatch(r"https://www\.sec\.gov/Archives/edgar/data/\d+/\d{18}/[\d-]+-index"
                            r"\.html", x["source_url"]) for x in f)  # fmt: skip
    # no figure from the facts, ever
    assert set(b) == {"cik", "name", "legal_name", "tickers", "exchanges", "sic",
                      "state_of_incorporation", "fiscal_year_end", "former_names", "filings",
                      "showcase", "notes"}  # fmt: skip


def test_a_ticker_works_and_the_showcase_is_marked(client, ingested_aapl):
    _reset()
    b = client.get("/v1/public/companies/AAPL/stub").json()
    assert b["cik"] == "0000320193" and b["showcase"] is True and "AAPL" in b["tickers"]
    assert b["resolved"]["matched_by"] == "ticker"


def test_unknown_companies_get_a_real_404(client, ingested_aapl):
    _reset()
    r = client.get("/v1/public/companies/0000000042/stub")
    assert r.status_code == 404 and r.json()["error"]["code"] == "company_not_found"
    assert client.get("/v1/public/companies/QQZZX/stub").status_code == 404
    assert client.get("/v1/public/companies/12345678901/stub").status_code == 404  # not a CIK


def test_the_public_limit_applies(client, ingested_aapl, settings):
    _reset()
    settings.public_rate_limit_per_minute = 2
    try:
        codes = [client.get("/v1/public/companies/320193/stub").status_code for _ in range(3)]
        assert codes == [200, 200, 429]
    finally:
        settings.public_rate_limit_per_minute = 0
        _reset()


def test_company_sitemaps_split_at_the_limit(client, db, ingested_aapl, settings, monkeypatch):
    _reset()
    for i in range(4):
        _company(db, f"000099900{i + 2}", f"CO {i}", filings=1)
    _company(db, "0000999009", "NO FILINGS CO", filings=0)  # no filing: no page in the sitemap
    monkeypatch.setattr(company_stub, "SITEMAP_MAX_URLS", 2)
    monkeypatch.setattr(settings, "public_base_url", "https://provenance.example/")
    with_filings = company_stub.sitemap_ciks(db)
    assert "0000999009" not in with_filings and len(with_filings) == 5  # AAPL and 4
    idx = client.get("/sitemap-companies.xml")
    assert idx.status_code == 200 and idx.headers["content-type"].startswith("application/xml")
    files = re.findall(r"<loc>([^<]+)</loc>", idx.text)
    assert files == [f"https://provenance.example/sitemaps/companies-{n}.xml" for n in (1, 2, 3)]
    pages = []
    for n in (1, 2, 3):
        locs = re.findall(r"<loc>([^<]+)</loc>", client.get(f"/sitemaps/companies-{n}.xml").text)
        assert 1 <= len(locs) <= 2
        pages += locs
    assert pages == [f"https://provenance.example/companies/{c}" for c in with_filings]
    assert client.get("/sitemaps/companies-4.xml").status_code == 404
    assert "Sitemap: https://provenance.example/sitemap-companies.xml" in client.get(
        "/robots.txt").text  # fmt: skip


def test_a_stub_page_has_its_own_head_and_no_figures(client, db, ingested_aapl):
    """The sitemap sends crawlers to every stub page: each gets its own title and description
    from stored identity, indexable; a company with no filing keeps the generic noindex head."""
    _reset()
    _company(db, OTHER, "EXAMPLE THERAPEUTICS INC", filings=3)
    _company(db, "0000999009", "NO FILINGS CO", filings=0)
    page = client.get(f"/companies/{OTHER}", headers={"Accept": "text/html"}).text
    title = re.search(r"<title>([^<]*)</title>", page).group(1)
    assert title == "Example Therapeutics Inc: SEC filings and company identity · Provenance"
    desc = re.search(r'<meta name="description" content="([^"]*)">', page).group(1)
    assert f"SEC CIK {OTHER}" in desc and "2025-01-03" in desc and len(desc) <= 160
    assert 'content="noindex"' not in page
    assert f'<link rel="canonical" href="http://testserver/companies/{OTHER}">' in page
    assert "revenue" not in desc.lower() and '"Dataset"' not in page  # no figures
    bare = client.get("/companies/0000999009", headers={"Accept": "text/html"}).text
    assert '<meta name="robots" content="noindex">' in bare
