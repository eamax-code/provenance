#!/usr/bin/env python
"""F-038 (PM, 23 Dec): load the leadership builder's tables.

    python scripts/leadership_withheld_tables.py texts DIR    # item 5.02 texts from fetched 8-Ks
    python scripts/leadership_withheld_tables.py seed         # the reviewed CSV into the table
    python scripts/leadership_withheld_tables.py refresh      # the nightly refresh, by hand
    python scripts/leadership_withheld_tables.py refresh --dry-run OUT.json   # nothing persists
    python scripts/leadership_withheld_tables.py threshold --share 0.10 --min 3   # alone
    python scripts/leadership_withheld_tables.py fetch [--cap 300]   # missing 5.02 texts, SEC

texts: every CIK_ACCESSION.html in DIR whose filing is an 8-K with item 5.02 gets its item 5.02 text
in leadership_8k_text (source "local-read"); existing rows stay. No SEC request is made.
seed: app/data/leadership_withheld.csv replaces the table's rows; the refresh counts new 8-Ks from
its data date (7 Dec 2026). threshold: the refresh's no-text refusal threshold, changed alone (the
rows untouched): a share of new 8-Ks without text, and the minimum count before it applies.
fetch (F-061): reads from SEC the item 5.02 text of each 8-K the builder would examine that no
source holds (one serial reader, --cap reads at most, stops on a 403); run once after go-live for
the days between the dump and go-live (runbook), and nightly inside the refresh.
refresh exits 0 only when the rows were applied; a refusal ("applied": false, rows kept) exits 3
(QA F-101, 23 Dec: a refusal exited 0, so a chain went on). refresh --dry-run OUT.json (PM, 23
Dec: the proven harness, made the documented command): one connection and one transaction (SET
LOCAL statement_timeout 45min, lock_timeout 30s), every Session.commit raises, any second
connection aborts the run; the refresh runs, its would-be rows are read inside the transaction,
then it is rolled back. The row count and an md5 of leadership_withheld and of the
leadership_withheld.* job_state rows, read before and after on fresh connections, must match.
OUT.json gets the counts, every added, dropped and changed slot, and every drop the refresh
would make with its explanation, the unexplained ones listed too (F-114). Exit 0: identical and the
refresh would apply; 3: it would refuse; 1: anything else (an exception, a mismatch).
"""

from __future__ import annotations

import argparse
import html
import json
import os
import re
import sys
from collections import Counter
from datetime import UTC, datetime

from _bootstrap import bootstrap
from sqlalchemy import select

from app.db.models import Filing, Leadership8kText
from app.services import leadership_withheld as W
from app.services.announcements import item_text


def load_texts(db, folder: str) -> dict:
    now, stats = datetime.now(UTC), {"files": 0, "added": 0, "not_502": 0, "no_item_text": 0}
    have = set(db.scalars(select(Leadership8kText.accession_number)))
    for name in sorted(os.listdir(folder)):
        m = re.fullmatch(r"(\d{10})_(\d{10}-\d{2}-\d{6})\.html", name)
        if not m:
            continue
        stats["files"] += 1
        cik, acc = m.groups()
        if acc in have:
            continue
        f = db.scalar(select(Filing).where(Filing.accession_number == acc))
        if f is None or f.form_type not in ("8-K", "8-K/A") or "5.02" not in (f.items or ""):
            stats["not_502"] += 1
            continue
        raw = open(os.path.join(folder, name), errors="ignore").read()
        raw = re.sub(r"(?is)<(script|style).*?</\1>", " ", raw)
        t = item_text(html.unescape(re.sub(r"<[^>]+>", " ", raw)), "5.02")
        if not t:
            stats["no_item_text"] += 1
            continue
        db.add(Leadership8kText(accession_number=acc, item="5.02", cik=cik, text=t,
                                source="local-read", fetched_at=now))  # fmt: skip
        have.add(acc)
        stats["added"] += 1
    db.commit()
    return stats


FINGERPRINT = (
    "select (select count(*) from leadership_withheld),"
    " (select md5(coalesce(string_agg(concat_ws('|', cik, role, owner_cik, reason, after,"
    "  filing_date, accession_number, source_url, built_at, builder_sha), ','"
    "  order by cik, role, owner_cik), ''))"
    "  from leadership_withheld),"
    " (select count(*) from job_state where name like 'leadership_withheld.%'),"
    " (select md5(coalesce(string_agg(name || '=' || value || '@' || updated_at::text, ','"
    "  order by name), ''))"
    "  from job_state where name like 'leadership_withheld.%')"
)


