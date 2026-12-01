#!/usr/bin/env python
"""D-08: re-credit combined filings' facts to their default entity, and soft-retract the copies
held by co-registrants.

A combined 10-K or 10-Q is one filing under several CIKs; its company facts are the default
entity's (the cover's undimensioned dei:EntityCentralIndexKey), but the SEC's company facts can
list it under a co-registrant (NextEra's 2026 10-Qs under Florida Power & Light). For each such
filing (default entities read by the dry run into --entities, JSON lines):

  1. store filing_entities (default_cik when it is a filer or a company we cover);
  2. facts held by another CIK and missing under the default entity are inserted under the default
     entity through the normal loader path (upsert_facts);
  3. every row held by another CIK gets quality_status "misattributed" (never deleted).

financial_facts and dividend_facts alike. --record keeps every changed row (id, table, holder,
default entity, prior quality_status; inserted rows by id) for the rollback:

  python scripts/d08_recredit_combined.py --entities e.jsonl --record r.jsonl --dry-run
  python scripts/d08_recredit_combined.py --entities e.jsonl --record r.jsonl
  python scripts/d08_recredit_combined.py --rollback r.jsonl     # restore statuses, remove inserts

Then rebuild the marts (scripts/build_marts.py).
"""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from collections import Counter
from datetime import UTC, datetime

from _bootstrap import bootstrap
from sqlalchemy import delete, select, update

from app.api.routes_companies import _row_to_normalized
from app.db.models import Company, DividendFact, FilingEntity, FinancialFact
from app.db.retraction import MISATTRIBUTED
from app.services.ingestion import _upsert_facts

TABLES = {"financial_facts": FinancialFact, "dividend_facts": DividendFact}


def _endpoint(r) -> str:
    if r.metric == "shares_outstanding":
        return "shares"
    return "balances" if r.period_type == "instant" else "flows"


def _rows_by_accession(db, model, accessions: list[str]) -> dict[str, list]:
    """Every row of the accessions (misattributed ones too), in a few large queries: the
    accession number is not indexed, so one scan per thousand filings, not one per filing."""
    out: dict[str, list] = {}
    for i in range(0, len(accessions), 1000):
        q = (select(model).where(model.accession_number.in_(accessions[i:i + 1000]))
             .execution_options(include_misattributed=True))  # fmt: skip
        for r in db.scalars(q):
            out.setdefault(r.accession_number, []).append(r)
    return out


def recredit(db, entities: list[dict], record, now, store_entities: bool = True) -> Counter:
    covered = set(db.scalars(select(Company.cik)))
    stats: Counter = Counter()
    default: dict[str, str] = {}
    for e in entities:
        acc, read_cik = e["accession"], e["default"]
        ok = read_cik if read_cik and (read_cik in e["filers"] or read_cik in covered) else None
        if store_entities:  # the dry run runs before migration d0f2a4b6c8e1 is applied
            db.merge(FilingEntity(accession_number=acc, default_cik=ok, read_cik=read_cik,
                                  read_at=now))  # fmt: skip
        stats["filing_entities"] += 1
        if not ok:
            stats["no_default"] += 1
            continue
        default[acc] = ok
        if ok not in e["filers"]:
            stats["default_covered_not_listed_filer"] += 1
    for table, model in TABLES.items():
        by_acc = _rows_by_accession(db, model, sorted(default))
        for acc, rows in sorted(by_acc.items()):
            ok = default[acc]
            held = [r for r in rows if r.cik != ok and r.quality_status != MISATTRIBUTED]
            if not held:
                continue
            stats[f"{table}_filings"] += 1
            if any(r.cik == ok for r in rows):
                stats[f"{table}_partial_splits"] += 1
            keys = {r.observation_key for r in held}
            q = (select(model.observation_key).where(model.cik == ok,
                                                     model.observation_key.in_(keys))
                 .execution_options(include_misattributed=True))  # fmt: skip
            had = set(db.scalars(q))
            _upsert_facts(db, ok, [_row_to_normalized(r) for r in held], now, model)
            db.flush()
            q = (select(model.id, model.observation_key)
                 .where(model.cik == ok, model.observation_key.in_(keys - had))
                 .execution_options(include_misattributed=True))  # fmt: skip
            for rid, _key in db.execute(q):
                stats[f"{table}_moved"] += 1
                record.write(json.dumps({"op": "inserted", "table": table, "id": str(rid),
                                         "cik": ok, "accession": acc}) + "\n")  # fmt: skip
            for r in held:
                stats[f"{table}_retracted"] += 1
                if table == "financial_facts":
                    stats[f"retracted_{_endpoint(r)}"] += 1
                record.write(json.dumps({"op": "retracted", "table": table, "id": str(r.id),
                                         "holder": r.cik, "default": ok, "accession": acc,
                                         "prior": r.quality_status}) + "\n")  # fmt: skip
                r.quality_status = MISATTRIBUTED
            db.flush()
    return stats


def rollback(db, path: str) -> Counter:
    stats: Counter = Counter()
    with open(path) as f:
        changes = [json.loads(line) for line in f]
    for r in changes:
        model = TABLES[r["table"]]
        rid = uuid.UUID(r["id"])
        if r["op"] == "retracted":
            db.execute(update(model).where(model.id == rid)
                       .values(quality_status=r["prior"])
                       .execution_options(include_misattributed=True))  # fmt: skip
            stats["restored"] += 1
        elif r["op"] == "inserted":
            db.execute(delete(model).where(model.id == rid))
            stats["removed"] += 1
    return stats


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--entities", help="dry-run default entities (JSON lines)")
    ap.add_argument("--record", help="every changed row, for the rollback (JSON lines)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--rollback", help="a record written by a run: undo it")
    args = ap.parse_args()
    _, Session = bootstrap()
    db = Session()
    if args.rollback:
        stats = rollback(db, args.rollback)
        db.commit()
        print(json.dumps(stats, indent=1))
        return 0
    with open(args.entities) as f:
        entities = [json.loads(line) for line in f]
    with open(args.record, "w") as record:
        stats = recredit(db, entities, record, datetime.now(UTC), not args.dry_run)
    if args.dry_run:
        db.rollback()
    else:
        db.commit()
    print(json.dumps({k: v for k, v in stats.items() if not k.startswith("holders:")}
                     | {"holder_sets": sum(1 for k in stats if k.startswith("holders:")),
                        "write": not args.dry_run}, indent=1))  # fmt: skip
    db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
