"""NP-1: the IRS EO BMF, Pub 78, revocation and 990-N loaders (fixtures: fake organizations)."""

from __future__ import annotations

import re
import shutil
import zipfile
from collections import Counter
from pathlib import Path

import httpx
import pytest
from sqlalchemy import func, select

from app.db.models import (
    Nonprofit,
    NonprofitReturn,
    NonprofitSourceFile,
    NonprofitStatusEvent,
)
from app.services import nonprofits_common as common
from app.services import nonprofits_irs as irs

FIX = Path(__file__).parents[1] / "fixtures/nonprofits/irs"
TABLES = (Nonprofit, NonprofitReturn, NonprofitStatusEvent, NonprofitSourceFile)
CITATION = re.compile(r"^IRS [A-Za-z0-9 ()\-.]+, [A-Z][a-z]+ \d{4}$")
# none of these may appear in any stored value
PRIVATE = (
    "JANE ICOPERSON",  # BMF ICO (in care of)
    "CAREOFPERSON",  # a BMF street holding an in-care-of name
    "OFFICER PERSONNAME",  # 990-N principal officer
    "SECOND OFFICERNAME",
    "12 HOME LANE",  # 990-N officer / organization address
    "34 PRIVATE ST",
    "officer.private@example.com",  # an email in the 990-N website field
    "CHESS DBA",  # 990-N DBA fields are not read
)


def _cache(tmp_path: Path, bmf=("eo1.csv", "eo2.csv", "eo3.csv", "eo4.csv"), release=None):
    """A cache laid out like the real one, with a manifest."""
    cache = tmp_path / "cache"
    (cache / "irs").mkdir(parents=True, exist_ok=True)
    files = {}
    for name in bmf:
        shutil.copy(FIX / name, cache / "irs" / name)
        files[f"irs/{name}"] = release or "November 2026"
    for txt, zname in (
        ("pub78.txt", "data-download-pub78.zip"),
        ("revocation.txt", "data-download-revocation.zip"),
        ("epostcard.txt", "data-download-epostcard.zip"),
    ):
        with zipfile.ZipFile(cache / "irs" / zname, "w") as zf:
            zf.write(FIX / txt, f"data-download-{txt}")
        files[f"irs/{zname}"] = release or "December 2026"
    manifest = {
        "files": {
            n: {"name": n, "release": r, "last_modified": "2026-11-09T05:10:54+00:00"}
            for n, r in files.items()
        }
    }
    common.write_manifest(cache, manifest)
    return cache


def _strings(db) -> list[str]:
    out = []
    for model in TABLES:
        for row in db.scalars(select(model)):
            for col in model.__table__.columns:
                v = getattr(row, col.key)
                if v is not None:
                    out.append(str(v))
    return out


def _load_all(db, cache):
    for s in irs.SOURCES:
        irs.load(db, cache, s)
    db.commit()


def test_bmf_parser_drops_ico_and_in_care_of_street(tmp_path):
    cache = _cache(tmp_path)
    stats = Counter()
    rows = list(irs.parse_bmf(cache / "irs/eo1.csv", "irs/eo1.csv", "IRS EO BMF, x", stats))
    assert stats["rows_read"] == 4 and stats["rows_rejected"] == 1  # the 5-digit EIN
    assert all("ICO" not in r for r in rows)
    text = repr(rows)
    assert "ICOPERSON" not in text and "CAREOFPERSON" not in text
    arts = next(r for r in rows if r["ein"] == "900000002")
    assert arts["address_line1"] is None and "in-care-of" in arts["quality_notes"]
    assert stats["street_in_care_of_dropped"] == 1


def test_bmf_amounts_only_with_their_label(tmp_path):
    cache = _cache(tmp_path)
    stats = Counter()
    rows = {r["ein"]: r for r in irs.parse_bmf(cache / "irs/eo1.csv", "f", "c", stats)}
    bank = rows["900000001"]
    assert bank["bmf_revenue_amt"] == 2000000 and bank["bmf_tax_period"] == "202312"
    assert bank["bmf_amounts_label"] == "IRS master file summary, tax period 202312"
    # an amount with no TAX_PERIOD cannot be labelled: not kept
    arts = rows["900000002"]
    assert arts["bmf_asset_amt"] is None and arts["bmf_amounts_label"] is None
    assert stats["amounts_without_tax_period_dropped"] == 1
    # zero is a filed value, kept as zero (not null)
    assert rows["900000003"]["bmf_asset_amt"] == 0


