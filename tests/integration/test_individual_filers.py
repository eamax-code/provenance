"""A person's address, phone and other contact fields are never stored or served (PM, 11 Dec;
app/services/personal.py). EDGAR gives individual reporting owners a CIK, and their submissions
record carries a mailing address and a phone."""

from __future__ import annotations

import json
from datetime import date

from app.db.models import Company, InsiderFiling, utcnow
from app.services.ingestion import parse_metadata
from app.services.personal import PERSONAL_FIELDS

ADDRESS = {"street1": "1 EXAMPLE LANE", "street2": None, "city": "SPRINGFIELD",
           "stateOrCountry": "IL", "zipCode": "62701", "isForeignLocation": 0}  # fmt: skip
PERSON = {
    "entityType": "other",
    "sic": "",
    "insiderTransactionForOwnerExists": 1,
    "phone": "217-555-0100",
    "website": "https://example.org/jane",
    "investorWebsite": "",
    "addresses": {"mailing": ADDRESS, "business": ADDRESS},
    "filings": {"recent": {"form": ["4", "4", "3", "4/A"]}},
}
PERSON_CIK = "0009990001"


def test_ingestion_stores_no_contact_field_for_a_person():
    meta = parse_metadata(PERSON)
    assert {f: meta[f] for f in PERSONAL_FIELDS} == dict.fromkeys(PERSONAL_FIELDS)
    # the same record with a periodic report of its own is a company: everything is kept
    company = parse_metadata({**PERSON, "filings": {"recent": {"form": ["10-K", "4"]}}})
    assert json.loads(company["mailing_address"])["city"] == "SPRINGFIELD"
    assert company["phone"] == "217-555-0100" and company["website"] == "https://example.org/jane"
    # an SIC code, or an entity type other than "other", also makes it a company
    assert parse_metadata({**PERSON, "sic": "6199"})["phone"] == "217-555-0100"
    assert parse_metadata({**PERSON, "entityType": "operating"})["business_address"] is not None


def test_a_person_has_no_phone_stored_even_without_an_address():
    meta = parse_metadata({**PERSON, "addresses": {}})
    assert meta["phone"] is None and meta["website"] is None


def _person(db):
    # a row as ingested before the fix: the contact fields still on it
    db.add(Company(cik=PERSON_CIK, legal_name="DOE JANE Q", entity_type="other", sic_code=None,
                   insider_filings_as_owner=True, phone="217-555-0100",
                   website="https://example.org/jane", business_address=json.dumps(ADDRESS),
                   mailing_address=json.dumps(ADDRESS), quality_status="ok",
                   source_url="https://www.sec.gov/", first_detected_at=utcnow(),
                   last_processed_at=utcnow()))  # fmt: skip
    db.add(InsiderFiling(accession_number="0009990001-26-000001", issuer_cik="0000320193",
                         owner_cik=PERSON_CIK, owner_name="DOE JANE Q", is_director=True,
                         form_type="4", filing_date=date(2026, 3, 2), source="filing"))  # fmt: skip
    db.commit()


def test_a_person_cik_has_no_contact_key_in_the_overview_and_null_elsewhere(
    client, auth, db, ingested_aapl
):
    _person(db)
    r = client.get(f"/v1/companies/{PERSON_CIK}/overview", headers=auth)
    assert r.status_code == 200, r.text
    company = r.json()["company"]
    assert not set(PERSONAL_FIELDS) & set(company), sorted(set(PERSONAL_FIELDS) & set(company))
    assert "SPRINGFIELD" not in r.text and "555-0100" not in r.text
    profile = client.get(f"/v1/companies/{PERSON_CIK}", headers=auth)
    assert profile.status_code == 200, profile.text
    assert {f: profile.json()[f] for f in PERSONAL_FIELDS} == dict.fromkeys(PERSONAL_FIELDS)
    found = client.get("/v1/companies", params={"q": "DOE JANE"}, headers=auth)
    assert "SPRINGFIELD" not in found.text and "555-0100" not in found.text


