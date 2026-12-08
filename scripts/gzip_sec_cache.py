#!/usr/bin/env python
"""Convert the SEC cache's plain entries (<sha256>.json, written before 8 Dec 2026) to gzipped
<sha256>.json.gz, which SecClient reads first. Nothing is lost; no SEC request is made.

  python scripts/gzip_sec_cache.py --report before.json      # count only, change nothing
  python scripts/gzip_sec_cache.py --convert --report after.json

Each file: gzip to a temporary name, fsync, decompress and compare its sha256 with the
original, rename into place, then delete the original. A mismatch keeps the original and is
listed. An entry the client has already rewritten as .json.gz keeps the newer gzip; the plain
copy is deleted once that gzip reads. Resumable (only plain entries are left to do); runs at low
priority and stops cleanly below 5 GB of free disk.
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import os
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

MIN_FREE_BYTES = 5 * 1024**3
CHECK_EVERY = 500


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def tally(cache: Path) -> dict:
    out = {"plain_files": 0, "plain_bytes": 0, "gzip_files": 0, "gzip_bytes": 0}
    with os.scandir(cache) as it:
        for e in it:
            if e.name.endswith(".json"):
                out["plain_files"] += 1
                out["plain_bytes"] += e.stat().st_size
            elif e.name.endswith(".json.gz"):
                out["gzip_files"] += 1
                out["gzip_bytes"] += e.stat().st_size
    return out


def convert_one(src: Path) -> str:
    """'converted', 'kept_newer_gzip', or 'mismatch'."""
    dest = src.with_name(src.name + ".gz")
    if dest.exists():  # the client rewrote this entry since: its gzip is the newer one
        with gzip.open(dest, "rb") as fh:
            json.loads(fh.read())  # raises if it does not read: the plain copy then stays
        src.unlink()
        return "kept_newer_gzip"
    raw = src.read_bytes()
    tmp = src.with_name(src.name + ".gz.conv")
    with open(tmp, "wb") as fh:
        with gzip.GzipFile(fileobj=fh, mode="wb", mtime=0) as gz:
            gz.write(raw)
        fh.flush()
        os.fsync(fh.fileno())
    with gzip.open(tmp, "rb") as fh:
        back = fh.read()
    if _sha(back) != _sha(raw):
        tmp.unlink()
        return "mismatch"
    if dest.exists():  # written by the client while this one was converting: keep the newer
        tmp.unlink()
    else:
        tmp.replace(dest)
    src.unlink()
    return "converted"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--convert", action="store_true")
    ap.add_argument("--report", default=None)
    ap.add_argument("--cache-dir", default=None)
    args = ap.parse_args()
    from app.core.config import get_settings

    cache = Path(args.cache_dir or get_settings().sec_cache_dir)
    if not cache.is_absolute():
        cache = ROOT / cache
    report: dict = {"cache": str(cache), "before": tally(cache),
                    "df_free_before": shutil.disk_usage(cache).free}  # fmt: skip
    if args.convert:
        os.nice(10)
        for leftover in cache.glob("*.json.gz.conv"):  # an interrupted earlier run
            leftover.unlink()
        counts = {"converted": 0, "kept_newer_gzip": 0, "mismatch": 0, "unreadable": 0}
        mismatches: list[str] = []
        t0, n = time.time(), 0
        stopped = None
        with os.scandir(cache) as it:
            names = [e.name for e in it if e.name.endswith(".json")]
        for name in names:
            if n % CHECK_EVERY == 0 and shutil.disk_usage(cache).free < MIN_FREE_BYTES:
                stopped = "low_disk"
                break
            src = cache / name
            if not src.exists():
                continue
            try:
                result = convert_one(src)
            except (OSError, ValueError, EOFError) as exc:
                counts["unreadable"] += 1
                mismatches.append(f"{name}: {type(exc).__name__}")
                continue
            counts[result] += 1
            if result == "mismatch":
                mismatches.append(name)
            n += 1
            if n % 20000 == 0:
                print(json.dumps({"done": n, "of": len(names), "s": round(time.time() - t0)}),
                      flush=True)  # fmt: skip
        report |= {"counts": counts, "mismatches": mismatches[:200], "stopped": stopped,
                   "seconds": round(time.time() - t0)}  # fmt: skip
        report["after"] = tally(cache)
        report["df_free_after"] = shutil.disk_usage(cache).free
    if args.report:
        Path(args.report).write_text(json.dumps(report, indent=1))
    print(json.dumps({k: v for k, v in report.items() if k != "mismatches"}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
