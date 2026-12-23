"""scripts/leadership_withheld_tables.py refresh: exit code and --dry-run (QA F-101, PM 23 Dec)."""

from __future__ import annotations

import importlib.util
import json
import sys
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "leadership_withheld_tables.py"


def _script(monkeypatch):
    monkeypatch.syspath_prepend(str(SCRIPT.parent))
    spec = importlib.util.spec_from_file_location("lwt_script", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _Db:
    def __init__(self):
        self.done = []

    def commit(self):
        self.done.append("commit")

    def rollback(self):
        self.done.append("rollback")


@pytest.mark.parametrize("applied,code,done", [(True, 0, "commit"), (False, 3, "rollback")])
def test_a_refused_refresh_exits_non_zero(monkeypatch, capsys, applied, code, done):
    # QA F-101: a refusal ("applied": false, yesterday's rows kept) exited 0, so a chain went on
    mod = _script(monkeypatch)
    db = _Db()
    monkeypatch.setattr(mod, "bootstrap", lambda: (None, lambda: db))
    monkeypatch.setattr(mod.W, "refresh", lambda d, now: {"applied": applied, "refused": None})
    monkeypatch.setattr(sys, "argv", ["leadership_withheld_tables.py", "refresh"])
    assert mod.main() == code
    assert db.done == [done]
    assert json.loads(capsys.readouterr().out)["applied"] is applied


def _row(cik="0000000001"):
    from app.db.models import LeadershipWithheld

    return LeadershipWithheld(cik=cik, role="ceo", owner_cik="0000000002", reason="departure_filed",
                              after=date(2026, 1, 1), filing_date=date(2026, 2, 1),
                              accession_number="0000000001-26-000001", source_url="https://x",
                              built_at=datetime.now(UTC), builder_sha="t")  # fmt: skip


def test_the_dry_run_reports_and_persists_nothing(db, settings, monkeypatch, tmp_path):
    if not settings.database_url.startswith("postgresql"):
        pytest.skip("SET LOCAL and the fingerprint are PostgreSQL's (the gate runs this)")
    mod = _script(monkeypatch)
    db.add(_row("0000000009"))
    db.commit()

    def refresh(d, now):
        d.add(_row())
        d.flush()
        return {"applied": True, "refused": None}

    monkeypatch.setattr(mod.W, "refresh", refresh)
    out = tmp_path / "dry.json"
    assert mod.dry_run(settings.database_url, str(out)) == 0
    res = json.loads(out.read_text())
    assert res["identical"] and res["counts"]["added"] == 1 and res["counts"]["old"] == 1
    db.expire_all()
    from app.db.models import LeadershipWithheld

    assert [r.cik for r in db.query(LeadershipWithheld)] == ["0000000009"]  # nothing persisted

    def commits(d, now):
        d.add(_row())
        d.commit()

    monkeypatch.setattr(mod.W, "refresh", commits)
    with pytest.raises(RuntimeError, match="commit attempted"):
        mod.dry_run(settings.database_url, str(out))
    monkeypatch.setattr(mod.W, "refresh", lambda d, now: {"applied": False, "refused": "x"})
    assert mod.dry_run(settings.database_url, str(out)) == 3
    assert [r.cik for r in db.query(LeadershipWithheld)] == ["0000000009"]
