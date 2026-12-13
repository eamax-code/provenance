"""AV-11: write the generated parts of site/llms.txt and the whole of site/llms-full.txt from the
route table (app/services/llms_txt.py). --check exits 1 when either file is out of date.

    .venv/bin/python scripts/gen_llms.py [--check]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))
from _generated import Writer, add_args  # noqa: E402  (scripts/ is on the path)


def build() -> tuple[str, str]:
    from app.api.routes_mcp import TOOLS
    from app.core.config import Settings
    from app.main import create_app
    from app.services import llms_txt

    # the default settings (flags as shipped), a throwaway database: no data is read
    spec = create_app(Settings(database_url="sqlite://")).openapi()
    llms = llms_txt.render_llms((ROOT / "site" / "llms.txt").read_text(), spec, TOOLS)
    return llms, llms_txt.full(spec)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true", help="exit 1 when a file is out of date")
    add_args(ap)
    args = ap.parse_args()
    llms, full = build()
    targets = {ROOT / "site" / "llms.txt": llms, ROOT / "site" / "llms-full.txt": full}
    stale = [p for p, text in targets.items() if not p.exists() or p.read_text() != text]
    if args.check:
        for p in stale:
            print(f"out of date: {p.relative_to(ROOT)} (run scripts/gen_llms.py)")
        return 1 if stale else 0
    for p in Writer.from_args(ROOT, args).write_all({p: targets[p] for p in stale}):
        print(f"wrote {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
