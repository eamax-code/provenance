"""G-1 knowledge graph (docs/contracts/graph.md): typed nodes, every edge cited to its filing on
sec.gov/Archives, point-in-time as_of, no person location ever, no scores, capped with counts."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta

import pytest

from app.db.models import Company, Form25Notice, Nonprofit, Subsidiary
from app.services import graph
from tests.integration.test_connections import AAPL, MSFT, TODAY, connected  # noqa: F401
from tests.integration.test_ownership_13f import loaded_13f  # noqa: F401

pytestmark = pytest.mark.usefixtures("connected")
ARCHIVES = "https://www.sec.gov/Archives/"
BANNED = ("score", "centrality", "importance", "influence", "rank")


@pytest.fixture(autouse=True)
def _fresh():
    graph.clear_cache()
    yield
    graph.clear_cache()


def nb(client, auth, node, **params):
    r = client.get("/v1/graph/neighborhood", params={"node": node, **params}, headers=auth)
    assert r.status_code == 200, r.text
    return r.json()


def edges_of(g, kind=None):
    return [e for e in g["edges"] if kind is None or e["kind"] == kind]


def no_scores(payload) -> None:
    text = json.dumps(payload).lower()
    assert not any(f'"{w}' in text for w in BANNED), [w for w in BANNED if f'"{w}' in text]


def test_a_company_neighbourhood_is_typed_cited_and_current(client, auth):
    g = nb(client, auth, f"company:{AAPL}")
    assert g["center"] == f"company:{AAPL}" and g["nodes"][0]["id"] == g["center"]
    officers = {e["source"]: e for e in edges_of(g, "officer_of")}
    assert "person:0000000101" in officers  # Cook, officer and director
    assert officers["person:0000000101"]["attrs"]["title"] == "Chief Executive Officer"
    assert "person:0000000104" not in officers  # Oldhand: last filed 2019, over two years ago
    directors = {e["source"] for e in edges_of(g, "director_of")}
    assert {"person:0000000101", "person:0000000103"} <= directors
    ten = edges_of(g, "ten_pct_owner_of")
    assert [e["source"] for e in ten] == [f"company:{MSFT}"]  # an owner that is a company here
    for e in g["edges"]:
        assert e["derived"] is False and e["id"].startswith(f"e_{e['kind']}:")
        assert e["citation"]["url"].startswith(ARCHIVES), e
        assert e["citation"]["accession_number"] and e["citation"]["filed_date"]
    counts = {n["id"]: n["edge_count"] for n in g["nodes"]}
    assert counts["person:0000000101"] == 2  # officer_of and director_of, in this response
    assert "a count, not a score" in g["ordering"]
    no_scores(g)


def test_as_of_shows_the_graph_as_it_was(client, auth):
    g = nb(client, auth, f"company:{AAPL}", as_of="2019-06-01")
    officers = {e["source"] for e in edges_of(g, "officer_of")}
    assert officers == {"person:0000000104"}  # only Oldhand had filed by then
    assert g["as_of"] == "2019-06-01"


def test_a_person_has_roles_and_never_a_place(client, auth):
    g = nb(client, auth, "person:0000000101", depth=2)
    mine = [e for e in g["edges"] if e["source"] == "person:0000000101"]
    assert {(e["kind"], e["target"]) for e in mine} >= {
        ("officer_of", f"company:{AAPL}"), ("director_of", f"company:{AAPL}"),
        ("director_of", f"company:{MSFT}")}  # fmt: skip
    person = next(n for n in g["nodes"] if n["id"] == "person:0000000101")
    assert set(person["attrs"]) <= {"name_as_filed"} and person["kind"] == "person"
    assert not any(e["kind"] == "located_in" and e["source"].startswith("person:")
                   for e in g["edges"])  # fmt: skip
    for n in g["nodes"]:
        if n["kind"] == "person":
            assert not ({"city", "street1", "address", "zipCode", "state"} & set(n["attrs"]))


def test_path_is_cited_hop_by_hop_and_none_is_not_guessed(client, auth):
    r = client.get("/v1/graph/path", headers=auth,
                   params={"from": "person:0000000103", "to": f"company:{MSFT}"})  # fmt: skip
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["found"] is True and p["complete"] is True and p["paths"]
    for route in p["paths"]:
        ids = [n["id"] for n in route["nodes"]]
        assert ids[0] == "person:0000000103" and ids[-1] == f"company:{MSFT}"
        assert all(n["label"] and n["kind"] for n in route["nodes"])
        assert len(route["edges"]) == len(ids) - 1
        for (x, y), e in zip(zip(ids, ids[1:], strict=False), route["edges"], strict=True):
            assert {e["source"], e["target"]} == {x, y}  # each hop is that edge, either way
            assert e["citation"]["url"].startswith(ARCHIVES)
    assert min(len(route["edges"]) for route in p["paths"]) == 2  # via Apple
    none = client.get(
        "/v1/graph/path",
        headers=auth,
        params={"from": "person:0000000103", "to": f"company:{MSFT}", "max_hops": 1},
    ).json()
    assert none["found"] is False and none["paths"] == [] and none["complete"] is True


def test_ids_are_typed(client, auth):
    for bad in ("0000320193", "company:abc", "person:", "place:california", "fund:X1"):
        r = client.get("/v1/graph/neighborhood", params={"node": bad}, headers=auth)
        assert r.status_code == 422, (bad, r.text)
        assert r.json()["error"]["param"] == "node"
    r = client.get("/v1/graph/neighborhood", params={"node": "company:0009999999"}, headers=auth)
    assert r.status_code == 404
    r = client.get("/v1/graph/neighborhood", headers=auth,
                   params={"node": f"company:{AAPL}", "edge_kinds": "influences"})  # fmt: skip
    assert r.status_code == 422 and r.json()["error"]["param"] == "edge_kinds"


def test_subsidiaries_securities_place_and_ein(client, auth, db):
    apple = db.get(Company, db.query(Company.id).filter(Company.cik == AAPL).scalar())
    apple.ein = "942404110"
    apple.business_address = json.dumps({"street1": "ONE APPLE PARK WAY", "city": "CUPERTINO",
                                         "stateOrCountry": "CA", "zipCode": "95014"})  # fmt: skip
    db.add(Subsidiary(cik=AAPL, accession_number="0000320193-24-000123", form_type="10-K",
                      filing_date=date(2024, 11, 1), exhibit="EX-21.1", position=1,
                      name="Apple Operations International Limited", jurisdiction="Ireland",
                      source_url=f"{ARCHIVES}edgar/data/320193/000032019324000123/"
                                 "0000320193-24-000123-index.html"))  # fmt: skip
    db.add(Form25Notice(accession_number="0001354457-26-001062", cik=AAPL, form_type="25-NSE",
                        filing_date=date(2026, 11, 9), exchange="Nasdaq Stock Market LLC",
                        description="Senior Notes Due 2026", classes="debt", reason=None,
                        rule_provision="17 CFR 240.12d2-2(a)(2)"))  # fmt: skip
    now = datetime.now(UTC)
    db.add(Nonprofit(np_key="us:942404110", country="US", ein="942404110",
                     legal_name="EXAMPLE APPLE FOUNDATION", identity_rank=1,
                     identity_citation="IRS EO BMF, November 2026", identity_file="irs/eo.csv",
                     first_detected_at=now, processed_at=now))  # fmt: skip
    db.commit()
    g = nb(client, auth, f"company:{AAPL}")
    sub = edges_of(g, "subsidiary_of")
    assert [(e["source"], e["target"]) for e in sub] == [(f"org:{AAPL}:1", f"company:{AAPL}")]
    assert sub[0]["attrs"]["jurisdiction"] == "Ireland"
    issues = edges_of(g, "issues")
    assert issues[0]["target"] == f"security:{AAPL}:0001354457-26-001062"
    assert issues[0]["until"] == "2026-11-09"
    loc = edges_of(g, "located_in")
    assert [(e["target"], e["point_in_time"]) for e in loc] == [("place:US-CA", False)]
    assert loc[0]["citation"]["url"].startswith(ARCHIVES)
    ein = edges_of(g, "same_ein")
    assert ein[0]["target"] == "nonprofit:us:942404110"
    assert ein[0]["citation"]["other"] == "IRS EO BMF, November 2026"
    back = nb(client, auth, "nonprofit:us:942404110")
    assert [e["source"] for e in back["edges"]] == [f"company:{AAPL}"]
    sub_back = nb(client, auth, f"org:{AAPL}:1")
    assert [e["target"] for e in sub_back["edges"]] == [f"company:{AAPL}"]


@pytest.mark.usefixtures("loaded_13f")
def test_a_cap_truncates_with_counts_and_says_what_it_kept(client, auth):
    full = nb(client, auth, f"company:{AAPL}")
    holds = edges_of(full, "holds")
    assert holds and all(e["source"].startswith("fund:") for e in holds)
    values = [e["attrs"]["value_usd"] for e in holds]
    assert values == sorted(values, reverse=True)
    small = nb(client, auth, f"company:{AAPL}", limit=3)
    assert len(small["nodes"]) <= 3 and small["truncated"] is True
    assert sum(small["counts"]["omitted_nodes_by_kind"].values()) > 0
    assert all(v in ("value_usd as filed", "percent as filed", "most recent filing",
                     "company name") for v in small["kept_by"].values())  # fmt: skip


def test_node_search_finds_people_by_name_with_roles_only(client, auth):
    r = client.get("/v1/graph/nodes", params={"q": "cook"}, headers=auth)
    assert r.status_code == 200, r.text
    people = [n for n in r.json()["data"] if n["kind"] == "person"]
    cook = next(n for n in people if n["id"] == "person:0000000101")
    assert set(cook["attrs"]) <= {"name_as_filed", "roles"}
    assert any(" at " in role for role in cook["attrs"]["roles"])
    apple = client.get("/v1/graph/nodes", params={"q": "apple", "kinds": "company"},
                       headers=auth).json()  # fmt: skip
    assert f"company:{AAPL}" in {n["id"] for n in apple["data"]}
    assert client.get("/v1/graph/nodes", params={"q": "x"}, headers=auth).status_code == 422


def test_demo_and_public_scope(client):
    demo = client.get(
        "/v1/graph/neighborhood", params={"node": f"company:{AAPL}", "depth": 2, "api_key": "demo"}
    )
    assert demo.status_code == 200 and demo.json()["depth"] == 1
    r = client.get(
        "/v1/graph/neighborhood", params={"node": "person:0000000101", "api_key": "demo"}
    )
    assert r.status_code == 403 and r.json()["error"]["code"] == "demo_scope"
    pub = client.get("/v1/public/graph/neighborhood", params={"node": f"company:{AAPL}"})
    assert pub.status_code == 200, pub.text
    assert len(pub.json()["nodes"]) <= graph.PUBLIC_LIMIT
    no_scores(pub.json())
    other = client.get("/v1/public/graph/neighborhood", params={"node": "person:0000000101"})
    assert other.status_code == 404
    assert client.get(
        "/v1/graph/path", params={"from": f"company:{AAPL}", "to": f"company:{MSFT}"}
    ).status_code in (401, 403)


@pytest.mark.parametrize("ein,company,nonprofit,ok", [
    ("999999999", "Aim Exploration Inc.", "TEST COMPANY INC1 TESTS", False),  # a placeholder
    ("000000000", "Example Corp", "EXAMPLE CORP", False),
    ("042688109", "Rubius Therapeutics, Inc.", "MENTAL RETARDATION RESEARCH", False),
    ("231180120", "V F CORP", "VF CORP", False),  # "v f" and "vf" differ: no edge (precision)
    ("370602744", "CATERPILLAR INC", "CATERPILLAR INC", True),
    ("941347393", "WELLS FARGO BANK N A", "WELLS FARGO BANK", True),
])  # fmt: skip
def test_same_ein_needs_a_real_ein_and_agreeing_names(ein, company, nonprofit, ok):
    assert graph.ein_link_ok(ein, company, nonprofit) is ok


def test_exhibit_21_edges_cite_the_filing_index(client, auth, db):
    db.add(
        Subsidiary(
            cik=AAPL,
            accession_number="0000320193-24-000123",
            form_type="10-K",
            filing_date=date(2024, 11, 1),
            exhibit="EX-21.1",
            position=1,
            name="Apple Operations International Limited",
            jurisdiction="Ireland",
            source_url=f"{ARCHIVES}edgar/data/320193/000032019324000123/ex21.htm",
        )
    )
    db.commit()
    e = edges_of(nb(client, auth, f"company:{AAPL}"), "subsidiary_of")[0]
    assert e["citation"]["url"] == (f"{ARCHIVES}edgar/data/320193/000032019324000123/"
                                    "0000320193-24-000123-index.html")  # fmt: skip


def test_fund_holds_follows_each_series_latest_report(client, auth, db):
    """A series that sold the position in its newest report has no edge; the older report that
    still held it is not used (G-1 gate, 10 Dec)."""
    from datetime import timedelta

    from app.db.models import NportFund, NportHolding

    def fund(acc, sid, name, report, filed):
        db.add(NportFund(accession_number=acc, form="NPORT-P", filing_date=filed,
                         report_date=report, registrant_cik="0000000901",
                         registrant_name="Example Trust", series_id=sid, series_name=name,
                         net_assets=1000, source_file="2026q3_nport.zip"))  # fmt: skip

    def line(acc, n, value):
        db.add(NportHolding(accession_number=acc, holding_id=str(n), cik=AAPL, matched_by="cusip",
                            cusip="037833100", issuer_name="Apple Inc", title="COM",
                            balance=10, unit="NS", currency_code="USD", value_usd=value,
                            percentage=1, payoff_profile="Long", asset_cat="EC"))  # fmt: skip

    old, new = TODAY - timedelta(days=200), TODAY - timedelta(days=100)
    fund("0000000901-26-000001", "S000000001", "Sold Fund", old, old + timedelta(days=50))
    line("0000000901-26-000001", 1, 500)
    fund("0000000901-26-000002", "S000000001", "Sold Fund", new, new + timedelta(days=50))
    fund("0000000901-26-000003", "S000000002", "Kept Fund", new, new + timedelta(days=50))
    line("0000000901-26-000003", 1, 900)
    db.commit()
    got = {e["source"]: e for e in edges_of(nb(client, auth, f"company:{AAPL}"), "fund_holds")}
    assert set(got) == {"fund:S000000002"}
    assert got["fund:S000000002"]["citation"]["accession_number"] == "0000000901-26-000003"
    then = nb(client, auth, f"company:{AAPL}", as_of=(old + timedelta(days=60)).isoformat())
    assert {e["source"] for e in edges_of(then, "fund_holds")} == {"fund:S000000001"}


def test_a_path_search_never_runs_past_its_time_box(client, auth, monkeypatch):
    monkeypatch.setattr(graph, "PATH_SECONDS", 0.0)  # every search is out of time at once
    r = client.get("/v1/graph/path", headers=auth,
                   params={"from": "person:0000000103", "to": f"company:{MSFT}"})  # fmt: skip
    p = r.json()
    assert r.status_code == 200 and p["complete"] is False and p["found"] is False
    assert p["paths"] == [] and p["searched_hops"] == 0
    monkeypatch.setattr(graph, "PATH_SECONDS", 2.0)
    ok = client.get(
        "/v1/graph/path",
        headers=auth,
        params={"from": "person:0000000103", "to": f"company:{MSFT}"},
    ).json()
    assert ok["complete"] is True and ok["found"] is True and ok["searched_hops"] == 2


def test_prewarm_expands_the_showcase(app, monkeypatch):
    from app.api import routes_knowledge_graph as R

    calls = []
    monkeypatch.setattr(
        graph, "neighborhood", lambda db, node, depth, *a: calls.append((node, depth))
    )
    n = R.prewarm(app.state.settings)
    assert n == len(calls) and n > 0 and calls[0][0].startswith("company:")


# ---- G-1b history ------------------------------------------------------------------------------


def hist(client, auth, node, **params):
    return nb(client, auth, node, history="true", **params)


def test_history_spans_for_roles_with_their_ends(client, auth):
    g = hist(client, auth, f"company:{AAPL}")
    assert g["history"] is True and g["as_of"] is None and "officer_of" in g["coverage"]
    old = next(e for e in g["edges"] if e["kind"] == "officer_of"
               and e["source"] == "person:0000000104")  # fmt: skip
    s = old["spans"][-1]
    assert s["from"] == "2019-05-01" and s["to"] == "2021-04-30"  # last filing plus two years
    assert s["to_basis"] == "two_years_without_filing" and s["citation_to"] is None
    assert s["citation_from"]["url"].startswith(ARCHIVES)
    cook = next(e for e in g["edges"] if e["kind"] == "officer_of"
                and e["source"] == "person:0000000101")  # fmt: skip
    assert cook["spans"][-1]["to"] is None and cook["spans"][-1]["to_basis"] is None
    assert all(e["since"] is None and e["until"] is None for e in g["edges"])
    no_scores(g)


def test_history_spans_end_at_the_filing_that_shows_the_end(client, auth, db):
    from datetime import timedelta

    from app.db.models import BeneficialOwner, NportFund, NportHolding

    # two Exhibit 21 lists: a subsidiary dropped from the second
    lists = (
        ("0000320193-24-000123", date(2024, 11, 1), ["Alpha Ltd", "Beta Ltd"]),
        ("0000320193-25-000123", date(2025, 11, 1), ["Alpha Ltd"]),
    )
    for acc, filed, names in lists:
        for i, n in enumerate(names, 1):
            db.add(Subsidiary(cik=AAPL, accession_number=acc, form_type="10-K", filing_date=filed,
                              exhibit="EX-21.1", position=i, name=n, jurisdiction="Ireland",
                              source_url=f"{ARCHIVES}x"))  # fmt: skip
    # a 13G at 8.1%, then the same holder below 5%
    for acc, filed, pct in (("0000102909-25-000100", date(2025, 2, 1), 8.1),
                            ("0000102909-26-000100", date(2026, 2, 1), 0.0)):  # fmt: skip
        db.add(BeneficialOwner(subject_cik=AAPL, accession_number=acc, form_type="SCHEDULE 13G",
                               filing_date=filed, filer_cik="0000102909", position=1,
                               holder_name="Example Advisers", holder_cik="0000102909",
                               holder_type="IA", percent=pct,
                               source_url=f"{ARCHIVES}y"))  # fmt: skip
    # an N-PORT series holding Apple in one report and not in the next
    r1, r2 = TODAY - timedelta(days=200), TODAY - timedelta(days=100)
    for acc, rep in (("0000000901-26-000011", r1), ("0000000901-26-000012", r2)):
        db.add(NportFund(accession_number=acc, form="NPORT-P", filing_date=rep + timedelta(days=50),
                         report_date=rep, registrant_cik="0000000901", registrant_name="T",
                         series_id="S000000009", series_name="Example Fund", net_assets=1,
                         source_file="2026q3_nport.zip"))  # fmt: skip
    db.add(NportHolding(accession_number="0000000901-26-000011", holding_id="1", cik=AAPL,
                        matched_by="cusip", cusip="037833100", issuer_name="Apple", title="COM",
                        balance=1, unit="NS", currency_code="USD", value_usd=100, percentage=1,
                        payoff_profile="Long", asset_cat="EC"))  # fmt: skip
    db.add(
        Form25Notice(
            accession_number="0001354457-26-001062",
            cik=AAPL,
            form_type="25-NSE",
            filing_date=date(2026, 11, 9),
            exchange="Nasdaq",
            classes="debt",
            description="Senior Notes Due 2026",
            reason=None,
            rule_provision=None,
        )
    )
    db.commit()
    g = hist(client, auth, f"company:{AAPL}")
    by = {(e["kind"], e["source"], e["target"]): e for e in g["edges"]}
    beta = next(e for k, e in by.items() if k[0] == "subsidiary_of" and "Beta" in str(
        next(n["label"] for n in g["nodes"] if n["id"] == e["source"])))  # fmt: skip
    s = beta["spans"][-1]
    assert (s["from"], s["to"], s["to_basis"]) == ("2024-11-01", "2025-11-01", "filing")
    assert s["citation_to"]["accession_number"] == "0000320193-25-000123"
    stake = by[("activist_stake", "fund:0000102909", f"company:{AAPL}")] if (
        "activist_stake", "fund:0000102909", f"company:{AAPL}") in by else by[
        ("activist_stake", "org:0000102909", f"company:{AAPL}")]  # fmt: skip
    s = stake["spans"][-1]
    assert (s["from"], s["to"], s["to_basis"]) == ("2025-02-01", "2026-02-01", "filing")
    fund = by[("fund_holds", "fund:S000000009", f"company:{AAPL}")]
    s = fund["spans"][-1]
    assert s["to_basis"] == "filing" and s["citation_to"]["accession_number"] == (
        "0000000901-26-000012")  # fmt: skip
    f25 = next(e for e in g["edges"] if e["kind"] == "issues")
    assert f25["spans"] == [
        {
            "from": None,
            "to": "2026-11-09",
            "citation_from": None,
            "citation_to": f25["spans"][0]["citation_to"],
            "to_basis": "filing",
            "from_basis": None,  # the start is never known from a Form 25
        }
    ]
    assert "fund_holds" in g["coverage"] and "subsidiary_of" in g["coverage"]
    # from_basis: Beta was in the first list held (its start may be earlier); an original 13G is
    # filed on crossing 5%; the series held Apple in the first report loaded
    assert beta["spans"][-1]["from_basis"] == "first_loaded"
    assert stake["spans"][-1]["from_basis"] == "filing"
    assert fund["spans"][-1]["from_basis"] == "first_loaded"
    assert g["coverage"]["issues"] == {"from": None}
    assert g["coverage"]["activist_stake"] == {"from": "2025-02-01"}
    assert g["coverage"]["fund_holds"]["from_filed"] == (r1 + timedelta(days=50)).isoformat()


def test_13f_quarter_spans_end_by_filing_or_not_reported():
    from types import SimpleNamespace as N

    from app.services import graph_history as H

    q = [date(2025, 9, 30), date(2025, 12, 31), date(2026, 3, 31), date(2026, 6, 30)]
    f = {d: N(accession_number=f"a{i}", form_type="13F-HR", filing_date=d) for i, d in enumerate(q)}

    def cite(x):
        return {"accession_number": x.accession_number}

    # held in Q1 and Q2; filed Q3 without it; held again in Q4 (a new span)
    spans = H._quarter_spans([(q[0], f[q[0]]), (q[1], f[q[1]]), (q[3], f[q[3]])], q, f, "m", cite)
    assert [(s["to_basis"], s["citation_to"]) for s in spans] == [
        ("filing", {"accession_number": "a2"}),
        (None, None),
    ]
    # held in Q1; no 13F at all for Q2: not_reported, ending at Q2's end
    spans = H._quarter_spans([(q[0], f[q[0]])], q, {q[0]: f[q[0]]}, "m", cite)
    assert spans[0]["to_basis"] == "not_reported" and spans[0]["to"] == "2025-12-31"


def test_history_is_depth_1_without_as_of_and_public_too(client, auth):
    for params in ({"depth": 2}, {"as_of": "2026-01-01"}):
        r = client.get(
            "/v1/graph/neighborhood",
            headers=auth,
            params={"node": f"company:{AAPL}", "history": "true", **params},
        )
        assert r.status_code == 422 and r.json()["error"]["param"] == "history"
    pub = client.get("/v1/public/graph/neighborhood",
                     params={"node": f"company:{AAPL}", "history": "true"})  # fmt: skip
    assert pub.status_code == 200 and pub.json()["history"] is True and "coverage" in pub.json()
    assert all("spans" in e for e in pub.json()["edges"])


@pytest.mark.parametrize("a,b,same", [
    ("SUZANO PACKAGING LLC", "SUZANO PACKAGING LLC (indirect)", True),  # G-1b gate S29
    ("Alpha Ltd", "Alpha Ltd (1)", True),
    ("Alpha Ltd", "Alpha Ltd *", True),
    ("Apple (Shanghai) Ltd", "Apple Ltd", False),  # a note inside the name is part of it
    ("Beta GmbH", "Gamma GmbH", False),
])  # fmt: skip
def test_subsidiary_names_match_across_lists_without_trailing_notes(a, b, same):
    from app.services.graph_history import _sub_key

    assert (_sub_key(a) == _sub_key(b)) is same


# ---- G-1b fix (10 Dec): spans replay what as_of shows ------------------------------------------


def _n(acc, form, filed):
    from types import SimpleNamespace as N

    return N(accession_number=acc, form_type=form, filing_date=filed)


def test_pershing_square_late_13f_restatement_never_reopens_or_inverts_a_span():
    # Pershing Square at Apple (ui, 10 Dec): the Q4 2025 position is only in a 13F-HR/A filed
    # 2026-11-12, after the Q1 2026 report (2026-05-11) without it. Built in quarter order and
    # dated by filing, it gave a span ending six months before it began, overlapping the next.
    from app.services import graph_history as H

    q = [date(2025, 9, 30), date(2025, 12, 31), date(2026, 3, 31), date(2026, 6, 30),
         date(2026, 9, 30)]  # fmt: skip
    f = {q[0]: _n("0001374170-25-000050", "13F-HR", date(2025, 11, 14)),
         q[1]: _n("0001374170-26-000088", "13F-HR/A", date(2026, 11, 12)),
         q[2]: _n("0001374170-26-000023", "13F-HR", date(2026, 5, 11)),
         q[3]: _n("0001374170-26-000069", "13F-HR", date(2026, 8, 12)),
         q[4]: _n("0001374170-26-000090", "13F-HR", date(2026, 11, 13))}  # fmt: skip
    spans = H._quarter_spans([(q[1], f[q[1]]), (q[3], f[q[3]])], q, f, "0001374170",
                             lambda x: {"accession_number": x.accession_number})  # fmt: skip
    assert H.span_problems([{"id": "e", "spans": spans}]) == []
    assert [(s["from"], s["to"], s["citation_from"]["accession_number"],
             s["citation_to"]["accession_number"], s["to_basis"], s["from_basis"])
            for s in spans] == [("2026-08-12", "2026-11-13", "0001374170-26-000069",
                                 "0001374170-26-000090", "filing", "filing")]  # fmt: skip
    # held only in the late restatement: never in force on any date, so no span (and no edge)
    only_late = H._quarter_spans([(q[1], f[q[1]])], q, f, "0001374170", lambda x: x)
    assert only_late == []


def test_a_late_nport_amendment_for_an_older_period_never_reopens_a_span():
    from types import SimpleNamespace as N

    from app.services import graph_history as H

    def rep(acc, period, filed):
        return N(accession_number=acc, report_date=period, filing_date=filed, form="NPORT-P",
                 registrant_cik="0000000001")  # fmt: skip

    reports = [rep("r1", date(2025, 9, 30), date(2025, 11, 20)),
               rep("r2a", date(2025, 12, 31), date(2026, 6, 1)),  # amended late, holds it
               rep("r3", date(2026, 3, 31), date(2026, 5, 20)),
               rep("r4", date(2026, 6, 30), date(2026, 8, 20))]  # fmt: skip
    spans = H._report_spans(reports, {"r2a", "r4"}, {})
    assert H.span_problems([{"id": "e", "spans": spans}]) == []
    assert [(s["from"], s["to"], s["from_basis"]) for s in spans] == [
        ("2026-08-20", None, "filing")
    ]


def test_span_problems_finds_inverted_empty_and_overlapping_spans():
    from app.services import graph_history as H

    def s(a, b):
        return {"from": a, "to": b}

    assert (
        H.span_problems(
            [
                {
                    "id": "ok",
                    "spans": [s("2025-01-01", "2025-06-01"), s("2025-07-01", None), s(None, None)],
                }
            ]
        )
        == []
    )
    assert [p[0] for p in H.span_problems([
        {"id": "inv", "spans": [s("2026-11-12", "2026-05-11")]},
        {"id": "empty", "spans": [s("2026-01-01", "2026-01-01")]},
        {"id": "ovl", "spans": [s("2026-01-01", "2026-06-01"), s("2026-03-01", None)]},
        {"id": "open", "spans": [s("2026-01-01", None), s("2026-03-01", "2026-04-01")]}])] == [
        "inverted_or_empty", "inverted_or_empty", "overlap", "overlap"]  # fmt: skip


def test_from_basis_says_whether_a_filing_shows_the_start_or_it_is_the_first_loaded():
    from app.services import graph_history as H

    q = [date(2025, 9, 30), date(2025, 12, 31), date(2026, 3, 31)]
    f = {d: _n(f"a{i}", "13F-HR", d + timedelta(days=40)) for i, d in enumerate(q)}
    cite = lambda x: {"accession_number": x.accession_number}  # noqa: E731
    # held in the first quarter loaded: the true start may be earlier
    (first,) = H._quarter_spans([(q[0], f[q[0]]), (q[1], f[q[1]])], q, f, "m", cite)
    assert first["from_basis"] == "first_loaded"
    # absent in the first quarter, held from the second: a filing shows the start
    (later,) = H._quarter_spans([(q[1], f[q[1]])], q, f, "m", cite)
    assert later["from_basis"] == "filing"


def test_every_history_span_holds_the_invariant_and_says_its_from_basis(client, auth):
    from app.services import graph_history as H

    g = hist(client, auth, f"company:{AAPL}", limit=300)
    assert H.span_problems(g["edges"]) == []
    for e in g["edges"]:
        for s in e["spans"]:
            assert s["from_basis"] in (("filing", "first_loaded") if s["from"] else (None,)), (
                e["id"],
                s,
            )
    assert "issues" not in g["coverage"] or g["coverage"]["issues"] == {"from": None}


def test_a_role_shown_and_dropped_on_the_same_day_is_never_in_force():
    # two Forms 4 on one day, one with the director box and one without (scan, 10 Dec)
    from types import SimpleNamespace as N

    from app.services import graph_history as H

    def row(acc, d, director):
        return N(accession_number=acc, form_type="4", filing_date=d, is_director=director)

    d = date(2024, 3, 19)
    rows = [row("a1", d, True), row("a2", d, False), row("a3", date(2024, 7, 17), True)]
    spans = H.role_spans(N(today=date(2025, 1, 1)), rows, "is_director", "0001739174", None)
    assert H.span_problems([{"id": "e", "spans": spans}]) == []
    assert [(s["from"], s["to"], s["from_basis"]) for s in spans] == [
        ("2024-07-17", None, "filing")
    ]


def test_13f_original_and_its_restatement_are_both_replayed_in_filing_order():
    # the fix gate (seed 20261251): a restatement replaced its original's date. Bank of America
    # held Valmont in its Q3 2025 original (filed 2025-11-14) and in the restatement (2026-02-03);
    # Aberdeen held Franklin Covey in its Q3 2026 original (2026-11-06) and its restatement
    from app.services import graph_history as H

    cite = lambda x: {"accession_number": x.accession_number}  # noqa: E731
    q3, q4 = date(2025, 9, 30), date(2025, 12, 31)
    orig, restated = _n("bofa-orig", "13F-HR", date(2025, 11, 14)), _n(
        "bofa-restated", "13F-HR/A", date(2026, 2, 3))  # fmt: skip
    q4f = _n("bofa-q4", "13F-HR", date(2026, 2, 10))
    steps = {q3: [(orig, True), (restated, True)], q4: [(q4f, True)]}
    (s,) = H._quarter_spans([], [q3, q4], {}, "0000070858", cite, steps=steps)
    assert (s["from"], s["to"], s["citation_from"], s["from_basis"]) == (
        "2025-11-14",
        None,
        {"accession_number": "bofa-orig"},
        "first_loaded",
    )
    q2, q3b = date(2026, 6, 30), date(2026, 9, 30)
    steps = {q2: [(_n("ab-q2", "13F-HR", date(2026, 7, 31)), False)],
             q3b: [(_n("ab-orig", "13F-HR", date(2026, 11, 6)), True),
                   (_n("ab-restated", "13F-HR/A", date(2026, 11, 10)), True)]}  # fmt: skip
    (s,) = H._quarter_spans([], [q2, q3b], {}, "0001716774", cite, steps=steps)
    assert (s["from"], s["citation_from"], s["from_basis"]) == (
        "2026-11-06",
        {"accession_number": "ab-orig"},
        "filing",
    )
    # a restatement that drops the position ends the span on its own date
    steps = {q3: [(orig, True), (_n("drop", "13F-HR/A", date(2026, 1, 20)), False)],
             q4: [(q4f, False)]}  # fmt: skip
    (s,) = H._quarter_spans([], [q3, q4], {}, "0000070858", cite, steps=steps)
    assert (s["from"], s["to"], s["citation_to"], s["to_basis"]) == (
        "2025-11-14",
        "2026-01-20",
        {"accession_number": "drop"},
        "filing",
    )


def test_an_nport_original_and_its_amendment_are_both_replayed(client, auth, db):
    from app.db.models import NportFund, NportHolding

    p = TODAY - timedelta(days=150)
    for acc, form, filed in (
        ("0000000902-26-000001", "NPORT-P", p + timedelta(days=50)),
        ("0000000902-26-000002", "NPORT-P/A", p + timedelta(days=90)),
    ):
        db.add(NportFund(accession_number=acc, form=form, filing_date=filed, report_date=p,
                         registrant_cik="0000000902", registrant_name="T",
                         series_id="S000000010", series_name="Amended Fund", net_assets=1,
                         source_file="2026q3_nport.zip"))  # fmt: skip
        db.add(NportHolding(accession_number=acc, holding_id="1", cik=AAPL, matched_by="cusip",
                            cusip="037833100", issuer_name="Apple", title="COM", balance=1,
                            unit="NS", currency_code="USD", value_usd=100, percentage=1,
                            payoff_profile="Long", asset_cat="EC"))  # fmt: skip
    db.commit()
    g = hist(client, auth, f"company:{AAPL}")
    e = next(e for e in g["edges"] if e["source"] == "fund:S000000010")
    assert [(s["from"], s["citation_from"]["accession_number"]) for s in e["spans"]] == [
        ((p + timedelta(days=50)).isoformat(), "0000000902-26-000001")
    ]  # the original's date


def test_a_new_holdings_amendment_adds_and_never_ends_the_originals_positions():
    # PM SME check (10 Dec): a NEW HOLDINGS 13F-HR/A only adds to the original; replayed as a
    # replacement it would end every position it does not repeat, then restart them next quarter
    from types import SimpleNamespace as N

    from app.services import graph_history as H

    def f(acc, filed, amendment=None):
        return N(accession_number=acc, form_type="13F-HR/A" if amendment else "13F-HR",
                 filing_date=filed, amendment_type=amendment)  # fmt: skip

    orig, added = f("orig", date(2025, 11, 14)), f("added", date(2025, 12, 1), "NEW HOLDINGS")
    assert [x.accession_number for x in H._in_force([orig, added])] == ["orig", "added"]
    restated = f("restated", date(2025, 12, 1), "RESTATEMENT")
    assert [x.accession_number for x in H._in_force([orig, restated])] == ["restated"]
    # the original holds Apple; the NEW HOLDINGS amendment lists only other names
    value = {"orig": 100.0}
    seq = []
    for k, x in enumerate([orig, added]):
        cur = H._in_force([orig, added][: k + 1])
        seq.append((x, any(c.accession_number in value for c in cur)))
    q3, q4 = date(2025, 9, 30), date(2025, 12, 31)
    steps = {q3: seq, q4: [(f("q4", date(2026, 2, 12)), True)]}
    spans = H._quarter_spans([], [q3, q4], {}, "m", lambda x: x.accession_number, steps=steps)
    assert [(s["from"], s["to"]) for s in spans] == [("2025-11-14", None)]
    assert H.span_problems([{"id": "e", "spans": spans}]) == []


def test_span_problems_flags_an_amendment_end_followed_by_a_restart_within_a_quarter():
    from app.services import graph_history as H

    a = {"from": "2025-11-14", "to": "2025-12-01", "citation_to": {"form": "13F-HR/A"}}
    b = {"from": "2026-02-12", "to": None}
    assert [p[0] for p in H.span_problems([{"id": "e", "spans": [a, b]}])] == ["amendment_flap"]
    a["citation_to"] = {"form": "13F-HR"}  # an ordinary report: a real end and a real restart
    assert H.span_problems([{"id": "e", "spans": [a, b]}]) == []
    a["citation_to"] = {"form": "13F-HR/A"}
    b["from"] = "2026-05-15"  # more than a quarter later
    assert H.span_problems([{"id": "e", "spans": [a, b]}]) == []


def test_filings_of_one_date_are_netted_so_a_same_day_restatement_never_ends_a_span():
    # the second fix gate (seed 20261253): JPMorgan held Princeton from its Q4 2025 report; on
    # 2026-05-13 it filed its Q1 original without it and a restatement with it, the same day
    from app.services import graph_history as H

    cite = lambda x: x.accession_number  # noqa: E731
    q4, q1 = date(2025, 12, 31), date(2026, 3, 31)
    steps = {q4: [(_n("q4", "13F-HR", date(2026, 2, 11)), True)],
             q1: [(_n("q1-orig", "13F-HR", date(2026, 5, 13)), False),
                  (_n("q1-restated", "13F-HR/A", date(2026, 5, 13)), True)]}  # fmt: skip
    spans = H._quarter_spans([], [q4, q1], {}, "0000019617", cite, steps=steps)
    assert [(s["from"], s["to"], s["citation_from"]) for s in spans] == [("2026-02-11", None, "q4")]


def test_a_role_reopened_after_two_years_without_a_filing_is_first_loaded():
    # FIG LLC at NextNav (seed 20261253): a Form 3 in 2021, then a Form 4 in 2025. The two-year
    # rule closes the first span; no filing shows the second one starting, so its true start may
    # be earlier
    from types import SimpleNamespace as N

    from app.services import graph_history as H

    rows = [N(accession_number="f3", form_type="3", filing_date=date(2021, 10, 28),
              is_ten_percent_owner=True),
            N(accession_number="f4", form_type="4", filing_date=date(2025, 3, 31),
              is_ten_percent_owner=True)]  # fmt: skip
    spans = H.role_spans(
        N(today=date(2026, 1, 1)), rows, "is_ten_percent_owner", "0001865631", None
    )
    assert [(s["from"], s["to_basis"], s["from_basis"]) for s in spans] == [
        ("2021-10-28", "two_years_without_filing", "filing"),
        ("2025-03-31", None, "first_loaded"),
    ]


def test_a_netted_end_cites_the_filing_of_the_date_that_turned_the_position_off():
    # the passing gate's one error (seed 20261254, S11): ADAR1's Q3 2026 original (filed
    # 2026-11-16) lacks Yarrow, and a NEW HOLDINGS amendment the same day lists other names; the
    # end is the original's, not the amendment's
    from app.services import graph_history as H

    cite = lambda x: x.accession_number  # noqa: E731
    q2, q3 = date(2026, 6, 30), date(2026, 9, 30)
    steps = {q2: [(_n("0001940272-26-000015", "13F-HR", date(2026, 8, 14)), True)],
             q3: [(_n("0001940272-26-000033", "13F-HR", date(2026, 11, 16)), False),
                  (_n("0001940272-26-000034", "13F-HR/A", date(2026, 11, 16)), False)]}  # fmt: skip
    (s,) = H._quarter_spans([], [q2, q3], {}, "0001940272", cite, steps=steps)
    assert (s["to"], s["citation_to"], s["to_basis"]) == (
        "2026-11-16",
        "0001940272-26-000033",
        "filing",
    )