def test_load_all_sources_status_identity_and_events(db, tmp_path):
    cache = _cache(tmp_path)
    _load_all(db, cache)
    orgs = {o.ein: o for o in db.scalars(select(Nonprofit))}
    bank = orgs["900000001"]
    assert bank.status == "active" and bank.status_citation == "IRS EO BMF, November 2026"
    assert bank.legal_name == "EXAMPLE COMMUNITY FOOD BANK"  # Pub 78 does not outrank the BMF
    assert bank.identity_citation == "IRS EO BMF, November 2026"
    assert bank.pub78_deductibility == "PC"
    assert bank.pub78_citation == "IRS Publication 78 data, December 2026"
    assert bank.ntee_code == "K31" and bank.ruling_yyyymm == "199805"
    assert bank.subsection == "03" and bank.foundation_code == "15"
    # in the BMF and on the revocation list without a reinstatement: the BMF wins
    assert orgs["900000003"].status == "active"
    # revocation list only, not reinstated: revoked; the street is not taken from the list
    gone = orgs["900000005"]
    assert gone.status == "revoked" and gone.address_line1 is None
    assert gone.city == "SALEM" and gone.operating_name == "EXAMPLE DBA NAME"
    assert gone.identity_rank == irs.RANK["irs_revocations"]
    # reinstated: not revoked; Pub 78 outranks the revocation list for the name
    back = orgs["900000006"]
    assert back.status == "unknown" and back.legal_name == "Example Reinstated Society Inc"
    events = {e.event_key: e for e in db.scalars(select(NonprofitStatusEvent))}
    assert "us:900000006:irs_reinstated:01-JAN-2017" in events
    rev = events["us:900000005:irs_auto_revoked:15-NOV-2017"]
    assert (
        rev.effective_date.isoformat() == "2017-11-15" and rev.effective_date_raw == "15-NOV-2017"
    )
    assert rev.posted_date.isoformat() == "2018-03-12"
    pandemic = events["us:900000009:irs_auto_revoked:15-JUL-2020"]
    assert "April 1 to July 14, 2020" in pandemic.details
    # 990-N: return, name-only organization, terminated event
    soccer = orgs["900000007"]
    assert soccer.legal_name == "EXAMPLE SMALL SOCCER CLUB" and soccer.city is None
    ret = db.get(NonprofitReturn, "irs990n:900000007:2024")
    assert ret.terminated is True and ret.website is None and ret.tax_year == 2024
    assert ret.period_end.isoformat() == "2024-12-31"
    assert "us:900000007:irs_terminated_990n:2024" in events
    chess = db.get(NonprofitReturn, "irs990n:900000008:2025")
    assert chess.website == "www.example-chess.org" and chess.terminated is False
    assert orgs["900000008"].legal_name == "EXAMPLE CHESS CIRCLE"  # BMF identity kept
    # the 990-N row with a pipe inside a field is rejected, not guessed at
    assert "900000011" not in orgs
    files = {f.name: f for f in db.scalars(select(NonprofitSourceFile))}
    assert files["irs/data-download-epostcard.zip"].rows_rejected == 1
    assert files["irs/eo1.csv"].rows_loaded == 3


def test_load_is_idempotent(db, tmp_path):
    cache = _cache(tmp_path)
    _load_all(db, cache)
    counts = [db.scalar(select(func.count()).select_from(m)) for m in TABLES]
    first = db.get(Nonprofit, "us:900000001").first_detected_at
    _load_all(db, cache)
    assert [db.scalar(select(func.count()).select_from(m)) for m in TABLES] == counts
    assert db.get(Nonprofit, "us:900000001").first_detected_at == first


def test_never_stores_personal_fields(db, tmp_path):
    cache = _cache(tmp_path)
    _load_all(db, cache)
    stored = "\n".join(_strings(db))
    for value in PRIVATE:
        assert value not in stored, value


def test_schedule_b_like_column_is_never_stored(db, tmp_path):
    """An unexpected extra column (here a donor name) is never read into a row."""
    cache = _cache(tmp_path)
    eo1 = (cache / "irs/eo1.csv").read_text().splitlines()
    eo1[0] += ",SCHEDULE_B_DONOR"
    eo1[1:] = [line + ",DONOR SECRETPERSON" for line in eo1[1:]]
    (cache / "irs/eo1.csv").write_text("\n".join(eo1) + "\n")
    irs.load(db, cache, "irs_bmf")
    db.commit()
    assert db.get(Nonprofit, "us:900000001") is not None
    assert not any("SECRETPERSON" in s for s in _strings(db))


