"""AV-5: /v1/companies/{cik}/earnings: reported EPS and revenue per period, the 8-K 2.02 release
that first stated them and when it was published (pre/during/post market), as_of honoured, and
never an estimate or surprise."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, date, datetime

from app.db.models import Filing, FinancialFact, FirstReported
from app.services import earnings

CIK = "0000320193"
URL = f"/v1/companies/{CIK}/earnings"


def _fact(metric, value, unit, start, end, acc, filed, form="10-Q"):
    now = datetime.now(UTC)
    return FinancialFact(cik=CIK, metric=metric, value=value, unit=unit, currency="USD",
                         period_start=start, period_end=end, period_type="duration",
                         period_class="quarterly", fiscal_year=end.year, fiscal_period="Q1",
                         form_type=form, filed_date=filed, accession_number=acc, source_tag="t",
                         source_taxonomy="us-gaap",
                         source_url=f"https://www.sec.gov/Archives/edgar/data/320193/{acc}",
                         mapping_version="1.6.1", quality_status="ok", derived=False,
                         first_detected_at=now, processed_at=now,
                         observation_key=hashlib.sha256(f"{metric}{acc}{end}".encode())
                         .hexdigest())  # fmt: skip


def _eight_k(acc, filed, accepted, items="2.02,9.01"):
    now = datetime.now(UTC)
    return Filing(cik=CIK, accession_number=acc, form_type="8-K", filing_date=filed,
                  accepted_at=accepted, items=items, source_url="https://www.sec.gov/Archives/x",
                  first_detected_at=now, quality_status="ok")  # fmt: skip


def _seed(db):
    q1, q2 = date(2025, 12, 27), date(2026, 3, 28)
    s1, s2, eps = date(2025, 9, 28), date(2025, 12, 28), "USD/shares"
    db.add_all([
        _fact("eps_diluted", 2.84, eps, s1, q1, "q1-10q", date(2026, 1, 30)),
        _fact("revenue", 143756e6, "USD", s1, q1, "q1-10q", date(2026, 1, 30)),
        _fact("eps_diluted", 2.01, eps, s2, q2, "q2-10q", date(2026, 5, 1)),
        # a later filing restated the second quarter's figure
        _fact("eps_diluted", 2.00, eps, s2, q2, "q3-10q", date(2026, 7, 31)),
        _eight_k("q1-8k", date(2026, 1, 29), datetime(2026, 1, 29, 21, 30, 33, tzinfo=UTC)),
        _eight_k("q2-8k", date(2026, 4, 30), datetime(2026, 4, 30, 12, 0, 0, tzinfo=UTC)),
    ])  # fmt: skip
    db.add(FirstReported(cik=CIK, metric="eps_diluted", unit="USD/shares", period_start=s1,
                         period_end=q1, value=2.84, fact_accession="q1-10q",
                         release_accession="q1-8k",
                         release_filing_date=date(2026, 1, 29),
                         release_url="https://www.sec.gov/Archives/ex99.htm",
                         stated_as="per share",
                         evidence="Diluted earnings per share $ 2.84"))  # fmt: skip
    db.commit()


def test_periods_releases_and_time_of_day(client, auth, ingested_aapl, db):
    _seed(db)
    b = client.get(URL, headers=auth).json()
    q2, q1 = b["data"][0], b["data"][1]
    assert (q1["period_end"], q2["period_end"]) == ("2025-12-27", "2026-03-28")
    # Q1: the release stated the EPS (first_reported); 21:30 UTC is 16:30 in New York
    assert q1["release"]["matched"] is True and q1["release"]["time_of_day"] == "post-market"
    ex99 = "https://www.sec.gov/Archives/ex99.htm"
    assert q1["eps_diluted"] == {"value": 2.84, "unit": "USD/shares", "first_reported": True,
                                 "stated_as": "per share",
                                 "evidence": "Diluted earnings per share $ 2.84",
                                 "release_url": ex99}  # fmt: skip
    assert q1["revenue"]["value"] == 143756e6 and q1["revenue"]["first_reported"] is False
    # Q2: no release figure matched; the 2.02 8-K filed between the quarter end and the 10-Q;
    # 12:00 UTC is 08:00 in New York (before the open)
    assert q2["release"]["matched"] is False and q2["release"]["time_of_day"] == "pre-market"
    assert q2["eps_diluted"] is None
    assert q2["eps_diluted_filed"]["value"] == 2.00 and q2["eps_diluted_filed"]["restated_later"]
    assert q2["release"]["source_url"].startswith("https://www.sec.gov/Archives/edgar/data/320193/")
    text = json.dumps(b).lower()
    assert "estimate" not in text.replace("estimates or surprise", "").replace(
        "no estimate, consensus or surprise", "") and "surprise\"" not in text  # fmt: skip
    assert b["labels"]["disclaimer"].startswith("Reported figures only")


def test_as_of_hides_a_later_release(client, auth, ingested_aapl, db):
    _seed(db)
    b = client.get(URL, params={"as_of": "2026-01-29"}, headers=auth).json()
    assert b["data"] == []  # the first quarter's 10-Q was filed on 30 January
    b = client.get(URL, params={"as_of": "2026-02-15"}, headers=auth).json()
    (q1,) = b["data"]
    assert q1["release"]["filed_date"] == "2026-01-29"
    b = client.get(URL, params={"as_of": "2026-05-15"}, headers=auth).json()
    q2 = b["data"][0]
    assert q2["eps_diluted_filed"]["value"] == 2.01  # the restatement came later


def test_time_of_day_boundaries():
    def at(h, m):
        return datetime(2026, 1, 15, h, m, tzinfo=UTC)  # January: New York is UTC-5

    assert earnings.time_of_day(at(14, 29)) == "pre-market"  # 09:29
    assert earnings.time_of_day(at(14, 30)) == "during-market"  # 09:30
    assert earnings.time_of_day(at(20, 59)) == "during-market"  # 15:59
    assert earnings.time_of_day(at(21, 0)) == "post-market"  # 16:00
    assert earnings.time_of_day(None) is None


def test_the_years_release_line_is_not_the_quarters(client, auth, ingested_aapl, db):
    """Ingram Micro: the release stated the full year's 1.18 and the fourth quarter's 0.36, both
    ending on the same day; the quarter takes only its own line (same start and value)."""
    _seed(db)
    q1, s1, year = date(2025, 12, 27), date(2025, 9, 28), date(2024, 12, 29)
    db.query(FirstReported).delete()
    for start, value, evidence in ((year, 9.10, "Diluted | $9.10 | $6.11"),
                                   (s1, 2.84, "Diluted earnings per share $ 2.84")):  # fmt: skip
        db.add(FirstReported(cik=CIK, metric="eps_diluted", unit="USD/shares", period_start=start,
                             period_end=q1, value=value, fact_accession="q1-10q",
                             release_accession="q1-8k", release_filing_date=date(2026, 1, 29),
                             release_url="https://www.sec.gov/Archives/ex99.htm",
                             stated_as="per share", evidence=evidence))  # fmt: skip
    db.commit()

    def q1_row():
        b = client.get(URL, headers=auth).json()
        return next(d for d in b["data"] if d["period_end"] == "2025-12-27")

    assert q1_row()["eps_diluted"]["value"] == 2.84
    assert q1_row()["eps_diluted"]["evidence"] == "Diluted earnings per share $ 2.84"
    db.query(FirstReported).filter(FirstReported.period_start == s1).delete()
    db.commit()
    assert q1_row()["eps_diluted"] is None  # only the year's line is left
    assert q1_row()["release"]["matched"] is False
    # even a year's line with the quarter's own figure is the year's: the start tells them apart
    db.query(FirstReported).update({FirstReported.value: 2.84})
    db.commit()
    assert q1_row()["eps_diluted"] is None
    db.query(FirstReported).delete()
    db.commit()
    # a line for the quarter itself that states another value is not its figure either
    db.add(FirstReported(cik=CIK, metric="eps_diluted", unit="USD/shares", period_start=s1,
                         period_end=q1, value=2.48, fact_accession="q1-10q",
                         release_accession="q1-8k", release_filing_date=date(2026, 1, 29),
                         release_url="https://www.sec.gov/Archives/ex99.htm",
                         stated_as="per share", evidence="x"))  # fmt: skip
    db.commit()
    assert q1_row()["eps_diluted"] is None
