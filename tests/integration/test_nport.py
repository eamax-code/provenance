"""Q-05: the SEC's Form N-PORT data sets: fund metadata and matched equity holdings."""

from __future__ import annotations

import json
import re
import zipfile
from datetime import UTC, date, datetime
from decimal import Decimal

import pytest
from sqlalchemy import select

from app.db.models import (
    Company,
    CompanyLei,
    IssuerCusip,
    LeiOverride,
    NportFile,
    NportFund,
    NportHolding,
)
from app.services import nport

CIK, CIK2, CIK3 = "0000000940", "0000000941", "0000000942"
A = "12345A101"  # CIK's class A, by CUSIP
B = "67890B202"  # CIK2's, by a US ISIN only (the holding's CUSIP box says N/A)
LEI3 = "5493001KJTIIGC8Y1R12"  # CIK3, by issuer LEI only
TSV = {
    "SUBMISSION": [
        "ACCESSION_NUMBER\tFILING_DATE\tFILE_NUM\tSUB_TYPE\tREPORT_ENDING_PERIOD"
        "\tREPORT_DATE\tIS_LAST_FILING",
        "0000000001-26-000001\t24-JUL-2026\t\tNPORT-P\t31-DEC-2026\t30-JUN-2026\tN",
        "0000000001-26-000002\t05-AUG-2026\t\tNPORT-P/A\t31-DEC-2026\t30-JUN-2026\tN",
        "0000000001-26-000003\t06-AUG-2026\t\tNT NPORT-P\t31-DEC-2026\t30-JUN-2026\tN",
    ],
    "REGISTRANT": [
        "ACCESSION_NUMBER\tCIK\tREGISTRANT_NAME\tFILE_NUM\tLEI",
        "0000000001-26-000001\t1123460\tNorth Example Funds\t811-1\t",
        "0000000001-26-000002\t1123460\tNorth Example Funds\t811-1\t",
        "0000000001-26-000003\t1123460\tNorth Example Funds\t811-1\t",
    ],
    "FUND_REPORTED_INFO": [
        "ACCESSION_NUMBER\tSERIES_NAME\tSERIES_ID\tSERIES_LEI\tNET_ASSETS",
        "0000000001-26-000001\tNorth Equity Fund\tS000000001\t\t1000000.5",
        "0000000001-26-000002\tNorth Equity Fund\tS000000001\t\t1000001.5",
    ],
    "FUND_REPORTED_HOLDING": [
        "ACCESSION_NUMBER\tHOLDING_ID\tISSUER_NAME\tISSUER_LEI\tISSUER_TITLE\tISSUER_CUSIP"
        "\tBALANCE\tUNIT\tOTHER_UNIT_DESC\tCURRENCY_CODE\tCURRENCY_VALUE\tEXCHANGE_RATE"
        "\tPERCENTAGE\tPAYOFF_PROFILE\tASSET_CAT",
        f"0000000001-26-000001\t11\tABCD Corp\tN/A\tABCD Corp Class A\t{A}\t1500\tNS\t\tUSD"
        "\t18615.5\t\t1.86155\tLong\tEC",
        "0000000001-26-000001\t12\tEFGH Inc\t\tEFGH Inc\tN/A\t20\tNS\t\tUSD\t400\t\t.04\tLong\tEC",
        f"0000000001-26-000001\t13\tIJKL plc\t{LEI3}\tIJKL plc pref\t000000000\t5\tNS\t\tEUR"
        "\t55.25\t1.105\t.0055\tLong\tEP",
        "0000000001-26-000001\t14\tUnknown Co\t\tUnknown Co\t99999Z109\t7\tNS\t\tUSD\t70\t\t.007"
        "\tLong\tEC",
        f"0000000001-26-000001\t15\tABCD Corp\t\tABCD Corp 5% 2030\t{A}\t1000\tPA\t\tUSD\t990"
        "\t\t.099\tLong\tDBT",
        f"0000000001-26-000002\t21\tABCD Corp\t\tABCD Corp Class A\t{A}\t1600\tNS\t\tUSD"
        "\t19856\t\t1.9856\tLong\tEC",
        f"0000000001-26-000003\t31\tABCD Corp\t\tABCD Corp Class A\t{A}\t1\tNS\t\tUSD\t1\t\t.1"
        "\tLong\tEC",
    ],
    "IDENTIFIERS": [
        "HOLDING_ID\tIDENTIFIERS_ID\tIDENTIFIER_ISIN\tIDENTIFIER_TICKER",
        "12\t1\tUS67890B2022\tEFGH",
        "14\t2\tGB0000000009\t",
    ],
}


