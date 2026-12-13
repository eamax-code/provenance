#!/usr/bin/env python
"""The 12(b) classes 10-K and 10-Q covers list (G-1g): dei:Security12bTitle, TradingSymbol and
SecurityExchangeName per class, into cover_securities.

  python scripts/load_cover_securities.py .sec_bulk/fsn     # every *_notes.zip in the folder

Reads the Financial Statement and Notes data sets already downloaded (no SEC reads). Loading a
data set again replaces its filings' rows; a filing in two data sets keeps the later one's.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from _bootstrap import bootstrap

from app.services import cover_securities


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("folder")
    args = ap.parse_args()
    _, Session = bootstrap()
    db = Session()
    for p in sorted(Path(args.folder).glob("*_notes.zip")):
        print(json.dumps({"file": p.name, **cover_securities.load(db, p)}), flush=True)
    db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