def test_an_operating_company_keeps_its_address_and_phone(client, auth, db, ingested_aapl):
    apple = db.query(Company).filter(Company.cik == "0000320193").one()
    cupertino = {**ADDRESS, "street1": "ONE APPLE PARK WAY", "city": "CUPERTINO",
                 "stateOrCountry": "CA"}  # fmt: skip
    apple.business_address = parse_metadata(
        {"entityType": "operating", "addresses": {"business": cupertino}}
    )["business_address"]  # as ingestion stores it (F-015: only for a known organisation)
    apple.phone = "(408) 996-1010"
    db.commit()
    company = client.get("/v1/companies/320193/overview", headers=auth).json()["company"]
    assert company["business_address"]["city"] == "CUPERTINO"
    assert company["phone"] == "(408) 996-1010"
    profile = client.get("/v1/companies/320193", headers=auth).json()
    assert profile["business_address"]["city"] == "CUPERTINO"
    asked = {"view": "compact", "fields": "business_address,phone"}
    compact = client.get("/v1/companies/320193/overview", headers=auth, params=asked).json()
    assert compact["business_address"]["city"] == "CUPERTINO"
    assert compact["phone"] == "(408) 996-1010"


# F-015 (QA, 22 Dec): default deny. A name proves nothing: a filer with only ownership forms keeps
# no contact field whatever its name says; a filing only an entity makes (a 13F holdings report, a
# Form D, a periodic report) is what keeps them.
NAMES = ["Magnetar Financial LLC", "Apollo Principal Holdings A, L.P.", "GOLDMAN SACHS & CO. LLC",
         "Smith Family Trust", "SEIDMAN LAWRENCE B", "Acme Capital Partners"]  # fmt: skip


def test_ownership_forms_alone_keep_no_contact_field_whatever_the_name():
    for name in NAMES:
        for forms in (["4", "3"], ["SC 13G", "SC 13G/A"], ["SC 13D", "144"]):
            meta = parse_metadata({**PERSON, "name": name, "filings": {"recent": {"form": forms}},
                                   "insiderTransactionForOwnerExists": 0})  # fmt: skip
            assert {f: meta[f] for f in PERSONAL_FIELDS} == dict.fromkeys(PERSONAL_FIELDS), name


def test_a_filing_only_an_entity_makes_keeps_the_contact_fields():
    for forms in (["D", "SC 13D"], ["N-CEN"], ["8-K"], ["S-6", "24F-2NT"],
                  ["497J"]):  # fmt: skip
        meta = parse_metadata({**PERSON, "name": "Magnetar Financial LLC",
                               "filings": {"recent": {"form": forms}}})  # fmt: skip
        assert meta["phone"] == "217-555-0100", forms


SCHEDULE_CIK = "0009990002"


def _schedule_filer(db):
    """A person who files only Schedule 13G (no Form 3/4/5): the case the old rule missed."""
    from app.db.models import Filing

    db.add(Company(cik=SCHEDULE_CIK, legal_name="ROE RICHARD", entity_type="other", sic_code=None,
                   insider_filings_as_owner=False, phone="217-555-0199",
                   business_address=json.dumps(ADDRESS), mailing_address=json.dumps(ADDRESS),
                   quality_status="ok", source_url="https://www.sec.gov/",
                   first_detected_at=utcnow(), last_processed_at=utcnow()))  # fmt: skip
    db.add(Filing(accession_number="0009990002-26-000001", cik=SCHEDULE_CIK, form_type="SC 13G",
                  filing_date=date(2026, 2, 10), source_url="https://www.sec.gov/Archives/x",
                  first_detected_at=utcnow(), quality_status="ok"))  # fmt: skip
    db.commit()


