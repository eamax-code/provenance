"""G-1d (PM, 11 Dec): the "no longer subject to Section 16" box on a Form 3, 4 or 5 ends every role
its owner held at the issuer (officer, director, 10% owner) by that filing's date, with to_basis
"no_longer_subject" and the filing as citation_to. A later filing showing a role reopens it.
Both readers keep the box (the quarterly data set and the filing's XML); rows loaded before the
column are filled from the data sets (scripts/backfill_sec16_box.py)."""

from __future__ import annotations

import zipfile
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace as N

import pytest

from app.db.models import InsiderFiling
from app.services import graph, insiders
from app.services import graph_history as H
from tests.integration.test_connections import AAPL, TODAY, connected  # noqa: F401
from tests.integration.test_knowledge_graph import _in_force, hist, nb

SUB = ("ACCESSION_NUMBER\tFILING_DATE\tPERIOD_OF_REPORT\tNOT_SUBJECT_SEC16\tDOCUMENT_TYPE\t"
       "ISSUERCIK\tAFF10B5ONE")  # fmt: skip
OWN = "ACCESSION_NUMBER\tRPTOWNERCIK\tRPTOWNERNAME\tRPTOWNER_RELATIONSHIP\tRPTOWNER_TITLE"


@pytest.fixture(autouse=True)
def _fresh():
    graph.clear_cache()
    yield
    graph.clear_cache()


def _zip(path, subs: list[str], owners: list[str]):
    with zipfile.ZipFile(path, "w") as zf:
        zf.writestr("SUBMISSION.tsv", "\n".join([SUB, *subs]) + "\n")
        zf.writestr("REPORTINGOWNER.tsv", "\n".join([OWN, *owners]) + "\n")
    return path


def test_both_readers_keep_the_box(tmp_path):
    path = _zip(tmp_path / "2025q3_form345.zip",
                ["0000000001-25-000001\t15-AUG-2025\t13-AUG-2025\t1\t4\t320193\t0",
                 "0000000001-25-000002\t16-AUG-2025\t14-AUG-2025\t0\t4\t320193\t0",
                 "0000000001-25-000003\t17-AUG-2025\t15-AUG-2025\t\t4\t320193\t0"],
                ["0000000001-25-000001\t1001\tDOE JANE\tDirector\t",
                 "0000000001-25-000002\t1002\tROE RICHARD\tOfficer\tCFO",
                 "0000000001-25-000003\t1003\tPOE EDGAR\tDirector\t"])  # fmt: skip
    p = insiders.parse_dataset(path)
    assert [p.filings[f"0000000001-25-00000{i}"]["not_subject_sec16"] for i in (1, 2, 3)] == [
        True, False, None]  # fmt: skip

    def xml(box: str) -> str:
        tag = f"<notSubjectToSection16>{box}</notSubjectToSection16>" if box else ""
        return ("<ownershipDocument><documentType>4</documentType><periodOfReport>2025-08-13"
                f"</periodOfReport>{tag}<issuer><issuerCik>0000320193</issuerCik></issuer>"
                "<reportingOwner><reportingOwnerId><rptOwnerCik>0000001001</rptOwnerCik>"
                "<rptOwnerName>DOE JANE</rptOwnerName></reportingOwnerId>"
                "<reportingOwnerRelationship><isDirector>1</isDirector>"
                "</reportingOwnerRelationship></reportingOwner></ownershipDocument>")  # fmt: skip

    for box, want in (("1", True), ("true", True), ("0", False), ("", None)):
        parsed = insiders.parse_ownership_xml(xml(box), "0000000001-25-000009", date(2025, 8, 15))
        assert parsed.filings["0000000001-25-000009"]["not_subject_sec16"] is want, box


