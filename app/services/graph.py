"""G-1 knowledge graph (docs/contracts/graph.md): typed nodes and cited edges from the tables the
API already serves. No scores of any kind: nodes are ordered by their edge count in the response
(a count), and a capped edge kind keeps its largest positions by a filed figure or its most
recent filings (`kept_by`). People are name, CIK and roles as filed; never a place or address."""

from __future__ import annotations

import hashlib
import json
import re
from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import (
    BeneficialOwner,
    Company,
    CoverSecurity,
    Filing,
    Filing13F,
    Form25Notice,
    InsiderFiling,
    IssuerCusip,
    ListedInstrument,
    Market,
    Nonprofit,
    NportFund,
    NportHolding,
    Subsidiary,
)
from app.services import cover_securities as cs
from app.services.sec_client import filing_index_url

MAX_LIMIT = 300
PUBLIC_LIMIT = 100
MAX_HOPS = 4
MAX_PATHS = 5
INSIDER_YEARS = 2  # a role ends two years after its last filing (insiders.CURRENT_YEARS)
NODE_KINDS = ("company", "person", "fund", "security", "place", "nonprofit", "org", "venue")
EDGE_KINDS = ("officer_of", "director_of", "ten_pct_owner_of", "holds", "fund_holds",
              "subsidiary_of", "activist_stake", "issues", "listed_on", "located_in", "operates_in",
              "same_ein")  # fmt: skip
ROLE_EDGES = (("is_officer", "officer_of"), ("is_director", "director_of"),
              ("is_ten_percent_owner", "ten_pct_owner_of"))  # fmt: skip
US_STATES = set(
    "AL AK AZ AR CA CO CT DE DC FL GA HI ID IL IN IA KS KY LA ME MD MA MI MN MS MO MT NE NV NH "
    "NJ NM NY NC ND OH OK OR PA RI SC SD TN TX UT VT VA WA WV WI WY PR".split()
)
PERIODIC_FORMS = ("10-K", "10-K/A", "10-Q", "10-Q/A", "20-F", "40-F", "8-K")
NOTES = [
    "Each edge is cited to the SEC filing it comes from (an sec.gov/Archives index page); open "
    "it to check the relationship. Nothing here is inferred, scored or ranked.",
    "edge_count is the number of a node's edges in this response, not a measure of importance.",
    "People are shown by name, SEC CIK and their roles as filed; never a place or address.",
]
# the longest node id the graph serves or accepts: every family's longest id under _ID fits (the
# longest, a 12(b) class keyed by its title: "security:" + 10 digits + ":cls:" + 64, 88
# characters; ui, 14 Dec: Microsoft's common stock, 68, was served and then refused at 60)
NODE_ID_MAX = 100
_ID = re.compile(
    r"^(?:company:(?P<company>\d{1,10})|person:(?P<person>\d{1,10})|"
    r"fund:(?P<fund>\d{1,10}|S\d{9})|security:(?P<isin>[A-Z]{2}[A-Z0-9]{9}\d)|"
    r"security:(?P<f25cik>\d{1,10}):(?P<f25acc>\d{10}-\d{2}-\d{6})|"
    r"security:(?P<clscik>\d{1,10}):cls:(?P<clskey>[A-Za-z0-9-]{1,64})|"
    r"place:(?P<place>[A-Z]{2}(?:-[A-Z0-9]{1,3})?)|venue:(?P<venue>[A-Z0-9]{4})|nonprofit:(?P<np>us:\d{9}|ca:\d{9}RR\d{4})|"
    r"org:(?P<orgcik>\d{1,10})(?::(?P<orgsid>s[0-9a-f]{12}))?)$"
)


class BadNode(ValueError):
    """A malformed node id (422)."""


class NodeNotFound(LookupError):
    """A well-formed id that names nothing here (404)."""


def _cik(s: str) -> str:
    return s.zfill(10)


def parse(node_id: str) -> tuple[str, dict]:
    m = _ID.match((node_id or "").strip())
    if not m:
        raise BadNode(node_id)
    g = {k: v for k, v in m.groupdict().items() if v is not None}
    kind = node_id.split(":", 1)[0]
    return kind, g


def citation(cik: str, acc: str, form: str | None, filed: date | None, url: str | None = None,
             other: str | None = None) -> dict:  # fmt: skip
    out = {"form": form, "filed_date": filed.isoformat() if filed else None,
           "accession_number": acc, "url": url or filing_index_url(cik, acc)}  # fmt: skip
    if other:
        out["other"] = other
    return out


def _iso(d) -> str | None:
    return d.isoformat() if d else None


def edge(kind: str, source: str, target: str, cite: dict, since=None, until=None,
         last_seen=None, **attrs) -> dict:  # fmt: skip
    return {"id": f"e_{kind}:{source}>{target}", "kind": kind, "source": source,
            "target": target, "since": _iso(since), "until": _iso(until),
            "last_seen": _iso(last_seen), "attrs": {k: v for k, v in attrs.items()
                                                    if v is not None},
            "citation": cite, "derived": False}  # fmt: skip


class Ctx:
    """One request's database, date and caches (company names, CUSIP map)."""

    def __init__(self, db: Session, as_of: date | None):
        self.db = db
        self.as_of = as_of
        self.today = as_of or date.today()
        self.keep_ended = False  # history reads ended edges too; the plain graph never shows them
        self._companies: dict[str, Company | None] = {}
        self._cusips: dict[str, list[str]] = {}
        self._cusip_cik: dict[str, str] | None = None
        self._subs: dict[str, dict | None] = {}
        self._subnums: dict[tuple, dict] = {}
        self._departures: set[str] | None = None
        self._is13f: dict[str, bool] = {}
        self._pre: set[str] = set()  # companies whose rows below were read in one go
        self._ins: dict[str, list] = {}
        self._bo: dict[str, list] = {}
        self._f25: dict[str, list] = {}
        self._cover: dict[tuple, tuple] = {}  # (cik, as_of) -> 12(b) classes, matched Form 25s
        self._named: dict[str, Company] = {}
        self._np_by_ein: dict[str, list] = {}
        self._own: dict[str, list] = {}  # owner CIK -> insider rows (people, orgs, managers)
        self._held: dict[str, list] = {}  # holder CIK -> 13D/G rows naming it

    def prefetch_owners(self, ciks) -> None:
        """The second ring's people, organisations and managers: their insider rows and the
        13D/G rows naming them, in one query each."""
        want = [c for c in dict.fromkeys(ciks) if c not in self._own]
        if not want:
            return
        for c in want:
            self._own[c], self._held[c] = [], []
        d = self.as_of
        q = select(
            InsiderFiling.issuer_cik,
            InsiderFiling.owner_cik,
            InsiderFiling.owner_name,
            InsiderFiling.is_director,
            InsiderFiling.is_officer,
            InsiderFiling.is_ten_percent_owner,
            InsiderFiling.officer_title,
            InsiderFiling.not_subject_sec16,
            InsiderFiling.accession_number,
            InsiderFiling.form_type,
            InsiderFiling.filing_date,
        ).where(InsiderFiling.owner_cik.in_(want))
        if d:
            q = q.where(InsiderFiling.filing_date <= d)
        for r in self.db.execute(q.order_by(InsiderFiling.filing_date,
                                            InsiderFiling.accession_number,
                                            InsiderFiling.owner_cik)):  # fmt: skip
            self._own[r.owner_cik].append(r)
        q = select(BeneficialOwner).where(BeneficialOwner.holder_cik.in_(want)
                                          | BeneficialOwner.filer_cik.in_(want))  # fmt: skip
        if d:
            q = q.where(BeneficialOwner.filing_date <= d)
        for r in self.db.scalars(q.order_by(BeneficialOwner.filing_date,
                                            BeneficialOwner.accession_number,
                                            BeneficialOwner.position)):  # fmt: skip
            for c in {r.holder_cik, r.filer_cik} & set(want):
                self._held[c].append(r)

    def prefetch(self, ciks) -> None:
        """Read the second ring's company rows in one query per kind (insider filings, 13D/G
        rows, the latest Exhibit 21 list and its name matches, Form 25s, EIN matches) instead
        of one set of queries per company (G-1 depth 2)."""
        from app.services.company_graph import _companies_named

        want = [c for c in dict.fromkeys(ciks) if c not in self._pre]
        if not want:
            return
        self._pre.update(want)
        self.companies(want)
        for c in want:
            self._ins[c], self._bo[c], self._f25[c] = [], [], []
        db, d = self.db, self.as_of
        q = select(
            InsiderFiling.issuer_cik,
            InsiderFiling.owner_cik,
            InsiderFiling.owner_name,
            InsiderFiling.is_director,
            InsiderFiling.is_officer,
            InsiderFiling.is_ten_percent_owner,
            InsiderFiling.officer_title,
            InsiderFiling.not_subject_sec16,
            InsiderFiling.accession_number,
            InsiderFiling.form_type,
            InsiderFiling.filing_date,
        ).where(InsiderFiling.issuer_cik.in_(want))
        if d:
            q = q.where(InsiderFiling.filing_date <= d)
        for r in db.execute(
            q.order_by(
                InsiderFiling.filing_date, InsiderFiling.accession_number, InsiderFiling.owner_cik
            )
        ):
            self._ins[r.issuer_cik].append(r)
        q = select(BeneficialOwner).where(BeneficialOwner.subject_cik.in_(want))
        if d:
            q = q.where(BeneficialOwner.filing_date <= d)
        for r in db.scalars(
            q.order_by(
                BeneficialOwner.filing_date,
                BeneficialOwner.accession_number,
                BeneficialOwner.position,
            )
        ):
            self._bo[r.subject_cik].append(r)
        q = select(Form25Notice).where(Form25Notice.cik.in_(want))
        if d:  # as_of: what the filings showed by that date (PM, 10 Dec)
            q = q.where(Form25Notice.filing_date <= d)
        for n in db.scalars(q.order_by(Form25Notice.filing_date.desc())):
            self._f25[n.cik].append(n)
        q = (
            select(Subsidiary.cik, Subsidiary.accession_number, Subsidiary.filing_date)
            .where(Subsidiary.cik.in_(want))
            .distinct()
        )
        if d:
            q = q.where(Subsidiary.filing_date <= d)
        latest: dict[str, tuple] = {}
        for cik, acc, filed in db.execute(q):
            if cik not in latest or (filed, acc) > (latest[cik][1], latest[cik][0]):
                latest[cik] = (acc, filed)
        rows: dict[str, list] = defaultdict(list)
        if latest:
            for r in db.scalars(select(Subsidiary).where(
                    Subsidiary.accession_number.in_([a for a, _ in latest.values()]),
                    Subsidiary.cik.in_(list(latest))).order_by(Subsidiary.position)):  # fmt: skip
                if latest[r.cik][0] == r.accession_number:
                    rows[r.cik].append(r)
        from app.services.subsidiary_hide import view

        for c in want:
            raw = rows.get(c)
            rs = view(raw) if raw else None
            self._subs[c] = None if not raw else {
                "accession_number": raw[0].accession_number, "filing_date": raw[0].filing_date,
                "rows": rs, "form_type": raw[0].form_type, "exhibit": raw[0].exhibit,
                "source_url": raw[0].source_url}  # fmt: skip
        self._named.update(_companies_named(db, [r.name for rs in rows.values() for r in rs]))
        eins = {c.ein for c in self.companies(want).values() if c.ein}
        if eins:
            for np in db.scalars(select(Nonprofit).where(Nonprofit.ein.in_(list(eins)))):
                self._np_by_ein.setdefault(np.ein, []).append(np)

    def holders(self, cik: str) -> list[dict]:
        """beneficial_owners.holders(cik), from the prefetched rows when there are some."""
        from app.services import beneficial_owners as bo

        if cik not in self._pre:
            return bo.holders(self.db, cik, self.as_of)
        by_acc: dict[str, list] = {}
        for r in self._bo[cik]:
            by_acc.setdefault(r.accession_number, []).append(r)
        latest: dict[str, list] = {}
        for rows in by_acc.values():  # filing date order: later filings replace earlier ones
            main = bo._main(rows)
            latest[rows[0].filer_cik or main.holder_cik or main.holder_name.lower()] = rows
        out = []
        for rows in latest.values():
            main = bo._main(rows)
            pct = max((r.percent for r in rows if r.percent is not None), default=None)
            if pct is not None and pct < bo.THRESHOLD:
                continue
            out.append({"name": main.holder_name, "cik": main.holder_cik or rows[0].filer_cik,
                        "holder_type": main.holder_type,
                        "percent": float(pct) if pct is not None else None,
                        "form_type": rows[0].form_type, "filing_date": rows[0].filing_date,
                        "accession_number": rows[0].accession_number,
                        "source_url": rows[0].source_url})  # fmt: skip
        out.sort(key=lambda h: -(h["percent"] or 0))
        return out

    def filed_ends(self, issuer: str) -> dict:
        """G-1d part 2: {owner CIK: [filed_ends.End]} for an issuer with 8-K changes on file."""
        if issuer not in self.with_departures():
            return {}
        cache = self.__dict__.setdefault("_filed_ends", {})
        if issuer not in cache:
            from app.services import filed_ends

            cache[issuer] = filed_ends.ends(self.db, issuer)
        return cache[issuer]

    def with_departures(self) -> set[str]:
        """Issuers with any 8-K officer change on file (the departure check runs only there)."""
        if self._departures is None:
            from app.db.models import OfficerChange

            self._departures = set(self.db.scalars(select(OfficerChange.cik).distinct()))
        return self._departures

    def filers_13f(self, ciks) -> set[str]:
        """Which of these CIKs file 13Fs, read once per request for the CIKs not seen yet."""
        want = [c for c in set(ciks) if c not in self._is13f]
        for i in range(0, len(want), 1000):
            got = set(
                self.db.scalars(
                    select(Filing13F.filer_cik)
                    .distinct()
                    .where(Filing13F.filer_cik.in_(want[i : i + 1000]))
                )
            )
            for c in want[i : i + 1000]:
                self._is13f[c] = c in got
        return {c for c in set(ciks) if self._is13f.get(c)}

    def subsidiary_list(self, cik: str) -> dict | None:
        from app.services import subsidiaries

        if cik not in self._subs:
            self._subs[cik] = subsidiaries.latest(self.db, cik, self.as_of)
        return self._subs[cik]

    def sub_ids(self, cik: str, full: bool = False) -> dict[str, tuple[str, Subsidiary]]:
        """subsidiary_ids; today (no as_of) the latest list alone gives the ids of the names on
        it, without reading the older lists."""
        full = full or self.as_of is not None
        key = (cik, full)
        if key not in self._subnums:
            if full:
                self._subnums[key] = subsidiary_ids(self.db, cik)
            else:
                lst = self.subsidiary_list(cik)
                nums: dict[str, tuple[int, Subsidiary]] = {}
                for r in lst["rows"] if lst else []:
                    nums.setdefault(sub_key(r.name), (sub_sid(sub_key(r.name)), r))
                self._subnums[key] = nums
        return self._subnums[key]

    def companies(self, ciks) -> dict[str, Company]:
        want = [c for c in set(ciks) if c not in self._companies]
        for i in range(0, len(want), 1000):
            for c in self.db.scalars(select(Company).where(Company.cik.in_(want[i : i + 1000]))):
                self._companies[c.cik] = c
        for c in want:
            self._companies.setdefault(c, None)
        return {c: self._companies[c] for c in set(ciks) if self._companies.get(c) is not None}

    def cusips(self, cik: str) -> list[str]:
        if cik not in self._cusips:
            self._cusips[cik] = list(self.db.scalars(
                select(IssuerCusip.cusip).where(IssuerCusip.cik == cik)))  # fmt: skip
        return self._cusips[cik]

    def cusip_cik(self) -> dict[str, str]:
        if self._cusip_cik is None:
            from app.services import fund_managers

            self._cusip_cik = fund_managers._ciks(self.db)
        return self._cusip_cik


