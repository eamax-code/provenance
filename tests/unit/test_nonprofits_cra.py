"""NP-2: the CRA List of charities (T3010) loader (fixtures: fake charities, fake people)."""

from __future__ import annotations

import re
import shutil
from decimal import Decimal
from pathlib import Path

from sqlalchemy import func, select

from app.db.models import (
    Nonprofit,
    NonprofitCompBand,
    NonprofitFinancial,
    NonprofitGrant,
    NonprofitReturn,
    NonprofitSourceFile,
    NonprofitStatusEvent,
)
from app.services import nonprofits_common as common
from app.services import nonprofits_cra as cra

FIX = Path(__file__).parents[1] / "fixtures/nonprofits/cra"
TABLES = (
    Nonprofit,
    NonprofitReturn,
    NonprofitFinancial,
    NonprofitCompBand,
    NonprofitGrant,
    NonprofitStatusEvent,
    NonprofitSourceFile,
)
RKEY = "cra:999999901RR0001:2024-03-31:27"
OGL = "Contains information licensed under the Open Government Licence – Canada."
# none of these may appear in any stored value
PRIVATE = (
    "Zedlastname",  # director names, positions, dates
    "Quillfirstname",
    "Yonderlast",
    "Xanderfirst",
    "Presidentposition",
    "2019-01-01",
    "SECRET NARRATIVE",  # filer-written programme descriptions
    "MORE NARRATIVE",
    "INTERNAL DIVISION NAME",
    "SPECIFY FUNDRAIS",  # "specify" free text
    "FILER NARRATIVE",
    "DONOR SECRETPERSON",  # a Schedule B-like column injected into the financial file
)


def _cache(tmp_path: Path) -> Path:
    cache = tmp_path / "cache"
    shutil.copytree(FIX, cache / "cra")
    files = {}
    for p in (cache / "cra").rglob("*.csv"):
        name = p.relative_to(cache).as_posix()
        files[name] = {"name": name, "release": f"{p.parent.name} release",
                       "last_modified": "2026-11-13T20:25:56+00:00"}  # fmt: skip
    common.write_manifest(cache, {"files": files})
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


def _counts(db) -> list[int]:
    return [db.scalar(select(func.count()).select_from(m)) for m in TABLES]


def _obs(db, rkey=RKEY) -> dict:
    return {
        (o.concept or f"l.{o.line_code}"): o
        for o in db.scalars(select(NonprofitFinancial).where(NonprofitFinancial.return_key == rkey))
    }


