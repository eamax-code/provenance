"""AV-14: the shared reader pass reads each 8-K's press release once and keeps only the row
fields (docs/contracts/announcements.md)."""

from __future__ import annotations

import json
import sys
import uuid
from datetime import date
from pathlib import Path
from types import SimpleNamespace

from app.db.models import Announcement, Filing, utcnow
from app.services import announcements as A
from tests.integration.test_public_live import _company

ROOT = Path(__file__).resolve().parents[2]
INDEX = """<table><tr><td>1</td><td><a href="/Archives/edgar/data/1/000000000126000001/f8k.htm">
f8k.htm</a></td><td>8-K</td></tr><tr><td>2</td><td><a
href="/Archives/edgar/data/1/000000000126000001/ex991.htm">ex991.htm</a></td><td>EX-99.1</td></tr>
</table>"""
EXHIBIT = """<html><body><p>Exhibit 99.1</p>
<p style="text-align: center"><b>Acme Corp Reports Third Quarter 2026 Results</b></p>
<p>DALLAS, November 4, 2026 - Acme Corp (NYSE: ACME) today reported results for the quarter.</p>
<p>The Board of Directors declared a quarterly cash dividend of $0.25 per share, payable on
December 15, 2026 to stockholders of record on December 1, 2026.</p></body></html>"""
BODY = """<html><body><p>Item 5.02 Departure of Directors or Certain Officers.</p><p>On November
3, 2026, Jane Example informed the Board that she will retire as Chief Financial Officer.</p>
<p>Item 9.01 Financial Statements and Exhibits.</p></body></html>"""


class Fake:
    def __init__(self, docs):
        self.docs, self.calls = docs, []

    def get_text(self, url, store=True):
        self.calls.append((url, store))
        return SimpleNamespace(data=self.docs[url])


def _filing(acc, items, primary="f8k.htm"):
    return Filing(id=uuid.uuid4(), cik="0000000001", accession_number=acc, form_type="8-K",
                  filing_date=date(2026, 11, 4), items=items, primary_document=primary,
                  first_detected_at=utcnow(), quality_status="ok",
                  source_url=f"https://www.sec.gov/Archives/edgar/data/1/{acc.replace('-', '')}/"
                             f"{acc}-index.htm")  # fmt: skip


def test_a_press_release_gives_its_heading_excerpt_and_dividend_and_is_not_kept():
    f = _filing("0000000001-26-000001", "2.02,9.01")
    ex = "https://www.sec.gov/Archives/edgar/data/1/000000000126000001/ex991.htm"
    fake = Fake({f.source_url: INDEX, ex: EXHIBIT})
    rec = A.read_filing(fake, f)
    assert (rec["title"], rec["title_basis"]) == (
        "Acme Corp Reports Third Quarter 2026 Results",
        "exhibit_heading",
    )
    assert rec["excerpt"].startswith("DALLAS, November 4, 2026 - Acme Corp")
    assert (rec["document_type"], rec["document_url"]) == ("EX-99.1", ex)
    assert rec["html_heading"] == "Acme Corp Reports Third Quarter 2026 Results"
    assert [(e["amount"], e["record_date"]) for e in rec["dividend_events"]] == [
        (0.25, "2026-12-01")
    ]
    assert (ex, False) in fake.calls  # the exhibit is read, never written to the cache
    assert not {"sentiment", "score", "summary", "importance"} & set(rec)


def test_without_an_exhibit_the_item_label_and_the_items_own_words():
    f = _filing("0000000001-26-000002", "5.02,9.01")
    body = "https://www.sec.gov/Archives/edgar/data/1/000000000126000002/f8k.htm"
    rec = A.read_filing(Fake({f.source_url: "<table></table>", body: BODY}), f)
    assert rec["title_basis"] == "item_label"
    assert rec["title"].startswith("Departure or Appointment of Directors")
    assert rec["document_type"] == "8-K" and rec["html_heading"] is None
    assert rec["excerpt"].startswith("Departure of Directors or Certain Officers. On November 3,")


def test_the_pass_record_loads_once_into_announcements(db, tmp_path, monkeypatch):
    sys.path.insert(0, str(ROOT / "scripts"))
    import read_8k_exhibits as R

    _company(db, "0000000001", "Acme Corp")
    db.commit()
    f = _filing("0000000001-26-000001", "2.02,9.01")
    ex = "https://www.sec.gov/Archives/edgar/data/1/000000000126000001/ex991.htm"
    rec = A.read_filing(Fake({f.source_url: INDEX, ex: EXHIBIT}), f)
    record = tmp_path / "pass.jsonl"
    record.write_text(json.dumps(rec) + "\n" + json.dumps(
        {"accession_number": "0000000001-26-000009", "failed": "404"}) + "\n")  # fmt: skip
    args = SimpleNamespace(write=str(record))
    assert R.write(args, db)["written"] == 1
    assert R.write(args, db)["written"] == 0  # a second load writes nothing again
    row = db.get(Announcement, "0000000001-26-000001")
    assert row.title_basis == "exhibit_heading" and row.filed_date == date(2026, 11, 4)
