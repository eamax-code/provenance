"""NP-2: the CRA List of charities (T3010 open data), FPE years 2013-2025, OGL-Canada
(expert_nonprofits_us_ca.md §4.1, §7.1, §7.2).

One open.canada.ca dataset per fiscal-period-end year. Read here, per year:
- ident: the charity (BN, legal and account name, category, sub-category, designation, the
  charity's mailing address). The latest year read wins.
- financial_section_a_b_and_c: programme areas as codes and percentages, a few Yes/No flags.
  Never read: the programme descriptions, the internal division's name, the "specify" texts.
- financial_d_and_schedule_6: the T3010 lines in FIN_LINES, as filed (line code and raw
  value), with the normalized concept where §7.2 maps one, plus derived concepts.
- schedule_3_compensation: the published bands (counts) and totals. Never names.
- qualified_donees: gifts to qualified donees (a BN-to-BN graph).
- directors: a count per return. Names, positions and dates are never put in a row.
Not downloaded or read: programme text, non-qualified donees, Schedules 1, 2, 5, 7, 8, web
addresses, and any revoked/annulled status (no status for Canada in this phase).

A year's release replaces that year as a whole: its financial, band and gift rows are deleted
and re-read; a return missing from the new release is kept, marked not_in_latest_release.
Every row carries its citation ("CRA List of charities, 2024 release") and cached file name;
the OGL-C attribution is stored with each charity and return. URLs are never stored.
"""

from __future__ import annotations

import csv
import re
from collections import Counter
from collections.abc import Iterator
from datetime import UTC, date, datetime
from pathlib import Path

import httpx
from sqlalchemy import case, delete, update
from sqlalchemy.orm import Session

from app.db.models import (
    Nonprofit,
    NonprofitCompBand,
    NonprofitFinancial,
    NonprofitGrant,
    NonprofitReturn,
)
from app.services.nonprofits_common import (
    Sampler,
    day,
    download,
    dumps,
    integer,
    num,
    record_file,
    row_hash,
    text,
    upsert,
    yes_no,
)

CKAN = "https://open.canada.ca/data/api/action/package_show"  # engineering only
# one open.canada.ca dataset per fiscal-period-end year (data dictionary v2.0: 2013 to 2025)
DATASETS = {
    2013: "49cb599c-03f6-4191-b8d3-fb5b8e35b218",
    2014: "0bb1fb56-74d0-47f4-b4b3-2b574229416d",
    2015: "73602f89-08fc-435b-880b-691bfbe96123",
    2016: "8940f53e-74e5-486c-b5ed-458a935d98aa",
    2017: "38a2cce2-3639-43f9-ab59-8097b202e57e",
    2018: "206f5517-12c3-40e0-9494-c75d2e410c64",
    2019: "21118663-1847-48ce-81ce-1ac7cff674c0",
    2020: "5577f7aa-7a96-4c59-bc01-47ad54203930",
    2021: "3e8a4d9f-9a12-4498-9a0b-a5c81d3281b4",
    2022: "b2acb3be-c720-4329-a8c0-d4d36c8db61e",
    2023: "05b3abd0-e70f-4b3b-a9c5-acc436bd15b6",
    2024: "80c00cdb-1358-415c-bb8b-0de7f12675b8",
    2025: "4b60228a-2b78-45d3-8e05-f7150b8fe8d8",
}
TABLES = (
    "ident",
    "financial_d_and_schedule_6",
    "financial_section_a_b_and_c",
    "qualified_donees",
    "schedule_3_compensation",
    "directors",  # read for a count per return; names are never put in a row
)
ATTRIBUTION = "Contains information licensed under the Open Government Licence – Canada."
MAPPING_VERSION = "np-1.0.0"
BATCH = 5000
BN = re.compile(r"^\d{9}RR\d{4}$")