def test_a_stored_filing_keeps_the_box_and_the_backfill_fills_older_rows(db, tmp_path):
    path = _zip(tmp_path / "2025q3_form345.zip",
                ["0000000001-25-000001\t15-AUG-2025\t13-AUG-2025\t1\t4\t320193\t0"],
                ["0000000001-25-000001\t1001\tDOE JANE\tDirector\t"])  # fmt: skip
    insiders.store(db, insiders.parse_dataset(path), "dataset:2025q3")
    db.commit()
    assert db.query(InsiderFiling.not_subject_sec16).scalar() is True
    # rows stored before the column: null until the data set is applied again
    for i, acc in enumerate(
        ("0000000002-24-000001", "0000000002-24-000002", "0000000002-24-000003")
    ):
        db.add(InsiderFiling(accession_number=acc, issuer_cik=AAPL, owner_cik=f"000000200{i}",
                             owner_name="X", is_director=True, form_type="4",
                             filing_date=date(2024, 5, 1), source="dataset:2024q2"))  # fmt: skip
    db.commit()
    path = _zip(tmp_path / "2024q2_form345.zip",
                ["0000000002-24-000001\t01-MAY-2024\t29-APR-2024\t1\t4\t320193\t0",
                 "0000000002-24-000002\t01-MAY-2024\t29-APR-2024\t0\t4\t320193\t0",
                 "0000000009-24-000001\t01-MAY-2024\t29-APR-2024\t1\t4\t320193\t0"],
                [])  # fmt: skip
    got = insiders.apply_sec16_box(db, path)
    assert got == {"data_set": "2024q2_form345.zip", "filings": 3, "ticked": 2,
                   "owner_rows_updated": 2}  # fmt: skip
    box = dict(db.query(InsiderFiling.accession_number, InsiderFiling.not_subject_sec16)
               .filter(InsiderFiling.accession_number.like("0000000002-%")).all())  # fmt: skip
    assert box == {"0000000002-24-000001": True, "0000000002-24-000002": False,
                   "0000000002-24-000003": None}  # fmt: skip


@pytest.mark.usefixtures("connected")
def test_rows_read_from_xml_get_the_box_from_the_cache_without_a_request(db, settings, tmp_path):
    # PM, 11 Dec: rows read from the filing's XML (not a data set) carry the box from that XML;
    # rows stored before the column are filled from the SEC cache on disk, with no request
    import gzip
    import hashlib
    import json

    from app.db.models import Filing
    from app.services.sec_client import SecClient

    client = SecClient(settings, cache_dir=tmp_path / "cache")
    base = "https://www.sec.gov/Archives/edgar/data/320193/0000000003250000"

    def xml(box):
        tag = f"<notSubjectToSection16>{box}</notSubjectToSection16>" if box is not None else ""
        return f"<ownershipDocument><documentType>4</documentType>{tag}</ownershipDocument>"

    cases = {"0000000003-25-000001": ("1", True), "0000000003-25-000002": ("0", False),
             "0000000003-25-000003": (None, None), "0000000003-25-000004": "uncached"}  # fmt: skip
    for i, (acc, case) in enumerate(cases.items()):
        db.add(Filing(cik=AAPL, accession_number=acc, form_type="4", filing_date=date(2025, 3, 1),
                      source_url=f"{base}{i}/{acc}-index.htm", primary_document="doc.xml",
                      first_detected_at=datetime.now(UTC), quality_status="ok"))  # fmt: skip
        db.add(InsiderFiling(accession_number=acc, issuer_cik=AAPL, owner_cik=f"00000030{i:02d}",
                             owner_name="X", is_director=True, form_type="4",
                             filing_date=date(2025, 3, 1), source="filing"))  # fmt: skip
        if case != "uncached":
            url = f"{base}{i}/doc.xml"
            path = client._cache_path(url)
            path.parent.mkdir(parents=True, exist_ok=True)
            with gzip.open(path, "wt", encoding="utf-8") as fh:
                json.dump({"body": xml(case[0]), "status": 200}, fh)
            assert hashlib.sha256(url.encode()).hexdigest() in path.name
    db.commit()
    before = client.metrics.requests
    got = insiders.apply_sec16_box_from_cache(db, client)
    assert got == {"xml_filings_without_box": 4, "cached": 3, "box_read": 2, "ticked": 1,
                   "not_cached": 1}  # fmt: skip
    assert client.metrics.requests == before  # nothing was fetched
    box = dict(db.query(InsiderFiling.accession_number, InsiderFiling.not_subject_sec16)
               .filter(InsiderFiling.accession_number.like("0000000003-%")).all())  # fmt: skip
    assert box == {"0000000003-25-000001": True, "0000000003-25-000002": False,
                   "0000000003-25-000003": None, "0000000003-25-000004": None}  # fmt: skip


def _row(acc, d, box=None, form="4", **flags):
    return N(accession_number=acc, form_type=form, filing_date=d, not_subject_sec16=box,
             is_officer=flags.get("officer", False), is_director=flags.get("director", False),
             is_ten_percent_owner=flags.get("ten", False))  # fmt: skip


def _spans(rows, flag, today=date(2025, 6, 1)):
    spans = H.role_spans(N(today=today), rows, flag, "0000320193", None)
    assert H.span_problems([{"id": "e", "spans": spans}]) == []
    return [(s["from"], s["to"], s["to_basis"], (s["citation_to"] or {}).get("accession_number"),
             s["from_basis"]) for s in spans]  # fmt: skip