# -- nodes -------------------------------------------------------------------------------------


def company_node(c: Company) -> dict:
    return {
        "id": f"company:{c.cik}",
        "kind": "company",
        "label": c.legal_name,
        "attrs": {k: v for k, v in (("ticker", c.ticker), ("sic_code", c.sic_code)) if v},
    }


def person_node(cik: str, name: str) -> dict:
    from app.services.insiders import display_name

    return {"id": f"person:{cik}", "kind": "person", "label": display_name(name),
            "attrs": {"name_as_filed": name}}  # fmt: skip


def owner_node(ctx: Ctx, cik: str, name: str) -> dict:
    """A reporting owner: a company here, else an organisation (by its name), else a person."""
    from app.services.insiders import is_entity

    comp = ctx.companies([cik]).get(cik)
    if comp is not None:
        return company_node(comp)
    if is_entity(name):
        return {"id": f"org:{cik}", "kind": "org", "label": name, "attrs": {}}
    return person_node(cik, name)


def place_node(code: str) -> dict:
    return {"id": f"place:{code}", "kind": "place", "label": code, "attrs": {}}


# G-1f (PM, 17 Dec 2026): venues as nodes, venue:<MIC>. The nine US MICs the 12(b) covers name
# (cover_securities.EXCHANGE_MIC), as the ISO 10383 list names them (iso20022.org, list published
# 14 Dec 2026): MIC -> (name, operating MIC). Every other venue is a `markets` row (the FIRDS and
# TSX registry, app/services/markets/venues.py).
US_VENUES = {
    "XNYS": ("NEW YORK STOCK EXCHANGE, INC.", "XNYS"),
    "XNAS": ("NASDAQ - ALL MARKETS", "XNAS"),
    "XASE": ("NYSE AMERICAN LLC", "XNYS"),
    "ARCX": ("NYSE ARCA", "XNYS"),
    "XCIS": ("NYSE NATIONAL, INC.", "XNYS"),
    "XCHI": ("NYSE TEXAS, INC.", "XNYS"),
    "BATS": ("CBOE BZX U.S. EQUITIES EXCHANGE", "XCBO"),
    "XCBO": ("CBOE GLOBAL MARKETS INC.", "XCBO"),
    "XBOS": ("NASDAQ TEXAS", "XNAS"),
}
ISO_10383 = "ISO 10383 market identifier codes (the MIC's country)"


def venue_info(db: Session, mic: str | None) -> tuple[str, str | None, str] | None:
    """(name, operating MIC, country) of a venue, or None when the MIC is not one we know."""
    if not mic:
        return None
    if mic in US_VENUES:
        name, op = US_VENUES[mic]
        return name, op, "US"
    m = db.scalar(select(Market).where(Market.mic == mic))
    return (m.name, m.operating_mic, m.country) if m is not None else None


def venue_node(mic: str, info: tuple[str, str | None, str]) -> dict:
    name, op, country = info
    attrs = {"mic": mic, **({"operating_mic": op} if op and op != mic else {}), "country": country}
    return {"id": f"venue:{mic}", "kind": "venue", "label": name, "attrs": attrs}


def operates_in_edge(mic: str, country: str) -> dict:
    """A venue operates in its country, as ISO 10383 gives it (not an address)."""
    cite = {"form": None, "filed_date": None, "accession_number": None, "url": None,
            "other": ISO_10383}  # fmt: skip
    return edge("operates_in", f"venue:{mic}", f"place:{country}", cite)


def venues_in(db: Session, country: str) -> list:
    """The venues operating in a country: the markets registry's, and the US MICs for US."""
    mics = [m.mic for m in db.scalars(select(Market).where(Market.country == country)
                                      .order_by(Market.mic))]  # fmt: skip
    if country == "US":
        mics = sorted(set(mics) | set(US_VENUES))
    out = []
    for mic in mics:
        info = venue_info(db, mic)
        if info is not None:
            out.append((operates_in_edge(mic, country), venue_node(mic, info)))
    return out


def listing_target(db: Session, mic: str | None) -> tuple[str, dict]:
    """(target id, node) of a listed_on edge: the venue when its MIC is known, else the US."""
    info = venue_info(db, mic)
    if info is None:
        return "place:US", place_node("US")
    return f"venue:{mic}", venue_node(mic, info)