def test_load_stores_identity_returns_financials_bands_and_gifts(db, tmp_path):
    cache = _cache(tmp_path)
    got = cra.load(db, cache, [2024])
    db.commit()
    assert got["stats"]["returns"] == 2 and got["stats"]["rows_rejected"] == 1  # BADBN
    org = db.get(Nonprofit, "ca:999999901RR0001")
    assert org.country == "CA" and org.bn9 == "999999901" and org.ein is None
    assert org.legal_name == "Example Canadian Charity"
    assert org.operating_name == "Example Charity Operating"
    assert (org.address_line1, org.address_line2, org.city, org.region, org.postal_code) == (
        "1 Example Rd", "Suite 2", "Ottawa", "ON", "K1A0A1"
    )  # fmt: skip
    assert (org.cra_category, org.cra_sub_category, org.cra_designation) == ("0010", "0099", "C")
    assert org.attribution == OGL and org.identity_citation == "CRA List of charities, 2024 release"
    assert org.status == "unknown" and org.status_citation is None  # no CRA status in phase 1

    ret = db.get(NonprofitReturn, RKEY)
    assert ret.form_type == "T3010" and ret.form_id == "27" and ret.section_used == "6"
    assert ret.period_end.isoformat() == "2024-03-31" and ret.period_start is None
    assert ret.director_count == 2 and ret.attribution == OGL
    assert '"code": "B4"' in ret.program_areas and '"pct": 70' in ret.program_areas
    assert '"4020": "A"' in ret.details and '"1800": "Y"' in ret.details
    assert db.get(NonprofitReturn, "cra:999999902RR0001:2024-12-31:27").section_used == "D"

    obs = _obs(db)
    rev = obs["total_revenue"]
    assert (rev.value, rev.value_raw, rev.line_code, rev.source_line) == (
        Decimal("1500"), "1500", "4700", "T3010 l.4700"
    )  # fmt: skip
    assert rev.unit == "CAD" and rev.derived is False and rev.mapping_version == "np-1.0.0"
    assert obs["total_expenses"].value == 1250 and obs["total_assets"].value == 1000
    assert obs["program_service_revenue"].quality_status == "ambiguous_mapping"
    assert obs["l.4500"].concept is None and obs["l.4500"].value == 300  # component kept as filed
    assert "l.4510" not in obs  # blank stays absent, never 0
    net = obs["net_assets"]
    assert net.derived and net.value == 600 and net.derivation == "T3010 l.4200 - l.4350"
    contrib = obs["contributions"]
    assert contrib.value == 350 and contrib.quality_status == "partial_components"
    assert contrib.derivation == "T3010 l.4500 + l.4510 + l.4530 (blank: l.4510)"
    emp = obs["employees"]
    assert emp.value == 7 and emp.unit == "count" and emp.quality_status == "ok"
    # Section D return without lines 4200/4350: no net assets, nothing invented
    small = _obs(db, "cra:999999902RR0001:2024-12-31:27")
    assert "net_assets" not in small and small["total_revenue"].value == 20000

    band = db.get(NonprofitCompBand, RKEY)
    assert (band.full_time_positions, band.band_1_39999, band.band_40000_79999) == (3, 1, 2)
    assert band.band_350000_plus is None and band.part_time_count == 4
    assert band.total_compensation == 600 and '"390": "600"' in band.raw

    gifts = {g.grant_key: g for g in db.scalars(select(NonprofitGrant))}
    g1 = gifts[f"{RKEY}:000000001"]
    assert g1.recipient_bn == "999999902RR0001" and g1.recipient_np_key == "ca:999999902RR0001"
    assert g1.cash == 200 and g1.cash_raw == "200" and g1.non_cash is None
    assert g1.recipient_kind == "qualified_donee" and g1.currency == "CAD"
    g2 = gifts[f"{RKEY}:000000002"]
    assert g2.recipient_bn is None and g2.recipient_np_key is None and g2.non_cash == 10


def test_never_stores_director_names_narrative_or_donor_columns(db, tmp_path):
    cache = _cache(tmp_path)
    cra.load(db, cache)
    db.commit()
    stored = "\n".join(_strings(db))
    for value in PRIVATE:
        assert value not in stored, value


def test_citations_are_text_attribution_is_stored_and_no_bulk_url(db, tmp_path):
    cache = _cache(tmp_path)
    cra.load(db, cache)
    db.commit()
    assert not [s for s in _strings(db) if re.search(r"canada\.ca|blob\.core|irs\.gov|://", s)]
    cites = set()
    for model in TABLES:
        for col in ("citation", "identity_citation"):
            if col in model.__table__.columns:
                cites |= set(db.scalars(select(model.__table__.c[col]).distinct()))
    assert cites == {"CRA List of charities, 2024 release", "CRA List of charities, 2023 release"}
    files = list(db.scalars(select(NonprofitSourceFile)))
    assert files and all(f.attribution == OGL for f in files)
    assert all(r.attribution == OGL for r in db.scalars(select(NonprofitReturn)))


def test_load_is_idempotent_and_a_release_replaces_its_year(db, tmp_path):
    cache = _cache(tmp_path)
    cra.load(db, cache, [2024])
    db.commit()
    counts = _counts(db)
    cra.load(db, cache, [2024])
    db.commit()
    assert _counts(db) == counts
    # the refreshed 2024 release drops the Section D return: its rows go, the return is kept
    fin = cache / "cra/2024/financial_d_and_schedule_6_2024_updated.csv"
    fin.write_text("\n".join(ln for ln in fin.read_text().splitlines() if "999999902" not in ln))
    gen = cache / "cra/2024/financial_section_a_b_and_c_2024_updated.csv"
    gen.write_text("\n".join(ln for ln in gen.read_text().splitlines() if "999999902" not in ln))
    cra.load(db, cache, [2024])
    db.commit()
    gone = db.get(NonprofitReturn, "cra:999999902RR0001:2024-12-31:27")
    assert gone.quality_status == "not_in_latest_release"
    assert _obs(db, gone.return_key) == {}
    assert db.get(NonprofitReturn, RKEY).quality_status == "ok"


