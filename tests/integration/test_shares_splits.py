"""AV-6 /shares and AV-7 /splits: share counts as first filed with their split basis, classes only
where they reconcile, and each split as the company's filing states it, quoted."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, date, datetime

from app.db.models import CoverShareClasses, FinancialFact
from app.services import splits as splits_service

CIK = "0000320193"


def _fact(metric, value, start, end, acc, filed, pclass="quarterly", form="10-Q"):
    now = datetime.now(UTC)
    return FinancialFact(cik=CIK, metric=metric, value=value, unit="shares", currency=None,
                         period_start=start, period_end=end,
                         period_type="instant" if start is None else "duration",
                         period_class=pclass, fiscal_year=end.year, fiscal_period="Q3",
                         form_type=form, filed_date=filed, accession_number=acc, source_tag="t",
                         source_taxonomy="dei" if start is None else "us-gaap",
                         source_url=f"https://www.sec.gov/Archives/edgar/data/320193/{acc}",
                         mapping_version="1.6.1", quality_status="ok", derived=False,
                         first_detected_at=now, processed_at=now,
                         observation_key=hashlib.sha256(f"{metric}{acc}{end}{start}".encode())
                         .hexdigest())  # fmt: skip


def _seed(db):
    """Apple around its 4:1 split of 28 August 2020 (in app/data/splits_reviewed.csv)."""
    q3s, q3e = date(2020, 3, 29), date(2020, 6, 27)
    db.add_all([
        # Q3 FY2020 10-Q, filed before the split: cover count and weighted shares, pre-split
        _fact("shares_outstanding", 4_275_634_000, None, date(2020, 7, 17), "q3-10q",
              date(2020, 7, 31)),
        _fact("shares_basic_weighted", 4_312_573_000, q3s, q3e, "q3-10q", date(2020, 7, 31)),
        _fact("shares_diluted_weighted", 4_354_788_000, q3s, q3e, "q3-10q", date(2020, 7, 31)),
        # the next 10-K restates that quarter at four times (the split); the 10-Q figure stays
        _fact("shares_basic_weighted", 17_250_292_000, q3s, q3e, "fy-10k", date(2020, 10, 30),
              form="10-K"),
        # the 10-K's own cover count, after the split
        _fact("shares_outstanding", 17_001_802_000, None, date(2020, 10, 16), "fy-10k",
              date(2020, 10, 30), pclass="annual", form="10-K"),
    ])  # fmt: skip
    db.commit()


def _url(path):
    return f"/v1/companies/{CIK}/{path}"


def test_shares_first_filed_with_their_split_basis(client, auth, ingested_aapl, db):
    _seed(db)
    b = client.get(_url("shares"), params={"from": "2020-06-01", "as_of": "2020-12-31"},
                   headers=auth).json()  # fmt: skip
    rows = {(d["kind"], d["date"]): d for d in b["data"]}
    pre = rows[("cover", "2020-07-17")]
    assert pre["shares"] == 4_275_634_000 and pre["split_basis"] == "pre_split"
    assert pre["splits_since"] == ["4:1"] and pre["factor_to_current"] == 4.0
    post = rows[("cover", "2020-10-16")]
    assert post["split_basis"] == "current" and "factor_to_current" not in post
    w = rows[("weighted", "2020-06-27")]
    assert (w["basic"], w["diluted"]) == (4_312_573_000, 4_354_788_000)  # as first filed
    assert w["restated_later"] is True and w["split_basis"] == "pre_split"
    assert w["source_url"].startswith("https://www.sec.gov/Archives/")
    assert b["splits"] == [{"ratio": "4:1", "effective_date": "2020-08-28"}]
    # before the split, every figure is on the basis of that day
    b = client.get(_url("shares"), params={"from": "2020-06-01", "as_of": "2020-08-01"},
                   headers=auth).json()  # fmt: skip
    assert {d["split_basis"] for d in b["data"]} == {"current"} and b["splits"] == []


def test_an_annual_only_filer_is_told_to_ask_for_years(client, auth, ingested_aapl, db):
    from app.services.shares import ANNUAL_ONLY

    db.add_all([
        _fact("shares_basic_weighted", 4_000_000, date(2019, 1, 1), date(2019, 12, 31), "20f",
              date(2020, 4, 30), pclass="annual", form="20-F"),
        _fact("shares_basic_weighted", 1_000_000, date(2019, 10, 1), date(2019, 12, 31), "q",
              date(2020, 2, 1)),
    ])  # fmt: skip
    db.commit()
    params = {"as_of": "2020-05-01", "from": "2019-12-01"}
    b = client.get(_url("shares"), params=params, headers=auth).json()
    assert ANNUAL_ONLY not in b["notes"]  # a quarter is there
    db.query(FinancialFact).filter(FinancialFact.metric.like("shares_%_weighted"),
                                   FinancialFact.period_class == "quarterly").delete(
        synchronize_session=False)  # fmt: skip
    db.commit()
    b = client.get(_url("shares"), params=params, headers=auth).json()
    assert ANNUAL_ONLY in b["notes"]
    b = client.get(_url("shares"), params={**params, "period": "annual"}, headers=auth).json()
    assert any(d["kind"] == "weighted" and d["basic"] == 4_000_000 for d in b["data"])


def test_classes_only_where_they_reconcile(client, auth, ingested_aapl, db):
    _seed(db)
    # the cover prints the classes in millions; their sum matches the weighted basic shares as
    # restated after the split (not the quarter's first-filed, pre-split figure)
    db.add(CoverShareClasses(cik=CIK, accession_number="fy-10k", form_type="10-K",
                             filing_date=date(2020, 10, 30), classes=2,
                             class_counts=json.dumps({"us-gaap_CommonClassAMember": "13000",
                                                      "us-gaap_CommonClassBMember": "4290"}),
                             undimensioned=None))  # fmt: skip
    db.commit()
    params = {"from": "2020-06-01", "as_of": "2020-12-31"}
    c = client.get(_url("shares"), params=params, headers=auth).json()["latest_cover_classes"]
    assert c["scale"] == "millions" and c["checked_against"]["weighted_basic"] == 17_250_292_000
    assert [(x["class"], x["shares"]) for x in c["classes"]] == [
        ("Common Class A", 13_000_000_000), ("Common Class B", 4_290_000_000)]  # fmt: skip
    # counts that fit no scale are not shown
    row = db.get(CoverShareClasses, CIK)
    row.class_counts = json.dumps({"us-gaap_CommonClassAMember": "2000",
                                   "us-gaap_CommonClassBMember": "1"})  # fmt: skip
    db.commit()
    c = client.get(_url("shares"), params=params, headers=auth).json()["latest_cover_classes"]
    assert c["classes"] is None and "do not reconcile" in c["reason"]


def test_splits_quoted_with_their_filing_and_as_of(client, auth, ingested_aapl):
    b = client.get(_url("splits"), headers=auth).json()
    (s,) = b["data"]
    assert (s["ratio"], s["numerator"], s["denominator"], s["kind"]) == ("4:1", 4, 1, "forward")
    assert s["effective_date"] == "2020-08-28" and s["effective_precision"] == "day"
    assert s["disclosed"]["form"] == "10-K" and s["disclosed"]["evidence"].startswith(
        "On August 28, 2020, the Company effected a four-for-one stock split")  # fmt: skip
    assert s["disclosed"]["source_url"].startswith("https://www.sec.gov/Archives/edgar/data/320193/")
    # disclosed in the 10-K of 30 October 2020: not known before it
    assert client.get(_url("splits"), params={"as_of": "2020-10-29"}, headers=auth).json()[
        "data"] == []  # fmt: skip


def test_nvidia_ten_for_one_and_reverse_splits_are_listed():
    nv = splits_service.build("0001045810")["data"]
    assert [(d["ratio"], d["effective_date"]) for d in nv] == [("10:1", "2024-06-07"),
                                                             ("4:1", "2021-07-19")]  # fmt: skip
    hp = splits_service.build("0001482512")["data"]  # Hudson Pacific
    assert hp[0]["ratio"] == "1:7" and hp[0]["kind"] == "reverse"
    assert (hp[0]["numerator"], hp[0]["denominator"]) == (1, 7)


def test_a_jump_no_reviewed_split_explains_leaves_the_basis_unknown(client, auth, ingested_aapl,
                                                                     db):  # fmt: skip
    """GeoVax: 15.2 million cover shares, then 544 thousand (a reverse split not in the reviewed
    list). The earlier count is not called current."""
    db.add_all([
        _fact("shares_outstanding", 15_193_593, None, date(2019, 4, 19), "a", date(2019, 5, 1)),
        _fact("shares_outstanding", 544_453, None, date(2019, 7, 19), "b", date(2019, 8, 1)),
        # an ordinary change is no jump
        _fact("shares_outstanding", 560_000, None, date(2019, 10, 18), "c", date(2019, 11, 1)),
    ])  # fmt: skip
    db.commit()
    b = client.get(_url("shares"), params={"from": "2019-01-01", "as_of": "2019-12-31"},
                   headers=auth).json()  # fmt: skip
    rows = {d["date"]: d for d in b["data"] if d["kind"] == "cover"}
    assert rows["2019-04-19"]["split_basis"] == "unknown"
    assert rows["2019-04-19"]["possible_split"] == {"after": "2019-04-19", "by": "2019-07-19"}
    assert rows["2019-07-19"]["split_basis"] == "current" and "possible_split" not in rows[
        "2019-07-19"]  # fmt: skip
    assert rows["2019-10-18"]["split_basis"] == "current"


def test_each_split_has_its_announcement_8k_and_xbrl_ratio_when_found():
    """AV-7 follow-ups: the 8-K that first announced a split (not one reporting it as "previously
    announced") and the company's own tagged ratio, a second source; as_of hides what was filed
    after it."""
    nvda = {d["ratio"]: d for d in splits_service.build("0001045810")["data"]}
    ten = nvda["10:1"]
    assert ten["announced"]["filed_date"] == "2024-05-22"
    assert ten["announced"]["accession_number"] == "0001045810-24-000113"
    assert "ten-for-one" in ten["announced"]["evidence"]
    assert ten["announced"]["source_url"].startswith("https://www.sec.gov/Archives/")
    assert ten["xbrl"]["ratio_value"] == 10.0 and ten["xbrl"]["agrees"] == "direct"
    assert nvda["4:1"]["announced"]["filed_date"] == "2021-05-21"
    before = {d["ratio"]: d for d in splits_service.build("0001045810", date(2024, 6, 1))["data"]}
    assert before["4:1"]["announced"] is not None and "10:1" not in before  # disclosed later
    mid = {d["ratio"]: d for d in splits_service.build("0001045810", date(2021, 6, 1))["data"]}
    assert "4:1" not in mid  # the 4:1's disclosing 10-K was filed in 2022