def resolve(ctx: Ctx, node_id: str) -> dict:
    """The node an id names, or NodeNotFound."""
    kind, g = parse(node_id)
    db = ctx.db
    if kind == "company":
        c = ctx.companies([_cik(g["company"])]).get(_cik(g["company"]))
        if c is None:
            raise NodeNotFound(node_id)
        return company_node(c)
    if kind == "person":
        cik = _cik(g["person"])
        name = db.scalar(select(InsiderFiling.owner_name).where(InsiderFiling.owner_cik == cik)
                         .order_by(InsiderFiling.filing_date.desc()).limit(1))  # fmt: skip
        if name is None:
            raise NodeNotFound(node_id)
        return person_node(cik, name)
    if kind == "org":
        if g.get("orgsid"):
            parent = _cik(g["orgcik"])
            r = next((row for sid, row in subsidiary_ids(db, parent).values()
                      if sid == g["orgsid"]), None)  # fmt: skip
            if r is None:
                raise NodeNotFound(node_id)
            return {"id": node_id, "kind": "org", "label": _unnumbered(r.name),
                    "attrs": _sub_attrs(r)}  # fmt: skip
        cik = _cik(g["orgcik"])
        name = (db.scalar(select(InsiderFiling.owner_name).where(InsiderFiling.owner_cik == cik)
                          .limit(1))
                or db.scalar(select(BeneficialOwner.holder_name)
                             .where(BeneficialOwner.holder_cik == cik).limit(1)))  # fmt: skip
        if name is None:
            raise NodeNotFound(node_id)
        return {"id": f"org:{cik}", "kind": "org", "label": name, "attrs": {}}
    if kind == "fund":
        key = g["fund"]
        if key.startswith("S"):
            f = db.scalar(select(NportFund).where(NportFund.series_id == key)
                          .order_by(NportFund.report_date.desc()).limit(1))  # fmt: skip
            if f is None:
                raise NodeNotFound(node_id)
            return {
                "id": f"fund:{key}",
                "kind": "fund",
                "label": f.series_name or key,
                "attrs": {"fund_kind": "series", "registrant_cik": f.registrant_cik},
            }
        cik = _cik(key)
        name = db.scalar(select(Filing13F.filer_name).where(Filing13F.filer_cik == cik)
                         .order_by(Filing13F.filing_date.desc()).limit(1))  # fmt: skip
        if name is None:
            raise NodeNotFound(node_id)
        return {
            "id": f"fund:{cik}",
            "kind": "fund",
            "label": name,
            "attrs": {"fund_kind": "manager"},
        }
    if kind == "security":
        if g.get("isin"):
            li = db.scalar(select(ListedInstrument).where(ListedInstrument.isin == g["isin"])
                           .limit(1))  # fmt: skip
            if li is None:
                raise NodeNotFound(node_id)
            return {
                "id": node_id,
                "kind": "security",
                "label": li.short_name or li.isin,
                "attrs": {"isin": li.isin},
            }
        if g.get("clscik"):
            cls = cover_class(ctx, _cik(g["clscik"]), node_id)
            if cls is None:
                raise NodeNotFound(node_id)
            return cover_security_node(cls)
        n = db.get(Form25Notice, g["f25acc"])
        if n is None or n.cik != _cik(g["f25cik"]):
            raise NodeNotFound(node_id)
        return security_f25_node(n)
    if kind == "place":
        code = g["place"]
        if code.startswith("US-") and code[3:] not in US_STATES:
            raise NodeNotFound(node_id)
        return place_node(code)
    if kind == "venue":
        info = venue_info(db, g["venue"])
        if info is None:
            raise NodeNotFound(node_id)
        return venue_node(g["venue"], info)
    if kind == "nonprofit":
        np = db.get(Nonprofit, g["np"])
        if np is None:
            raise NodeNotFound(node_id)
        return nonprofit_node(np)
    raise BadNode(node_id)


# rule 12d2-2(a)(1)-(4): the class was called for redemption, redeemed or paid at maturity,
# substituted (a merger or conversion) or its rights extinguished; (b) exchange removal and (c)
# issuer withdrawal are delistings only, and the security still exists (PM SME, 10 Dec)
def class_ceased(n: Form25Notice) -> bool:
    """A Form 25 that ends the security itself, not only its listing (cover_securities.ceased:
    one rule for the Form 25 classes and the 12(b) cover classes)."""
    return cs.ceased(n.rule_provision)


def f25_issues_edge(n: Form25Notice, source: str, target: str) -> dict | None:
    """as_of is what the filings we hold showed by that date (PM, 10 Dec). A Form 25 is the
    first filing we hold that names its class, so the class is shown from the Form 25's filed
    date (since; history's from_basis first_loaded), and never before it. A class that ceased
    under 12d2-2(a)(1)-(4) had ended by that filing: no edge on any date. The listing a Form 25
    removes was never shown by an earlier filing we hold, so no listed_on edge comes from it
    (G-1g reads the 10-K/10-Q cover's 12(b) classes for real listing spans)."""
    if class_ceased(n):
        return None
    cite = citation(n.cik, n.accession_number, n.form_type, n.filing_date)
    return edge("issues", source, target, cite, since=n.filing_date, last_seen=n.filing_date)


def cover_classes(ctx: Ctx, cik: str, as_of: date | None) -> tuple[list, set[str]]:
    """(12(b) classes, accessions of the Form 25s matched to one) from a company's 10-K and 10-Q
    covers and Form 25s filed by as_of (G-1g; app/services/cover_securities.py). as_of None
    reads them all (history: every span)."""
    key = (cik, as_of)
    if key not in ctx._cover:
        q = select(CoverSecurity).where(CoverSecurity.cik == cik)
        n = select(Form25Notice).where(Form25Notice.cik == cik)
        if as_of:
            q = q.where(CoverSecurity.filed_date <= as_of)
            n = n.where(Form25Notice.filing_date <= as_of)
        covers: dict[str, dict] = {}
        for r in ctx.db.scalars(q.order_by(CoverSecurity.accession_number, CoverSecurity.context)):
            c = covers.setdefault(r.accession_number, {
                "accession_number": r.accession_number, "form_type": r.form_type,
                "filed_date": r.filed_date, "classes": []})  # fmt: skip
            c["classes"].append((r.title, r.symbol, r.exchange))
        notices = list(ctx.db.scalars(n.order_by(Form25Notice.filing_date)))
        # the 15-month rule: the issuer's periodic reports, and the day its filing list is known
        # whole to (its last fetch, or as_of if earlier)
        rq = select(Filing.filing_date).where(Filing.cik == cik,
                                              Filing.form_type.in_(cs.REPORT_FORMS),
                                              Filing.filing_date.is_not(None))  # fmt: skip
        if as_of:
            rq = rq.where(Filing.filing_date <= as_of)
        fetched = ctx.db.scalar(select(Company.last_successful_fetch_at).where(Company.cik == cik))
        known = fetched.date() if fetched else None
        if known and as_of:
            known = min(known, as_of)
        classes, unmatched = cs.class_history(cik, list(covers.values()), notices, citation,
                                              reports=list(ctx.db.scalars(rq)),
                                              known_through=known)  # fmt: skip
        left = {x.accession_number for x in unmatched}
        ctx._cover[key] = (classes, {x.accession_number for x in notices} - left)
    return ctx._cover[key]


def cover_class(ctx: Ctx, cik: str, node_id: str):
    """The class as the covers filed by the request's date show it (its title and symbols then:
    never a later rename)."""
    return next((c for c in cover_classes(ctx, cik, ctx.as_of)[0] if c.id == node_id), None)


def cover_security_node(cls) -> dict:
    return {
        "id": cls.id,
        "kind": "security",
        "label": cls.title,
        "attrs": {"classes": [cls.category] if cls.category else [], "symbol": cls.symbol,
                  "symbols": [{"symbol": sym, "from": a.isoformat(), "to": b.isoformat()}
                              for sym, a, b in cls.symbols],
                  "source": "12(b) cover"},
    }  # fmt: skip


def cover_issues_edge(cik: str, cls, sp) -> dict:
    """issues from the 12(b) covers (G-1g): since the first cover listing the class, until a
    Form 25's effective date when one filed by the date ends it; cited to the last cover that
    listed it, last_seen its filed date."""
    return edge("issues", f"company:{cik}", cls.id, sp.last_cite, since=sp.frm, until=sp.to,
                last_seen=sp.last_listed, symbol=cls.symbol)  # fmt: skip


def cover_listed_edge(cls, sp) -> dict:
    """listed_on venue:<MIC>, one edge per exchange the covers name (G-1f), with the exchange as
    tagged, its MIC and the symbol. An exchange the fixed map does not know (none is stored, 17
    Dec 2026) points to place:US, its id carrying the exchange as tagged."""
    mic = cs.mic_of(sp.exchange)
    e = edge("listed_on", cls.id, f"venue:{mic}" if mic else "place:US", sp.last_cite,
             since=sp.frm, until=sp.to, last_seen=sp.last_listed, exchange=sp.exchange, mic=mic,
             symbol=cls.symbol)  # fmt: skip
    if not mic:
        e["id"] += "@" + sp.exchange
    return e


def security_f25_node(n: Form25Notice) -> dict:
    return {
        "id": f"security:{n.cik}:{n.accession_number}",
        "kind": "security",
        "label": n.description or "A class removed from listing (Form 25)",
        "attrs": {"classes": n.classes.split(",") if n.classes else []},
    }


def nonprofit_node(np: Nonprofit) -> dict:
    return {
        "id": f"nonprofit:{np.np_key}",
        "kind": "nonprofit",
        "label": np.legal_name,
        "attrs": {"country": np.country},
    }


# -- expanders: (edge, neighbour) pairs per edge kind, each list already in kept order ---------


def _insider_rows(ctx: Ctx, issuer: str | None = None, owner: str | None = None):
    if issuer and issuer in ctx._pre:
        return ctx._ins[issuer]
    if owner and owner in ctx._own:
        return ctx._own[owner]
    q = select(InsiderFiling.issuer_cik, InsiderFiling.owner_cik, InsiderFiling.owner_name,
               InsiderFiling.is_director, InsiderFiling.is_officer,
               InsiderFiling.is_ten_percent_owner, InsiderFiling.officer_title,
               InsiderFiling.not_subject_sec16, InsiderFiling.accession_number,
               InsiderFiling.form_type, InsiderFiling.filing_date,
               InsiderFiling.other_text)  # fmt: skip
    q = (
        q.where(InsiderFiling.issuer_cik == issuer)
        if issuer
        else q.where(InsiderFiling.owner_cik == owner)
    )
    if ctx.as_of:
        q = q.where(InsiderFiling.filing_date <= ctx.as_of)
    return ctx.db.execute(q.order_by(InsiderFiling.filing_date,
                                     InsiderFiling.accession_number,
                                     InsiderFiling.owner_cik)).all()  # fmt: skip


def box_ends(r) -> bool:
    """G-1d: a Form 4 or 5 that ticks "no longer subject to Section 16" ends every role its owner
    held at the issuer (PM, 11 Dec); Form 3 has no such box. Originals only: an amendment
    restates an earlier filing and is no dating event (box ticks on 4/A and 5/A are contradicted
    within a year 37.5% of the time, against 4.15% on originals)."""
    return bool(getattr(r, "not_subject_sec16", None)) and not (r.form_type or "").endswith("/A")


def no_longer_subject(rs: list, i: int) -> bool:
    """Whether the owner's rows at one issuer (date order) hold a box end at or after row i. The
    rows are those filed by as_of (_insider_rows), so a filing after as_of never counts. A filing
    after the box that shows a role again reopens it."""
    return any(box_ends(r) for r in rs[i:])


