"""NP-4: the nonprofit endpoints (docs/contracts/nonprofits.md), on fixture rows: figures as
filed, text citations, the PM's notes word for word, CRA status said plainly, directors as a
count, compensation as bands, nothing summed and no bulk URL anywhere."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest

from app.db.models import (
    Company,
    Nonprofit,
    NonprofitCompBand,
    NonprofitFinancial,
    NonprofitGrant,
    NonprofitReturn,
    NonprofitSourceFile,
    NonprofitStatusEvent,
)
from app.services import nonprofits_api as A

EIN, BN = "530196605", "118961838RR0001"
CRA = "CRA List of charities, 2024 release"


@pytest.fixture
def settings(settings):
    """The routes are mounted only with NONPROFITS_ENABLED (on by default since the data loaded,
    7 Dec); this module tests them on, whatever the environment says."""
    return settings.model_copy(update={"nonprofits_enabled": True})


@pytest.fixture
def np_rows(db):
    now = datetime.now(UTC)
    base = {"first_detected_at": now, "processed_at": now}
    db.add(Nonprofit(np_key=f"us:{EIN}", country="US", ein=EIN, legal_name="EXAMPLE RED CROSS",
                     city="WASHINGTON", region="DC", postal_code="20006", identity_rank=1,
                     identity_citation="IRS EO BMF, November 2026", identity_file="irs/eo1.csv",
                     subsection="03", ntee_code="M20", ruling_yyyymm="193807",
                     bmf_tax_period="202406", bmf_asset_amt=Decimal("100"),
                     bmf_revenue_amt=Decimal("50"),
                     bmf_amounts_label="IRS master file summary, tax period 202406",
                     bmf_citation="IRS EO BMF, November 2026", pub78_deductibility="PC",
                     pub78_citation="IRS Publication 78 data, December 2026", status="active",
                     status_as_of=date(2026, 11, 10), status_citation="IRS EO BMF, November 2026",
                     **base))  # fmt: skip
    db.add(NonprofitStatusEvent(event_key="e1", np_key=f"us:{EIN}", event_type="irs_reinstated",
                                effective_date=date(2012, 5, 15), citation="IRS revocation list, "
                                "November 2026", source_file="irs/rev.zip", **base))  # fmt: skip
    db.add(NonprofitReturn(return_key=f"irs990n:{EIN}:2024", np_key=f"us:{EIN}", country="US",
                           form_type="990N", tax_year=2024, mapping_version="np-1.0.0",
                           citation="IRS Form 990-N data, November 2026", attribution="IRS",
                           source_file="irs/epostcard.zip", **base))  # fmt: skip
    db.add(Company(cik="0002999901", legal_name="EXAMPLE RED CROSS BONDS", ein=EIN,
                   source_url="https://www.sec.gov/", first_detected_at=now,
                   last_processed_at=now, quality_status="ok"))  # fmt: skip
    db.add(Nonprofit(np_key=f"ca:{BN}", country="CA", bn=BN, bn9=BN[:9],
                     legal_name="HOLY TRINITY PARISH", city="TORONTO", region="ON",
                     identity_rank=1, identity_citation=CRA, identity_file="cra/2024/ident.csv",
                     cra_designation="C", cra_category="0030", status="unknown",
                     attribution=A.NOTE_CRA, **base))  # fmt: skip
    rk = f"cra:{BN}:2024-12-31:27"
    db.add(NonprofitReturn(return_key=rk, np_key=f"ca:{BN}", country="CA", form_type="T3010",
                           form_id="27", period_end=date(2024, 12, 31), director_count=7,
                           program_areas=json.dumps([{"code": "A1", "pct": 80}]),
                           mapping_version="np-1.0.0", citation=CRA, attribution=A.NOTE_CRA,
                           source_file="cra/2024/fin.csv", **base))  # fmt: skip
    for key, line, concept, value in (("o1", "4700", "total_revenue", "158851"),
                                      ("o2", "5100", "total_expenses", "154931"),
                                      ("o3", "4570", None, "120")):  # fmt: skip
        db.add(NonprofitFinancial(observation_key=key, return_key=rk, np_key=f"ca:{BN}",
                                  concept=concept, line_code=line, value=Decimal(value),
                                  value_raw=value, unit="CAD", period_end=date(2024, 12, 31),
                                  derived=False, mapping_version="np-1.0.0", citation=CRA,
                                  source_file="cra/2024/fin.csv"))  # fmt: skip
    db.add(NonprofitFinancial(observation_key="o4", return_key=rk, np_key=f"ca:{BN}",
                              concept="net_assets", value=Decimal("307687"), unit="CAD",
                              period_end=date(2024, 12, 31), derived=True,
                              derivation="4200 - 4350", mapping_version="np-1.0.0",
                              citation=CRA, source_file="cra/2024/fin.csv"))  # fmt: skip
    db.add(NonprofitCompBand(return_key=rk, np_key=f"ca:{BN}", period_end=date(2024, 12, 31),
                             full_time_positions=3, band_40000_79999=2, band_80000_119999=1,
                             raw="{}", citation=CRA, source_file="cra/2024/s3.csv"))  # fmt: skip
    db.add(NonprofitGrant(grant_key=rk + ":#1", return_key=rk, np_key=f"ca:{BN}",
                          period_end=date(2024, 12, 31), recipient_kind="qualified_donee",
                          recipient_name="FOOD BANK", recipient_bn="123456789RR0001",
                          cash=Decimal("5000"), cash_raw="5000", currency="CAD", citation=CRA,
                          source_file="cra/2024/qd.csv"))  # fmt: skip
    db.commit()


def _no_urls(body):
    text = json.dumps(body)
    assert "http" not in text.replace('"url": null', ""), "a URL in the response"


def test_search_finds_by_name_ein_and_bn(client, auth, np_rows):
    for q in ("red cross", "53-0196605", EIN):
        rows = client.get("/v1/nonprofits/search", params={"q": q}, headers=auth).json()["data"]
        assert [r["ein"] for r in rows] == [EIN], q
    for q in (BN, BN[:9]):
        rows = client.get("/v1/nonprofits/search", params={"q": q}, headers=auth).json()["data"]
        assert [r["bn"] for r in rows] == [BN], q
    body = client.get("/v1/nonprofits/search", params={"country": "CA"}, headers=auth).json()
    (row,) = body["data"]
    assert row["status"]["text"] == "Registration status is not in the CRA open data"
    assert row["latest_year_with_financials"] == 2024 and row["designation"] == "C"
    texts = [n["text"] for n in body["notes_detail"]]
    assert A.NOTE_QUEBEC in texts and A.NOTE_CRA in texts and A.NOTE_DIRECTORS in texts
    _no_urls(body)


def test_us_profile(client, auth, np_rows):
    b = client.get(f"/v1/nonprofits/{EIN}", headers=auth).json()
    assert b["status"]["value"] == "active" and b["pub78"]["deductibility"] == "PC"
    assert b["classification"]["ruling_year"] == 1938 and b["epostcard_years"] == [2024]
    assert b["bmf_summary"]["label"] == "IRS master file summary, tax period 202406"
    assert b["status_history"][0]["type"] == "irs_reinstated"
    assert b["sec_company"] == {"cik": "0002999901", "name": "EXAMPLE RED CROSS BONDS"}
    assert b["citation"] == {"text": "IRS EO BMF, November 2026", "url": None,
                             "hand_checked": False}  # fmt: skip
    texts = [n["text"] for n in b["notes_detail"]]
    assert A.NOTE_READER in texts and A.NOTE_IRS in texts and A.NOTE_CRA not in texts
    _no_urls(b)
    assert client.get("/v1/nonprofits/000000001", headers=auth).status_code == 404


def test_ca_profile_financials_and_status(client, auth, np_rows):
    b = client.get(f"/v1/charities/ca/{BN}", headers=auth).json()
    assert b["designation"] == {"code": "C", "label": "Charitable organization"}
    assert b["returns"][0]["directors_count"] == 7 and "directors" not in b["returns"][0]
    assert b["status"] == {"value": None, "as_of": None,
                           "text": "Registration status is not in the CRA open data"}  # fmt: skip
    f = client.get(f"/v1/charities/ca/{BN}/financials", headers=auth).json()
    (year,) = f["years"]
    lines = {x["line"]: x for x in year["lines"]}
    assert lines["4700"]["value"] == 158851 and lines["4700"]["label"] == "Total revenue"
    assert lines["4570"]["label"] is None  # wording not certain: the line number alone
    assert year["derived"][0]["derivation"] == "4200 - 4350"
    bands = {x["range"]: x["count"] for x in year["bands"]["bands"]}
    assert bands["$40,000 – $79,999"] == 2 and year["bands"]["full_time_positions"] == 3
    assert year["gifts_to_qualified_donees"][0]["cash"] == 5000
    assert f["currency"] == "CAD" and A.NOTE_NO_SUMS in [n["text"] for n in f["notes_detail"]]
    _no_urls(f)
    s = client.get(f"/v1/charities/ca/{BN}/status", headers=auth).json()
    assert s["status"]["text"] == A.CA_STATUS_TEXT
    assert client.get(f"/v1/charities/ca/{BN}/financials", params={"years": "20x4"},
                      headers=auth).status_code == 422  # fmt: skip
    assert client.get("/v1/charities/ca/999999999RR0001", headers=auth).status_code == 404


def test_revocations(client, auth, np_rows, db):
    now = datetime.now(UTC)
    db.add(NonprofitStatusEvent(event_key="e2", np_key=f"us:{EIN}", event_type="irs_auto_revoked",
                                effective_date=date(2011, 5, 15), posted_date=date(2011, 6, 8),
                                citation="IRS revocation list, November 2026",
                                source_file="irs/rev.zip", first_detected_at=now,
                                processed_at=now))  # fmt: skip
    db.commit()
    rows = client.get("/v1/nonprofit-revocations", headers=auth).json()["data"]
    assert [(r["ein"], r["posted_date"]) for r in rows] == [(EIN, "2011-06-08")]
    assert client.get("/v1/nonprofit-revocations", params={"since": "2020-01-01"},
                      headers=auth).json()["data"] == []  # fmt: skip


def test_notes_are_the_pm_wording():
    reader = ("Figures as each organization reported them to the IRS or the CRA. Not a rating, "
              "and not a recommendation to give or invest.")  # fmt: skip
    assert A.NOTE_READER == reader
    assert A.NOTE_IRS == ("Source: Internal Revenue Service exempt organization data. Provenance "
                          "is not affiliated with or endorsed by the IRS.")  # fmt: skip
    assert A.NOTE_CRA == "Contains information licensed under the Open Government Licence – Canada."
    assert A.NOTE_QUEBEC == ("Québec's provincial registry is not included; federal CRA charity "
                             "data covers Québec charities.")  # fmt: skip
    assert A.NOTE_DIRECTORS == "Directors are shown as a count only."


def _fin(db, key, line, concept, value, derived=False, derivation=None):
    db.add(NonprofitFinancial(observation_key=key, return_key=f"cra:{BN}:2024-12-31:27",
                              np_key=f"ca:{BN}", concept=concept, line_code=line,
                              value=Decimal(value), value_raw=None if derived else value,
                              unit="CAD", period_end=date(2024, 12, 31), derived=derived,
                              derivation=derivation, mapping_version="np-1.0.0", citation=CRA,
                              source_file="cra/2024/fin.csv"))  # fmt: skip


def _year(client, auth):
    f = client.get(f"/v1/charities/ca/{BN}/financials", headers=auth).json()
    return f, f["years"][0]


def test_a_filed_total_that_is_not_its_lines_sum_says_so(client, auth, np_rows, db):
    """PM 6 Dec rule 2: the filed 4700 stays the total; the sum of its lines sits beside it."""
    f, y = _year(client, auth)  # fixture: 4700 = 158,851, one revenue line 4570 = 120
    lines = {x["line"]: x for x in y["lines"]}
    assert lines["4700"]["value"] == 158851 and lines["4700"]["check"] == {"lines_sum": 120,
                                                                           "differs": True}
    assert ("reader", A.NOTE_TOTAL_DIFFERS) in {(n["audience"], n["text"])
                                                for n in f["notes_detail"]}  # fmt: skip
    # within $1 of its lines: no check, no note
    db.query(NonprofitFinancial).filter(NonprofitFinancial.line_code == "4570").delete()
    _fin(db, "o5", "4500", None, "158850.50")
    db.commit()
    f, y = _year(client, auth)
    assert "check" not in {x["line"]: x for x in y["lines"]}["4700"]
    assert A.NOTE_TOTAL_DIFFERS not in f["notes"]


def test_a_derived_total_carries_its_basis_formula_and_inputs(client, auth, np_rows, db):
    """PM 6 Dec rule 1: line 4700 blank, the loader's derived total served as derived."""
    from app.services.nonprofits_cra import REVENUE_FORMULA

    db.query(NonprofitFinancial).filter(NonprofitFinancial.line_code.in_(("4700", "4570"))).delete(
        synchronize_session=False)  # fmt: skip
    _fin(db, "o5", "4500", None, "75")
    _fin(db, "o6", "4630", None, "13108")
    _fin(db, "o7", None, "total_revenue", "13183", derived=True, derivation=REVENUE_FORMULA)
    db.commit()
    f, y = _year(client, auth)
    (tr,) = [d for d in y["derived"] if d["concept"] == "total_revenue"]
    assert tr["value"] == 13183 and tr["basis"] == "derived" and tr["formula"] == REVENUE_FORMULA
    assert tr["inputs"] == [{"line": "4500", "value": 75}, {"line": "4630", "value": 13108}]
    assert "4700" not in {x["line"] for x in y["lines"]}  # never shown as filed
    assert A.NOTE_TOTAL_DIFFERS not in f["notes"]


