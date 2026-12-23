"""P2-16: the class of securities a Form 25 removes from listing (docs/contracts/form25.md)."""

from __future__ import annotations

import json
import uuid
from datetime import date, timedelta
from types import SimpleNamespace

import pytest

from app.db.models import Filing, Form25Notice, utcnow
from app.services import form25
from app.services import public as public_service
from tests.integration.test_public_live import _company

NSE = """<?xml version="1.0"?>
<notificationOfRemoval>
  <schemaVersion>X0203</schemaVersion>
  <exchange><cik>0001354457</cik><entityName>Nasdaq Stock Market LLC</entityName></exchange>
  <issuer><cik>0001844862</cik><entityName>Solid Power, Inc.</entityName></issuer>
  <descriptionClassSecurity>Warrants expiring 12/8/2026</descriptionClassSecurity>
  <ruleProvision>17 CFR 240.12d2-2(a)(2)</ruleProvision>
</notificationOfRemoval>"""

ISSUER = """<html><body><p>FORM 25</p><p>Commission File Number 001-31913</p>
<p>Example Corp. New York Stock Exchange (Exact name of Issuer as specified in its charter, and
name of Exchange where security is listed and/or registered)</p><p>1 Main St, Town, ST 00000
(212) 555-0100 (Address, including zip code, and telephone number, including area code, of
Issuer&#8217;s principal executive offices)</p><p>Common Stock, par value $0.01 per share;
6.70% Series F Cumulative Redeemable Preferred Stock</p><p>(Description of class of
securities)</p><p>Please place an X in the box</p></body></html>"""


@pytest.mark.parametrize(
    ("description", "classes", "reason"),
    [
        ("Common Stock, par value $0.01 per share", ["common"], None),
        ("Warrants expiring 12/8/2026", ["warrants"], None),
        ("4.302% Senior Notes due 2030 (and the guarantees related thereto)", ["debt"], None),
        ("Depositary Shares, Each Representing a 1/40th Interest in a Share of Fixed-Rate "
         "Non-Cumulative Perpetual Preferred Stock, Series I", ["preferred"], None),
        ("American Depositary Shares, each representing four common shares, no par value",
         ["depositary"], None),
        ("Units, each consisting of one Class A ordinary share and one-third of one Warrant",
         ["units"], None),
        ("Redeemable Warrants, each whole warrant exercisable for one share of Common Stock at "
         "an exercise price of $11.50", ["warrants"], None),
        ("Common Stock, no par value per share Preferred Stock Purchase Rights",
         ["common", "rights"], "several_classes"),
        ("Class A Ordinary Shares; Units, each consisting of one Class A ordinary share and "
         "one-third of one redeemable warrant; Redeemable warrants",
         ["common", "units", "warrants"], "several_classes"),
        ("PGIM Active High Yield Bond ETF", ["fund"], None),  # not debt: a fund's shares
        ("Polen Capital China Growth ETF; Polen Capital International Growth", ["fund"], None),
        ("ETRACS 2x Leveraged US Value Factor TR ETN", ["debt"], None),
        ("Common Units Representing Limited Partner Interests", ["common"], None),
        ("7.50% Capital Securities (and the Guarantee with respect thereto)", [], "not_named"),
        # from the survey of every Form 25: adjectives are not clauses; spellings; abbreviations
        ("6.00% Series C Mandatory Convertible Preferred Stock", ["preferred"], None),
        ("Class A Exchangeable Subordinate Voting Shares", ["common"], None),
        ("Series C GCI Group Right", ["rights"], None),
        ("American Depository Shares", ["depositary"], None),
        ("5.45% Fixed-to-Floating Rate Trust Preference Securities", ["preferred"], None),
        ("1.985% Fixed Rate Reset Subordinated Debt Securities due 2031", ["debt"], None),
        ("Dep Shs Rep Series B 8.375% Cumulative Pfd Stk", ["preferred"], None),
        ("ProShares Ultra Nasdaq Cybersecurity", ["fund"], None),
        ("Preferred Stock, convertible into Common Stock", ["preferred"], None),
        # the gate's tuning round (seed 20261224): a number in brackets is not a list marker
        ("American Depositary Shares, each representing twenty (20) Ordinary Shares",
         ["depositary"], None),
        # the second tuning round (seed 20261225): senior non-preferred notes are debt
        ("Series 114 1.722% Senior Non Preferred Callable Fixed-to-Fixed Rate Notes due 2027",
         ["debt"], None),
        ("(1) Units, each consisting of one share and one warrant; and (2) Class A Common Stock",
         ["units", "common"], "several_classes"),
    ],
)  # fmt: skip
def test_classes_are_named_from_the_description(description, classes, reason):
    assert form25.classify(description) == (classes, reason)


def test_unread_documents_give_their_reason():
    assert form25.classify(None, "paper") == ([], "paper")
    assert form25.classify(None, "missing") == ([], "missing")
    assert form25.classify(None) == ([], "no_description")


