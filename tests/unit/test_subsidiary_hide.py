"""The read-time filter that hides Exhibit 21 rows that are not subsidiaries (PM, 17 Dec): trade
names under a d/b/a heading, a place alone, legal-form words alone, a jurisdiction phrase, a date.
Stored rows are unchanged. Cases are real rows (sizing seed 20261286 and the G-1e draw)."""

from __future__ import annotations

import pytest

from app.services.subsidiary_hide import hidden


def test_trade_names_under_a_doing_business_as_heading_are_hidden_until_the_next_entity():
    rows = [  # Brady 2026
        ("Precision Dynamics Corporation", "California"), ("Doing Business As", None),
        ("Brady People ID", None), ("PDC", None), ("American Barcode and RFID LLC", "Delaware"),
        ("d/b/a:", None), ("Scansmart", None), ("IDenticard", None),
    ]  # fmt: skip
    assert hidden(rows) == {1: "dba", 2: "dba", 3: "dba", 5: "dba", 6: "dba", 7: "dba"}
    # "AB&R" reads as a legal form (AB), so it ends the run and stays shown: the safe direction
    assert hidden([("Doing Business As", None), ("AB&R", None), ("Scansmart", None)]) == {0: "dba"}


def test_a_dba_inside_a_name_or_a_real_subsidiary_after_the_heading_stays():
    rows = [
        ("Sierra Tucson, LLC dba Sierra Tucson", "Delaware"), ("Doing Business As", None),
        ("Sorbent Products Company", None), ("Champion America", None),
    ]  # fmt: skip
    assert hidden(rows) == {1: "dba"}  # a legal form ends the trade names


@pytest.mark.parametrize("name,cls", [
    ("Alberta", "place_only"), ("British Columbia", "place_only"), ("Ontario", "place_only"),
    ("Delaware, USA", "place_only"), ("Manitoba, Canada", "place_only"),
    ("LTD.", "legal_form_only"), ("S.A.", "legal_form_only"), ("Inc.", "legal_form_only"),
    ("a Texas corporation", "jurisdiction_phrase"),
    ("(a Massachusetts limited liability company)", "jurisdiction_phrase"),
    ("(an Ontario, Canada corporation)", "jurisdiction_phrase"),
    ("a New York State corporation", "jurisdiction_phrase"),
    ("Incorporated in the State of Delaware", "jurisdiction_phrase"),
    ("Organized under the laws of Bermuda", "jurisdiction_phrase"),
    ("December 28, 2024", "date"), ("as of December 31, 2024", "date"), ("12/31/2024", "date"),
])  # fmt: skip
def test_rows_that_are_not_subsidiaries_are_hidden(name, cls):
    assert hidden([("Real Holdings LLC", "Delaware"), (name, None)]) == {1: cls}


@pytest.mark.parametrize("name", [
    "Alberta Energy Ltd.", "Georgia RBE, Inc.", "United Kingdon", "Texas Corporation of America",
    "Ltd. Holdings Company A", "A Delaware Holdings LLC", "Incorporated Television Company",
    "December 2024 Holdings LLC", "Caring Brands, Inc.", "Yandi (85%)",
    "Incorporated in Ciudad de Mexico, Mexico",
])  # fmt: skip
def test_near_misses_stay(name):
    assert hidden([("Real Holdings LLC", "Delaware"), (name, None)]) == {}


# column swaps: the real subsidiary sits in the jurisdiction field
@pytest.mark.parametrize("row", [
    ("British Columbia", "Plains Midstream Canada ULC"), ("Ontario", "Textron Systems Canada Inc."),
    ("May 28, 2020", "Jinko Solar Denmark ApS"), ("LLC", "Arcos Dorados Holdings Inc."),
])  # fmt: skip
def test_a_row_whose_jurisdiction_field_names_an_entity_stays(row):
    assert hidden([("Real Holdings LLC", "Delaware"), row]) == {}


