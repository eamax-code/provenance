"""NP-1: IRS exempt-organization identity and status files (expert_nonprofits_us_ca.md §3.1).

Four monthly bulk files, read straight from the cache (the ZIPs are never unzipped to disk):
- EO Business Master File (eo1-eo4.csv, every state): identity, codes, ruling, NTEE, and the
  BMF amounts, kept only with their label "IRS master file summary, tax period YYYYMM".
  Never stored: ICO (the in-care-of person), and a STREET that holds an in-care-of name.
- Publication 78 data: the deductibility codes (eligible to receive deductible contributions).
- Automatic revocation list: revocation and reinstatement events (history, not a flag). The
  street is not stored from this list.
- Form 990-N (e-Postcard): EIN, tax year, name, terminated flag, website. Never stored: the
  principal officer's name and address, any email address (a website field holding one is
  dropped), the organization's address (often the officer's own).

Status: "active" while the organization is in the current BMF; "revoked" when the revocation
list shows a revocation not followed by a reinstatement and the organization is not in the
BMF; otherwise "unknown". Each value keeps its source: a citation (source name and release
month) and the cached file name. Download URLs are kept here only, never stored.
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from collections import Counter
from collections.abc import Iterator
from datetime import UTC, date, datetime
from pathlib import Path

import httpx
from sqlalchemy import case, select, update
from sqlalchemy.orm import Session

from app.db.models import Nonprofit, NonprofitReturn, NonprofitStatusEvent
from app.services.nonprofits_common import (
    Sampler,
    day,
    download,
    dumps,
    num,
    record_file,
    release_of,
    row_hash,
    text,
    upsert,
)

# engineering only: never stored, never served
BMF_URL = "https://www.irs.gov/pub/irs-soi/{name}"
BMF_FILES = ("eo1.csv", "eo2.csv", "eo3.csv", "eo4.csv")  # the four regions cover every state
LIST_URLS = {
    "irs_pub78": "https://apps.irs.gov/pub/epostcard/data-download-pub78.zip",
    "irs_revocations": "https://apps.irs.gov/pub/epostcard/data-download-revocation.zip",
    "irs_990n": "https://apps.irs.gov/pub/epostcard/data-download-epostcard.zip",
}
SOURCES = ("irs_bmf", "irs_pub78", "irs_revocations", "irs_990n")
NAMES = {
    "irs_bmf": "IRS EO BMF",
    "irs_pub78": "IRS Publication 78 data",
    "irs_revocations": "IRS automatic revocation list",
    "irs_990n": "IRS Form 990-N (e-Postcard) data",
}
RANK = {"irs_bmf": 1, "irs_pub78": 2, "irs_revocations": 3, "irs_990n": 4}  # identity priority
ATTRIBUTION = (
    "Data from the Internal Revenue Service (EO BMF, Pub 78, revocation list, 990-N); "
    "Provenance is independent and not affiliated with or endorsed by the IRS."
)
MAPPING_VERSION = "np-1.0.0"
BATCH = 5000

# columns of the BMF that are never read into a row (a person's name)
BMF_NEVER = ("ICO",)
IN_CARE_OF = re.compile(r"(^|[\s,])(C/O|ATTN\b|ATTENTION\b)|%", re.I)
EIN = re.compile(r"^\d{9}$")
IDENTITY = (
    "legal_name",
    "sort_name",
    "operating_name",
    "address_line1",
    "address_line2",
    "city",
    "region",
    "postal_code",
    "country_code",
    "identity_rank",
    "identity_citation",
    "identity_file",
)
# 990-N: 26 pipe-separated fields, no header (IRS e-Postcard layout)
N_EIN, N_YEAR, N_NAME, N_UNDER, N_TERM, N_BEGIN, N_END, N_WEB = range(8)
N_FIELDS = 26
# revocation list: 12 fields
R_EIN, R_NAME, R_DBA, R_STREET, R_CITY, R_STATE, R_ZIP, R_COUNTRY, R_SUB, R_REV, R_POST, R_REIN = (
    range(12)
)
R_FIELDS = 12


def fetch(client: httpx.Client, cache: Path, source: str) -> list[dict]:
    if source == "irs_bmf":
        return [
            download(client, BMF_URL.format(name=n), cache, f"irs/{n}", source=source)
            for n in BMF_FILES
        ]
    url = LIST_URLS[source]
    return [download(client, url, cache, f"irs/{url.rsplit('/', 1)[-1]}", source=source)]


def file_names(source: str) -> list[str]:
    if source == "irs_bmf":
        return [f"irs/{n}" for n in BMF_FILES]
    return [f"irs/{LIST_URLS[source].rsplit('/', 1)[-1]}"]


def citation(source: str, release: str) -> str:
    return f"{NAMES[source]}, {release}"


def np_key(ein: str) -> str:
    return f"us:{ein}"


def _ein(s: str | None) -> str | None:
    s = (s or "").strip()
    return s if EIN.match(s) else None


def _identity(**kw) -> dict:
    return {c: kw.get(c) for c in IDENTITY}


# --- parsers (streaming; each yields what would be stored) -----------------------------------


def parse_bmf(path: Path, name: str, cite: str, stats: Counter) -> Iterator[dict]:
    """The BMF rows as nonprofits rows (identity, codes, labelled amounts)."""
    with path.open(newline="", encoding="utf-8", errors="replace") as fh:
        reader = csv.DictReader(fh)
        for line, r in enumerate(reader, start=2):
            stats["rows_read"] += 1
            for col in BMF_NEVER:
                r.pop(col, None)  # dropped before anything else looks at the row
            ein, legal = _ein(r.get("EIN")), text(r.get("NAME"))
            if not ein or not legal:
                stats["rows_rejected"] += 1
                continue
            notes = []
            street = text(r.get("STREET"))
            if street and IN_CARE_OF.search(street):
                street = None
                notes.append("BMF street held an in-care-of name; street not stored")
                stats["street_in_care_of_dropped"] += 1
            period = text(r.get("TAX_PERIOD"))
            amounts = {
                "bmf_asset_amt": num(r.get("ASSET_AMT")),
                "bmf_income_amt": num(r.get("INCOME_AMT")),
                "bmf_revenue_amt": num(r.get("REVENUE_AMT")),
            }
            has_amounts = any(v is not None for v in amounts.values())
            if has_amounts and not period:
                # an amount that cannot be labelled with its tax period is not kept
                amounts = dict.fromkeys(amounts)
                has_amounts = False
                stats["amounts_without_tax_period_dropped"] += 1
            yield {
                "np_key": np_key(ein),
                "country": "US",
                "ein": ein,
                **_identity(
                    legal_name=legal,
                    sort_name=text(r.get("SORT_NAME")),
                    address_line1=street,
                    city=text(r.get("CITY")),
                    region=text(r.get("STATE")),
                    postal_code=text(r.get("ZIP")),
                    identity_rank=RANK["irs_bmf"],
                    identity_citation=cite,
                    identity_file=name,
                ),
                "subsection": text(r.get("SUBSECTION")),
                "classification": text(r.get("CLASSIFICATION")),
                "affiliation": text(r.get("AFFILIATION")),
                "foundation_code": text(r.get("FOUNDATION")),
                "deductibility_code": text(r.get("DEDUCTIBILITY")),
                "organization_code": text(r.get("ORGANIZATION")),
                "activity_codes": text(r.get("ACTIVITY")),
                "exempt_status_code": text(r.get("STATUS")),
                "group_exemption": text(r.get("GROUP")),
                "filing_req_code": text(r.get("FILING_REQ_CD")),
                "pf_filing_req_code": text(r.get("PF_FILING_REQ_CD")),
                "accounting_period": text(r.get("ACCT_PD")),
                "ntee_code": text(r.get("NTEE_CD")),
                "ruling_yyyymm": text(r.get("RULING")),
                "bmf_tax_period": period if has_amounts else None,
                **amounts,
                "bmf_amounts_label": (
                    f"IRS master file summary, tax period {period}" if has_amounts else None
                ),
                "bmf_citation": cite,
                "bmf_file": name,
                "status": "active",
                "status_citation": cite,
                "quality_notes": dumps(notes),
                "_line": line,
            }


def _pipe_lines(path: Path) -> Iterator[tuple[int, list[str]]]:
    """(line number, fields) of the one pipe-delimited text file in an IRS ZIP; blank lines
    (the files open with two) are skipped."""
    with zipfile.ZipFile(path) as zf:
        member = next(n for n in zf.namelist() if n.lower().endswith(".txt"))
        with zf.open(member) as fh:
            for i, line in enumerate(io.TextIOWrapper(fh, "utf-8", errors="replace"), start=1):
                line = line.rstrip("\r\n")
                if line.strip():
                    yield i, line.split("|")


def parse_pub78(path: Path, name: str, cite: str, stats: Counter) -> Iterator[dict]:
    """EIN|Name|City|State|Country|Deductibility code."""
    for line, p in _pipe_lines(path):
        stats["rows_read"] += 1
        ein = _ein(p[0]) if len(p) == 6 else None
        legal = text(p[1]) if ein else None
        if not ein or not legal:
            stats["rows_rejected"] += 1
            continue
        yield {
            "np_key": np_key(ein),
            "country": "US",
            "ein": ein,
            **_identity(
                legal_name=legal,
                city=text(p[2]),
                region=text(p[3]),
                country_code=text(p[4]),
                identity_rank=RANK["irs_pub78"],
                identity_citation=cite,
                identity_file=name,
            ),
            "pub78_deductibility": text(p[5]),
            "pub78_citation": cite,
            "pub78_file": name,
            "_line": line,
        }


REV_FMT = ("%d-%b-%Y",)
JULY_15_2020 = date(2020, 7, 15)


def parse_revocations(path: Path, name: str, cite: str, stats: Counter) -> Iterator[dict]:
    """One item per EIN (rows for one EIN are adjacent: the list is sorted by EIN): the
    organization (identity, computed status) and its events."""
    group: list[tuple[int, list[str]]] = []
    prev = None

    def flush():
        line, last = group[-1]
        ein = last[R_EIN].strip()
        key = np_key(ein)
        events, revs, reins = [], [], []
        for _, p in group:
            rev_raw, post_raw, rein_raw = text(p[R_REV]), text(p[R_POST]), text(p[R_REIN])
            rev, post, rein = (
                day(rev_raw, *REV_FMT),
                day(post_raw, *REV_FMT),
                day(rein_raw, *REV_FMT),
            )
            if rev_raw and not rev:
                stats["unparsed_dates"] += 1
            details = {"subsection": text(p[R_SUB])}
            if rev == JULY_15_2020:
                details["note"] = (
                    "The IRS shows revocation dates from April 1 to July 14, 2020 as July 15, 2020."
                )
            events.append(
                {
                    "event_key": f"{key}:irs_auto_revoked:{rev_raw}",
                    "np_key": key,
                    "event_type": "irs_auto_revoked",
                    "effective_date": rev,
                    "effective_date_raw": rev_raw,
                    "posted_date": post,
                    "posted_date_raw": post_raw,
                    "details": dumps(details),
                    "citation": cite,
                    "source_file": name,
                }
            )
            if rev:
                revs.append(rev)
            if rein_raw:
                stats["reinstatements"] += 1
                events.append(
                    {
                        "event_key": f"{key}:irs_reinstated:{rein_raw}",
                        "np_key": key,
                        "event_type": "irs_reinstated",
                        "effective_date": rein,
                        "effective_date_raw": rein_raw,
                        "posted_date": None,
                        "posted_date_raw": None,
                        "details": dumps({"revocation_date": rev_raw}),
                        "citation": cite,
                        "source_file": name,
                    }
                )
                if rein:
                    reins.append(rein)
        latest = max(revs) if revs else None
        revoked = latest is not None and not any(r >= latest for r in reins)
        org = {
            "np_key": key,
            "country": "US",
            "ein": ein,
            **_identity(
                legal_name=text(last[R_NAME]),
                operating_name=text(last[R_DBA]),
                city=text(last[R_CITY]),
                region=text(last[R_STATE]),
                postal_code=text(last[R_ZIP]),
                country_code=text(last[R_COUNTRY]),
                identity_rank=RANK["irs_revocations"],
                identity_citation=cite,
                identity_file=name,
            ),
            "status": "revoked" if revoked else "unknown",
            "status_citation": cite if revoked else None,
        }
        return {"org": org, "events": events, "_line": line}

    for line, p in _pipe_lines(path):
        stats["rows_read"] += 1
        ein = _ein(p[R_EIN]) if len(p) == R_FIELDS else None
        if not ein or not text(p[R_NAME]):
            stats["rows_rejected"] += 1
            continue
        if prev is not None and ein != prev:
            if ein < prev:
                stats["unsorted_rows"] += 1
            yield flush()
            group = []
        group.append((line, p))
        prev = ein
    if group:
        yield flush()


N_FMT = ("%m-%d-%Y",)
# a web address's shape; the field also holds emails, people's names, titles ("PRESIDENT",
# "Mrs."), "N/A" and masked numbers ("XXX-XX-XXXX"): none of those is kept
WEB = re.compile(r"^(https?://)?([A-Za-z0-9-]+\.)+[A-Za-z]{2,24}(:\d+)?([/?#]\S*)?$", re.I)


def _website(raw: str | None, stats: Counter) -> str | None:
    """The website as filed (typos kept), unless it holds an email address or is not shaped
    like a web address."""
    w = text(raw)
    if not w:
        return None
    if "@" in w:
        stats["website_email_dropped"] += 1
        return None
    if not WEB.match(w):
        stats["website_not_an_address_dropped"] += 1
        return None
    return w


def parse_990n(path: Path, name: str, cite: str, stats: Counter) -> Iterator[dict]:
    """The latest e-Postcard per organization and tax year: the return, a minimal organization
    row (name only) and, when the terminated flag is set, an event. Only fields 1-8 are read;
    the officer (9-16), the organization's address (17-23) and DBA names are never read."""
    for line, p in _pipe_lines(path):
        stats["rows_read"] += 1
        if len(p) != N_FIELDS:
            stats["rows_rejected"] += 1  # a pipe inside a field: the columns cannot be trusted
            stats["rejected_field_count"] += 1
            continue
        ein, year, legal = _ein(p[N_EIN]), text(p[N_YEAR]), text(p[N_NAME])
        if not ein or not year or not year.isdigit() or not legal:
            stats["rows_rejected"] += 1
            continue
        key = np_key(ein)
        begin, end = day(p[N_BEGIN], *N_FMT), day(p[N_END], *N_FMT)
        term_raw = text(p[N_TERM])
        terminated = {"T": True, "F": False}.get(term_raw or "")
        rkey = f"irs990n:{ein}:{year}"
        ret = {
            "return_key": rkey,
            "np_key": key,
            "country": "US",
            "form_type": "990N",
            "form_id": None,
            "tax_year": int(year),
            "period_start": begin,
            "period_end": end,
            "section_used": None,
            "name_as_filed": legal,
            "terminated": terminated,
            "website": _website(p[N_WEB], stats),
            "director_count": None,
            "program_areas": None,
            "details": dumps(
                {"gross_receipts_not_greater_than_limit": text(p[N_UNDER]), "terminated": term_raw}
            ),
            "row_hashes": dumps({"990n": row_hash(p[:N_WEB])}),  # fields 1-7 only
            "mapping_version": MAPPING_VERSION,
            "quality_status": "ok",
            "citation": cite,
            "attribution": ATTRIBUTION,
            "source_file": name,
        }
        org = {
            "np_key": key,
            "country": "US",
            "ein": ein,
            **_identity(
                legal_name=legal,
                identity_rank=RANK["irs_990n"],
                identity_citation=cite,
                identity_file=name,
            ),
        }
        event = None
        if terminated:
            stats["terminated"] += 1
            event = {
                "event_key": f"{key}:irs_terminated_990n:{year}",
                "np_key": key,
                "event_type": "irs_terminated_990n",
                "effective_date": end,
                "effective_date_raw": text(p[N_END]),
                "posted_date": None,
                "posted_date_raw": None,
                "details": dumps({"tax_year": int(year)}),
                "citation": cite,
                "source_file": name,
            }
        yield {"return": ret, "org": org, "event": event, "_line": line}


