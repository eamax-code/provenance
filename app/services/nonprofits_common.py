"""NP-1/NP-2: what the IRS and CRA nonprofit loaders share (expert_nonprofits_us_ca.md §7.4).

Downloads go to a cache directory outside git, one file at a time, with a descriptive
User-Agent (no contact details), only from the official government hosts, and stop on 403 or
429. Each file's name, size, release and SHA-256 go into manifest.json in the cache directory.

Bulk-file URLs live only here and in the two loader modules: they are never stored in a table,
so they can never reach a response. What is stored is a citation (source name and release) and
the cached file name.
"""

from __future__ import annotations

import hashlib
import json
import random
import time
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from sqlalchemy.orm import Session

USER_AGENT = "Provenance-data-loader/0.1"
# open.canada.ca serves its resource downloads through a redirect to its own blob storage
ALLOWED_HOSTS = {
    "www.irs.gov",
    "apps.irs.gov",
    "open.canada.ca",
    "opencanada.blob.core.windows.net",
}
MANIFEST = "manifest.json"
MONTHS = (
    "January February March April May June July August September October November December"
).split()


class DownloadStopped(RuntimeError):
    """The host answered 403 or 429 (or a redirect left the allowed hosts): stop the run."""


def month_label(d: date) -> str:
    """2026-11-09 -> 'November 2026' (a citation's release month)."""
    return f"{MONTHS[d.month - 1]} {d.year}"


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for block in iter(lambda: fh.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def read_manifest(folder: Path) -> dict:
    p = folder / MANIFEST
    return json.loads(p.read_text()) if p.exists() else {"files": {}}


def write_manifest(folder: Path, manifest: dict) -> None:
    p = folder / MANIFEST
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(manifest, indent=1, sort_keys=True))
    tmp.replace(p)


def _check_host(url: str) -> None:
    host = urlsplit(url).hostname or ""
    if urlsplit(url).scheme != "https" or host not in ALLOWED_HOSTS:
        raise DownloadStopped(f"refusing a non-official host: {host}")


def make_client() -> httpx.Client:
    return httpx.Client(
        headers={"User-Agent": USER_AGENT},
        timeout=httpx.Timeout(60.0, read=300.0),
        follow_redirects=False,
    )


def download(
    client: httpx.Client,
    url: str,
    folder: Path,
    rel_name: str,
    *,
    source: str,
    release: str | None = None,
    pause: float = 1.0,
) -> dict:
    """Fetch url into folder/rel_name unless the cached copy has the same Last-Modified
    (conditional GET). Returns the manifest entry: name, size, last_modified, release, sha256.
    Raises DownloadStopped on 403/429."""
    folder.mkdir(parents=True, exist_ok=True)
    manifest = read_manifest(folder)
    entry = manifest["files"].get(rel_name)
    dest = folder / rel_name
    dest.parent.mkdir(parents=True, exist_ok=True)
    headers = {}
    if entry and dest.exists() and entry.get("last_modified_http"):
        headers["If-Modified-Since"] = entry["last_modified_http"]
    target = url
    for _ in range(5):  # follow redirects by hand so every hop is checked
        _check_host(target)
        with client.stream("GET", target, headers=headers) as r:
            if r.status_code in (301, 302, 303, 307, 308):
                target = r.headers["location"]
                continue
            if r.status_code in (403, 429):
                raise DownloadStopped(f"HTTP {r.status_code} from {urlsplit(target).hostname}")
            if r.status_code == 304 and entry:
                return entry
            r.raise_for_status()
            lm_http = r.headers.get("last-modified")
            tmp = dest.with_name(dest.name + ".part")
            with tmp.open("wb") as fh:
                for chunk in r.iter_bytes(1 << 20):
                    fh.write(chunk)
            tmp.replace(dest)
            break
    else:
        raise DownloadStopped("too many redirects")
    lm = parsedate_to_datetime(lm_http).astimezone(UTC) if lm_http else None
    entry = {
        "name": rel_name,
        "source": source,
        "size_bytes": dest.stat().st_size,
        "last_modified": lm.isoformat() if lm else None,
        "last_modified_http": lm_http,
        "release": release or (month_label(lm.date()) if lm else None),
        "downloaded_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "sha256": sha256_of(dest),
    }
    manifest = read_manifest(folder)  # re-read: one writer, but keep other entries current
    manifest["files"][rel_name] = entry
    write_manifest(folder, manifest)
    time.sleep(pause)
    return entry