def test_both_compensation_figures_are_labelled(client, auth, np_rows, db):
    """PM 6 Dec rule 3: line 4880 and Schedule 3 line 390 can differ as filed (Calvary Gospel
    Church 2024: 237,718 and 2,377,181); each says which it is."""
    _fin(db, "o5", "4880", "compensation_total", "237718")
    band = db.query(NonprofitCompBand).one()
    band.total_compensation = Decimal("2377181")
    db.commit()
    _, y = _year(client, auth)
    l4880 = {x["line"]: x for x in y["lines"]}["4880"]
    assert l4880["label"] == "Line 4880: total expenditure on all compensation"
    assert l4880["value"] == 237718
    assert y["bands"]["total_compensation"] == 2377181
    assert y["bands"]["total_compensation_label"] == (
        "Schedule 3 line 390: total compensation for all positions")


NP_PATHS = ("/v1/nonprofits/search", f"/v1/nonprofits/{EIN}", f"/v1/charities/ca/{BN}",
            f"/v1/charities/ca/{BN}/financials", f"/v1/charities/ca/{BN}/status",
            "/v1/nonprofit-revocations")  # fmt: skip


def _np_in_openapi(c) -> list[str]:
    return [p for p in c.get("/openapi.json").json()["paths"]
            if p.startswith(("/v1/nonprofit", "/v1/charities"))]  # fmt: skip