def filed_end(ctx: Ctx, issuer: str, owner: str, flag: str, last_shown) -> bool:
    """G-1d part 2: whether an 8-K-stated end (filed_ends) has ended the role by the date: its
    `to` (never before the citing filing) is on or before the date and after the last filing
    showing the role, which would otherwise have reopened it."""
    return any(flag in e.flags and last_shown < e.to <= ctx.today
               for e in ctx.filed_ends(issuer).get(owner, ()))  # fmt: skip


def _roles(ctx: Ctx, rows) -> list[tuple[str, str, str, dict, list]]:
    """[(issuer, owner, edge kind, latest row showing it, all rows showing it, the owner's latest
    row at the issuer)] for roles in force on the date: shown on a filing within two years, not
    ended by a later "no longer subject to Section 16" box (G-1d) and not ended by an 8-K. A
    later filing without the role's box does not end a role: filers tick these boxes
    inconsistently (20% of such drops are ticked again later; PM, 10 Dec)."""
    by_pair: dict[tuple, list] = defaultdict(list)
    for r in rows:
        by_pair[(r.issuer_cik, r.owner_cik)].append(r)
    out = []
    for (issuer, owner), rs in by_pair.items():
        for flag, kind in ROLE_EDGES:
            at = [i for i, r in enumerate(rs) if getattr(r, flag)]
            if not at or (ctx.today - rs[at[-1]].filing_date).days > 365 * INSIDER_YEARS:
                continue
            if no_longer_subject(rs, at[-1]):
                continue
            if filed_end(ctx, issuer, owner, flag, rs[at[-1]].filing_date):
                continue
            shown = [rs[i] for i in at]
            out.append((issuer, owner, kind, shown[-1], shown, rs[-1]))
    return out


def box_attrs(issuer: str, kind: str, latest) -> dict:
    """box_on_latest_filing: whether the owner's latest Form 3/4/5 at the issuer (by the date)
    ticks this role's box; when not, latest_filing cites it. A fact about that filing, not an
    end (PM, 10 Dec)."""
    flag = dict((k, f) for f, k in ROLE_EDGES)[kind]
    on = bool(getattr(latest, flag))
    return {"box_on_latest_filing": on, "latest_filing": None if on else citation(
        issuer, latest.accession_number, latest.form_type, latest.filing_date)}  # fmt: skip


def insiders_of(ctx: Ctx, cik: str) -> dict[str, list]:
    rows = _insider_rows(ctx, issuer=cik)
    roles = _roles(ctx, rows)
    ctx.companies({r[1] for r in roles})  # owners that are companies, in one query
    out: dict[str, list] = defaultdict(list)
    for issuer, owner, kind, last, shown, latest in sorted(  # newest first; owner breaks a tie
            roles, key=lambda x: (x[3].filing_date, x[1]), reverse=True):  # fmt: skip
        nb = owner_node(ctx, owner, last.owner_name)
        cite = citation(issuer, last.accession_number, last.form_type, last.filing_date)
        out[kind].append((edge(kind, nb["id"], f"company:{issuer}", cite,
                               since=shown[0].filing_date, last_seen=last.filing_date,
                               title=last.officer_title if kind == "officer_of" else None,
                               **box_attrs(issuer, kind, latest)), nb))  # fmt: skip
    return out


def roles_of(ctx: Ctx, owner: str, me: str) -> dict[str, list]:
    rows = _insider_rows(ctx, owner=owner)
    roles = _roles(ctx, rows)
    comps = ctx.companies({r[0] for r in roles})
    out: dict[str, list] = defaultdict(list)
    by_issuer: dict[str, list] = defaultdict(list)
    for r in roles:
        by_issuer[r[0]].append(r)
    for issuer, rs in by_issuer.items():
        comp = comps.get(issuer)
        if comp is None:
            continue
        for _, _, kind, last, shown, latest in rs:
            cite = citation(issuer, last.accession_number, last.form_type, last.filing_date)
            out[kind].append((edge(kind, me, f"company:{issuer}", cite,
                                   since=shown[0].filing_date, last_seen=last.filing_date,
                                   title=last.officer_title if kind == "officer_of" else None,
                                   **box_attrs(issuer, kind, latest)),
                              company_node(comp)))  # fmt: skip
    for kind in out:
        out[kind].sort(key=lambda p: (p[0]["last_seen"] or "", p[0]["target"]), reverse=True)
    return out


def holder_node(ctx: Ctx, h_cik: str | None, name: str, holder_type: str | None) -> dict | None:
    if not h_cik:
        return None
    comp = ctx.companies([h_cik]).get(h_cik)
    if comp is not None:
        return company_node(comp)
    if (holder_type or "").split(",")[0] == "IN":
        return person_node(h_cik, name)
    if ctx.filers_13f([h_cik]):
        return {
            "id": f"fund:{h_cik}",
            "kind": "fund",
            "label": name,
            "attrs": {"fund_kind": "manager"},
        }
    return {"id": f"org:{h_cik}", "kind": "org", "label": name, "attrs": {}}


def stakes_in(ctx: Ctx, cik: str) -> list:

    out = []
    hs = ctx.holders(cik)  # largest stake first
    ciks = {h["cik"] for h in hs if h["cik"]}
    ctx.companies(ciks)  # one query each, not one per holder
    ctx.filers_13f(ciks)
    for h in hs:
        nb = holder_node(ctx, h["cik"], h["name"], h["holder_type"])
        if nb is None:
            continue
        cite = citation(cik, h["accession_number"], h["form_type"], h["filing_date"],
                        h["source_url"])  # fmt: skip
        out.append((edge("activist_stake", nb["id"], f"company:{cik}", cite,
                         last_seen=h["filing_date"], form=h["form_type"], percent=h["percent"]),
                    nb))  # fmt: skip
    return out


def stakes_by(ctx: Ctx, holder_cik: str, me: str) -> list:
    """The holder's stakes: per subject company, its latest schedule (by the date) naming it as
    holder or filer; at or above the 13D/G threshold, as beneficial_owners.holders keeps them."""
    from app.services.beneficial_owners import THRESHOLD

    if holder_cik in ctx._held:
        rows = ctx._held[holder_cik]
    else:
        q = select(BeneficialOwner).where(
            (BeneficialOwner.holder_cik == holder_cik) | (BeneficialOwner.filer_cik == holder_cik)
        )
        if ctx.as_of:
            q = q.where(BeneficialOwner.filing_date <= ctx.as_of)
        rows = ctx.db.scalars(
            q.order_by(
                BeneficialOwner.filing_date,
                BeneficialOwner.accession_number,
                BeneficialOwner.position,
            )
        )
    latest: dict[str, list] = {}
    for r in rows:
        cur = latest.get(r.subject_cik)
        if cur is None or cur[0].accession_number != r.accession_number:
            if cur is None or (r.filing_date, r.accession_number) > (
                    cur[0].filing_date, cur[0].accession_number):  # fmt: skip
                latest[r.subject_cik] = [r]
        else:
            cur.append(r)
    comps = ctx.companies(latest)
    out = []
    for subject, rows in latest.items():
        comp = comps.get(subject)
        if comp is None:
            continue
        pct = max((float(r.percent) for r in rows if r.percent is not None), default=None)
        if pct is not None and pct < float(THRESHOLD):
            continue
        r0 = rows[0]
        cite = citation(subject, r0.accession_number, r0.form_type, r0.filing_date, r0.source_url)
        out.append((edge("activist_stake", me, f"company:{subject}", cite,
                         last_seen=r0.filing_date, form=r0.form_type, percent=pct),
                    company_node(comp)))  # fmt: skip
    out.sort(key=lambda p: (-(p[0]["attrs"].get("percent") or 0), p[0]["id"]))
    return out


def subsidiaries_of(ctx: Ctx, cik: str) -> list:
    from app.services import company_graph

    lst = ctx.subsidiary_list(cik)
    if not lst:
        return []
    nums = ctx.sub_ids(cik)
    firsts = {}  # name key -> its numbered row: one edge per subsidiary, matched by that row
    for r in lst["rows"]:
        firsts.setdefault(sub_key(r.name), r)
    matched = (
        ctx._named
        if cik in ctx._pre and ctx.as_of is None
        else company_graph._companies_named(ctx.db, [nums[k][1].name for k in firsts])
    )
    cite = citation(cik, lst["accession_number"], lst["form_type"], lst["filing_date"])
    out = []
    for k, r in firsts.items():
        n, first = nums[k]
        comp = matched.get(first.name)
        if comp is not None and comp.cik != cik:
            nb = company_node(comp)
        else:
            nb = {
                "id": f"org:{cik}:{n}",
                "kind": "org",
                "label": _unnumbered(r.name),
                "attrs": _sub_attrs(r),
            }
        out.append(
            (
                edge(
                    "subsidiary_of",
                    nb["id"],
                    f"company:{cik}",
                    cite,
                    last_seen=lst["filing_date"],
                    jurisdiction=r.jurisdiction,
                    read_corrected=getattr(r, "read_corrected", None),
                ),
                nb,
            )
        )
    return out


def _unnumbered(name: str) -> str:
    """An Exhibit 21 name without its list number ("1. Guardian Pharmacy of Arizona, LLC")."""
    return re.sub(r"^\s*\(?\d{1,4}[.)]\s+", "", name or "") or name


# trailing notes on an Exhibit 21 name that never tell two subsidiaries apart: ownership, status,
# (in)direct, footnote marks. A country, state, series or branch in parentheses is part of the
# name: "Honeywell Limited (Hong Kong)" is not "Honeywell Limited" (gate seed 20261258)
_SUB_NOTE = re.compile(
    r"(?:\s*(?:\([^()]*\d+(?:\.\d+)?\s*%[^()]*\)"  # (50%), (50% owned), (100% ownership)
    r"|\((?:dormant|inactive|non-operating|non-consolidated|superseded|shelf entity"
    r"|(?:in|under) (?:members' |creditors' )?(?:voluntary )?liquidation|in receivership"
    r"|dissolved(?: [\d/.-]+)?|(?:in)?direct(?:ly)?(?: (?:owned|held))?|wholly[- ]owned"
    r"|from [a-z]+ \d{1,2}, \d{4}|cont\.?|continued|note:[^()]*)\)"  # status, dates, notes
    r"|\(\d{1,2}\)|\([a-z]\)|\(\*+\)|\(#\)|\*+|#|[†‡]|\[(?:\d{1,2}|[a-z])\]))+\s*$",
    re.I,
)