# T3010 lines stored (T4033 line numbers), each as filed; the concept where §7.2 maps one
FIN_LINES = (
    "4200", "4350", "4500", "4510", "4530", "4540", "4550", "4560", "4570", "4575", "4580",
    "4590", "4600", "4610", "4620", "4630", "4640", "4650", "4700", "4880", "4950", "5000",
    "5010", "5020", "5030", "5040", "5045", "5050", "5100",
)  # fmt: skip
# the lines line 4700 adds up ("add lines 4500, 4510 to 4570, and 4575 to 4650"; 4565 is a yes/no
# question and 4571 a part of the revenue already counted, so neither is in the sum)
REVENUE_LINES = ("4500", "4510", "4530", "4540", "4550", "4560", "4570", "4575", "4580", "4590",
                 "4600", "4610", "4620", "4630", "4640", "4650")  # fmt: skip
REVENUE_FORMULA = ("Sum of T3010 lines " + ", ".join(REVENUE_LINES)
                   + " as filed (line 4700 left blank)")  # fmt: skip
CONCEPTS = {
    "4700": "total_revenue",
    "5100": "total_expenses",  # includes gifts to qualified donees
    "4580": "investment_income",
    "4640": "program_service_revenue",  # closest: sales of goods and services
    "5000": "program_expenses",
    "5010": "management_expenses",
    "5020": "fundraising_expenses",
    "5050": "grants_paid",
    "4880": "compensation_total",
    "4200": "total_assets",
    "4350": "total_liabilities",
}
AMBIGUOUS = {"4640"}
# derived concepts: (operator, component lines); a sum needs at least one component filed and
# is marked partial_components when any is blank; a difference needs both
DERIVED = {
    "contributions": ("+", ("4500", "4510", "4530")),
    "government_revenue": ("+", ("4540", "4550", "4560", "4570")),
    "net_assets": ("-", ("4200", "4350")),
}
GENERAL_FLAGS = ("1570", "1600", "1800", "2000", "2100", "3200", "3400")
BANDS = {
    "300": "full_time_positions",
    "305": "band_1_39999",
    "310": "band_40000_79999",
    "315": "band_80000_119999",
    "320": "band_120000_159999",
    "325": "band_160000_199999",
    "330": "band_200000_249999",
    "335": "band_250000_299999",
    "340": "band_300000_349999",
    "345": "band_350000_plus",
    "370": "part_time_count",
}
COMP_AMOUNTS = {"380": "part_time_compensation", "390": "total_compensation"}
# columns never put in a row, whatever table they turn up in
NEVER = re.compile(
    r"last name|first name|initials|position|start date|end date|desc|name of|1510-name|"
    r"^2660$|^2790$|^4655$|^4930$",
    re.I,
)


def table_of(file_name: str) -> str | None:
    base = file_name.lower()
    for t in TABLES:
        if base.startswith(t + "_"):
            return t
    return None


def fetch(client: httpx.Client, cache: Path, years: list[int] | None = None) -> list[dict]:
    """Download each year's needed CSVs (CKAN metadata read for the resource list only)."""
    got = []
    for year in years or sorted(DATASETS):
        r = client.get(CKAN, params={"id": DATASETS[year]})
        r.raise_for_status()
        for res in r.json()["result"]["resources"]:
            name = res["url"].rsplit("/", 1)[-1]
            if (res.get("format") or "").upper() != "CSV" or not table_of(name):
                continue
            got.append(
                download(
                    client,
                    res["url"],
                    cache,
                    f"cra/{year}/{name}",
                    source="cra",
                    release=release(year),
                )
            )
    return got


def release(year: int) -> str:
    return f"{year} release"


def citation(year: int) -> str:
    return f"CRA List of charities, {release(year)}"


def year_files(cache: Path, year: int) -> dict[str, str]:
    """{table: cached file name} for a year (relative to the cache)."""
    folder = cache / "cra" / str(year)
    out = {}
    for p in sorted(folder.glob("*.csv")) if folder.exists() else []:
        t = table_of(p.name)
        if t:
            out[t] = f"cra/{year}/{p.name}"
    return out


def _decode(lines) -> Iterator[str]:
    """The files mix UTF-8 and Windows-1252: each line is decoded as UTF-8, else cp1252."""
    for b in lines:
        try:
            yield b.decode("utf-8")
        except UnicodeDecodeError:
            yield b.decode("cp1252", errors="replace")