def _zip(path, tables=TSV):
    with zipfile.ZipFile(path, "w") as zf:
        for name, lines in tables.items():
            zf.writestr(f"{name}.tsv", "\n".join(lines) + "\n")
    return path


def _seed(db):
    now = datetime.now(UTC)
    for cik, name in ((CIK, "ABCD CORP"), (CIK2, "EFGH INC"), (CIK3, "IJKL PLC")):
        db.add(Company(cik=cik, legal_name=name, source_url="https://www.sec.gov/",
                       first_detected_at=now, last_processed_at=now))  # fmt: skip
    db.add_all([IssuerCusip(cusip=A, cik=CIK, class_title="Class A", method="schedule_13dg"),
                IssuerCusip(cusip=B, cik=CIK2, class_title=None, method="isin"),
                # the placeholder some 13D/G filers enter (one is stored): must never match
                IssuerCusip(cusip="000000000", cik=CIK2, class_title=None, method="schedule_13dg"),
                CompanyLei(cik=CIK3, lei=LEI3, match_method="sec", confidence="high",
                           evidence="test")])  # fmt: skip
    db.commit()


def test_the_all_zero_cusip_never_matches_and_private_placement_ones_do():
    assert nport._cusip("000000000") is None and nport._cusip("N/A") is None
    assert nport._cusip(" 128125*86 ") == "128125*86" and nport._cusip("12345A10") is None


def test_last_quarters_are_the_four_before_this_one():
    assert nport.last_quarters(date(2026, 12, 1)) == ["2025q4", "2026q1", "2026q2", "2026q3"]
    assert nport.last_quarters(date(2026, 2, 1), 2) == ["2025q3", "2025q4"]


def test_a_quarter_keeps_matched_equities_and_its_filings(db, tmp_path):
    _seed(db)
    path = _zip(tmp_path / "2026q3_nport.zip")
    unmatched: list = []
    dry = nport.load_quarter(db, path, date(2026, 10, 7), nport.Matcher(db), write=False,
                             unmatched=unmatched)  # fmt: skip
    assert db.scalar(select(NportHolding.cik)) is None  # a dry run stores nothing
    got = nport.load_quarter(db, path, date(2026, 10, 7), nport.Matcher(db))
    db.commit()
    assert dry == got
    assert (got["filings"], got["amendments"], got["holdings"], got["equities"], got["matched"],
            got["companies"]) == (2, 1, 7, 5, 4, 3)  # fmt: skip
    assert (got["matched_by_cusip"], got["matched_by_isin"], got["matched_by_lei"]) == (2, 1, 1)
    assert [u["holding_id"] for u in unmatched] == [14]  # absent, not stored as zero
    rows = {h.holding_id: h for h in db.scalars(select(NportHolding))}
    assert sorted(rows) == [11, 12, 13, 21]  # no debt (15), no NT NPORT-P line (31)
    a = rows[11]
    assert (a.cik, a.matched_by, a.cusip, a.balance, a.unit, a.value_usd, a.percentage,
            a.payoff_profile, a.asset_cat, a.title) == (
        CIK, "cusip", A, Decimal("1500"), "NS", Decimal("18615.5"), Decimal("1.86155"), "Long",
        "EC", "ABCD Corp Class A")  # fmt: skip
    assert (rows[12].cik, rows[12].matched_by, rows[12].cusip) == (CIK2, "isin", B)
    assert (rows[13].cik, rows[13].matched_by, rows[13].cusip) == (CIK3, "lei", None)
    assert rows[13].currency_code == "EUR" and rows[13].value_usd == Decimal("55.25")
    funds = {f.accession_number: f for f in db.scalars(select(NportFund))}
    assert sorted(funds) == ["0000000001-26-000001", "0000000001-26-000002"]
    f = funds["0000000001-26-000002"]
    assert (f.form, f.filing_date, f.report_date, f.registrant_cik, f.series_id, f.net_assets,
            f.source_file) == ("NPORT-P/A", date(2026, 8, 5), date(2026, 6, 30), "0001123460",
                               "S000000001", Decimal("1000001.5"), "2026q3_nport.zip")  # fmt: skip
    assert db.get(NportFile, "2026q3_nport.zip").matched == 4
    # a reload replaces the quarter as a whole
    nport.load_quarter(db, path, date(2026, 10, 8), nport.Matcher(db))
    db.commit()
    assert db.query(NportHolding).count() == 4 and db.query(NportFund).count() == 2
    assert db.get(NportFile, "2026q3_nport.zip").published == date(2026, 10, 8)


