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
    apple.business_address = parse_metadata({"addresses": {"business": cupertino}})[
        "business_address"
    ]  # as ingestion stores it
    apple.phone = "(408) 996-1010"
    db.commit()
    company = client.get("/v1/companies/320193/overview", headers=auth).json()["company"]
    assert company["business_address"]["city"] == "CUPERTINO"
    assert company["phone"] == "(408) 996-1010"
    profile = client.get("/v1/companies/320193", headers=auth).json()
    assert profile["business_address"]["city"] == "CUPERTINO"


# (b), PM 11 Dec: a filer whose legal name carries a legal-form word is a firm and keeps its
# contact fields. Whole words only, so a person is never kept by part of a name; "Trust" stays
# withheld (many trusts are personal).
FIRMS = ["Magnetar Financial LLC", "Apollo Principal Holdings A, L.P.", "GOLDMAN SACHS & CO. LLC",
         "FIL Ltd", "Bulldog Investors, LLP", "22NW Fund, LP", "B. RILEY SECURITIES, INC.",
         "Acme Corp", "Acme Corporation", "Acme Limited", "Acme L.L.C.", "Acme plc",
         "Acme GmbH", "Acme AG", "Acme S.A.", "Acme N.V.", "Acme B.V.", "Acme Capital",
         "Acme Partners", "Acme Management"]  # fmt: skip
PEOPLE = ["SEIDMAN LAWRENCE B", "Furman Carly Lisanne", "INCORVAIA JOHN", "Agnes Maria Rossi",
          "Capitano Paolo", "Fundaro Luca", "Holdingsworth Ann", "Smith Family Trust",
          "PARTNERSON MARK", "Ltdova Irina", "Sacorp Dan", "Corpuz Elena"]  # fmt: skip


def test_a_firm_named_with_a_legal_form_keeps_its_contact_fields():
    for name in FIRMS:
        meta = parse_metadata({**PERSON, "name": name})
        assert meta["phone"] == "217-555-0100", name
        assert json.loads(meta["mailing_address"])["city"] == "SPRINGFIELD", name


def test_a_person_or_a_trust_is_withheld_whatever_letters_the_name_holds():
    for name in PEOPLE:
        meta = parse_metadata({**PERSON, "name": name})
        assert {f: meta[f] for f in PERSONAL_FIELDS} == dict.fromkeys(PERSONAL_FIELDS), name


def test_the_served_rule_reads_the_legal_name_the_same_way(db, ingested_aapl):
    from app.services.personal import individual_company

    _person(db)
    person = db.query(Company).filter(Company.cik == PERSON_CIK).one()
    assert individual_company(db, person)
    person.legal_name = "Doe Capital Partners, L.P."
    db.commit()
    assert not individual_company(db, person)