def _rows(path: Path, keep=None) -> Iterator[dict]:
    """The CSV's rows as dicts of the columns kept; a NEVER column is not copied, ever."""
    with path.open("rb") as fh:
        reader = csv.reader(_decode(fh))
        header = [h.lstrip("﻿").strip() for h in next(reader)]
        idx = [
            (i, h)
            for i, h in enumerate(header)
            if not NEVER.search(h) and (keep is None or h in keep)
        ]
        for row in reader:
            if not row or not any(c.strip() for c in row):
                continue
            yield {h: (row[i] if i < len(row) else "") for i, h in idx}


def return_key(bn: str, fpe: str, form_id: str) -> str:
    return f"cra:{bn}:{fpe}:{form_id}"


def _key(r: dict, stats: Counter, year: int, table: str = "") -> tuple[str, str, date, str] | None:
    """(return_key, BN, FPE, Form ID) of a row, or None (rejected)."""
    bn, fpe_raw, form = (r.get("BN") or "").strip(), text(r.get("FPE")), text(r.get("Form ID"))
    fpe = day(fpe_raw, "%Y-%m-%d")
    if not BN.match(bn) or not fpe or not form:
        stats["rows_rejected"] += 1
        stats[f"rows_rejected_{table}"] += 1
        return None
    if fpe.year != year:
        stats["fpe_outside_dataset_year"] += 1
    return return_key(bn, fpe.isoformat(), form), bn, fpe, form


def _np(bn: str) -> str:
    return f"ca:{bn}"


def _financial_rows(rkey, bn, fpe, r, cite, name) -> list[dict]:
    rows, vals = [], {}
    for line in FIN_LINES:
        raw = text(r.get(line))
        if raw is None:
            continue
        v = num(raw)
        vals[line] = v
        concept = CONCEPTS.get(line)
        q = "unparsed_value" if v is None else "ambiguous_mapping" if line in AMBIGUOUS else "ok"
        rows.append(
            {
                "observation_key": f"{rkey}:l{line}",
                "return_key": rkey,
                "np_key": _np(bn),
                "concept": concept,
                "line_code": line,
                "source_line": f"T3010 l.{line}",
                "value": v,
                "value_raw": raw,
                "unit": "CAD",
                "period_end": fpe,
                "derived": False,
                "derivation": None,
                "mapping_version": MAPPING_VERSION,
                "quality_status": q,
                "citation": cite,
                "source_file": name,
            }
        )
    # PM 6 Dec: line 4700 left blank: total revenue derived from the revenue lines as filed,
    # marked derived (never shown as filed); a filed 4700 is always the total, even when it does
    # not equal its lines (the API says so beside it)
    rev = [line for line in REVENUE_LINES if vals.get(line) is not None]
    if "4700" not in vals and rev:
        rows.append(
            {
                "observation_key": f"{rkey}:total_revenue",
                "return_key": rkey,
                "np_key": _np(bn),
                "concept": "total_revenue",
                "line_code": None,
                "source_line": None,
                "value": sum(vals[line] for line in rev),
                "value_raw": None,
                "unit": "CAD",
                "period_end": fpe,
                "derived": True,
                "derivation": REVENUE_FORMULA,
                "mapping_version": MAPPING_VERSION,
                "quality_status": "ok",
                "citation": cite,
                "source_file": name,
            }
        )
    for concept, (op, parts) in DERIVED.items():
        have = [p for p in parts if vals.get(p) is not None]
        if not have or (op == "-" and len(have) < len(parts)):
            continue
        if op == "+":
            value = sum(vals[p] for p in have)
            formula = " + ".join(f"l.{p}" for p in parts)
        else:
            value = vals[parts[0]] - vals[parts[1]]
            formula = f"l.{parts[0]} - l.{parts[1]}"
        missing = [p for p in parts if p not in have]
        derivation = f"T3010 {formula}"
        if missing:
            derivation += " (blank: " + ", ".join(f"l.{p}" for p in missing) + ")"
        rows.append(
            {
                "observation_key": f"{rkey}:{concept}",
                "return_key": rkey,
                "np_key": _np(bn),
                "concept": concept,
                "line_code": None,
                "source_line": None,
                "value": value,
                "value_raw": None,
                "unit": "CAD",
                "period_end": fpe,
                "derived": True,
                "derivation": derivation,
                "mapping_version": MAPPING_VERSION,
                "quality_status": "partial_components" if missing else "ok",
                "citation": cite,
                "source_file": name,
            }
        )
    return rows


