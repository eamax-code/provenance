"""G-1f (PM, 17 Dec 2026): venues as nodes. listed_on runs from a security to venue:<MIC> (the MIC
the source gives; a segment MIC is its own node, its operating MIC in attrs), and a venue
operates_in its country (ISO 10383). A listing on two venues in one country is two edges (it was
one: both pointed at place:<country> under one id)."""

from __future__ import annotations

import hashlib
from datetime import UTC, date, datetime

import pytest

from app.db.models import ListedInstrument, Market
from app.services import graph
from tests.integration.test_connections import connected  # noqa: F401

pytestmark = pytest.mark.usefixtures("connected")
SAP = "DE0007164600"
ESMA = "https://registers.esma.europa.eu/publication/searchRegister?core=esma_registers_firds"


@pytest.fixture(autouse=True)
def _fresh():
    graph.clear_cache()
    yield
    graph.clear_cache()


@pytest.fixture
def sap_in_germany(db):
    for mic, op, name in (("XETA", "XETR", "Xetra (regulated market)"),
                          ("FRAA", "XFRA", "Börse Frankfurt (regulated market)")):  # fmt: skip
        db.add(Market(mic=mic, operating_mic=op, name=name, country="DE", region="europe",
                      source="esma_firds", source_url=ESMA))  # fmt: skip
    db.flush()
    now = datetime.now(UTC)
    for mic in ("XETA", "FRAA"):
        db.add(ListedInstrument(isin=SAP, listing_key=SAP, mic=mic, issuer_name="SAP SE",
                                symbol="SAP", status="listed", source="esma_firds",
                                source_url=ESMA, admission_approved_date=date(1988, 11, 4),
                                source_record_hash=hashlib.sha256(mic.encode()).hexdigest(),
                                first_detected_at=now, last_seen_at=now,
                                processed_at=now))  # fmt: skip
    db.commit()


def nb(client, auth, node, **params):
    r = client.get("/v1/graph/neighborhood", params={"node": node, **params}, headers=auth)
    assert r.status_code == 200, r.text
    return r.json()


def test_a_listing_on_two_venues_in_one_country_is_two_venue_edges(client, auth, sap_in_germany):
    g = nb(client, auth, f"security:{SAP}")
    listed = sorted((e["target"], e["id"]) for e in g["edges"] if e["kind"] == "listed_on")
    assert listed == [("venue:FRAA", f"e_listed_on:security:{SAP}>venue:FRAA"),
                      ("venue:XETA", f"e_listed_on:security:{SAP}>venue:XETA")]  # fmt: skip
    node = {n["id"]: n for n in g["nodes"]}["venue:XETA"]
    assert (node["kind"], node["label"], node["attrs"]) == (
        "venue",
        "Xetra (regulated market)",
        {"mic": "XETA", "operating_mic": "XETR", "country": "DE"},
    )
    assert not [n for n in g["nodes"] if n["kind"] == "place"]


def test_a_venue_operates_in_its_country_and_lists_its_securities(client, auth, sap_in_germany):
    v = nb(client, auth, "venue:XETA")
    assert sorted((e["kind"], e["source"], e["target"]) for e in v["edges"]) == [
        ("listed_on", f"security:{SAP}", "venue:XETA"),
        ("operates_in", "venue:XETA", "place:DE"),
    ]
    (op,) = [e for e in v["edges"] if e["kind"] == "operates_in"]
    assert op["citation"]["url"] is None and "ISO 10383" in op["citation"]["other"]
    de = nb(client, auth, "place:DE")
    assert sorted(e["source"] for e in de["edges"] if e["kind"] == "operates_in") == [
        "venue:FRAA", "venue:XETA"]  # fmt: skip


def test_a_us_venue_is_named_as_iso_10383_names_it(client, auth):
    v = nb(client, auth, "venue:XCHI")
    node = {n["id"]: n for n in v["nodes"]}["venue:XCHI"]
    assert node["label"] == "NYSE TEXAS, INC." and node["attrs"] == {
        "mic": "XCHI", "operating_mic": "XNYS", "country": "US"}  # fmt: skip
    assert [(e["kind"], e["target"]) for e in v["edges"]] == [("operates_in", "place:US")]
    us = nb(client, auth, "place:US", limit=300)
    assert {"venue:XNYS", "venue:XNAS", "venue:XCHI"} <= {
        e["source"] for e in us["edges"] if e["kind"] == "operates_in"}  # fmt: skip


@pytest.mark.parametrize("node,status", [("venue:ZZZZ", 404), ("venue:xeta", 422),
                                         ("venue:XETAA", 422)])  # fmt: skip
def test_a_venue_id_is_a_known_iso_10383_mic(client, auth, node, status):
    r = client.get("/v1/graph/neighborhood", params={"node": node}, headers=auth)
    assert r.status_code == status, r.text