def sub_key(name: str) -> str:
    """An Exhibit 21 name as matched across lists: without trailing notes, so "SUBSIDIARY LLC
    (indirect)" is the same subsidiary, and "Alpha Ltd (Australia)" is not "Alpha Ltd"."""
    from app.services.subsidiaries import _norm

    n = _SUB_NOTE.sub("", name or "")
    return _norm(n or name or "")


def sub_sid(key: str) -> str:
    """The id part of a listed subsidiary, org:<parent cik>:s<12 hex>: the first 12 hex of the
    SHA-256 of its name key (sub_key). The key is frozen: changing sub_key changes ids (PM)."""
    return "s" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:12]


def subsidiary_ids(db: Session, cik: str) -> dict[str, tuple[str, Subsidiary]]:
    """{name key: (sid, row)} over every Exhibit 21 list of the parent, as served (hidden rows
    left out, column swaps read back): org:<cik>:<sid> names one subsidiary on every date and after
    every new list (G-1e). row is the name's first row in the latest list holding it. Two keys of
    one parent sharing a sid refuse to build."""
    from app.services.subsidiary_hide import view

    lists: dict[str, list] = {}
    for r in db.scalars(select(Subsidiary).where(Subsidiary.cik == cik).order_by(
            Subsidiary.filing_date.desc(), Subsidiary.accession_number.desc(),
            Subsidiary.position)):  # fmt: skip
        lists.setdefault(r.accession_number, []).append(r)
    out: dict[str, tuple[str, Subsidiary]] = {}
    by_sid: dict[str, str] = {}
    for rows in lists.values():
        for r in view(rows):
            k = sub_key(r.name)
            if k in out:
                continue
            sid = sub_sid(k)
            if by_sid.setdefault(sid, k) != k:
                raise ValueError(f"subsidiary id collision under {cik}: {sid}")
            out[k] = (sid, r)
    return out


def _sub_attrs(r) -> dict:
    """An org node's attrs for a listed subsidiary: its jurisdiction as listed, and
    read_corrected when the row was read back from a column swap."""
    out = {"jurisdiction": r.jurisdiction} if r.jurisdiction else {}
    if getattr(r, "read_corrected", None):
        out["read_corrected"] = r.read_corrected
    return out


def parent_of(ctx: Ctx, parent: str, sid: str, me: str) -> list:

    lst = ctx.subsidiary_list(parent)
    comp = ctx.companies([parent]).get(parent)
    if not lst or comp is None:
        return []
    key = next((k for k, (s, _) in ctx.sub_ids(parent, full=True).items() if s == sid), None)
    if key is None or not any(sub_key(r.name) == key for r in lst["rows"]):
        return []
    cite = citation(parent, lst["accession_number"], lst["form_type"], lst["filing_date"])
    return [
        (
            edge("subsidiary_of", me, f"company:{parent}", cite, last_seen=lst["filing_date"]),
            company_node(comp),
        )
    ]


def managers_of(ctx: Ctx, cik: str) -> list:
    from app.services import fund_managers, thirteenf

    codes = ctx.cusips(cik)
    period = fund_managers.latest_quarter(ctx.db, ctx.as_of)
    if not codes or period is None:
        return []
    pos, _ = thirteenf.effective_positions(ctx.db, codes, period, ctx.as_of)
    out = []
    for filer, p in sorted(pos.items(), key=lambda kv: (-float(kv[1]["value_usd"]), kv[0])):
        f = p["filing"]
        nb = {
            "id": f"fund:{filer}",
            "kind": "fund",
            "label": p["name"],
            "attrs": {"fund_kind": "manager"},
        }
        cite = citation(filer, f.accession_number, f.form_type, f.filing_date)
        out.append((edge("holds", nb["id"], f"company:{cik}", cite, last_seen=f.filing_date,
                         quarter=period.isoformat(), shares=float(p["shares"]),
                         value_usd=float(p["value_usd"])), nb))  # fmt: skip
    return out


def portfolio_of(ctx: Ctx, filer: str, me: str) -> list:
    from app.services import fund_managers

    period = fund_managers.latest_quarter(ctx.db, ctx.as_of)
    if period is None:
        return []
    cur, _ = fund_managers.current_accessions(ctx.db, period, as_of=ctx.as_of, filer=filer)
    fs = cur.get(filer)
    if not fs:
        return []
    pos = fund_managers._positions(ctx.db, [f.accession_number for f in fs])
    cmap = ctx.cusip_cik()
    by_issuer: dict[str, dict] = {}
    for cusip, p in pos.items():
        issuer = cmap.get(cusip)
        if issuer:
            agg = by_issuer.setdefault(issuer, {"shares": 0.0, "value": 0.0})
            agg["shares"] += p["shares"]
            agg["value"] += p["value"]
    comps = ctx.companies(by_issuer)
    last = fs[-1]
    cite = citation(filer, last.accession_number, last.form_type, last.filing_date)
    out = [
        (
            edge(
                "holds",
                me,
                f"company:{i}",
                cite,
                last_seen=last.filing_date,
                quarter=period.isoformat(),
                shares=a["shares"],
                value_usd=a["value"],
            ),
            company_node(comps[i]),
        )
        for i, a in sorted(by_issuer.items(), key=lambda kv: -kv[1]["value"])
        if i in comps
    ]
    return out  # fmt: skip


NPORT_WINDOW_DAYS = 400  # a series' latest report within about five quarters of the date


def fund_holders_of(ctx: Ctx, cik: str) -> list:
    """Fund series holding the company on the date: each series' latest report filed by the
    date (within NPORT_WINDOW_DAYS), when that report holds this issuer; its largest line of
    the issuer, as filed. A series whose latest report no longer holds it has no edge."""
    from app.services.nport import _archives

    start = ctx.today - timedelta(days=NPORT_WINDOW_DAYS)
    held = (select(NportFund.series_id).join(NportHolding, NportHolding.accession_number
                                             == NportFund.accession_number)
            .where(NportHolding.cik == cik, NportFund.series_id.is_not(None),
                   NportFund.report_date >= start))  # fmt: skip
    if ctx.as_of:
        held = held.where(NportFund.filing_date <= ctx.as_of)
    series = list(set(ctx.db.scalars(held)))
    latest: dict[str, object] = {}
    for i in range(0, len(series), 1000):
        q = select(NportFund).where(NportFund.series_id.in_(series[i:i + 1000]),
                                    NportFund.report_date >= start)  # fmt: skip
        if ctx.as_of:
            q = q.where(NportFund.filing_date <= ctx.as_of)
        for f in ctx.db.scalars(q):
            cur = latest.get(f.series_id)
            if cur is None or (f.report_date, f.filing_date, f.accession_number) > (
                    cur.report_date, cur.filing_date, cur.accession_number):  # fmt: skip
                latest[f.series_id] = f
    accs = [f.accession_number for f in latest.values()]
    lines: dict[str, tuple] = {}
    for i in range(0, len(accs), 1000):
        for acc, bal, val in ctx.db.execute(
                select(NportHolding.accession_number, NportHolding.balance, NportHolding.value_usd)
                .where(NportHolding.cik == cik,
                       NportHolding.accession_number.in_(accs[i:i + 1000]))):  # fmt: skip
            if acc not in lines or float(val or 0) > float(lines[acc][1] or 0):
                lines[acc] = (bal, val)
    out = []
    rows = [(f, lines[f.accession_number]) for f in latest.values() if f.accession_number in lines]
    for f, (bal, val) in sorted(rows, key=lambda r: (-float(r[1][1] or 0), r[0].series_id)):
        sid = f.series_id
        nb = {
            "id": f"fund:{sid}",
            "kind": "fund",
            "label": f.series_name or sid,
            "attrs": {"fund_kind": "series", "registrant_cik": f.registrant_cik},
        }
        cite = {
            "form": f.form,
            "filed_date": f.filing_date.isoformat(),
            "accession_number": f.accession_number,
            "url": _archives(f.registrant_cik, f.accession_number),
        }
        out.append(
            (
                edge(
                    "fund_holds",
                    nb["id"],
                    f"company:{cik}",
                    cite,
                    last_seen=f.filing_date,
                    report_date=f.report_date.isoformat(),
                    shares=float(bal) if bal is not None else None,
                    value_usd=float(val) if val is not None else None,
                ),
                nb,
            )
        )
    return out  # fmt: skip


def series_holdings(ctx: Ctx, series_id: str, me: str) -> list:
    from app.services.nport import _archives

    q = select(NportFund).where(NportFund.series_id == series_id)
    if ctx.as_of:
        q = q.where(NportFund.filing_date <= ctx.as_of)
    f = ctx.db.scalar(q.order_by(NportFund.report_date.desc(), NportFund.filing_date.desc())
                      .limit(1))  # fmt: skip
    if f is None:
        return []
    rows = ctx.db.execute(select(NportHolding.cik, NportHolding.balance, NportHolding.value_usd)
                          .where(NportHolding.accession_number == f.accession_number,
                                 NportHolding.cik.is_not(None))).all()  # fmt: skip
    best: dict[str, tuple] = {}
    for cik, bal, val in rows:  # one edge per issuer: its largest line as filed
        if cik not in best or float(val or 0) > float(best[cik][1] or 0):
            best[cik] = (bal, val)
    comps = ctx.companies(best)
    cite = {
        "form": f.form,
        "filed_date": f.filing_date.isoformat(),
        "accession_number": f.accession_number,
        "url": _archives(f.registrant_cik, f.accession_number),
    }
    return [(edge("fund_holds", me, f"company:{c}", cite, last_seen=f.filing_date,
                  report_date=f.report_date.isoformat(),
                  shares=float(b) if b is not None else None,
                  value_usd=float(v) if v is not None else None), company_node(comps[c]))
            for c, (b, v) in sorted(best.items(), key=lambda kv: -float(kv[1][1] or 0))
            if c in comps]  # fmt: skip


def securities_of(ctx: Ctx, c: Company) -> list:
    out = []
    classes, matched = cover_classes(ctx, c.cik, ctx.as_of)
    for cls in classes:  # the 12(b) classes its covers list (G-1g)
        sp = next((s for s in cls.spans if cs.in_force(s, ctx.today)), None)
        if sp is not None:
            out.append((cover_issues_edge(c.cik, cls, sp), cover_security_node(cls)))
    if c.cik in ctx._pre:
        notices = ctx._f25[c.cik]
    else:
        q = select(Form25Notice).where(Form25Notice.cik == c.cik)
        if ctx.as_of:  # filed by the date: never a later Form 25 (no look-ahead)
            q = q.where(Form25Notice.filing_date <= ctx.as_of)
        notices = ctx.db.scalars(q.order_by(Form25Notice.filing_date.desc()))
    for n in notices:
        if n.accession_number in matched:  # it ended a cover class above
            continue
        nb = security_f25_node(n)
        e = f25_issues_edge(n, f"company:{c.cik}", nb["id"])
        if e is not None:
            out.append((e, nb))
    if c.lei:
        for li in _listings(ctx, ListedInstrument.issuer_lei == c.lei):
            nb = {
                "id": f"security:{li.isin}",
                "kind": "security",
                "label": li.short_name or li.isin,
                "attrs": {"isin": li.isin},
            }
            out.append((_listing_edge("issues", f"company:{c.cik}", nb["id"], li, c.cik), nb))
    return out