def _comp(rkey, bn, fpe, r, cite, name) -> tuple[dict, dict | None]:
    raw = {line: text(r.get(line)) for line in (*BANDS, *COMP_AMOUNTS)}
    row = {
        "return_key": rkey,
        "np_key": _np(bn),
        "period_end": fpe,
        **{col: integer(raw[line]) for line, col in BANDS.items()},
        **{col: num(raw[line]) for line, col in COMP_AMOUNTS.items()},
        "raw": dumps({k: v for k, v in raw.items() if v is not None}) or "{}",
        "quality_status": "ok",
        "citation": cite,
        "source_file": name,
    }
    ft, pt = row["full_time_positions"], row["part_time_count"]
    employees = None
    if ft is not None or pt is not None:
        missing = [p for p, v in (("300", ft), ("370", pt)) if v is None]
        derivation = "T3010 Schedule 3 l.300 + l.370"
        if missing:
            derivation += " (blank: " + ", ".join(f"l.{p}" for p in missing) + ")"
        employees = {
            "observation_key": f"{rkey}:employees",
            "return_key": rkey,
            "np_key": _np(bn),
            "concept": "employees",
            "line_code": None,
            "source_line": None,
            "value": (ft or 0) + (pt or 0),
            "value_raw": None,
            "unit": "count",
            "period_end": fpe,
            "derived": True,
            "derivation": derivation,
            "mapping_version": MAPPING_VERSION,
            "quality_status": "partial_components" if missing else "ok",
            "citation": cite,
            "source_file": name,
        }
    return row, employees


def _grant(rkey, bn, fpe, r, cite, name) -> dict:
    donee = text(r.get("Donee BN"))
    seq = text(r.get("#")) or "0"
    cash_raw, kind_raw = text(r.get("Total Gifts")), text(r.get("Gifts in Kind"))
    return {
        "grant_key": f"{rkey}:{seq}",
        "return_key": rkey,
        "np_key": _np(bn),
        "period_end": fpe,
        "recipient_kind": "qualified_donee",
        "recipient_name": text(r.get("Donee Name")),
        "recipient_bn": donee,
        "recipient_np_key": _np(donee) if donee and BN.match(donee) else None,
        "associated": yes_no(r.get("Associated")),
        "city": text(r.get("City")),
        "region": text(r.get("Province")),
        "cash": num(cash_raw),
        "cash_raw": cash_raw,
        "non_cash": num(kind_raw),
        "non_cash_raw": kind_raw,
        "currency": "CAD",
        "citation": cite,
        "source_file": name,
    }


def _org(r: dict, year: int, cite: str, name: str) -> dict | None:
    bn = (r.get("BN") or "").strip()
    legal = text(r.get("Legal Name"))
    if not BN.match(bn) or not legal:
        return None
    return {
        "np_key": _np(bn),
        "country": "CA",
        "bn": bn,
        "bn9": bn[:9],
        "legal_name": legal,
        "sort_name": None,
        "operating_name": text(r.get("Account Name")),
        "address_line1": text(r.get("Address Line 1")),
        "address_line2": text(r.get("Address Line 2")),
        "city": text(r.get("City")),
        "region": text(r.get("Province")),
        "postal_code": text(r.get("Postal Code")),
        "country_code": text(r.get("Country")),
        "identity_rank": 1,
        "identity_citation": cite,
        "identity_file": name,
        "cra_category": text(r.get("Category")),
        "cra_sub_category": text(r.get("Sub Category") or r.get("Sub-Category")),
        "cra_designation": text(r.get("Designation")),
        "cra_ident_year": year,
        "attribution": ATTRIBUTION,
    }