def test_a_schedule_13g_only_filer_has_no_contact_field_on_any_surface(
    client, auth, db, ingested_aapl
):
    from tests.integration.test_mcp import call

    _schedule_filer(db)
    for url in (f"/v1/companies/{SCHEDULE_CIK}", f"/v1/companies/{SCHEDULE_CIK}/overview",
                f"/v1/companies/{SCHEDULE_CIK}/profile"):  # fmt: skip
        r = client.get(url, headers=auth)
        assert r.status_code == 200, (url, r.text)
        assert "SPRINGFIELD" not in r.text and "555-0199" not in r.text, url
    found = client.get("/v1/companies/search", params={"q": "ROE RICHARD"}, headers=auth)
    assert found.status_code == 200, found.text
    assert "SPRINGFIELD" not in found.text and "555-0199" not in found.text
    for tool, args in (("company_profile", {"cik": SCHEDULE_CIK}),
                       ("search_companies", {"query": "ROE RICHARD"}),
                       ("company_overview", {"cik": SCHEDULE_CIK}),
                       ("company_overview", {"cik": SCHEDULE_CIK,
                                             "fields": "revenue,shares"})):  # fmt: skip
        text = json.dumps(call(client, tool, args, headers=auth))
        assert "SPRINGFIELD" not in text and "555-0199" not in text, (tool, args)
    # an agent asking for the contact fields by name gets them as null, not an error
    res = call(client, "company_overview",
               {"cik": SCHEDULE_CIK, "fields": "mailing_address,phone"}, headers=auth)  # fmt: skip
    assert not res.get("isError"), res
    got = json.loads(res["content"][0]["text"])
    assert got["mailing_address"] is None and got["phone"] is None
    facts = client.get("/v1/exports/facts", params={"ciks": SCHEDULE_CIK}, headers=auth)
    assert "SPRINGFIELD" not in facts.text and "555-0199" not in facts.text
    # F-015 reopened (QA, 22 Dec): the public company page (its structured data), the graph and
    # every reader of the address (state, country, city) go through the same guard
    page = client.get(f"/companies/{int(SCHEDULE_CIK)}", headers={"accept": "text/html"})
    assert page.status_code == 200
    assert "SPRINGFIELD" not in page.text and "1 EXAMPLE LANE" not in page.text
    g = client.get(f"/v1/companies/{SCHEDULE_CIK}/graph", headers=auth)
    assert "SPRINGFIELD" not in g.text and "place:US-IL" not in g.text


def test_every_reader_of_an_address_gets_nothing_for_a_person(db, ingested_aapl):
    from app.services import graph, identity, seo, ticker_history
    from app.services.personal import contact_field

    _schedule_filer(db)
    person = db.query(Company).filter(Company.cik == SCHEDULE_CIK).one()
    assert all(contact_field(person, f) is None for f in PERSONAL_FIELDS)
    assert graph.place_of(person) is None
    assert identity._business_city(person) == ""
    assert ticker_history._us_address(person) is False
    assert seo._address(contact_field(person, "business_address")) is None


def test_a_13f_holdings_report_alone_does_not_make_an_organisation(db, ingested_aapl):
    from app.db.models import Filing
    from app.services.personal import individual_company

    _schedule_filer(db)
    db.add(Filing(accession_number="0009990002-26-000002", cik=SCHEDULE_CIK, form_type="13F-HR",
                  filing_date=date(2026, 5, 15), source_url="https://www.sec.gov/Archives/z",
                  first_detected_at=utcnow(), quality_status="ok"))  # fmt: skip
    db.commit()
    person = db.query(Company).filter(Company.cik == SCHEDULE_CIK).one()
    assert individual_company(db, person)
    meta = parse_metadata({**PERSON, "filings": {"recent": {"form": ["13F-HR", "SC 13G"]}}})
    assert meta["phone"] is None


def test_the_served_rule_needs_a_positive_sign_of_an_organisation(db, ingested_aapl):
    from app.db.models import Filing
    from app.services.personal import individual_company

    _person(db)
    person = db.query(Company).filter(Company.cik == PERSON_CIK).one()
    assert individual_company(db, person)
    person.legal_name = "Doe Capital Partners, L.P."  # a firm's name alone keeps nothing
    db.commit()
    assert individual_company(db, person)
    db.add(Filing(accession_number="0009990001-26-000009", cik=PERSON_CIK, form_type="10-K",
                  filing_date=date(2026, 5, 15), source_url="https://www.sec.gov/Archives/y",
                  first_detected_at=utcnow(), quality_status="ok"))  # fmt: skip
    db.commit()
    assert not individual_company(db, person)