PARSERS = {
    "irs_bmf": parse_bmf,
    "irs_pub78": parse_pub78,
    "irs_revocations": parse_revocations,
    "irs_990n": parse_990n,
}


# --- writing ---------------------------------------------------------------------------------


def _identity_set(excluded, c) -> dict:
    """Identity columns take the new source's values only when it ranks as well or better."""
    better = c.identity_rank >= excluded.identity_rank
    return {col: case((better, excluded[col]), else_=c[col]) for col in IDENTITY}


def _write_orgs(db: Session, source: str, rows: list[dict]) -> None:
    if source == "irs_bmf":
        upsert(db, Nonprofit, rows, ["np_key"])
        return

    def merge(excluded, c):
        out = _identity_set(excluded, c)
        out["processed_at"] = excluded.processed_at
        if source == "irs_pub78":
            for col in ("pub78_deductibility", "pub78_citation", "pub78_file"):
                out[col] = excluded[col]
        if source == "irs_revocations":
            not_in_bmf = c.bmf_file.is_(None)
            for col in ("status", "status_as_of", "status_citation"):
                out[col] = case((not_in_bmf, excluded[col]), else_=c[col])
        return out

    upsert(db, Nonprofit, rows, ["np_key"], update=merge)


def _stamp(rows: list[dict], now: datetime) -> list[dict]:
    """Copies ready to write (the sampled originals stay as they were)."""
    out = []
    for r in rows:
        r = {k: v for k, v in r.items() if not k.startswith("_")}
        r["first_detected_at"] = now
        r["processed_at"] = now
        out.append(r)
    return out