def test_an_lei_held_by_two_companies_or_overridden_away_matches_nothing(db, tmp_path):
    _seed(db)
    now = datetime.now(UTC)
    db.add(Company(cik="0000000943", legal_name="IJKL TWIN", source_url="https://www.sec.gov/",
                   first_detected_at=now, last_processed_at=now))  # fmt: skip
    db.add(CompanyLei(cik="0000000943", lei=LEI3, match_method="gleif_name_jurisdiction",
                      confidence="high", evidence="test"))  # fmt: skip
    db.commit()
    assert LEI3 not in nport.Matcher(db).leis
    db.add(LeiOverride(cik="0000000943", lei=None, note="confirmed no LEI"))
    db.commit()
    assert nport.Matcher(db).leis[LEI3] == CIK3
    db.add(LeiOverride(cik=CIK3, lei=None, note="confirmed no LEI"))
    db.commit()
    assert LEI3 not in nport.Matcher(db).leis
    medium = CompanyLei(cik=CIK2, lei="5493009999999999XX99", match_method="gleif_name_unique",
                        confidence="medium", evidence="test")  # fmt: skip
    db.add(medium)
    db.commit()
    assert "5493009999999999XX99" not in nport.Matcher(db).leis  # medium confidence: not used


# --- GET /v1/companies/{cik}/fund-holders (docs/contracts/fund-holders.md) ---------------------

APPLE = "0000320193"


def _fund(db, acc, series, report, filed, form="NPORT-P", file="2026q3_nport.zip", name=None):
    db.add(NportFund(accession_number=acc, form=form, filing_date=filed, report_date=report,
                     registrant_cik="0000036405", registrant_name="Example Funds",
                     series_id=series, series_name=name or f"Fund {series}",
                     net_assets=Decimal("1000000"), source_file=file))  # fmt: skip


def _hold(db, acc, hid, shares, value, pct, payoff="Long", cik=APPLE, by="cusip"):
    db.add(NportHolding(accession_number=acc, holding_id=hid, cik=cik, matched_by=by,
                        cusip="037833100", issuer_name="Apple Inc", title="Apple Inc",
                        balance=Decimal(str(shares)), unit="NS", currency_code="USD",
                        value_usd=Decimal(str(value)), percentage=Decimal(str(pct)),
                        payoff_profile=payoff, asset_cat="EC"))  # fmt: skip


