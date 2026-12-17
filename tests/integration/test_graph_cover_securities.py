"""G-1g (PM, 13-14 Dec 2026): `issues` and `listed_on` from the 12(b) classes of 10-K and 10-Q
covers, served by the graph: the plain response on any date shows exactly the classes history
has in force on it, a matched Form 25 ends its class (and no longer stands alone), and a
security node's listing names the exchange as tagged with its MIC."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest
from sqlalchemy import delete, update

from app.db.models import Company, CoverSecurity, Filing, Form25Notice
from app.services import graph
from tests.integration.test_connections import AAPL, connected  # noqa: F401

pytestmark = pytest.mark.usefixtures("connected")

COMMON = ("Common Stock, $0.00001 par value per share", "AAPL", "NASDAQ")
NOTES_25 = ("4.500% Notes due 2025", "AAPL25", "NYSE")
NOTES_30 = ("1.375% Notes due 2030", "AAPL/30", "NYSE")
COVERS = [  # (n, filed, form, classes)
    (1, "2024-02-02", "10-K", [COMMON, NOTES_25, NOTES_30]),
    (2, "2024-05-03", "10-Q", [COMMON, NOTES_25]),
    (3, "2024-08-02", "10-Q", [COMMON, NOTES_25]),  # 2030 notes off two covers: ended here
    (4, "2024-11-01", "10-K", [COMMON, NOTES_25]),
    (5, "2025-05-02", "10-Q", [COMMON]),
]
F25 = "0001354457-25-000777"
DELIST = "0001354457-25-000888"  # Nasdaq removes the common stock (12d2-2(b)): a delisting only
LATE_10Q = "0000320193-26-000077"  # a 10-Q with no 12(b) class read: the issuer still reports


@pytest.fixture(autouse=True)
def _fresh():
    graph.clear_cache()
    yield
    graph.clear_cache()


@pytest.fixture
def covers(db):
    for n, filed, form, classes in COVERS:
        for i, (title, symbol, exchange) in enumerate(classes):
            db.add(CoverSecurity(accession_number=f"0000320193-24-{n:06d}", context=f"c-{i}",
                                 cik=AAPL, form_type=form, filed_date=date.fromisoformat(filed),
                                 class_member=None if i == 0 else f"m{i}", title=title,
                                 symbol=symbol, exchange=exchange,
                                 source="sec:fsn:test"))  # fmt: skip
    db.add(Form25Notice(accession_number=F25, cik=AAPL, form_type="25-NSE",
                        filing_date=date(2025, 3, 3), exchange="New York Stock Exchange LLC",
                        description="4.500% Notes due 2025", classes="debt", reason=None,
                        rule_provision="17 CFR 240.12d2-2(a)(2)"))  # fmt: skip
    db.add(Form25Notice(accession_number=DELIST, cik=AAPL, form_type="25-NSE",
                        filing_date=date(2025, 6, 2), exchange="Nasdaq Stock Market LLC",
                        description="Common Stock", classes="common", reason=None,
                        rule_provision="17 CFR 240.12d2-2(b)"))  # fmt: skip
    db.add(Filing(cik=AAPL, accession_number=LATE_10Q, form_type="10-Q",
                  filing_date=date(2026, 7, 31), source_url="https://www.sec.gov/test",
                  first_detected_at=datetime(2026, 7, 31, tzinfo=UTC),
                  quality_status="ok"))  # fmt: skip
    db.commit()


def nb(client, auth, node, **params):
    graph.clear_cache()
    r = client.get("/v1/graph/neighborhood", params={"node": node, **params}, headers=auth)
    assert r.status_code == 200, r.text
    return r.json()


def issues(g):
    return {e["target"]: e for e in g["edges"] if e["kind"] == "issues"}


SEC = f"security:{AAPL}:cls:"


def test_plain_issues_on_a_date_from_the_covers_filed_by_it(client, auth, covers):
    first = issues(nb(client, auth, f"company:{AAPL}", as_of="2024-03-01"))
    assert set(first) == {SEC + "AAPL", SEC + "AAPL25", SEC + "AAPL30"}
    assert first[SEC + "AAPL30"]["since"] == "2024-02-02"
    # one cover without the 2030 notes is no end; the second is
    assert all(e["until"] is None for e in first.values())  # no end known on that date
    june = issues(nb(client, auth, f"company:{AAPL}", as_of="2024-06-01"))
    assert june[SEC + "AAPL30"]["until"] is None  # never a later cover's end (no look-ahead)
    before = issues(nb(client, auth, f"company:{AAPL}", as_of="2025-03-01"))
    assert before[SEC + "AAPL25"]["until"] is None  # the Form 25 is not filed yet
    assert SEC + "AAPL30" not in issues(nb(client, auth, f"company:{AAPL}", as_of="2024-08-02"))
    # the Form 25 is known from its filed date: in force until its effective date
    mid = issues(nb(client, auth, f"company:{AAPL}", as_of="2025-03-05"))
    assert mid[SEC + "AAPL25"]["until"] == "2025-03-13"
    assert f"security:{AAPL}:{F25}" not in mid  # matched: it ends the class, no node of its own
    now = issues(nb(client, auth, f"company:{AAPL}"))
    assert set(now) == {SEC + "AAPL"}  # delisted, still on its last 12(b) cover: still issued
    assert f"security:{AAPL}:{DELIST}" not in now  # matched: it ended the listing
    assert now[SEC + "AAPL"]["citation"]["accession_number"] == "0000320193-24-000005"
    assert now[SEC + "AAPL"]["last_seen"] == "2025-05-02"


def test_a_security_node_lists_its_exchange_with_the_mic(client, auth, covers):
    g = nb(client, auth, SEC + "AAPL", as_of="2025-06-05")
    node = next(n for n in g["nodes"] if n["id"] == SEC + "AAPL")
    assert node["label"] == COMMON[0] and node["attrs"]["symbol"] == "AAPL"
    assert node["attrs"]["symbols"] == [
        {"symbol": "AAPL", "from": "2024-02-02", "to": "2025-05-02"}
    ]
    listed = [e for e in g["edges"] if e["kind"] == "listed_on"]
    assert [(e["target"], e["attrs"]["exchange"], e["attrs"]["mic"]) for e in listed] == [
        ("venue:XNAS", "NASDAQ", "XNAS")
    ]  # G-1f: the venue, not the country
    venue = next(n for n in g["nodes"] if n["id"] == "venue:XNAS")
    assert (venue["label"], venue["attrs"]) == ("NASDAQ - ALL MARKETS",
                                                {"mic": "XNAS", "country": "US"})  # fmt: skip
    assert listed[0]["until"] == "2025-06-12"  # the Nasdaq Form 25 is filed: effective +10 days
    assert [e["source"] for e in g["edges"] if e["kind"] == "issues"] == [f"company:{AAPL}"]
    early = nb(client, auth, SEC + "AAPL", as_of="2024-03-01")  # never a later cover's symbols
    node = next(n for n in early["nodes"] if n["id"] == SEC + "AAPL")
    assert node["attrs"]["symbols"] == [
        {"symbol": "AAPL", "from": "2024-02-02", "to": "2024-02-02"}
    ]
    today = nb(client, auth, SEC + "AAPL")  # delisted: no listing, still issued
    assert [e["kind"] for e in today["edges"]] == ["issues"]
    r = client.get("/v1/graph/neighborhood", params={"node": SEC + "NOPE"}, headers=auth)
    assert r.status_code == 404


def test_history_spans_with_their_ends_and_last_listed(client, auth, covers):
    g = nb(client, auth, f"company:{AAPL}", history="true")
    sp = {e["target"]: e["spans"] for e in g["edges"] if e["kind"] == "issues"}
    assert g["coverage"]["issues"]["from"] == "2024-02-02"
    (n30,) = sp[SEC + "AAPL30"]
    assert (n30["from"], n30["to"], n30["from_basis"], n30["to_basis"], n30["ended_on"],
            n30["last_listed"]) == ("2024-02-02", "2024-08-02", "first_loaded",
                                    "not_on_two_covers", None, "2024-02-02")  # fmt: skip
    (n25,) = sp[SEC + "AAPL25"]
    assert (n25["to"], n25["to_basis"], n25["citation_to"]["accession_number"]) == (
        "2025-03-13",
        "filing",
        F25,
    )
    assert sp[SEC + "AAPL"][0]["to"] is None
    assert f"security:{AAPL}:{F25}" not in sp


def test_plain_and_history_agree_on_every_date(client, auth, covers):
    g = nb(client, auth, f"company:{AAPL}", history="true")
    spans = {e["target"]: e["spans"] for e in g["edges"] if e["kind"] == "issues"}
    day = date(2024, 1, 15)
    while day <= date(2025, 6, 1):
        want = {
            t
            for t, ss in spans.items()
            for s in ss
            if s["from"] <= day.isoformat() and (s["to"] is None or s["to"] > day.isoformat())
        }
        got = set(issues(nb(client, auth, f"company:{AAPL}", as_of=day.isoformat())))
        assert got == want, day
        day += timedelta(days=17)


def test_fifteen_months_without_a_periodic_report_end_the_class(client, auth, covers, db):
    # PM, 14 Dec: without the late 10-Q the last report is the 2 May 2025 cover; 15 months on,
    # 2 Aug 2026, the common stock is no longer issued or listed
    db.execute(delete(Filing).where(Filing.accession_number == LATE_10Q))
    db.commit()
    assert SEC + "AAPL" in issues(nb(client, auth, f"company:{AAPL}", as_of="2026-08-01"))
    assert SEC + "AAPL" not in issues(nb(client, auth, f"company:{AAPL}", as_of="2026-08-02"))
    g = nb(client, auth, f"company:{AAPL}", history="true")
    (sp,) = [e["spans"] for e in g["edges"] if e["target"] == SEC + "AAPL"][0]
    assert (sp["to"], sp["to_basis"], sp["citation_to"], sp["ended_on"], sp["last_listed"]) == (
        "2026-08-02",
        "fifteen_months_without_report",
        None,
        None,
        "2025-05-02",
    )
    # a filing list fetched before that day knows no 15-month gap
    db.execute(update(Company).where(Company.cik == AAPL).values(
        last_successful_fetch_at=datetime(2026, 7, 1, tzinfo=UTC)))  # fmt: skip
    db.commit()
    assert SEC + "AAPL" in issues(nb(client, auth, f"company:{AAPL}"))


def test_a_class_history_cites_the_cover_each_span_starts_on(client, auth, covers):
    # ui, 14 Dec (Abbott): a class's own history cited its latest cover as the first filing of a
    # span that starts years before; each span cites the cover it starts on
    g = nb(client, auth, SEC + "AAPL", history="true")
    for kind in ("issues", "listed_on"):
        (e,) = [x for x in g["edges"] if x["kind"] == kind]
        (sp,) = e["spans"]
        assert (sp["from"], sp["citation_from"]["accession_number"]) == (
            "2024-02-02",
            "0000320193-24-000001",
        )
        if kind == "listed_on":  # the run's exchange as tagged and the symbol then
            assert (sp["exchange"], sp["symbol"]) == ("NASDAQ", "AAPL")
    # an ended class keeps its history: the 2030 notes, off two covers
    g = nb(client, auth, SEC + "AAPL30", history="true")
    (e,) = [x for x in g["edges"] if x["kind"] == "issues"]
    assert [(s["from"], s["to"], s["to_basis"], s["citation_from"]["accession_number"])
            for s in e["spans"]] == [("2024-02-02", "2024-08-02", "not_on_two_covers",
                                      "0000320193-24-000001")]  # fmt: skip


def test_a_renamed_venue_is_one_listing_with_its_names_over_time_and_long_ids_resolve(
    client, auth, db
):
    # Abbott (ui, 14 Dec): CHX became NYSE Texas, one venue (MIC XCHI). One listed_on edge, each
    # run naming the exchange as its cover tagged it; and a class keyed by a long title (Microsoft
    # tags "MSFT" on every class) can be asked for by its id. Like Abbott's, the class is first
    # tagged without a symbol, keeps its title id, then gets one, which then changes
    msft, title = "0000789019", "Common Stock, $0.00000625 par value per share"
    today = date.today()
    for n, (days, exch, sym) in enumerate(((200, "CHX", None), (100, "NYSETX", "MSFT"),
                                           (50, "NYSETX", "MSFX"))):  # fmt: skip
        db.add(CoverSecurity(accession_number=f"0000789019-26-{n + 900:06d}", context="c-0",
                             cik=msft, form_type="10-Q", filed_date=today - timedelta(days=days),
                             class_member=None, title=title, symbol=sym, exchange=exch,
                             source="sec:fsn:test"))  # fmt: skip
    db.commit()
    node = f"security:{msft}:cls:t-common-stock-0-00000625-par-value-per-share"
    assert len(node) > 60
    g = nb(client, auth, node, history="true")
    (e,) = [x for x in g["edges"] if x["kind"] == "listed_on"]
    assert e["id"].endswith(">venue:XCHI") and e["target"] == "venue:XCHI"
    mid = (today - timedelta(days=100)).isoformat()
    assert [(s["from"], s["to"], s["exchange"], s["symbol"]) for s in e["spans"]] == [
        ((today - timedelta(days=200)).isoformat(), mid, "CHX", None),
        (mid, None, "NYSETX", "MSFX"),
    ]