def _sweep(db: Session, source: str, cite: str, published: date | None) -> int:
    """After a complete file: organizations no longer in it lose that file's columns. One that
    leaves the BMF is 'revoked' when its events say so, else 'unknown'."""
    if source == "irs_pub78":
        res = db.execute(
            update(Nonprofit)
            .where(Nonprofit.pub78_citation.is_not(None), Nonprofit.pub78_citation != cite)
            .values(pub78_deductibility=None, pub78_citation=None, pub78_file=None)
        )
        return res.rowcount or 0
    if source != "irs_bmf":
        return 0
    gone = db.scalars(
        select(Nonprofit.np_key).where(
            Nonprofit.bmf_citation.is_not(None), Nonprofit.bmf_citation != cite
        )
    ).all()
    bmf_cols = ("bmf_citation", "bmf_file", "bmf_tax_period", "bmf_asset_amt", "bmf_income_amt",
                "bmf_revenue_amt", "bmf_amounts_label")  # fmt: skip
    cleared = dict.fromkeys(bmf_cols)
    for key in gone:
        events = db.execute(
            select(NonprofitStatusEvent.event_type, NonprofitStatusEvent.effective_date,
                   NonprofitStatusEvent.citation)
            .where(NonprofitStatusEvent.np_key == key,
                   NonprofitStatusEvent.event_type.in_(("irs_auto_revoked", "irs_reinstated")))
        ).all()  # fmt: skip
        revs = [e for e in events if e[0] == "irs_auto_revoked" and e[1]]
        latest = max(revs, key=lambda e: e[1]) if revs else None
        revoked = latest is not None and not any(
            e[0] == "irs_reinstated" and e[1] and e[1] >= latest[1] for e in events
        )
        db.execute(
            update(Nonprofit)
            .where(Nonprofit.np_key == key)
            .values(
                **cleared,
                status="revoked" if revoked else "unknown",
                status_citation=latest[2] if revoked else None,
                status_as_of=published,
            )
        )
    return len(gone)