@pytest.fixture
def holders(db, ingested_aapl):
    d = date
    for name, published in (
        ("2026q3_nport.zip", d(2026, 7, 25)),
        ("2026q4_nport.zip", d(2026, 8, 10)),
    ):
        db.add(NportFile(name=name, published=published, filings=9, holdings=9, equities=9,
                         matched=9))  # fmt: skip
    _fund(db, "0000000002-26-000001", "S1", d(2026, 6, 30), d(2026, 7, 20))
    _hold(db, "0000000002-26-000001", 1, 100, 1000, 0.1)
    _fund(
        db,
        "0000000002-26-000002",
        "S1",
        d(2026, 6, 30),
        d(2026, 8, 5),
        form="NPORT-P/A",
        file="2026q4_nport.zip",
    )
    _hold(db, "0000000002-26-000002", 2, 110, 1100, 0.11)  # the amendment replaces it
    _fund(db, "0000000002-26-000003", "S1", d(2026, 3, 31), d(2026, 4, 20))  # older report
    _hold(db, "0000000002-26-000003", 3, 90, 900, 0.09)
    _fund(db, "0000000002-26-000004", "S2", d(2026, 4, 30), d(2026, 5, 20))  # sold out since:
    _hold(db, "0000000002-26-000004", 4, 50, 500, 0.05)
    _fund(db, "0000000002-26-000005", "S2", d(2026, 5, 31), d(2026, 6, 20))  # no Apple here
    _fund(db, "0000000002-26-000006", "S3", d(2026, 6, 30), d(2026, 7, 21))
    _hold(db, "0000000002-26-000006", 6, 400, 5000, 0.5, payoff="Short")  # filed positive
    for i in range(12):  # enough for the demo key's 10-row page
        acc = f"0000000002-26-0001{i:02d}"
        _fund(db, acc, f"T{i}", d(2026, 6, 30), d(2026, 7, 22))
        _hold(db, acc, 100 + i, 10 + i, 100 + i, 0.01, by="lei" if i == 0 else "cusip")
    db.commit()


def test_fund_holders_latest_report_per_series_as_filed(client, auth, holders):
    body = client.get(f"/v1/companies/{APPLE}/fund-holders", headers=auth).json()
    assert (body["since"], body["until"]) == ("2026-03-30", "2026-06-30")
    accs = [r["filing"]["accession_number"] for r in body["data"]]
    assert "0000000002-26-000002" in accs and "0000000002-26-000001" not in accs
    assert "0000000002-26-000003" not in accs  # S1's latest report is June's
    assert "0000000002-26-000004" not in accs  # S2's latest report holds no Apple
    assert body["total"] == 14
    s1 = next(r for r in body["data"] if r["fund"]["series_id"] == "S1")
    assert s1["filing"]["amends"] == "0000000002-26-000001"
    assert s1["filing"]["source_url"] == (
        "https://www.sec.gov/Archives/edgar/data/36405/"
        "000000000226000002/0000000002-26-000002-index.htm"
    )
    assert (s1["shares"], s1["unit"], s1["value_usd"], s1["pct_of_fund"], s1["payoff"]) == (
        110.0, "shares", 1100.0, 0.11, "long")  # fmt: skip
    assert s1["source"] == {"file": "2026q4_nport.zip", "dataset": "2026 Q4"}
    assert s1["asset_category"] == "common" and s1["identified_by"] == "security"
    assert {r["identified_by"] for r in body["data"]} == {"security", "issuer"}
    # largest value first; a short filed with a positive value never ranks among the largest
    vals = [(r["value_usd"], r["payoff"]) for r in body["data"]]
    assert vals[0] == (1100.0, "long") and vals[-1] == (5000.0, "short")
    pct = client.get(f"/v1/companies/{APPLE}/fund-holders?sort=pct_of_fund", headers=auth).json()
    assert pct["data"][-1]["payoff"] == "short"
    assert body["coverage"]["latest_dataset"] == "2026 Q4"
    text = json.dumps(body)
    for banned in ("037833100", "published", "data.sec.gov", "fetched_at", "first_detected_at"):
        assert banned not in text, banned
    assert [d["audience"] for d in body["notes_detail"]][:3] == ["reader"] * 3