def dry_run(url: str, out_path: str) -> int:
    """The refresh inside one transaction that is always rolled back (see the module text)."""
    from sqlalchemy import create_engine, event, text
    from sqlalchemy.engine import Engine
    from sqlalchemy.orm import Session
    from sqlalchemy.pool import NullPool

    from app.db.models import Leadership8kText, LeadershipWithheld

    engine = create_engine(url, poolclass=NullPool)
    want = engine.url.database

    def fingerprint() -> list:
        with engine.connect() as c:
            assert c.execute(text("select current_database()")).scalar() == want
            return list(c.execute(text(FINGERPRINT)).one())

    before = fingerprint()
    with engine.connect() as c:
        old = {(r[0], r[1], r[2]): {"reason": r[3], "accession_number": r[4]}
               for r in c.execute(text("select cik, role, owner_cik, reason, accession_number "
                                       "from leadership_withheld"))}  # fmt: skip
        last_run = c.execute(text("select max(updated_at) from job_state where name = :n"),
                             {"n": W.REFRESHED}).scalar()  # fmt: skip
    opened: list[int] = []
    conn = engine.connect()

    def _count(*a):
        opened.append(1)

    event.listen(Engine, "connect", _count)  # any second connection from here on
    trans = conn.begin()

    def _no_commit(*a, **k):
        raise RuntimeError("dry run: commit attempted")

    real_commit = Session.commit
    try:
        assert conn.execute(text("select current_database()")).scalar() == want
        conn.execute(text("SET LOCAL statement_timeout = '45min'"))
        conn.execute(text("SET LOCAL lock_timeout = '30s'"))
        db = Session(bind=conn)
        Session.commit = _no_commit  # this session and any other made on the way
        out = W.refresh(db, datetime.now(UTC))
        new = {(r.cik, r.role, r.owner_cik): {"reason": r.reason,
                                              "accession_number": r.accession_number}
               for r in db.scalars(select(LeadershipWithheld))}  # fmt: skip
        texts_after = dict(db.execute(select(Leadership8kText.accession_number,
                                             Leadership8kText.fetched_at)).all())  # fmt: skip
    finally:
        Session.commit = real_commit
        trans.rollback()
        conn.close()
        event.remove(Engine, "connect", _count)
    assert not opened, f"a second connection was opened during the run ({len(opened)})"
    after = fingerprint()
    assert before == after, (before, after)
    added = sorted(set(new) - set(old))
    dropped = sorted(set(old) - set(new))
    changed = sorted(k for k in set(old) & set(new) if old[k]["reason"] != new[k]["reason"])
    stale_only = [k for k in added if new[k]["reason"] in ("departure_filed", "appointment_filed")
                  and last_run and texts_after.get(new[k]["accession_number"])
                  and texts_after[new[k]["accession_number"]] > last_run]  # fmt: skip
    explained = out.get("explained_drops", [])
    res = {"db": want, "before": before, "after": after, "identical": before == after,
           "refresh": out,  # every key, "unexplained" and "explained_drops" included (F-114)
           "unexplained": out.get("unexplained", []),
           "explained_drops_by_why": dict(Counter(d["why"] for d in explained)),
           "explained_roles_ended": [d for d in explained if d["why"] == "blank_roles_ended"],
           "last_refresh_state_at": str(last_run),
           "counts": {"old": len(old), "new": len(new), "added": len(added),
                      "dropped": len(dropped), "changed_reason": len(changed),
                      "stale_only": len(stale_only)},
           "added": [[*k, new[k]["reason"], new[k]["accession_number"]] for k in added],
           "dropped": [[*k, old[k]["reason"], old[k]["accession_number"]] for k in dropped],
           "changed_reason": [[*k, old[k]["reason"], new[k]["reason"]] for k in changed],
           "stale_only": [list(k) for k in stale_only]}  # fmt: skip
    with open(out_path, "w") as fh:
        json.dump(res, fh, indent=1, default=str)
    print(json.dumps({"dry_run": True, "identical": res["identical"], "counts": res["counts"],
                      "explained_drops": res["explained_drops_by_why"],
                      "unexplained": len(res["unexplained"]),
                      "applied": out.get("applied"), "refused": out.get("refused")},
                     default=str))  # fmt: skip
    return 0 if out.get("applied") else 3


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("action", choices=("texts", "seed", "refresh", "threshold", "fetch"))
    ap.add_argument("--cap", type=int, default=W.FETCH_CAP)
    ap.add_argument("folder", nargs="?")
    ap.add_argument("--share", type=float)
    ap.add_argument("--min", type=int)
    ap.add_argument("--dry-run", metavar="OUT_JSON", help="refresh only: roll back, report")
    args = ap.parse_args()
    if args.dry_run and args.action != "refresh":
        ap.error("--dry-run goes with refresh")
    settings, Session = bootstrap()
    if args.dry_run:
        return dry_run(settings.database_url, args.dry_run)
    db = Session()
    if args.action == "texts":
        print(json.dumps(load_texts(db, args.folder)))
    elif args.action == "seed":
        n = W.seed(db, datetime.now(UTC))
        db.commit()
        print(json.dumps({"seeded": n, "data_through": W.SEED_DATA_DATE}))
    elif args.action == "fetch":
        from app.services.sec_client import SecClient

        sec = SecClient(settings)
        try:
            print(json.dumps(W.fetch_missing_texts(db, sec, datetime.now(UTC).date(), args.cap)))
        finally:
            sec.close()
    elif args.action == "threshold":
        th = W.set_threshold(db, datetime.now(UTC), args.share, args.min)
        db.commit()
        print(json.dumps({"threshold": th}))
    else:
        out = W.refresh(db, datetime.now(UTC))
        db.commit() if out["applied"] else db.rollback()
        print(json.dumps(out))
        if not out["applied"]:
            return 3  # QA F-101: a refusal keeps yesterday's rows and must stop a chain
    return 0


if __name__ == "__main__":
    sys.exit(main())