def load(
    db: Session | None,
    cache: Path,
    source: str,
    *,
    dry_run: bool = False,
    limit: int | None = None,
    sample_size: int = 30,
    seed: int = 20261206,
) -> dict:
    """Read one IRS source from the cache; unless dry_run, upsert it (idempotent: the same file
    loaded twice leaves the same rows). Returns counts and a seeded random sample of what is
    (or would be) stored. A dry run needs no database."""
    if source not in PARSERS:
        raise ValueError(f"unknown IRS source {source}")
    write = not dry_run
    if write and db is None:
        raise ValueError("a write needs a database session")
    stats: Counter = Counter()
    sampler = Sampler(sample_size, seed)
    files = []
    complete = limit is None
    now = datetime.now(UTC)
    cite = None
    published = None
    seen: set[str] = set()
    for name in file_names(source):
        path = cache / name
        if not path.exists():
            raise FileNotFoundError(f"{name} is not in the cache; fetch it first")
        release, published = release_of(cache, name)
        cite = citation(source, release)
        fstats: Counter = Counter()
        orgs: list[dict] = []
        events: list[dict] = []
        returns: list[dict] = []
        for item in PARSERS[source](path, name, cite, fstats):
            if source == "irs_bmf":
                item["status_as_of"] = published
            elif source == "irs_revocations":
                org = item["org"]
                org["status_as_of"] = published if org["status"] == "revoked" else None
            sampler.add({"_file": name, **item})
            key = item["return"]["return_key"] if source == "irs_990n" else item.get("np_key")
            key = key or item["org"]["np_key"]
            if key in seen:
                fstats["duplicate_keys"] += 1  # the later row wins on write
            seen.add(key)
            if source in ("irs_bmf", "irs_pub78"):
                orgs.append(item)
            elif source == "irs_revocations":
                orgs.append(item["org"])
                events.extend(item["events"])
            else:
                orgs.append(item["org"])
                returns.append(item["return"])
                if item["event"]:
                    events.append(item["event"])
            fstats["rows_loaded"] += 1
            if len(orgs) >= BATCH or len(events) >= BATCH:
                if write:
                    _flush(db, source, orgs, events, returns, now)
                orgs, events, returns = [], [], []  # a dry run keeps nothing but the sample
            if limit and fstats["rows_read"] + stats["rows_read"] >= limit:
                complete = False
                break
        if write:
            _flush(db, source, orgs, events, returns, now)
            record_file(db, cache, name, source, release, cite, ATTRIBUTION, fstats)
        files.append({"file": name, "release": release, "citation": cite, **fstats})
        stats.update(fstats)
        if limit and stats["rows_read"] >= limit:
            complete = False
            break
    swept = 0
    if write and complete and cite:
        swept = _sweep(db, source, cite, published)
    return {
        "source": source,
        "write": write,
        "complete": complete,
        "files": files,
        "stats": dict(stats),
        "swept": swept,
        "sample": [_clean(s) for s in sampler.items],
    }


def _flush(db, source, orgs, events, returns, now) -> None:
    if orgs:
        _write_orgs(db, source, _stamp(orgs, now))
    if returns:
        upsert(db, NonprofitReturn, _stamp(returns, now), ["return_key"])
    if events:
        upsert(db, NonprofitStatusEvent, _stamp(events, now), ["event_key"])


def _clean(item: dict) -> dict:
    """A sample record as JSON-able values."""

    def conv(v):
        if isinstance(v, dict):
            return {k: conv(x) for k, x in v.items()}
        if isinstance(v, list):
            return [conv(x) for x in v]
        if isinstance(v, (date, datetime)):
            return v.isoformat()
        if v is not None and not isinstance(v, (str, int, float, bool)):
            return str(v)
        return v

    return conv(item)