def test_with_the_flag_off_the_routes_do_not_exist(settings, engine, auth, np_rows):
    """NONPROFITS_ENABLED on by default since the data loaded (7 Dec); switched off, the routes
    404 and are in neither the OpenAPI nor MCP (llms.txt, generated for the default, lists them)."""
    from fastapi.testclient import TestClient

    from app.core.config import Settings
    from app.main import create_app

    assert Settings.model_fields["nonprofits_enabled"].default is True
    off = settings.model_copy(update={"nonprofits_enabled": False})
    with TestClient(create_app(off)) as c:
        for path in NP_PATHS:
            params = {"q": "red"} if path.endswith("/search") else None
            assert c.get(path, params=params, headers=auth).status_code == 404, path
        assert _np_in_openapi(c) == []
        # llms.txt is a static file generated for the default configuration (the flag on)
        text = c.get("/llms.txt").text
        assert "/v1/nonprofits/search" in text
        tools = c.post("/mcp", headers=auth, json={"jsonrpc": "2.0", "id": 1,
                                                   "method": "tools/list"}).json()  # fmt: skip
        names = " ".join(t["name"] for t in tools["result"]["tools"])
        assert "nonprofit" not in names and "charit" not in names


def test_on_the_routes_answer_and_are_documented(client, auth, np_rows):
    assert len(_np_in_openapi(client)) == len(NP_PATHS)
    for path in NP_PATHS:
        params = {"q": "red"} if path.endswith("/search") else None
        assert client.get(path, params=params, headers=auth).status_code == 200, path


