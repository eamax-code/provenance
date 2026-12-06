"""S-05b: a write of the fiscal-year offsets resets them all, so it first records every current
offset; the rollback puts exactly those back (a company set by the write returns to null)."""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

from app.db.models import Company

sys.path.insert(0, str(Path(__file__).parents[2] / "scripts"))
import set_fiscal_year_offsets as S  # noqa: E402

NOW = datetime.now(UTC)


def _company(db, cik: str, off: int | None) -> None:
    db.add(Company(cik=cik, legal_name=f"C{cik}", source_url="https://www.sec.gov/",
                   first_detected_at=NOW, last_processed_at=NOW, quality_status="ok",
                   fiscal_year_offset=off))  # fmt: skip


def _offsets(db) -> dict:
    return {c.cik: c.fiscal_year_offset for c in db.query(Company).order_by(Company.cik)}


def test_the_rollback_restores_exactly_the_offsets_before_a_write(db, tmp_path):
    for cik, off in (("0000000001", -1), ("0000000002", 0), ("0000000003", None)):
        _company(db, cik, off)
    db.commit()
    before = _offsets(db)
    record = tmp_path / "before.json"
    record.write_text(json.dumps(S.snapshot(db)))
    assert json.loads(record.read_text()) == {"0000000001": -1, "0000000002": 0}
    # a write: one offset changed, one dropped, one newly set
    db.query(Company).filter(Company.cik == "0000000001").update({"fiscal_year_offset": 0})
    db.query(Company).filter(Company.cik == "0000000002").update({"fiscal_year_offset": None})
    db.query(Company).filter(Company.cik == "0000000003").update({"fiscal_year_offset": -1})
    db.commit()
    assert S.restore(db, json.loads(record.read_text())) == 2
    db.commit()
    assert _offsets(db) == before
