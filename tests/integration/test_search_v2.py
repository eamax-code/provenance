"""AV-10: /v1/companies/search?view=compact&scope=: light ranked hits with match_score, the EU
and UK listings in the same call, one hit per issuer (LEI), the full view unchanged."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, date, datetime, timedelta

from app.db.models import Company, CompanyAlias, CompanyLei, ListedInstrument, Market, MartCompany

URL = "/v1/companies/search"


def _co(db, cik, name, ticker=None, lei=None, active=True, sic=None, entity="operating"):
    now = datetime.now(UTC)
    db.add(Company(cik=cik, legal_name=name, ticker=ticker, sic_code=sic, entity_type=entity,
                   source_url="https://www.sec.gov/", first_detected_at=now,
                   quality_status="ok"))  # fmt: skip
    if lei:
        db.add(CompanyLei(cik=cik, lei=lei, match_method="sec", confidence="high", evidence="t"))
    db.add(MartCompany(cik=cik, legal_name=name, latest_annual_report_date=(
        date.today() - timedelta(days=100) if active else date(2015, 3, 1))))  # fmt: skip


def _listing(db, isin, mic, name, lei=None):
    now = datetime.now(UTC)
    db.add(ListedInstrument(isin=isin, listing_key=isin, mic=mic, issuer_name=name,
                            issuer_lei=lei, instrument_type="share", status="listed",
                            source="fca_firds" if mic == "XLON" else "esma_firds",
                            source_url="https://data.fca.org.uk/",
                            source_record_hash=hashlib.sha256(f"{isin}{mic}".encode()).hexdigest(),
                            first_detected_at=now, last_seen_at=now, processed_at=now))  # fmt: skip


def _seed(db):
    for mic, name, country, region, src in (
            ("XLON", "London Stock Exchange", "GB", "uk", "fca_firds"),
            ("XETA", "Xetra", "DE", "europe", "esma_firds"),
            ("FRAA", "Frankfurt", "DE", "europe", "esma_firds"),
            ("XMIL", "Borsa Italiana", "IT", "europe", "esma_firds")):  # fmt: skip
        db.add(Market(mic=mic, name=name, country=country, region=region, source=src,
                      source_url="https://x"))  # fmt: skip
    db.flush()  # the listings refer to their market by MIC
    _co(db, "0000999301", "TESCO CORP", active=False)  # a defunct US namesake
    _co(db, "0000999302", "Eni SpA", ticker="E", lei="BUCRF72VH5RBN7X3VL35")
    _co(db, "0000999303", "Enigmatig Ltd", ticker="ENGM")
    _co(db, "0000999304", "Block, Inc.", ticker="XYZ")
    db.add(CompanyAlias(cik="0000999304", alias="Square, Inc.", kind="former",
                        valid_from=date(2011, 3, 2), valid_to=date(2021, 12, 8)))  # fmt: skip
    _co(db, "0000999305", "Kellanova", ticker="K")
    db.add(CompanyAlias(cik="0000999305", alias="KELLOGG CO", kind="former"))
    _co(db, "0000999306", "Blank Check Acquisition Corp", sic="6770")
    _listing(db, "GB00BLGZ9862", "XLON", "TESCO PLC", "2138002P5RNKC5W2JZ46")
    _listing(db, "DE0007236101", "FRAA", "Siemens Aktiengesellschaft", "W38RGI023J3WT1HWRP32")
    _listing(db, "DE0007236101", "XETA", "Siemens Aktiengesellschaft", "W38RGI023J3WT1HWRP32")
    _listing(db, "DE000ENER6Y0", "XETA", "Siemens Energy AG", "5299005CHJZ14D4FDJ62")
    _listing(db, "IT0003132476", "XMIL", "Eni S.p.A.", "BUCRF72VH5RBN7X3VL35")
    _listing(db, "DE0008019001", "XETA", "Deutsche Pfandbriefbank AG", "DZZ47B9A52ZJ6LT6VV95")
    db.commit()


def _hits(client, auth, q, **params):
    r = client.get(URL, params={"q": q, "view": "compact", "scope": "all", **params},
                   headers=auth)  # fmt: skip
    assert r.status_code == 200, r.text
    return r.json()["data"]


def test_listings_join_the_us_hits_ranked_by_match_score(client, auth, db):
    _seed(db)
    tesco = _hits(client, auth, "tesco")
    assert tesco[0]["id"] == "isin:GB00BLGZ9862"  # listed today, ahead of the defunct namesake
    assert tesco[0]["region"] == "uk" and tesco[0]["source"] == "FCA FIRDS"
    assert tesco[0]["has_financials"] is False and tesco[0]["match_type"] == "name_exact"
    assert tesco[1]["id"] == "cik:0000999301" and tesco[1]["match_score"] == tesco[0][
        "match_score"]  # a tie: the active issuer first  # fmt: skip
    siemens = _hits(client, auth, "siemens", scope="intl")
    assert siemens[0]["name"] == "Siemens Aktiengesellschaft"  # its legal form aside: exact
    assert siemens[0]["mic"] == "XETA" or siemens[0]["mic"] == "FRAA"
    assert sorted(siemens[0]["listings"]) == ["FRAA", "XETA"]  # one hit per ISIN
    assert _hits(client, auth, "DE0007236101")[0]["match_type"] == "isin"
    assert _hits(client, auth, "W38RGI023J3WT1HWRP32")[0]["match_score"] == 1.0
    for h in tesco + siemens:
        assert len(json.dumps(h)) <= 400


def test_one_hit_per_issuer_and_its_best_match(client, auth, db):
    _seed(db)
    eni = _hits(client, auth, "eni")
    assert eni[0]["id"] == "cik:0000999302" and eni[0]["match_type"] == "name_exact"
    assert eni[0]["listings"] == ["XMIL"]  # the Milan listing is the filer's, not a second hit
    assert not [h for h in eni if h.get("isin") == "IT0003132476"]
    assert eni[1]["name"] == "Enigmatig Ltd" and eni[1]["match_score"] < eni[0]["match_score"]
    # a two-letter query never matches inside a word ("fb" in "pfandbriefbank")
    assert not [h for h in _hits(client, auth, "fb") if h.get("isin") == "DE0008019001"]


def test_former_names_match_without_punctuation_or_corporate_words(client, auth, db):
    _seed(db)
    sq = _hits(client, auth, "square inc", scope="us")
    assert sq[0]["cik"] == "0000999304" and sq[0]["matched_name"] == "Square, Inc."
    k = _hits(client, auth, "kellogg company", scope="us")
    assert k[0]["cik"] == "0000999305" and k[0]["match_type"] == "former_name"
    full = client.get(URL, params={"q": "square inc"}, headers=auth).json()  # the full view too
    assert full["data"][0]["cik"] == "0000999304"


def test_filters_scope_and_the_full_view_unchanged(client, auth, db):
    _seed(db)
    spac = _hits(client, auth, "blank check", scope="us", type="spac")
    assert [h["cik"] for h in spac] == ["0000999306"] and spac[0]["type"] == "spac"
    assert _hits(client, auth, "tesco", scope="us")[0]["region"] == "us"
    assert all(h["region"] != "us" for h in _hits(client, auth, "tesco", scope="intl"))
    full = client.get(URL, params={"q": "eni"}, headers=auth)
    assert full.status_code == 200 and "legal_name" in full.json()["data"][0]
    bad = client.get(URL, params={"q": "eni", "scope": "all"}, headers=auth)
    assert bad.status_code == 422 and bad.json()["error"]["param"] == "view"
    csv = client.get(URL, params={"q": "tesco", "view": "compact", "scope": "all",
                                  "format": "csv"}, headers=auth)  # fmt: skip
    assert {"id", "name", "match_score", "region"} <= set(csv.text.splitlines()[0].split(","))


def test_the_public_compact_view_is_identity_only_with_its_own_limit(client, db, settings):
    """PM 6 Dec: /v1/public/companies/search?view=compact gives the same ranked hits without a
    key: identity fields only (never has_financials or a figure), is_public_page on US hits,
    q of 2 characters or more, at most 10, its own per-address limit for autocompletes."""
    from app.api import routes_public

    _seed(db)
    routes_public.reset_public_cache()
    routes_public.search_limiter.reset()
    routes_public.ip_limiter.reset()
    pub = "/v1/public/companies/search"
    r = client.get(pub, params={"q": "tesco", "view": "compact"})
    assert r.status_code == 200, r.text
    hits = r.json()["data"]
    assert [h["id"] for h in hits[:2]] == ["isin:GB00BLGZ9862", "cik:0000999301"]
    assert all("has_financials" not in h for h in hits)
    assert hits[1]["is_public_page"] is False and "is_public_page" not in hits[0]
    assert r.headers["cache-control"] == "public, max-age=90"
    assert client.get(pub, params={"q": "eni", "view": "compact", "scope": "us"}).json()[
        "data"][0]["cik"] == "0000999302"  # fmt: skip
    short = client.get(pub, params={"q": "e", "view": "compact"})
    assert short.status_code == 422 and short.json()["error"]["param"] == "q"
    assert client.get(pub, params={"q": "e"}).status_code == 200  # the full view is unchanged
    bad = client.get(pub, params={"q": "eni", "scope": "all"})
    assert bad.status_code == 422 and bad.json()["error"]["param"] == "view"
    old = routes_public.SEARCH_RATE_LIMIT_PER_MINUTE
    routes_public.SEARCH_RATE_LIMIT_PER_MINUTE = 2
    routes_public.search_limiter.reset()
    try:
        codes = [client.get(pub, params={"q": "tesco", "view": "compact"}).status_code
                 for _ in range(3)]  # fmt: skip
        assert codes == [200, 200, 429]
        assert client.get("/v1/public/plans").status_code == 200  # the page budget is separate
    finally:
        routes_public.SEARCH_RATE_LIMIT_PER_MINUTE = old
        routes_public.search_limiter.reset()
        routes_public.ip_limiter.reset()
