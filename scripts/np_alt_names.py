#!/usr/bin/env python
"""NP-5c: fuller names for US organizations whose IRS master-file name is cut short, from the
Pub 78 and Form 990-N files of the same EIN, stored in nonprofits.alt_names as each source names
them. Rerun after the IRS files are reloaded.

A master-file name is cut when it is at the field's length (70) or ends in a connector word
("OF", "AND", "FOR", "IN", "&", ...; not "THE", which the master file puts last by custom). A
source name is fuller when, punctuation and case aside, it starts with the cut name (less its
last word when the name is at the length) and is longer.

  python scripts/np_alt_names.py --dry-run --out sample.jsonl   # list, write nothing
  python scripts/np_alt_names.py --record report.json           # write
"""

from __future__ import annotations

import argparse
import io
import json
import random
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

BMF_NAME_LEN = 70
CONNECTORS = {"of", "and", "for", "in", "at", "on", "to", "&", "de", "du", "des", "la", "le",
              "et", "a", "an", "by", "with"}  # fmt: skip


def cut(name: str) -> bool:
    words = name.split()
    return bool(words) and (len(name) >= BMF_NAME_LEN - 1 or words[-1].lower() in CONNECTORS)


def plain(name: str) -> str:
    from app.services.nonprofit_search import fold

    return " ".join(w for w in fold(name.replace("&amp;", "&")).replace("&", " & ").split())


def fuller(bmf: str, alt: str) -> bool:
    b, a = plain(bmf), plain(alt)
    stem = b if len(bmf) < BMF_NAME_LEN - 1 else " ".join(b.split()[:-1])
    return len(a) > len(b) + 2 and a.startswith(stem)


def source_names(cache: Path) -> dict[str, dict[str, str]]:
    """{source: {EIN: name}}: Pub 78's name, and the latest tax year's 990-N legal name."""
    out: dict[str, dict[str, str]] = {"irs_pub78": {}, "irs_990n": {}}
    with zipfile.ZipFile(cache / "irs" / "data-download-pub78.zip") as z:
        for line in io.TextIOWrapper(z.open(z.namelist()[0]), encoding="utf-8", errors="replace"):
            p = line.rstrip("\r\n").split("|")
            if len(p) > 1 and p[1].strip():
                out["irs_pub78"][p[0]] = p[1].strip()
    latest: dict[str, str] = {}
    with zipfile.ZipFile(cache / "irs" / "data-download-epostcard.zip") as z:
        for line in io.TextIOWrapper(z.open(z.namelist()[0]), encoding="utf-8", errors="replace"):
            p = line.rstrip("\r\n").split("|")
            if len(p) > 2 and p[2].strip() and p[1] >= latest.get(p[0], ""):
                latest[p[0]] = p[1]
                out["irs_990n"][p[0]] = p[2].strip()
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--cache-dir", required=True)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--out", help="the seeded random sample (JSONL), for the hand-check")
    ap.add_argument("--record", help="counts and every change (JSON)")
    args = ap.parse_args()
    from sqlalchemy import select

    from app.db.models import Nonprofit

    sys.path.insert(0, str(ROOT / "scripts"))
    from _bootstrap import bootstrap

    _settings, Session = bootstrap()
    db = Session()
    names = source_names(Path(args.cache_dir))
    changes = []
    rows = db.execute(select(Nonprofit.np_key, Nonprofit.ein, Nonprofit.legal_name,
                             Nonprofit.alt_names)
                      .where(Nonprofit.country == "US",
                             Nonprofit.bmf_citation.is_not(None))).all()  # fmt: skip
    for key, ein, legal, old in rows:
        if not cut(legal):
            continue
        alts = []
        for source, d in names.items():
            alt = d.get(ein)
            if alt and fuller(legal, alt) and plain(alt) not in {plain(a["name"]) for a in alts}:
                alts.append({"name": alt, "source": source})
        new = json.dumps(alts, ensure_ascii=False) if alts else None
        if new != old:
            changes.append({"np_key": key, "legal_name": legal, "alt_names": alts})
    report = {"organizations_checked": len(rows), "cut_names": sum(1 for r in rows if cut(r[2])),
              "with_fuller_names": len(changes), "write": not args.dry_run}  # fmt: skip
    if args.out:
        sample = random.Random(20261207).sample(changes, min(30, len(changes)))
        Path(args.out).write_text("".join(json.dumps(c, ensure_ascii=False) + "\n"
                                          for c in sample))  # fmt: skip
    if not args.dry_run:
        for c in changes:
            db.query(Nonprofit).filter(Nonprofit.np_key == c["np_key"]).update(
                {"alt_names": json.dumps(c["alt_names"], ensure_ascii=False) or None})
        db.commit()
    if args.record:
        Path(args.record).write_text(json.dumps({**report, "changes": changes}, indent=1,
                                                ensure_ascii=False))  # fmt: skip
    print(json.dumps(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