def test_the_box_ends_every_role_by_its_date_and_a_later_filing_reopens_it():
    rows = [
        _row("f3", date(2022, 1, 10), form="3", director=True, ten=True),
        _row("b1", date(2023, 6, 1), box=True, director=True),  # the box ends both roles
        _row("r1", date(2024, 2, 1), director=True),
    ]  # shown again: reopened
    assert _spans(rows, "is_director") == [
        ("2022-01-10", "2023-06-01", "no_longer_subject", "b1", "filing"),
        ("2024-02-01", None, None, None, "filing")]  # fmt: skip
    # the box row does not show the 10% owner box, and still ends that role
    assert _spans(rows, "is_ten_percent_owner") == [
        ("2022-01-10", "2023-06-01", "no_longer_subject", "b1", "filing")]  # fmt: skip
    # a role never shown before the box is not started by it
    assert _spans(rows, "is_officer") == []


def test_a_box_on_an_amendment_ends_nothing():
    # PM, 11 Dec: an amendment restates an earlier filing; its box is no dating event
    rows = [_row("a1", date(2024, 3, 1), director=True),
            _row("b1", date(2024, 9, 1), box=True, form="4/A", director=True),
            _row("b2", date(2024, 9, 2), box=True, form="5/A")]  # fmt: skip
    assert _spans(rows, "is_director") == [("2024-03-01", None, None, None, "first_loaded")]
    assert graph.no_longer_subject(rows, 0) is False
    rows.append(_row("b3", date(2024, 10, 1), box=True, form="5"))
    assert graph.no_longer_subject(rows, 0) is True
    assert _spans(rows, "is_director")[0][1:3] == ("2024-10-01", "no_longer_subject")


def test_an_8k_departure_before_the_box_ends_the_role_first():
    # the plain response ends the role at the departure; the later box changes nothing
    dep = N(effective="effective March 1, 2024", filing_date=date(2024, 2, 20),
            accession_number="0000320193-24-000050")  # fmt: skip
    rows = [_row("a1", date(2023, 1, 10), director=True),
            _row("b1", date(2024, 6, 1), box=True, director=True)]  # fmt: skip
    spans = H.role_spans(N(today=date(2025, 6, 1)), rows, "is_director", "0000320193", dep)
    assert [(s["to"], s["to_basis"], s["citation_to"]["accession_number"]) for s in spans] == [
        ("2024-03-01", "filing", "0000320193-24-000050")]  # fmt: skip
    # a departure after the box is not the end: the box came first
    late = N(effective=None, filing_date=date(2024, 9, 1), accession_number="0000320193-24-000090")
    spans = H.role_spans(N(today=date(2025, 6, 1)), rows, "is_director", "0000320193", late)
    assert [(s["to"], s["to_basis"]) for s in spans] == [("2024-06-01", "no_longer_subject")]


def test_a_box_long_after_the_last_filing_leaves_the_two_year_end():
    rows = [_row("a1", date(2020, 3, 1), officer=True),
            _row("b1", date(2023, 9, 1), box=True)]  # fmt: skip
    assert _spans(rows, "is_officer", today=date(2026, 12, 1)) == [
        ("2020-03-01", "2022-03-02", "two_years_without_filing", None, "first_loaded")
    ]


def _owner(db, owner, rows):
    for acc, filed, box, director, ten in rows:
        db.add(InsiderFiling(accession_number=acc, issuer_cik=AAPL, owner_cik=owner,
                             owner_name=f"BOX OWNER {owner[-1]}", is_director=director,
                             is_ten_percent_owner=ten, form_type="4", filing_date=filed,
                             not_subject_sec16=box, source="filing"))  # fmt: skip