def test_a_25nse_and_an_issuers_form_25_are_read():
    nse = form25.parse_nse(NSE)
    assert nse == {"exchange": "Nasdaq Stock Market LLC",
                   "description": "Warrants expiring 12/8/2026",
                   "rule_provision": "17 CFR 240.12d2-2(a)(2)",
                   "issuer_cik": "0001844862"}  # fmt: skip
    assert form25.parse_nse("<html>not the XML</html>") is None
    issuer = form25.parse_issuer(ISSUER)
    assert issuer["description"] == ("Common Stock, par value $0.01 per share; 6.70% Series F "
                                     "Cumulative Redeemable Preferred Stock")  # fmt: skip
    assert issuer["exchange"] is None and issuer["rule_provision"] is None
    officers = ("<p>Example Bancorp (Exact name of Issuer ...)</p><p>47 Main Street (845) 986-8080 "
                "(Address, including zip code, and telephone number, including area code, of "
                "Issuer's principal executive officers) Common Stock par value $0.01 per share "
                "(Description of class of securities)</p>")  # fmt: skip
    assert form25.parse_issuer(officers)["description"] == "Common Stock par value $0.01 per share"
    split = ("<p>Rockville, Maryland 20850 Telephone Number: (301) 296-5100 (Address, including "
             "zip code, and telephone number, including area code, of Issuer’s principal execu-</p>"
             "<p>tive offices) Japanese Yen Shares, no par value (Description of class of "
             "securities)</p>")  # fmt: skip
    assert form25.parse_issuer(split)["description"] == "Japanese Yen Shares, no par value"
    cut = ("<p>Exchange: New York Stock Exchange (Exact name of Issuer as specified in its "
           "charter, and name of Exchange where security is listed and Address: 9601 Blackwell "
           "Road, Rockville, Maryland 20850 Telephone Number: (301) 296-5100 (Address, including "
           "zip code, and telephone number, including area code, of Issuer’s principal execu "
           "Japanese Yen Shares, no par value (Description of class of "
           "securities)</p>")  # fmt: skip
    assert form25.parse_issuer(cut)["description"] == "Japanese Yen Shares, no par value"
    etf = ("<p>PGIM ETF Trust (Exact name of Issuer ...)</p><p>655 Broad Street (Address) "
           "07102 (Zip Code) 1-800-225-1852 (Phone Number) ______ PGIM Active High Yield Bond "
           "ETF (Description of class of securities)</p>")  # fmt: skip
    assert form25.parse_issuer(etf)["description"] == "PGIM Active High Yield Bond ETF"


def _f25(db, cik, acc, form="25-NSE", primary="xslF25X02/primary_doc.xml", days_ago=3):
    db.add(Filing(id=uuid.uuid4(), cik=cik, accession_number=acc, form_type=form,
                  primary_document=primary, filing_date=date.today() - timedelta(days=days_ago),
                  first_detected_at=utcnow(), quality_status="ok",
                  source_url=f"https://www.sec.gov/Archives/edgar/data/{int(cik)}/"
                             f"{acc.replace('-', '')}/{acc}-index.html"))  # fmt: skip


class FakeClient:
    def __init__(self, docs):
        self.docs, self.calls = docs, []

    def get_text(self, url):
        self.calls.append(url)
        return SimpleNamespace(data=self.docs[url])


def test_load_stores_the_issuer_and_the_classes_once(db, monkeypatch):
    # machine-independent (23 Dec: a gate on a laptop under 10 GB free stored 0): the low-disk stop
    # has its own test below
    monkeypatch.setattr(form25, "low_disk", lambda path=".": False)
    acc = "0001354457-26-001146"
    for cik, name in (("0001354457", "Nasdaq Stock Market LLC"), ("0001844862", "Solid Power"),
                      ("0000999999", "Old Paper Co")):  # fmt: skip
        _company(db, cik, name)
    _f25(db, "0001354457", acc)  # an exchange's 25-NSE is listed under the exchange
    _f25(db, "0001844862", acc)  # and under the issuer
    _f25(db, "0000999999", "9999999997-03-001210", form="25", primary="9999999997-03-001210.paper")
    db.commit()
    url = "https://www.sec.gov/Archives/edgar/data/1354457/000135445726001146/primary_doc.xml"
    fake = FakeClient({url: NSE, url.replace("/1354457/", "/1844862/"): NSE})
    stats = form25.load(db, fake)
    assert stats["stored"] == 2 and stats["read"] == 1 and stats["paper"] == 1
    assert len(fake.calls) == 1  # one read per notice; the paper filing has no document
    row = db.get(Form25Notice, acc)
    assert (row.cik, row.classes, row.reason) == ("0001844862", "warrants", None)
    assert row.exchange == "Nasdaq Stock Market LLC"
    paper = db.get(Form25Notice, "9999999997-03-001210")
    assert (paper.classes, paper.reason, paper.description) == (None, "paper", None)
    assert form25.load(db, fake)["filings"] == 0  # nothing left: stored notices are skipped