def listing_start(li: ListedInstrument):
    return li.admission_approved_date or li.first_trade_date or li.admission_requested_date


def _listings(ctx: Ctx, cond) -> list:
    """Listings in force on the date (admitted by it, not terminated by it); with keep_ended
    (history), every listing."""
    q = select(ListedInstrument).where(cond, ListedInstrument.isin.is_not(None))
    rows = list(ctx.db.scalars(q))
    if ctx.keep_ended:
        return rows
    d = ctx.today
    keep = []
    for li in rows:
        start = listing_start(li)
        if start and start > d:
            continue
        if li.termination_date and li.termination_date <= d:
            continue
        keep.append(li)
    return keep


def _listing_edge(kind: str, source: str, target: str, li: ListedInstrument, cik: str) -> dict:
    # listings come from each venue's own publication, not from an SEC filing; the citation is
    # the issuer's latest SEC filing as the anchor and the venue's record as `other`
    return edge(kind, source, target, {"form": None, "filed_date": None, "accession_number": None,
                                       "url": None, "other": li.source_url},
                since=listing_start(li), until=li.termination_date, mic=li.mic,
                symbol=li.symbol)  # fmt: skip


def latest_filing_cite(ctx: Ctx, cik: str) -> dict | None:
    q = select(Filing).where(Filing.cik == cik, Filing.form_type.in_(PERIODIC_FORMS))
    if ctx.as_of:
        q = q.where(Filing.filing_date <= ctx.as_of)
    f = ctx.db.scalar(q.order_by(Filing.filing_date.desc(), Filing.accession_number.desc())
                      .limit(1))  # fmt: skip
    return citation(cik, f.accession_number, f.form_type, f.filing_date) if f else None


def first_filing_cites(ctx: Ctx, ciks) -> dict[str, dict]:
    """{cik: citation of its first periodic filing held}: located_in and same_ein are shown from
    that filing on (the plain response needs a filing by the date), history's span starts there."""
    ciks = sorted(set(ciks))
    out: dict[str, dict] = {}
    for i in range(0, len(ciks), 1000):
        for f in ctx.db.execute(select(Filing.cik, Filing.accession_number, Filing.form_type,
                                       Filing.filing_date).where(
                Filing.cik.in_(ciks[i:i + 1000]), Filing.form_type.in_(PERIODIC_FORMS))
                .order_by(Filing.cik, Filing.filing_date, Filing.accession_number)):  # fmt: skip
            if f.cik not in out:
                out[f.cik] = citation(f.cik, f.accession_number, f.form_type, f.filing_date)
    return out


def place_of(c: Company) -> str | None:
    from app.services.personal import contact_field

    raw = contact_field(c, "business_address")  # F-015: never a person's state
    try:
        a = json.loads(raw) if isinstance(raw, str) else (raw or {})
    except ValueError:
        return None
    st = (a.get("stateOrCountry") or "").upper()
    return f"US-{st}" if st in US_STATES else None


def located(ctx: Ctx, c: Company) -> list:
    code = place_of(c)
    cite = latest_filing_cite(ctx, c.cik) if code else None
    if not code or cite is None:
        return []
    e = edge("located_in", f"company:{c.cik}", f"place:{code}", cite)
    e["point_in_time"] = False
    return [(e, place_node(code))]


def companies_in(ctx: Ctx, code: str, me: str, cap: int) -> tuple[list, int]:
    st = code[3:] if code.startswith("US-") else None
    if st not in US_STATES:
        return [], 0
    # the address is stored as JSON text; its state is matched as written there
    from app.services.personal import organisation_clause

    cond = Company.business_address.like(f'%"stateOrCountry": "{st}"%') & organisation_clause()
    total = ctx.db.scalar(select(func.count()).select_from(Company).where(cond)) or 0
    out = []
    for c in ctx.db.scalars(select(Company).where(cond).order_by(Company.legal_name).limit(cap)):
        cite = latest_filing_cite(ctx, c.cik)
        if cite is None:
            continue
        e = edge("located_in", f"company:{c.cik}", me, cite)
        e["point_in_time"] = False
        out.append((e, company_node(c)))
    return out, total


_FORMS = set(
    "inc incorporated corp corporation co company ltd limited llc lp l p n a na the plc sa ag nv "
    "de dc fl".split()
)


def _name_words(name: str | None) -> set[str]:
    words = re.findall(r"[a-z0-9]+", (name or "").lower())
    return {w for w in words if w not in _FORMS}


def ein_link_ok(ein: str | None, company_name: str | None, np_name: str | None) -> bool:
    """A same_ein edge only when the EIN is not a placeholder (one digit repeated, 123456789)
    and the two names agree (the words of one, legal forms aside, all in the other): the IRS
    file and SEC records share a few EINs across unrelated names (G-1 gate, 10 Dec)."""
    if not ein or len(set(ein)) == 1 or ein in ("123456789", "987654321"):
        return False
    a, b = _name_words(company_name), _name_words(np_name)
    return bool(a and b) and (a <= b or b <= a)


def same_ein(ctx: Ctx, c: Company) -> list:
    if not c.ein:
        return []
    nps = (
        ctx._np_by_ein.get(c.ein, [])
        if c.cik in ctx._pre
        else list(ctx.db.scalars(select(Nonprofit).where(Nonprofit.ein == c.ein)))
    )
    nps = [np for np in nps if ein_link_ok(c.ein, c.legal_name, np.legal_name)]
    cite = latest_filing_cite(ctx, c.cik) if nps else None
    if cite is None:
        return []
    return [
        (
            edge(
                "same_ein",
                f"company:{c.cik}",
                f"nonprofit:{np.np_key}",
                {**cite, "other": np.identity_citation},
            ),
            nonprofit_node(np),
        )
        for np in nps
    ]


def company_of_ein(ctx: Ctx, np: Nonprofit, me: str) -> list:
    if not np.ein:
        return []
    out = []
    for c in ctx.db.scalars(select(Company).where(Company.ein == np.ein)):
        if not ein_link_ok(np.ein, c.legal_name, np.legal_name):
            continue
        cite = latest_filing_cite(ctx, c.cik)
        if cite is not None:
            out.append(
                (
                    edge(
                        "same_ein", f"company:{c.cik}", me, {**cite, "other": np.identity_citation}
                    ),
                    company_node(c),
                )
            )
    return out


EXPAND_TTL = 600  # seconds; the sources change at most daily
_expand_cache: dict[tuple, tuple[float, tuple]] = {}


def clear_cache() -> None:
    from app.services import graph_history

    _expand_cache.clear()
    graph_history._memo.clear()


def expand(ctx: Ctx, node: dict, cap: int, lite: bool = False) -> tuple[list, dict, dict]:
    """expand_uncached, kept EXPAND_TTL seconds per (node, date, cap, lite)."""
    import time

    key = (node["id"], ctx.as_of, cap, lite)
    hit = _expand_cache.get(key)
    if hit and time.monotonic() - hit[0] < EXPAND_TTL:
        return hit[1]
    got = expand_uncached(ctx, node, cap, lite)
    if len(_expand_cache) > 5000:
        _expand_cache.clear()
    _expand_cache[key] = (time.monotonic(), got)
    return got


LITE_SKIP = {"holds", "fund_holds", "located_in"}  # not followed beyond the first ring