ORG_COLS = (
    "legal_name", "operating_name", "address_line1", "address_line2", "city", "region",
    "postal_code", "country_code", "identity_rank", "identity_citation", "identity_file",
    "cra_category", "cra_sub_category", "cra_designation", "cra_ident_year", "attribution",
)  # fmt: skip


def _write_orgs(db: Session, rows: list[dict]) -> None:
    def merge(excluded, c):
        newer = c.cra_ident_year.is_(None) | (c.cra_ident_year <= excluded.cra_ident_year)
        out = {col: case((newer, excluded[col]), else_=c[col]) for col in ORG_COLS}
        out["processed_at"] = excluded.processed_at
        return out

    upsert(db, Nonprofit, rows, ["np_key"], update=merge)


class _Year:
    """One year's read: the returns (built in memory: about 85,000 a year), the streamed child
    rows (batched writes), counts and the sample records being collected."""

    def __init__(self, db, write, year, cite, now, stats, wanted):
        self.db, self.write, self.year, self.cite, self.now = db, write, year, cite, now
        self.stats, self.wanted = stats, wanted
        self.returns: dict[str, dict] = {}
        self.batches: dict = {NonprofitFinancial: [], NonprofitCompBand: [], NonprofitGrant: []}
        self.collected: dict[str, dict] = {}
        self.seen: dict[str, set] = {}

    def ret(self, rkey, bn, fpe, form, name) -> dict:
        r = self.returns.get(rkey)
        if r is None:
            r = self.returns[rkey] = {
                "return_key": rkey, "np_key": _np(bn), "country": "CA", "form_type": "T3010",
                "form_id": form, "tax_year": None, "period_start": None, "period_end": fpe,
                "section_used": None, "name_as_filed": None, "terminated": None,
                "website": None, "director_count": None, "program_areas": None,
                "details": {}, "row_hashes": {}, "mapping_version": MAPPING_VERSION,
                "quality_status": "ok", "citation": self.cite, "attribution": ATTRIBUTION,
                "source_file": name,
            }  # fmt: skip
        return r

    def dup(self, table: str, key: str) -> bool:
        s = self.seen.setdefault(table, set())
        if key in s:
            self.stats[f"duplicate_keys_{table}"] += 1
            return True
        s.add(key)
        return False

    def add(self, model, rows: list[dict]) -> None:
        if not self.write:
            return
        b = self.batches[model]
        b.extend(rows)
        if len(b) >= BATCH:
            self.flush(model)

    def flush(self, model) -> None:
        b = self.batches[model]
        if b and self.write:
            key = {NonprofitFinancial: "observation_key", NonprofitCompBand: "return_key",
                   NonprofitGrant: "grant_key"}[model]  # fmt: skip
            upsert(self.db, model, b, [key])
        self.batches[model] = []

    def sample(self, rkey) -> dict | None:
        return self.collected.setdefault(rkey, {}) if rkey in self.wanted else None