def test_fund_holders_point_in_time_window_errors_and_empty(client, auth, holders, db):
    early = client.get(f"/v1/companies/{APPLE}/fund-holders?as_of=2026-07-31", headers=auth).json()
    s1 = next(r for r in early["data"] if r["fund"]["series_id"] == "S1")
    assert s1["filing"]["accession_number"] == "0000000002-26-000001"  # before the amendment
    assert s1["filing"]["amends"] is None
    none = client.get(f"/v1/companies/{APPLE}/fund-holders?as_of=2026-07-24", headers=auth).json()
    assert none["total"] == 0  # the data set was not yet published
    q1 = client.get(f"/v1/companies/{APPLE}/fund-holders?since=2026-01-01&until=2026-04-30",
                    headers=auth).json()  # fmt: skip
    assert {r["filing"]["accession_number"] for r in q1["data"]} == {
        "0000000002-26-000003",
        "0000000002-26-000004",
    }
    bad = client.get(f"/v1/companies/{APPLE}/fund-holders?since=2026-06-01&until=2026-01-01",
                     headers=auth)  # fmt: skip
    assert bad.status_code == 422
    assert client.get(f"/v1/companies/{APPLE}/fund-holders?sort=cusip",
                      headers=auth).status_code == 422  # fmt: skip
    page = client.get(f"/v1/companies/{APPLE}/fund-holders?limit=5&offset=10",
                      headers=auth).json()  # fmt: skip
    assert len(page["data"]) == 4 and page["meta"] == {
        "limit": 5,
        "offset": 10,
        "has_more": False,
        "next_offset": None,
    }
    now = datetime.now(UTC)
    db.add(Company(cik="0000000944", legal_name="NO FUNDS CO", source_url="https://www.sec.gov/",
                   first_detected_at=now, last_processed_at=now))  # fmt: skip
    db.commit()
    empty = client.get("/v1/companies/944/fund-holders", headers=auth)
    assert empty.status_code == 200 and empty.json()["total"] == 0
    assert any("No fund holdings" in n for n in empty.json()["notes"])


def test_fund_holders_demo_key_gets_ten_and_no_more_pages(client, holders):
    from app.api import dependencies

    dependencies.demo_minute_limiter.reset()
    body = client.get("/v1/companies/320193/fund-holders?limit=10",
                      headers={"X-API-Key": "demo"}).json()  # fmt: skip
    assert len(body["data"]) == 10 and body["total"] == 14
    assert body["meta"]["has_more"] is False and body["meta"]["next_offset"] is None
    assert "Showing 10 of 14. The demo key shows at most 10 rows." in body["notes"]


# --- MCP company_fund_holders and chat "which funds hold X" (contract: MCP and chat) -----------


def _no_internal(body) -> None:
    text = json.dumps(body)
    for banned in ("037833100", "cusip", "published", "data.sec.gov", "fetched_at",
                   "first_detected_at", "source_updated_at"):  # fmt: skip
        assert banned not in text.lower(), banned
    urls = re.findall(r'"(https?://[^"]+)"', text)
    assert urls and all(u.startswith("https://www.sec.gov/Archives/") for u in urls), urls


def test_mcp_fund_holders_tool_returns_the_endpoint_as_filed(client, auth, holders):
    rpc = {"jsonrpc": "2.0", "id": 1, "method": "tools/list"}
    headers = {**auth, "X-MCP-Toolsets": "ownership"}
    tools = {t["name"]: t for t in client.post("/mcp", json=rpc, headers=headers).json()["result"]
             ["tools"]}  # fmt: skip
    desc = tools["company_fund_holders"]["description"]
    assert "never add classes or funds together" in desc and "Not investment advice" in desc
    assert "own report_date" in desc
    rpc = {"jsonrpc": "2.0", "id": 2, "method": "tools/call",
           "params": {"name": "company_fund_holders",
                      "arguments": {"cik": "320193", "sort": "value", "limit": 3}}}  # fmt: skip
    res = client.post("/mcp", json=rpc, headers=auth).json()["result"]
    assert res["isError"] is False, res
    body = json.loads(res["content"][0]["text"])
    assert body["total"] == 14 and len(body["data"]) == 3
    assert body["data"][0]["filing"]["accession_number"] == "0000000002-26-000002"
    assert body["data"][0]["value_usd"] == 1100.0 and body["data"][0]["report_date"]
    _no_internal(body)