def expand_uncached(ctx: Ctx, node: dict, cap: int, lite: bool = False
                    ) -> tuple[list, dict, dict]:  # fmt: skip
    """(kept (edge, neighbour) pairs, available edge count per kind, kept_by per capped kind)
    for one node. Each edge kind present gets a share of `cap`; within a kind, the order the
    expander gives (largest filed figure, else newest filing) decides what is kept."""
    kind, g = parse(node["id"])
    by: dict[str, list] = {}
    order: dict[str, str] = {}
    extra_total: dict[str, int] = {}
    if kind == "company":
        cik = node["id"].split(":", 1)[1]
        c = ctx.companies([cik])[cik]
        by.update(insiders_of(ctx, cik))
        by["activist_stake"] = stakes_in(ctx, cik)
        by["subsidiary_of"] = subsidiaries_of(ctx, cik)
        if not lite:
            by["holds"] = managers_of(ctx, cik)
            by["fund_holds"] = fund_holders_of(ctx, cik)
            by["located_in"] = located(ctx, c)
        by["issues"] = securities_of(ctx, c)
        by["same_ein"] = same_ein(ctx, c)
        order.update(holds="value_usd as filed", fund_holds="value_usd as filed",
                     activist_stake="percent as filed")  # fmt: skip
    elif kind == "person":
        by.update(roles_of(ctx, _cik(g["person"]), node["id"]))
        by["activist_stake"] = stakes_by(ctx, _cik(g["person"]), node["id"])
    elif kind == "org":
        if g.get("orgsid"):
            by["subsidiary_of"] = parent_of(ctx, _cik(g["orgcik"]), g["orgsid"], node["id"])
        else:
            by.update(roles_of(ctx, _cik(g["orgcik"]), node["id"]))
            by["activist_stake"] = stakes_by(ctx, _cik(g["orgcik"]), node["id"])
    elif kind == "fund":
        key = g["fund"]
        if key.startswith("S"):
            if not lite:
                by["fund_holds"] = series_holdings(ctx, key, node["id"])
        else:
            if not lite:
                by["holds"] = portfolio_of(ctx, _cik(key), node["id"])
            by["activist_stake"] = stakes_by(ctx, _cik(key), node["id"])
        order.update(holds="value_usd as filed", fund_holds="value_usd as filed")
    elif kind == "security":
        if g.get("clscik"):
            cik = _cik(g["clscik"])
            comp = ctx.companies([cik]).get(cik)
            cls = next((x for x in cover_classes(ctx, cik, ctx.as_of)[0]
                        if x.id == node["id"]), None)  # fmt: skip
            if comp is not None and cls is not None:
                sp = next((s for s in cls.spans if cs.in_force(s, ctx.today)), None)
                if sp is not None:
                    by["issues"] = [(cover_issues_edge(cik, cls, sp), company_node(comp))]
                by["listed_on"] = [(cover_listed_edge(cls, s),
                                    listing_target(ctx.db, cs.mic_of(s.exchange))[1])
                                   for s in cls.listed if cs.in_force(s, ctx.today)]  # fmt: skip
        elif g.get("isin"):
            lis = _listings(ctx, ListedInstrument.isin == g["isin"])
            out = []
            for li in lis:
                info = venue_info(ctx.db, li.mic)
                if info is not None:
                    out.append((_listing_edge("listed_on", node["id"], f"venue:{li.mic}", li, ""),
                                venue_node(li.mic, info)))  # fmt: skip
            by["listed_on"] = out
            if lis and lis[0].issuer_lei:
                comp = ctx.db.scalar(select(Company).where(Company.lei == lis[0].issuer_lei))
                if comp is not None:
                    by["issues"] = [
                        (
                            _listing_edge(
                                "issues", f"company:{comp.cik}", node["id"], lis[0], comp.cik
                            ),
                            company_node(comp),
                        )
                    ]
        else:
            n = ctx.db.get(Form25Notice, g["f25acc"])
            comp = ctx.companies([n.cik]).get(n.cik) if n else None
            # filed by the date, and not a class that ceased (f25_issues_edge); no listed_on
            if comp is not None and n.filing_date <= ctx.today:
                e = f25_issues_edge(n, f"company:{comp.cik}", node["id"])
                if e is not None:
                    by["issues"] = [(e, company_node(comp))]
    elif kind == "place":
        got, total = companies_in(ctx, g["place"], node["id"], cap)
        by["located_in"] = got
        extra_total["located_in"] = total
        order["located_in"] = "company name"
        if "-" not in g["place"]:  # a country: the venues that operate in it (G-1f)
            by["operates_in"] = venues_in(ctx.db, g["place"])
    elif kind == "venue":
        mic = g["venue"]
        info = venue_info(ctx.db, mic)
        if info is not None:
            by["operates_in"] = [(operates_in_edge(mic, info[2]), place_node(info[2]))]
        # admission date, newest first, then ISIN: one deterministic order; under history the
        # listings the plain response keeps come first, so the cap cuts the same set (PM, 17 Dec)
        prefer = getattr(ctx, "hist_prefer", None) or set()
        lis = sorted(
            _listings(ctx, ListedInstrument.mic == mic),
            key=lambda li: (f"security:{li.isin}" not in prefer,
                            -(listing_start(li) or date.min).toordinal(), li.isin),
        )  # fmt: skip
        by["listed_on"] = [(_listing_edge("listed_on", f"security:{li.isin}", node["id"], li, ""),
                            {"id": f"security:{li.isin}", "kind": "security",
                             "label": li.short_name or li.isin, "attrs": {"isin": li.isin}})
                           for li in lis[:cap]]  # fmt: skip
        extra_total["listed_on"] = len(lis)
        order["listed_on"] = "admission date, newest first"
    elif kind == "nonprofit":
        np = ctx.db.get(Nonprofit, g["np"])
        if np is not None:
            by["same_ein"] = company_of_ein(ctx, np, node["id"])
    if not ctx.keep_ended:  # in force on the date: until is after it (or none)
        d = ctx.today.isoformat()
        by = {k: [(e, nb) for e, nb in v if not (e.get("until") and e["until"] <= d)]
              for k, v in by.items()}  # fmt: skip
    by = {k: v for k, v in by.items() if v}
    available = {k: extra_total.get(k, len(v)) for k, v in by.items()}
    kept = _share(by, cap)
    kept_by = {k: order.get(k, "most recent filing") for k, v in by.items()
               if available[k] > len(kept.get(k, []))}  # fmt: skip
    return [p for k in by for p in kept.get(k, [])], available, kept_by


def _share(by: dict[str, list], cap: int) -> dict[str, list]:
    """Round-robin over the kinds: each kind gets an equal share of the cap, and what a small
    kind leaves goes to the others."""
    out: dict[str, list] = {k: [] for k in by}
    left = cap
    idx = {k: 0 for k in by}
    while left > 0:
        moved = False
        for k, items in by.items():
            if left <= 0:
                break
            if idx[k] < len(items):
                out[k].append(items[idx[k]])
                idx[k] += 1
                left -= 1
                moved = True
        if not moved:
            break
    return out


# -- neighbourhood and path --------------------------------------------------------------------


def _filters(kinds: list[str] | None, edge_kinds: list[str] | None):
    def ok(e: dict, nb: dict) -> bool:
        return (not edge_kinds or e["kind"] in edge_kinds) and (not kinds or nb["kind"] in kinds)

    return ok