def _read_year(state: _Year, cache: Path, files: dict, limit: int | None) -> None:
    st, cite = state.stats, state.cite

    def rows(table, keep=None):
        name = files.get(table)
        if not name:
            st[f"missing_table_{table}"] += 1
            return
        n = 0
        for r in _rows(cache / name, keep):
            n += 1
            st[f"rows_read_{table}"] += 1
            st["rows_read"] += 1
            yield name, r
            if limit and n >= limit:
                break

    for name, r in rows("financial_section_a_b_and_c"):
        k = _key(r, st, state.year, "financial_section_a_b_and_c")
        if not k or state.dup("general", k[0]):
            continue
        rkey, bn, fpe, form = k
        ret = state.ret(rkey, bn, fpe, form, name)
        areas = []
        for i in (1, 2, 3):
            code = text(r.get(f"Program #{i} Code"))
            if code:
                areas.append({"code": code, "pct": integer(r.get(f"Program #{i} %"))})
        ret["program_areas"] = areas or None
        ret["details"].update({f: text(r.get(f)) for f in GENERAL_FLAGS if text(r.get(f))})
        ret["row_hashes"]["general"] = row_hash(r.values())

    for name, r in rows("financial_d_and_schedule_6"):
        k = _key(r, st, state.year, "financial_d_and_schedule_6")
        if not k or state.dup("financial", k[0]):
            continue
        rkey, bn, fpe, form = k
        ret = state.ret(rkey, bn, fpe, form, name)
        ret["section_used"] = text(r.get("Section Used"))
        ret["source_file"] = name
        if text(r.get("4020")):
            ret["details"]["4020"] = text(r.get("4020"))
        ret["row_hashes"]["financial"] = row_hash(r.values())
        obs = _financial_rows(rkey, bn, fpe, r, cite, name)
        st["financial_observations"] += len(obs)
        st[f"returns_section_{ret['section_used']}"] += 1
        st[f"returns_form_{form}"] += 1
        for o in obs:
            if o["concept"]:
                st[f"concept_{o['concept']}"] += 1
        state.add(NonprofitFinancial, obs)
        s = state.sample(rkey)
        if s is not None:
            s["financials"] = obs

    for name, r in rows("schedule_3_compensation"):
        k = _key(r, st, state.year, "schedule_3_compensation")
        if not k or state.dup("comp", k[0]):
            continue
        rkey, bn, fpe, form = k
        state.ret(rkey, bn, fpe, form, name)
        row, employees = _comp(rkey, bn, fpe, r, cite, name)
        st["comp_bands"] += 1
        state.add(NonprofitCompBand, [row])
        if employees:
            st["concept_employees"] += 1
            state.add(NonprofitFinancial, [employees])
        s = state.sample(rkey)
        if s is not None:
            s["comp_bands"] = row
            if employees:
                s.setdefault("financials", []).append(employees)

    for name, r in rows("qualified_donees"):
        k = _key(r, st, state.year, "qualified_donees")
        if not k:
            continue
        rkey, bn, fpe, form = k
        g = _grant(rkey, bn, fpe, r, cite, name)
        if state.dup("grants", g["grant_key"]):
            continue
        state.ret(rkey, bn, fpe, form, name)
        st["grants"] += 1
        state.add(NonprofitGrant, [g])
        s = state.sample(rkey)
        if s is not None:
            s["grants_count"] = s.get("grants_count", 0) + 1
            if len(s.setdefault("grants_first_3", [])) < 3:
                s["grants_first_3"].append(g)

    counts: Counter = Counter()
    for _name, r in rows("directors", keep={"BN", "FPE", "Form ID"}):
        k = _key(r, st, state.year, "directors")
        if k:
            counts[k[0]] += 1
    for rkey, n in counts.items():
        if rkey in state.returns:
            state.returns[rkey]["director_count"] = n
        else:
            st["directors_without_return"] += 1

    orgs: list[dict] = []
    for name, r in rows("ident"):
        o = _org(r, state.year, cite, name)
        if o is None:
            st["rows_rejected"] += 1
            st["rows_rejected_ident"] += 1
            continue
        if state.dup("ident", o["np_key"]):
            continue
        st["charities"] += 1
        if state.write:
            orgs.append({**o, "first_detected_at": state.now, "processed_at": state.now})
            if len(orgs) >= BATCH:
                _write_orgs(state.db, orgs)
                orgs = []
        for rkey in state.wanted:
            if rkey.startswith(f"cra:{o['bn']}:") and rkey in state.collected:
                state.collected[rkey]["identity"] = o
    if state.write and orgs:
        _write_orgs(state.db, orgs)
    with_ident = state.seen.get("ident", set())
    st["returns_without_ident"] += sum(
        r["np_key"] not in with_ident for r in state.returns.values()
    )