def test_load_stops_cleanly_on_low_disk(db, monkeypatch):
    _company(db, "0001844862", "Solid Power")
    _f25(db, "0001844862", "0001354457-26-001146")
    db.commit()
    monkeypatch.setattr(form25, "low_disk", lambda path=".": True)
    stats = form25.load(db, FakeClient({}))
    assert stats["stopped"] == "low_disk" and stats["stored"] == 0


CIK = "0000320193"


def _notice(db, acc, description, classes, reason, exchange="New York Stock Exchange"):
    db.add(Form25Notice(accession_number=acc, cik=CIK, form_type="25-NSE",
                        filing_date=date.today() - timedelta(days=3), exchange=exchange,
                        description=description, rule_provision="17 CFR 240.12d2-2(a)(1)",
                        classes=classes, reason=reason, created_at=utcnow()))  # fmt: skip


def test_delisting_events_name_the_class_and_never_the_company(client, auth, db, items_aapl):
    _f25(db, CIK, "0001354457-26-001062", days_ago=3)
    _notice(db, "0001354457-26-001062", "0.000% Notes due 2025", "debt", None)
    _f25(db, CIK, "0001354457-26-001063", days_ago=2)  # filed since the last daily read
    _f25(db, CIK, "0001354457-26-001064", days_ago=4)
    _notice(db, "0001354457-26-001064", "Common Stock; Warrants", "common,warrants",
            "several_classes")  # fmt: skip
    db.commit()
    data = client.get(f"/v1/companies/{CIK}/timeline?types=filing", headers=auth).json()["data"]
    by_acc = {i["accession_number"]: i for i in data if i["form_type"] == "25-NSE"}
    notes = by_acc["0001354457-26-001062"]
    assert notes["title"] == "Form 25: notes removed from listing"
    assert notes["details"]["security"] == {
        "description": "0.000% Notes due 2025", "classes": ["debt"], "security_class": "debt",
        "reason": None, "exchange": "New York Stock Exchange",
        "rule_provision": "17 CFR 240.12d2-2(a)(1)"}  # fmt: skip
    both = by_acc["0001354457-26-001064"]
    assert both["title"] == "Form 25: common stock and warrants removed from listing"
    assert both["details"]["security"]["security_class"] is None
    assert both["details"]["security"]["reason"] == "several_classes"
    unread = by_acc["0001354457-26-001063"]
    assert unread["title"] == "Form 25: a security removed from listing"  # the honest fallback
    assert unread["details"]["security"]["reason"] == "not_read"
    assert not any("delisted" in i["title"].lower() for i in by_acc.values())

    events = client.get(f"/v1/companies/{CIK}/overview", headers=auth).json()["events"]
    delist = {e["filing_url"].rsplit("/", 1)[-1]: e for e in events if e["type"] == "sec.delisting"}
    assert delist["0001354457-26-001062-index.html"]["security"]["classes"] == ["debt"]
    assert delist["0001354457-26-001063-index.html"]["security"]["reason"] == "not_read"
    assert all(e["security"] is None for e in events if e["type"] != "sec.delisting")


def test_the_public_strip_carries_the_class(client, db):
    public_service.reset_cache()
    _company(db, "0000000003", "Delisted Inc", "DLST")
    acc = "0001354457-26-000000"
    db.add(Filing(id=uuid.uuid4(), cik="0000000003", accession_number=acc, form_type="25-NSE",
                  filing_date=date.today() - timedelta(days=1), first_detected_at=utcnow(),
                  quality_status="ok",
                  source_url=f"https://www.sec.gov/Archives/edgar/data/3/{acc}-index.htm",
                  ))  # fmt: skip
    db.add(Form25Notice(accession_number=acc, cik="0000000003", form_type="25-NSE",
                        filing_date=date.today() - timedelta(days=1), exchange=None,
                        description="Common Stock", rule_provision=None, classes="common",
                        reason=None, created_at=utcnow()))  # fmt: skip
    db.commit()
    events = client.get("/v1/public/events").json()["data"]
    assert events[0]["type"] == "sec.delisting"
    assert events[0]["security"]["security_class"] == "common"
    assert "data.sec.gov" not in json.dumps(events)


def test_a_notice_cached_under_the_other_cik_is_not_fetched_again():
    acc = "0001354457-26-001146"
    exchange = "https://www.sec.gov/Archives/edgar/data/1354457/000135445726001146/primary_doc.xml"
    issuer = exchange.replace("/1354457/", "/1844862/")

    class Cached(FakeClient):
        def _cache_read(self, url):
            return {"body": NSE} if url == issuer else None

    fake = Cached({exchange: NSE, issuer: NSE})
    f = SimpleNamespace(cik="0001354457", accession_number=acc, form_type="25-NSE",
                        primary_document="xslF25X02/primary_doc.xml")  # fmt: skip
    got = form25.read(fake, f, ["0001844862"])
    assert got["read_status"] == "read" and fake.calls == [issuer]