@pytest.mark.parametrize("row,cls", [
    (("LLC", "Puerto Rico"), "legal_form_only"), (("Nova Scotia", "Canada"), "place_only"),
    (("December 31, 2024", None), "date"),
])  # fmt: skip
def test_a_row_whose_jurisdiction_field_is_empty_or_a_place_is_hidden(row, cls):
    assert hidden([("Real Holdings LLC", "Delaware"), row]) == {1: cls}


# ---- step B: read-time un-swap of column-order swaps (PM, 17 Dec) ------------------------------


@pytest.mark.parametrize("row,shown", [
    (("British Columbia", "Plains Midstream Canada ULC"),
     ("Plains Midstream Canada ULC", "British Columbia")),
    (("Ontario", "Textron Systems Canada Inc."), ("Textron Systems Canada Inc.", "Ontario")),
    (("Nova Scotia", "Mosaic Canada ULC"), ("Mosaic Canada ULC", "Nova Scotia")),
    # a legal form only the extra list knows (Garrett Motion 2025)
    (("Slovakia", "Garrett Motion Slovakia s.r.o"), ("Garrett Motion Slovakia s.r.o", "Slovakia")),
    (("MEXICO", "Hewlett-Packard Mexico S. de R.L. de C.V."),
     ("Hewlett-Packard Mexico S. de R.L. de C.V.", "MEXICO")),
])  # fmt: skip
def test_a_place_beside_an_entity_is_shown_the_right_way_round(row, shown):
    from app.services.subsidiary_hide import unswapped

    assert unswapped([("Real Holdings LLC", "Delaware"), row]) == {1: shown}


@pytest.mark.parametrize("row", [
    ("Nova Scotia", "Canada"),  # a place beside a place: not a swap (the hide filter's case)
    ("Georgia RBE, Inc.", "Georgia"),  # a real name holding a place
    ("British Columbia", "Plains Midstream Canada"),  # no legal form in the jurisdiction field
    ("United Kingdon", "My Personal Health Record Express Ltd. (UK)"),  # not a place on the list
    ("Real Name LLC", "Delaware"),
    ("Ohio", "Delaware, U.S.A."),  # ", U.S.A." holds "s.a", a legal form, but the field is a place
    # B failed on dates (17 Dec): the document gives the place in another column, so a date beside
    # an entity is left as stored (ticket 28)
    ("May 28, 2020", "Jinko Solar Denmark ApS"),
])  # fmt: skip
def test_rows_that_are_not_column_swaps_are_left_alone(row):
    from app.services.subsidiary_hide import unswapped

    assert unswapped([("Real Holdings LLC", "Delaware"), row]) == {}


# ---- what every reader serves: view() over one list's stored rows ------------------------------


def test_view_drops_hidden_rows_corrects_swaps_and_never_touches_the_stored_rows():
    from types import SimpleNamespace as Row

    from app.services.subsidiary_hide import view

    def row(pos, name, jur):
        return Row(id=pos + 1, cik="0001023128", accession_number="0001023128-26-000015",
                   form_type="10-K", filing_date=None, exhibit="EX-21", position=pos, name=name,
                   jurisdiction=jur, source_url="https://www.sec.gov/x.htm")  # fmt: skip

    stored = [row(0, "Lithia Canada Holdings Inc.", "Alberta"),
              row(1, "Alberta", "Canada-MC GP, Inc."), row(2, "LLC", "Delaware"),
              row(3, "December 31, 2025", None)]  # fmt: skip
    got = view(stored)
    assert [(v.position, v.name, v.jurisdiction, v.read_corrected) for v in got] == [
        (0, "Lithia Canada Holdings Inc.", "Alberta", None),
        (1, "Canada-MC GP, Inc.", "Alberta", "column_order"),
    ]
    assert got[1].id == 2 and got[1].accession_number == "0001023128-26-000015"
    assert (stored[1].name, stored[1].jurisdiction) == ("Alberta", "Canada-MC GP, Inc.")
    assert not hasattr(stored[1], "read_corrected")