# --- parsing --------------------------------------------------------------------------------


def text(s: str | None) -> str | None:
    """A field as filed, trimmed; blank is None (missing stays null)."""
    s = (s or "").strip()
    return s or None


def num(s: str | None) -> Decimal | None:
    s = (s or "").strip().replace(",", "")
    if not s:
        return None
    try:
        return Decimal(s)
    except InvalidOperation:
        return None


def integer(s: str | None) -> int | None:
    n = num(s)
    return int(n) if n is not None and n == n.to_integral_value() else None


def day(s: str | None, *formats: str) -> date | None:
    s = (s or "").strip()
    for f in formats:
        try:
            return datetime.strptime(s, f).date()
        except ValueError:
            continue
    return None


def yes_no(s: str | None) -> bool | None:
    s = (s or "").strip().upper()
    return True if s in ("Y", "T", "1") else False if s in ("N", "F", "0") else None


def row_hash(values) -> str:
    return hashlib.sha256("\x1f".join(v or "" for v in values).encode()).hexdigest()


def dumps(obj) -> str | None:
    return json.dumps(obj, sort_keys=True, default=str) if obj else None


class Sampler:
    """A seeded reservoir of n items (a random sample of a stream of unknown length)."""

    def __init__(self, n: int = 30, seed: int = 20261206) -> None:
        self.n, self.rng, self.seen, self.items = n, random.Random(seed), 0, []

    def add(self, item) -> None:
        self.seen += 1
        if len(self.items) < self.n:
            self.items.append(item)
        else:
            j = self.rng.randrange(self.seen)
            if j < self.n:
                self.items[j] = item


# --- writing --------------------------------------------------------------------------------


def upsert(db: Session, model, rows: list[dict], key: list[str], update=None) -> None:
    """INSERT .. ON CONFLICT (key) DO UPDATE on PostgreSQL and SQLite. update(excluded, table)
    returns the SET mapping; by default every non-key column except first_detected_at."""
    if not rows:
        return
    # one statement may not touch a row twice (PostgreSQL): the last row for a key wins
    rows = list({tuple(r[k] for k in key): r for r in rows}.values())
    if db.get_bind().dialect.name == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.dialects.sqlite import insert
    table = model.__table__
    stmt = insert(table)
    if update is None:
        cols = [c for c in rows[0] if c not in key and c != "first_detected_at"]
        set_ = {c: stmt.excluded[c] for c in cols}
    else:
        set_ = update(stmt.excluded, table.c)
    stmt = stmt.on_conflict_do_update(index_elements=key, set_=set_)
    db.execute(stmt, rows)


def record_file(
    db: Session,
    cache: Path,
    name: str,
    source: str,
    release: str,
    citation: str,
    attribution: str,
    stats: dict,
) -> None:
    from app.db.models import NonprofitSourceFile

    entry = read_manifest(cache)["files"].get(name, {})
    path = cache / name
    lm = entry.get("last_modified")
    db.merge(
        NonprofitSourceFile(
            name=name,
            source=source,
            release=release,
            citation=citation,
            attribution=attribution,
            published=datetime.fromisoformat(lm).date() if lm else None,
            sha256=entry.get("sha256") or sha256_of(path),
            size_bytes=path.stat().st_size,
            rows_read=stats.get("rows_read", 0),
            rows_loaded=stats.get("rows_loaded", 0),
            rows_rejected=stats.get("rows_rejected", 0),
            loaded_at=datetime.now(UTC),
        )
    )


def release_of(cache: Path, name: str) -> tuple[str, date | None]:
    """(release label, publication date) of a cached file, from the manifest."""
    entry = read_manifest(cache)["files"].get(name, {})
    lm = entry.get("last_modified")
    published = datetime.fromisoformat(lm).date() if lm else None
    rel = entry.get("release") or (month_label(published) if published else "release unknown")
    return rel, published