@pytest.mark.usefixtures("connected")
def test_plain_and_history_agree_on_box_ends_at_every_boundary(client, auth, db):
    # one owner leaves (the box), one leaves and comes back, one never ticks it
    _owner(db, "0000009001", [("0000009001-25-000001", TODAY - timedelta(days=500), None, True,
                               True),
                              ("0000009001-25-000002", TODAY - timedelta(days=300), True, True,
                               False)])  # fmt: skip
    _owner(db, "0000009002", [("0000009002-25-000001", TODAY - timedelta(days=600), None, True,
                               False),
                              ("0000009002-25-000002", TODAY - timedelta(days=400), True, False,
                               False),
                              ("0000009002-26-000003", TODAY - timedelta(days=100), None, True,
                               False)])  # fmt: skip
    _owner(db, "0000009003", [("0000009003-26-000001", TODAY - timedelta(days=200), False, True,
                               False)])  # fmt: skip
    db.commit()
    h = hist(client, auth, f"company:{AAPL}", limit=300)
    by = {e["id"]: e for e in h["edges"]}
    left = f"e_director_of:person:0000009001>company:{AAPL}"
    ten = f"e_ten_pct_owner_of:person:0000009001>company:{AAPL}"
    back = f"e_director_of:person:0000009002>company:{AAPL}"
    stays = f"e_director_of:person:0000009003>company:{AAPL}"
    end = (TODAY - timedelta(days=300)).isoformat()
    for e in (left, ten):
        (s,) = by[e]["spans"]
        assert (s["to"], s["to_basis"], s["citation_to"]["accession_number"]) == (
            end,
            "no_longer_subject",
            "0000009001-25-000002",
        )
        assert s["citation_to"]["url"].startswith("https://www.sec.gov/Archives/")
    assert [s["to_basis"] for s in by[back]["spans"]] == ["no_longer_subject", None]
    assert by[stays]["spans"][-1]["to"] is None
    now = {e["id"] for e in nb(client, auth, f"company:{AAPL}", limit=300)["edges"]}
    assert left not in now and ten not in now and back in now and stays in now
    dates = {TODAY}
    for e in (left, ten, back, stays):
        for s in by[e]["spans"]:
            for x in (s["from"], s["to"]):
                if x:
                    d = date.fromisoformat(x)
                    dates |= {d, d - timedelta(days=1)}
    for d in sorted(dates):
        graph.clear_cache()
        plain = {e["id"] for e in nb(client, auth, f"company:{AAPL}", limit=300,
                                     as_of=d.isoformat())["edges"]}  # fmt: skip
        for e in (left, ten, back, stays):
            assert (e in plain) == any(_in_force(s, d.isoformat()) for s in by[e]["spans"]), (d, e)


@pytest.mark.usefixtures("connected")
def test_the_plain_view_reads_only_filings_made_by_as_of(client, auth, db):
    # PM, 11 Dec: a reopening filing counts from its own date, never before (no look-ahead), and
    # a box filed after as_of ends nothing on as_of
    _owner(db, "0000009004", [("0000009004-24-000001", TODAY - timedelta(days=600), None, True,
                               False),
                              ("0000009004-25-000002", TODAY - timedelta(days=400), True, False,
                               False),
                              ("0000009004-26-000003", TODAY - timedelta(days=100), None, True,
                               False)])  # fmt: skip
    db.commit()
    edge = f"e_director_of:person:0000009004>company:{AAPL}"
    for days, shown in ((401, True), (400, False), (101, False), (100, True)):
        graph.clear_cache()
        d = (TODAY - timedelta(days=days)).isoformat()
        ids = {e["id"] for e in nb(client, auth, f"company:{AAPL}", limit=300, as_of=d)["edges"]}
        assert (edge in ids) is shown, (d, shown)


def _box_file(tmp_path, rows):
    import hashlib

    path = tmp_path / "sec16_box_xml.csv"
    path.write_text("accession_number,not_subject_sec16\n"
                    + "".join(f"{a},{'true' if v else 'false'}\n" for a, v in rows))  # fmt: skip
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    (tmp_path / "sec16_box_xml.csv.sha256").write_text(f"{digest}  sec16_box_xml.csv\n")
    return path


def _xml_rows(db, accs):
    for i, acc in enumerate(accs):
        db.add(InsiderFiling(accession_number=acc, issuer_cik=AAPL, owner_cik=f"00000040{i:02d}",
                             owner_name="X", is_director=True, form_type="4",
                             filing_date=date(2025, 3, 1), source="filing"))  # fmt: skip
    db.commit()


def test_the_box_file_applies_once_then_changes_nothing(db, tmp_path):
    # PM, 11 Dec: the local values for rows read from XML ship as a file (no SEC reads on the
    # server); applying it is idempotent and refuses an accession the database does not hold
    _xml_rows(db, ["0000000004-25-000001", "0000000004-25-000002"])
    path = _box_file(tmp_path, [("0000000004-25-000001", True), ("0000000004-25-000002", False),
                                ("0000000004-25-000009", True)])  # fmt: skip
    assert insiders.apply_sec16_box_file(db, path) == {"applied": 2, "skipped": 0, "refused": 1}
    assert insiders.apply_sec16_box_file(db, path) == {"applied": 0, "skipped": 2, "refused": 1}
    box = dict(db.query(InsiderFiling.accession_number, InsiderFiling.not_subject_sec16)
               .filter(InsiderFiling.accession_number.like("0000000004-%")).all())  # fmt: skip
    assert box == {"0000000004-25-000001": True, "0000000004-25-000002": False}


