#!/usr/bin/env python
"""Null the contact fields (addresses, phone, websites) of individual filers already stored
(PM, 11 Dec; app/services/personal.py). Ingestion stopped storing them; this clears the rows
ingested before that.

  python scripts/withhold_individual_contacts.py              # dry run: the rows, CIK and name
  python scripts/withhold_individual_contacts.py --write      # null the fields of those rows
  python scripts/withhold_individual_contacts.py --record OUT # the dry run's list to a file

The list holds CIKs and names only, never an address. The rule is personal.individual_company
(F-015, 22 Dec: default deny): contact fields stay only for a filer positively known to be an
organisation (entity type operating or investment, an SIC code, or a filing only an entity
makes). The rollback is the nightly dump taken before the write (the restore command is in the
commit)."""

from __future__ import annotations

import argparse
import json
import sys

from _bootstrap import bootstrap
from sqlalchemy import func, or_, select, update

from app.db.models import Company
from app.services.personal import ORG_TYPES, PERSONAL_FIELDS, individual_company


def rows(db) -> list[Company]:
    candidates = db.scalars(select(Company).where(
        or_(Company.entity_type.is_(None), func.lower(Company.entity_type).not_in(ORG_TYPES)),
        or_(Company.sic_code.is_(None), Company.sic_code == "")).order_by(Company.cik))  # fmt: skip
    return [c for c in candidates if individual_company(db, c)]


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--record", metavar="OUT")
    args = ap.parse_args()
    _, Session = bootstrap()
    db = Session()
    try:
        found = rows(db)
        held = {f: sum(1 for c in found if getattr(c, f)) for f in PERSONAL_FIELDS}
        summary = {"rows": len(found), "with_value": held, "write": bool(args.write)}
        if args.record:
            with open(args.record, "w") as fh:
                json.dump({**summary, "list": [{"cik": c.cik, "name": c.legal_name}
                                               for c in found]}, fh, indent=1)  # fmt: skip
        if args.write and found:
            db.execute(update(Company).where(Company.cik.in_([c.cik for c in found]))
                       .values(**dict.fromkeys(PERSONAL_FIELDS)))  # fmt: skip
            db.commit()
            left = sum(1 for c in rows(db) if any(getattr(c, f) for f in PERSONAL_FIELDS))
            summary["left_with_a_value"] = left
        print(json.dumps(summary))
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