def test_citations_are_text_and_no_bulk_url_is_stored(db, tmp_path):
    cache = _cache(tmp_path)
    _load_all(db, cache)
    stored = _strings(db)
    assert not [s for s in stored if re.search(r"irs\.gov|canada\.ca|blob\.core|://", s)]
    cites = set()
    for model in TABLES:
        for col in ("citation", "identity_citation", "bmf_citation", "pub78_citation",
                    "status_citation"):  # fmt: skip
            if col in model.__table__.columns:
                cites |= set(db.scalars(select(model.__table__.c[col]).distinct()))
    cites.discard(None)
    assert cites and all(CITATION.match(c) for c in cites), cites
    assert {"IRS EO BMF, November 2026", "IRS automatic revocation list, December 2026"} <= cites


def test_dry_run_writes_nothing_and_samples_are_seeded(db, tmp_path):
    cache = _cache(tmp_path)
    a = irs.load(None, cache, "irs_revocations", dry_run=True, sample_size=2)
    b = irs.load(None, cache, "irs_revocations", dry_run=True, sample_size=2)
    assert a["write"] is False and a["stats"]["rows_read"] == 4
    assert a["sample"] == b["sample"] and len(a["sample"]) == 2
    c = irs.load(db, cache, "irs_bmf", dry_run=True)
    assert c["stats"]["rows_loaded"] == 4
    assert db.scalar(select(func.count()).select_from(Nonprofit)) == 0
    limited = irs.load(None, cache, "irs_bmf", dry_run=True, limit=2)
    assert limited["stats"]["rows_read"] == 2 and limited["complete"] is False


def test_a_new_bmf_release_clears_organizations_no_longer_listed(db, tmp_path):
    cache = _cache(tmp_path)
    irs.load(db, cache, "irs_revocations")
    irs.load(db, cache, "irs_bmf")
    db.commit()
    assert db.get(Nonprofit, "us:900000003").status == "active"
    # the December release no longer lists 900000003 (on the revocation list, not reinstated)
    eo1 = [ln for ln in (cache / "irs/eo1.csv").read_text().splitlines() if "900000003" not in ln]
    (cache / "irs/eo1.csv").write_text("\n".join(eo1) + "\n")
    m = common.read_manifest(cache)
    for n in irs.file_names("irs_bmf"):
        m["files"][n]["release"] = "December 2026"
    common.write_manifest(cache, m)
    got = irs.load(db, cache, "irs_bmf")
    db.commit()
    assert got["swept"] == 1
    club = db.get(Nonprofit, "us:900000003")
    assert club.bmf_file is None and club.bmf_citation is None and club.status == "revoked"
    assert db.get(Nonprofit, "us:900000001").bmf_citation == "IRS EO BMF, December 2026"


def test_download_only_from_official_hosts_and_stops_on_429(tmp_path):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "www.irs.gov" and request.url.path.endswith("eo1.csv"):
            return httpx.Response(302, headers={"location": "https://evil.example/eo1.csv"})
        if request.url.path.endswith("eo2.csv"):
            return httpx.Response(429)
        return httpx.Response(200, content=b"EIN\n", headers={"last-modified":
                              "Mon, 09 Nov 2026 05:10:54 GMT"})  # fmt: skip

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(common.DownloadStopped):
        common.download(client, "https://www.irs.gov/pub/irs-soi/eo1.csv", tmp_path, "irs/eo1.csv",
                        source="irs_bmf", pause=0)  # fmt: skip
    with pytest.raises(common.DownloadStopped):
        common.download(client, "https://www.irs.gov/pub/irs-soi/eo2.csv", tmp_path, "irs/eo2.csv",
                        source="irs_bmf", pause=0)  # fmt: skip
    with pytest.raises(common.DownloadStopped):
        common.download(client, "https://example.org/x.csv", tmp_path, "x.csv", source="x",
                        pause=0)  # fmt: skip
    got = common.download(client, "https://www.irs.gov/pub/irs-soi/eo3.csv", tmp_path,
                          "irs/eo3.csv", source="irs_bmf", pause=0)  # fmt: skip
    assert got["release"] == "November 2026" and len(got["sha256"]) == 64
    assert common.read_manifest(tmp_path)["files"]["irs/eo3.csv"]["size_bytes"] == 4
    assert "url" not in got  # the manifest keeps no URL either


def test_990n_website_kept_only_when_shaped_like_an_address():
    stats = Counter()
    for kept in ("www.example-chess.org", "http://example.org/a?b=1", "extension.unh.eduon"):
        assert irs._website(kept, stats) == kept  # as filed, typos included
    for dropped in ("someone@example.org", "Mrs.", "Geri L. Kline", "XXX-XX-XXXX", "N/A",
                    "PRESIDENT", "Select...", "Cubraiti,Inc."):  # fmt: skip
        assert irs._website(dropped, stats) is None, dropped
    assert stats["website_email_dropped"] == 1 and stats["website_not_an_address_dropped"] == 7