def _source_file(db, source):
    db.add(NonprofitSourceFile(name=f"irs/{source}.zip", source=source, release="November 2026",
                               citation=f"{source}, November 2026", attribution="IRS",
                               sha256="0" * 64, size_bytes=1, rows_read=1, rows_loaded=1,
                               rows_rejected=0))  # fmt: skip
    db.commit()


def test_coverage_says_what_is_not_loaded_and_status_only_from_what_is(client, auth, db, np_rows):
    """PM 7 Dec: until the revocation list and the 990-N data load, nothing says or implies
    "never revoked" or "in good standing"; a note names what is missing, and a search that finds
    nothing says 990-N filers are not loaded yet. The notes go once those sources load."""
    b = client.get(f"/v1/nonprofits/{EIN}", headers=auth).json()
    assert b["status"]["text"] == (
        "Listed in the IRS exempt organizations file (release November 2026)")  # fmt: skip
    assert b["pub78"]["text"] == A.PUB78_TEXT
    both = "Revocation history and Form 990-N (e-Postcard) filings are not loaded yet."
    assert both in [n["text"] for n in b["notes_detail"]]
    text = json.dumps(b).lower()
    assert "good standing" not in text and "never revoked" not in text
    empty = client.get("/v1/nonprofits/search", params={"q": "zzz nothing"}, headers=auth).json()
    assert empty["data"] == [] and A.NOTE_990N_SEARCH in empty["notes"] and both in empty["notes"]
    found = client.get("/v1/nonprofits/search", params={"q": "red cross"}, headers=auth).json()
    assert A.NOTE_990N_SEARCH not in found["notes"]  # only the empty state says it
    ca = client.get("/v1/nonprofits/search", params={"country": "CA"}, headers=auth).json()
    assert both not in ca["notes"]  # Canada: not about the IRS files
    rev = client.get("/v1/nonprofit-revocations", headers=auth).json()
    assert both in rev["notes"]
    _source_file(db, "irs_revocations")
    one = client.get(f"/v1/nonprofits/{EIN}", headers=auth).json()["notes"]
    assert "Form 990-N (e-Postcard) filings are not loaded yet." in one and both not in one
    _source_file(db, "irs_990n")
    after = client.get("/v1/nonprofits/search", params={"q": "zzz nothing"}, headers=auth).json()
    assert not [n for n in after["notes"] if "not loaded yet" in n]