def test_the_reader_notes_are_word_for_word_in_the_endpoint_mcp_and_chat(client, auth, holders):
    want = ["Information about what funds reported, not signals. Not investment advice.",
            "Each fund reports as of its own date; rows are not one point in time. Values are as "
            "each fund filed them, never added together."]  # fmt: skip

    def texts(notes):
        return [n if isinstance(n, str) else n.get("text") for n in notes]

    body = client.get(f"/v1/companies/{APPLE}/fund-holders", headers=auth).json()
    assert all(w in texts(body["notes"]) for w in want), body["notes"]
    rpc = {
        "jsonrpc": "2.0",
        "id": 3,
        "method": "tools/call",
        "params": {"name": "company_fund_holders", "arguments": {"cik": "320193"}},
    }
    res = client.post("/mcp", json=rpc, headers=auth).json()["result"]
    mcp = json.loads(res["content"][0]["text"])
    assert all(w in texts(mcp["notes"]) for w in want), mcp["notes"]
    out = client.post("/v1/chat", json={"message": "Which funds hold Apple?", "cik": APPLE},
                      headers=auth).json()  # fmt: skip
    assert all(w in out["answer"] for w in want), out["answer"]


_SCALE = {"thousand": 1e3, "million": 1e6, "billion": 1e9, "trillion": 1e12}
_FIGURE = re.compile(
    r"(\$)([\d,]+(?:\.\d+)?)(?: (thousand|million|billion|trillion))?"
    r"|([\d,]+(?:\.\d+)?)(?: (thousand|million|billion|trillion))? shares"
)
_TOGETHER = r"(?:in total|combined|altogether|in aggregate|together)"


def _no_cross_fund_sum(answer: str, rows: list[dict]) -> None:
    """No dollar or share figure in the answer is a sum of two or more holdings (any pair, the
    largest k by value or by that figure, or all of them), and no "in total" or "combined"
    sits beside a figure."""
    assert not re.search(rf"(?i){_TOGETHER}\W{{0,3}}(?:of )?[$\d]|[$\d][\d,.]*"
                         rf"(?: (?:thousand|million|billion|trillion))?(?: shares)?\W{{0,3}}"
                         rf"{_TOGETHER}", answer), answer  # fmt: skip
    figures = {"value_usd": [], "shares": []}
    for m in _FIGURE.finditer(answer):
        num, scale = (m.group(2), m.group(3)) if m.group(1) else (m.group(4), m.group(5))
        key = "value_usd" if m.group(1) else "shares"
        figures[key].append((float(num.replace(",", "")) * _SCALE.get(scale or "", 1), scale))
    for key, found in figures.items():
        by_value = [r[key] for r in rows if r[key] is not None]  # rows come largest value first
        vals = sorted(by_value, reverse=True)
        singles = set(vals)
        sums = {a + b for i, a in enumerate(vals) for b in vals[i + 1 :]}
        for order in (by_value, vals):  # the largest k as the answer ranks them, or by this figure
            sums |= {sum(order[:k]) for k in range(2, len(order) + 1)}
        for x, scale in found:
            tol = 0.05 * _SCALE[scale] if scale else 0.5  # "$1.2 million" is rounded
            if any(abs(x - v) <= tol for v in singles):
                continue  # one holding as filed
            assert not any(abs(x - t) <= tol for t in sums), (key, x)