def _pick(cache: Path, years: list[int], n: int, seed: int, limit: int | None) -> set[str]:
    """A seeded random sample of return keys across the years, half Section D, half
    Schedule 6 (the hand-check gate stratifies on it)."""
    by_section = {"D": Sampler(n // 2, seed), "6": Sampler(n - n // 2, seed + 1)}
    for year in years:
        name = year_files(cache, year).get("financial_d_and_schedule_6")
        if not name:
            continue
        for i, r in enumerate(_rows(cache / name, {"BN", "FPE", "Form ID", "Section Used"})):
            if limit and i >= limit:
                break
            k = _key(r, Counter(), year)
            sec = text(r.get("Section Used"))
            if k and sec in by_section:
                by_section[sec].add(k[0])
    return {k for s in by_section.values() for k in s.items}


def load(
    db: Session | None,
    cache: Path,
    years: list[int] | None = None,
    *,
    dry_run: bool = False,
    limit: int | None = None,
    sample_size: int = 30,
    seed: int = 20261206,
) -> dict:
    """Read the CRA years from the cache; unless dry_run, replace each year's rows (idempotent).
    limit caps the rows read per file. Returns counts per year and a stratified seeded sample of
    returns (identity, financial observations, bands, director count, first gifts)."""
    years = years or sorted(DATASETS)
    write = not dry_run
    if write and db is None:
        raise ValueError("a write needs a database session")
    wanted = _pick(cache, years, sample_size, seed, limit) if sample_size else set()
    out_years, samples = [], []
    total: Counter = Counter()
    for year in years:
        files = year_files(cache, year)
        if not files:
            out_years.append({"year": year, "missing": True})
            continue
        cite, now = citation(year), datetime.now(UTC)
        stats: Counter = Counter()
        state = _Year(db, write, year, cite, now, stats, wanted)
        if write:  # the release replaces the year's child rows
            for model in (NonprofitFinancial, NonprofitCompBand, NonprofitGrant):
                db.execute(delete(model).where(model.citation == cite))
        _read_year(state, cache, files, limit)
        for model in list(state.batches):
            state.flush(model)
        rets = list(state.returns.values())
        stats["returns"] = len(rets)
        stats["returns_with_directors"] = sum(r["director_count"] is not None for r in rets)
        for r in rets:
            r["details"] = dumps(r["details"])
            r["row_hashes"] = dumps(r["row_hashes"])
            r["program_areas"] = dumps(r["program_areas"])
            if r["return_key"] in state.collected:
                state.collected[r["return_key"]]["return"] = dict(r)
        if write:
            for i in range(0, len(rets), BATCH):
                part = [
                    {**r, "first_detected_at": now, "processed_at": now}
                    for r in rets[i : i + BATCH]
                ]
                upsert(db, NonprofitReturn, part, ["return_key"])
            res = db.execute(
                update(NonprofitReturn)
                .where(NonprofitReturn.citation == cite, NonprofitReturn.processed_at < now)
                .values(quality_status="not_in_latest_release")
            )
            stats["not_in_latest_release"] = res.rowcount or 0
            for table, name in files.items():
                read, rejected = stats[f"rows_read_{table}"], stats[f"rows_rejected_{table}"]
                fstats = {"rows_read": read, "rows_loaded": read - rejected,
                          "rows_rejected": rejected}  # fmt: skip
                record_file(db, cache, name, "cra", release(year), cite, ATTRIBUTION, fstats)
        stats["rows_loaded"] = stats["rows_read"] - stats["rows_rejected"]
        for rkey, s in state.collected.items():
            samples.append({"return_key": rkey, "year": year, "citation": cite, **s})
        out_years.append({"year": year, "citation": cite, "files": files, **stats})
        total.update(stats)
    return {
        "source": "cra",
        "write": write,
        "years": out_years,
        "stats": dict(total),
        "sample": [_clean(s) for s in samples],
    }


def _clean(item):
    if isinstance(item, dict):
        return {k: _clean(v) for k, v in item.items()}
    if isinstance(item, list):
        return [_clean(v) for v in item]
    if isinstance(item, (date, datetime)):
        return item.isoformat()
    if item is not None and not isinstance(item, (str, int, float, bool)):
        return str(item)
    return item