def test_the_box_file_stops_on_a_conflict_and_on_a_wrong_checksum(db, tmp_path):
    _xml_rows(db, ["0000000004-25-000001", "0000000004-25-000002"])
    db.query(InsiderFiling).filter_by(accession_number="0000000004-25-000002").update(
        {"not_subject_sec16": True}
    )
    db.commit()
    path = _box_file(tmp_path, [("0000000004-25-000001", True), ("0000000004-25-000002", False)])
    with pytest.raises(insiders.BoxFileError, match="0000000004-25-000002"):
        insiders.apply_sec16_box_file(db, path)
    # nothing was written: the conflict stops the whole file before any row
    assert db.query(InsiderFiling.not_subject_sec16).filter_by(
        accession_number="0000000004-25-000001").scalar() is None  # fmt: skip
    path.write_text(
        path.read_text() + "0000000004-25-000003,true\n"
    )  # the checksum no longer holds
    with pytest.raises(insiders.BoxFileError, match="sha256"):
        insiders.apply_sec16_box_file(db, path)


def test_a_departure_shows_from_its_filing_with_the_stated_date_kept():
    # PM, 11 Dec: history replays what as_of showed. A departure stated as effective before its
    # 8-K was filed ends the span on the filing date, with ended_on the stated date; one
    # announced in advance ends on its effective date (ended_on null)
    rows = [_row("a1", date(2023, 1, 10), director=True)]
    late = N(effective="effective March 1, 2024", filing_date=date(2024, 3, 4),
             accession_number="0000320193-24-000060")  # fmt: skip
    (s,) = H.role_spans(N(today=date(2025, 6, 1)), rows, "is_director", "0000320193", late)
    assert (s["to"], s["ended_on"], s["to_basis"]) == ("2024-03-04", "2024-03-01", "filing")
    early = N(effective="effective May 1, 2024", filing_date=date(2024, 3, 4),
              accession_number="0000320193-24-000061")  # fmt: skip
    (s,) = H.role_spans(N(today=date(2025, 6, 1)), rows, "is_director", "0000320193", early)
    assert (s["to"], s["ended_on"], s["to_basis"]) == ("2024-05-01", None, "filing")
    # a box end never sets ended_on
    boxed = rows + [_row("b1", date(2024, 6, 1), box=True)]
    (s,) = H.role_spans(N(today=date(2025, 6, 1)), boxed, "is_director", "0000320193", None)
    assert (s["to_basis"], s["ended_on"]) == ("no_longer_subject", None)


@pytest.mark.usefixtures("connected")
def test_plain_and_history_agree_around_a_departure_filed_after_it_took_effect(
    client, auth, db, monkeypatch
):
    from app.services import filed_ends as _fe

    monkeypatch.setattr(_fe, "DEPARTURE_ENDS", True)  # the departure path, tested on
    from app.db.models import OfficerChange

    filed = TODAY - timedelta(days=100)
    effective = filed - timedelta(days=5)
    _owner(db, "0000009005", [("0000009005-24-000001", TODAY - timedelta(days=500), None, True,
                               False)])  # fmt: skip
    db.add(
        OfficerChange(
            cik=AAPL,
            accession_number="0000320193-26-000077",
            filing_date=filed,
            seq=1,
            person="Owner Box",
            role="Director",
            change_type="departure",
            effective=effective.strftime("effective %B %-d, %Y"),
            verified=True,
            source_url="https://www.sec.gov/Archives/x",
            extractor_version="t",
        )
    )
    db.commit()
    graph.clear_cache()
    edge = f"e_director_of:person:0000009005>company:{AAPL}"
    (s,) = {e["id"]: e for e in hist(client, auth, f"company:{AAPL}", limit=300)["edges"]}[
        edge]["spans"]  # fmt: skip
    assert (s["to"], s["ended_on"]) == (filed.isoformat(), effective.isoformat())
    for d, shown in ((effective - timedelta(days=1), True), (effective, True),
                     (filed - timedelta(days=1), True), (filed, False)):  # fmt: skip
        graph.clear_cache()
        ids = {e["id"] for e in nb(client, auth, f"company:{AAPL}", limit=300,
                                   as_of=d.isoformat())["edges"]}  # fmt: skip
        assert (edge in ids) is shown, (d, shown)
        assert _in_force(s, d.isoformat()) is shown, d