def test_chat_which_funds_hold_the_company(client, auth, holders, db):
    from app.services.chat_intents import detect

    # many shares, little value: the answer ranks by value
    _fund(db, "0000000002-26-000900", "BIG", date(2026, 6, 30), date(2026, 7, 22))
    _hold(db, "0000000002-26-000900", 900, 100000, 50, 0.001)
    # a fund named "Total ...": its name exactly as filed (the largest holding here)
    tsm = "Vanguard Total Stock Market Index Fund"
    _fund(db, "0000000002-26-000901", "TSM", date(2026, 6, 30), date(2026, 7, 23), name=tsm)
    _hold(db, "0000000002-26-000901", 901, 300, 3000, 0.3)
    db.commit()
    for q in ("Which funds hold Apple?", "Which ETFs own AAPL?", "mutual funds holding Apple",
              "Apple's N-PORT fund holders"):  # fmt: skip
        assert detect(q) == "fund_holders", q
    assert detect("Who are Apple's largest institutional holders?") == "holders"  # 13F
    assert detect("Which fund managers own Apple?") == "holders"
    for q in ("Which hedge funds own Apple?", "Which hedge funds hold Apple?"):
        assert detect(q) == "holders", q  # they file 13F
    assert detect("What is Apple's shareholders' equity?") is None
    out = client.post("/v1/chat", json={"message": "Which funds hold Apple?", "cik": APPLE},
                      headers=auth).json()  # fmt: skip
    assert out["intent"] == "fund_holders" and out["answered_by"] == "data", out
    a = out["answer"]
    assert a.startswith("Funds and ETFs reported 16 holdings of")
    assert f"The largest by value: {tsm} ($3,000, 0.30% of the fund; report date 2026-06-30) [" in a
    assert "report dates from 2026-03-30 to 2026-06-30" in a
    assert "Fund S1 ($1,100, 0.11% of the fund; report date 2026-06-30) [" in a
    assert "(short)" not in a  # a short filed with a positive value never ranks among the largest
    assert "Each fund reports as of its own date" in a and "never added together" in a
    assert "Information about what funds reported, not signals. Not investment advice." in a
    rows = client.get(f"/v1/companies/{APPLE}/fund-holders?limit=500", headers=auth).json()["data"]
    _no_cross_fund_sum(a, rows)  # holdings are counted, never summed across funds
    (table,) = [b for b in out["blocks"] if b.get("type") == "table"]
    assert table["columns"][0] == "Fund" and len(table["rows"]) == 10
    assert table["rows"][0][0]["text"] == tsm and table["rows"][1][0]["text"] == "Fund S1"
    assert out["how"][0]["endpoint"] == "/v1/companies/320193/fund-holders"
    cited = [c for c in out["citations"] if c["label"].startswith("NPORT-P/A of Fund S1")]
    assert cited and cited[0]["url"].endswith("0000000002-26-000002-index.htm")
    _no_internal({"answer": a, "blocks": out["blocks"], "citations": out["citations"]})
    # one company's own data: an overview wording does not turn it into the company summary
    for q in ("Tell me about Apple's fund holders", "Summarize which ETFs own Apple"):
        again = client.post("/v1/chat", json={"message": q, "cik": APPLE}, headers=auth).json()
        assert again["intent"] == "fund_holders", (q, again["intent"])


def test_chat_fund_holders_none_loaded(client, auth, ingested_aapl):
    out = client.post("/v1/chat", json={"message": "Which ETFs hold Apple?", "cik": APPLE},
                      headers=auth).json()  # fmt: skip
    assert out["intent"] == "fund_holders" and out["answered_by"] == "data", out
    assert out["answer"].startswith("No Form N-PORT holdings of")
    assert "Each fund reports as of its own date" in out["answer"]
    assert "Information about what funds reported, not signals." in out["answer"]
    assert not [b for b in out["blocks"] if b.get("type") == "table"]


def test_chat_fund_holders_one_holding_is_singular(client, auth, db, ingested_aapl):
    db.add(NportFile(name="2026q3_nport.zip", published=date(2026, 7, 25), filings=1, holdings=1,
                     equities=1, matched=1))  # fmt: skip
    _fund(db, "0000000002-26-000950", "ONE", date(2026, 6, 30), date(2026, 7, 20))
    _hold(db, "0000000002-26-000950", 950, 100, -500, -0.05, payoff="Short")
    db.commit()
    out = client.post("/v1/chat", json={"message": "Which funds hold Apple?", "cik": APPLE},
                      headers=auth).json()  # fmt: skip
    assert out["answer"].startswith("Funds and ETFs reported 1 holding of"), out["answer"]
    assert "Fund ONE (short) (" in out["answer"]