def test_latest_year_identity_wins_and_cp1252_lines_decode(db, tmp_path):
    cache = _cache(tmp_path)
    cra.load(db, cache, [2024])
    cra.load(db, cache, [2023])  # an older year read later does not overwrite the identity
    db.commit()
    org = db.get(Nonprofit, "ca:999999901RR0001")
    assert org.legal_name == "Example Canadian Charity" and org.cra_ident_year == 2024
    rows = list(cra._rows(cache / "cra/2023/ident_2023.csv"))
    assert rows[0]["Legal Name"] == "Société Example Old Name"


def test_dry_run_writes_nothing_and_samples_both_sections(db, tmp_path):
    cache = _cache(tmp_path)
    got = cra.load(None, cache, [2024], dry_run=True, sample_size=4)
    assert got["write"] is False and _counts(db) == [0] * len(TABLES)
    sample = {s["return_key"]: s for s in got["sample"]}
    assert set(sample) == {RKEY, "cra:999999902RR0001:2024-12-31:27"}
    s = sample[RKEY]
    assert s["identity"]["legal_name"] == "Example Canadian Charity"
    assert s["return"]["director_count"] == 2 and s["grants_count"] == 2
    assert any(f["concept"] == "total_revenue" for f in s["financials"])
    assert not any(p in repr(got) for p in PRIVATE)
    assert cra.load(None, cache, [2024], dry_run=True, sample_size=4)["sample"] == got["sample"]


def test_only_the_needed_tables_are_downloaded():
    assert cra.table_of("ident_2024_updated.csv") == "ident"
    assert cra.table_of("qualified_donees_2024_updated.csv") == "qualified_donees"
    for skipped in (
        "non_qualified_donees_2024_updated.csv",
        "new_ongoing_programs_2024_updated.csv",
        "schedule_2_resources_2024_updated.csv",
        "weburl_2024_updated.csv",
        "schedule_8_dq_2024_updated.csv",
    ):
        assert cra.table_of(skipped) is None, skipped


def _revenue_rows(row: dict) -> list[dict]:
    return cra._financial_rows("cra:x:2025-12-31:27", "119128346RR0001", "2025-12-31", row,
                               "CRA List of charities, 2025 release", "f.csv")  # fmt: skip


def test_a_blank_line_4700_gives_a_derived_total_from_the_revenue_lines():
    """PM 6 Dec, Royal Canadian Legion Rosetown 2025: line 4700 blank, 4500 = 75 and 4630 =
    13,108; the CRA's Quick View shows 13,183. Served as derived, never as filed."""
    rows = _revenue_rows({"4500": "75", "4630": "13108", "5100": "21593"})
    (tr,) = [r for r in rows if r["concept"] == "total_revenue"]
    assert tr["derived"] is True and tr["line_code"] is None and tr["value"] == Decimal("13183")
    assert tr["derivation"] == cra.REVENUE_FORMULA and "4650" in tr["derivation"]
    assert not [r for r in rows if r["line_code"] == "4700"]
    # every line 4700 adds up is loaded (the form: 4500, 4510 to 4570, 4575 to 4650)
    assert set(cra.REVENUE_LINES) <= set(cra.FIN_LINES) and "4565" not in cra.REVENUE_LINES


def test_a_filed_line_4700_is_the_total_even_when_its_lines_add_up_to_more():
    """refuge Kitty-Kat 2025: line 4700 = 74,973 as filed, its lines sum to 94,334."""
    rows = _revenue_rows({"4500": "12415", "4510": "2131", "4530": "4815", "4630": "13000",
                          "4640": "46793", "4650": "15180", "4700": "74973"})  # fmt: skip
    (tr,) = [r for r in rows if r["concept"] == "total_revenue"]
    assert tr["derived"] is False and tr["line_code"] == "4700" and tr["value"] == Decimal("74973")
