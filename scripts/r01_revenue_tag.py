#!/usr/bin/env python
"""R-01 (mapping 1.6.1): put each company's stored revenue on its income-statement total line.

A company's revenue tag is the single total-labelled revenue line on its latest 10-K's income
statement (statement_tags.company_revenue_tag: NextEra's "OPERATING REVENUES", JPMorgan's "Total
net revenue"). The facts loader (fact_normalizer) now decides per filing and period: the filing's
own single income-statement total line when the statement data has the filing, else the company
tag unless it is more than 1% below another revenue tag there (a part, not the total). The rows
already stored are brought in line here: where a filing's figure today is another tag, the row
the loader now prefers takes its status (ok or partial) and it becomes ambiguous_mapping.
Nothing is deleted. --record keeps each changed row (id, prior status, new status):

  python scripts/r01_revenue_tag.py --record r.jsonl --dry-run
  python scripts/r01_revenue_tag.py --record r.jsonl
  python scripts/r01_revenue_tag.py --rollback r.jsonl

Then rebuild the marts (scripts/build_marts.py).
"""

from __future__ import annotations

import argparse
import json
import sys
import uuid
from collections import Counter

from _bootstrap import bootstrap
from sqlalchemy import select, update

from app.db.models import Company, FilingStatementTag, FinancialFact
from app.services.fact_normalizer import MAPPING_VERSION, not_above
from app.services.statement_tags import company_revenue_tag, is_total

OK = ("ok", "partial")


def plan(db, ciks: list[str] | None = None) -> list[tuple]:
    """(row shown today, row to show) pairs, by the loader's rule per filing and period: the
    filing's own single income-statement total line when the statement data has the filing;
    otherwise the company tag, unless it is more than 1% below another revenue tag there (a part,
    not the total; a bank's net revenue excepted)."""
    f = FinancialFact
    pairs = []
    for cik in ciks or list(db.scalars(select(Company.cik))):
        tag = company_revenue_tag(db, cik)
        if not tag:
            continue
        shown: dict[str, dict[str, str]] = {}
        for acc, t, label in db.execute(select(FilingStatementTag.accession_number,
                                               FilingStatementTag.tag, FilingStatementTag.label)
                                        .where(FilingStatementTag.cik == cik)):  # fmt: skip
            shown.setdefault(acc, {})[t] = label
        rows = list(db.scalars(select(f).where(f.cik == cik, f.metric == "revenue",
                                               f.derived.is_(False))))  # fmt: skip
        groups: dict[tuple, list] = {}
        for r in rows:
            if r.quality_status != "invalid_source_value":
                groups.setdefault((r.accession_number, r.period_start, r.period_end, r.unit),
                                  []).append(r)  # fmt: skip
        for (acc, *_), group in groups.items():
            now = [r for r in group if r.quality_status in OK]
            if len(now) != 1:
                continue
            by_tag = {r.source_tag: r for r in group}
            own = shown.get(acc)
            target = None
            if own:
                on = [t for t in by_tag if t in own and is_total(own[t])]
                target = on[0] if len(on) == 1 else None
            elif tag in by_tag and by_tag[tag].value is not None:
                mine = by_tag[tag].value
                if tag == "RevenuesNetOfInterestExpense" or all(
                    not_above(mine, r.value) for t, r in by_tag.items() if t != tag
                ):
                    target = tag
            if target and not by_tag[target].value and any(r.value for r in group):
                target = None  # a zero beside a nonzero tag is not the total (as the loader)
            if target and target != now[0].source_tag:
                pairs.append((now[0], by_tag[target]))
    return pairs


def swap(db, pairs: list[tuple], record) -> Counter:
    stats: Counter = Counter()
    for old, new in pairs:
        record.write(json.dumps({"id": str(old.id), "prior": old.quality_status,
                                 "now": "ambiguous_mapping"}) + "\n")  # fmt: skip
        record.write(json.dumps({"id": str(new.id), "prior": new.quality_status,
                                 "now": old.quality_status}) + "\n")  # fmt: skip
        new.quality_status, old.quality_status = old.quality_status, "ambiguous_mapping"
        new.mapping_version = old.mapping_version = MAPPING_VERSION
        stats["pairs"] += 1
        stats["companies:" + old.cik] += 0
    return stats


def rollback(db, path: str) -> int:
    with open(path) as fh:
        changes = [json.loads(line) for line in fh]
    for c in changes:
        db.execute(update(FinancialFact).where(FinancialFact.id == uuid.UUID(c["id"]))
                   .values(quality_status=c["prior"]))  # fmt: skip
    return len(changes)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--record", help="every changed row, for the rollback (JSON lines)")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--rollback", help="a record written by a run: undo it")
    ap.add_argument("--cik", action="append")
    args = ap.parse_args()
    _, Session = bootstrap()
    db = Session()
    if args.rollback:
        print(json.dumps({"restored": rollback(db, args.rollback)}))
        db.commit()
        return 0
    pairs = plan(db, args.cik)
    with open(args.record, "w") as record:
        stats = swap(db, pairs, record)
    db.flush()
    if args.dry_run:
        db.rollback()
    else:
        db.commit()
    companies = sum(1 for k in stats if k.startswith("companies:"))
    print(json.dumps({"pairs": stats["pairs"], "companies": companies,
                      "write": not args.dry_run}))  # fmt: skip
    db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