def neighborhood(db: Session, node_id: str, depth: int = 1, kinds: list[str] | None = None,
                 edge_kinds: list[str] | None = None, as_of: date | None = None,
                 limit: int = 150, history: bool = False) -> dict:  # fmt: skip
    ctx = Ctx(db, as_of)
    center = resolve(ctx, node_id)
    if history:
        return _history(ctx, center, kinds, edge_kinds, limit)
    ok = _filters(kinds, edge_kinds)
    nodes: dict[str, dict] = {center["id"]: center}
    edges: dict[str, dict] = {}
    omitted: dict[str, int] = defaultdict(int)
    kept_by: dict[str, str] = {}

    def take(pairs, room: int) -> list[str]:
        added = []
        for e, nb in pairs:
            if not ok(e, nb):
                continue
            if nb["id"] not in nodes:
                if len(nodes) >= room:
                    omitted[nb["kind"]] += 1
                    continue
                nodes[nb["id"]] = nb
                added.append(nb["id"])
            edges.setdefault(e["id"], e)
        return added

    first_cap = limit - 1 if depth == 1 else max(1, limit // 2)
    pairs, available, kb = expand(ctx, center, first_cap)
    kept_by.update(kb)
    ring1 = take(pairs, limit)
    for k, n in available.items():
        shown = sum(1 for e in edges.values() if e["kind"] == k)
        if n > shown:
            omitted[_kind_of_neighbours(pairs, k)] += n - shown
    if depth >= 2 and ring1:
        counts = _edge_counts(edges)
        # people, companies and organisations first (how the centre ties to others), then
        # securities and funds; within each, by edge count, then label
        rank = {"person": 0, "company": 0, "org": 0, "nonprofit": 1, "security": 1, "fund": 2,
                "place": 3, "venue": 3}  # fmt: skip
        ring1.sort(key=lambda i: (rank[nodes[i]["kind"]], -counts.get(i, 0),
                                  nodes[i]["label"].lower()))  # fmt: skip
        ctx.prefetch(
            [i.split(":", 1)[1] for i in ring1[:RING2_EXPANSIONS] if nodes[i]["kind"] == "company"]
        )
        ctx.prefetch_owners(
            [
                i.split(":", 1)[1]
                for i in ring1[:RING2_EXPANSIONS]
                if re.fullmatch(r"(?:person|org|fund):\d+", i)
            ]
        )
        for nid in ring1[:RING2_EXPANSIONS]:
            room = limit - len(nodes)
            if room <= 0:
                break
            if nodes[nid]["kind"] in ("place", "venue") or re.fullmatch(
                r"org:\d+:s[0-9a-f]{12}", nid
            ):
                continue  # a state joins companies by address alone; a listed subsidiary
                # leads only back to its parent
            per = max(3, room // max(1, min(len(ring1), RING2_EXPANSIONS)))
            pairs2, _, kb2 = expand(ctx, nodes[nid], per, lite=True)
            kept_by.update({k: v for k, v in kb2.items() if k not in kept_by})
            take(pairs2, limit)
    counts = _edge_counts(edges)
    for n in nodes.values():
        n["edge_count"] = counts.get(n["id"], 0)
    ordered = [center] + sorted((n for n in nodes.values() if n is not center),
                                key=lambda n: (-n["edge_count"], n["label"].lower()))  # fmt: skip
    return {
        "center": center["id"], "depth": depth, "as_of": (as_of or date.today()).isoformat(),
        "nodes": ordered, "edges": list(edges.values()),
        "truncated": any(v > 0 for v in omitted.values()),
        "counts": {"nodes_by_kind": _by(n["kind"] for n in ordered),
                   "edges_by_kind": _by(e["kind"] for e in edges.values()),
                   "omitted_nodes_by_kind": {k: v for k, v in omitted.items() if v}},
        "kept_by": kept_by,
        "ordering": "nodes by edge_count in this response, then label; a count, not a score",
        "notes": NOTES,
    }  # fmt: skip


def _history(ctx: Ctx, center: dict, kinds, edge_kinds, limit: int) -> dict:
    """G-1b: depth 1, every edge ever in force, with spans (app/services/graph_history.py)."""
    from app.services import graph_history

    ok = _filters(kinds, edge_kinds)
    # the neighbours the plain response keeps today come first under the cap
    plain, _, _ = expand(Ctx(ctx.db, None), center, limit - 1)
    prefer = {nb["id"] for _, nb in plain}
    pairs, available, kept_by, coverage, complete_from = graph_history.history_expand(
        ctx, center, limit - 1, prefer)  # fmt: skip
    nodes = {center["id"]: center}
    edges: dict[str, dict] = {}
    omitted: dict[str, int] = defaultdict(int)
    for e, nb in pairs:
        if not ok(e, nb):
            continue
        if nb["id"] not in nodes and len(nodes) >= limit:
            omitted[nb["kind"]] += 1
            continue
        nodes.setdefault(nb["id"], nb)
        e = dict(e)
        e["since"] = e["until"] = e["last_seen"] = None
        edges.setdefault(e["id"], e)
    for k, n in available.items():
        shown = sum(1 for e in edges.values() if e["kind"] == k)
        if n > shown:
            omitted[_kind_of_neighbours(pairs, k)] += n - shown
    counts = _edge_counts(edges)
    for n in nodes.values():
        n["edge_count"] = counts.get(n["id"], 0)
    ordered = [center] + sorted((n for n in nodes.values() if n is not center),
                                key=lambda n: (-n["edge_count"], n["label"].lower()))  # fmt: skip
    return {
        "center": center["id"], "depth": 1, "as_of": None, "history": True,
        "coverage": coverage, "nodes": ordered, "edges": list(edges.values()),
        "truncated": any(v > 0 for v in omitted.values()),
        "counts": {"nodes_by_kind": _by(n["kind"] for n in ordered),
                   "edges_by_kind": _by(e["kind"] for e in edges.values()),
                   "omitted_nodes_by_kind": {k: v for k, v in omitted.items() if v}},
        "kept_by": kept_by,
        "complete_from": complete_from,
        "ordering": "nodes by edge_count in this response, then label; a count, not a score",
        "notes": NOTES + ["History: each edge's spans say when a filing first showed it and the "
                          "filing (or rule) that ended it; before coverage[kind].from nothing "
                          "is loaded for that kind.",
                          "Under the cap, history keeps first every role, stake, security, "
                          "listing, place and EIN link (by most recent span if they alone exceed "
                          "it), then the holders and subsidiaries the plain response keeps today, "
                          "largest first, then the others; the cap reaches holders (13F, N-PORT) "
                          "and large subsidiary lists before anything else. kept_by names each "
                          "capped kind; complete_from[kind] is the date from which history holds "
                          "all of it (null: it may miss edges at any date, today included). There, "
                          "the as_of response shows what the cap left out."],
    }  # fmt: skip


def _kind_of_neighbours(pairs, edge_kind: str) -> str:
    return next((nb["kind"] for e, nb in pairs if e["kind"] == edge_kind), "company")


def _edge_counts(edges: dict[str, dict]) -> dict[str, int]:
    c: dict[str, int] = defaultdict(int)
    for e in edges.values():
        c[e["source"]] += 1
        c[e["target"]] += 1
    return c


def _by(items) -> dict[str, int]:
    out: dict[str, int] = defaultdict(int)
    for i in items:
        out[i] += 1
    return dict(out)


RING2_EXPANSIONS = 25  # first-ring nodes expanded at depth 2, in the order above
PATH_FANOUT = 40  # neighbours followed per node while searching (largest positions first)


PATH_BUDGET = 40  # node expansions per path search; beyond it the answer says incomplete
PATH_SECONDS = 2.0  # and never longer than this (PM, 10 Dec): complete false, hops searched


def path(db: Session, src: str, dst: str, max_hops: int = MAX_HOPS,
         edge_kinds: list[str] | None = None, as_of: date | None = None) -> dict:  # fmt: skip
    """Shortest paths by breadth-first search from both ends, each node's neighbours capped at
    PATH_FANOUT in the expanders' order; every hop is a cited edge. Places are not walked
    through (a state joins thousands of companies by address, which says nothing about how they
    are connected). `found: false` with `complete: true` means there is no path within max_hops
    on these edges; `complete: false` means the search stopped at PATH_BUDGET expansions or
    PATH_SECONDS, and `searched_hops` says how many hops were ruled out before it stopped."""
    import time

    deadline = time.monotonic() + PATH_SECONDS
    ctx = Ctx(db, as_of)
    a, b = resolve(ctx, src), resolve(ctx, dst)
    nodes = {a["id"]: a, b["id"]: b}
    out = {"from": a["id"], "to": b["id"], "as_of": (as_of or date.today()).isoformat(),
           "max_hops": max_hops, "found": False, "complete": True, "searched_hops": 0,
           "paths": [],
           "notes": NOTES}  # fmt: skip
    if a["id"] == b["id"]:
        out.update(found=True, paths=[{"nodes": [a], "edges": []}], searched_hops=0)
        return out
    adj: dict[str, list] = {}
    spent = 0

    def neighbours(nid: str) -> list:
        nonlocal spent
        if nid not in adj:
            node = nodes[nid]
            if node["kind"] in ("place", "venue"):  # join by address or listing alone
                adj[nid] = []
            else:
                spent += 1
                pairs, _, _ = expand(ctx, node, PATH_FANOUT)
                adj[nid] = [(e, nb) for e, nb in pairs
                            if (not edge_kinds or e["kind"] in edge_kinds)
                            and e["kind"] != "located_in"]  # fmt: skip
                for _, nb in adj[nid]:
                    nodes.setdefault(nb["id"], nb)
        return adj[nid]

    # each side: distance and every shortest-path predecessor (an edge is walked either way)
    dist = [{a["id"]: 0}, {b["id"]: 0}]
    pred: list[dict[str, list]] = [defaultdict(list), defaultdict(list)]
    frontier = [[a["id"]], [b["id"]]]
    meet: set[str] = set()
    while frontier[0] and frontier[1] and not meet:
        if dist[0][frontier[0][0]] + dist[1][frontier[1][0]] >= max_hops:
            break
        side = 0 if len(frontier[0]) <= len(frontier[1]) else 1
        nxt = []
        for nid in frontier[side]:
            if spent >= PATH_BUDGET or time.monotonic() > deadline:
                out["complete"] = False
                break
            d = dist[side][nid]
            for e, nb in neighbours(nid):
                t = nb["id"]
                if t not in dist[side]:
                    dist[side][t] = d + 1
                    nxt.append(t)
                if dist[side][t] == d + 1 and not any(x[1]["id"] == e["id"]
                                                      for x in pred[side][t]):  # fmt: skip
                    pred[side][t].append((nid, e))
                if t in dist[1 - side]:
                    meet.add(t)
        if not out["complete"]:
            break
        frontier[side] = nxt
        if nxt:  # a whole level searched: paths that short are ruled in or out
            out["searched_hops"] = dist[0][frontier[0][0]] + dist[1][frontier[1][0]]
    if out["complete"] and not meet:
        out["searched_hops"] = max_hops  # nothing within max_hops on these edges
    if not meet:
        return out
    best = min(dist[0][m] + dist[1][m] for m in meet)
    paths: list = []
    seen: set[tuple] = set()

    def halves(side: int, nid: str) -> list[list]:
        """Every shortest chain [(node, edge), ...] from that side's start to nid."""
        if not pred[side][nid]:
            return [[]]
        return [h + [(p, e)] for p, e in pred[side][nid] for h in halves(side, p)][:MAX_PATHS]

    for m in sorted(meet):
        if dist[0][m] + dist[1][m] != best:
            continue
        for left in halves(0, m):
            for right in halves(1, m):
                chain = [x[0] for x in left] + [m] + [x[0] for x in reversed(right)]
                es = [x[1] for x in left] + [x[1] for x in reversed(right)]
                key = tuple(e["id"] for e in es)
                if key in seen or len(paths) >= MAX_PATHS:
                    continue
                seen.add(key)
                paths.append({"nodes": [nodes[x] for x in chain], "edges": es})
    out.update(found=bool(paths), paths=paths, searched_hops=best)
    return out


# -- typeahead -------------------------------------------------------------------------------


def search_nodes(db: Session, q: str, kinds: list[str] | None, limit: int = 10) -> list[dict]:
    """Companies, people, funds and nonprofits matching q (name, ticker, CIK, EIN or BN)."""
    want = set(kinds or ("company", "person", "fund", "nonprofit"))
    out: list[dict] = []
    ql = q.strip()
    words = [w for w in re.split(r"\s+", ql.lower()) if w][:6]

    def each_word(col):  # every word of q, in any order ("warren buffett": BUFFETT WARREN E)
        return [func.lower(col).like(f"%{w}%") for w in words]

    if "company" in want:
        cq = select(Company)
        if ql.isdigit():
            cq = cq.where(Company.cik == ql.zfill(10))
        else:
            ticker = db.scalars(select(Company).where(func.upper(Company.ticker) == ql.upper())
                                .limit(limit)).all() if len(ql) <= 6 else []  # fmt: skip
            out += [company_node(c) for c in ticker]
            cq = cq.where(*each_word(Company.legal_name))
        seen = {n["id"] for n in out}
        out += [company_node(c) for c in db.scalars(cq.order_by(Company.legal_name).limit(limit))
                if f"company:{c.cik}" not in seen]  # fmt: skip
    if "person" in want:
        from app.services.insiders import is_entity

        pq = select(InsiderFiling.owner_cik, func.max(InsiderFiling.owner_name)).group_by(
            InsiderFiling.owner_cik
        )
        pq = (
            pq.where(InsiderFiling.owner_cik == ql.zfill(10))
            if ql.isdigit()
            else pq.where(*each_word(InsiderFiling.owner_name))
        )
        for cik, name in db.execute(pq.order_by(func.max(InsiderFiling.owner_name))
                                    .limit(limit * 2)).all():  # fmt: skip
            if is_entity(name):
                continue
            n = person_node(cik, name)
            n["attrs"]["roles"] = _role_lines(db, cik)
            out.append(n)
    if "fund" in want:
        fq = select(Filing13F.filer_cik, func.max(Filing13F.filer_name)).group_by(
            Filing13F.filer_cik
        )
        fq = (
            fq.where(Filing13F.filer_cik == ql.zfill(10))
            if ql.isdigit()
            else fq.where(*each_word(Filing13F.filer_name))
        )
        out += [
            {"id": f"fund:{c}", "kind": "fund", "label": n, "attrs": {"fund_kind": "manager"}}
            for c, n in db.execute(fq.limit(limit)).all()
        ]
        sq = (
            select(NportFund.series_id, func.max(NportFund.series_name))
            .where(NportFund.series_id.is_not(None))
            .group_by(NportFund.series_id)
        )
        sq = sq.where(NportFund.series_id == ql.upper()) if re.fullmatch(r"(?i)S\d{9}", ql) \
            else sq.where(*each_word(NportFund.series_name))  # fmt: skip
        out += [
            {"id": f"fund:{s}", "kind": "fund", "label": n or s, "attrs": {"fund_kind": "series"}}
            for s, n in db.execute(sq.limit(limit)).all()
        ]
    if "nonprofit" in want:
        from app.services import nonprofits_api

        try:
            got = nonprofits_api.search(db, ql, None, None, None, None, limit, 0)
            out += [
                {
                    "id": f"nonprofit:{r['np_key']}",
                    "kind": "nonprofit",
                    "label": r["name"],
                    "attrs": {"country": r["country"]},
                }
                for r in got["data"]
            ]
        except Exception:  # noqa: BLE001 - nonprofit search is optional for the typeahead
            pass
    return out[:limit]


def _role_lines(db: Session, owner: str) -> list[str]:
    """The person's roles as filed on their latest filing per company (at most 5)."""
    from app.services.insiders import _flags, role_label

    latest: dict[str, InsiderFiling] = {}
    for r in db.scalars(select(InsiderFiling).where(InsiderFiling.owner_cik == owner)
                        .order_by(InsiderFiling.filing_date)):  # fmt: skip
        latest[r.issuer_cik] = r
    names = {c.cik: c.legal_name for c in db.scalars(
        select(Company).where(Company.cik.in_(list(latest))))}  # fmt: skip
    rows = sorted(latest.values(), key=lambda r: r.filing_date, reverse=True)[:5]
    return [f"{role_label(_flags(r))} at {names.get(r.issuer_cik, r.issuer_cik)}" for r in rows]
